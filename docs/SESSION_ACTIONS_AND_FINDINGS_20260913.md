# Session Actions & Findings — 2026-09-13

**Actor**: strategy-research agent session
**Scope**: deployed-server code comparison, D9 provenance; three pre-registered
strategy experiments (E1 sizing, E2 grid stress cap, E3 selective preemption); a
signal census; cost/edge bounding; per-coin ablation; one leaked screening
conclusion closed.
**Canonical evidence modified**: **none**. `artifacts/replay/**` was not touched,
`data/market.db` was not modified, and nothing was written to the server.

This page is the chronological index of the session. Two companion documents hold
the full write-ups:

- `docs/SERVER_VS_LOCAL_BACKTEST_20260913.md` — server vs `HEAD`, and D9.
- `docs/STRATEGY_RESEARCH_FINDINGS_20260913_TREND_RISK_SIZING.md` — E1.
- `docs/STRATEGY_RESEARCH_FINDINGS_20260913_ALLOCATOR_AND_LIMITS.md` — census, E3, cost bound.

Nine ledger rows were added (91 → 100). **End state: the owner's targets were not
reached, and the session concluded that no remaining lever inside the owner's
constraints can reach them.** That conclusion is recorded rather than worked
around.

---

## 1. Owner constraints that arrived mid-session, and what they changed

| Instruction | Effect |
| --- | --- |
| "Don't use this position-scaling method, that's lazy. You only have 10,000 USD, all data must be based on that." | E1's result was reclassified from improvement to leverage, and E2 was abandoned. All later work is decision-level, not sizing. |
| "What difference does 400 vs 10000 make? It's the return rate we look at — what's the point?" | Correct. Re-basing to 10,000 was measured to be a **no-op** (§10), so it was stopped. The instruction was never about the dollar base; it was "no sizing tricks". |
| "Watch out for overfitting." | Triggered the E1 robustness checks (§3) **against my own result**, which is what demoted it. |

## 2. Deployed server code vs `HEAD`, and D9

Server is **read-only** (D9); inspection only, nothing written. Full detail in the
companion document. Headlines:

- Code-only A/B on byte-identical inputs. 2020-2022: server **+12.6201 %** vs HEAD
  **−16.4645 %**; 2023-2026: server **+89.7472 %** vs HEAD **+118.3509 %**.
  Neither dominates; the largest driver is `SOL_grid` (113 legs / +261.38 deployed
  vs 8 legs / −53.24 in HEAD).
- `DEPLOYED_COMMIT` names `67aabfb`, which **does not exist in the server's own
  repo**, and the running bytes do not match it either. The tree is **dirty**
  against its own `HEAD 3bcf011` on branch `master`, with no remotes.
- **No commit on any local ref contains any server `live_trading/*.py`** — the
  deployed engine cannot be reconstructed from this repository.
- `weekend_grid_bot/{sodex_client,grid,config}.py` are byte-identical to
  `e80c45f`, the first sanitized snapshot: the un-fixed client.
- The server was **trading live** at inspection (`--live --loop`, `dry_run=False`,
  `live_confirm=True`, dashboard `0.0.0.0`), on code that is neither `HEAD` nor
  its own marker.
- The server has **no `data/` directory and no `market.db`**, so no backtest could
  have run there.

## 3. E1 — trend-leg risk sizing (REFUTED as edge, not as a measurement)

Pre-registration: `.local-evidence/strategy-research/E1-trend-risk/FREEZE.md`,
written before any candidate ran. One config-backed scalar:
`trend_leg.risk.risk_per_trade` 0.01 → {0.02, 0.03, 0.04}.

Diagnosed first from data on disk: the trend leg ran at effective leverage
**0.051–0.232 (median 0.114)** against a 2.0× cap that **never bound** (0 of 47
risk-budget events), while grids ran at 1.37–2.92 and were capped constantly
(60 of 68 in 2020-2022).

Dev window `2020-01-01 → 2024-12-31`:

| risk | return | max DD | fills | Calmar |
| ---: | ---: | ---: | ---: | ---: |
| 0.01 | +39.4635 % | −51.0341 % | 2795 | 0.773 |
| 0.02 | +93.0231 % | −48.4221 % | 2795 | 1.921 |
| 0.03 | +170.7168 % | −42.3929 % | 2795 | 4.027 |
| 0.04 | +277.1346 % | −34.0164 % | 2795 | 8.147 |

The frozen rule selected 0.04, recording that **no candidate met the ≤15 % DD
constraint**. Then the checks that demoted it:

- **Identical trade path** at every risk level (fills 2795 throughout, one
  `leg_path_hash` for all four) — only size changed.
