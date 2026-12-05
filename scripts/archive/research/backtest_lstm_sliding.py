"""Sliding-window LSTM calm classifier.

Decision points every 6h (~8600 samples/coin): input = 168h of 1h log returns
before t; label = next 72h is calm (amp <= median & ER <= median).  Walk-forward
blind 2023-2026.  Grid return mapped via the containing 3d session.

Usage:
  python scripts/backtest_lstm_sliding.py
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

from backtest_calm_ml import overlay, period_cum  # noqa: E402
from backtest_calm_ml_funding import TEST_YEARS  # noqa: E402
from backtest_range_features import range_semantic_features  # noqa: E402

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")
torch.manual_seed(0)
np.random.seed(0)
torch.set_num_threads(4)
SEQ = 168
BATCH = 4096


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def load_1h(sym: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc", conn, params=(sym,))
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    h = df.set_index("ts_utc").resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    return h


class LSTMClf(nn.Module):
    def __init__(self, hidden: int = 32, dropout: float = 0.3, n_sem: int = 0):
        super().__init__()
        self.lstm = nn.LSTM(1, hidden, batch_first=True)
        self.drop = nn.Dropout(dropout)
        self.fc = nn.Linear(hidden + n_sem, 1)
        self.n_sem = n_sem

    def forward(self, x, sem=None):
        out, _ = self.lstm(x)
        h = out[:, -1, :]
        if sem is not None:
            h = torch.cat([h, sem], dim=-1)
        return self.fc(self.drop(h)).squeeze(-1)


def build_dataset(df: pd.DataFrame, h: pd.DataFrame, sym: str,
                  step_hours: int = 6) -> pd.DataFrame:
    """Decision points every 6h; label = next-72h calm; session_ret mapping."""
    # session mapping: which 3d session contains each decision point
    starts = df["start"].to_numpy()
    rets = df["ret"].to_numpy()
    cals = df["calm"].to_numpy()

    lr = np.log(h["close"] / h["close"].shift(1))
    rows = []
    t = df["start"].iloc[0].tz_convert("UTC")
    end = df["start"].iloc[-1].tz_convert("UTC") + timedelta(days=3)
    while t < end:
        # future 72h amplitude & ER
        fut = h[(h.index >= t) & (h.index < t + timedelta(hours=72))]
        past = h[(h.index >= t - timedelta(hours=SEQ)) & (h.index < t)]
        if len(fut) >= 40 and len(past) >= SEQ:
            o = fut["close"].iloc[0]
            amp = (fut["high"].max() - fut["low"].min()) / o
            lrf = np.log(fut["close"] / fut["close"].shift(1)).dropna()
            er = float(abs(lrf.sum()) / lrf.abs().sum()) if lrf.abs().sum() > 0 else 0.0
            rows.append({
                "t": t, "amp": amp, "er": er,
                "seq": lr[(lr.index >= t - timedelta(hours=SEQ)) & (lr.index < t)].tail(SEQ).to_numpy(),
            })
        t += timedelta(hours=step_hours)
    ds = pd.DataFrame(rows)
    rq, eq = ds["amp"].median(), ds["er"].median()
    ds["calm"] = ((ds["amp"] <= rq) & (ds["er"] <= eq)).astype(int)
    ds["year"] = ds["t"].dt.tz_convert("Asia/Shanghai").dt.year
    # session mapping
    s_ret, s_idx = [], []
    for tt in ds["t"]:
        tt_cn = tt.tz_convert("Asia/Shanghai")
        # find session whose start <= tt < start+3d
        found = -1
        for j, s in enumerate(starts):
            if s <= tt_cn < s + timedelta(days=3):
                found = j
                break
        s_ret.append(rets[found] if found >= 0 else 0.0)
        s_idx.append(found)
    ds["sess_ret"] = s_ret
    ds["sess_idx"] = s_idx
    tmp = pd.DataFrame({"start": ds["t"].dt.tz_convert("Asia/Shanghai")})
    sem = range_semantic_features(tmp, h)
    ds = pd.concat([ds, sem], axis=1)
    return ds


def main() -> None:
    t0 = time.time()
    sym = "ETHUSDT"
    step = int(os.environ.get("STEP_HOURS", "6"))
    test_year = int(os.environ.get("TEST_YEAR", "0"))
    df = load_cached(sym).sort_values("start").reset_index(drop=True)
    h = load_1h(sym)
    ds = build_dataset(df, h, sym, step_hours=step)
    print(f"{sym}: {len(ds)} decision points, calm rate {ds['calm'].mean()*100:.0f}% "
          f"step={step}h ({time.time()-t0:.0f}s)")

    X = np.stack(ds["seq"].to_numpy()).astype(np.float32)[:, :, None]
    y = ds["calm"].to_numpy()
    SEM_COLS = ["ch_width", "ch_slope", "ch_pos", "n_cross",
                "n_touch_hi", "n_touch_lo", "mean_dev"]
    sem_all = ds[SEM_COLS].fillna(ds[SEM_COLS].median()).to_numpy(dtype=np.float32)
    dep_all = np.zeros(len(df), dtype=bool)
    dep_dec = np.zeros(len(ds), dtype=bool)
    precs = []
    for ty in (TEST_YEARS if test_year == 0 else (test_year,)):
        tr_mask = ds["year"] < ty
        te_mask = ds["year"] == ty
        Xtr = torch.tensor(X[tr_mask]).to(DEVICE)
        sem_tr = torch.tensor(sem_all[tr_mask]).to(DEVICE)
        ytr = torch.tensor(y[tr_mask]).to(DEVICE)
        Xte = torch.tensor(X[te_mask]).to(DEVICE)
        sem_te = torch.tensor(sem_all[te_mask]).to(DEVICE)
        w1 = (ytr == 0).sum().float() / max((ytr == 1).sum().float(), 1)
        mdl = LSTMClf(hidden=32, dropout=0.3, n_sem=len(SEM_COLS))
        mdl = mdl.to(DEVICE)
        opt = torch.optim.Adam(mdl.parameters(), lr=1e-3, weight_decay=1e-4)
        lossf = nn.BCEWithLogitsLoss(pos_weight=torch.tensor(w1.item()))
        mdl.train()
        dataset = torch.utils.data.TensorDataset(Xtr, sem_tr, ytr)
        loader = torch.utils.data.DataLoader(dataset, batch_size=BATCH, shuffle=True)
        for ep in range(30):
            for xb, sb, yb in loader:
                opt.zero_grad()
                loss = lossf(mdl(xb, sb), yb.float())
                loss.backward()
                opt.step()
        mdl.eval()
        with torch.no_grad():
            p_tr = np.concatenate([
                torch.sigmoid(mdl(Xtr[i:i+BATCH], sem_tr[i:i+BATCH])).cpu().numpy()
                for i in range(0, len(Xtr), BATCH)])
            p_te = np.concatenate([
                torch.sigmoid(mdl(Xte[i:i+BATCH], sem_te[i:i+BATCH])).cpu().numpy()
                for i in range(0, len(Xte), BATCH)])
        thr = np.quantile(p_tr, 0.60)  # deploy top-40% calm-likelihood points
        deploy = p_te >= thr
        te_idx = np.flatnonzero(te_mask.to_numpy())
        dep_dec[te_idx] = deploy
        precs.append(float(y[te_mask][deploy].mean()) if deploy.any() else np.nan)
        # map to sessions
        for si in ds.iloc[te_idx[deploy]]["sess_idx"].unique():
            if si >= 0:
                dep_all[si] = True
    dep = overlay(df, dep_all)
    cum = period_cum(df, dep, TEST_YEARS)
    by = []
    for ty in TEST_YEARS:
        m = (df["year"] == ty).to_numpy() & dep
        r = np.where(m, df["ret"].to_numpy(), 0.0)[m]
        by.append(float((1 + r).prod() - 1) * 100)
    print(f"LSTM sliding step={step}h test={test_year or 'all'}: "
          f"blind={cum:+7.2f}% n_sess={int(dep.sum())} "
          f"prec={np.nanmean(precs)*100:.0f}% years={by}", flush=True)
    # deployed detail
    if dep.sum() > 0:
        dep_df = df.loc[dep]
        print(f"  deployed: calm_rate={(dep_df['calm']==1).mean()*100:.0f}% "
              f"calm_avg={dep_df.loc[dep_df['calm']==1,'ret'].mean()*100:+.3f}% "
              f"trend_avg={dep_df.loc[dep_df['calm']==0,'ret'].mean()*100:+.3f}% "
              f"all_avg={dep_df['ret'].mean()*100:+.3f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
