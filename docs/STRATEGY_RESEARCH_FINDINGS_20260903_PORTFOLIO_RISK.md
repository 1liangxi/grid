# Integrated Portfolio Risk Research — 2026-09-03

This note records the resolved integrated-baseline identity recovery and the subsequent portfolio drawdown / risk-contribution diagnostic. It is a development research-status document, not a production strategy specification or adoption record.

## 1. Integrated `850.0670` baseline identity recovery

The initial portfolio-risk diagnostic hard-stopped because a replay performed with current assumptions produced a materially different population and economics (`Grid starts = 56`, `Trend starts = 40`, final equity about `709.8968`) rather than the historical integrated reference (`89`, `46`, final equity about `850.0670`).

A dedicated identity-recovery task then located and verified the historical report:

- report path: `<LOCAL_WORKSPACE>\<LOCAL_PROJECT>-experiment-runs\post-remediation-integrated-baseline-2023-2026\integrated-report.json`;
- report SHA-256: `f91a26867ff53724af5a2f50cf44c84c3c5ed18234398a90c0d0c38a307f01bb`;
- historical harness Git identity: `7d0ccb2a88321b0c59d249e88bff13b683fe4c91`;
- execution profile: `legacy_mock_compatible`;
- execution identity SHA-256: `f3ed212b9c020d15cd39ad773102418ce7ecc375824e7db1ecabf80d30b9d129`;
- config SHA-256: `32ee7e6aa0d725c830ab914b6eea2ec1d961967d7256b2add391bd099b4f0cdb`;
- market DB SHA-256: `a4d8a1f95f9cece5c1995b520b0bb12c941bfe9c8d2530eec6d6dcef0faa446e`;
- SOL Grid semantics: hard excluded with `--exclude-grid SOL`.

The principal cause of the failed `709.8968` replay was an argv/identity mismatch: it used `--disable-grid SOL` rather than the historical hard-exclusion semantics `--exclude-grid SOL`, and consequently ran under a different execution identity.

After restoring the exact historical identity, a deterministic verification replay reproduced:

- initial equity: `400.0`;
- final equity: `850.0670`;
- return: `+112.5167%`;
- MDD: `-10.5228%`;
- Grid starts: BTC `55`, ETH `34`, SOL `0`;
- total Grid accepted: `89`;
- Trend starts: BTC `22`, ETH `11`, SOL `13`;
- total Trend started: `46`;
- forced Trend exits: `31`.

Decision:

`BASELINE_IDENTITY_RESOLVED = YES`

`BASELINE_REPRODUCTION = PASS`

The `709.8968` scenario is not the authoritative integrated reference and must not be mixed into later attribution work.

## 2. Portfolio drawdown / risk-contribution diagnostic

Research task:

`INTEGRATED_PORTFOLIO_DRAWDOWN_RISK_CONTRIBUTION_V1_RESOLVED_BASELINE`

Evidence class:

`DEVELOPMENT_REUSE_PORTFOLIO_RISK_DIAGNOSTIC`

The diagnostic reused the resolved baseline without another replay and reconciled all drawdown attribution with zero reported error and zero future-data violations.

### 2.1 Primary maximum drawdown

The maximum drawdown occurred from `2026-01-31T01:21:00Z` to `2026-02-24T13:33:00Z`:

- peak equity: `814.3498`;
- trough equity: `728.6571`;
- MDD: `-10.52284%`;
- peak-to-trough duration: `588.2` hours;
- recovery completed on `2026-06-04T00:39:00Z` after about `2387.1` hours.

Peak-to-trough attribution:

- BTC Grid: `-29.2862 USD`;
- ETH Grid: `-62.7330 USD`;
- BTC Trend: `0.0000 USD`;
- ETH Trend: `+8.0411 USD`;
- SOL Trend: `0.0000 USD`;
- fees: `-0.9958 USD`;
- funding: `-0.7189 USD`;
- other: `0.0000 USD`.

Thus the single worst drawdown was primarily an ETH Grid / BTC Grid episode, with ETH Trend partially offsetting the loss.

### 2.2 Top-five non-overlapping drawdowns

The five largest non-overlapping drawdowns were:

1. `2026-01-31 -> 2026-02-24`, `-10.5228%`, ETH Grid dominant;
2. `2023-05-05 -> 2023-05-12`, `-10.4639%`, BTC Grid dominant;
3. `2023-11-01 -> 2024-01-02`, `-8.9314%`, BTC Grid dominant;
4. `2025-02-24 -> 2025-04-07`, `-8.7326%`, BTC Grid dominant;
5. `2025-08-01 -> 2025-11-04`, `-8.4307%`, BTC Grid dominant.

Gross-negative top-five attribution by strategy:

