"""Read-only probe of SODEX account endpoints (trades / fundings / positions history).

Prints response shapes only; never places orders.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from weekend_grid_bot.config import load_config  # noqa: E402
from weekend_grid_bot.sodex_client import SodexClient  # noqa: E402


def summarize(data) -> str:
    if isinstance(data, list):
        if not data:
            return "[]"
        keys = sorted(data[0].keys()) if isinstance(data[0], dict) else []
        return f"list[{len(data)}] keys={keys}"
    if isinstance(data, dict):
        return f"dict keys={sorted(data.keys())}"
    return repr(data)[:120]


def main() -> None:
    cfg = load_config()
    client = SodexClient(cfg)
    cn = timezone(timedelta(hours=8))
    now = datetime.now(cn)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start_ms = int(day_start.timestamp() * 1000)
    end_ms = int(now.timestamp() * 1000)
    body = {"accountID": cfg.account_id} if cfg.account_id > 0 else {}

    print("base_url:", cfg.base_url)
    print("symbol:", cfg.symbol, "account_id:", cfg.account_id)
    print("user_address:", cfg.user_address)

    for label, path, extra in [
        ("state", f"/accounts/{cfg.user_address}/state", {}),
        ("trades", f"/accounts/{cfg.user_address}/trades", {"symbol": cfg.symbol, "startTime": start_ms, "endTime": end_ms, "limit": 1000}),
        ("fundings", f"/accounts/{cfg.user_address}/fundings", {"symbol": cfg.symbol, "startTime": start_ms, "endTime": end_ms, "limit": 1000}),
        ("positions_history", f"/accounts/{cfg.user_address}/positions/history", {"symbol": cfg.symbol, "limit": 50}),
    ]:
        try:
            env = client._request("GET", path, body={**body, **extra})
            print(f"\n== {label} ==")
            inner = env.get("data") if isinstance(env, dict) else env
            print("inner:", summarize(inner))
            if isinstance(inner, list) and inner and isinstance(inner[0], dict):
                print(json.dumps(inner[0], ensure_ascii=False, default=str)[:900])
            elif isinstance(inner, dict):
                for k, v in inner.items():
                    print(f"  {k}: {summarize(v)}")
        except Exception as exc:  # noqa: BLE001
            print(f"\n== {label} FAILED: {exc}"[:400])


if __name__ == "__main__":
    main()
