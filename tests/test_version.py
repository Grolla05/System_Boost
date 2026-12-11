"""App version (VERSION file) and installed-vs-dev detection."""
import re
import sys
from pathlib import Path

from backend import version

ROOT = Path(__file__).resolve().parent.parent


def test_version_file_at_repo_root_is_semver():
    text = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert re.fullmatch(r"\d+\.\d+\.\d+", text)


def test_read_version_from_repo_in_dev_mode():
    assert version.read_version() == (ROOT / "VERSION").read_text(encoding="utf-8").strip()


def test_read_version_from_explicit_path(tmp_path):
    (tmp_path / "VERSION").write_text("2.3.4\n", encoding="utf-8")
    assert version.read_version(tmp_path / "VERSION") == "2.3.4"


def test_read_version_missing_file_falls_back_to_dev(tmp_path):
    assert version.read_version(tmp_path / "VERSION") == version.DEV_VERSION


def test_frozen_exe_reads_version_bundled_in_meipass(tmp_path, monkeypatch):
    (tmp_path / "VERSION").write_text("1.4.0", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert version.version_file() == tmp_path / "VERSION"
    assert version.read_version() == "1.4.0"


def test_is_installed_only_for_frozen_exe_outside_dist():
    assert version.is_installed(frozen=False, executable=r"C:\Program Files\System Boost\System Boost.exe") is False
    assert version.is_installed(frozen=True, executable=r"D:\repo\dist\System Boost.exe") is False
    assert version.is_installed(frozen=True, executable=r"C:\Program Files\System Boost\System Boost.exe") is True


def test_running_tests_is_not_installed():
    assert version.is_installed() is False


def test_update_repo_points_to_project():
    assert version.UPDATE_REPO == "Grolla05/System_Boost"
