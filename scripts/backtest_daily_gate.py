"""Daily regime-gated grid: B2 core (lockdown 6 + disaster 6% + adaptive width)
with the deployment gate evaluated DAILY instead of weekly.

Gate: range only when (er24h < er_thr) AND (adx14h < adx_thr), using the last
completed 1h bar (causal). State machine:
  - while deployed: normal grid + weekly re-anchor on Mondays (flatten+redeploy)
  - daily 00:00 CN evaluation: trend signal -> flatten immediately, stand down
  - stand-down requires `cooldown_days` consecutive range days before redeploy
  - disaster stop also forces stand-down + same cooldown

Usage:
  python scripts/backtest_daily_gate.py
"""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from regime_research import build_features, load_1m  # noqa: E402

CAP = 10_000.0
NL = 18
LOCK = 6
DISASTER = 0.06
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
WIDTH_MIN, WIDTH_MAX = 0.02, 0.06
CN_TZ = "Asia/Shanghai"
LIVE_SCALE = 2400.0 / 400.0  # 实盘 = 名义 x 6（400u 余额 / 2400 名义）


def gate_features(df1m: pd.DataFrame) -> pd.DataFrame:
    """Per-minute causal gate features (er24h, adx14h, rng72) using last
    completed 1h bar, shifted by one hour to avoid lookahead."""
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    out = pd.DataFrame(index=df1m["ts_utc"])
    f["er168"] = (h1["close"] - h1["close"].shift(168)).abs() / (
        h1["close"].diff().abs().rolling(168).sum()
    )
    for col in ("er24", "er168", "adx14", "rng72"):
        s = f[col].reindex(h1.index).ffill()
        s.index = s.index + pd.Timedelta(hours=1)  # last completed hour, strictly before t
        out[col] = s.reindex(out.index, method="ffill").to_numpy(dtype=float)
        out[col] = out[col].fillna(0.5)  # warmup: unknown -> treat as neutral
    out["ts_cn"] = df1m.set_index("ts_utc").index.tz_convert(CN_TZ)
    return out


