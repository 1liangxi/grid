# Funding-Spread Price-Response Research — 2026-09-03

This note records the bounded follow-up completed after the BTC/ETH funding-carry candidate failed its pre-registered cross-window carry-support gate. It is development research status, not a production strategy specification or adoption record.

## 1. Source candidate remains rejected under its original identity

Source candidate:

`BTC_ETH_FUNDING_SPREAD_RV_V1`

Source protocol SHA-256:

`74f51308d27a8a1caa9d929326406648bddb1fc7fa23f2c2921542567c890f10`

The candidate remains:

`DEVELOPMENT_ONLY_NOT_CROSS_WINDOW_ROBUST`

under its pre-registered **funding-carry-supported** identity. Its 2023-2026 cross-window funding PnL did not cover fees and its MDD exceeded the frozen 15% cap. The later price attribution must not be used to retroactively change that decision.

## 2. Post-hoc funding-crowding price-response diagnostic

Research task:

`BTC_ETH_FUNDING_CROWDING_PRICE_RESPONSE_DIAGNOSTIC_V1`

Evidence class:

`DEVELOPMENT_REUSE_POSTHOC_MECHANISM_DIAGNOSTIC`

The hypothesis was created only after the funding-carry candidate showed that almost all 2023-2026 gross economics came from relative-price movement rather than funding transfer. Consequently, the full 2020-2026 BTC/ETH history is development data for this descendant hypothesis.

The diagnostic reused the exact 52 frozen source events:

- 20 events from 2020-2022;
- 32 events from 2023-2026;
- event identity mismatches: `0`;
- parameter sweep: `NO`;
- pair search: `NO`;
- future-data violations: `0`.

For each event, ETH beta to BTC was estimated causally from the prior 2160 completed 1-hour observations. The original equal-dollar pair price return was then decomposed into a beta-adjusted ETH-vs-BTC residual component and a market-beta-mismatch component. All 52 beta estimates were valid and component reconciliation was exact.

### 2.1 Residual attribution

Aggregate price attribution over the 52 development events:

- total original equal-dollar pair price return: `+0.355495876702`;
- total beta-adjusted residual-alpha component: `+0.366410028669`;
- total market-beta-mismatch component: `-0.010914151971`;
- residual share of aggregate pair-price result: `103.07%`;
- beta-mismatch share: `-3.07%`;
- median residual-alpha component: `+0.0107799617`;
- residual-alpha win rate: `65.38%`.

The result therefore rejects the concern that the observed price PnL was mainly a trivial ETH-vs-BTC beta-leakage artifact. The beta mismatch slightly detracted from aggregate performance rather than creating it.

The residual observation also persisted descriptively across the two already-inspected development surfaces:

- 2020-2022: residual `+0.143768051961`, residual win rate `65.0%`;
- 2023-2026: residual `+0.222641976708`, residual win rate `65.625%`.

Six of seven calendar buckets had positive aggregate residual contribution; 2022 was negative. Both funding-direction groups had positive median residual contribution:

- ETH-high-funding: residual `+0.299327199987`, median positive, win rate `72.41%`;
- BTC-high-funding: residual `+0.067082828682`, median positive, win rate `56.52%`.

Positive residual contribution was not dominated by one event: top-1 positive residual share was about `10.55%` and top-3 about `25.47%`.

### 2.2 Frozen crowding-reversal mechanism failed

The diagnostic did **not** merely ask whether residual PnL was positive. It pre-registered a structural mechanism: the high-funding side should first show beta-adjusted relative outperformance before the signal, then relative underperformance after the signal.

That mechanism failed:

- median signed pre-event crowding buildup: `-0.00458176963`;
- buildup-positive rate: `46.15%`;
- median signed post-event unwind: `+0.021559923399`;
- unwind-positive rate: `65.38%`;
- structural buildup-then-unwind reversal rate: only `30.77%`.

Frozen decision:

`FUNDING_CROWDING_PRICE_RESPONSE_SUPPORT = FAIL`

`STOP_FUNDING_CROWDING_PRICE_RESPONSE_LINE`

The observed residual price response therefore cannot be promoted under the tested **crowding build-up then reversal** explanation.

## 3. What remained a legitimate research observation

Two statements were kept separate:

1. **Rejected mechanism:** the data did not support the specific claim that extreme BTC/ETH funding spread is typically preceded by beta-adjusted relative-price crowding that subsequently unwinds.
2. **Unresolved predictive observation:** using the already-frozen funding-z event direction, subsequent beta-adjusted ETH-vs-BTC residual return was positive in aggregate, positive at the median, won in about 65% of the 52 events, was positive in six of seven calendar buckets, and was not explained by market-beta mismatch.

The second point was a development observation discovered after repeated inspection. It was not untouched validation and did not identify the causal mechanism by itself.

## 4. Beta-neutral executable development candidate

Research task:

`BTC_ETH_FUNDING_Z_BETA_NEUTRAL_RV_V1`

Candidate identity:

`BTC_ETH_FUNDING_Z_BETA_NEUTRAL_RV_V1`

