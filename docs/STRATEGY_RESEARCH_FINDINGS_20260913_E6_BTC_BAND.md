# Strategy Research Findings 2026-09-13/14 — E6: BTC Grid Admission Sub-band (Code Change)

**Verdict: REFUTED by the pre-registered rule — no candidate improves both windows.**
But the experiment produced the sharpest result of this research line: restricting
BTC grid admission to `rng72 ∈ [0.05, 0.06]` turns **2020-2022 from -16.46 % to
+65.08 %** and cuts its drawdown from **-51.03 % to -31.02 %**, while **halving
2023-2026 from +118.35 % to +64.62 %**. The two windows want opposite things from
the same sub-band, and no available feature distinguishes them.

E4 attempted this through config and was VOID (the key is inert). E6 does it through
code, in `.worktrees/e6-btc-band` on branch `research/e6-btc-band`.

---

## 1. Method and verification

`live_trading/signals.py:104` was the entire BTC admission rule as a literal:

```python
deploy = bool(0.03 <= rng72 <= 0.06 and pw_er < 0.45)
```

E6 added a research hook reading `BTC_RNG72_MIN` (default `0.03`). **Verification
before interpreting anything:** the default reproduced the main-repo baseline
**exactly** on both windows — `-16.4645 % / DD -51.0341 % / 334.1422 / 1601 fills`
and `+118.3509 % / DD -14.3152 % / 873.4035 / 2368 fills`. So every candidate delta
below is a real effect of the changed variable, not harness drift.

## 2. Results (real replays, both windows)

| rule | 2020-2022 return | DD | disasters | 2023-2026 return | DD | disasters |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| baseline `0.03` | -16.4645 % | -51.0341 % | 14 | +118.3509 % | -14.3152 % | 6 |
| `rng72_min=0.04` | -16.5989 % | -51.7055 % | 13 | +102.0880 % | -13.5667 % | 5 |
| **`rng72_min=0.05`** | **+65.0825 %** | **-31.0191 %** | **6** | +64.6168 % | -17.8866 % | 5 |

**Frozen-rule verdict: REFUTED.** `rng72_min=0.04` is worse on both windows;
`rng72_min=0.05` improves 2020-2022 by **+81.55 pp** and worsens 2023-2026 by
**-53.73 pp**. Neither improves both, so neither can be selected.

Note also the **near-identical outcome** under `0.05`: +65.08 % and +64.62 %. The
rule removes the regime divergence almost completely.

## 3. Why the two windows disagree — the mechanism

Per-bucket leg P&L, joined to the actual `rng72` each entry signal produced:

| rng72 bucket | legs | total | 2020-2022 | 2023-2026 |
| --- | ---: | ---: | ---: | ---: |
| `0.03-0.04` | 25 | +75.75 | -15.50 | +91.25 |
| **`0.04-0.05`** | 31 | **-153.56** | **-215.84** | +62.28 |
| `0.05-0.06` | 29 | +180.10 | +80.66 | +99.45 |

**The `0.03-0.05` region is simultaneously the source of 2023-2026's excess return
and of 2020-2022's disaster.** Every bucket is profitable in 2023-2026; in
2020-2022 only `0.05-0.06` is. A floor at `0.05` therefore keeps the one sub-band
that works in both eras and discards everything else — which is why it equalises the
windows and why it cannot also preserve the 2023-2026 total.

## 4. The conditioning question was tested and answered: nothing separates the eras

If a rule could tell "0.04-0.05 in 2020-2022" (catastrophic) from "0.04-0.05 in
2023-2026" (profitable), the trade-off would dissolve. The admission rule's second
clause, `pw_er < 0.45`, was tested for exactly that:

| window | in-band legs (`0.03-0.05`) | total | mean `pw_er` | p25 / p75 |
| --- | ---: | ---: | ---: | --- |
| 2020-2022 | 19 | **-231.34** | 0.2104 | 0.080 / 0.318 |
| 2023-2026 | 38 | **+175.12** | 0.1821 | 0.099 / 0.312 |

**The distributions are nearly identical**, the AUC of `pw_er` against "this leg lost
money" inside the band is **0.5664**, and after removing the window mean it is
**0.5281** — noise. Combined with the regime-indicator survey, **no tested feature
separates the two eras**: not the trend detector (mechanically inert — every
pre-2023 deployment saw `hold`), not slow volatility, not the vol-expansion ratio,
not absolute volatility, not `rng72` composition, not `pw_er`.

## 5. What this means for the owner's targets

| target | status |
| --- | --- |
| 2020-2022 non-negative | **exceeded** by `rng72_min=0.05`: **+65.08 %** (from -16.46 %), DD -51.03 % → **-31.02 %** |
| 2023-2026 >= +200 % | **not reachable by this rule**, and not by any cost route either: the zero-cost ceiling on that window is **+139.81 %** |
| 2023-2026 at 10-15 % DD | baseline already sits at 14.32 %; `0.05` makes it **worse** at 17.89 % |

There is now a **measured frontier** rather than a single number:

- **full band** `0.03-0.06`: 2020-2022 -16.46 % / DD -51.03 %; 2023-2026 +118.35 % / DD -14.32 %
- **restricted** `0.05-0.06`: 2020-2022 **+65.08 % / DD -31.02 %**; 2023-2026 +64.62 % / DD -17.89 %

Neither dominates. The owner chooses between a high-variance strategy that is
excellent in the recent era and catastrophic in the earlier one, and a consistent
one that is roughly +65 % in both.

## 6. Honest limits

- `DEVELOPMENT_REUSE` throughout. The sub-band was identified on this same history
  over 3 buckets x 2 windows, so multiplicity is real: the `0.05-0.06` cell being
  "the good one" has a non-trivial chance of being partly chance.
- `0.05-0.06` rests on 29 legs across both windows.
- The E7 follow-up (exclude only `0.04-0.05`, keep both tails) is pre-registered and
  running; it is the better-motivated variant because `0.03-0.04` is positive in
  **both** windows and a floor discards it unnecessarily.
- This is a mock-execution replay; no promotion claim, and `research_selection
  promotion-eligible` was not run.

## 7. Evidence and reversal

Worktree `.worktrees/e6-btc-band` (branch `research/e6-btc-band`) modifies only
`live_trading/signals.py`, adding an env-gated research hook whose defaults are
exactly the original constants.

`.local-evidence/strategy-research/E6-btc-band/`: `FREEZE.md`, `analyze.py`,
`pw_er_check.py`, and `verify-A/`, `verify-B/`, `A-rng04/`, `B-rng04/`, `A-rng05/`,
`B-rng05/` each holding `report.json`.

```bash
cd .worktrees/e6-btc-band
BTC_RNG72_MIN=0.05 python -m live_trading.replay_engine --start 2020-01-01 \
  --end 2023-01-01 --execution-profile legacy_mock_compatible \
  --market-db data/market.db --dataset-cache-dir output/dataset_cache \
  --report-path <out>/report.json
python .local-evidence/strategy-research/E6-btc-band/analyze.py
```
