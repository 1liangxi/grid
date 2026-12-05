# Strategy Research Findings 2026-09-13 — Where the Grid Actually Loses Money

**Verdict: the BTC grid's loss pool is locatable to a sub-band of its own admitted
`rng72` range.** `0.04-0.05` holds **8 of the 12 BTC disasters** and loses
-153.56 USD, while `0.05-0.06` is the **only sub-band profitable in both target
windows**. The config route to testing this turned out to be inert, so the line
remains **open and untested** (section 6).

This continues the owner's "label range vs trend, then find the commonalities and
differences" direction. The label mining
(`docs/STRATEGY_RESEARCH_FINDINGS_20260913_RANGE_TREND_MINING.md`) established that
the two classes are separated almost entirely by volatility level, with no residual
signal for BTC. This page takes the next step: **if volatility is the axis, where
on that axis does the grid actually lose money?**

---

## 1. Method

Every BTC and ETH grid leg from the two baseline replays was joined to the
volatility level known **at its own decision instant** — not a weekly proxy. For
`rng72` the join uses the **actual value the entry signal produced**, read from the
`grid_start` events. An earlier version of this analysis derived `rng72` from daily
bars; that proxy was discarded because it mis-assigned legs across band boundaries.

## 2. BTC: P&L by the actual `rng72` of the entry signal

| rng72 bucket | legs | total USD | mean % | disasters | 2020-2022 | 2023-2026 | sign |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `0.03-0.04` | 25 | +75.75 | +0.426 | 2 | -15.50 | +91.25 | mixed |
| **`0.04-0.05`** | **31** | **-153.56** | **-1.689** | **8** | **-215.84** | +62.28 | mixed |
| **`0.05-0.06`** | **29** | **+180.10** | **+1.438** | 2 | **+80.66** | **+99.45** | **CONSISTENT** |
| `<0.03` / `>0.06` | 1 / 0 | +21.59 / 0 | — | 0 / 0 | 0 | +21.59 | — |

- **All 86 legs fell inside the configured band `[0.03, 0.06]`; zero outside.** The
  band is enforced as designed — the question is its internal structure.
- **8 of the 12 BTC disasters are in `0.04-0.05`.**
- **`0.05-0.06` is the only sub-band positive in both windows**, with the best mean
  per leg and only 2 disasters in 29 legs.
- In 2020-2022 the picture is stark: `0.04-0.05` lost **-215.84** (7 disasters)
  while `0.05-0.06` made **+80.66** (1 disaster). That window's entire BTC loss pool
  sits in one sub-band.

## 3. Multi-feature volatility quintiles (BTC and ETH)

Pooling both windows and bucketing by a rank-composite of the volatility family
(`vol5/10/20/60`, `atr_pct`, `rng3/5/7/10/14/20`):

| coin | quintile | legs | total | mean % | disasters | decision-time percentile |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| BTC | 2 | 17 | **+69.11** | +0.748 | **0** | 0.30-0.40 |
| BTC | 0, 4 | 35 | -18.98 | -0.6 / -0.04 | 7 | 0.09-0.18, 0.50-0.70 |
| ETH | 2, 3 | 27 | **+199.77** | +1.190 / **+1.775** | **0** | 0.61-0.82 |
| ETH | 0, 1, 4 | 42 | **-87.27** | +0.113 / -0.105 / -0.698 | 5 | 0.01-0.41, 0.41-0.58, 0.84-0.99 |

ETH's middle band earns **+199.77 from 27 legs with zero disasters** while the rest
loses -87.27 from 42 legs. Its **top quintile (0.84-0.99) is negative in both
windows** (-38.41 and -12.86) and holds 3 of the 5 ETH disasters.

A slow-volatility version (expanding percentile of a 90-day measure, so it uses only
past information) reproduces the ETH result more cleanly, because the expanding
percentile stops firing on its own once the high-volatility era passes:

| ETH | 2020-2022 | 2023-2026 | disasters |
| --- | ---: | ---: | ---: |
| actual | +0.60 | +111.90 | 5 |
| suppress top slow-vol tercile | **+76.90** | **+111.90** (unchanged) | **2** |

