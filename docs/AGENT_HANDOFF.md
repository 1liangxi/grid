# Agent Handoff

Written 2026-09-13. **This is the starting point for an agent picking up this
repository without prior context.** It does not replace `AGENTS.md`,
`docs/CURRENT_AUTHORITY.md`, or the operating contract; it tells you what changed
recently, what is already settled, and what would waste your time.

> **This document is deliberately written not to expire.** It avoids pinning
> counts, commit hashes, and "N commits behind" figures, because those rot
> within days — an earlier revision of this file was already stale four commits
> after it was written. Where a number matters, it states the command that
> produces it, so you can measure rather than trust.

## 1. Reading order

**`AGENTS.md` owns the reading order** — it is auto-loaded into every agent
session, so it is the copy that cannot be missed. This document deliberately does
not repeat the list; two copies of a reading order drift apart, and an earlier
revision of this file had a seven-item list while `AGENTS.md` had nine, in a
different order.

What is worth knowing before you start reading:

- `AGENTS.md` describes what this repository is, its hard boundaries, and its
  working defaults. It is short. Read it.
- `docs/RESEARCH_EVIDENCE_STATUS_20260902.md` is on the reading list but is
  `HISTORICAL_EVIDENCE` from 2026-09-02, not current status.
- `docs/PHASE2D_BASELINE.md` is a `HISTORICAL_BASELINE`: read it for the frozen
  evidence identities, not for current counts.

## 1b. What this repository is, briefly

It began as a weekend grid bot and grew into an integrated grid + trend system.
`weekend_grid_bot/` is the origin codebase and is still load-bearing — the
integrated engine imports its SODEX client, grid construction, config loader and
process lock — but the standalone bot is not scheduled by anything.
`live_trading/` is where current strategy work happens. `AGENTS.md` has the full
description and the reasoning behind the boundaries.

## 2. State of the repository

Measure it rather than trust this file:

```bash
git ls-files | wc -l                 # tracked entries
python scripts/run_test_suite.py     # canonical suite; expect all passing
python scripts/repo_guard.py preflight
```

- Working tree is clean apart from untracked generated output under `output/`.
- Strategy code, execution semantics, replay semantics, canonical evidence, and
  `data/market.db` were **not modified** by the 2026-09-12/13 work, which was
  documentation, tooling, and repository hygiene only.

## 3. What was done on 2026-09-12/13

A cleanup and verification pass. See `docs/CLEANUP_PASS_20260912.md` for the
move log and reversal record, and `git log --oneline --since=2026-09-12` for the
commit list. In summary:

1. **Reorganised by moving, never deleting.** 140 scripts with zero inbound
   references → `scripts/archive/research/`; 32 documents cited only by indexes
   → `docs/archive/research/`. Git recorded the moves as 100 % renames, so
   history follows each file. Reversal log:
   `.local-evidence/cleanup-analysis/move_log.json`.
2. **Built a documentation truth map and a measured inventory.**
3. **Made documentation drift machine-checkable** — `scripts/check_doc_truth.py`,
   wired into CI.
4. **Made document classification enforceable** —
   `docs/document_status.json` + `tools/build_document_status.py --check`, also
   in CI. A new document the rules cannot classify is written as `UNCLASSIFIED`
   and **fails CI**.
5. **Measured a real baseline** for the first time, and fixed the reason none
   existed: the replay used to sleep 0.25 s per engine tick, roughly a day of
   wall clock per simulated day. The same window now runs in minutes.
6. **Removed the three unrelated-reference gitlinks** (owner-approved; content
   moved to `<UNRELATED_REFERENCE_DIR>`, not deleted).
7. **Removed the scratch worktrees** (~5.5 GB). `.worktrees/` is empty.
8. **Audited the documentation**, and made the unreproducible canonical baseline
   visible in every document that quotes it — previously none of them said so.
9. **Made disposition mandatory, so the clutter cannot simply regrow** —
   `docs/research_artifact_ledger.json` plus three gates: a new script under
   `scripts/`/`tools/` must record what becomes of it, untracked-and-unignored
   local state fails instead of warning, and strategy-surface changes are refused
   in the long-term main workspace. See AGENTS.md §"Finishing a research task".

## 4. Do not re-investigate these — they are settled

| Question | Answer | Evidence |
| --- | --- | --- |
| Why doesn't current code reproduce the frozen canonical numbers? | **The ETH dataset cache the run consumed no longer exists, is not bound by the manifest, and the replacement cannot produce the canonical ETH session dates.** | `docs/CANONICAL_BASELINE_NOT_REPRODUCIBLE.md` |
| Was it the 2026-08-30/31 semantics commits? | **No.** Three code states, including the manifest's own recorded commit, produce identical output. A/B tested on two windows. | `docs/CANONICAL_DIVERGENCE_ATTRIBUTION_20260912.md` |
| Was it the config? | **No.** The sanitized record matches the live config on all 111 shared leaf values; the only difference is a redacted, replay-inert webhook. | `docs/CANONICAL_BASELINE_NOT_REPRODUCIBLE.md` §5.1 |
| What does the current code actually produce? | Full period `2023-01-01 → 2026-08-16`: **+118.3509 %**, max drawdown **−14.3152 %**, 0 errors, 223 s. | `docs/BASELINE_MEASUREMENT_20260912.md` §6 |
| Are the archived scripts dead? | **No — "unreferenced" ≠ dead.** `scripts/grid_engine_variants.py` is imported by the manifest-bound `backtest_calm_ml.py`. Do not archive by citation count alone. | `docs/PROVENANCE_INVESTIGATIONS_20260912.md` §3 |

