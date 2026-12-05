"""LSTM-driven dynamic grid deployment on ETH.

LSTM predicts P(next-72h calm) at decision points; deploy the grid while
probability >= threshold, close when it drops.  Each continuous deployment
segment runs run_neutral_lockdown on its 1m data.  Walk-forward blind 2023-26.

Usage:
  python scripts/backtest_lstm_dynamic.py
"""

from __future__ import annotations

import os
import pickle
import sqlite3
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd
import torch
import torch.nn as nn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import run_neutral_lockdown, to_arrays  # noqa: E402
from grid_reactive import run_reanchor_grid  # noqa: E402

torch.manual_seed(0)
np.random.seed(0)
torch.set_num_threads(4)
DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")
SEQ = 168
BATCH = 4096
CAP = 10_000.0
NL = 10
LOCK = 6
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
CN_TZ = "Asia/Shanghai"
TEST_YEARS = (2023, 2024, 2025, 2026)


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def load_1m(sym: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc", conn, params=(sym,))
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert(CN_TZ)
    return df.sort_values("ts_utc").reset_index(drop=True)


class LSTMClf(nn.Module):
    def __init__(self, hidden: int = 32, dropout: float = 0.3):
        super().__init__()
        self.lstm = nn.LSTM(1, hidden, batch_first=True)
        self.drop = nn.Dropout(dropout)
        self.fc = nn.Linear(hidden, 1)

    def forward(self, x):
        out, _ = self.lstm(x)
        return self.fc(self.drop(out[:, -1, :])).squeeze(-1)


def build_points(df: pd.DataFrame, h: pd.DataFrame, step_h: int = 6) -> pd.DataFrame:
    lr = np.log(h["close"] / h["close"].shift(1))
    rows = []
    t = df["start"].iloc[0].tz_convert("UTC")
    end = df["start"].iloc[-1].tz_convert("UTC") + timedelta(days=3)
    while t < end:
        fut = h[(h.index >= t) & (h.index < t + timedelta(hours=72))]
        past = lr[(lr.index >= t - timedelta(hours=SEQ)) & (lr.index < t)]
        if len(fut) >= 40 and len(past) >= SEQ:
            o = fut["close"].iloc[0]
            amp = (fut["high"].max() - fut["low"].min()) / o
            lrf = np.log(fut["close"] / fut["close"].shift(1)).dropna()
            er = float(abs(lrf.sum()) / lrf.abs().sum()) if lrf.abs().sum() > 0 else 0.0
            rows.append({"t": t, "amp": amp, "er": er,
                         "seq": past.tail(SEQ).to_numpy()})
        t += timedelta(hours=step_h)
    ds = pd.DataFrame(rows)
    rq, eq = ds["amp"].median(), ds["er"].median()
    ds["calm"] = ((ds["amp"] <= rq) & (ds["er"] <= eq)).astype(int)
    ds["year"] = ds["t"].dt.tz_convert(CN_TZ).dt.year
    return ds


def main() -> None:
    t0 = time.time()
    sym = "ETHUSDT"
    step = int(os.environ.get("STEP_HOURS", "6"))
    df = load_cached(sym).sort_values("start").reset_index(drop=True)
    h = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc", sqlite3.connect(os.path.join(ROOT, "data", "market.db")),
        params=(sym,))
    h["ts_utc"] = pd.to_datetime(h["ts_utc"], unit="ms", utc=True)
    h1 = h.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    ds = build_points(df, h1, step)
    print(f"{sym}: {len(ds)} points step={step}h ({time.time()-t0:.0f}s)")
    X = np.stack(ds["seq"].to_numpy()).astype(np.float32)[:, :, None]
    y = ds["calm"].to_numpy()

    df1m = load_1m(sym)
    min_hold_h = int(os.environ.get("MIN_HOLD", "24"))
    total_ret, segs = 1.0, 0
    for ty in TEST_YEARS:
        tr_mask = ds["year"] < ty
        te_mask = ds["year"] == ty
        Xtr = torch.tensor(X[tr_mask]).to(DEVICE)
        ytr = torch.tensor(y[tr_mask]).to(DEVICE)
        w1 = (ytr == 0).sum().float() / max((ytr == 1).sum().float(), 1)
        mdl = LSTMClf(hidden=32, dropout=0.3).to(DEVICE)
        opt = torch.optim.Adam(mdl.parameters(), lr=1e-3, weight_decay=1e-4)
        lossf = nn.BCEWithLogitsLoss(pos_weight=torch.tensor(w1.item()))
        dataset = torch.utils.data.TensorDataset(Xtr, ytr)
        loader = torch.utils.data.DataLoader(dataset, batch_size=BATCH, shuffle=True)
        mdl.train()
        for ep in range(30):
            for xb, yb in loader:
                opt.zero_grad()
                loss = lossf(mdl(xb), yb.float())
                loss.backward()
                opt.step()
        mdl.eval()
        with torch.no_grad():
            p_tr = np.concatenate([torch.sigmoid(mdl(Xtr[i:i+BATCH])).cpu().numpy()
                                   for i in range(0, len(Xtr), BATCH)])
            Xte = torch.tensor(X[te_mask]).to(DEVICE)
            p_te = np.concatenate([torch.sigmoid(mdl(Xte[i:i+BATCH])).cpu().numpy()
                                   for i in range(0, len(Xte), BATCH)])
        thr = np.quantile(p_tr, float(os.environ.get("PCT", "0.60")))
        te_idx = np.flatnonzero(te_mask.to_numpy())
        dep = p_te >= thr
        # extract deployment segments
        times = ds["t"].to_numpy()[te_idx]
        in_grid = False
        seg_start = None
        year_ret = 1.0
        for i in range(len(times)):
            t_now = pd.Timestamp(times[i]).tz_convert(CN_TZ)
            if dep[i] and not in_grid:
                in_grid = True
                seg_start = t_now
                seg_enter_i = i
            elif not dep[i] and in_grid:
                held_h = (t_now - seg_start).total_seconds() / 3600
                if held_h >= min_hold_h:
                    r = _run_segment(df1m, seg_start, t_now)
                    year_ret *= (1 + r)
                    in_grid = False
                    segs += 1
        if in_grid:
            end_t = pd.Timestamp(times[-1]).tz_convert(CN_TZ) + timedelta(hours=step)
            if (end_t - seg_start).total_seconds() / 3600 >= min_hold_h:
                r = _run_segment(df1m, seg_start, end_t)
                year_ret *= (1 + r)
                segs += 1
        total_ret *= year_ret
        print(f"  {ty}: seg_ret={(year_ret-1)*100:+7.2f}%", flush=True)
    print(f"\nLSTM dynamic (step={step}h, hold>={min_hold_h}h, pct={os.environ.get('PCT','0.60')}): "
          f"blind={(total_ret-1)*100:+7.2f}% segs={segs}")
    print(f"done in {time.time()-t0:.0f}s")


def _run_segment(df1m: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> float:
    sub = df1m[(df1m["ts_cn"] >= start) & (df1m["ts_cn"] < end)]
    if len(sub) < 100:
        return 0.0
    rp = 0.04
    re_pct = float(os.environ.get("REANCHOR", "0.02"))
    res = run_reanchor_grid(to_arrays(sub), CAP, NL, rp, MAKER_FEE, TAKER_FEE,
                            FUNDING, skip_band=0.25, funding_mode="both_pay",
                            reanchor_pct=re_pct, lock_levels=LOCK)
    return res["net_pnl_pct"] / 100.0


if __name__ == "__main__":
    main()
