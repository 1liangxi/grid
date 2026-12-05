# Strategy Research Findings — 2026-09-03

This note records the bounded strategy-research results completed after
`RESEARCH_EVIDENCE_STATUS_20260902.md`. It is a research-status document, not a
strategy specification and not a production adoption record.

For later 2026-09-03 research, including allocator/preemption economics,
ETH/BTC relative-value diagnostics, and BTC/ETH funding-spread research, see
`STRATEGY_RESEARCH_FINDINGS_20260903_ADDENDUM.md`. The addendum supersedes this
file's earlier statements about the next active research priority.

Evidence labels follow `STRATEGY_RESEARCH_OPERATING_PROTOCOL.md`. The current
production/research baselines remain unchanged unless a separate reviewed task
changes them.

## 1. Current baseline retained

As of these experiments, no tested descendant has earned promotion over the
current frozen baselines:

- BTC Grid: restored B0 semantics;
- BTC Trend: bilateral D20/D5 + prior-shifted MA200 + 2 ATR stop;
- ETH Grid: causal C9;
- SOL Trend: bilateral D20/D5.

The experiments below are development, cross-window robustness, or allocator
diagnostic evidence only. None changes production strategy identity.

## 2. BTC Grid pre-2023 mechanics diagnosis

Research window:

`2020-01-01T00:00:00Z -> 2023-01-01T00:00:00Z`

The reconciled reconstruction contained 33 BTC Grid episodes and reproduced the
baseline total PnL at approximately `-87.0812 USD`.

The main mechanism finding was:

`BTC_GRID_PRIMARY_BOTTLENECK = DISASTER_DIRECTIONAL_INVENTORY`

Key attribution:

- 19 winners / 14 losers;
- loser Grid trading before final close remained positive in aggregate;
- loser final-close PnL was strongly negative;
- 9 disaster-directional-inventory losers contributed about 82.61% of gross
  losses;
- the loss pattern was not explained by one single outlier.

Interpretation: the important weakness was residual directional inventory under
adverse escape, not ordinary Grid trading economics by itself.

### 2.1 `BTC_B0_HALF_GRID_LOCK_V1`

Frozen change:

`BTC_GRID.lock_levels: 6 -> 5`

Result:

`DEVELOPMENT_MECHANISM_SUPPORT = FAIL`

The candidate slightly improved total PnL but worsened the target mechanism:

- gross losses increased;
- disaster gross losses increased;
- loser/disaster final-close losses worsened;
- disaster ending inventory did not improve.

The apparent headline improvement came from other Grid-trading economics rather
than fixing the diagnosed disaster-inventory bottleneck. No lock-level sweep was
performed after the failure.

### 2.2 `BTC_B0_ADVERSE_BOUNDARY_ONE_RUNG_DERISK_V1`

Frozen change: after an adverse Grid-boundary breach, allow at most one
reduce-only one-rung de-risk action.

Result:

`DEVELOPMENT_MECHANISM_SUPPORT = FAIL`

The mechanism did reduce disaster losses and residual disaster inventory, but it
removed too much profitable winner edge:

- disaster loss saved: about `60.9191 USD`;
- winner damage: about `63.9375 USD`;
- winner damage ratio: about `1.0495`;
- 2 baseline winners converted to losers;
- candidate total PnL was worse than baseline.

This candidate was rejected without tuning de-risk size, distance, repeat count,
or related parameters.

### 2.3 `BTC_B0_D20D5_CONFLICT_GATE_V1`

Frozen change: when ordinary B0 admission is true, skip that weekly Grid
deployment if the authoritative BTC D20/D5 trend signal is `long` or `short`.

Phase A window:

`2020-01-01T00:00:00Z -> 2023-01-01T00:00:00Z`

Result:

`PHASE_A_MECHANISM_SUPPORT = FAIL`

All 33 actual B0 deployment timestamps had authoritative D20/D5 signal `hold`.
Therefore the gate skipped zero episodes and candidate economics were exactly the
same as baseline. Phase B was correctly not run.

Interpretation: the pre-2023 BTC Grid disasters were not caused by B0 deploying
while an already-established D20/D5 breakout signal was active. Directionality
likely developed after admission, or remained below the D20/D5 breakout
threshold at admission.

### 2.4 BTC Grid research status

The three bounded B0 modification lines above are rejected. The current restored
B0 remains the baseline. Further patching of the same pre-2023 losers is paused;
new rules should not be manufactured from repeated inspection of those episode
outcomes.

## 3. BTC Trend research

### 3.1 Benchmark parity recovery

Before new trend-family testing, the external historical adapter failed parity
against authoritative `live_trading.signals.trend_signals`.