- The trend leg's **own** max drawdown grew from **−14.33 (−3.6 % of initial)** to
  **−81.69 (−20.4 %)**, and its 8 stop-outs from −50.96 to −285.80, while the grid
  side was **literally unchanged** (+333.23 vs +334.48; 6 disasters −153.04 both).
  The tail moved from the grid to the trend; it did not shrink.
- Over 2020-2022 the run still carried **14 grid disasters costing −446.59**, and
  the window turned positive only because the trend leg earned +447.00.
- The winner sat at the **top of the frozen family**, the signature of a leverage
  race.

Two methodological faults of my own are recorded rather than hidden: the selection
rule's constraint was met by no candidate so its fallback degenerated into
selecting maximum leverage; and the declared 2025-2026 holdout is now **spent**
for that candidate and its descendants.

## 4. E2 — grid stress-loss cap: frozen, then abandoned unexecuted

`FREEZE.md` was written and the config family built (baseline 0.20 plus 0.15/0.10/
0.05 at `risk_budget.grid_max_stress_loss_pct`), and runs were started — then
**killed** when the owner ruled out size-based work and the base was re-based. The
runs were on the wrong capital base and were discarded.

**E2 has no result and no ledger row.** It is recorded here so it is not mistaken
for a completed line. The mechanism it identified is real and still untested: the
requested grid notional is a **constant** 1200 (`capital × leverage`,
`engine.py:281`), capped at `equity × max_stress_loss_pct / stress_per_notional`
(≈ `equity × 3.08` at 0.20), so the cap binds only while equity is near or below
its starting value — exactly the drawdown regime. Whether lowering it helps is
**open**, and cheap to settle. Note it is a *de-risking* change, not a return
lever, and a prior ledger row (`portfolio-drawdown-risk-not-materially-concentrated`,
REFUTED) cautions against risk-budget candidates from this history; the
distinction is argued in `E2-grid-cap/FREEZE.md` §1.

## 5. Signal census — the binding constraint

The report records only *taken* decisions (`grid_risk_budget` pairs 1:1 with
`grid_start`), so forgone candidates are invisible in it. A wrapper
(`run_signal_census.py`) monkeypatched the three grid signal functions to record
**every** scheduled evaluation. **No tracked file was modified.**

| | 2020-2022 | 2023-2026 |
| --- | ---: | ---: |
| Scheduled grid decision slots | 886 | 1071 |
| Evaluated | 886 | 1071 |
| **Deployable** | **79 (8.9 %)** | **142 (13.3 %)** |
| Taken | 68 | 97 |
| Not taken, leg active | 7 | 33 |
| Not taken, pool idle | 4 | 12 |
| Occupancy | 54.2 % | 65.5 % |

Simultaneous multi-coin collisions — the unambiguous `K=1` cost, since at an
instant with N deployable coins exactly one can be taken — were only **1 instant
dropping 1 signal** (2020-2022) and **5 instants dropping 6** (2023-2026).
Blocking falls hardest on ETH: **24 of 60 deployable ETH signals (40 %)** never ran
in 2023-2026.

**Conclusion: the account is idle because there is nothing to do, not because the
pool is blocked.** ~Nine tenths of scheduled opportunities produce no deployable
signal at all.

## 6. E3 — selective grid preemption (REFUTED, sign-unstable)

Pre-registration written before any candidate ran. One execution-scope locator per
candidate: `no_grid_preempt_trend_for.{BTC,ETH,SOL}`. Diagnosed mechanism: grid
preemption terminates **70 % of trend legs** (33/47 and 23/34) worth **+186.11**
and **+86.59** while open; blanket blocking was already refuted by
`CURRENT_STRATEGY_SPEC.md` §10, so selective blocking was the untested surface.

Dev window: baseline +39.4635 %; no-preempt BTC **+101.3713 %** / DD −34.2956 %;
ETH +19.3332 % / −46.4556 %; SOL +45.8904 % / −51.0341 %. The frozen rule selected
**BTC**.

Then it failed everywhere else — **the sign reverses**:

| window | baseline | no-preempt BTC | delta |
| --- | ---: | ---: | ---: |
| dev 2020-01..2024-12 | +39.4635 % | +101.3713 % | **+61.91 pp** |
| 2020-01..2022-12 | −16.4645 % | +35.8735 % | **+52.34 pp** |
| 2023-01..2026-08 | +118.3509 % | **+89.2786 %** | **−29.07 pp** |
| 2026-01..2026-08 (§10, independent) | +11.2444 % | +4.9278 % | **−6.32 pp** |

On 2023-2026 the selected candidate is worse on **both** axes (return −29.07 pp and
drawdown −17.6766 % vs −14.3152 %). ETH flips the same way in reverse. It is a
genuine path change, not sizing: grid median effective leverage **fell** 2.697 →
2.415 and fills moved 2795 → 2374.

## 7. Cost cannot reach the targets (arithmetic)

