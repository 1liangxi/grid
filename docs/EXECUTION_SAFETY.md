# Execution safety boundary

## SoDEX guarantees used by the controller

The local SoDEX REST documentation defines price/quantity precision, tick and
step filters, minimum quantity, and minimum notional. Production writes are
normalized and validated against the `/markets/symbols` response immediately
before they are sent.

The documentation only requires `clOrdID` to be unique among currently open
orders and explicitly permits reuse after an order is filled. It does **not**
document request-level idempotency. A lost signed-write response is therefore
not retried blindly. The controller searches open orders and recent trades by
the original identity and leaves an unresolved write in an ambiguous, latched
state instead of assuming absence.

## Trend protection

Trend entry state is persisted before sending. The controller reconciles the
terminal IOC order state from order history before accepting cumulative
`executedQty`/`executedValue` (with trades and position as cross-checks), derives the stop side
from the entry side, sends a reduce-only position stop for the confirmed
quantity, and confirms that stop before marking the position protected. A
confirmed fill that cannot be protected is closed with a known-side,
reduce-only market order. Failure to confirm that close raises the account
safety latch.

An active trend is protected only when exactly one canonical `wkg-sl-*` order
is stably visible with the correct side, trigger, reduce-only flag, and
quantity. Duplicate or stale bot stops are canceled once and their identities
must remain absent across repeated snapshots. If the canonical stop trades
during confirmation, the position is reconciled as a close and no active trend
leg is created.

## Grid catastrophic protection

SoDEX documents native reduce-only position stops for an existing position and
global position stops without quantity. A neutral grid can change inventory
quantity and direction as its orders fill, so **a pair of standing stops is not
the answer**: one side can be invalid when placed, can become stale as inventory
changes, and a non-reduce-only standalone stop can open the opposite position.
That objection is why an earlier version of this document refused to synthesize
any exchange-side grid stop at all. The refusal was right about the *naive*
construction and wrong about the conclusion: a single, position-linked,
reduce-only stop does not have those failure modes. The controller therefore
keeps exactly one such stop standing while the grid holds inventory.

`LiveEngine._ensure_grid_stop` runs every tick the grid leg is open (live only)
and enforces:

* **one** stop, identity `wkg-gs-<coin>-<ts>-<rand>`, distinct from the trend's
  `wkg-sl-*` so neither leg's cleanup can cancel the other's protection;
* **reduce-only**, so it can never open the opposite position;
* **position-linked** — the trigger is `_grid_exposure_stop(leg, net)`, the same
  boundary the in-process disaster check uses, recomputed from the live net
  position every tick;
* **over-covering** — quantity is `|net| + one grid level`, so a fill between
  ticks cannot leave part of the position uncovered, while a *downward* move in
  inventory does not churn orders;
* **confirmed** — a replacement must be observed standing (correct side, trigger
  within half a tick, reduce-only, quantity covering) before any superseded stop
  is cancelled (make-before-break);
* **fail-closed** — if it cannot be confirmed, the account safety latch blocks
  the next session from starting, a `grid_stop_unprotected` critical
  notification is emitted, and the attempt repeats every tick. The open grid
  keeps running under the in-process check, because force-closing a healthy grid
  over one failed signed write would turn an API error into a trading decision.

A stop that fires is detected from order history (`executed_qty > 0`), not from
its absence: a *cancelled* stop is re-armed, a *filled* one ends the grid session
through the existing `disaster_stop` path (cancel remaining orders, flatten,
cooldown). The identity and trigger are persisted with the leg, so a restart
adopts a stop that is still standing instead of placing a second one.

**Cover is the inventory a blackout can reach, not the inventory a tick can
see.** The first version covered `|net| + one grid level`, which assumes the
process is alive to re-arm. A machine that is off leaves its rungs resting at the
exchange and every one that *increases* the position can fill: starting from one
unit with three resting buys, the position reaches four while the stop covered
two, and two units are left after it fires (audit finding F04). The cover is now
`|net| + every resting non-reduce-only order on the increasing side + one level`,
so one trigger is enough for the worst case the book can produce; nothing
re-places those rungs while the process is gone, which is what makes a single
pass over the book the whole reachable set. Reducing-side orders are excluded:
they cannot deepen the exposure.

**While protection cannot be confirmed, the increasing side is pulled.** A stop
the engine cannot confirm leaves the leg running under the in-process check (a
transient signed-write failure must not become a trading decision), but
`grid_stop_unprotected` also cancels the resting orders that could deepen the
position and records `grid_increase_orders_pulled`; if that cancel is not
confirmed either, `grid_increase_orders_unpulled` says so. Normal reconciliation
re-places the pulled rungs once a stop stands again.

