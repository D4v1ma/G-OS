"""installgos — the G-OS installer (archinstall-style menu in the terminal).

    sudo gos-installer            interactive install
    gos-installer --dry-run       walk through everything, only print the commands
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import (Button, Footer, Input, Label, ListItem, ListView, OptionList, ProgressBar, RichLog,
                             SelectionList, Static)
from textual.widgets.option_list import Option

from ..common import DATA_DIR
from ..niri import model as niri_model
from ..waybar import model as waybar_model
from . import backend
from .config import APPS, KEYMAPS, LOCALES, InstallConfig

WORK = Path("/tmp/gos-install")

CSS = """
Screen { background: #0b0614; }
#header { height: auto; padding: 1 2 0 2; }
#title { color: #c084fc; text-style: bold; }
#subtitle { color: #8b7aa8; }
#main { height: 1fr; }
#menu { width: 62%; border: round #6d28d9; background: #120a1f; padding: 0 1; }
#menu > ListItem { padding: 0 1; height: 1; }
#menu > ListItem.--highlight { background: #6d28d9 40%; }
#menu:focus > ListItem.--highlight { background: #a855f7 50%; }
.sep { color: #4c3a66; }
#side { width: 38%; padding: 0 1 0 2; }
#logo { height: auto; }
#help { color: #d8c8f0; margin-top: 1; height: auto; }
#problems { color: #fbbf24; margin-top: 1; height: auto; }
ModalScreen { align: center middle; background: #000000 60%; }
.dialog { width: 72; max-height: 85%; height: auto; border: round #a855f7; background: #140b22; padding: 1 2; }
.dialog Label.dtitle { color: #c084fc; text-style: bold; margin-bottom: 1; }
.dialog OptionList, .dialog SelectionList { height: auto; max-height: 22; background: #0e0818; border: none; }
.dialog Input { margin-bottom: 1; }
.buttons { height: auto; margin-top: 1; align-horizontal: right; }
.buttons Button { margin-left: 2; }
Button.-primary { background: #a855f7; }
#install-screen { padding: 1 2; }
#install-log { height: 1fr; border: round #6d28d9; background: #0e0818; }
#install-bar { margin: 1 0; }
#install-step { color: #c084fc; text-style: bold; }
"""

HELP = {
    "locale": "System language and formats.",
    "keymap": "Keyboard layout for the console and the Niri desktop.",
    "timezone": "Used for the clock. Automatic time sync (NTP) is enabled.",
    "mirror": "Pick your country to download packages from nearby mirrors (uses reflector).",
    "disk": "The disk G-OS is installed to. [b]Everything on it is erased.[/b] Choose “Manual” if you already "
            "partitioned and mounted the target at /mnt (ESP at /mnt/boot).",
    "filesystem": "btrfs (recommended): compression and subvolumes for @, @home, @log, @pkg, @snapshots. "
                  "ext4: simple and proven.",
    "encrypt": "Full-disk encryption with LUKS2. You type the passphrase at every boot.",
    "swap": "zram gives compressed swap in RAM; no swap partition needed.",
    "bootloader": "systemd-boot is simple and fast (UEFI only). GRUB also works on old BIOS machines.",
    "kernel": "linux-gos: the G-OS kernel, built on the zen patch set and tuned for low latency and gaming "
              "(the stock Arch kernel is installed next to it as a fallback boot entry). "
              "linux: stock Arch. linux-lts: long-term support.",
    "hostname": "This computer's name on the network.",
    "user": "Your account. It can use sudo (administrator).",
    "root": "Leave empty to lock the root account (recommended: use sudo).",
    "terminal": "kitty: GPU-accelerated, lots of features. foot: tiny, fast, Wayland-native.",
    "niri": "Opens the [b]visual Niri editor[/b]: colours, gaps, borders, shortcuts, input and startup apps. "
            "What you set here becomes your desktop after install.",
    "waybar": "Opens the visual Waybar (panel) settings: position, colours and modules.",
    "apps": "Applications installed with G-OS. AUR apps come pre-built on the ISO, or are built with paru.",
    "pkg_mode": "binary: pacman/paru install ready-made packages.\nsource: [b]gemerge[/b] compiles Arch packages "
                "from their PKGBUILDs with your CFLAGS, Gentoo-style. You can switch later in Settings.",
    "bedrock": "G-OS is a Bedrock Linux system: Arch is the base stratum and an Ubuntu stratum is added on "
               "first boot, so apt/.deb software runs next to pacman software.",
    "gpu": "Graphics drivers. Auto detects NVIDIA / AMD / Intel.",
    "install": "Review the summary and start the installation.",
    "quit": "Leave the installer. Nothing has been changed yet.",
}


def ansi_logo() -> Text:
    for p in (DATA_DIR / "logo.ansi", Path(__file__).resolve().parents[3] / "branding" / "logo.ansi"):
        if p.exists():
            return Text.from_ansi(p.read_text())
    return Text("G", style="bold #a855f7")


def timezones():
    try:
        out = subprocess.run(["timedatectl", "list-timezones"], capture_output=True, text=True).stdout.split()
        if out:
            return out
    except FileNotFoundError:
        pass
    zi = Path("/usr/share/zoneinfo")
    zs = sorted(str(p.relative_to(zi)) for p in zi.rglob("*") if p.is_file() and "/" in str(p.relative_to(zi))
                and not str(p.relative_to(zi)).startswith(("posix", "right", "Etc"))) if zi.exists() else []
    return ["UTC"] + zs


# ------------------------------------------------------------------ dialogs

class Choice(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss(None)", "Back")]

    def __init__(self, title, options, current=None, filterable=False):
        super().__init__()
        self.title_, self.options, self.current, self.filterable = title, options, current, filterable

    def compose(self):
        with Vertical(classes="dialog"):
            yield Label(self.title_, classes="dtitle")
            if self.filterable:
                yield Input(placeholder="Type to filter…", id="filter")
            yield OptionList(*[Option(lbl, id=str(i)) for i, (_v, lbl) in enumerate(self.options)], id="opts")

    def on_mount(self):
        ol = self.query_one("#opts", OptionList)
        for i, (v, _l) in enumerate(self.options):
            if v == self.current:
                ol.highlighted = i
        (self.query_one("#filter") if self.filterable else ol).focus()

    @on(Input.Changed, "#filter")
    def filt(self, ev):
        ol = self.query_one("#opts", OptionList)
        ol.clear_options()
        q = ev.value.lower()
        ol.add_options([Option(lbl, id=str(i)) for i, (_v, lbl) in enumerate(self.options) if q in lbl.lower()])
        ol.highlighted = 0 if ol.option_count else None

    @on(Input.Submitted, "#filter")
    def pick_first(self):
        ol = self.query_one("#opts", OptionList)
        if ol.option_count:
            self.dismiss(self.options[int(ol.get_option_at_index(ol.highlighted or 0).id)][0])

    @on(OptionList.OptionSelected)
    def picked(self, ev):
        self.dismiss(self.options[int(ev.option.id)][0])


class Ask(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss(None)", "Back")]

    def __init__(self, title, fields):
        """fields: list of (key, label, value, password)"""
        super().__init__()
        self.title_, self.fields = title, fields

    def compose(self):
        with Vertical(classes="dialog"):
            yield Label(self.title_, classes="dtitle")
            for key, label, value, pw in self.fields:
                yield Label(label)
                yield Input(value=value, password=pw, id=f"f_{key}")
            yield Label("", id="err")
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("OK", id="ok", variant="primary")

    @on(Button.Pressed, "#cancel")
    def cancel(self):
        self.dismiss(None)

    @on(Input.Submitted)
    @on(Button.Pressed, "#ok")
    def ok(self):
        vals = {k: self.query_one(f"#f_{k}", Input).value for k, *_ in self.fields}
        if "password2" in vals and vals.get("password") != vals["password2"]:
            self.query_one("#err", Label).update("[red]Passwords do not match[/]")
            return
        self.dismiss(vals)


class Multi(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss(None)", "Back")]

    def __init__(self, title, options, selected):
        super().__init__()
        self.title_, self.options, self.selected = title, options, selected

    def compose(self):
        with Vertical(classes="dialog"):
            yield Label(self.title_ + "  [dim](space toggles)[/]", classes="dtitle")
            yield SelectionList(*[(lbl, v, v in self.selected) for v, lbl in self.options], id="sel")
            with Horizontal(classes="buttons"):
                yield Button("Done", id="ok", variant="primary")

    @on(Button.Pressed, "#ok")
    def ok(self):
        self.dismiss(list(self.query_one("#sel", SelectionList).selected))


class Confirm(ModalScreen):
    def __init__(self, title, body, ok="Install", danger=True):
        super().__init__()
        self.title_, self.body, self.ok_lbl, self.danger = title, body, ok, danger

    def compose(self):
        with Vertical(classes="dialog"):
            yield Label(self.title_, classes="dtitle")
            with VerticalScroll():
                yield Static(self.body)
            with Horizontal(classes="buttons"):
                yield Button("Back", id="no")
                yield Button(self.ok_lbl, id="yes", variant="error" if self.danger else "primary")

    @on(Button.Pressed)
    def pressed(self, ev):
        self.dismiss(ev.button.id == "yes")


# ------------------------------------------------------------------ install progress

class InstallScreen(Screen):
    BINDINGS = [Binding("r", "reboot", "Reboot", show=False)]

    def __init__(self, cfg, dry):
        super().__init__()
        self.cfg, self.dry, self.done = cfg, dry, False

    def compose(self):
        with Vertical(id="install-screen"):
            yield Label("Installing G-OS" + ("  [yellow](dry run)[/]" if self.dry else ""), id="install-step")
            yield ProgressBar(total=100, show_eta=False, id="install-bar")
            yield RichLog(id="install-log", markup=True, wrap=True, highlight=False)
            with Horizontal(classes="buttons"):
                yield Button("Save log", id="savelog")
                yield Button("Reboot", id="reboot", variant="primary", disabled=True)
        yield Footer()

    def on_mount(self):
        self.logfile = open(WORK / "install.log", "w")
        self.run_install()

    def log_line(self, text, raw=False):
        self.logfile.write(Text.from_markup(text).plain + "\n" if not raw else text + "\n")
        self.logfile.flush()
        self.app.call_from_thread(self.query_one(RichLog).write, Text(text) if raw else Text.from_markup(text))

    def set_progress(self, frac, label):
        def upd():
            self.query_one(ProgressBar).update(progress=frac * 100)
            self.query_one("#install-step", Label).update(f"{label}" + ("  [yellow](dry run)[/]" if self.dry else ""))
        self.app.call_from_thread(upd)

    @work(thread=True, exclusive=True)
    def run_install(self):
        ins = backend.Installer(self.cfg, self.log_line, self.set_progress, dry_run=self.dry)
        try:
            ins.run()
            ok = True
        except Exception as e:  # noqa: BLE001 - show anything to the user
            self.log_line(f"[b red]Installation failed:[/] {e}")
            self.log_line("The full log is in /tmp/gos-install/install.log")
            ok = False

        def fin():
            self.done = True
            self.query_one("#reboot", Button).disabled = not ok or self.dry
            self.query_one("#install-step", Label).update(
                "[green]G-OS is installed — reboot to start it[/]" if ok else "[red]Installation failed[/]")
        self.app.call_from_thread(fin)

    @on(Button.Pressed, "#savelog")
    def savelog(self):
        dst = Path("/mnt/var/log/gos-install.log")
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(WORK / "install.log", dst)
            self.notify(f"Saved to {dst}")
        except OSError as e:
            self.notify(f"Could not save: {e}", severity="error")

    @on(Button.Pressed, "#reboot")
    def action_reboot(self):
        if self.done and not self.dry:
            subprocess.run(["umount", "-R", "/mnt"])
            subprocess.run(["systemctl", "reboot"])


# ------------------------------------------------------------------ main menu

class Installer(App):
    CSS = CSS
    TITLE = "G-OS installer"
    BINDINGS = [Binding("q", "quit_installer", "Quit"), Binding("i", "install", "Install")]

    def __init__(self, dry=False):
        super().__init__()
        self.dry = dry
        self.cfg = InstallConfig()
        WORK.mkdir(parents=True, exist_ok=True)
        saved = WORK / "config.json"
        if saved.exists():   # resume after quitting the installer (passwords are never saved)
            try:
                data = json.loads(saved.read_text())
                for k, v in data.items():
                    if hasattr(self.cfg, k) and k not in ("password", "root_password", "encrypt_password"):
                        setattr(self.cfg, k, v)
            except ValueError:
                pass
        self.cfg.timezone = self.cfg.timezone if self.cfg.timezone != "UTC" else self.guess_tz()

    @staticmethod
    def guess_tz():
        try:
            out = subprocess.run(["curl", "-fsS", "--max-time", "3", "https://ipapi.co/timezone"],
                                 capture_output=True, text=True).stdout.strip()
            return out if "/" in out and len(out) < 40 else "UTC"
        except FileNotFoundError:
            return "UTC"

    def compose(self) -> ComposeResult:
        with Vertical(id="header"):
            yield Label("G-OS installer", id="title")
            yield Label("↑/↓ to move · Enter to change · i to install · q to quit" +
                        ("   [yellow]DRY RUN — nothing will be written[/]" if self.dry else ""), id="subtitle")
        with Horizontal(id="main"):
            yield ListView(id="menu")
            with VerticalScroll(id="side"):
                yield Static(ansi_logo(), id="logo")
                yield Static("", id="help")
                yield Static("", id="problems")
        yield Footer()

    def on_mount(self):
        self.refresh_menu()
        lv = self.query_one("#menu", ListView)
        lv.index = 0
        lv.focus()
        self.query_one("#help", Static).update(HELP["locale"])

    # (key, label, value-string); "-" = separator
    def items(self):
        c = self.cfg
        apps = ", ".join(APPS[a][0] for a in c.apps) or "none"
        disk = {"": "[red]not set[/]", "manual": "manual (/mnt)"}.get(c.disk, c.disk)
        return [
            ("locale", "Language", c.locale),
            ("keymap", "Keyboard layout", c.keymap),
            ("timezone", "Time zone", c.timezone),
            ("mirror", "Mirror region", c.mirror_country or "worldwide"),
            "-",
            ("disk", "Disk", disk),
            ("filesystem", "Filesystem", c.filesystem),
            ("encrypt", "Disk encryption", "LUKS2" if c.encrypt else "off"),
            ("swap", "Swap", c.swap),
            ("bootloader", "Bootloader", c.bootloader),
            ("kernel", "Kernel", c.kernel),
            "-",
            ("hostname", "Hostname", c.hostname),
            ("user", "User account", c.username or "[red]not set[/]"),
            ("root", "Root password", "set" if c.root_password else "locked (use sudo)"),
            "-",
            ("terminal", "Terminal", c.terminal),
            ("niri", "Desktop (Niri) — visual editor", "customised" if Path(c.niri_state).exists() else "G-OS defaults"),
            ("waybar", "Panel (Waybar) — visual settings", "customised" if Path(c.waybar_state).exists() else "G-OS defaults"),
            ("apps", "Applications", apps),
            ("pkg_mode", "Package mode", "binary (pacman/paru)" if c.pkg_mode == "binary" else "source (gemerge)"),
            ("bedrock", "Bedrock strata", f"arch + ubuntu {c.ubuntu_release}" if c.bedrock else "arch only"),
            ("gpu", "Graphics driver", c.gpu),
            "-",
            ("install", "[b #c084fc]Install G-OS[/]", ""),
            ("quit", "Quit", ""),
        ]

    @staticmethod
    def _fmt(label, val):
        return f"{label:<34} [#a78bca]{val}[/]" if val else label

    def refresh_menu(self):
        lv = self.query_one("#menu", ListView)
        items = self.items()
        if not getattr(self, "_built", False):
            for n, it in enumerate(items):
                if it == "-":
                    lv.append(ListItem(Label("─" * 40, classes="sep"), disabled=True, id=f"sep{n}"))
                else:
                    key, label, val = it
                    lv.append(ListItem(Label(self._fmt(label, val), id=f"l_{key}"), id=f"m_{key}"))
            self._built = True
        else:
            for it in items:
                if it != "-":
                    key, label, val = it
                    self.query_one(f"#l_{key}", Label).update(self._fmt(label, val))
        probs = [p for p in self.cfg.problems() if not (self.dry and "UEFI" in p)]
        self.query_one("#problems", Static).update(
            "[b]Before installing:[/]\n" + "\n".join(f" • {p}" for p in probs) if probs else "[green]Ready to install.[/]")
        try:
            (WORK / "config.json").write_text(json.dumps({k: v for k, v in self.cfg.__dict__.items()
                                                          if "password" not in k}))
        except OSError:
            pass

    @on(ListView.Highlighted)
    def highlighted(self, ev):
        if ev.item and ev.item.id:
            self.query_one("#help", Static).update(HELP.get(ev.item.id[2:], ""))

    @on(ListView.Selected)
    def selected(self, ev):
        if ev.item and ev.item.id:
            getattr(self, "edit_" + ev.item.id[2:])()

    def choose(self, title, options, attr, current=None, filterable=False, after=None):
        def done(v):
            if v is not None:
                setattr(self.cfg, attr, v)
                if after:
                    after(v)
            self.refresh_menu()
        self.push_screen(Choice(title, options, current if current is not None else getattr(self.cfg, attr),
                                filterable), done)

    # ------------------------------------------------------- editors
    def edit_locale(self):
        self.choose("Language", [(l, l) for l in LOCALES], "locale", filterable=True)

    def edit_keymap(self):
        def apply(v):
            subprocess.run(["loadkeys", v], capture_output=True)
        self.choose("Keyboard layout", [(k, k) for k in KEYMAPS], "keymap", filterable=True, after=apply)

    def edit_timezone(self):
        self.choose("Time zone", [(z, z) for z in timezones()], "timezone", filterable=True)

    def edit_mirror(self):
        countries = ["", "United States", "Canada", "Brazil", "United Kingdom", "Germany", "France", "Netherlands",
                     "Sweden", "Poland", "Spain", "Italy", "Portugal", "Japan", "South Korea", "Australia", "India",
                     "Singapore", "South Africa"]
        self.choose("Mirror region", [(c, c or "Worldwide (fastest)") for c in countries], "mirror_country",
                    filterable=True)

    def edit_disk(self):
        disks = backend.list_disks(with_size=True)
        need = self.cfg.min_disk_gb()
        sizes = {p: gb for p, _l, gb in disks}
        opts = [(p, lbl + ("" if gb >= need else f"   ⚠ too small, needs {need} GB")) for p, lbl, gb in disks]
        opts.append(("manual", "Manual — I mounted the target at /mnt myself"))

        def after(v):
            self.cfg.disk_gb = sizes.get(v, 0)
        self.choose(f"Install to which disk?  (it will be erased · G-OS needs {need} GB+)", opts, "disk", after=after)

    def edit_filesystem(self):
        self.choose("Filesystem", [("btrfs", "btrfs (compression, subvolumes)"), ("ext4", "ext4")], "filesystem")

    def edit_encrypt(self):
        def done(v):
            if v is None:
                return
            self.cfg.encrypt = bool(v.get("password"))
            self.cfg.encrypt_password = v.get("password", "")
            self.refresh_menu()
        self.push_screen(Ask("Disk encryption — leave empty to disable",
                             [("password", "Passphrase", "", True), ("password2", "Repeat passphrase", "", True)]), done)

    def edit_swap(self):
        self.choose("Swap", [("zram", "zram (compressed RAM swap)"), ("none", "No swap")], "swap")

    def edit_bootloader(self):
        self.choose("Bootloader", [("systemd-boot", "systemd-boot (UEFI)"), ("grub", "GRUB (UEFI or BIOS)")],
                    "bootloader")

    def edit_kernel(self):
        self.choose("Kernel", [("linux-gos", "linux-gos — G-OS kernel: zen patches, 1000 Hz, ntsync, BBR (recommended)"),
                               ("linux", "linux — stock Arch kernel"),
                               ("linux-zen", "linux-zen"), ("linux-lts", "linux-lts — long-term support")], "kernel")

    def edit_hostname(self):
        def done(v):
            if v:
                self.cfg.hostname = v["hostname"].strip()
                self.refresh_menu()
        self.push_screen(Ask("Hostname", [("hostname", "Computer name", self.cfg.hostname, False)]), done)

    def edit_user(self):
        def done(v):
            if v:
                self.cfg.username = v["username"].strip().lower()
                if v["password"]:
                    self.cfg.password = v["password"]
                self.refresh_menu()
        self.push_screen(Ask("Your account", [("username", "User name", self.cfg.username, False),
                                              ("password", "Password", "", True),
                                              ("password2", "Repeat password", "", True)]), done)

    def edit_root(self):
        def done(v):
            if v is not None:
                self.cfg.root_password = v["password"]
                self.refresh_menu()
        self.push_screen(Ask("Root password (empty = locked)", [("password", "Password", "", True),
                                                               ("password2", "Repeat", "", True)]), done)

    def edit_terminal(self):
        self.choose("Terminal emulator", [("kitty", "kitty — GPU accelerated, feature rich"),
                                          ("foot", "foot — minimal, fast, Wayland native")], "terminal")

    def _gui(self, cmd, what):
        if not os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY"):
            self.notify(f"The {what} needs the graphical live session (run installgos from a terminal window).",
                        severity="warning", timeout=8)
            return
        self.notify(f"Opening the {what}… close its window to come back here.")

        def go():
            # the editor runs as the live user so it attaches to their Wayland session
            user = os.environ.get("SUDO_USER")
            env = {k: os.environ[k] for k in ("WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DISPLAY") if k in os.environ}
            full = cmd
            if user and os.geteuid() == 0:
                full = ["sudo", "-u", user, "env", *[f"{k}={v}" for k, v in env.items()], *cmd]
            subprocess.run(full, capture_output=True)
            self.call_from_thread(self.refresh_menu)
        self.run_worker(go, thread=True)

    def edit_niri(self):
        st = Path(self.cfg.niri_state)
        st.parent.mkdir(parents=True, exist_ok=True)
        if not st.exists():
            st.write_text(json.dumps(niri_model.default_config(self.cfg.terminal), indent=2))
        os.chmod(st.parent, 0o777)
        os.chmod(st, 0o666)
        self._gui(["gos-niri-editor", "--state", str(st), "--output", str(WORK / "config.kdl"),
                   "--terminal", self.cfg.terminal], "Niri desktop editor")

    def edit_waybar(self):
        st = Path(self.cfg.waybar_state)
        st.parent.mkdir(parents=True, exist_ok=True)
        if not st.exists():
            st.write_text(json.dumps(waybar_model.default_config(), indent=2))
        os.chmod(st, 0o666)
        self._gui(["gos-waybar-settings", "--state", str(st), "--output", str(WORK / "waybar"), "--no-reload"],
                  "Waybar settings")

    def edit_apps(self):
        def done(v):
            if v is not None:
                self.cfg.apps = v
                self.refresh_menu()
        self.push_screen(Multi("Applications", [(k, f"{v[0]} — {v[3]}") for k, v in APPS.items()], self.cfg.apps), done)

    def edit_pkg_mode(self):
        self.choose("Package mode", [("binary", "Binary — pacman + paru (fast)"),
                                     ("source", "Source — gemerge compiles Arch PKGBUILDs with your flags")], "pkg_mode")

    def edit_bedrock(self):
        def done(v):
            if v is None:
                return
            self.cfg.bedrock = v != "off"
            if v != "off":
                self.cfg.ubuntu_release = v
            self.refresh_menu()
        self.push_screen(Choice("Bedrock strata", [("noble", "Arch + Ubuntu 24.04 LTS (noble)"),
                                                   ("resolute", "Arch + Ubuntu 26.04 LTS (resolute)"),
                                                   ("jammy", "Arch + Ubuntu 22.04 LTS (jammy)"),
                                                   ("off", "Arch only (no Bedrock)")],
                                self.cfg.ubuntu_release if self.cfg.bedrock else "off"), done)

    def edit_gpu(self):
        gpu, _ = backend.detect_vendor()
        self.choose("Graphics driver", [("auto", f"Automatic (detected: {gpu})"), ("amd", "AMD (mesa, RADV)"),
                                        ("intel", "Intel (mesa, ANV)"), ("nvidia", "NVIDIA (open kernel modules)"),
                                        ("generic", "Generic (mesa only, VMs)")], "gpu")

    def edit_install(self):
        self.action_install()

    def edit_quit(self):
        self.action_quit_installer()

    def action_quit_installer(self):
        self.exit(0)

    def action_install(self):
        probs = self.cfg.problems()
        if probs and not self.dry:
            self.notify("\n".join(probs), title="Not ready yet", severity="warning", timeout=6)
            return
        c = self.cfg
        repo, aur = c.packages(*backend.detect_vendor())
        body = (f"[b red]All data on {c.disk} will be erased.[/]\n\n" if c.disk not in ("manual", "") else "") + \
            f"Disk: {c.disk or '(dry run)'}  ·  {c.filesystem}{' + LUKS2' if c.encrypt else ''}  ·  {c.bootloader}  ·  {c.kernel}\n" \
            f"User: {c.username}@{c.hostname}  ·  {c.locale}  ·  {c.keymap}  ·  {c.timezone}\n" \
            f"Desktop: Niri + Waybar  ·  terminal: {c.terminal}  ·  packages: {c.pkg_mode}\n" \
            f"Bedrock: {'arch + ubuntu ' + c.ubuntu_release if c.bedrock else 'off'}\n\n" \
            f"[dim]{len(repo)} repository packages, {len(aur)} AUR packages:\n{', '.join(aur)}[/]"

        def go(ok):
            if ok:
                self.push_screen(InstallScreen(self.cfg, self.dry))
        self.push_screen(Confirm("Ready to install G-OS", body), go)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gos-installer")
    ap.add_argument("--dry-run", action="store_true", help="only print what would be done")
    a = ap.parse_args(argv)
    if not a.dry_run and os.geteuid() != 0:
        launcher = shutil.which("gos-installer")
        cmd = [launcher] if launcher else [sys.executable, "-m", "gos.installer.tui"]
        os.execvp("sudo", ["sudo", "--preserve-env=WAYLAND_DISPLAY,XDG_RUNTIME_DIR,DISPLAY,PYTHONPATH,TERM",
                           *cmd, *sys.argv[1:]])
    Installer(dry=a.dry_run).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
