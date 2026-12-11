"""Minisign signatures (Ed25519) for the release installer."""
import base64

import pytest

from backend import minisign


@pytest.fixture(scope="module")
def keys():
    return minisign.generate_keypair()


@pytest.fixture
def setup_file(tmp_path):
    path = tmp_path / "SystemBoost-Setup.exe"
    path.write_bytes(b"setup-bytes" * 500)
    return path


def test_generate_keypair_formats(keys):
    secret, public = keys
    assert len(base64.b64decode(secret)) == 40          # key_id[8] + seed[32]
    raw = base64.b64decode(public)
    assert len(raw) == 42 and raw[:2] == b"Ed"           # "Ed" + key_id[8] + key[32]
    assert base64.b64decode(secret)[:8] == raw[2:10]     # same key id


def test_sign_and_verify_roundtrip_returns_trusted_comment(keys, setup_file):
    secret, public = keys
    sig = minisign.sign_file(setup_file, secret, trusted_comment="file:x\tversion:1.2.3\thashed")

    lines = sig.splitlines()
    assert lines[0].startswith("untrusted comment:")
    assert lines[2] == "trusted comment: file:x\tversion:1.2.3\thashed"
    assert minisign.verify_file(setup_file, sig, public) == "file:x\tversion:1.2.3\thashed"


def test_verify_accepts_full_pub_file(keys, setup_file):
    secret, public = keys
    sig = minisign.sign_file(setup_file, secret)
    pub_file = f"untrusted comment: minisign public key\n{public}\n"
    assert minisign.verify_file(setup_file, sig, pub_file)


def test_signature_from_other_key_is_rejected(keys, setup_file):
    _secret, public = keys
    other_secret, _ = minisign.generate_keypair()
    sig = minisign.sign_file(setup_file, other_secret)
    with pytest.raises(minisign.SignatureError, match="outra chave"):
        minisign.verify_file(setup_file, sig, public)


def test_modified_file_is_rejected(keys, setup_file):
    secret, public = keys
    sig = minisign.sign_file(setup_file, secret)
    setup_file.write_bytes(b"tampered")
    with pytest.raises(minisign.SignatureError, match="não confere"):
        minisign.verify_file(setup_file, sig, public)


def test_tampered_trusted_comment_is_rejected(keys, setup_file):
    secret, public = keys
    sig = minisign.sign_file(setup_file, secret).replace("trusted comment: ", "trusted comment: x")
    with pytest.raises(minisign.SignatureError):
        minisign.verify_file(setup_file, sig, public)


@pytest.mark.parametrize("garbage", ["", "nada a ver", "a\nb\nc\nd\n"])
def test_malformed_signature_is_rejected(keys, setup_file, garbage):
    _secret, public = keys
    with pytest.raises(minisign.SignatureError):
        minisign.verify_file(setup_file, garbage, public)


@pytest.mark.parametrize("bad_key", ["", "@@@", base64.b64encode(b"xx" + b"0" * 40).decode()])
def test_bad_public_key_is_rejected(bad_key):
    with pytest.raises(minisign.SignatureError):
        minisign.parse_public_key(bad_key)


def test_trusted_comment_cannot_have_newline(keys, setup_file):
    secret, _public = keys
    with pytest.raises(minisign.SignatureError):
        minisign.sign_file(setup_file, secret, trusted_comment="a\nb")
