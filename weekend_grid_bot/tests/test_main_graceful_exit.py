from __future__ import annotations

import inspect

from weekend_grid_bot import bot


def test_main_does_not_bypass_normal_interpreter_cleanup() -> None:
    source = inspect.getsource(bot.main)
    assert "os._exit" not in source
