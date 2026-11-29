"""The G-OS install engine.  Every step is a plain shell command so the log the
user sees is exactly what ran.  `dry_run=True` logs the commands without running them."""
import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

from rich.markup import escape

from ..niri import model as niri_model
from ..waybar import model as waybar_model
from .config import CONSOLE_KEYMAP, XKB_LAYOUT, InstallConfig

MNT = "/mnt"
LIVE_REPO = "/opt/gos-repo"
PACMAN_CONF_SRC = "/usr/share/gos/pacman.conf"       # becomes the installed system's pacman.conf
INSTALL_CONF = "/tmp/gos-install/pacman.conf"         # same, but [gos] served from the ISO


class InstallError(RuntimeError):
    pass


def list_disks(with_size=False):
    """Return [(path, label)] (or [(path, label, gb)]) of installable disks, excluding the live medium."""
    try:
        data = json.loads(subprocess.run(["lsblk", "-J", "-d", "-b", "-o", "NAME,PATH,SIZE,MODEL,TYPE,TRAN,RO"],
                                         capture_output=True, text=True).stdout or "{}")
    except (ValueError, FileNotFoundError):
        return []
    live = subprocess.run(["sh", "-c", "lsblk -no PKNAME \"$(findmnt -no SOURCE /run/archiso/bootmnt)\" 2>/dev/null"],
                          capture_output=True, text=True).stdout.strip()
    out = []
    for d in data.get("blockdevices", []):
        if d.get("type") != "disk" or d.get("ro") or d["name"].startswith(("loop", "zram", "sr", "ram")):
            continue
        if live and d["name"] == live:
            continue
        gb = int(d.get("size") or 0) / 1e9
        label = f"{d['path']}  {gb:,.0f} GB  {(d.get('model') or '').strip()}  {d.get('tran') or ''}".rstrip()
        out.append((d["path"], label, gb) if with_size else (d["path"], label))
    return out


def detect_vendor():
    cpu = "other"
    try:
        info = Path("/proc/cpuinfo").read_text()
        cpu = "intel" if "GenuineIntel" in info else "amd" if "AuthenticAMD" in info else "other"
    except OSError:
        pass
    # display controllers (PCI class 03xx) by vendor ID — names like "VMware SVGA" or
    # "VirtualBox Graphics Adapter" must not be mistaken for a real GPU vendor
    ids = subprocess.run(["sh", "-c", "lspci -n 2>/dev/null | awk '$2 ~ /^03/ {print $3}'"],
                         capture_output=True, text=True).stdout.split()
    vendors = {i.split(":")[0].lower() for i in ids}
    gpu = "nvidia" if "10de" in vendors else "amd" if "1002" in vendors else \
        "intel" if "8086" in vendors else "generic"
    return gpu, cpu


def part_path(disk: str, n: int) -> str:
    return f"{disk}p{n}" if re.search(r"\d$", disk) else f"{disk}{n}"


