"""Measure overlap between BTC/SOL/ETH active sessions."""

from __future__ import annotations

import os
import sys
import time

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from estimate_active_time import (  # noqa: E402
    btc_intervals,
    eth_intervals,
    sol_intervals,
    union_seconds,
)


def intersect_seconds(a, b):
    clipped = []
    i = j = 0
    a = sorted(a)
    b = sorted(b)
    while i < len(a) and j < len(b):
        s1, e1 = a[i]
        s2, e2 = b[j]
        lo = max(s1, s2)
        hi = min(e1, e2)
        if lo < hi:
            clipped.append((lo, hi))
        if e1 < e2:
            i += 1
        else:
            j += 1
    return union_seconds(clipped)


def main() -> None:
    t0 = time.time()
    btc = btc_intervals()
    sol = sol_intervals()
    eth = eth_intervals()
    start_ms = int(pd.Timestamp("2023-01-01", tz="UTC").timestamp() * 1000)
    end_ms = int(pd.Timestamp("2026-08-15", tz="UTC").timestamp() * 1000)
    window_s = (end_ms - start_ms) / 1000.0

    def pct(seconds):
        return seconds / window_s * 100

    b_s = union_seconds(btc)
    s_s = union_seconds(sol)
    e_s = union_seconds(eth)
    bs = intersect_seconds(btc, sol)
    be = intersect_seconds(btc, eth)
    se = intersect_seconds(sol, eth)
    bse = union_seconds(
        [
            (max(s1, s2, s3), min(e1, e2, e3))
            for s1, e1 in btc
            for s2, e2 in sol
            for s3, e3 in eth
            if max(s1, s2, s3) < min(e1, e2, e3)
        ]
    )

    print("=== active time overlap 2023-2026/08 ===", flush=True)
    print(f"BTC active: {pct(b_s):.1f}%")
    print(f"SOL active: {pct(s_s):.1f}%")
    print(f"ETH active: {pct(e_s):.1f}%")
    print(f"BTC∩SOL: {pct(bs):.1f}% of total")
    print(f"BTC∩ETH: {pct(be):.1f}% of total")
    print(f"SOL∩ETH: {pct(se):.1f}% of total")
    print(f"BTC∩SOL∩ETH: {pct(bse):.1f}% of total")
    print("\nconditional overlap:", flush=True)
    print(f"  P(SOL active | BTC active) = {bs/b_s*100 if b_s else 0:.1f}%")
    print(f"  P(ETH active | BTC active) = {be/b_s*100 if b_s else 0:.1f}%")
    print(f"  P(ETH active | SOL active) = {se/s_s*100 if s_s else 0:.1f}%")
    print(f"  P(BTC active | SOL active) = {bs/s_s*100 if s_s else 0:.1f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