The root cause was in the external research adapter: it omitted the authoritative
`len(d) < 205` minimum-history guard. Production semantics were not changed.

After the external-harness correction:

- 73 sampled timestamps were checked;
- input, D20, D5, MA200, ATR, entry, and exit parity mismatches were zero;
- signal parity passed;
- execution parity passed;
- future-data violations were zero.

The corrected external harness may be reused while the authoritative trend
implementation and data-adapter identity remain unchanged, with only a minimal
parity smoke check required by the research task.

### 3.2 Donchian same-family rolling walk-forward

A predeclared 12-candidate Donchian family varied entry lookback `{20,40,60}`, exit
lookback `{5,10}`, and MA200 `{ON,OFF}` under rolling train-only selection.

Evidence class:

`DEVELOPMENT_REUSE_WALKFORWARD`

Stitched result:

- Donchian return: `10.1579%`;
- Donchian MDD: `-9.9435%`;
- Donchian PF: `1.7224`;
- current D20/D5 return: `13.0914%`;
- current D20/D5 MDD: `-8.0891%`;
- current D20/D5 PF: `1.7854`;
- top-1 trade / total-net concentration: `61.70%`.

Decision:

`NO_CLEAR_IMPROVEMENT`

This experiment is best interpreted as same-family D20/D5/Donchian retuning, not
as an independent trend family. Current D20/D5 remains the baseline.

### 3.3 Time-series momentum rolling walk-forward

A genuinely different trend family used lagged cumulative-return sign with
lookback `{21,63,126}` and MA200 `{OFF,ON}` under the same rolling train-only
selection discipline.

Evidence class:

`DEVELOPMENT_REUSE_WALKFORWARD`

Stitched result:

- TSMOM return: `10.2840%`;
- TSMOM MDD: `-17.0371%`;
- TSMOM PF: `1.3837`;
- current D20/D5 return: `13.0914%`;
- current D20/D5 MDD: `-8.0891%`;
- current D20/D5 PF: `1.7854`;
- top-1 trade / total-net concentration: `192.74%`;
- long PnL positive, short PnL materially negative.

Decision:

`NO_CLEAR_IMPROVEMENT`

The current D20/D5 baseline remains preferred. Further BTC trend-family mining on
the same reused history is paused rather than continuing to cycle through new
families after observing failures.

## 4. SOL Trend long-only candidate

Candidate identity:

`cd42d94f9b911ad12b599a1e816eb4f6a1f7afb1`

Single changed variable:

`ALLOW_NEW_SHORT_ENTRY: YES -> NO`

The candidate had previously improved the reused 2023-2026 integrated development
replay, which motivated a frozen cross-window test rather than production
adoption.

Pre-2023 robustness window became effective from `2021-04-07` after causal
warmup and ran through `2023-01-01`.

Evidence class:

`DEVELOPMENT_REUSE_CROSS_WINDOW_ROBUSTNESS`

Result:

- bilateral baseline return: `17.2324%`;
- long-only candidate return: `10.9451%`;
- baseline MDD: `-11.0056%`;
- candidate MDD: `-10.8054%`;
- baseline short PnL: `+25.1492 USD`;
- short trades: 6, with 5 winners and 1 loser;
- short PF: `6.5563`;
- candidate long PnL was identical to baseline long PnL;
- the candidate lost exactly the profitable early-window short contribution.

Decision:

`CROSS_WINDOW_ROBUSTNESS = FAIL`

Status change:

`SOL_LONG_ONLY_RESEARCH_CANDIDATE -> REJECTED_RESEARCH_CANDIDATE`

The 2023-2026 short underperformance is therefore not sufficient evidence for a
permanent long-only rule. Current bilateral SOL D20/D5 remains the baseline.

## 5. Aggregate lesson from recent single-leg research

Recent bounded tests repeatedly found genuine local weaknesses or regime effects,
but simple descendant rules did not improve the frozen baselines robustly:

- BTC Grid disaster inventory is real, but tested inventory/de-risk fixes either
  worsened the target loss mechanism or sacrificed too much profitable edge;
- a D20/D5 admission-conflict gate did not trigger on the diagnosed BTC Grid
  deployment set;
- BTC Donchian retuning and TSMOM did not outperform the current D20/D5 baseline;
- SOL long-only improved one reused period but failed an earlier cross-window
  test because short was strongly profitable there.

This does not prove the current strategies are globally optimal. It means the
recent predeclared descendants did not earn replacement status.

## 6. Later research

Allocator/preemption economics and subsequent new-alpha research are recorded in
`STRATEGY_RESEARCH_FINDINGS_20260903_ADDENDUM.md`. That addendum is authoritative
for the latest 2026-09-03 research status and current next-research question.
