"""Auto-update: GitHub Release lookup, verified download, snooze/cache and setup launch."""
import hashlib
import json
from pathlib import Path

import pytest
import requests

from backend import minisign, updater

REPO = "dono/system_boost"
PAYLOAD = b"setup-bytes" * 100
SHA = hashlib.sha256(PAYLOAD).hexdigest()
URL = f"https://github.com/{REPO}/releases/download/v1.2.0/SystemBoost-Setup.exe"
SIG_URL = URL + ".minisig"

# Test-only key pair: updater.PUBLIC_KEY is swapped for PUBLIC in every test.
SECRET, PUBLIC = minisign.generate_keypair()


def _sign(payload, tmp_dir, secret=SECRET):
    f = Path(tmp_dir) / "to-sign.exe"
    f.write_bytes(payload)
    return minisign.sign_file(f, secret).encode()


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "PUBLIC_KEY", PUBLIC)
    monkeypatch.setattr(updater, "UPDATE_REPO", REPO)
    monkeypatch.setattr(updater, "updates_dir", lambda: tmp_path / "updates")
    monkeypatch.setattr(updater, "current_version", lambda: "1.0.0")
    monkeypatch.setattr(updater, "installed", lambda: True)
    monkeypatch.setattr(updater, "is_enabled", lambda: True)


@pytest.fixture(scope="module")
def sig(tmp_path_factory):
    return _sign(PAYLOAD, tmp_path_factory.mktemp("sig"))


class FakeResp:
    def __init__(self, status=200, data=None, body=b""):
        self.status_code = status
        self._data = data
        self._body = body

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def iter_content(self, size):
        for i in range(0, len(self._body), 7):
            yield self._body[i:i + 7]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def release(tag="v1.2.0", url=URL, digest=f"sha256:{SHA}", size=len(PAYLOAD), name="SystemBoost-Setup.exe",
            sig_url=SIG_URL, **extra):
    asset = {"name": name, "browser_download_url": url, "size": size}
    if digest is not None:
        asset["digest"] = digest
    assets = [asset]
    if sig_url is not None:
        assets.append({"name": "SystemBoost-Setup.exe.minisig", "browser_download_url": sig_url, "size": 300})
    return {"tag_name": tag, "assets": assets, **extra}


def fake_get(api_data=None, api_status=200, body=PAYLOAD, fail_times=0, sig=b""):
    calls = {"api": 0}

    def get(url, **_kw):
        if url.startswith("https://api.github.com/"):
            calls["api"] += 1
            if calls["api"] <= fail_times:
                raise requests.ConnectionError("sem rede")
            return FakeResp(api_status, api_data)
        if url.endswith(".minisig"):
            return FakeResp(200, body=sig)
        return FakeResp(200, body=body)
    get.calls = calls
    return get


def info(**kw):
    return {"version": "1.2.0", "url": URL, "size": len(PAYLOAD), "sha256": SHA, "sig_url": SIG_URL, **kw}


# ------------------------------------------------------------------ versions
def test_parse_and_compare_versions():
    assert updater.parse_version("v1.2.3") == (1, 2, 3)
    assert updater.parse_version("1.10.0") == (1, 10, 0)
    for bad in ("", "1.2", "0.0.0-dev", "vX.Y.Z", None):
        assert updater.parse_version(bad) is None
    assert updater.is_newer("1.10.0", "1.9.9")
    assert not updater.is_newer("1.2.0", "1.2.0")
    assert not updater.is_newer("1.1.9", "1.2.0")
    assert not updater.is_newer("lixo", "1.0.0")


# --------------------------------------------------------------- fetch_latest
def test_fetch_latest_valid_release():
    assert updater.fetch_latest(fake_get(release()), repo=REPO) == {
        "version": "1.2.0", "url": URL, "size": len(PAYLOAD), "sha256": SHA, "sig_url": SIG_URL,
    }


def test_fetch_latest_without_usable_release_returns_none():
    assert updater.fetch_latest(fake_get(api_status=404), repo=REPO) is None
    assert updater.fetch_latest(fake_get(release(name="outro.zip")), repo=REPO) is None
    assert updater.fetch_latest(fake_get(release(prerelease=True)), repo=REPO) is None
    assert updater.fetch_latest(fake_get(release(draft=True)), repo=REPO) is None
    assert updater.fetch_latest(fake_get(release(tag="nightly")), repo=REPO) is None


@pytest.mark.parametrize("rel", [
    release(url="https://evil.example/SystemBoost-Setup.exe"),
    release(url=f"https://github.com/outro/{REPO}/releases/download/x"),
    release(digest=None),
    release(sig_url=None),
])
def test_fetch_latest_rejects_untrusted_release(rel):
    with pytest.raises(updater.UpdateError):
        updater.fetch_latest(fake_get(rel), repo=REPO)


