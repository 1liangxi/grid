"""Regime research: range-vs-trend detectors on BTC 1m (2025-01 ~ 2026-08).

Compares four causal detectors as gates on the two candidate legs:
  - grid leg : weekly neutral grid, adaptive 72h width (2~6%), executed on 1m
  - trend leg: Donchian(20) + 2xATR stop, Turtle 1% risk, daily bars
Then combines them via hard switching / soft capital allocation.
2025 is treated as the blind year, 2026 as the current year; parameters frozen.

Usage:
  python scripts/regime_research.py            # full run
  python scripts/regime_research.py --weeks 8  # smoke test (first N weeks)
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_grid import run_neutral_live  # noqa: E402
from backtest_perp import MAKER_FEE, TAKER_FEE, FUNDING_SCENARIOS  # noqa: E402

CAP = 10_000.0
NL = 21
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
CN_TZ = "Asia/Shanghai"
START_MS = 1_704_067_200_000  # 2024-01-01 00:00 UTC


def load_1m(symbol: str = "BTCUSDT", start_ms: int = START_MS) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' "
        "AND ts_utc >= ? ORDER BY ts_utc",
        conn,
        params=(symbol, start_ms),
    )
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert(CN_TZ)
    return df.sort_values("ts_utc").reset_index(drop=True)


def wilder(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(alpha=1 / n, adjust=False).mean()


def build_features(h: pd.DataFrame) -> pd.DataFrame:
    """Causal 1h features. f[t] uses data through time t (inclusive)."""
    c = h["close"]
    logret = np.log(c / c.shift(1))
    f = pd.DataFrame(index=h.index)
    f["er24"] = (c - c.shift(24)).abs() / c.diff().abs().rolling(24).sum()
    f["rng24"] = (h["high"].rolling(24).max() - h["low"].rolling(24).min()) / c
    f["rng72"] = (h["high"].rolling(72).max() - h["low"].rolling(72).min()) / c
    f["rv24"] = logret.rolling(24).std() * np.sqrt(24)  # daily-vol estimate

    up = h["high"].diff()
    dn = -h["low"].diff()
    plus_dm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=h.index)
    minus_dm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=h.index)
    tr = pd.Series(
        np.maximum(
            h["high"] - h["low"],
            np.maximum((h["high"] - c.shift(1)).abs(), (h["low"] - c.shift(1)).abs()),
        ),
        index=h.index,
    )
    atr = wilder(tr, 14)
    pdi = 100 * wilder(plus_dm, 14) / atr
    mdi = 100 * wilder(minus_dm, 14) / atr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    f["adx14"] = wilder(dx, 14)
    return f


def build_weeks(
    df1m: pd.DataFrame,
    h: pd.DataFrame,
    f: pd.DataFrame,
    max_weeks: int | None = None,
    nl: int = NL,
    stop_buffer: float = 0.02,
    skip_band: float = 0.25,
    rp_fixed: float | None = None,
    rp_clamp: tuple[float, float] = (0.02, 0.06),
    funding_rate: float = FUNDING,
    funding_mode: str = "both_pay",
) -> pd.DataFrame:
    """Weekly (Mon 00:00 CN -> next Mon) neutral-grid runs on 1m bars.

    Adaptive width: trailing 72h range at session start, clamped to [2%, 6%].
    Detector state = last complete 1h bar strictly before session start.
    """
    start = df1m["ts_cn"].min().normalize()
    start += timedelta(days=(0 - start.weekday()) % 7)
    end_cn = df1m["ts_cn"].max()
    starts = []
    cur = start
    while cur + timedelta(days=7) <= end_cn:
        starts.append(cur)
        cur += timedelta(days=7)
    if max_weeks:
        starts = starts[:max_weeks]

    rows = []
    for ws in starts:
        ws_utc = ws.tz_convert("UTC")
        fh = f[f.index <= ws_utc]
        if len(fh) < 72:
            continue
        st = fh.iloc[-1]
        rp = rp_fixed if rp_fixed is not None else float(np.clip(st["rng72"], *rp_clamp))
        sub = df1m[(df1m["ts_cn"] >= ws) & (df1m["ts_cn"] < ws + timedelta(days=7))]
        if len(sub) < 1000:
            continue
        res = run_neutral_live(
            sub, CAP, nl, rp, MAKER_FEE, TAKER_FEE, funding_rate,
            stop_buffer=stop_buffer, skip_band=skip_band, funding_mode=funding_mode,
        )
        rows.append(
            {
                "week_start": ws,
                "year": ws.year,
                "week_close": float(sub["close"].iloc[-1]),
                "er24": st["er24"],
                "adx14": st["adx14"],
                "rng24": st["rng24"],
                "rv24": st["rv24"],
                "rp": rp,
                "ret": res["net_pnl_pct"] / 100.0,
                "bh": res["buy_hold_pnl_pct"] / 100.0,
                "trips": res["round_trips"],
                "stopped": res["stopped"],
            }
        )
    return pd.DataFrame(rows)


def run_trend_trades(
    h: pd.DataFrame, f: pd.DataFrame, risk_pct: float = 0.01, stop_atr: float = 2.0
) -> list[dict]:
    """Donchian(20) breakout on daily bars with 2xATR stop, Turtle 1% risk.

    Signal at day d close -> executed at day d+1 open. Detector state = last
    1h feature of day d. Longs and shorts are sequential (SODEX-compatible).
    """
    d = h.resample("1D").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    c = d["close"]
    tr = pd.Series(
        np.maximum(
            d["high"] - d["low"],
            np.maximum((d["high"] - c.shift(1)).abs(), (d["low"] - c.shift(1)).abs()),
        ),
        index=d.index,
    )
    d["atr14"] = wilder(tr, 14)
    d["hh20"] = d["high"].rolling(20).max().shift(1)
    d["ll20"] = d["low"].rolling(20).min().shift(1)
    d["hh10"] = d["high"].rolling(10).max().shift(1)
    d["ll10"] = d["low"].rolling(10).min().shift(1)
    fd = f.resample("1D").last()
    d = d.join(fd[["er24", "adx14", "rng24", "rv24"]], how="left")

    trades: list[dict] = []
    equity = CAP
    pos = None
    for i in range(1, len(d)):
        day = d.index[i]
        o, hi, lo, cl = (
            float(d["open"].iloc[i]),
            float(d["high"].iloc[i]),
            float(d["low"].iloc[i]),
            float(d["close"].iloc[i]),
        )
        if pos is None:
            prev = d.iloc[i - 1]
            if pd.isna(prev["hh20"]) or pd.isna(prev["atr14"]):
                continue
            if prev["close"] > prev["hh20"]:
                side = 1.0
            elif prev["close"] < prev["ll20"]:
                side = -1.0
            else:
                continue
            qty = (risk_pct * equity) / (stop_atr * prev["atr14"])
            entry = o
            stop = entry - side * stop_atr * prev["atr14"]
            pos = {
                "side": side, "qty": qty, "entry": entry, "entry_day": day,
                "stop": stop, "atr": prev["atr14"],
                "feat": prev[["er24", "adx14", "rng24", "rv24"]].to_dict(),
            }
            continue

        # manage position
        stop_hit = (pos["side"] == 1 and lo <= pos["stop"]) or (
            pos["side"] == -1 and hi >= pos["stop"]
        )
        exit_price = None
        if stop_hit:
            exit_price = pos["stop"]
        elif pos["side"] == 1 and cl < d["ll10"].iloc[i]:
            exit_price = cl
        elif pos["side"] == -1 and cl > d["hh10"].iloc[i]:
            exit_price = cl
        if exit_price is None:
            continue

        entry_n = pos["qty"] * pos["entry"]
        exit_n = pos["qty"] * exit_price
        fees = entry_n * TAKER_FEE + exit_n * TAKER_FEE
        gross = pos["qty"] * (exit_price - pos["entry"]) * pos["side"]
        hours = (day - pos["entry_day"]).total_seconds() / 3600.0
        funding = entry_n * FUNDING * max(hours, 0.0)
        pnl = gross - fees - funding
        trades.append(
            {
                "entry_day": pos["entry_day"],
                "exit_day": day,
                "side": pos["side"],
                "hours": hours,
                "pnl": pnl,
                "ret": pnl / equity,
                "er24": pos["feat"]["er24"],
                "adx14": pos["feat"]["adx14"],
                "rng24": pos["feat"]["rng24"],
                "rv24": pos["feat"]["rv24"],
            }
        )
        equity += pnl
        pos = None
    return trades


def trend_daily_equity(trades: list[dict], start: pd.Timestamp, end: pd.Timestamp) -> pd.Series:
    """Daily equity from a trade list (trades assumed fully closed, sequential)."""
    idx = pd.date_range(start.tz_convert("UTC").normalize(),
                        end.tz_convert("UTC").normalize(),
                        freq="D", tz="UTC")
    eq = pd.Series(CAP, index=idx)
    for t in trades:
        d = t["exit_day"].normalize()
        if d in eq.index:
            eq.loc[d:] += t["pnl"]
    return eq


def weekly_returns(equity_daily: pd.Series) -> pd.Series:
    """Weekly (Mon 00:00 CN) simple returns from a daily equity series."""
    cn = equity_daily.tz_convert("Asia/Shanghai")
    weeks = cn.resample("W-MON").last()
    ret = weeks.pct_change().dropna()
    return ret.rename("trend_ret")


def stats_from_weeks(series: pd.Series, capital: float = CAP) -> dict:
    eq = (1 + series).cumprod() * capital
    peak = eq.cummax()
    dd = ((eq - peak) / peak).min()
    return {
        "n": int(len(series)),
        "cum": (1 + series).prod() - 1,
        "avg": float(series.mean()),
        "win": float((series > 0).mean()),
        "maxdd": float(dd),
    }


def grid_stats(weeks: pd.DataFrame, mask: pd.Series) -> dict:
    s = weeks.loc[mask, "ret"]
    if len(s) == 0:
        return {"n": 0, "cum": np.nan, "avg": np.nan, "win": np.nan, "maxdd": np.nan}
    return stats_from_weeks(s)


def cooldown_series(
    weeks: pd.DataFrame,
    er_thr: float = 0.30,
    cool_weeks: int = 0,
    need_dist: float = 0.0,
    halve_high_rv: bool = False,
    skip_high_rv: bool = False,
    rv_thr: float = 0.02,
) -> pd.Series:
    """Weekly grid returns under ER gate + stop-out cooldown + vol risk overlay.

    Deploy requires ER < er_thr. After a stopped week:
      - cool_weeks>0 : skip the next `cool_weeks` weeks entirely;
      - need_dist>0  : additionally stay out until price has moved more than
                       `need_dist` from the stop-week close.
    Risk overlay: weeks with RV24 >= rv_thr are skipped or halved.
    """
    rets = []
    last_stop_i = -10**9
    last_stop_close = None
    for i, (_, row) in enumerate(weeks.iterrows()):
        deploy = bool(row["er24"] < er_thr)
        if cool_weeks and i - last_stop_i <= cool_weeks:
            deploy = False
        if need_dist and last_stop_close is not None and pd.notna(row["week_close"]):
            if abs(row["week_close"] / last_stop_close - 1) < need_dist:
                deploy = False
        r = 0.0
        if deploy:
            if skip_high_rv and row["rv24"] >= rv_thr:
                deploy = False
            else:
                r = row["ret"]
                if halve_high_rv and row["rv24"] >= rv_thr:
                    r *= 0.5
        if deploy and row["stopped"]:
            last_stop_i = i
            last_stop_close = row.get("week_close") if need_dist else None
        rets.append(r)
    return pd.Series(rets, index=weeks.index)


def trend_weekly_from_trades(trades: list[dict], mask: list[bool], start, end) -> pd.Series:
    sel = [t for t, m in zip(trades, mask) if m]
    if not sel:
        return pd.Series(dtype=float)
    return weekly_returns(trend_daily_equity(sel, start, end))


def trend_stats(wr: pd.Series, n_trades: int) -> dict:
    if wr.empty:
        return {"n": 0, "cum": np.nan, "avg": np.nan, "win": np.nan, "maxdd": np.nan}
    st = stats_from_weeks(wr)
    st["n"] = n_trades
    return st


def print_split(title: str, rows: list[tuple[str, dict]]) -> None:
    print(f"\n=== {title} ===")
    print(f"{'策略':<38}{'样本数':>7}{'累计收益%':>10}{'平均/周%':>9}{'周胜率%':>8}{'最大回撤%':>9}")
    for label, r in rows:
        if r["n"] == 0 or np.isnan(r["cum"]):
            print(f"{label:<38}{r['n']:>5}{'--':>10}")
            continue
        print(
            f"{label:<38}{r['n']:>5}{r['cum']*100:>10.2f}{r['avg']*100:>9.3f}"
            f"{r['win']*100:>8.1f}{r['maxdd']*100:>9.2f}"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--weeks", type=int, default=None, help="smoke test: first N weeks")
    parser.add_argument("--symbol", default="BTCUSDT", help="perp symbol (default BTCUSDT)")
    args = parser.parse_args()

    df1m = load_1m(args.symbol)
    h = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h)
    weeks = build_weeks(df1m, h, f, max_weeks=args.weeks)
    trades = run_trend_trades(h, f)
    print(f"weeks={len(weeks)}  trades={len(trades)}")
    print(
        pd.DataFrame(trades)[["entry_day", "exit_day", "side", "hours", "pnl", "ret", "er24", "adx14", "rv24"]]
        .round(4).to_string(index=False)
    )
    print(
        weeks[["week_start", "rp", "er24", "adx14", "rng24", "rv24", "ret", "trips", "stopped"]]
        .round(3)
        .to_string(index=False)
    )

    # ---- trend daily equity (ungated + gated) ----
    overall_start = weeks["week_start"].min().tz_convert("UTC")
    overall_end = weeks["week_start"].max().tz_convert("UTC") + timedelta(days=7)
    tr_ret_ungated = weekly_returns(trend_daily_equity(trades, overall_start, overall_end))

    gates = {
        "ER24<0.25": lambda r: r["er24"] < 0.25,
        "ER24<0.30": lambda r: r["er24"] < 0.30,
        "ER24<0.35": lambda r: r["er24"] < 0.35,
        "ADX<20": lambda r: r["adx14"] < 20,
        "ADX<25": lambda r: r["adx14"] < 25,
        "ADX<30": lambda r: r["adx14"] < 30,
        "RNG24<1.5%": lambda r: r["rng24"] < 0.015,
        "RNG24<2.0%": lambda r: r["rng24"] < 0.020,
        "RV24<1.5%": lambda r: r["rv24"] < 0.015,
        "RV24<2.0%": lambda r: r["rv24"] < 0.020,
        "ER<0.30 且 RV<2%": lambda r: (r["er24"] < 0.30) & (r["rv24"] < 0.020),
        "ER<0.30 且 RNG<2%": lambda r: (r["er24"] < 0.30) & (r["rng24"] < 0.020),
    }

    for year in (2025, 2026):
        wy = weeks[weeks["year"] == year]
        if wy.empty:
            continue
        y_start = wy["week_start"].min().tz_convert("UTC")
        y_end = wy["week_start"].max().tz_convert("UTC") + timedelta(days=7)
        g_base = grid_stats(wy, pd.Series(True, index=wy.index))
        bh = stats_from_weeks(wy["bh"])
        rows: list[tuple[str, dict]] = [
            ("网格 24/7（自适应72h）", g_base),
            ("买入持有（周口径）", bh),
        ]
        for label, cond in gates.items():
            flag = wy.apply(cond, axis=1)
            g = grid_stats(wy, flag)
            skipped_stops = int((~flag & wy["stopped"]).sum())
            total_stops = int(wy["stopped"].sum())
            rows.append((f"网格 · 仅当 {label}（跳过止损周 {skipped_stops}/{total_stops}）", g))
        print_split(f"{year} · 网格腿（阈值门槛）", rows)

        # trend leg: gate = NOT range-flag at entry
        ungated_wr = tr_ret_ungated[tr_ret_ungated.index.year == year]
        n_yr = sum(1 for t in trades if t["exit_day"].year == year)
        tr_rows: list[tuple[str, dict]] = [
            ("趋势 24/7（唐奇安+ATR）", trend_stats(ungated_wr, n_yr)),
        ]
        for label, cond in gates.items():
            mask = [not bool(cond(t)) for t in trades]
            wr = trend_weekly_from_trades(trades, mask, overall_start, overall_end)
            wr = wr[wr.index.year == year]
            n_yr = sum(1 for t in trades if t["exit_day"].year == year and not bool(cond(t)))
            tr_rows.append((f"趋势 · 仅当 非{label}", trend_stats(wr, n_yr)))
        print_split(f"{year} · 趋势腿（阈值门槛）", tr_rows)

    # ---- combination: hard switch / soft allocation ----
    # align trend weekly returns to grid weeks
    wk = weeks.copy()
    wk["week_start"] = wk["week_start"].dt.tz_localize(None)
    tr = tr_ret_ungated.reset_index()
    tr.columns = ["ts", "trend_ret"]
    tr["ts"] = tr["ts"].dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
    merged = wk.merge(tr, left_on="week_start", right_on="ts", how="left").fillna(0.0)

    combos: list[tuple[str, pd.Series]] = [
        ("100% 网格", pd.Series(1.0, index=merged.index)),
        ("100% 趋势", pd.Series(0.0, index=merged.index)),
        ("硬切换（ER<0.30 网格，否则趋势）", (merged["er24"] < 0.30).astype(float)),
        ("硬切换（ADX<25 网格，否则趋势）", (merged["adx14"] < 25).astype(float)),
        ("硬切换（RNG24<2% 网格，否则趋势）", (merged["rng24"] < 0.02).astype(float)),
        ("硬切换（ER<0.30 且 RNG24<2%）", ((merged["er24"] < 0.30) & (merged["rng24"] < 0.02)).astype(float)),
        ("软分配（w=1-ER/0.5）", np.clip(1 - merged["er24"] / 0.5, 0, 1)),
        ("软分配（w=1-ADX/30）", np.clip(1 - merged["adx14"] / 30, 0, 1)),
    ]
    for year in (2025, 2026):
        m = merged[merged["year"] == year]
        if m.empty:
            continue
        rows = []
        for label, w in combos:
            ret = w.loc[m.index] * m["ret"] + (1 - w.loc[m.index]) * m["trend_ret"]
            rows.append((label, stats_from_weeks(ret)))
        print_split(f"{year} · 组合（硬切换 vs 软分配）", rows)

    # ---- both years combined ----
    g_rows: list[tuple[str, dict]] = [
        ("网格 24/7（自适应72h）", grid_stats(weeks, pd.Series(True, index=weeks.index))),
    ]
    for label, cond in gates.items():
        flag = weeks.apply(cond, axis=1)
        g_rows.append((f"网格 · 仅当 {label}", grid_stats(weeks, flag)))
    print_split("2025+2026 · 网格腿（两年合并）", g_rows)

    t_rows: list[tuple[str, dict]] = [
        ("趋势 24/7（唐奇安+ATR）", trend_stats(tr_ret_ungated, len(trades))),
    ]
    for label, cond in gates.items():
        mask = [not bool(cond(t)) for t in trades]
        t_rows.append((
            f"趋势 · 仅当 非{label}",
            trend_stats(trend_weekly_from_trades(trades, mask, overall_start, overall_end), sum(mask)),
        ))
    print_split("2025+2026 · 趋势腿（两年合并）", t_rows)

    print_split("2025+2026 · 组合（两年合并）", [
        (label, stats_from_weeks(
            w.loc[merged.index] * merged["ret"] + (1 - w.loc[merged.index]) * merged["trend_ret"]
        ))
        for label, w in combos
    ])

    # ---- ER gate x cooldown x vol overlay on the grid leg ----
    cool_cfgs: list[tuple[str, dict]] = [
        ("ER<0.30 门控（基准）", dict(er_thr=0.30)),
        ("+ 止损后冷却 1 周", dict(er_thr=0.30, cool_weeks=1)),
        ("+ 止损后冷却 2 周", dict(er_thr=0.30, cool_weeks=2)),
        ("+ 距止损价 5% 才恢复", dict(er_thr=0.30, need_dist=0.05)),
        ("+ 冷却1周 + 距5%", dict(er_thr=0.30, cool_weeks=1, need_dist=0.05)),
        ("+ 高波动周收益减半", dict(er_thr=0.30, halve_high_rv=True)),
        ("+ 高波动周直接跳过", dict(er_thr=0.30, skip_high_rv=True)),
        ("+ 冷却1周 + 高波动减半", dict(er_thr=0.30, cool_weeks=1, halve_high_rv=True)),
        ("无门控 + 冷却1周（对照）", dict(er_thr=1.0, cool_weeks=1)),
        ("无门控 + 距止损5%（对照）", dict(er_thr=1.0, need_dist=0.05)),
        ("无门控 + 冷却1周+距5%", dict(er_thr=1.0, cool_weeks=1, need_dist=0.05)),
    ]
    for year in (2025, 2026, None):
        wk = weeks if year is None else weeks[weeks["year"] == year]
        if wk.empty:
            continue
        rows = [("网格 24/7（基线）", stats_from_weeks(wk["ret"]))]
        for label, kw in cool_cfgs:
            rows.append((label, stats_from_weeks(cooldown_series(wk, **kw))))
        print_split(f"{year or '2025+2026'} · 网格腿（ER×冷却×波动率叠加）", rows)


if __name__ == "__main__":
    main()
