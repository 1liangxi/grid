# Current Script Surface

This index describes the scripts that have an identified current role. It was
rewritten on 2026-09-12 after the research archive pass; the counts and the
grouping below match the tree at that point.

Of the 328 Python files under `scripts/`:

- **178** are on the current surface and are listed or described below;
- **140** moved to [`archive/research/`](archive/research/README.md) because they
  had **zero inbound references** anywhere in the tracked tree;
- **10** were already archived under [`archive/diagnostics/`](archive/diagnostics/).

A script that is not listed here is not automatically obsolete. But it is also
not current authority: `UNKNOWN` is not an archive or deletion decision, and
`UNKNOWN` is not a reason to keep assuming a file is used.

## Canonical / Reproducibility

These are bound by the current replay feature inventory or used to support
canonical provenance. **They must not be moved or deleted.** The Level A
canonical manifest names them explicitly under `feature_artifacts`, and
`scripts/check_doc_truth.py` fails if one goes missing:

- `backtest_calm_ml.py`
- `backtest_calm_ml_funding.py`
- `backtest_eth_dvol_features_auc.py`
- `backtest_final_compare.py`
- `backtest_identifiability_auc.py`
- `backtest_taker_features_auc.py`
- `backtest_taker_sol_nested.py`

## Loaded by name at runtime

These are imported dynamically by the live strategy path, so a normal import
graph does not show the dependency. `scripts/check_doc_truth.py` guards them:

- `backtest_range_features.py` — imported by `live_trading/signals.py`, and the
  reason a purely static "unreferenced" scan is not sufficient evidence;
- `backtest_calm_ml_funding.py`, `backtest_final_compare.py`,
  `backtest_identifiability_auc.py` — imported by `live_trading/sol_model.py`
  when a replay dataset-cache directory is configured.

## Repository guard and test support

- `repo_guard.py` — metadata, protected-path, canonical-identity, gitlink, and
  local-boundary checks.
- `run_test_suite.py` — canonical pytest target set.
- `check_doc_truth.py` — documentation drift checks (links, governed paths,
  manifest bindings, runtime-loaded modules, archive separation, superseded
  banners, the canonical-baseline caveat, inventory counts, and the registry
  figure quoted by the truth map). Run this before trusting any index or
  inventory document.
- `update_inventory.py` — repairs the two machine-checked numbers in the docs
  (the state inventory's measured rows and the truth map's registry-coverage
  figure). Its own size is excluded from the byte total it writes, and it
  repairs the truth map *before* measuring bytes, because that total counts the
  truth map. Both are self-reference bugs this file has already had; see
  `test_update_inventory.py`.
- `test_*.py` — regression tests for the guard and the tooling above. Each one
  injects the defect it guards against, so the suite proves the checks fire
  rather than only that the repository currently passes.
- `reset_test_data.py` — destructive-maintenance safety helper.
- `run_tests_bg.ps1` — background test runner for the local workspace.
- `verify_dashboard.mjs` — local dashboard verification helper.

## Operations and data maintenance

- `watchdog.py` — safety-sensitive operational watchdog; review configuration
  and live-account impact before use.
- `update_data.py`
- `fetch_eth_1m.py`
- `fetch_long_history.py`
- `fetch_multi_market.py`
- `probe_sodex_reads.py` — read-only SODEX inspection; no order action.

Network and database-writing tools require an explicit operator decision and are
not run by repository validation.

## Scripts with a script-level import edge

The remaining current-surface scripts are referenced by other scripts or by
live documentation. They are research lineage, not production entrypoints.
Current strategy truth is in `docs/CURRENT_STRATEGY_SPEC.md`; a dated research
reference does not make a script a current production entrypoint.

## Historical archive

- [`archive/research/`](archive/research/README.md) — 140 research and
  diagnostic scripts with no inbound reference at the time of the 2026-09-12
  pass. Kept for lineage, fully reversible, not a current command surface.
- [`archive/diagnostics/`](archive/diagnostics/README.md) — the earlier
  diagnostic archive.
