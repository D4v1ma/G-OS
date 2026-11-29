"""Install configuration + the application catalogue."""
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

# app id -> (label, repo packages, AUR packages, description)
APPS = {
    "lazyvim":  ("LazyVim", ["neovim", "ripgrep", "fd", "lazygit", "nodejs", "npm", "unzip", "tree-sitter-cli"], [],
                 "Neovim with the LazyVim starter config"),
    "zen":      ("Zen Browser", [], ["zen-browser-bin"], "Firefox-based browser (default browser)"),
    "claude":   ("Claude", [], ["claude-code"], "Claude Code CLI + Claude desktop web-app launcher"),
    "github":   ("GitHub", ["github-cli"], ["github-desktop-bin"], "GitHub Desktop and the gh CLI"),
    "netflix":  ("Netflix", [], [], "Netflix web-app launcher (opens in Zen with DRM enabled)"),
    "mpv":      ("mpv", ["mpv"], [], "Minimal video player"),
    "vlc":      ("VLC", ["vlc", "vlc-plugins-all"], [], "VLC media player"),
    "steam":    ("Steam + gaming tools",
                 ["steam", "gamemode", "lib32-gamemode", "gamescope", "mangohud", "lib32-mangohud",
                  "vulkan-icd-loader", "lib32-vulkan-icd-loader"], [],
                 "Steam, Proton, GameMode, Gamescope and the MangoHud overlay"),
    "vesktop":  ("Vesktop", [], ["vesktop-bin"], "Discord client with Vencord, works on Wayland"),
    "dolphin":  ("Dolphin", ["dolphin", "kio-extras", "ffmpegthumbs", "ark", "breeze", "breeze-icons"], [],
                 "KDE file manager"),
    "spotify":  ("Spotify", [], ["spotify"], "Music streaming"),
}

BASE_PACKAGES = [
    "base", "base-devel", "linux-firmware", "sudo", "git", "nano", "man-db", "man-pages", "less",
    "btrfs-progs", "dosfstools", "e2fsprogs", "networkmanager", "network-manager-applet", "reflector",
    "pacman-contrib", "devtools", "terminus-font", "zram-generator", "curl", "wget", "unzip", "rsync", "openssh",
    # audio / bluetooth
    "pipewire", "pipewire-pulse", "pipewire-alsa", "pipewire-jack", "wireplumber", "pavucontrol",
    "bluez", "bluez-utils", "blueman",
    # desktop
    "niri", "xwayland-satellite", "xdg-desktop-portal-gnome", "xdg-desktop-portal-gtk", "waybar", "fuzzel",
    "mako", "swaybg", "swaylock", "swayidle", "polkit-gnome", "brightnessctl", "power-profiles-daemon",
    "greetd", "greetd-tuigreet", "wl-clipboard", "grim", "slurp", "xdg-user-dirs", "xdg-utils",
    "qt5-wayland", "qt6-wayland", "gnome-themes-extra", "adwaita-icon-theme", "papirus-icon-theme",
    "inter-font", "ttf-jetbrains-mono-nerd", "noto-fonts", "noto-fonts-emoji", "noto-fonts-cjk",
    "fastfetch", "gnome-keyring", "cage", "mesa-utils", "libnotify",
    # G-OS tooling runtime
    "python", "python-gobject", "python-cairo", "gtk4", "libadwaita",
    "gos-tools",
]
BASE_AUR = ["paru-bin"]

LOCALES = ["en_US.UTF-8", "en_GB.UTF-8", "de_DE.UTF-8", "fr_FR.UTF-8", "es_ES.UTF-8", "it_IT.UTF-8",
           "pt_BR.UTF-8", "pt_PT.UTF-8", "nl_NL.UTF-8", "pl_PL.UTF-8", "sv_SE.UTF-8", "ru_RU.UTF-8",
           "tr_TR.UTF-8", "ja_JP.UTF-8", "ko_KR.UTF-8", "zh_CN.UTF-8"]
KEYMAPS = ["us", "uk", "de", "fr", "es", "it", "br", "pt", "nl", "pl", "se", "no", "dk", "fi", "ch", "ru", "tr", "jp"]
# console keymap names differ slightly from XKB layout names
CONSOLE_KEYMAP = {"uk": "uk", "br": "br-abnt2", "pt": "pt-latin1", "ch": "ch", "se": "sv-latin1", "dk": "dk",
                  "fi": "fi", "no": "no", "jp": "jp106"}
