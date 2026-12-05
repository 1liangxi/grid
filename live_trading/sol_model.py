"""SOL live ML model: causal as-of training and current-row prediction."""

from __future__ import annotations

import os
import hashlib
import importlib
import json
import pickle
import sys
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from backtest_calm_ml import FEATURES, build_dataset, overlay, period_cum  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    add_funding_features,
    load_funding_series,
)
from backtest_eth_dvol_features_auc import dvol_features  # noqa: E402
from backtest_final_compare import load_cached  # noqa: E402
from backtest_identifiability_auc import prepare  # noqa: E402
from backtest_taker_features_auc import (  # noqa: E402
    add_rolling_taker_features,
    build_taker_features,
)
from backtest_taker_sol_nested import BASE_FEATURES  # noqa: E402


TAKER_C7 = [
    "buy_share72",
    "net_delta72_share",
    "vol72_sum",
    "imb72_std",
    "ratio72_std",
    "vol24_sum",
    "imb24_std",
]
SOL_EXTRA = ["dvol_ratio", "dvol_spread"]
MODEL_DIR = os.environ.get("LIVE_TRADING_MODEL_DIR", os.path.join(ROOT, "output", "live_models"))
MODEL_PROVENANCE_PATH: str | None = os.environ.get("LIVE_TRADING_MODEL_PROVENANCE")
MODEL_THRESHOLDS = (0.5, 0.6, 0.7)
DEFAULT_VALIDATION_SESSIONS = 80
MIN_TRAINING_SESSIONS = 50
MIN_VALIDATION_SESSIONS = 10
# ``calm`` and strategy return labels look three days forward from session start.
# A row is therefore not legally trainable until that label horizon has closed.
LABEL_HORIZON = pd.Timedelta(days=3)

_TRAINING_FRAME_CACHE: pd.DataFrame | None = None
_MODEL_CACHE: dict[str, dict[str, Any]] = {}
_MODEL_USAGE_TRACE: list[dict[str, Any]] = []
_MODEL_USAGE_SEQUENCE = 0
_MODEL_FILE_HASH_CACHE: dict[str, str] = {}
_SOL_SCHEDULED_DECISION_COUNT: int | None = None


def configure_replay_provenance(
    *,
    model_dir: str | None = None,
    provenance_path: str | None = None,
    dataset_cache_dir: str | None = None,
    market_db_path: str | None = None,
) -> None:
    """Opt-in model cache/trace configuration; default replay behavior is unchanged."""

    global MODEL_DIR, MODEL_PROVENANCE_PATH, _MODEL_USAGE_TRACE
    global _MODEL_USAGE_SEQUENCE, _MODEL_FILE_HASH_CACHE
    global _MODEL_CACHE, _TRAINING_FRAME_CACHE, _SOL_SCHEDULED_DECISION_COUNT
    if model_dir is not None:
        MODEL_DIR = os.path.abspath(model_dir)
    if dataset_cache_dir is not None:
        cache = os.path.abspath(dataset_cache_dir)
        import backtest_calm_ml_funding as funding_module
        import backtest_final_compare as final_compare_module
        import backtest_identifiability_auc as ident_module

        funding_module.CACHE = cache
        final_compare_module.CACHE = cache
        if hasattr(ident_module, "CACHE"):
            ident_module.CACHE = cache
    if market_db_path is not None:
        resolved_db = os.path.abspath(market_db_path)
        if not os.path.isfile(resolved_db):
            raise FileNotFoundError(resolved_db)
        db_modules = [
            importlib.import_module("backtest_calm_ml"),
            importlib.import_module("backtest_calm_ml_funding"),
            importlib.import_module("backtest_eth_dvol_features_auc"),
            importlib.import_module("backtest_taker_features_auc"),
        ]
        for module in db_modules:
            if not hasattr(module, "DB"):
                raise RuntimeError(
                    f"replay data dependency {module.__name__} has no DB attribute"
                )
        for module in db_modules:
            module.DB = resolved_db
    MODEL_PROVENANCE_PATH = provenance_path
    _MODEL_USAGE_TRACE = []
    _MODEL_USAGE_SEQUENCE = 0
    _MODEL_FILE_HASH_CACHE = {}
    _MODEL_CACHE = {}
    _TRAINING_FRAME_CACHE = None
    _SOL_SCHEDULED_DECISION_COUNT = None


