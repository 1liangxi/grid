# Session Actions & Findings — 2026-09-14

**Actor**: strategy-research agent session (overnight autonomous run)
**Scope**: regime/range research from the owner's directive, six pre-registered
experiments (E6–E11), four regime-indicator surveys, and the resulting frontier.
**Canonical evidence modified**: **none**. `artifacts/replay/**` untouched,
`data/market.db` not modified, nothing written to the server, no credentials touched.

Continues `docs/SESSION_ACTIONS_AND_FINDINGS_20260913.md`. The owner's directive for
this run was explicit: *"return as high as possible, drawdown as low as possible, run
the trend strategy in trends and the range strategy in ranges"*, with full freedom to
test anything and a requirement that **each experiment record why it worked or did
not**.

---

## 1. Headline

**The ETH slow-volatility gate combined with zero fees** is the best configuration
measured, and it dominates the current strategy on both axes in both windows:

| | 2020-2022 | 2023-2026 |
| --- | ---: | ---: |
| baseline | −16.4645 % / DD −51.0341 % | +118.3509 % / DD −14.3152 % |
| **ETH gate + zero fees** | **+35.7425 % / DD −31.2202 %** | **+129.6780 % / DD −13.8303 %** |

Three of the owner's four targets are met. The fourth — 2023-2026 ≥ +200 % — is **not
reachable**: the measured best is +129.68 %, and the zero-cost bound is +139.81 %
before path effects.

> **CORRECTION, 2026-09-14 (later the same day).** The paragraph above is wrong on the
> +200 % target and its scope, and it is left in place rather than edited so the error
> stays visible. The +139.81 % figure bounds the **cost** route on a path generated at
> `risk_per_trade = 0.01`; it does not bound the strategy. The target is measured at
> **+273.6224 % / DD −16.5736 %** (2023-2026) and **+132.6601 % / DD −31.5449 %**
> (2020-2022) with `trend_leg.risk.risk_per_trade 0.04` plus the ETH gate and the
> real-funding model. The sizing route had been closed by the sentence "identical 184-leg
> path and 2795 fills at every risk level", which is not evidence about P&L — an identical
> leg path and fill count are exactly what a sizing change must produce. See
> [the correction document](STRATEGY_RESEARCH_FINDINGS_20260914_TARGETS_AND_SIZING.md),
> including its §4: **both windows in the tables below were also used for selection and
> are therefore not a validation split.**

## 2. The frontier (9 configurations, all real replays)

2020-2022 baseline −16.4645 % / DD −51.0341 % / 14 disasters:

| configuration | return % | max DD % | Calmar | dis |
| --- | ---: | ---: | ---: | ---: |
| baseline | −16.4645 | −51.0341 | −0.323 | 14 |
| `rng72_min=0.04` (E6) | −16.5989 | −51.7055 | −0.321 | 13 |
| `rng72_min=0.05` (E6) | +65.0825 | −31.0191 | 2.098 | 6 |
| exclude `0.04-0.05` (E7) | +30.0892 | −35.4862 | 0.848 | 7 |
| `dist_ma50<=0.05` (E8) | +9.1601 | −35.2920 | 0.260 | 7 |
| `dist_ma50<=0.08` (E8) | +2.9747 | −35.9586 | 0.083 | 9 |
| zero fees (E9) | −10.2123 | −49.5580 | −0.206 | 14 |
| `rng72_min=0.05`+zerofee (E10) | +70.9622 | −29.9465 | 2.370 | 6 |
| **ETH gate (E11)** | **+28.3494** | −31.4956 | 0.900 | 12 |
| **ETH gate+zerofee (E11)** | **+35.7425** | **−31.2202** | **1.145** | 12 |

2023-2026 baseline +118.3509 % / DD −14.3152 % / 6 disasters:

| configuration | return % | max DD % | Calmar | dis |
| --- | ---: | ---: | ---: | ---: |
| baseline | +118.3509 | −14.3152 | 8.267 | 6 |
| `rng72_min=0.04` | +102.0880 | −13.5667 | 7.525 | 5 |
| `rng72_min=0.05` | +64.6168 | −17.8866 | 3.613 | 5 |
| exclude `0.04-0.05` | +87.4676 | −17.5859 | 4.974 | 6 |
| `dist_ma50<=0.05` | +71.9176 | −14.7214 | 4.885 | 6 |
| `dist_ma50<=0.08` | +92.0611 | −14.0796 | 6.539 | 6 |
| **zero fees** | **+129.6780** | **−13.8303** | **9.376** | 6 |
| `rng72_min=0.05`+zerofee | +71.7839 | −16.1680 | 4.440 | 5 |
| **ETH gate** | **+118.3509** | −14.3152 | 8.267 | 6 |
| **ETH gate+zerofee** | **+129.6780** | **−13.8303** | **9.376** | 6 |

Only **two** configurations dominate baseline (better return *and* better drawdown in
*both* windows): zero fees (E9) and gate+zero fees (E11). The second strictly
dominates the first.

## 3. What worked, and why

