# Phase 2D Repository Baseline

> **NOTE ADDED 2026-09-13.** This document freezes the pre-B5 repository
> baseline and the Phase 2 evidence identities. It remains accurate as a record
> of that baseline. Two things it could not have known:
>
> 1. **The Level A canonical replay it records cannot be reproduced.** The ETH
>    dataset cache the run consumed no longer exists and the manifest does not
>    bind it; no code state reproduces the artifact. See
>    [Canonical Baseline: Why It Cannot Be Reproduced](CANONICAL_BASELINE_NOT_REPRODUCIBLE.md).
> 2. Its repository counts (761 tracked entries, 407 Python files, and so on)
>    describe the pre-B5 tree `2bd6cdd`. Today's tree is counted in
>    [Current State Inventory](CURRENT_STATE_INVENTORY.md).
>
> The three gitlinks listed below under "Unresolved gitlinks" were removed from
> the repository on 2026-09-13; that section carries its own note.

This document freezes the repository and evidence baseline established before
Phase 3 experiments. It is a cleanup, provenance, and handoff contract; it is
not a claim that the repository is fully cleaned or that the strategy is
profitable.

## Baseline purpose

Phase 0 through Phase 2D established boundaries for:

- execution invariants and safety;
- execution-equivalent replay semantics;
- canonical reproducibility;
- repository, data, and cache provenance;
- documentation authority; and
- script authority and historical-surface separation.

This baseline does not prove future profitability, production microstructure
equivalence, or that every historical file has been classified. Known debt is
recorded explicitly. `UNKNOWN` is not `DELETE`.

## Repository baseline

The B5 branch is based on the merged Phase 2D-B4 main commit:

`2bd6cdd88643b048e91500dc3e78b9c66ceabec0`

This is the B5 branch base, not the final B5 merge commit. The final Phase 2D
frozen repository commit will be the main commit produced by merging the B5
PR. That SHA must be recorded externally in the B5 review/merge record; this
document intentionally does not self-reference it.

Pre-B5 base-tree inventory (`main` at
`2bd6cdd88643b048e91500dc3e78b9c66ceabec0`):

| Surface | Count at B5 base |
| --- | ---: |
| Git tracked entries | 761 |
| Tracked regular files | 758 |
| Tracked regular-file bytes | 7,679,170 |
| Tracked Python files | 407 |
| Tracked Markdown files | 83 |
| `scripts/` current Python files | 306 |
| `scripts/` current support files | 2 |
| `scripts/archive/` historical Python files | 10 |
| `docs/archive/` files | 11 (10 historical documents plus index) |
| `artifacts/research/archive/` files | 3 (2 evidence files plus index) |
| `artifacts/replay/` files | 13 |

These counts intentionally describe the immutable pre-B5 base tree. The B5
change itself adds this baseline document and a documentation-index link, so
the candidate/final B5 tree is not represented by these counts. The final
merged commit SHA is recorded externally in the B5 merge record.

The current script surface was reduced by explicit relocation, not by deleting
tracked files. The ten archived scripts remain tracked under an explicit
historical path.

## Authority map

The current authority surface is intentionally small:

| Concern | Authority |
| --- | --- |
| Documentation index | [`docs/README.md`](README.md) |
| Strategy | [`CURRENT_STRATEGY_SPEC.md`](CURRENT_STRATEGY_SPEC.md) |
| Execution safety | [`EXECUTION_SAFETY.md`](EXECUTION_SAFETY.md) |
| Replay semantics | [`EXECUTION_REPLAY_SPEC.md`](EXECUTION_REPLAY_SPEC.md) |
| Reproducibility | [`REPLAY_REPRODUCIBILITY.md`](REPLAY_REPRODUCIBILITY.md) |
| Local artifact policy | [`LOCAL_ARTIFACT_STORAGE.md`](LOCAL_ARTIFACT_STORAGE.md) |
| Current script roles | [`scripts/README.md`](../scripts/README.md) |
| Live trading implementation | [`live_trading/README.md`](../live_trading/README.md) |
| Weekend grid implementation | [`weekend_grid_bot/README.md`](../weekend_grid_bot/README.md) |
| Historical documentation | [`docs/archive/README.md`](archive/README.md) |
| Historical research evidence | [`artifacts/research/archive/README.md`](../artifacts/research/archive/README.md) |
| Historical scripts | [`scripts/archive/README.md`](../scripts/archive/README.md) |

The archive indexes describe historical or non-current material. They do not
replace the current strategy, execution, replay, or reproducibility
authorities.

## Immutable evidence identities

### Historical accepted replay

This is a permanently retained Level B historical result, not the current
canonical Level A result.

- Status: `B_PARTIALLY_RECONSTRUCTABLE`
- Immutable report: [`artifacts/replay/accepted-2026-08-16/report.json`](../artifacts/replay/accepted-2026-08-16/report.json)
- Report SHA-256: `19c5a034445e362e674db970689277df403e0f66d0377137afdc780ff8885276`

### Current Level A canonical replay

