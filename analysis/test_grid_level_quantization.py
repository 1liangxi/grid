from __future__ import annotations

import numpy as np
import pytest

from analysis.engine import build_levels
from weekend_grid_bot.grid import build_absolute_grid


def test_analysis_levels_match_runtime_grid_for_integral_tick() -> None:
    actual = build_levels(95_000.0, 105_000.0, 21, tick=1.0)
    expected = np.asarray(
        build_absolute_grid(95_000.0, 105_000.0, 21, tick=1.0).levels,
        dtype=float,
    )

    np.testing.assert_array_equal(actual, expected)


def test_analysis_levels_support_fractional_tick() -> None:
    actual = build_levels(100.0, 101.0, 5, tick=0.25)
    expected = np.asarray(
        build_absolute_grid(100.0, 101.0, 5, tick=0.25).levels,
        dtype=float,
    )

    np.testing.assert_array_equal(actual, expected)
    np.testing.assert_array_equal(actual, np.array([100.0, 100.25, 100.5, 100.75, 101.0]))


def test_analysis_preserves_collapsed_grid_error_message() -> None:
    with pytest.raises(ValueError, match="区间取整后不足 3 层"):
        build_levels(100.0, 100.1, 5, tick=1.0)
