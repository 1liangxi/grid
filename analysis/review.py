"""P3: session review — actual bot results vs local backtest replay of the same grid.

For every completed session in the bot ledger (weekend_grid_bot/data/sessions.jsonl)
we replay the exact grid the bot used (lower/upper levels from the ledger) over the
same [start, end) window with the bot's fee/stop parameters, then compare.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import timedelta, timezone

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from analysis.engine import build_levels  # noqa: E402
from backtest_grid import run_session  # noqa: E402

CN_TZ = timezone(timedelta(hours=8))
FUNDING_BASELINE = 0.0000125  # baseline interest 0.00125%/h

LEDGER_PATH = os.path.join(ROOT, "weekend_grid_bot", "data", "sessions.jsonl")
ENV_PATH = os.path.join(ROOT, "weekend_grid_bot", ".env")
SETTINGS_PATH = os.path.join(ROOT, "weekend_grid_bot", "settings.env")
CFG_KEYS = ("GRID_NOTIONAL", "MAKER_FEE", "TAKER_FEE", "STOP_BUFFER")


def _read_bot_cfg() -> dict:
    """Read config with the same strategy-setting precedence as runtime.

    Runtime loads secrets/local values from .env first, then settings.env with
    override=True for strategy settings. Review must replay using that same view.
    """
    cfg = {k: None for k in CFG_KEYS}
    for path in (ENV_PATH, SETTINGS_PATH):
        if not os.path.exists(path):
            continue
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            if key in cfg:
                if " #" in value:
                    value = value.split(" #", 1)[0].strip()
                try:
                    cfg[key] = float(value.strip().strip('"').strip("'"))
                except ValueError:
                    pass
    return cfg


def load_history() -> list[dict]:
    if not os.path.exists(LEDGER_PATH):
        return []
    out = []
    for line in open(LEDGER_PATH, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _to_cn(ts) -> pd.Timestamp:
    t = pd.Timestamp(ts)
    if t.tzinfo is None:
        return t.tz_localize(CN_TZ)
    return t.tz_convert(CN_TZ)


def build_review(df: pd.DataFrame, history: list[dict] | None = None) -> dict:
    if history is None:
        history = load_history()
    cfg = _read_bot_cfg()
    capital = cfg.get("GRID_NOTIONAL") or 300.0
    maker = cfg.get("MAKER_FEE") or 0.0001
    taker = cfg.get("TAKER_FEE") or 0.0004
    stop = cfg.get("STOP_BUFFER") or 0.02

    rows = []
    for rec in history:
        try:
            start = _to_cn(rec.get("start"))
            end = _to_cn(rec.get("end"))
        except Exception:  # noqa: BLE001
            continue
        sub = df[(df["ts_cn"] >= start) & (df["ts_cn"] < end)]
        lower = rec.get("lower")
        upper = rec.get("upper")
        n = rec.get("levels")
        expected = None
        if len(sub) >= 2 and lower and upper and isinstance(n, int) and n >= 3:
            levels = build_levels(float(lower), float(upper), int(n))
            r = run_session(
                sub, capital, len(levels), 0.03, maker, taker,
                FUNDING_BASELINE, stop, levels=levels,
            )
            expected = {
                "round_trips": int(r["round_trips"]),
                "net_pnl": round(float(r["net_pnl"]), 2),
                "net_pnl_pct": round(float(r["net_pnl_pct"]), 3),
                "stopped": bool(r["stopped"]),
                "max_dd_pct": round(float(r["max_dd_pct"]), 3),
            }
        actual = {
            "round_trips": rec.get("completed_rungs"),
            "pnl": rec.get("pnl"),
            "grid_profit": rec.get("grid_profit"),
            "fees": rec.get("fees_estimate"),
            "funding": rec.get("funding_estimate"),
            "stopped": bool(rec.get("stopped", False)),
            "dry_run": bool(rec.get("dry_run", True)),
        }
        rows.append(
            {
                "start": rec.get("start", ""),
                "end": rec.get("end", ""),
                "anchor": rec.get("anchor"),
                "lower": lower,
                "upper": upper,
                "actual": actual,
                "expected": expected,
            }
        )

    rows = list(reversed(rows))
    pairs = [r for r in rows if r["expected"] is not None and r["actual"]["pnl"] is not None]
    acts = [r["actual"]["pnl"] for r in pairs]
    exps = [r["expected"]["net_pnl"] for r in pairs]
    summary = {
        "sessions": len(rows),
        "comparable": len(pairs),
        "actual_avg_pnl": round(float(np.mean(acts)), 2) if acts else None,
        "expected_avg_pnl": round(float(np.mean(exps)), 2) if exps else None,
        "beat_count": int(sum(1 for a, e in zip(acts, exps) if a > e)),
        "actual_win_rate": round(float(np.mean([a > 0 for a in acts]) * 100), 0) if acts else None,
        "expected_win_rate": round(float(np.mean([e > 0 for e in exps]) * 100), 0) if exps else None,
    }
    return {
        "rows": rows,
        "summary": summary,
        "config": {
            "capital": capital,
            "maker_fee": maker,
            "taker_fee": taker,
            "stop_buffer": stop,
            "ledger_path": LEDGER_PATH,
        },
    }
