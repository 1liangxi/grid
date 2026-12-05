"""Event store: bot events persisted in a runtime SQLite DB, paginated, Chinese descriptions."""

from __future__ import annotations

import json
import math
import os
import sqlite3
from pathlib import Path

from weekend_grid_bot.config import load_config
from weekend_grid_bot.event_store import connect_event_db

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DEFAULT_DATA_DIR = Path(ROOT) / "weekend_grid_bot" / "data"
_DEFAULT_DB_PATH = _DEFAULT_DATA_DIR / "events.db"
_DEFAULT_EVENTS_JSONL = _DEFAULT_DATA_DIR / "events.jsonl"
DB_PATH = str(_DEFAULT_DB_PATH)
EVENTS_JSONL = str(_DEFAULT_EVENTS_JSONL)

KIND_CN = {
    "deploy": "部署",
    "fills": "成交",
    "orders": "订单",
    "stop": "止损",
    "session_end": "会话结束",
    "skip": "跳过",
    "tick_timeout": "Tick超时",
    "lockdown": "装死",
    "lockdown_release": "装死解除",
}


def event_store_paths() -> tuple[Path, Path]:
    """Resolve the event DB/JSONL from the bot runtime data directory.

    Explicit module-level path overrides remain supported for tests and
    maintenance tooling; otherwise both analysis and the bot use the same
    ``Config.data_dir`` source of truth.
    """
    if (
        str(DB_PATH) != str(_DEFAULT_DB_PATH)
        or str(EVENTS_JSONL) != str(_DEFAULT_EVENTS_JSONL)
    ):
        return Path(DB_PATH), Path(EVENTS_JSONL)
    data_dir = Path(load_config().data_dir)
    return data_dir / "events.db", data_dir / "events.jsonl"


def _conn() -> sqlite3.Connection:
    db_path, _ = event_store_paths()
    return connect_event_db(db_path)


def _fmt(x, d: int = 2) -> str:
    if x is None:
        return "-"
    try:
        return f"{float(x):,.{d}f}"
    except (TypeError, ValueError):
        return str(x)


def describe_event(e: dict) -> str:
    kind = e.get("kind", "")
    if kind == "deploy":
        s = f"部署网格：锚点 {_fmt(e.get('anchor'), 0)}，区间 [{e.get('lower')}, {e.get('upper')}]，买单 {e.get('buys')} 张"
        if e.get("sells") is not None:
            s += f"，卖单 {e.get('sells')} 张"
        return s
    if kind == "fills":
        detail = e.get("detail") or []
        parts = ", ".join(f"{'买' if d.get('side') == 'buy' else '卖'}@{_fmt(d.get('price'), 0)}" for d in detail[:5])
        return f"成交 {e.get('count')} 笔：{parts}" + ("…" if len(detail) > 5 else "")
    if kind == "orders":
        detail = e.get("detail") or []
        parts = ", ".join(f"{'挂单' if d.get('kind') == 'place' else '撤单'}{_fmt(d.get('price'), 0) if d.get('price') is not None else (d.get('order_id') or '')}" for d in detail[:5])
        return f"订单操作 {e.get('count')} 笔：{parts}" + ("…" if len(detail) > 5 else "")
    if kind == "stop": return f"止损触发：{e.get('reason')}"
    if kind == "session_end": return f"会话结束：往返 {e.get('rungs')}，网格利润 {_fmt(e.get('profit'))} U，盈亏 {_fmt(e.get('pnl'))} U"
    if kind == "skip": return f"跳过本周：上周涨幅 {_fmt(e.get('prior_pct'), 2)}% > 阈值 {_fmt(e.get('threshold'), 2)}%"
    if kind == "tick_timeout": return f"Tick 超时（{e.get('timeout_seconds')} 秒）"
    if kind == "lockdown": return f"装死冻结：净{'多' if e.get('side') == 'long' else '空'} {_fmt(e.get('net'), 4)} 达阈值 {e.get('levels')} 层，冻结 {e.get('frozen')} 张同向挂单"
    if kind == "lockdown_release": return f"装死解除：恢复挂单 {e.get('restored')} 张"
    return json.dumps(e.get("detail") or e, ensure_ascii=False)[:200]


def _is_valid_event(e: dict) -> bool:
    kind = e.get("kind")
    if kind == "deploy": return all(k in e for k in ("anchor", "lower", "upper", "buys"))
    if kind == "fills":
        detail = e.get("detail")
        return isinstance(detail, list) and e.get("count") == len(detail)
    return True


def ensure_imported() -> int:
    _, events_jsonl = event_store_paths()
    if not events_jsonl.exists(): return 0
    conn = _conn()
    jsonl_key = str(events_jsonl)
    try:
        row = conn.execute("SELECT offset FROM meta_events WHERE path=?", (jsonl_key,)).fetchone()
        offset = int(row[0]) if row else 0
        size = events_jsonl.stat().st_size
        if offset > size: offset = 0
        imported = 0
        with events_jsonl.open("r", encoding="utf-8") as f:
            f.seek(offset)
            for line in f:
                line = line.strip()
                if not line: continue
                try: e = json.loads(line)
                except json.JSONDecodeError: continue
                if not _is_valid_event(e): continue
                conn.execute("INSERT OR IGNORE INTO events (ts, kind, payload) VALUES (?,?,?)", (e.get("ts", ""), e.get("kind", ""), line))
                imported += 1
        conn.execute("INSERT OR REPLACE INTO meta_events (path, offset) VALUES (?,?)", (jsonl_key, size))
        conn.commit()
        return imported
    finally: conn.close()


def fetch_events(page: int = 1, page_size: int = 20, kind: str | None = None, side: str | None = None) -> dict:
    conn = _conn()
    try:
        kinds = [{"kind": k, "kind_cn": KIND_CN.get(k, k), "count": c} for k, c in conn.execute("SELECT kind, COUNT(*) FROM events GROUP BY kind ORDER BY COUNT(*) DESC")]
        raw = conn.execute("SELECT ts, kind, payload FROM events WHERE kind=? ORDER BY id DESC", (kind,)).fetchall() if kind else conn.execute("SELECT ts, kind, payload FROM events ORDER BY id DESC").fetchall()
        if kind == "fills" and side in ("buy", "sell"):
            raw = [r for r in raw if any(d.get("side") == side for d in json.loads(r[2]).get("detail", []))]
        total = len(raw); pages = max(1, math.ceil(total / page_size)); page = max(1, min(page, pages)); offset = (page - 1) * page_size
        rows = raw[offset:offset + page_size]
        fill_sides = {"buy": 0, "sell": 0}
        if kind == "fills":
            for r in raw:
                sides = {d.get("side") for d in json.loads(r[2]).get("detail", [])}
                if "buy" in sides: fill_sides["buy"] += 1
                if "sell" in sides: fill_sides["sell"] += 1
        out = []
        for ts, k, payload in rows:
            try: e = json.loads(payload)
            except json.JSONDecodeError: e = {"kind": k}
            out.append({"ts": ts, "kind": k, "kind_cn": KIND_CN.get(k, k), "desc": describe_event(e)})
        return {"total": total, "page": page, "page_size": page_size, "pages": pages, "rows": out, "kinds": kinds, "active_kind": kind, "active_side": side, "fill_sides": fill_sides}
    finally: conn.close()