# ------------------------------------------------------------------- download
def test_download_ok(tmp_path, sig):
    path = updater.download(info(), tmp_path, fake_get(sig=sig))
    assert path.read_bytes() == PAYLOAD
    assert path.name == "SystemBoost-Setup-1.2.0.exe"


@pytest.mark.parametrize("override", [{"sha256": "0" * 64}, {"size": 3}, {"sig_url": None}])
def test_download_mismatch_deletes_file(tmp_path, sig, override):
    with pytest.raises(updater.UpdateError):
        updater.download(info(**override), tmp_path, fake_get(sig=sig))
    assert list(tmp_path.iterdir()) == []


def test_download_signature_from_other_key_fails(tmp_path):
    other_secret, _ = minisign.generate_keypair()
    bad = _sign(PAYLOAD, tmp_path, other_secret)
    (tmp_path / "to-sign.exe").unlink()
    with pytest.raises(updater.UpdateError):
        updater.download(info(), tmp_path, fake_get(sig=bad))
    assert list(tmp_path.iterdir()) == []


def test_download_signature_of_other_file_fails(tmp_path):
    bad = _sign(b"outro setup", tmp_path)
    (tmp_path / "to-sign.exe").unlink()
    with pytest.raises(updater.UpdateError):
        updater.download(info(), tmp_path, fake_get(sig=bad))
    assert list(tmp_path.iterdir()) == []


def test_download_garbage_signature_fails(tmp_path):
    with pytest.raises(updater.UpdateError):
        updater.download(info(), tmp_path, fake_get(sig=b"nada a ver"))
    assert list(tmp_path.iterdir()) == []


def test_download_without_public_key_fails(tmp_path, sig, monkeypatch):
    monkeypatch.setattr(updater, "PUBLIC_KEY", "")
    with pytest.raises(updater.UpdateError, match="chave pública"):
        updater.download(info(), tmp_path, fake_get(sig=sig))
    assert list(tmp_path.iterdir()) == []