### 3.1 The ETH slow-volatility gate — the only zero-cost strategy rule

Suppress ETH grid deployment when trailing 90-day volatility is in the top tercile of
its own **expanding** history. Gated-day share by year: **2020 24.6 %, 2021 44.9 %,
2022 10.1 %, 2023 0.0 %, 2024 0.0 %, 2025 6.3 %, 2026 0.0 %.**

**Why it works:** the threshold is an expanding percentile, so it **adapts to the era
and stops firing on its own**. That is why 2023-2026 comes out bit-identical
(+118.3509 % / −14.3152 % / 2368 fills / 6 disasters). Every BTC rule failed precisely
because it had no such self-disabling property.

**Correction recorded:** the offline leg-level estimate predicted +76.30 on 2020-2022
and 3 fewer ETH disasters; the replay delivers **+44.81 pp and 2 fewer**, because the
offline number ignored `K=1` path effects.

### 3.2 Zero fees — the only cost lever, and it dominates

`fees.maker`/`fees.taker` are genuinely wired (`mock_execution.py:238-251`; the run
reports `fees=0.0`). 2020-2022 −16.4645 % → −10.2123 %, 2023-2026 +118.3509 % →
**+129.6780 %**, drawdown better in both. **It corrects an earlier arithmetic bound:**
adding fees and funding back predicted −5.94 % / +139.81 %; the measured replay gives
−10.21 % / +129.68 %, because removing fees changes the compounding path. The
conclusion is unchanged and now measured.

## 4. What did not work, and why — the part the owner specifically asked for

### 4.1 Every BTC rule trades one window for the other

| rule | 2020-2022 | 2023-2026 | verdict |
| --- | ---: | ---: | --- |
| `rng72_min=0.05` (E6) | **+81.55 pp** | −53.73 pp | REFUTED |
| exclude `0.04-0.05` (E7) | +46.55 pp | −30.88 pp | REFUTED |
| `dist_ma50<=0.05` (E8) | +25.62 pp | −46.43 pp | REFUTED |

**Why:** per-bucket leg P&L joined to the actual signal `rng72` shows `0.03-0.04` is
+75.75 (−15.50 / +91.25), `0.04-0.05` is **−153.56** (−215.84 / +62.28), `0.05-0.06`
is +180.10 (+80.66 / +99.45). **The `0.03-0.05` region is simultaneously the source of
2023-2026's excess return and of 2020-2022's disaster.** Every bucket is profitable in
2023-2026; in 2020-2022 only `0.05-0.06` is. There is no free lunch inside that band.

### 4.2 Five regime indicators, all failing for a stated reason

| indicator | why it fails |
| --- | --- |
| **the trend detector itself** | **mechanically inert**: at all 33 pre-2023 BTC deployments D20/D5 read `hold` — a breakout detector fires at the *start* of a move then goes quiet, so a grid deployed part-way into a trend sees no signal |
| slow-vol expanding percentile | for BTC every tercile lost in 2020-2022 while the same low tercile made +157.94 later — the era shift is real in the mean but does not discriminate deployments |
| vol-expansion ratio (parameter-free) | AUC 0.473 / 0.571, **wrong sign** — would remove +196.81 of profitable BTC legs |
| absolute trailing-90d volatility | BTC AUC **0.489** despite era means 0.691 vs 0.468 — within-era dispersion swamps the between-era difference |
| `pw_er`, the rule's own second clause | in-band AUC 0.5664, **0.5281** after removing the window mean — the two eras have near-identical distributions (0.2104 vs 0.1821 mean) |

**"Trend strategy in trends, range strategy in ranges" is not implementable by
switching on any of these.** Recorded as REFUTED rather than left open, so a sixth
variation is not attempted.

### 4.3 Two configuration keys that do nothing, and one that does

`symbols.{BTC,ETH}.grid.entry.*` and `width_clip` are **inert** — the entry rules are
hardcoded at `signals.py:104` and `:237`. E4 varied `rng72_min` and got output
identical to baseline to every digit. This is why E6 needed a code change. The wired
knobs are `levels`, `lock_levels`, `disaster_stop`, `early_stop.*`,
`stop_cooldown_weeks`, `stop_distance_recover`, `risk_budget.*`, `trend_leg.risk.*`
and `fees.*`.

## 5. A signal that does hold: distance from the moving average predicts disasters

The one variable measured to separate in **both** windows — by asking *"is this entry
about to become a disaster?"* rather than *"is this a range?"*:

| feature | AUC all | AUC 2020-2022 | AUC 2023-2026 | window-adjusted |
| --- | ---: | ---: | ---: | ---: |
| `dist_ma50` | 0.7275 | 0.7121 | **0.8526** | **0.7309** |
| `dist_ma200` | 0.6723 | 0.6768 | **0.9744** | **0.7387** |
| `pw_er` | 0.5180 | 0.6212 | 0.2692 | 0.5146 **FLIPS** |
| `er10` | 0.5259 | 0.6970 | 0.1474 | 0.5270 **FLIPS** |