Candidate protocol SHA-256:

`1355aac2e0b05f3e9e3e84fc6f1303ce52c99439d7a71164223d88426fac5981`

Evidence class:

`DEVELOPMENT_REUSE_POSTHOC_EXECUTABLE_CANDIDATE`

The task deliberately did not invent another explanatory filter. It reused the same frozen 52 funding-z events, same pair, same 21-tick funding smoother, 270-tick z history, `|z| >= 2`, 21-tick lockout, fixed 7-day hold, exact causal 1-minute entry/exit references, taker fees, quantity-based funding accounting, and the same causal 2160-hour beta estimator. The only construction change from the prior equal-dollar candidate was causal beta-neutral gross-1.0 sizing.

Event identity and direction both reconciled exactly:

- source events: `52`;
- generated events: `52`;
- event timestamp mismatches: `0`;
- direction mismatches: `0`;
- beta range: `0.84685` to `1.58816`;
- maximum entry beta exposure error: `0`;
- maximum gross-weight error: `0`;
- all signal, beta, price, funding, and exit future-data violations: `0`.

Standalone development economics over `2020-01-01 -> 2026-08-11T12:51:00Z`:

- initial equity: `400.0`;
- final equity: `549.3448`;
- total return: `+37.3362%`;
- MDD: `-15.4725%`;
- max intratrade drawdown: `-9.7418%`;
- total net PnL: `+149.3448 USD`;
- total price PnL: `+159.9013 USD`;
- total funding PnL: `+10.1406 USD`;
- total fees: `20.6972 USD`;
- total price-after-fees PnL: `+139.2041 USD`;
- winners / losers: `33 / 19`;
- event win rate: `63.46%`;
- median event return: `+1.0137%`.

Calendar net PnL was positive in six of seven buckets:

- 2020: `+8.9353 USD`;
- 2021: `+62.3877 USD`;
- 2022: `-11.3828 USD`;
- 2023: `+40.3447 USD`;
- 2024: `+26.9397 USD`;
- 2025: `+11.8560 USD`;
- 2026 partial: `+10.2642 USD`.

Both funding-direction groups remained net positive:

- ETH-high-funding: `+129.0993 USD`, median event return about `+1.3820%`, win rate `68.97%`;
- BTC-high-funding: `+20.2454 USD`, median event return about `+0.4762%`, win rate `56.52%`.

Concentration was modest rather than single-event dominated: top-1 positive net-PnL share was about `9.44%`, top-3 about `24.77%`.

The candidate nevertheless failed the pre-registered development-support rule because its MDD was `-15.4725%`, exceeding the frozen absolute `15.0%` limit. No threshold, beta lookback, sizing, hold, side, filter, or risk rule was changed after observing that near miss.

Frozen decision:

`BETA_NEUTRAL_EXECUTABLE_SUPPORT = FAIL`

`FINAL_RESEARCH_STATUS = DEVELOPMENT_BETA_NEUTRAL_CANDIDATE_REJECTED`

`STOP_BTC_ETH_FUNDING_Z_RESIDUAL_LINE`

The positive economics are retained only as development evidence. The 15% risk gate must not be relaxed post hoc from `15.0%` to a value above the observed `15.4725%`. No integrated replay or production implementation is authorized from this candidate.

## 5. Research-line conclusion

The BTC/ETH funding-spread line produced several useful facts but no promotable descendant:

- simple pre-2023 funding carry initially passed a bounded mechanism diagnostic;
- exact executable funding-carry reconstruction passed on the same development surface;
- frozen 2023-2026 reuse showed strong net economics but failed the carry identity because funding no longer covered fees and MDD exceeded the frozen cap;
- beta attribution showed the price PnL was not a simple market-beta leakage artifact;
- the pre-registered crowding build-up/reversal explanation failed;
- a beta-neutral executable descendant remained profitable and broadly distributed across years/events, but still failed its frozen development risk gate by about `0.47` percentage points of MDD.

This is enough repeated inspection of the same funding-z / BTC-ETH residual surface. Further changes such as relaxing the drawdown limit, reducing gross exposure, clipping beta, changing hold duration, excluding the weaker direction, or adding filters would be adaptive tuning against fully inspected development history. This research line is therefore stopped.

The next research priority should move away from the BTC/ETH funding-z family rather than trying to rescue a near-miss candidate.

## 6. Production status

No production identity changes:

- BTC Grid: restored B0 baseline;
- BTC Trend: bilateral D20/D5 baseline;
- ETH Grid: causal C9 baseline;
- SOL Trend: bilateral D20/D5 baseline;
- allocator: current `K=1`, Grid-over-Trend preemption baseline;
- `BTC_ETH_FUNDING_SPREAD_RV_V1`: rejected under its funding-carry-supported identity;
- funding-crowding buildup/reversal mechanism: rejected;
- `BTC_ETH_FUNDING_Z_BETA_NEUTRAL_RV_V1`: rejected under its frozen development-support rule;
- production strategy: unchanged.
