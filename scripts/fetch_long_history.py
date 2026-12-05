"""Fetch BTC/ETH perp daily + 4h history back to 2019 into SQLite."""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from analysis import db  # noqa: E402

START_MS = 1546300800000  # 2019-01-01 00:00 UTC


def main() -> None:
    for symbol in ("BTCUSDT", "ETHUSDT"):
        for tf in ("1d", "4h"):
            r = db.incremental_update(
                "perp", tf, symbol=symbol, start_ms=START_MS, sleep=0.3,
            )
            print(f"{symbol} {tf}: fetched {r['fetched']}", flush=True)
            print(db.series_meta("perp", tf, symbol=symbol), flush=True)
    print("done", flush=True)


if __name__ == "__main__":
    main()
