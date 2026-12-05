"""Official today stats from SODEX (read-only): volume / fees / funding / realized pnl.

Uses the bot's own credentials from weekend_grid_bot/.env but only hits read
endpoints (trades / fundings / positions history / state). Never signs or writes.
"""

from __future__ import annotations

import concurrent.futures
import os
import sqlite3
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "weekend_grid_bot"))

from analysis import db as analysis_db, events as analysis_events  # noqa: E402
from weekend_grid_bot.config import load_config  # noqa: E402
from weekend_grid_bot.sodex_client import SodexClient  # noqa: E402

CN_TZ = timezone(timedelta(hours=8))
CACHE_SECONDS = 60
TICKER_CACHE_SECONDS = 20

_client: SodexClient | None = None
_cache: dict = {}
_ticker_cache: dict = {}
_cum_cache: dict = {}
_lock = threading.Lock()

# stale-cache serving: at most one background refresh per family at a time
_stats_refreshing = False
_cum_refreshing = False
_refresh_lock = threading.Lock()


def _get_client() -> SodexClient:
    global _client
    if _client is None:
        _client = SodexClient(load_config())
    return _client


def _unwrap_list(env) -> list:
    data = env.get("data") if isinstance(env, dict) else env
    return data if isinstance(data, list) else []


def _f(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _start_background_refresh(fn, flag_name: str) -> None:
    """Start `fn` in a daemon thread unless one is already running."""
    global _stats_refreshing, _cum_refreshing
    with _refresh_lock:
        if flag_name == "stats":
            if _stats_refreshing:
                return
            _stats_refreshing = True
        else:
            if _cum_refreshing:
                return
            _cum_refreshing = True

    def _run() -> None:
        global _stats_refreshing, _cum_refreshing
        try:
            fn()
        finally:
            with _refresh_lock:
                if flag_name == "stats":
                    _stats_refreshing = False
                else:
                    _cum_refreshing = False

    threading.Thread(target=_run, daemon=True).start()


def _parallel(fns: dict, max_workers: int = 3) -> dict:
    """Run independent SODEX reads concurrently; keep successes, collect errors."""
    out: dict = {}
    errs: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {name: ex.submit(fn) for name, fn in fns.items()}
        for name, fut in futs.items():
            try:
                out[name] = fut.result()
            except Exception as exc:  # noqa: BLE001
                errs.append(f"{name}: {exc}")
                out[name] = None
    return {"results": out, "errors": errs}


def fetch_official_stats(force: bool = False) -> dict:
    """Today's official stats. Serves the last known value immediately when
    the cache is stale and refreshes in the background, so the page never
    waits on slow SODEX endpoints; only the first-ever call blocks once."""
    global _cache
    now = datetime.now(CN_TZ)
    with _lock:
        cached = _cache.get("value")
        cached_ts = _cache.get("ts", 0.0)
    if not force and cached is not None:
        if now.timestamp() - cached_ts < CACHE_SECONDS:
            return dict(cached)
        _start_background_refresh(lambda: fetch_official_stats(force=True), "stats")
        return dict(cached)

    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start_ms = int(day_start.timestamp() * 1000)
    client = _get_client()
    addr = client.user_address
    body = {"accountID": client.cfg.account_id} if client.cfg.account_id > 0 else {}
    sym = client.cfg.symbol

    out = {
        "day": day_start.date().isoformat(),
        "volume": 0.0,
        "fees": 0.0,
        "fills": 0,
        "maker_fills": 0,
        "taker_fills": 0,
        "funding": 0.0,
        "realized_pnl": 0.0,
        "closed_positions": 0,
        "available": None,
        "margin_available": None,
        "source": "official",
        "error": None,
        "updated_at": now.isoformat(),
    }

    par = _parallel(
        {
            "trades": lambda: _unwrap_list(
                client._request(
                    "GET",
                    f"/accounts/{addr}/trades",
                    body={**body, "symbol": sym, "startTime": start_ms, "limit": 1000},
                    retries=1,
                )
            ),
            "fundings": lambda: _unwrap_list(
                client._request(
                    "GET",
                    f"/accounts/{addr}/fundings",
                    body={**body, "symbol": sym, "startTime": start_ms, "limit": 1000},
                    retries=1,
                )
            ),
            "positions": lambda: _unwrap_list(
                client._request(
                    "GET",
                    f"/accounts/{addr}/positions/history",
                    body={**body, "symbol": sym, "startTime": start_ms, "limit": 100},
                    retries=1,
                )
            ),
            "state": lambda: client._request(
                "GET", f"/accounts/{addr}/state", body=body, retries=1
            ),
        }
    )

    for t in par["results"].get("trades") or []:
        if int(t.get("time") or 0) < start_ms:
            continue
        out["volume"] += _f(t.get("quantity")) * _f(t.get("price"))
        out["fees"] += _f(t.get("fee"))
        out["fills"] += 1
        if t.get("isMaker"):
            out["maker_fills"] += 1
        else:
            out["taker_fills"] += 1
    for f in par["results"].get("fundings") or []:
        if int(f.get("timestamp") or 0) >= start_ms:
            out["funding"] += _f(f.get("fundingFee"))
    pos = par["results"].get("positions") or []
    if len(pos) >= 100:
        out["positions_truncated"] = True
    for p in pos:
        if p.get("active") is False and int(p.get("updatedAt") or 0) >= start_ms:
            out["realized_pnl"] += _f(p.get("realizedPnL"))
            out["closed_positions"] += 1
    st = par["results"].get("state")
    data = st.get("data") if isinstance(st, dict) else st
    if isinstance(data, dict):
        if data.get("av") is not None:
            out["available"] = _f(data.get("av"))  # 账户总值（含全部币种抵押+浮盈）
        if data.get("am") is not None:
            out["margin_available"] = _f(data.get("am"))  # 可开新仓的可用保证金

    errs = par["errors"]
    if errs:
        out["source"] = (
            "partial" if out.get("fills") or out.get("realized_pnl") else "error"
        )
        out["error"] = " | ".join(errs)

    out["updated_at"] = datetime.now(CN_TZ).isoformat()
    with _lock:
        _cache = {"ts": time.time(), "value": out}
    return out


def _open_event_store_readonly() -> sqlite3.Connection | None:
    """Synchronize the runtime event ledger, then open it query-only."""
    try:
        analysis_events.ensure_imported()
    except (OSError, sqlite3.Error):
        return None
    db_path, _ = analysis_events.event_store_paths()
    if not db_path.exists():
        return None
    try:
        return analysis_db.connect_readonly(db_path)
    except sqlite3.Error:
        return None


def _events_sessions() -> list[dict]:
    """从 runtime 事件账本聚合会话明细（一次部署到下一次部署之间）。"""
    import json

    conn = _open_event_store_readonly()
    if conn is None:
        return []
    try:
        rows = conn.execute("SELECT ts, kind, payload FROM events ORDER BY ts, id").fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    sessions: list[dict] = []
    cur: dict | None = None
    for ts, kind, payload in rows:
        try:
            e = json.loads(payload)
        except (json.JSONDecodeError, TypeError):
            continue
        if kind == "deploy":
            if cur:
                sessions.append(cur)
            cur = {
                "start": ts,
                "anchor": e.get("anchor"),
                "lower": e.get("lower"),
                "upper": e.get("upper"),
                "buys": e.get("buys"),
                "sells": e.get("sells"),
                "fills": 0,
                "round_trips": 0,
            }
        elif kind == "fills" and cur:
            detail = e.get("detail") or []
            cur["fills"] += int(e.get("count") or len(detail))
            cur["round_trips"] += sum(1 for d in detail if d.get("side") == "sell")
        elif kind == "session_end" and cur:
            cur["end"] = ts
    if cur:
        sessions.append(cur)
    return sessions[-30:]


def _events_since_ms() -> int | None:
    """runtime 事件账本最早时间（作为"系统记录起"的起点）。"""
    conn = _open_event_store_readonly()
    if conn is None:
        return None
    try:
        row = conn.execute("SELECT MIN(ts) FROM events").fetchone()
        if not row or not row[0]:
            return None
        from datetime import datetime as _dt

        return int(_dt.fromisoformat(row[0]).timestamp() * 1000)
    except (sqlite3.Error, TypeError, ValueError):
        return None
    finally:
        conn.close()


def fetch_cumulative(force: bool = False, since_start: bool = False) -> dict:
    """账户累计统计（不按天重置）。since_start=True 时只统计系统记录起（事件库最早事件）。"""
    global _cum_cache
    now = datetime.now(CN_TZ)
    with _lock:
        entry = _cum_cache.get(since_start)
        if not force and entry is not None:
            if now.timestamp() - entry["ts"] < CACHE_SECONDS:
                return dict(entry["value"])
            _start_background_refresh(
                lambda: fetch_cumulative(force=True, since_start=since_start), "cum"
            )
            return dict(entry["value"])
    client = _get_client()
    addr = client.user_address
    body = {"accountID": client.cfg.account_id} if client.cfg.account_id > 0 else {}
    since_ms = _events_since_ms() if since_start else None
    time_body = {**body, "startTime": since_ms} if since_ms else body
    out = {
        "volume": 0.0,
        "fees": 0.0,
        "funding": 0.0,
        "realized_pnl": 0.0,
        "fills": 0,
        "maker_fills": 0,
        "taker_fills": 0,
        "closed_positions": 0,
        "pnl_curve": [],
        "sessions": [],
        "since_start": since_start,
        "since_start_ms": since_ms,
        "source": "official",
        "error": None,
    }

    par = _parallel(
        {
            "trades": lambda: _unwrap_list(
                client._request(
                    "GET",
                    f"/accounts/{addr}/trades",
                    body={**time_body, "limit": 1000},
                    retries=1,
                )
            ),
            "fundings": lambda: _unwrap_list(
                client._request(
                    "GET",
                    f"/accounts/{addr}/fundings",
                    body={**time_body, "limit": 500},
                    retries=1,
                )
            ),
            "positions": lambda: _unwrap_list(
                client._request(
                    "GET",
                    f"/accounts/{addr}/positions/history",
                    body={**time_body, "limit": 100},
                    retries=1,
                )
            ),
        }
    )

    for t in par["results"].get("trades") or []:
        if since_ms is not None and int(t.get("time") or 0) < since_ms:
            continue
        out["volume"] += _f(t.get("price")) * _f(t.get("quantity"))
        out["fees"] += _f(t.get("fee"))
        out["fills"] += 1
        if t.get("isMaker"):
            out["maker_fills"] += 1
        else:
            out["taker_fills"] += 1
    for f in par["results"].get("fundings") or []:
        if since_ms is not None and int(f.get("timestamp") or 0) < since_ms:
            continue
        out["funding"] += _f(f.get("fundingFee"))
    pos = par["results"].get("positions") or []
    if len(pos) >= 100:
        out["positions_truncated"] = True
    for p in pos:
        if p.get("active") is False:
            pts = int(p.get("updatedAt") or p.get("createdAt") or 0)
            if since_ms is not None and pts < since_ms:
                continue
            pnl = _f(p.get("realizedPnL"))
            out["realized_pnl"] += pnl
            out["closed_positions"] += 1
            out["pnl_curve"].append({"ts": pts, "pnl": pnl})
    out["pnl_curve"].sort(key=lambda x: x["ts"])
    cum = 0.0
    for pt in out["pnl_curve"]:
        cum += pt["pnl"]
        pt["cum"] = round(cum, 4)
    out["sessions"] = _events_sessions()

    errs = par["errors"]
    if errs:
        out["source"] = (
            "partial" if out.get("fills") or out.get("realized_pnl") else "error"
        )
        out["error"] = " | ".join(errs)
    out["updated_at"] = now.isoformat()
    with _lock:
        _cum_cache[since_start] = {"ts": time.time(), "value": out}
    return out


def fetch_ticker(force: bool = False) -> dict:
    """Real-time SODEX ticker (public, read-only), cached ~10s."""
    global _ticker_cache
    now = datetime.now(CN_TZ)
    with _lock:
        if not force and _ticker_cache.get("ts") and now.timestamp() - _ticker_cache["ts"] < TICKER_CACHE_SECONDS:
            return dict(_ticker_cache["value"])
    try:
        t = _get_client().get_ticker()
        out = {
            "ok": bool(t),
            "last": t.get("last"),
            "bid": t.get("bid"),
            "ask": t.get("ask"),
            "mid": t.get("mid"),
            "error": None,
            "updated_at": datetime.now(CN_TZ).isoformat(),
        }
    except Exception as exc:  # noqa: BLE001
        out = {
            "ok": False,
            "last": None,
            "bid": None,
            "ask": None,
            "mid": None,
            "error": str(exc),
            "updated_at": datetime.now(CN_TZ).isoformat(),
        }
    with _lock:
        _ticker_cache = {"ts": time.time(), "value": out}
    return out


def warm_stats() -> None:
    """Background warm-up at dashboard startup: fill the official-stats and
    cumulative caches so the first page load returns instantly."""
    try:
        fetch_official_stats(force=True)
    except Exception:  # noqa: BLE001
        pass
    try:
        fetch_cumulative(force=True, since_start=True)
    except Exception:  # noqa: BLE001
        pass
