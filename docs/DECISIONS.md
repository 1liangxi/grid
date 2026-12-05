# Decision Log

Decisions that were made but were not written down anywhere, and therefore lived
only in the owner's memory. Every entry says **what was decided**, **when**, and
**what it means for someone reading the repository**.

This file is not a status document. Current state is in
[docs/CURRENT_STATE_INVENTORY.md](CURRENT_STATE_INVENTORY.md); authority order is
in [docs/CURRENT_AUTHORITY.md](CURRENT_AUTHORITY.md). This records the *choices*
behind that state, because a reader can reconstruct what exists from the code but
cannot reconstruct what was deliberately decided.

## How to use this file

- If you are about to change something that looks odd or half-finished, check
  here first. It may be a deliberate decision rather than an oversight.
- If you make a decision that is not visible in the code, add it here.
- Entries are append-only. If a decision is later reversed, add a new entry
  saying so rather than editing the old one.
- Every entry carries a **Provenance** line: `recorded` when it already appears
  in a tracked document, `owner` when the owner stated it directly, or
  `inferred` when it was reconstructed from the repository. Anything marked
  `inferred` has not been confirmed by the owner.

---

## D1 — The project grew from a weekend bot into an integrated grid + trend system

**Decided:** the original objective was a weekend-only grid bot. The system was
then developed into an integrated grid **and** trend system, and that is where
development has continued. The weekend bot was not retired as code; it became the
origin and the shared component source.

**Consequence:** `weekend_grid_bot/` is neither dead nor live. Four of its modules
(`config`, `grid`, `sodex_client`, `process_lock`) are load-bearing and imported
by `live_trading/`; the rest are the standalone bot's own runtime and nothing
schedules them. Status `DORMANT`.

**Provenance:** `owner` — stated 2026-09-13. Corroborated in the repository:
`live_trading/README.md` says it reuses `weekend_grid_bot`'s SODEX configuration.

---

## D2 — Forward/prospective observation is not currently running

**Decided:** the prospective regime-observation protocol exists in the code, but
**nothing schedules it**. No CI job, no cron, no resident process launches it, so
it is **not accumulating forward evidence**.

**Consequence:** do not treat prospective evidence as accumulating. Do not
describe it as a running background track. If it is wanted, that is a new
decision requiring explicitly approved always-on infrastructure — the owner's
personal computer is not assumed to be continuously powered on.

**Provenance:** `inferred` — verified from the repository on 2026-09-13 (no
schedule in `.github/workflows/`, no resident process). Not confirmed by the
owner.

---

## D3 — Production baseline is frozen as BTC B0 / ETH causal C9 / bilateral D20-D5

**Decided:** production enablement is BTC Grid B0, ETH Grid causal C9,
BTC/ETH/SOL Trend bilateral D20/D5, SOL Grid excluded, allocator `K=1` with Grid
over Trend and Grid preempting Trend. No production strategy, allocator,
execution, capital, leverage or parameter change is authorized without a new
explicit decision.

**Consequence:** this is a **decision record**, which does not expire on its own.
The document recording it (`docs/RESEARCH_HANDOFF_20260906.md`) is old and
describes a tree that has since changed; the enablement decisions still stand,
the description does not.

**Provenance:** `recorded` — `docs/RESEARCH_HANDOFF_20260906.md`,
`docs/CURRENT_AUTHORITY.md`.

---

## D4 — New alpha research is paused

**Decided:** new alpha research is paused; the current action is to maintain the
baseline and accumulate prospective regime evidence. The frozen quality gate was
37/45 and no candidate passed; the gate is not to be lowered because the best
candidate scored 36.

**Consequence:** do not start a new alpha search without a new decision. This is
why `docs/RESEARCH_HANDOFF_20260906.md` lists roughly twenty closed research
lines that must not be re-opened by descendant tuning.

**Provenance:** `recorded` — `docs/RESEARCH_HANDOFF_20260906.md` §"New-alpha
research status".

---

## D5 — The frozen canonical replay will not be regenerated

**Decided:** the canonical baseline at `artifacts/replay/canonical-2026-08-29/`
cannot be reproduced — the ETH dataset cache it consumed no longer exists and the
manifest does not bind that input. It is retained as **evidence of the 2026-08-29
run only**, and is **not** to be regenerated, replaced, or described as
reproducible.

**Consequence:** any performance claim derived from it must say so. The current
measured baseline is a separate artifact with its own window and its own numbers.

**Provenance:** `recorded` — `docs/CANONICAL_BASELINE_NOT_REPRODUCIBLE.md`. The
underlying cause was established 2026-09-13; the decision to keep the artifact
rather than attempt a replacement follows from the repository's protection rules.

---

## D6 — Local credential files are excluded from the repository

