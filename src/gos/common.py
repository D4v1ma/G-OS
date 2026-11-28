"""Small helpers shared by every G-OS tool (no GUI imports here)."""
import json
import os
import shutil
import subprocess
from pathlib import Path

ACCENT = "#a855f7"
DATA_DIR = Path(os.environ.get("GOS_DATA_DIR", "/usr/share/gos"))


def config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))


def gos_state_dir() -> Path:
    p = config_home() / "gos"
    p.mkdir(parents=True, exist_ok=True)
    return p


def load_json(path: Path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def save_json(path: Path, data) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)


def write_atomic(path: Path, text: str, backup: bool = True) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.exists() and not path.with_suffix(path.suffix + ".bak").exists():
        shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text)
    tmp.replace(path)


def run(cmd, check=False, **kw) -> subprocess.CompletedProcess:
    """Run a command, capture text output, never raise on a missing binary."""
    try:
        return subprocess.run(cmd, text=True, capture_output=True, check=check, **kw)
    except FileNotFoundError as e:
        return subprocess.CompletedProcess(cmd, 127, "", str(e))


def have(binary: str) -> bool:
    return shutil.which(binary) is not None


def logo_path() -> str:
    for p in (DATA_DIR / "logo.svg", Path(__file__).resolve().parents[2] / "branding" / "logo.svg"):
        if p.exists():
            return str(p)
    return ""
