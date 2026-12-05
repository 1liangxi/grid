"""Unified dashboard HTTP server (stdlib only, like weekend_grid_bot/dashboard.py).

Routes:
  GET  /                -> analysis/frontend/index.html
  GET  /api/status      -> data freshness, bot online, DeepSeek configured
  GET  /api/snapshot    -> proxy to the bot's live dashboard snapshot
  POST /api/analyze     -> deterministic range analysis (engine)
  POST /api/ai-analyze  -> interpretation (P2: DeepSeek; today: local rules)
  POST /api/update      -> incremental data update from Binance
"""

from __future__ import annotations

import json
import os
import sys
import threading
import urllib.request
from urllib.parse import parse_qs
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from analysis import ai, config_preview, db, engine, events, review, sodex_stats  # noqa: E402
from analysis.http_security import validate_json_post_request  # noqa: E402

PORT = int(os.environ.get("ANALYSIS_PORT", "8090"))
BOT_DASHBOARD_URL = os.environ.get(
    "BOT_DASHBOARD_URL", "http://127.0.0.1:8088/api/snapshot"
)
FRONTEND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "frontend")
DEFAULT_SERIES = ("perp", "15m")


DOTENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")


def _read_dotenv_values() -> dict:
    """Read analysis/.env, tolerating utf-8/utf-8-sig/gbk/utf-16 encodings."""
    cfg: dict = {}
    if not os.path.exists(DOTENV_PATH):
        return cfg
    raw = open(DOTENV_PATH, "rb").read()
    text = None
    for enc in ("utf-8-sig", "gbk", "utf-16"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        return cfg
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if " #" in value:
            value = value.split(" #", 1)[0].strip()
        cfg[key.strip()] = value.strip().strip('"').strip("'")
    return cfg


def get_deepseek_config() -> tuple[str, str]:
    """Re-read on every call so filling .env takes effect without a restart."""
    file_cfg = _read_dotenv_values()
    key = os.environ.get("DEEPSEEK_API_KEY") or file_cfg.get("DEEPSEEK_API_KEY", "")
    model = (
        os.environ.get("DEEPSEEK_MODEL")
        or file_cfg.get("DEEPSEEK_MODEL")
        or "deepseek-chat"
    )
    return key, model

_df_cache: dict[tuple[str, str], object] = {}
_cache_lock = threading.Lock()
_analyze_cache: dict = {}
_analyze_order: list = []
ANALYZE_CACHE_MAX = 8


def get_df(market: str = "perp", timeframe: str = "15m"):
    key = (market, timeframe)
    with _cache_lock:
        if key not in _df_cache:
            _df_cache[key] = db.load_candles(market, timeframe)
        return _df_cache[key]


def invalidate_cache() -> None:
    with _cache_lock:
        _df_cache.clear()
        _analyze_cache.clear()
        _analyze_order.clear()


def analyze_cached(params: dict) -> dict:
    """Memoize identical analyses (repeated clicks / same range) to save CPU."""
    key = tuple(sorted((k, repr(v)) for k, v in params.items() if v is not None))
    with _cache_lock:
        if key in _analyze_cache:
            return _analyze_cache[key]
    df = get_df(params["market"], params["timeframe"])
    engine_params = {k: v for k, v in params.items() if k != "market"}
    result = engine.analyze_range(df, **engine_params)
    with _cache_lock:
        _analyze_cache[key] = result
        _analyze_order.append(key)
        while len(_analyze_order) > ANALYZE_CACHE_MAX:
            old = _analyze_order.pop(0)
            _analyze_cache.pop(old, None)
    return result


def build_status() -> dict:
    now = datetime.now(timezone.utc)
    series = []
    for s in db.list_series():
        last = datetime.fromtimestamp(s["last_ts_utc"] / 1000, tz=timezone.utc)
        first = datetime.fromtimestamp(s["first_ts_utc"] / 1000, tz=timezone.utc)
        last_close = db.latest_close(s["market"], s["timeframe"], s["symbol"])
        series.append(
            {
                "market": s["market"],
                "timeframe": s["timeframe"],
                "rows": s["rows"],
                "last_close": last_close,
                "first_utc": first.isoformat(),
                "last_utc": last.isoformat(),
                "last_cn": last.astimezone(timezone(timedelta(hours=8))).isoformat(),
                "updated_at": s["updated_at"],
                "stale_hours": round((now - last).total_seconds() / 3600, 1),
            }
        )
    bot_online, bot_error = False, None
    try:
        with urllib.request.urlopen(BOT_DASHBOARD_URL, timeout=2) as resp:
            bot_online = resp.status == 200
    except Exception as exc:  # noqa: BLE001
        bot_error = str(exc)
    ds_key, ds_model = get_deepseek_config()
    return {
        "ok": True,
        "port": PORT,
        "series": series,
        "bot_online": bot_online,
        "bot_error": bot_error,
        "bot_url": BOT_DASHBOARD_URL,
        "deepseek_configured": bool(ds_key),
        "deepseek_model": ds_model,
        "dotenv_path": DOTENV_PATH,
        "settings_path": config_preview.SETTINGS_PATH,
        "server_time": datetime.now(timezone(timedelta(hours=8))).isoformat(),
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "grid-dashboard/0.1"

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj: dict, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _guard_post_request(self) -> bool:
        failure = validate_json_post_request(
            content_type=self.headers.get("Content-Type"),
            host=self.headers.get("Host"),
            origin=self.headers.get("Origin"),
        )
        if failure is None:
            return True
        code, error = failure
        self._json({"ok": False, "error": error}, code)
        return False

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not n:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:  # noqa: BLE001
            return {}

    def _proxy_snapshot(self) -> None:
        try:
            with urllib.request.urlopen(BOT_DASHBOARD_URL, timeout=3) as resp:
                raw = resp.read().decode("utf-8")
            body = json.dumps(
                {"ok": True, "online": True, "snapshot": json.loads(raw)},
                ensure_ascii=False,
            ).encode("utf-8")
            self._send(200, body, "application/json; charset=utf-8")
        except Exception as exc:  # noqa: BLE001
            self._json({"ok": False, "online": False, "error": str(exc)})

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if path == "/api/status":
            self._json(build_status())
        elif path == "/api/snapshot":
            self._proxy_snapshot()
        elif path == "/api/official-stats":
            try:
                self._json({"ok": True, **sodex_stats.fetch_official_stats()})
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)})
        elif path == "/api/cumulative":
            try:
                # 只看 bot 运行以来（系统记录起），不要账户的旧历史
                self._json({"ok": True, **sodex_stats.fetch_cumulative(since_start=True)})
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)})
        elif path == "/api/ticker":
            try:
                self._json(sodex_stats.fetch_ticker())
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)})
        elif path == "/api/events":
            qs = parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
            try:
                page = max(1, int(qs.get("page", ["1"])[0]))
            except ValueError:
                page = 1
            try:
                page_size = min(100, max(5, int(qs.get("page_size", ["20"])[0])))
            except ValueError:
                page_size = 20
            kind = (qs.get("kind") or [None])[0] or None
            side = (qs.get("side") or [None])[0] or None
            try:
                events.ensure_imported()
                self._json({"ok": True, **events.fetch_events(page, page_size, kind, side)})
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)})
        elif path == "/api/settings":
            try:
                p, c = config_preview.read_settings_text()
                self._json({"ok": True, "path": p, "content": c})
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)})
        elif path == "/api/review":
            try:
                df = get_df("perp", "15m")
                self._json({"ok": True, **review.build_review(df)})
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)})
        elif path in ("/", "/index.html"):
            html = os.path.join(FRONTEND_DIR, "index.html")
            if os.path.exists(html):
                with open(html, "rb") as f:
                    self._send(200, f.read(), "text/html; charset=utf-8")
            else:
                self._send(404, b"index.html missing", "text/plain")
        else:
            # static assets under frontend/ (e.g. vendor/echarts.min.js)
            rel = path.lstrip("/")
            fp = os.path.normpath(os.path.join(FRONTEND_DIR, rel))
            if fp.startswith(FRONTEND_DIR) and os.path.isfile(fp):
                with open(fp, "rb") as f:
                    self._send(200, f.read(), _guess_type(fp))
            else:
                self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:  # noqa: N802
        if not self._guard_post_request():
            return
        path = self.path.split("?")[0]
        if path == "/api/analyze":
            body = self._body()
            try:
                resolution = body.get("resolution", "15m")
                market = body.get("market", "perp")
                side = body.get("side", "long")
                if resolution not in ("15m", "5m"):
                    raise ValueError("resolution 只支持 15m / 5m")
                if side not in ("long", "neutral"):
                    raise ValueError("side 只支持 long / neutral")
                result = analyze_cached(
                    {
                        "mode": body.get("mode", "absolute"),
                        "lower": body.get("lower"),
                        "upper": body.get("upper"),
                        "anchor": body.get("anchor"),
                        "range_pct": body.get("range_pct"),
                        "n_levels": int(body.get("n_levels", 21)),
                        "capital": float(body.get("capital", engine.CAPITAL_DEFAULT)),
                        "timeframe": resolution,
                        "side": side,
                        "market": market,
                    }
                )
                result["summary"] = engine.rule_summary(result)
                self._json({"ok": True, **result})
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)})
        elif path == "/api/ai-analyze":
            body = self._body()
            if "metrics" in body and "market_state" in body:
                ds_key, ds_model = get_deepseek_config()
                out = ai.deepseek_analyze(body, ds_key, ds_model)
                self._json({"ok": True, **out})
            else:
                self._json({"ok": False, "error": "需要先调用 /api/analyze"})
        elif path == "/api/update":
            try:
                results = db.update_all()
                invalidate_cache()
                self._json({"ok": True, "updated": results, "status": build_status()})
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)})
        elif path == "/api/config-preview":
            body = self._body()
            if "metrics" in body:
                try:
                    self._json(
                        config_preview.build_config_preview(
                            body,
                            n_levels_override=body.get("n_levels_override"),
                            n_levels_source=body.get("n_levels_source"),
                            grid_mode=body.get("grid_mode"),
                            grid_side=body.get("grid_side"),
                        )
                    )
                except Exception as exc:  # noqa: BLE001
                    self._json({"ok": False, "error": str(exc)})
            else:
                self._json({"ok": False, "error": "需要先调用 /api/analyze"})
        elif path == "/api/apply-config":
            body = self._body()
            try:
                self._json(config_preview.write_settings(body.get("fields") or {}))
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)})
        else:
            self._json({"ok": False, "error": "not found"}, 404)

    def log_message(self, fmt: str, *args) -> None:  # noqa: N802
        pass


def _guess_type(path: str) -> str:
    if path.endswith(".js"):
        return "application/javascript; charset=utf-8"
    if path.endswith(".css"):
        return "text/css; charset=utf-8"
    if path.endswith(".png"):
        return "image/png"
    if path.endswith(".svg"):
        return "image/svg+xml"
    return "application/octet-stream"


def main() -> None:
    imported = db.ensure_imported()
    if imported:
        print("imported from CSV:", imported)
    # warm official-stats / cumulative caches in the background so the page
    # never blocks on slow SODEX read endpoints
    threading.Thread(target=sodex_stats.warm_stats, daemon=True).start()
    print(f"[dashboard] http://127.0.0.1:{PORT}/")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
