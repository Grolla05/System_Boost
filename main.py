import argparse
import sys

from backend.privileges import is_admin
from backend.tweaks.catalog import get_tweak
from backend.cleaner import (
    ADMIN_ONLY_PATHS, CLEAN_RULES, COMMAND_CLEANUPS, get_temp_paths, clean_directory, format_size, run_command_cleanup,
)
from backend.tweaks.state_store import StateCorruptError
from backend.tweaks import list_status, list_applied, apply_tweak, undo_tweak, undo_all, TweakError
from backend import profiles
from backend.logger import get_logger, setup_logging
from backend.drivers import update_all_drivers
from backend.hardware import get_machine_info
from backend.restore_point import create_restore_point
from backend import updater
from backend.version import read_version
from frontend.cli import (
    EXIT_CHOICE,
    INFO_CHOICE,
    UNDO_CHOICE,
    show_clean_confirm,
    show_driver_confirm,
    show_undo_confirm,
    show_undo_empty,
    show_undo_results,
    show_machine_info,
    format_driver_summary,
    console,
    show_welcome,
    show_mission_log,
    show_completion,
    show_tweak_list,
    show_tweak_success,
    show_tweak_error,
    show_undo_all_results,
    show_level_menu,
    show_level_summary,
    show_level_completion,
    show_update_available,
    show_update_notice,
    set_sound_enabled,
    apply_palette,
)

log = get_logger("main")

PATH_CHOICES = (
    "User Temp", "System Temp", "Prefetch", "SquirrelTemp", "Gradle Cache", "Go Build Cache", "User Cache",
)
COMMANDS = ("menu", "clean", "list", "apply", "undo", "info", "update", "version")


