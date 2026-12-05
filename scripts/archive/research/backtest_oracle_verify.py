"""Re-verify the oracle (ex-post calm) returns from scratch.

The numbers quoted earlier (+222% BTC weekly, +610% BTC 3d, +474%/+1919% ETH,
+1605%/+15045% SOL) came from handover notes.  Recompute every definition:
  3d: deploy all sessions whose EX-POST range/ER are below median (calm label)
      and variants with absolute range/ER thresholds
Weekly: deploy all weeks whose ex-post weekly range is in bands
Also report session/round-trip economics so the number is sanity-checked.
"""

from __future__ import annotations

import os
import pickle
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def compound(r: pd.Series) -> float:
    return float((1 + r).prod() - 1) * 100 if len(r) else 0.0


def main() -> None:
    t0 = time.time()
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        df = load_cached(sym)
        print(f"\n=== {sym} (3-day sessions, n={len(df)}) ===")
        rq, eq = df["sess_rng"].median(), df["sess_er"].median()
        # oracle definitions
        calm_rel = (df["sess_rng"] <= rq) & (df["sess_er"] <= eq)
        calm_abs = (df["sess_rng"] <= 0.08) & (df["sess_er"] <= 0.5)
        calm_abs2 = (df["sess_rng"] <= 0.06) & (df["sess_er"] <= 0.45)
        all_sess = pd.Series(True, index=df.index)
        for label, mask in (("all sessions", all_sess),
                            ("calm(rel median)", calm_rel),
                            ("calm(abs rng<=8% ER<0.5)", calm_abs),
                            ("calm(abs rng<=6% ER<0.45)", calm_abs2)):
            r = df.loc[mask, "ret"]
            n = int(mask.sum())
            cum = compound(r)
            avg = float(r.mean() * 100) if len(r) else 0.0
            win = float((r > 0).mean() * 100) if len(r) else 0.0
            print(f"  {label:26s}: n={n:4d} cum={cum:+9.2f}% avg={avg:+.3f}% win={win:.0f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
