"""Probe free ETH gas-fee history APIs for coverage and format."""

from __future__ import annotations

import sys
import time

import requests


def get(url: str, params: dict, timeout: int = 25) -> dict | None:
    for i in range(3):
        try:
            r = requests.get(url, params=params, timeout=timeout)
            return r.json()
        except Exception as exc:  # noqa: BLE001
            print(f"  retry {i}: {exc}", file=sys.stderr)
            time.sleep(2 * (i + 1))
    return None


def main() -> None:
    tests = [
        ("daily avg gas price", "https://api.etherscan.io/api",
         {"module": "stats", "action": "dailyavggasprice"}),
        ("daily gas used", "https://api.etherscan.io/api",
         {"module": "stats", "action": "dailygasused"}),
        ("daily tx", "https://api.etherscan.io/api",
         {"module": "stats", "action": "dailytx"}),
    ]
    for label, url, params in tests:
        d = get(url, params)
        if d is None:
            print(label, "FAILED")
            continue
        res = d.get("result")
        print(label, "status:", d.get("status"), "msg:", str(d.get("message"))[:60])
        if isinstance(res, list) and res:
            print("  rows:", len(res))
            print("  first:", res[0])
            print("  last:", res[-1])
        elif isinstance(res, str):
            print("  result:", res[:150])
        time.sleep(1.5)


if __name__ == "__main__":
    main()
