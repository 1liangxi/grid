from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from analysis import config_preview


class ConfigWriteSafetyTests(unittest.TestCase):
    def test_write_is_disabled_without_explicit_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            target = Path(tmp) / "settings.env"
            result = config_preview.write_settings(
                {"GRID_LEVELS": 21, config_preview.CONFIG_WRITE_TOKEN_FIELD: "x"},
                str(target),
            )
            self.assertFalse(result["ok"])
            self.assertFalse(target.exists())

    def test_wrong_token_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, {config_preview.CONFIG_WRITE_TOKEN_ENV: "secret"}, clear=True
        ):
            target = Path(tmp) / "settings.env"
            result = config_preview.write_settings(
                {"GRID_LEVELS": 21, config_preview.CONFIG_WRITE_TOKEN_FIELD: "wrong"},
                str(target),
            )
            self.assertFalse(result["ok"])
            self.assertFalse(target.exists())

    def test_unknown_key_and_newline_injection_are_rejected(self) -> None:
        env = {config_preview.CONFIG_WRITE_TOKEN_ENV: "secret"}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            target = Path(tmp) / "settings.env"
            unknown = config_preview.write_settings(
                {"EVIL": "1", config_preview.CONFIG_WRITE_TOKEN_FIELD: "secret"}, str(target)
            )
            self.assertFalse(unknown["ok"])
            injected = config_preview.write_settings(
                {
                    "GRID_SIDE": "long\nLIVE_CONFIRM=YES",
                    config_preview.CONFIG_WRITE_TOKEN_FIELD: "secret",
                },
                str(target),
            )
            self.assertFalse(injected["ok"])
            self.assertFalse(target.exists())

    def test_valid_write_is_atomic_and_preserves_other_lines(self) -> None:
        env = {config_preview.CONFIG_WRITE_TOKEN_ENV: "secret"}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            target = Path(tmp) / "settings.env"
            target.write_text("# keep\nGRID_LEVELS=20\nUNCHANGED=value\n", encoding="utf-8")
            with patch("analysis.config_preview.os.replace", wraps=os.replace) as replace:
                result = config_preview.write_settings(
                    {
                        "GRID_LEVELS": "21",
                        "GRID_SIDE": "neutral",
                        config_preview.CONFIG_WRITE_TOKEN_FIELD: "secret",
                    },
                    str(target),
                )
            self.assertTrue(result["ok"])
            replace.assert_called_once()
            text = target.read_text(encoding="utf-8")
            self.assertIn("# keep", text)
            self.assertIn("GRID_LEVELS=21", text)
            self.assertIn("GRID_SIDE=neutral", text)
            self.assertIn("UNCHANGED=value", text)
            self.assertNotIn(config_preview.CONFIG_WRITE_TOKEN_FIELD, text)

    def test_cross_field_bounds_are_checked(self) -> None:
        env = {config_preview.CONFIG_WRITE_TOKEN_ENV: "secret"}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            result = config_preview.write_settings(
                {
                    "GRID_LOWER": 100,
                    "GRID_UPPER": 90,
                    config_preview.CONFIG_WRITE_TOKEN_FIELD: "secret",
                },
                str(Path(tmp) / "settings.env"),
            )
            self.assertFalse(result["ok"])

    def test_partial_lower_update_is_checked_against_existing_upper(self) -> None:
        env = {config_preview.CONFIG_WRITE_TOKEN_ENV: "secret"}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            target = Path(tmp) / "settings.env"
            original = "GRID_MODE=absolute\nGRID_LOWER=10\nGRID_UPPER=20\n"
            target.write_text(original, encoding="utf-8")
            result = config_preview.write_settings(
                {
                    "GRID_LOWER": 30,
                    config_preview.CONFIG_WRITE_TOKEN_FIELD: "secret",
                },
                str(target),
            )
            self.assertFalse(result["ok"])
            self.assertIn("GRID_LOWER 必须小于 GRID_UPPER", result["error"])
            self.assertEqual(target.read_text(encoding="utf-8"), original)

    def test_partial_upper_update_is_checked_against_existing_lower(self) -> None:
        env = {config_preview.CONFIG_WRITE_TOKEN_ENV: "secret"}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            target = Path(tmp) / "settings.env"
            original = "GRID_MODE=absolute\nGRID_LOWER=10\nGRID_UPPER=20\n"
            target.write_text(original, encoding="utf-8")
            result = config_preview.write_settings(
                {
                    "GRID_UPPER": 5,
                    config_preview.CONFIG_WRITE_TOKEN_FIELD: "secret",
                },
                str(target),
            )
            self.assertFalse(result["ok"])
            self.assertEqual(target.read_text(encoding="utf-8"), original)

    def test_percent_mode_does_not_require_absolute_bounds_relation(self) -> None:
        env = {config_preview.CONFIG_WRITE_TOKEN_ENV: "secret"}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True):
            target = Path(tmp) / "settings.env"
            target.write_text(
                "GRID_MODE=percent\nGRID_LOWER=30\nGRID_UPPER=20\nGRID_RANGE_PCT=0.02\n",
                encoding="utf-8",
            )
            result = config_preview.write_settings(
                {
                    "GRID_RANGE_PCT": 0.03,
                    config_preview.CONFIG_WRITE_TOKEN_FIELD: "secret",
                },
                str(target),
            )
            self.assertTrue(result["ok"])


if __name__ == "__main__":
    unittest.main()
