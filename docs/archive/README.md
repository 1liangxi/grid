# Historical Documentation Archive

The files in this directory are retained historical evidence and process notes.
They are **not current authority** and must not be used to infer current strategy
or runtime behaviour when they conflict with the current documents.

Reading order for current state: `docs/CURRENT_AUTHORITY.md`, then
`docs/DOCUMENTATION_TRUTH_MAP.md` (what each document's claims are worth), then
`docs/CURRENT_STATE_INVENTORY.md` (measured counts).

## Operations and handoff history

- [CODEX review and backtest fixes](operations/CODEX_REVIEW_FIXES_BACKTEST_20260820.md)
- [Final live plan](operations/FINAL_LIVE_PLAN_20260816.md)
- [Final precheck](operations/FINAL_PRECHECK_20260816.md)

## Research history

The original six archived findings:

- [BNB research](research/BNB_RESEARCH_20260815.md)
- [BNB/TRX screen](research/BNB_TRX_SCREEN_20260815.md)
- [Chain activity findings](research/CHAIN_ACTIVITY_FINDINGS_20260815.md)
- [Delayed entry](research/DELAYED_ENTRY_20260815.md)
- [ETH optimization](research/ETH_OPTIMIZATION_20260815.md)
- [ETH short horizon](research/ETH_SHORT_HORIZON_20260815.md)

Added by the **2026-09-12 cleanup pass** (38 documents). These were moved out of
`docs/` because no substantive document cited them: the only files that named
them were index or enumeration files (`docs/README.md`,
`docs/REPOSITORY_CLEANUP_AUDIT.md`, the manifest schemas). Their dated
conclusions were not re-tested by that pass and remain `HISTORICAL`.

- `AUDIT_REMEDIATION_F05_F08.md`
- `DAILY_CAPITAL_POOL_20260815.md`
- `ETH_EXCHANGE_SUPPLY_FINDINGS_20260815.md`
- `EXPECTED_PAYOFF_ENTRY_20260815.md`
- `FAST_KILL_FINDINGS_20260815.md`
- `FCFS_PATH_ROBUST_20260815.md`
- `FROZEN_PRETRADE_CONFIG_20260815.md`
- `GRID_IDEAS_VALIDATION.md`
- `IDLE_CALM_FEATURE_ANATOMY_20260815.md`
- `IDLE_RICH_FEATURES_20260816.md`
- `INTEGRATED_BLIND_REPORT_20260816.md`
- `MACRO_BLACKOUT_FINDINGS_20260815.md`
- `NESTED_PROFIT_FINDINGS_20260815.md`
- `NEW_DATA_SOURCES_PLAN.md`
- `PARTIAL_PATH_DYNAMIC_KILL_20260815.md`
- `PORTFOLIO_ALLOCATION_20260815.md`
- `PORTFOLIO_VALIDATION_20260815.md`
- `POST_PHASE2D_AUDIT_20260829.md`
- `PRETRADE_CHECK_20260815.md`
- `PRICE_ACTION_HYPOTHESIS_20260815.md`
- `PROSPECTIVE_SHADOW_OBSERVATION.md`
- `ROLLING_BOOTSTRAP_20260815.md`
- `SESSION_CAPITAL_POOL_20260815.md`
- `SOL_ETH_REMEDIATION_PLAN.md`
- `STABLECOIN_DVOL_FINDINGS_20260815.md`
- `STRATEGY_LINEAGE_REMEDIATION_AUDIT_20260831.md`
- `TAKER_IMBALANCE_FINDINGS_20260815.md`
- `TRANSITION_FEATURES_20260815.md`
- `VOL_TARGET_FINDINGS_20260815.md`

Three documents with the same "weakly cited" profile were **deliberately kept**
on the live surface instead: `docs/GLOSSARY.md`,
`docs/LIVE_DATA_FALLBACK_POLICY_20260816.md` (a live-data failure-mode safety
policy), and `docs/IMPLEMENTATION_CHECKLIST.md`.

These moves preserve the original filenames and Git history; Git recorded each
as a rename, so `git log --follow` still reaches the original content. New
experiments should not write into this archive; add new findings to an
explicitly reviewed research surface instead.