def set_scheduled_sol_decision_count(count: int) -> None:
    """Record the scheduler's expected SOL decision count for opt-in audits."""

    global _SOL_SCHEDULED_DECISION_COUNT
    _SOL_SCHEDULED_DECISION_COUNT = int(count)


def _model_logical_path(path: str) -> str:
    try:
        return os.path.relpath(path, MODEL_DIR).replace(os.sep, "/")
    except ValueError:
        return os.path.basename(path)


def _model_file_sha256(path: str) -> str | None:
    if not os.path.exists(path):
        return None
    if path not in _MODEL_FILE_HASH_CACHE:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        _MODEL_FILE_HASH_CACHE[path] = digest.hexdigest()
    return _MODEL_FILE_HASH_CACHE[path]


def _decision_time_text(value: Any) -> str | None:
    if value is None:
        return None
    isoformat = getattr(value, "isoformat", None)
    return isoformat() if callable(isoformat) else str(value)


def _append_trace_record(record: dict[str, Any]) -> int | None:
    global _MODEL_USAGE_SEQUENCE
    if MODEL_PROVENANCE_PATH is None:
        return None
    _MODEL_USAGE_SEQUENCE += 1
    record["sequence"] = _MODEL_USAGE_SEQUENCE
    _MODEL_USAGE_TRACE.append(record)
    return _MODEL_USAGE_SEQUENCE


def _record_invocation(decision_time: Any) -> int | None:
    return _append_trace_record(
        {
            "decision_time": _decision_time_text(decision_time),
            "stage": "invoked",
            "outcome": "invoked",
        }
    )


def _record_failure(
    decision_time: Any,
    failure_stage: str,
    exc: BaseException,
) -> None:
    _append_trace_record(
        {
            "decision_time": _decision_time_text(decision_time),
            "stage": "failed",
            "outcome": "failed",
            "failure_stage": failure_stage,
            "exception_type": type(exc).__name__,
            "reason": f"sol_signal_failed:{type(exc).__name__}",
        }
    )


def _record_model_usage(
    action: str,
    path: str,
    artifact: dict[str, Any],
    decision_time: Any = None,
) -> None:
    """Append deterministic model evidence only when tracing is explicitly enabled."""

    if MODEL_PROVENANCE_PATH is None:
        return
    record: dict[str, Any] = {
        "decision_time": _decision_time_text(
            decision_time if decision_time is not None else artifact.get("as_of")
        ),
        "as_of": artifact.get("as_of"),
        "action": action,
        "stage": action,
        "outcome": action,
        "model_path": _model_logical_path(path),
        "sha256": _model_file_sha256(path),
        "size_bytes": os.path.getsize(path) if os.path.exists(path) else None,
    }
    for key in (
        "train_start",
        "train_end",
        "validation_start",
        "validation_end",
        "threshold",
        "validation_cum",
        "label_horizon_days",
        "validation_sessions",
    ):
        if key in artifact and isinstance(artifact[key], (str, int, float, bool, type(None))):
            record[key] = artifact[key]
    if isinstance(artifact.get("features"), list):
        record["features"] = [str(item) for item in artifact["features"]]
    _append_trace_record(record)


def get_model_usage_trace() -> list[dict[str, Any]]:
    return [dict(item) for item in _MODEL_USAGE_TRACE]


