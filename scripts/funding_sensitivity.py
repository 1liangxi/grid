"""Funding-rate sensitivity of the ER-gated grid leg (BTC 1m)."""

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


def main() -> None:
    df1m = load_1m("BTCUSDT")
    h = df1m.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    f = build_features(h)

    configs: list[tuple[str, dict]] = [
        ("无资金费（both_pay）", dict(funding_rate=0.0)),
        ("基线 0.00125%/h both_pay（当前假设）", dict(funding_rate=0.0000125)),
        ("0.00125%/h signed（多付空收）", dict(funding_rate=0.0000125, funding_mode="signed")),
        ("0.00375%/h signed（多头溢价市）", dict(funding_rate=0.0000375, funding_mode="signed")),
        ("-0.00125%/h both_pay（负费率市）", dict(funding_rate=-0.0000125)),
        ("0.00125%/h short_pays（空付多收）", dict(funding_rate=0.0000125, funding_mode="short_pays")),
    ]

    rows: list[tuple[str, dict]] = []
    for label, kw in configs:
        weeks = build_weeks(df1m, h, f, **kw)
        rows.append((f"{label} · ER门控", stats_from_weeks(cooldown_series(weeks, er_thr=0.30))))
        rows.append((f"{label} · 24/7", stats_from_weeks(weeks["ret"])))
        print(f"done: {label}")
    print_split("2025+2026 · 网格腿 · 资金费率敏感性", rows)


if __name__ == "__main__":
    main()
