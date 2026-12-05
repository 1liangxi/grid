# Documentation Index

This index is the preferred starting point for a new contributor.

**If you are an agent with no prior context for this repository, start with
[Agent Handoff](AGENT_HANDOFF.md)** — it records what recently changed, what is
already settled, and what would waste your time.

Current-state claims are resolved by [Current Project Authority](CURRENT_AUTHORITY.md);
do not infer production enablement from the age or title of another document.
For "is this document still true?", read
[Documentation Truth Map](DOCUMENTATION_TRUTH_MAP.md). For measured counts, read
[Current State Inventory](CURRENT_STATE_INVENTORY.md). For "may this document be
used for current decisions at all?", see the machine-readable
[document status registry](document_status.json).

## Start Here

- [Agent Handoff](AGENT_HANDOFF.md) — orientation for a new agent
- [Current Project Authority](CURRENT_AUTHORITY.md) — authority order and resolved production/research state
- [Decisions](DECISIONS.md) — why things are the way they are: what is dormant, what was removed, what was sanitized out of history
- [Documentation Truth Map](DOCUMENTATION_TRUTH_MAP.md) — per-document verification status and evidence
- [Current State Inventory](CURRENT_STATE_INVENTORY.md) — measured counts, re-checked by `scripts/check_doc_truth.py`
- [Document status registry](document_status.json) — one status per tracked document; enforced by `tools/build_document_status.py --check`
- [AI Operating Contract](AI_OPERATING_CONTRACT.md) — operating boundary, classification vocabulary, stop conditions

## Current / Authoritative

- [Current Strategy Research Handoff — 2026-09-06](RESEARCH_HANDOFF_20260906.md) — production enablement and research status as of that date
- [Current Strategy Research Status — 2026-09-06](STRATEGY_RESEARCH_STATUS_20260906.md)
- [Current Strategy Spec](CURRENT_STRATEGY_SPEC.md) — implementation-capability semantics; **not** a production-enablement record
- [Strategy Research Operating Protocol](STRATEGY_RESEARCH_OPERATING_PROTOCOL.md)
- [Canonical Experiment Protocol](CANONICAL_EXPERIMENT_PROTOCOL.md) — the Phase 3 experiment contract; `ONE HYPOTHESIS + ONE CHANGED VARIABLE`, bound before the result exists
- [Research Selection Governance](RESEARCH_SELECTION_GOVERNANCE.md)
- [Local Artifact Storage Policy](LOCAL_ARTIFACT_STORAGE.md)
- [Registered local market input identities](LOCAL_MARKET_INPUTS.json) — exact noncanonical snapshots; frozen Phase 2 identity unchanged

## Active Design

- [Execution Safety](EXECUTION_SAFETY.md)
- [Execution Replay Specification](EXECUTION_REPLAY_SPEC.md)
- [Replay Reproducibility](REPLAY_REPRODUCIBILITY.md)
- [Phase 2D Baseline](PHASE2D_BASELINE.md) — frozen Phase 2 evidence identities; its repository counts are **historical**
- [Live Data Fallback Policy](LIVE_DATA_FALLBACK_POLICY_20260816.md)
- [Live Trading README](../live_trading/README.md)
- [Weekend Grid Bot README](../weekend_grid_bot/README.md)
- [SODEX API reference (vendored upstream)](sodex/docs_rest.md)

## Replay, Evidence and Known Defects

- [Baseline Measurement — 2026-09-12](BASELINE_MEASUREMENT_20260912.md) — what the current code actually produces, and what it costs to run
- [Replay Data Provenance — 2026-09-12](REPLAY_DATA_PROVENANCE_20260912.md) — what the replay actually reads, and where it comes from
- [Canonical Baseline: Why It Cannot Be Reproduced](CANONICAL_BASELINE_NOT_REPRODUCIBLE.md) — the identified cause
- [Canonical Divergence Attribution](CANONICAL_DIVERGENCE_ATTRIBUTION_20260912.md) — the A/B experiment that ruled out the code
- [Provenance Investigations — 2026-09-12](PROVENANCE_INVESTIGATIONS_20260912.md) — gitlinks, vendored snapshots, reachability
- [Machine-readable research evidence index](research_evidence_index.json)
- [Research Evidence Status — 2026-09-02](RESEARCH_EVIDENCE_STATUS_20260902.md) — historical evidence, not current status
- [Canonical replay artifacts](../artifacts/replay/)
- [Historical research evidence archive](../artifacts/research/archive/README.md)

## Repository Maintenance

- [Cleanup Pass — 2026-09-12](CLEANUP_PASS_20260912.md) — what was moved, with a reversal log
- [Deletion Candidates — 2026-09-12](DELETION_CANDIDATES_20260912.md) — exact paths, and which groups were executed on 2026-09-13
- [Repository Cleanup Audit — 2026-08-29](REPOSITORY_CLEANUP_AUDIT.md) — read-only inventory; its counts describe the 2026-08-29 tree
- [Post-Phase 2D Audit and Phase 3 Handoff — 2026-08-29](archive/research/POST_PHASE2D_AUDIT_20260829.md)
- [Strategy Lineage Remediation Audit — 2026-08-31](archive/research/STRATEGY_LINEAGE_REMEDIATION_AUDIT_20260831.md)
- [Session Actions and Findings — 2026-09-12](SESSION_ACTIONS_AND_FINDINGS_20260912.md) — an earlier session's record of the reproduction gap
- [Historical scripts archive](../scripts/archive/README.md)
- [Historical documentation archive](archive/README.md)

## Historical Archive

- [Historical documentation archive](archive/README.md)
- [Historical research evidence archive](../artifacts/research/archive/README.md)

Documents not listed above remain in place pending an explicit classification
and reference review. `UNKNOWN` does not mean historical, authoritative, or
safe to move. `docs/document_status.json` is the complete, enforced registry;
this page is the human-readable route into it.
