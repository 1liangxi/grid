"""Backtest a classic price grid on BTCUSDT weekend (and weekday) sessions."""

import os
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_CSV = os.path.join(ROOT, "data", "btc_15m.csv")
OUT_DIR = os.path.join(ROOT, "output")

CN_TZ = timezone(timedelta(hours=8))

DEFAULT = dict(
    capital=10_000.0,
    n_levels=21,
    range_pct=0.03,
    maker_fee=0.0001,  # 0.01% limit-order fills
    taker_fee=0.0004,  # 0.04% market close at weekend end
)


def load_data():
    df = pd.read_csv(DATA_CSV, parse_dates=["ts_utc", "ts_cn"])
    df = df.sort_values("ts_utc").reset_index(drop=True)
    return df


def build_sessions(df, weekday_start, length_days=2, n=30, end_before=None):
    """Sessions of `length_days` days starting on the given weekday (0=Mon..6=Sun).

    Uses Asia/Shanghai midnight boundaries. Only completed sessions are kept.
    """
    if end_before is None:
        end_before = datetime.now(CN_TZ)
    dates = pd.date_range(df["ts_cn"].min().normalize(), df["ts_cn"].max().normalize(), freq="D")
    sessions = []
    for d in dates:
        if d.weekday() != weekday_start:
            continue
        start = d.to_pydatetime().replace(tzinfo=CN_TZ)
        end = start + timedelta(days=length_days)
        if end > end_before:
            continue
        mask = (df["ts_cn"] >= start) & (df["ts_cn"] < end)
        sub = df[mask]
        if len(sub) < 2:
            continue
        sessions.append((start, end, sub))
    return sessions[-n:]


