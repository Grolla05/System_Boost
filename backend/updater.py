"""Auto-update of the installed System Boost from the GitHub Releases.

Same flow as the J.A.R.V.I.S updater, without the resident agent:

- `check_available()`: is the latest GitHub Release (`UPDATE_REPO`) newer than the installed
  VERSION? Runs when the guided `menu` opens. With a new version the app shows the
  "ATUALIZAÇÃO DISPONÍVEL!!" screen (frontend/components/update_screen.py). The answer is
  cached (`updates/available.json`, CACHE_TTL_S) so opening the app doesn't hit GitHub every time.
- `install_latest()`: Enter on that screen (or `main.py update`). Downloads
  `SystemBoost-Setup.exe`, checks the size, the SHA-256 published by GitHub (asset `digest`)
  and the Minisign signature (`SystemBoost-Setup.exe.minisig`, public key embedded in
  PUBLIC_KEY), then runs the setup silently with `/UPDATE` and the app quits. The SHA-256 only
  catches a corrupted download; the signature stops a setup published by anyone without the
  CI key. The setup waits for `System Boost.exe` to close, replaces it in place (fixed AppId)
  and reopens it.
- `announce_result()`: on the next start, reports whether the new version went in.

Dev mode (not the installed exe) does nothing: there the update comes from git/build.
On/off switch: `main.py update --enable/--disable` (HKCU\\Software\\SystemBoost\\AutoUpdate,
on by default). Esc on the screen snoozes that version for 24 h.
"""
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

from . import minisign
from .logger import get_logger
from .version import UPDATE_REPO, is_installed, read_version

log = get_logger("updater")

API_URL = "https://api.github.com/repos/{repo}/releases/latest"
ASSET_NAME = "SystemBoost-Setup.exe"
SIG_NAME = ASSET_NAME + ".minisig"
MAX_SIG_BYTES = 4096
# Minisign public key of the CI (the secret one lives only in the MINISIGN_SECRET_KEY secret of
# the `release` environment). Generate with `python release/sign_release.py --generate <file>`.
# Rotating it = change this line in a Release signed with the OLD key. Empty: updates refused.
PUBLIC_KEY = "RWQClQnHnlFPzj0TuXC44M0xE8xTQCPa1viOpIZ9okfES6JZmDqJYBLP"
SETUP_ARGS = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPDATE")
RETRY_DELAYS = (5, 15)  # explicit `update`: the network may be waking up
HTTP_TIMEOUT = 20
QUICK_TIMEOUT = 5       # check when the menu opens: must not hold the screen
MAX_ASSET_BYTES = 512 * 1024 ** 2
CHUNK = 1024 * 1024
MARKER_NAME = "pending_update.json"
CACHE_NAME = "available.json"
SNOOZE_NAME = "snooze.json"
SNOOZE_S = 24 * 3600
CACHE_TTL_S = 6 * 3600
USER_AGENT = "SystemBoost-updater"

REG_KEY = r"Software\SystemBoost"
REG_VALUE = "AutoUpdate"

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


class UpdateError(Exception):
    """Invalid Release or a download that doesn't match."""


# ------------------------------------------------------------ app state hooks
def current_version():
    return read_version()


def installed():
    return is_installed()


def updates_dir():
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "WinCleaner" / "updates"


# ------------------------------------------------------------------ versions
def parse_version(text):
    """'v1.2.3' / '1.2.3' -> (1, 2, 3); anything else -> None."""
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)$", (text or "").strip())
    return tuple(int(n) for n in m.groups()) if m else None


def is_newer(latest, current):
    a, b = parse_version(latest), parse_version(current)
    return bool(a and b and a > b)


# ------------------------------------------------------------------ on/off
def _winreg():
    try:
        import winreg
        return winreg
    except ImportError:  # pragma: no cover - Windows only
        return None


def is_enabled():
    reg = _winreg()
    if reg is not None:
        try:
            with reg.OpenKey(reg.HKEY_CURRENT_USER, REG_KEY) as key:
                value, _kind = reg.QueryValueEx(key, REG_VALUE)
                return bool(value)
        except OSError:
            pass  # no value yet: on by default
    return True


def set_enabled(on):
    reg = _winreg()
    if reg is None:
        return False
    try:
        with reg.CreateKeyEx(reg.HKEY_CURRENT_USER, REG_KEY, 0, reg.KEY_SET_VALUE) as key:
            reg.SetValueEx(key, REG_VALUE, 0, reg.REG_DWORD, 1 if on else 0)
        log.info("atualização automática %s", "ligada" if on else "desligada")
        return True
    except OSError as e:
        log.error("falha ao gravar a atualização automática: %s", e)
        return False


# ------------------------------------------------------------------ GitHub
def _requests():
    import requests
    return requests


def _asset_url(asset, repo):
    url = str(asset.get("browser_download_url", ""))
    if not url.startswith(f"https://github.com/{repo}/releases/download/"):
        raise UpdateError(f"URL do asset fora do repositório: {url[:80]}")
    return url


