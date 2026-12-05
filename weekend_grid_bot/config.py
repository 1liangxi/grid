"""Configuration loading for the weekend grid bot.

Values come from environment / `.env` file. All defaults match the validated
backtest parameters (see WEEKEND_GRID_REPORT.md).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit


SETTINGS_ENV_NAME = "settings.env"
DEFAULT_DATA_DIR = Path(__file__).resolve().parent / "data"

_SETTINGS_SECRET_KEYS = frozenset(
    {
        "API_KEY",
        "API_SECRET",
        "ACCESS_TOKEN",
        "AUTH_TOKEN",
        "BEARER_TOKEN",
        "PASSWORD",
        "PROXY_PASSWORD",
        "SODEX_API_KEY",
        "SODEX_API_SECRET",
        "SODEX_ACCESS_TOKEN",
        "SODEX_PRIVATE_KEY",
        "WECHAT_WEBHOOK",
    }
)
_SETTINGS_SECRET_SUFFIXES = (
    "_PRIVATE_KEY",
    "_API_KEY",
    "_TOKEN",
    "_PASSWORD",
    "_SECRET",
    "_WEBHOOK",
)
_URL_CREDENTIAL_QUERY_KEYS = frozenset(
    {
        "access_token",
        "api_key",
        "api_secret",
        "auth",
        "password",
        "secret",
        "signature",
        "token",
    }
)


def _has_embedded_url_credentials(value: str) -> bool:
    try:
        parsed = urlsplit(value)
    except ValueError:
        return False
    if parsed.username is not None or parsed.password is not None:
        return True
    return any(
        key.casefold() in _URL_CREDENTIAL_QUERY_KEYS
        for key, _item in parse_qsl(parsed.query, keep_blank_values=True)
    )


def _is_forbidden_settings_assignment(key: str, value: str) -> bool:
    normalized = key.strip().upper().replace("-", "_")
    if normalized in _SETTINGS_SECRET_KEYS or normalized.endswith(_SETTINGS_SECRET_SUFFIXES):
        return True
    if normalized.endswith(("_URL", "_URI")) or normalized in {"URL", "URI"}:
        if _has_embedded_url_credentials(value):
            return True
    value_folded = value.casefold()
    return (
        "-----begin" in value_folded and "private key-----" in value_folded
    ) or value_folded.startswith(("bearer ", "basic "))


def _load_dotenv(
    path: Path | None = None,
    override: bool = False,
    reject_secrets: bool = False,
) -> None:
    """Load an env-style file manually (python-dotenv optional dependency).

    override=True makes the file's values win over already-set environment
    variables (used for settings.env, which is authoritative for settings).
    When reject_secrets=True, secret-bearing assignments fail closed before
    they can overwrite the environment.
    """
    env_path = path or Path(__file__).resolve().parent / ".env"
    if not env_path.exists():
        return
    assignments = []
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if " #" in value:
            value = value.split(" #", 1)[0].strip()
        value = value.strip().strip('"').strip("'")
        assignments.append((key, value))
        if reject_secrets and _is_forbidden_settings_assignment(key, value):
            raise ValueError(f"{key} is not allowed in settings.env; use .env")

    for key, value in assignments:
        if key and (override or key not in os.environ):
            os.environ[key] = value


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _env_path(name: str, default: Path) -> Path:
    raw = os.environ.get(name, "").strip()
    return Path(raw).expanduser() if raw else default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


def _env_list_int(name: str, default: list[int]) -> list[int]:
    raw = os.environ.get(name)
    if not raw:
        return list(default)
    out = []
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            out.append(int(part))
    return out or list(default)


@dataclass
class Config:
    # SODEX connection
    base_url: str = "https://mainnet-gw.sodex.dev/api/v1/perps"
    account_id: int = 0
    private_key: str = ""
    user_address: str = ""
    api_key_header: str = "default"
    symbol: str = "BTC-USD"
    chain_id: int = 286623
    proxy_url: str = ""
    request_timeout: float = 15.0

    # Trading
    leverage: int = 3
    margin_mode: int = 1  # 1=isolated, 2=cross
    grid_mode: str = "percent"  # "percent" (anchor ± range_pct) | "absolute" (explicit band)
    grid_side: str = "long"  # "long" (buys only) | "neutral" (one-way dual: buys below + sells above)
    grid_notional: float = 300.0
    range_pct: float = 0.03
    grid_levels: int = 21
    grid_lower: float = 0.0
    grid_upper: float = 0.0
    fill_missing: bool = False  # absolute mode: consolidate above-price lower-half layers into one maker buy
    fill_offset: float = 10.0  # trigger price = deploy price - offset (USD)
    skip_band: float = 0.25
    maker_fee: float = 0.0001
    taker_fee: float = 0.0004

    # Range-weekly strategy (GRID_MODE=range_weekly)
    range_width_min: float = 0.02
    range_width_max: float = 0.06
    detector_rng72_lo: float = 0.03
    detector_rng72_hi: float = 0.06
    detector_pw_er_thr: float = 0.45  # 上周 7 日效率比阈值（采样无关）
    detector_er24_thr: float = 0.30  # 旧单点 ER24 阈值（已弃用，保留兼容）
    stop_cooldown_weeks: int = 1
    stop_dist_recover: float = 0.05
    weekly_eval_day: int = 0  # Monday
    weekly_eval_hour: int = 0

    # Risk
    stop_buffer: float = 0.02
    lock_levels: int = 6  # 装死模式：单方向净持仓达到该层数后冻结该方向新开仓
    skip_weekly_gain_pct: float = 7.0
    min_margin_factor: float = 1.1  # 最坏占用之上的安全缓冲
    margin_reserve_levels: int = 2  # 运行时预留的层数保证金，避免新单被交易所静默拒绝
    retry_gap_ms: int = 60_000  # 丢单重试最小间隔
    lost_confirm_ticks: int = 3  # 订单消失后连续 N 个 tick 仍无成交/仓位未变，才确认为丢单

    # Session (Asia/Shanghai)
    session_days: list[int] = field(default_factory=lambda: [5, 6])
    session_start_hour: int = 0
    session_end_hour: int = 0
    session_span_days: int = 2
    start_now: bool = False
    session_duration_hours: float = 0.0
    fresh_start: bool = False
    flatten_on_exit: bool = False

    # Runtime
    dry_run: bool = True
    live_confirm: bool = False
    tick_ms: int = 15_000
    dashboard_port: int = 8088
    data_dir: Path = field(default_factory=lambda: DEFAULT_DATA_DIR)
    wechat_webhook: str = ""

    def validate(self) -> list[str]:
        errors = []
        if not self.private_key:
            errors.append("SODEX_PRIVATE_KEY 未设置")
        if not self.account_id:
            errors.append("SODEX_ACCOUNT_ID 未设置")
        if self.leverage < 1:
            errors.append("GRID_LEVERAGE 必须 >= 1")
        if not (0.005 <= self.range_pct <= 0.1):
            errors.append("GRID_RANGE_PCT 超出合理范围 (0.5%~10%)")
        if self.grid_levels < 3:
            errors.append("GRID_LEVELS 必须 >= 3")
        if self.stop_buffer <= 0:
            errors.append("STOP_BUFFER 必须 > 0")
        if not self.session_days:
            errors.append("SESSION_DAYS 为空")
        if self.grid_mode == "absolute":
            if not (self.grid_lower < self.grid_upper):
                errors.append("GRID_MODE=absolute 需要 GRID_LOWER < GRID_UPPER")
            elif self.grid_levels >= 3:
                spacing_pct = (
                    (self.grid_upper - self.grid_lower) / self.grid_lower / (self.grid_levels - 1)
                ) * 100
                if spacing_pct <= 2 * self.maker_fee * 100:
                    errors.append(
                        f"格距 {spacing_pct:.3f}% 不高于双边手续费 {2 * self.maker_fee * 100:.3f}%"
                    )
        elif self.grid_mode == "percent":
            spacing_pct = (2 * self.range_pct / (self.grid_levels - 1)) * 100
            if spacing_pct <= 2 * self.maker_fee * 100:
                errors.append(
                    f"格距 {spacing_pct:.3f}% 不高于双边手续费 {2 * self.maker_fee * 100:.3f}%"
                )
        if self.grid_mode not in ("percent", "absolute", "range_weekly"):
            errors.append("GRID_MODE 必须是 percent / absolute / range_weekly")
        if self.grid_mode == "range_weekly":
            if self.grid_levels < 3:
                errors.append("GRID_LEVELS 必须 >= 3")
            if not (0.01 <= self.range_width_min < self.range_width_max <= 0.12):
                errors.append("RANGE_WIDTH_MIN/MAX 范围不合理")
            if not (0.01 <= self.detector_rng72_lo < self.detector_rng72_hi <= 0.15):
                errors.append("DETECTOR_RNG72_LO/HI 范围不合理")
            if not (0.0 < self.detector_pw_er_thr <= 1.0):
                errors.append("DETECTOR_PW_ER_THR 必须在 (0,1]")
            if self.stop_cooldown_weeks < 0:
                errors.append("STOP_COOLDOWN_WEEKS 不能为负")
            if not (0.0 < self.stop_dist_recover <= 0.2):
                errors.append("STOP_DIST_RECOVER 必须在 (0,0.2]")
        if self.grid_side not in ("long", "neutral"):
            errors.append("GRID_SIDE 必须是 long 或 neutral")
        if self.fill_missing and (self.grid_mode != "absolute" or self.grid_side != "long"):
            errors.append("GRID_FILL_MISSING=1 仅支持 GRID_MODE=absolute 且 GRID_SIDE=long")
        return errors


def load_config(env_path: Path | None = None) -> Config:
    _load_dotenv(env_path)
    if env_path is None:
        # settings.env is authoritative for strategy settings; secrets stay in .env.
        _load_dotenv(
            Path(__file__).resolve().parent / SETTINGS_ENV_NAME,
            override=True,
            reject_secrets=True,
        )
    cfg = Config(
        base_url=os.environ.get("SODEX_BASE_URL", Config.base_url),
        account_id=_env_int("SODEX_ACCOUNT_ID", 0),
        private_key=os.environ.get("SODEX_PRIVATE_KEY", "").strip(),
        user_address=os.environ.get("SODEX_USER_ADDRESS", "").strip(),
        api_key_header=os.environ.get("SODEX_API_KEY_HEADER", "default").strip(),
        symbol=os.environ.get("SODEX_SYMBOL", "BTC-USD").strip().upper(),
        chain_id=_env_int("CHAIN_ID", 286623),
        proxy_url=os.environ.get("SODEX_PROXY_URL", "").strip(),
        leverage=_env_int("GRID_LEVERAGE", 3),
        margin_mode=_env_int("GRID_MARGIN_MODE", 1),
        grid_mode=os.environ.get("GRID_MODE", "percent").strip().lower(),
        grid_side=os.environ.get("GRID_SIDE", "long").strip().lower(),
        grid_notional=_env_float("GRID_NOTIONAL", 300.0),
        range_pct=_env_float("GRID_RANGE_PCT", 0.03),
        grid_levels=_env_int("GRID_LEVELS", 21),
        grid_lower=_env_float("GRID_LOWER", 0.0),
        grid_upper=_env_float("GRID_UPPER", 0.0),
        fill_missing=_env_bool("GRID_FILL_MISSING", False),
        fill_offset=_env_float("GRID_FILL_OFFSET", 10.0),
        skip_band=_env_float("GRID_SKIP_BAND", 0.25),
        maker_fee=_env_float("MAKER_FEE", 0.0001),
        taker_fee=_env_float("TAKER_FEE", 0.0004),
        range_width_min=_env_float("RANGE_WIDTH_MIN", 0.02),
        range_width_max=_env_float("RANGE_WIDTH_MAX", 0.06),
        detector_rng72_lo=_env_float("DETECTOR_RNG72_LO", 0.03),
        detector_rng72_hi=_env_float("DETECTOR_RNG72_HI", 0.06),
        detector_pw_er_thr=_env_float("DETECTOR_PW_ER_THR", 0.45),
        detector_er24_thr=_env_float("DETECTOR_ER24_THR", 0.30),
        stop_cooldown_weeks=max(0, _env_int("STOP_COOLDOWN_WEEKS", 1)),
        stop_dist_recover=_env_float("STOP_DIST_RECOVER", 0.05),
        weekly_eval_day=max(0, _env_int("WEEKLY_EVAL_DAY", 0)),
        weekly_eval_hour=max(0, _env_int("WEEKLY_EVAL_HOUR", 0)),
        stop_buffer=_env_float("STOP_BUFFER", 0.02),
        lock_levels=max(1, _env_int("GRID_LOCK_LEVELS", 6)),
        skip_weekly_gain_pct=_env_float("SKIP_WEEKLY_GAIN_PCT", 7.0),
        min_margin_factor=_env_float("MIN_MARGIN_FACTOR", 1.1),
        margin_reserve_levels=max(0, _env_int("MARGIN_RESERVE_LEVELS", 2)),
        retry_gap_ms=max(10_000, _env_int("RETRY_GAP_MS", 60_000)),
        lost_confirm_ticks=max(2, _env_int("LOST_CONFIRM_TICKS", 3)),
        session_days=_env_list_int("SESSION_DAYS", [5, 6]),
        session_start_hour=_env_int("SESSION_START_HOUR", 0),
        session_end_hour=_env_int("SESSION_END_HOUR", 0),
        session_span_days=max(1, _env_int("SESSION_SPAN_DAYS", 2)),
        start_now=_env_bool("START_NOW", False),
        session_duration_hours=_env_float("SESSION_DURATION_HOURS", 0.0),
        fresh_start=_env_bool("FRESH_START", False),
        flatten_on_exit=_env_bool("EXIT_FLATTEN", False),
        dry_run=_env_bool("DRY_RUN", True),
        live_confirm=_env_bool("LIVE_CONFIRM", False),
        tick_ms=max(1000, _env_int("TICK_MS", 15_000)),
        dashboard_port=_env_int("DASHBOARD_PORT", 8088),
        data_dir=_env_path("GRID_DATA_DIR", DEFAULT_DATA_DIR),
        wechat_webhook=os.environ.get("WECHAT_WEBHOOK", "").strip(),
    )
    return cfg