def write_model_usage_trace(path: str | None = None) -> None:
    target = path or MODEL_PROVENANCE_PATH
    if target is None:
        return
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    records = get_model_usage_trace()
    payload = {
        "schema_version": "1.0",
        "tracing_enabled": True,
        "scheduled_decision_count": _SOL_SCHEDULED_DECISION_COUNT,
        "invocation_count": sum(record.get("outcome") == "invoked" for record in records),
        "outcome_counts": {
            outcome: sum(record.get("outcome") == outcome for record in records)
            for outcome in ("invoked", "generated", "loaded", "evaluated", "failed")
        },
        "records": records,
    }
    with open(target, "w", encoding="utf-8", newline="") as handle:
        json.dump(payload, handle, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _as_utc(df: pd.DataFrame, before: Any | None = None) -> pd.DataFrame:
    out = df.copy()
    if "close_time" in out.columns and before is not None:
        out = out[out["close_time"] <= pd.Timestamp(before)]
    out.index = pd.to_datetime(out["ts_utc"], utc=True)
    return out.sort_index()


def _utc_timestamp(value: Any | None) -> pd.Timestamp:
    ts = pd.Timestamp.now(tz="UTC") if value is None else pd.Timestamp(value)
    if ts.tzinfo is None:
        return ts.tz_localize("UTC")
    return ts.tz_convert("UTC")


def _model_cutoff(value: Any | None) -> pd.Timestamp:
    cutoff = _utc_timestamp(value)
    # ``status()`` evaluates signals without a scheduled decision timestamp.
    # Bucket that diagnostic path by UTC day so monitoring cannot retrain a new
    # HistGB model on every refresh.  Real scheduled decisions pass an explicit
    # timestamp and retain exact as-of semantics.
    return cutoff.floor("D") if value is None else cutoff


def _prep_live_taker(h1: pd.DataFrame, before: Any | None = None) -> pd.DataFrame:
    h = _as_utc(h1, before)
    h["sell_volume"] = (h["volume"] - h["taker_buy_volume"]).clip(lower=0.0)
    h["buy_volume"] = h["taker_buy_volume"]
    h["taker_ratio"] = np.where(h["volume"] > 0, h["taker_buy_volume"] / h["volume"], 0.5)
    h["quote_ratio"] = np.where(
        h["quote_volume"] > 0,
        h["taker_buy_quote_volume"] / h["quote_volume"],
        0.5,
    )
    h["imbalance"] = 2.0 * h["taker_ratio"] - 1.0
    h["net_delta"] = h["buy_volume"] - h["sell_volume"]
    h["log_volume"] = np.log1p(h["volume"])
    return h


def _current_taker_row(h1: pd.DataFrame, before: Any | None = None) -> dict[str, float]:
    h = _prep_live_taker(h1, before)
    feats = add_rolling_taker_features(h)
    row = feats.iloc[-1].to_dict()
    return {k: float(v) if pd.notna(v) else np.nan for k, v in row.items() if k in TAKER_C7}


def _funding_features(fund: pd.Series, before: Any | None = None) -> dict[str, float]:
    s = fund.astype(float).sort_index()
    if before is not None:
        cutoff = _utc_timestamp(before)
        idx = pd.to_datetime(s.index, utc=True)
        s = s.loc[idx <= cutoff]
    if s.empty:
        return {k: np.nan for k in (
            "fnd_last", "fnd7_mean", "fnd30_mean", "fnd7_std", "fnd30_std",
            "fnd7_abs", "fnd30_abs", "fnd30_pos", "fnd_cum30",
        )}
    s7 = s.rolling(21, min_periods=3)
    s30 = s.rolling(90, min_periods=5)
    vals: dict[str, float] = {
        "fnd_last": float(s.iloc[-1]),
        "fnd7_mean": float(s7.mean().iloc[-1]),
        "fnd30_mean": float(s30.mean().iloc[-1]),
        "fnd7_std": float(s7.std().iloc[-1]),
        "fnd30_std": float(s30.std().iloc[-1]),
        "fnd7_abs": float(s.abs().rolling(21, min_periods=3).mean().iloc[-1]),
        "fnd30_abs": float(s.abs().rolling(90, min_periods=5).mean().iloc[-1]),
        "fnd30_pos": float((s > 0).astype(float).rolling(90, min_periods=5).mean().iloc[-1]),
        "fnd_cum30": float(s.rolling(90, min_periods=5).sum().iloc[-1]),
    }
    return vals


def _daily_indicators(h1: pd.DataFrame, before: Any | None = None) -> dict[str, float]:
    h = _as_utc(h1, before)
    d = h.resample("1D").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    c = d["close"].astype(float)
    hi = d["high"].astype(float)
    lo = d["low"].astype(float)
    tr = pd.concat([hi - lo, (hi - c.shift(1)).abs(), (lo - c.shift(1)).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False).mean()
    up = hi.diff()
    dn = -lo.diff()
    plus = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=d.index)
    minus = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=d.index)
    dx = 100 * (plus.ewm(alpha=1 / 14, adjust=False).mean()
                - minus.ewm(alpha=1 / 14, adjust=False).mean()).abs() / (
        (plus.ewm(alpha=1 / 14, adjust=False).mean()
         + minus.ewm(alpha=1 / 14, adjust=False).mean()).replace(0, np.nan)
    )
    adx = dx.ewm(alpha=1 / 14, adjust=False).mean()
    lr = np.log(c / c.shift(1))

    def er_window(n: int) -> float:
        if len(c) < n + 1:
            return np.nan
        cl = c.iloc[-(n + 1):].to_numpy()
        diffs = np.abs(np.diff(cl))
        return float(abs(cl[-1] - cl[0]) / diffs.sum()) if diffs.sum() > 0 else 0.0

    hh10 = hi.rolling(10).max().iloc[-1]
    ll10 = lo.rolling(10).min().iloc[-1]
    pos10 = (float(c.iloc[-1]) - ll10) / (hh10 - ll10) if hh10 > ll10 else np.nan
    rng5 = (hi.iloc[-5:].max() - lo.iloc[-5:].min()) / c.iloc[-1] if len(d) >= 5 else np.nan
    rng10 = (hi.iloc[-10:].max() - lo.iloc[-10:].min()) / c.iloc[-1] if len(d) >= 10 else np.nan
    return {
        "atr_c": float(atr.iloc[-1] / c.iloc[-1]),
        "er3": er_window(3),
        "er5": er_window(5),
        "er10": er_window(10),
        "rng5": float(rng5),
        "rng10": float(rng10),
        "adx": float(adx.iloc[-1]),
        "pos10": float(pos10),
        "ret5": abs(float(c.iloc[-1] / c.iloc[-6] - 1)) if len(c) >= 6 else np.nan,
        "ret10": abs(float(c.iloc[-1] / c.iloc[-11] - 1)) if len(c) >= 11 else np.nan,
        "vol20": float(lr.iloc[-20:].std()) if len(lr) >= 20 else np.nan,
    }


