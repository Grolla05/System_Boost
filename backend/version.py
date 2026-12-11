"""App version (the VERSION file) and installed-vs-dev detection.

VERSION at the repo root is the single source of truth: `build.py` stamps it into the exe's
version resource and bundles the file itself (`--add-data`), so the frozen exe reads it from
`sys._MEIPASS`. The release workflow writes the published version back into it.
"""
import sys
from pathlib import Path

DEV_VERSION = "0.0.0-dev"
UPDATE_REPO = "Grolla05/System_Boost"
_ROOT = Path(__file__).resolve().parent.parent


def version_file():
    """Path of the VERSION file: bundled next to the code in a frozen exe, repo root otherwise."""
    if getattr(sys, "frozen", False) and getattr(sys, "_MEIPASS", None):
        return Path(sys._MEIPASS) / "VERSION"
    return _ROOT / "VERSION"


def read_version(path=None):
    """'1.2.3', or DEV_VERSION when the file is missing or unreadable."""
    try:
        text = Path(path or version_file()).read_text(encoding="utf-8").strip()
    except OSError:
        return DEV_VERSION
    return text or DEV_VERSION


def is_installed(frozen=None, executable=None):
    """True only for the exe the setup installed: a local `dist/` build or `python main.py`
    updates through build/git, never through the Releases."""
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    if not frozen:
        return False
    executable = sys.executable if executable is None else executable
    return Path(executable).parent.name.lower() != "dist"
