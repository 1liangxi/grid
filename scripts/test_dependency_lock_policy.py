"""Regression checks for reproducible dependency installation in CI and docs."""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
PYTHON_VERSION = ROOT / ".python-version"
LIVE_SOURCE = ROOT / "requirements-live.txt"
DEV_SOURCE = ROOT / "requirements-dev.txt"
LIVE_LOCK = ROOT / "requirements-live.lock.txt"
DEV_LOCK = ROOT / "requirements-dev.lock.txt"
WORKFLOW = ROOT / ".github" / "workflows" / "repo-guard.yml"
CANONICAL_REPLAY_ROOT = ROOT / "artifacts" / "replay" / "canonical-2026-08-29"
CANONICAL_LOCK = CANONICAL_REPLAY_ROOT / "dependencies.lock"
CANONICAL_RUNTIME = CANONICAL_REPLAY_ROOT / "runtime.json"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_source_requirements_remain_compatibility_ranges() -> None:
    live = _read(LIVE_SOURCE)
    dev = _read(DEV_SOURCE)
    assert ">=" in live
    assert "-r requirements-live.txt" in dev


def test_lock_files_are_pinned_and_hashed() -> None:
    for path in (LIVE_LOCK, DEV_LOCK):
        text = _read(path)
        assert "==" in text, f"{path.name} must contain exact pins"
        assert "--hash=sha256:" in text, f"{path.name} must contain hashes"
        assert ">=" not in text, f"{path.name} must not contain floating lower bounds"


def test_dev_lock_contains_test_runner() -> None:
    assert "pytest==" in _read(DEV_LOCK)


def test_ci_installs_from_hashed_dev_lock() -> None:
    workflow = _read(WORKFLOW)
    assert "cache-dependency-path: requirements-dev.lock.txt" in workflow
    assert "python -m pip install --require-hashes -r requirements-dev.lock.txt" in workflow
    assert "python -m pip install -r requirements-dev.txt" not in workflow


def test_readme_installs_from_hashed_dev_lock() -> None:
    readme = _read(README)
    assert "python -m pip install --require-hashes -r requirements-dev.lock.txt" in readme
    assert "python -m pip install -r requirements-dev.txt" not in readme


def test_python_version_is_declared_consistently() -> None:
    assert _read(PYTHON_VERSION).strip() == "3.12"
    workflow = _read(WORKFLOW)
    assert 'python-version: "3.12"' in workflow
    for path in (LIVE_LOCK, DEV_LOCK):
        assert "pip-compile with Python 3.12" in _read(path)


def test_readme_separates_current_and_canonical_environments() -> None:
    readme = _read(README)
    assert "artifacts/replay/canonical-2026-08-29/dependencies.lock" in readme
    assert "artifacts/replay/canonical-2026-08-29/runtime.json" in readme
    assert "current development/live environment" in readme
    assert "must not be interpreted as having revalidated `canonical-2026-08-29`" in readme
    assert CANONICAL_LOCK.is_file()
    assert CANONICAL_RUNTIME.is_file()


if __name__ == "__main__":
    test_source_requirements_remain_compatibility_ranges()
    test_lock_files_are_pinned_and_hashed()
    test_dev_lock_contains_test_runner()
    test_ci_installs_from_hashed_dev_lock()
    test_readme_installs_from_hashed_dev_lock()
    test_python_version_is_declared_consistently()
    test_readme_separates_current_and_canonical_environments()
    print("test_dependency_lock_policy OK")
