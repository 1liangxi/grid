"""Grid(3%) + trend-switch backtest on BTC 1m (2025-01 ~ 2026-08).

State machine per 1m bar:
  grid  : neutral grid centered at entry price, width = 2*range_pct.
          When a 1m CLOSE leaves [lower, upper] -> flatten grid inventory
          (taker), open a trend position in the breakout direction.
  trend : position with fixed stop / take-profit (both relative to entry).
          On exit -> re-anchor a new grid centered at the exit price.

Usage:
  python scripts/grid_trend_switch_test.py --weeks 2   # smoke
  python scripts/grid_trend_switch_test.py             # full run
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from regime_research import load_1m  # noqa: E402

CAP = 10_000.0
NL = 21
MAKER_FEE = 0.0001
TAKER_FEE = 0.0004
HOURLY_FUNDING = 0.0000125  # 0.00125%/h, both sides pay
SKIP_BAND = 0.25
CN_TZ = "Asia/Shanghai"


def _wrap_result(cash, capital, inventory, c_arr, fees, realized, funding_total,
                 trips, n_buys, n_sells, equity, trend_trades, switches):
    end_price = float(c_arr[-1])
    if inventory > 0:
        cash += inventory * end_price
    elif inventory < 0:
        cash += inventory * end_price
    net_pnl = cash - capital
    eq = np.array(equity)
    peak = np.maximum.accumulate(eq)
    max_dd = float(np.max((peak - eq) / peak)) if len(eq) else 0.0
    return {
        "net_pnl": net_pnl,
        "net_pnl_pct": net_pnl / capital * 100,
        "max_dd_pct": max_dd * 100,
        "fees": fees,
        "funding_total": funding_total,
        "trips": trips,
        "n_buys": n_buys,
        "n_sells": n_sells,
        "trend_trades": len(trend_trades),
        "trend_win": sum(1 for t in trend_trades if t["pnl"] > 0),
        "trend_pnl": sum(t["pnl"] for t in trend_trades),
        "switches": switches,
        "realized": realized,
        "trend_detail": trend_trades,
    }


def run_switch(
    o, h, l, c, ts,
    capital=CAP,
    n_levels=NL,
    range_pct=0.03,
    maker_fee=MAKER_FEE,
    taker_fee=TAKER_FEE,
    hourly_funding=HOURLY_FUNDING,
    skip_band=SKIP_BAND,
    trend_stop_pct=0.01,
    trend_tp_pct=0.02,
    trend_notional_pct=1.0,
    breakout_confirm_pct=0.0,
    allow_trend=True,
) -> dict:
    """One continuous run: grid <-> trend switching, no weekly sessions."""
    n = len(c)
    cash = capital
    fees = 0.0
    realized = 0.0
    funding_total = 0.0
    trips = 0
    n_buys = 0
    n_sells = 0
    switches = 0
    mode = "grid"

    center = float(o[0])
    lower = center * (1 - range_pct)
    upper = center * (1 + range_pct)
    levels = np.linspace(lower, upper, n_levels)
    spacing = float(levels[1] - levels[0])
    band = spacing * skip_band
    q = capital / n_levels / center
    buy_levels = {i for i, x in enumerate(levels) if x < center - band}
    sell_levels = {i for i, x in enumerate(levels) if x > center + band}
    long_qty = np.zeros(n_levels)
    long_cost = np.zeros(n_levels)
    short_qty = np.zeros(n_levels)
    short_proceeds = np.zeros(n_levels)
    inventory = 0.0

    t_side = 0.0
    t_entry = 0.0
    t_stop = 0.0
    t_tp = 0.0
    t_qty = 0.0
    t_open_ts = 0
    trend_trades: list[dict] = []

    equity = []
    prev = float(o[0])
    last_funding_hour = None

    def close_grid_inventory(price):
        nonlocal cash, fees, realized, inventory
        if inventory > 0:
            amt = price * inventory
            fee = amt * taker_fee
            realized += (amt - fee) - long_cost.sum()
            fees += fee
            cash += amt - fee
        elif inventory < 0:
            amt = abs(inventory) * price
            fee = amt * taker_fee
            realized += short_proceeds.sum() - amt - fee
            fees += fee
            cash -= amt + fee
        long_qty[:] = 0.0
        long_cost[:] = 0.0
        short_qty[:] = 0.0
        short_proceeds[:] = 0.0
        inventory = 0.0

    for t in range(n):
        lo, hi, close = float(l[t]), float(h[t]), float(c[t])
        now_ms = int(ts[t])

        if mode == "grid":
            # ---- down leg: close shorts (TP) or open longs ----
            for i in range(n_levels):
                if not (lo <= levels[i] < prev):
                    continue
                if i + 1 < n_levels and short_qty[i + 1] > 0:
                    amt = levels[i] * q
                    fee = amt * maker_fee
                    cash -= amt + fee
                    fees += fee
                    realized += short_proceeds[i + 1] - amt - fee
                    short_qty[i + 1] = 0.0
                    short_proceeds[i + 1] = 0.0
                    inventory += q
                    trips += 1
                    n_buys += 1
                    continue
                if long_qty[i] == 0 and i in buy_levels:
                    amt = levels[i] * q
                    fee = amt * maker_fee
                    cash -= amt + fee
                    fees += fee
                    long_qty[i] = q
                    long_cost[i] = amt
                    inventory += q
                    n_buys += 1
            # ---- up leg: close longs (TP) or open shorts ----
            for i in range(1, n_levels):
                if not (lo < levels[i] <= hi):
                    continue
                if long_qty[i - 1] > 0:
                    amt = levels[i] * q
                    fee = amt * maker_fee
                    cash += amt - fee
                    fees += fee
                    realized += (amt - fee) - long_cost[i - 1]
                    long_qty[i - 1] = 0.0
                    long_cost[i - 1] = 0.0
                    inventory -= q
                    trips += 1
                    n_sells += 1
                    continue
                if short_qty[i] == 0 and i in sell_levels:
                    amt = levels[i] * q
                    fee = amt * maker_fee
                    cash += amt - fee
                    fees += fee
                    short_qty[i] = q
                    short_proceeds[i] = amt - fee
                    inventory -= q
                    n_sells += 1

            # funding on grid inventory
            if hourly_funding and now_ms % 3_600_000 == 0 and now_ms != last_funding_hour:
                last_funding_hour = now_ms
                pay = abs(inventory) * close * hourly_funding
                cash -= pay
                funding_total += pay

            # ---- breakout -> switch to trend ----
            breakout = (
                close > upper * (1 + breakout_confirm_pct)
                or close < lower * (1 - breakout_confirm_pct)
            )
            if allow_trend and breakout:
                close_grid_inventory(close)
                t_side = 1.0 if close > upper else -1.0
                t_entry = close
                t_stop = t_entry - t_side * trend_stop_pct * t_entry
                t_tp = t_entry + t_side * trend_tp_pct * t_entry
                t_notional = capital * trend_notional_pct
                t_qty = t_notional / t_entry
                t_open_ts = now_ms
                fee = t_notional * taker_fee
                fees += fee
                if t_side > 0:
                    cash -= t_notional + fee
                else:
                    cash += t_notional - fee
                inventory = t_side * t_qty
                switches += 1
                mode = "trend"
                prev = close
                equity.append(cash + inventory * close)
                continue

        else:  # trend
            if t_side > 0:
                stop_hit = lo <= t_stop
                tp_hit = hi >= t_tp
            else:
                stop_hit = hi >= t_stop
                tp_hit = lo <= t_tp
            exit_price = None
            if stop_hit:
                exit_price = t_stop
            elif tp_hit:
                exit_price = t_tp
            if exit_price is None:
                # funding on trend position
                if hourly_funding and now_ms % 3_600_000 == 0 and now_ms != last_funding_hour:
                    last_funding_hour = now_ms
                    pay = abs(inventory) * close * hourly_funding
                    cash -= pay
                    funding_total += pay
            else:
                amt = t_qty * exit_price
                fee = amt * taker_fee
                pnl = t_side * (exit_price - t_entry) * t_qty
                if t_side > 0:
                    cash += amt - fee
                else:
                    cash -= amt + fee
                    pnl = t_side * (exit_price - t_entry) * t_qty
                fees += fee
                realized += pnl
                trend_trades.append(
                    {
                        "entry": t_entry,
                        "exit": exit_price,
                        "side": t_side,
                        "pnl": pnl,
                        "win": pnl > 0,
                        "hours": (now_ms - t_open_ts) / 3_600_000,
                        "entry_ts": t_open_ts,
                        "exit_ts": now_ms,
                    }
                )
                inventory = 0.0
                # re-anchor grid at exit price
                center = exit_price
                lower = center * (1 - range_pct)
                upper = center * (1 + range_pct)
                levels = np.linspace(lower, upper, n_levels)
                spacing = float(levels[1] - levels[0])
                band = spacing * skip_band
                q = capital / n_levels / center
                buy_levels = {i for i, x in enumerate(levels) if x < center - band}
                sell_levels = {i for i, x in enumerate(levels) if x > center + band}
                long_qty[:] = 0.0
                long_cost[:] = 0.0
                short_qty[:] = 0.0
                short_proceeds[:] = 0.0
                mode = "grid"
                switches += 1
                # the exit bar may also fill grid orders at the new levels
                prev = close
                equity.append(cash + inventory * close)
                continue

        prev = close
        equity.append(cash + inventory * close)

    return _wrap_result(
        cash, capital, inventory, c, fees, realized, funding_total,
        trips, n_buys, n_sells, equity, trend_trades, switches,
    )


def stats(rows: list[dict]) -> dict:
    if not rows:
        return {"n": 0}
    rets = pd.Series([r["net_pnl_pct"] / 100.0 for r in rows])
    eq = (1 + rets).cumprod()
    dd = float(((eq - eq.cummax()) / eq.cummax()).min())
    return {
        "n": len(rows),
        "cum": float((1 + rets).prod() - 1),
        "maxdd": dd,
        "avg": float(rets.mean()),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--weeks", type=int, default=None, help="smoke: first N weeks")
    args = parser.parse_args()
    t0 = time.time()

    df1m = load_1m("BTCUSDT")
    if args.weeks:
        start = df1m["ts_cn"].min()
        df1m = df1m[df1m["ts_cn"] < start + timedelta(weeks=args.weeks)]
    o = df1m["open"].to_numpy(dtype=float)
    h = df1m["high"].to_numpy(dtype=float)
    l = df1m["low"].to_numpy(dtype=float)
    c = df1m["close"].to_numpy(dtype=float)
    ts = df1m["ts_utc"].astype("int64").to_numpy() // 10**6
    print(f"bars={len(c)}  span={df1m['ts_cn'].min()} ~ {df1m['ts_cn'].max()}")

    configs = [
        ("range±1.5% stop1% tp2%", dict(range_pct=0.015, trend_stop_pct=0.01, trend_tp_pct=0.02)),
        ("range±3% stop1% tp2%", dict(range_pct=0.03, trend_stop_pct=0.01, trend_tp_pct=0.02)),
        ("range±3% +确认0.3% 仓30% 止损1.5% 止盈3%",
         dict(range_pct=0.03, trend_stop_pct=0.015, trend_tp_pct=0.03,
              trend_notional_pct=0.3, breakout_confirm_pct=0.003)),
        ("range±3% +确认0.5% 仓30% 止损1.5% 止盈3%",
         dict(range_pct=0.03, trend_stop_pct=0.015, trend_tp_pct=0.03,
              trend_notional_pct=0.3, breakout_confirm_pct=0.005)),
        ("range±3% +确认0.5% 仓50% 止损2% 止盈4%",
         dict(range_pct=0.03, trend_stop_pct=0.02, trend_tp_pct=0.04,
              trend_notional_pct=0.5, breakout_confirm_pct=0.005)),
        ("range±5% +确认0.5% 仓30% 止损2% 止盈4%",
         dict(range_pct=0.05, trend_stop_pct=0.02, trend_tp_pct=0.04,
              trend_notional_pct=0.3, breakout_confirm_pct=0.005)),
    ]
    sens = [
        ("range±3% stop0.5% tp2%", dict(range_pct=0.03, trend_stop_pct=0.005, trend_tp_pct=0.02)),
        ("range±3% stop1.5% tp2%", dict(range_pct=0.03, trend_stop_pct=0.015, trend_tp_pct=0.02)),
        ("range±3% stop1% tp1.5%", dict(range_pct=0.03, trend_stop_pct=0.01, trend_tp_pct=0.015)),
        ("range±3% stop1% tp3%", dict(range_pct=0.03, trend_stop_pct=0.01, trend_tp_pct=0.03)),
        ("range±3% stop1.5% tp3%", dict(range_pct=0.03, trend_stop_pct=0.015, trend_tp_pct=0.03)),
    ]

    print("\n=== switch strategy (grid+trend) ===")
    all_rows = []
    for label, kw in configs + sens:
        r = run_switch(o, h, l, c, ts, **kw)
        all_rows.append({"config": label, **r})
        print(
            f"{label:<28} pnl={r['net_pnl_pct']:>8.2f}%  maxDD={r['max_dd_pct']:>7.2f}%  "
            f"switches={r['switches']:>4}  trend_trades={r['trend_trades']:>3} "
            f"win={r['trend_win']}/{r['trend_trades']}  trend_pnl={r['trend_pnl']:>8.2f}  "
            f"trips={r['trips']}"
        )

    # baseline: pure grid (no switching), same range
    print("\n=== baselines ===")
    for rp_label, rp in (("range±1.5%", 0.015), ("range±3%", 0.03)):
        r = run_switch(o, h, l, c, ts, range_pct=rp, allow_trend=False)
        all_rows.append({"config": f"pure grid {rp_label}", **r})
        print(
            f"pure grid {rp_label:<10} pnl={r['net_pnl_pct']:>8.2f}%  maxDD={r['max_dd_pct']:>7.2f}%  trips={r['trips']}"
        )
    bh = (c[-1] / c[0] - 1) * 100
    print(f"buy&hold              pnl={bh:>8.2f}%")

    out = os.path.join(ROOT, "output", "grid_trend_switch_results.csv")
    pd.DataFrame(
        [
            {k: (v if k != "trend_detail" else len(v)) for k, v in row.items()}
            for row in all_rows
        ]
    ).to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
