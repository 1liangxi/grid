"""Build dashboard config previews and explicitly authorized settings updates."""

from __future__ import annotations

import hmac
import math
import os
import tempfile
import threading
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(ROOT, "weekend_grid_bot", ".env")
SETTINGS_PATH = os.path.join(ROOT, "weekend_grid_bot", "settings.env")
CN_TZ = timezone(timedelta(hours=8))
CONFIG_WRITE_TOKEN_ENV = "ANALYSIS_CONFIG_WRITE_TOKEN"
CONFIG_WRITE_TOKEN_FIELD = "__token"
_SETTINGS_WRITE_LOCK = threading.Lock()

WRITABLE_SETTINGS = {
    "GRID_MODE",
    "GRID_LOWER",
    "GRID_UPPER",
    "GRID_RANGE_PCT",
    "GRID_LEVELS",
    "GRID_NOTIONAL",
    "STOP_BUFFER",
    "SKIP_WEEKLY_GAIN_PCT",
    "GRID_FILL_MISSING",
    "GRID_FILL_OFFSET",
    "GRID_SIDE",
}


def _runtime_env_value(value: str) -> str:
    """Decode quotes/comments from an env value like WeekendGridBot runtime."""
    if " #" in value:
        value = value.split(" #", 1)[0].strip()
    return value.strip().strip('"').strip("'")


def _runtime_setting_value(key: str, value: str) -> str:
    """Apply field-level runtime normalization after env text decoding."""
    text = _runtime_env_value(value)
    if key in {"GRID_MODE", "GRID_SIDE"}:
        return text.strip().lower()
    return text


def _read_env_value(path: str, key: str, default: str = "") -> str:
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            if k.strip() == key:
                return _runtime_setting_value(key, v)
    return default


def _read_current_value(key: str, default: str = "") -> str:
    """Settings file first (authoritative), secrets .env as fallback."""
    v = _read_env_value(SETTINGS_PATH, key, None)  # type: ignore[arg-type]
    if v is not None:
        return v
    return _read_env_value(ENV_PATH, key, default)


