"""Analysis engine: turn a user-specified range into metrics, backtests and a verdict.

All numbers are computed locally from the SQLite store. The DeepSeek layer (P2)
only interprets these numbers; this module never guesses.
"""

from __future__ import annotations

import math
import os
import sys
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_grid import build_sessions, run_long_live, run_neutral_live, CN_TZ  # noqa: E402
from backtest_perp import MAKER_FEE, TAKER_FEE, FUNDING_SCENARIOS  # noqa: E402
from backtest_risk import prior_week_returns  # noqa: E402
from weekend_grid_bot.grid import GridQuantizationError, build_absolute_grid  # noqa: E402

CAPITAL_DEFAULT = 10_000.0
REFERENCE_LEVELS = 21  # AI 解读统一使用的固定参考层数（与用户输入无关）
HOURS_PER_BAR = {"15m": 0.25, "5m": 1 / 12}


def _f(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)


def _i(v):
    return None if v is None else int(v)


def _trailing_vol_percentile(ret: np.ndarray, bars7: int, bars90: int) -> float:
    """Current 7d realized-vol percentile within the actual trailing 90d window."""
    if len(ret) < bars7:
        return 50.0
    trailing = ret[-min(len(ret), bars90) :]
    current = float(np.std(ret[-bars7:]))
    step = max(bars7 // 2, 1)
    endpoints = list(range(bars7, len(trailing) + 1, step))
    if not endpoints or endpoints[-1] != len(trailing):
        endpoints.append(len(trailing))
    vols = [
        float(np.std(trailing[end - bars7 : end]))
        for end in endpoints
        if end >= bars7
    ]
    vols = [value for value in vols if not np.isnan(value)]
    return float(np.mean([value <= current for value in vols]) * 100) if vols else 50.0


def atr_series(df: pd.DataFrame, n: int = 14) -> np.ndarray:
    """Wilder ATR on OHLC arrays."""
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    tr = np.maximum(
        high[1:] - low[1:],
        np.maximum(np.abs(high[1:] - close[:-1]), np.abs(low[1:] - close[:-1])),
    )
    out = np.full(len(df), np.nan)
    if len(df) <= n:
        return out
    out[n] = tr[:n].mean()
    for i in range(n + 1, len(df)):
        out[i] = (out[i - 1] * (n - 1) + tr[i - 1]) / n
    return out


def market_state(df: pd.DataFrame, timeframe: str = "15m") -> dict:
    """Verdict: is the market range-bound right now? (price data only, P1)."""
    bars7 = int(7 * 24 / HOURS_PER_BAR[timeframe])
    bars14 = int(14 * 24 / HOURS_PER_BAR[timeframe])
    bars30 = int(30 * 24 / HOURS_PER_BAR[timeframe])
    bars90 = int(90 * 24 / HOURS_PER_BAR[timeframe])

    close = df["close"].to_numpy(dtype=float)
    ret = np.diff(close) / close[:-1]
    last = float(close[-1])

    # Realized per-bar vol, current 7d vs actual trailing-90d percentile.
    vol_pct = _trailing_vol_percentile(ret, bars7, bars90)

    # Kaufman efficiency ratio over 14 days: 1 = pure trend, 0 = pure chop.
    direction = abs(close[-1] - close[-1 - bars14])
    path = float(np.sum(np.abs(np.diff(close[-1 - bars14 :]))))
    eff = float(direction / path) if path > 0 else 0.0

    # 30d price channel.
    hi = float(np.max(close[-bars30:]))
    lo = float(np.min(close[-bars30:]))
    channel_width = (hi - lo) / lo * 100
    channel_pos = (last - lo) / (hi - lo) * 100 if hi > lo else 50.0

    ret7 = float(close[-1] / close[-1 - bars7] - 1) * 100 if len(close) > bars7 else 0.0
    ret14 = float(close[-1] / close[-1 - bars14] - 1) * 100 if len(close) > bars14 else 0.0

    atr = atr_series(df)
    atr_now = float(atr[-1]) if len(atr) and not np.isnan(atr[-1]) else np.nan
    atr_pct = atr_now / last * 100 if atr_now == atr_now else np.nan

    trend_score = eff
    range_score = 1.0 - vol_pct / 100.0
    if trend_score >= 0.45:
        verdict = "趋势"
        verdict_en = "trend"
    elif range_score >= 0.60 and trend_score <= 0.30:
        verdict = "震荡"
        verdict_en = "range"
    else:
        verdict = "不确定"
        verdict_en = "uncertain"

    reasons = []
    if verdict == "震荡":
        reasons.append(f"当前波动率处于近 90 日 {vol_pct:.0f}% 分位（偏低），且 14 日效率比 {eff:.2f}（<0.30）")
    elif verdict == "趋势":
        reasons.append(f"14 日效率比 {eff:.2f}（>=0.45），趋势性偏强")
    else:
        reasons.append(f"波动率分位 {vol_pct:.0f}%、效率比 {eff:.2f}，信号不明确")
    reasons.append(f"近 30 日通道宽 {channel_width:.1f}%，现价位于通道 {channel_pos:.0f}% 处")
    if atr_pct == atr_pct:
        reasons.append(f"ATR(14) = {atr_pct:.2f}%")
    if abs(ret7) > 5:
        reasons.append(f"近 7 日涨跌 {ret7:+.1f}%，趋势动能强，注意单边风险")

    return {
        "verdict": verdict,
        "verdict_en": verdict_en,
        "suitable": verdict == "震荡",
        "atr_pct": _f(atr_pct),
        "vol_percentile": _f(vol_pct),
        "eff_ratio": _f(eff),
        "channel_width_pct": _f(channel_width),
        "channel_position_pct": _f(channel_pos),
        "ret_7d_pct": _f(ret7),
        "ret_14d_pct": _f(ret14),
        "last_close": _f(last),
        "reasons": reasons,
    }


def build_levels(lower: float, upper: float, n_levels: int, tick: float = 1.0) -> np.ndarray:
    try:
        built = build_absolute_grid(lower, upper, n_levels, tick=tick)
    except GridQuantizationError as exc:
        raise ValueError("区间取整后不足 3 层，请扩大区间或减少层数") from exc
    return np.asarray(built.levels, dtype=float)


def _coverage_stats(df: pd.DataFrame, lower: float, upper: float, days: int | None = None):
    sub = df
    if days is not None:
        cutoff = df["ts_utc"].max() - pd.Timedelta(days=days)
        sub = df[df["ts_utc"] >= cutoff]
    if sub.empty:
        return {"in_range_pct": 0.0, "touched_pct": 0.0, "bars": 0}
    close = sub["close"]
    in_range = float(((close >= lower) & (close <= upper)).mean() * 100)
    touched = float(((sub["low"] <= upper) & (sub["high"] >= lower)).mean() * 100)
    return {"in_range_pct": in_range, "touched_pct": touched, "bars": len(sub)}


def _crossings(df: pd.DataFrame, levels: np.ndarray) -> dict:
    total = 0
    per_level: list[int] = []
    for lvl in levels:
        c = int(((df["low"] <= lvl) & (df["high"] >= lvl)).sum())
        per_level.append(c)
        total += c
    span_days = (df["ts_utc"].max() - df["ts_utc"].min()).total_seconds() / 86400.0
    per_day = total / span_days if span_days > 0 else 0.0
    return {
        "total_crossings": total,
        "per_day": _f(per_day),
        "min_per_level": int(min(per_level)),
        "max_per_level": int(max(per_level)),
        "avg_per_level": _f(total / len(levels)),
    }


def _weekend_backtest(
    df: pd.DataFrame,
    levels: np.ndarray,
    capital: float,
    stop_buffer: float = 0.02,
    skip_up_pct: float | None = 7.0,
    side: str = "long",
) -> tuple[list[dict], dict]:
    sessions = build_sessions(df, weekday_start=5, end_before=datetime.now(CN_TZ))
    prior = prior_week_returns(df, sessions)
    base_res, filt_res = [], []
    active: list[bool] = []
    skip_flags: list[bool] = []
    funding = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
    sim = run_neutral_live if side == "neutral" else run_long_live
    lower, upper = float(levels[0]), float(levels[-1])
    for i, (_, _, sub) in enumerate(sessions):
        base = sim(
            sub, capital, len(levels), 0.03, MAKER_FEE, TAKER_FEE,
            funding, 0.0, levels=levels,
        )
        base_res.append(base)
        active.append(
            bool(float(sub["high"].max()) >= lower and float(sub["low"].min()) <= upper)
        )
        skip = skip_up_pct is not None and prior[i] > skip_up_pct
        skip_flags.append(bool(skip))
        if not skip:
            filt_res.append(
                sim(
                    sub, capital, len(levels), 0.03, MAKER_FEE, TAKER_FEE,
                    funding, stop_buffer, levels=levels,
                )
            )

    def agg(res, mask=None):
        if mask is not None:
            res = [r for r, a in zip(res, mask) if a]
        if not res:
            return {
                "sessions": 0, "avg_pnl_pct": None, "win_rate_pct": None,
                "worst_pct": None, "max_dd_pct": None, "total_pnl": 0.0,
                "round_trips": 0, "avg_round_trips": None, "fees": 0.0, "stops": 0,
            }
        r = pd.DataFrame(res)
        return {
            "sessions": len(res),
            "avg_pnl_pct": _f(r["net_pnl_pct"].mean()),
            "win_rate_pct": _f((r["net_pnl"] > 0).mean() * 100),
            "worst_pct": _f(r["net_pnl_pct"].min()),
            "max_dd_pct": _f(r["max_dd_pct"].max()),
            "total_pnl": _f(r["net_pnl"].sum()),
            "round_trips": _i(r["round_trips"].sum()),
            "avg_round_trips": _f(r["round_trips"].mean()),
            "fees": _f(r["fees"].sum()),
            "stops": _i(r["stopped"].sum()),
        }

    detail = []
    for i, (start, _, _) in enumerate(sessions):
        b = base_res[i]
        detail.append(
            {
                "label": start.strftime("%Y-%m-%d"),
                "start_price": _f(b["start_price"]),
                "session_move_pct": _f(b["session_move_pct"]),
                "net_pnl_pct": _f(b["net_pnl_pct"]),
                "buy_hold_pct": _f(b["buy_hold_pnl_pct"]),
                "round_trips": _i(b["round_trips"]),
                "active": active[i],
            }
        )
    filt_active = [a for a, s in zip(active, skip_flags) if not s]
    return detail, {
        "active_sessions": sum(active),
        "total_sessions": len(sessions),
        "base": {"all": agg(base_res), "active": agg(base_res, active)},
        "filtered": {"all": agg(filt_res), "active": agg(filt_res, filt_active)},
    }


def _rolling_backtest(
    df: pd.DataFrame, levels: np.ndarray, capital: float, days: int = 60, side: str = "long"
) -> dict:
    """Recent `days` two-day rolling windows -> daily-use context."""
    last_day = df["ts_cn"].max().normalize()
    funding = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
    sim = run_neutral_live if side == "neutral" else run_long_live
    pnls, trips = [], []
    for i in range(days - 1):
        start = last_day - pd.Timedelta(days=i + 2)
        end = last_day - pd.Timedelta(days=i)
        sub = df[(df["ts_cn"] >= start) & (df["ts_cn"] < end)]
        if len(sub) < 2:
            continue
        r = sim(
            sub, capital, len(levels), 0.03, MAKER_FEE, TAKER_FEE,
            funding, 0.0, levels=levels,
        )
        pnls.append(r["net_pnl_pct"])
        trips.append(r["round_trips"])
    if not pnls:
        return {"windows": 0, "avg_pnl_pct": None, "win_rate_pct": None, "worst_pct": None, "avg_round_trips": None}
    return {
        "windows": len(pnls),
        "avg_pnl_pct": _f(float(np.mean(pnls))),
        "win_rate_pct": _f(float(np.mean([p > 0 for p in pnls]) * 100)),
        "worst_pct": _f(float(np.min(pnls))),
        "avg_round_trips": _f(float(np.mean(trips))),
    }


def _sensitivity(
    df: pd.DataFrame,
    lower: float,
    upper: float,
    capital: float,
    side: str = "long",
) -> tuple[list[dict], dict]:
    # 固定候选集，与用户当前输入的层数无关，保证"敏感性最优层数"客观可复现
    options = [n for n in (7, 11, 15, 21, 31, 41, 61) if 3 <= n <= 200]
    funding = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
    sim = run_neutral_live if side == "neutral" else run_long_live
    sessions = build_sessions(df, weekday_start=5, end_before=datetime.now(CN_TZ))
    active_sessions = [
        (st, en, sub)
        for st, en, sub in sessions
        if float(sub["high"].max()) >= lower and float(sub["low"].min()) <= upper
    ]
    rows = []
    for n in options:
        levels = build_levels(lower, upper, n)
        res = [
            sim(
                s, capital, len(levels), 0.03, MAKER_FEE, TAKER_FEE,
                funding, 0.0, levels=levels,
            )
            for _, _, s in active_sessions
        ]
        if not res:
            rows.append(
                {
                    "n_levels": len(levels),
                    "spacing_pct": _f((upper - lower) / (len(levels) - 1) / lower * 100),
                    "avg_pnl_pct": None,
                    "win_rate_pct": None,
                    "worst_pct": None,
                    "max_dd_pct": None,
                    "round_trips": 0,
                }
            )
            continue
        r = pd.DataFrame(res)
        avg = float(r["net_pnl_pct"].mean())
        dd = float(r["max_dd_pct"].max())
        rows.append(
            {
                "n_levels": len(levels),
                "spacing_pct": _f((upper - lower) / (len(levels) - 1) / lower * 100),
                "avg_pnl_pct": _f(avg),
                "win_rate_pct": _f((r["net_pnl"] > 0).mean() * 100),
                "worst_pct": _f(float(r["net_pnl_pct"].min())),
                "max_dd_pct": _f(dd),
                "round_trips": _i(int(r["round_trips"].sum())),
            }
        )
    best = max(
        rows,
        key=lambda r: (r["avg_pnl_pct"] if r["avg_pnl_pct"] is not None else -1e9)
        - 0.5 * (r["max_dd_pct"] or 0),
    )
    return rows, {
        "best_n_levels": best["n_levels"],
        "best_avg_pnl_pct": best["avg_pnl_pct"],
        "active_sessions": len(active_sessions),
    }


def recommend_n(lower: float, upper: float) -> int:
    """Heuristic: pick grid count so spacing >= 0.15% of the band mid-price."""
    mid = (lower + upper) / 2
    target = max(mid * 0.0015, 1.0)
    n = int(round((upper - lower) / target)) + 1
    return max(3, min(n, 200))


def _risk_level_label(worst_pct: float | None) -> str:
    """Map increasingly severe historical losses to low/medium/high risk."""
    if worst_pct is not None and worst_pct < -1.0:
        return "高"
    if worst_pct is not None and worst_pct < -0.5:
        return "中"
    return "低"


def analyze_range(
    df: pd.DataFrame,
    *,
    mode: str,
    lower: float | None = None,
    upper: float | None = None,
    anchor: float | None = None,
    range_pct: float | None = None,
    n_levels: int = 21,
    capital: float = CAPITAL_DEFAULT,
    timeframe: str = "15m",
    side: str = "long",
) -> dict:
    """Main entry: range + grid count -> metrics, backtests, charts, warnings."""
    if mode == "percent":
        if anchor is None or range_pct is None:
            raise ValueError("百分比模式需要 anchor 和 range_pct")
        lower = anchor * (1 - range_pct)
        upper = anchor * (1 + range_pct)
    if lower is None or upper is None:
        raise ValueError("缺少区间下限/上限")
    if lower >= upper:
        raise ValueError("区间下限必须小于上限")
    n_levels = max(3, min(int(n_levels), 300))

    levels = build_levels(lower, upper, n_levels)
    mid = (lower + upper) / 2
    last_close = float(df["close"].iloc[-1])
    width_pct = (upper - lower) / lower * 100
    spacing_pct = (levels[-1] - levels[0]) / (len(levels) - 1) / mid * 100
    position_pct = (last_close - lower) / (upper - lower) * 100

    st = market_state(df, timeframe)
    cov_all = _coverage_stats(df, lower, upper)
    cov_90 = _coverage_stats(df, lower, upper, days=90)
    cross = _crossings(df, levels)

    wk_detail, wk_agg = _weekend_backtest(df, levels, capital, side=side)
    rolling = _rolling_backtest(df, levels, capital, side=side)
    sens_rows, sens_best = _sensitivity(df, lower, upper, capital, side=side)
    rec_n = recommend_n(lower, upper)
    # AI 解读的固定参考口径：层数相关指标统一按 21 层计算，
    # 使 AI 看到的数字与用户输入的层数无关（客观、可复现）。
    ref_levels = build_levels(lower, upper, REFERENCE_LEVELS)
    ref_cross = _crossings(df, ref_levels)
    _, ref_wk_agg = _weekend_backtest(df, ref_levels, capital, side=side)
    ref_rolling = _rolling_backtest(df, ref_levels, capital, side=side)

    warnings: list[str] = []
    if not (lower <= last_close <= upper):
        warnings.append(
            f"现价 {last_close:,.0f} 不在区间 [{lower:,.0f}, {upper:,.0f}] 内"
            f"（位于区间 {position_pct:.0f}% 处），实际部署前需等待价格进入区间"
        )
    if cov_all["in_range_pct"] < 20:
        warnings.append(f"全历史仅 {cov_all['in_range_pct']:.1f}% 的 K 线收盘落在此区间，样本较少，结论参考性弱")
    if cov_90["in_range_pct"] < 10:
        warnings.append(f"近 90 日仅 {cov_90['in_range_pct']:.1f}% 时间处于该区间，近期并不活跃")
    if st["atr_pct"] is not None and width_pct < st["atr_pct"] * 2:
        warnings.append(f"区间宽度 {width_pct:.1f}% 小于 2 倍 ATR（{st['atr_pct']:.1f}%），突破风险较高")
    if spacing_pct < 0.08:
        warnings.append(f"层距仅 {spacing_pct:.3f}%，可能不足以覆盖双边手续费（{MAKER_FEE*200:.2f}%），建议减少层数")
    if wk_agg["filtered"]["active"]["sessions"] and wk_agg["filtered"]["active"]["stops"]:
        warnings.append(
            f"过滤回测中 {wk_agg['filtered']['active']['stops']} 个活跃周末触发止损（区间外 ±2%）"
        )

    # Chart data.
    last90 = df[df["ts_utc"] >= df["ts_utc"].max() - pd.Timedelta(days=90)]
    price_history = [
        {"ts": int(t.timestamp() * 1000), "close": float(c)}
        for t, c in zip(last90["ts_utc"], last90["close"])
    ]
    max_pts = 3000
    step = max(1, (len(price_history) + max_pts - 1) // max_pts)
    if step > 1:
        price_history = price_history[::step]
        last_pt = {
            "ts": int(last90["ts_utc"].iloc[-1].timestamp() * 1000),
            "close": float(last90["close"].iloc[-1]),
        }
        if not price_history or price_history[-1]["ts"] != last_pt["ts"]:
            price_history.append(last_pt)
    last180 = df[df["ts_utc"] >= df["ts_utc"].max() - pd.Timedelta(days=180)]
    hist, edges = np.histogram(last180["close"], bins=32)
    hist_bins = [
        {"mid": float((edges[i] + edges[i + 1]) / 2), "count": int(c)}
        for i, c in enumerate(hist)
    ]
    cum = 0.0
    weekend_sessions = []
    for d in wk_detail:
        cum += d["net_pnl_pct"]
        weekend_sessions.append({**d, "cum_pnl_pct": _f(cum)})

    metrics = {
        "mode": mode,
        "lower": _f(lower),
        "upper": _f(upper),
        "mid": _f(mid),
        "n_levels": len(levels),
        "spacing": _f(float((levels[-1] - levels[0]) / (len(levels) - 1))),
        "spacing_pct": _f(spacing_pct),
        "width_pct": _f(width_pct),
        "last_close": _f(last_close),
        "position_pct": _f(position_pct),
        "in_band": bool(lower <= last_close <= upper),
        "capital": _f(capital),
        "coverage_all": cov_all,
        "coverage_90": cov_90,
        "crossings": cross,
        "weekend": wk_agg,
        "rolling_60d": rolling,
        "ai_reference": {
            "crossings": ref_cross,
            "weekend": ref_wk_agg,
            "rolling_60d": ref_rolling,
        },
        "sensitivity_best": sens_best,
        "recommended_n": rec_n,
        "maker_fee_pct": MAKER_FEE * 100,
        "taker_fee_pct": TAKER_FEE * 100,
        "backtest_model": "neutral-live" if side == "neutral" else "long-live",
        "side": side,
    }

    return {
        "metrics": metrics,
        "market_state": st,
        "charts": {
            "price_history": price_history,
            "hist_bins": hist_bins,
            "weekend_sessions": weekend_sessions,
            "sensitivity": sens_rows,
        },
        "levels": [float(x) for x in levels],
        "warnings": warnings,
    }


def rule_summary(result: dict) -> dict:
    """Local rule-based interpretation (P2 will swap in DeepSeek)."""
    m = result["metrics"]
    st = result["market_state"]
    ref = m.get("ai_reference", {})
    ref_wk = ref.get("weekend", m.get("weekend", {}))
    wk = ref_wk.get("filtered", {}).get("active", {})
    lines: list[str] = []
    side_label = "中性双向（单向持仓）" if m.get("side") == "neutral" else "只做多（long）"
    lines.append(f"策略方向：{side_label}。")

    lines.append(
        f"市场状态：{st['verdict']}（波动率分位 {st['vol_percentile']:.0f}%，"
        f"14 日效率比 {st['eff_ratio']:.2f}）"
    )
    if st["suitable"]:
        lines.append("当前环境适合网格，可考虑部署；")
    else:
        lines.append("当前环境不算典型震荡，建议谨慎或等待；")
    if m["in_band"]:
        lines.append(f"现价 {m['last_close']:,.0f} 在区间内（{m['position_pct']:.0f}% 处）。")
    else:
        lines.append(f"现价 {m['last_close']:,.0f} 在区间外，暂不具备部署条件。")

    n_active = ref_wk.get("active_sessions")
    if wk["sessions"]:
        lines.append(
            f"最近 {ref_wk.get('total_sessions')} 个周末中 {n_active} 个触及该区间（跳过强涨周 + 2% 止损）："
            f"活跃样本平均 {wk['avg_pnl_pct']:+.2f}%/周末，"
            f"胜率 {wk['win_rate_pct']:.0f}%，最差 {wk['worst_pct']:+.2f}%，最大回撤 {wk['max_dd_pct']:.2f}%。"
        )
    r60 = ref.get("rolling_60d", m.get("rolling_60d", {}))
    if r60["windows"]:
        lines.append(
            f"近 {r60['windows']} 个两天窗口平均 {r60['avg_pnl_pct']:+.2f}%"
            f"（胜率 {r60['win_rate_pct']:.0f}%），日常使用参考。"
        )
    best = m["sensitivity_best"]
    lines.append(
        f"敏感性扫描中 {best['best_n_levels']} 层表现最好（平均 {best['best_avg_pnl_pct']:+.2f}%/周末）；"
        f"按层距 ≥0.15% 的启发式建议 {m['recommended_n']} 层。"
    )
    if m["coverage_all"]["in_range_pct"] < 20:
        lines.append("注意：该区间历史覆盖不足，结论参考性有限。")

    return {
        "provider": "local-rules",
        "summary": "\n".join(lines),
        "verdict": st["verdict"],
        "suitable": st["suitable"],
        "risk_level": _risk_level_label(wk["worst_pct"]),
        "note": "P2 将替换为 DeepSeek 解读",
    }
