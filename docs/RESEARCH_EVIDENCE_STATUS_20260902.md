# Strategy Research Evidence Status — 2026-09-02

This document records the corrected evidence classification after reviewing the
repository's historical research methodology and the recent adaptive research
work. It is a status record, not a strategy specification and not a performance
claim.

For the current project state through 2026-09-06, see
[`RESEARCH_HANDOFF_20260906.md`](RESEARCH_HANDOFF_20260906.md) and
[`STRATEGY_RESEARCH_STATUS_20260906.md`](STRATEGY_RESEARCH_STATUS_20260906.md).
This 2026-09-02 document remains the historical evidence-status record.

For operating rules, see `STRATEGY_RESEARCH_OPERATING_PROTOCOL.md`.

For bounded research completed on 2026-09-03, see:

- `STRATEGY_RESEARCH_FINDINGS_20260903.md`;
- `STRATEGY_RESEARCH_FINDINGS_20260903_ADDENDUM.md`;
- `STRATEGY_RESEARCH_FINDINGS_20260903_FUNDING_RESPONSE.md`;
- `STRATEGY_RESEARCH_FINDINGS_20260903_PORTFOLIO_RISK.md`;
- `STRATEGY_RESEARCH_FINDINGS_20260903_CROSS_SECTIONAL_MOMENTUM.md`;
- `STRATEGY_RESEARCH_FINDINGS_20260903_ETH_SUPPLY.md`.

## 1. Global historical-data boundary

The 2023-2026 period has now been repeatedly inspected across strategy,
mechanics, attribution, allocator, ablation, risk, and new-alpha research.

For **new candidates created after 2026-09-02**, this period must not be called
untouched historical OOS merely because a candidate is frozen before another
replay. It may still be used as `DEVELOPMENT_REUSE` or
`CROSS_WINDOW_ROBUSTNESS` according to the declared purpose.

True historical OOS requires independent lineage evidence that the candidate and
hypothesis were fixed before the relevant historical outcome was inspected.
Prospective future data remains a separate evidence class.

For the BTC/ETH funding-spread descendants described below, the entire inspected
2020-2026 BTC/ETH history is now development data for any hypothesis created
after attribution or mechanism inspection of those outcomes. The pre-2023
cross-sectional and ETH exchange-supply surfaces are likewise development reuse
because their price and/or external-data histories had already been inspected in
prior research.

## 2. BTC Grid

Current baseline identity remains the restored B0 semantics documented in
`CURRENT_STRATEGY_SPEC.md`.

The original B0 historical walk-forward record remains a legitimate historical
research-lineage fact, but the historical performance claim is bound to the
exact research generator/identity that produced it. It does not automatically
transfer to later descendants or production implementations.

A reconciled 2020-2022 mechanics reconstruction identified
`DISASTER_DIRECTIONAL_INVENTORY` as the dominant loss mechanism. Three bounded
follow-ups did not earn promotion:

- `BTC_B0_HALF_GRID_LOCK_V1`: target disaster-loss metrics worsened;
- `BTC_B0_ADVERSE_BOUNDARY_ONE_RUNG_DERISK_V1`: disaster-loss reduction was more
  than consumed by winner damage;
- `BTC_B0_D20D5_CONFLICT_GATE_V1`: none of the 33 baseline B0 deployment
  timestamps had an authoritative D20/D5 `long` or `short` signal, so the gate
  never triggered.

These are development results only. Restored B0 remains baseline and further
rule manufacture from the repeatedly inspected loser set is paused.

## 3. ETH Grid

The legacy ETH C9 `+37.09%` result is not valid causal performance evidence
because confirmed lookahead existed in the historical semantic-percentile
construction.

Current causal C9 remains baseline. Its 2023-2026 reconstruction and later ETH V2
threshold/mechanics/exit/inventory work are development evidence only. No ETH V2
descendant was adopted.

## 4. SOL

Historical SOL C7 evidence remains bound to the old C7 identity and original
research procedure.

The local long-only Trend candidate
`cd42d94f9b911ad12b599a1e816eb4f6a1f7afb1` failed an earlier-window robustness
test. The bilateral baseline returned about `17.23%` versus `10.95%` for
long-only, while the removed short leg contributed about `+25.15 USD`.

Current status:

`SOL_LONG_ONLY_REJECTED_RESEARCH_CANDIDATE`

`CROSS_WINDOW_ROBUSTNESS = FAIL`

Current bilateral SOL D20/D5 remains baseline.

## 5. Trend legs

Current D20/D5 + prior-shifted MA200 + 2 ATR semantics remain the frozen Trend
baseline.

Recent BTC Trend research did not promote a replacement:

- Donchian same-family rolling walk-forward: `NO_CLEAR_IMPROVEMENT`;
- time-series momentum rolling walk-forward: `NO_CLEAR_IMPROVEMENT`.

