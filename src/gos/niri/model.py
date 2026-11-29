"""Structured model of a Niri config and a KDL renderer.

The visual editor edits a JSON document (~/.config/gos/niri.json); every save
renders a complete ~/.config/niri/config.kdl from it.  Anything the model does
not cover can go in `extra_kdl`, which is appended verbatim.
"""
import copy
import re

ACTIONS = [
    # (action, takes-args, human label)
    ("spawn", True, "Run a program"),
    ("close-window", False, "Close window"),
    ("toggle-overview", False, "Toggle overview"),
    ("show-hotkey-overlay", False, "Show hotkey help"),
    ("focus-column-left", False, "Focus column left"),
    ("focus-column-right", False, "Focus column right"),
    ("focus-window-up", False, "Focus window up"),
    ("focus-window-down", False, "Focus window down"),
    ("focus-window-or-workspace-down", False, "Focus window/workspace down"),
    ("focus-window-or-workspace-up", False, "Focus window/workspace up"),
    ("move-column-left", False, "Move column left"),
    ("move-column-right", False, "Move column right"),
    ("move-window-up", False, "Move window up"),
    ("move-window-down", False, "Move window down"),
    ("focus-column-first", False, "Focus first column"),
    ("focus-column-last", False, "Focus last column"),
    ("focus-workspace-up", False, "Previous workspace"),
    ("focus-workspace-down", False, "Next workspace"),
    ("move-column-to-workspace-up", False, "Move column to previous workspace"),
    ("move-column-to-workspace-down", False, "Move column to next workspace"),
    ("focus-workspace", True, "Go to workspace N"),
    ("move-column-to-workspace", True, "Move column to workspace N"),
    ("focus-monitor-left", False, "Focus monitor left"),
    ("focus-monitor-right", False, "Focus monitor right"),
    ("consume-or-expel-window-left", False, "Consume/expel window left"),
    ("consume-or-expel-window-right", False, "Consume/expel window right"),
    ("switch-preset-column-width", False, "Cycle column width"),
    ("maximize-column", False, "Maximize column"),
    ("fullscreen-window", False, "Fullscreen window"),
    ("center-column", False, "Center column"),
    ("toggle-window-floating", False, "Toggle floating"),
    ("switch-focus-between-floating-and-tiling", False, "Switch floating/tiling focus"),
    ("set-column-width", True, "Set column width (e.g. -10%)"),
    ("set-window-height", True, "Set window height (e.g. +10%)"),
    ("screenshot", False, "Screenshot (interactive)"),
    ("screenshot-screen", False, "Screenshot screen"),
    ("screenshot-window", False, "Screenshot window"),
    ("power-off-monitors", False, "Turn monitors off"),
    ("quit", False, "Quit niri"),
]
ACTION_NAMES = [a[0] for a in ACTIONS]

