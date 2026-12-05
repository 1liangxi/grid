"""A/B comparison: full snapshot vs minimal event snapshot at the current time."""

from __future__ import annotations

import json

from .config import LiveConfig
from .data_guard import LiveDataGuard
from .signals import (
    btc_signal,
    eth_signal,
    evaluate_signals,
    sol_signal,
    trend_signals,
)


def _float_close(a, b, tol=1e-6) -> bool:
    try:
        return abs(float(a) - float(b)) <= tol
    except (TypeError, ValueError):
        return a == b


def compare_dicts(a: dict, b: dict, path: str = "") -> list[str]:
    errors: list[str] = []
    for key in sorted(set(a) | set(b)):
        p = f"{path}.{key}" if path else key
        va, vb = a.get(key), b.get(key)
        if isinstance(va, dict) and isinstance(vb, dict):
            errors.extend(compare_dicts(va, vb, p))
        elif isinstance(va, float) or isinstance(vb, float):
            if not _float_close(va, vb):
                errors.append(f"{p}: {va} != {vb}")
        elif va != vb:
            errors.append(f"{p}: {va} != {vb}")
    return errors


def main() -> None:
    cfg = LiveConfig.load()
    guard = LiveDataGuard(cfg.raw)

    full = guard.snapshot()
    full_signals = evaluate_signals(full)

    # Subset the same full snapshot to prove that the signal functions do not
    # need the extra 1m/1d/funding data.  This isolates logic differences from
    # live-data movement between two separate network calls.
    min_snap = {
        "BTC": {
            "BTC": {
                "binance_symbol": full["BTC"]["binance_symbol"],
                "sodex_symbol": full["BTC"]["sodex_symbol"],
                "klines_1h": full["BTC"]["klines_1h"],
            }
        },
        "ETH": {
            "ETH": {
                "binance_symbol": full["ETH"]["binance_symbol"],
                "sodex_symbol": full["ETH"]["sodex_symbol"],
                "klines_1h": full["ETH"]["klines_1h"],
            }
        },
        "SOL": {
            "SOL": {
                "binance_symbol": full["SOL"]["binance_symbol"],
                "sodex_symbol": full["SOL"]["sodex_symbol"],
                "klines_1h": full["SOL"]["klines_1h"],
                "funding": full["SOL"]["funding"],
            },
            "BTC": {
                "binance_symbol": full["BTC"]["binance_symbol"],
                "sodex_symbol": full["BTC"]["sodex_symbol"],
                "klines_1h": full["BTC"]["klines_1h"],
                "funding": full["BTC"]["funding"],
            },
            "dvol": full["dvol"],
        },
        "trend": {
            coin: {
                "binance_symbol": full[coin]["binance_symbol"],
                "sodex_symbol": full[coin]["sodex_symbol"],
                "klines_1d": full[coin]["klines_1d"],
            }
            for coin in ("BTC", "ETH", "SOL")
        },
    }
    min_signals = {
        "BTC_grid": btc_signal(min_snap["BTC"]),
        "ETH_grid": eth_signal(min_snap["ETH"]),
        "SOL_grid": sol_signal(min_snap["SOL"]),
        "trend": trend_signals(min_snap["trend"]),
    }

    errors = compare_dicts(full_signals, min_signals)
    print(json.dumps({
        "full_signals": full_signals,
        "minimal_signals": min_signals,
        "mismatches": errors,
        "passed": not errors,
    }, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