| | 2020-2022 | 2023-2026 |
| --- | ---: | ---: |
| Net return | −16.4645 % | +118.3509 % |
| Cost (fees + funding) | 10.53 % of initial | 21.46 % of initial |
| **Gross return at zero cost** | **−5.9356 %** | **+139.8100 %** |

2020-2022 has **negative gross edge**, so no cost or venue work can make it
positive. 2023-2026 caps ~60 pp below the +200 % target even with free trading.

## 8. Per-coin grid ablation (first-order, from the attribution)

| ablate | 2020-2022 | 2023-2026 |
| --- | ---: | ---: |
| BTC grid | **+21.21 %** | +49.71 % |
| ETH grid | −16.61 % | +90.38 % |
| SOL grid | −17.17 % | **+131.66 %** |

Every per-coin on/off decision is window-conditional — the same sign-instability
as E3 — and none reaches +200 %.

## 9. A leaked conclusion, closed: Bybit OI / positioning

`scripts/backtest_oi_ratio_recent.py` is a purpose-built screening harness for
Bybit open-interest and account long/short ratios that had **no findings-ledger row
anywhere**. Re-run (`--mode full`, 70 s):

| variant | SOL | ETH |
| --- | ---: | ---: |
| A price only | −22.50 % | −21.68 % |
| B price+funding (settled) | +12.14 % | −23.80 % |
| C +OI | +14.05 % | −17.27 % |
| **D +OI+long/short** | **+0.83 %** | −8.65 % |
| E +OI+LS+BTC-flow | +4.86 % | −9.54 % |

Adding positioning **destroys SOL** (+12.14 % → +0.83 %); ETH is negative
throughout. The `sentiment` table starts **2023-08-16**, so it cannot address
2020-2022 at all.

## 10. The capital-base re-basing was a no-op (measured, then stopped)

| base | return | max DD | fills |
| --- | ---: | ---: | ---: |
| 400 USD | −16.4645 % | −51.0341 % | 1601 |
| 10,000 USD | **−16.4645 %** | **−51.0341 %** | **1601** |

Identical to four decimals. Over this range the strategy is **exactly
scale-invariant**, because `initial_equity` (`mock_execution.py:237`) and the
requested notional (`engine.py:281`, `capital × leverage`) scale together. The
10,000 base changes the dollar amounts and nothing else. Recorded so nobody
re-runs it expecting a difference.

## 11. Engine-log forensics

The two "idle pool, deployable signals, no trade" instants (2024-06-30 and
2024-08-11) were resolved from `output/logs/live_events.jsonl`: ETH and SOL were
skipped as **`stale_grid_signal`, age 3720 s against a 3600 s max entry delay** —
the one-hour staleness rule, not a defect. Across the whole ≈900 MB log the skip
reasons are `stale_grid_signal` **2949**, `stop_distance_not_recovered` **197**,
`grid_unconstructable_after_tick_quantization` **76**. Staleness dominates;
quantisation rejection is negligible. (Counts accumulate across every replay in
that file and are therefore not per-window; the ratios are the usable part.)

## 12. Ledger rows added (91 → 100)

| id | verdict |
| --- | --- |
| `deployed-commit-marker-does-not-identify-the-running-server-code` | REFUTED |
| `server-deployed-code-is-not-behaviourally-equivalent-to-head` | REFUTED |
| `trend-leg-is-structurally-undersized-vs-grid` | **SUPPORTED** |
| `raising-trend-risk-per-trade-is-leverage-not-edge` | REFUTED |
| `grid-signal-supply-not-pool-capacity-is-the-binding-constraint` | **SUPPORTED** |
| `selective-grid-preemption-is-sign-unstable-across-windows` | REFUTED |
| `cost-elimination-cannot-reach-the-owner-targets` | REFUTED |
| `bybit-open-interest-and-positioning-features-do-not-help` | REFUTED |
| `no-single-coin-grid-ablation-improves-both-target-windows` | REFUTED |

## 13. Artifacts written this session, and their fate

All under `.local-evidence/` (gitignored, **local-only**). None is on the tracked
command surface, so `build_research_artifact_ledger.py` (which scopes `scripts/`
and `tools/`) does not cover them; dispositions are recorded here instead, as
`AGENTS.md` requires an answer to "what becomes of it".

