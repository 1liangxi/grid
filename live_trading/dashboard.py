"""Minimal live trading dashboard."""

from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .logger import APP_LOG_PATH, JSONL_PATH


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_PATH = os.path.join(ROOT, "output", "live_state.json")
# The event log grows without bound (13.7 MB a year in normal operation, but gigabytes while a defect logs
# per tick), and the dashboard only ever shows its last lines. Reading the whole file per request made a
# 1 GB log cost 1 GB of memory and I/O for two hundred lines; this reads a bounded tail instead.
TAIL_READ_BYTES = 512 * 1024
# The engine rewrites its state every tick: 120 s with a leg open, up to 300 s idle. Past this the page must
# say STALE rather than show an old snapshot as if it were current (audit finding, 2026-09-17).
STALE_STATE_SECONDS = 900.0


def load_state_with_status(path: str) -> tuple[dict, dict]:
    """Read the engine's state file and say how much it can be trusted.

    A dashboard that renders `{}` as "LIVE / latch normal" turns a missing or
    corrupt state file -- or a dead process -- into a reassuring screen. The
    status block is what the page uses to say UNKNOWN/STALE instead.
    """
    status: dict = {"path": path, "status": "OK", "age_seconds": None, "heartbeat_utc": None}
    if not os.path.exists(path):
        status["status"] = "MISSING"
        return {}, status
    try:
        with open(path, "r", encoding="utf-8") as handle:
            state = json.load(handle)
        if not isinstance(state, dict):
            raise ValueError("state root is not an object")
    except Exception as exc:  # noqa: BLE001 - an unreadable state is a status, not a crash
        status["status"] = "UNREADABLE"
        status["error"] = f"{type(exc).__name__}: {exc}"
        return {}, status
    status["heartbeat_utc"] = state.get("heartbeat_utc")
    age = None
    if isinstance(state.get("heartbeat_utc"), str) and state["heartbeat_utc"]:
        try:
            from datetime import datetime, timezone

            written = datetime.fromisoformat(state["heartbeat_utc"])
            if written.tzinfo is None:
                written = written.replace(tzinfo=timezone.utc)
            age = max(0.0, (datetime.now(timezone.utc) - written).total_seconds())
        except ValueError:
            age = None
    if age is None:
        try:
            from datetime import datetime, timezone

            age = max(
                0.0,
                datetime.now(timezone.utc).timestamp() - os.path.getmtime(path),
            )
        except OSError:
            age = None
    status["age_seconds"] = age
    if age is None:
        status["status"] = "STALE"
    elif age > STALE_STATE_SECONDS:
        status["status"] = "STALE"
    return state, status


def read_tail_lines(path: str, *, max_lines: int = 200, max_bytes: int = TAIL_READ_BYTES) -> list[str]:
    """The last `max_lines` lines of a text file, without reading the whole thing."""
    if not os.path.exists(path):
        return []
    size = os.path.getsize(path)
    with open(path, "rb") as handle:
        if size > max_bytes:
            handle.seek(size - max_bytes)
            handle.readline()  # drop the partial first line
        data = handle.read()
    lines = data.decode("utf-8", errors="replace").splitlines()
    return lines[-max_lines:]


