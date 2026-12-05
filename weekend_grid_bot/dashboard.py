"""Local web dashboard: live state + event stream + session history.

GET /            -> HTML page (polls /api/snapshot)
GET /api/snapshot -> JSON state
"""

from __future__ import annotations

import copy
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

PAGE = """<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Weekend Grid Dashboard</title>
<style>
  :root { --bg:#0d1117; --panel:#161b22; --line:#30363d; --text:#e6edf3; --muted:#8b949e;
          --green:#3fb950; --red:#f85149; --yellow:#d29922; --blue:#58a6ff; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
         background:var(--bg); color:var(--text); padding:20px; }
  .wrap { max-width:1100px; margin:0 auto; }
  header { display:flex; align-items:center; gap:10px; flex-wrap:wrap; margin-bottom:6px; }
  h1 { font-size:20px; margin:0; }
  .badge { font-size:12px; padding:2px 10px; border-radius:10px; border:1px solid var(--line); }
  .badge.live { color:var(--red); border-color:var(--red); }
  .badge.dry { color:var(--yellow); border-color:var(--yellow); }
  .badge.ok { color:var(--green); border-color:var(--green); }
  .sub { color:var(--muted); font-size:12px; margin-bottom:14px; }
  .cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:10px; margin-bottom:14px; }
  .card { background:var(--panel); border:1px solid var(--line); border-radius:8px; padding:10px 12px; }
  .card .k { color:var(--muted); font-size:11px; }
  .card .v { font-size:17px; font-weight:600; margin-top:3px; word-break:break-all; }
  .pos { color:var(--green); } .neg { color:var(--red); }
  .panel { background:var(--panel); border:1px solid var(--line); border-radius:8px; padding:14px; margin-bottom:14px; }
  .panel h2 { font-size:14px; margin:0 0 10px; color:var(--blue); }
  table { width:100%; border-collapse:collapse; font-size:12px; }
  th,td { text-align:left; padding:5px 8px; border-bottom:1px solid var(--line); }
  th { color:var(--muted); font-weight:500; }
  .ladder td { padding:2px 8px; }
  .bar { display:inline-block; height:10px; border-radius:3px; vertical-align:middle; }
  .b { background:var(--green); } .s { background:var(--red); }
  .midrow td { color:var(--yellow); font-weight:600; }
  .tag { display:inline-block; font-size:11px; padding:1px 7px; border-radius:8px; margin-right:4px; }
  .tag.deploy { background:#1f6feb33; color:var(--blue); }
  .tag.fills { background:#23863633; color:var(--green); }
  .tag.orders { background:#9e6a0333; color:var(--yellow); }
  .tag.stop { background:#da363333; color:var(--red); }
  .tag.session_end { background:#6e40c933; color:#d2a8ff; }
  .tag.skip { background:#6e40c933; color:#d2a8ff; }
  .tag.tick_timeout { background:#da363333; color:var(--red); }
  .muted { color:var(--muted); }
  .scroll { max-height:280px; overflow:auto; }
</style>
</head>
<body><div class="wrap">
  <header>
    <h1>🧩 Weekend Grid</h1>
    <span class="badge" id="venue"></span>
    <span class="badge" id="mode"></span>
    <span class="badge ok" id="phase"></span>
  </header>
  <div class="sub" id="sub"></div>

  <div class="cards" id="cards"></div>

  <div class="panel"><h2>会话信息</h2><table id="sess"></table></div>
  <div class="panel"><h2>挂单档位 <span class="muted">(距最新价的相对位置)</span></h2>
    <div class="scroll"><table class="ladder" id="ladder"></table></div></div>
  <div class="panel"><h2>最近事件 <span class="muted">(重启后保留)</span></h2>
    <div class="scroll"><table id="events"></table></div></div>
  <div class="panel"><h2>历史会话 <span class="muted">(持久化)</span></h2>
    <div class="scroll"><table id="history"></table></div></div>

<script>
const $ = (id) => document.getElementById(id);
const fmt = (x, d=2) => (x==null || isNaN(x)) ? '-' : Number(x).toLocaleString('en-US',{maximumFractionDigits:d});
const time = (s) => s ? new Date(s).toLocaleString('zh-CN',{hour12:false}) : '-';
const esc = (x) => String(x ?? '').replace(/[&<>\"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',"'":'&#39;'}[c]));

function cards(d){
  const items = [
    ['最新价', fmt(d.mid,0)], ['锚点(部署价)', fmt(d.anchor,0)],
    ['网格区间', d.lower!=null ? fmt(d.lower,0)+' ~ '+fmt(d.upper,0) : '-'],
    ['仓位(BTC)', d.position!=null ? fmt(d.position,6) : '0'],
    ['仓位均价', fmt(d.entry_price,0)], ['强平价', fmt(d.liquidation_price,0)],
    ['挂单', d.open_orders+' / '+d.expected_orders],
    ['往返次数', d.completed_rungs], ['网格利润(U)', fmt(d.grid_profit)],
    ['预估手续费(U)', fmt(d.fees_estimate,4)], ['资金费(U)', fmt(d.funding_estimate,4)],
    ['会话盈亏(U,预估)', fmt(d.session_pnl), d.session_pnl>0?'pos':(d.session_pnl<0?'neg':'')],
    ['权益(U)', fmt(d.equity)], ['可用余额(U)', fmt(d.balance)],
  ];
  if(d.weekly && d.weekly.decision){
    items.push(['本周决策', d.weekly.decision]);
    items.push(['rng72 / 上周ER', (d.weekly.rng72!=null?(d.weekly.rng72*100).toFixed(1)+'%':'-')+
      ' / '+(d.weekly.er24!=null?d.weekly.er24.toFixed(3):'-')]);
  }
  $('cards').innerHTML = items.map(([k,v,cls]) =>
    '<div class="card"><div class="k">'+esc(k)+'</div><div class="v '+(cls||'')+'">'+esc(v)+'</div></div>').join('');
}

function sess(d){
  const rows = [
    ['阶段', d.phase], ['会话', d.session_key||'-'],
    ['会话开始', time(d.next_session)], ['会话结束', time(d.session_end)],
    ['止损状态', d.stop_reason||'未触发'], ['最后更新', time(d.updated_at)],
  ];
  if(d.weekly && d.weekly.decision){
    rows.push(['本周(周一评估)', d.weekly.week_start||'-']);
    rows.push(['冷却截止', d.weekly.cooldown_until_ms? time(d.weekly.cooldown_until_ms): '无']);
    rows.push(['止损周收盘', d.weekly.stop_week_close!=null? fmt(d.weekly.stop_week_close,0): '无']);
  }
  $('sess').innerHTML = rows.map(([k,v]) => '<tr><th>'+esc(k)+'</th><td>'+esc(v)+'</td></tr>').join('');
}

function ladder(d){
  const mid = d.mid;
  const rows = d.ladder || [];
  if(!rows.length){ $('ladder').innerHTML='<tr><td class="muted">暂无网格</td></tr>'; return; }
  const maxW = 220;
  let minP = Infinity, maxP = -Infinity;
  rows.forEach(r => { minP = Math.min(minP, r.price); maxP = Math.max(maxP, r.price); });
  const span = (maxP-minP)||1;
  $('ladder').innerHTML = rows.map(r => {
    const fromMid = mid!=null ? (r.price-mid)/span*100 : 0;
    const cls = r.is_mid ? 'midrow' : '';
    const side = r.side=='buy' ? '<span class="tag" style="background:#23863633;color:var(--green)">买</span>'
               : r.side=='sell' ? '<span class="tag" style="background:#da363333;color:var(--red)">卖</span>' : '';
    const bar = '<span class="bar '+(r.side=='buy'?'b':r.side=='sell'?'s':'')+'" style="width:'+Math.max(3,Math.min(maxW,Math.abs(fromMid)*maxW))+'px"></span>';
    return '<tr class="'+cls+'"><td>'+fmt(r.price,0)+'</td><td>'+side+'</td><td>'+bar+'</td>'
      +'<td class="muted">'+(r.is_mid?'← 最新价':'')+'</td></tr>';
  }).join('');
}

function events(d){
  const ev = d.events || [];
  if(!ev.length){ $('events').innerHTML='<tr><td class="muted">暂无事件</td></tr>'; return; }
  const names = {deploy:'部署', fills:'成交', orders:'下单', stop:'止损', session_end:'会话结束', skip:'跳过', tick_timeout:'Tick超时'};
  const eventClass = (kind) => Object.prototype.hasOwnProperty.call(names, kind) ? kind : '';
  $('events').innerHTML = ev.map(e => {
    const label = names[e.kind] || e.kind || '';
    const detail = e.kind=='fills' ? e.count+'笔 @ '+(e.detail||[]).map(x=>x.price).join(',')
      : e.kind=='orders' ? e.count+'笔'
      : e.kind=='deploy' ? '锚点'+fmt(e.anchor,0)+' 区间['+e.lower+','+e.upper+'] 买单'+e.buys
      : e.kind=='session_end' ? '往返'+e.rungs+' 利润'+fmt(e.profit)+' 盈亏'+fmt(e.pnl)
      : e.kind=='skip' ? '上周'+e.prior_pct+'%>'+e.threshold+'%'
      : e.kind=='stop' ? e.reason+' (ok='+e.ok+')'
      : (e.reason||JSON.stringify(e.detail||{}));
    return '<tr><td class="muted">'+esc(time(e.ts))+'</td><td><span class="tag '+eventClass(e.kind)+'">'+esc(label)+'</span></td><td>'+esc(detail)+'</td></tr>';
  }).join('');
}

function history(d){
  const h = d.history || [];
  if(!h.length){ $('history').innerHTML='<tr><td class="muted">暂无历史会话</td></tr>'; return; }
  $('history').innerHTML = '<tr><th>开始</th><th>结束</th><th>往返</th><th>利润U</th><th>手续费U</th><th>资金费U</th><th>盈亏U</th><th>状态</th></tr>'
    + h.slice().reverse().map(r =>
      '<tr><td>'+time(r.start)+'</td><td>'+time(r.end)+'</td><td>'+r.completed_rungs+'</td>'
      +'<td>'+fmt(r.grid_profit)+'</td><td>'+fmt(r.fees_estimate,4)+'</td><td>'+fmt(r.funding_estimate,4)+'</td>'
      +'<td class="'+(r.pnl>0?'pos':r.pnl<0?'neg':'')+'">'+fmt(r.pnl)+'</td>'
      +'<td>'+(r.stopped?'<span class="tag stop">止损</span>':(r.dry_run?'<span class="muted">模拟</span>':'<span class="tag ok">正常</span>'))+'</td></tr>').join('');
}

async function refresh(){
  const d = await (await fetch('/api/snapshot')).json();
  $('venue').textContent = d.symbol;
  $('mode').textContent = d.dry_run ? 'DRY' : 'LIVE';
  $('mode').className = 'badge ' + (d.dry_run ? 'dry' : 'live');
  $('phase').textContent = d.phase;
  $('sub').textContent = '会话 ' + (d.session_key||'-') + ' · 更新于 ' + time(d.updated_at);
  cards(d); sess(d); ladder(d); events(d); history(d);
}
setInterval(refresh, 3000); refresh();
</script>
</div></body></html>"""