| Artifact | What it does | Fate |
| --- | --- | --- |
| `server-compare/run_compare.py` | the four-run server-vs-HEAD harness | retained — reproduces `SERVER_VS_LOCAL_BACKTEST_20260913.md` §1 |
| `server-compare/rerun_server_B.py` | instrumented retry for the memory-limited cell | retained — documents the OOM kill (exit 0xFFFFFFFF) |
| `server-compare/identify_server_code.py` | blob-identity map of the server tree | retained — reproduces §4 provenance |
| `server-compare/k1_occupancy.py`, `summarize.py`, `read_runtime.py` | occupancy, comparison tables, server runtime read | retained |
| `server-compare/server-code/` | the fetched server tree (junctioned to `data/`) | **retained deliberately** — not reconstructible from Git (§2) |
| `allocator-diagnostic/run_signal_census.py` | the observing wrapper for the census | retained — the only way to see forgone decisions |
| `allocator-diagnostic/{analyze_census,collisions,idle_untaken}.py` | census analysis | retained |
| `strategy-research/E1-trend-risk/` | FREEZE.md, config builder, analyzer, robustness/tail checks | retained — pre-registration + refutation evidence |
| `strategy-research/E2-grid-cap/` | FREEZE.md, config builder, analyzer | retained — **unexecuted**, see §4 |
| `strategy-research/E3-preemption/` | FREEZE.md, analyzer, verify | retained — pre-registration + sign-flip evidence |
| `strategy-research/gross_edge.py`, `preemption_cost.py`, `untested_tables.py` | §7, §6 mechanism, §9 discovery | retained |
| `strategy-research/add_ledger*.py` | ledger-row writers | retained — records exactly which rows were added |
| `output/tmp-scripts/{db_coverage,db_meta,inspect_cache,inspect_cache2}.py` | early coverage checks | `UNKNOWN` — scratch; not reviewed for disposition |
| commit-message files under `.local-evidence/` | the messages used for the four commits | retained |

## 14. What is NOT established

- **No virgin historical holdout remains** in `2020-01 → 2026-08`. Everything here
  is `DEVELOPMENT_REUSE`; the strongest defensible class for anything post-selection
  is `CROSS_WINDOW_ROBUSTNESS`. This is stated in every row above that could be
  mistaken for out-of-sample evidence.
- **Nothing here is a promotion claim.** No `SELECTION_PLAN` /
  `SELECTION_DECISION` was produced and `research_selection promotion-eligible` was
  not run, because no candidate survived.
- **The 2020-2022 gross-negative result was not attributed to a cause.** It is
  measured (−5.94 % at zero cost) and its loss pool is identified (BTC grid
  disasters), but the session did not establish *why* the detector admits those
  false ranges beyond what the ledger already records.
- **Live-trading implications were not assessed.** The server runs a different
  code lineage (§2); whether the measured divergence matters for its live P&L is a
  separate question that was not examined.
- **Counts from `output/logs/live_events.jsonl` are not per-window** (§11).

## 15. Closing state: blocked, and what would unblock it

The owner's targets — 2020-2022 non-negative with drawdown far below −51 %, and
2023-2026 ≥ +200 % at 10-15 % max drawdown, on a fixed account with no
position-size increase — were **not reached**, and the session concluded they
cannot be reached by any lever available inside those constraints. Seven
independent lines were measured and closed: cost (§7), sizing (E1), allocation
(E3), ablation (§8), the last uncovered data source (§9), and the already-refuted
entry/detector and exit/width/level lines.

**Continuing requires one of two owner decisions**, neither of which is agent work
on this dataset:

1. **New information** — a new data source or signal family. Existing sources are
   exhausted; signal supply (8.9-13.3 % of slots) is the binding constraint.
2. **Revised targets** — the best figure this session can evidence for 2023-2026
   without sizing is SOL-grid-disabled **+131.66 %** (first-order), and
   drawdown is already inside the 10-15 % band at baseline (14.32 %). 2020-2022 may
   have to be accepted as a losing regime rather than fixed.

Cheap, still-open work if wanted: **E2** (§4) — frozen, unexecuted, ~25 min per
run; and a trend-side census mirroring §5, since only grid signal supply was
measured.

## 16. Reproduce

```bash
python scripts/repo_guard.py preflight
python -m live_trading.replay_engine --start 2023-01-01 --end 2026-08-16 \
  --execution-profile legacy_mock_compatible \
  --market-db data/market.db --dataset-cache-dir output/baseline-cache-canonical \
  --report-path <out>/report.json          # baseline; +39.4635%/DD-51.0341% on 2020-2024
python -m live_trading.replay_engine --start 2020-01-01 --end 2024-12-31 \
  --execution-profile legacy_mock_compatible --no-grid-preempt-trend-for BTC \
  --market-db data/market.db --dataset-cache-dir output/baseline-cache-canonical \
  --report-path <out>/report.json          # E3 candidate; +101.3713%/DD-34.2956%
python .local-evidence/allocator-diagnostic/run_signal_census.py \
  --start 2023-01-01 --end 2026-08-16 --out <dir>   # §5 census
python scripts/backtest_oi_ratio_recent.py --mode full   # §9, ~70s
```

Commits: `9c27f0b` (server/D9), `8b015a2` (E1), `60246c3` (allocator/limits),
`857a301` (round 4).