**Decided:** local credential files are not tracked. Only empty templates are
tracked, and `.gitignore` excludes local environment files.

**Consequence:** no credential value is stored in this repository. A clone
contains placeholders only and cannot accidentally publish a working secret.

**Provenance:** `inferred` — repository policy, `.gitignore`, and the credential
boundary enforced by `weekend_grid_bot/config.py` and `scripts/repo_guard.py`.
The historical owner decision is not confirmed by a tracked record; this entry
records the current repository boundary only.

## D7 — The three unrelated-reference gitlinks were removed, content preserved

**Decided:** `repo_classic_grid`, `tmp_bls` and `tmp_cpi_schedule` were reference
clones from earlier work, unrelated to the project. They were removed from the
repository, and their content was **moved, not deleted**, to
`<LOCAL_WORKSPACE>/<LOCAL_PROJECT>-unrelated-reference/`.

**Consequence:** `scripts/repo_guard.py`'s `EXPECTED_GITLINKS` is now an empty
set, and a test pins it. If a reference is wanted again, clone it fresh at the
recorded SHA from the destination directory's README rather than restoring the
gitlink.

**Provenance:** `recorded` — approved and executed 2026-09-13;
`docs/PROVENANCE_INVESTIGATIONS_20260912.md` §1.

---

## D8 — Repository history was sanitized before publication

**Decided:** the repository's Git history was rewritten into a single sanitized
root commit, `e80c45f` "security: sanitized BTC grid trading snapshot", before
this line of work began.

**Consequence:** **the history is not archaeology.** There is no pre-sanitization
development history to inspect, earlier commit messages do not exist, and
"when was X introduced" cannot be answered before 2026-08-28. Do not spend time
trying to recover earlier history; it was deliberately removed.

**Provenance:** `inferred` — the historical audit record (removed from the public release) records that
all commits fall after 2026-08-28 and that the first is titled "sanitized BTC
grid trading snapshot". The intent is inferred from that title. **Not confirmed
by the owner.**

---

## D9 — Live trading runs on a server, on a version that predates the safety work

**Decided:** (owner statement, 2026-09-13) live trading is running **on a server**,
on **a version from long ago**. The local repository's `HEAD` is therefore **not**
what is trading.

**Consequence — this is the most operationally important entry in this file:**

- Do not describe `HEAD` as production. Do not describe the local
  `live_config.json` as the production configuration.
- Any safety improvement in this repository has to be **deployed** before it
  protects anything. The repository contains **no deployment procedure and no
  record of what version is deployed.**
- the local-only deployment archive (gitignored, 2026-08-16, 52 entries) is the only local
  candidate for a deployment. It bundles a `live_config.json` with
  `dry_run=False`, `live_confirm=True` and `dashboard_host='0.0.0.0'` — a
  live-enabled configuration, not the dry-run one on disk.

**Measured gap between that bundle and `HEAD`:**

| File | Bundle | HEAD | Ratio |
| --- | ---: | ---: | ---: |
| `live_trading/engine.py` | 536 lines | 2,095 lines | 26 % |
| `live_trading/execution.py` | 5,636 B | 27,874 B | 20 % |
| `live_trading/state.py` | 4,109 B | 14,142 B | 29 % |
| `weekend_grid_bot/sodex_client.py` | 31,762 B | 42,757 B | 74 % |

Every safety mechanism added since mid-August is **absent from that bundle**: no
account-safety latch, no exact-one-protective-stop verification, no
make-before-break stop replacement, no ambiguous-write journal, no distinct
`AmbiguousWriteError`, no durable state write. Its `sodex_client.py` still
contains the fail-open `_unwrap_list` that the 2026-09-11 audit flagged and that
`HEAD` has since fixed.

**What this does and does not show.** It shows the bundle is far behind and
missing all of that work. It does **not** prove the server runs that exact
archive — the repository has no deployment record. Treat both the bundle and the
server version as unverified until someone looks at the server.

**Config compatibility is not the obstacle.** The bundled and current
`live_config.json` have **identical key sets** (90 leaves, none added or removed).
They differ in exactly three values: `runtime.dry_run`, `runtime.live_confirm`
and `runtime.dashboard_host`. Code and config are schema-compatible; a version
change would need a decision about intended values, not a config migration.

**Provenance:** `owner` for the server statement; the gap measurements are
`recorded` from the local-only deployment archive on 2026-09-13.

**Constraint (owner, 2026-09-13): the server is READ-ONLY.** Nothing on it may be
changed — no deployment, no file write, no config edit, no service restart, no
command that mutates state. Inspection only. Any task that would touch the server
needs a new explicit decision from the owner; this document does not grant it,
and neither does an agent's own judgement that a change would be an improvement.

The constraint does not make the questions below unimportant — it means they get
answered by **looking**, not by acting.

### Open questions this raises