def fetch_latest(get=None, repo=None, timeout=HTTP_TIMEOUT):
    """Latest Release: {"version", "url", "size", "sha256", "sig_url"} or None (no setup /
    valid tag). Network errors propagate as requests.RequestException."""
    repo = repo or UPDATE_REPO
    get = get or _requests().get
    resp = get(API_URL.format(repo=repo), timeout=timeout,
               headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT})
    if resp.status_code == 404:
        return None  # no Release yet
    resp.raise_for_status()
    data = resp.json()
    tag = str(data.get("tag_name", ""))
    if data.get("draft") or data.get("prerelease") or not parse_version(tag):
        return None
    assets = {a.get("name"): a for a in data.get("assets") or ()}
    asset = assets.get(ASSET_NAME)
    if asset is None:
        return None
    url = _asset_url(asset, repo)
    digest = str(asset.get("digest") or "")
    if not digest.startswith("sha256:"):
        raise UpdateError("release sem SHA-256 do setup (digest)")
    if SIG_NAME not in assets:
        raise UpdateError("release sem assinatura do setup (.minisig)")
    return {"version": tag.lstrip("v"), "url": url, "size": int(asset.get("size") or 0),
            "sha256": digest.split(":", 1)[1].lower(), "sig_url": _asset_url(assets[SIG_NAME], repo)}


def _fetch_signature(url, get):
    with get(url, stream=True, timeout=HTTP_TIMEOUT, headers={"User-Agent": USER_AGENT}) as resp:
        resp.raise_for_status()
        body = b""
        for chunk in resp.iter_content(1024):
            body += chunk or b""
            if len(body) > MAX_SIG_BYTES:
                raise UpdateError("assinatura maior que o limite")
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError as e:
        raise UpdateError("assinatura ilegível") from e


def verify_signature(path, sig_text, public_key=None):
    """Checks the setup's Minisign signature; any failure becomes UpdateError."""
    key = public_key or PUBLIC_KEY
    if not key:
        raise UpdateError("chave pública de atualização não configurada (PUBLIC_KEY)")
    try:
        return minisign.verify_file(path, sig_text, key)
    except minisign.SignatureError as e:
        raise UpdateError(f"assinatura do setup inválida: {e}") from e


def download(release, dest_dir=None, get=None, public_key=None):
    """Downloads the setup and checks size + SHA-256 + Minisign signature. Returns the Path;
    when anything doesn't match, deletes the file and raises UpdateError."""
    dest_dir = Path(dest_dir or updates_dir())
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / f"SystemBoost-Setup-{release['version']}.exe"
    get = get or _requests().get
    sha = hashlib.sha256()
    total = 0
    try:
        with get(release["url"], stream=True, timeout=HTTP_TIMEOUT, headers={"User-Agent": USER_AGENT}) as resp:
            resp.raise_for_status()
            with open(path, "wb") as fh:
                for chunk in resp.iter_content(CHUNK):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_ASSET_BYTES:
                        raise UpdateError("setup maior que o limite")
                    sha.update(chunk)
                    fh.write(chunk)
        if release.get("size") and total != release["size"]:
            raise UpdateError(f"tamanho não confere ({total} != {release['size']})")
        if sha.hexdigest() != release["sha256"]:
            raise UpdateError("SHA-256 do setup não confere")
        if not release.get("sig_url"):
            raise UpdateError("release sem assinatura do setup (.minisig)")
        verify_signature(path, _fetch_signature(release["sig_url"], get), public_key)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def cleanup(dest_dir=None):
    """Deletes setups downloaded on earlier runs."""
    dest_dir = Path(dest_dir or updates_dir())
    for old in dest_dir.glob("SystemBoost-Setup-*.exe") if dest_dir.is_dir() else ():
        try:
            old.unlink()
        except OSError as e:
            log.debug("setup antigo preso (%s): %s", old.name, e)


def launch_setup(path, popen=None):
    popen = popen or subprocess.Popen
    popen([str(path), *SETUP_ARGS], cwd=str(Path(path).parent),
          creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP, close_fds=True)


# --------------------------------------------------------- after the update
def _marker_path():
    return updates_dir() / MARKER_NAME


def announce_result(notify):
    """After the setup reopened the app: reports whether the new version went in."""
    marker = _marker_path()
    if not marker.exists():
        return None
    try:
        target = json.loads(marker.read_text(encoding="utf-8")).get("version", "")
    except (OSError, ValueError):
        target = ""
    marker.unlink(missing_ok=True)
    current = current_version()
    have, wanted = parse_version(current), parse_version(target)
    if wanted and have and have >= wanted:
        cleanup()  # the old version's setup doesn't stay on disk
        _cache_path().unlink(missing_ok=True)
        notify(f"Atualizado para a versão {current}.")
        log.info("atualização para v%s concluída", current)
        return "updated"
    notify(f"A atualização para a versão {target} não foi concluída (instalada: {current}).")
    log.warning("atualização para v%s não concluiu (instalada: v%s)", target, current)
    return "not-updated"


# --------------------------------------------------- new version available?
def _cache_path():
    return updates_dir() / CACHE_NAME


