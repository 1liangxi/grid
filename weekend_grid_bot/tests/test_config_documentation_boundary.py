"""Keep operator-facing examples aligned with the weekend config precedence."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
ENV_EXAMPLE = ROOT / "weekend_grid_bot" / ".env.example"
SETTINGS_EXAMPLE = ROOT / "weekend_grid_bot" / "settings.env.example"
SETTINGS = ROOT / "weekend_grid_bot" / "settings.env"
README = ROOT / "weekend_grid_bot" / "README.md"

STRATEGY_KEYS = (
    "GRID_NOTIONAL=",
    "SESSION_DAYS=",
    "DRY_RUN=",
    "LIVE_CONFIRM=",
)


def test_env_example_is_connection_local_not_strategy_config() -> None:
    env_example = ENV_EXAMPLE.read_text(encoding="utf-8")
    assert "SODEX_PRIVATE_KEY=" in env_example
    assert "SODEX_ACCOUNT_ID=" in env_example
    for key in STRATEGY_KEYS:
        assert key not in env_example, f"{key} belongs in settings.env, not .env.example"


def test_settings_example_contains_strategy_runtime_keys() -> None:
    settings_example = SETTINGS_EXAMPLE.read_text(encoding="utf-8")
    for key in STRATEGY_KEYS:
        assert key in settings_example


def test_readme_documents_authoritative_settings_env_boundary() -> None:
    readme = README.read_text(encoding="utf-8")
    assert "settings.env" in readme
    assert "settings.env` 会覆盖 `.env`" in readme
    assert "不要把密钥或 webhook 凭据写进 `settings.env`" in readme


def test_readme_does_not_present_historical_values_as_current_runtime() -> None:
    readme = README.read_text(encoding="utf-8")
    assert "不代表当前 `settings.env` 的运行参数" in readme
    assert "实际当前值以 `settings.env` 为准" in readme
    assert "±3%/21 层网格" not in readme
    assert "STOP_BUFFER=0.02" not in readme

    # The tracked settings file is the current non-secret runtime source. This
    # test intentionally does not freeze its values; it only proves the README
    # points operators to that source instead of duplicating stale numbers.
    assert SETTINGS.is_file()
