"""GTK4 / libadwaita helpers shared by the G-OS graphical tools."""
import gi

try:
    import cairo  # noqa: F401  (registers the cairo foreign struct for DrawingArea)
except ImportError:
    pass

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from .common import ACCENT, logo_path  # noqa: E402

CSS = f"""
@define-color accent_bg_color {ACCENT};
@define-color accent_color #c084fc;
@define-color accent_fg_color #ffffff;
.gos-hero {{ font-size: 22px; font-weight: 800; }}
.gos-mono {{ font-family: "JetBrains Mono", monospace; font-size: 11pt; }}
.gos-keycap {{ font-family: "JetBrains Mono", monospace; font-weight: 700;
               padding: 2px 8px; border-radius: 6px; background: alpha(@accent_bg_color, .18);
               color: @accent_color; }}
.gos-preview {{ border-radius: 14px; }}
"""


def apply_theme() -> None:
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.PREFER_DARK)
    prov = Gtk.CssProvider()
    try:
        prov.load_from_string(CSS)          # GTK >= 4.12
    except AttributeError:
        prov.load_from_data(CSS.encode())
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov,
                                              Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def logo_image(size=64) -> Gtk.Widget:
    p = logo_path()
    if p:
        img = Gtk.Image.new_from_file(p)
    else:
        img = Gtk.Image.new_from_icon_name("applications-system-symbolic")
    img.set_pixel_size(size)
    return img


# ------------------------------------------------------------------ colours

def rgba(s: str) -> Gdk.RGBA:
    c = Gdk.RGBA()
    s = (s or "#000000").strip()
    # Gdk does not understand #rgba / #rrggbbaa everywhere -> expand ourselves
    h = s.lstrip("#")
    if s.startswith("#") and len(h) in (4, 8):
        if len(h) == 4:
            h = "".join(ch * 2 for ch in h)
        c.parse("#" + h[:6])
        c.alpha = int(h[6:8], 16) / 255
        return c
    if not c.parse(s):
        c.parse("#000000")
    return c


def hexcolor(c: Gdk.RGBA) -> str:
    r, g, b = (round(x * 255) for x in (c.red, c.green, c.blue))
    if c.alpha < 0.999:
        return "#%02x%02x%02x%02x" % (r, g, b, round(c.alpha * 255))
    return "#%02x%02x%02x" % (r, g, b)


# ------------------------------------------------------------------ rows bound to dicts
# Each helper reads obj[key] for its initial value and writes back on change,
# then calls on_change() so the owning window can mark itself dirty / re-preview.

def switch_row(title, obj, key, on_change, subtitle=None):
    row = Adw.SwitchRow(title=title, use_markup=False)
    if subtitle:
        row.set_subtitle(subtitle)
    row.set_active(bool(obj.get(key)))

    def cb(r, _p):
        obj[key] = r.get_active()
        on_change()
    row.connect("notify::active", cb)
    return row


def spin_row(title, obj, key, lo, hi, step, on_change, digits=0, subtitle=None):
    adj = Gtk.Adjustment(lower=lo, upper=hi, step_increment=step, page_increment=step * 10)
    row = Adw.SpinRow(title=title, use_markup=False, adjustment=adj, digits=digits)
    if subtitle:
        row.set_subtitle(subtitle)
    row.set_value(float(obj.get(key, lo)))

    def cb(r, _p):
        v = r.get_value()
        obj[key] = int(v) if digits == 0 else round(v, digits)
        on_change()
    row.connect("notify::value", cb)
    return row


def entry_row(title, obj, key, on_change):
    row = Adw.EntryRow(title=title, use_markup=False)
    row.set_text(str(obj.get(key, "")))

    def cb(r):
        obj[key] = r.get_text()
        on_change()
    row.connect("changed", cb)
    return row


def combo_row(title, obj, key, options, on_change, labels=None, subtitle=None):
    """options: list of stored values; labels: optional display strings."""
    model = Gtk.StringList.new(labels or [str(o) for o in options])
    row = Adw.ComboRow(title=title, use_markup=False, model=model)
    if subtitle:
        row.set_subtitle(subtitle)
    cur = obj.get(key)
    if cur in options:
        row.set_selected(options.index(cur))

    def cb(r, _p):
        idx = r.get_selected()
        if 0 <= idx < len(options):
            obj[key] = options[idx]
            on_change()
    row.connect("notify::selected", cb)
    return row


