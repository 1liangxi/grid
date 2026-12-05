"""P2: DeepSeek interpretation layer (OpenAI-compatible chat API).

The deterministic metrics are computed locally (engine.py); this module only
interprets them. Any failure (missing key, network, parse) falls back to the
local rule-based summary so the dashboard never blocks on AI.
"""

from __future__ import annotations

import json
import urllib.request

from analysis import engine

DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"
DEFAULT_MODEL = "deepseek-chat"


def _compact_payload(result: dict) -> dict:
    m = result.get("metrics", {})
    st = result.get("market_state", {})
    # 层数相关指标一律使用固定参考口径（21 层），避免随用户输入层数漂移
    ref = m.get("ai_reference", {})
    wk = ref.get("weekend", {})
    wkf = wk.get("filtered", {}).get("active", {})
    cov = m.get("coverage_all", {})
    cov90 = m.get("coverage_90", {})
    cross = ref.get("crossings", {})
    r60 = ref.get("rolling_60d", {})
    return {
        "区间": [m.get("lower"), m.get("upper")],
        "策略方向": "中性双向（单向持仓）" if m.get("side") == "neutral" else "只做多（long）",
        "现价": m.get("last_close"),
        "现价位置_区间百分比": m.get("position_pct"),
        "区间宽度_百分": m.get("width_pct"),
        "全历史收盘在区间内_百分": cov.get("in_range_pct"),
        "近90日收盘在区间内_百分": cov90.get("in_range_pct"),
        "穿越次数_每日": cross.get("per_day"),
        "活跃周末数": wk.get("active_sessions"),
        "总周末数": wk.get("total_sessions"),
        "过滤后活跃周末_平均收益_百分": wkf.get("avg_pnl_pct"),
        "过滤后活跃周末_胜率_百分": wkf.get("win_rate_pct"),
        "过滤后活跃周末_最差_百分": wkf.get("worst_pct"),
        "过滤后活跃周末_最大回撤_百分": wkf.get("max_dd_pct"),
        "过滤后活跃周末_往返次数": wkf.get("round_trips"),
        "近60天两天窗口_平均收益_百分": r60.get("avg_pnl_pct"),
        "敏感性最优层数": m.get("sensitivity_best", {}).get("best_n_levels"),
        "启发式推荐层数": m.get("recommended_n"),
        "maker费率_百分": m.get("maker_fee_pct"),
        "taker费率_百分": m.get("taker_fee_pct"),
        "市场状态": st.get("verdict"),
        "波动率分位_百分": st.get("vol_percentile"),
        "14日效率比": st.get("eff_ratio"),
        "ATR_百分": st.get("atr_pct"),
        "30日通道宽_百分": st.get("channel_width_pct"),
    }


def _build_prompt(payload: dict) -> str:
    side_note = (
        "当前策略方向：中性双向（单向持仓）——下方买单做多、上方卖单开空，全区间工作，"
        "可同时存在空单；解读时按双向网格逻辑判断。"
        if payload.get("策略方向", "").startswith("中性")
        else "当前策略方向：只做多（long）——只挂现价下方买单，上半区不参与；解读时按做多网格逻辑判断。"
    )
    return (
        "你是 BTC 永续合约网格交易策略分析师。以下是本地回测引擎算出的确定性指标，"
        "请严格基于这些数字解读，不要编造或推算新数字。\n"
        f"{side_note}\n\n"
        f"指标：\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n\n"
        "只输出 JSON 对象，包含字段：\n"
        '- "verdict": "区间合理" | "区间偏窄" | "区间偏宽" | "样本不足" | "不宜部署"\n'
        '- "suggested_n_levels": 建议网格数（整数，综合 启发式推荐层数 与 敏感性最优层数 给出一个具体数字）\n'
        '- "reasons": 3~5 条理由，每条 30 字左右，必须引用具体数字\n'
        '- "risks": 1~3 条风险提示，每条 30 字左右\n'
        '- "summary": 一段 150 字以内的总体结论（中文），开头必须注明当前策略方向'
        '（如"中性双向模式"或"做多模式"）'
    )


def deepseek_analyze(
    result: dict,
    api_key: str,
    model: str = DEFAULT_MODEL,
    timeout: int = 30,
) -> dict:
    """Ask DeepSeek to interpret the metrics; fall back to local rules on any failure."""
    if not api_key:
        return engine.rule_summary(result)
    payload = _compact_payload(result)
    body = json.dumps(
        {
            "model": model,
            "messages": [
                {"role": "system", "content": "你只输出合法 JSON，不输出其他内容。"},
                {"role": "user", "content": _build_prompt(payload)},
            ],
            "temperature": 0.3,
            "response_format": {"type": "json_object"},
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        DEEPSEEK_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = data["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        return {
            "provider": "deepseek",
            "verdict": str(parsed.get("verdict", "")),
            "suggested_n_levels": int(parsed.get("suggested_n_levels", 0))
            if parsed.get("suggested_n_levels")
            else None,
            "reasons": parsed.get("reasons", []),
            "risks": parsed.get("risks", []),
            "summary": str(parsed.get("summary", "")),
            "model": model,
        }
    except Exception as exc:  # noqa: BLE001
        fallback = engine.rule_summary(result)
        fallback["ai_error"] = str(exc)
        return fallback