def run_session(
    session_df,
    capital,
    n_levels,
    range_pct,
    maker_fee,
    taker_fee=None,
    hourly_funding=0.0,
    stop_buffer=0.0,
    levels=None,
):
    if taker_fee is None:
        taker_fee = maker_fee
    start_price = float(session_df["open"].iloc[0])
    lower = start_price * (1 - range_pct)
    upper = start_price * (1 + range_pct)
    if levels is not None:
        levels = np.asarray(levels, dtype=float)
        n_levels = len(levels)
        # With custom absolute levels, stop-out bounds should follow the band
        # itself (levels[0] / levels[-1]), not the session-open relative band.
        lower = float(levels[0])
        upper = float(levels[-1])
    else:
        levels = np.linspace(lower, upper, n_levels)
    q = capital / n_levels / start_price

    filled = np.zeros(n_levels, dtype=bool)
    inventory = 0.0
    cost = 0.0  # cost basis of inventory
    cash = capital
    fees = 0.0
    realized = 0.0
    funding_total = 0.0
    max_inv_notional = 0.0
    inv_sum = 0.0
    inv_n = 0
    n_buys = 0
    n_sells = 0
    equity = []
    prev = start_price
    last_funding_hour = None
    stopped = False

    for _, row in session_df.iterrows():
        lo, hi, close = float(row["low"]), float(row["high"]), float(row["close"])

        # Down leg: price fell from prev to lo -> resting buys at levels in (lo, prev]
        for i in range(n_levels):
            if filled[i]:
                continue
            if lo <= levels[i] < prev:
                amount = levels[i] * q
                cash -= amount
                buy_fee = amount * maker_fee
                cash -= buy_fee
                fees += buy_fee
                inventory += q
                cost += amount
                filled[i] = True
                n_buys += 1

        # Up leg: price rose from low to hi -> sells at levels in (low, hi]
        for i in range(1, n_levels):
            if not filled[i - 1]:
                continue
            if lo < levels[i] <= hi:
                amount = levels[i] * q
                removed_cost = cost * (q / inventory)
                sell_fee = amount * maker_fee
                cash += amount
                cash -= sell_fee
                fees += sell_fee
                realized += amount - removed_cost - sell_fee
                inventory -= q
                cost -= removed_cost
                filled[i - 1] = False
                n_sells += 1

        prev = close
        equity.append(cash + inventory * close)
        max_inv_notional = max(max_inv_notional, inventory * close)
        inv_sum += inventory * close
        inv_n += 1

        # Perp funding: charged on held inventory at each hour boundary.
        ts = row["ts_utc"]
        if hourly_funding and ts.minute == 0 and ts.hour != last_funding_hour:
            last_funding_hour = ts.hour
            pay = inventory * close * hourly_funding
            cash -= pay
            funding_total += pay

        # Stop-out: price closed beyond the grid range (plus buffer) -> flatten and quit
        if stop_buffer and (
            close < lower * (1 - stop_buffer) or close > upper * (1 + stop_buffer)
        ):
            if inventory > 0:
                amount = close * inventory
                stop_fee = amount * taker_fee
                realized += amount - cost - stop_fee
                fees += stop_fee
                cash += amount - stop_fee
                inventory = 0.0
                cost = 0.0
            stopped = True
            break

    # Close any remaining inventory at the session end (market order)
    end_price = float(session_df["close"].iloc[-1])
    if inventory > 0:
        amount = end_price * inventory
        close_fee = amount * taker_fee
        realized += amount - cost - close_fee
        fees += close_fee
        cash += amount - close_fee
        inventory = 0.0
        cost = 0.0

    net_pnl = cash - capital
    equity = np.array(equity)
    peak = np.maximum.accumulate(equity)
    max_dd = float(np.max((peak - equity) / peak)) if len(equity) else 0.0
    high = float(session_df["high"].max())
    low = float(session_df["low"].min())

    return {
        "start_price": start_price,
        "end_price": end_price,
        "session_high": high,
        "session_low": low,
        "session_move_pct": (high - low) / start_price * 100,
        "session_return_pct": (end_price / start_price - 1) * 100,
        "n_buys": n_buys,
        "n_sells": n_sells,
        "round_trips": n_sells,
        "fees": fees,
        "funding_total": funding_total,
        "net_pnl": net_pnl,
        "net_pnl_pct": net_pnl / capital * 100,
        "buy_hold_pnl_pct": (end_price / start_price - 1) * 100,
        "max_dd_pct": max_dd * 100,
        "stopped": stopped,
        "max_inv_notional": max_inv_notional,
        "avg_inv_notional": (inv_sum / inv_n) if inv_n else 0.0,
    }


