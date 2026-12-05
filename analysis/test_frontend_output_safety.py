from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "analysis" / "frontend" / "index.html"
CONFIG_PREVIEW = ROOT / "analysis" / "config_preview.py"


def test_backend_error_strings_are_escaped_before_innerhtml() -> None:
    text = FRONTEND.read_text(encoding="utf-8")
    assert "分析失败：' + esc(r.error || '未知错误')" in text
    assert "复盘加载失败：' + esc(r.error || '')" in text
    assert "分析失败：' + (r.error||'未知错误')" not in text
    assert "复盘加载失败：' + (r.error || '')" not in text


def test_analysis_summary_strings_are_escaped_before_innerhtml() -> None:
    text = FRONTEND.read_text(encoding="utf-8")
    assert "id=\"ai-provider\">(' + esc(r.summary.provider)" in text
    assert "id=\"ai-text\">' + esc(r.summary.summary)" in text
    assert "风险评估：' + esc(r.summary.risk_level)" in text
    assert "r.summary.note ? ' · ' + esc(r.summary.note) : ''" in text
    assert "r.warnings.map(w => '<div class=\"warn\">⚠ ' + esc(w)" in text


def test_dynamic_paths_inserted_into_html_are_escaped() -> None:
    text = FRONTEND.read_text(encoding="utf-8")
    assert "配置 ' + esc(path) +" in text
    assert "在 <code>' + esc(r.dotenv_path) +" in text


def test_config_apply_requires_explicit_unsaved_write_token() -> None:
    text = FRONTEND.read_text(encoding="utf-8")
    assert "prompt('请输入 ANALYSIS_CONFIG_WRITE_TOKEN（不会保存）')" in text
    assert "__token: token" in text


def test_config_preview_copy_describes_current_write_boundary() -> None:
    text = CONFIG_PREVIEW.read_text(encoding="utf-8")
    assert "不会自动写入 .env" not in text
    assert "不会自动写入" in text
    assert "settings.env" in text
    assert "ANALYSIS_CONFIG_WRITE_TOKEN" in text
    assert "一键应用" in text
