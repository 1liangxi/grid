"""In-memory execution layer for fast historical replay."""

from __future__ import annotations

from typing import Any

from weekend_grid_bot.sodex_client import SIDE_BUY, SIDE_SELL


class MockClient:
    def __init__(
        self,
        symbol: str,
        symbol_id: int,
        tick_size: float = 1.0,
        maker_fee: float = 0.0,
        taker_fee: float = 0.0,
    ):
        self.symbol = symbol
        self.symbol_id = symbol_id
        self.symbol_info = {"tickSize": tick_size}
        self.client = self
        self.position = {"quantity": 0.0, "entry_price": 0.0}
        self.open_orders: list[dict[str, Any]] = []
        self.filled_clord_ids: set[str] = set()
        self.fill_sequence: list[str] = []
        self.fill_trace: list[dict[str, Any]] = []
        self.replay_time: Any = None
        self.fill_trace_sink: list[dict[str, Any]] | None = None
        self.current_mid = 0.0
        self._order_seq = 0
        self._market_seq = 0
        self.maker_fee = maker_fee
        self.taker_fee = taker_fee
        self.realized_pnl = 0.0
        self.fees = 0.0
        self.funding = 0.0
        self.turnover = 0.0
        self.fill_count = 0

    def get_ticker(self) -> dict[str, Any]:
        return {
            "last": self.current_mid,
            "bid": self.current_mid,
            "ask": self.current_mid,
            "mid": self.current_mid,
        }

    def position_info(self, symbol_id: int) -> dict[str, Any] | None:
        if abs(self.position["quantity"]) < 1e-12:
            return None
        return {
            "quantity": self.position["quantity"],
            "entry_price": self.position["entry_price"],
        }

    def recent_trade_clord_ids(self, limit: int = 100) -> set[str]:
        return set(self.filled_clord_ids)

    def _deterministic_clord_id(self, raw: Any) -> str:
        """Normalize replay-only order IDs so wall-clock timing cannot affect fills."""
        text = str(raw or "")
        if text.startswith("livegrid-"):
            return f"livegrid-{self.symbol}-{self._order_seq}"
        if text.startswith("wkg-sl-"):
            return f"wkg-sl-{self.symbol}-{self._order_seq}"
        return text or f"mock-{self.symbol}-{self._order_seq}"

    def place_orders(self, symbol_id: int, orders: list[dict[str, Any]]) -> dict[str, Any]:
        parsed = []
        for o in orders:
            self._order_seq += 1
            order = dict(o)
            order["orderID"] = self._order_seq
            order["clOrdID"] = self._deterministic_clord_id(order.get("clOrdID"))
            order["side"] = int(order.get("side", SIDE_BUY))
            order["price"] = float(order.get("price", 0))
            order["size"] = float(order.get("quantity", 0))
            self.open_orders.append(order)
            parsed.append(order)
        return {"orders": parsed, "count": len(parsed)}

    def cancel_order(self, symbol_id: int, order: dict[str, Any]) -> None:
        oid = order.get("orderID") or order.get("clOrdID")
        self.open_orders = [o for o in self.open_orders if (o.get("orderID") != oid and o.get("clOrdID") != oid)]

    def place_market_order(self, *, symbol_id: int, side: int, quantity: float, reduce_only: bool = False, cl_ord_id: str | None = None) -> dict[str, Any]:
        qty = float(quantity)
        if side == SIDE_SELL:
            qty = -abs(qty)
        elif side == SIDE_BUY:
            qty = abs(qty)
        if reduce_only:
            if self.position["quantity"] > 0:
                qty = -min(abs(qty), abs(self.position["quantity"]))
            elif self.position["quantity"] < 0:
                qty = min(abs(qty), abs(self.position["quantity"]))
            else:
                qty = 0.0
        if abs(qty) > 0:
            if cl_ord_id is None:
                self._market_seq += 1
                cl_ord_id = f"mkt-{self.symbol}-{self._market_seq}"
            self._apply_fill(
                qty,
                self.current_mid,
                cl_ord_id,
                self.taker_fee,
                order_kind="market",
                reduce_only=reduce_only,
            )
        return {"clOrdID": cl_ord_id}

    def _apply_fill(
        self,
        signed_qty: float,
        price: float,
        clord: str,
        fee_rate: float,
        *,
        order_kind: str = "market",
        reduce_only: bool = False,
    ) -> None:
        old = self.position["quantity"]
        old_entry = self.position["entry_price"]
        new_qty = old + signed_qty
        if old and (old > 0) != (signed_qty > 0):
            closed = min(abs(old), abs(signed_qty))
            self.realized_pnl += closed * (price - old_entry) * (1 if old > 0 else -1)
        self.turnover += abs(signed_qty) * price
        self.fees += abs(signed_qty) * price * fee_rate
        self.fill_count += 1
        if abs(new_qty) < 1e-12:
            self.position = {"quantity": 0.0, "entry_price": 0.0}
        else:
            if old == 0:
                self.position = {"quantity": new_qty, "entry_price": price}
            elif (old > 0) != (new_qty > 0):
                self.position = {"quantity": new_qty, "entry_price": price}
            else:
                # weighted average for same-direction increase, keep entry for reduce
                if (old > 0 and signed_qty > 0) or (old < 0 and signed_qty < 0):
                    total = abs(old) + abs(signed_qty)
                    self.position["entry_price"] = (old_entry * abs(old) + price * abs(signed_qty)) / total
                self.position["quantity"] = new_qty
        self.filled_clord_ids.add(clord)
        self.fill_sequence.append(clord)
        record = {
            "sequence": len(self.fill_trace) + 1,
            "replay_timestamp": self.replay_time,
            "coin": self.symbol,
            "clOrdID": clord,
            "side": SIDE_BUY if signed_qty > 0 else SIDE_SELL,
            "quantity": abs(float(signed_qty)),
            "fill_price": float(price),
            "order_kind": order_kind,
            "reduceOnly": bool(reduce_only),
            "position_before": float(old),
            "position_after": float(self.position["quantity"]),
        }
        self.fill_trace.append(record)
        if self.fill_trace_sink is not None:
            record = dict(record)
            record["sequence"] = len(self.fill_trace_sink) + 1
            self.fill_trace_sink.append(record)

    def unrealized_pnl(self) -> float:
        qty = float(self.position["quantity"])
        if abs(qty) < 1e-12:
            return 0.0
        return qty * (self.current_mid - float(self.position["entry_price"]))

    def accrue_funding(self, hourly_rate: float, *, directional: bool = False) -> None:
        """Charge (or pay) funding for this simulated minute.

        `directional=False` is the legacy model: it uses `abs(quantity)`, so
        **both** a long and a short pay a positive rate. That is not a
        conservative approximation of the usual settlement, it is a different
        cash flow -- the side that should receive is charged instead (audit
        finding F10, 2026-09-17; its probe pays 1 on each side for a 10,000
        notional at +0.01 %/8 h). With `directional=True` the signed position is
        used, so a long pays a positive rate and a short receives it: `funding`
        accumulates as a cost, and a rebate is a negative cost.

        The rate here is **per hour**, charged as the minute's sixtieth of it.
        That is the right shape for the configured baseline hourly rate and the
        wrong shape for a real funding *series*, whose entries are per-settlement
        amounts: `settle_funding` charges those once, at the settlement instant.
        """
        signed = float(self.position["quantity"])
        if abs(signed) < 1e-12 or self.current_mid <= 0:
            return
        quantity = signed if directional else abs(signed)
        self.funding += quantity * self.current_mid * hourly_rate / 60.0

    def settle_funding(self, rate: float) -> None:
        """Charge one funding settlement on the open position, in full.

        A real funding series holds the rate **per settlement** (8 h apart in this
        venue's data), not per hour. Charging such a rate as if it were hourly
        over-charges a held position eightfold; spreading it evenly across the
        interval is also wrong in both directions, because settlement charges
        whatever is open at the instant -- a grid that closed an hour earlier owes
        nothing, and one that opened a minute earlier owes the whole amount. So the
        amount is charged once, on the signed position's notional, at the instant.

        Sign convention matches `accrue_funding`: a positive rate is a cost for a
        long and a rebate for a short.
        """
        signed = float(self.position["quantity"])
        if abs(signed) < 1e-12 or self.current_mid <= 0:
            return
        self.funding += signed * self.current_mid * rate

    def process_limit_fills(self, bar: dict[str, float]) -> None:
        high = bar["high"]
        low = bar["low"]
        remaining = []
        for o in self.open_orders:
            side = o["side"]
            stop_price = o.get("stop_price")
            if stop_price is not None:
                triggered = (
                    side == SIDE_SELL and low <= float(stop_price)
                ) or (
                    side == SIDE_BUY and high >= float(stop_price)
                )
                if triggered:
                    pos_qty = float(self.position["quantity"])
                    qty = abs(pos_qty)
                    signed = -qty if pos_qty > 0 else qty
                    if qty > 0:
                        self._apply_fill(
                            signed,
                            float(stop_price),
                            str(o.get("clOrdID")),
                            self.taker_fee,
                            order_kind="stop",
                            reduce_only=True,
                        )
                    continue
                remaining.append(o)
                continue
            price = float(o["price"])
            qty = float(o["size"])
            if o.get("reduceOnly"):
                pos_qty = float(self.position["quantity"])
                if side == SIDE_BUY and pos_qty < 0:
                    qty = min(qty, abs(pos_qty))
                elif side == SIDE_SELL and pos_qty > 0:
                    qty = min(qty, abs(pos_qty))
                else:
                    remaining.append(o)
                    continue
            if side == SIDE_BUY and low <= price:
                self._apply_fill(
                    qty, price, str(o.get("clOrdID")), self.maker_fee,
                    order_kind="limit", reduce_only=bool(o.get("reduceOnly")),
                )
            elif side == SIDE_SELL and high >= price:
                self._apply_fill(
                    -qty, price, str(o.get("clOrdID")), self.maker_fee,
                    order_kind="limit", reduce_only=bool(o.get("reduceOnly")),
                )
            else:
                remaining.append(o)
        self.open_orders = remaining