The residual this does not remove: a stop that fires during a total blackout
closes the position, and any rung still resting can re-open one with no stop
behind it. That is bounded by the restart — the fired stop is detected from order
history, the session ends through `disaster_stop` (cancel the book, flatten,
cooldown), and the watchdog reports a missing stop if none is standing — but
until the process runs again, the exposure is whatever the venue did on its own.

The fallback inside the trading process remains, unchanged: an independent
low-frequency risk check followed by cancel-all and reduce-only flatten.
Captured grid order identities must be stably absent and a flat position must
have close-order evidence or consecutive zero observations. If either cannot be
confirmed, the grid leg remains tracked, new entries are latched off, and a
`grid_loss_of_control` critical notification is emitted.

**This stop is armed only when the process is live and the execution backend is
the venue layer** (`supports_venue_protection`). Replay and mock backends keep
their previous behaviour, so the recorded backtest numbers are unchanged by
construction and stay comparable — a live-only safety net, not a strategy
change.

## Out-of-process watchdog

The in-process fallback lives in the process whose death is the emergency, and
the venue stop above is armed *by* that process. `live_trading/watchdog.py`
(`python -m live_trading.run_watchdog`) is the second process. It holds no
strategy state, never opens a position, and never changes account settings.

Liveness is decided from the trading PID-file lock, not from the state file: the
engine creates `output/live_trading.lock` before it can mutate anything and
removes it on a clean exit, so an acquirable lock plus a tracked leg means no
process is managing that position. The state file's wall-clock `heartbeat_utc`
is a cross-check that also distinguishes "gone" from "alive but stuck", since
the two have different safe answers:

* owner gone → cancel the captured identities, confirm them stably absent,
  reduce-only flatten, confirm flat, then latch;
* owner alive but past the hard heartbeat threshold → alert only, unless the
  operator passes `--act-when-owner-alive`, because two writers on one book is
  its own hazard.

Acting is refused outright when the state file is unreadable, corrupt, or does
not say `dry_run: false`: unknown state is never grounds to touch an account.

**Acting requires taking the account, not observing it.** Watching the trading
lock and then acting is a race: a supervisor can restart the trading process in
the gap, take the lock, and both processes write the same account (audit finding
F06). The watchdog therefore calls `acquire_account_control()` on the *trading
lock before it touches anything*. A live owner can never be displaced, so it
reports `account_control_unavailable` and does nothing; a dead owner's lock is
reclaimed, and while the watchdog holds it a restart simply fails to acquire and
exits. It releases the account in a `finally`, which is what lets the operator
start the engine again. The other half of the same rule is on the engine side:
every mutating entry point calls `_require_account_control()` and, if the lock no
longer names its own PID, latches, reports `account_control_lost` and stops
writing rather than racing whoever took the account.
Every protection writes two latch records — `output/watchdog_latch.json`, which
every entry attempt reads, and the state file's `account_safety_latched` flag,
which startup restore reads — so neither a revived process nor a restart can
silently resume entries. Recovery is explicit:
`python -m live_trading.run_watchdog --live --clear-latch` requires a clean
exchange read and removes both.

