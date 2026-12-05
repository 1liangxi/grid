"""Why are ETH/SOL range shares so low? Check 7d amplitude distributions."""

from __future__ import annotations

import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from range_time_stats import load_1h, range_days  # noqa: E402


def main() -> None:
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        h = load_1h(sym)
        d = range_days(h).dropna(subset=["er7"])
        r = d["rng7"]
        print(f"=== {sym} ===")
        print(f"  rng7: median={r.median()*100:.1f}%  p25={r.quantile(0.25)*100:.1f}%  "
              f"p75={r.quantile(0.75)*100:.1f}%  p90={r.quantile(0.9)*100:.1f}%")
        print(f"  in [2%,8%]: {((r>=0.02)&(r<=0.08)).mean()*100:.1f}%  "
              f">8%: {(r>0.08).mean()*100:.1f}%  <2%: {(r<0.02).mean()*100:.1f}%")
        # ER is not the binding constraint? check
        er = d["er7"]
        print(f"  ER<0.30 share: {(er<0.30).mean()*100:.1f}%  "
              f"ER<0.30 & in [2,8%]: {((er<0.30)&(r>=0.02)&(r<=0.08)).mean()*100:.1f}%")
        # adaptive band: 30-70 percentile of rng7
        lo, hi = r.quantile(0.30), r.quantile(0.70)
        print(f"  adaptive band [{lo*100:.1f}%,{hi*100:.1f}%] range share: "
              f"{((er<0.30)&(r>=lo)&(r<=hi)).mean()*100:.1f}%")


if __name__ == "__main__":
    main()