def current_sol_feature_row(snap: dict[str, Any], before: Any | None = None) -> dict[str, float]:
    sol_h = _as_utc(snap["SOL"]["klines_1h"], before)
    btc_h = _as_utc(snap["BTC"]["klines_1h"], before)
    btc_d = btc_h.resample("1D").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    ).dropna()
    sol_rng72 = (
        (sol_h["high"].iloc[-72:].max() - sol_h["low"].iloc[-72:].min())
        / sol_h["close"].iloc[-1]
    )
    btc_rng72 = (
        (btc_h["high"].iloc[-72:].max() - btc_h["low"].iloc[-72:].min())
        / btc_h["close"].iloc[-1]
    )
    btc_closes = btc_d["close"].astype(float)
    btc_er5 = (
        abs(btc_closes.iloc[-1] - btc_closes.iloc[-6])
        / np.abs(np.diff(btc_closes.iloc[-6:])).sum()
    )
    row = _daily_indicators(sol_h, before)
    row.update(_funding_features(snap["SOL"]["funding"], before))
    row.update(_current_taker_row(sol_h, before))
    btc_fund = _funding_features(snap["BTC"]["funding"], before)
    row.update(
        {
            "rng72": float(sol_rng72),
            "btc_rng72": float(btc_rng72),
            "btc_er5": float(btc_er5),
            "btc_fnd_last": btc_fund["fnd_last"],
            "btc_fnd7": btc_fund["fnd7_mean"],
            "btc_fnd30": btc_fund["fnd30_mean"],
        }
    )
    dvol_btc = snap["dvol"]["BTC"]
    dvol_eth = snap["dvol"]["ETH"]
    if before is not None:
        cutoff = _utc_timestamp(before)
        btc_idx = pd.to_datetime(dvol_btc.index, utc=True)
        eth_idx = pd.to_datetime(dvol_eth.index, utc=True)
        dvol_btc = dvol_btc.loc[btc_idx <= cutoff]
        dvol_eth = dvol_eth.loc[eth_idx <= cutoff]
    row["dvol_ratio"] = float(dvol_eth.iloc[-1] / dvol_btc.iloc[-1])
    row["dvol_spread"] = float(dvol_eth.iloc[-1] - dvol_btc.iloc[-1])
    return row