## 5. Things that will trip you up

1. **A fresh clone cannot run a replay.** `data/market.db` (2.58 GB),
   `live_config.json`, and `output/dataset_cache/` are gitignored and not
   distributed. Tests run without them; a replay does not. There is no
   published rebuild recipe for the database.
2. **The canonical window is not representative.** `2026-01-01 → 2026-08-16`
   shows −19.8855 % drawdown; the full test period shows −14.3152 %. Always
   state the window with the number.
3. **`output/eth_semantic_history.csv` ships without a `start` column**, so
   `live_trading/signals.py` falls back to `ETHUSDT.pkl` for session timestamps.
   That is the unbound input at the heart of §4's first row.
4. **A static "no references found" scan is necessary but not sufficient.**
   Four separate bugs of the same shape — a pattern that silently matches
   nothing — were found in this repository's own tooling during the cleanup:
   CRLF anchors, first-component-only module resolution, relative imports, and
   comma-separated `from pkg import a, b, c`. Prefer `ast` over regex for import
   graph questions.
5. **`--dataset-cache-dir` works**, but `backtest_range_features.py:40`
   hardcodes `<ROOT>/data/market.db`, bypassing `--market-db`. In a worktree
   without `data/`, ETH features silently fail.

## 6. Checks to run before you claim anything

```bash
python scripts/repo_guard.py preflight        # boundaries + local state
python scripts/run_test_suite.py              # canonical suite
python scripts/check_doc_truth.py             # links, bindings, inventory, caveats
python tools/build_document_status.py --check # every document classified
python tools/build_research_artifact_ledger.py --check  # every script dispositioned
```

All run in CI (`.github/workflows/repo-guard.yml`), except `repo_guard.py
preflight`'s local-state checks, which can only fail on a machine that has the
state. A failure is a stop condition, not a reason to weaken the check.

## 7. Open items, all needing an owner decision rather than investigation

- `origin/phase3/*` branches — `UNVERIFIED` research, not described by the
  2026-09-06 handoff. This entry used to say "12"; there are **14**, of which
  **12 are already merged into `main`** and only **2** carry unique work
  (`phase3/admission-regime-decomposition-p3-7b`,
  `phase3/strategy-lineage-equivalence-p3-7c`). That distinction is the whole
  decision: a merged branch is a name to delete, an unmerged one is work to
  preserve or judge. Re-derive rather than trusting a count —
  `git branch -r --list 'origin/phase3/*'` and the same with `--no-merged main`.
  Remote branch topology is not checked in CI on purpose: any fetch can change
  it, so a failure would reflect someone else's push rather than this repository.
- **All 90 unmerged remote branches are now measured**, not just `phase3`:
  `docs/BRANCH_CENSUS_20260913.md`. **84** are `SUPERSEDED_OVERLAP` (every file
  they touch is one `main` changed afterwards) and **6** touch a file `main`
  never touched — only two of which are the `phase3` pair. Nothing was deleted.
  Read that page before proposing any branch removal, and note its caveat: none
  of the 90 is an ancestor of `main`, so deleting one loses its commits.
- `output/rerun-*` (several groups, a few MB total) — retained reproduction
  evidence from an earlier session, including the pandas 3.x run its record
  depends on. Count them with
  `ls -d output/rerun-*` rather than trusting a number here.
- `output/tmp-scripts/` — ignored scratch, provenance unresolved.
- `output/baseline-runs/` — run evidence cited by the documents, a few hundred
  MB. Several full-period A/B runs are metric-identical and could be thinned.
  Measure with `du -sh output/baseline-runs`.
- `repo_grid_fleet/` — MIT, disclosed in `NOTICE`, and now **pinned** to upstream
  commit `7e7668b2` (2026-06-26), verified byte-for-byte across all 129 files. It
  is not the `v1.0.0` tag. Closed as a provenance question; open only as a
  "should this third-party snapshot stay in the tree at all" decision.
- Local credential files are excluded from the repository; only empty templates are tracked.

## 8. If you are asked to do strategy work

Stop and read `docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md`,
`docs/CANONICAL_EXPERIMENT_PROTOCOL.md`, and
`docs/RESEARCH_SELECTION_GOVERNANCE.md` first.

`docs/RESEARCH_HANDOFF_20260906.md` is still the authority for production
enablement. It records: research paused, production baseline BTC B0 / ETH causal
C9 / bilateral D20-D5, SOL Grid excluded. **But it is old, and it does not
mention the `origin/phase3/*` branches.** Measure the gap rather than trust a
number:

```bash
git log --oneline -1 -- docs/RESEARCH_HANDOFF_20260906.md   # when it was written
git rev-list --count <that-commit>..HEAD                    # commits since
git for-each-ref --format='%(refname:short)' refs/remotes/origin/phase3
```

Confirm with the owner before treating either the handoff or those branches as
current.