For BTC the same slow-volatility measure does **not** work: every tercile lost in
2020-2022 (low -71.07, mid -56.07, high -23.55) while the same low tercile made
+157.94 in 2023-2026. Suppressing the worst BTC tercile moves 2020-2022 only from
-150.69 to -127.14. **Slow volatility does not explain BTC's bad window.**

## 4. What this does and does not establish

- It **does** establish that the loss pools are **locatable on the volatility axis**,
  which the earlier label mining implied but did not show.
- It **does not** establish that any boundary is optimal or stable: the buckets were
  chosen on this same history, over 4 buckets x 2 windows, so one "consistent" cell
  has a non-trivial chance of being chance. `0.05-0.06` rests on 29 legs.
- It is `DEVELOPMENT_REUSE` throughout; no virgin holdout remains in `2020-01..2026-08`.
- ETH's apparent edge needs more positives before it can be trusted (21 range weeks
  in 397; 7 in-band positives in the residual test).

## 5. A parameter-free reformulation of the gate FAILS

The ETH result in section 3 needed an *expanding percentile* of a slow volatility
measure, which requires a long history and a threshold. A cheaper, parameter-free
proxy was therefore tested: the volatility-expansion ratio `short-window vol /
long-window vol`, where "expanding regime" is `ratio > 1` by definition and no
threshold is fitted.

| ratio | coin | legs | total USD | disasters | AUC vs "leg lost money" |
| --- | --- | ---: | ---: | ---: | ---: |
| `r30_180 > 1` | ETH | 27 | **+139.62** | 2 | **0.571** |
| `r30_180 <= 1` | ETH | 42 | -27.12 | 3 | — |
| `r30_180 > 1` | BTC | 24 | **+196.81** | 2 | **0.473** |
| `r30_180 <= 1` | BTC | 62 | -72.93 | 10 | — |

Four ratios were tested (`r10_60`, `r20_120`, `r30_180`, `r60_240`); every AUC
against "this leg lost money" lands in **0.43-0.57** — indistinguishable from noise.
Worse, the naive rule "skip when volatility is expanding" would **remove the
profitable legs**: it drops +139.62 for ETH and +196.81 for BTC. The sign is wrong.

**Consequence:** the ETH slow-volatility result in section 3 is real but **not
cheaply implementable**. It needs `vol90` compared against its own multi-year
expanding history, while the signal path only receives a roughly 208-day window of
1h bars (`fetch_closed_klines` limit 5000). A gate would require carrying
long-horizon state into `eth_signal`, which is a code change with a real design
cost, not the one-line threshold it first appeared to be.

## 6. The experiment this motivated — E4 is VOID, not a result

`E4` was frozen and started to test the section 2 sub-band through
`symbols.BTC.grid.entry.rng72_min`. **That key is inert**: the BTC entry rule is
hardcoded at `signals.py:104`, so every candidate was a guaranteed no-op and the one
completed run reproduced the baseline exactly. E4 is **VOID**, its FREEZE.md carries
a VOID banner, and the section 2 sub-band line **remains open and untested**.
Testing it needs a code change in a worktree. See
`docs/STRATEGY_RESEARCH_FINDINGS_20260913_INERT_CONFIG_KEYS.md`.

The selection rule written for E4 remains the right one for any replacement and is
kept on the record: **a candidate must improve total return in BOTH windows and must
not increase the disaster count in either** — a candidate that improves one window
and worsens the other is rejected regardless of its average.

## 7. Evidence and reversal

Local-only under `.local-evidence/range-mining/`:
`pnl_by_vol.py` (section 3), `pnl_by_rng72.py` (section 2, actual signal values),
`slow_regime.py` (the ETH slow-vol table), `vol_expansion.py` (section 5), plus the
label/feature machinery in `build_label.py`, `mine.py`, `residual.py`.

```bash
python .local-evidence/range-mining/pnl_by_rng72.py
python .local-evidence/range-mining/pnl_by_vol.py
python .local-evidence/range-mining/slow_regime.py
python .local-evidence/range-mining/vol_expansion.py
```
