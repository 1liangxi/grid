from __future__ import annotations

from pathlib import Path

from weekend_grid_bot.config import load_config


def test_load_config_reads_grid_data_dir(tmp_path, monkeypatch) -> None:
    runtime_dir = tmp_path / "custom-runtime"
    env_file = tmp_path / "runtime.env"
    env_file.write_text(f"GRID_DATA_DIR={runtime_dir}\n", encoding="utf-8")
    monkeypatch.delenv("GRID_DATA_DIR", raising=False)

    cfg = load_config(env_file)

    assert cfg.data_dir == runtime_dir
    assert isinstance(cfg.data_dir, Path)
