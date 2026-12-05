"""Debug the range-time stats: check ER7 / ATR7 distributions."""

from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from range_time_stats import load_1h, range_days  # noqa: E402


def main() -> None:
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        h = load_1h(sym)
        d = range_days(h).dropna(subset=["er7"])
        print(f"\n=== {sym} ===")
        for col in ("er7", "atr7"):
            s = d[col]
            print(f"  {col}: mean={s.mean():.4f} median={s.median():.4f} "
                  f"q10={s.quantile(0.10):.4f} q90={s.quantile(0.90):.4f}")
        print(f"  atr7>8% share: {(d['atr7']>0.08).mean()*100:.1f}%  "
              f"atr7>12% share: {(d['atr7']>0.12).mean()*100:.1f}%")
        # SOL Oct 2020 example
        if sym == "SOLUSDT":
            oct20 = d[(d.index >= "2020-10-01") & (d.index < "2020-11-01")]
            print("  Oct 2020:", oct20[["er7", "atr7"]].mean().round(4).to_dict(),
                  "is_range share:", oct20["is_range"].mean())


if __name__ == "__main__":
    main()
