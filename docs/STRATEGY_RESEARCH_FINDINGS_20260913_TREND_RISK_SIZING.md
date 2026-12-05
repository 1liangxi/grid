# Strategy Research Findings 2026-09-13 — Trend-Leg Risk Sizing (E1)

**Verdict: the targets are hit on return and missed on drawdown, and the
mechanism is risk re-allocation (leverage), not new edge. Do not promote.**

This experiment was run to test one mechanism under
`docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md` §6. The pre-registration
(`FREEZE.md`, written before any candidate ran) fixed the hypothesis, the
single changed variable, the candidate family, the windows and the selection
rule. This page reports the result, including the parts that argue against it.

## 1. What was tested

One config-backed scalar:

| scope | locator | baseline | candidates |
| --- | --- | --- | --- |
| `config` | `trend_leg.risk.risk_per_trade` | `0.01` | `0.02`, `0.03`, `0.04` |

No code change; `live_config.json` untouched; candidates ran against sanitized
copies via `replay_engine --config-path`. Every candidate differed from the
baseline **only** at that one locator (verified by a config diff).

**Mechanism diagnosed first, from data already on disk:** the trend leg traded at
effective leverage 0.051–0.232 (median 0.114) against a `trend_max_effective_leverage`
cap of 2.0 that **never bound** (0 of 47 risk-budget events capped in 2023-2026;
0 of 34 in 2020-2022), while grid legs ran at 1.37–2.92 and *were* capped (6 of
97; 60 of 68). The trend leg was sized ~1/16th of the grid leg.

## 2. Results

### Development window `2020-01-01 → 2024-12-31` (the selection surface)

| candidate | risk | return | max DD | final | fills | Calmar |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| rp01 (baseline) | 0.01 | +39.4635 % | −51.0341 % | 557.8541 | 2795 | 0.773 |
| rp02 | 0.02 | +93.0231 % | −48.4221 % | 772.0922 | 2795 | 1.921 |
| rp03 | 0.03 | +170.7168 % | −42.3929 % | 1082.8671 | 2795 | 4.027 |
| **rp04** | **0.04** | **+277.1346 %** | **−34.0164 %** | 1508.5385 | 2795 | **8.147** |

### The owner's target windows

| window | metric | baseline | rp04 | target | met? |
| --- | --- | ---: | ---: | --- | --- |
| 2020-01→2022-12 | return | −16.4645 % | **+81.4175 %** | non-negative | **yes** |
| 2020-01→2022-12 | max DD | −51.0341 % | −34.0164 % | far below −51 % | partly |
| 2023-01→2026-08 | return | +118.3509 % | **+269.3449 %** | ≥ +200 % | **yes** |
| 2023-01→2026-08 | max DD | −14.3152 % | **−16.4550 %** | 10-15 % | **no** |

Fills are identical in every run (2795 / 1601 / 2368) and the leg path hash is
identical across all four candidates. **Only position size changed.**

## 3. Why this is leverage, not edge

The checks below use reports already on disk; no new replays.

**3.1 The same trades were taken.** All four candidates produced 184 identical
legs on the development window (`leg_path_hash=d76b5d82` for every one). A change
that alters no entry, no exit and no path is a sizing change by construction.

**3.2 The tail risk moved; it did not shrink.**

| window | leg | baseline | rp04 |
| --- | --- | ---: | ---: |
| 2023-2026 | trend contribution | +140.18 | **+742.90** |
| 2023-2026 | trend **own** max drawdown | −14.33 (−3.6 % of initial) | **−81.69 (−20.4 %)** |
| 2023-2026 | trend stop-outs | 8 costing −50.96 | 8 costing **−285.80** |
| 2023-2026 | grid contribution | +333.23 | +334.48 (**unchanged**) |
| 2023-2026 | grid disasters | 6 costing −153.04 | 6 costing −153.04 (**unchanged**) |

The grid side is *literally untouched*. The entire improvement is the trend leg
scaled ~4×, and the trend leg's own drawdown grew from 3.6 % to 20.4 % of initial
equity. The portfolio max DD (−16.46 %) is now essentially the trend leg's own
drawdown. **The strategy did not become safer; the tail moved from the grid to
the trend.**

**3.3 The grid pathology is intact.** Over 2020-2022 the rp04 run still carries
**14 grid disaster stops costing −446.59**, and the window turns positive only
because the trend leg earned +447.00. The pre-2023 bottleneck that
`docs/research_findings_ledger.json` records as `SUPPORTED`
(`btc-grid-pre2023-bottleneck-is-disaster-inventory`) is **not addressed at all**.

