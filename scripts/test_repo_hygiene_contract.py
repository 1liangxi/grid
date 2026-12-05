from __future__ import annotations

from pathlib import Path

from scripts.run_test_suite import TEST_TARGETS, pytest_command


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "repo-guard.yml"
GITIGNORE = ROOT / ".gitignore"
BACKGROUND_RUNNER = ROOT / "scripts" / "run_tests_bg.ps1"


def test_canonical_test_targets_cover_all_governed_python_areas() -> None:
    assert TEST_TARGETS == (
        "live_trading",
        "weekend_grid_bot",
        "analysis",
        "tools",
        "scripts",
    )
    command = pytest_command(["-p", "no:cacheprovider"])
    assert command[1:4] == ["-m", "pytest", "-q"]
    for target in TEST_TARGETS:
        assert target in command


def test_ci_uses_canonical_runner_and_immutable_action_revisions() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "permissions:\n  contents: read" in text
    assert "python scripts/run_test_suite.py" in text
    assert "actions/checkout@v4" not in text
    assert "actions/setup-python@v5" not in text
    assert "actions/checkout@11d5960a326750d5838078e36cf38b85af677262" in text
    assert "actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065" in text


def test_background_runner_reuses_canonical_test_entrypoint() -> None:
    text = BACKGROUND_RUNNER.read_text(encoding="utf-8")
    assert "scripts\\run_test_suite.py" in text
    assert "live_trading\\tests" not in text
    assert "weekend_grid_bot\\tests" not in text


def test_machine_local_worktrees_and_evidence_are_portably_ignored() -> None:
    lines = {
        line.strip()
        for line in GITIGNORE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    assert ".worktrees/" in lines
    assert ".local-evidence/" in lines
    assert "output/*.log" in lines
    assert "output/*.err" in lines
