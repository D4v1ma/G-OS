"""gos-settings — the G-OS system settings application.

Everything privileged goes through pkexec (a polkit agent runs in the niri session),
long-running jobs (updates, strata fetches) open in the user's terminal so the
output and any prompts stay visible.
"""
import argparse
import os
import platform
import re
import shlex
import socket
import subprocess
import sys
import threading
from pathlib import Path

from .. import __version__
from ..common import config_home, gos_state_dir, have, load_json, run, save_json, write_atomic
from ..niri import model as niri_model

SYS_CONF = Path("/etc/gos/gos.conf")


def read_sysconf() -> dict:
    out = {"TERMINAL": "kitty", "PKG_MODE": "binary", "AUR_HELPER": "paru"}
    try:
        for line in SYS_CONF.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"')
    except OSError:
        pass
    return out


def terminal_cmd(command: str) -> list:
    term = os.environ.get("TERMINAL") or read_sysconf().get("TERMINAL", "kitty")
    wrapped = f"{command}; echo; read -rp 'Done — press Enter to close '"
    if term == "foot":
        return ["foot", "-a", "org.gos.Task", "sh", "-c", wrapped]
    return ["kitty", "--class", "org.gos.Task", "sh", "-c", wrapped]


def spawn(cmd):
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except FileNotFoundError:
        return False