class Installer:
    def __init__(self, cfg: InstallConfig, log, progress=lambda f, label: None, dry_run=False):
        self.cfg = cfg
        self.log = log
        self.progress = progress
        self.dry = dry_run
        self.uefi = Path("/sys/firmware/efi").exists() or dry_run
        self.root_dev = None
        self.esp_dev = None

    # ----------------------------------------------------------- helpers
    def sh(self, cmd, input=None, check=True, quiet_input=False):
        shown = cmd if isinstance(cmd, str) else shlex.join(cmd)
        self.log(f"[b magenta]$ [/]{escape(shown)}")
        if self.dry:
            return ""
        p = subprocess.Popen(cmd, shell=isinstance(cmd, str), text=True, stdin=subprocess.PIPE if input else None,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if input:
            p.stdin.write(input)
            p.stdin.close()
        out = []
        for line in p.stdout:
            line = line.rstrip()
            out.append(line)
            self.log(line, raw=True)
        p.wait()
        if check and p.returncode != 0:
            raise InstallError(f"command failed ({p.returncode}): {shown}")
        return "\n".join(out)

    def chroot(self, script, check=True):
        return self.sh(["arch-chroot", MNT, "/bin/bash", "-euo", "pipefail", "-c", script], check=check)

    def as_user(self, script, check=True):
        u = self.cfg.username
        return self.chroot(f"sudo -u {shlex.quote(u)} -H bash -euo pipefail -c {shlex.quote(script)}", check=check)

    def write(self, rel, text, mode=0o644):
        path = Path(MNT) / rel.lstrip("/")
        self.log(f"[b magenta]write [/]{escape(str(path))}")
        if self.dry:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        os.chmod(path, mode)

    # ------------------------------------------------------------- steps
    def run(self):
        steps = [
            ("Preparing", self.prepare),
            ("Partitioning disk", self.partition),
            ("Formatting", self.format_and_mount),
            ("Installing packages (this takes a while)", self.pacstrap),
            ("Configuring system", self.configure),
            ("Installing bootloader", self.bootloader),
            ("Creating your account", self.user),
            ("Desktop & applications", self.desktop),
            ("AUR applications", self.aur),
            ("Bedrock Linux (Ubuntu stratum)", self.bedrock),
            ("Finishing", self.finish),
        ]
        for i, (label, fn) in enumerate(steps):
            self.progress(i / len(steps), label)
            self.log(f"\n[b #c084fc]━━ {label} ━━[/]")
            fn()
        self.progress(1.0, "Done")

    def prepare(self):
        # install from the ISO's local [gos] repo (pre-built AUR apps + kernel); the installed
        # system later updates [gos] from the online repo in PACMAN_CONF_SRC
        conf = Path(PACMAN_CONF_SRC).read_text() if Path(PACMAN_CONF_SRC).exists() else ""
        conf = re.sub(r"(\[gos\][^\[]*?)Server = \S+", rf"\1Server = file://{LIVE_REPO}", conf, flags=re.S)
        if not self.dry:
            Path(INSTALL_CONF).parent.mkdir(parents=True, exist_ok=True)
            Path(INSTALL_CONF).write_text(conf)
        self.sh(["timedatectl", "set-ntp", "true"], check=False)
        if self.cfg.mirror_country:
            self.sh(["reflector", "--country", self.cfg.mirror_country, "--protocol", "https", "--latest", "15",
                     "--sort", "rate", "--save", "/etc/pacman.d/mirrorlist"], check=False)
        self.sh(["pacman", "-Sy", "--noconfirm", "--config", INSTALL_CONF], check=False)
        self.sh(["pacman-key", "--init"], check=False)
        self.sh(["pacman-key", "--populate", "archlinux"], check=False)

    def partition(self):
        c = self.cfg
        if c.disk == "manual":
            self.log("Manual mode: using whatever is already mounted at /mnt (with the ESP at /mnt/boot).")
            if not self.dry and not os.path.ismount(MNT):
                raise InstallError("Nothing is mounted at /mnt")
            return
        d = c.disk
        self.sh(["umount", "-R", MNT], check=False)
        self.sh(["swapoff", "-a"], check=False)
        self.sh(["wipefs", "-af", d])
        self.sh(["sgdisk", "--zap-all", d])
        if self.uefi:
            self.sh(["sgdisk", "-n1:0:+1G", "-t1:ef00", "-c1:EFI", "-n2:0:0", "-t2:8300", "-c2:G-OS", d])
        else:
            self.sh(["sgdisk", "-n1:0:+1M", "-t1:ef02", "-c1:BIOSBOOT", "-n2:0:0", "-t2:8300", "-c2:G-OS", d])
        self.sh(["partprobe", d], check=False)
        self.sh(["udevadm", "settle"], check=False)
        self.esp_dev = part_path(d, 1) if self.uefi else None
        self.root_dev = part_path(d, 2)

    def format_and_mount(self):
        c = self.cfg
        if c.disk == "manual":
            return
        target = self.root_dev
        if c.encrypt:
            self.sh(["cryptsetup", "luksFormat", "--type", "luks2", "-q", "--key-file", "-", self.root_dev],
                    input=c.encrypt_password)
            self.sh(["cryptsetup", "open", "--key-file", "-", self.root_dev, "cryptroot"], input=c.encrypt_password)
            target = "/dev/mapper/cryptroot"
        if self.esp_dev:
            self.sh(["mkfs.fat", "-F", "32", "-n", "EFI", self.esp_dev])
        if c.filesystem == "btrfs":
            self.sh(["mkfs.btrfs", "-f", "-L", "G-OS", target])
            self.sh(["mount", target, MNT])
            for sv in ("@", "@home", "@log", "@pkg", "@snapshots"):
                self.sh(["btrfs", "subvolume", "create", f"{MNT}/{sv}"])
            self.sh(["umount", MNT])
            opts = "noatime,compress=zstd:2,space_cache=v2"
            self.sh(["mount", "-o", f"{opts},subvol=@", target, MNT])
            for sv, mp in (("@home", "home"), ("@log", "var/log"), ("@pkg", "var/cache/pacman/pkg"),
                           ("@snapshots", ".snapshots")):
                self.sh(["mount", "--mkdir", "-o", f"{opts},subvol={sv}", target, f"{MNT}/{mp}"])
        else:
            self.sh(["mkfs.ext4", "-F", "-L", "G-OS", target])
            self.sh(["mount", "-o", "noatime", target, MNT])
        if self.esp_dev:
            self.sh(["mount", "--mkdir", "-o", "umask=0077", self.esp_dev, f"{MNT}/boot"])

    def _available(self, pkgs, quiet=False):
        """Drop packages the configured repos do not have (logged), so one renamed
        package cannot abort the whole install."""
        if self.dry:
            return pkgs
        ok = []
        for p in pkgs:
            r = subprocess.run(["pacman", "--config", INSTALL_CONF, "-Sp", "--print-format", "%n", p],
                               capture_output=True, text=True)
            if r.returncode == 0:
                ok.append(p)
            elif not quiet:
                self.log(f"[yellow]warning:[/] package {p} not found in the repositories, skipping")
        return ok

    def pacstrap(self):
        gpu, cpu = detect_vendor()
        self.log(f"Detected CPU: {cpu}, GPU: {gpu}")
        if self.cfg.kernel == "linux-gos" and not self.dry and not self._available(["linux-gos"], quiet=True):
            self.log("[yellow]warning:[/] the G-OS kernel is not on this ISO, installing the stock Arch kernel")
            self.cfg.kernel = "linux"
        repo, aur = self.cfg.packages(gpu, cpu)
        # AUR packages that were pre-built into the ISO's local repo install like normal packages
        prebuilt = set()
        if Path(LIVE_REPO).is_dir():
            prebuilt = {re.sub(r"-[^-]+-[^-]+-[^-]+\.pkg\.tar\.zst$", "", f.name)
                        for f in Path(LIVE_REPO).glob("*.pkg.tar.zst")}
        self.aur_pending = [p for p in aur if p not in prebuilt]
        repo += [p for p in aur if p in prebuilt]
        repo = self._available(repo)
        self.sh(["pacstrap", "-K", "-C", INSTALL_CONF, MNT, "--noprogressbar", *repo])
        self.sh(f"genfstab -U {MNT} >> {MNT}/etc/fstab")

    def configure(self):
        c = self.cfg
        if not self.dry:
            shutil.copy(PACMAN_CONF_SRC, f"{MNT}/etc/pacman.conf")
            shutil.copy("/etc/pacman.d/mirrorlist", f"{MNT}/etc/pacman.d/mirrorlist")
        self.chroot(f"ln -sf /usr/share/zoneinfo/{shlex.quote(c.timezone)} /etc/localtime && hwclock --systohc")
        self.chroot(f"sed -i 's/^#\\(en_US.UTF-8 UTF-8\\)/\\1/; s/^#\\({re.escape(c.locale)} UTF-8\\)/\\1/' /etc/locale.gen && locale-gen")
        self.write("/etc/locale.conf", f"LANG={c.locale}\n")
        self.write("/etc/vconsole.conf", f"KEYMAP={CONSOLE_KEYMAP.get(c.keymap, c.keymap)}\nFONT=ter-v18n\n")
        self.write("/etc/hostname", c.hostname + "\n")
        self.write("/etc/hosts", f"127.0.0.1 localhost\n::1 localhost\n127.0.1.1 {c.hostname}.localdomain {c.hostname}\n")
        self.write("/etc/gos/gos.conf", f"# G-OS system settings (edited by gos-settings / gos-sysconf)\n"
                                        f"TERMINAL={c.terminal}\nPKG_MODE={c.pkg_mode}\nAUR_HELPER=paru\n")
        self.chroot("localectl set-x11-keymap " + shlex.quote(XKB_LAYOUT.get(c.keymap, c.keymap)) + " || true", check=False)
        if c.swap == "zram":
            self.write("/etc/systemd/zram-generator.conf", "[zram0]\nzram-size = min(ram / 2, 8192)\ncompression-algorithm = zstd\n")
        hooks = "base systemd autodetect microcode modconf kms keyboard sd-vconsole block " + \
                ("sd-encrypt " if c.encrypt else "") + "filesystems fsck"
        self.chroot(f"sed -i 's/^HOOKS=.*/HOOKS=({hooks})/' /etc/mkinitcpio.conf && mkinitcpio -P")
        if c.root_password:
            self.sh(["arch-chroot", MNT, "chpasswd"], input=f"root:{c.root_password}\n")
        else:
            self.chroot("passwd -l root")

    def _cmdline(self):
        c = self.cfg
        if self.dry:
            uuid = "<uuid>"
        else:
            uuid = subprocess.run(["blkid", "-s", "UUID", "-o", "value", self.root_dev or
                                   subprocess.run(["findmnt", "-no", "SOURCE", MNT], capture_output=True,
                                                  text=True).stdout.strip().split("[")[0]],
                                  capture_output=True, text=True).stdout.strip()
        if c.encrypt:
            root = f"rd.luks.name={uuid}=cryptroot root=/dev/mapper/cryptroot"
        else:
            root = f"root=UUID={uuid}"
        flags = " rootflags=subvol=@" if c.filesystem == "btrfs" else ""
        nv = " nvidia_drm.modeset=1" if "nvidia" in (c.gpu, detect_vendor()[0]) else ""
        # once Bedrock is set up, boot its "gos" stratum's systemd without the init menu
        br = " bedrock_init=gos:/sbin/init" if c.bedrock else ""
        return f"{root}{flags} rw quiet splash loglevel=3{nv}{br}"

    def bootloader(self):
        c = self.cfg
        k = c.kernel
        if c.bootloader == "systemd-boot":
            self.chroot("bootctl install")
            self.write("/boot/loader/loader.conf", f"default gos-{k}.conf\ntimeout 3\nconsole-mode max\neditor no\n")
            self.write("/etc/gos/kernel-cmdline", self._cmdline() + "\n")
            # writes /boot/loader/entries/gos-<kernel>.conf for every installed kernel,
            # G-OS kernel first; also run by a pacman hook whenever a kernel changes
            self.chroot("/usr/lib/gos/bootloader-update")
        else:
            opts = self._cmdline()
            self.chroot("sed -i 's/^GRUB_DISTRIBUTOR=.*/GRUB_DISTRIBUTOR=\"G-OS\"/' /etc/default/grub")
            self.chroot(f"sed -i 's|^GRUB_CMDLINE_LINUX_DEFAULT=.*|GRUB_CMDLINE_LINUX_DEFAULT=\"{opts.split(' rw ', 1)[1]}\"|' /etc/default/grub")
            if c.encrypt:
                self.chroot("sed -i 's/^#GRUB_ENABLE_CRYPTODISK=y/GRUB_ENABLE_CRYPTODISK=y/' /etc/default/grub")
                root = opts.split(" rw ", 1)[0]
                self.chroot(f"sed -i 's|^GRUB_CMDLINE_LINUX=.*|GRUB_CMDLINE_LINUX=\"{root}\"|' /etc/default/grub")
            if self.uefi:
                self.chroot("grub-install --target=x86_64-efi --efi-directory=/boot --bootloader-id=G-OS")
            else:
                self.chroot(f"grub-install --target=i386-pc {shlex.quote(c.disk)}")
            self.write("/etc/gos/kernel-cmdline", opts + "\n")
            self.chroot("/usr/lib/gos/bootloader-update")

    def user(self):
        c = self.cfg
        u = shlex.quote(c.username)
        self.chroot(f"useradd -m -G wheel,video,audio,input,storage -s /bin/bash {u}")
        self.sh(["arch-chroot", MNT, "chpasswd"], input=f"{c.username}:{c.password}\n")
        self.chroot(f"getent group gamemode >/dev/null && usermod -aG gamemode {u} || true")
        self.write("/etc/sudoers.d/10-wheel", "%wheel ALL=(ALL:ALL) ALL\n", 0o440)
        # temporary: lets paru/makepkg run unattended during the install, removed in finish()
        self.write("/etc/sudoers.d/99-gos-installer", f"{c.username} ALL=(ALL:ALL) NOPASSWD: ALL\n", 0o440)

    def desktop(self):
        c = self.cfg
        home = f"/home/{c.username}"
        # Niri config from the visual editor (or defaults)
        ncfg = niri_model.merge_defaults(json.loads(Path(c.niri_state).read_text())
                                         if Path(c.niri_state).exists() else niri_model.default_config(c.terminal))
        ncfg["terminal"] = c.terminal
        ncfg["input"]["kb_layout"] = XKB_LAYOUT.get(c.keymap, c.keymap)
        ncfg["startup"] = [s for s in ncfg["startup"] if "wallpaper-live" not in " ".join(s)]
        if not any(s and s[0] == "swaybg" for s in ncfg["startup"]):
            ncfg["startup"].append(["swaybg", "-m", "fill", "-i", "/usr/share/gos/wallpaper.png"])
        if not any("polkit" in " ".join(s) for s in ncfg["startup"]):
            ncfg["startup"].append(["/usr/lib/polkit-gnome/polkit-gnome-authentication-agent-1"])
        wcfg = waybar_model.merge_defaults(json.loads(Path(c.waybar_state).read_text())
                                           if Path(c.waybar_state).exists() else None)
        # G-OS dotfiles (bashrc with the G greeting, kitty/foot/fuzzel/mako themes)
        self.chroot(f"cp -rT /usr/share/gos/skel {home}")
        if c.terminal == "foot":
            self.chroot(f"sed -i 's/^terminal=.*/terminal=foot -e/' {home}/.config/fuzzel/fuzzel.ini")
        self.write(f"{home}/.config/gos/niri.json", json.dumps(ncfg, indent=2))
        self.write(f"{home}/.config/niri/config.kdl", niri_model.render(ncfg))
        self.write(f"{home}/.config/gos/waybar.json", json.dumps(wcfg, indent=2))
        self.write(f"{home}/.config/waybar/config.jsonc", waybar_model.render_config(wcfg))
        self.write(f"{home}/.config/waybar/style.css", waybar_model.render_css(wcfg))
        self.write("/etc/greetd/config.toml",
                   "[terminal]\nvt = 1\n\n[default_session]\n"
                   "command = \"tuigreet --time --remember --asterisks --greeting 'Welcome to G-OS' "
                   "--theme 'border=magenta;title=magenta;prompt=magenta;action=magenta' --cmd gos-session\"\n"
                   "user = \"greeter\"\n")
        self.write("/etc/environment", f"TERMINAL={c.terminal}\nEDITOR=nvim\nVISUAL=nvim\n")
        services = ["NetworkManager", "bluetooth", "greetd", "power-profiles-daemon", "fstrim.timer",
                    "reflector.timer", "systemd-timesyncd"]
        if c.bedrock:
            services += ["gos-bedrock-hijack.service", "gos-bedrock-strata.service", "gos-bedrock-tweaks.service"]
        self.chroot("systemctl enable " + " ".join(services), check=False)
        if "lazyvim" in c.apps:
            self.as_user("rm -rf ~/.config/nvim && git clone --depth 1 https://github.com/LazyVim/starter ~/.config/nvim "
                         "&& rm -rf ~/.config/nvim/.git", check=False)
        self.chroot(f"chown -R {shlex.quote(c.username)}: {home}")
        self.as_user("xdg-user-dirs-update", check=False)

    def aur(self):
        pending = getattr(self, "aur_pending", [])
        if not pending:
            self.log("All AUR applications came pre-built from the ISO's local repository.")
            return
        if self.chroot("command -v paru", check=False) == "" and not self.dry:
            self.as_user("cd /tmp && rm -rf paru-bin && git clone https://aur.archlinux.org/paru-bin.git "
                         "&& cd paru-bin && makepkg -si --noconfirm")
        for p in pending:
            if p == "paru-bin":
                continue
            # one at a time so a single broken AUR package doesn't stop the others
            self.as_user(f"paru -S --noconfirm --needed --skipreview {shlex.quote(p)}", check=False)

    def bedrock(self):
        c = self.cfg
        if not c.bedrock:
            self.log("Bedrock disabled: G-OS stays a plain Arch system.")
            return
        self.write("/etc/gos/bedrock.conf",
                   f"# Read by /usr/lib/gos/bedrock-setup on first boot\nENABLE=1\nSTRATA=\"ubuntu\"\n"
                   f"UBUNTU_RELEASE=\"{c.ubuntu_release}\"\n")
        self.log("Bedrock is applied on the first boot (gos-bedrock-hijack.service): the hijack needs the\n"
                 "installed system running, then it fetches the Ubuntu stratum and reboots once.")

    def finish(self):
        c = self.cfg
        self.chroot(f"sed -i 's/^PKG_MODE=.*/PKG_MODE={c.pkg_mode}/' /etc/gos/gos.conf")
        if not self.dry:
            Path(f"{MNT}/etc/sudoers.d/99-gos-installer").unlink(missing_ok=True)
            Path(f"{MNT}/var/log/gos-install.json").parent.mkdir(parents=True, exist_ok=True)
            c.save(f"{MNT}/var/log/gos-install.json")
        else:
            self.log("[b magenta]rm [/]/mnt/etc/sudoers.d/99-gos-installer")
        self.sh(["sync"], check=False)
        self.log("[b green]G-OS is installed.[/] Remove the install medium and reboot.")
