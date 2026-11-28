"""gos-waybar-settings — visual settings for the Waybar panel."""
import argparse
import sys
from pathlib import Path

from ..common import config_home, gos_state_dir, load_json, run, save_json, write_atomic
from . import model


def paths():
    return gos_state_dir() / "waybar.json", config_home() / "waybar"


def load_state(p):
    return model.merge_defaults(load_json(p, None) or model.default_config())


def write_files(cfg, outdir: Path):
    write_atomic(outdir / "config.jsonc", model.render_config(cfg))
    write_atomic(outdir / "style.css", model.render_css(cfg))


def reload_waybar():
    if run(["pgrep", "-x", "waybar"]).returncode == 0:
        run(["pkill", "-SIGUSR2", "-x", "waybar"])
    else:
        import subprocess
        subprocess.Popen(["waybar"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def build_gui(args):
    from gi.repository import Adw, Gdk, GLib, Gtk

    from .. import gtkui as ui

    state_path = Path(args.state) if args.state else paths()[0]
    outdir = Path(args.output) if args.output else paths()[1]

    class Preview(Gtk.Box):
        """A GTK4 mock-up of the bar, styled from the same settings."""

        def __init__(self, cfg):
            super().__init__(margin_top=6, margin_bottom=6)
            self.cfg = cfg
            self.css = Gtk.CssProvider()
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
            self.stage = Gtk.Box(hexpand=True, css_classes=["wb-stage"])
            sc = Gtk.ScrolledWindow(hexpand=True, vscrollbar_policy=Gtk.PolicyType.NEVER,
                                    hscrollbar_policy=Gtk.PolicyType.AUTOMATIC, propagate_natural_height=True)
            sc.set_child(self.stage)
            self.append(sc)
            self.refresh()

        SAMPLE = {"custom/gos": "G", "niri/workspaces": "1  2  3", "niri/window": "kitty — ~/projects",
                  "niri/language": "us", "clock": "Sat 28 Nov  18:42", "pulseaudio": "󰕾 62%",
                  "network": "󰤨 home-wifi", "bluetooth": "󰂯", "battery": "󰁹 87%", "backlight": "󰃟 70%",
                  "cpu": "󰍛 12%", "memory": "󰘚 34%", "temperature": " 51°C", "disk": "󰋊 41%",
                  "mpris": "󰐊 Spotify — Song", "tray": "◉ ◉", "idle_inhibitor": "󰾪",
                  "power-profiles-daemon": "󰾅", "custom/updates": "󰏗 3", "custom/power": "⏻"}

        def refresh(self):
            c = model.merge_defaults(self.cfg)
            s = c["style"]
            child = self.stage.get_first_child()
            while child:
                self.stage.remove(child)
                child = self.stage.get_first_child()
            vertical = c["position"] in ("left", "right")
            bar = Gtk.CenterBox(hexpand=True, css_classes=["wb-bar"],
                                orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL)
            if vertical:
                bar.set_size_request(int(s["height"]) + 30, 260)
                self.stage.set_halign(Gtk.Align.START if c["position"] == "left" else Gtk.Align.END)
            else:
                self.stage.set_halign(Gtk.Align.FILL)
            for slot, setter in (("left", bar.set_start_widget), ("center", bar.set_center_widget),
                                 ("right", bar.set_end_widget)):
                box = Gtk.Box(spacing=int(c["spacing"]),
                              orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL)
                for m in c[slot]:
                    cls = "wb-gos" if m == "custom/gos" else "wb-mod"
                    box.append(Gtk.Label(label=self.SAMPLE.get(m, m), css_classes=[cls]))
                setter(box)
            self.stage.append(bar)
            m = int(s["margin"]) if s["floating"] else 0
            radius = int(s["radius"]) if s["floating"] else 0
            mbg = model._rgba(s["module_bg"], float(s["module_bg_opacity"]))
            css = f"""
            .wb-stage {{ background: linear-gradient(135deg, #2a1446, #0b0614); border-radius: 12px; padding: {m}px; min-height: 90px; }}
            .wb-bar {{ background: {model._rgba(s['bg'], float(s['bg_opacity']))}; border-radius: {radius}px;
                       min-height: {int(s['height'])}px; padding: 0 6px;
                       border: {int(s['border_width']) if s['floating'] else 0}px solid {model._rgba(s['accent'], .35)}; }}
            .wb-mod {{ color: {s['fg']}; background: {mbg}; border-radius: {max(0, radius - 4)}px; padding: 2px 10px;
                       font-family: {s['font_family']}; font-size: {int(s['font_size'])}px; font-weight: {int(s['font_weight'])}; }}
            .wb-gos {{ color: {s['accent']}; font-weight: 900; font-size: {int(s['font_size']) + 4}px; padding: 0 10px; }}
            """
            try:
                self.css.load_from_string(css)
            except AttributeError:
                self.css.load_from_data(css.encode())
            self.stage.set_valign(Gtk.Align.START if c["position"] != "bottom" else Gtk.Align.END)

    class Win(ui.SidebarWindow):
        def __init__(self, app):
            super().__init__(app, "Waybar Settings", 1060, 760)
            self.cfg = load_state(state_path)
            self.dirty = False
            self.previews = []
            b = Gtk.Button(label="Save & Apply", css_classes=["suggested-action"])
            b.connect("clicked", lambda *_: self.save())
            self.content_header.pack_end(b)
            self.side_header.set_title_widget(Adw.WindowTitle(title="Waybar", subtitle="Panel settings"))
            self.build()

        def changed(self):
            self.dirty = True
            for p in self.previews:
                p.refresh()

        def save(self):
            save_json(state_path, self.cfg)
            write_files(self.cfg, outdir)
            if not args.no_reload:
                reload_waybar()
            self.dirty = False
            ui.toast(self.toasts, "Waybar updated")

        def rebuild(self):
            cur = self.stack.get_visible_child_name()
            for ch in list(self.stack):
                self.stack.remove(ch)
            while (r := self.sidebar_list.get_row_at_index(0)) is not None:
                self.sidebar_list.remove(r)
            self._pages.clear()
            self.previews.clear()
            self.build()
            if cur:
                self.show_page(cur)

        def preview_group(self):
            pv = Preview(self.cfg)
            self.previews.append(pv)
            g = ui.group("Preview")
            g.add(pv)
            pv.set_size_request(10, -1)
            return g

        def build(self):
            c, s = self.cfg, self.cfg["style"]
            ch = self.changed

            presets = ui.group("Presets", "Start from a look, then fine-tune it below")
            pbox = Gtk.Box(spacing=8, margin_top=4)
            for name, vals in model.PRESETS.items():
                btn = Gtk.Button(label=name, css_classes=["pill"])
                btn.connect("clicked", lambda _b, v=vals: (s.update(v), self.changed(), self.rebuild()))
                pbox.append(btn)
            presets.add(pbox)

            self.add_page("look", "Look", "applications-graphics-symbolic", ui.page(
                "Look", "applications-graphics-symbolic",
                self.preview_group(), presets,
                ui.group("Bar", None,
                         ui.combo_row("Position", c, "position", ["top", "bottom", "left", "right"], ch,
                                      ["Top", "Bottom", "Left", "Right"]),
                         ui.spin_row("Thickness", s, "height", 20, 64, 1, ch),
                         ui.switch_row("Floating (detached, rounded)", s, "floating", ch),
                         ui.spin_row("Margin from screen edge", s, "margin", 0, 40, 1, ch),
                         ui.spin_row("Corner radius", s, "radius", 0, 32, 1, ch),
                         ui.spin_row("Outline width", s, "border_width", 0, 4, 1, ch),
                         ui.spin_row("Space between modules", c, "spacing", 0, 30, 1, ch)),
                ui.group("Colours", None,
                         ui.color_row("Background", s, "bg", ch),
                         ui.spin_row("Background opacity", s, "bg_opacity", 0, 1, 0.05, ch, digits=2),
                         ui.color_row("Module pill colour", s, "module_bg", ch),
                         ui.spin_row("Module pill opacity", s, "module_bg_opacity", 0, 1, 0.05, ch, digits=2),
                         ui.color_row("Text", s, "fg", ch),
                         ui.color_row("Accent (logo, active workspace)", s, "accent", ch)),
                ui.group("Font", None,
                         ui.entry_row("Font family (comma separated)", s, "font_family", ch),
                         ui.spin_row("Size", s, "font_size", 8, 24, 1, ch),
                         ui.combo_row("Weight", s, "font_weight", [400, 500, 600, 700, 800], ch,
                                      ["Regular", "Medium", "Semibold", "Bold", "Extra bold"]),
                         ui.switch_row("24-hour clock", c, "clock_24h", ch)),
            ))
            self.add_page("modules", "Modules", "view-list-symbolic", self.modules_page())
            self.add_page("css", "Custom CSS", "text-x-generic-symbolic", self.css_page())

        def modules_page(self):
            c = self.cfg
            pg = Adw.PreferencesPage()
            pg.add(self.preview_group())
            used = set(c["left"] + c["center"] + c["right"])
            for slot, title in (("left", "Left"), ("center", "Center"), ("right", "Right")):
                g = ui.group(f"{title} section")
                lst = c[slot]
                for i, mod in enumerate(lst):
                    row = Adw.ActionRow(title=GLib.markup_escape_text(model.MODULES.get(mod, (mod,))[0]),
                                        subtitle=GLib.markup_escape_text(mod))

                    def move(d, i=i, lst=lst):
                        j = i + d
                        if 0 <= j < len(lst):
                            lst[i], lst[j] = lst[j], lst[i]
                            self.changed()
                            self.rebuild()

                    def shift(target, i=i, lst=lst):
                        c[target].append(lst.pop(i))
                        self.changed()
                        self.rebuild()
                    row.add_suffix(ui.icon_button("go-up-symbolic", "Move up", lambda m=move: m(-1)))
                    row.add_suffix(ui.icon_button("go-down-symbolic", "Move down", lambda m=move: m(1)))
                    others = [s2 for s2 in ("left", "center", "right") if s2 != slot]
                    for o in others:
                        icon = {"left": "go-first-symbolic", "center": "format-justify-center-symbolic",
                                "right": "go-last-symbolic"}[o]
                        row.add_suffix(ui.icon_button(icon, f"Move to {o}", lambda t=o, f=shift: f(t)))
                    row.add_suffix(ui.icon_button("user-trash-symbolic", "Remove",
                                                  lambda i=i, lst=lst: (lst.pop(i), self.changed(), self.rebuild())))
                    g.add(row)
                avail = [m for m in model.MODULES if m not in used]
                if avail:
                    combo = Adw.ComboRow(title="Add module", model=Gtk.StringList.new(
                        ["Choose…"] + [model.MODULES[m][0] for m in avail]))

                    def add(r, _p, avail=avail, lst=lst):
                        k = r.get_selected()
                        if k > 0:
                            lst.append(avail[k - 1])
                            self.changed()
                            GLib.idle_add(lambda: (self.rebuild(), False)[1])
                    combo.connect("notify::selected", add)
                    g.add(combo)
                pg.add(g)
            return pg

        def css_page(self):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            box.append(Gtk.Label(label="Extra GTK CSS appended to ~/.config/waybar/style.css",
                                 xalign=0, margin_start=12, margin_top=12, margin_bottom=6, css_classes=["dim-label"]))
            tv = Gtk.TextView(monospace=True, top_margin=12, left_margin=12, right_margin=12, bottom_margin=12)
            tv.get_buffer().set_text(self.cfg.get("extra_css", ""))
            tv.get_buffer().connect("changed", lambda b: (self.cfg.__setitem__(
                "extra_css", b.get_text(b.get_start_iter(), b.get_end_iter(), False)), self.changed()))
            box.append(Gtk.ScrolledWindow(vexpand=True, child=tv))
            return box

    def build(app):
        w = Win(app)
        if args.page:
            w.show_page(args.page)
        return w
    return build


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gos-waybar-settings")
    ap.add_argument("--state")
    ap.add_argument("--output", help="directory for config.jsonc + style.css")
    ap.add_argument("--no-reload", action="store_true")
    ap.add_argument("--page")
    ap.add_argument("--render", nargs=2, metavar=("STATE", "OUTDIR"), help="write files without GUI")
    a = ap.parse_args(argv)
    if a.render:
        write_files(load_state(Path(a.render[0])), Path(a.render[1]))
        return 0
    from .. import gtkui as ui
    return ui.run_app("org.gos.WaybarSettings", build_gui(a))


if __name__ == "__main__":
    sys.exit(main())
