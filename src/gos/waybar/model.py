"""Waybar config/style model for the G-OS Waybar settings app."""
import copy
import json

# module id -> (label, default config)
MODULES = {
    "custom/gos": ("G-OS menu button", {
        "format": "G", "tooltip-format": "G-OS — click: apps, right-click: settings",
        "on-click": "fuzzel", "on-click-right": "gos-settings"}),
    "niri/workspaces": ("Workspaces", {"format": "{index}", "on-click": "activate"}),
    "niri/window": ("Focused window title", {"format": "{title}", "max-length": 60, "separate-outputs": True}),
    "niri/language": ("Keyboard layout", {"format": "{short}"}),
    "clock": ("Clock", {"format": "{:%a %d %b  %H:%M}", "tooltip-format": "<tt>{calendar}</tt>",
                        "calendar": {"mode": "month"}}),
    "pulseaudio": ("Volume", {"format": "{icon} {volume}%", "format-muted": "󰝟 muted",
                              "format-icons": {"default": ["󰕿", "󰖀", "󰕾"]},
                              "on-click": "pavucontrol", "on-click-right": "wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle"}),
    "network": ("Network", {"format-wifi": "󰤨 {essid}", "format-ethernet": "󰈀 wired",
                            "format-disconnected": "󰤭 offline", "tooltip-format": "{ifname} {ipaddr}",
                            "on-click": "gos-settings --page network"}),
    "bluetooth": ("Bluetooth", {"format": "󰂯", "format-connected": "󰂱 {num_connections}",
                                "format-off": "󰂲", "on-click": "gos-settings --page bluetooth"}),
    "battery": ("Battery", {"format": "{icon} {capacity}%", "format-charging": "󰂄 {capacity}%",
                            "format-icons": ["󰁺", "󰁼", "󰁾", "󰂀", "󰁹"],
                            "states": {"warning": 25, "critical": 10}}),
    "backlight": ("Screen brightness", {"format": "󰃟 {percent}%"}),
    "cpu": ("CPU usage", {"format": "󰍛 {usage}%", "interval": 3}),
    "memory": ("Memory usage", {"format": "󰘚 {percentage}%", "interval": 5}),
    "temperature": ("Temperature", {"format": " {temperatureC}°C", "critical-threshold": 85}),
    "disk": ("Disk usage", {"format": "󰋊 {percentage_used}%", "path": "/"}),
    "mpris": ("Media player", {"format": "{player_icon} {title}", "max-length": 40,
                               "player-icons": {"default": "󰐊", "spotify": "", "mpv": "󰐹"}}),
    "tray": ("System tray", {"spacing": 8, "icon-size": 16}),
    "idle_inhibitor": ("Caffeine (idle inhibitor)", {"format": "{icon}",
                                                     "format-icons": {"activated": "󰅶", "deactivated": "󰾪"}}),
    "power-profiles-daemon": ("Power profile", {"format": "{icon}",
                                                "format-icons": {"performance": "󰓅", "balanced": "󰾅",
                                                                 "power-saver": "󰾆", "default": "󰾅"}}),
    "custom/updates": ("Pending updates", {"exec": "gpkg count-updates", "interval": 1800,
                                           "format": "󰏗 {}", "on-click": "gos-settings --page updates",
                                           "hide-empty-text": True}),
    "custom/power": ("Power menu", {"format": "⏻", "tooltip": False, "on-click": "gos-power-menu"}),
}

PRESETS = {
    "G-OS Floating": {"floating": True, "radius": 14, "bg": "#140b22", "bg_opacity": 0.82,
                      "module_bg": "#a855f7", "module_bg_opacity": 0.12, "fg": "#efe4ff",
                      "accent": "#c084fc", "margin": 8, "height": 34, "border_width": 1},
    "Solid": {"floating": False, "radius": 0, "bg": "#0e0818", "bg_opacity": 1.0,
              "module_bg": "#000000", "module_bg_opacity": 0.0, "fg": "#e9d5ff",
              "accent": "#a855f7", "margin": 0, "height": 30, "border_width": 0},
    "Minimal glass": {"floating": True, "radius": 22, "bg": "#000000", "bg_opacity": 0.35,
                      "module_bg": "#ffffff", "module_bg_opacity": 0.0, "fg": "#ffffff",
                      "accent": "#d8b4fe", "margin": 10, "height": 32, "border_width": 0},
}

