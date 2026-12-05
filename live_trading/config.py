"""Load the frozen live_config.json and SODEX credentials."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from weekend_grid_bot.config import load_config as load_sodex_config


ROOT = Path(__file__).resolve().parents[1]


@dataclass
class LiveConfig:
    raw: dict
    # Kept so the running process can record *which* configuration file it
    # loaded (by name and digest) without ever logging its contents.
    path: Path | None = None

    @classmethod
    def load(cls, path: str | os.PathLike[str] | None = None) -> "LiveConfig":
        config_path = Path(path) if path is not None else ROOT / "live_config.json"
        with config_path.open("r", encoding="utf-8") as f:
            raw = json.load(f)
        return cls(raw, config_path)

    @property
    def exchange(self) -> str:
        return self.raw["exchange"]

    @property
    def leverage(self) -> int:
        return int(self.raw["leverage"])

    @property
    def symbols(self) -> dict:
        return self.raw["symbols"]

    def sodex_cfg(self, symbol: str):
        cfg = load_sodex_config()
        cfg.symbol = self.symbols[symbol]["sodex_symbol"]
        cfg.margin_mode = 1 if self.raw.get("margin_mode") == "isolated" else 2
        cfg.leverage = self.leverage
        return cfg

    @property
    def capital_total_usd(self) -> float | None:
        return self.raw.get("capital", {}).get("initial_total_usd")

    @property
    def dry_run(self) -> bool:
        return bool(self.raw.get("runtime", {}).get("dry_run", True))