def run_long_live(
    session_df,
    capital,
    n_levels,
    range_pct,
    maker_fee,
    taker_fee,
    hourly_funding=0.0,
    stop_buffer=0.0,
    skip_band: float = 0.25,
    fill_missing: bool = False,
    fill_offset: float = 10.0,
    levels=None,
) -> dict:
    """Mirror the real bot (long mode): buys only on levels seeded below the
    deploy price (session open); the upper half never trades (dead layers).
    Optional fill-missing: below-mid levels above the price are bought on the
    first dip to `fill_offset` below the open.
    """
    start_price = float(session_df["open"].iloc[0])
    if levels is not None:
        levels = np.asarray(levels, dtype=float)
        n_levels = len(levels)
        lower, upper = float(levels[0]), float(levels[-1])
    else:
        lower = start_price * (1 - range_pct)
        upper = start_price * (1 + range_pct)
        levels = np.linspace(lower, upper, n_levels)
    spacing = float(levels[1] - levels[0]) if n_levels > 1 else 0.0
    band = spacing * skip_band
    mid = (lower + upper) / 2
    q = capital / n_levels / start_price

    buy_levels = [i for i, lvl in enumerate(levels) if lvl < start_price - band]
    missing = (
        [i for i, lvl in enumerate(levels) if lvl < mid and lvl > start_price + band]
        if fill_missing
        else []
    )
    fill_price = start_price - fill_offset
    fill_pending = bool(missing)

    costs = np.zeros(n_levels)
    cash = capital
    inventory = 0.0
    fees = 0.0
    realized = 0.0
    funding_total = 0.0
    n_buys = 0
    n_sells = 0
    stopped = False
    equity = []
    inv_sum = 0.0
    inv_n = 0
    max_inv = 0.0
    prev = start_price
    last_funding_hour = None

    def buy(i, price):
        nonlocal cash, inventory, fees, n_buys
        amt = price * q
        fee = amt * maker_fee
        cash -= amt + fee
        fees += fee
        inventory += q
        costs[i] = amt
        n_buys += 1

    def sell(i, price):
        nonlocal cash, inventory, fees, realized, n_sells
        amt = price * q
        fee = amt * maker_fee
        cash += amt - fee
        fees += fee
        realized += (amt - fee) - costs[i]
        inventory -= q
        costs[i] = 0.0
        n_sells += 1

    for _, row in session_df.iterrows():
        lo, hi, close = float(row["low"]), float(row["high"]), float(row["close"])

        if fill_pending and lo <= fill_price:
            for i in missing:
                buy(i, fill_price)
            fill_pending = False

        for i in buy_levels:
            if costs[i] > 0:
                continue
            if lo <= levels[i] < prev:
                buy(i, levels[i])

        for i in range(n_levels - 1):
            if costs[i] <= 0:
                continue
            if lo < levels[i + 1] <= hi:
                sell(i, levels[i + 1])

        prev = close
        equity.append(cash + inventory * close)
        max_inv = max(max_inv, inventory * close)
        inv_sum += inventory * close
        inv_n += 1

        ts = row["ts_utc"]
        if hourly_funding and ts.minute == 0 and ts.hour != last_funding_hour:
            last_funding_hour = ts.hour
            pay = inventory * close * hourly_funding
            cash -= pay
            funding_total += pay

        if stop_buffer and (
            close < lower * (1 - stop_buffer) or close > upper * (1 + stop_buffer)
        ):
            if inventory > 0:
                amt = close * inventory
                fee = amt * taker_fee
                realized += (amt - fee) - costs.sum()
                fees += fee
                cash += amt - fee
                inventory = 0.0
                costs[:] = 0.0
            stopped = True
            break

    end_price = float(session_df["close"].iloc[-1])
    if inventory > 0:
        amt = end_price * inventory
        fee = amt * taker_fee
        realized += (amt - fee) - costs.sum()
        fees += fee
        cash += amt - fee
        inventory = 0.0
        costs[:] = 0.0

    net_pnl = cash - capital
    equity = np.array(equity)
    peak = np.maximum.accumulate(equity)
    max_dd = float(np.max((peak - equity) / peak)) if len(equity) else 0.0
    high = float(session_df["high"].max())
    low = float(session_df["low"].min())
    return {
        "start_price": start_price,
        "end_price": end_price,
        "session_move_pct": (high - low) / start_price * 100,
        "buy_hold_pnl_pct": (end_price / start_price - 1) * 100,
        "n_buys": n_buys,
        "n_sells": n_sells,
        "round_trips": n_sells,
        "fees": fees,
        "funding_total": funding_total,
        "net_pnl": net_pnl,
        "net_pnl_pct": net_pnl / capital * 100,
        "max_dd_pct": max_dd * 100,
        "stopped": stopped,
        "max_inv_notional": max_inv,
        "avg_inv_notional": (inv_sum / inv_n) if inv_n else 0.0,
    }