class MockExecution:
    def __init__(self, config: Any, *, funding_mode: str = "directional"):
        """`funding_mode` selects the funding cash-flow model.

        `"directional"` (the default) charges a long a positive rate and pays a
        short, using the real per-coin funding series when one is supplied and
        charging each of its entries once at its settlement instant;
        `"legacy_absolute"` reproduces the stored reports, which charged both
        sides `abs(quantity) x rate` (audit finding F10).
        """
        if funding_mode not in {"directional", "legacy_absolute"}:
            raise ValueError(f"unknown funding_mode: {funding_mode!r}")
        self.clients: dict[str, MockClient] = {}
        self.states: dict[str, Any] = {}
        self.initial_equity = float(config.capital_total_usd or 400.0)
        fees = config.raw.get("fees", {})
        self.funding_hourly = float(fees.get("funding_baseline_hourly", 0.0))
        self.funding_mode = funding_mode
        self.funding_series: dict[str, Any] = {}
        # How many of each coin's funding events have been charged. Per coin,
        # because the coins' series start at different times.
        self.funding_settled: dict[str, int] = {}
        self.peak_equity = self.initial_equity
        self.max_drawdown = 0.0
        self.equity_curve: list[tuple[Any, float]] = []
        self.fill_trace: list[dict[str, Any]] = []
        self.replay_time: Any = None
        for i, coin in enumerate(("BTC", "ETH", "SOL")):
            client = MockClient(
                coin,
                i + 1,
                tick_size=1.0,
                maker_fee=float(fees.get("maker", 0.0)),
                taker_fee=float(fees.get("taker", 0.0)),
            )
            self.clients[coin] = client
            self.states[coin] = client
            client.fill_trace_sink = self.fill_trace

    def connect(self, set_leverage: bool = False) -> None:
        return None

    def set_replay_time(self, replay_time: Any) -> None:
        self.replay_time = replay_time
        for client in self.clients.values():
            client.replay_time = replay_time

    def get_fill_trace(self) -> list[dict[str, Any]]:
        return [dict(record) for record in self.fill_trace]

    def available_margin(self, coin: str | None = None) -> float:
        return self.equity()

    def equity(self) -> float:
        realized = sum(c.realized_pnl for c in self.clients.values())
        fees = sum(c.fees for c in self.clients.values())
        funding = sum(c.funding for c in self.clients.values())
        unrealized = sum(c.unrealized_pnl() for c in self.clients.values())
        return self.initial_equity + realized - fees - funding + unrealized

    def get_positions(self) -> dict[str, dict[str, Any] | None]:
        out = {}
        for coin, client in self.clients.items():
            out[coin] = client.position_info(client.symbol_id)
        return out

    def get_open_orders_for(self, coin: str) -> list[dict[str, Any]]:
        client = self.clients[coin]
        out = []
        for o in client.open_orders:
            out.append(
                {
                    "orderID": o.get("orderID"),
                    "clOrdID": o.get("clOrdID"),
                    "side": o.get("side"),
                    "price": int(float(o.get("price", 0))),
                    "size": float(o.get("size", 0)),
                    "stop_price": o.get("stop_price"),
                    "modifier": o.get("modifier"),
                    "reduce_only": bool(o.get("reduceOnly")),
                }
            )
        return out

    def get_open_orders(self) -> dict[str, list[dict[str, Any]]]:
        return {coin: self.get_open_orders_for(coin) for coin in self.clients}

    def cancel_all_open_orders(self, coin: str) -> int:
        client = self.clients[coin]
        n = len(client.open_orders)
        client.open_orders = []
        return n

    def flatten_position(self, coin: str) -> bool:
        client = self.clients[coin]
        pos = client.position_info(client.symbol_id)
        if not pos:
            return True
        qty = abs(pos["quantity"])
        side = SIDE_BUY if pos["quantity"] < 0 else SIDE_SELL
        client.place_market_order(symbol_id=client.symbol_id, side=side, quantity=qty, reduce_only=True)
        return True

    def place_stop_loss(self, coin: str, stop_price: float, quantity: float | None = None) -> dict[str, Any]:
        client = self.clients[coin]
        pos = client.position_info(client.symbol_id) or {}
        side = SIDE_BUY if float(pos.get("quantity", 0.0)) < 0 else SIDE_SELL
        order = {
            "clOrdID": f"wkg-sl-{coin}",
            "modifier": 2,
            "side": side,
            "type": 1,
            "timeInForce": 1,
            "price": 0.0,
            "quantity": quantity or 0.0,
            "stopPrice": stop_price,
            "reduceOnly": True,
        }
        result = client.place_orders(client.symbol_id, [order])
        placed = client.open_orders[-1]
        placed["stop_price"] = float(stop_price)
        return result

    def set_funding_series(self, coin: str, series: Any) -> None:
        """Supply the real **per-settlement** funding rates for one coin.

        The stored reports charged the *baseline hourly* rate for the whole
        window. Real funding changes sign, so a fixed positive rate is not
        conservative in either direction (audit finding F10). These entries are
        amounts per settlement, charged by `_settle_funding_events`, not rates per
        hour.
        """
        if series is None or len(series) == 0:
            self.funding_series.pop(coin, None)
            return
        sorted_series = series.sort_index()
        self.funding_series[coin] = sorted_series
        # A different series has a different event sequence; forget how far the
        # old one had been settled.
        self.funding_settled.pop(coin, None)

    def _funding_hourly_at(self, coin: str, when: Any) -> float:
        """The baseline hourly rate in force at `when` (series entries are per settlement)."""
        series = self.funding_series.get(coin)
        if series is None:
            return self.funding_hourly
        try:
            import pandas as pd

            moment = pd.Timestamp(when)
            if moment.tzinfo is None:
                moment = moment.tz_localize("UTC")
            index = series.index
            if getattr(index, "tz", None) is None:
                index = index.tz_localize("UTC")
            position = index.searchsorted(moment, side="right") - 1
            if position < 0:
                return 0.0
            spacing = self._funding_spacing_hours(coin)
            return float(series.iloc[position]) / spacing
        except Exception:  # noqa: BLE001 - an unusable series falls back, it does not guess silently
            return self.funding_hourly

    def _funding_spacing_hours(self, coin: str) -> float:
        """Hours between this coin's funding settlements (8 h on this venue)."""
        series = self.funding_series.get(coin)
        default = 8.0
        if series is None or len(series) < 2:
            return default
        deltas = series.index.to_series().diff().dropna()
        hours = deltas.dt.total_seconds().median() / 3600.0
        return float(hours) if hours and hours > 0 else default

    def _settle_funding_events(self, coin: str, client) -> None:
        """Charge every funding settlement the simulated clock has passed.

        Charged once per event, at the event, on the position open at that moment.
        The series starts at the provider's warm-up (`load_start`), so the first
        tick marks the earlier events as past rather than charging them: they
        happened before this run began.
        """
        series = self.funding_series.get(coin)
        moment = getattr(self, "replay_time", None)
        if series is None or moment is None:
            client.accrue_funding(self.funding_hourly, directional=True)
            return
        try:
            import pandas as pd

            stamp = pd.Timestamp(moment)
            if stamp.tzinfo is None:
                stamp = stamp.tz_localize("UTC")
            arrival = int(series.index.searchsorted(stamp, side="right"))
        except Exception:  # noqa: BLE001
            client.accrue_funding(self.funding_hourly, directional=True)
            return
        processed = self.funding_settled.get(coin)
        if processed is None:
            # Events before the run's first tick belong to the provider's warm-up
            # (`load_start`), not to this run. An event exactly at the first tick
            # is this run's: at that instant the position is open.
            processed = int(series.index.searchsorted(stamp, side="left"))
        elif processed > arrival:
            # The series was replaced under us; do not charge the new one's past.
            processed = arrival
        for index in range(processed, arrival):
            client.settle_funding(float(series.iloc[index]))
        self.funding_settled[coin] = arrival

    def set_bar(self, coin: str, bar: dict[str, float]) -> None:
        client = self.clients[coin]
        client.current_mid = float(bar["close"])
        if self.funding_mode == "directional":
            self._settle_funding_events(coin, client)
        else:
            client.accrue_funding(self.funding_hourly, directional=False)
        client.process_limit_fills(bar)

    def record_equity(self, ts: Any) -> None:
        equity = self.equity()
        self.peak_equity = max(self.peak_equity, equity)
        if self.peak_equity > 0:
            self.max_drawdown = min(
                self.max_drawdown,
                equity / self.peak_equity - 1.0,
            )
        self.equity_curve.append((ts, equity))

    def metrics(self) -> dict[str, float | int]:
        final = self.equity()
        return {
            "initial_equity": round(self.initial_equity, 4),
            "final_equity": round(final, 4),
            "return_pct": round((final / self.initial_equity - 1.0) * 100, 4),
            "max_drawdown_pct": round(self.max_drawdown * 100, 4),
            "realized_pnl": round(sum(c.realized_pnl for c in self.clients.values()), 4),
            "unrealized_pnl": round(sum(c.unrealized_pnl() for c in self.clients.values()), 4),
            "fees": round(sum(c.fees for c in self.clients.values()), 4),
            "funding": round(sum(c.funding for c in self.clients.values()), 4),
            "turnover": round(sum(c.turnover for c in self.clients.values()), 4),
            "fills": sum(c.fill_count for c in self.clients.values()),
        }