- Report: [`artifacts/replay/canonical-2026-08-29/report.json`](../artifacts/replay/canonical-2026-08-29/report.json)
- Report SHA-256: `b8f75e64c477e6aebc6bddd4a8f1dd9e2b4c46647cccb9d6a528d3540173f925`
- Manifest: [`artifacts/replay/canonical-2026-08-29/manifest.json`](../artifacts/replay/canonical-2026-08-29/manifest.json)
- Manifest SHA-256: `0049b879fb33f501d13339248991bda4f92a695ba428c84e8be914d086e83462`

These identities are immutable evidence. They must not be replaced by local
generated outputs or regenerated as part of ordinary cleanup.

### Canonical market database identity

`data/market.db` is local/external input, not a Git-tracked file.

- SHA-256: `a4d8a1f95f9cece5c1995b520b0bb12c941bfe9c8d2530eec6d6dcef0faa446e`
- Size: `2,583,212,032 bytes`

Git canonical evidence binds the database identity through metadata and hash.
The database remains in its existing local location.

## Current Level A result summary

The following values are read from the existing canonical report. No replay was
run or regenerated for this baseline:

| Metric | Value |
| --- | ---: |
| Events | 53 |
| Grid starts / stops | 15 / 14 |
| Trend starts / stops | 3 / 3 |
| Errors | 0 |
| Fills | 604 |
| Initial equity | 400 |
| Final equity | 445.0761 |
| Return | +11.2690% |
| Maximum drawdown | -13.5158% |
| Realized PnL | 60.8002 |
| Fees | 8.9431 |
| Funding | 6.7810 |
| Turnover | 74963.8960 |

These are a reproducibility baseline summary, not a forward performance claim.
The historical accepted result above remains a separate Level B artifact.

## Intentionally retained exceptions

### `output/live_engine_replay_report.json`

Classification: `TRACKED_RUNTIME_PATH_EXCEPTION` and
`HISTORICAL / NONCANONICAL`.

The path remains tracked because writer, reader, and path assumptions still
exist. It is protected and must not be restored, deleted, overwritten, or
treated as the Level A canonical report during this freeze.

### `repo_grid_fleet/`

Classification: `DEFERRED_OWNERSHIP_PROVENANCE_REVIEW` — **superseded
2026-09-13.** The review happened: MIT, `github.com/beibei030/grid-fleet`, pinned
to upstream commit `7e7668b2` (2026-06-26), all 129 files byte-identical. See
`NOTICE` and `docs/PROVENANCE_INVESTIGATIONS_20260912.md` §5b.

This section is retained as the record of what B5 knew at the time. B5 did not
move or delete the snapshot, and neither has anything since.

### Unresolved gitlinks

> **NOTE ADDED 2026-09-13 — this section is a historical record, not current
> state.** The owner confirmed on 2026-09-13 that these were unrelated reference
> material and approved removing them from the repository. Their gitlinks were
> dropped and their content moved, not deleted, to
> `<LOCAL_WORKSPACE>/<LOCAL_PROJECT>-unrelated-reference/`. The text below is preserved
> verbatim because it accurately described the tree this baseline froze. See
> `docs/PROVENANCE_INVESTIGATIONS_20260912.md` §1 for the current state.

The following remain `UNKNOWN / DEFERRED` and are unchanged:

- `repo_classic_grid`
- `tmp_bls`
- `tmp_cpi_schedule`

They have no `.gitmodules` mapping in the current tree. Their ambiguity is not
evidence that they are safe to delete.

## Remaining UNKNOWN surfaces

The following unresolved surfaces are frozen explicitly so Phase 3 cannot
mistake them for current authority:

- UNKNOWN docs: 13. These include the BTC range-grid, glossary, older system
  overview, several idle/trend notes, and the SODEX reference documents.
- UNKNOWN scripts: 293 `scripts/*.py` files not listed in the current script
  authority index. They remain in place.
- UNKNOWN tracked outputs/research artifacts: 0 explicitly classified in the
  current ledger; the 117 tracked `output/` files have retained, externalize,
  archive, or protected decisions from the prior reviewed phases.
- Other UNKNOWN top-level entries: the three unresolved gitlinks above and
  deferred ownership/provenance surfaces such as `repo_grid_fleet/`.

No B5 action attempts to eliminate these UNKNOWN surfaces.

## Original dirty workspace: read-only inventory

The original historical workspace is:

`<LOCAL_WORKSPACE>\<LOCAL_PROJECT>`

The measured start and final state are the same:

| State | Count |
| --- | ---: |
| Tracked modified | 1 |
| Tracked deleted | 0 |
| Untracked files | 256 |
| Ignored files | 13,099 |

The tracked modification is exactly:

`output/live_engine_replay_report.json`

Protected historical replay copies remain present and byte-identical:

| File | Size | SHA-256 |
| --- | ---: | --- |
| `output/replay_run_1.json` | 26,946 bytes | `19c5a034445e362e674db970689277df403e0f66d0377137afdc780ff8885276` |
| `output/replay_run_2.json` | 26,946 bytes | `19c5a034445e362e674db970689277df403e0f66d0377137afdc780ff8885276` |