def run_neutral_live(
    session_df,
    capital,
    n_levels,
    range_pct,
    maker_fee,
    taker_fee,
    hourly_funding=0.0,
    stop_buffer=0.0,
    skip_band: float = 0.25,
    levels=None,
    funding_mode: str = "both_pay",
) -> dict:
    """One-way neutral grid (SODEX-compatible: no simultaneous long+short).

    Seeds buys below the deploy price and non-reduceOnly sells above it; the
    account holds a single NET position whose sign flips with the price. Every
    level trades (no dead layers) but at any moment there is only one position.
    """
    start_price = float(session_df["open"].iloc[0])
    if levels is not None:
        levels = np.asarray(levels, dtype=float)
        n_levels = len(levels)
        lower, upper = float(levels[0]), float(levels[-1])
    else:
        lower = start_price * (1 - range_pct)
        upper = start_price * (1 + range_pct)
        levels = np.linspace(lower, upper, n_levels)
    spacing = float(levels[1] - levels[0]) if n_levels > 1 else 0.0
    band = spacing * skip_band
    q = capital / n_levels / start_price

    buy_levels = {i for i, lvl in enumerate(levels) if lvl < start_price - band}
    sell_levels = {i for i, lvl in enumerate(levels) if lvl > start_price + band}

    long_qty = np.zeros(n_levels)  # q when a long was opened by a buy at level i
    long_cost = np.zeros(n_levels)
    short_qty = np.zeros(n_levels)  # q when a short was opened by a sell at level i
    short_proceeds = np.zeros(n_levels)

    cash = capital
    inventory = 0.0  # signed net position (qty)
    fees = 0.0
    realized = 0.0
    funding_total = 0.0
    n_buys = 0
    n_sells = 0
    round_trips = 0
    stopped = False
    equity = []
    inv_sum = 0.0
    inv_n = 0
    max_inv = 0.0
    max_short = 0.0
    prev = start_price
    last_funding_hour = None

    for _, row in session_df.iterrows():
        lo, hi, close = float(row["low"]), float(row["high"]), float(row["close"])

        # down leg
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
                round_trips += 1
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

        # up leg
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
                round_trips += 1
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

        prev = close
        equity.append(cash + inventory * close)
        max_inv = max(max_inv, abs(inventory) * close)
        max_short = max(max_short, -min(inventory, 0.0) * close)
        inv_sum += abs(inventory) * close
        inv_n += 1

        ts = row["ts_utc"]
        if hourly_funding and ts.minute == 0 and ts.hour != last_funding_hour:
            last_funding_hour = ts.hour
            if funding_mode == "signed":
                pay = inventory * close * hourly_funding  # longs pay, shorts receive
            elif funding_mode == "short_pays":
                pay = -inventory * close * hourly_funding  # shorts pay, longs receive
            else:
                pay = abs(inventory) * close * hourly_funding  # both sides pay
            cash -= pay
            funding_total += pay

        if stop_buffer and (
            close < lower * (1 - stop_buffer) or close > upper * (1 + stop_buffer)
        ):
            if inventory > 0:
                amt = close * inventory
                fee = amt * taker_fee
                realized += (amt - fee) - long_cost.sum()
                fees += fee
                cash += amt - fee
            elif inventory < 0:
                amt = abs(inventory) * close
                fee = amt * taker_fee
                realized += short_proceeds.sum() - amt - fee
                fees += fee
                cash -= amt + fee
            long_qty[:] = 0.0
            long_cost[:] = 0.0
            short_qty[:] = 0.0
            short_proceeds[:] = 0.0
            inventory = 0.0
            stopped = True
            break

    end_price = float(session_df["close"].iloc[-1])
    if inventory > 0:
        amt = end_price * inventory
        fee = amt * taker_fee
        realized += (amt - fee) - long_cost.sum()
        fees += fee
        cash += amt - fee
    elif inventory < 0:
        amt = abs(inventory) * end_price
        fee = amt * taker_fee
        realized += short_proceeds.sum() - amt - fee
        fees += fee
        cash -= amt + fee

    net_pnl = cash - capital
    equity = np.array(equity)
    peak = np.maximum.accumulate(equity)
    max_dd = float(np.max((peak - equity) / peak)) if len(equity) else 0.0
    high = float(session_df["high"].max())
    low = float(session_df["low"].min())
    return {
        "start_price": start_price,
        "end_price": end_price,
        "session_move_pct": (high - low) / start_price * 100,
        "buy_hold_pnl_pct": (end_price / start_price - 1) * 100,
        "n_buys": n_buys,
        "n_sells": n_sells,
        "round_trips": round_trips,
        "fees": fees,
        "funding_total": funding_total,
        "net_pnl": net_pnl,
        "net_pnl_pct": net_pnl / capital * 100,
        "max_dd_pct": max_dd * 100,
        "stopped": stopped,
        "max_inv_notional": max_inv,
        "max_short_notional": max_short,
        "avg_inv_notional": (inv_sum / inv_n) if inv_n else 0.0,
    }