1. **What version actually runs on the server**, and where did it come from?
2. **Is running an older version intentional?** It may be deliberate — the newer
   engine changed strategy and execution semantics, so re-deploying changes
   trading behaviour, not only safety.
3. **What is the deployment path?** Nothing in the repository describes how code
   reaches the server, so it cannot be reviewed or repeated from here.

## D10 — The frozen canonical replay is retired as the reference; the latest measurement is the baseline of record

**Decided:** (owner statement, 2026-09-13) The frozen canonical replay is
**definitively not reproducible**. Stop trying to reproduce it, and stop treating
its figures as the reference the project compares against. Record the most recent
measurement as the baseline of record instead.

**Consequence:**

- `artifacts/replay/canonical-2026-08-29/` is **historical evidence of a
  2026-08-29 run**. It stays in place, protected, and is not regenerated. Its
  numbers are not current results.
- **The baseline of record** is the full-period run of the current code:

  | | |
  | --- | --- |
  | Window | `2023-01-01 → 2026-08-16` |
  | Return | **+118.3509 %** |
  | Max drawdown | **−14.3152 %** |
  | Errors | 0 |
  | Reproduction | `docs/BASELINE_MEASUREMENT_20260912.md` §6 |

- Any performance claim must **state its window**. The retired artifact's
  canonical-window figures (`+11.2690 %`, `−13.5158 %`) describe 7.5 months of a
  2026-08-29 run, not this code.
- **The retired artifact is not a target.** Do not spend more sessions
  attributing its divergence; the cause is identified and closed (D5 plus
  `docs/CANONICAL_BASELINE_NOT_REPRODUCIBLE.md`).
- **This decision only holds if the new baseline binds its inputs.** The reason
  the old one died is that the run consumed an ETH dataset cache that no record
  bound, while the manifest still declared `data_provenance_status: known` and
  `unknown_inputs: []`. Recording a new baseline without binding its dataset
  inputs repeats the failure with a newer date on it.
- **That binding is now enforced rather than requested.** `build_manifest`
  derives the dataset cache from the run's own recorded command and binds its
  files; `data_provenance_status` is `known` only when every input class is
  bound; and a manifest claiming `known` with an unbound named cache is rejected
  by `validate_manifest_document` and denied Level A. See
  `docs/REPLAY_REPRODUCIBILITY.md` §"Dataset inputs are bound".

**Provenance:** `owner` for the decision; the baseline figures are `recorded`
from `docs/BASELINE_MEASUREMENT_20260912.md`, and the non-reproducibility is
`recorded` from `docs/CANONICAL_BASELINE_NOT_REPRODUCIBLE.md`.

## D11 — The configuration is authoritative: a per-coin grid switch, wired trend lookbacks, no inert keys

**Decided:** (owner instruction 2026-09-16, with the inert-key disposition delegated to the agent) A
config key may only exist if something reads it. Three dispositions:

1. **Added** `symbols.<COIN>.grid.enabled` (default `true`). It is the live counterpart of the replay's
   `--disable-grid`, which is how the recommended-configuration arms expressed "SOL grid off" and which had **no production
   equivalent at all** — the only way to stop a coin's grid on the server would have been to delete the
   symbol, which would also have deleted that coin's trend leg.
2. **Wired** `trend_leg.entry_exit.{entry_donchian,exit_donchian,ma_filter,long_only}` to the signal
   path. They were read by nothing while `trend_signals` hardcoded 20 / 5 / 200 (the trend-stop
   experiment's `key_audit.py` measured 0 config reads for all four), so editing them was a silent no-op.
3. **Removed** `capital.per_leg_min_notional_usd`, `capital.max_leverage` and `fees.funding_mode` from the
   local config rather than inventing functions for them.

**Also decided in the same pass, because the file turned out not to describe the measured configuration:**
the sizing in `live_config.json` was **`leverage 3` with `risk_per_trade 1 %`**, while every reported number
was measured at **`leverage 1`** (the grid-leverage experiment's config says `1.8` and `LiveConfig.leverage` returns
`int(raw["leverage"])`) with **4 %** risk. Measured on identical inputs and accounting, on the research
branch:

| configuration | 2020-2022 | 2023-2026 |
| --- | --- | --- |
| the file as written (`leverage 3`, risk 1 %) | **−10.3746 % / −50.4247 %** | +129.8629 % / −13.8418 % |
| `leverage 1`, risk 4 %, SOL grid on | +108.9776 % / −20.0263 % | +194.3907 % / −13.2292 % |
| `leverage 1`, risk 4 %, SOL grid off (the stored recommended-configuration arms) | +108.6927 % / −20.0263 % | +211.5164 % / −13.1127 % |

The sizing alone is worth **+119.35 pp of return and 30.40 pp of drawdown** on the early window and
**+64.53 pp of return** on the late one, so `leverage` was set to **1** and `risk_per_trade` to **0.04**.
**Consequence:**

- **A disabled grid still evaluates and records its decision** — features and `scheduled_utc` are kept, so
  the log and dashboard still show what it would have done. It cannot deploy, and therefore cannot preempt
  an active trend through `grid_signal_priority`. An absent key means enabled, so every stored arm's
  configuration keeps its behaviour byte for byte.
- **The switch was integration-checked through the replay path, not only unit-tested**: over
  2024-01-01..2024-07-01 the same inputs with one key different give 4 SOL grid legs versus 0, and SOL's
  *trend* leg survives in both. An earlier attempt over 2021 H1 was inconclusive — the SOL grid deployed
  zero times there even with the switch on — and is recorded as inconclusive rather than as a pass.
- **The lookbacks stay 20 / 5 / 200** and the wiring is verified behaviour-preserving, not assumed:
  `_lookback_equivalence.py` loads HEAD's `signals.py` from git and compares `trend_signals` over real
  snapshots at four dates spanning 2020–2026 — identical for every coin and field. They stay frozen
  because the MA-filter and Donchian experiments (§28.4–§28.5) showed the trend leg's *selection* parameters rank differently on the two windows (the
  MA ordering reverses; the Donchian 40/20 pair goes from first to last, missing the return target by
  83.99 pp), so changing them is a new experiment, not a tuning step.
