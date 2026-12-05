# Repository Cleanup Audit

Phase 2D-A, read-only inventory and recommendation only.

Audit date: 2026-08-29
Audit branch: `chore/repository-cleanup-audit`
Audit base: `6a5c52e61750963596302049e6c5c55d0e5cac49` (`origin/main`)
Clean audit worktree: `<LOCAL_WORKSPACE>/<LOCAL_PROJECT>-cleanup-audit`
Original historical workspace: `<LOCAL_WORKSPACE>/<LOCAL_PROJECT>`

No existing file was deleted, restored, moved, or overwritten. No strategy,
runtime, replay semantics, canonical artifact, `.gitignore`, branch, or
worktree was changed. The only intended repository change in this phase is
this document.

## A. Executive summary

The repository is a hybrid research, execution, replay, and vendored-reference
tree. The main cleanup pressure comes from four different kinds of content
being mixed together:

1. The active Python execution system (`live_trading/`, `weekend_grid_bot/`,
   and `analysis/`).
2. A large flat research surface: 318 files under `scripts/`, of which 316
   are Python scripts with different evidence levels.
3. Mutable/generated files under tracked `output/`, including dataset caches,
   a model cache, reports, CSVs, plots, logs, and empty error logs.
4. Historical local material in the original workspace: a 2.41 GiB market
   database, 195 newly generated model files, replay outputs, test scratch
   files, runtime logs, and a local Python environment.

The clean target tree contains 776 tracked entries totaling 10,123,645 bytes
(9.65 MiB). The original dirty workspace has 751 tracked files totaling
9,592,452 bytes (9.15 MiB), one tracked modification, 256 untracked files
totaling 75,900,454 bytes (72.38 MiB), and 13,099 ignored files totaling
3,100,583,768 bytes (2.89 GiB). The tracked-file count differs because the
original workspace is still on `feat/execution-equivalent-replay`, while the
audit worktree is based on the later squashed `origin/main`.

The largest safe cleanup opportunities are generated research output,
untracked scratch replay runs, long-lived model/cache material, and the
embedded TypeScript reference snapshot. The highest-risk areas are the
canonical replay evidence, the default mutable replay-report path, model and
dataset provenance, the tracked `weekend_grid_bot/settings.env` path, and
scripts that are dynamically imported by the replay path.

### Classification ledger

The following ledger is mutually exclusive for the 776 tracked entries in the
clean target tree. `CANONICAL` is a protection classification; the protected
`docs/REPLAY_REPRODUCIBILITY.md` is counted under `KEEP` because the ledger
does not double-count entries. Workspace-only candidates are listed
separately below.

| Classification | Tracked entries | Main contents |
| --- | ---: | --- |
| `CANONICAL` | 33 | 13 replay artifact files, current strategy spec, all 10 replay-support tools, 2 canonical feature modules, and 7 manifest-bound feature scripts |
| `KEEP` | 112 | active runtime, tests, analysis service, active design/audit docs, operational/data-maintenance scripts, root requirements/ignore policy, and the current mutable replay report required by walk-forward tooling |
| `EXTERNALIZE` | 140 | `repo_grid_fleet/` snapshot (129 files), 10 tracked dataset-cache pickles, and the tracked SOL model cache |
| `ARCHIVE` | 300 | historical docs, historical research scripts, tracked research outputs, historical report files, root deployment bundles, and the weekend report |
| `DELETE_CANDIDATE` | 8 | eight byte-identical zero-byte tracked output error/log files; delete only in a later approved cleanup commit |
| `UNKNOWN` | 183 | 167 scripts without current reference evidence, 13 docs without a safe status, and 3 unresolved gitlinks |

This ledger is conservative. `UNKNOWN` is not an instruction to delete.

## B. Top-level directory inventory

Counts and sizes below are for the clean audit worktree. Directory sizes are
the sizes of checked-out tracked regular files; the three gitlinks have no
checked-out payload in this worktree.