def summarize(results, label):
    df = pd.DataFrame(results)
    total_pnl = df["net_pnl"].sum()
    total_fees = df["fees"].sum()
    wins = (df["net_pnl"] > 0).mean() * 100
    return {
        "label": label,
        "sessions": len(df),
        "total_net_pnl": total_pnl,
        "avg_pnl_per_session": df["net_pnl"].mean(),
        "avg_pnl_pct": df["net_pnl_pct"].mean(),
        "win_rate_pct": wins,
        "total_fees": total_fees,
        "total_round_trips": int(df["round_trips"].sum()),
        "avg_round_trips": df["round_trips"].mean(),
        "total_buy_hold_pnl": (df["buy_hold_pnl_pct"] / 100).mul(
            DEFAULT["capital"]
        ).sum(),
        "worst_session_pnl_pct": df["net_pnl_pct"].min(),
        "max_session_dd_pct": df["max_dd_pct"].max(),
    }


def sensitivity(df_sessions, grid):
    rows = []
    for range_pct in grid["range_pct"]:
        for n_levels in grid["n_levels"]:
            res = [
                run_session(
                    s,
                    DEFAULT["capital"],
                    n_levels,
                    range_pct,
                    DEFAULT["maker_fee"],
                    DEFAULT["taker_fee"],
                )
                for _, _, s in df_sessions
            ]
            s = summarize(res, "")
            rows.append(
                {
                    "range_pct": range_pct,
                    "n_levels": n_levels,
                    "spacing_pct": 2 * range_pct / (n_levels - 1) * 100,
                    "total_net_pnl_pct": s["total_net_pnl"]
                    / DEFAULT["capital"]
                    * 100
                    / len(res)
                    ,
                    "avg_pnl_pct": s["avg_pnl_pct"],
                    "win_rate_pct": s["win_rate_pct"],
                    "total_round_trips": s["total_round_trips"],
                    "avg_max_dd_pct": s["max_session_dd_pct"],
                }
            )
    return pd.DataFrame(rows)