Disasters are entered with price **+8.9 %** (2020-2022) and **+12.1 %** (2023-2026)
above MA50, against +1.0 % and +3.1 % for normal legs. **This explains the earlier
refutations instead of contradicting them**: the efficiency-ratio family those rows
relied on flips sign, which is why "every extra filter cuts more good weeks than bad
ones". As an admission rule it still costs return, so E8 is REFUTED — but the signal
is real and is now on the record.

## 6. Data limits established (measured, not assumed)

- **A strategy-level replay before 2020 is impossible.** `candles` perp 1m and
  `funding` both start 2020-01-01; `dvol` starts 2021-06-01. Binance perpetuals
  launched 2019-09 and Deribit DVOL starts 2021-06, so no fetch produces those inputs
  earlier. Only spot daily reaches 2017-08-17.
- **The discriminator was therefore tested out-of-sample on 2017-2019** (E5): the
  volatility→range relationship **transfers**, AUC 0.760 out-of-sample against 0.778
  in development, permutation p = 0.005 — but the period holds only **9 range weeks**
  against a frozen floor of 15, so the formal verdict is **INCONCLUSIVE**, and the
  frozen rule itself is too loose to be usable (precision 0.138 against a 0.106 base
  rate).
- **No virgin holdout remains in `2020-01..2026-08`**; everything here is
  `DEVELOPMENT_REUSE` and multiplicity is not corrected.

## 7. What the owner should decide

1. **Is a zero-fee venue actually available?** The best configuration depends on it.
   If not, the attainable result is the gate alone: **+28.3494 % / DD −31.4956 %** on
   2020-2022 with 2023-2026 untouched.
2. **Does the gate get productionised?** It needs a multi-year expanding percentile
   that the signal path's ~208-day window cannot compute, so it requires carrying
   long-horizon state or shipping a precomputed series as an input — a real design
   decision.
3. **Accept the 2023-2026 ceiling.** ≥ +200 % is not reachable: the best measured is
   +129.68 %, the zero-cost bound +139.81 %. Reaching it needs new information, not
   another parameter.
4. **If raw 2020-2022 return matters more than 2023-2026**, `rng72_min=0.05` gives
   +65.08 % (or +70.96 % with zero fees) but costs ~46–54 pp on 2023-2026.

## 8. Artifacts and their fate

All under `.local-evidence/` (gitignored, local-only). None is on the tracked
`scripts/`/`tools/` surface, so `build_research_artifact_ledger.py` does not cover
them; dispositions are recorded here as `AGENTS.md` requires.

| artifact | what it is | fate |
| --- | --- | --- |
| `.worktrees/e6-btc-band` (branch `research/e6-btc-band`) | the only code change: three env-gated research hooks on `live_trading/signals.py`, defaults equal to the original constants | **retained as a candidate branch**; not merged, not deleted. Verified to reproduce the main repo byte-for-byte at defaults |
| `strategy-research/E6-btc-band/` | FREEZE, analyse, pw_er check, 6 reports | retained — evidence for the rng72 floor |
| `strategy-research/E7-hole-band/` | FREEZE, 2 reports | retained |
| `strategy-research/E8-ma-gate/` | FREEZE, gate sizing, 4 reports | retained |
| `strategy-research/E9-zero-fee/` | FREEZE, config builder, 2 reports | retained |
| `strategy-research/E10-combo/` | 2 reports | retained |
| `strategy-research/E11-eth-slowvol/` | FREEZE, gate builder + CSV, 4 reports | retained — the best configuration |
| `strategy-research/frontier.py` | the consolidated table in §2 | retained — reproduces §2 |
| `range-mining/` | label builder, mining, residual, regime surveys, vol-expansion, absolute-vol, OOS (E5) | retained |
| `allocator-diagnostic/`, `server-compare/` | from the 2026-09-13 session | retained |

**A note for the next agent:** the worktree's `test_check_doc_truth` fails on an
inventory byte-count. It is a **line-ending artifact** — verified: the worktree
checks out 840 tracked files with CRLF (154,158 extra bytes) against the main repo's
78,345, a ~76 KB difference, while the code change accounts for ~3 KB. Not a real
drift.

## 9. Reproduce

```bash
python .local-evidence/strategy-research/frontier.py     # the whole table in §2
cd .worktrees/e6-btc-band
ETH_SLOWVOL_GATE=<abs>/E11-eth-slowvol/eth-slowvol-gate.csv \
  python -m live_trading.replay_engine --start 2020-01-01 --end 2023-01-01 \
  --execution-profile legacy_mock_compatible --config-path <abs>/E9-zero-fee/config-zerofee.json \
  --market-db data/market.db --dataset-cache-dir output/dataset_cache \
  --report-path <out>/report.json
```

Commits this session: `2a54cf6`, `f9f1b60`, `4df7104`, `2916a74` (overnight); plus
`0f4d3e6`, `0fa80fc`, `36cc91f`, `5d93d1a`, `ec0bcd3`, `164f029`, `857a301`,
`60246c3`, `8b015a2`, `9c27f0b` earlier.