| Path | Tracked count | Size | Classification | Reason |
| --- | ---: | ---: | --- | --- |
| `analysis/` | 15 | 1.14 MiB | `KEEP` | Local dashboard, database access, review and analysis service; imports live/runtime-related modules and reads `data/market.db`. |
| `artifacts/` | 13 | 303.85 KiB | `CANONICAL` | Accepted historical and current Level A replay evidence plus manifest schema. |
| `docs/` | 64 | 444.76 KiB | mixed: `CANONICAL`, `KEEP`, `ARCHIVE`, `UNKNOWN` | One authoritative strategy spec, active safety/replay docs, audit evidence, historical research, and unresolved status conflicts. |
| `live_trading/` | 47 | 442.74 KiB | mixed: `CANONICAL`, `KEEP` | Current execution, state, signals, model, replay, scheduler, and regression tests. |
| `output/` | 138 | 4.01 MiB | mixed: `KEEP`, `EXTERNALIZE`, `ARCHIVE`, `DELETE_CANDIDATE` | Tracked generated caches, mutable reports, research results, plots, logs, and empty error files. |
| `repo_grid_fleet/` | 129 | 965.57 KiB | `EXTERNALIZE` | Separate TypeScript grid-fleet snapshot; valuable reference material but not part of the active Python execution surface. |
| `scripts/` | 318 | 1.45 MiB | mixed: `CANONICAL`, `KEEP`, `ARCHIVE`, `UNKNOWN` | Seven scripts are manifest-bound; a small set is operational/data-maintenance; the remainder is research or unclear. |
| `tools/` | 10 | 51.46 KiB | `CANONICAL` | Replay provenance, manifest, feature inventory, data-quality, runtime-evidence, and sanitized-config support. |
| `weekend_grid_bot/` | 32 | 243.62 KiB | `KEEP` | Older but still imported runtime components, SODEX client, grid/risk/state logic, and tests. |
| root regular files | 7 | 679.70 KiB | mixed: `KEEP`, `ARCHIVE` | `.gitignore`, two requirements files, three ZIP bundles, and `WEEKEND_GRID_REPORT.md`. |
| `repo_classic_grid` | gitlink | 0 checked-out bytes | `UNKNOWN` | Gitlink points to `f3954d21...` but there is no `.gitmodules` mapping; the worktree is empty. |
| `tmp_bls` | gitlink | 0 checked-out bytes | `UNKNOWN` | Gitlink points to `ac358c9...` but there is no `.gitmodules` mapping; purpose is not recoverable from the current tree. |
| `tmp_cpi_schedule` | gitlink | 0 checked-out bytes | `UNKNOWN` | Gitlink points to `ad97494...` but there is no `.gitmodules` mapping; purpose is not recoverable from the current tree. |

There is no top-level `README.md` and no top-level `tests/` directory. Tests
are currently colocated under `live_trading/tests/` and
`weekend_grid_bot/tests/`.

### Tracked repository totals

- Tracked files/entries: `776`
- Tracked regular-file bytes: `10,123,645` (`9.65 MiB`)
- Python files: `407`
- Markdown files: `76` (`64` under `docs/`)
- JavaScript files: `53`
- TypeScript files: `44`
- CSV files: `38`
- JSON files: `21`
- Log/error files: `38` (`30 .log` plus `8 .err`)
- Pickle files: `11` (`10` dataset-cache files plus `1` model file)
- ZIP files: `3`
- PNG files: `7`
- Named test files: `30`
- Tracked databases: `0`
- Tracked binary/data-looking files (`.pkl`, `.zip`, `.png`): `21`

The 10 largest tracked regular files are:

| Size | Path |
| ---: | --- |
| 1,006.74 KiB | `analysis/frontend/vendor/echarts.min.js` |
| 583.71 KiB | `scripts_deploy.zip` |
| 496.17 KiB | `output/grid_ideas_results_ETHUSDT.csv` |
| 493.13 KiB | `output/grid_ideas_results.csv` |
| 385.48 KiB | `output/live_models/sol_model.pkl` |
| 291.81 KiB | `output/grid_ideas_results_BTCUSDT.csv` |
| 200.40 KiB | `output/dataset_cache/SOLUSDT_w6_l10_d2.pkl` |
| 153.56 KiB | `artifacts/replay/canonical-2026-08-29/model-usage.json` |
| 134.14 KiB | `output/dataset_cache/ETHUSDT_w8_l10.pkl` |
| 134.14 KiB | `output/dataset_cache/SOLUSDT_w10.pkl` |

The first size is approximately 1,006.74 KiB in the PowerShell file-size
report.

## C. Canonical protected set

The following paths are protected from cleanup and must not be replaced by a
newly generated equivalent without a separate reproducibility decision.

### Historical accepted replay (`B_PARTIALLY_RECONSTRUCTABLE`)

- `artifacts/replay/accepted-2026-08-16/report.json`
  - SHA-256: `19c5a034445e362e674db970689277df403e0f66d0377137afdc780ff8885276`
- `artifacts/replay/accepted-2026-08-16/manifest.json`
  - Explicitly records the historical report, the two workspace exact copies,
    and the incomplete provenance boundary.
- The two original-workspace copies
  `output/replay_run_1.json` and `output/replay_run_2.json` are byte-identical
  to the accepted report. They remain untouched in this phase.

### Current Level A replay (`A_CANONICAL`)

Protected directory:

`artifacts/replay/canonical-2026-08-29/`

It contains the canonical report, manifest, sanitized config, data metadata,
data quality, dependency lock, feature inventory, model-usage trace,
run-comparison, and runtime evidence. The report is:

- SHA-256: `b8f75e64c477e6aebc6bddd4a8f1dd9e2b4c46647cccb9d6a528d3540173f925`
- Classification: `A_CANONICAL`
- Replay window: `2026-01-01` through `2026-08-16`
- Model-usage records: `225`
- Scheduled SOL decisions: `75`
- SOL outcomes: `75 evaluated`, `75 generated`, `75 invoked`, `0 failed`
- Database SHA-256 bound by the manifest:
  `a4d8a1f95f9cece5c1995b520b0bb12c941bfe9c8d2530eec6d6dcef0faa446e`
