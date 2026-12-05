from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GITIGNORE = ROOT / ".gitignore"


def test_runtime_replay_and_pending_write_json_are_ignored() -> None:
    lines = {
        line.strip()
        for line in GITIGNORE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    assert "output/replay_run_*.json" in lines
    assert "output/pending_grid_writes.json" in lines


def test_canonical_replay_evidence_is_not_blanket_ignored() -> None:
    text = GITIGNORE.read_text(encoding="utf-8")
    assert "artifacts/replay/" not in {
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
