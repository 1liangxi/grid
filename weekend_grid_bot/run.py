"""Launcher: allows running from anywhere (no module path issues).

用法（在 weekend_grid_bot 目录内）:
    python run.py --start-now --duration-hours 2
    python run.py --flatten-now
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from weekend_grid_bot.bot import main  # noqa: E402

if __name__ == "__main__":
    main()