- Database size bound by the manifest: `2,583,212,032` bytes

The manifest binds generation commit/tree evidence from the Phase 2C
reproduction (`generation_code_sha=f2156034...`,
`generation_tree_sha=4b229f22...`, branch/ref
`feat/level-a-canonical-replay`). It is evidence of that run, not a statement
that every current `origin/main` file has the same bytes.

### Reproducibility framework and supporting code

Protect:

- `docs/CURRENT_STRATEGY_SPEC.md`
- `docs/REPLAY_REPRODUCIBILITY.md`
- `artifacts/replay/manifest.schema.json`
- all 10 files under `tools/`, especially:
  `replay_provenance.py`, `build_replay_manifest.py`,
  `build_canonical_manifest.py`, `build_feature_inventory.py`,
  `build_data_metadata.py`, `build_runtime_evidence.py`, `data_quality.py`,
  `canonical_runs.py`, and `export_sanitized_replay_config.py`
- `live_trading/replay_engine.py`, `execution_comparison.py`,
  `mock_execution.py`, `historical_data.py`, `replay_scenarios.py`,
  `scheduler.py`, `signals.py`, and `sol_model.py`
- the seven manifest-bound feature scripts listed in section E

The current manifest's feature implementation hashes are not all current-tree
hashes. Exact checks found current-tree matches for `signals.py`,
`backtest_calm_ml.py`, `backtest_eth_dvol_features_auc.py`,
`backtest_taker_features_auc.py`, and `backtest_taker_sol_nested.py`; the
manifest-bound hashes for `sol_model.py`, `backtest_calm_ml_funding.py`,
`backtest_final_compare.py`, and `backtest_identifiability_auc.py` do not match
their current-tree bytes. This is a provenance boundary to preserve, not a
reason to alter the canonical artifacts.

## D. Original dirty workspace inventory

All status and size commands below were read-only. The original working tree
and index were not cleaned or overwritten.

### Git status categories

| Category | Count | Size / note |
| --- | ---: | --- |
| tracked modified | 1 | `output/live_engine_replay_report.json`, currently 2,291 bytes; diff is 75 added / 1,560 removed lines against its branch HEAD |
| tracked deleted | 0 | None |
| untracked | 256 | 75,900,454 bytes (`72.38 MiB`), all under `output/` |
| ignored | 13,099 | 3,100,583,768 bytes (`2.89 GiB`) |

The original workspace is on `feat/execution-equivalent-replay` at
`bde248e9...`, not on `origin/main`; its tracked tree has 751 files. This is
why the clean target tree and original tracked counts differ.

### Original ignored distribution

| Top-level path | Ignored count | Size | Recommendation |
| --- | ---: | ---: | --- |
| `data/` | 23 | 2.48 GiB | `EXTERNALIZE`; preserve `market.db` and verify metadata before any action |
| `.venv/` | 12,568 | 317.61 MiB | Local environment; not repository content; `KEEP LOCAL` or rebuild separately |
| `output/` | 30 | 55.60 MiB | Mixed logs, legacy report, state; externalize/archive, with retention review |
| `weekend_grid_bot/` | 62 | 40.62 MiB | Mostly runtime logs/state and Python cache; keep only active operational state |
| `scripts/` | 329 | 2.40 MiB | Mostly `__pycache__`; generated and not repository content |
| `live_trading/` | 61 | 823.96 KiB | Mostly Python cache; generated |
| root | 2 | 268.37 KiB | Local generated/config-like files; inspect paths before any deletion |
| `analysis/` | 10 | 124.36 KiB | Local Python cache/generated analysis material |

### Original untracked `output/` distribution

| Group | Count | Size | Classification |
| --- | ---: | ---: | --- |
| `output/live_models/*.pkl` | 195 | 75,420,203 bytes | `EXTERNALIZE` / `KEEP LOCAL` cache; not safe to delete as a set |
| `output/tmp-scripts/` | 43 | 178,557 bytes | `DELETE_CANDIDATE` later, medium-risk scratch group |
| `output/walkforward_allocator_artifacts/` | 9 | 130,476 bytes | `ARCHIVE` research/audit evidence |
| other untracked output reports | 9 | 171,218 bytes | 2 accepted-report copies are conditional delete candidates; other scenario/shadow/summary outputs are `ARCHIVE` |

The two untracked accepted-report copies have these exact results:

- `output/replay_run_1.json`: 26,946 bytes,
  SHA-256 `19c5a034445e362e674db970689277df403e0f66d0377137afdc780ff8885276`
- `output/replay_run_2.json`: 26,946 bytes,
  SHA-256 `19c5a034445e362e674db970689277df403e0f66d0377137afdc780ff8885276`

The accepted Git artifact exists and the accepted manifest references these
workspace copies as evidence. Therefore they are low-risk future
`DELETE_CANDIDATE`s after retention approval, but they were not deleted here.

### Largest repository/workspace items