`data/market.db` remains present with the canonical SHA and size recorded
above. No original-workspace cleanup, restoration, stash, or destructive Git
command was executed.

## Original local generated-state inventory

This inventory is descriptive only. None of these decisions authorizes
cleanup in the original workspace.

| Category | Files / bytes | Classification | Future recommendation |
| --- | ---: | --- | --- |
| `data/market.db` | 1 / 2,583,212,032 | `PROTECT` | Preserve; external/local authoritative input |
| Other ignored `data/` | 22 / 79,651,869 | `UNKNOWN` | Per-file provenance review |
| `output/live_models/` | 196 / 75,814,930 | `KEEP_LOCAL` | Externalize/rebuild only after reviewed provenance plan |
| `output/dataset_cache/` | 10 / 1,425,077 | `KEEP_LOCAL` | Retain locally; externalization remains separate |
| `output/logs/` | 2 / 6,397,356 | `SAFE_DELETE_CANDIDATE_AFTER_APPROVAL` | Explicit allowlist and retention review |
| `output/tmp-scripts/` | 43 / 178,557 | `SAFE_DELETE_CANDIDATE_AFTER_APPROVAL` | Review each group before any deletion |
| Walk-forward artifacts | 23 / 226,061 | `PROTECT` | Retain as research/audit evidence |
| Shadow allocator artifacts | 6 / 33,966 | `PROTECT` | Retain as research/audit evidence |
| Other output/generated material | 158 / 54,394,440 | `UNKNOWN` | Classify per path; no bulk action |
| `.venv/` | 12,568 / 333,039,493 | `KEEP_LOCAL` | Rebuildable environment; no B5 action |
| Deployment bundles/config state | 2 / 274,808 | `PROTECT` | Separate security/deployment review |

The remaining ignored/untracked material includes package-local generated
state, analysis/script caches, and temporary test state. It remains local and
untouched; unclear material is `UNKNOWN`, not a deletion instruction.

## Local workspace retention / cleanup ledger

| Category | Decision | Reason |
| --- | --- | --- |
| `market.db` | `PROTECT` | Canonical external input identity |
| `replay_run_1/2` | `PROTECT` | Accepted historical copies; exact SHA preserved |
| Tracked live-engine replay report | `PROTECT / DO_NOT_RESTORE` | Historical evidence and runtime-path exception |
| Timestamped live models | `KEEP_LOCAL` | Generated cache state; may avoid expensive regeneration |
| Dataset caches | `KEEP_LOCAL` | Derived/rebuildable cache with separate provenance boundary |
| Logs | `SAFE_DELETE_CANDIDATE_AFTER_APPROVAL` | Noncanonical diagnostics, but retention is not yet approved |
| Temporary scripts | `SAFE_DELETE_CANDIDATE_AFTER_APPROVAL` | Scratch group requires explicit allowlist |
| Walk-forward/shadow artifacts | `PROTECT` | Research and audit evidence |
| Unresolved unknown files | `UNKNOWN` | Insufficient evidence for action |

The ledger is not an execution plan for this turn. Any future cleanup must use
an explicit reviewed allowlist; no blanket deletion command is authoritative.
A future deletion allowlist must be a subset of paths explicitly classified
`SAFE_DELETE_CANDIDATE_AFTER_APPROVAL`. Untracked root-level files remain
`UNKNOWN` unless separately reviewed; temporary-looking names are not deletion
evidence.

## B1–B4 completion ledger

The reviewed Phase 2D work completed before this baseline is:

- B1 generated-artifact hygiene — PR #5;
- S0 tracked settings secret boundary — PR #6;
- B2 cache/model/deployment artifact externalization — PR #7;
- B3 documentation/research evidence authority separation — PR #8; and
- B4 script authority plus historical diagnostic archive — PR #9.

B5 freezes and documents the resulting state. It does not reopen those scopes.

## Phase 2D acceptance criteria

Phase 2D is considered ready for final review when the following are true:

- a fresh checkout is clean;
- the full test suite passes;
- canonical evidence hashes are unchanged;
- the market database identity is unchanged;
- current documentation authority is explicit;
- current script authority is explicit;
- generated caches are not Git authority;
- historical evidence is separated from current claims;
- remaining UNKNOWN/deferred debt is explicit; and
- original dirty-workspace evidence remains untouched pending explicit approval.

This document records the baseline for that review; it does not claim that all
local cleanup has been executed.

## Phase 3 handoff boundary

Phase 3 has not started. After B5 is merged, Phase 3 experiments must start
from the frozen main baseline and identify:

- the exact repository commit;
- the exact data identity;
- the configuration and relevant settings;
- the experiment hypothesis; and
- the changed variable relative to this Phase 2D baseline.

B5 does not optimize strategy parameters, run candidate strategies, generate
performance comparisons, or alter strategy semantics.

## Phase status

`Phase 2D repository hygiene baseline established`

Known generated-state boundaries are documented, canonical evidence is
preserved, and remaining unresolved surfaces are explicitly deferred. This is
not a claim that the repository is fully cleaned, that all scripts are
understood, or that production equivalence has been proven.