def main():
    df = load_data()
    os.makedirs(OUT_DIR, exist_ok=True)

    wknd_sessions = build_sessions(df, weekday_start=5, end_before=datetime.now(CN_TZ))
    wday_sessions = build_sessions(df, weekday_start=1, end_before=datetime.now(CN_TZ))
    print(f"weekend sessions: {len(wknd_sessions)}  weekday sessions: {len(wday_sessions)}")
    print(
        f"weekend range: {wknd_sessions[0][0].date()} .. {wknd_sessions[-1][0].date()}"
    )

    wknd_res = [
        run_session(
            s,
            DEFAULT["capital"],
            DEFAULT["n_levels"],
            DEFAULT["range_pct"],
            DEFAULT["maker_fee"],
            DEFAULT["taker_fee"],
        )
        for _, _, s in wknd_sessions
    ]
    wday_res = [
        run_session(
            s,
            DEFAULT["capital"],
            DEFAULT["n_levels"],
            DEFAULT["range_pct"],
            DEFAULT["maker_fee"],
            DEFAULT["taker_fee"],
        )
        for _, _, s in wday_sessions
    ]

    wknd_df = pd.DataFrame(wknd_res)
    wknd_df.insert(0, "weekend_start", [s[0].date() for s in wknd_sessions])
    wknd_df.to_csv(os.path.join(OUT_DIR, "weekend_results.csv"), index=False)
    wday_df = pd.DataFrame(wday_res)
    wday_df.insert(0, "session_start", [s[0].date() for s in wday_sessions])
    wday_df.to_csv(os.path.join(OUT_DIR, "weekday_results.csv"), index=False)

    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 50)
    print("\n=== per-weekend detail (default grid) ===")
    show = wknd_df[
        [
            "weekend_start",
            "start_price",
            "end_price",
            "session_move_pct",
            "session_return_pct",
            "round_trips",
            "fees",
            "net_pnl",
            "net_pnl_pct",
            "buy_hold_pnl_pct",
            "max_dd_pct",
        ]
    ].copy()
    show["start_price"] = show["start_price"].round(0)
    show["end_price"] = show["end_price"].round(0)
    show["fees"] = show["fees"].round(1)
    show["net_pnl"] = show["net_pnl"].round(1)
    show = show.round(2)
    print(show.to_string(index=False))

    print("\n=== aggregate: weekend vs weekday ===")
    agg = pd.DataFrame(
        [
            summarize(wknd_res, "weekend"),
            summarize(wday_res, "weekday"),
        ]
    )
    agg[["total_net_pnl", "avg_pnl_per_session", "total_fees", "total_buy_hold_pnl"]] = agg[
        ["total_net_pnl", "avg_pnl_per_session", "total_fees", "total_buy_hold_pnl"]
    ].round(1)
    agg[["avg_pnl_pct", "win_rate_pct", "avg_round_trips", "worst_session_pnl_pct", "max_session_dd_pct"]] = agg[
        ["avg_pnl_pct", "win_rate_pct", "avg_round_trips", "worst_session_pnl_pct", "max_session_dd_pct"]
    ].round(2)
    print(agg.to_string(index=False))

    print("\n=== sensitivity (weekends only, total net pnl as % of capital per weekend) ===")
    sens = sensitivity(
        wknd_sessions,
        {"range_pct": [0.015, 0.02, 0.03, 0.04], "n_levels": [11, 21, 31, 41]},
    )
    sens[["range_pct", "n_levels", "spacing_pct", "total_net_pnl_pct", "avg_pnl_pct", "win_rate_pct", "total_round_trips", "avg_max_dd_pct"]] = sens[
        ["range_pct", "n_levels", "spacing_pct", "total_net_pnl_pct", "avg_pnl_pct", "win_rate_pct", "total_round_trips", "avg_max_dd_pct"]
    ].round(3)
    print(sens.to_string(index=False))
    sens.to_csv(os.path.join(OUT_DIR, "sensitivity.csv"), index=False)

    # Chart
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, axes = plt.subplots(1, 2, figsize=(14, 5.2))
        x = np.arange(len(wknd_df))
        dates = [str(s[0].date())[5:] for s in wknd_sessions]
        axes[0].bar(x, wknd_df["net_pnl_pct"], color="#4c9be8", label="Grid net PnL %")
        axes[0].plot(x, wknd_df["buy_hold_pnl_pct"], color="#e05555", marker="o", ms=3, lw=1, label="Buy & hold %")
        axes[0].axhline(0, color="k", lw=0.6)
        axes[0].set_xticks(x[::2], dates[::2], rotation=45, fontsize=8)
        axes[0].set_title("Per-weekend: grid vs buy&hold (% of 10k capital)")
        axes[0].legend(fontsize=8)
        axes[0].grid(alpha=0.3)

        axes[1].plot(x, wknd_df["net_pnl"].cumsum(), label="Grid cumulative net", lw=1.8)
        bh = DEFAULT["capital"] * (wknd_df["buy_hold_pnl_pct"] / 100).cumsum()
        axes[1].plot(x, bh, label="Buy&hold cumulative", lw=1.8)
        axes[1].set_xticks(x[::2], dates[::2], rotation=45, fontsize=8)
        axes[1].set_title("Cumulative PnL across 30 weekends (USDT)")
        axes[1].legend(fontsize=8)
        axes[1].grid(alpha=0.3)

        fig.tight_layout()
        png = os.path.join(OUT_DIR, "weekend_grid_results.png")
        fig.savefig(png, dpi=130)
        print(f"\nchart saved -> {png}")
    except Exception as exc:  # noqa: BLE001
        print("chart failed:", exc)


if __name__ == "__main__":
    main()
