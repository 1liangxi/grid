from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from analysis import review


class ReviewConfigPrecedenceTests(unittest.TestCase):
    def test_settings_overrides_env_for_strategy_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = root / ".env"
            settings = root / "settings.env"
            env.write_text("GRID_NOTIONAL=100\nMAKER_FEE=0.001\n", encoding="utf-8")
            settings.write_text("GRID_NOTIONAL=300\nSTOP_BUFFER=0.02\n", encoding="utf-8")
            with (
                patch.object(review, "ENV_PATH", str(env)),
                patch.object(review, "SETTINGS_PATH", str(settings)),
            ):
                cfg = review._read_bot_cfg()
        self.assertEqual(cfg["GRID_NOTIONAL"], 300.0)
        self.assertEqual(cfg["MAKER_FEE"], 0.001)
        self.assertEqual(cfg["STOP_BUFFER"], 0.02)


if __name__ == "__main__":
    unittest.main()
