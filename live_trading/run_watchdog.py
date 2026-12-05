"""CLI entrypoint for the out-of-process account watchdog.

Run this as a *separate* process from `live_trading.run_live`.  It protects the
account when the trading process is gone; running it inside the trading process
would defeat the point.

```powershell
python -m live_trading.run_watchdog --status                 # read-only inspection
python -m live_trading.run_watchdog --status --loop          # watch, never write
python -m live_trading.run_watchdog --live --loop            # protect when the engine is gone
python -m live_trading.run_watchdog --live --clear-latch     # operator recovery
```

Without `--live` the watchdog is a pure observer: it never connects, never
writes and never clears a latch, so it is safe to run against an unknown
account.  With `--live` it still requires `runtime.live_confirm = true`, and it
only ever cancels and flattens reduce-only.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timezone

from .config import LiveConfig
from .execution import SodexExecutionLayer
from .instance_lock import InstanceLock
from .logger import WechatNotifier
from .state import DEFAULT_PATH
from .watchdog import (
    ACTION_PROTECT,
    DEFAULT_HARD_STALE_SECONDS,
    DEFAULT_LATCH_PATH,
    DEFAULT_LOCK_NAME,
    DEFAULT_STALE_SECONDS,
    DRY_RUN_LOCK_NAME,
    GridWatchdog,
    WatchdogPolicy,
    clear_watchdog_latch,
    lock_path_for,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="进程外账户保护 watchdog")
    parser.add_argument("--live", action="store_true", help="允许真实撤单/平仓；需 live_confirm")
    parser.add_argument("--status", action="store_true", help="只读判定，不做任何写操作")
    parser.add_argument("--loop", action="store_true", help="持续循环")
    parser.add_argument("--interval-seconds", type=float, default=60.0)
    parser.add_argument("--state-path", default=DEFAULT_PATH, help="交易进程状态文件")
    parser.add_argument(
        "--lock-name",
        default=DEFAULT_LOCK_NAME,
        help=f"交易进程单实例锁名（dry-run 用 {DRY_RUN_LOCK_NAME}）",
    )
    parser.add_argument("--stale-seconds", type=float, default=DEFAULT_STALE_SECONDS)
    parser.add_argument("--hard-stale-seconds", type=float, default=DEFAULT_HARD_STALE_SECONDS)
    parser.add_argument(
        "--act-when-owner-alive",
        action="store_true",
        help="心跳超硬阈值时，即使进程仍存活也撤单平仓（默认只告警）",
    )
    parser.add_argument(
        "--clear-latch",
        action="store_true",
        help="在只读核对交易所后显式解除 watchdog 锁；必须同时指定 --live",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="配置文件路径（默认仓库根目录 live_config.json）",
    )
    return parser


def _deployment_line(config_path: str | None) -> str:
    from .deployment import deployment_identity

    identity = deployment_identity(config_path)
    return (
        f"watchdog deployment git={identity['git_sha']} dirty={identity['git_dirty']} "
        f"config={identity['config_file']} sha256={identity['config_sha256'][:12]} pid={identity['pid']}"
    )


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logger = logging.getLogger("live_trading.run_watchdog")
    logger.info(_deployment_line(args.config))

    if args.clear_latch and not args.live:
        print("--clear-latch 必须同时指定 --live", file=sys.stderr)
        return 2
    if args.clear_latch and args.loop:
        print("--clear-latch 不能与 --loop 同时使用", file=sys.stderr)
        return 2
    if args.clear_latch and args.status:
        print("--clear-latch 不能与 --status 同时使用", file=sys.stderr)
        return 2
    if args.live and args.status:
        print("--status 是只读模式，不能与 --live 同时使用", file=sys.stderr)
        return 2
    if args.interval_seconds <= 0:
        print("--interval-seconds 必须为正数", file=sys.stderr)
        return 2
    if args.hard_stale_seconds < args.stale_seconds:
        print("--hard-stale-seconds 必须 >= --stale-seconds", file=sys.stderr)
        return 2

    cfg = LiveConfig.load(args.config)
    mutate = bool(args.live or args.clear_latch)
    if mutate and not cfg.raw.get("runtime", {}).get("live_confirm", False):
        print("live_confirm 未开启，禁止真实撤单/平仓", file=sys.stderr)
        return 2

    policy = WatchdogPolicy(
        stale_seconds=args.stale_seconds,
        hard_stale_seconds=args.hard_stale_seconds,
        act_when_owner_alive=args.act_when_owner_alive,
    )
    notifier = WechatNotifier(
        cfg.raw.get("runtime", {}).get("wechat_webhook", "") if mutate else ""
    )
    # A distinct lock: the watchdog is a second process by design, and two
    # watchdogs deciding over the same account must not both act.
    with InstanceLock("watchdog"):
        execution = None
        if mutate:
            try:
                execution = SodexExecutionLayer(cfg)
                # Never change account settings (leverage/margin mode) from the
                # watchdog: it observes and, at worst, closes.
                execution.connect(set_leverage=False)
            except Exception as exc:  # noqa: BLE001
                logger.error("watchdog 无法连接交易所，拒绝以“保护”模式运行: %s", exc)
                print(json.dumps({"error": f"connect_failed:{type(exc).__name__}: {exc}"}))
                return 2
        if args.clear_latch:
            cleared, detail = clear_watchdog_latch(
                execution=execution,
                state_path=args.state_path,
                latch_path=DEFAULT_LATCH_PATH,
            )
            print(json.dumps({"cleared": cleared, "detail": detail}, ensure_ascii=False))
            return 0 if cleared else 2

        watchdog = GridWatchdog(
            execution=execution,
            state_path=args.state_path,
            lock_path=lock_path_for(args.lock_name),
            policy=policy,
            notifier=notifier if mutate else None,
            mutate=mutate,
        )
        if not mutate:
            logger.warning("未指定 --live：watchdog 只做只读判定，不会撤单或平仓")
        while True:
            result = watchdog.run_once(now=datetime.now(timezone.utc))
            if result.get("action") == ACTION_PROTECT and not mutate:
                logger.error(
                    "需要保护但未开启 --live，本次未采取任何动作: %s",
                    json.dumps(result, ensure_ascii=False),
                )
            print(json.dumps(result, ensure_ascii=False))
            if not args.loop:
                return 0
            time.sleep(args.interval_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