**3.4 The winner is the top of the frozen family.** The improvement is monotone
in the multiplier, and rp04 — the largest value in the frozen set — won. That is
the signature of a leverage race: extending the family upward would keep
"improving" until the 2.0× effective-leverage cap binds. A strategy that improves
monotonically with position size is being *sized*, not *improved*.

**3.5 The result is not noise-fit.** In fairness, the gain is spread across years
(2020 +203.7, 2021 +29.5, 2022 +145.6, 2023 +216.0, 2024 +355.8 on total
contribution), not concentrated in one lucky year, and the trend leg is genuinely
counter-cyclical to the grid (2020: trend +56.4 while grid −78.6). That
diversification is real. It is just not large enough to justify calling this an
edge improvement — 2021 remains a losing year (−90.3) under the winner.

## 4. The selection rule was inadequate — recorded, not hidden

The frozen rule was "maximise return subject to development-window max DD ≤ 15 %".
**No candidate met the constraint** (best was −34.02 %), so the fallback clause
selected the smallest drawdown — which, because drawdown falls monotonically as
leverage rises, selected **maximum leverage**. The constraint was supposed to be
the discriminator; instead the fallback degenerated into boundary-seeking.

A better-formed rule for the next cycle must constrain the thing that actually
carries the risk — e.g. the trend leg's *own* standalone drawdown — rather than a
portfolio percentage that a rising equity base flatters.

## 5. Holdout status — consumed

The declared holdout was `2025-01-01 → 2026-08-16`. It was **not** used for
selection (selection used `2020-01-01 → 2024-12-31`). However, the owner's target
window `2023-01→2026-08` spans it, and rp04 has now been evaluated on that
window. **The holdout is therefore spent for rp04** — it is no longer a clean
test for this candidate or any descendant of it. Any further sizing work needs a
different holdout, and 2025-2026 must now be treated as `DEVELOPMENT_REUSE`.

Evidence class for everything on this page: `DEVELOPMENT_REUSE`, except the
holdout run, which is a single post-selection evaluation and, given prior
inspection of 2025-2026 in this repository, is `CROSS_WINDOW_ROBUSTNESS` at best —
never `VERIFIED_HISTORICAL_OOS`.

## 6. What was actually learned

1. **The trend leg is structurally under-sized** relative to the grid: ~0.11×
   effective leverage against a 2.0× cap that never binds, versus 1.8–2.7× for
   grids that are capped constantly. This is a real, measured mis-allocation and
   it is the lever the ledger itself pointed at
   (`can-dropping-the-entry-model-open-every-session-continuous-vol-targeting`:
   vol targeting *"at most belongs in portfolio-level risk management"*).
2. **Re-allocating risk raises return a great deal and lowers the portfolio
   drawdown percentage** — but largely by growing the equity base, and it
   *increases* the trend leg's own tail.
3. **Sizing cannot fix the grid disaster tail.** Nothing here touches it.
4. **`risk_per_trade` is a config-backed scalar the canonical runner can bind**,
   so this line is cheap to experiment on — which is also why it is easy to
   over-search. Multiplicity must be counted.

## 7. Recommended next step (a NEW, separately frozen cycle)

Do not extend the E1 family. A new pre-registration should:

- change **two declared variables** (`RISK_REBALANCE`), not one: reduce the grid
  stress cap while raising trend risk, so the grid tail shrinks as the trend
  allocation grows;
- constrain on the **trend leg's own standalone drawdown** and the grid disaster
  total, not on a portfolio percentage;
- hold back a window that has **not** been consumed — 2025-2026 no longer
  qualifies for rp04 descendants;
- keep the family frozen and count it.

The pre-2023 grid disaster inventory remains the single largest identified loss
pool (−446.59 over 2020-2022 at rp04) and no sizing change addresses it.

## 8. Reversal / rerun

Local-only evidence under `.local-evidence/strategy-research/E1-trend-risk/`:
`FREEZE.md` (pre-registration), `build_configs.py` (config family + one-diff
proof), `analyze.py` (frozen rule), `robustness.py` and `tailcheck.py` (the
overfitting checks above), `dev-rp0*/report.json` and `target-*/report.json`.

```bash
python -m live_trading.replay_engine --start <START> --end <END> \
  --execution-profile legacy_mock_compatible \
  --config-path .local-evidence/strategy-research/E1-trend-risk/config-rp04.json \
  --market-db data/market.db --dataset-cache-dir output/baseline-cache-canonical \
  --report-path <out>/report.json
```