The external historical Trend adapter previously omitted the authoritative
`len(d) < 205` minimum-history guard. That research-harness defect was corrected
without changing production semantics; subsequent parity checks passed.

## 6. Integrated allocator / preemption

A bounded allocator/preemption economics diagnostic used the exact 31 forced
Trend exits from the integrated 2023-2026 development baseline.

Evidence class:

`DEVELOPMENT_REUSE_ALLOCATOR_DIAGNOSTIC`

Aggregate findings:

- actual forced-Trend PnL: about `+192.03 USD`;
- shadow natural-Trend PnL: about `+201.95 USD`;
- Trend continuation delta: about `+9.92 USD`;
- triggering Grid PnL: about `+111.77 USD`;
- isolated pairwise choice delta: about `+101.85 USD`;
- 22 of 31 isolated pairs favored the actual preemption choice.

Subgroups were mixed, so the frozen decision was:

`ALLOCATOR_DIAGNOSTIC_SIGNAL = MIXED_OR_INCONCLUSIVE`

This did not justify `K=2`, removing preemption, reserved capital, or post-hoc
coin/year/holding-age exceptions. Current allocator remains baseline.

## 7. Cross-asset price-ratio relative value

A bounded pre-2023 ETH/BTC price-ratio mean-reversion diagnostic used one
predeclared pair and no parameter sweep.

Evidence class:

`DEVELOPMENT_REUSE_RELATIVE_VALUE_MECHANISM_DIAGNOSTIC`

The 22-event sample passed its sample gate but failed the frozen mechanism:
median 5-day convergence and median net return were negative, convergence success
was about `40.91%`, both rich/cheap sides had negative median convergence, and
the positive aggregate result was concentrated.

Decision:

`RELATIVE_VALUE_MECHANISM_SUPPORT = FAIL`

The simple ETH/BTC price-ratio mean-reversion line is stopped.

## 8. BTC/ETH funding-spread research

### 8.1 Pre-2023 funding-carry mechanism

A predeclared BTC/ETH funding-spread diagnostic used a 21-tick smoother,
270-tick prior-only z estimator, `|z| >= 2`, 21-tick lockout, and fixed 7-day
holding horizon.

Evidence class:

`DEVELOPMENT_REUSE_FUNDING_CARRY_MECHANISM_DIAGNOSTIC`

The 20-event diagnostic passed its frozen mechanism gate: funding-positive rate
was `70%`, aggregate funding-to-fee ratio was about `1.18`, and median/total net
shadow economics were positive.

`FUNDING_CARRY_MECHANISM_SUPPORT = PASS`

### 8.2 Frozen executable funding-spread candidate

Candidate:

`BTC_ETH_FUNDING_SPREAD_RV_V1`

Protocol SHA-256:

`74f51308d27a8a1caa9d929326406648bddb1fc7fa23f2c2921542567c890f10`

Executable Phase A on 2020-2022 matched all 20 event timestamps and returned
about `+12.92%`; funding PnL slightly exceeded fees, so the frozen executable gate
passed.

The exact candidate was then frozen unchanged for 2023 through verified data
ending `2026-08-11T12:51:00Z`. It returned about `+21.51%`, but the pre-registered
carry-supported cross-window gate failed because:

- funding PnL was only about `+1.347 USD` versus `11.497 USD` fees;
- funding-to-fee ratio fell to about `0.117`;
- MDD was about `-16.49%`, above the frozen absolute `15%` cap;
- about `98.62%` of gross economics came from relative-price movement.

Decision:

`PHASE_B_CROSS_WINDOW_SUPPORT = FAIL`

`FINAL_RESEARCH_STATUS = DEVELOPMENT_ONLY_NOT_CROSS_WINDOW_ROBUST`

`REJECT_FUNDING_SPREAD_RV_CANDIDATE`

### 8.3 Post-hoc beta-adjusted price-response diagnostic

The large price component created a new, explicitly post-hoc development
hypothesis. The exact 52 source events were decomposed with a causal 2160-hour
ETH-on-BTC beta estimator.

Evidence class:

`DEVELOPMENT_REUSE_POSTHOC_MECHANISM_DIAGNOSTIC`

The simple beta-leakage concern was not supported: aggregate beta-adjusted
residual contribution was about `+0.3664` versus original equal-dollar price
return `+0.3555`, with residual win rate about `65.38%`.

However, the pre-registered crowding-build-up then unwind explanation failed:
median pre-event buildup was negative, buildup-positive rate only `46.15%`, and
structural reversal rate only `30.77%`.

Decision:

`FUNDING_CROWDING_PRICE_RESPONSE_SUPPORT = FAIL`

### 8.4 Beta-neutral executable descendant

