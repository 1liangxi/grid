# Current Strategy Spec

Last updated: 2026-08-28

> **IMPLEMENTATION CAPABILITY SPEC — NOT THE PRODUCTION ENABLEMENT RECORD**
>
> This document describes strategy semantics represented by `live_trading/` as of
> its stated update date. Current source code plus tests define executable
> implementation semantics; `docs/CURRENT_AUTHORITY.md` defines authority order;
> and the current production/research-state handoff controls enablement. A strategy
> appearing here is not, by itself, production-enabled or queued for research.

Runtime secrets/capital configuration in gitignored `live_config.json` remain deployment-specific.

## 1. Capital architecture

- One shared capital pool (`K=1`).
- At most one active strategy leg at a time.
- The live allocator remains fixed FCFS / grid-first. Shadow research has **not** replaced production allocation.
- A fresh deployable grid signal can force-close an active trend before grid entry.
- Deployable includes successful construction after exchange tick-size quantization. A signal whose configured grid collapses below the minimum valid level count is rejected before trend preemption.
- Grid priority remains BTC -> ETH -> SOL.
- Trend scan order remains BTC -> ETH -> SOL.

### Scheduled grid-signal freshness

Scheduled grid decisions are built from closed 1h data and are actionable for at most one source-bar interval after their scheduled decision time.

Default maximum entry delay:

`3600 seconds`

This can be overridden by `runtime.grid_signal_max_entry_delay_seconds`. A cached scheduled grid signal older than the allowed delay is invalidated with `reason=stale_grid_signal` before it can preempt a trend or open late. Ad-hoc fresh-snapshot evaluations without `scheduled_utc` are not treated as stale cached decisions.

## 2. BTC grid

Frozen entry semantics:

- `0.03 <= rng72 <= 0.06`;
- prior China-week efficiency ratio `pw_er < 0.45`;
- research half-width `clip(rng72, 0.02, 0.06)`;
- execution total-width `2 × research_half_width`;
- actual grid band `anchor ± research_half_width`;
- `GridLeg.width` stores the execution total-width; ETH/SOL width semantics are unchanged;
- 10 grid levels;
- `lock_levels=6`;
- disaster stop default 6% outside the grid boundary.

No BTC threshold/level optimization is part of the current allocator-remediation work.

## 3. ETH grid

Strategy identity:

`ETH_CAUSAL_C9`

Entry features:

- 72h midpoint crossing count (`n_cross`);
- 72h channel slope (`ch_slope`);
- 10-day channel position (`pos10`).

Deploy rule:

- `n_cross_q >= 0.60`;
- `ch_slope_q <= 0.40`;
- `pos10 <= 0.90`;

`rng72 <= 0.06` is **not** an admission rule. It is used only for width clipping.

Width semantics:

- research half-width: `clip(rng72, 0.02, 0.06)`;
- execution total-width: `2 × research_half_width`;
- actual grid band: `anchor ± research_half_width`;
- `GridLeg.width` stores the execution total-width.

Early stop:

- minimum elapsed time: `8h`;
- realized range: `(session_high - session_low) / session_anchor`;
- range trigger: `realized_range > rng72 × 1.25`;
- or causal ER `> 0.70` using only closed hourly bars.

The historical `+37.09%` legacy C9 result includes confirmed lookahead and is not a current causal performance claim. The latest `2023-2026 DEVELOPMENT_REUSE` causal reconstruction is `+17.3244%` from 60 deployments; it is a development diagnostic, not OOS validation or production-ready evidence.

### Causality rule

ETH semantic percentile history uses only rows with:

`session_start < decision_time`

Legacy semantic caches without a timestamp column are reused only when they can be safely aligned row-for-row with the canonical sorted session dataset; otherwise features are rebuilt. Future semantic rows cannot participate in historical decisions.

## 4. SOL grid

SOL remains a frozen HistGradientBoosting model family using the existing base/funding/taker/DVOL feature set.

A model used at decision time `T` may train/validate only on rows whose 3-day forward label is already known:

`session_start + 3 days <= T`

Historical rows are chronologically split into older training data and newer held-out validation data. Threshold candidates remain `0.50`, `0.60`, and `0.70`; selection uses only validation strategy performance.

A SOL grid may deploy only when:

`probability >= threshold`

and

`validation_cum > 0`

Missing/non-finite validation performance fails closed with `validation_edge_unavailable`; non-positive validation performance fails closed with `negative_validation_edge`.

Artifacts are keyed by exact `as_of` timestamp and retain train/validation bounds, validation count, label horizon, selected threshold, and held-out validation cumulative result.

## 5. Trend leg

Frozen trend semantics:

- Donchian 20 breakout entry;
- 200-day moving-average direction filter;
- direction-specific Donchian 5 exit;
- 2 ATR native stop;
- nominal 1% risk per trade.

### Trend risk budget

ATR sizing first produces a requested position, which is then constrained before any order is sent.

Default maximum effective leverage:

`2.0x equity`

Optional `risk_budget` keys:

- `trend_max_effective_leverage` (default `2.0`);
- `trend_max_notional_usd` (optional absolute cap).

`trend_risk_budget` events record requested/allowed quantity, notional, stop risk, effective leverage and cap reason.

## 6. Grid risk budget

Grid notional is constrained by a conservative directional stress proxy before grid construction.

Inventory fraction is approximated as `lock_levels / levels` when lockdown is enabled, otherwise 100%. Adverse move is the farther anchor-to-disaster-stop-boundary distance.

Estimated stress loss:

`allowed_notional x inventory_fraction x adverse_move`

Default maximum estimated grid-session stress loss:

`20% of current available equity`

Optional config key:

`risk_budget.grid_max_stress_loss_pct`

This is a hard safety guardrail, not VaR and not expected loss. `grid_risk_budget` records requested/allowed notional, effective leverage, stress estimate, inventory fraction, adverse move and cap reason.

## 7. Existing engine protections retained

The live engine retains:

- account safety latch for unmanaged/unknown exchange state;
- confirmation of flattening before local strategy state is cleared;
- native trend stop with emergency flatten on stop-placement failure;
- grid lockdown/frozen-order persistence;
- disaster stop and ETH/SOL dynamic early stop;
- persisted/retried scheduled decisions;
- same-tick grid reopen prevention;
- trend same-side stop cooldown;
- stale scheduled grid-signal expiry;
- explicit trend/grid entry risk budgets.

### Live client-order identity

`MockExecution` uses deterministic order identities for replay. Production `SodexExecutionLayer` also guards the final live-grid send boundary.

Outgoing live-grid IDs are rewritten to:

`livegrid-{coin}-{wallclock_ms}-{monotonic_sequence}`

The process-local sequence prevents same-millisecond collisions. Explicit non-grid IDs are preserved.

## 8. Regression tests and determinism

Current relevant suites:

- `test_signal_causality.py` — strict as-of signal invariants;
- `test_live_engine.py` — signal freshness, execution and recovery semantics;
- `test_risk_budget.py` — sizing guardrails and engine integration;
- `test_replay_determinism.py` — deterministic replay order identity;
- `test_execution_order_ids.py` — production live-grid ID uniqueness;
- `test_replay_scenarios.py` — structural replay ablations and selective preemption;
- `test_shadow_allocator.py` — frozen v1 diagnostic scores/hysteresis;
- `test_shadow_replay.py` — extraction/audit of actual FCFS trend-to-grid preemptions;
- `test_walkforward_eval.py` — non-overlapping window construction, summary calculations, and preservation of authoritative replay artifacts.

The historical shadow-v1 verification note recorded **49 tests passed** at that stage. It is not a current repository test-status claim; current CI/test status must be read from the active workflow results. The authoritative replay evidence remains governed separately from this implementation-capability document.

Recommended command:

```bash
python -m unittest \
  live_trading.tests.test_signal_causality \
  live_trading.tests.test_live_engine \
  live_trading.tests.test_risk_budget \
  live_trading.tests.test_replay_determinism \
  live_trading.tests.test_execution_order_ids \
  live_trading.tests.test_replay_scenarios \
  live_trading.tests.test_shadow_allocator \
  live_trading.tests.test_shadow_replay \
  live_trading.tests.test_walkforward_eval
```

## 9. Accepted historical replay baseline

> **⚠️ Read this caveat first (added 2026-09-13).** The figures in this section
> are the **accepted historical artifact** of the 2026-08-16 run. They are
> accurate as a record of that run, and they are **not** a description of what
> the current code produces. Re-running the equivalent command today yields
> different numbers, and the cause has been identified (an unbound ETH dataset
> cache):
>
> | | Accepted (this section) | Level A canonical | Current code |
> | --- | ---: | ---: | ---: |
> | Final equity | `$444.9778` | `$445.0761` | `$449.7967` |
> | Return | `+11.2444 %` | `+11.2690 %` | `+12.4492 %` |
> | Max drawdown | `−13.5217 %` | `−13.5158 %` | `−19.8855 %` |
> | Fills | `604` | `604` | `426` |
>
> Note that the accepted and canonical artifacts share the same window and the
> same fill count yet differ in equity: they are two distinct runs, not two
> views of one. See
> [Canonical Baseline: Why It Cannot Be Reproduced](CANONICAL_BASELINE_NOT_REPRODUCIBLE.md)
> for the cause, and [Baseline Measurement](BASELINE_MEASUREMENT_20260912.md)
> for what the current code actually produces. Section 12's note that the
> `2026-01-01 -> 2026-08-16` interval remains a discovery window still applies.

