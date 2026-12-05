# Cross-Sectional Momentum Research — 2026-09-03

This note records the bounded BTC/ETH/SOL cross-sectional momentum mechanism diagnostic completed after the integrated portfolio-risk review. It is development research status, not a production strategy specification or adoption record.

## 1. Research task

Task:

`BTC_ETH_SOL_CROSS_SECTIONAL_MOMENTUM_PRE2023_V1`

Evidence class:

`DEVELOPMENT_REUSE_CROSS_SECTIONAL_MOMENTUM_MECHANISM_DIAGNOSTIC`

Universe:

- BTCUSDT;
- ETHUSDT;
- SOLUSDT.

The diagnostic deliberately used no universe search and no parameter sweep. The primary evaluation window was `2021-01-01 -> 2023-01-01`, with 2020 used only as causal warmup where available. No post-2022 outcome was used.

The frozen construction was:

- 63 completed daily-bar momentum lookback;
- Monday `00:05 UTC` decision schedule;
- rank the three assets by prior 63-day return;
- long the top-ranked asset and short the bottom-ranked asset, equal-dollar;
- fixed 7-day hold;
- perpetual funding and taker fees included in shadow economics;
- no early exit, stop, filter, beta weighting, or side exclusion.

Protocol SHA-256:

`0b4d80d056dc4a7935799d4c576bbe640aa1bc820f5461c5d6ca5f4042bb9436`

All reported signal, ranking, entry-price, funding, exit-price, and overlap future-data violations were zero.

## 2. Sample and headline result

Data availability:

- BTC start: `2020-01-01T00:00:00Z`;
- ETH start: `2020-01-01T00:00:00Z`;
- SOL start: `2020-09-14T07:00:00Z`;
- common daily start: `2020-09-15`;
- common daily end: `2022-12-31`;
- formal events: `103`;
- sample sufficiency: `PASS`.

Primary 7-day results:

- median top-minus-bottom spread: `+0.0068413587`;
- mean spread: `+0.0184617083`;
- spread-positive rate: `52.43%`;
- median equal-dollar price-pair return: `+0.0034206793`;
- total price-pair return: `+0.9507779799` normalized return;
- total funding return: `-0.1100058100`;
- total fees: `0.0824000000`;
- median net total return: `+0.0025557043`;
- mean net total return: `+0.0073628366`;
- total net total return: `+0.7583721699`;
- net win rate: `52.43%`.

The aggregate economics were positive, but the hit rate did not meet the frozen `55%` mechanism and net-win gates.

## 3. Time stability

Year breakdown:

- 2021: 52 events, net `+1.0701618186`, median spread `+0.0112562905`, spread-positive rate `51.92%`;
- 2022: 51 events, net `-0.3117896487`, median spread `+0.0037627436`, spread-positive rate `52.94%`.

The frozen protocol required both calendar years to have positive total net return. 2022 therefore independently failed the multi-period support condition.

Quarter totals were positive in five of eight quarters, satisfying that descriptive count, but 2022 contained three consecutive negative quarters:

- 2022Q1: `-0.030154`;
- 2022Q2: `-0.074280`;
- 2022Q3: `-0.220922`;
- 2022Q4: `+0.013065`.

This reinforces that the positive aggregate result was not stable across the full predeclared development surface.

## 4. Rank structure and leg attribution

Rank frequencies did not collapse to one fixed pair:

- BTC: top `28`, middle `29`, bottom `46`;
- ETH: top `31`, middle `56`, bottom `16`;
- SOL: top `44`, middle `18`, bottom `41`.

The cross-section nevertheless was not cleanly monotonic:

- median top-minus-middle return: `+0.0194150267`;
- median middle-minus-bottom return: `-0.0055771011`;
- top beat middle in `57.28%` of events;
- middle beat bottom in only `47.57%`.

Leg attribution also showed that the positive aggregate result was primarily carried by the long-winner leg rather than balanced winner-over-loser persistence:

- long-top price contribution: `+1.7336728822`, positive rate `51.46%`;
- short-bottom contribution: `-0.7828949023`, positive-contribution rate `49.51%`.

Thus the bottom-ranked asset did not reliably continue to underperform. That weakens the intended top-minus-bottom cross-sectional momentum interpretation.

## 5. Frozen decision

The pre-registered decision was:

`CROSS_SECTIONAL_MOMENTUM_SUPPORT = FAIL`

Reasons:

1. spread-positive rate `52.43%` was below the frozen `55%` threshold;
2. net win rate `52.43%` was below the frozen `55%` threshold;
3. 2022 total net result was negative;
4. the ranking structure was not monotonic through the middle asset;
5. the short-bottom leg was negative in aggregate.

The positive full-sample net total is therefore not sufficient to promote an executable candidate.

Status:

`STOP_CROSS_SECTIONAL_MOMENTUM_LINE`

No 2023+ run was performed, no executable candidate was created, and no lookback, weekday, hold duration, side, weighting scheme, universe, or filter was retuned after the result.

## 6. Research implication

This result rejects the specific predeclared three-asset, 63-day, weekly winner-minus-loser continuation mechanism. It does not justify flipping the rule into cross-sectional reversal or retuning the same family on the already-inspected history.

The next alpha search should move to a genuinely different information source rather than reinterpret the positive aggregate return. A price-external candidate family is preferable if the repository already contains sufficiently long causal data.

The repository has an existing ETH exchange-supply history in `data/market.db` (`eth_exchange_supply`), sourced from Coin Metrics and documented as covering 2020 onward. Legacy work found that the supply variables contained some predictive information but did not improve the old ETH Grid framework when used as filters or risk switches. That does not establish a standalone relative-value alpha, so a later bounded task may test one simple on-chain supply-pressure mechanism without parameter search. Any such work remains development reuse because the history has already been inspected in earlier research.

## 7. Production status

No production identity changes:

- BTC Grid: restored B0 baseline;
- ETH Grid: causal C9 baseline;
- BTC/ETH/SOL Trend: bilateral D20/D5 baselines;
- SOL Grid: hard excluded in the authoritative integrated reference;
- allocator: current `K=1`, Grid-over-Trend preemption baseline;
- cross-sectional momentum mechanism: rejected by the frozen diagnostic;
- production strategy: unchanged.
