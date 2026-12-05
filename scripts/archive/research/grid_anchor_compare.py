"""Compare re-anchor policies for the lockdown (装死) grid on BTC 1m.

  A) weekly fixed re-anchor : existing framework (build_weeks, independent
     weeks, inventory forced-flattened at each Monday 00:00).
  B) continuous, event re-anchor : one account for the whole period; the grid
     only re-anchors when inventory is flat AND price closed outside the old
     range (also after the disaster stop flattens). No forced weekly cut.
  C) continuous, never re-anchor : baseline of what re-anchoring buys us.

Same params everywhere: 18 levels, lockdown 6, 6% disaster stop, adaptive 72h
width (2~6%) at anchor time, maker 0.01% / taker 0.04%, funding both-pay.

Usage:
  python scripts/grid_anchor_compare.py --weeks 4   # smoke
  python scripts/grid_anchor_compare.py             # full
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

from regime_research import build_features, build_weeks, load_1m  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import (  # noqa: E402
    run_neutral_baseline_arr,
    run_neutral_lockdown,
    to_arrays,
)

CAP = 10_000.0
NL = 18
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
WIDTH_MIN, WIDTH_MAX = 0.02, 0.06
LIVE_NOTIONAL, LIVE_BALANCE = 2400.0, 400.0


def _rng72(h, l, c) -> np.ndarray:
    """Causal 72h (4320 bars) high-low range / close, shifted by 1 bar."""
    win = 72 * 60
    hh = pd.Series(h).rolling(win).max().shift(1).to_numpy()
    ll = pd.Series(l).rolling(win).min().shift(1).to_numpy()
    r = (hh - ll) / c
    r = np.where(np.isfinite(r), r, 0.04)
    return np.clip(r, WIDTH_MIN, WIDTH_MAX)


def _sma72(c) -> np.ndarray:
    """Causal 72h close average, shifted by 1 bar."""
    s = pd.Series(c).rolling(72 * 60).mean().shift(1).to_numpy()
    return s


def _er24(c) -> np.ndarray:
    """Causal 24h efficiency ratio, shifted by 1 bar."""
    diff = pd.Series(c).diff().abs()
    path = diff.rolling(24 * 60).sum()
    net = (pd.Series(c) - pd.Series(c).shift(24 * 60)).abs()
    er = (net / path.replace(0, np.nan)).to_numpy()
    er = np.where(np.isfinite(er), er, 0.5)
    return er


def run_continuous(
    o, h, l, c, ts, rng72,
    capital=CAP,
    n_levels=NL,
    lock_levels=6,
    disaster=0.06,
    maker_fee=MAKER_FEE,
    taker_fee=TAKER_FEE,
    hourly_funding=FUNDING,
    anchor_mode="event",
    center_mode="close",
    er_gate=False,
    cooldown_hours=72,
    sma72=None,
    er24=None,
) -> dict:
    n = len(c)
    cash = capital
    fees = 0.0
    realized = 0.0
    funding_total = 0.0
    trips = 0
    n_buys = 0
    n_sells = 0
    anchors: list[dict] = []
    center = lower = upper = 0.0
    levels = np.zeros(1)
    spacing = band = q = 0.0
    buy_levels: set[int] = set()
    sell_levels: set[int] = set()

    def deploy(center_price, ts_ms):
        nonlocal center, lower, upper, levels, spacing, band, q, buy_levels, sell_levels
        if center_mode == "sma" and sma72 is not None and np.isfinite(sma72[t]):
            center = float(sma72[t])
        else:
            center = float(center_price)
        w = float(np.clip(rng72[t], WIDTH_MIN, WIDTH_MAX))
        lower = center * (1 - w / 2)
        upper = center * (1 + w / 2)
        levels = np.linspace(lower, upper, n_levels)
        spacing = float(levels[1] - levels[0])
        band = spacing * 0.25
        q = capital / n_levels / center
        buy_levels = {i for i, x in enumerate(levels) if x < center - band}
        sell_levels = {i for i, x in enumerate(levels) if x > center + band}
        anchors.append({"ts": ts_ms, "center": center, "width": w})

    t = 0
    deploy(o[0], int(ts[0]))
    long_qty = np.zeros(n_levels)
    long_cost = np.zeros(n_levels)
    short_qty = np.zeros(n_levels)
    short_proceeds = np.zeros(n_levels)
    inventory = 0.0
    lock_q = lock_levels * (capital / n_levels / center)
    last_anchor_ms = -10**18
    equity = []
    prev = float(o[0])
    last_funding_hour = None

    def flatten(price):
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

        # ---- grid fills with lockdown freeze ----
        long_locked = inventory >= lock_q
        short_locked = inventory <= -lock_q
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
            if long_qty[i] == 0 and i in buy_levels and not long_locked:
                amt = levels[i] * q
                fee = amt * maker_fee
                cash -= amt + fee
                fees += fee
                long_qty[i] = q
                long_cost[i] = amt
                inventory += q
                n_buys += 1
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
            if short_qty[i] == 0 and i in sell_levels and not short_locked:
                amt = levels[i] * q
                fee = amt * maker_fee
                cash += amt - fee
                fees += fee
                short_qty[i] = q
                short_proceeds[i] = amt - fee
                inventory -= q
                n_sells += 1

        # funding
        if hourly_funding and now_ms % 3_600_000 == 0 and now_ms != last_funding_hour:
            last_funding_hour = now_ms
            pay = abs(inventory) * close * hourly_funding
            cash -= pay
            funding_total += pay

        # disaster stop (flattens; event re-anchor then kicks in)
        if disaster and (close < lower * (1 - disaster) or close > upper * (1 + disaster)):
            flatten(close)

        # event re-anchor: flat inventory AND price outside old range
        if (
            anchor_mode == "event"
            and abs(inventory) < 1e-9
            and (close > upper or close < lower)
            and now_ms - last_anchor_ms >= cooldown_hours * 3_600_000
        ):
            if not (er_gate and er24 is not None and er24[t] >= 0.30):
                deploy(close, now_ms)
                last_anchor_ms = now_ms
                lock_q = lock_levels * (capital / n_levels / center)
                prev = close
                equity.append(cash + inventory * close)
                continue

        prev = close
        equity.append(cash + inventory * close)

    # final flatten
    flatten(float(c[-1]))
    net_pnl = cash - capital
    eq = np.array(equity)
    peak = np.maximum.accumulate(eq)
    max_dd = float(np.max((peak - eq) / peak)) if len(eq) else 0.0
    return {
        "net_pnl_pct": net_pnl / capital * 100,
        "max_dd_pct": max_dd * 100,
        "fees": fees,
        "funding_total": funding_total,
        "trips": trips,
        "anchors": len(anchors),
        "anchor_list": anchors,
        "equity": eq,
    }


def weekly_ret_from_equity(eq, ts_ms):
    """Weekly simple returns from a continuous equity path (Mon 00:00 CN)."""
    idx = pd.to_datetime(ts_ms, unit="ms", utc=True).tz_convert("Asia/Shanghai")
    s = pd.Series(eq, index=idx)
    wk = s.resample("W-MON").last()
    return wk.pct_change().dropna()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--weeks", type=int, default=None)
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
    rng72 = _rng72(h, l, c)
    sma72 = _sma72(c)
    er24 = _er24(c)
    print(f"bars={len(c)}")

    # A) weekly fixed re-anchor (existing framework)
    h1 = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h1)
    weeks = build_weeks(df1m, h1, f, max_weeks=args.weeks, nl=NL)
    wk_rets = []
    for ws in weeks["week_start"]:
        sub = df1m[(df1m["ts_cn"] >= ws) & (df1m["ts_cn"] < ws + timedelta(days=7))]
        arr = to_arrays(sub)
        rp = float(weeks.loc[weeks["week_start"] == ws, "rp"].iloc[0])
        res = run_neutral_lockdown(
            arr, CAP, NL, rp, MAKER_FEE, TAKER_FEE, FUNDING,
            stop_buffer=0.02, skip_band=0.25, funding_mode="both_pay",
            lock_levels=6, disaster_buffer=0.06,
        )
        wk_rets.append(res["net_pnl_pct"] / 100.0)
    wk = pd.Series(wk_rets)
    cum_a = float((1 + wk).prod() - 1) * 100
    dd_a = float(((1 + wk).cumprod().div((1 + wk).cumprod().cummax()) - 1).min()) * 100
    scale = LIVE_NOTIONAL / LIVE_BALANCE

    # B family) continuous event re-anchor variants
    variants = [
        ("B  事件重锚(追价)", dict(anchor_mode="event")),
        ("B2 事件重锚+平滑中心", dict(anchor_mode="event", center_mode="sma", sma72=sma72)),
        ("B3 事件重锚+ER门控", dict(anchor_mode="event", er_gate=True, er24=er24)),
        ("B4 事件重锚+平滑+门控",
         dict(anchor_mode="event", center_mode="sma", sma72=sma72, er_gate=True, er24=er24)),
        ("C  永不重锚", dict(anchor_mode="never")),
    ]
    cont = {}
    for label, kw in variants:
        r = run_continuous(o, h, l, c, ts, rng72, **kw)
        wr = weekly_ret_from_equity(r["equity"], ts)
        cont[label] = {
            "cum": float((1 + wr).prod() - 1) * 100,
            "dd": float(((1 + wr).cumprod().div((1 + wr).cumprod().cummax()) - 1).min()) * 100,
            "worst": float(wr.min()) * 100,
            "worst_live": float(wr.min()) * 100 * scale,
            "trips": r["trips"],
            "anchors": r["anchors"],
            "anchor_list": r["anchor_list"],
        }

    print("\n=== 重锚策略对比（装死6层 + 6%灾难，名义口径） ===")
    print(
        f"{'policy':<26}{'cum%':>9}{'maxDD%':>9}{'worst周%':>9}{'worst实盘%':>10}{'trips':>7}{'锚点数':>7}"
    )
    rows = [("A 每周固定重锚", cum_a, dd_a, wk.min() * 100, wk.min() * 100 * scale, int(wk.sum()), len(weeks))]
    rows += [
        (label, v["cum"], v["dd"], v["worst"], v["worst_live"], v["trips"], v["anchors"])
        for label, v in cont.items()
    ]
    for label, cum, dd, wr, wr_live, trips, anchors in rows:
        print(
            f"{label:<26}{cum:>9.2f}{dd:>9.2f}{wr:>9.2f}{wr_live:>10.2f}{trips:>7}{anchors:>7}"
        )

    print("\nB4 事件重锚+平滑+门控 明细（前 12 次）:")
    for a in cont["B4 事件重锚+平滑+门控"]["anchor_list"][:12]:
        dt = pd.to_datetime(a["ts"], unit="ms", utc=True).tz_convert("Asia/Shanghai")
        print(f"  {dt.strftime('%Y-%m-%d %H:%M')}  center={a['center']:.0f}  width={a['width']*100:.1f}%")

    out = os.path.join(ROOT, "output", "grid_anchor_compare.csv")
    pd.DataFrame(
        {
            "policy": [r[0] for r in rows],
            "cum_pct": [r[1] for r in rows],
            "maxdd_pct": [r[2] for r in rows],
            "worst_week_pct": [r[3] for r in rows],
            "worst_live_pct": [r[4] for r in rows],
            "anchors": [r[6] for r in rows],
        }
    ).to_csv(out, index=False)
    print(f"\nsaved -> {out}  ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