PAGE = """<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Live Grid</title>
<style>
body{background:#0d1117;color:#e6edf3;font-family:-apple-system,'Microsoft YaHei',sans-serif;padding:18px}
.wrap{max-width:1000px;margin:auto}.h{font-size:20px;font-weight:700}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:14px 0}
.c{background:#161b22;border:1px solid #30363d;border-radius:8px;padding:10px 12px}
.k{color:#8b949e;font-size:11px}.v{font-size:15px;font-weight:600;margin-top:4px;overflow-wrap:anywhere}
.panel{background:#161b22;border:1px solid #30363d;border-radius:8px;padding:12px;margin-bottom:12px}
h2{font-size:14px;color:#58a6ff;margin:0 0 8px}
table{width:100%;border-collapse:collapse;font-size:12px}td,th{padding:5px 8px;border-bottom:1px solid #30363d;text-align:left}
.ok{color:#3fb950}.warn{color:#d29922}.bad{color:#f85149}.muted{color:#8b949e}
.scroll{max-height:300px;overflow:auto}
</style></head><body><div class="wrap">
<div class="h">🧩 Live Grid Dashboard</div>
<div class="cards" id="cards"></div>
<div class="panel"><h2>网格信号</h2><div class="scroll"><table id="grid_signals"></table></div></div>
<div class="panel"><h2>趋势信号</h2><div class="scroll"><table id="trend_signals"></table></div></div>
<div class="panel"><h2>最近事件</h2><div class="scroll"><table id="events"></table></div></div>
<div class="panel"><h2>应用日志尾部</h2><div class="scroll"><pre id="log" style="font-size:11px"></pre></div></div>
</div>
<script>
const $=id=>document.getElementById(id);
function num(x,d=2){return (x===null||x===undefined||Number.isNaN(Number(x)))?'-':Number(x).toFixed(d)}
function pct(x,d=2){return (x===null||x===undefined||Number.isNaN(Number(x)))?'-':(Number(x)*100).toFixed(d)+'%'}
function reasonText(r){const m={'insufficient_data':'数据不足','missing_indicator':'指标缺失','eth_historical_rank_unavailable':'ETH 历史分位数据不可用','existing_position':'已有仓位','no_margin':'保证金不足'};return m[r]||r||'未知'}
function fmtTime(iso){if(!iso)return '-';try{return new Date(iso).toLocaleString('sv-SE',{timeZone:'Asia/Shanghai',hour12:false}).replace('T',' ')}catch(e){return iso}}
function deployText(v){return v?'<span class="ok">部署</span>':'<span class="muted">不部署</span>'}
function deploymentText(v){if(!v||!v.git_sha)return '-';return `${v.git_sha}${v.git_dirty?'<span class="warn">·dirty</span>':''}<span class="muted"> · ${(v.config_sha256||'').slice(0,8)}</span>`}
function trendText(s){if(s==='long')return '<span class="ok">做多</span>';if(s==='short')return '<span class="bad">做空</span>';return '<span class="muted">观望</span>'}
function gridDetail(c,s){
  if(s.reason)return `原因：${reasonText(s.reason)}`;
  if(c==='BTC')return `波动率(72h)：${pct(s.rng72)}；前周效率比：${num(s.pw_er,3)}；网格宽度：${pct(s.width)}`;
  if(c==='ETH')return `穿越次数分位：${pct(s.n_cross_q)}；通道斜率分位：${pct(s.ch_slope_q)}；10日位置：${pct(s.pos10)}；网格宽度：${pct(s.width)}`;
  if(c==='SOL')return `模型概率：${pct(s.probability)}；阈值：${pct(s.threshold)}`;
  return '暂无';
}
function trendDetail(c,s){
  if(s.reason)return `原因：${reasonText(s.reason)}`;
  return `入场唐奇安：${num(s.entry_donchian)}；退出唐奇安：${num(s.exit_donchian)}；ATR：${num(s.atr)}`;
}
async function load(){const r=await fetch('/api/snapshot');const d=await r.json();
const st=d.state||{};const mon=(st.monitor||{});
const ss=d.state_status||{};const fresh=(ss.status==='OK');
const gridSig=st.grid_signal_cache||{};const trendSig=st.trend_signal_cache||{};
function modeText(){if(st.dry_run===true)return['DRY','warn'];if(st.dry_run===false)return['LIVE','ok'];return['未知','bad'];}
const [mode,modeClass]=modeText();
function ageText(){const a=ss.age_seconds;if(a===null||a===undefined)return '-';return (a<90)?`${Math.round(a)} 秒前`:`${Math.round(a/60)} 分钟前`;}
const cards=[
['模式',mode,fresh?modeClass:'bad'],
['状态',ss.status==='OK'?'正常':(ss.status||'未知'),fresh?'ok':'bad'],
['状态文件',ss.path?ss.path.split(/[\\/]/).pop():'-',fresh?'':'bad'],
['数据新鲜度',fresh?ageText():('STALE/UNKNOWN · '+ageText()),fresh?'ok':'bad'],
['网格腿',fresh?(st.grid_leg?.coin||'无'):'未知',fresh?'':'bad'],
['趋势腿',fresh?(st.trend_leg?.coin||'无'):'未知',fresh?'':'bad'],
['可用保证金',fresh?(mon.available_margin??'-'):'未知',fresh?'':'bad'],
['BTC仓位',fresh?(mon.positions?.BTC?.quantity||0):'未知',fresh?'':'bad'],
['ETH仓位',fresh?(mon.positions?.ETH?.quantity||0):'未知',fresh?'':'bad'],
['SOL仓位',fresh?(mon.positions?.SOL?.quantity||0):'未知',fresh?'':'bad'],
['事件数',d.events.length],
['日志行数',d.log_lines],
['最后评估',fmtTime(st.last_eval_utc)],
['心跳',fmtTime(st.heartbeat_utc)],
['部署版本',deploymentText(st.deployment)],
['安全锁',
  st.account_safety_latched?('已锁：'+(st.account_safety_reason||'')):(fresh?'正常':'未知'),
  st.account_safety_latched?'warn':(fresh?'':'bad')],
];
$('cards').innerHTML=cards.map(([k,v,c])=>`<div class="c"><div class="k">${k}</div><div class="v ${c||''}">${v}</div></div>`).join('');
$('grid_signals').innerHTML='<tr><th>币种</th><th>是否部署</th><th>说明</th></tr>'+['BTC','ETH','SOL'].map(c=>`<tr><td>${c}</td><td>${deployText(gridSig[c]?.deploy)}</td><td>${gridDetail(c,gridSig[c]||{})}</td></tr>`).join('');
$('trend_signals').innerHTML='<tr><th>币种</th><th>方向</th><th>说明</th></tr>'+['BTC','ETH','SOL'].map(c=>`<tr><td>${c}</td><td>${trendText(trendSig[c]?.signal)}</td><td>${trendDetail(c,trendSig[c]||{})}</td></tr>`).join('');
$('events').innerHTML=d.events.length?'<tr><th>时间</th><th>类型</th><th>内容</th></tr>'+d.events.slice().reverse().map(e=>`<tr><td class="muted">${e.ts_utc||''}</td><td>${e.kind||''}</td><td>${JSON.stringify(e).slice(0,180)}</td></tr>`).join(''):'<tr><td class="muted">暂无</td></tr>';
$('log').textContent=d.log_tail||'暂无';
}
setInterval(load,3000);load();
</script></body></html>"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path == "/api/snapshot":
            state, state_status = load_state_with_status(self.server.state_path)
            events = []
            try:
                for line in read_tail_lines(JSONL_PATH, max_lines=200):
                    try:
                        events.append(json.loads(line))
                    except Exception:
                        pass
            except Exception:
                pass
            log_tail = ""
            log_lines = 0
            try:
                lines = read_tail_lines(APP_LOG_PATH, max_lines=200)
                log_tail = "".join(line + "\n" for line in lines)
                log_lines = len(lines)
            except Exception:
                pass
            body = json.dumps(
                {
                    "state": state,
                    "state_status": state_status,
                    "events": events,
                    "log_tail": log_tail,
                    "log_lines": log_lines,
                },
                ensure_ascii=False,
                default=str,
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path in ("/", "/index.html"):
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, fmt, *args):  # noqa: N802
        pass


class Dashboard:
    def __init__(
        self,
        port: int,
        host: str = "0.0.0.0",
        state_path: str | None = None,
    ):
        self.port = port
        self.host = host
        # The engine's *actual* state path: a dry-run engine writes
        # `dry_run_state.json`, and reading `live_state.json` regardless made the
        # page describe a different process than the one running.
        self.state_path = state_path or STATE_PATH
        self._server = None
        self._thread = None

    def start(self):
        if self.port <= 0:
            return
        self._server = ThreadingHTTPServer((self.host, self.port), _Handler)
        self._server.daemon_threads = True
        self._server.state_path = self.state_path
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self):
        if self._server:
            self._server.shutdown()
