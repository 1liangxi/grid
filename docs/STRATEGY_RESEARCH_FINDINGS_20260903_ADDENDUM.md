# Strategy Research Findings Addendum — 2026-09-03

This addendum records research completed after `STRATEGY_RESEARCH_FINDINGS_20260903.md` was drafted. It is a research-status document, not a strategy specification or production adoption record. Where this addendum discusses the next research priority, later sections supersede earlier priority statements.

Evidence labels follow `STRATEGY_RESEARCH_OPERATING_PROTOCOL.md`. No result below changes the current production strategy identity.

## 1. ETH/BTC relative-value mean-reversion mechanism diagnostic

Research task:

`ETH_BTC_RELATIVE_VALUE_PRE2023_MECHANISM_DIAGNOSTIC_V1`

Evidence class:

`DEVELOPMENT_REUSE_RELATIVE_VALUE_MECHANISM_DIAGNOSTIC`

Primary research window:

`2020-01-01 -> 2023-01-01`

The diagnostic deliberately avoided pair search and parameter sweep. It used one predeclared pair (`ETHUSDT/BTCUSDT`), a 90-day prior-only log-ratio estimator, a fixed absolute z-entry threshold of `2.0`, a 10-day event lockout, and a predeclared 5-day primary outcome horizon. The protocol was frozen before outcome measurement and reported zero future-data, signal/outcome-ordering, or event-overlap violations.

Sample:

- total events: `22`;
- ETH-rich events: `14`;
- ETH-cheap events: `8`;
- sample sufficiency: `PASS`.

Primary 5-day mechanism result:

- median signed convergence: `-0.1027062028`;
- mean signed convergence: `-0.0339667207`;
- convergence success rate: `40.91%`;
- total gross equal-dollar shadow pair return: `+0.1020146995`;
- total net shadow pair return after fixed round-trip fee accounting: `+0.0844146995`;
- mean net pair return: `+0.0038370318`;
- median net pair return: `-0.0047590042`;
- pair-return win rate: `40.91%`.

The positive aggregate net return was not stable evidence of mean reversion. The median mechanism outcome and median net return were both negative, and the top single positive event represented more than the total aggregate net result (`TOP_1_EVENT_TOTAL_NET_SHARE = 2.3851`).

Year breakdown was also unstable:

- 2020: 9 events, 5-day net `-0.0324`;
- 2021: 8 events, 5-day net `+0.1663`;
- 2022: 5 events, 5-day net `-0.0495`.

Both sides failed the median-convergence requirement:

- ETH rich: median convergence negative, total 5-day net negative;
- ETH cheap: median convergence negative despite positive aggregate net return.

Secondary horizons did not rescue the mechanism: 1-day and 10-day total net outcomes were negative, while 3-day was modestly positive but descriptive-only under the frozen protocol.

Frozen decision:

`RELATIVE_VALUE_MECHANISM_SUPPORT = FAIL`

Interpretation:

- simple ETH/BTC price-ratio z-score mean reversion is not supported by this bounded diagnostic;
- the positive aggregate 5-day net result is too concentrated and inconsistent with the actual convergence statistics to justify a strategy candidate;
- no 2023+ cross-window run was performed;
- no executable relative-value candidate was created;
- no pair, lookback, threshold, horizon, side, or exit was retuned after seeing outcomes.

Status:

`STOP_ETH_BTC_RELATIVE_VALUE_LINE`

This result does not establish that all cross-asset strategies are invalid. It rejects this specific predeclared ETH/BTC price-ratio mean-reversion mechanism and argues against immediately mining other price-ratio pairs or z-score variants on the same reused history.

## 2. Current research baselines remain unchanged

After the completed bounded research rounds:

- BTC Grid: restored B0 remains baseline;
- BTC Trend: bilateral D20/D5 remains baseline;
- ETH Grid: causal C9 remains baseline;
- SOL Trend: bilateral D20/D5 remains baseline;
- allocator: current `K=1`, Grid-over-Trend preemption remains baseline;
- SOL long-only remains a rejected research candidate;
- ETH/BTC price-ratio relative-value mean reversion is rejected by the frozen mechanism diagnostic;
- production strategy remains unchanged.