def build_config_preview(
    result: dict,
    n_levels_override: int | None = None,
    n_levels_source: str = "分析所用",
    grid_mode: str | None = None,
    grid_side: str | None = None,
) -> dict:
    m = result.get("metrics", {})
    if not m:
        return {"ok": False, "error": "缺少 metrics"}
    lower = float(m["lower"])
    upper = float(m["upper"])
    mid = (lower + upper) / 2
    analyzed_mode = m.get("mode", "absolute")
    mode = grid_mode if grid_mode in ("absolute", "percent") else analyzed_mode
    side = grid_side if grid_side in ("long", "neutral") else _read_current_value("GRID_SIDE", "long")
    n_levels = int(m["n_levels"])
    src = "分析所用"
    if n_levels_override and 3 <= int(n_levels_override) <= 200:
        n_levels = int(n_levels_override)
        src = (n_levels_source or "用户选择").strip() or "用户选择"

    range_pct = (upper - lower) / (2 * mid)
    range_pct = min(max(range_pct, 0.005), 0.10)

    current = {
        "GRID_NOTIONAL": _read_current_value("GRID_NOTIONAL", "300"),
        "STOP_BUFFER": _read_current_value("STOP_BUFFER", "0.02"),
        "SKIP_WEEKLY_GAIN_PCT": _read_current_value("SKIP_WEEKLY_GAIN_PCT", "7"),
        "MAKER_FEE": _read_current_value("MAKER_FEE", "0.0001"),
        "TAKER_FEE": _read_current_value("TAKER_FEE", "0.0004"),
        "GRID_FILL_MISSING": _read_current_value("GRID_FILL_MISSING", "0"),
        "GRID_FILL_OFFSET": _read_current_value("GRID_FILL_OFFSET", "10"),
        "GRID_SIDE": side,
    }

    notes = []
    mode_label = "绝对区间" if mode == "absolute" else "百分比"
    if mode == "absolute":
        notes.append(
            f"绝对模式：精确按 {lower:,.0f} ~ {upper:,.0f} 挂单，不受部署时现价影响；"
            "若部署时现价高于区间上沿，区间内所有层都会预铺买单，注意仓位。"
        )
    else:
        notes.append(
            f"百分比模式：以部署时现价为锚 ±{range_pct*100:.2f}%，真实区间随开盘价变动；"
            f"本次分析区间 {lower:,.0f} ~ {upper:,.0f} 只是换算参考。"
        )
    notes.append(
        f"层数来源：{src}（{n_levels} 层）。其它可选："
        f"敏感性最优 {m.get('sensitivity_best', {}).get('best_n_levels')} 层、"
        f"启发式建议 {m.get('recommended_n')} 层、本次分析 {int(m['n_levels'])} 层。"
    )
    notes.append("下方为配置预览，不会自动写入；点击看板中的‘一键应用’并提供 ANALYSIS_CONFIG_WRITE_TOKEN 后，可将可写字段合并到 weekend_grid_bot/settings.env；也可复制后手动维护。")

    wk = m.get("weekend", {})
    wkf = wk.get("filtered", {}).get("active", {})
    line_analysis = (
        f"# 分析：{mode_label} {lower:,.0f}~{upper:,.0f} · {int(m['n_levels'])} 层 · "
        f"活跃周末 {wk.get('active_sessions')}/{wk.get('total_sessions')}"
        + (f" · 平均 {wkf.get('avg_pnl_pct'):+.2f}%/周末" if wkf.get("avg_pnl_pct") is not None else "")
    )
    lines = [
        "# ===== 看板生成配置 " + datetime.now(CN_TZ).strftime("%Y-%m-%d %H:%M") + " =====",
        line_analysis,
        f"GRID_MODE={mode}",
        f"GRID_SIDE={side}   # long=只做多 | neutral=双向(单向持仓)",
    ]
    if mode == "absolute":
        lines += [
            f"GRID_LOWER={int(lower)}",
            f"GRID_UPPER={int(upper)}",
            f"GRID_LEVELS={n_levels}   # 层数来源：{src}",
        ]
    else:
        lines += [
            f"GRID_RANGE_PCT={range_pct:.4f}   # 换算自分析区间",
            f"GRID_LEVELS={n_levels}   # 层数来源：{src}",
        ]
    lines += [
        "# ---- 以下保持当前运行配置现值（settings.env 优先，.env 回退；未改动）----",
        f"GRID_NOTIONAL={current['GRID_NOTIONAL']}",
        f"STOP_BUFFER={current['STOP_BUFFER']}",
        f"SKIP_WEEKLY_GAIN_PCT={current['SKIP_WEEKLY_GAIN_PCT']}",
        f"MAKER_FEE={current['MAKER_FEE']}",
        f"TAKER_FEE={current['TAKER_FEE']}",
        f"GRID_FILL_MISSING={current['GRID_FILL_MISSING']}   # 1=绝对模式补层",
        f"GRID_FILL_OFFSET={current['GRID_FILL_OFFSET']}   # 补层触发价 = 现价 - 偏移",
    ]
    return {
        "ok": True,
        "content": "\n".join(lines),
        "notes": notes,
        "fields": {
            "GRID_MODE": mode,
            "GRID_LOWER": int(lower) if mode == "absolute" else None,
            "GRID_UPPER": int(upper) if mode == "absolute" else None,
            "GRID_RANGE_PCT": round(range_pct, 4),
            "GRID_LEVELS": n_levels,
            "GRID_NOTIONAL": current["GRID_NOTIONAL"],
            "STOP_BUFFER": current["STOP_BUFFER"],
            "SKIP_WEEKLY_GAIN_PCT": current["SKIP_WEEKLY_GAIN_PCT"],
            "GRID_FILL_MISSING": current["GRID_FILL_MISSING"],
            "GRID_FILL_OFFSET": current["GRID_FILL_OFFSET"],
            "GRID_SIDE": side,
        },
        "env_path": ENV_PATH,
        "settings_path": SETTINGS_PATH,
    }


def read_settings_text() -> tuple[str, str]:
    """Return (path, content) of settings.env (non-sensitive, dashboard-readable)."""
    content = ""
    if os.path.exists(SETTINGS_PATH):
        content = open(SETTINGS_PATH, encoding="utf-8").read()
    return SETTINGS_PATH, content


def _safe_scalar(value: object) -> str:
    text = str(value).strip()
    if not text or any(ch in text for ch in ("\r", "\n", "=")):
        raise ValueError("设置值包含空白或非法换行/等号")
    return text


def _finite_number(value: object, key: str, low: float, high: float) -> str:
    text = _safe_scalar(value)
    try:
        number = float(text)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{key} 必须是数字") from exc
    if not math.isfinite(number) or number < low or number > high:
        raise ValueError(f"{key} 超出允许范围 [{low}, {high}]")
    return text