One final bounded executable descendant reused the exact funding-z signal and
same 52 events, changing only equal-dollar sizing to causal beta-neutral sizing.

Candidate:

`BTC_ETH_FUNDING_Z_BETA_NEUTRAL_RV_V1`

Protocol SHA-256:

`1355aac2e0b05f3e9e3e84fc6f1303ce52c99439d7a71164223d88426fac5981`

Evidence class:

`DEVELOPMENT_REUSE_POSTHOC_EXECUTABLE_CANDIDATE`

Over the fully inspected 2020-2026 development surface:

- return: `+37.3362%`;
- net PnL: `+149.3448 USD`;
- event win rate: `63.46%`;
- median event return: about `+1.0137%`;
- six of seven calendar buckets were net positive;
- both funding-direction groups were net positive;
- top-1 positive net-PnL share was about `9.44%`;
- MDD: `-15.4725%`.

The frozen development-support rule required absolute MDD below `15.0%`, so the
candidate failed despite positive economics. The risk limit must not be relaxed
post hoc.

Decision:

`BETA_NEUTRAL_EXECUTABLE_SUPPORT = FAIL`

`FINAL_RESEARCH_STATUS = DEVELOPMENT_BETA_NEUTRAL_CANDIDATE_REJECTED`

The BTC/ETH funding-z / residual research line is stopped. No integrated replay
or production implementation is authorized from these descendants.

## 9. Authoritative integrated `850.0670` identity

A later risk-attribution task initially failed to reproduce the integrated
reference because it used `--disable-grid SOL`, producing a different scenario
and execution identity. A dedicated identity-recovery task located the exact
historical report and restored the historical hard-exclusion semantics.

Authoritative integrated development reference:

- report SHA-256:
  `f91a26867ff53724af5a2f50cf44c84c3c5ed18234398a90c0d0c38a307f01bb`;
- harness Git identity:
  `7d0ccb2a88321b0c59d249e88bff13b683fe4c91`;
- execution profile: `legacy_mock_compatible`;
- execution identity SHA-256:
  `f3ed212b9c020d15cd39ad773102418ce7ecc375824e7db1ecabf80d30b9d129`;
- SOL Grid semantics: **hard excluded** via `--exclude-grid SOL`;
- Grid starts: BTC `55`, ETH `34`, SOL `0`;
- Trend starts: BTC `22`, ETH `11`, SOL `13`;
- total Grid accepted: `89`;
- total Trend started: `46`;
- forced Trend exits: `31`;
- equity: `400.0 -> 850.0670`;
- return: `+112.5167%`;
- MDD: `-10.5228%`.

A deterministic verification replay reproduced the reference exactly.

The failed `709.8968` replay is not an alternative baseline and must not be mixed
into research attribution.

## 10. Integrated portfolio risk diagnostic

Using the resolved integrated identity, a portfolio drawdown / risk-contribution
diagnostic was completed without another baseline replay.

Evidence class:

`DEVELOPMENT_REUSE_PORTFOLIO_RISK_DIAGNOSTIC`

The primary maximum drawdown (`-10.5228%`) ran from 2026-01-31 to 2026-02-24 and
was driven mainly by ETH Grid (`-62.7330 USD`) and BTC Grid (`-29.2862 USD`), with
ETH Trend partially offsetting the decline.

Across the five largest non-overlapping drawdowns:

- BTC Grid gross-negative attribution: `178.6634 USD`;
- ETH Grid: `115.0785 USD`;
- BTC Trend: `7.7134 USD`;
- ETH Trend: `0`;
- SOL Trend: `17.9372 USD`;
- Grid class negative share: about `83.86%`;
- Trend class negative share: about `16.14%`.

BTC Grid was negative in all five top drawdowns and was the largest strategy risk
contributor, but its top-five share was `55.94%`, below the frozen `60%`
material-concentration threshold. BTC coin share was `58.35%`, below the `65%`
coin threshold. `session_end` was the largest exit-reason loss category at
`44.11%`, below the frozen material threshold.

Losses were distributed rather than tail dominated:

- total loss events: `47`;
- top-1 loss share: `12.03%`;
- top-5: `33.60%`;
- top-10: `55.13%`;
- tail-event dominated: `NO`.

The 31 forced exits were not the dominant loss mechanism: only five were loss
events, with aggregate gross loss about `4.2632 USD`.

Frozen decision:

`RISK_DIAGNOSTIC_SIGNAL = MIXED_RISK_STRUCTURE`

No strategy, coin, or exit reason crossed the pre-registered gate required to
design a new risk-budget rule. The review conclusion is therefore to retain the
current risk structure for now and move research away from post-hoc risk-budget
tuning rather than manufacture a BTC-Grid, coin-cap, session-end, or drawdown
rule from the inspected history.

## 11. BTC/ETH/SOL cross-sectional momentum