| Rank | Size | Status | Path |
| ---: | ---: | --- | --- |
| 1 | 2.41 GiB | ignored | `data/market.db` |
| 2 | 65.07 MiB | ignored | `data/forex_factory_cache.csv` |
| 3 | 43.09 MiB | ignored | `output/legacy_live_engine_replay_report.json` |
| 4 | 19.55 MiB | ignored | `.venv/Lib/site-packages/numpy.libs/libscipy_openblas64_-327b2e0bcffce2882e0dc04cdeb4eaa6.dll` |
| 5 | 19.32 MiB | ignored | `.venv/Lib/site-packages/scipy.libs/libscipy_openblas-197ee2fc9b4d071f7e048078cac74115e2.dll` |
| 6 | 10.00 MiB | ignored | `weekend_grid_bot/data/bot.log.1` |
| 7 | 10.00 MiB | ignored | `weekend_grid_bot/data/bot.log.2` |
| 8 | 10.00 MiB | ignored | `weekend_grid_bot/data/bot.log.3` |
| 9 | 9.72 MiB | ignored | `weekend_grid_bot/data/bot.log` |
| 10 | 6.40 MiB | ignored | `output/legacy-replay-bg-stdout.log` |

The next-largest local items include `output/logs/live_events.jsonl`
(6.10 MiB), `data/btc_perp_5m.csv` (6.02 MiB), and `data/btc_15m.csv`
(2.60 MiB).

## E. Scripts classification

There are 318 tracked files under `scripts/`: 316 Python files,
`run_tests_bg.ps1`, and `verify_dashboard.mjs`. AST parsing succeeded for all
407 tracked Python files; no parse errors were found.

### `CANONICAL_REPLAY_DEPENDENCY` — 7

These paths are explicitly bound by the current Level A feature inventory and
must not be deleted based on their research-style names:

- `scripts/backtest_calm_ml.py`
- `scripts/backtest_calm_ml_funding.py`
- `scripts/backtest_eth_dvol_features_auc.py`
- `scripts/backtest_final_compare.py`
- `scripts/backtest_identifiability_auc.py`
- `scripts/backtest_taker_features_auc.py`
- `scripts/backtest_taker_sol_nested.py`

### `ACTIVE_RUNTIME_DEPENDENCY` — 1

- `scripts/watchdog.py` imports `weekend_grid_bot` runtime modules and is
  referenced by operational documentation. It is not imported by
  `live_trading`, but it is a runtime/operations surface and must not be
  removed without an explicit watchdog decision.

### `ACTIVE_RESEARCH` / data-maintenance evidence — 5

These are local-import edges or data-maintenance/probe tools, not proven
production dependencies:

- `scripts/fetch_eth_1m.py`
- `scripts/fetch_long_history.py`
- `scripts/fetch_multi_market.py`
- `scripts/probe_sodex_reads.py`
- `scripts/update_data.py`

They import `analysis.db` or `weekend_grid_bot` modules and should remain
available until data ownership and operational ownership are documented.

`scripts/run_tests_bg.ps1` and `scripts/verify_dashboard.mjs` are also
`KEEP` operational/test support files.

### `HISTORICAL_RESEARCH` — 136

These are scripts referenced by historical research/process documents but not
in the current runtime import graph and not bound by the Level A feature
inventory after subtracting the seven canonical scripts, the watchdog, and the
five active data-maintenance/probe scripts. They should be preserved as
historical research until the associated evidence is archived or its value is
explicitly retired.

The group covers the historical analysis, BNB/TRX, chain-activity, daily-gate,
delayed-entry, ETH/SOL, FCFS, gap, grid, macro, portfolio, range, re-anchor,
stablecoin/DVOL, taker-imbalance, trend, volatility, walk-forward, fetch, and
dashboard-era scripts referenced from the dated documents. The most important
non-canonical references include `backtest_grid.py`, `backtest_perp.py`,
`backtest_risk.py`, `backtest_range_detector.py`,
`backtest_single_pool_force_trend_exact.py`, `backtest_trend_daily_intraday_confirm.py`,
`backtest_walkforward.py`, `fetch_1m_backfill.py`, `fetch_btc_data.py`,
`fetch_funding_oi.py`, `regime_research.py`, and `weekend_er_test.py`.

### `UNKNOWN` — 167 Python scripts

These scripts have no current runtime import, canonical feature-inventory
binding, or tracked-document path evidence under the static scan. They include
many files whose names suggest variants or experiments, such as `*_v2`,
`*_v3`, `*_final`, `*_new`, `*_test`, `*_diag`, `*_compare`, `*_verify`,
`*_audit`, `*_scan`, `*_robust`, `*_stress`, and `*_sensitivity`.

This is a reference-uncertainty result, not a deletion recommendation. A
later script cleanup must inspect each candidate's imports, data inputs,
output paths, historical conclusions, and deployment expectations. No script
is classified as safe-to-delete solely from its filename.

### Duplicate/superseded finding

- No byte-identical duplicate was found among the 316 tracked Python scripts.
- The apparent variant families are not enough evidence for removal.
- Exact duplicate checking did find eight zero-byte tracked output logs, listed
  under `DELETE_CANDIDATE`; no non-empty tracked output files were byte-
  identical.