A tracked trend leg is left alone while a `wkg-sl-*` order is visible, because
the venue already owns that downside and replacing a stop the position was built
around is not protection. That check is existence-only (identity prefix, from
the same read the engine's own confirmation uses); it does not re-validate side,
quantity or trigger.

With a live connection the watchdog also performs the **independent protection
check** the venue stop needs: while the engine is running and a tracked grid leg
holds inventory, it verifies that a `wkg-gs-*` order is visible and reports
`grid_stop_missing` / `grid_protection_unreadable` otherwise. That check never
mutates anything — a live engine owns the account, and the engine's own latch is
what blocks the next session; the point is that a *missing stop is noticed by a
second process*, not by the one that failed to place it. Without `--live` there
is no connection, so the check is skipped rather than assumed to pass.

Two operational limits belong here, not in a runbook nobody reads. First, **the
watchdog is an entry point, not a service**: nothing in this repository
schedules it, so the deployed protection is only as good as the supervisor the
operator puts around it. Second, it requires `--live` and
`runtime.live_confirm = true` for any mutation, so an unconfigured installation
reports and never acts.

## Starting, stopping and recovering

The configuration is validated before anything connects. `run_live.py` calls
`validate_live_config` (`live_trading/config_validation.py`) and **refuses to
start with exit code 2** when any check fails: a value the engine reads is
missing or unusable; a fraction is outside the range where the arithmetic means
something; a value the engine branches on is not in its documented set (a
`margin_mode` that is not exactly `isolated` silently means cross margin); or a
key no code reads exists, which is a typo or a leftover. `--config PATH` selects
the file; the deployment identity recorded in state and logged at startup
carries its name and SHA-256, never its contents.

```bash
# normal supervised start (dry-run first, always)
python -m live_trading.run_live --dry-run --loop
python -m live_trading.run_live --live --loop          # needs live_confirm = true
python -m live_trading.run_watchdog --live --loop      # a SEPARATE process

# sizing check, read-only: venue minimums and the capital they require
python -m live_trading.run_live --symbols

# stop
#   Ctrl-C / kill the trading process. Its lock disappears with it, which is
#   what lets the watchdog act; the venue-side grid stop stays standing, because
#   it is an exchange order rather than a local one.
python -m live_trading.run_watchdog --status           # confirm what the venue holds

# recovery, in this order
python -m live_trading.run_watchdog --live --clear-latch          # after a watchdog action
python -m live_trading.run_live --live --clear-account-safety-latch
python -m live_trading.run_live --flatten --live                  # last resort, closes everything
```

Both clears require a *clean exchange read* (no unmanaged positions or orders)
and both are explicit: no normal tick clears a latch, because a transiently
clean read is not operator intent. `--flatten` is a real account mutation and
requires `--live` plus `live_confirm`.

### Sizing the account before it trades

`--symbols` is read-only by construction: it resolves each symbol, reads the
ticker, prints the venue's `minNotional` / `minQuantity` / `marketMinQuantity` /
`stepSize` / `tickSize` per coin, and computes what this configuration requires
**at its configured leverage**:

```
per-level notional = capital x leverage / levels        (levels = 10 for BTC/ETH)
required capital   = max(minNotional x levels / leverage,
                         minQuantity x price x levels / leverage)
```

Exit codes: `0` sufficient, `3` the account is too small (with the required
number in the JSON), `2` the read failed — a failed read never looks like a pass.
It reports `required_capital_at_leverage_1` beside the leverage-scaled number on
purpose, and it warns when a grid level would be smaller than
`marketMinQuantity`, because the flatten and stop paths use reduce-only **market**
orders: inventory below that floor could not be closed in one order.

**Raising leverage to make a small account fit is not a fix.** Required capital
falls as leverage rises, and §35 measured that the extra notional lands on the
grid leg — the leg that carries the drawdown. The command exists so the shortfall
is visible as a capital number rather than absorbed as extra risk.

### Supervising both processes

The repository ships unit templates, not an installed service:

* `deploy/systemd/wkg-live.service` — the trading process;
* `deploy/systemd/wkg-watchdog.service` — the watchdog, as its **own** unit.

Both `Restart=always` with no start limit: a watchdog that has given up is not a
watchdog, and a restart loop is safe because the engine latches on its own when
something is genuinely wrong. The watchdog unit deliberately has **no**
`PartOf=`/`BindsTo=` link to the trading unit — such a link would stop the
watchdog exactly when it is needed. They use separate instance locks
(`live_trading` / `dry_run` and `watchdog`), so both can run at once.

Install (replace `<REPO>`, `<USER>`, `<PYTHON>`; keep the units in the repository
so their text is reviewed like any other change):

```bash
sudo install -m 0644 deploy/systemd/wkg-live.service deploy/systemd/wkg-watchdog.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now wkg-live.service wkg-watchdog.service
systemctl status wkg-live.service wkg-watchdog.service
journalctl -u wkg-live -u wkg-watchdog -n 50 --no-pager
```

On Windows, the equivalent is two Task Scheduler entries (a task cannot be a
service dependency, so the same rules apply by hand):

```powershell
schtasks /create /tn WKG-live /sc onstart /ru SYSTEM /rl highest `
  /tr "\"<PYTHON>\" -m live_trading.run_live --live --loop"
schtasks /create /tn WKG-watchdog /sc onstart /ru SYSTEM /rl highest `
  /tr "\"<PYTHON>\" -m live_trading.run_watchdog --live --loop --interval-seconds 30"
```

Stopping the trading task must **not** stop the watchdog task: that is the whole
point of the pair. `journalctl`'s equivalent is the application's own bounded
event log (`output/logs/live_events.jsonl`, 64 MiB with five rotations), whose
rotation family is the only log that is guaranteed bounded.

### The drills that must be run once, on the live account

Implementation is not verification. Before the account runs unsupervised, three
things have to be *observed* rather than assumed:

1. **Restart with a position open.** Stop the trading process while the grid
   holds inventory, confirm the venue still shows the `wkg-gs-*` stop, restart,
   and confirm the engine adopts the same stop identity instead of arming a
   second one and does not enter again on top of the position.
2. **Protection failure.** Cancel the venue stop by hand while the engine runs.
   Expect `grid_stop_unprotected` from the engine, `grid_stop_missing` from the
   watchdog, and a re-armed stop on the next tick; then clear the latch
   explicitly.
3. **Process loss.** Kill the trading process with a position open and watch the
   watchdog flatten and latch (or, if the trend leg is the one open, watch it
   report and leave the venue stop alone). This is the only way to know the
   ladder's `owner_gone` branch works against a real lock file and a real book.