A bounded three-asset cross-sectional momentum diagnostic tested one frozen
63-day ranking rule on weekly 7-day holds over 2021-2022.

Evidence class:

`DEVELOPMENT_REUSE_CROSS_SECTIONAL_MOMENTUM_MECHANISM_DIAGNOSTIC`

The 103-event sample passed the sample gate and had positive aggregate net
economics, but the frozen mechanism failed:

- spread-positive rate: `52.43%`, below the required `55%`;
- net win rate: `52.43%`, below the required `55%`;
- 2021 total net return: about `+1.0702` normalized return;
- 2022 total net return: about `-0.3118`;
- long-top price contribution: about `+1.7337`;
- short-bottom contribution: about `-0.7829`;
- top beat middle in `57.28%` of events, while middle beat bottom in only `47.57%`.

Decision:

`CROSS_SECTIONAL_MOMENTUM_SUPPORT = FAIL`

`STOP_CROSS_SECTIONAL_MOMENTUM_LINE`

No post-2022 run or executable candidate was created. The inspected result must
not be rescued by changing lookback, frequency, holding period, side, weighting,
universe, or by converting it post hoc into a long-only winner rule.

## 12. ETH exchange-supply pressure relative value

A bounded standalone on-chain mechanism diagnostic tested whether the sign of the
prior 30-day ETH exchange-supply change predicts the next 7-day beta-adjusted
ETH-vs-BTC relative move.

Evidence class:

`DEVELOPMENT_REUSE_ONCHAIN_SUPPLY_MECHANISM_DIAGNOSTIC`

The protocol used prior-day Coin Metrics `SplyExNtv` availability, weekly Monday
decisions, a causal 2160-hour ETH-on-BTC beta estimator, beta-neutral shadow
weights, and no magnitude threshold or parameter sweep. The 2021-2022 sample had
103 events and passed the sample-sufficiency and future-data checks.

Aggregate economics were positive, but the frozen mechanism did not meet its
stability gates:

- median signed supply response: about `+0.00333`;
- signed-response positive rate: `52.43%`, below `55%`;
- total net return: about `+0.45849` normalized return;
- net win rate: `51.46%`, below `55%`;
- 2021 net: about `+0.57427`;
- 2022 net: about `-0.11578`.

The side breakdown was asymmetric:

- exchange-outflow side: 70 events, positive median response, `55.71%` response
  rate, about `+0.54329` total net;
- exchange-inflow side: 33 events, negative median response, `45.45%` response
  rate, about `-0.08480` total net.

Decision:

`ETH_SUPPLY_PRESSURE_SUPPORT = FAIL`

`STOP_ETH_SUPPLY_PRESSURE_LINE`

The outflow side must not be promoted into a new one-sided descendant after
inspection. No flow-window, z-score, percentile, horizon, side, or price/trend
filter rescue is authorized from this result.

## 13. Forward / prospective observation

Prospective paper/mock observation is a background evidence track. It is not a
prerequisite for continuing strategy research and must not consume the research
agenda merely because it exists.

The user's personal computer is not assumed to be continuously online. If
continuous forward observation is later required, it should use explicitly
approved always-on infrastructure. Strategy research may continue in parallel.

## 14. Current promotion status

As of the latest 2026-09-03 research update:

- BTC restored B0: baseline retained; recent B0 descendants rejected;
- BTC D20/D5 Trend: baseline retained; Donchian retuning and TSMOM rejected as
  replacements;
- ETH causal C9: baseline retained; recent ETH V2 exploration not adopted;
- SOL bilateral D20/D5: baseline retained;
- SOL long-only `cd42d94...`: rejected after failed earlier-window robustness;
- allocator/preemption: mixed/inconclusive diagnostic; current `K=1`,
  Grid-over-Trend preemption retained;
- ETH/BTC simple price-ratio mean reversion: rejected;
- `BTC_ETH_FUNDING_SPREAD_RV_V1`: rejected under its carry-supported identity;
- funding-crowding buildup/reversal mechanism: rejected;
- `BTC_ETH_FUNDING_Z_BETA_NEUTRAL_RV_V1`: rejected by its frozen development risk
  gate; no integrated replay or production adoption;
- authoritative integrated `850.0670` reference: identity recovered and
  deterministic reproduction passed; SOL Grid is hard excluded in that identity;
- portfolio risk diagnostic: `MIXED_RISK_STRUCTURE`; no new risk-budget candidate
  approved;
- BTC/ETH/SOL cross-sectional 63-day weekly momentum mechanism: rejected;
- ETH exchange-supply 30-day pressure relative-value mechanism: rejected; no
  outflow-only rescue is authorized;
- prospective observation: background evidence only, not a research blocker;
- production strategy: unchanged.

Any later change to these statuses must identify the exact strategy identity,
evidence class, data window, and research-lineage basis for the change.