def parse_args(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv:
        argv = ["menu"]
    elif argv[0] not in COMMANDS and argv[0] not in ("-h", "--help") and {"-n", "--dry-run"} & set(argv):
        argv = ["clean"] + argv  # only a simulation may omit the subcommand: nothing is deleted

    parser = argparse.ArgumentParser(prog="boost", description="WinCleaner / System Boost")
    subparsers = parser.add_subparsers(dest="command", required=True)

    menu_parser = subparsers.add_parser("menu", help="Fluxo guiado: escolha um nível de otimização")
    menu_parser.add_argument("-y", "--yes", action="store_true", help="Pula confirmações (uso automatizado)")
    menu_parser.add_argument("--level", choices=profiles.LEVEL_ORDER, help="Roda este nível sem abrir o menu")
    menu_parser.add_argument("--drivers", action="store_true", help="Atualiza drivers ao final, sem perguntar")
    menu_parser.add_argument("--no-drivers", action="store_true", help="Não atualiza drivers ao final")
    menu_parser.add_argument("--no-sound", action="store_true", help="Desativa efeitos sonoros retrô 8-bit")
    menu_parser.add_argument("-p", "--palette", choices=("dmg", "pocket", "arcade"), help="Escolhe a paleta de cores retrô")

    clean_parser = subparsers.add_parser("clean", help="Limpa arquivos temporários do Windows")
    clean_parser.add_argument("-n", "--dry-run", action="store_true", help="Simula a limpeza sem apagar nada")
    clean_parser.add_argument("--paths", nargs="+", choices=PATH_CHOICES, help="Restringe a limpeza a pastas específicas")
    clean_parser.add_argument("-y", "--yes", action="store_true", help="Pula telas de confirmação (uso automatizado)")
    clean_parser.add_argument("--no-close", action="store_true", help="Não fecha o terminal ao final")
    clean_parser.add_argument("--drivers", action="store_true", help="Atualiza drivers ao final, sem perguntar")
    clean_parser.add_argument("--no-drivers", action="store_true", help="Não atualiza drivers ao final")
    clean_parser.add_argument("--no-sound", action="store_true", help="Desativa efeitos sonoros retrô 8-bit")
    clean_parser.add_argument("-p", "--palette", choices=("dmg", "pocket", "arcade"), help="Escolhe a paleta de cores retrô")

    subparsers.add_parser("info", help="Mostra a ficha da máquina (Windows, CPU, RAM, GPU, disco, tipo)")

    subparsers.add_parser("list", help="Lista os ajustes reversíveis disponíveis e seu estado atual")

    apply_parser = subparsers.add_parser("apply", help="Aplica um ajuste reversível")
    apply_parser.add_argument("tweak_id")

    undo_parser = subparsers.add_parser("undo", help="Desfaz um ajuste aplicado")
    undo_parser.add_argument("tweak_id", nargs="?")
    undo_parser.add_argument("--all", action="store_true")

    update_parser = subparsers.add_parser("update", help="Atualiza pelo último Release do GitHub")
    update_mode = update_parser.add_mutually_exclusive_group()
    update_mode.add_argument("--check", action="store_true", help="Só verifica se há versão nova")
    update_mode.add_argument("--enable", action="store_true", help="Liga a verificação automática ao abrir o menu")
    update_mode.add_argument("--disable", action="store_true", help="Desliga a verificação automática")

    subparsers.add_parser("version", help="Mostra a versão instalada")

    args = parser.parse_args(argv)
    if args.command == "undo" and not args.all and not args.tweak_id:
        parser.error("undo requer um tweak_id ou --all")
    return args


_LOG_STATUS = {True: "ok", False: "fail", None: "skip", "already": "already"}


def _tweak_label(tweak_id):
    try:
        return get_tweak(tweak_id).label
    except TweakError:
        return tweak_id


def _tweak_event_handler(mlog):
    """Adapts profiles.apply_level_tweaks events to mission-log lines."""
    def handle(tweak_id, status, note):
        if status == "running":
            mlog.start(tweak_id, _tweak_label(tweak_id))
        elif status == "item":
            mlog.item(note)
        else:
            mlog.finish(tweak_id, _LOG_STATUS[status], note, text=_tweak_label(tweak_id))
    return handle


def _clean_with_log(mlog, paths, dry_run=False, commands=()):
    """Cleans each folder, then runs each command cleanup, logging one line per item.
    Returns (total_formatted, total_bytes)."""
    total = 0
    for cleanup_id in commands:
        label = COMMAND_CLEANUPS[cleanup_id][0]
        key = f"clean:{cleanup_id}"
        mlog.start(key, f"{'Analisando' if dry_run else 'Limpando'} {label}")
        try:
            status, freed = run_command_cleanup(cleanup_id, dry_run=dry_run)
        except Exception as exc:
            log.exception("limpeza '%s': erro inesperado", cleanup_id)
            mlog.finish(key, "fail", str(exc))
            continue
        if status == "skip":
            mlog.finish(key, "skip", "não instalado")
        elif status == "fail":
            mlog.finish(key, "fail", "falhou")
        else:
            total += freed
            mlog.finish(key, "ok", f"{format_size(freed)} {'seriam liberados' if dry_run else 'liberados'}")
    for name, path in paths.items():
        key = f"clean:{name}"
        mlog.start(key, f"{'Analisando' if dry_run else 'Limpando'} {name}")
        try:
            freed = clean_directory(path, lambda n: None, dry_run=dry_run, **CLEAN_RULES.get(name, {}))
        except Exception as exc:
            log.exception("limpeza '%s': erro inesperado", name)
            mlog.finish(key, "fail", str(exc))
            continue
        total += freed
        mlog.finish(key, "ok", f"{format_size(freed)} {'seriam liberados' if dry_run else 'liberados'}")
    return format_size(total), total


def _wants_drivers(args, dry_run=False):
    """Drivers only change with explicit consent: --drivers or a yes at the prompt; -y never implies it."""
    if args.no_drivers:
        return False
    if args.drivers or dry_run:  # a dry run only lists what is pending
        return True
    return False if args.yes else show_driver_confirm()


def _restore_point_step(mlog):
    """Takes a restore point; a failure is shown but doesn't stop the run."""
    mlog.start("restore", "Criando ponto de restauração")
    ok, note = create_restore_point()
    mlog.finish("restore", "ok" if ok else "warn", note)


def _run_driver_step(args, mlog, dry_run=False):
    """Final step of menu/clean: scan devices and update drivers, one mission-log line per driver."""
    if args.no_drivers:
        log.info("etapa drivers: ignorada (--no-drivers)")
        return None
    log.info("etapa drivers: iniciando")
    try:
        results, reboot_required = _update_drivers_logged(mlog, dry_run)
    except Exception as exc:
        log.exception("etapa drivers: erro inesperado")
        if mlog.is_running("drivers"):
            mlog.finish("drivers", "fail", str(exc))
        return f"[danger]Drivers: erro inesperado: {exc}[/danger]"
    return format_driver_summary(results, reboot_required)


def _update_drivers_logged(mlog, dry_run):
    """Runs update_all_drivers writing one mission-log line per driver."""
    mlog.start("drivers", "Drivers: buscando no Windows Update")

    def on_scan(total):
        mlog.finish("drivers", "ok", f"{total} pendente(s)" if total else "nenhuma atualização pendente")

    def on_item(title):
        mlog.start(f"driver:{title}", f"Atualizando: {title[:60]}")

    def on_result(title, status, note):
        mlog.finish(f"driver:{title}", _LOG_STATUS[status], note)

    notices = []

    def on_notice(message):
        notices.append(message)
        mlog.finish(f"notice:{len(notices)}", "warn", text=message)

    results, reboot_required = update_all_drivers(
        progress_callback=on_item, on_scan=on_scan, dry_run=dry_run, on_result=on_result,
        on_notice=on_notice,
    )
    if mlog.is_running("drivers"):  # skipped (no admin) or scan failed: no callbacks fired
        _, status, note = results[0]
        mlog.finish("drivers", _LOG_STATUS[status], note)
    return results, reboot_required


def _run_undo_flow(args):
    """Menu option 6: confirm, revert every applied tweak, show the result, return to the menu."""
    applied = list_applied()
    if not applied:
        log.info("menu: desfazer — nenhum ajuste aplicado")
        show_undo_empty(wait=not args.yes)
        return
    if not args.yes and not show_undo_confirm(applied, is_admin()):
        log.info("menu: desfazer — usuário cancelou na confirmação")
        return
    log.info("menu: desfazendo %d ajuste(s)", len(applied))
    try:
        results = undo_all()
    except Exception as exc:
        log.exception("menu: desfazer — erro inesperado")
        show_tweak_error(f"Erro inesperado ao desfazer ajustes: {exc}")
        return
    log.info("menu: desfazer — resultados=%s", results)
    show_undo_results(results, wait=not args.yes)


def _offer_update(args):
    """Start of the guided menu: report a finished update, then offer a newer Release.

    Returns True when the setup was launched: the menu must quit so it can replace the exe.
    Skipped with -y (scripted runs) and outside the installed exe.
    """
    if args.yes or not updater.installed():
        return False
    updater.announce_result(show_update_notice)
    with console.status("[accent]Procurando atualização...[/accent]"):
        available = updater.check_available()
    if not available:
        return False
    if not show_update_available(available["current"], available["version"]):
        log.info("update: v%s adiada pelo usuário", available["version"])
        updater.snooze(available["version"])
        return False
    updater.clear_snooze()
    status = updater.install_latest(show_update_notice)
    log.info("update: status=%s", status)
    return status == "installing"


def cmd_menu(args):
    """Runs the guided flow: welcome -> level menu -> confirm -> execute -> completion.

    The menu's last two options show the machine spec sheet and revert applied tweaks; both
    return to the menu. ESC on the completion screen loops back to the level menu; Enter (or -y) exits.
    """
    if _offer_update(args):
        return

    show_welcome(skip_wait=args.yes)

    machine_info = None  # read lazily, once: the PowerShell/CIM query takes a couple of seconds

    def read_machine():
        nonlocal machine_info
        if machine_info is None:
            log.info("menu: lendo ficha da máquina")
            with console.status("[accent]Lendo hardware...[/accent]"):
                machine_info = get_machine_info()
        return machine_info

    preset_level = args.level
    while True:
        level_id, preset_level = preset_level or show_level_menu(), None
        if level_id == EXIT_CHOICE:
            log.info("menu: usuário saiu")
            return
        if level_id == INFO_CHOICE:
            show_machine_info(read_machine(), wait=True)
            continue
        if level_id == UNDO_CHOICE:
            _run_undo_flow(args)
            continue
        log.info("menu: nível escolhido='%s'", level_id)
        machine = read_machine()
        clean_paths = profiles.resolve_clean_paths(level_id, machine)
        clean_commands = profiles.LEVELS[level_id]["clean_commands"]
        applicable_ids, skipped_ids = profiles.resolve_tweak_plan(level_id, machine)

        if not args.yes:
            proceed = show_level_summary(
                level_id, clean_paths, applicable_ids, skipped_ids, clean_commands,
                machine_notes=profiles.machine_notes(level_id, machine),
            )
            if not proceed:
                log.info("menu: usuário cancelou na confirmação")
                return
        drivers = _wants_drivers(args)

        level_label = profiles.LEVELS[level_id]["label"]
        with show_mission_log(f"STAGE: {level_label.upper()}") as mlog:
            _restore_point_step(mlog)
            log.info("etapa limpeza: iniciando")
            total_formatted, total_bytes = _clean_with_log(mlog, clean_paths, commands=clean_commands)
            log.info("etapa limpeza: concluída, total liberado=%s", total_formatted)
            log.info("etapa ajustes: iniciando")
            tweak_results = profiles.apply_level_tweaks(level_id, on_event=_tweak_event_handler(mlog), machine=machine)
            log.info("etapa ajustes: resultados=%s", tweak_results)
            driver_summary = _run_driver_step(args, mlog) if drivers else None

        outcome = show_level_completion(
            level_label, total_formatted, tweak_results,
            close_terminal=not args.yes, skip_wait=args.yes, driver_summary=driver_summary, clear=False,
        )
        if outcome != "back":
            return


def cmd_clean(args):
    """Runs the temp-cleaning flow (welcome -> confirm -> mission log -> completion)."""
    show_welcome(skip_wait=args.yes)

    admin_status = is_admin()
    all_paths = get_temp_paths()

    if not admin_status:
        paths_to_clean = {k: v for k, v in all_paths.items() if k not in ADMIN_ONLY_PATHS}
    else:
        paths_to_clean = all_paths

    if args.paths:
        paths_to_clean = {k: v for k, v in paths_to_clean.items() if k in args.paths}

    if not args.yes and not args.dry_run and not show_clean_confirm(paths_to_clean):
        log.info("clean: usuário cancelou na confirmação")
        return
    drivers = _wants_drivers(args, dry_run=args.dry_run)

    title = "SIMULAÇÃO" if args.dry_run else "LIMPEZA"
    with show_mission_log(title) as mlog:
        if not args.dry_run:
            _restore_point_step(mlog)
        total_formatted, total_bytes = _clean_with_log(mlog, paths_to_clean, dry_run=args.dry_run)
        driver_summary = _run_driver_step(args, mlog, dry_run=args.dry_run) if drivers else None

    close_terminal = not (args.no_close or args.dry_run or args.yes)
    show_completion(
        total_formatted, dry_run=args.dry_run, close_terminal=close_terminal,
        skip_wait=args.yes, driver_summary=driver_summary, clear=False,
    )


def cmd_list(args):
    """Shows all available tweaks with their current/applied state."""
    show_tweak_list(list_status())


def cmd_info(args):
    """Shows the machine spec sheet (Windows, CPU, RAM, GPU, disk type, notebook/desktop)."""
    show_machine_info(get_machine_info())


def cmd_apply(args):
    """Applies a single tweak by id, reporting success or failure."""
    try:
        apply_tweak(args.tweak_id)
        show_tweak_success(f"'{args.tweak_id}' aplicado com sucesso.")
    except TweakError as exc:
        show_tweak_error(str(exc))
        sys.exit(1)


def cmd_undo(args):
    """Undoes a single tweak by id, or all applied tweaks with --all."""
    if args.all:
        results = undo_all()
        show_undo_all_results(results)
        if any(not success for _, success, _ in results):
            sys.exit(1)
        return
    try:
        undo_tweak(args.tweak_id)
        show_tweak_success(f"'{args.tweak_id}' desfeito com sucesso.")
    except TweakError as exc:
        show_tweak_error(str(exc))
        sys.exit(1)


def cmd_version(args):
    """Prints the installed version (VERSION bundled in the exe)."""
    print(read_version())


_UPDATE_MESSAGES = {
    "dev": "Modo desenvolvimento: atualize pelo git (o auto-update vale só para o app instalado).",
    "disabled": "Atualização automática desligada. Ligue com: update --enable",
    "unknown-version": "Versão instalada desconhecida; reinstale pelo último Release.",
    "no-release": "Nenhum Release publicado ainda.",
    "up-to-date": "Você já está na versão mais recente.",
}


def cmd_update(args):
    """update: install the latest Release; --check only reports; --enable/--disable toggle it."""
    if args.enable or args.disable:
        on = bool(args.enable)
        if updater.set_enabled(on):
            show_tweak_success(f"Atualização automática {'ligada' if on else 'desligada'}.")
        else:
            show_tweak_error("Não consegui gravar a preferência de atualização.")
            sys.exit(1)
        return
    if args.check:
        with console.status("[accent]Procurando atualização...[/accent]"):
            available = updater.check_available(use_cache=False)
        if available:
            show_update_notice(f"Versão {available['version']} disponível (instalada: {available['current']}).")
        else:
            show_update_notice(f"Nenhuma versão nova (instalada: {read_version()}).")
        return
    status = updater.install_latest(show_update_notice)
    log.info("update: status=%s", status)
    if status == "installing":
        sys.exit(0)
    if status in _UPDATE_MESSAGES:
        show_update_notice(_UPDATE_MESSAGES[status])
        return
    sys.exit(1)


_DISPATCH = {
    "menu": cmd_menu, "clean": cmd_clean, "list": cmd_list,
    "apply": cmd_apply, "undo": cmd_undo, "info": cmd_info,
    "update": cmd_update, "version": cmd_version,
}


def main():
    setup_logging()
    args = parse_args()
    if getattr(args, "palette", None):
        apply_palette(args.palette)
    if getattr(args, "no_sound", False):
        set_sound_enabled(False)
    log.info("comando='%s' args=%s", args.command, vars(args))
    try:
        _DISPATCH[args.command](args)
    except StateCorruptError as exc:
        log.error("estado dos ajustes: %s", exc)
        show_tweak_error(str(exc))
        _wait_key_after_crash()
        sys.exit(1)


def _wait_key_after_crash():
    from frontend.components._terminal import _read_single_key
    print("\nPressione qualquer tecla para sair...", file=sys.stderr)
    _read_single_key()


def run_guarded():
    """Runs main(); on an unexpected crash prints the traceback and waits, so a double-clicked window doesn't vanish."""
    try:
        main()
    except KeyboardInterrupt:
        print("\nCleanup cancelled by user.")
        sys.exit(0)
    except Exception:
        import traceback
        log.exception("erro não tratado")
        traceback.print_exc()
        _wait_key_after_crash()
        sys.exit(1)


if __name__ == "__main__":
    run_guarded()
