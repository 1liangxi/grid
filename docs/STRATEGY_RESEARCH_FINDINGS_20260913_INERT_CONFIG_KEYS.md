# Strategy Research Findings 2026-09-13 — The Entry-Threshold Config Keys Are Inert

**Verdict: `symbols.{BTC,ETH}.grid.entry.*` and `width_clip` are decorative. The
entry rules are hardcoded in `live_trading/signals.py`, so any experiment that
varies those keys through the config is a guaranteed no-op.** This was found by
running one: E4 varied `rng72_min` and produced output identical to the baseline
to every recorded digit.

This is a correction to a surface the repository presents as tunable, and it
invalidates one of this session's own experiments. It is recorded because the
failure mode is silent — the experiment returns a plausible-looking baseline, not
an error.

---

## 1. How it surfaced

E4 (`E4-btc-band/FREEZE.md`) froze one variable,
`symbols.BTC.grid.entry.rng72_min`, `0.03 → {0.04, 0.05}`, chosen from a measured
sub-band structure (§4 of `GRID_LOSS_REGIONS`). The first run completed:

| run | legs | BTC grid legs | fills | return |
| --- | ---: | ---: | ---: | ---: |
| baseline `2020-01-01..2022-12-31` | 102 | 31 | 1601 | −16.4645 % |
| E4 `rng72_min=0.04`, same window | 102 | 31 | 1601 | −16.4645 % |

Set difference of leg start timestamps: **0 in both directions.** The config change
had no effect whatsoever.

## 2. The wiring map (measured, not inferred)

References to each key across `live_trading/*.py`:

| key | references | status |
| --- | ---: | --- |
| `rng72_min`, `rng72_max`, `prior_week_er_max` (BTC entry) | **0** | **inert** |
| `n_cross_q_min`, `ch_slope_q_max`, `pos10_max` (ETH entry) | **0** | **inert** |
| `width_clip` | **0** | **inert** |
| `levels` | 53 | live |
| `disaster_stop` | 20 | live |
| `early_stop.*` (`min_hours`, `range_mult`, `er_max`) | 14 / 9 / 9 / 8 | live |
| `lock_levels` | 13 | live |
| `stop_cooldown_weeks`, `stop_distance_recover` | 1 each | live |

A whole-repository scan (excluding the fetched server copy and `.venv`) finds the
six entry keys referenced by **zero files**. The rules are literal constants:

```python
# live_trading/signals.py:104  (BTC)
deploy = bool(0.03 <= rng72 <= 0.06 and pw_er < 0.45)

# live_trading/signals.py:237  (ETH)
semantic_deploy = bool(n_cross_q >= 0.6 and ch_slope_q <= 0.4 and pos10 <= 0.90)
```

The engine reads per-symbol config only for `grid.levels`, `grid.lock_levels`,
`grid.disaster_stop`, `grid.early_stop.*`, `grid.stop_cooldown_weeks` and
`grid.stop_distance_recover` (`engine.py:414-530`). It never reads `grid.entry`.

## 3. Consequences

1. **E4 is VOID, not REFUTED.** The candidate never differed from the baseline, so
   the experiment tested nothing. Its FREEZE.md is annotated accordingly and the
   line stays open. This is *not* evidence about the `rng72` sub-band.
2. **No BTC or ETH entry-threshold experiment can be run through the config.** The
   canonical experiment runner can mechanically *bind* such a locator — the
   `changed_variable` validation compares sanitized config values and will pass —
   but the value never reaches the decision logic. A "COMPLETED" manifest on such
   a locator would be valid by contract and meaningless in substance.
3. **The safe knobs are known.** Only `levels`, `lock_levels`, `disaster_stop`,
   `early_stop.*`, `stop_cooldown_weeks`, `stop_distance_recover`,
   `risk_budget.grid_max_stress_loss_pct`, `risk_budget.trend_max_effective_leverage`
   and `trend_leg.risk.*` are wired. `trend_leg.risk.risk_per_trade` was verified
   live in E1 (the four candidates produced four different results, so that key
   does bind).

## 4. What this does and does not establish

- It **does** establish that the config misrepresents these entry rules as tunable,
  and that a config-based test of them silently returns the baseline.
- It does **not** claim `docs/CURRENT_STRATEGY_SPEC.md` is wrong: §2 states the
  entry *semantics* correctly (`0.03 <= rng72 <= 0.06`, `pw_er < 0.45`) and says no
  BTC threshold/level optimization is in scope. What the spec does not say, and
  what the config implies otherwise, is that the values are code constants.
- It does **not** establish whether earlier ledger rows relied on these keys.
  Checking that means reading each row's source document; it is flagged as open
  rather than asserted, and it is the reason this page exists as a caution.

## 5. Effect on the running research line

The `rng72` sub-band finding (`GRID_LOSS_REGIONS` §2: `0.04-0.05` holds 8 of 12
BTC disasters and −153.56 USD; `0.05-0.06` is the only sub-band positive in both
windows) is **untested**, not refuted. Testing it requires a code change in a
worktree — changing the constants at `signals.py:104` — which is the next step.
The same applies to the ETH slow-volatility regime filter, which has no config
surface at all.

## 6. Evidence and reversal

`.local-evidence/strategy-research/E4-btc-band/` (FREEZE.md annotated VOID,
`build_configs.py`, `A-2020-2022-rng04/report.json`) and the baseline report under
`.local-evidence/server-compare/runs/local-HEAD-A-2020-2022/`.

```bash
python .local-evidence/strategy-research/E4-btc-band/build_configs.py
# then compare legs/fills between the two reports; they are identical
```