The accepted historical report is immutable at
`artifacts/replay/accepted-2026-08-16/report.json`, with provenance recorded in
the adjacent `manifest.json`. It is an accepted historical artifact with
`B_PARTIALLY_RECONSTRUCTABLE` provenance. The mutable
`output/live_engine_replay_report.json` is a non-authoritative historical
tracked snapshot and is not the canonical baseline.

Window:

`2026-01-01 -> 2026-08-16`

Two clean-process reports were byte-for-byte identical. Later production ID, structural-ablation and shadow tooling were verified not to alter the unflagged replay path.

Authoritative result:

- initial equity `$400.00`;
- final equity `$444.9778`;
- return `+11.2444%`;
- max drawdown `-13.5217%`;
- errors `0`;
- event count `53`;
- fills `604`;
- turnover `$74,892.9279`;
- realized PnL `$60.6876`;
- fees `$8.9350`;
- funding `$6.7748`;
- attribution reconciliation error about `-$0.00003445`.

Risk-budget audit:

- total events `18`;
- grid events `15`;
- trend events `3`;
- capped `0`.

Therefore risk budgets did not resize a historical leg in this window.

Strategy attribution:

- BTC grid `+$24.9854` from 10 legs;
- ETH trend `+$15.3275` from 2 legs;
- BTC trend `+$10.9686` from 1 leg;
- ETH grid `-$6.3037` from 5 legs;
- SOL grid `$0`, zero legs.

Accepted baseline SHA-256:

`19c5a034445e362e674db970689277df403e0f66d0377137afdc780ff8885276`

Older `+11.2832%` and `+9.4242%` figures predate deterministic order-identity closure and are not authoritative.

The first current Level A canonical replay is preserved separately at
`artifacts/replay/canonical-2026-08-29/report.json`, with its provenance in the
adjacent `manifest.json`. Its report SHA-256 is
`b8f75e64c477e6aebc6bddd4a8f1dd9e2b4c46647cccb9d6a528d3540173f925`.
This is a new reproducibility baseline, not a byte-matching replacement for
the historical accepted `19c5...` artifact.

## 10. Deterministic structural counterfactual results

All rows below use the same `2026-01-01 -> 2026-08-16` deterministic discovery window.

| scenario | return | max DD | fills | ETH grid | BTC grid |
| --- | ---: | ---: | ---: | ---: | ---: |
| baseline | `+11.2444%` | `-13.5217%` | 604 | `-$6.3037` | `+$24.9854` |
| ETH grid disabled | `+13.5309%` | `-12.1594%` | 523 | none | `+$24.9854` |
| all grid preemption blocked | `+3.9953%` | `-15.2811%` | 426 | `+$3.3390` | `-$11.2078` |
| ETH grid disabled + all preemption blocked | `+3.4863%` | `-15.3391%` | 367 | none | `-$11.2078` |
| ETH-only preemption blocked | `+14.0212%` | `-12.1547%` | 582 | `+$3.3390` | `+$24.9854` |
| BTC-only preemption blocked | `+4.9278%` | `-14.4276%` | 508 | `-$6.3037` | `+$1.9317` |

Key path findings:

- Disabling ETH grid improved final equity by about `$9.1457`; about `$6.3037` is direct removal of baseline ETH-grid losses and roughly `$2.8420` comes from K=1 path interaction.
- Blanket no-preemption was harmful mainly because profitable BTC-grid opportunities disappeared.
- ETH-only preemption blocking preserved all baseline BTC-grid contribution and blocked the `2026-05-21` ETH interruption. The second ETH short trend extended from roughly `-$0.1551` in baseline to `+$12.2777`; the immediately following baseline ETH grid had lost about `-$9.6428`.
- BTC-only preemption blocking reduced BTC-grid contribution from `+$24.9854` to `+$1.9317` while leaving the negative ETH-grid path unchanged.

Interpretation: the discovery-window evidence supports asymmetric research. It does **not** justify changing live FCFS by itself.

## 11. Shadow allocator v1 — frozen diagnostic

`live_trading/shadow_allocator.py` implements `weakest_normalized_margin_v1` without changing production allocation.

It is not an expected-return model. It scores already-causal/frozen inputs using the weakest normalized margin:

- BTC grid: interior margin inside the 3%-6% range gate plus margin below `pw_er < 0.45`;
- ETH grid: frozen semantic/range gate margins;
- SOL grid: probability margin above the causal threshold only when validation edge is positive;
- active trend: weaker of ATR-normalized D5-exit distance and remaining native-stop distance normalized by the original stop distance.

Components are clipped to `[0,1]`. V1 hysteresis is frozen at `0.10`:

- grid minus trend `> +0.10` -> `switch`;
- `< -0.10` -> `hold`;
- otherwise -> `indeterminate`;
- invalid inputs -> `observe_only`.

The `0.10` band was not selected from replay PnL and must not be adjusted to fit the discovery-window examples.

`live_trading.shadow_replay` audits actual baseline FCFS trend-to-grid preemptions without modifying replay execution.

The `SHADOW_V1_ETH_HOLD_GATE` rule is frozen and remains research-only. The
prospective observer is non-intervening, disabled by default in historical
replay, and cannot replace the production allocator. Historical events cannot
be backfilled as prospective evidence; no OOS performance claim follows from
the observer.

### Verified discovery-window shadow result

There were exactly two actual preemptions:

| time | candidate | grid score | trend score | delta | v1 | actual grid outcome |
| --- | --- | ---: | ---: | ---: | --- | ---: |
| 2026-02-22 | BTC grid | `0.5142` | `0.6250` | `-0.1108` | `hold` | `+$23.0537` |
| 2026-05-21 | ETH grid | `0.2788` | `0.9897` | `-0.7109` | `hold` | `-$9.6428` |

V1 therefore correctly flags the harmful ETH interruption in this window, but it also labels the profitable BTC interruption `hold`. The BTC miss is only about `0.0108` beyond the frozen `-0.10` hold boundary, but the boundary must **not** be moved to make this example pass. V1 remains diagnostic only and is not eligible to replace live FCFS.

## 12. Cross-window allocator evaluation

`live_trading.walkforward_eval` freezes both the structural hypothesis and shadow v1, then evaluates them across fixed, non-overlapping windows.

For every window the canonical cross-window batch flow runs:

1. a paired canonical experiment with an unflagged FCFS baseline;
2. the ETH-only no-preemption counterfactual through the canonical runner; and
3. a shadow v1 audit derived from that window's canonical baseline report.

It records per-window baseline/selective return, max drawdown, fills and turnover; structural deltas; shadow recommendation counts; and score-delta distribution by candidate coin. It does not change score components or hysteresis.

The exact ordered window set is frozen before the first replay. Each window has an external, isolated run directory with its own planned/completed manifests, baseline and experiment report/model/cache/provenance outputs, and derived `shadow_v1.json`. A failed canonical side or shadow audit stops the batch and prevents `batch.completed.json`; no old mutable replay output path is used.

Example:

```bash
python -m live_trading.walkforward_eval \
  --batch-id eth-cross-window-2026 \
  --start 2026-01-01 \
  --end 2026-08-16 \
  --window-days 120 \
  --research-context CROSS_WINDOW_ROBUSTNESS \
  --config-path <explicit-sanitized-config> \
  --market-db <explicit-market-db> \
  --dependency-lock <explicit-lock-file> \
  --artifact-root <external-empty-batch-root> \
  --execution-profile <explicit-profile>
```

The batch and per-window summaries reference canonical intent/manifest
identities. `research_context` does not create an OOS claim: the
`2026-01-01 -> 2026-08-16` interval remains a discovery window, and
`CROSS_WINDOW_ROBUSTNESS != proven OOS`. True historical OOS status still
requires an independent audit of the research history.

By default the final incomplete window is dropped. `--keep-partial` includes it.

## 13. Historical v2 research notes — superseded as a current queue

> The numbered items below are retained only as dated historical planning context
> from the 2026-08-28 spec. They are **not** the current research queue and do not
> authorize a production or research action. Consult `docs/CURRENT_AUTHORITY.md`
> and the current handoff for current status.

1. Run the canonical evaluator on a reviewed historical interval and classify the result according to independent research-history evidence; do not promote `CROSS_WINDOW_ROBUSTNESS` to OOS.
2. Judge the ETH-selective hypothesis by consistency across windows, not by aggregate headline return alone. Record how many windows improve/worsen, drawdown direction, preemption counts, and candidate-coin shadow distributions.
3. Keep shadow v1 unchanged until this evidence is collected. A v2 score should be proposed only from a documented failure mode that repeats outside the discovery window; do not tune `0.10` to rescue the `2026-02-22` BTC example.
4. Before live allocator promotion, add execution-level replay sensitivity for partial maker fills, spread/slippage, stop gaps, margin occupancy and exchange/API failure modes.

The optimization target is credibility of realized/OOS performance, not maximizing the discovery-window backtest headline number.