### Reference audit evidence

The local Python import scan found, among other edges:

- `live_trading/replay_engine.py` imports the active replay, execution,
  historical-data, scenario, scheduler, signal, and model modules.
- `live_trading` and tests import selected `weekend_grid_bot` components,
  including configuration, grid, process lock, and SODEX client code.
- `analysis/server.py` imports analysis engine/config/database/review modules.
- `live_trading/sol_model.py` dynamically imports
  `backtest_calm_ml_funding`, `backtest_final_compare`, and
  `backtest_identifiability_auc` when a replay dataset-cache directory is
  configured. This is a direct reason not to remove those scripts.

## F. Docs classification

The repository has 64 tracked Markdown files under `docs/`. The safe active
truth surface is currently small, but historical documents contain useful
research and audit evidence.

### `AUTHORITATIVE` — 1

- `docs/CURRENT_STRATEGY_SPEC.md`

It explicitly says it is the authoritative description of the strategy
represented by `live_trading/`.

### `ACTIVE_DESIGN` — 5

- `docs/EXECUTION_SAFETY.md`
- `docs/EXECUTION_REPLAY_SPEC.md`
- `docs/IMPLEMENTATION_CHECKLIST.md`
- `docs/LIVE_DATA_FALLBACK_POLICY_20260816.md`
- `docs/REPLAY_REPRODUCIBILITY.md`

`REPLAY_REPRODUCIBILITY.md` is both active design and a protected
reproducibility document.

### `AUDIT_EVIDENCE` — 3

- `docs/INTEGRATED_BLIND_REPORT_20260816.md`

### `HISTORICAL_PROCESS_NOTE` — 38

`BNB_RESEARCH_20260815.md`, `BNB_TRX_SCREEN_20260815.md`,
`BREAKOUT_RESUME_FIRST_20260815.md`, `CHAIN_ACTIVITY_FINDINGS_20260815.md`,
`DAILY_CAPITAL_POOL_20260815.md`,
`DELAYED_ENTRY_20260815.md`, `ETH_EXCHANGE_SUPPLY_FINDINGS_20260815.md`,
`ETH_OPTIMIZATION_20260815.md`, `ETH_SHORT_HORIZON_20260815.md`,
`EXPECTED_PAYOFF_ENTRY_20260815.md`, `FAST_KILL_FINDINGS_20260815.md`,
`FCFS_PATH_ROBUST_20260815.md`, `FINAL_STRATEGY_CONCLUSION.md`,
`FROZEN_PRETRADE_CONFIG_20260815.md`, `GRID_IDEAS_VALIDATION.md`,
`IDLE_CALM_FEATURE_ANATOMY_20260815.md`, `IDLE_TREND_BTC_20260815.md`,
`MACRO_BLACKOUT_FINDINGS_20260815.md`, `NESTED_PROFIT_FINDINGS_20260815.md`,
`NEW_DATA_SOURCES_PLAN.md`, `PARTIAL_PATH_DYNAMIC_KILL_20260815.md`,
`PORTFOLIO_ALLOCATION_20260815.md`, `PORTFOLIO_VALIDATION_20260815.md`,
`PRETRADE_CHECK_20260815.md`, `PRICE_ACTION_HYPOTHESIS_20260815.md`,
`RESEARCH_JOURNEY_20260818.md`, `ROLLING_BOOTSTRAP_20260815.md`,
`SESSION_CAPITAL_POOL_20260815.md`, `SOL_ETH_REMEDIATION_PLAN.md`,
`SOL_FINAL_CANDIDATE_20260815.md`, `STABLECOIN_DVOL_FINDINGS_20260815.md`,
`STRATEGY_RESEARCH_20260813.md`, `STRATEGY_RESEARCH_20260815.md`,
`TAKER_IMBALANCE_FINDINGS_20260815.md`, `TRANSITION_FEATURES_20260815.md`,
`TREND_INTRADAY_CONFIRM_20260817.md`, `VOL_TARGET_FINDINGS_20260815.md`.

These should eventually be placed under a clearly named historical research
surface, but not removed until their conclusions have been indexed or
superseded explicitly.

### `SUPERSEDED_CANDIDATE` — 4

- `docs/CODEX_REVIEW_FIXES_BACKTEST_20260820.md`
- `docs/FINAL_LIVE_PLAN_20260816.md`
- `docs/FINAL_PRECHECK_20260816.md`
- `docs/PROJECT_HANDOFF_20260819.md`

They contain useful process/evidence material, but their “final/current”
language can conflict with `CURRENT_STRATEGY_SPEC.md`. Archive only after
adding a clear historical banner and preserving inbound links.

### `UNKNOWN` — 13