- **The removed keys were removed because they had no function to wire:** the grid's notional is
  `capital.initial_total_usd × leverage`, the trend's leverage cap is the code constant
  `risk_budget.DEFAULT_TREND_MAX_EFFECTIVE_LEVERAGE = 2.0` (which never bound in 143 measured entries),
  and funding mode is a backtest-accounting concept with no live counterpart.
- **`leverage` keeps its `int()` truncation, deliberately.** `LiveConfig.leverage` returns
  `int(raw["leverage"])`, so `1.8` runs as `1` — and every stored arm's numbers depend on that
  reading, so changing it would silently invalidate them. The trap is recorded here instead: **a
  fractional `leverage` in a config is floored, and the manifest will record the config, not the floor.**
- **`leverage` is a position-size multiplier, not a margin-efficiency dial, so raising it is not a way to
  deploy more capital.** The grid's notional is `capital.initial_total_usd × leverage` and the venue's
  leverage is set to the same `leverage` (`execution.py:249`), so the position's initial margin is
  `notional / leverage = capital.initial_total_usd`: **the margin is pinned at the basis and `leverage` only
  scales what is held against it.** A larger absolute P&L is therefore answered by funding the account and
  setting `capital.initial_total_usd` to the account's equity, not by raising `leverage` — which keeps
  multiplying risk until §30.3's stress cap binds (about 2.4–2.7x), after which the position stops growing
  while the liquidation distance keeps shrinking. One consequence to know before sizing a run: the grid
  scales with `capital.initial_total_usd` while the trend leg risks `risk_per_trade` of the **account's**
  available margin, so a partially-funded basis changes the strategy's mix rather than just its size.
- **SOL's grid is off in the local config from 2026-09-16.** It costs **0.95 pp** of return on 2020-2022
  (drawdown identical to four decimals) and gains **16.11 pp of return and 3.43 pp of drawdown** on
  2023-2026, which is the window the owner asked about; the SOL *trend* leg is unaffected and stays on.
- **The local config still cannot trade.** `runtime.dry_run` and `runtime.live_confirm` are untouched, so
  the machine remains unable to place an order.