DEFAULT = {
    "version": 1,
    "terminal": "kitty",
    "launcher": "fuzzel",
    "input": {
        "kb_layout": "us",
        "kb_variant": "",
        "kb_options": "",
        "repeat_delay": 300,
        "repeat_rate": 40,
        "numlock": True,
        "touchpad_tap": True,
        "touchpad_natural_scroll": True,
        "touchpad_dwt": True,
        "mouse_accel_speed": 0.0,
        "focus_follows_mouse": False,
        "warp_mouse_to_focus": False,
    },
    "layout": {
        "gaps": 14,
        "center_focused_column": "never",
        "default_column_width": 0.5,
        "preset_widths": [0.33333, 0.5, 0.66667],
        "always_center_single_column": False,
        "focus_ring": {"enabled": True, "width": 3, "active": "#a855f7", "inactive": "#3b2a52",
                       "gradient": True, "gradient_to": "#6d28d9"},
        "border": {"enabled": False, "width": 2, "active": "#c084fc", "inactive": "#2a1f3d"},
        "shadow": {"enabled": True, "softness": 30, "spread": 4, "color": "#0007"},
        "struts": {"left": 0, "right": 0, "top": 0, "bottom": 0},
        "background_color": "#0b0614",
    },
    "appearance": {
        "corner_radius": 12,
        "prefer_no_csd": True,
        "animations": True,
        "animation_slowdown": 1.0,
        "inactive_opacity": 1.0,
        "cursor_theme": "Adwaita",
        "cursor_size": 24,
        "hide_hotkey_overlay": True,
    },
    "outputs": [
        # {"name": "eDP-1", "enabled": True, "scale": 1.0, "mode": "", "transform": "normal", "position": ""}
    ],
    "startup": [
        ["waybar"],
        ["swaybg", "-m", "fill", "-i", "/usr/share/gos/wallpaper.png"],
        ["mako"],
    ],
    "environment": {"QT_QPA_PLATFORM": "wayland", "ELECTRON_OZONE_PLATFORM_HINT": "auto"},
    "screenshot_path": "~/Pictures/Screenshots/Screenshot from %Y-%m-%d %H-%M-%S.png",
    "binds": [
        {"key": "Mod+Shift+Slash", "action": "show-hotkey-overlay", "args": []},
        {"key": "Mod+T", "action": "spawn", "args": ["$terminal"], "title": "Open terminal"},
        {"key": "Mod+Return", "action": "spawn", "args": ["$terminal"], "title": "Open terminal"},
        {"key": "Mod+D", "action": "spawn", "args": ["$launcher"], "title": "App launcher"},
        {"key": "Mod+E", "action": "spawn", "args": ["dolphin"], "title": "File manager"},
        {"key": "Mod+B", "action": "spawn", "args": ["zen-browser"], "title": "Browser"},
        {"key": "Mod+Comma", "action": "spawn", "args": ["gos-settings"], "title": "G-OS Settings"},
        {"key": "Mod+Alt+L", "action": "spawn", "args": ["swaylock", "-f", "-c", "0b0614"], "title": "Lock screen"},
        {"key": "Mod+Q", "action": "close-window", "args": []},
        {"key": "Mod+O", "action": "toggle-overview", "args": []},
        {"key": "Mod+Left", "action": "focus-column-left", "args": []},
        {"key": "Mod+Right", "action": "focus-column-right", "args": []},
        {"key": "Mod+Up", "action": "focus-window-up", "args": []},
        {"key": "Mod+Down", "action": "focus-window-down", "args": []},
        {"key": "Mod+H", "action": "focus-column-left", "args": []},
        {"key": "Mod+L", "action": "focus-column-right", "args": []},
        {"key": "Mod+K", "action": "focus-window-up", "args": []},
        {"key": "Mod+J", "action": "focus-window-down", "args": []},
        {"key": "Mod+Ctrl+Left", "action": "move-column-left", "args": []},
        {"key": "Mod+Ctrl+Right", "action": "move-column-right", "args": []},
        {"key": "Mod+Ctrl+Up", "action": "move-window-up", "args": []},
        {"key": "Mod+Ctrl+Down", "action": "move-window-down", "args": []},
        {"key": "Mod+Page_Down", "action": "focus-workspace-down", "args": []},
        {"key": "Mod+Page_Up", "action": "focus-workspace-up", "args": []},
        {"key": "Mod+Ctrl+Page_Down", "action": "move-column-to-workspace-down", "args": []},
        {"key": "Mod+Ctrl+Page_Up", "action": "move-column-to-workspace-up", "args": []},
        *[{"key": f"Mod+{i}", "action": "focus-workspace", "args": [str(i)]} for i in range(1, 10)],
        *[{"key": f"Mod+Ctrl+{i}", "action": "move-column-to-workspace", "args": [str(i)]} for i in range(1, 10)],
        {"key": "Mod+BracketLeft", "action": "consume-or-expel-window-left", "args": []},
        {"key": "Mod+BracketRight", "action": "consume-or-expel-window-right", "args": []},
        {"key": "Mod+R", "action": "switch-preset-column-width", "args": []},
        {"key": "Mod+F", "action": "maximize-column", "args": []},
        {"key": "Mod+Shift+F", "action": "fullscreen-window", "args": []},
        {"key": "Mod+C", "action": "center-column", "args": []},
        {"key": "Mod+V", "action": "toggle-window-floating", "args": []},
        {"key": "Mod+Minus", "action": "set-column-width", "args": ["-10%"]},
        {"key": "Mod+Equal", "action": "set-column-width", "args": ["+10%"]},
        {"key": "Print", "action": "screenshot", "args": []},
        {"key": "Ctrl+Print", "action": "screenshot-screen", "args": []},
        {"key": "Alt+Print", "action": "screenshot-window", "args": []},
        {"key": "XF86AudioRaiseVolume", "action": "spawn", "args": ["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "5%+"], "locked": True},
        {"key": "XF86AudioLowerVolume", "action": "spawn", "args": ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"], "locked": True},
        {"key": "XF86AudioMute", "action": "spawn", "args": ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"], "locked": True},
        {"key": "XF86MonBrightnessUp", "action": "spawn", "args": ["brightnessctl", "set", "5%+"], "locked": True},
        {"key": "XF86MonBrightnessDown", "action": "spawn", "args": ["brightnessctl", "set", "5%-"], "locked": True},
        {"key": "Mod+Shift+P", "action": "power-off-monitors", "args": []},
        {"key": "Mod+Shift+E", "action": "quit", "args": []},
    ],
    "window_rules": [
        {"match_app_id": "^org\\.gos\\.", "open_floating": True},
        {"match_app_id": "^pavucontrol$", "open_floating": True},
        {"match_title": "^Picture-in-Picture$", "open_floating": True},
        # games started by Steam/Proton (X11 class steam_app_<id>): fullscreen + adaptive sync
        {"match_app_id": "^steam_app_", "open_fullscreen": True, "vrr": True},
        {"match_app_id": "^gamescope$", "open_fullscreen": True, "vrr": True},
    ],
    "extra_kdl": "",
}


def default_config(terminal: str = "kitty") -> dict:
    cfg = copy.deepcopy(DEFAULT)
    cfg["terminal"] = terminal
    return cfg


def merge_defaults(cfg: dict) -> dict:
    """Fill in keys missing from an older/partial saved config."""
    out = copy.deepcopy(DEFAULT)

    def merge(dst, src):
        for k, v in src.items():
            if isinstance(v, dict) and isinstance(dst.get(k), dict):
                merge(dst[k], v)
            else:
                dst[k] = v
    merge(out, cfg or {})
    return out


# ---------------------------------------------------------------- rendering

def q(s) -> str:
    """Quote a KDL string."""
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def num(v) -> str:
    f = float(v)
    return str(int(f)) if f.is_integer() else f"{f:.5f}".rstrip("0")


def _arg(a: str, action: str) -> str:
    # workspace indices are integers; everything else is a string
    if action in ("focus-workspace", "move-column-to-workspace", "move-window-to-workspace") and re.fullmatch(r"\d+", a):
        return a
    return q(a)


def _expand(arg: str, cfg: dict) -> str:
    return arg.replace("$terminal", cfg.get("terminal", "kitty")).replace("$launcher", cfg.get("launcher", "fuzzel"))


def render(cfg: dict) -> str:
    cfg = merge_defaults(cfg)
    i, lay, app = cfg["input"], cfg["layout"], cfg["appearance"]
    L = ["// Generated by the G-OS Niri visual editor (gos-niri-editor).",
         "// Edit visually with Super+, -> Desktop, or put hand-written KDL in the",
         "// editor's \"Extra KDL\" tab: direct edits to this file are overwritten.", ""]

    # input
    L.append("input {")
    L.append("    keyboard {")
    L.append("        xkb {")
    L.append(f"            layout {q(i['kb_layout'])}")
    if i["kb_variant"]:
        L.append(f"            variant {q(i['kb_variant'])}")
    if i["kb_options"]:
        L.append(f"            options {q(i['kb_options'])}")
    L.append("        }")
    L.append(f"        repeat-delay {int(i['repeat_delay'])}")
    L.append(f"        repeat-rate {int(i['repeat_rate'])}")
    if i["numlock"]:
        L.append("        numlock")
    L.append("    }")
    L.append("    touchpad {")
    if i["touchpad_tap"]:
        L.append("        tap")
    if i["touchpad_natural_scroll"]:
        L.append("        natural-scroll")
    if i["touchpad_dwt"]:
        L.append("        dwt")
    L.append("    }")
    L.append("    mouse {")
    L.append(f"        accel-speed {num(i['mouse_accel_speed'])}")
    L.append("    }")
    # Super stays the modifier even when niri runs nested (the cage software fallback)
    L.append('    mod-key "Super"')
    L.append('    mod-key-nested "Super"')
    if i["focus_follows_mouse"]:
        L.append("    focus-follows-mouse max-scroll-amount=\"0%\"")
    if i["warp_mouse_to_focus"]:
        L.append("    warp-mouse-to-focus")
    L.append("}")
    L.append("")

    # outputs
    for o in cfg["outputs"]:
        if not o.get("name"):
            continue
        L.append(f"output {q(o['name'])} {{")
        if not o.get("enabled", True):
            L.append("    off")
        else:
            if o.get("mode"):
                L.append(f"    mode {q(o['mode'])}")
            L.append(f"    scale {num(o.get('scale', 1))}")
            if o.get("vrr"):
                # adaptive sync only while a window with the vrr rule (games) is on screen
                L.append("    variable-refresh-rate on-demand=true")
            if o.get("transform", "normal") != "normal":
                L.append(f"    transform {q(o['transform'])}")
            if o.get("position"):
                m = re.fullmatch(r"\s*(-?\d+)\s*[,x ]\s*(-?\d+)\s*", o["position"])
                if m:
                    L.append(f"    position x={m.group(1)} y={m.group(2)}")
        L.append("}")
        L.append("")

    # layout
    fr, bd, sh, st = lay["focus_ring"], lay["border"], lay["shadow"], lay["struts"]
    L.append("layout {")
    L.append(f"    gaps {int(lay['gaps'])}")
    L.append(f"    center-focused-column {q(lay['center_focused_column'])}")
    if lay["always_center_single_column"]:
        L.append("    always-center-single-column")
    L.append(f"    background-color {q(lay['background_color'])}")
    L.append("    preset-column-widths {")
    for w in lay["preset_widths"]:
        L.append(f"        proportion {num(w)}")
    L.append("    }")
    L.append(f"    default-column-width {{ proportion {num(lay['default_column_width'])}; }}")
    L.append("    focus-ring {")
    if not fr["enabled"]:
        L.append("        off")
    L.append(f"        width {num(fr['width'])}")
    if fr.get("gradient"):
        L.append(f"        active-gradient from={q(fr['active'])} to={q(fr['gradient_to'])} angle=135")
    else:
        L.append(f"        active-color {q(fr['active'])}")
    L.append(f"        inactive-color {q(fr['inactive'])}")
    L.append("    }")
    L.append("    border {")
    if not bd["enabled"]:
        L.append("        off")
    L.append(f"        width {num(bd['width'])}")
    L.append(f"        active-color {q(bd['active'])}")
    L.append(f"        inactive-color {q(bd['inactive'])}")
    L.append("    }")
    L.append("    shadow {")
    if sh["enabled"]:
        L.append("        on")
    L.append(f"        softness {int(sh['softness'])}")
    L.append(f"        spread {int(sh['spread'])}")
    L.append(f"        color {q(sh['color'])}")
    L.append("    }")
    if any(st.values()):
        L.append("    struts {")
        for side in ("left", "right", "top", "bottom"):
            if st.get(side):
                L.append(f"        {side} {int(st[side])}")
        L.append("    }")
    L.append("}")
    L.append("")

    # misc
    if app["prefer_no_csd"]:
        L.append("prefer-no-csd")
    L.append(f"screenshot-path {q(cfg['screenshot_path'])}")
    L.append("hotkey-overlay {")
    if app["hide_hotkey_overlay"]:
        L.append("    skip-at-startup")
    L.append("}")
    L.append("cursor {")
    L.append(f"    xcursor-theme {q(app['cursor_theme'])}")
    L.append(f"    xcursor-size {int(app['cursor_size'])}")
    L.append("}")
    L.append("animations {")
    if not app["animations"]:
        L.append("    off")
    else:
        L.append(f"    slowdown {num(app['animation_slowdown'])}")
    L.append("}")
    if cfg["environment"]:
        L.append("environment {")
        for k, v in cfg["environment"].items():
            L.append(f"    {k} {q(v)}")
        L.append("}")
    L.append("")

    for cmd in cfg["startup"]:
        if cmd:
            L.append("spawn-at-startup " + " ".join(q(_expand(c, cfg)) for c in cmd))
    L.append("")

    # window rules
    L.append("window-rule {")
    L.append(f"    geometry-corner-radius {num(app['corner_radius'])}")
    L.append("    clip-to-geometry true")
    L.append("}")
    if float(app["inactive_opacity"]) < 1.0:
        L.append("window-rule {")
        L.append("    match is-active=false")
        L.append(f"    opacity {num(app['inactive_opacity'])}")
        L.append("}")
    for r in cfg["window_rules"]:
        matchers = []
        if r.get("match_app_id"):
            matchers.append(f"app-id={q(r['match_app_id'])}")
        if r.get("match_title"):
            matchers.append(f"title={q(r['match_title'])}")
        if not matchers:
            continue
        L.append("window-rule {")
        L.append("    match " + " ".join(matchers))
        if r.get("open_floating"):
            L.append("    open-floating true")
        if r.get("open_maximized"):
            L.append("    open-maximized true")
        if r.get("open_fullscreen"):
            L.append("    open-fullscreen true")
        if r.get("vrr"):
            L.append("    variable-refresh-rate true")
        if r.get("opacity") not in (None, "", 1, 1.0):
            L.append(f"    opacity {num(r['opacity'])}")
        if r.get("default_width"):
            L.append(f"    default-column-width {{ proportion {num(r['default_width'])}; }}")
        for raw in r.get("raw", []):          # advanced rule lines, written verbatim
            L.append(f"    {raw}")
        L.append("}")
    L.append("")

    # binds
    L.append("binds {")
    for b in cfg["binds"]:
        key, action = b.get("key", "").strip(), b.get("action", "").strip()
        if not key or not action:
            continue
        props = []
        if b.get("title"):
            props.append(f"hotkey-overlay-title={q(b['title'])}")
        if b.get("locked"):
            props.append("allow-when-locked=true")
        if b.get("repeat") is False:
            props.append("repeat=false")
        args = " ".join(_arg(_expand(a, cfg), action) for a in b.get("args", []) if str(a) != "")
        body = f"{action} {args}".strip()
        L.append(f"    {key}{' ' + ' '.join(props) if props else ''} {{ {body}; }}")
    L.append("}")

    if cfg.get("extra_kdl", "").strip():
        L += ["", "// ---- extra KDL (hand written) ----", cfg["extra_kdl"].rstrip()]
    return "\n".join(L) + "\n"


def duplicate_keys(cfg: dict) -> list:
    seen, dup = set(), []
    for b in cfg.get("binds", []):
        k = b.get("key", "").strip().lower()
        if k in seen:
            dup.append(b["key"])
        seen.add(k)
    return dup