def _validate_updates(updates: dict) -> dict[str, str]:
    unknown = sorted(set(updates) - WRITABLE_SETTINGS - {CONFIG_WRITE_TOKEN_FIELD})
    if unknown:
        raise ValueError("不允许写入的设置项: " + ", ".join(unknown))

    clean: dict[str, str] = {}
    for key, value in updates.items():
        if key == CONFIG_WRITE_TOKEN_FIELD or value is None:
            continue
        if key == "GRID_MODE":
            text = _safe_scalar(value).lower()
            if text not in ("absolute", "percent"):
                raise ValueError("GRID_MODE 只允许 absolute / percent")
        elif key == "GRID_SIDE":
            text = _safe_scalar(value).lower()
            if text not in ("long", "neutral"):
                raise ValueError("GRID_SIDE 只允许 long / neutral")
        elif key == "GRID_LEVELS":
            text = _safe_scalar(value)
            try:
                levels = int(text)
            except ValueError as exc:
                raise ValueError("GRID_LEVELS 必须是整数") from exc
            if not 3 <= levels <= 200:
                raise ValueError("GRID_LEVELS 必须在 3..200")
            text = str(levels)
        elif key in ("GRID_LOWER", "GRID_UPPER"):
            text = _finite_number(value, key, 0.00000001, 1_000_000_000.0)
        elif key == "GRID_RANGE_PCT":
            text = _finite_number(value, key, 0.005, 0.10)
        elif key == "GRID_NOTIONAL":
            text = _finite_number(value, key, 0.00000001, 1_000_000_000.0)
        elif key == "STOP_BUFFER":
            text = _finite_number(value, key, 0.0, 0.50)
        elif key == "SKIP_WEEKLY_GAIN_PCT":
            text = _finite_number(value, key, -100.0, 1000.0)
        elif key == "GRID_FILL_MISSING":
            text = _safe_scalar(value)
            if text not in ("0", "1"):
                raise ValueError("GRID_FILL_MISSING 只允许 0 / 1")
        elif key == "GRID_FILL_OFFSET":
            text = _finite_number(value, key, 0.0, 1_000_000_000.0)
        else:  # defensive: whitelist and validators must stay in sync
            raise ValueError(f"缺少 {key} 的写入校验")
        clean[key] = text

    if "GRID_LOWER" in clean and "GRID_UPPER" in clean:
        if float(clean["GRID_LOWER"]) >= float(clean["GRID_UPPER"]):
            raise ValueError("GRID_LOWER 必须小于 GRID_UPPER")
    return clean


def _settings_values(lines: list[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        key, _, value = s.partition("=")
        key = key.strip()
        if key in WRITABLE_SETTINGS:
            values[key] = _runtime_setting_value(key, value)
    return values


def _validate_merged_settings(values: dict[str, str]) -> None:
    mode = _runtime_setting_value("GRID_MODE", values.get("GRID_MODE", "absolute"))
    if mode == "absolute":
        lower = values.get("GRID_LOWER")
        upper = values.get("GRID_UPPER")
        if lower is not None and upper is not None and float(lower) >= float(upper):
            raise ValueError("GRID_LOWER 必须小于 GRID_UPPER（按合并后的完整配置校验）")


def _authorize_write(updates: dict) -> None:
    expected = os.environ.get(CONFIG_WRITE_TOKEN_ENV, "")
    supplied = str(updates.get(CONFIG_WRITE_TOKEN_FIELD) or "")
    if not expected:
        raise PermissionError(
            f"配置写入默认关闭；需要先设置 {CONFIG_WRITE_TOKEN_ENV} 并在 fields.{CONFIG_WRITE_TOKEN_FIELD} 提交令牌"
        )
    if not supplied or not hmac.compare_digest(supplied, expected):
        raise PermissionError("配置写入令牌无效")


def write_settings(updates: dict, path: str | None = None) -> dict:
    """Safely merge an explicitly authorized, validated subset into settings.env."""
    if not isinstance(updates, dict):
        return {"ok": False, "error": "fields 必须是 JSON object"}
    try:
        _authorize_write(updates)
        clean = _validate_updates(updates)
    except (PermissionError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}

    target = os.path.abspath(path or SETTINGS_PATH)
    expected_target = os.path.abspath(SETTINGS_PATH)
    if path is None and target != expected_target:
        return {"ok": False, "error": "settings 写入目标异常"}

    with _SETTINGS_WRITE_LOCK:
        lines: list[str] = []
        if os.path.exists(target):
            lines = open(target, encoding="utf-8").read().splitlines()
        idx: dict[str, int] = {}
        for i, line in enumerate(lines):
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                idx[s.partition("=")[0].strip()] = i

        merged = _settings_values(lines)
        merged.update(clean)
        try:
            _validate_merged_settings(merged)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

        applied: list[str] = []
        for key, value in clean.items():
            text = f"{key}={value}"
            if key in idx:
                lines[idx[key]] = text
            else:
                lines.append(text)
                idx[key] = len(lines) - 1
            applied.append(key)
        if not applied:
            return {"ok": False, "error": "没有可写入的设置项"}

        parent = os.path.dirname(target)
        os.makedirs(parent, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=parent, text=True)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write("\n".join(lines).rstrip() + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, target)
        finally:
            try:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            except OSError:
                pass

    return {
        "ok": True,
        "path": target,
        "applied": applied,
        "note": "已原子写入 settings.env，重启 bot 后生效（看板不自动重启）。",
    }