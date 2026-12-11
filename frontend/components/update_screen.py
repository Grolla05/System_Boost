"""'ATUALIZAÇÃO DISPONÍVEL!!' screen, shown when the guided menu opens.

Appears when the latest GitHub Release is newer than the installed VERSION
(`backend.updater.check_available`). Enter installs (the menu then quits so the setup can
replace the exe); Esc snoozes that version for 24 h. Other keys do nothing, so a stray key
typed while the app was starting can't trigger an install.
"""
from rich import box
from rich.align import Align
from rich.console import Console, Group
from rich.panel import Panel
from rich.text import Text

from ._terminal import ESC_KEYS, _read_single_key, clear_screen

HEADLINE = "ATUALIZAÇÃO DISPONÍVEL!!"
PROMPT = "Enter para instalar · Esc para adiar 24 h"
HINT = "Setup baixado do Release do GitHub, SHA-256 e assinatura conferidos antes de instalar."
ENTER_KEYS = (b"\r", b"\n", "\r", "\n")


def version_line(current, latest):
    return f"instalada v{current}  ──▶  nova v{latest}"


def _render(console: Console, current, latest):
    body = Group(
        Align.center(Text(HEADLINE, style="bold accent")),
        Text(""),
        Align.center(Text(version_line(current, latest), style="bold")),
        Text(""),
        Align.center(Text(HINT, style="dim")),
        Text(""),
        Align.center(Text(f"{PROMPT} ▌", style="accent")),
    )
    console.print(Panel(
        body, title="[bold accent]System Boost · UPDATE[/bold accent]", box=box.DOUBLE,
        border_style="accent", padding=(1, 4), expand=False,
    ))


def display_update_available(console: Console, current, latest, read_key=None):
    """Shows the screen and waits for Enter (True: install) or Esc (False: snooze)."""
    read_key = read_key or _read_single_key
    clear_screen(console)
    _render(console, current, latest)
    while True:
        key = read_key()
        if key in ENTER_KEYS:
            return True
        if key in ESC_KEYS:
            return False


def display_update_notice(console: Console, message):
    """One status line of the update flow (downloading, installing, failed, updated)."""
    console.print(f"[accent]⟳[/accent] {message}")
