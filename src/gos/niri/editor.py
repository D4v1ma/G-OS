"""gos-niri-editor — visual editor for the Niri compositor configuration.

    gos-niri-editor                       edit ~/.config/gos/niri.json, write ~/.config/niri/config.kdl
    gos-niri-editor --state F --output O  edit another state file / target (used by the installer)
    gos-niri-editor --render F O          render state JSON F to KDL file O without a GUI
"""
import argparse
import json
import math
import shlex
import sys
import tempfile
from pathlib import Path

from ..common import config_home, gos_state_dir, have, load_json, run, save_json, write_atomic
from . import model


def default_paths():
    return gos_state_dir() / "niri.json", config_home() / "niri" / "config.kdl"


def load_state(path: Path, terminal=None) -> dict:
    cfg = load_json(path, None)
    if cfg is None:
        cfg = model.default_config(terminal or "kitty")
    return model.merge_defaults(cfg)


def validate_kdl(text: str):
    """Return (ok, message). Uses `niri validate` when niri is installed."""
    if not have("niri"):
        return True, "niri not installed here; skipped validation"
    with tempfile.NamedTemporaryFile("w", suffix=".kdl", delete=False) as f:
        f.write(text)
    r = run(["niri", "validate", "-c", f.name])
    Path(f.name).unlink(missing_ok=True)
    return r.returncode == 0, (r.stderr or r.stdout).strip()


def cli_render(state_file, out_file) -> int:
    cfg = load_state(Path(state_file))
    write_atomic(Path(out_file), model.render(cfg), backup=False)
    return 0


# ======================================================================= GUI

