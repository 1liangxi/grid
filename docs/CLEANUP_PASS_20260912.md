# Cleanup Pass — 2026-09-12

**Scope approved by the user:** organise and archive by **moving**; produce an
exact-path deletion-candidate list for separate approval.
**Nothing was deleted.**
**Canonical evidence, `data/market.db`, `live_config.json`, strategy semantics,
and execution/replay semantics were not modified.**

Reversal record: `.local-evidence/cleanup-analysis/move_log.json` (contains both
the `moves` list and a `reverse` list).

## 1. Why this pass happened

The repository accumulated 105 tracked Markdown files and 328 scripts across
roughly three weeks and 105 merged pull requests. The recurring problem was not
missing documentation but **unverifiable** documentation: no reader could tell
which of ~70 files in `docs/` still described the system, and a large fraction
of `scripts/` had no identifiable consumer.

Two concrete measurements motivated the pass:

| Measurement | Value |
| --- | ---: |
| `scripts/*.py` with zero inbound references anywhere in the tracked tree | 155 |
| `docs/*.md` cited only by index/enumeration files, never by a substantive document | 47 |

## 2. Method

Reference analysis was evidence-graded rather than name-based. For every tracked
text file, the scan recorded:

- **import edges** resolved through the real module path
  (`live_trading/signals.py` importing `backtest_range_features`);
- **repository-relative path citations** (`scripts/<name>.py`);
- **basename citations**, with bulk enumerators — `docs/README.md`,
  `docs/REPOSITORY_CLEANUP_AUDIT.md`, `docs/PHASE2D_BASELINE.md`, the manifest
  schemas — recorded but not treated as evidence of use.

Two defects in the analysis were found and fixed **before** any file moved, and
both are worth keeping in mind for future passes:

1. The import regex was anchored with `re.M` `^`. Because the working tree
   materialises CRLF, the anchor sits before `\r` and never matched — so every
   file looked import-free. This is exactly the kind of error that produces a
   confident, wrong cleanup.
2. Resolving only the first dotted component (`import live_trading.engine` →
   `live_trading`) found nothing, because packages have no single defining file.

After fixing both, three genuine dependencies surfaced that the broken scan had
missed — including `scripts/backtest_range_features.py`, which
`live_trading/signals.py` imports by name. **A static "no references" result is
necessary but not sufficient.**

## 3. What moved

| Group | Count | From | To |
| --- | ---: | --- | --- |
| Research scripts with zero inbound references | 140 | `scripts/` | `scripts/archive/research/` |
| Documents cited only by index files | 38 | `docs/` | `docs/archive/research/` |
| Unreferenced root-level audit records | 2 | repository root | `docs/` |
| **Total** | **174** | | |

Git recorded all 174 as renames (`R100`, 100 % content similarity for the
scripts). No file content changed except where a relative link pointed at
another file moved in the same pass; the link rewriter reported **0** such
rewrites, and `scripts/check_doc_truth.py` confirms every relative link in every
tracked `.md` file resolves.

### Deliberately withheld from the move

15 script candidates were held back, and the reasons are the interesting part:

| Reason | Files |
| --- | --- |
| Imported by production code | `backtest_range_features.py` |
| Imported by another remaining script | `backtest_lstm.py`, `backtest_oi_ratio_recent.py`, `backtest_eth_exchange_supply_auc.py`, `backtest_eth_gas.py`, `backtest_eth_statefollow_protocol.py`, `backtest_fcfs_accurate.py`, `backtest_macro_blackout_screen.py`, `backtest_portfolio_allocation.py`, `backtest_session_length.py`, `backtest_transition_features.py`, `backtest_detector_replacement_wf.py` |
| Cited by a live document | `backtest_single_pool_force_trend.py` |
| One internal basename collision | `fetch_dvol.py` |

Three documents were also kept on the live surface despite the "weakly cited"
profile: `GLOSSARY.md`, `LIVE_DATA_FALLBACK_POLICY_20260816.md` (a live-data
failure-mode safety policy), and `IMPLEMENTATION_CHECKLIST.md`. **A citation
count is not a judgement about safety relevance.**

## 4. What was added

| File | Purpose |
| --- | --- |
| `docs/DOCUMENTATION_TRUTH_MAP.md` | Per-document verification status and the evidence behind it |
| `docs/CURRENT_STATE_INVENTORY.md` | Measured counts, re-checked automatically |
| `scripts/check_doc_truth.py` | Drift detector: links, governed paths, canonical-manifest bindings, runtime-loaded modules, archive separation, inventory counts |
| `scripts/test_check_doc_truth.py` | Proves the detector fires on injected defects and is green on the real tree |
| `scripts/archive/research/README.md` | Why those 140 scripts moved, and how to reverse it |

The detector is the durable answer to "documentation and code can no longer be
reviewed by hand". It is deliberately narrow: it checks mechanical
correspondence between documents and the tree, not strategy correctness.

## 5. Verification

| Check | Result |
| --- | --- |
| `python scripts/run_test_suite.py` | `636 passed, 19 subtests passed` — identical before and after |
| `python scripts/repo_guard.py preflight` | `PASS` |
| `python scripts/repo_guard.py check` | all `PASS` |
| `python scripts/check_doc_truth.py` | `0` failures |
| `python scripts/test_check_doc_truth.py` | `11 passed` |
| Canonical identities (report, manifest, raw Git blobs) | all `MATCH` |
| `data/market.db` SHA-256 and size | `MATCH` |
| Canonical manifest script bindings | all 7 present and kept in place |

## 6. Not done in this pass

- **No deletion.** See `docs/DELETION_CANDIDATES_20260912.md` for the exact-path
  candidate list awaiting separate approval.
- **No replay was run.** The canonical-reproduction gap recorded in
  `docs/SESSION_ACTIONS_AND_FINDINGS_20260912.md` §6 remains open and
  `UNVERIFIED`; this pass did not reproduce or refute it.
- **No branch, worktree, or local state was changed.** The 4 worktrees, 18 local
  branches, ~5.3 GB of worktree state and uncollected Git objects are listed as
  candidates, not touched.
- **No strategy, allocator, execution, replay, or configuration semantics were
  changed.**
- `repo_grid_fleet/`, the three unmapped gitlinks, and the local credential
  files remain `UNKNOWN` and untouched.
