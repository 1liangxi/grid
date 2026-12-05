"""Incremental data update CLI: pull only new Binance klines into SQLite.

Usage:
  python scripts/update_data.py            # all configured series
  python scripts/update_data.py -m perp    # only perp series
  python scripts/update_data.py -t 15m     # only 15m series
"""

from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from analysis import db  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Incremental Binance -> SQLite update")
    parser.add_argument("-m", "--market", choices=["spot", "perp"], default=None)
    parser.add_argument("-t", "--timeframe", choices=["15m", "5m", "1m"], default=None)
    parser.add_argument("--max-batches", type=int, default=None,
                        help="单次最多抓取多少批（每批 1000 根），分批拉取防止限流")
    parser.add_argument("--sleep", type=float, default=0.3,
                        help="批次间间隔秒数（越大越慢越安全）")
    args = parser.parse_args()

    conn = db.connect()
    imported = db.ensure_imported(conn)
    if imported:
        print("imported from CSV:", imported)

    targets = set(db.CSV_SERIES.values())
    if args.market:
        targets = {t for t in targets if t[0] == args.market}
    if args.timeframe:
        targets = {t for t in targets if t[1] == args.timeframe}
        if args.timeframe == "1m":
            targets.add(("perp", "1m"))  # 1m 无 CSV，直接走 Binance -> SQLite

    for market, timeframe in sorted(targets):
        r = db.incremental_update(
            market, timeframe, conn=conn,
            sleep=args.sleep, max_batches=args.max_batches,
        )
        print(f"{market}/{timeframe}: fetched {r['fetched']} new klines")
    conn.close()
    print("done.")


if __name__ == "__main__":
    main()
