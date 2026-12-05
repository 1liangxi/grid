import os
import pickle
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
from backtest_identifiability_auc import load_base  # noqa: E402

for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
    df = load_base(sym)
    print(sym, "rows", len(df), "start", df["start"].min(), "end", df["start"].max())
    print(df.groupby(df["start"].dt.year).size())