- `docs/BTC_RANGE_GRID_STRATEGY.md`
- `docs/GLOSSARY.md`
- `docs/IDLE_RICH_FEATURES_20260816.md`
- `docs/SESSION_TREND_IDLE_20260816.md`
- `docs/SINGLE_POOL_FORCE_TREND_20260816.md`
- `docs/SYSTEM_OVERVIEW.md`
- `docs/sodex/docs_fees.md`
- `docs/sodex/docs_perps_api.md`
- `docs/sodex/docs_ratelimit.md`
- `docs/sodex/docs_rest.md`
- `docs/sodex/docs_sodex_liquidations.md`
- `docs/sodex/docs_sodex_margin_tiers.md`
- `docs/sodex/docs_sodex_margining.md`

`SYSTEM_OVERVIEW.md` is particularly important to review because it still
describes older/reference surfaces as part of the current system. The SODEX
documents may be active reference material, but their ownership/status was not
proven by the current static scan.

## G. `output/`, data, models, and cache policy

### Tracked `output/` inventory

The clean tree has 138 tracked output files:

- 10 dataset-cache pickles: `output/dataset_cache/`
- 1 tracked model cache: `output/live_models/sol_model.pkl`
- 36 log/error files under `output/`
- 3 JSON reports: `live_engine_replay_report.json`,
  `local_simulation_report.json`, and
  `legacy_live_engine_replay_summary.json`
- 88 other research outputs: CSV, TXT, PNG, and HTML
- 8 of the 36 tracked output log/error files are zero-byte files with the
  same SHA-256; no tracked text references were found for them. These are the
  eight low-risk tracked `DELETE_CANDIDATE`s.

### `output/live_engine_replay_report.json`

This is a historical, non-authoritative tracked snapshot. It must not be
treated as the canonical report. It is nevertheless not a safe immediate
delete because:

- `live_trading/replay_engine.py` writes this default filename for an unflagged
  replay.
- `live_trading/walkforward_eval.py` reads this path as the baseline source and
  preserves/restores it around evaluation runs.
- `live_trading/shadow_replay.py` has a default path assumption for the same
  report family.
- Existing docs explicitly distinguish this mutable snapshot from the
  accepted and Level A artifacts.
- The original dirty workspace currently has a user modification to this
  file.

The clean `origin/main` bytes have SHA-256
`469762492790a1cf871b14f6795b8ac195271bf3758460851bbacc3a5a102a49`, while
the original dirty workspace version is
`41b0f7771777d0a61ab313be187c9d7a59161dfe56a12c22e8264ee3468dfd1b`.
The reproducibility document/accepted manifest also records an older
same-name tracked-output SHA (`14131e30...`), so this path has a documented
evidence mismatch. Recommendation: `KEEP` until the writer/reader path policy
is redesigned, then `EXTERNALIZE` or stop tracking in a dedicated change.

### Workspace replay and research outputs

- `output/replay_run_1.json` and `output/replay_run_2.json`: exact duplicates
  of the immutable accepted Git artifact; conditional low-risk
  `DELETE_CANDIDATE`s after retention approval.
- Five scenario reports named
  `live_engine_replay_report__*.json`: historical counterfactual evidence;
  `ARCHIVE`, not delete by filename.
- `output/shadow_allocator_report.json` and the nine
  `output/walkforward_allocator_artifacts/**` files plus summary: research and
  audit evidence; `ARCHIVE` or external artifact storage.
- `output/tmp-scripts/**` (43 files): dated replay/test scratch logs and
  one-off helper scripts; medium-risk `DELETE_CANDIDATE` group after checking
  no required evidence remains.
- Ignored `output/legacy_live_engine_replay_report.json` is approximately
  43.09 MiB and is referenced by the compact legacy summary as a local-only
  full report. `EXTERNALIZE`/`ARCHIVE` after retention confirmation; do not
  delete it as part of a generic output cleanup.
- Ignored `output/logs/live_events.jsonl` and other background logs are
  runtime evidence/logs. Apply a retention policy before deletion.

### `output/live_models/`

The original workspace contains 196 model files total: the one tracked
`sol_model.pkl` plus 195 untracked timestamped `.pkl` files, totaling
75,814,930 bytes for the full model set. The current Level A manifest records
75 generated model artifact names, and all 75 names are present in the local
workspace, but none of those 75 has an exact SHA-256 match by name against the
current workspace file.

Therefore:

- These are generated/cache artifacts, not authoritative strategy source.
- The live runtime defaults `MODEL_DIR` to `output/live_models` and loads a
  matching timestamped model if present; otherwise it regenerates the model.
- A blanket delete can trigger expensive regeneration and can change the
  operational behavior of an existing local deployment.
- Recommendation: `KEEP LOCAL` for the currently operational cache and
  `EXTERNALIZE` the timestamped model store with explicit content hashes and
  retention. `REGENERATE` is permitted only from an explicitly bound frozen
  input set. Do not delete all model files because the current manifest's
  model hashes are not materialized as an immutable model bundle in Git.

### `output/dataset_cache/`

The 10 tracked pickles are derived feature caches, not authoritative market
input. The Level A manifest references logical run-directory artifacts
`dataset-cache/BTCUSDT.pkl` and `dataset-cache/SOLUSDT.pkl`, but their hashes do
not match the current tracked `output/dataset_cache/BTCUSDT.pkl` and
`SOLUSDT.pkl` bytes.

