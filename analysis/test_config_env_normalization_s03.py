from __future__ import annotations

from pathlib import Path

import pytest

from analysis import config_preview


@pytest.mark.parametrize(
    "mode_line",
    [
        'GRID_MODE="absolute"',
        "GRID_MODE='absolute'",
        "GRID_MODE=absolute # ordinary comment",
        "GRID_MODE=ABSOLUTE",
        "GRID_MODE=Absolute",
        "GRID_MODE=aBsOlUtE",
        'GRID_MODE="ABSOLUTE"',
        "GRID_MODE=  AbSoLuTe  # ordinary comment",
    ],
)
def test_partial_bounds_update_uses_runtime_env_normalization(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode_line: str,
) -> None:
    path = tmp_path / "settings.env"
    original = f"{mode_line}\nGRID_LOWER=10\nGRID_UPPER=20\n"
    path.write_text(original, encoding="utf-8")
    monkeypatch.setenv(config_preview.CONFIG_WRITE_TOKEN_ENV, "s03-token")

    result = config_preview.write_settings(
        {
            config_preview.CONFIG_WRITE_TOKEN_FIELD: "s03-token",
            "GRID_LOWER": "30",
        },
        path=str(path),
    )

    assert result["ok"] is False
    assert "GRID_LOWER" in result["error"]
    assert path.read_text(encoding="utf-8") == original


def test_settings_values_match_runtime_comment_quote_and_enum_case_semantics() -> None:
    values = config_preview._settings_values(
        [
            'GRID_MODE="AbSoLuTe" # comment',
            "GRID_SIDE='NeUtRaL' # side",
            "GRID_LOWER='10' # low",
            'GRID_UPPER="20" # high',
        ]
    )
    assert values == {
        "GRID_MODE": "absolute",
        "GRID_SIDE": "neutral",
        "GRID_LOWER": "10",
        "GRID_UPPER": "20",
    }


def test_explicit_enum_update_is_saved_in_runtime_canonical_case(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "settings.env"
    path.write_text("GRID_MODE=percent\nGRID_LOWER=10\nGRID_UPPER=20\n", encoding="utf-8")
    monkeypatch.setenv(config_preview.CONFIG_WRITE_TOKEN_ENV, "s03-token")

    result = config_preview.write_settings(
        {
            config_preview.CONFIG_WRITE_TOKEN_FIELD: "s03-token",
            "GRID_MODE": "  ABSOLUTE  ",
        },
        path=str(path),
    )

    assert result["ok"] is True
    assert "GRID_MODE=absolute\n" in path.read_text(encoding="utf-8")
