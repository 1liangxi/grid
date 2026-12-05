"""LSTM calm classifier on raw hourly return sequences (ETH/SOL).

DL can learn sequence structure that handcrafted stats may miss.  Small LSTM
(1 layer, hidden 32) + dropout + early stopping, walk-forward blind 2023-2026.
Input: 168h (7d) of 1h log returns before session start.  Label: calm.

Usage:
  python scripts/backtest_lstm.py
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

torch.manual_seed(0)
np.random.seed(0)


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def load_1h(sym: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc", conn, params=(sym,))
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    c = df.set_index("ts_utc")["close"].resample("1h").last().dropna()
    return np.log(c / c.shift(1)).dropna()


class LSTMClf(nn.Module):
    def __init__(self, hidden: int = 32, dropout: float = 0.3):
        super().__init__()
        self.lstm = nn.LSTM(1, hidden, batch_first=True)
        self.drop = nn.Dropout(dropout)
        self.fc = nn.Linear(hidden, 1)

    def forward(self, x):
        out, _ = self.lstm(x)
        return self.fc(self.drop(out[:, -1, :])).squeeze(-1)


def build_seq(df: pd.DataFrame, lr1h: pd.Series, seq_len: int = 168) -> tuple[np.ndarray, np.ndarray]:
    X, y, mask = [], [], []
    for _, r in df.iterrows():
        t = r["start"].tz_convert("UTC")
        w = lr1h[(lr1h.index >= t - timedelta(hours=seq_len)) & (lr1h.index < t)]
        if len(w) >= seq_len:
            X.append(w.tail(seq_len).to_numpy())
            y.append(r["calm"])
            mask.append(True)
        else:
            mask.append(False)
    X = np.array(X, dtype=np.float32)
    y = np.array(y, dtype=np.int64)
    return X, y, np.array(mask)


def main() -> None:
    t0 = time.time()
    for sym in ("ETHUSDT", "SOLUSDT"):
        df = load_cached(sym).sort_values("start").reset_index(drop=True)
        lr1h = load_1h(sym)
        X, y, mask = build_seq(df, lr1h)
        df = df[mask].reset_index(drop=True)
        print(f"{sym}: {len(df)} samples, seq=168h ({time.time()-t0:.0f}s)")

        dep_all = np.zeros(len(df), dtype=bool)
        precs = []
        for ty in TEST_YEARS:
            tr_mask = df["year"] < ty
            te_mask = df["year"] == ty
            Xtr = torch.tensor(X[tr_mask]).unsqueeze(-1)
            ytr = torch.tensor(y[tr_mask])
            Xte = torch.tensor(X[te_mask]).unsqueeze(-1)
            yte = torch.tensor(y[te_mask])
            # class weights (calm 28-30%)
            w1 = (ytr == 0).sum().float() / max((ytr == 1).sum().float(), 1)
            w = torch.tensor([1.0, w1.item()])
            mdl = LSTMClf(hidden=32, dropout=0.3)
            opt = torch.optim.Adam(mdl.parameters(), lr=1e-3, weight_decay=1e-4)
            lossf = nn.BCEWithLogitsLoss(pos_weight=w[1])
            # early stopping on train (small data: fixed 40 epochs)
            mdl.train()
            for ep in range(40):
                opt.zero_grad()
                p = mdl(Xtr)
                loss = lossf(p, ytr.float())
                loss.backward()
                opt.step()
            mdl.eval()
            with torch.no_grad():
                p_te = torch.sigmoid(mdl(Xte)).numpy()
            # threshold 0.5
            deploy = p_te >= 0.5
            pos = np.flatnonzero(te_mask.to_numpy())
            dep_all[pos[deploy]] = True
            precs.append(float(y[te_mask][deploy].mean()) if deploy.any() else np.nan)
        dep = overlay(df, dep_all)
        cum = period_cum(df, dep, TEST_YEARS)
        by = []
        for ty in TEST_YEARS:
            m = (df["year"] == ty).to_numpy() & dep
            r = np.where(m, df["ret"].to_numpy(), 0.0)[m]
            by.append(float((1 + r).prod() - 1) * 100)
        print(f"  LSTM: blind={cum:+7.2f}% n={int(dep.sum())} "
              f"prec={np.nanmean(precs)*100:.0f}% "
              f"2023={by[0]:+.1f}% 2024={by[1]:+.1f}% "
              f"2025={by[2]:+.1f}% 2026={by[3]:+.1f}%", flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
