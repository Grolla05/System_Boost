"""'ATUALIZAÇÃO DISPONÍVEL!!' screen: Enter installs, Esc snoozes, other keys are ignored."""
from rich.console import Console

from frontend.components import update_screen
from frontend.palettes import get_theme


def _console():
    return Console(record=True, width=100, force_terminal=False, theme=get_theme("dmg"))


def _keys(*keys):
    it = iter(keys)
    return lambda: next(it)


def test_enter_accepts_and_shows_versions():
    console = _console()
    assert update_screen.display_update_available(console, "1.0.0", "1.2.0", read_key=_keys(b"\r")) is True
    text = console.export_text()
    assert update_screen.HEADLINE in text
    assert "v1.0.0" in text and "v1.2.0" in text
    assert "Enter" in text and "Esc" in text


def test_esc_declines():
    assert update_screen.display_update_available(_console(), "1.0.0", "1.2.0", read_key=_keys(b"\x1b")) is False


def test_other_keys_are_ignored_until_enter_or_esc():
    keys = _keys(b"a", b" ", b"x", b"\x1b")
    assert update_screen.display_update_available(_console(), "1.0.0", "1.2.0", read_key=keys) is False
    keys = _keys(b"q", "\n")
    assert update_screen.display_update_available(_console(), "1.0.0", "1.2.0", read_key=keys) is True


def test_version_line():
    assert update_screen.version_line("1.0.0", "1.2.0") == "instalada v1.0.0  ──▶  nova v1.2.0"


def test_notice_prints_message():
    console = _console()
    update_screen.display_update_notice(console, "Baixando a versão 1.2.0")
    assert "Baixando a versão 1.2.0" in console.export_text()