The replay path accepts an explicit dataset-cache directory, and
`backtest_calm_ml_funding.py` defaults to `output/dataset_cache`; the cache
also has a known legacy pandas-pickle compatibility issue. Recommendation:

- classify the cache as `EXTERNALIZE` / `REGENERATE`;
- retain it locally until a deterministic rebuild from the bound DB and code
  is verified;
- document the cache format/version and producer;
- do not call it authoritative input and do not delete it in bulk now.

### `data/market.db` and other data

`data/market.db` is ignored in the original workspace, is approximately 2.41
GiB, and was read-only SHA-256 verified as:

`a4d8a1f95f9cece5c1995b520b0bb12c941bfe9c8d2530eec6d6dcef0faa446e`

Its size is `2,583,212,032` bytes, matching the Level A manifest. It must not
be moved or deleted in this phase. Recommended future policy:

```text
Git tracks logical metadata, schema/version, source coverage, and SHA-256.
Actual market.db lives in external/local content-addressed artifact storage.
Replay manifests bind the exact external object by hash and byte size.
```

Other ignored data includes `forex_factory_cache.csv`, BTC 5m/15m CSVs,
stablecoin JSON, fetch logs, and test-backup state/events. Their authority and
rebuildability are not uniform; classify as `EXTERNALIZE` or `UNKNOWN` per
producer, not as one homogeneous dataset.

## H. Gitignore recommendations (analysis only; not changed)

The current `.gitignore` correctly covers several classes:

- secrets/config patterns: `**/.env*`, `live_config.json`,
  `weekend_grid_bot/.env`;
- broad local data: `data/`;
- runtime logs/state: `output/logs/`, live/dry-run state, replay/background
  logs, and lock markers;
- Python caches and environments: `.pytest-tmp-*/`, `*.pyc`,
  `__pycache__/`, `.venv/`;
- the large legacy report: `output/legacy_live_engine_replay_report.json`;
- deployment bundle pattern: `*_deploy.zip`.

Gaps and policy recommendations:

1. Generated `output/live_models/`, `output/dataset_cache/`,
   `output/tmp-scripts/`, and `output/walkforward_allocator_artifacts/` are
   not explicitly ignored. Add targeted patterns after deciding whether any
   future canonical run artifact should live under `artifacts/` instead.
2. Add targeted scenario-report patterns for mutable
   `output/live_engine_replay_report__*.json` while preserving the tracked
   historical same-name snapshot until its reader/writer policy is changed.
3. Do not add a blanket `output/**` or `*.json` rule: it could hide required
   diagnostics or cause canonical evidence to disappear from review.
4. Preserve `artifacts/replay/**` explicitly if a broad generated-output rule
   is introduced.
5. `data/` is safely external for the database, but it is broad enough to hide
   important metadata. Consider an explicit tracked metadata convention (for
   example a small manifest/README with a negation rule) while keeping raw
   data ignored.
6. `**/.env*` also ignores examples. Keep sanitized examples through explicit
   negation/force-add policy, while ensuring real credential-bearing files
   remain ignored and untracked.
7. `weekend_grid_bot/settings.env` is currently tracked despite the ignore
   rule. It is a secret-risk path and must be reviewed/rotated by the owner in
   a separate security action; this audit does not print its contents.
8. Existing ignore rules do not affect already tracked generated files. The
   tracked caches, model, logs, CSVs, and ZIP bundles therefore require a
   separate untracking/externalization decision.

## I. Branch/worktree inventory

Read-only inventory at audit time:

| Ref/worktree | HEAD | Status/relationship |
| --- | --- | --- |
| `chore/repository-cleanup-audit` / `<LOCAL_WORKSPACE>/<LOCAL_PROJECT>-cleanup-audit` | `6a5c52e` | clean; based on `origin/main` |
| `feat/execution-equivalent-replay` / `<LOCAL_WORKSPACE>/<LOCAL_PROJECT>` | `bde248e` | original dirty historical workspace; one tracked modification plus untracked/ignored outputs |
| `fix/replay-reproducibility` / `<LOCAL_WORKSPACE>/<LOCAL_PROJECT>-phase2b` | `4b7c990` | historical Phase 2B worktree; do not remove |
| `feat/level-a-canonical-replay` / `<LOCAL_WORKSPACE>/<LOCAL_PROJECT>-phase2c` | `8304b4b` | historical Phase 2C worktree; do not remove |

Local and remote branch names also include:

- `main` at `a437f43` (behind `origin/main` by three commits);
- `master` at `b1340fd`;
- `codex/github-sanitized-20260828` at `80da10c` (ancestor of current
  `origin/main`);
- `codex/project-objective-remediation-20260828` at `5fe4178`;
- `fix/p0-execution-safety` at `ff63878`;
- the remote-tracking versions of the Phase 0, Phase 2B, Phase 2C, and
  execution-equivalent-replay branches.

The Phase 0/2B/2C feature branches are not simple ancestors of the squashed
`origin/main`, even when their changes are represented in the squash. Do not
delete them solely because their work appears merged; verify patch/content
equivalence and historical retention first. No branch or worktree is a
current delete candidate without explicit owner approval.

