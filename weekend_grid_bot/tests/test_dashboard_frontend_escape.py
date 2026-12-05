from __future__ import annotations

from weekend_grid_bot.dashboard import PAGE


def test_dashboard_defines_html_escape_helper() -> None:
    assert "const esc =" in PAGE
    assert "&amp;" in PAGE
    assert "&lt;" in PAGE
    assert "&gt;" in PAGE
    assert "&quot;" in PAGE
    assert "&#39;" in PAGE


def test_dashboard_escapes_card_and_session_text_values() -> None:
    assert "'+esc(k)+'" in PAGE
    assert "'+esc(v)+'" in PAGE


def test_dashboard_event_rows_escape_untrusted_text_and_classify_known_kinds() -> None:
    assert "const eventClass =" in PAGE
    assert "eventClass(e.kind)" in PAGE
    assert "esc(label)" in PAGE
    assert "esc(detail)" in PAGE
    assert "esc(time(e.ts))" in PAGE


def test_dashboard_does_not_render_raw_event_reason_or_kind() -> None:
    assert "+e.reason+" not in PAGE
    assert "+e.kind+" not in PAGE
    assert "names[e.kind]||e.kind" not in PAGE