def test_cleanup_removes_old_setups(tmp_path):
    (tmp_path / "SystemBoost-Setup-0.9.0.exe").write_bytes(b"x")
    (tmp_path / "outro.txt").write_text("x")
    updater.cleanup(tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["outro.txt"]


def test_launch_setup_runs_silent_update_detached(tmp_path):
    calls = []
    updater.launch_setup(tmp_path / "s.exe", popen=lambda *a, **kw: calls.append((a, kw)))
    (argv,), kw = calls[0]
    assert argv[0] == str(tmp_path / "s.exe")
    assert "/VERYSILENT" in argv and "/UPDATE" in argv and "/SUPPRESSMSGBOXES" in argv
    assert kw["creationflags"] & updater.DETACHED_PROCESS


# --------------------------------------------------------------- availability
def test_check_available_reports_newer_release():
    get = fake_get(release())
    assert updater.check_available(get=get, now=1000) == {"version": "1.2.0", "current": "1.0.0"}


def test_check_available_ignores_same_or_older():
    assert updater.check_available(get=fake_get(release(tag="v1.0.0")), now=1) is None
    assert updater.check_available(get=fake_get(release(tag="v0.9.0")), now=2, use_cache=False) is None


def test_check_available_uses_cache_within_ttl():
    get = fake_get(release())
    updater.check_available(get=get, now=1000)
    updater.check_available(get=get, now=1000 + updater.CACHE_TTL_S - 1)
    assert get.calls["api"] == 1
    updater.check_available(get=get, now=1000 + updater.CACHE_TTL_S + 1)
    assert get.calls["api"] == 2


def test_check_available_cache_is_dropped_when_installed_version_changes(monkeypatch):
    get = fake_get(release())
    updater.check_available(get=get, now=1000)
    monkeypatch.setattr(updater, "current_version", lambda: "1.1.0")
    updater.check_available(get=get, now=1001)
    assert get.calls["api"] == 2


def test_check_available_is_silent_in_dev_disabled_or_offline(monkeypatch):
    assert updater.check_available(get=fake_get(fail_times=99), now=1) is None
    monkeypatch.setattr(updater, "installed", lambda: False)
    assert updater.check_available(get=fake_get(release()), now=1) is None
    monkeypatch.setattr(updater, "installed", lambda: True)
    monkeypatch.setattr(updater, "is_enabled", lambda: False)
    assert updater.check_available(get=fake_get(release()), now=1) is None


def test_check_available_never_raises():
    def boom(*_a, **_kw):
        raise RuntimeError("x")
    assert updater.check_available(get=boom, now=1) is None


def test_snooze_hides_that_version_for_24h_but_not_a_newer_one():
    updater.snooze("1.2.0", now=1000)
    assert updater.is_snoozed("1.2.0", now=1000 + updater.SNOOZE_S - 1)
    assert not updater.is_snoozed("1.2.0", now=1000 + updater.SNOOZE_S + 1)
    assert not updater.is_snoozed("1.3.0", now=1001)
    assert updater.check_available(get=fake_get(release()), now=1001) is None
    assert updater.check_available(get=fake_get(release(tag="v1.3.0")), now=1002, use_cache=False)
    updater.clear_snooze()
    assert not updater.is_snoozed("1.2.0", now=1001)


# ----------------------------------------------------------------- install flow
def test_install_latest_downloads_marks_and_launches(sig, tmp_path):
    launched, notes = [], []
    status = updater.install_latest(lambda m: notes.append(m), get=fake_get(release(), sig=sig),
                                    popen=lambda *a, **kw: launched.append(a), sleep=lambda s: None)
    assert status == "installing"
    assert launched
    marker = json.loads((tmp_path / "updates" / updater.MARKER_NAME).read_text(encoding="utf-8"))
    assert marker == {"version": "1.2.0", "from": "1.0.0"}
    assert any("1.2.0" in n for n in notes)


@pytest.mark.parametrize("patches,get_kw,expected", [
    ({"installed": False}, {}, "dev"),
    ({"is_enabled": False}, {}, "disabled"),
    ({"current_version": "0.0.0-dev"}, {}, "unknown-version"),
    ({}, {"api_status": 404}, "no-release"),
    ({}, {"api_data": release(tag="v1.0.0")}, "up-to-date"),
    ({}, {"fail_times": 99}, "offline"),
    ({}, {"api_data": release(digest=None)}, "failed"),
])
def test_install_latest_statuses(monkeypatch, patches, get_kw, expected):
    for name, value in patches.items():
        monkeypatch.setattr(updater, name, lambda v=value: v)
    get_kw.setdefault("api_data", release())
    launched = []
    status = updater.install_latest(lambda m: None, get=fake_get(**get_kw),
                                    popen=lambda *a, **kw: launched.append(a), sleep=lambda s: None)
    assert status == expected
    assert launched == []


def test_install_latest_bad_download_does_not_launch(tmp_path):
    launched = []
    status = updater.install_latest(lambda m: None, get=fake_get(release(), sig=b"lixo"),
                                    popen=lambda *a, **kw: launched.append(a), sleep=lambda s: None)
    assert status == "failed"
    assert launched == []
    assert not (tmp_path / "updates" / updater.MARKER_NAME).exists()


# ------------------------------------------------------------ after the update
def _marker(tmp_path, version):
    d = tmp_path / "updates"
    d.mkdir(parents=True, exist_ok=True)
    (d / updater.MARKER_NAME).write_text(json.dumps({"version": version, "from": "1.0.0"}), encoding="utf-8")


def test_announce_result_success(tmp_path, monkeypatch):
    _marker(tmp_path, "1.2.0")
    (tmp_path / "updates" / "SystemBoost-Setup-1.2.0.exe").write_bytes(b"x")
    monkeypatch.setattr(updater, "current_version", lambda: "1.2.0")
    notes = []
    assert updater.announce_result(notes.append) == "updated"
    assert "1.2.0" in notes[0]
    assert list((tmp_path / "updates").iterdir()) == []


def test_announce_result_not_updated(tmp_path):
    _marker(tmp_path, "1.2.0")
    notes = []
    assert updater.announce_result(notes.append) == "not-updated"
    assert notes and "1.2.0" in notes[0]


def test_announce_result_without_marker():
    assert updater.announce_result(lambda m: None) is None


# --------------------------------------------------------------- on/off switch
class FakeWinreg:
    HKEY_CURRENT_USER = "HKCU"
    KEY_SET_VALUE = 2
    REG_DWORD = 4

    def __init__(self):
        self.values = {}

    class _Key:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def OpenKey(self, root, path):
        if (path, "AutoUpdate") not in self.values:
            raise FileNotFoundError(path)
        return self._Key()

    def CreateKeyEx(self, root, path, reserved, access):
        self._path = path
        return self._Key()

    def QueryValueEx(self, key, name):
        return self.values[(updater.REG_KEY, name)], self.REG_DWORD

    def SetValueEx(self, key, name, reserved, kind, value):
        self.values[(self._path, name)] = value


def test_enabled_by_default_and_toggle(monkeypatch):
    monkeypatch.undo()  # real is_enabled/set_enabled, fake registry
    fake = FakeWinreg()
    monkeypatch.setattr(updater, "_winreg", lambda: fake)
    assert updater.is_enabled() is True
    assert updater.set_enabled(False) is True
    assert fake.values[(r"Software\SystemBoost", "AutoUpdate")] == 0
    assert updater.is_enabled() is False
    updater.set_enabled(True)
    assert updater.is_enabled() is True