def build_gui(args):
    from gi.repository import Adw, Gdk, GLib, Gtk, Pango

    from .. import gtkui as ui

    state_path = Path(args.state) if args.state else default_paths()[0]
    out_path = Path(args.output) if args.output else default_paths()[1]

    class LayoutPreview(Gtk.DrawingArea):
        """Draws a miniature niri workspace so colour / gap / radius changes are visible."""

        def __init__(self, cfg):
            super().__init__(content_height=190, hexpand=True, css_classes=["gos-preview"])
            self.cfg = cfg
            self.set_draw_func(self.draw)

        def draw(self, _area, cr, w, h):
            lay, app = self.cfg["layout"], self.cfg["appearance"]

            def col(hexs):
                c = ui.rgba(hexs)
                return c.red, c.green, c.blue, c.alpha

            def rrect(x, y, ww, hh, r):
                r = max(0, min(r, ww / 2, hh / 2))
                cr.new_sub_path()
                cr.arc(x + ww - r, y + r, r, -math.pi / 2, 0)
                cr.arc(x + ww - r, y + hh - r, r, 0, math.pi / 2)
                cr.arc(x + r, y + hh - r, r, math.pi / 2, math.pi)
                cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
                cr.close_path()

            scale = 0.5
            cr.set_source_rgba(*col(lay["background_color"]))
            rrect(0, 0, w, h, 14)
            cr.fill()
            gap = lay["gaps"] * scale
            bar = 14
            cr.set_source_rgba(0.08, 0.05, 0.12, 0.95)
            cr.rectangle(0, 0, w, bar)
            cr.fill()
            radius = app["corner_radius"] * scale
            widths = [0.5, 0.33333, 0.5]
            x = gap + 30
            fr, bd = lay["focus_ring"], lay["border"]
            for i, frac in enumerate(widths):
                ww = frac * (w - gap) - gap
                y, hh = bar + gap, h - bar - 2 * gap
                active = i == 0
                deco = fr if fr["enabled"] else (bd if bd["enabled"] else None)
                if deco:
                    d = max(1.0, deco["width"] * scale + 0.5)
                    cr.set_source_rgba(*col(deco["active"] if active else deco["inactive"]))
                    rrect(x - d, y - d, ww + 2 * d, hh + 2 * d, radius + d)
                    cr.fill()
                op = 1.0 if active else float(app["inactive_opacity"])
                cr.set_source_rgba(0.13, 0.10, 0.18, op)
                rrect(x, y, ww, hh, radius)
                cr.fill()
                cr.set_source_rgba(0.66, 0.33, 0.97, 0.25 * op)
                rrect(x + 10, y + 12, ww * 0.5, 6, 3)
                cr.fill()
                x += ww + gap

    class EditorWindow(ui.SidebarWindow):
        def __init__(self, app):
            super().__init__(app, "Niri Desktop Editor")
            self.cfg = load_state(state_path, args.terminal)
            if args.terminal:
                self.cfg["terminal"] = args.terminal
            self.dirty = False
            self.previews = []

            save = Gtk.Button(label="Save & Apply", css_classes=["suggested-action"])
            save.connect("clicked", lambda *_: self.save())
            self.content_header.pack_end(save)
            menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic")
            pop = Gtk.Popover()
            pbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=6,
                           margin_bottom=6, margin_start=6, margin_end=6)
            for lbl, cb in (("Reset to G-OS defaults", self.reset),
                            ("Validate config", self.validate),
                            ("Import current config.kdl into Extra KDL", self.import_kdl)):
                b = Gtk.Button(label=lbl, css_classes=["flat"])
                b.connect("clicked", lambda _b, c=cb: (pop.popdown(), c()))
                pbox.append(b)
            pop.set_child(pbox)
            menu_btn.set_popover(pop)
            self.content_header.pack_end(menu_btn)
            self.side_header.set_title_widget(Adw.WindowTitle(title="Niri Editor",
                                                              subtitle=str(out_path)))
            self.build_pages()
            self.connect("close-request", self.on_close)

        # -------------------------------------------------------------- state
        def changed(self):
            self.dirty = True
            for p in self.previews:
                p.queue_draw()

        def save(self):
            text = model.render(self.cfg)
            ok, msg = validate_kdl(text)
            if not ok:
                self.error("Niri rejected the generated config", msg)
                return False
            save_json(state_path, self.cfg)
            write_atomic(out_path, text)
            self.dirty = False
            dups = model.duplicate_keys(self.cfg)
            ui.toast(self.toasts, "Saved — niri reloads automatically" +
                     (f" (duplicate keys: {', '.join(dups)})" if dups else ""))
            return True

        def reset(self):
            def go():
                self.cfg.clear()
                self.cfg.update(model.default_config(args.terminal or "kitty"))
                self.rebuild()
                self.changed()
            self.confirm("Reset to defaults?", "All visual settings are replaced by the G-OS defaults.", go)

        def validate(self):
            ok, msg = validate_kdl(model.render(self.cfg))
            ui.toast(self.toasts, "Config is valid" if ok else "Invalid: " + msg.splitlines()[-1] if msg else "Invalid")

        def import_kdl(self):
            if out_path.exists():
                txt = out_path.read_text()
                if txt.startswith("// Generated by the G-OS"):
                    ui.toast(self.toasts, "config.kdl is already generated by this editor")
                    return
                self.cfg["extra_kdl"] = txt
                self.rebuild()
                self.changed()
                ui.toast(self.toasts, "Imported. Remove overlapping sections from Extra KDL before saving.")

        def on_close(self, *_):
            if not self.dirty:
                return False

            def discard():
                self.dirty = False
                self.close()
            dlg = Adw.MessageDialog(transient_for=self, heading="Save changes?",
                                    body="Your desktop changes have not been applied yet.")
            dlg.add_response("discard", "Discard")
            dlg.add_response("cancel", "Cancel")
            dlg.add_response("save", "Save")
            dlg.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
            dlg.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)

            def resp(_d, r):
                if r == "save" and self.save():
                    self.close()
                elif r == "discard":
                    discard()
            dlg.connect("response", resp)
            dlg.present()
            return True

        def error(self, heading, body):
            dlg = Adw.MessageDialog(transient_for=self, heading=heading, body=body[-1500:])
            dlg.add_response("ok", "OK")
            dlg.present()

        def confirm(self, heading, body, cb):
            dlg = Adw.MessageDialog(transient_for=self, heading=heading, body=body)
            dlg.add_response("cancel", "Cancel")
            dlg.add_response("ok", "Continue")
            dlg.set_response_appearance("ok", Adw.ResponseAppearance.DESTRUCTIVE)
            dlg.connect("response", lambda _d, r: cb() if r == "ok" else None)
            dlg.present()

        def rebuild(self):
            current = self.stack.get_visible_child_name()
            for child in list(self.stack):
                self.stack.remove(child)
            while (row := self.sidebar_list.get_row_at_index(0)) is not None:
                self.sidebar_list.remove(row)
            self._pages.clear()
            self.previews.clear()
            self.build_pages()
            if current:
                self.show_page(current)

        # -------------------------------------------------------------- pages
        def build_pages(self):
            c = self.changed
            cfg, i, lay, app_ = self.cfg, self.cfg["input"], self.cfg["layout"], self.cfg["appearance"]

            def preview_group():
                pv = LayoutPreview(cfg)
                self.previews.append(pv)
                g = ui.group("Live preview")
                frame = Gtk.Frame(child=pv, css_classes=["gos-preview"])
                g.add(frame)
                return g

            # Appearance
            fr, bd, sh = lay["focus_ring"], lay["border"], lay["shadow"]
            self.add_page("appearance", "Appearance", "applications-graphics-symbolic", ui.page(
                "Appearance", "applications-graphics-symbolic",
                preview_group(),
                ui.group("Windows", None,
                         ui.spin_row("Corner radius", app_, "corner_radius", 0, 40, 1, c),
                         ui.spin_row("Inactive window opacity", app_, "inactive_opacity", 0.3, 1, 0.05, c, digits=2),
                         ui.switch_row("Prefer server-side decorations", app_, "prefer_no_csd", c,
                                       "Ask apps not to draw their own title bars")),
                ui.group("Focus ring", "Outline drawn around the focused window",
                         ui.switch_row("Enabled", fr, "enabled", c),
                         ui.spin_row("Width", fr, "width", 1, 16, 1, c),
                         ui.color_row("Active colour", fr, "active", c),
                         ui.switch_row("Gradient", fr, "gradient", c),
                         ui.color_row("Gradient end colour", fr, "gradient_to", c),
                         ui.color_row("Inactive colour", fr, "inactive", c)),
                ui.group("Border", "Border drawn on every window (takes space, unlike the ring)",
                         ui.switch_row("Enabled", bd, "enabled", c),
                         ui.spin_row("Width", bd, "width", 1, 16, 1, c),
                         ui.color_row("Active colour", bd, "active", c),
                         ui.color_row("Inactive colour", bd, "inactive", c)),
                ui.group("Shadows", None,
                         ui.switch_row("Enabled", sh, "enabled", c),
                         ui.spin_row("Softness", sh, "softness", 0, 100, 1, c),
                         ui.spin_row("Spread", sh, "spread", 0, 50, 1, c),
                         ui.color_row("Colour", sh, "color", c)),
                ui.group("Motion & cursor", None,
                         ui.switch_row("Animations", app_, "animations", c),
                         ui.spin_row("Animation slowdown", app_, "animation_slowdown", 0.1, 5, 0.1, c, digits=1),
                         ui.entry_row("Cursor theme", app_, "cursor_theme", c),
                         ui.spin_row("Cursor size", app_, "cursor_size", 16, 96, 4, c),
                         ui.switch_row("Hide hotkey help at startup", app_, "hide_hotkey_overlay", c)),
            ))

            # Layout
            widths = [0.25, 0.33333, 0.5, 0.66667, 0.75, 1.0]
            wlabels = ["1/4", "1/3", "1/2", "2/3", "3/4", "Full"]
            self.add_page("layout", "Layout", "view-grid-symbolic", ui.page(
                "Layout", "view-grid-symbolic",
                preview_group(),
                ui.group("Scrolling columns", None,
                         ui.spin_row("Gaps", lay, "gaps", 0, 64, 1, c),
                         ui.combo_row("Default column width", lay, "default_column_width", widths, c, wlabels),
                         ui.combo_row("Center focused column", lay, "center_focused_column",
                                      ["never", "always", "on-overflow"], c,
                                      ["Never", "Always", "When it overflows"]),
                         ui.switch_row("Center a lone column", lay, "always_center_single_column", c),
                         ui.color_row("Background colour", lay, "background_color", c,
                                      "Visible behind the wallpaper / in the overview")),
                self.preset_group(),
                ui.group("Reserved space (struts)", "Keep space free at screen edges",
                         *[ui.spin_row(s.title(), lay["struts"], s, 0, 300, 1, c)
                           for s in ("left", "right", "top", "bottom")]),
            ))

            # Input
            self.add_page("input", "Input", "input-keyboard-symbolic", ui.page(
                "Input", "input-keyboard-symbolic",
                ui.group("Keyboard", None,
                         ui.entry_row("Layout(s), e.g. us,de", i, "kb_layout", c),
                         ui.entry_row("Variant", i, "kb_variant", c),
                         ui.entry_row("XKB options, e.g. grp:alt_shift_toggle", i, "kb_options", c),
                         ui.spin_row("Repeat delay (ms)", i, "repeat_delay", 100, 1000, 10, c),
                         ui.spin_row("Repeat rate", i, "repeat_rate", 5, 100, 1, c),
                         ui.switch_row("Num Lock on at start", i, "numlock", c)),
                ui.group("Touchpad", None,
                         ui.switch_row("Tap to click", i, "touchpad_tap", c),
                         ui.switch_row("Natural scrolling", i, "touchpad_natural_scroll", c),
                         ui.switch_row("Disable while typing", i, "touchpad_dwt", c)),
                ui.group("Mouse & focus", None,
                         ui.spin_row("Mouse acceleration", i, "mouse_accel_speed", -1, 1, 0.1, c, digits=1),
                         ui.switch_row("Focus follows mouse", i, "focus_follows_mouse", c),
                         ui.switch_row("Warp mouse to focused window", i, "warp_mouse_to_focus", c)),
            ))

            self.add_page("binds", "Keybindings", "preferences-desktop-keyboard-shortcuts-symbolic",
                          self.binds_page())
            self.add_page("displays", "Displays", "video-display-symbolic", self.displays_page())
            self.add_page("startup", "Startup apps", "system-run-symbolic", self.startup_page())
            self.add_page("rules", "Window rules", "preferences-system-windows-symbolic", self.rules_page())
            self.add_page("defaults", "Default apps", "applications-other-symbolic", ui.page(
                "Default apps", "applications-other-symbolic",
                ui.group("Used by $terminal / $launcher in keybindings and startup", None,
                         ui.combo_row("Terminal", cfg, "terminal", ["kitty", "foot"], c),
                         ui.combo_row("Launcher", cfg, "launcher", ["fuzzel", "rofi -show drun", "wofi --show drun"], c,
                                      ["Fuzzel", "Rofi", "Wofi"]),
                         ui.entry_row("Screenshot path", cfg, "screenshot_path", c)),
                self.env_group(),
            ))
            self.add_page("extra", "Extra KDL", "text-x-generic-symbolic", self.extra_page())
            self.add_page("preview", "Generated config", "document-properties-symbolic", self.preview_page())

        def preset_group(self):
            lay = self.cfg["layout"]
            g = ui.group("Column width presets (Super+R cycles)", None)
            opts = [0.25, 0.33333, 0.5, 0.66667, 0.75, 1.0]
            labels = ["1/4", "1/3", "1/2", "2/3", "3/4", "Full"]
            box = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=6,
                              margin_top=6, margin_bottom=6)
            for v, l in zip(opts, labels):
                t = Gtk.ToggleButton(label=l, active=any(abs(v - w) < 1e-3 for w in lay["preset_widths"]))

                def tog(btn, val=v):
                    ws = [w for w in lay["preset_widths"] if abs(w - val) > 1e-3]
                    if btn.get_active():
                        ws.append(val)
                    lay["preset_widths"] = sorted(ws) or [0.5]
                    self.changed()
                t.connect("toggled", tog)
                box.append(t)
            g.add(box)
            return g

        def env_group(self):
            env = self.cfg["environment"]
            g = ui.group("Environment variables", "Exported to every app niri starts")
            for k in list(env):
                row = Adw.EntryRow(title=k, text=env[k])
                row.connect("changed", lambda r, key=k: (env.__setitem__(key, r.get_text()), self.changed()))
                row.add_suffix(ui.icon_button("user-trash-symbolic", "Remove",
                                              lambda key=k: (env.pop(key, None), self.changed(), self.rebuild())))
                g.add(row)
            add = Adw.EntryRow(title="Add variable: NAME=value")
            add.set_show_apply_button(True)

            def apply(r):
                txt = r.get_text()
                if "=" in txt:
                    k, v = txt.split("=", 1)
                    if k.strip():
                        env[k.strip()] = v
                        self.changed()
                        self.rebuild()
            add.connect("apply", apply)
            g.add(add)
            return g

        # -------------------------------------------------------- keybindings
        def binds_page(self):
            outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            bar = Gtk.Box(spacing=8, margin_top=12, margin_start=24, margin_end=24)
            search = Gtk.SearchEntry(placeholder_text="Search keybindings", hexpand=True)
            add = Gtk.Button(label="Add binding", css_classes=["suggested-action"])
            add.connect("clicked", lambda *_: self.edit_bind(None))
            bar.append(search)
            bar.append(add)
            outer.append(bar)
            listbox = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE,
                                  margin_top=12, margin_bottom=24, margin_start=24, margin_end=24)
            labels = {a: l for a, _t, l in model.ACTIONS}
            for idx, b in enumerate(self.cfg["binds"]):
                row = Adw.ActionRow()
                desc = b.get("title") or labels.get(b["action"], b["action"])
                row.set_title(GLib.markup_escape_text(desc))
                args = " ".join(b.get("args", []))
                row.set_subtitle(GLib.markup_escape_text(f"{b['action']} {args}".strip()))
                key = Gtk.Label(label=b["key"], css_classes=["gos-keycap"], valign=Gtk.Align.CENTER)
                row.add_prefix(key)
                row.add_suffix(ui.icon_button("document-edit-symbolic", "Edit", lambda n=idx: self.edit_bind(n)))
                row.add_suffix(ui.icon_button("user-trash-symbolic", "Delete", lambda n=idx: self.del_bind(n)))
                row._search = f"{b['key']} {desc} {b['action']} {args}".lower()
                listbox.append(row)
            listbox.set_filter_func(lambda r: search.get_text().lower() in getattr(r, "_search", ""))
            search.connect("search-changed", lambda *_: listbox.invalidate_filter())
            sc = Gtk.ScrolledWindow(vexpand=True)
            clamp = Adw.Clamp(maximum_size=900, child=listbox)
            sc.set_child(clamp)
            outer.append(sc)
            return outer

        def del_bind(self, idx):
            del self.cfg["binds"][idx]
            self.changed()
            self.rebuild()

        def edit_bind(self, idx):
            b = dict(self.cfg["binds"][idx]) if idx is not None else {"key": "", "action": "spawn", "args": []}
            win = Adw.Window(transient_for=self, modal=True, default_width=520, default_height=560,
                             title="Keybinding")
            tb = Adw.ToolbarView()
            hb = Adw.HeaderBar()
            ok = Gtk.Button(label="Done", css_classes=["suggested-action"])
            hb.pack_end(ok)
            tb.add_top_bar(hb)
            pg = Adw.PreferencesPage()
            g = Adw.PreferencesGroup(title="Shortcut")
            keyrow = Adw.ActionRow(title="Keys", subtitle="Click Record, then press the combination")
            keylbl = Gtk.Label(label=b["key"] or "—", css_classes=["gos-keycap"], valign=Gtk.Align.CENTER)
            rec = Gtk.ToggleButton(label="Record", valign=Gtk.Align.CENTER)
            keyrow.add_suffix(keylbl)
            keyrow.add_suffix(rec)
            g.add(keyrow)
            manual = Adw.EntryRow(title="…or type it (e.g. Mod+Shift+T)", text=b["key"])
            manual.connect("changed", lambda r: (b.__setitem__("key", r.get_text()), keylbl.set_label(r.get_text() or "—")))
            g.add(manual)
            pg.add(g)

            g2 = Adw.PreferencesGroup(title="Action")
            labels = [f"{l}  ({a})" for a, _t, l in model.ACTIONS]
            names = model.ACTION_NAMES[:]
            if b["action"] not in names:
                names.append(b["action"])
                labels.append(b["action"])
            arow = Adw.ComboRow(title="Action", model=Gtk.StringList.new(labels))
            arow.set_enable_search(True)
            arow.set_selected(names.index(b["action"]))
            g2.add(arow)
            argrow = Adw.EntryRow(title="Arguments (shell-style, $terminal / $launcher allowed)",
                                  text=shlex.join(b.get("args", [])))
            g2.add(argrow)
            titlerow = Adw.EntryRow(title="Description shown in the hotkey overlay", text=b.get("title", ""))
            g2.add(titlerow)
            locked = Adw.SwitchRow(title="Works on the lock screen", active=bool(b.get("locked")))
            g2.add(locked)
            pg.add(g2)
            tb.set_content(pg)
            win.set_content(tb)

            ctl = Gtk.EventControllerKey()

            def on_key(_c, keyval, _code, state):
                if not rec.get_active():
                    return False
                name = Gdk.keyval_name(Gdk.keyval_to_lower(keyval)) or ""
                if name in ("Super_L", "Super_R", "Control_L", "Control_R", "Shift_L", "Shift_R",
                            "Alt_L", "Alt_R", "Meta_L", "Meta_R", "ISO_Level3_Shift"):
                    return True
                mods = []
                if state & Gdk.ModifierType.SUPER_MASK:
                    mods.append("Mod")
                if state & Gdk.ModifierType.CONTROL_MASK:
                    mods.append("Ctrl")
                if state & Gdk.ModifierType.ALT_MASK:
                    mods.append("Alt")
                if state & Gdk.ModifierType.SHIFT_MASK:
                    mods.append("Shift")
                if len(name) == 1:
                    name = name.upper()
                combo = "+".join(mods + [name])
                manual.set_text(combo)
                rec.set_active(False)
                return True
            ctl.connect("key-pressed", on_key)
            win.add_controller(ctl)

            def done(*_):
                try:
                    a = shlex.split(argrow.get_text())
                except ValueError:
                    a = argrow.get_text().split()
                b["action"] = names[arow.get_selected()]
                b["args"] = a
                b["title"] = titlerow.get_text()
                b["locked"] = locked.get_active()
                if not b["key"].strip():
                    ui.toast(self.toasts, "A keybinding needs keys")
                    return
                if idx is None:
                    self.cfg["binds"].append(b)
                else:
                    self.cfg["binds"][idx] = b
                win.close()
                self.changed()
                self.rebuild()
            ok.connect("clicked", done)
            win.present()

        # ----------------------------------------------------------- displays
        def detect_outputs(self):
            r = run(["niri", "msg", "--json", "outputs"])
            if r.returncode != 0:
                return {}
            try:
                return json.loads(r.stdout)
            except ValueError:
                return {}

        def displays_page(self):
            outs = self.cfg["outputs"]
            detected = self.detect_outputs()
            known = {o["name"] for o in outs}
            for name in detected:
                if name not in known:
                    outs.append({"name": name, "enabled": True, "scale": 1.0, "mode": "",
                                 "transform": "normal", "position": "", "vrr": True})
            g = ui.group("Monitors", "Detected from the running niri session. Unlisted monitors use automatic settings.")
            if not outs:
                g.add(Adw.ActionRow(title="No monitors detected",
                                    subtitle="Start this editor inside niri, or add one by connector name below."))
            for idx, o in enumerate(outs):
                info = detected.get(o["name"], {})
                exp = Adw.ExpanderRow(title=o["name"],
                                      subtitle=" ".join(x for x in (info.get("make", ""), info.get("model", "")) if x))
                exp.add_row(ui.switch_row("Enabled", o, "enabled", self.changed))
                exp.add_row(ui.spin_row("Scale", o, "scale", 0.5, 4, 0.05, self.changed, digits=2))
                modes = [""] + [f"{m['width']}x{m['height']}@{m['refresh_rate'] / 1000:.3f}"
                                for m in info.get("modes", [])]
                if o.get("mode") and o["mode"] not in modes:
                    modes.append(o["mode"])
                exp.add_row(ui.combo_row("Mode", o, "mode", modes, self.changed,
                                         ["Automatic"] + modes[1:]))
                tr = ["normal", "90", "180", "270", "flipped", "flipped-90", "flipped-180", "flipped-270"]
                exp.add_row(ui.combo_row("Rotation", o, "transform", tr, self.changed))
                exp.add_row(ui.entry_row("Position x,y (blank = auto)", o, "position", self.changed))
                o.setdefault("vrr", True)
                exp.add_row(ui.switch_row("Variable refresh rate for games", o, "vrr", self.changed,
                                          "FreeSync / G-Sync while a game is fullscreen (needs a VRR monitor)"))
                exp.add_suffix(ui.icon_button("user-trash-symbolic", "Forget",
                                              lambda n=idx: (outs.pop(n), self.changed(), self.rebuild())))
                g.add(exp)
            add = Adw.EntryRow(title="Add monitor by connector name (e.g. HDMI-A-1)", show_apply_button=True)
            add.connect("apply", lambda r: (outs.append({"name": r.get_text().strip(), "enabled": True, "scale": 1.0,
                                                         "mode": "", "transform": "normal", "position": ""}),
                                            self.changed(), self.rebuild()) if r.get_text().strip() else None)
            g2 = ui.group(None, None, add)
            return ui.page("Displays", "video-display-symbolic", g, g2)

        # ------------------------------------------------------------ startup
        def startup_page(self):
            st = self.cfg["startup"]
            g = ui.group("Programs started with the desktop", "One command per row, shell-style quoting")
            for idx, cmd in enumerate(st):
                row = Adw.EntryRow(title=f"Command {idx + 1}", text=shlex.join(cmd))

                def ch(r, n=idx):
                    try:
                        st[n] = shlex.split(r.get_text())
                    except ValueError:
                        return
                    self.changed()
                row.connect("changed", ch)
                row.add_suffix(ui.icon_button("user-trash-symbolic", "Remove",
                                              lambda n=idx: (st.pop(n), self.changed(), self.rebuild())))
                g.add(row)
            add = Adw.EntryRow(title="Add a command", show_apply_button=True)
            add.connect("apply", lambda r: (st.append(shlex.split(r.get_text())), self.changed(), self.rebuild())
                        if r.get_text().strip() else None)
            return ui.page("Startup", "system-run-symbolic", g, ui.group(None, None, add))

        # -------------------------------------------------------------- rules
        def rules_page(self):
            rules = self.cfg["window_rules"]
            g = ui.group("Per-application rules", "Match windows by app-id and/or title (regular expressions)")
            for idx, r in enumerate(rules):
                exp = Adw.ExpanderRow(title=GLib.markup_escape_text(r.get("match_app_id") or r.get("match_title") or "(empty rule)"))
                exp.add_row(ui.entry_row("App ID regex", r, "match_app_id", self.changed))
                exp.add_row(ui.entry_row("Title regex", r, "match_title", self.changed))
                exp.add_row(ui.switch_row("Open floating", r, "open_floating", self.changed))
                exp.add_row(ui.switch_row("Open maximized", r, "open_maximized", self.changed))
                exp.add_row(ui.switch_row("Open fullscreen", r, "open_fullscreen", self.changed))
                exp.add_row(ui.switch_row("Variable refresh rate", r, "vrr", self.changed))
                r.setdefault("opacity", 1.0)
                exp.add_row(ui.spin_row("Opacity", r, "opacity", 0.1, 1, 0.05, self.changed, digits=2))
                exp.add_suffix(ui.icon_button("user-trash-symbolic", "Delete",
                                              lambda n=idx: (rules.pop(n), self.changed(), self.rebuild())))
                g.add(exp)
            add = Gtk.Button(label="Add rule", halign=Gtk.Align.START, css_classes=["pill"])
            add.connect("clicked", lambda *_: (rules.append({"match_app_id": "", "match_title": "",
                                                              "open_floating": False}), self.changed(), self.rebuild()))
            g.set_header_suffix(add)
            return ui.page("Window rules", "preferences-system-windows-symbolic", g)

        # ------------------------------------------------------- text pages
        def _textview(self, text, editable):
            tv = Gtk.TextView(monospace=True, editable=editable, wrap_mode=Gtk.WrapMode.NONE,
                              top_margin=12, bottom_margin=12, left_margin=12, right_margin=12,
                              css_classes=["gos-mono"])
            tv.get_buffer().set_text(text)
            sc = Gtk.ScrolledWindow(vexpand=True, hexpand=True, child=tv)
            return tv, sc

        def extra_page(self):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            box.append(Gtk.Label(label="Hand-written KDL appended to the end of config.kdl "
                                       "(anything the visual pages don't cover).",
                                 wrap=True, xalign=0, margin_top=12, margin_start=12, margin_bottom=6,
                                 css_classes=["dim-label"]))
            tv, sc = self._textview(self.cfg.get("extra_kdl", ""), True)
            buf = tv.get_buffer()
            buf.connect("changed", lambda b: (self.cfg.__setitem__(
                "extra_kdl", b.get_text(b.get_start_iter(), b.get_end_iter(), False)), self.changed()))
            box.append(sc)
            return box

        def preview_page(self):
            tv, sc = self._textview("", False)
            self.page_shown_hooks["preview"] = lambda: tv.get_buffer().set_text(model.render(self.cfg))
            return sc

    def build(app):
        w = EditorWindow(app)
        if args.page:
            w.show_page(args.page)
        return w
    return build


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gos-niri-editor", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", help="JSON state file to edit")
    ap.add_argument("--output", help="config.kdl to write")
    ap.add_argument("--terminal", choices=["kitty", "foot"], help="terminal to use for $terminal")
    ap.add_argument("--page", help="page to open (appearance, layout, input, binds, displays, ...)")
    ap.add_argument("--render", nargs=2, metavar=("STATE", "OUT"), help="render without GUI")
    args = ap.parse_args(argv)
    if args.render:
        return cli_render(*args.render)
    from .. import gtkui as ui
    return ui.run_app("org.gos.NiriEditor", build_gui(args))


if __name__ == "__main__":
    sys.exit(main())
