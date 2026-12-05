"""Probe Blockchair Ethereum blocks API for daily gas history."""

from __future__ import annotations

import time

import requests


def main() -> None:
    qs = [
        "time(2024-01-01 00:00:00)",
        "time(2024-01-01 00:00:00|2024-01-02 00:00:00)",
        "time(2024-01-01 00:00:00..2024-01-02 00:00:00)",
        "time(>2024-01-01 00:00:00)&time(<2024-01-02 00:00:00)",
        "time(2024-01-01 00:00:00,2024-01-02 00:00:00)",
    ]
    for q in qs:
        try:
            r = requests.get("https://api.blockchair.com/ethereum/blocks",
                             params={"q": q, "limit": 1}, timeout=25)
            d = r.json()
            data = d.get("data")
            if isinstance(data, list) and data:
                b = data[0]
                print("OK", q[:55], "->", {k: b.get(k) for k in ("time", "gas_used", "id") if k in b})
            else:
                print("ERR", q[:55], "->", d.get("context", {}).get("error", r.status_code))
        except Exception as exc:  # noqa: BLE001
            print("EXC", q[:55], exc)
        time.sleep(1.5)


if __name__ == "__main__":
    main()
