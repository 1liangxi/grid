"""LSTM trained on 1h decision points, evaluated at 3d session starts.

Rich training (51k hourly points) may fix the overfitting of session-level
LSTM (717 samples).  Evaluate at the 717 session starts: precision and
fixed-grid return.

Usage:
  python scripts/backtest_lstm_session_eval.py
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


def build_training(df: pd.DataFrame, h: pd.DataFrame) -> pd.DataFrame:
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
        t += timedelta(hours=1)
    ds = pd.DataFrame(rows)
    rq, eq = ds["amp"].median(), ds["er"].median()
    ds["calm"] = ((ds["amp"] <= rq) & (ds["er"] <= eq)).astype(int)
    ds["year"] = ds["t"].dt.tz_convert("Asia/Shanghai").dt.year
    # semantic features at each decision point
    tmp = pd.DataFrame({"start": ds["t"].dt.tz_convert("Asia/Shanghai")})
    sem = range_semantic_features(tmp, h)
    ds = pd.concat([ds, sem], axis=1)
    return ds


def main() -> None:
    t0 = time.time()
    print(f"device: {DEVICE}")
    sym = "ETHUSDT"
    df = load_cached(sym).sort_values("start").reset_index(drop=True)
    h = load_1h(sym)
    lr = np.log(h["close"] / h["close"].shift(1))
    ds = build_training(df, h)
    print(f"training points: {len(ds)} ({time.time()-t0:.0f}s)")
    X = np.stack(ds["seq"].to_numpy()).astype(np.float32)[:, :, None]
    y = ds["calm"].to_numpy()
    SEM_COLS = ["ch_width", "ch_slope", "ch_pos", "n_cross",
                "n_touch_hi", "n_touch_lo", "mean_dev"]
    sem_all = ds[SEM_COLS].fillna(ds[SEM_COLS].median()).to_numpy(dtype=np.float32)

    # session inputs (168h before each session start)
    sess_X, sess_ok = [], []
    for _, r in df.iterrows():
        t = r["start"].tz_convert("UTC")
        w = lr[(lr.index >= t - timedelta(hours=SEQ)) & (lr.index < t)]
        if len(w) >= SEQ:
            sess_X.append(w.tail(SEQ).to_numpy())
            sess_ok.append(True)
        else:
            sess_ok.append(False)
    df = df[np.array(sess_ok)].reset_index(drop=True)
    sess_X = np.array(sess_X, dtype=np.float32)[:, :, None]
    sess_sem = range_semantic_features(df, h).fillna(0.0).to_numpy(dtype=np.float32)
    print(f"session eval points: {len(df)} ({time.time()-t0:.0f}s)")

    dep_all = np.zeros(len(df), dtype=bool)
    precs = []
    for ty in TEST_YEARS:
        t_fold = time.time()
        tr_mask = ds["year"] < ty
        te_sess = df["year"] == ty
        Xtr = torch.tensor(X[tr_mask.to_numpy()]).to(DEVICE)
        sem_tr = torch.tensor(sem_all[tr_mask.to_numpy()]).to(DEVICE)
        ytr = torch.tensor(y[tr_mask.to_numpy()]).to(DEVICE)
        w1 = (ytr == 0).sum().float() / max((ytr == 1).sum().float(), 1)
        mdl = LSTMClf(hidden=32, dropout=0.3, n_sem=len(SEM_COLS))
        mdl = mdl.to(DEVICE)
        opt = torch.optim.Adam(mdl.parameters(), lr=1e-3, weight_decay=1e-4)
        lossf = nn.BCEWithLogitsLoss(pos_weight=torch.tensor(w1.item()))
        mdl.train()
        dataset = torch.utils.data.TensorDataset(Xtr, sem_tr, ytr)
        loader = torch.utils.data.DataLoader(dataset, batch_size=BATCH, shuffle=True)
        for ep in range(25):
            for xb, sb, yb in loader:
                opt.zero_grad()
                loss = lossf(mdl(xb, sb), yb.float())
                loss.backward()
                opt.step()
        print(f"  fold {ty} trained in {time.time()-t_fold:.0f}s", flush=True)
        mdl.eval()
        with torch.no_grad():
            p_tr = []
            for i in range(0, len(Xtr), BATCH):
                p_tr.append(torch.sigmoid(
                    mdl(Xtr[i:i+BATCH], sem_tr[i:i+BATCH])).cpu().numpy())
            p_tr = np.concatenate(p_tr)
            Xte_t = torch.tensor(sess_X[te_sess.to_numpy()]).to(DEVICE)
            sem_te_t = torch.tensor(sess_sem[te_sess.to_numpy()]).to(DEVICE)
            p_te = []
            for i in range(0, len(Xte_t), BATCH):
                p_te.append(torch.sigmoid(
                    mdl(Xte_t[i:i+BATCH], sem_te_t[i:i+BATCH])).cpu().numpy())
            p_te = np.concatenate(p_te)
        thr = np.quantile(p_tr, 0.60)
        deploy = p_te >= thr
        pos = np.flatnonzero(te_sess.to_numpy())
        dep_all[pos[deploy]] = True
        precs.append(float(df["calm"].to_numpy()[te_sess.to_numpy()][deploy].mean())
                     if deploy.any() else np.nan)
    dep = overlay(df, dep_all)
    cum = period_cum(df, dep, TEST_YEARS)
    by = []
    for ty in TEST_YEARS:
        m = (df["year"] == ty).to_numpy() & dep
        r = np.where(m, df["ret"].to_numpy(), 0.0)[m]
        by.append(float((1 + r).prod() - 1) * 100)
    print(f"LSTM(session eval): blind={cum:+7.2f}% n={int(dep.sum())} "
          f"prec={np.nanmean(precs)*100:.0f}% "
          f"2023={by[0]:+.1f}% 2024={by[1]:+.1f}% "
          f"2025={by[2]:+.1f}% 2026={by[3]:+.1f}%")
    if dep.sum():
        dd = df.loc[dep]
        print(f"  deployed calm_rate={(dd['calm']==1).mean()*100:.0f}% "
              f"calm_avg={dd.loc[dd['calm']==1,'ret'].mean()*100:+.3f}% "
              f"trend_avg={dd.loc[dd['calm']==0,'ret'].mean()*100:+.3f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
