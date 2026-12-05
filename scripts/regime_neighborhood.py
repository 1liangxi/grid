"""Parameter-neighborhood check for the ER-gated grid leg (BTC 1m).

The base config is the ER<0.30 gate found in regime_research.py. We perturb
one grid parameter at a time and re-check 2025 / 2026 / combined to see
whether the edge survives (i.e. is not a parameter island).
"""

from __future__ import annotations

import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from regime_research import (  # noqa: E402
    load_1m,
    build_features,
    build_weeks,
    cooldown_series,
    stats_from_weeks,
    print_split,
)


def gate_stats(weeks: pd.DataFrame, er_thr: float = 0.30) -> dict:
    return stats_from_weeks(cooldown_series(weeks, er_thr=er_thr))


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--quick", action="store_true", help="only key configs")
    args = parser.parse_args()

    df1m = load_1m(args.symbol)
    h = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h)

    configs: list[tuple[str, dict]] = [
        ("基准：21层/自适应2-6%/缓冲2%/贴价0.25", dict()),
        ("层数 15", dict(nl=15)),
        ("层数 31", dict(nl=31)),
        ("固定宽度 3%", dict(rp_fixed=0.03)),
        ("固定宽度 5%", dict(rp_fixed=0.05)),
        ("自适应 2-8%", dict(rp_clamp=(0.02, 0.08))),
        ("止损缓冲 3%", dict(stop_buffer=0.03)),
        ("止损缓冲 5%", dict(stop_buffer=0.05)),
        ("贴价跳过 0.35", dict(skip_band=0.35)),
    ]
    if args.quick:
        configs = [
            ("基准：21层/自适应2-6%/缓冲2%", dict()),
            ("自适应 2-8%", dict(rp_clamp=(0.02, 0.08))),
            ("止损缓冲 3%", dict(stop_buffer=0.03)),
        ]

    rows_25: list[tuple[str, dict]] = []
    rows_26: list[tuple[str, dict]] = []
    rows_all: list[tuple[str, dict]] = []
    for label, kw in configs:
        weeks = build_weeks(df1m, h, f, **kw)
        base_all = stats_from_weeks(weeks["ret"])
        gated_all = gate_stats(weeks)
        b25 = stats_from_weeks(weeks.loc[weeks["year"] == 2025, "ret"])
        b26 = stats_from_weeks(weeks.loc[weeks["year"] == 2026, "ret"])
        g25 = gate_stats(weeks[weeks["year"] == 2025])
        g26 = gate_stats(weeks[weeks["year"] == 2026])
        rows_25.append((f"{label} · 基线", b25))
        rows_26.append((f"{label} · 基线", b26))
        rows_all.append((f"{label} · 基线", base_all))
        rows_all.append((f"{label} · ER门控", gated_all))
        rows_25.append((f"{label} · ER门控", g25))
        rows_26.append((f"{label} · ER门控", g26))
        print(f"done: {label}  weeks={len(weeks)}")

    print_split("2025 · 网格参数邻域（ER<0.30 门控）", rows_25)
    print_split("2026 · 网格参数邻域（ER<0.30 门控）", rows_26)
    print_split("2025+2026 · 网格参数邻域（基线与 ER 门控）", rows_all)


if __name__ == "__main__":
    main()
