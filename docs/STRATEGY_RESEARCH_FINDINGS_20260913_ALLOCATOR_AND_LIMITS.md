# Strategy Research Findings 2026-09-13 — Allocator Limits, Signal Supply, and Why the Targets Are Not Reachable by Parameter

**Verdict: the owner's targets are not reachable by any lever identified in this
investigation. The binding constraint is signal supply, not sizing, not
allocation, not cost.**

This page closes out a three-experiment arc (E1 sizing, E2 risk cap abandoned,
E3 selective preemption) plus a signal census. It records what was measured, and
states plainly which routes are exhausted and what would be needed instead.

---

## 1. The arithmetic bound: cost cannot reach the targets

Computed from the two baseline reports; "gross" means fees and funding added back.

| | 2020-2022 | 2023-2026 |
| --- | ---: | ---: |
| Net return | −16.4645 % | +118.3509 % |
| Fees | 5.49 % of initial | 10.25 % of initial |
| Funding | 5.03 % of initial | 11.21 % of initial |
| Total cost | 10.53 % of initial | 21.46 % of initial |
| **Gross return (zero-cost ceiling)** | **−5.9356 %** | **+139.8100 %** |

Two conclusions follow directly:

1. **2020-2022 has negative gross edge.** Even with fees and funding driven to
   zero it returns −5.94 %. No cost work, fee tier, or venue change can make that
   window positive. The trades themselves lose money before costs.
2. **2023-2026 caps at +139.81 %.** The owner's target is ≥ +200 %. Cost
   elimination is worth up to +21.46 pp and cannot close the remaining ~60 pp.

So no cost-side programme can reach either target.

## 2. Signal supply is the binding constraint — the account is idle because there is nothing to do

A signal census instrumented the unmodified replay to record **every** scheduled
grid decision, including those never acted on (the report records only taken
decisions; `grid_risk_budget` pairs 1:1 with `grid_start`, so forgone candidates
are invisible in it). No tracked file was modified.

| | 2020-2022 | 2023-2026 |
| --- | ---: | ---: |
| Scheduled grid decision slots | 886 | 1071 |
| Evaluated | 886 | 1071 |
| **Deployable** | **79 (8.9 %)** | **142 (13.3 %)** |
| Taken | 68 | 97 |
| Not taken, a leg was active | 7 | 33 |
| Not taken, pool idle | 4 | 12 |
| Account occupancy | 54.2 % | 65.5 % |

**Nine tenths of scheduled opportunities produce no deployable signal at all.**
The idle time is genuine signal absence, not a blocked pool. Any proposal that
"uses the idle capital" has to explain where the signals would come from.

## 3. `K=1` blocking is real but small

Measured two ways. Simultaneous multi-coin collisions are the unambiguous case: at
an instant where N coins are deployable, exactly one can be taken.

| | 2020-2022 | 2023-2026 |
| --- | ---: | ---: |
| Instants with ≥1 deployable signal | 78 | 136 |
| Instants with ≥2 simultaneously deployable | **1** | **5** |
| Signals necessarily dropped by `K=1` | **1** | **6** |
| Blocked by an already-active leg | 7 | 33 |

Per coin, 2023-2026 blocking falls hardest on ETH: **24 of 60 deployable ETH
signals (40 %) never ran** because something else held the pool.

**An unexplained anomaly, recorded rather than smoothed over:** at two instants
(2024-06-30 with BTC+ETH+SOL deployable, and 2024-08-11 with BTC+ETH) the pool was
**idle** and multiple signals were deployable, yet **no grid started at all**. The
spec accounts for stale-signal invalidation and tick-size quantisation rejection;
which applies here was not established. This is a small but genuine open item.

## 4. E3 — selective preemption fails the robustness test

**Pre-registration:** `.local-evidence/strategy-research/E3-preemption/FREEZE.md`,
written before any candidate ran. One changed variable per candidate, execution
scope: `no_grid_preempt_trend_for.{BTC,ETH,SOL}`. **No position-size change** —
verified after the fact (grid median effective leverage *fell* from 2.697 to 2.415
and the trade path changed: fills 2795 → 2374, legs 184 → 166).

Diagnosed mechanism: grid preemption terminates **70 %** of trend legs (33 of 47 in
2023-2026, 23 of 34 in 2020-2022), and those legs were worth **+186.11** and
**+86.59** while open. Blanket blocking is already refuted by
`CURRENT_STRATEGY_SPEC.md` §10; selective blocking was the untested surface.

### Development-window result (frozen selection surface, `2020-01-01 → 2024-12-31`)

