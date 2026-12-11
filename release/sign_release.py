"""Signs the installer with Minisign (Ed25519) — used by .github/workflows/release.yml.

    # once, on the maintainer's machine (the secret key goes to a file OUTSIDE the repo):
    python release/sign_release.py --generate C:\\caminho\\fora\\do\\repo\\systemboost-release.key
    #   -> paste the printed public key into backend/updater.py (PUBLIC_KEY)
    #   -> gh secret set MINISIGN_SECRET_KEY --env release < C:\\...\\systemboost-release.key

    # in CI (secret key in the MINISIGN_SECRET_KEY environment variable):
    python release/sign_release.py dist/SystemBoost-Setup.exe --version 1.2.3
    #   -> dist/SystemBoost-Setup.exe.minisig (and checks it against the embedded PUBLIC_KEY)

Never prints or writes the secret key to the log.
"""
import argparse
import importlib.util
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MINISIGN = ROOT / "backend" / "minisign.py"
UPDATER = ROOT / "backend" / "updater.py"


def _load_minisign():
    """Loads backend/minisign.py on its own (no backend package import, no logging setup)."""
    spec = importlib.util.spec_from_file_location("systemboost_minisign", MINISIGN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def embedded_public_key():
    text = Path(UPDATER).read_text(encoding="utf-8")
    match = re.search(r'^PUBLIC_KEY = "([^"]*)"', text, re.MULTILINE)
    if not match or not match.group(1):
        raise SystemExit("PUBLIC_KEY vazia em backend/updater.py: gere a chave com --generate e cole a pública.")
    return match.group(1)


def generate(dest):
    minisign = _load_minisign()
    dest = Path(dest)
    if dest.exists():
        raise SystemExit(f"{dest} já existe: não sobrescrevo uma chave.")
    if ROOT in dest.resolve().parents:
        raise SystemExit("Guarde a chave secreta FORA do repositório.")
    secret, public = minisign.generate_keypair()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(secret, encoding="ascii")
    print(f"Chave secreta gravada em {dest} (não versione; vai para o secret MINISIGN_SECRET_KEY).")
    print(f"Chave pública (PUBLIC_KEY em backend/updater.py):\n{public}")


def sign(path, version):
    minisign = _load_minisign()
    secret = os.environ.get("MINISIGN_SECRET_KEY", "").strip()
    if not secret:
        raise SystemExit("MINISIGN_SECRET_KEY vazia: configure o secret no environment `release`.")
    path = Path(path)
    trusted = f"file:{path.name}\tversion:{version or '?'}\thashed"
    sig = minisign.sign_file(path, secret, trusted_comment=trusted,
                             untrusted_comment="assinatura do System Boost (minisign)")
    sig_path = path.with_name(path.name + ".minisig")
    sig_path.write_text(sig, encoding="utf-8", newline="\n")
    # Signed with the key the installed app will accept? Otherwise every update breaks.
    try:
        minisign.verify_file(path, sig, embedded_public_key())
    except Exception:
        sig_path.unlink(missing_ok=True)
        raise
    print(f"Assinado: {sig_path.name} (conferido com a PUBLIC_KEY embutida)")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", nargs="?", help="arquivo a assinar (ex.: dist/SystemBoost-Setup.exe)")
    parser.add_argument("--version", default="", help="versão gravada no trusted comment")
    parser.add_argument("--generate", metavar="ARQUIVO_SECRETO", help="gera um par de chaves novo")
    args = parser.parse_args(argv)
    if args.generate:
        generate(args.generate)
    elif args.file:
        sign(args.file, args.version)
    else:
        parser.print_help()
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
