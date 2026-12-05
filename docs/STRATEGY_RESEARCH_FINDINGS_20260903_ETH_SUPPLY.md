# ETH Exchange-Supply Relative-Value Research — 2026-09-03

This note records the bounded ETH exchange-supply pressure relative-value mechanism diagnostic completed after the BTC/ETH/SOL cross-sectional momentum line was stopped. It is development research status, not a production strategy specification or adoption record.

## 1. Research task

Task:

`ETH_EXCHANGE_SUPPLY_RELATIVE_VALUE_PRE2023_V1`

Evidence class:

`DEVELOPMENT_REUSE_ONCHAIN_SUPPLY_MECHANISM_DIAGNOSTIC`

Data source:

`ETH_EXCHANGE_SUPPLY / COIN_METRICS_SplyExNtv`

Primary window:

`2021-01-01 -> 2023-01-01`

The task used 2020 only for causal warmup and did not use post-2022 outcomes. Because the exchange-supply history and related features had already been inspected in legacy ETH research, this is development reuse rather than untouched historical OOS.

Protocol SHA-256:

`17fae1c0458bfd54f4d0e128d05caa55fb592f23b441f0edaa0c1f8f53827683`

## 2. Frozen mechanism

The diagnostic predeclared one simple directional supply-pressure relationship with no parameter sweep:

- decision schedule: Monday `00:05 UTC`;
- use only supply observations available through the prior calendar day;
- supply feature: 30-day change in ETH exchange supply level;
- 30-day supply decline (`EXCHANGE_OUTFLOW`) predicts ETH beta-adjusted outperformance versus BTC;
- 30-day supply increase (`EXCHANGE_INFLOW`) predicts ETH beta-adjusted underperformance versus BTC;
- ETH beta to BTC estimated causally from the prior 2160 completed 1-hour observations;
- gross-normalized beta-neutral BTC/ETH shadow position;
- fixed 7-day hold;
- perpetual funding and taker fees included;
- no magnitude threshold, z-score, percentile, side exclusion, price filter, trend filter, or alternate holding-period selection.

Supply availability was verified as prior-day causal. In the allowed window the supply table contained 1096 rows from `2020-01-01` through `2022-12-31`, with no missing or duplicate days reported. All supply, beta, entry-price, funding, exit-price, and overlap future-data violations were zero.

## 3. Headline result

The sample contained 103 weekly events:

- outflow events: `70`;
- inflow events: `33`;
- sample sufficiency: `PASS`.

Primary 7-day mechanism/economic results:

- median signed supply response: `+0.0033273633`;
- mean signed supply response: `+0.0103103997`;
- signed-response positive rate: `52.43%`;
- total signed beta-adjusted residual: `+1.0619711640`;
- median beta-neutral price-pair return: `+0.0015012943`;
- total price-pair return: `+0.5697287321`;
- total funding return: `-0.0288393447`;
- total fees: `0.0824000000`;
- median net return: `+0.0011807792`;
- mean net return: `+0.0044513533`;
- total net return: `+0.4584893874`;
- net win rate: `51.46%`.

The aggregate total was positive, but both the signed-response hit rate and the net-win rate failed the frozen `55%` gates.

## 4. Direction asymmetry

The two predeclared supply directions behaved very differently.

### Exchange outflow

- events: `70`;
- median signed response: `+0.01172895`;
- response-positive rate: `55.71%`;
- total net return: `+0.54329315`;
- median net return: `+0.00423380`;
- net win rate: `55.71%`.

### Exchange inflow

- events: `33`;
- median signed response: `-0.00601533`;
- response-positive rate: `45.45%`;
- total net return: `-0.08480376`;
- median net return: `-0.00328846`;
- net win rate: `42.42%`.

The frozen two-sided supply-pressure mechanism therefore did not hold. The outflow side was descriptively positive, while the inflow side was directionally wrong at the median and negative economically.

This result must not be converted post hoc into an outflow-only candidate. The outflow/inflow asymmetry was learned from the same inspected outcomes, so excluding the failed side now would be adaptive rescue tuning.

## 5. Time stability

The year split also showed material regime dependence:

- 2021: 52 events, outflow `49`, inflow `3`, median signed response `+0.01510720`, response-positive rate `59.62%`, total net `+0.57427296`;
- 2022: 51 events, outflow `21`, inflow `30`, median signed response `-0.00223222`, response-positive rate `45.10%`, total net `-0.11578357`.

Six of eight calendar quarters were net positive, but both 2022Q3 and 2022Q4 were negative. The composition of the signal population also changed sharply: 2021 was overwhelmingly outflow, whereas 2022 contained more inflow than outflow events.

Across the full sample:

- outflow-week share: `67.96%`;
- inflow-week share: `32.04%`;
- maximum consecutive outflow events: `24`;
- maximum consecutive inflow events: `14`.

This is consistent with a regime-dependent historical relationship rather than stable symmetric supply-pressure alpha.

## 6. Concentration and contamination checks

Positive net economics were not dominated by one event:

- top-1 positive net share: `9.29%`;
- top-3: `21.84%`;
- top-5: `31.06%`.

Beta-neutrality checks were effectively exact within floating-point precision, and the correlation between signed supply response and subsequent BTC 7-day return was only about `-0.085`. Thus the failure is not explained by a simple broad-market beta leak.

Fixed secondary descriptive horizons did not alter the frozen decision:

- 3-day: median signed response `+0.00374203`, response-positive rate `57.28%`;
- 14-day: 102 events, median signed response `+0.01009792`, response-positive rate `53.92%`.

The primary horizon remained 7 days; the secondary values must not be used to rescue the failed protocol.

## 7. Frozen decision

The pre-registered decision was:

`ETH_SUPPLY_PRESSURE_SUPPORT = FAIL`

Reasons:

1. overall signed-response positive rate was `52.43%`, below `55%`;
2. overall net win rate was `51.46%`, below `55%`;
3. 2022 total net return was negative;
4. the `EXCHANGE_INFLOW` direction had negative median signed response and negative net economics.

Status:

`STOP_ETH_SUPPLY_PRESSURE_LINE`

No post-2022 run was performed and no executable candidate was created. The line must not be rescued by testing flow7/flow60, z-scores, quantiles, an outflow-only rule, a 14-day primary horizon, absolute ETH direction, or price/trend filters on the already-inspected history.

## 8. Research implication

The result does not say ETH exchange-supply data contains no information. Legacy work and this diagnostic both show some conditional structure. It says the specific frozen claim — 30-day exchange-supply decline predicts ETH relative strength and 30-day increase predicts ETH relative weakness symmetrically enough to form a stable two-sided mechanism — did not survive the predeclared development test.

Research should therefore move to a genuinely different information family rather than manufacture a one-sided descendant from the outflow result.

## 9. Production status

No production identity changes:

- BTC Grid: restored B0 baseline;
- ETH Grid: causal C9 baseline;
- BTC/ETH/SOL Trend: bilateral D20/D5 baselines;
- SOL Grid: hard excluded in the authoritative integrated reference;
- allocator: current `K=1`, Grid-over-Trend preemption baseline;
- ETH exchange-supply pressure mechanism: rejected by the frozen diagnostic;
- production strategy: unchanged.
