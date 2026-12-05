"""Audit SOL dataset time range and walk-forward train/test split."""

from __future__ import annotations

import datetime
import os
import pickle
import sqlite3
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))


def main() -> None:
    with open(os.path.join(ROOT, "output", "dataset_cache", "SOLUSDT.pkl"), "rb") as f:
        ds = pickle.load(f)
    print("=== SOL 3d dataset ===")
    print("sessions:", len(ds))
    print("start range:", ds["start"].min(), "->", ds["start"].max())
    print("\nby year:")
    for y in sorted(ds["year"].unique()):
        sub = ds[ds["year"] == y]
        print(f"  {y}: {len(sub)} sessions  "
              f"{sub['start'].min().strftime('%m-%d')} ~ {sub['start'].max().strftime('%m-%d')}")
    print("\n=== walk-forward train/test (TEST_YEARS = 2023-2026) ===")
    for ty in (2023, 2024, 2025, 2026):
        tr = ds[ds["year"] < ty]
        te = ds[ds["year"] == ty]
        print(f"  test {ty}: train={len(tr)} sessions "
              f"(years {int(tr['year'].min())}-{int(tr['year'].max())}), test={len(te)}")
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    row = conn.execute(
        "SELECT MIN(ts_utc), MAX(ts_utc) FROM candles "
        "WHERE symbol='SOLUSDT' AND timeframe='1m'").fetchone()
    conn.close()
    print("\n1m raw data first bar:", datetime.datetime.fromtimestamp(row[0] / 1000, datetime.timezone.utc))
    print("1m raw data last bar :", datetime.datetime.fromtimestamp(row[1] / 1000, datetime.timezone.utc))


if __name__ == "__main__":
    main()