def _build_training_frame() -> pd.DataFrame:
    global _TRAINING_FRAME_CACHE
    if _TRAINING_FRAME_CACHE is not None:
        return _TRAINING_FRAME_CACHE.copy()
    btc = _load_cached_compat("BTCUSDT")
    try:
        sol = prepare("SOLUSDT", btc)
    except NotImplementedError:
        sol = add_funding_features(build_dataset("SOLUSDT"), load_funding_series("SOLUSDT"))
        # Keep the same prepare() cross-coin join semantics for the fallback.
        btc_map = {
            s: (r, e, fl, f7, f30)
            for s, r, e, fl, f7, f30 in zip(
                btc["start"],
                btc["rng72"],
                btc["er5"],
                btc["fnd_last"],
                btc["fnd7_mean"],
                btc["fnd30_mean"],
            )
        }
        vals = [btc_map.get(s, (np.nan,) * 5) for s in sol["start"]]
        sol["btc_rng72"] = [v[0] for v in vals]
        sol["btc_er5"] = [v[1] for v in vals]
        sol["btc_fnd_last"] = [v[2] for v in vals]
        sol["btc_fnd7"] = [v[3] for v in vals]
        sol["btc_fnd30"] = [v[4] for v in vals]
    tf = build_taker_features("SOLUSDT", sol)
    dv = dvol_features("SOLUSDT").reset_index(drop=True)
    sol = pd.concat([sol.reset_index(drop=True), tf.reset_index(drop=True), dv], axis=1)
    _TRAINING_FRAME_CACHE = sol.copy()
    return sol