def color_row(title, obj, key, on_change, subtitle=None):
    row = Adw.ActionRow(title=title, use_markup=False)
    if subtitle:
        row.set_subtitle(subtitle)
    btn = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=True), valign=Gtk.Align.CENTER)
    btn.set_rgba(rgba(obj.get(key)))
    label = Gtk.Label(label=obj.get(key, ""), css_classes=["dim-label", "gos-mono"])

    def cb(b, _p):
        obj[key] = hexcolor(b.get_rgba())
        label.set_label(obj[key])
        on_change()
    btn.connect("notify::rgba", cb)
    row.add_suffix(label)
    row.add_suffix(btn)
    return row


def icon_button(icon, tooltip, cb, *css):
    b = Gtk.Button(icon_name=icon, tooltip_text=tooltip, valign=Gtk.Align.CENTER,
                   css_classes=["flat", *css])
    b.connect("clicked", lambda *_: cb())
    return b


def page(title, icon, *groups):
    p = Adw.PreferencesPage(title=title, icon_name=icon)
    for g in groups:
        p.add(g)
    return p


def group(title=None, description=None, *rows):
    g = Adw.PreferencesGroup()
    if title:
        g.set_title(GLib.markup_escape_text(title))
    if description:
        g.set_description(GLib.markup_escape_text(description))
    for r in rows:
        g.add(r)
    return g


def toast(overlay: Adw.ToastOverlay, text: str, timeout=3):
    t = Adw.Toast(title=GLib.markup_escape_text(text))
    t.set_timeout(timeout)
    overlay.add_toast(t)


class SidebarWindow(Adw.ApplicationWindow):
    """A window with a navigation sidebar on the left and content pages on the right."""

    def __init__(self, app, title, width=1100, height=760):
        super().__init__(application=app, title=title, default_width=width, default_height=height,
                         width_request=360, height_request=320)
        self.toasts = Adw.ToastOverlay()
        self.split = Adw.NavigationSplitView()
        self.split.set_min_sidebar_width(220)
        self.split.set_max_sidebar_width(280)
        self.toasts.set_child(self.split)
        self.set_content(self.toasts)

        self.sidebar_list = Gtk.ListBox(css_classes=["navigation-sidebar"])
        self.sidebar_list.connect("row-selected", self._on_select)
        side_tb = Adw.ToolbarView()
        self.side_header = Adw.HeaderBar()
        side_tb.add_top_bar(self.side_header)
        sc = Gtk.ScrolledWindow(vexpand=True)
        sc.set_child(self.sidebar_list)
        side_tb.set_content(sc)
        self.split.set_sidebar(Adw.NavigationPage(title=title, child=side_tb))

        self.content_header = Adw.HeaderBar()
        self.content_tb = Adw.ToolbarView()
        self.content_tb.add_top_bar(self.content_header)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.content_tb.set_content(self.stack)
        self.content_page = Adw.NavigationPage(title=title, child=self.content_tb)
        self.split.set_content(self.content_page)

        bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 640sp"))
        bp.add_setter(self.split, "collapsed", True)
        self.add_breakpoint(bp)
        self._pages = []
        self.page_shown_hooks = {}

    def add_page(self, name, title, icon, widget):
        self.stack.add_named(widget, name)
        row = Gtk.ListBoxRow()
        box = Gtk.Box(spacing=12, margin_top=8, margin_bottom=8, margin_start=6, margin_end=6)
        box.append(Gtk.Image(icon_name=icon))
        box.append(Gtk.Label(label=title, xalign=0))
        row.set_child(box)
        row._gos = (name, title)
        self.sidebar_list.append(row)
        self._pages.append(name)
        if len(self._pages) == 1:
            self.sidebar_list.select_row(row)

    def show_page(self, name):
        for i, n in enumerate(self._pages):
            if n == name:
                self.sidebar_list.select_row(self.sidebar_list.get_row_at_index(i))

    def _on_select(self, _lb, row):
        if not row:
            return
        name, title = row._gos
        self.stack.set_visible_child_name(name)
        self.content_page.set_title(title)
        self.split.set_show_content(True)
        hook = self.page_shown_hooks.get(name)
        if hook:
            hook()


def run_app(app_id, build_window, argv=None):
    app = Adw.Application(application_id=app_id, flags=Gio.ApplicationFlags.NON_UNIQUE)

    def activate(a):
        apply_theme()
        win = build_window(a)
        win.present()
    app.connect("activate", activate)
    return app.run(argv or [])
