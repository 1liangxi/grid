"""Deep-dive: BTC C45 signal gating ETH weekly grid (the only positive ETH result)."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_detector_replacement_wf import overlay  # noqa: E402
from backtest_fleet_ab import build_our_weeks  # noqa: E402
from backtest_step3_detector import load_btc_1m  # noqa: E402
from regime_research import build_features, load_1m  # noqa: E402

START_2020 = 1_577_836_800_000


def pw_er(d, ws):
    lo = ws - timedelta(days=7)
    sub = d[(d.index.tz_convert("Asia/Shanghai") >= lo) & (d.index.tz_convert("Asia/Shanghai") < ws)]
    if len(sub) < 5:
        return np.nan
    lr_ = sub["lr"]
    return float(abs(lr_.sum()) / lr_.abs().sum()) if lr_.abs().sum() > 0 else 0.0


def main() -> None:
    t0 = time.time()
    tables = {}
    for sym, loader in (("BTCUSDT", load_btc_1m),
                        ("ETHUSDT", lambda: load_1m("ETHUSDT", START_2020))):
        df1m = loader()
        h1 = df1m.set_index("ts_utc").resample("1h").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
        f = build_features(h1)
        d = df1m.set_index("ts_utc").resample("1D").last().dropna()
        d["lr"] = np.log(d["close"] / d["close"].shift(1))
        w = build_our_weeks(df1m, f, rp_fixed=None, n_levels=10, capital=10_000,
                            feature_shift_hours=1)
        w["pw_er"] = [pw_er(d, ws) for ws in w["week_start"]]
        tables[sym] = w.set_index("week_start").sort_index()
        print(f"{sym}: {len(w)} weeks ({time.time()-t0:.0f}s)", flush=True)
    b, e = tables["BTCUSDT"], tables["ETHUSDT"]
    idx = b.index.intersection(e.index)
    b, e = b.loc[idx], e.loc[idx]
    gate = (b["rng72"] >= 0.03) & (b["rng72"] <= 0.06) & (b["pw_er"] < 0.45)
    dep = overlay(b, gate.to_numpy())
    dw = idx[dep]
    sub = e.loc[dw]
    print(f"\nBTC C45 gate on ETH: deployed {len(dw)} weeks")
    print(f"ETH deployed-week ret: avg={sub['ret'].mean()*100:+.3f}% "
          f"win={(sub['ret']>0).mean()*100:.0f}% cum={float((1+sub['ret']).prod()-1)*100:+.2f}%")
    for y in (2023, 2024, 2025, 2026):
        m = (b["year"] == y).to_numpy() & dep
        r = e["ret"].to_numpy()[m]
        print(f"  {y}: n={int(m.sum())} avg={r.mean()*100:+.3f}% "
              f"cum={float((1+r).prod()-1)*100:+.2f}%")
    print("\nworst ETH deployed weeks:")
    print(sub.sort_values("ret").head(8)[["ret", "rng72", "pw_er"]].to_string())
    print("\nETH own B0 deployed weeks (for comparison):")
    eg = (e["rng72"] >= 0.03) & (e["rng72"] <= 0.06) & (e["pw_er"] < 0.45)
    edep = overlay(e, eg.to_numpy())
    print(f"  ETH own B0: n={int(edep.sum())} "
          f"cum={float((1+e.loc[idx[edep],'ret']).prod()-1)*100:+.2f}%")


if __name__ == "__main__":
    main()
