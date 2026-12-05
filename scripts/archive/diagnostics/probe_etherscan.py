"""Probe Etherscan V2 free stats endpoints for chain-activity history."""

from __future__ import annotations

import os
import sys
import time

import requests

KEY = os.environ["ESCAN_KEY"]
URL = "https://api.etherscan.io/v2/api"


def main() -> None:
    for action in ("dailygasused", "dailytx", "dailyfees", "dailynetworkfees",
                   "dailyblkcount", "dailyavgblocksize"):
        ok = False
        try:
            r = requests.get(URL, params={
                "chainid": 1, "module": "stats", "action": action,
                "startdate": "2020-01-01", "enddate": "2020-01-10",
                "sort": "asc", "apikey": KEY,
            }, timeout=25)
            d = r.json()
            res = d.get("result")
            if isinstance(res, list) and res:
                print(f"{action}: OK rows={len(res)} first={res[0]} last={res[-1]}")
                ok = True
            else:
                print(f"{action}: {d.get('message')} -> {str(res)[:100]}")
        except Exception as exc:  # noqa: BLE001
            # retry up to 4 times for network flakiness
            for attempt in range(4):
                try:
                    time.sleep(3 * (attempt + 1))
                    r = requests.get(URL, params={
                        "chainid": 1, "module": "stats", "action": action,
                        "startdate": "2020-01-01", "enddate": "2020-01-10",
                        "sort": "asc", "apikey": KEY,
                    }, timeout=30)
                    d = r.json()
                    res = d.get("result")
                    if isinstance(res, list) and res:
                        print(f"{action}: OK(retry) rows={len(res)} first={res[0]} last={res[-1]}")
                        ok = True
                        break
                    print(f"{action}: retry -> {d.get('message')} {str(res)[:80]}")
                    break
                except Exception as exc2:  # noqa: BLE001
                    if attempt == 3:
                        print(f"{action}: FAILED {exc2}")
        if not ok:
            pass
        time.sleep(1.0)


if __name__ == "__main__":
    main()
