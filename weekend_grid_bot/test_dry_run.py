"""Manual stage-0 dry-run probe: read-only connectivity, signing, and grid preview.

This is an operator-invoked smoke check, not a pytest test. It may use real
credentials and network access, so repository pytest collection excludes it.

Usage:
  1. Copy .env.example to .env and fill in real credentials.
  2. Run: python test_dry_run.py
"""

from __future__ import annotations

import sys
from pathlib import Path

# Reinforce that this module is operational tooling rather than a test module.
__test__ = False

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))

from weekend_grid_bot.config import load_config  # noqa: E402
from weekend_grid_bot.crypto import compact_json, eip712_exchange_action_digest, keccak256, sign_secp256k1_digest  # noqa: E402
from weekend_grid_bot import grid as gridmod  # noqa: E402
from weekend_grid_bot.sodex_client import SIDE_BUY, TYPE_LIMIT, TIF_GTC, POSITION_SIDE, SodexClient  # noqa: E402


def main() -> int:
    cfg = load_config()
    errors = cfg.validate()
    if not cfg.private_key or not cfg.account_id:
        print("未配置密钥，跳过网络检查。请先:")
        print("  1) Copy-Item .env.example .env")
        print("  2) 填写 SODEX_PRIVATE_KEY / SODEX_ACCOUNT_ID / SODEX_USER_ADDRESS")
        print("  3) 重新运行 python test_dry_run.py")
        return 2
    if errors:
        print("配置错误:")
        for e in errors:
            print("  -", e)
        return 2

    client = SodexClient(cfg)
    print("== 1) 交易对解析 ==")
    symbol_id, sym = client.resolve_symbol_id()
    print(f"symbolID={symbol_id} tickSize={sym.get('tickSize')} stepSize={sym.get('stepSize')}")

    print("== 2) 只读查询 ==")
    balance = client.available_balance()
    print(f"可用余额: {balance:.2f}")
    positions = client.position_info(symbol_id)
    print(f"持仓: {positions or '无'}")
    open_orders = client.get_open_orders()
    print(f"挂单数: {len(client._unwrap_list(open_orders))}")
    klines = client.fetch_closed_klines("15m", limit=10)
    print(f"K线(已收盘): {len(klines)} 根, 最新收盘={klines[-1]['close'] if klines else 'n/a'}")

    print("== 3) 网格预览（整数价格，±3% 区间）==")
    anchor = klines[-1]["close"] if klines else balance * 0 + 63000
    built = gridmod.build_grid(anchor, cfg.range_pct, cfg.grid_levels)
    size_base = cfg.grid_notional / cfg.grid_levels / anchor
    seeds = gridmod.seed_orders(built, anchor, mode="long", skip_band=cfg.skip_band)
    print(f"anchor={anchor:.2f} 区间=[{built.lower},{built.upper}] 层数={len(built.levels)} spacing={built.spacing:.1f}")
    assert built.lower >= anchor * (1 - cfg.range_pct) - 1
    assert built.upper <= anchor * (1 + cfg.range_pct) + 1
    assert all(isinstance(l, int) for l in built.levels)
    print(f"买单 {len(seeds)} 张，size={size_base:.5f} BTC/层:")
    for s in seeds:
        print(f"  level={s.level_index} price={s.price} qty={size_base:.5f}")

    print("== 4) 签名验证（离线，不发请求）==")
    body = {
        "accountID": cfg.account_id,
        "symbolID": symbol_id,
        "orders": [
            {
                "clOrdID": "wkg-dryrun-1",
                "modifier": 1,
                "side": SIDE_BUY,
                "type": TYPE_LIMIT,
                "timeInForce": TIF_GTC,
                "price": str(seeds[0].price),
                "quantity": f"{size_base:.5f}",
                "reduceOnly": False,
                "positionSide": POSITION_SIDE,
            }
        ],
    }
    headers = client._sign_headers("newOrder", body)
    print("X-API-Key:", headers["X-API-Key"])
    print("X-API-Nonce:", headers["X-API-Nonce"])
    print("X-API-Sign(前32字节):", headers["X-API-Sign"][:34], "...")
    assert headers["X-API-Sign"].startswith("0x01")
    print("\ndry-run 检查全部通过（未发送任何交易请求）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