## 3. Price-external cross-sectional funding-carry mechanism diagnostic

The next bounded alpha-family question moved to a genuinely different signal source: BTC/ETH perpetual-funding spread.

Research task:

`BTC_ETH_CROSS_SECTIONAL_FUNDING_CARRY_PRE2023_DIAGNOSTIC_V1`

Evidence class:

`DEVELOPMENT_REUSE_FUNDING_CARRY_MECHANISM_DIAGNOSTIC`

Primary window:

`2020-01-01 -> 2023-01-01`

The task used one predeclared BTC/ETH pair, no pair search, no parameter sweep, a 21-tick funding-spread smoother, a 270-tick prior-only z estimator, `|z| >= 2.0`, a 21-tick event lockout, and a fixed 21-funding-tick / 7-day holding horizon. It separated funding carry, relative-price PnL, fees, and total shadow economics.

Sample:

- total events: `20`;
- ETH-high-funding events: `11`;
- BTC-high-funding events: `9`;
- sample sufficiency: `PASS`.

Pre-2023 mechanism result:

- median realized funding return: `0.000509575`;
- mean realized funding return: `0.00094458625`;
- total realized funding return: `0.018891725`;
- funding-positive rate: `70.0%`;
- total fee cost: `0.016`;
- funding-to-fee ratio: `1.1807328125`;
- funding covered aggregate fees: `YES`;
- median net total return: `0.00654677559`;
- total net shadow return: `0.134148145447`;
- net win rate: `70.0%`.

All pre-registered mechanism criteria passed. The result was therefore:

`FUNDING_CARRY_MECHANISM_SUPPORT = PASS`

This was the first recent new-alpha mechanism to pass its frozen development gate. However, the diagnostic itself also showed that most total economics came from relative-price movement rather than funding transfer, so an executable reconstruction and frozen cross-window test were required before any promotion discussion.

## 4. Frozen executable BTC/ETH funding-spread candidate

Research task:

`BTC_ETH_FUNDING_SPREAD_RV_FROZEN_CANDIDATE_V1`

Candidate identity:

`BTC_ETH_FUNDING_SPREAD_RV_V1`

Candidate protocol SHA-256:

`74f51308d27a8a1caa9d929326406648bddb1fc7fa23f2c2921542567c890f10`

The pre-run semantic audit verified the prior artifacts and found no event-level sign conflict in the 20 development events: funding-z sign and current smoothed spread sign agreed for all events, the implementation used funding-z direction, and there were zero protocol/implementation direction mismatches. The candidate then froze exact contract quantities, 1-minute causal price references, quantity-based funding accounting with a 1-minute close mark proxy, taker fees, 1.0x gross equal-dollar exposure, fixed 7-day hold, and no rebalancing, stop, take-profit, dynamic exit, or signal retuning.

### 4.1 Phase A — executable reconstruction

Evidence class:

`DEVELOPMENT_REUSE_EXECUTABLE_RECONSTRUCTION`

Window:

`2020-01-01 -> 2023-01-01`

All 20 original event timestamps matched exactly.

Results:

- initial equity: `400.0`;
- final equity: `451.6746`;
- return: `+12.9186%`;
- MDD: `-11.3340%`;
- total net PnL: `+51.6746 USD`;
- total price PnL: `+51.0199 USD`;
- total funding PnL: `+7.9281 USD`;
- total fees: `7.2734 USD`;
- funding-to-fee ratio: `1.0900`;
- event win rate: `65.0%`;
- median event return: `+0.0057835`;
- median funding return: `+0.0005070`;
- funding-positive event rate: `70.0%`.

Year PnL:

- 2020: `+11.3469 USD`;
- 2021: `+55.7722 USD`;
- 2022: `-15.4445 USD`.

The frozen executable-support gate passed:

`PHASE_A_EXECUTABLE_SUPPORT = PASS`

Thus the pre-2023 funding-carry mechanism survived more realistic quantity, funding, fee, and mark-to-market accounting.

### 4.2 Phase B — frozen cross-window robustness

Evidence class:

`DEVELOPMENT_REUSE_CROSS_WINDOW_ROBUSTNESS`

Window:

`2023-01-01 -> 2026-08-11T12:51:00Z`

The candidate was not retuned before this run.

Results:

- events: `32`;
- initial equity: `400.0`;
- final equity: `486.0482`;
- return: `+21.5121%`;
- MDD: `-16.4901%`;
- max intratrade drawdown: `-7.8128%`;
- total net PnL: `+86.0482 USD`;
- total price PnL: `+96.1981 USD`;
- total funding PnL: `+1.3470 USD`;
- total fees: `11.4969 USD`;
- funding-to-fee ratio: `0.1172`;
- event win rate: `65.625%`;
- median event return: `+0.0094617`;
- median funding return: `+0.0001026`;
- funding-positive event rate: `75.0%`.

Every calendar bucket had positive net PnL:

- 2023: `+27.4806 USD`;
- 2024: `+19.5500 USD`;
- 2025: `+29.4319 USD`;
- 2026 partial: `+9.5857 USD`.

Both frozen direction groups were net profitable:

- ETH-high-funding: `+55.0121 USD`;
- BTC-high-funding: `+31.0362 USD`.

However, the pre-registered carry-supported cross-window gate failed for two independent reasons:

1. funding PnL (`+1.3470 USD`) did not remotely cover aggregate fees (`11.4969 USD`), with funding-to-fee ratio only `0.1172`;
2. MDD (`-16.49%`) exceeded the frozen absolute `15%` limit.

The gross-economics attribution was approximately:

- funding component: `1.38%`;
- relative-price component: `98.62%`.

Frozen decision:

`PHASE_B_CROSS_WINDOW_SUPPORT = FAIL`

`FINAL_RESEARCH_STATUS = DEVELOPMENT_ONLY_NOT_CROSS_WINDOW_ROBUST`

`REJECT_FUNDING_SPREAD_RV_CANDIDATE`

The candidate must not be promoted as a funding-carry-supported strategy, and no integrated replay or production change is authorized from this result.

## 5. Important secondary observation and next research question

The failed carry criterion should not erase a separate development observation: the exact same frozen funding-spread signal produced positive **relative-price** PnL in the 2023-2026 cross-window run, with positive net PnL in every calendar bucket and both direction groups. This observation was not the pre-registered success mechanism for Phase B, so it is not promotion evidence and must not be used to retroactively declare the candidate a success.

It does, however, create a distinct mechanistic research question:

> Do extreme BTC/ETH funding-spread states identify cross-sectional crowding that predicts subsequent relative-price reversal, even when realized funding carry itself is economically small?

Any follow-up must treat this as a **new hypothesis** created after inspecting the Phase B price attribution. Consequently, the already-inspected 2020-2026 BTC/ETH outcomes are development data for descendants of this hypothesis. A follow-up may diagnose whether the observed price response has coherent causal structure, but it must not relabel the existing Phase B result as untouched OOS or silently change the acceptance rule from carry to price reversal.

The most useful next step is therefore a bounded **funding-crowding / relative-price response mechanism diagnostic**, using the exact existing signal and event timestamps with no parameter changes, focused on whether the post-signal price response is structurally consistent rather than on generating another headline backtest. Only if that mechanism survives a predeclared falsification/structure test should an integrated development ablation or prospective evidence track be considered.

## 6. Current research baselines and promotion status

- BTC Grid: restored B0 remains baseline;
- BTC Trend: bilateral D20/D5 remains baseline;
- ETH Grid: causal C9 remains baseline;
- SOL Trend: bilateral D20/D5 remains baseline;
- allocator: `K=1`, Grid-over-Trend preemption remains baseline;
- SOL long-only: rejected research candidate;
- ETH/BTC price-ratio mean reversion: rejected;
- BTC/ETH funding-carry mechanism: passed pre-2023 development mechanism and executable reconstruction, but the exact frozen candidate failed cross-window carry support;
- BTC/ETH funding-spread candidate: `DEVELOPMENT_ONLY_NOT_CROSS_WINDOW_ROBUST` under its pre-registered carry-supported definition;
- production strategy: unchanged.