class _Handler(BaseHTTPRequestHandler):
    snapshot_provider = staticmethod(lambda: {})

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/api/snapshot"):
            body = json.dumps(self.snapshot_provider(), ensure_ascii=False).encode("utf-8")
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

    def log_message(self, fmt: str, *args) -> None:  # noqa: N802
        pass


class Dashboard:
    def __init__(self, port: int):
        self.port = port
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._snapshot_lock = threading.Lock()
        self.snapshot: dict[str, Any] = {
            "symbol": "BTC-USD",
            "dry_run": True,
            "session_key": "",
            "phase": "idle",
            "mid": None,
            "anchor": None,
            "position": None,
            "entry_price": None,
            "liquidation_price": None,
            "open_orders": 0,
            "expected_orders": 0,
            "completed_rungs": 0,
            "grid_profit": 0.0,
            "fees_estimate": 0.0,
            "funding_estimate": 0.0,
            "session_pnl": None,
            "equity": None,
            "balance": None,
            "lower": None,
            "upper": None,
            "next_session": "",
            "session_end": "",
            "stop_reason": "",
            "ladder": [],
            "events": [],
            "history": [],
            "updated_at": "",
        }

    def update_snapshot(self, values: dict[str, Any]) -> None:
        """Publish a detached snapshot update for concurrent HTTP readers."""
        with self._snapshot_lock:
            self.snapshot.update(copy.deepcopy(values))

    def snapshot_copy(self) -> dict[str, Any]:
        """Return a detached, internally consistent snapshot for one response."""
        with self._snapshot_lock:
            return copy.deepcopy(self.snapshot)

    def start(self) -> None:
        if self.port <= 0:
            return

        def handler_factory():
            class H(_Handler):
                pass

            H.snapshot_provider = staticmethod(self.snapshot_copy)
            return H

        self._server = ThreadingHTTPServer(("127.0.0.1", self.port), handler_factory())
        self._server.daemon_threads = True  # 连接线程不阻塞退出、不堆积
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
