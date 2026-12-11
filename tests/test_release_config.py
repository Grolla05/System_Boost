"""Release pipeline, CI triggers, Dependabot and the installer's /UPDATE mode."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GITHUB = ROOT / ".github"


def _read(path):
    return path.read_text(encoding="utf-8")


# ------------------------------------------------------------------ release.yml
def test_release_runs_on_main_push_and_manual_dispatch():
    text = _read(GITHUB / "workflows" / "release.yml")
    assert re.search(r"push:\s*\n\s*branches: \[main\]", text)
    assert "workflow_dispatch:" in text
    assert "group: release" in text and "cancel-in-progress: false" in text
    assert "contents: write" in text
    assert "environment: release" in text


def test_release_gates_on_tests_then_builds_tests_and_signs_setup():
    text = _read(GITHUB / "workflows" / "release.yml")
    order = [
        "pytest",
        "Próxima versão",
        "python installer.py",
        "release/test_setup.ps1",
        "release/sign_release.py dist/SystemBoost-Setup.exe",
    ]
    positions = [text.index(step) for step in order]
    assert positions == sorted(positions)
    assert "MINISIGN_SECRET_KEY: ${{ secrets.MINISIGN_SECRET_KEY }}" in text


def test_release_publishes_setup_and_signature_only_from_main():
    text = _read(GITHUB / "workflows" / "release.yml")
    publish = text[text.index("Publicar Release"):]
    assert "if: github.ref == 'refs/heads/main'" in publish
    assert "dist/SystemBoost-Setup.exe\n" in publish
    assert "dist/SystemBoost-Setup.exe.minisig" in publish
    assert "make_latest: true" in publish
    assert "fail_on_unmatched_files: true" in publish
    assert "if: github.ref != 'refs/heads/main'" in text  # dispatch elsewhere = rehearsal artifact


def test_release_writes_version_back_to_main_and_grolla():
    text = _read(GITHUB / "workflows" / "release.yml")
    assert "foreach ($branch in 'main', 'Grolla')" in text
    assert "[skip ci]" in text


def test_workflows_pin_actions_by_sha():
    for wf in ("ci.yml", "release.yml"):
        for line in _read(GITHUB / "workflows" / wf).splitlines():
            if "uses:" in line:
                assert re.search(r"@[0-9a-f]{40} # v\d+", line), f"{wf}: {line.strip()}"


# ---------------------------------------------------------------------- ci.yml
def test_ci_runs_on_main_and_grolla():
    text = _read(GITHUB / "workflows" / "ci.yml")
    assert re.search(r"pull_request:\s*\n\s*branches: \[main, Grolla\]", text)
    assert re.search(r"push:\s*\n\s*branches: \[main, Grolla\]", text)


# --------------------------------------------------------------- dependabot.yml
def test_dependabot_updates_pip_weekly_and_actions_monthly_on_grolla():
    text = _read(GITHUB / "dependabot.yml")
    assert text.startswith("version: 2")
    pip = text[text.index('package-ecosystem: "pip"'):text.index('package-ecosystem: "github-actions"')]
    actions = text[text.index('package-ecosystem: "github-actions"'):]
    for block in (pip, actions):
        assert 'directory: "/"' in block
        assert 'target-branch: "Grolla"' in block
    assert 'interval: "weekly"' in pip
    assert 'update-types: ["minor", "patch"]' in pip  # majors come alone, for manual review
    assert 'interval: "monthly"' in actions


# ---------------------------------------------------------------- installer.iss
def test_installer_output_name_matches_release_asset():
    script = _read(ROOT / "installer.iss")
    assert "OutputBaseFilename=SystemBoost-Setup" in script
    assert '#define AppRepoURL "https://github.com/Grolla05/System_Boost"' in script
    assert "AppUpdatesURL={#AppRepoURL}/releases" in script


def test_installer_update_mode_waits_for_app_and_reopens_it():
    script = _read(ROOT / "installer.iss")
    assert "function EhAtualizacao: Boolean;" in script
    assert "TemParam('UPDATE')" in script
    assert "Wait-Process" in script
    run = script.split("[Run]")[1].split("[Code]")[0]
    reopen = [ln for ln in run.splitlines() if "Check: EhAtualizacao" in ln]
    assert reopen and "skipifsilent" not in reopen[0] and "nowait" in reopen[0]


def test_setup_smoke_test_exists():
    text = _read(ROOT / "release" / "test_setup.ps1")
    assert "SystemBoost-Setup.exe" in text
    assert "/VERYSILENT" in text and "unins000.exe" in text
    assert "version" in text