def build_gui(args):
    from gi.repository import Adw, GLib, Gtk

    from .. import gtkui as ui

    def bg(fn, done):
        """Run fn() in a thread, deliver its result to done() on the GTK main loop."""
        def worker():
            res = fn()
            GLib.idle_add(lambda: (done(res), False)[1])
        threading.Thread(target=worker, daemon=True).start()

    class Settings(ui.SidebarWindow):
        def __init__(self, app):
            super().__init__(app, "G-OS Settings", 1120, 780)
            self.side_header.set_title_widget(Adw.WindowTitle(title="Settings", subtitle="G-OS"))
            pages = [
                ("about", "About G-OS", "help-about-symbolic", self.about_page),
                ("network", "Wi-Fi & Network", "network-wireless-symbolic", self.network_page),
                ("bluetooth", "Bluetooth", "bluetooth-symbolic", self.bluetooth_page),
                ("sound", "Sound", "audio-volume-high-symbolic", self.sound_page),
                ("displays", "Displays", "video-display-symbolic", self.displays_page),
                ("appearance", "Appearance", "applications-graphics-symbolic", self.appearance_page),
                ("desktop", "Desktop (Niri)", "view-grid-symbolic", self.desktop_page),
                ("panel", "Panel (Waybar)", "view-continuous-symbolic", self.panel_page),
                ("terminal", "Terminal", "utilities-terminal-symbolic", self.terminal_page),
                ("apps", "Default apps", "applications-other-symbolic", self.apps_page),
                ("region", "Region & time", "preferences-system-time-symbolic", self.region_page),
                ("power", "Power", "battery-symbolic", self.power_page),
                ("gaming", "Gaming", "input-gaming-symbolic", self.gaming_page),
                ("updates", "Software & updates", "system-software-update-symbolic", self.updates_page),
                ("bedrock", "Bedrock strata", "drive-multidisk-symbolic", self.bedrock_page),
                ("users", "Users", "system-users-symbolic", self.users_page),
            ]
            for name, title, icon, fn in pages:
                try:
                    widget = fn()
                except Exception as e:  # keep the app usable even if one page breaks
                    widget = Adw.StatusPage(title=title, description=f"This page failed to load: {e}",
                                            icon_name="dialog-error-symbolic")
                self.add_page(name, title, icon, widget)

        def note(self, text):
            ui.toast(self.toasts, text)

        def priv(self, cmd, ok_msg=None, after=None):
            """Run a command through pkexec in the background."""
            def go():
                return run(["pkexec", *cmd])

            def done(r):
                if r.returncode == 0:
                    if ok_msg:
                        self.note(ok_msg)
                    if after:
                        after()
                else:
                    self.note("Failed: " + (r.stderr or r.stdout or "cancelled").strip().splitlines()[-1][:120])
            bg(go, done)

        def in_terminal(self, command):
            if not spawn(terminal_cmd(command)):
                self.note("Could not open a terminal")

        def button_row(self, title, subtitle, label, cb, suggested=False):
            row = Adw.ActionRow(title=title, use_markup=False)
            if subtitle:
                row.set_subtitle(GLib.markup_escape_text(subtitle))
            b = Gtk.Button(label=label, valign=Gtk.Align.CENTER,
                           css_classes=["suggested-action"] if suggested else [])
            b.connect("clicked", lambda *_: cb())
            row.add_suffix(b)
            row.set_activatable_widget(b)
            return row

        def info_row(self, title, value):
            row = Adw.ActionRow(title=title, use_markup=False)
            lbl = Gtk.Label(label=value, selectable=True, css_classes=["dim-label"], xalign=1,
                            ellipsize=3, max_width_chars=48)  # 3 = Pango.EllipsizeMode.END
            row.add_suffix(lbl)
            return row

        # ---------------------------------------------------------- about
        def about_page(self):
            hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=12, margin_bottom=12)
            hero.append(ui.logo_image(128))
            hero.append(Gtk.Label(label="G-OS", css_classes=["gos-hero"]))
            hero.append(Gtk.Label(label=f"Version {__version__} · Bedrock (Arch + Ubuntu) · Niri",
                                  css_classes=["dim-label"]))
            mem = ""
            try:
                kb = int(re.search(r"MemTotal:\s+(\d+)", Path("/proc/meminfo").read_text()).group(1))
                mem = f"{kb / 1048576:.1f} GiB"
            except (OSError, AttributeError):
                pass
            cpu = ""
            try:
                cpu = re.search(r"model name\s*:\s*(.+)", Path("/proc/cpuinfo").read_text()).group(1)
            except (OSError, AttributeError):
                cpu = platform.processor()
            gpu = run(["sh", "-c", "lspci 2>/dev/null | grep -Ei 'vga|3d|display' | head -1 | cut -d: -f3"]).stdout.strip()
            g = ui.group("This computer", None,
                         self.info_row("Device name", socket.gethostname()),
                         self.info_row("Processor", cpu or "unknown"),
                         self.info_row("Memory", mem or "unknown"),
                         self.info_row("Graphics", gpu or "unknown"),
                         self.info_row("Kernel", platform.release()),
                         self.info_row("Package mode", read_sysconf().get("PKG_MODE", "binary")))
            if Path("/bedrock").exists():
                strata = run(["brl", "list"]).stdout.split()
                g.add(self.info_row("Bedrock strata", ", ".join(strata) or "—"))
            g.add(self.button_row("Rename this computer", "Changes the hostname", "Rename…", self.rename_host))
            pg = Adw.PreferencesPage()
            hg = Adw.PreferencesGroup()
            hg.add(hero)
            pg.add(hg)
            pg.add(g)
            return pg

        def rename_host(self):
            self.ask_text("Rename computer", "New hostname", socket.gethostname(),
                          lambda v: self.priv(["hostnamectl", "set-hostname", v], "Hostname changed")
                          if re.fullmatch(r"[A-Za-z0-9-]{1,63}", v) else self.note("Invalid hostname"))

        def ask_text(self, heading, label, initial, cb, password=False):
            dlg = Adw.MessageDialog(transient_for=self, heading=heading)
            entry = Gtk.PasswordEntry(show_peek_icon=True) if password else Gtk.Entry(text=initial)
            entry.set_hexpand(True)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            box.append(Gtk.Label(label=label, xalign=0))
            box.append(entry)
            dlg.set_extra_child(box)
            dlg.add_response("cancel", "Cancel")
            dlg.add_response("ok", "OK")
            dlg.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
            dlg.connect("response", lambda _d, r: cb(entry.get_text()) if r == "ok" else None)
            dlg.present()

        # --------------------------------------------------------- network
        def network_page(self):
            pg = Adw.PreferencesPage()
            radio = run(["nmcli", "radio", "wifi"]).stdout.strip() == "enabled"
            top = ui.group("Wi-Fi")
            sw = Adw.SwitchRow(title="Wi-Fi", active=radio)
            sw.connect("notify::active", lambda r, _p: run(["nmcli", "radio", "wifi", "on" if r.get_active() else "off"]))
            top.add(sw)
            pg.add(top)
            self.wifi_group = ui.group("Networks", "Click a network to connect")
            refresh = Gtk.Button(icon_name="view-refresh-symbolic", css_classes=["flat"], tooltip_text="Scan")
            refresh.connect("clicked", lambda *_: self.scan_wifi())
            self.wifi_group.set_header_suffix(refresh)
            pg.add(self.wifi_group)
            self.wifi_rows = []
            conns = ui.group("Saved & wired connections")
            for line in run(["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show"]).stdout.splitlines():
                parts = line.split(":")
                if len(parts) >= 3 and parts[1] != "loopback":
                    row = Adw.ActionRow(title=GLib.markup_escape_text(parts[0]),
                                        subtitle=GLib.markup_escape_text(
                                            parts[1].replace("802-11-wireless", "Wi-Fi").replace("802-3-ethernet", "Ethernet")
                                            + (f" · active on {parts[2]}" if parts[2] else "")))
                    row.add_suffix(ui.icon_button("user-trash-symbolic", "Forget",
                                                  lambda n=parts[0]: (run(["nmcli", "connection", "delete", n]),
                                                                      self.note(f"Forgot {n}"))))
                    conns.add(row)
            conns.add(self.button_row("Advanced network settings", "VPNs, static IPs, hotspots",
                                      "Open", lambda: spawn(["nm-connection-editor"]) or self.note("nm-connection-editor not installed")))
            pg.add(conns)
            GLib.idle_add(lambda: (self.scan_wifi(), False)[1])
            return pg

        def scan_wifi(self):
            def go():
                return run(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "auto"])

            def done(r):
                for row in self.wifi_rows:
                    self.wifi_group.remove(row)
                self.wifi_rows = []
                seen = set()
                for line in r.stdout.splitlines():
                    parts = re.split(r"(?<!\\):", line)
                    if len(parts) < 4:
                        continue
                    inuse, ssid, sig, sec = parts[0], parts[1].replace("\\:", ":"), parts[2], parts[3]
                    if not ssid or ssid in seen:
                        continue
                    seen.add(ssid)
                    icon = "network-wireless-signal-" + ("excellent" if int(sig or 0) > 75 else "good" if int(sig or 0) > 50
                                                          else "ok" if int(sig or 0) > 25 else "weak") + "-symbolic"
                    row = Adw.ActionRow(title=GLib.markup_escape_text(ssid),
                                        subtitle=("Connected · " if inuse == "*" else "") + (sec or "Open") + f" · {sig}%",
                                        activatable=inuse != "*")
                    row.add_prefix(Gtk.Image(icon_name=icon))
                    row.connect("activated", lambda _r, s=ssid, secure=bool(sec and sec != "--"): self.connect_wifi(s, secure))
                    self.wifi_group.add(row)
                    self.wifi_rows.append(row)
                if not self.wifi_rows:
                    row = Adw.ActionRow(title="No networks found")
                    self.wifi_group.add(row)
                    self.wifi_rows.append(row)
            bg(go, done)

        def connect_wifi(self, ssid, secure):
            def do(pw=None):
                cmd = ["nmcli", "device", "wifi", "connect", ssid] + (["password", pw] if pw else [])
                bg(lambda: run(cmd), lambda r: (self.note("Connected to " + ssid) if r.returncode == 0
                                                else self.note("Could not connect: " + (r.stderr or r.stdout).strip()[:100]),
                                                self.scan_wifi()))
            known = ssid in run(["nmcli", "-t", "-f", "NAME", "connection", "show"]).stdout.splitlines()
            if secure and not known:
                self.ask_text(f"Connect to {ssid}", "Password", "", do, password=True)
            else:
                do()

        # -------------------------------------------------------- bluetooth
        def bluetooth_page(self):
            pg = Adw.PreferencesPage()
            show = run(["bluetoothctl", "show"]).stdout
            g = ui.group("Bluetooth")
            if not show.strip():
                g.add(Adw.ActionRow(title="No Bluetooth adapter found",
                                    subtitle="Is bluetooth.service running?"))
                pg.add(g)
                return pg
            powered = "Powered: yes" in show
            sw = Adw.SwitchRow(title="Bluetooth", active=powered)
            sw.connect("notify::active", lambda r, _p: run(["bluetoothctl", "power", "on" if r.get_active() else "off"]))
            g.add(sw)
            g.add(self.button_row("Pair a new device", "Opens the Bluetooth manager to scan and pair",
                                  "Open", lambda: spawn(["blueman-manager"]) or self.note("blueman not installed")))
            pg.add(g)
            dev = ui.group("Paired devices")
            for line in run(["bluetoothctl", "devices", "Paired"]).stdout.splitlines():
                m = re.match(r"Device (\S+) (.+)", line)
                if not m:
                    continue
                mac, name = m.groups()
                connected = "Connected: yes" in run(["bluetoothctl", "info", mac]).stdout
                row = Adw.ActionRow(title=GLib.markup_escape_text(name),
                                    subtitle="Connected" if connected else "Not connected")
                b = Gtk.Button(label="Disconnect" if connected else "Connect", valign=Gtk.Align.CENTER)
                b.connect("clicked", lambda _b, mac=mac, c=connected: bg(
                    lambda: run(["bluetoothctl", "disconnect" if c else "connect", mac]),
                    lambda r: self.note(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "Done")))
                row.add_suffix(b)
                dev.add(row)
            pg.add(dev)
            return pg

        # ------------------------------------------------------------ sound
        def sound_page(self):
            pg = Adw.PreferencesPage()

            def vol(target):
                m = re.search(r"Volume: ([\d.]+)( \[MUTED\])?", run(["wpctl", "get-volume", target]).stdout)
                return (float(m.group(1)), bool(m.group(2))) if m else (0.5, False)

            for target, title in (("@DEFAULT_AUDIO_SINK@", "Output"), ("@DEFAULT_AUDIO_SOURCE@", "Input (microphone)")):
                g = ui.group(title)
                v, muted = vol(target)
                row = Adw.ActionRow(title="Volume")
                scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1.5, 0.01)
                scale.set_value(v)
                scale.set_hexpand(True)
                scale.set_size_request(260, -1)
                scale.add_mark(1.0, Gtk.PositionType.BOTTOM, None)
                scale.connect("value-changed", lambda s, t=target: run(["wpctl", "set-volume", t, f"{s.get_value():.2f}"]))
                row.add_suffix(scale)
                g.add(row)
                mute = Adw.SwitchRow(title="Mute", active=muted)
                mute.connect("notify::active", lambda r, _p, t=target: run(["wpctl", "set-mute", t, "1" if r.get_active() else "0"]))
                g.add(mute)
                pg.add(g)
            devs = ui.group("Devices")
            devs.add(self.button_row("Choose output / input devices", "Per-app volume, profiles and ports",
                                     "Open mixer", lambda: spawn(["pavucontrol"]) or self.note("pavucontrol not installed")))
            pg.add(devs)
            return pg

        # --------------------------------------------------------- displays
        def displays_page(self):
            import json
            pg = Adw.PreferencesPage()
            g = ui.group("Connected displays", "Changes here apply immediately; use the Niri editor to keep them")
            try:
                outs = json.loads(run(["niri", "msg", "--json", "outputs"]).stdout or "{}")
            except ValueError:
                outs = {}
            if not outs:
                g.add(Adw.ActionRow(title="No displays reported", subtitle="Run G-OS Settings inside the niri session"))
            for name, o in outs.items():
                logical = o.get("logical") or {}
                exp = Adw.ExpanderRow(title=GLib.markup_escape_text(f"{name} — {o.get('make', '')} {o.get('model', '')}".strip()),
                                      subtitle=f"{logical.get('width', '?')}×{logical.get('height', '?')} logical · scale {logical.get('scale', 1)}")
                adj = Gtk.Adjustment(lower=0.5, upper=4, step_increment=0.25, value=float(logical.get("scale", 1)))
                sc = Adw.SpinRow(title="Scale", adjustment=adj, digits=2)
                sc.connect("notify::value", lambda r, _p, n=name: run(["niri", "msg", "output", n, "scale", f"{r.get_value():.2f}"]))
                exp.add_row(sc)
                modes = o.get("modes", [])
                labels = [f"{m['width']}×{m['height']} @ {m['refresh_rate'] / 1000:.2f} Hz" for m in modes]
                if labels:
                    cr = Adw.ComboRow(title="Resolution", model=Gtk.StringList.new(labels))
                    if o.get("current_mode") is not None:
                        cr.set_selected(o["current_mode"])
                    cr.connect("notify::selected", lambda r, _p, n=name, ms=modes: run(
                        ["niri", "msg", "output", n, "mode",
                         f"{ms[r.get_selected()]['width']}x{ms[r.get_selected()]['height']}@{ms[r.get_selected()]['refresh_rate'] / 1000:.3f}"]))
                    exp.add_row(cr)
                tr = ["normal", "90", "180", "270"]
                trow = Adw.ComboRow(title="Rotation", model=Gtk.StringList.new(["Normal", "90°", "180°", "270°"]))
                trow.connect("notify::selected", lambda r, _p, n=name: run(["niri", "msg", "output", n, "transform", tr[r.get_selected()]]))
                exp.add_row(trow)
                g.add(exp)
            pg.add(g)
            keep = ui.group(None, None, self.button_row("Save display layout permanently",
                                                        "Opens the Displays page of the Niri editor", "Open",
                                                        lambda: spawn(["gos-niri-editor", "--page", "displays"])))
            pg.add(keep)
            return pg

        # ------------------------------------------------------- appearance
        def appearance_page(self):
            pg = Adw.PreferencesPage()
            prefs = load_json(gos_state_dir() / "settings.json", {})
            g = ui.group("Style")
            scheme = run(["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"]).stdout.strip().strip("'")
            schemes = ["prefer-dark", "default", "prefer-light"]
            cr = Adw.ComboRow(title="Colour scheme", model=Gtk.StringList.new(["Dark", "System default", "Light"]))
            cr.set_selected(schemes.index(scheme) if scheme in schemes else 0)
            cr.connect("notify::selected", lambda r, _p: run(["gsettings", "set", "org.gnome.desktop.interface",
                                                               "color-scheme", schemes[r.get_selected()]]))
            g.add(cr)
            for key, title in (("gtk-theme", "GTK theme"), ("icon-theme", "Icon theme"), ("font-name", "Interface font"),
                               ("cursor-theme", "Cursor theme")):
                cur = run(["gsettings", "get", "org.gnome.desktop.interface", key]).stdout.strip().strip("'")
                row = Adw.EntryRow(title=title, text=cur, show_apply_button=True, use_markup=False)
                row.connect("apply", lambda r, k=key: (run(["gsettings", "set", "org.gnome.desktop.interface", k, r.get_text()]),
                                                       self.note("Applied")))
                g.add(row)
            pg.add(g)

            wg = ui.group("Wallpaper", "Images in /usr/share/gos/wallpapers and ~/Pictures/Wallpapers")
            flow = Gtk.FlowBox(max_children_per_line=4, min_children_per_line=2, selection_mode=Gtk.SelectionMode.NONE,
                               row_spacing=10, column_spacing=10, homogeneous=True)
            files = []
            for d in (Path("/usr/share/gos/wallpapers"), Path("/usr/share/gos"), Path.home() / "Pictures" / "Wallpapers"):
                if d.is_dir():
                    files += sorted(p for p in d.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
                                    and "live" not in p.name)
            for f in files[:40]:
                pic = Gtk.Picture.new_for_filename(str(f))
                pic.set_content_fit(Gtk.ContentFit.COVER)
                pic.set_size_request(180, 100)
                btn = Gtk.Button(child=pic, css_classes=["card"], tooltip_text=f.name)
                btn.connect("clicked", lambda _b, p=f: self.set_wallpaper(str(p)))
                flow.append(btn)
            wg.add(flow)
            pick = self.button_row("Choose another image…", prefs.get("wallpaper", ""), "Browse", self.pick_wallpaper)
            wg.add(pick)
            pg.add(wg)
            return pg

        def pick_wallpaper(self):
            dlg = Gtk.FileDialog(title="Choose a wallpaper")
            f = Gtk.FileFilter()
            f.add_mime_type("image/*")
            dlg.set_default_filter(f)
            dlg.open(self, None, lambda d, res: self.set_wallpaper(d.open_finish(res).get_path()))

        def set_wallpaper(self, path):
            state = gos_state_dir() / "niri.json"
            cfg = niri_model.merge_defaults(load_json(state, None) or niri_model.default_config(read_sysconf()["TERMINAL"]))
            cfg["startup"] = [c for c in cfg["startup"] if not (c and c[0] == "swaybg")]
            cfg["startup"].append(["swaybg", "-m", "fill", "-i", path])
            save_json(state, cfg)
            write_atomic(config_home() / "niri" / "config.kdl", niri_model.render(cfg))
            prefs = load_json(gos_state_dir() / "settings.json", {})
            prefs["wallpaper"] = path
            save_json(gos_state_dir() / "settings.json", prefs)
            run(["pkill", "-x", "swaybg"])
            spawn(["swaybg", "-m", "fill", "-i", path])
            self.note("Wallpaper changed")

        # ----------------------------------------------- desktop & panel
        def desktop_page(self):
            g = ui.group("Niri compositor", "Scrollable tiling: windows are columns on an infinite strip")
            for page, title, sub in (("appearance", "Window look", "Gaps, focus ring, borders, shadows, corners"),
                                     ("layout", "Layout", "Column widths, centering, struts"),
                                     ("binds", "Keyboard shortcuts", "Record and edit every keybinding"),
                                     ("input", "Keyboard, mouse & touchpad", "Layouts, repeat rate, tap-to-click"),
                                     ("startup", "Startup apps", "Programs launched with the desktop"),
                                     ("rules", "Window rules", "Floating / opacity per application")):
                g.add(self.button_row(title, sub, "Edit", lambda p=page: spawn(["gos-niri-editor", "--page", p])))
            return ui.page("Desktop", "view-grid-symbolic", g)

        def panel_page(self):
            g = ui.group("Waybar", "The top panel has its own visual settings app")
            g.add(self.button_row("Panel look", "Position, colours, floating style, fonts", "Open",
                                  lambda: spawn(["gos-waybar-settings", "--page", "look"]), True))
            g.add(self.button_row("Panel modules", "Add, remove and arrange widgets", "Open",
                                  lambda: spawn(["gos-waybar-settings", "--page", "modules"])))
            g.add(self.button_row("Restart panel", None, "Restart",
                                  lambda: (run(["pkill", "-x", "waybar"]), spawn(["waybar"]))))
            return ui.page("Panel", "view-continuous-symbolic", g)

        # --------------------------------------------------------- terminal
        def terminal_page(self):
            prefs = load_json(gos_state_dir() / "settings.json", {})
            prefs.setdefault("greeting", True)
            g = ui.group("Terminal")
            cur = read_sysconf().get("TERMINAL", "kitty")
            opts = [t for t in ("kitty", "foot") if have(t)] or [cur]
            cr = Adw.ComboRow(title="Default terminal", model=Gtk.StringList.new(opts))
            if cur in opts:
                cr.set_selected(opts.index(cur))

            def set_term(r, _p):
                t = opts[r.get_selected()]
                self.priv(["gos-sysconf", "TERMINAL", t], f"Default terminal: {t}")
                state = gos_state_dir() / "niri.json"
                cfg = niri_model.merge_defaults(load_json(state, None) or niri_model.default_config(t))
                cfg["terminal"] = t
                save_json(state, cfg)
                write_atomic(config_home() / "niri" / "config.kdl", niri_model.render(cfg))
            cr.connect("notify::selected", set_term)
            g.add(cr)

            def save_greet(r, _p):
                prefs["greeting"] = r.get_active()
                save_json(gos_state_dir() / "settings.json", prefs)
                flag = gos_state_dir() / "no-greeting"
                if r.get_active():
                    flag.unlink(missing_ok=True)
                else:
                    flag.touch()
            sw = Adw.SwitchRow(title="Show the G logo when a terminal opens", active=prefs["greeting"])
            sw.connect("notify::active", save_greet)
            g.add(sw)
            g.add(self.button_row("Preview greeting", None, "Open terminal",
                                  lambda: spawn(terminal_cmd("gos-greet"))))
            return ui.page("Terminal", "utilities-terminal-symbolic", g)

        # ----------------------------------------------------- default apps
        def apps_page(self):
            g = ui.group("Default applications")
            cats = [("Web browser", ["x-scheme-handler/http", "x-scheme-handler/https", "text/html"],
                     ["zen.desktop", "zen-browser.desktop"]),
                    ("File manager", ["inode/directory"], ["org.kde.dolphin.desktop"]),
                    ("Video player", ["video/mp4", "video/x-matroska", "video/webm"], ["mpv.desktop", "vlc.desktop"]),
                    ("Music", ["audio/mpeg", "audio/flac", "audio/ogg"], ["mpv.desktop", "vlc.desktop"]),
                    ("Text editor", ["text/plain"], ["nvim.desktop", "lazyvim.desktop"])]
            appdirs = [Path("/usr/share/applications"), Path.home() / ".local/share/applications"]
            available = {p.name for d in appdirs if d.is_dir() for p in d.glob("*.desktop")}
            for title, mimes, prefs in cats:
                cur = run(["xdg-mime", "query", "default", mimes[0]]).stdout.strip()
                choices = sorted({c for c in prefs if c in available} | ({cur} if cur else set()))
                if not choices:
                    continue
                cr = Adw.ComboRow(title=title, model=Gtk.StringList.new([c.removesuffix(".desktop") for c in choices]))
                if cur in choices:
                    cr.set_selected(choices.index(cur))
                cr.connect("notify::selected", lambda r, _p, ms=mimes, ch=choices: [
                    run(["xdg-mime", "default", ch[r.get_selected()], m]) for m in ms])
                g.add(cr)
            return ui.page("Default apps", "applications-other-symbolic", g)

        # ------------------------------------------------- region & time
        def region_page(self):
            pg = Adw.PreferencesPage()
            td = run(["timedatectl", "show"]).stdout
            tz = re.search(r"Timezone=(.+)", td)
            ntp = "NTP=yes" in td
            g = ui.group("Date & time")
            zones = run(["timedatectl", "list-timezones"]).stdout.split() or ["UTC"]
            cr = Adw.ComboRow(title="Time zone", model=Gtk.StringList.new(zones), enable_search=True)
            if tz and tz.group(1) in zones:
                cr.set_selected(zones.index(tz.group(1)))
            cr.connect("notify::selected", lambda r, _p: self.priv(["timedatectl", "set-timezone", zones[r.get_selected()]],
                                                                    "Time zone changed"))
            g.add(cr)
            sw = Adw.SwitchRow(title="Set time automatically", active=ntp)
            sw.connect("notify::active", lambda r, _p: self.priv(["timedatectl", "set-ntp", "true" if r.get_active() else "false"]))
            g.add(sw)
            pg.add(g)
            lg = ui.group("Language & keyboard")
            loc = re.search(r"LANG=(\S+)", run(["localectl", "status"]).stdout)
            locales = [l for l in run(["localectl", "list-locales"]).stdout.split() if l] or ["en_US.UTF-8"]
            lr = Adw.ComboRow(title="System language", model=Gtk.StringList.new(locales), enable_search=True)
            if loc and loc.group(1) in locales:
                lr.set_selected(locales.index(loc.group(1)))
            lr.connect("notify::selected", lambda r, _p: self.priv(["localectl", "set-locale", f"LANG={locales[r.get_selected()]}"],
                                                                    "Language changes after you log in again"))
            lg.add(lr)
            lg.add(self.button_row("Add languages", "Generate more locales in /etc/locale.gen", "Edit",
                                   lambda: self.in_terminal("sudoedit /etc/locale.gen && sudo locale-gen")))
            lg.add(self.button_row("Keyboard layout", "Configured in the desktop input settings", "Open",
                                   lambda: spawn(["gos-niri-editor", "--page", "input"])))
            pg.add(lg)
            return pg

        # ------------------------------------------------------------ power
        def power_page(self):
            pg = Adw.PreferencesPage()
            g = ui.group("Power mode")
            if have("powerprofilesctl"):
                cur = run(["powerprofilesctl", "get"]).stdout.strip()
                profiles = ["power-saver", "balanced", "performance"]
                cr = Adw.ComboRow(title="Profile", model=Gtk.StringList.new(["Power saver", "Balanced", "Performance"]))
                if cur in profiles:
                    cr.set_selected(profiles.index(cur))
                cr.connect("notify::selected", lambda r, _p: run(["powerprofilesctl", "set", profiles[r.get_selected()]]))
                g.add(cr)
            else:
                g.add(Adw.ActionRow(title="power-profiles-daemon is not installed"))
            bat = Path("/sys/class/power_supply/BAT0/capacity")
            if bat.exists():
                g.add(self.info_row("Battery", bat.read_text().strip() + "%"))
            pg.add(g)
            s = ui.group("Session")
            s.add(self.button_row("Lock screen", None, "Lock", lambda: spawn(["swaylock", "-f", "-c", "0b0614"])))
            s.add(self.button_row("Suspend", None, "Suspend", lambda: run(["systemctl", "suspend"])))
            s.add(self.button_row("Restart", None, "Restart", lambda: run(["systemctl", "reboot"])))
            s.add(self.button_row("Shut down", None, "Shut down", lambda: run(["systemctl", "poweroff"])))
            pg.add(s)
            return pg

        # ------------------------------------------------------------ gaming
        def gaming_page(self):
            pg = Adw.PreferencesPage()
            kern = platform.release()
            st = ui.group("Status")
            st.add(self.info_row("Kernel", kern + ("  ✓ G-OS kernel" if kern.endswith("-gos") else
                                                  "  (the G-OS kernel linux-gos is faster for games)")))
            st.add(self.info_row("Fast Wine/Proton sync (ntsync)", "available" if Path("/dev/ntsync").exists() else "not available"))
            gm = run(["gamemoded", "-s"])
            st.add(self.info_row("GameMode", "installed" + (" · active now" if "is active" in gm.stdout else "")
                                 if gm.returncode != 127 else "not installed"))
            if Path("/dev/dri").exists():
                vk = run(["sh", "-c", "vulkaninfo --summary 2>/dev/null | grep -m1 deviceName | cut -d= -f2"]).stdout.strip()
                st.add(self.info_row("Vulkan GPU", vk or "unknown (install vulkan-tools to see it)"))
            if os.environ.get("GOS_SOFTWARE_RENDERING"):
                st.add(Adw.ActionRow(title="⚠ No GPU acceleration",
                                     subtitle="The desktop is software-rendered (e.g. a VM without 3D). Games will be very slow."))
            pg.add(st)

            envd = config_home() / "environment.d"
            envf = envd / "gos-gaming.conf"
            cur = envf.read_text() if envf.exists() else ""
            g = ui.group("Every game", "Applies to games started after you log in again")

            def set_env(key, on):
                lines = [l for l in (envf.read_text().splitlines() if envf.exists() else []) if not l.startswith(key + "=")]
                if on:
                    lines.append(f"{key}=1")
                envd.mkdir(parents=True, exist_ok=True)
                envf.write_text("\n".join(lines) + ("\n" if lines else ""))
                self.note("Saved — log out and back in to apply")
            for key, title, sub in (("MANGOHUD", "MangoHud overlay", "FPS, frame times, CPU/GPU load (Right Shift + F12 hides it)"),
                                    ("PROTON_ENABLE_WAYLAND", "Proton native Wayland", "Experimental; can lower latency in some games"),
                                    ("PROTON_USE_NTSYNC", "Proton ntsync", "Use the kernel's fast NT synchronisation (Proton 10+)")):
                row = Adw.SwitchRow(title=title, subtitle=sub, active=f"{key}=1" in cur)
                row.connect("notify::active", lambda r, _p, k=key: set_env(k, r.get_active()))
                g.add(row)
            pg.add(g)

            steam = ui.group("Steam", "Per game: Properties → General → Launch options")
            opt = "gamemoderun mangohud %command%"
            row = Adw.ActionRow(title=opt, subtitle="Performance mode + overlay for one game")
            row.add_css_class("monospace")
            cp = Gtk.Button(icon_name="edit-copy-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Copy",
                            css_classes=["flat"])
            cp.connect("clicked", lambda *_: (self.get_clipboard().set(opt), self.note("Copied")))
            row.add_suffix(cp)
            steam.add(row)
            row2 = Adw.ActionRow(title="gamescope -f -- %command%", subtitle="Run a game in its own fullscreen micro-compositor")
            row2.add_css_class("monospace")
            steam.add(row2)
            pg.add(steam)

            more = ui.group("Extras")
            more.add(self.button_row("Proton-GE", "Community Proton build with extra game fixes (AUR)", "Install",
                                     lambda: self.in_terminal("paru -S --needed proton-ge-custom-bin")))
            more.add(self.button_row("Heroic Games Launcher", "Epic, GOG and Amazon games", "Install",
                                     lambda: self.in_terminal("paru -S --needed heroic-games-launcher-bin")))
            more.add(self.button_row("Performance power profile now", "Until you change it back in Power", "Apply",
                                     lambda: run(["powerprofilesctl", "set", "performance"]) and self.note("Performance mode on")))
            pg.add(more)
            return pg

        # -------------------------------------------------- software
        def updates_page(self):
            pg = Adw.PreferencesPage()
            conf = read_sysconf()
            g = ui.group("How packages are installed",
                         "Binary uses pacman/paru. Source compiles Arch PKGBUILDs locally with your "
                         "/etc/gos/make.conf flags, Gentoo-emerge style (see `gemerge --help`).")
            modes = ["binary", "source"]
            cr = Adw.ComboRow(title="Package mode", model=Gtk.StringList.new(["Binary (pacman / paru)",
                                                                              "Compile from source (gemerge)"]))
            cr.set_selected(modes.index(conf.get("PKG_MODE", "binary")) if conf.get("PKG_MODE") in modes else 0)
            cr.connect("notify::selected", lambda r, _p: self.priv(["gos-sysconf", "PKG_MODE", modes[r.get_selected()]],
                                                                    "Package mode saved"))
            g.add(cr)
            g.add(self.button_row("Compiler flags", "CFLAGS, MAKEFLAGS, LTO, per-package env (make.conf)", "Edit",
                                  lambda: self.in_terminal("sudoedit /etc/gos/make.conf")))
            pg.add(g)
            u = ui.group("Updates")
            self.upd_row = Adw.ActionRow(title="Checking for updates…")
            u.add(self.upd_row)
            u.add(self.button_row("Update everything", "Repo packages, AUR packages and Bedrock strata", "Update now",
                                  lambda: self.in_terminal("gpkg update"), True))
            u.add(self.button_row("Install a package", "Searches repos and the AUR", "Install…",
                                  lambda: self.ask_text("Install package", "Package name", "",
                                                        lambda p: self.in_terminal("gpkg install " + shlex.quote(p)))))
            u.add(self.button_row("Clean package cache", "Keeps the last 2 versions", "Clean",
                                  lambda: self.in_terminal("sudo paccache -rk2; paru -Sc --noconfirm")))
            pg.add(u)
            bg(lambda: run(["gpkg", "count-updates"]),
               lambda r: self.upd_row.set_title(f"{r.stdout.strip() or '0'} updates available"
                                                if r.returncode == 0 else "Could not check for updates"))
            return pg

        # -------------------------------------------------------- bedrock
        def bedrock_page(self):
            pg = Adw.PreferencesPage()
            if not Path("/bedrock").exists():
                st = Adw.StatusPage(icon_name="drive-multidisk-symbolic", title="Bedrock is not active yet",
                                    description="G-OS converts itself to Bedrock Linux on its first boot. "
                                                "If that was skipped you can run it now.")
                b = Gtk.Button(label="Convert to Bedrock now", halign=Gtk.Align.CENTER, css_classes=["pill", "suggested-action"])
                b.connect("clicked", lambda *_: self.in_terminal("sudo /usr/lib/gos/bedrock-setup hijack"))
                st.set_child(b)
                return st
            g = ui.group("Installed strata", "Each stratum is a full distro; their programs work side by side")
            enabled = run(["brl", "list", "-e"]).stdout.split()
            for s in run(["brl", "list", "-a"]).stdout.split() or enabled:
                row = Adw.ActionRow(title=s, subtitle="enabled" if s in enabled else "disabled")
                if s not in ("bedrock",) and s not in ("arch", "gos", "hijacked"):
                    b = Gtk.Button(label="Disable" if s in enabled else "Enable", valign=Gtk.Align.CENTER)
                    b.connect("clicked", lambda _b, s=s, e=s in enabled: self.priv(
                        ["brl", "disable" if e else "enable", s], "Done"))
                    row.add_suffix(b)
                g.add(row)
            pg.add(g)
            f = ui.group("Add a distribution")
            for distro, label in (("ubuntu", "Ubuntu"), ("debian", "Debian"), ("fedora", "Fedora"),
                                  ("void", "Void"), ("alpine", "Alpine"), ("gentoo", "Gentoo (real emerge)")):
                f.add(self.button_row(label, f"brl fetch {distro}", "Fetch",
                                      lambda d=distro: self.in_terminal(f"sudo brl fetch {d}")))
            pg.add(f)
            return pg

        # ------------------------------------------------------------ users
        def users_page(self):
            user = os.environ.get("USER") or Path.home().name
            g = ui.group("Your account", None,
                         self.info_row("User name", user),
                         self.info_row("Groups", run(["id", "-Gn"]).stdout.strip()))
            g.add(self.button_row("Change password", None, "Change…", lambda: self.in_terminal("passwd")))
            g.add(self.button_row("Add another user", None, "Add…", lambda: self.ask_text(
                "Add user", "User name (lowercase)", "",
                lambda n: self.priv(["useradd", "-m", "-G", "video,audio,input", "-s", "/bin/bash", n],
                                    f"User {n} created — set a password with: sudo passwd {n}")
                if re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", n) else self.note("Invalid user name"))))
            return ui.page("Users", "system-users-symbolic", g)

    def build(app):
        w = Settings(app)
        if args.page:
            w.show_page(args.page)
        return w
    return build


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gos-settings")
    ap.add_argument("--page", help="open a page: network, bluetooth, sound, displays, appearance, "
                                   "desktop, panel, terminal, apps, region, power, updates, bedrock, users")
    a = ap.parse_args(argv)
    from .. import gtkui as ui
    return ui.run_app("org.gos.Settings", build_gui(a))


if __name__ == "__main__":
    sys.exit(main())
