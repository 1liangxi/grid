"""Fetch ETHUSDT perp 1m history into SQLite (2025-01-01 ~ now), resumable."""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from analysis import db  # noqa: E402


def main() -> None:
    r = db.incremental_update(
        "perp", "1m", symbol="ETHUSDT",
        start_ms=1735689600000,  # 2025-01-01 00:00 UTC
        sleep=0.3,
    )
    print(f"ETHUSDT perp 1m: fetched {r['fetched']} new klines")
    print(db.series_meta("perp", "1m", symbol="ETHUSDT"))


if __name__ == "__main__":
    main()