- **`capital.note` is stale and was left alone** (it is the owner's text). It still describes the
  3x / 1,200 U sizing that the table above replaces with 1x / 400 U. An earlier version of this entry also
  called it "corrupted"; that was wrong — it is valid UTF-8 Chinese that merely printed as `���` on a GBK
  console, with no U+FFFD in the file at all.
- **What is still short of the target:** at this configuration the early window's drawdown is −20.03 %
  against the owner's 10–15 % band, and the only measured lever that closes it is the ETH slow-vol gate
  (−14.98 %, +30.10 pp of return), which is **not deployable today** — it is a research hook reading a
  precomputed CSV because the signal path only holds about 208 days of hourly bars. Shipping it means
  deciding what a live gate does at the edge of its data, which changes its meaning and needs its own
  measurement.

- **What was still short of the target, and is now closed on the early window:** the early window's
  drawdown was −20.03 % against the owner's 10–15 % band, and the lever that closes it is the ETH
  slow-volatility gate. It is **deployable as of 2026-09-16** and enabled in the local config — computed
  in-process from daily candles, with no CSV and no file to go stale — and with it the early window measures
  **+154.8167 % / −14.4114 %** on `main`'s accounting (+121.9170 % / −17.1229 % ungated). The gate's data
  source matters and is recorded: the replay reads the market DB's merged perp+spot daily series, the same
  one the measured CSV used, while the live guard fetches perp dailies whose 1500-day window is complete for
  every decision after 2022-08.

**Provenance:** `owner` for the instruction; `measured` for the sizing table, the switch integration check
(`.local-evidence/strategy-research/_switch_check.ps1`, 2024 H1), the lookback equivalence
(`_lookback_equivalence.py`, 4 real snapshots) and the gate equivalence and end-to-end pair
(`_gate_equivalence.py`, `_slowvol_gate_check.py`); the gate/read census is `measured` over `live_trading/`,
`scripts/`, `tools/` and `analysis/`; suite `882 passed` on `main` after the merges. Full detail:
`docs/STRATEGY_RESEARCH_FINDINGS_20260914_RANGE_TREND_DISCRIMINATOR.md` §29, §31.

## D12 — The venue stays SODEX; the zero-fee lever is not taken

**Decided:** (owner statement, 2026-09-16) Do **not** move to a zero-fee venue for now. Run the current
configuration on SODEX for a while and see.

**Consequence:**

- The measured zero-fee lever is real but is **not** being taken: moving to a 0-fee venue was the only
  single lever found this session that improves **both** target windows, and it is worth more than any
  remaining strategy change. It stays recorded as available, not as planned.
- Every number in the findings doc therefore still carries SODEX's fee schedule
  (`fees.maker 0.0001`, `fees.taker 0.0004`), and the execution-stress result (§25.6) that fails the
  +200 % target under realistic slippage and margin haircuts remains the binding constraint on what
  "run it and see" should expect.
- **The capital basis is explicitly not a decision.** Owner: only the return and drawdown percentages
  matter locally; the real position size follows the server's balance and is freely adjustable. That is
  consistent with the accounting — the grid's notional is a constant `capital.initial_total_usd ×
  leverage` and the trend leg sizes from equity, so scaling the basis scales both and leaves the
  percentages unchanged. **What does move the percentages is `leverage`**, i.e. the notional-to-equity
  ratio, which is a risk choice and not a unit choice: the measured frontier ran at 1 and the local
  config says 3.

**Provenance:** `owner` for both statements; the zero-fee measurement and the stress result are
`measured` (`docs/STRATEGY_RESEARCH_FINDINGS_20260914_RANGE_TREND_DISCRIMINATOR.md` §25.5–§25.6).

## D13 — The grid's out-of-process protection is a watchdog, not an exchange-side stop

**Decided:** (agent, 2026-09-17, executing the audit's R4 item) Add
`live_trading/watchdog.py` + `live_trading/run_watchdog.py` as a *second process* that protects the
account when the trading process is gone. The refusal of an exchange-side grid stop is **reaffirmed**,
not revisited.

**Consequence:**

- **No synthesized venue stop for a grid.** This is the second time the same idea has come up, so it is
  recorded as a decision rather than a default: a neutral grid changes inventory quantity and direction
  as its orders fill, so a standing stop can be invalid when placed, stale as inventory moves, or — if
  not reduce-only — open the opposite position. `docs/EXECUTION_SAFETY.md` keeps that refusal.
- **Liveness comes from the PID-file lock**, with the wall-clock heartbeat as a cross-check. "The process
  is gone" and "the process is alive but stopped responding" are different findings: the first protects,
  the second only alerts unless an operator passes `--act-when-owner-alive`, because a live engine may
  still be writing orders.
- **Every action is reduce-only and nothing else.** The watchdog never opens a position and never changes
  account settings (`connect(set_leverage=False)`); it requires both `--live` and `runtime.live_confirm`.
- **Protection ends in a latch, written twice** — `output/watchdog_latch.json`, read on every entry
  attempt, and the state file's `account_safety_latched` flag, read at startup. Recovery is an explicit
  operator command that requires a clean exchange read.
- **A trend leg with a visible `wkg-sl-*` order is left alone**, because the venue already owns that
  downside; the check is existence-only and does not re-validate the stop.
- **The watchdog is an entry point, not a service.** Nothing in the repository schedules it, so R4 is
  only half closed: the operator owns the supervisor around both processes.
- **Deployment identity is now recorded** — git commit, dirty flag, and the configuration's SHA-256 (never
  its contents) — because a live log previously could not say which code or configuration ran.

**Provenance:** `inferred` — decided while executing the audit's R4 item, and verified against the repository
rather than stated by anyone: the per-leg protection inventory, the missing supervisor and the previously
unrecordable runtime identity are `measured` in
`docs/STRATEGY_RESEARCH_FINDINGS_20260914_RANGE_TREND_DISCRIMINATOR.md` §38, and the ladder plus both
protection paths are exercised by `live_trading/tests/test_grid_watchdog.py` (54 tests, against fakes and
never against the venue). **Not confirmed by the owner**: the owner approved the audit's recommendations in
general, not this design, and in particular the alert-only default for a live-but-stuck engine.

## D14 — The grid gets one venue-side reduce-only stop; D13's reaffirmation is narrowed, not reversed

**Decided:** (owner requirement, 2026-09-17) *"程序退出、电脑断网时，已有网格仓位仍有交易所侧的灾难保护；保护
随净仓变化正确更新，并经过确认"*. Implemented as `LiveEngine._ensure_grid_stop`. The refusal recorded in
D13 stands for what it was actually about — **a pair of static standing stops** — and no longer as "no
exchange-side grid stop exists that is safe".

**Consequence:**

- **One stop, reduce-only, position-linked.** Identity `wkg-gs-*` (distinct from the trend's `wkg-sl-*`),
  trigger from `_grid_exposure_stop(leg, net)` — the same boundary the in-process disaster check uses —
  closing side only, quantity `|net| + one grid level`. A replacement must be **confirmed standing** (side,
  trigger within half a tick, reduce-only, quantity covering) before any superseded stop is cancelled.
- **Fail-closed and loud.** An unconfirmed arm sets the account safety latch (so the next session cannot
  start), emits `grid_stop_unprotected`, and retries every tick; the open grid keeps running under the
  in-process check, because force-closing a healthy grid over one failed signed write would turn an API error
  into a trading decision.
- **A filled stop is detected from `executed_qty`, not from absence.** A cancelled stop is re-armed; a filled
  one ends the session through the existing `disaster_stop` path (cancel the book, flatten, cooldown).
- **Protective orders are never handed to the grid planner.** `weekend_grid_bot.grid.plan` cancels any order
  it cannot map to a level, and a stop sits outside the range by construction; without the filter the stop
  would be cancelled every other tick (§39.3). This was found by this work, not by a test that already
  existed.
- **Live-only by capability, not by preference** (`supports_venue_protection` = live *and* venue execution
  layer). Replay and mock backends are unchanged, so every recorded backtest number stays comparable — and,
  equally, **no backtest measures this stop**.
- **The watchdog checks it independently** while the engine is alive (`grid_stop_missing` /
  `grid_protection_unreadable`) and still never mutates an account a live engine owns.
- **Residual window:** up to one tick (≤120 s) after a fill, and the stop cannot exist before the grid holds
  inventory at all. §39.5 lists these and the assumed venue semantics (reduce-only honoured, over-quantity
  capped) that only a real venue can confirm.

**Provenance:** `owner` for the requirement (2026-09-17); `inferred` for the construction, which is mine and
**not confirmed by the owner** — it is `measured`/tested in
`docs/STRATEGY_RESEARCH_FINDINGS_20260914_RANGE_TREND_DISCRIMINATOR.md` §39 and
`live_trading/tests/test_grid_venue_stop.py` (26 tests against fakes; never against the venue), and it changes
`docs/EXECUTION_SAFETY.md` from a refusal into a construction with stated limits.

## D15 — The inventory's byte row measures tracked content, not the checkout

**Decided:** (agent, 2026-09-17, executing the audit's §9 item 5, "换行检查可跨平台通过") The
tracked-byte total is the sum of each tracked regular file's **LF-normalised** content length,
defined once in `scripts/update_inventory.py:content_bytes` and loaded by
`scripts/check_doc_truth.py` rather than reimplemented there.

**Consequence:**

- **The number is a property of the repository.** Summing each file's size on disk measured the
  checkout: this repository has no `.gitattributes` and inherits `core.autocrlf=true`, so the same
  committed blob is CRLF in one checkout and LF in another. The audit's fresh clone measured 76,506
  bytes more than the documented total across 531 files with no content difference, and the check
  failed there while passing here.
- **The convention is stated where the number is.** §1 of `docs/CURRENT_STATE_INVENTORY.md` now says
  the row counts content bytes as git stores them, because "bytes" alone was previously ambiguous
  between content and worktree footprint.
- **No future reader may "restore" the on-disk total.** Both sides of the check share one definition,
  and a test forbids either script measuring this row from on-disk sizes. The previous two copies
  agreed with each other, which is exactly why the wrong definition survived: the checker was
  confirming the writer instead of the repository.
- **The recorded total dropped with no content change** (10,312,066 → 10,225,088 at this commit).
  That is the fix, not drift, and it is the only documented number this change moves.

**Provenance:** `inferred` — from the audit's own §7 failure (a fresh clone failing
`inventory_counts` by 76,506 bytes of line endings), reproduced here before the fix in a fresh
worktree of `9a35270` (documented 10,312,066 against measured 10,387,807), and pinned by
`scripts/test_update_inventory.py` and `scripts/test_check_doc_truth.py`. **Not confirmed by the
owner**: the requirement is the audit's §9 item 5; the normalising convention is mine.

## D16 — Funding is charged per settlement on the signed position; the stored baselines' model is reproduce-only

**Decided:** (agent, 2026-09-17, executing the audit's F10 finding) `funding_mode="directional"` is the default
replay model and the only one whose numbers should be quoted for a decision. It charges each real funding
settlement **once, in full**, on the signed position's notional at the settlement instant.
`legacy_absolute` — `abs(quantity) x baseline hourly rate`, charged every hour — is kept solely to reproduce the
stored reports, and it is not a conservative variant of the real cash flow.

**Consequence:**

- **The two owner windows move, in opposite directions.** At the same configuration (SHA-256
  `7d4d95b5…`, unchanged since §39.6), database snapshot and code: window A `+154.8153 %` → **`+138.9567 %`**
  (drawdown `−14.4114 %` → `−15.0023 %`), window B `+205.1102 %` → **`+211.4698 %`** (`−13.3684 %` →
  `−13.1198 %`). Quote the directional pair; the older pair overstates A and understates B.
- **"The backtest was optimistic" is the wrong conclusion.** Real funding cost 2.18× the baseline rate over
  2020-2022 and 0.67× over 2023-2026, so the fixed baseline flattered one window and penalised the other. A
  wrong cash flow is not a conservative one, which is exactly what the audit's F10 said.
- **The edge survives the correction on both windows** (+138.96 % with a −15.00 % drawdown; +211.47 % with a
  −13.12 % drawdown), and **decisions are unaffected**: fills, leg counts, events and errors are identical
  (1424/2194 fills, 260/405 events, 0 errors). Funding is a cost applied to equity, not an entry or exit trigger;
  only fees move slightly where equity-dependent risk caps size against a lower equity path.
- **A funding series is per settlement.** Charging or spreading an entry as an hourly rate is a defect, not a
  simplification. The first version of this model did exactly that (eightfold) and the *measurement* caught it —
  the mechanism text and the unit tests agreed with each other while describing the wrong cash flow
  (findings §42.12).
- **Boundaries unchanged**: the simulator still fills a limit order fully at the stated price on a touch, the
  mock tick is 1, `available_margin()` reports total equity rather than free margin, and no venue grid stop exists
  in a backtest.

**Provenance:** `recorded` — the audit's L probe and the end-to-end re-runs are both kept with their identities
(findings §42.9, §42.12; reports in `.local-evidence/strategy-research/_f09f10-replay/`; 18 tests in
`live_trading/tests/test_prelive_audit_f10.py`), and the effects are `measured` rather than estimated.
**Not confirmed by the owner**: the requirement is the audit's F10 finding; the settlement model is mine.

## Candidates not yet confirmed

These were reconstructed from the repository and need an owner decision before
they can be recorded as decisions. **On 2026-09-13 the owner said they could not
answer them because the tree has changed too many times** — so the repository was
searched for evidence instead. Findings are recorded in §"Evidence of past
activity" below. Two of the three questions are now answered from local state
rather than memory.

1. **Was the weekend grid bot ever used with real capital?** — partially
   answered: see E1.
2. **Is the integrated engine running anywhere?** — answered for what can be
   observed locally: see E2. Whether it runs on another machine is not knowable
   from this repository.
3. **Are the `origin/phase3/*` research branches deliberate or abandoned?**
   — narrowed, not closed; see E4. The premise was wrong: there are **14**, not
   12, and **12 of the 14 are already merged into `main`**, so most of them are
   names rather than outstanding work. The question now concerns exactly two:
   `phase3/admission-regime-decomposition-p3-7b` and
   `phase3/strategy-lineage-equivalence-p3-7c`.

## Evidence of past activity

Recorded 2026-09-13 from local state, because these questions were not answerable
from memory. Each finding states what it shows and what it does not.

### E1 — Real orders are gated off by two independent checks; current config is dry-run

`live_trading/run_live.py:55-59` defaults `dry_run = True` and requires **both**
`--live` **and** `runtime.live_confirm = true` in the config before it will place
a real order, otherwise it refuses with `parser.error`. The weekend bot has the
equivalent guard at `bot.py:211` and `bot.py:1952`.

The `live_config.json` on disk has `runtime.dry_run = True` and
`runtime.live_confirm = False`.

**Shows:** the configuration on this machine cannot place a real order, and the
code makes that hard rather than incidental.
**Does not show:** whether this config was in force during any earlier period, or
whether a live config exists elsewhere. The file is gitignored and untracked, so
it has no history.

### E2 — The large local event log is replay output, not live operation

`output/logs/live_events.jsonl` is 169 MB, 1,289,054 records, and its newest
record is `2026-09-13T01:43:57Z`. That mtime initially suggested something was
running. It is not live trading:

- the records evaluate simulated times `2026-01-01 → 2026-08-15` while carrying
  wall-clock stamps `2026-08-20 → 2026-09-13`, a skew of weeks;
- the composition is 1,193,575 `stop_loss_replaced` records explicitly tagged
  `reason: "dedupe"`, plus replay decision and grid-lifecycle events;
- `live_trading/replay_engine.py:456-458` records that the replay harness
  deliberately keeps writing to this live log path.

**Shows:** the integrated engine has been run locally, repeatedly, in replay or
dry-run mode, up to 2026-09-13.
**Does not show:** live operation. It is the replay harness writing to a shared
path — a known confusion, since the file is named like a live log.

### E3 — Two real defects are visible in that log, both now fixed

The log is the repository's only record of what actually failed at runtime, so it
is worth reading rather than counting:

| Finding | Count | When | Status in current code |
| --- | ---: | --- | --- |
| `TypeError: replay_log_event() got multiple values for argument 'kind'` | 30,549 | 2026-09-01 | **Fixed.** `replay_engine.py:461` now takes `*event_args, **event_kwargs`, which cannot raise this. |
| `stop_loss_place_failed` for ETH, each with `emergency_flatten: true` | 7 | 2026-08-28 | **Handled, not a defect.** `engine.py:1120-1136` catches, confirms an emergency flatten, and latches account safety if the flatten cannot be confirmed. Fail-closed by design. |

**Shows:** both signatures of real trouble were seen and both are addressed.
**Does not show:** whether the 7 ETH stop failures were on a real account. The
`safety_latch` and `emergency_flatten` machinery is execution-backend agnostic,
so the same records appear in replay. Given E1's gate, dry-run is the more likely
explanation, but that is an inference, not a measurement.

### E4 — Most `phase3/*` branches are already merged; two are not

Measured 2026-09-13 with `git branch -r --list 'origin/phase3/*'` and the same
command with `--no-merged main`:

- **14** `origin/phase3/*` branches exist on the remote.
- **12 of the 14 are already merged into `main`** — they are names, not
  outstanding work, and deleting them would lose nothing that `main` does not
  already contain.
- **2 are not merged:** `phase3/admission-regime-decomposition-p3-7b`
  (`46c0b06`, 2026-08-31) and `phase3/strategy-lineage-equivalence-p3-7c`
  (`cc4abb2`, 2026-08-31). These are the only ones whose work exists nowhere
  else.

This corrects a figure that four documents repeated: they said 12 branches, which
is the merged count, not the total. The error was in the direction that matters —
it made the phase3 line look entirely unintegrated when most of it is in `main`.

**Shows:** the branch question is much smaller than it appeared, and it is
answerable from the repository rather than needing the owner. It also shows why
"12" was wrong: the number was copied between documents without ever being
re-derived.
**Does not show:** whether the two unmerged branches are wanted. Merged is not
the same as wanted, and unmerged is not the same as abandoned — a branch can be
superseded by a different implementation on `main`. That judgement still needs
the owner, and it is a decision about two names rather than fourteen.

No branch has been deleted. Branch topology is deliberately not checked in CI:
remote refs change on any fetch, so a failure would report someone else's push
rather than a defect here. Re-derive the figures with the two commands above.

**Decision recorded 2026-09-13: leave every branch in place.** The owner was
offered removal of the 12 merged `origin/phase3/*` branches and declined, along
with the wider ~90 unmerged remote branches. Nothing was pushed or deleted. The
open question below is therefore still open by choice, not by omission — it is a
decision about two names, and the merged twelve are harmless where they are.

**All 90 unmerged branches were then measured**, in
`docs/BRANCH_CENSUS_20260913.md` (read-only; nothing deleted). The result narrows
the question further and corrects it: **84** are `SUPERSEDED_OVERLAP` — every file
they touch is a file `main` changed *afterwards* — and **6** touch a file `main`
never touched. Only two of those six are the `phase3` pair; the other four were
not previously known to hold unique files. So "the question concerns exactly two"
was true of `phase3` and too narrow for the repository as a whole.

### What is still unanswerable from the repository

- Whether the six branches holding unique files
  (see `docs/BRANCH_CENSUS_20260913.md` §3) should be merged, kept, or dropped.
  Content is now identified; intent is not recoverable from the repository.
- Whether the engine operates on any machine other than this one.
- What `live_config.json` contained at any earlier date; it is untracked, so
  there is no history to consult.
- Whether the 7 ETH stop-loss failures in E3 were on a real account. The
  fail-closed machinery is execution-backend agnostic, so the same records
  appear in replay, and E1's gate makes dry-run the more likely explanation —
  but that is an inference, not a measurement.

Reconstructing these would need either an owner statement or access to machines
and accounts outside this repository.
