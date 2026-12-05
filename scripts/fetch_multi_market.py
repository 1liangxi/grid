"""Fetch spot daily history for BTC/ETH/BNB/SOL (longer + multi-market sample)."""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from analysis import db  # noqa: E402

STARTS = {
    "BTCUSDT": 1502928000000,  # 2017-08-17
    "ETHUSDT": 1502928000000,
    "BNBUSDT": 1502928000000,
    "SOLUSDT": 1598918400000,  # 2020-09-01
}


def main() -> None:
    for symbol, start in STARTS.items():
        r = db.incremental_update("spot", "1d", symbol=symbol, start_ms=start, sleep=0.3)
        print(f"{symbol} spot 1d: fetched {r['fetched']}", flush=True)
    print("done", flush=True)


if __name__ == "__main__":
    main()
