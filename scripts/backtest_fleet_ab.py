"""A/B backtest: author fleet-style grid (grid-fleet) vs our current model.

A (作者舰队版): 3 coins (BTC/ETH/SOL), each a continuous neutral grid
   - 24 levels, +-2.4% half-range (0.2% spacing), 5x, 80% budget
   - notional per coin = (balance/3) * 5 * 0.8
   - maker-only fills @0.01%, funding baseline both-pay
   - NO stop loss: on band break, re-anchor at price (30 min cooldown)
   - inventory cap = 12 levels (3 venues x 4)

B (我们现版): BTC weekly-fixed re-anchor neutral grid
   - 18 levels, lockdown 6 (装死), 6% disaster stop, ER gate (er24<0.30)
   - maker 0.01% / taker 0.04%, funding baseline both-pay
   - B1: fixed width +-1% (当前实盘设置)   B2: adaptive 72h width 2~6%
   - backtest capital = notional 10,000; live scale = 2400 notional / 400 balance

Run:  python scripts/backtest_fleet_ab.py [--periods 2024,2025,2026,all]
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402
from regime_research import build_features  # noqa: E402

DB_PATH = os.path.join(ROOT, "data", "market.db")
CN_TZ = "Asia/Shanghai"
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]

# ---- 作者舰队参数 ----
A_HALF_PCT = 0.024
A_LEVELS = 24
A_LEVERAGE = 5
A_BUDGET = 0.80
A_CAP_LEVELS = 12          # 3 venues x maxInventoryMult=4
A_COOLDOWN_MS = 30 * 60_000
A_SKIP_BAND = 0.10

# ---- 我们现版参数 ----
B_LEVELS = 18
B_LOCK_LEVELS = 6
B_DISASTER = 0.06
B_ER_THR = 0.30
B_CAP_NOTIONAL = 10_000.0
LIVE_NOTIONAL, LIVE_BALANCE = 2400.0, 400.0

FLEET_BALANCE = 10_000.0   # A 组总余额（B 组以 1 万名义为基准，实盘口径另算）


def load_1m(symbol: str) -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' "
        "AND ts_utc >= 1704067200000 ORDER BY ts_utc",
        conn,
        params=(symbol,),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert(CN_TZ)
    return df.sort_values("ts_utc").reset_index(drop=True)


def run_author_coin(
    o, h, l, c, ts,
    bal_coin: float,
    half_pct: float = A_HALF_PCT,
    n_levels: int = A_LEVELS,
    leverage: float = A_LEVERAGE,
    budget: float = A_BUDGET,
    maker_fee: float = MAKER_FEE,
    taker_fee: float = TAKER_FEE,
    hourly_funding: float = FUNDING,
    cap_levels: int = A_CAP_LEVELS,
    cooldown_ms: int = A_COOLDOWN_MS,
    skip_band: float = A_SKIP_BAND,
) -> dict:
    """Author-style continuous neutral grid (no stop).

    Per-level books with strict one-rung pairing:
      buy filled at level i  -> sell placed at i+1 (long closes one rung up)
      sell filled at level i -> buy placed at i-1 (short closes one rung down)
    On band break the grid re-anchors at price (30 min cooldown); open book
    positions are consolidated into carried pools (avg cost) and closed by the
    new grid's opposite-side crossings (reduce-only behaviour), never forced.
    """
    n = len(c)
    notional = bal_coin * leverage * budget
    p0 = float(o[0])
    q = notional / n_levels / p0
    cap_q = cap_levels * q

    center = p0
    lower = center * (1 - half_pct)
    upper = center * (1 + half_pct)
    levels = np.linspace(lower, upper, n_levels + 1)
    spacing = float(levels[1] - levels[0])
    band = spacing * skip_band
    buy_levels = {i for i, x in enumerate(levels) if x < center - band}
    sell_levels = {i for i, x in enumerate(levels) if x > center + band}
    last_anchor_ms = int(ts[0])

    long_qty = np.zeros(n_levels + 1)      # long opened at i, closed by sell at i+1
    long_cost = np.zeros(n_levels + 1)
    short_qty = np.zeros(n_levels + 1)     # short opened at i, closed by buy at i-1
    short_proceeds = np.zeros(n_levels + 1)
    car_long_q = 0.0                       # carried inventory across re-anchors
    car_long_avg = 0.0
    car_short_q = 0.0
    car_short_avg = 0.0

    realized = 0.0
    fees = 0.0
    funding_paid = 0.0
    volume = 0.0
    opens = 0
    closes = 0
    anchors = 0
    pnl = np.zeros(n)
    prev = p0
    last_funding_hour: int | None = None
    prev_total = 0.0

    def long_exposure() -> float:
        return car_long_q + float(long_qty.sum())

    def short_exposure() -> float:
        return car_short_q + float(short_qty.sum())

    for t in range(n):
        lo, hi, close = float(l[t]), float(h[t]), float(c[t])
        now_ms = int(ts[t])

        # ---- down leg: buys at crossed levels (lowest first) ----
        i0 = int(np.searchsorted(levels, lo, side="left"))
        i1 = int(np.searchsorted(levels, prev, side="left"))
        for i in range(i0, i1):
            p = float(levels[i])
            # 1) close per-level short opened at i+1 (one rung pairing)
            if i + 1 < n_levels and short_qty[i + 1] > 0:
                amt = p * q
                fee = amt * maker_fee
                realized += short_proceeds[i + 1] - amt - fee
                short_qty[i + 1] = 0.0
                short_proceeds[i + 1] = 0.0
                fees += fee
                volume += amt
                closes += 1
                continue
            # 2) close carried short (reduce-only) if any
            if car_short_q > 1e-15:
                x = min(q, car_short_q)
                amt = p * x
                fee = amt * maker_fee
                realized += (car_short_avg - p) * x - fee
                car_short_q -= x
                fees += fee
                volume += amt
                closes += 1
                if car_short_q <= 1e-15:
                    car_short_q = 0.0
                    car_short_avg = 0.0
                if x >= q - 1e-15:
                    continue
            # 3) open long at i (author: buy below center)
            if i in buy_levels and long_exposure() + q <= cap_q + 1e-12:
                amt = p * q
                fee = amt * maker_fee
                realized -= fee
                fees += fee
                volume += amt
                long_qty[i] = q
                long_cost[i] = amt
                opens += 1

        # ---- up leg: sells at crossed levels (lowest first) ----
        j0 = int(np.searchsorted(levels, prev, side="right"))
        j1 = int(np.searchsorted(levels, hi, side="right"))
        for i in range(j0, j1):
            p = float(levels[i])
            # 1) close per-level long opened at i-1 (one rung pairing)
            if i - 1 >= 0 and long_qty[i - 1] > 0:
                amt = p * q
                fee = amt * maker_fee
                realized += (amt - fee) - long_cost[i - 1]
                long_qty[i - 1] = 0.0
                long_cost[i - 1] = 0.0
                fees += fee
                volume += amt
                closes += 1
                continue
            # 2) close carried long (reduce-only) if any
            if car_long_q > 1e-15:
                x = min(q, car_long_q)
                amt = p * x
                fee = amt * maker_fee
                realized += (p - car_long_avg) * x - fee
                car_long_q -= x
                fees += fee
                volume += amt
                closes += 1
                if car_long_q <= 1e-15:
                    car_long_q = 0.0
                    car_long_avg = 0.0
                if x >= q - 1e-15:
                    continue
            # 3) open short at i (author: sell above center)
            if i in sell_levels and short_exposure() + q <= cap_q + 1e-12:
                amt = p * q
                fee = amt * maker_fee
                realized -= fee
                fees += fee
                volume += amt
                short_qty[i] = q
                short_proceeds[i] = amt - fee
                opens += 1

        # funding (baseline, both sides pay)
        if hourly_funding and now_ms % 3_600_000 == 0 and now_ms != last_funding_hour:
            last_funding_hour = now_ms
            net_inv = long_exposure() - short_exposure()
            pay = abs(net_inv) * close * hourly_funding
            realized -= pay
            funding_paid += pay

        # re-anchor on band break (keep inventory, 30 min cooldown)
        if (close > upper or close < lower) and now_ms - last_anchor_ms >= cooldown_ms:
            # consolidate book positions into carried pools
            book_long = float(long_qty.sum())
            if book_long > 1e-15:
                tot_cost = float(long_cost.sum())
                new_avg = (car_long_avg * car_long_q + tot_cost) / (car_long_q + book_long)
                car_long_q += book_long
                car_long_avg = new_avg
            book_short = float(short_qty.sum())
            if book_short > 1e-15:
                tot_proc = float(short_proceeds.sum())
                new_avg = (car_short_avg * car_short_q + tot_proc) / (car_short_q + book_short)
                car_short_q += book_short
                car_short_avg = new_avg
            long_qty[:] = 0.0
            long_cost[:] = 0.0
            short_qty[:] = 0.0
            short_proceeds[:] = 0.0
            center = close
            lower = center * (1 - half_pct)
            upper = center * (1 + half_pct)
            levels = np.linspace(lower, upper, n_levels + 1)
            spacing = float(levels[1] - levels[0])
            band = spacing * skip_band
            buy_levels = {i for i, x in enumerate(levels) if x < center - band}
            sell_levels = {i for i, x in enumerate(levels) if x > center + band}
            last_anchor_ms = now_ms
            anchors += 1

        book_unreal = 0.0
        for i in range(n_levels + 1):
            if long_qty[i] > 0:
                book_unreal += long_qty[i] * close - long_cost[i]
            if short_qty[i] > 0:
                book_unreal += short_proceeds[i] - short_qty[i] * close
        car_unreal = 0.0
        if car_long_q > 1e-15:
            car_unreal += car_long_q * (close - car_long_avg)
        if car_short_q > 1e-15:
            car_unreal += car_short_q * (car_short_avg - close)
        unreal = book_unreal + car_unreal
        total = realized + unreal
        pnl[t] = total - prev_total
        prev_total = total
        prev = close

    # flatten everything at final close (taker) so totals are fully realized
    flatten_delta = 0.0
    end_px = float(c[-1])
    for i in range(n_levels + 1):
        if long_qty[i] > 0:
            amt = long_qty[i] * end_px
            fee = amt * taker_fee
            flatten_delta += (amt - fee) - long_cost[i]
            fees += fee
            volume += amt
        if short_qty[i] > 0:
            amt = short_qty[i] * end_px
            fee = amt * taker_fee
            flatten_delta += short_proceeds[i] - amt - fee
            fees += fee
            volume += amt
    if car_long_q > 1e-15:
        amt = car_long_q * end_px
        fee = amt * taker_fee
        flatten_delta += (amt - fee) - car_long_q * car_long_avg
        fees += fee
        volume += amt
    if car_short_q > 1e-15:
        amt = car_short_q * end_px
        fee = amt * taker_fee
        flatten_delta += car_short_q * car_short_avg - amt - fee
        fees += fee
        volume += amt
    realized += flatten_delta
    pnl[-1] += flatten_delta
    net = float(np.cumsum(pnl)[-1])
    eq = bal_coin + np.cumsum(pnl)
    peak = np.maximum.accumulate(eq)
    max_dd = float(np.max((peak - eq) / peak)) if n else 0.0
    return {
        "net_pnl": net,
        "net_pnl_pct": net / bal_coin * 100,
        "max_dd_pct": max_dd * 100,
        "fees": fees,
        "funding": funding_paid,
        "volume": volume,
        "opens": opens,
        "closes": closes,
        "anchors": anchors,
        "pnl": pnl,
    }


def weekly_ret_from_pnl(pnl_ts: pd.Series) -> pd.Series:
    """Weekly (Mon 00:00 CN) simple returns from a balance-indexed pnl series."""
    eq = 1.0 + pnl_ts
    wk = eq.resample("W-MON").last()
    return wk.pct_change().dropna()


def run_author_fleet(
    data: dict[str, pd.DataFrame],
    periods: list[tuple[str, pd.Timestamp, pd.Timestamp]],
    cooldown_ms: int = A_COOLDOWN_MS,
    tag: str = "",
) -> dict:
    symbols = list(data.keys())
    out = {}
    for label, start, end in periods:
        pnl_sum: pd.Series | None = None
        coin_rows = []
        for sym in symbols:
            df = data[sym]
            sub = df[(df["ts_utc"] >= start) & (df["ts_utc"] < end)].reset_index(drop=True)
            if len(sub) < 100:
                continue
            r = run_author_coin(
                sub["open"].to_numpy(dtype=float),
                sub["high"].to_numpy(dtype=float),
                sub["low"].to_numpy(dtype=float),
                sub["close"].to_numpy(dtype=float),
                (sub["ts_utc"].astype("int64").to_numpy() // 10**6),
                FLEET_BALANCE / len(symbols),
                cooldown_ms=cooldown_ms,
            )
            s = pd.Series(r["pnl"], index=sub["ts_utc"])
            pnl_sum = s if pnl_sum is None else pnl_sum.add(s, fill_value=0.0)
            coin_rows.append(
                {
                    "coin": sym,
                    "net": r["net_pnl"],
                    "net_pct_bal": r["net_pnl_pct"],
                    "maxdd_pct": r["max_dd_pct"],
                    "fees": r["fees"],
                    "funding": r["funding"],
                    "volume": r["volume"],
                    "closes": r["closes"],
                    "anchors": r["anchors"],
                }
            )
        if pnl_sum is None or len(pnl_sum) == 0:
            continue
        pnl_sum = pnl_sum.sort_index()
        eq = FLEET_BALANCE + pnl_sum.cumsum()
        peak = eq.cummax()
        dd = -float(((eq - peak) / peak).min())
        wr = weekly_ret_from_pnl(pnl_sum.cumsum() / FLEET_BALANCE)
        out[f"{tag}{label}"] = {
            "net": float(pnl_sum.sum()),
            "net_pct_bal": float(pnl_sum.sum()) / FLEET_BALANCE * 100,
            "maxdd_pct": dd * 100,
            "worst_week_pct": float(wr.min()) * 100 if len(wr) else np.nan,
            "fees": float(sum(r["fees"] for r in coin_rows)),
            "funding": float(sum(r["funding"] for r in coin_rows)),
            "volume": float(sum(r["volume"] for r in coin_rows)),
            "closes": int(sum(r["closes"] for r in coin_rows)),
            "coins": coin_rows,
        }
    return out


def build_our_weeks(
    df1m: pd.DataFrame,
    f: pd.DataFrame,
    rp_fixed: float | None,
    n_levels: int = B_LEVELS,
    capital: float = B_CAP_NOTIONAL,
    maker_fee: float = MAKER_FEE,
    taker_fee: float = TAKER_FEE,
    width_mode: str = "clip",
    width_lo: float = 0.02,
    width_hi: float = 0.06,
    width_pct_q: float = 0.70,
    width_pct_n: int = 26,
    feature_shift_hours: int = 1,
) -> pd.DataFrame:
    """All weekly lockdown runs for one width mode (computed once)."""
    start = df1m["ts_cn"].min().normalize()
    start += timedelta(days=(0 - start.weekday()) % 7)
    end_cn = df1m["ts_cn"].max()
    rows = []
    cur = start
    past_rng: list[float] = []
    while cur + timedelta(days=7) <= end_cn:
        ws = cur
        cur += timedelta(days=7)
        ws_utc = ws.tz_convert("UTC")
        # strictly causal: last completed 1h bar before week start
        # (bar at index T completes at T+1h; shift by feature_shift_hours)
        fh = f[f.index <= ws_utc - timedelta(hours=feature_shift_hours)]
        if len(fh) < 72:
            continue
        st = fh.iloc[-1]
        sub = df1m[(df1m["ts_cn"] >= ws) & (df1m["ts_cn"] < ws + timedelta(days=7))]
        if len(sub) < 1000:
            continue
        rng_now = float(st["rng72"])
        if rp_fixed is not None:
            rp = float(rp_fixed)
        elif width_mode == "pct":
            if len(past_rng) >= width_pct_n:
                base = float(np.percentile(past_rng[-width_pct_n:], width_pct_q * 100))
            else:
                base = rng_now
            rp = float(np.clip(base, width_lo, width_hi))
        else:
            rp = float(np.clip(rng_now, width_lo, width_hi))
        past_rng.append(rng_now)
        res = run_neutral_lockdown(
            to_arrays(sub),
            capital,
            n_levels,
            rp,
            maker_fee,
            taker_fee,
            FUNDING,
            stop_buffer=0.0,
            skip_band=0.25,
            funding_mode="both_pay",
            lock_levels=B_LOCK_LEVELS,
            disaster_buffer=B_DISASTER,
        )
        rows.append(
            {
                "week_start": ws,
                "year": ws.year,
                "er24": float(st["er24"]),
                "adx14": float(st["adx14"]),
                "rng72": float(st["rng72"]),
                "er168": float(st["er168"]) if "er168" in st.index else np.nan,
                "er24_mean": float(st["er24_mean"]) if "er24_mean" in st.index else np.nan,
                "pos72": float(st["pos72"]) if "pos72" in st.index else np.nan,
                "rv24": float(st["rv24"]) if "rv24" in st.index else np.nan,
                "rp": rp,
                "ret": res["net_pnl_pct"] / 100.0,
                "week_close": float(sub["close"].iloc[-1]),
                "trips": res["round_trips"],
                "fees": res["fees"],
                "funding": res["funding_total"],
                "stopped": res["stopped"],
            }
        )
    return pd.DataFrame(rows)


def our_stats_from_weeks(
    weeks: pd.DataFrame,
    periods: list[tuple[str, pd.Timestamp, pd.Timestamp]],
) -> dict:
    """ER-gated stats per period from a precomputed weekly table."""
    if weeks is None or weeks.empty:
        return {}
    out = {}
    for label, start, end in periods:
        mask = (weeks["week_start"] >= start.tz_convert(CN_TZ).normalize()) & (
            weeks["week_start"] < end.tz_convert(CN_TZ).normalize()
        )
        w = weeks[mask].copy()
        if w.empty:
            continue
        deploy = w["er24"] < B_ER_THR
        ret = w["ret"].where(deploy, 0.0)
        cum = float((1 + ret).prod() - 1)
        eq = (1 + ret).cumprod()
        dd = -float(((eq / eq.cummax()) - 1).min())
        out[label] = {
            "weeks": int(len(w)),
            "deployed": int(deploy.sum()),
            "cum_notional_pct": cum * 100,
            "cum_balance_pct": cum * 100 * LIVE_NOTIONAL / LIVE_BALANCE,
            "maxdd_notional_pct": dd * 100,
            "maxdd_balance_pct": dd * 100 * LIVE_NOTIONAL / LIVE_BALANCE,
            "avg_week_pct": float(ret[deploy].mean()) * 100 if deploy.any() else np.nan,
            "win_rate_pct": float((ret > 0).mean()) * 100,
            "worst_week_pct": float(ret.min()) * 100,
            "worst_week_balance_pct": float(ret.min()) * 100 * LIVE_NOTIONAL / LIVE_BALANCE,
            "trips": int(w.loc[deploy, "trips"].sum()),
            "fees": float(w.loc[deploy, "fees"].sum()),
            "funding": float(w.loc[deploy, "funding"].sum()),
            "stops": int(w.loc[deploy, "stopped"].sum()),
        }
    return out


def make_periods() -> list[tuple[str, pd.Timestamp, pd.Timestamp]]:
    y24 = pd.Timestamp("2024-01-01", tz="UTC")
    y25 = pd.Timestamp("2025-01-01", tz="UTC")
    y26 = pd.Timestamp("2026-01-01", tz="UTC")
    end = pd.Timestamp("2026-08-13", tz="UTC")
    return [
        ("2024", y24, y25),
        ("2025", y25, y26),
        ("2026", y26, end),
        ("2024-2026", y24, end),
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--periods", default=None, help="comma list: 2024,2025,2026,2024-2026")
    parser.add_argument("--smoke", type=int, default=None, help="limit minutes per series (debug)")
    parser.add_argument("--only-b", action="store_true", help="skip A group (needs full 3-coin data)")
    args = parser.parse_args()
    t0 = time.time()

    periods = make_periods()
    if args.periods:
        want = set(args.periods.split(","))
        periods = [p for p in periods if p[0] in want]

    print(f"loading 1m data ...", flush=True)
    data = {sym: load_1m(sym) for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT")}
    if args.smoke:
        for sym in data:
            data[sym] = data[sym].iloc[: args.smoke]
    for sym, df in data.items():
        print(f"  {sym}: {len(df):,} bars  {df['ts_utc'].min()} -> {df['ts_utc'].max()}", flush=True)

    a = {}
    if not args.only_b:
        print("\n=== A 组：作者舰队版（3 币连续网格，不砍仓） ===", flush=True)
        a = run_author_fleet(data, periods, tag="A1 ")
        print("\n--- A2 敏感性：永不重锚（静态网格） ---", flush=True)
        a2 = run_author_fleet(data, periods, cooldown_ms=10**18, tag="A2 ")
        a.update(a2)
        print(
            f"{'期间':<12}{'净利$':>10}{'余额收益%':>10}{'最大回撤%':>10}{'最差周%':>9}"
            f"{'成交对':>8}{'成交量$':>12}{'手续费$':>10}{'资金费$':>9}"
        )
        for label, r in a.items():
            print(
                f"{label:<12}{r['net']:>10.0f}{r['net_pct_bal']:>10.2f}{r['maxdd_pct']:>10.2f}"
                f"{r['worst_week_pct']:>9.2f}{r['closes']:>8}{r['volume']:>12,.0f}"
                f"{r['fees']:>10.0f}{r['funding']:>9.0f}"
            )
            for c in r["coins"]:
                print(
                    f"  - {c['coin']:<8} net={c['net']:>8.0f} ({c['net_pct_bal']:+.2f}% 余额) "
                    f"dd={c['maxdd_pct']:5.2f}% closes={c['closes']:>5} anchors={c['anchors']:>4}"
                )

    print("\n=== B 组：我们现版（BTC 周重锚 + 装死6 + 灾难6% + ER门控） ===", flush=True)
    btc = data["BTCUSDT"]
    h1 = btc.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    print("running B1 (+-1% 固定宽度)...", flush=True)
    w1 = build_our_weeks(btc, f, rp_fixed=0.01)
    print("running B2 (自适应72h宽度2~6%)...", flush=True)
    w2 = build_our_weeks(btc, f, rp_fixed=None)
    b1 = our_stats_from_weeks(w1, periods)
    b2 = our_stats_from_weeks(w2, periods)

    print(
        f"\n{'期间':<12}{'周数':>4}{'部署':>5}{'累计名义%':>10}{'累计实盘%':>10}"
        f"{'回撤名义%':>9}{'回撤实盘%':>9}{'最差周实盘%':>11}{'平均周%':>8}"
        f"{'周胜率%':>8}{'往返':>7}{'手续费$':>9}"
    )
    for label, r in b1.items():
        print(
            f"B1 {label:<10}{r['weeks']:>4}{r['deployed']:>5}{r['cum_notional_pct']:>10.2f}"
            f"{r['cum_balance_pct']:>10.2f}{r['maxdd_notional_pct']:>9.2f}{r['maxdd_balance_pct']:>9.2f}"
            f"{r['worst_week_balance_pct']:>11.2f}{r['avg_week_pct']:>8.3f}"
            f"{r['win_rate_pct']:>8.1f}{r['trips']:>7}{r['fees']:>9.0f}"
        )
    for label, r in b2.items():
        print(
            f"B2 {label:<10}{r['weeks']:>4}{r['deployed']:>5}{r['cum_notional_pct']:>10.2f}"
            f"{r['cum_balance_pct']:>10.2f}{r['maxdd_notional_pct']:>9.2f}{r['maxdd_balance_pct']:>9.2f}"
            f"{r['worst_week_balance_pct']:>11.2f}{r['avg_week_pct']:>8.3f}"
            f"{r['win_rate_pct']:>8.1f}{r['trips']:>7}{r['fees']:>9.0f}"
        )

    # ---- save CSV ----
    os.makedirs(os.path.join(ROOT, "output"), exist_ok=True)
    rows = []
    for label, r in a.items():
        rows.append(
            {
                "model": "A 作者舰队版",
                "period": label,
                "net_usd": round(r["net"], 1),
                "ret_balance_pct": round(r["net_pct_bal"], 2),
                "maxdd_pct": round(r["maxdd_pct"], 2),
                "worst_week_pct": round(r["worst_week_pct"], 2),
                "closes": r["closes"],
                "volume_usd": round(r["volume"]),
                "fees_usd": round(r["fees"], 1),
                "funding_usd": round(r["funding"], 1),
            }
        )
    for tag, r in (("B1 +-1%", b1), ("B2 自适应2-6%", b2)):
        for label, v in r.items():
            rows.append(
                {
                    "model": f"B {tag}",
                    "period": label,
                    "net_usd": None,
                    "ret_balance_pct": round(v["cum_balance_pct"], 2),
                    "maxdd_pct": round(v["maxdd_balance_pct"], 2),
                    "worst_week_pct": round(v["worst_week_balance_pct"], 2),
                    "closes": v["trips"],
                    "volume_usd": None,
                    "fees_usd": round(v["fees"], 1),
                    "funding_usd": round(v["funding"], 1),
                }
            )
    out_csv = os.path.join(ROOT, "output", "backtest_fleet_ab.csv")
    pd.DataFrame(rows).to_csv(out_csv, index=False)
    print(f"\nsaved -> {out_csv}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
