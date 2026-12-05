from scripts import repo_guard


def test_research_selection_governance_paths_are_mandatory() -> None:
    required = {
        "docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md",
        "docs/RESEARCH_SELECTION_GOVERNANCE.md",
        "artifacts/experiments/selection.schema.json",
        "tools/research_selection.py",
    }
    assert required <= set(repo_guard.GOVERNANCE_PATHS)