def run_gated(
    o, h, l, c, ts_ms,
    gate_er: np.ndarray,
    gate_er_long: np.ndarray,
    gate_adx: np.ndarray,
    gate_rng: np.ndarray,
    day_change: np.ndarray,
    is_monday: np.ndarray,
    er_thr: float,
    er_long_thr: float,
    adx_thr: float,
    cooldown_days: int,
    capital: float = CAP,
    n_levels: int = NL,
    lock_levels: int = LOCK,
    disaster: float = DISASTER,
    maker_fee: float = MAKER_FEE,
    taker_fee: float = TAKER_FEE,
    hourly_funding: float = FUNDING,
) -> dict:
    n = len(c)
    state = "down"  # 'up' = grid deployed, 'down' = stand-down
    down_streak = 0
    center = lower = upper = 0.0
    levels = np.zeros(1)
    spacing = band = q = 0.0
    buy_levels: set[int] = set()
    sell_levels: set[int] = set()
    long_qty = np.zeros(n_levels)
    long_cost = np.zeros(n_levels)
    short_qty = np.zeros(n_levels)
    short_proceeds = np.zeros(n_levels)
    realized = 0.0
    fees = 0.0
    funding_paid = 0.0
    volume = 0.0
    trips = 0
    opens = 0
    closes = 0
    deploys = 0
    gate_flattens = 0
    disaster_stops = 0
    up_bars = 0
    pnl = np.zeros(n)
    prev = float(o[0])
    last_funding_hour: int | None = None
    prev_total = 0.0

    def deploy(price, t_idx):
        nonlocal center, lower, upper, levels, spacing, band, q, buy_levels, sell_levels, deploys
        center = float(price)
        w = float(np.clip(gate_rng[t_idx], WIDTH_MIN, WIDTH_MAX))
        lower = center * (1 - w / 2)
        upper = center * (1 + w / 2)
        levels = np.linspace(lower, upper, n_levels)
        spacing = float(levels[1] - levels[0])
        band = spacing * 0.25
        q = capital / n_levels / center
        buy_levels = {i for i, x in enumerate(levels) if x < center - band}
        sell_levels = {i for i, x in enumerate(levels) if x > center + band}
        deploys += 1

    def flatten(price):
        nonlocal realized, fees, volume, closes, trips
        for i in range(n_levels):
            if long_qty[i] > 0:
                amt = price * long_qty[i]
                fee = amt * taker_fee
                realized += (amt - fee) - long_cost[i]
                fees += fee
                volume += amt
                closes += 1
                trips += 1
                long_qty[i] = 0.0
                long_cost[i] = 0.0
            if short_qty[i] > 0:
                amt = price * short_qty[i]
                fee = amt * taker_fee
                realized += short_proceeds[i] - amt - fee
                fees += fee
                volume += amt
                closes += 1
                trips += 1
                short_qty[i] = 0.0
                short_proceeds[i] = 0.0

    # initialize: deploy on day one if gate allows
    if gate_er[0] < er_thr and gate_er_long[0] < er_long_thr and gate_adx[0] < adx_thr:
        deploy(o[0], 0)
        state = "up"

    for t in range(n):
        lo, hi, close = float(l[t]), float(h[t]), float(c[t])
        now_ms = int(ts_ms[t])

        # daily evaluation at 00:00 CN
        if day_change[t] and t > 0:
            ok = gate_er[t] < er_thr and gate_er_long[t] < er_long_thr and gate_adx[t] < adx_thr
            if state == "up":
                if not ok:
                    flatten(close)
                    state = "down"
                    down_streak = 0
                    gate_flattens += 1
                elif is_monday[t]:
                    flatten(close)
                    deploy(close, t)
            else:
                down_streak = down_streak + 1 if ok else 0
                if down_streak >= cooldown_days:
                    deploy(close, t)
                    state = "up"

        if state == "up":
            up_bars += 1
            # ---- down leg ----
            i0 = int(np.searchsorted(levels, lo, side="left"))
            i1 = int(np.searchsorted(levels, prev, side="left"))
            for i in range(i0, i1):
                p = float(levels[i])
                if i + 1 < n_levels and short_qty[i + 1] > 0:
                    amt = p * q
                    fee = amt * maker_fee
                    realized += short_proceeds[i + 1] - amt - fee
                    short_qty[i + 1] = 0.0
                    short_proceeds[i + 1] = 0.0
                    fees += fee
                    volume += amt
                    closes += 1
                    trips += 1
                    continue
                if (
                    long_qty[i] == 0
                    and i in buy_levels
                    and not (long_qty.sum() - short_qty.sum() >= lock_levels * q)
                ):
                    amt = p * q
                    fee = amt * maker_fee
                    realized -= fee
                    fees += fee
                    volume += amt
                    long_qty[i] = q
                    long_cost[i] = amt
                    opens += 1
            # ---- up leg ----
            j0 = int(np.searchsorted(levels, prev, side="right"))
            j1 = int(np.searchsorted(levels, hi, side="right"))
            for i in range(j0, j1):
                p = float(levels[i])
                if i - 1 >= 0 and long_qty[i - 1] > 0:
                    amt = p * q
                    fee = amt * maker_fee
                    realized += (amt - fee) - long_cost[i - 1]
                    long_qty[i - 1] = 0.0
                    long_cost[i - 1] = 0.0
                    fees += fee
                    volume += amt
                    closes += 1
                    trips += 1
                    continue
                if (
                    short_qty[i] == 0
                    and i in sell_levels
                    and not (long_qty.sum() - short_qty.sum() <= -lock_levels * q)
                ):
                    amt = p * q
                    fee = amt * maker_fee
                    realized -= fee
                    fees += fee
                    volume += amt
                    short_qty[i] = q
                    short_proceeds[i] = amt - fee
                    opens += 1

            # disaster stop -> flatten + stand-down + cooldown
            if disaster and (close < lower * (1 - disaster) or close > upper * (1 + disaster)):
                flatten(close)
                state = "down"
                down_streak = 0
                disaster_stops += 1

        # funding (both sides pay baseline)
        if hourly_funding and now_ms % 3_600_000 == 0 and now_ms != last_funding_hour:
            last_funding_hour = now_ms
            net_inv = float(long_qty.sum() - short_qty.sum())
            pay = abs(net_inv) * close * hourly_funding
            realized -= pay
            funding_paid += pay

        unreal = 0.0
        for i in range(n_levels):
            if long_qty[i] > 0:
                unreal += long_qty[i] * close - long_cost[i]
            if short_qty[i] > 0:
                unreal += short_proceeds[i] - short_qty[i] * close
        total = realized + unreal
        pnl[t] = total - prev_total
        prev_total = total
        prev = close

    flatten(float(c[-1]))
    net = float(np.cumsum(pnl)[-1])
    eq = capital + np.cumsum(pnl)
    peak = np.maximum.accumulate(eq)
    max_dd = float(np.max((peak - eq) / peak)) if n else 0.0
    return {
        "net_pnl_pct": net / capital * 100,
        "max_dd_pct": max_dd * 100,
        "fees": fees,
        "funding": funding_paid,
        "volume": volume,
        "trips": trips,
        "deploys": deploys,
        "gate_flattens": gate_flattens,
        "disaster_stops": disaster_stops,
        "pnl": pnl,
        "up_bars": up_bars,
    }