- BTC Grid: `178.6634 USD`;
- ETH Grid: `115.0785 USD`;
- BTC Trend: `7.7134 USD`;
- ETH Trend: `0.0000 USD`;
- SOL Trend: `17.9372 USD`.

Grid accounted for about `83.86%` of gross-negative drawdown attribution versus about `16.14%` for Trend. However, no single strategy crossed the frozen material-concentration gate:

- dominant strategy: BTC Grid;
- BTC Grid top-five share: `55.94%`;
- BTC Grid was negative in all five top drawdown episodes;
- material strategy threshold: `60%` plus presence in at least three episodes.

BTC was the dominant coin at `58.35%` of top-five negative attribution, below the frozen `65%` material threshold. The largest BTC loss event represented only `11.34%` of BTC losses, so BTC risk was not a one-event tail artifact.

### 2.3 Loss distribution

Across the integrated baseline:

- loss events: `47`;
- total gross event loss: `386.5115 USD`;
- top-1 loss share: `12.03%`;
- top-3: `23.41%`;
- top-5: `33.60%`;
- top-10: `55.13%`;
- tail-event dominated: `NO`.

The maximum consecutive-loss cluster was three events with gross loss `15.7472 USD`, and it did not coincide with the primary maximum drawdown. Portfolio risk therefore was not explained by one catastrophic trade or one unusually large loss streak.

### 2.4 Strategy reward and loss contribution

Full-window strategy accounting:

- BTC Grid: net `+201.4649 USD`, gross loss `167.7708 USD`, wins/losses `37/18`;
- ETH Grid: net `+101.9368 USD`, gross loss `156.3405 USD`, wins/losses `22/12`;
- BTC Trend: net `+81.5639 USD`, gross loss `34.7921 USD`, wins/losses `15/7`;
- ETH Trend: net `+47.7392 USD`, gross loss `8.4851 USD`, wins/losses `8/3`;
- SOL Trend: net `+17.3622 USD`, gross loss `19.1230 USD`, wins/losses `6/7`.

The Grid class clearly creates most drawdown, but it also creates most portfolio profit. That fact argues against treating high Grid risk attribution by itself as evidence that Grid exposure should simply be reduced.

### 2.5 Exit-reason and forced-exit attribution

Largest loss reasons:

- `session_end`: 19 losses, `170.4940 USD`, `44.11%` of gross loss;
- `disaster_stop`: 4 losses, `81.0162 USD`, `20.96%`;
- `early_stop`: 7 losses, `72.6011 USD`, `18.78%`;
- `native_sl_filled`: 8 losses, `49.8764 USD`, `12.90%`;
- `trend_exit`: 4 losses, `8.2606 USD`, `2.14%`;
- `grid_signal_priority`: 5 losses, `4.2632 USD`, `1.10%`.

`session_end` was the largest single loss category but remained below the frozen `60%` material exit-reason gate and below even the `50%` distributed-risk cutoff.

There were 31 forced exits, but only five were final loss events and their aggregate gross loss was `4.2632 USD`. This is consistent with the separate allocator/preemption diagnostic: forced-exit mechanics are not the dominant source of portfolio loss.

## 3. Frozen risk-diagnostic decision

The pre-registered result was:

`RISK_DIAGNOSTIC_SIGNAL = MIXED_RISK_STRUCTURE`

Why:

- BTC Grid repeatedly participated in the largest drawdowns, but its top-five share (`55.94%`) did not cross the `60%` material threshold;
- BTC coin risk (`58.35%`) did not cross the `65%` coin threshold;
- `session_end` (`44.11%`) did not cross the `60%` exit-reason threshold;
- losses were broadly distributed rather than dominated by one tail event;
- the primary maximum drawdown was ETH Grid dominant, while four of the five largest non-overlapping drawdowns were BTC Grid dominant.

The result therefore does **not** justify a new risk-budget, coin-cap, strategy-cap, drawdown-throttle, stop, or sizing candidate from this already-inspected history.

The practical review conclusion is to retain the current portfolio risk structure for now and move research away from post-hoc risk-budget tuning. BTC Grid and `session_end` remain useful monitoring/diagnostic surfaces, but neither passed the frozen material-concentration gate required to manufacture a new risk rule.

## 4. Current research status

No production identity changes:

- BTC Grid: restored B0 baseline;
- ETH Grid: causal C9 baseline;
- BTC/ETH/SOL Trend: current bilateral D20/D5 baselines;
- SOL Grid: hard excluded in the authoritative `850.0670` integrated reference;
- allocator: current `K=1`, Grid-over-Trend preemption baseline;
- authoritative integrated development reference: exact identity recovered and deterministic reproduction passed;
- portfolio risk diagnostic: `MIXED_RISK_STRUCTURE`; no new risk candidate approved;
- production strategy: unchanged.
