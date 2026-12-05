"""Contract-version weekend grid backtest: Binance perp prices + SODEX fees + funding scenarios."""

import os
from datetime import datetime, timezone, timedelta

import numpy as np
import pandas as pd

from backtest_grid import build_sessions, run_session, summarize, DEFAULT, CN_TZ

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PERP_CSV = os.path.join(ROOT, "data", "btc_perp_15m.csv")
OUT_DIR = os.path.join(ROOT, "output")

# SODEX perps fee structure (user-confirmed)
MAKER_FEE = 0.0001  # 0.01%
TAKER_FEE = 0.0004  # 0.04%

# Hourly funding-rate scenarios (SODEX settles hourly; interest baseline 0.00125%/h)
FUNDING_SCENARIOS = {
    "zero (no funding)": 0.0,
    "baseline interest 0.00125%/h": 0.0000125,
    "mid premium 0.00375%/h": 0.0000375,
    "sustained premium 0.00625%/h": 0.0000625,
}


def load_perp_data():
    df = pd.read_csv(PERP_CSV, parse_dates=["ts_utc", "ts_cn"])
    return df.sort_values("ts_utc").reset_index(drop=True)


def run_scenarios(sessions, capital, n_levels, range_pct):
    rows = []
    for label, hourly in FUNDING_SCENARIOS.items():
        res = [
            run_session(s, capital, n_levels, range_pct, MAKER_FEE, TAKER_FEE, hourly)
            for _, _, s in sessions
        ]
        r = pd.DataFrame(res)
        rows.append(
            {
                "scenario": label,
                "total_net_pnl": round(r["net_pnl"].sum(), 1),
                "fees_paid": round(r["fees"].sum(), 1),
                "funding_paid": round(r["funding_total"].sum(), 1),
                "avg_pnl_pct": round(r["net_pnl_pct"].mean(), 3),
                "win_rate_pct": round((r["net_pnl"] > 0).mean() * 100, 1),
                "worst_session_pnl_pct": round(r["net_pnl_pct"].min(), 2),
            }
        )
    return pd.DataFrame(rows)


def main():
    df = load_perp_data()
    os.makedirs(OUT_DIR, exist_ok=True)
    now = datetime.now(CN_TZ)

    wknd = build_sessions(df, weekday_start=5, end_before=now)
    wday = build_sessions(df, weekday_start=1, end_before=now)
    print(f"weekend sessions: {len(wknd)}  weekday sessions: {len(wday)}")
    print(f"weekend range: {wknd[0][0].date()} .. {wknd[-1][0].date()}")
    print(
        f"perp price range: {df['low'].min():.0f} .. {df['high'].max():.0f}, "
        f"last close {df['close'].iloc[-1]:.0f}"
    )

    cap = DEFAULT["capital"]
    nl = DEFAULT["n_levels"]
    rp = DEFAULT["range_pct"]
    baseline_hourly = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]

    # Per-weekend detail at baseline funding
    wknd_res = [
        run_session(s, cap, nl, rp, MAKER_FEE, TAKER_FEE, baseline_hourly)
        for _, _, s in wknd
    ]
    wday_res = [
        run_session(s, cap, nl, rp, MAKER_FEE, TAKER_FEE, baseline_hourly)
        for _, _, s in wday
    ]

    wknd_df = pd.DataFrame(wknd_res)
    wknd_df.insert(0, "weekend_start", [s[0].date() for s in wknd])
    wknd_df["gross_before_fees"] = wknd_df["net_pnl"] + wknd_df["fees"] + wknd_df["funding_total"]
    wknd_df.to_csv(os.path.join(OUT_DIR, "perp_weekend_results.csv"), index=False)
    wday_df = pd.DataFrame(wday_res)
    wday_df.insert(0, "session_start", [s[0].date() for s in wday])
    wday_df.to_csv(os.path.join(OUT_DIR, "perp_weekday_results.csv"), index=False)

    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 50)
    print("\n=== per-weekend detail (baseline funding 0.00125%/h) ===")
    show = wknd_df[
        [
            "weekend_start",
            "start_price",
            "end_price",
            "session_move_pct",
            "session_return_pct",
            "round_trips",
            "fees",
            "funding_total",
            "net_pnl",
            "net_pnl_pct",
            "buy_hold_pnl_pct",
            "max_dd_pct",
        ]
    ].copy()
    show["start_price"] = show["start_price"].round(0)
    show["end_price"] = show["end_price"].round(0)
    show["fees"] = show["fees"].round(1)
    show["funding_total"] = show["funding_total"].round(2)
    show["net_pnl"] = show["net_pnl"].round(1)
    show = show.round(2)
    print(show.to_string(index=False))

    print("\n=== aggregate: weekend vs weekday (baseline funding) ===")
    agg = pd.DataFrame(
        [summarize(wknd_res, "weekend"), summarize(wday_res, "weekday")]
    )
    agg[["total_net_pnl", "avg_pnl_per_session", "total_fees", "total_buy_hold_pnl"]] = agg[
        ["total_net_pnl", "avg_pnl_per_session", "total_fees", "total_buy_hold_pnl"]
    ].round(1)
    agg[["avg_pnl_pct", "win_rate_pct", "avg_round_trips", "worst_session_pnl_pct", "max_session_dd_pct"]] = agg[
        ["avg_pnl_pct", "win_rate_pct", "avg_round_trips", "worst_session_pnl_pct", "max_session_dd_pct"]
    ].round(2)
    print(agg.to_string(index=False))

    print("\n=== funding scenarios (weekends, 30 sessions) ===")
    scen = run_scenarios(wknd, cap, nl, rp)
    print(scen.to_string(index=False))
    scen.to_csv(os.path.join(OUT_DIR, "perp_funding_scenarios.csv"), index=False)

    # Chart
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, axes = plt.subplots(1, 2, figsize=(14, 5.2))
        x = np.arange(len(wknd_df))
        dates = [str(s[0].date())[5:] for s in wknd]
        axes[0].bar(x, wknd_df["net_pnl_pct"], color="#4c9be8", label="Grid net PnL % (incl. funding)")
        axes[0].plot(x, wknd_df["buy_hold_pnl_pct"], color="#e05555", marker="o", ms=3, lw=1, label="Buy & hold %")
        axes[0].axhline(0, color="k", lw=0.6)
        axes[0].set_xticks(x[::2], dates[::2], rotation=45, fontsize=8)
        axes[0].set_title("Per-weekend: grid vs buy&hold (% of 10k capital)")
        axes[0].legend(fontsize=8)
        axes[0].grid(alpha=0.3)

        axes[1].plot(x, wknd_df["net_pnl"].cumsum(), label="Grid cumulative net", lw=1.8)
        bh = cap * (wknd_df["buy_hold_pnl_pct"] / 100).cumsum()
        axes[1].plot(x, bh, label="Buy&hold cumulative", lw=1.8)
        axes[1].set_xticks(x[::2], dates[::2], rotation=45, fontsize=8)
        axes[1].set_title("Cumulative PnL across 30 weekends (USDT)")
        axes[1].legend(fontsize=8)
        axes[1].grid(alpha=0.3)

        fig.tight_layout()
        png = os.path.join(OUT_DIR, "perp_weekend_results.png")
        fig.savefig(png, dpi=130)
        print(f"\nchart saved -> {png}")
    except Exception as exc:  # noqa: BLE001
        print("chart failed:", exc)


if __name__ == "__main__":
    main()