## J. Proposed Phase 2D-B cleanup plan

This is a future execution plan only. It is not being executed by this audit.

### Commit 1 — generated-output and ignore policy

Introduce targeted ignore/ownership policy for model caches, dataset caches,
scratch replay runs, walk-forward artifacts, logs, and scenario reports.
Preserve `artifacts/replay/**` and sanitized evidence explicitly. Add a small
metadata convention for external data. Review the tracked
`settings.env` path separately; do not mix credential rotation into a generic
cleanup commit.

### Commit 2 — proven generated junk

Remove only the eight tracked zero-byte output error/log files after a final
reference scan. Optionally remove the two original-workspace duplicate
`replay_run` copies only after the owner confirms that the immutable accepted
Git artifact is the sole retained copy. Use a recoverable backup/trash policy
for local files.

### Commit 3 — externalize generated caches and bundles

Untrack or move the 10 dataset-cache pickles, tracked SOL model cache, and
root deployment ZIPs according to a documented external artifact policy.
Before changing the replay path, verify cache rebuild behavior, runtime model
fallback behavior, and deployment expectations. Do not modify canonical
manifests or substitute current caches for manifest-bound evidence.

### Commit 4 — archive historical docs and research outputs

Add explicit historical banners and move/archive superseded process notes,
dated research reports, legacy compact/full reports, scenario reports, and
walk-forward/shadow evidence. Preserve inbound links and hashes. Keep
`CURRENT_STRATEGY_SPEC.md`, replay reproducibility, safety, execution replay,
and audit evidence easy to find.

### Commit 5 — script surface reduction

After a complete import/path/subprocess/reference audit, separate operational
and canonical scripts from historical research. Only delete a script when it
is not runtime/canonical referenced, not required by tests/deployment, not
unique evidence, and its conclusions are preserved. `UNKNOWN` scripts require
individual review; filename variants are insufficient evidence.

### Commit 6 — final cleanup validation

Run `git diff --check`, the relevant unit suites, import/compile checks, and
artifact hash checks. Confirm the original dirty workspace was not modified,
the accepted and Level A report hashes remain unchanged, no protected
canonical manifest was rewritten, and no unapproved branch/worktree was
removed. A canonical replay rerun is not part of this audit and must be
separately approved if ever needed.

## Cleanup map summary

### `KEEP`

Current `live_trading`, `weekend_grid_bot`, and `analysis` runtime/test
surfaces; the active safety/replay/audit docs; `REPLAY_REPRODUCIBILITY.md`;
operational support; and `output/live_engine_replay_report.json` until its
writer/reader ownership is redesigned.

### `CANONICAL`

The accepted and Level A replay directories, their manifests and hashes,
`CURRENT_STRATEGY_SPEC.md`, replay schema/provenance tooling, and every code
path explicitly bound by the Level A feature inventory. These are protected
from cleanup.

### `EXTERNALIZE`

`data/market.db`, other raw/local data, `output/live_models/`,
`output/dataset_cache/`, large legacy reports/logs, root deployment bundles,
and the `repo_grid_fleet/` reference snapshot. Externalization must preserve
hashes, provenance, and operational ownership.

### `ARCHIVE`

Historical research scripts and reports, dated process notes, superseded
handoffs/plans, scenario/shadow/walk-forward outputs, tracked research output,
and the embedded reference snapshot once its upstream/license metadata is
recorded.

### `DELETE_CANDIDATE`

Eight unreferenced zero-byte tracked output logs are high-confidence future
candidates. The two exact accepted-report workspace copies and the 43-file
`output/tmp-scripts/` group are conditional candidates requiring retention and
reference review. Nothing in this category was deleted in Phase 2D-A.

### `UNKNOWN`

167 scripts without current evidence, 13 docs without a safe status, the three
unresolved gitlinks, and any data/model artifact whose producer, retention,
or deployment requirement cannot be proven. Unknown is a review queue, not a
cleanup action.

---

## Postscript added 2026-09-13

This audit is a read-only record of the 2026-08-29 tree and its findings are not
rewritten. One thing it could not have known: the canonical artifact it
catalogues under section C **cannot be reproduced**. The ETH dataset cache the
run consumed no longer exists, the manifest does not bind that input, and no
code state reproduces the artifact.

Its own counts (776 tracked entries, 318 scripts, and so on) describe the
2026-08-29 tree. The tree has since been reorganised: 140 scripts and 32
documents were archived by moving, and the three gitlinks it lists under
`UNKNOWN` were removed on 2026-09-13 with their content preserved outside the
repository.

Cause: [`CANONICAL_BASELINE_NOT_REPRODUCIBLE.md`](CANONICAL_BASELINE_NOT_REPRODUCIBLE.md).
Current state: [`CURRENT_STATE_INVENTORY.md`](CURRENT_STATE_INVENTORY.md).
What moved: [`CLEANUP_PASS_20260912.md`](CLEANUP_PASS_20260912.md).
