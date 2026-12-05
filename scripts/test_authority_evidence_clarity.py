from pathlib import Path

from scripts import repo_guard


ROOT = Path(__file__).resolve().parents[1]


def test_strategy_spec_cannot_self_declare_production_authority() -> None:
    text = (ROOT / "docs/CURRENT_STRATEGY_SPEC.md").read_text(encoding="utf-8")
    assert "IMPLEMENTATION CAPABILITY SPEC — NOT THE PRODUCTION ENABLEMENT RECORD" in text
    assert "## 13. Next v2 changes, in order" not in text
    assert "Historical v2 research notes — superseded as a current queue" in text
    assert "docs/CURRENT_AUTHORITY.md" in text


def test_unresolved_integrated_baseline_is_explicitly_identity_only() -> None:
    handoff = (ROOT / "docs/RESEARCH_HANDOFF_20260906.md").read_text(encoding="utf-8")
    assert "AUDITABILITY_STATUS = IDENTITY_ONLY_NOT_AUDITABLE" in handoff
    assert "not independently parseable, byte-verifiable, or reproducible" in handoff
    assert "Production-parity paper-live result — recorded identity claim" in handoff


def test_authority_sources_are_guarded() -> None:
    required = {
        "docs/CURRENT_AUTHORITY.md",
        "docs/CURRENT_STRATEGY_SPEC.md",
        "docs/RESEARCH_HANDOFF_20260906.md",
        "docs/research_evidence_index.json",
    }
    assert required <= set(repo_guard.GOVERNANCE_PATHS)
