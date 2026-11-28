#!/usr/bin/env python3
"""G-OS test suite (no GUI, no root).  python3 tests/run.py

If NIRI_VALIDATE points at a niri-config validator binary (or `niri` is installed)
the generated KDL is also checked by niri's real parser."""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ["GOS_DATA_DIR"] = str(ROOT / "branding")

from gos.installer import backend  # noqa: E402
from gos.installer.config import APPS, InstallConfig  # noqa: E402
from gos.niri import model as niri  # noqa: E402
from gos.waybar import model as waybar  # noqa: E402


def niri_check(text):
    """Return None if no validator is available, else (ok, message)."""
    v = os.environ.get("NIRI_VALIDATE")
    with tempfile.NamedTemporaryFile("w", suffix=".kdl", delete=False) as f:
        f.write(text)
    try:
        if v:
            r = subprocess.run([v, f.name], capture_output=True, text=True)
        elif shutil.which("niri"):
            r = subprocess.run(["niri", "validate", "-c", f.name], capture_output=True, text=True)
        else:
            return None
        return r.returncode == 0, r.stderr + r.stdout
    finally:
        os.unlink(f.name)


class Niri(unittest.TestCase):
    def variants(self):
        base = niri.default_config("kitty")
        yield "default", base
        c = copy.deepcopy(base)
        c["terminal"] = "foot"
        c["layout"]["focus_ring"]["gradient"] = False
        c["layout"]["border"]["enabled"] = True
        c["layout"]["shadow"]["enabled"] = False
        c["appearance"]["animations"] = False
        c["appearance"]["inactive_opacity"] = 0.8
        c["input"].update(focus_follows_mouse=True, warp_mouse_to_focus=True, kb_variant="intl",
                          kb_options="grp:alt_shift_toggle", numlock=False, touchpad_tap=False)
        c["layout"]["struts"]["top"] = 12
        c["outputs"] = [{"name": "eDP-1", "enabled": True, "scale": 1.5, "mode": "2560x1600@165.000",
                         "transform": "flipped-90", "position": "-1920, 0"},
                        {"name": "HDMI-A-1", "enabled": False}]
        c["window_rules"].append({"match_app_id": "^mpv$", "match_title": "x\"y", "open_maximized": True,
                                  "opacity": 0.9, "default_width": 0.5})
        c["binds"].append({"key": "Mod+Shift+Return", "action": "spawn", "args": ["sh", "-c", "echo \"hi\" | wl-copy"],
                           "title": "Quote \"test\"", "locked": True})
        c["extra_kdl"] = "gestures {\n    hot-corners { off; }\n}"
        yield "everything-flipped", c

    def test_render_and_validate(self):
        for name, cfg in self.variants():
            text = niri.render(cfg)
            self.assertIn("binds {", text, name)
            self.assertNotIn("$terminal", text, name)
            res = niri_check(text)
            if res is not None:
                self.assertTrue(res[0], f"{name}: niri rejected config:\n{res[1]}")

    def test_terminal_substitution(self):
        self.assertIn('spawn "foot"', niri.render(niri.default_config("foot")))

    def test_merge_defaults_keeps_user_values(self):
        c = niri.merge_defaults({"layout": {"gaps": 3}})
        self.assertEqual(c["layout"]["gaps"], 3)
        self.assertIn("focus_ring", c["layout"])

    def test_quoting(self):
        self.assertEqual(niri.q('a"b\\c'), '"a\\"b\\\\c"')

    def test_no_duplicate_default_keys(self):
        self.assertEqual(niri.duplicate_keys(niri.default_config()), [])


class Waybar(unittest.TestCase):
    def test_config_is_json(self):
        for pos in ("top", "bottom", "left"):
            cfg = waybar.default_config()
            cfg["position"] = pos
            text = waybar.render_config(cfg)
            data = json.loads(text.split("\n", 1)[1])
            self.assertEqual(data["position"], pos)
            for m in cfg["left"] + cfg["center"] + cfg["right"]:
                self.assertIn(m, data)

    def test_css_braces_balanced(self):
        for preset in waybar.PRESETS.values():
            cfg = waybar.default_config()
            cfg["style"].update(preset)
            css = waybar.render_css(cfg)
            self.assertEqual(css.count("{"), css.count("}"))


class Installer(unittest.TestCase):
    def cfg(self, **kw):
        c = InstallConfig(username="tester", password="pw", disk="/dev/nvme0n1", hostname="box",
                          niri_state="/nonexistent", waybar_state="/nonexistent")
        for k, v in kw.items():
            setattr(c, k, v)
        return c

    def test_problems(self):
        self.assertIn("Choose a disk", InstallConfig().problems())
        c = self.cfg(bootloader="grub")
        self.assertEqual(c.problems(), [])
        c = self.cfg(bootloader="grub", disk_gb=10)
        self.assertTrue(any("too small" in p for p in c.problems()))
        self.assertEqual(self.cfg(bootloader="grub", disk_gb=64).problems(), [])

    def test_packages(self):
        repo, aur = self.cfg(terminal="foot").packages("amd", "amd")
        self.assertIn("foot", repo)
        self.assertNotIn("kitty", repo)
        self.assertIn("amd-ucode", repo)
        self.assertIn("lib32-vulkan-radeon", repo)
        self.assertIn("zen-browser-bin", aur)
        repo, aur = self.cfg(apps=["mpv"]).packages("nvidia", "intel")
        self.assertIn("nvidia-open-dkms", repo)
        self.assertNotIn("lib32-nvidia-utils", repo)
        self.assertNotIn("spotify", aur)
        self.assertEqual(len(repo), len(set(repo)))

    def test_part_path(self):
        self.assertEqual(backend.part_path("/dev/nvme0n1", 2), "/dev/nvme0n1p2")
        self.assertEqual(backend.part_path("/dev/sda", 1), "/dev/sda1")
        self.assertEqual(backend.part_path("/dev/mmcblk0", 1), "/dev/mmcblk0p1")

    def test_dry_run_all_steps(self):
        for kw in ({}, {"encrypt": True, "encrypt_password": "x", "bootloader": "grub", "filesystem": "ext4",
                        "bedrock": False, "terminal": "foot", "pkg_mode": "source"}):
            lines = []
            backend.Installer(self.cfg(**kw), lambda t, raw=False: lines.append(t), dry_run=True).run()
            log = "\n".join(lines)
            self.assertIn("pacstrap", log)
            self.assertIn("G-OS is installed", log)
            if kw.get("encrypt"):
                self.assertIn("luksFormat", log)
                self.assertIn("grub-install", log)
            else:
                self.assertIn("bootctl install", log)
                self.assertIn("gos-bedrock-hijack.service", log)

    def test_catalogue_matches_request(self):
        for app in ("lazyvim", "zen", "claude", "github", "netflix", "mpv", "vlc", "steam", "vesktop",
                    "dolphin", "spotify"):
            self.assertIn(app, APPS)


class Assets(unittest.TestCase):
    def test_files_exist(self):
        for f in ("branding/logo.svg", "branding/logo.ansi", "branding/wallpaper-live.svg",
                  "src/bin/installgos", "src/bin/gemerge", "src/bin/gpkg", "build.sh"):
            self.assertTrue((ROOT / f).exists(), f)

    def test_live_wallpaper_text(self):
        svg = (ROOT / "branding/wallpaper-live.svg").read_text()
        self.assertIn("installgos", svg)
        self.assertIn("in the terminal to start the G-OS install", svg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
