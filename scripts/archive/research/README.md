# Archived Research Scripts

These 140 scripts were moved here on **2026-09-12** from the `scripts/` root.

## Why they were moved

Each one had **zero inbound references** anywhere in the tracked tree:

- no Python import edge in either direction;
- no repository-relative path citation (`scripts/<name>.py`);
- no basename citation in any tracked `.md`, `.py`, `.json`, `.yml`, or `.txt`
  file;
- not bound by `artifacts/replay/canonical-2026-08-29/manifest.json`.

They are the residue of roughly three weeks of rapid strategy research: variant
families (`*_v2`, `*_v3`, `*_final`), diagnostics (`*_diag`, `*_scan`), and
audits (`*_verify`, `*_stress`, `*_sensitivity`). Nothing here is deleted.

## What did not move, and why

15 candidates were deliberately **withheld** from this archive during the move:

| Reason | Examples |
| --- | --- |
| Imported by production code | `scripts/backtest_range_features.py` — imported by `live_trading/signals.py` |
| Imported by another remaining script | `backtest_lstm.py`, `backtest_oi_ratio_recent.py`, `backtest_fcfs_accurate.py` and 7 others |
| Cited by a live document | `backtest_single_pool_force_trend.py` |
| One internal basename collision | `fetch_dvol.py` |

The lesson is recorded on purpose: a static "no references found" scan is
**necessary but not sufficient**. `live_trading/signals.py` loads
`backtest_range_features` by name, which no naive reference scan would treat as
a dependency. `scripts/check_doc_truth.py` now guards that specific class of
dependency so it cannot be broken silently again.

## Status and how to reverse this

- Status: `HISTORICAL`. These are lineage records, not a command surface.
- They are not imported by anything and are not part of the test suite.
- Nothing in the current runtime, replay, or CI path depends on this directory.

The exact `from -> to` pair for every moved file is recorded in
`.local-evidence/cleanup-analysis/move_log.json`, which also carries a
`reverse` list. Reversal is `git mv` back to `scripts/`, and no file content was
altered by the move (`git` recorded all 140 as `R100`, i.e. 100 % similarity).

To re-derive the classification rather than trust it, re-run the reference scan
described in `docs/CLEANUP_PASS_20260912.md`.
