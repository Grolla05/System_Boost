"""release/sign_release.py: key generation and CI signing of the setup."""
import importlib.util
from pathlib import Path

import pytest

from backend import minisign

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "release" / "sign_release.py"


@pytest.fixture
def sign_release():
    spec = importlib.util.spec_from_file_location("sign_release_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_embedded_public_key_reads_updater_constant(sign_release, monkeypatch, tmp_path):
    fake = tmp_path / "updater.py"
    fake.write_text('X = 1\nPUBLIC_KEY = "RWabc"\n', encoding="utf-8")
    monkeypatch.setattr(sign_release, "UPDATER", fake)
    assert sign_release.embedded_public_key() == "RWabc"


def test_embedded_public_key_empty_aborts(sign_release, monkeypatch, tmp_path):
    fake = tmp_path / "updater.py"
    fake.write_text('PUBLIC_KEY = ""\n', encoding="utf-8")
    monkeypatch.setattr(sign_release, "UPDATER", fake)
    with pytest.raises(SystemExit, match="PUBLIC_KEY"):
        sign_release.embedded_public_key()


def test_generate_refuses_path_inside_repo(sign_release):
    with pytest.raises(SystemExit, match="FORA do repositório"):
        sign_release.generate(ROOT / "release" / "chave.key")


def test_generate_refuses_to_overwrite(sign_release, tmp_path):
    key = tmp_path / "k.key"
    key.write_text("x")
    with pytest.raises(SystemExit, match="não sobrescrevo"):
        sign_release.generate(key)


def test_generate_writes_secret_and_prints_public(sign_release, tmp_path, capsys):
    key = tmp_path / "k.key"
    sign_release.generate(key)
    assert len(key.read_text(encoding="ascii").strip()) > 40
    assert "PUBLIC_KEY" in capsys.readouterr().out


def test_sign_writes_minisig_checked_against_embedded_key(sign_release, monkeypatch, tmp_path):
    secret, public = minisign.generate_keypair()
    monkeypatch.setenv("MINISIGN_SECRET_KEY", secret)
    monkeypatch.setattr(sign_release, "embedded_public_key", lambda: public)
    setup = tmp_path / "SystemBoost-Setup.exe"
    setup.write_bytes(b"setup")

    sign_release.sign(setup, "1.2.3")

    sig = (tmp_path / "SystemBoost-Setup.exe.minisig").read_text(encoding="utf-8")
    assert "version:1.2.3" in minisign.verify_file(setup, sig, public)


def test_sign_with_key_that_app_would_reject_fails(sign_release, monkeypatch, tmp_path):
    secret, _ = minisign.generate_keypair()
    _, other_public = minisign.generate_keypair()
    monkeypatch.setenv("MINISIGN_SECRET_KEY", secret)
    monkeypatch.setattr(sign_release, "embedded_public_key", lambda: other_public)
    setup = tmp_path / "SystemBoost-Setup.exe"
    setup.write_bytes(b"setup")
    # sign_release loads its own copy of backend/minisign.py, so match by message, not class
    with pytest.raises(Exception, match="outra chave"):
        sign_release.sign(setup, "1.2.3")
    assert not (tmp_path / "SystemBoost-Setup.exe.minisig").exists()


def test_sign_without_secret_aborts(sign_release, monkeypatch, tmp_path):
    monkeypatch.delenv("MINISIGN_SECRET_KEY", raising=False)
    with pytest.raises(SystemExit, match="MINISIGN_SECRET_KEY"):
        sign_release.sign(tmp_path / "x.exe", "1.0.0")
