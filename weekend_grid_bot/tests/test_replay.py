"""Replay the 30 weekend sessions through the bot grid engine (integer levels)
and compare against the float-level backtest. Deviation must stay < 1% of capital.
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]  # <LOCAL_WORKSPACE>\<LOCAL_PROJECT>
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from backtest_grid import build_sessions, run_session, CN_TZ, DEFAULT  # noqa: E402
from backtest_perp import load_perp_data, MAKER_FEE, TAKER_FEE, FUNDING_SCENARIOS  # noqa: E402
from weekend_grid_bot import grid as gridmod  # noqa: E402

BASELINE_HOURLY = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]


def main():
    df = load_perp_data()
    sessions = build_sessions(df, weekday_start=5, end_before=datetime.now(CN_TZ))
    assert len(sessions) == 30, f"期望 30 个周末，实际 {len(sessions)}"

    float_total = 0.0
    int_total = 0.0
    per_weekend = []
    for _, _, sub in sessions:
        float_res = run_session(
            sub, DEFAULT["capital"], DEFAULT["n_levels"], DEFAULT["range_pct"],
            MAKER_FEE, TAKER_FEE, BASELINE_HOURLY,
        )
        anchor = float(sub["open"].iloc[0])
        built = gridmod.build_grid(anchor, DEFAULT["range_pct"], DEFAULT["n_levels"])
        assert len(built.levels) == DEFAULT["n_levels"]
        int_res = run_session(
            sub, DEFAULT["capital"], DEFAULT["n_levels"], DEFAULT["range_pct"],
            MAKER_FEE, TAKER_FEE, BASELINE_HOURLY, levels=built.levels,
        )
        float_total += float_res["net_pnl"]
        int_total += int_res["net_pnl"]
        per_weekend.append((str(_), float_res["net_pnl"], int_res["net_pnl"]))

    deviation = (int_total - float_total) / DEFAULT["capital"] * 100
    print(f"float levels total: {float_total:.1f} U")
    print(f"integer levels total: {int_total:.1f} U")
    print(f"deviation: {deviation:+.3f}% of capital (limit 1%)")
    for d, fv, iv in per_weekend:
        print(f"  {d}: float={fv:8.1f} int={iv:8.1f} diff={iv - fv:+.1f}")
    assert abs(deviation) < 1.0, "整数取整导致偏差超过 1%"
    print("test_replay OK")


if __name__ == "__main__":
    main()