def _split_training_frame(
    df: pd.DataFrame,
    as_of: Any,
    validation_sessions: int = DEFAULT_VALIDATION_SESSIONS,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return causal train/validation rows whose forward labels are known by ``as_of``."""
    if "start" not in df.columns:
        raise ValueError("SOL training frame requires a start timestamp")
    cutoff = _utc_timestamp(as_of)
    starts = pd.to_datetime(df["start"], utc=True)
    known = (starts + LABEL_HORIZON) <= cutoff
    hist = df.loc[known].copy()
    hist["_causal_start"] = starts.loc[known]
    hist = hist.sort_values("_causal_start").reset_index(drop=True)
    if len(hist) < MIN_TRAINING_SESSIONS + MIN_VALIDATION_SESSIONS:
        raise ValueError(
            f"insufficient causal SOL history before {cutoff.isoformat()}: {len(hist)} rows"
        )
    max_valid = len(hist) - MIN_TRAINING_SESSIONS
    valid_n = min(validation_sessions, max_valid)
    valid_n = max(MIN_VALIDATION_SESSIONS, valid_n)
    train_df = hist.iloc[:-valid_n].drop(columns=["_causal_start"])
    valid_df = hist.iloc[-valid_n:].drop(columns=["_causal_start"])
    return train_df, valid_df


def _select_validation_threshold(
    valid_df: pd.DataFrame,
    probabilities: np.ndarray,
) -> tuple[float, float]:
    """Choose the deployment threshold only on held-out historical validation rows."""
    best_thr = MODEL_THRESHOLDS[0]
    best_cum = -10**9
    years = sorted(int(y) for y in valid_df["year"].dropna().unique())
    for thr in MODEL_THRESHOLDS:
        dep = overlay(valid_df, probabilities >= thr)
        cum = float(period_cum(valid_df, dep, years))
        if np.isfinite(cum) and cum > best_cum:
            best_thr = float(thr)
            best_cum = cum
    return best_thr, best_cum


def _model_path(as_of: Any) -> str:
    cutoff = _utc_timestamp(as_of)
    key = cutoff.strftime("%Y%m%dT%H%M%SZ")
    return os.path.join(MODEL_DIR, f"sol_model_{key}.pkl")


def _load_cached_compat(symbol: str) -> pd.DataFrame:
    """Rebuild only an unreadable legacy pandas cache using the same features."""

    try:
        return load_cached(symbol)
    except NotImplementedError:
        return add_funding_features(build_dataset(symbol), load_funding_series(symbol))


def train_sol_model(
    as_of: Any | None = None,
    validation_sessions: int = DEFAULT_VALIDATION_SESSIONS,
) -> dict[str, Any]:
    cutoff = _model_cutoff(as_of)
    os.makedirs(MODEL_DIR, exist_ok=True)
    df = _build_training_frame()
    train_df, valid_df = _split_training_frame(df, cutoff, validation_sessions)
    feats = list(dict.fromkeys(BASE_FEATURES + TAKER_C7 + SOL_EXTRA))
    keep = [c for c in feats if c in train_df.columns and train_df[c].nunique() > 1]
    if not keep:
        raise ValueError("SOL training frame has no usable features")
    medians = train_df[keep].median()
    X_train = train_df[keep].fillna(medians)
    X_valid = valid_df[keep].fillna(medians)
    y_train = train_df["calm"].to_numpy()
    model = HistGradientBoostingClassifier(
        max_iter=300,
        learning_rate=0.05,
        max_depth=4,
        min_samples_leaf=20,
        random_state=0,
    )
    model.fit(X_train, y_train)
    valid_p = model.predict_proba(X_valid)[:, 1]
    threshold, validation_cum = _select_validation_threshold(valid_df, valid_p)
    artifact = {
        "model": model,
        "threshold": threshold,
        "features": keep,
        "medians": medians.to_dict(),
        "as_of": cutoff.isoformat(),
        "label_horizon_days": int(LABEL_HORIZON / pd.Timedelta(days=1)),
        "train_start": pd.to_datetime(train_df["start"], utc=True).min().isoformat(),
        "train_end": pd.to_datetime(train_df["start"], utc=True).max().isoformat(),
        "validation_start": pd.to_datetime(valid_df["start"], utc=True).min().isoformat(),
        "validation_end": pd.to_datetime(valid_df["start"], utc=True).max().isoformat(),
        "validation_sessions": int(len(valid_df)),
        "validation_cum": validation_cum,
    }
    path = _model_path(cutoff)
    with open(path, "wb") as f:
        pickle.dump(artifact, f)
    _MODEL_CACHE[cutoff.isoformat()] = artifact
    _record_model_usage("generated", path, artifact)
    return artifact


def load_sol_model(as_of: Any | None = None) -> dict[str, Any]:
    cutoff = _model_cutoff(as_of)
    key = cutoff.isoformat()
    if key in _MODEL_CACHE:
        return _MODEL_CACHE[key]
    path = _model_path(cutoff)
    if os.path.exists(path):
        with open(path, "rb") as f:
            artifact = pickle.load(f)
        if artifact.get("as_of") == key:
            _MODEL_CACHE[key] = artifact
            _record_model_usage("loaded", path, artifact)
            return artifact
    return train_sol_model(cutoff)


def sol_signal(snap: dict[str, Any]) -> dict[str, Any]:
    decision_time = snap.get("decision_time")
    _record_invocation(decision_time)
    try:
        artifact = load_sol_model(decision_time)
    except Exception as exc:  # noqa: BLE001
        _record_failure(decision_time, "model_load_or_generate", exc)
        return {"deploy": False, "reason": f"sol_signal_failed:{type(exc).__name__}:{exc}"}
    try:
        row = current_sol_feature_row(snap, decision_time)
    except Exception as exc:  # noqa: BLE001
        _record_failure(decision_time, "feature_row", exc)
        return {"deploy": False, "reason": f"sol_signal_failed:{type(exc).__name__}:{exc}"}
    try:
        X = pd.DataFrame([row], columns=artifact["features"]).fillna(
            pd.Series(artifact["medians"])
        )
        p = float(artifact["model"].predict_proba(X)[:, 1][0])
    except Exception as exc:  # noqa: BLE001
        _record_failure(decision_time, "model_evaluation", exc)
        return {"deploy": False, "reason": f"sol_signal_failed:{type(exc).__name__}:{exc}"}
    _record_model_usage("evaluated", _model_path(artifact["as_of"]), artifact, decision_time)
    try:
        threshold = float(artifact["threshold"])
        validation_cum = float(artifact.get("validation_cum", np.nan))
        score_pass = bool(p >= threshold)
        validation_edge_ok = bool(np.isfinite(validation_cum) and validation_cum > 0.0)
        deploy = bool(score_pass and validation_edge_ok)
        rng72 = float(row["rng72"])
        result = {
            "deploy": deploy,
            "probability": round(p, 4),
            "threshold": threshold,
            "rng72": rng72,
            "width": float(np.clip(rng72, 0.02, 0.06)),
            "features": row,
            "model_as_of": artifact["as_of"],
            "model_validation_cum": validation_cum,
            "validation_edge_ok": validation_edge_ok,
        }
        if score_pass and not validation_edge_ok:
            result["reason"] = (
                "negative_validation_edge"
                if np.isfinite(validation_cum) and validation_cum <= 0.0
                else "validation_edge_unavailable"
            )
        return result
    except Exception as exc:  # noqa: BLE001
        _record_failure(decision_time, "decision_outcome", exc)
        return {"deploy": False, "reason": f"sol_signal_failed:{type(exc).__name__}:{exc}"}


if __name__ == "__main__":
    artifact = train_sol_model()
    print(
        "trained SOL model "
        f"as_of={artifact['as_of']} threshold={artifact['threshold']} "
        f"validation_cum={artifact['validation_cum']:+.4f}"
    )