def stats_per_year(pnl: np.ndarray, ts_ms: np.ndarray, capital: float) -> list[dict]:
    idx = pd.to_datetime(ts_ms, unit="ms", utc=True).tz_convert(CN_TZ)
    eq = capital + np.cumsum(pnl)
    s = pd.Series(eq, index=idx)
    rows = []
    for year in (2024, 2025, 2026):
        y = s[s.index.year == year]
        if len(y) == 0:
            continue
        start_eq = float(y.iloc[0])
        end_eq = float(y.iloc[-1])
        ret = (end_eq - start_eq) / capital * 100
        peak = y.cummax()
        dd = float(((y - peak) / peak).min()) * 100
        rows.append({"year": year, "ret_pct": ret, "maxdd_pct": dd})
    return rows


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", type=int, default=None, help="limit bars (debug)")
    args = parser.parse_args()
    t0 = time.time()
    print("loading BTC 1m ...", flush=True)
    df1m = load_1m("BTCUSDT")
    if args.smoke:
        df1m = df1m.iloc[: args.smoke]
    o = df1m["open"].to_numpy(dtype=float)
    h = df1m["high"].to_numpy(dtype=float)
    l = df1m["low"].to_numpy(dtype=float)
    c = df1m["close"].to_numpy(dtype=float)
    ts = df1m["ts_utc"].astype("int64").to_numpy() // 10**6
    print("building gate features ...", flush=True)
    gf = gate_features(df1m)
    er = gf["er24"].to_numpy(dtype=float)
    er_long = gf["er168"].to_numpy(dtype=float)
    adx = gf["adx14"].to_numpy(dtype=float)
    rng = gf["rng72"].to_numpy(dtype=float)
    cn = gf["ts_cn"]
    day_change = (cn.dt.date != cn.dt.date.shift(1)).to_numpy(dtype=bool)
    is_monday = ((cn.dt.weekday == 0) & (cn.dt.hour == 0) & (cn.dt.minute == 0)).to_numpy(dtype=bool)
    print(f"bars={len(c):,}  features ready ({time.time()-t0:.0f}s)", flush=True)

    combos = [
        (er_thr, er_long_thr, adx_thr, cd)
        for er_thr in (0.35, 999.0)
        for er_long_thr in (0.30, 0.40, 0.50)
        for adx_thr in (20, 25)
        for cd in (1, 2)
    ]
    results = []
    for er_thr, er_long_thr, adx_thr, cd in combos:
        r = run_gated(
            o, h, l, c, ts, er, er_long, adx, rng, day_change, is_monday,
            er_thr=er_thr, er_long_thr=er_long_thr, adx_thr=adx_thr, cooldown_days=cd,
        )
        yrs = stats_per_year(r["pnl"], ts, CAP)
        row = {
            "er_thr": er_thr,
            "er168_thr": er_long_thr,
            "adx_thr": adx_thr,
            "cooldown": cd,
            "total_pct": r["net_pnl_pct"],
            "total_live_pct": r["net_pnl_pct"] * LIVE_SCALE,
            "maxdd_pct": r["max_dd_pct"],
            "maxdd_live_pct": r["max_dd_pct"] * LIVE_SCALE,
            "trips": r["trips"],
            "deploys": r["deploys"],
            "gate_flattens": r["gate_flattens"],
            "disaster_stops": r["disaster_stops"],
            "fees": r["fees"],
        }
        for y in yrs:
            row[f"y{y['year']}_pct"] = round(y["ret_pct"], 2)
            row[f"y{y['year']}_dd"] = round(y["maxdd_pct"], 2)
        results.append(row)
        print(
            f"ER24 {'off' if er_thr>10 else f'{er_thr:.2f}'} ER168{er_long_thr:.2f} "
            f"ADX{adx_thr} CD{cd}: 2024-26 {r['net_pnl_pct']:+.2f}% "
            f"(live {r['net_pnl_pct']*LIVE_SCALE:+.1f}%) dd={r['max_dd_pct']:.2f}% "
            f"| y24 {row.get('y2024_pct','--'):>7} y25 {row.get('y2025_pct','--'):>7} "
            f"y26 {row.get('y2026_pct','--'):>7} | trips={r['trips']:,} "
            f"deploys={r['deploys']} gateStop={r['gate_flattens']} disaster={r['disaster_stops']}",
            flush=True,
        )

    df = pd.DataFrame(results)
    out = os.path.join(ROOT, "output", "backtest_daily_gate.csv")
    df.to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")

    print("\n=== 最佳组合（按 2024-26 累计，名义口径） ===")
    best = df.sort_values("total_pct", ascending=False).head(5)
    cols = [c for c in ["er_thr", "er168_thr", "adx_thr", "cooldown", "total_pct", "maxdd_pct",
                        "y2024_pct", "y2025_pct", "y2026_pct", "trips",
                        "gate_flattens", "disaster_stops"] if c in best.columns]
    print(best[cols].to_string(index=False))

    print("\n=== 对照：B2 周级门控（此前结果） ===")
    print("  B2: 2024 -9.51% | 2025 +9.40% | 2026 +6.54% | 合计 +5.47% 名义, DD 18.41%")


if __name__ == "__main__":
    main()