DEFAULT = {
    "version": 1,
    "position": "top",
    "layer": "top",
    "spacing": 6,
    "left": ["custom/gos", "niri/workspaces", "niri/window"],
    "center": ["clock"],
    "right": ["mpris", "tray", "custom/updates", "pulseaudio", "network", "bluetooth", "battery", "custom/power"],
    "style": {
        "font_family": "Inter, JetBrainsMono Nerd Font",
        "font_size": 13,
        "font_weight": 600,
        **PRESETS["G-OS Floating"],
    },
    "overrides": {},          # module id -> dict merged over the module defaults
    "clock_24h": True,
    "extra_css": "",
}


def default_config() -> dict:
    return copy.deepcopy(DEFAULT)


def merge_defaults(cfg):
    out = copy.deepcopy(DEFAULT)
    for k, v in (cfg or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    return out


def _rgba(hexs: str, alpha: float) -> str:
    h = hexs.lstrip("#")[:6]
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha:.2f})"


def render_config(cfg) -> str:
    cfg = merge_defaults(cfg)
    s = cfg["style"]
    vertical = cfg["position"] in ("left", "right")
    out = {
        "layer": cfg["layer"],
        "position": cfg["position"],
        ("width" if vertical else "height"): int(s["height"]),
        "spacing": int(cfg["spacing"]),
        "modules-left": cfg["left"],
        "modules-center": cfg["center"],
        "modules-right": cfg["right"],
    }
    if s["floating"]:
        m = int(s["margin"])
        out.update({"margin-top": m if cfg["position"] != "bottom" else 0,
                    "margin-bottom": m if cfg["position"] == "bottom" else 0,
                    "margin-left": m, "margin-right": m})
    for mod in cfg["left"] + cfg["center"] + cfg["right"]:
        base = copy.deepcopy(MODULES.get(mod, (mod, {}))[1])
        base.update(cfg["overrides"].get(mod, {}))
        if mod == "clock" and not cfg["clock_24h"]:
            base["format"] = base["format"].replace("%H:%M", "%I:%M %p")
        out[mod] = base
    return "// Generated by G-OS Waybar Settings (gos-waybar-settings). Edits here are overwritten.\n" + \
        json.dumps(out, indent=2, ensure_ascii=False) + "\n"


def render_css(cfg) -> str:
    cfg = merge_defaults(cfg)
    s = cfg["style"]
    radius = int(s["radius"])
    bg = _rgba(s["bg"], float(s["bg_opacity"]))
    mbg = _rgba(s["module_bg"], float(s["module_bg_opacity"]))
    border = f"{int(s['border_width'])}px solid {_rgba(s['accent'], 0.35)}" if int(s["border_width"]) else "none"
    css = f"""/* Generated by G-OS Waybar Settings. Put custom rules in the app's "Custom CSS" box. */
* {{
    font-family: {', '.join(chr(34) + f.strip() + chr(34) for f in s['font_family'].split(',') if f.strip())};
    font-size: {int(s['font_size'])}px;
    font-weight: {int(s['font_weight'])};
    min-height: 0;
}}
window#waybar {{
    background: {bg if not s['floating'] else 'transparent'};
    color: {s['fg']};
}}
window#waybar > box {{
    background: {bg};
    border-radius: {radius if s['floating'] else 0}px;
    border: {border if s['floating'] else 'none'};
    padding: 0 6px;
}}
tooltip {{ background: {_rgba(s['bg'], 0.96)}; border: 1px solid {_rgba(s['accent'], .4)}; border-radius: 10px; }}
tooltip label {{ color: {s['fg']}; }}
.modules-left > widget > *, .modules-center > widget > *, .modules-right > widget > * {{
    background: {mbg};
    border-radius: {max(0, radius - 4)}px;
    padding: 0 10px;
    margin: 4px 0;
    color: {s['fg']};
}}
#custom-gos {{ color: {s['accent']}; font-size: {int(s['font_size']) + 4}px; font-weight: 900; padding: 0 12px 0 10px; }}
#workspaces button {{ color: {_rgba(s['fg'], .55) if s['fg'].startswith('#') else s['fg']}; padding: 0 6px; border-radius: {max(0, radius - 6)}px; }}
#workspaces button.active, #workspaces button.focused {{ color: #ffffff; background: {s['accent']}; }}
#workspaces button:hover {{ background: {_rgba(s['accent'], .3)}; box-shadow: none; }}
#clock {{ font-weight: 700; }}
#battery.warning {{ color: #fbbf24; }}
#battery.critical {{ color: #f87171; }}
#pulseaudio.muted, #network.disconnected {{ color: {_rgba(s['fg'], .5)}; }}
#custom-power {{ color: #f472b6; }}
"""
    if cfg.get("extra_css", "").strip():
        css += "\n/* custom */\n" + cfg["extra_css"].rstrip() + "\n"
    return css