| variant | return | max DD | fills |
| --- | ---: | ---: | ---: |
| baseline | +39.4635 % | −51.0341 % | 2795 |
| **no-preempt BTC** | **+101.3713 %** | **−34.2956 %** | 2374 |
| no-preempt ETH | +19.3332 % | −46.4556 % | 2131 |
| no-preempt SOL | +45.8904 % | −51.0341 % | 2762 |

The frozen rule selected **no-preempt BTC** (+61.91 pp over baseline, drawdown
17.7 pp better).

### The selected candidate then fails everywhere else

| window | baseline | no-preempt BTC | delta |
| --- | ---: | ---: | ---: |
| dev `2020-01..2024-12` | +39.4635 % | +101.3713 % | **+61.91 pp** |
| `2020-01..2022-12` | −16.4645 % | +35.8735 % | **+52.34 pp** |
| `2023-01..2026-08` | +118.3509 % | **+89.2786 %** | **−29.07 pp** |
| `2026-01..2026-08` (spec §10, independent) | +11.2444 % | +4.9278 % | **−6.32 pp** |

**The sign reverses.** BTC-blocking is strongly positive on 2020-2022 and strongly
negative on 2023-2026. ETH behaves the same way in reverse (dev −20.13 pp versus
spec §10 +2.78 pp). On the `2023-01..2026-08` window the selected candidate is
**worse on both axes** — return down 29.07 pp *and* drawdown worse
(−17.6766 % versus −14.3152 %).

A rule selected on one window and sign-flipped on the next is not a finding. E3 is
**REFUTED** as a promotable improvement.

## 5. What is exhausted, and what is not

| route | status | evidence |
| --- | --- | --- |
| Position sizing / leverage | **excluded by owner, and refuted** | E1: identical 184-leg path and 2795 fills at every risk level; the tail moved from grid to trend |
| Cost / fees / funding | **arithmetically insufficient** | §1: −5.94 % and +139.81 % at zero cost |
| Allocator arbitration | **sign-unstable** | §4: +61.91 pp dev vs −29.07 pp on 2023-2026 |
| Concurrency (`K>1`) | small ceiling, architectural | §3: 1 and 6 collision-dropped signals; the engine holds one `grid_leg` and one `trend_leg` |
| Entry/detector | **at its causal limit** | ledger `can-any-causal-method-close-the-gap-between-btc-s-b0-and-the-hindsight-o` REFUTED: range start and trend continuation are causally indistinguishable; 9 pre-registered classes failed |
| Exits / width / levels | extensively refuted | ledger rows on emergency retreat, fast kill, adaptive width, lock levels, re-anchoring |

**Therefore:** reaching `2023-2026 ≥ +200 % at 10-15 % max drawdown` and a positive
`2020-2022` with much lower drawdown, **without increasing position size**, requires
**new information** — new features, new data sources, or a new signal family — not
another parameter. Every parameter-side lever was measured and is either
exhausted, unstable, or ruled out by the owner's own constraint.

This is a `REFUTED`-class conclusion in the sense the ledger values: it stops the
next agent from spending a cycle re-searching the same parameter surface.

## 6. What would actually change the answer

1. **New information.** The detector finds a deployable signal in only 8.9–13.3 %
   of slots. Anything that raises that rate *with* edge raises the ceiling; nothing
   that re-weights existing decisions does.
2. **A prospective window.** No virgin historical holdout remains in
   `2020-01..2026-08`; every candidate here is `DEVELOPMENT_REUSE`. Genuine
   out-of-sample evidence now requires forward data.
3. **Re-examining the targets themselves.** `2023-2026 ≥ +200 % at ≤15 % DD`
   implies roughly doubling the realised Calmar of a strategy whose components are
   at their documented limits. If it is a hard requirement, the honest input is a
   new signal source, not a new parameter.

## 7. Evidence and reversal

Local-only under `.local-evidence/`:

| path | contents |
| --- | --- |
| `allocator-diagnostic/run_signal_census.py` | the observing wrapper (monkeypatches the three signal functions; modifies no tracked file) |
| `allocator-diagnostic/{A-2020-2022,B-2023-2026}/signal-census.json` | every scheduled decision and its deployability |
| `allocator-diagnostic/analyze_census.py`, `collisions.py`, `idle_untaken.py` | §2 and §3 |
| `strategy-research/E3-preemption/FREEZE.md` | pre-registration, written before any candidate ran |
| `strategy-research/E3-preemption/{dev,target}-*/report.json` | §4 |
| `strategy-research/gross_edge.py` | §1 |
