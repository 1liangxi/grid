"""Risk-filter scan for the weekend grid: trend-skip + range-break stop-out."""

import os
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from backtest_grid import build_sessions, run_session, DEFAULT, CN_TZ
from backtest_perp import MAKER_FEE, TAKER_FEE, FUNDING_SCENARIOS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PERP_CSV = os.path.join(ROOT, "data", "btc_perp_15m.csv")
OUT_DIR = os.path.join(ROOT, "output")

CAP = DEFAULT["capital"]
NL = DEFAULT["n_levels"]
RP = DEFAULT["range_pct"]
BASELINE_HOURLY = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]


def load_perp_data():
    df = pd.read_csv(PERP_CSV, parse_dates=["ts_utc", "ts_cn"])
    return df.sort_values("ts_utc").reset_index(drop=True)


def prior_week_returns(df, sessions):
    """Return pct change over the 7 days before each weekend start (Sat 00:00 open vs prev Sat close)."""
    starts = pd.Series([s[0] for s in sessions])
    closes = []
    for start in starts:
        prev = start - timedelta(days=7)
        row = df[df["ts_cn"] == prev]
        if row.empty:
            row = df[df["ts_cn"] < prev]
        closes.append(float(row["close"].iloc[-1]))
    opens = np.array([float(s[2]["open"].iloc[0]) for s in sessions])
    return (opens / np.array(closes) - 1) * 100


def evaluate(sessions, prior7, skip_up=None, skip_down=None, stop_buffer=0.0):
    """Run all 30 weekends; skipped weekends contribute 0 PnL."""
    res = []
    for i, (start, end, sub) in enumerate(sessions):
        if (skip_up is not None and prior7[i] > skip_up) or (
            skip_down is not None and prior7[i] < skip_down
        ):
            res.append(
                {
                    "weekend_start": start.date(),
                    "prior7_pct": round(prior7[i], 2),
                    "run": False,
                    "net_pnl": 0.0,
                    "net_pnl_pct": 0.0,
                    "fees": 0.0,
                    "funding_total": 0.0,
                    "round_trips": 0,
                    "max_dd_pct": 0.0,
                    "stopped": False,
                }
            )
            continue
        r = run_session(
            sub, CAP, NL, RP, MAKER_FEE, TAKER_FEE, BASELINE_HOURLY, stop_buffer
        )
        res.append(
            {
                "weekend_start": start.date(),
                "prior7_pct": round(prior7[i], 2),
                "run": True,
                "net_pnl": r["net_pnl"],
                "net_pnl_pct": r["net_pnl_pct"],
                "fees": r["fees"],
                "funding_total": r["funding_total"],
                "round_trips": r["round_trips"],
                "max_dd_pct": r["max_dd_pct"],
                "stopped": r["stopped"],
            }
        )
    return pd.DataFrame(res)


def agg(res_df):
    ran = res_df[res_df["run"]]
    return {
        "sessions_run": int(ran["net_pnl"].count()),
        "skipped": int((~res_df["run"]).sum()),
        "stopped": int(ran["stopped"].sum()),
        "total_net": round(res_df["net_pnl"].sum(), 1),
        "avg_per_run_pct": round(ran["net_pnl_pct"].mean(), 3),
        "avg_per_30w_pct": round(res_df["net_pnl_pct"].mean(), 3),
        "win_rate_pct": round((ran["net_pnl"] > 0).mean() * 100, 1),
        "worst_pct": round(ran["net_pnl_pct"].min(), 2),
        "max_dd_pct": round(ran["max_dd_pct"].max(), 2),
    }


def main():
    df = load_perp_data()
    os.makedirs(OUT_DIR, exist_ok=True)
    sessions = build_sessions(df, weekday_start=5, end_before=datetime.now(CN_TZ))
    prior7 = prior_week_returns(df, sessions)
    print(f"sessions: {len(sessions)}, prior-week returns computed")

    base = agg(evaluate(sessions, prior7))
    configs = [
        ("base (no filter)", dict()),
        ("stop 1% beyond range", dict(stop_buffer=0.01)),
        ("stop 2% beyond range", dict(stop_buffer=0.02)),
        ("skip if prior week > +5%", dict(skip_up=5)),
        ("skip if prior week > +7%", dict(skip_up=7)),
        ("skip if prior week < -8%", dict(skip_down=-8)),
        ("skip both > +5% / < -8%", dict(skip_up=5, skip_down=-8)),
        ("skip up 7% + stop 2%", dict(skip_up=7, stop_buffer=0.02)),
        ("skip up 5% + stop 2%", dict(skip_up=5, stop_buffer=0.02)),
    ]

    rows = []
    all_res = {}
    for label, kw in configs:
        r = evaluate(sessions, prior7, **kw)
        all_res[label] = r
        a = agg(r)
        a["config"] = label
        rows.append(a)

    out = pd.DataFrame(rows)[
        [
            "config",
            "sessions_run",
            "skipped",
            "stopped",
            "total_net",
            "avg_per_run_pct",
            "avg_per_30w_pct",
            "win_rate_pct",
            "worst_pct",
            "max_dd_pct",
        ]
    ]
    pd.set_option("display.width", 200)
    print("\n=== risk-filter scan (30 weekends, baseline funding, 10k capital) ===")
    print(out.to_string(index=False))
    out.to_csv(os.path.join(OUT_DIR, "risk_filter_scan.csv"), index=False)

    print("\n=== prior-week return per weekend (context) ===")
    ctx = pd.DataFrame(
        {
            "weekend_start": [s[0].date() for s in sessions],
            "prior7_pct": prior7.round(2),
            "base_net": all_res["base (no filter)"]["net_pnl"].round(1),
        }
    )
    print(ctx.to_string(index=False))

    # Chart: cumulative curves for a few interesting configs
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        picks = [
            "base (no filter)",
            "stop 1% beyond range",
            "stop 2% beyond range",
            "skip if prior week > +7%",
            "skip up 7% + stop 2%",
        ]
        fig, ax = plt.subplots(figsize=(9.5, 5))
        x = np.arange(len(sessions))
        for label in picks:
            ax.plot(x, all_res[label]["net_pnl"].cumsum(), lw=1.8, label=label)
        dates = [str(s[0].date())[5:] for s in sessions]
        ax.set_xticks(x[::2], dates[::2], rotation=45, fontsize=8)
        ax.set_title("Cumulative net PnL: base vs risk filters (30 weekends)")
        ax.set_ylabel("USDT")
        ax.legend(fontsize=9)
        ax.grid(alpha=0.3)
        fig.tight_layout()
        png = os.path.join(OUT_DIR, "risk_filter_results.png")
        fig.savefig(png, dpi=130)
        print(f"\nchart saved -> {png}")
    except Exception as exc:  # noqa: BLE001
        print("chart failed:", exc)


if __name__ == "__main__":
    main()
