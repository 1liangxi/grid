from __future__ import annotations

from unittest.mock import patch

import pandas as pd

from live_trading import signals


def _write_history(root, rows: list[dict]) -> None:
    out = root / "output"
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out / "eth_semantic_history.csv", index=False)


def test_timestamped_history_skips_base_loader_and_reuses_cached_csv(tmp_path) -> None:
    _write_history(
        tmp_path,
        [
            {"start": "2026-01-01T00:00:00Z", "n_cross": 1.0, "ch_slope": 0.1},
            {"start": "2026-01-04T00:00:00Z", "n_cross": 2.0, "ch_slope": 0.2},
        ],
    )
    signals._read_eth_semantic_history_csv.cache_clear()
    original_read_csv = pd.read_csv

    with (
        patch.object(signals, "ROOT", str(tmp_path)),
        patch.object(signals, "load_cached", side_effect=AssertionError("base loader should not run")),
        patch.object(signals.pd, "read_csv", wraps=original_read_csv) as read_csv,
    ):
        first = signals._load_eth_semantic_history()
        second = signals._load_eth_semantic_history()

    assert read_csv.call_count == 1
    assert list(first["n_cross"]) == [1.0, 2.0]
    assert list(second["n_cross"]) == [1.0, 2.0]
    assert isinstance(first["start"].dtype, pd.DatetimeTZDtype)
    assert str(first["start"].dtype.tz) == "UTC"


def test_timestamped_history_cache_invalidates_when_file_changes(tmp_path) -> None:
    path = tmp_path / "output" / "eth_semantic_history.csv"
    _write_history(
        tmp_path,
        [{"start": "2026-01-01T00:00:00Z", "n_cross": 1.0, "ch_slope": 0.1}],
    )
    signals._read_eth_semantic_history_csv.cache_clear()

    with patch.object(signals, "ROOT", str(tmp_path)):
        first = signals._load_eth_semantic_history()
        path.write_text(
            "start,n_cross,ch_slope\n"
            "2026-01-01T00:00:00Z,1.0,0.1\n"
            "2026-01-04T00:00:00Z,2.0,0.2\n",
            encoding="utf-8",
        )
        second = signals._load_eth_semantic_history()

    assert len(first) == 1
    assert len(second) == 2


def test_legacy_history_without_start_keeps_safe_row_alignment(tmp_path) -> None:
    _write_history(
        tmp_path,
        [
            {"n_cross": 1.0, "ch_slope": 0.1},
            {"n_cross": 2.0, "ch_slope": 0.2},
        ],
    )
    signals._read_eth_semantic_history_csv.cache_clear()
    base = pd.DataFrame(
        {
            "start": pd.to_datetime(
                ["2026-01-01T00:00:00Z", "2026-01-04T00:00:00Z"], utc=True
            )
        }
    )

    with (
        patch.object(signals, "ROOT", str(tmp_path)),
        patch.object(signals, "load_cached", return_value=base) as load_cached,
    ):
        result = signals._load_eth_semantic_history()

    load_cached.assert_called_once_with("ETHUSDT")
    assert list(result["n_cross"]) == [1.0, 2.0]
    assert list(result["start"]) == list(base["start"])
