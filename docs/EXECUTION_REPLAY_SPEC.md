# Execution replay specification

## Shared semantics

Production SoDEX execution and the deterministic emulator share
`live_trading.execution_semantics`: symbol filter normalization, order status
and terminal-state rules, cumulative execution value/average price,
terminal-entry reconciliation, and protective-stop outcomes. HTTP signing,
retry/reconciliation polling, and exchange payload parsing remain production
adapter responsibilities.

## Emulator scope

`live_trading.execution_emulator` maintains orders, open-order visibility,
terminal history, trades, positions, and deterministic client-order sequences.
Explicit scenarios can drive partial-to-filled, partial-to-expired, rejection,
accepted-but-ambiguous market/stop/cancel acknowledgement, delayed cancel visibility, delayed
position visibility, and quantity-specific or global protective stops.

Duplicate `clOrdID` submission is always observable: the emulator records it
and raises `DuplicateClientOrderId`, including after terminal history. This
strict policy intentionally does not emulate undocumented request-level
idempotency or terminal-ID reuse. Oversized reduce-only orders execute only the
reducible quantity; any remainder terminates as `EXPIRED`, keeping report,
trade, and position quantities identical.

It does not yet model order books, queue priority, slippage/liquidity from
historical bars, fees/funding, rate limits, liquidation, or every SoDEX error
payload. It is not connected to the default historical replay in Phase 1A.

## Deterministic scenario contract

Scenarios contain immutable transitions and integer snapshot lags. State only
advances through explicit method calls. The emulator uses deterministic
sequences and never reads wall time, random UUIDs, or the network; identical
initial metadata, scenario, and call sequence must produce identical snapshots.

## Phase 1B

Add a replay-facing adapter, map historical bars to explicit fill/trigger
scenarios, run MockExecution and emulator in comparison mode, and only then
consider opt-in replay wiring. The accepted default replay and artifact remain
unchanged until that equivalence is reviewed.

The Phase 1B adapter now provides an opt-in `legacy_mock_compatible` profile.
Its market reference is the bar close; limit buys cross on `low <= price`,
limit sells on `high >= price`, and stops use the same conditions as
`MockClient`. Within one bar, orders are traversed in insertion/order-ID order
and each fill updates the local position before the next order. This preserves
the existing mock same-bar behavior, including a later non-reduce-only order
being able to open the opposite side after an earlier stop.

Comparison reports separate structural fields (strategy event sequence, final
orders/positions, and fill identities where available) from accounting fields
(fills, turnover, PnL, fees, funding, equity, and drawdown). Historical reports
use a temporary output path; the default replay report path is never used by
comparison mode.

Comparison-only instrumentation is opt-in: replay calls `set_replay_time()` and
captures deterministic fill records with sequence, timestamp, coin, client ID,
side, quantity, price, order kind, reduce-only flag, and position before/after.
Generated entry/stop IDs are canonicalized only in comparison output; explicit
order identities remain unchanged.