def _read_cache():
    try:
        data = json.loads(_cache_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_cache(current, latest, now):
    try:
        updates_dir().mkdir(parents=True, exist_ok=True)
        _cache_path().write_text(json.dumps({"current": current, "version": latest or "", "checked_at": now}),
                                 encoding="utf-8")
    except OSError as e:
        log.debug("cache da atualização não gravado: %s", e)


def _fetch_with_retries(get, delays, sleep, timeout=HTTP_TIMEOUT):
    """('ok', release|None) | ('offline', None) | ('failed', None)."""
    requests = _requests()
    for delay in (0, *delays):
        if delay:
            sleep(delay)
        try:
            return "ok", fetch_latest(get, timeout=timeout)
        except requests.RequestException as e:
            log.debug("atualização: GitHub indisponível (%s)", e)
        except (UpdateError, ValueError) as e:
            log.warning("atualização: release inválido (%s)", e)
            return "failed", None
    return "offline", None


def _snooze_path():
    return updates_dir() / SNOOZE_NAME


def snooze(version, now=None):
    """Esc on the update screen: hides `version` for SNOOZE_S. A newer one shows normally."""
    now = time.time() if now is None else now
    try:
        updates_dir().mkdir(parents=True, exist_ok=True)
        _snooze_path().write_text(json.dumps({"version": str(version), "until": now + SNOOZE_S}),
                                  encoding="utf-8")
        log.info("atualização v%s adiada por %d h", version, SNOOZE_S // 3600)
        return True
    except OSError as e:
        log.debug("adiamento da atualização não gravado: %s", e)
        return False


def is_snoozed(version, now=None):
    try:
        data = json.loads(_snooze_path().read_text(encoding="utf-8"))
        now = time.time() if now is None else now
        return (isinstance(data, dict) and data.get("version") == str(version)
                and now < float(data.get("until") or 0))
    except (OSError, ValueError, TypeError):
        return False


def clear_snooze():
    try:
        _snooze_path().unlink(missing_ok=True)
    except OSError as e:
        log.debug("adiamento da atualização não removido: %s", e)


def check_available(get=None, now=None, use_cache=True, retries=(), sleep=time.sleep):
    """{"version", "current"} when the GitHub Release is NEWER than the installed one; else
    None. Never raises: runs when the menu opens."""
    try:
        if not installed() or not is_enabled():
            return None
        current = current_version()
        if not parse_version(current):
            return None
        now = time.time() if now is None else now
        cached = _read_cache() if use_cache else None
        if (cached and cached.get("current") == current
                and 0 <= now - float(cached.get("checked_at") or 0) < CACHE_TTL_S):
            latest = str(cached.get("version") or "")
        else:
            status, release = _fetch_with_retries(get, retries, sleep, timeout=QUICK_TIMEOUT)
            if status != "ok":
                return None
            latest = release["version"] if release else ""
            _write_cache(current, latest, now)
        if not is_newer(latest, current):
            return None
        if is_snoozed(latest, now):
            log.debug("atualização v%s adiada pelo usuário", latest)
            return None
        return {"version": latest, "current": current}
    except Exception as e:  # network, disk, JSON: the screen simply doesn't show
        log.debug("verificação de atualização falhou: %s", e)
        return None


# ------------------------------------------------------------------ flow
def install_latest(notify, get=None, popen=None, sleep=time.sleep):
    """Checks and, when needed, launches the setup. Returns the status; with 'installing'
    the caller must quit so the setup can replace the exe."""
    if not installed():
        return "dev"
    if not is_enabled():
        return "disabled"
    current = current_version()
    if not parse_version(current):
        log.warning("VERSION inválido (%r): atualização ignorada", current)
        return "unknown-version"
    cleanup()
    status, release = _fetch_with_retries(get, RETRY_DELAYS, sleep)
    if status == "failed":
        notify("O Release publicado não passou na verificação; atualização cancelada.")
        return "failed"
    if status == "offline":
        notify("Sem conexão com o GitHub; tente atualizar mais tarde.")
        return "offline"
    if not release:
        return "no-release"
    if not is_newer(release["version"], current):
        log.info("atualização: v%s já é a mais recente", current)
        return "up-to-date"
    requests = _requests()
    notify(f"Baixando a versão {release['version']} (instalada: {current})…")
    try:
        path = download(release, get=get)
    except (UpdateError, requests.RequestException, OSError) as e:
        log.warning("atualização: download falhou (%s)", e)
        notify(f"Não consegui baixar a atualização: {e}")
        return "failed"
    try:
        _marker_path().write_text(json.dumps({"version": release["version"], "from": current}),
                                  encoding="utf-8")
        launch_setup(path, popen)
    except OSError as e:
        log.warning("atualização: não consegui abrir o setup (%s)", e)
        _marker_path().unlink(missing_ok=True)
        notify("Não consegui abrir o instalador da atualização.")
        return "failed"
    log.info("instalando v%s (era v%s); o app fecha e o setup o reabre", release["version"], current)
    notify(f"Instalando a versão {release['version']}. O System Boost fecha e volta sozinho.")
    return "installing"