XKB_LAYOUT = {"uk": "gb"}


@dataclass
class InstallConfig:
    locale: str = "en_US.UTF-8"
    keymap: str = "us"
    timezone: str = "UTC"
    mirror_country: str = ""                 # "" = worldwide
    disk: str = ""                            # /dev/... or "manual" (pre-mounted at /mnt)
    disk_gb: float = 0                        # size of the chosen disk (0 = unknown / manual)
    filesystem: str = "btrfs"
    encrypt: bool = False
    encrypt_password: str = ""
    swap: str = "zram"
    bootloader: str = "systemd-boot"
    kernel: str = "linux-gos"
    hostname: str = "g-os"
    username: str = ""
    password: str = ""
    root_password: str = ""                   # "" = root account locked, use sudo
    terminal: str = "kitty"
    apps: list = field(default_factory=lambda: list(APPS))
    pkg_mode: str = "binary"
    bedrock: bool = True
    ubuntu_release: str = "noble"
    gpu: str = "auto"
    niri_state: str = "/tmp/gos-install/niri.json"
    waybar_state: str = "/tmp/gos-install/waybar.json"

    def save(self, path):
        d = asdict(self)
        for k in ("password", "root_password", "encrypt_password"):
            d[k] = "********" if d[k] else ""
        Path(path).write_text(json.dumps(d, indent=2))

    # -------------------------------------------------- validation
    def problems(self) -> list:
        p = []
        if not self.disk:
            p.append("Choose a disk")
        elif self.disk != "manual" and 0 < self.disk_gb < self.min_disk_gb():
            p.append(f"The disk is too small: {self.disk_gb:.0f} GB, G-OS with these apps needs "
                     f"at least {self.min_disk_gb()} GB")
        if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", self.username or ""):
            p.append("Create a user account (lowercase name)")
        if not self.password:
            p.append("Set a user password")
        if self.encrypt and not self.encrypt_password:
            p.append("Set the disk encryption passphrase")
        if not re.fullmatch(r"[A-Za-z0-9-]{1,63}", self.hostname or ""):
            p.append("Hostname may only contain letters, digits and '-'")
        if self.bootloader == "systemd-boot" and not Path("/sys/firmware/efi").exists():
            p.append("systemd-boot needs UEFI: this machine booted in BIOS mode, choose GRUB")
        return p

    def min_disk_gb(self) -> int:
        """Rough space needed: base system + desktop, plus the heavy apps, plus headroom
        for the package cache (downloads are kept until the install finishes)."""
        heavy = {"steam": 2, "spotify": 1, "zen": 1, "vesktop": 1, "github": 1, "claude": 1,
                 "dolphin": 1, "vlc": 1, "lazyvim": 1}
        return 16 + sum(heavy.get(a, 0) for a in self.apps)

    def packages(self, gpu_vendor: str, cpu_vendor: str):
        repo = list(BASE_PACKAGES) + [self.kernel, f"{self.kernel}-headers", self.terminal]
        if self.kernel == "linux-gos":
            repo += ["linux", "linux-headers"]      # stock Arch kernel as a fallback boot entry
        aur = list(BASE_AUR)
        if self.bootloader == "grub":
            repo += ["grub", "efibootmgr", "os-prober"]
        if cpu_vendor in ("intel", "amd"):
            repo.append(f"{cpu_vendor}-ucode")
        steam = "steam" in self.apps
        vendor = self.gpu if self.gpu != "auto" else gpu_vendor
        if vendor == "nvidia":
            repo += ["nvidia-open-dkms", "nvidia-utils", "egl-wayland"] + (["lib32-nvidia-utils"] if steam else [])
        elif vendor == "amd":
            repo += ["mesa", "vulkan-radeon", "libva-mesa-driver"] + (["lib32-mesa", "lib32-vulkan-radeon"] if steam else [])
        elif vendor == "intel":
            repo += ["mesa", "vulkan-intel", "intel-media-driver"] + (["lib32-mesa", "lib32-vulkan-intel"] if steam else [])
        else:
            repo += ["mesa"] + (["lib32-mesa"] if steam else [])
        for a in self.apps:
            _l, r, u, _d = APPS[a]
            repo += r
            aur += u
        if self.encrypt:
            repo.append("cryptsetup")
        # keep order, drop duplicates
        return list(dict.fromkeys(repo)), list(dict.fromkeys(aur))
