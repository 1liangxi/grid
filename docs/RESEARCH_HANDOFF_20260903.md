# Strategy Research Handoff — 2026-09-03

> **SUPERSEDED FOR CURRENT STATUS BY:** `RESEARCH_HANDOFF_20260906.md`
>
> This document remains a historical 2026-09-03 handoff. Its former “active
> next research task” is historical context and must not be mistaken for the
> current research queue.

This document is the compact continuation state for the current research session. It is intended to survive chat/context rollover. It is not a production strategy specification and does not authorize deployment.

## 1. Operating rule

Default priority is strategy research, not repeated audit/confirmation work. Use one bounded hypothesis at a time, freeze the protocol before outcome inspection, and stop a line when its frozen gate fails. Do not rescue failed results by changing side, threshold, horizon, pair, filter, or model on the same inspected history.

Prospective observation is background evidence only and must not block research. The user's personal PC is not assumed to be continuously online.

Protected local untracked files must not be deleted, cleaned, restored, reset, or stashed:

- `output/replay_run_1.json`
- `output/replay_run_2.json`

## 2. Current production/baseline state

No production strategy change has been authorized.

- BTC Grid: restored B0 baseline.
- ETH Grid: causal C9 baseline.
- BTC Trend: bilateral D20/D5 baseline.
- ETH Trend: bilateral D20/D5 baseline.
- SOL Trend: bilateral D20/D5 baseline.
- SOL Grid: hard excluded in the authoritative integrated reference.
- Allocator: `K=1`, Grid over Trend, Grid preempts Trend.

Authoritative integrated development reference:

- initial equity: `400.0`;
- final equity: `850.0670`;
- return: `+112.5167%`;
- MDD: `-10.5228%`;
- report SHA-256: `f91a26867ff53724af5a2f50cf44c84c3c5ed18234398a90c0d0c38a307f01bb`;
- harness Git identity: `7d0ccb2a88321b0c59d249e88bff13b683fe4c91`;
- execution identity SHA-256: `f3ed212b9c020d15cd39ad773102418ce7ecc375824e7db1ecabf80d30b9d129`.

## 3. Research lines already closed

Do not automatically reopen or retune these lines from the same inspected evidence:

- BTC B0 lock-level / inventory-derisk descendants;
- BTC Grid D20/D5 conflict gate;
- BTC Trend Donchian retuning;
- BTC Trend TSMOM;
- SOL long-only Trend;
- allocator/preemption patches such as K=2, no-preemption, or post-hoc coin/year/holding-age exceptions;
- post-hoc portfolio risk-budget tuning;
- ETH/BTC simple price-ratio mean reversion;
- BTC/ETH funding-spread carry candidate and funding-z descendants;
- BTC/ETH funding-crowding buildup/reversal explanation;
- BTC/ETH/SOL cross-sectional momentum;
- ETH exchange-supply pressure relative value.

## 4. Latest completed result: ETH exchange supply

Task:

`ETH_EXCHANGE_SUPPLY_RELATIVE_VALUE_PRE2023_V1`

Evidence class:

`DEVELOPMENT_REUSE_ONCHAIN_SUPPLY_MECHANISM_DIAGNOSTIC`

Primary window:

`2021-01-01 -> 2023-01-01`

Protocol SHA-256:

`17fae1c0458bfd54f4d0e128d05caa55fb592f23b441f0edaa0c1f8f53827683`

Headline sample/economics:

- events: `103`;
- outflow: `70`;
- inflow: `33`;
- median signed 7-day supply response: `+0.0033273633`;
- response-positive rate: `52.43%`;
- median net 7-day return: `+0.0011807792`;
- total net 7-day return: `+0.4584893874`;
- net win rate: `51.46%`.

The result failed the frozen support rule because the overall response/net hit rates were too low, 2022 was negative, and the inflow side had negative median signed response and negative net economics.

Decision:

`ETH_SUPPLY_PRESSURE_SUPPORT = FAIL`

`STOP_ETH_SUPPLY_PRESSURE_LINE`

Do **not** create an outflow-only descendant from this result. That would be adaptive rescue tuning on inspected outcomes.

Detailed record: `STRATEGY_RESEARCH_FINDINGS_20260903_ETH_SUPPLY.md`.

## 5. Active next research task

Current next task is:

`SOL_TAKER_IMBALANCE_RESIDUAL_CONTINUATION_PRE2023_V1`

Research label:

`DEVELOPMENT_REUSE_MICROSTRUCTURE_MECHANISM_DIAGNOSTIC`

Research family:

`AGGRESSIVE_ORDER_FLOW_RELATIVE_CONTINUATION`

Question:

Does SOL perpetual aggressive order-flow direction over the prior 24 completed hours predict the next 24-hour SOL-vs-BTC beta-adjusted residual return in the same direction?

This is a standalone microstructure mechanism diagnostic. It is not a SOL Grid filter, not ML, and not an integrated replay.

### Frozen core

- formal window: `2021-01-01 -> 2023-01-01`;
- post-2022 outcomes: forbidden;
- data: Binance USDT perpetual 1h BTCUSDT and SOLUSDT bars already in `data/market.db`;
- decision schedule: daily `00:05 UTC`;
- taker lookback: `24h` only;
- hourly imbalance: `2 * taker_buy_volume / volume - 1` using same-unit base-volume fields;
- signal feature: arithmetic mean of prior 24 completed SOL hourly imbalances;
- `imbalance_24h > 0`: BUY_PRESSURE, predict positive SOL beta residual;
- `imbalance_24h < 0`: SELL_PRESSURE, predict negative SOL beta residual;
- no magnitude threshold, percentile, z-score, side filter, C7 bundle, ML, or alternate lookback;
- beta lookback: `2160h`, prior-only SOL-on-BTC OLS beta;
- beta obs requirement: at least 90% of 2160 and beta > 0;
- holding period: exactly `24h`;
- gross-normalized beta-neutral weights: `W_SOL = D/(1+beta)`, `W_BTC = -D*beta/(1+beta)`;
- include actual funding settlements under a fixed-initial-notional approximation;
- include repo conservative perpetual taker fees for entry/exit;
- primary outcome: `D * (R_SOL_24H - beta * R_BTC_24H)`;
- one deterministic diagnostic only; no optimization, bootstrap, Monte Carlo, ML, canonical replay, or integrated replay.

### Frozen sample gate

Mechanism sample sufficiency requires all:

- total events `>= 600`;
- BUY_PRESSURE events `>= 100`;
- SELL_PRESSURE events `>= 100`;
- 2021 events `>= 300`;
- 2022 events `>= 300`.

Do not relax the sample gate by adding 2023+, changing frequency, or shrinking the beta lookback.

### Frozen support gate

If sample is sufficient, `SOL_TAKER_CONTINUATION_SUPPORT = PASS` only if all are true:

1. median signed taker response > 0;
2. response-positive rate >= `0.53`;
3. median net 24h return > 0;
4. total net 24h return > 0;
5. net win rate >= `0.53`;
6. both 2021 and 2022 are sample-sufficient and net positive;
7. at least 6 of 8 sample-sufficient quarters are net positive;
8. BUY_PRESSURE median signed response > 0;
9. SELL_PRESSURE median signed response > 0;
10. top-1 positive-net share < `0.10`;
11. neither side exceeds 80% of events;
12. beta-neutrality numerical errors remain <= `1e-12` scale;
13. all signal/beta/entry/funding/exit/overlap future-data violations are zero.

If it fails, stop the line. Do not flip to reversal, change to 6h/72h, add thresholds, use only one side, add C7 features, ML, Grid filters, Trend filters, or volatility filters.

If it passes, the only conclusion is:

`SOL_TAKER_IMBALANCE_24H_CONTINUATION HAS_DEVELOPMENT_MECHANISM_SUPPORT`

Then stop and design one frozen executable candidate with the user before any later-window test.

## 6. How to interpret the next Codex result

When the Codex output for `SOL_TAKER_IMBALANCE_RESIDUAL_CONTINUATION_PRE2023_V1` arrives:

- `PASS` -> design exactly one frozen executable SOL taker-continuation candidate; do not run 2023+ automatically.
- `FAIL` -> stop the SOL taker-continuation line; do not rescue by parameter/side/horizon mining.
- `NOT_EVALUATED_INSUFFICIENT_SAMPLE` -> do not loosen the predeclared gate automatically; reassess the research design with the user.
- any hard stop/data ambiguity -> resolve only that blocker, without changing the economic hypothesis.

## 7. Documentation / branch state

The current research documentation is being accumulated on branch:

`docs/allocator-diagnostic-relative-value-20260903`

with open PR #28 against `main`.

Do not merge PR #28 without explicit user approval.

The branch is docs-only. No production strategy/runtime/replay code should be changed by documentation updates.
