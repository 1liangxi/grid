"""CLI entrypoint for the live controller."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time

from .config import LiveConfig
from .config_validation import validate_live_config
from .controller import LiveController
from .engine import LiveEngine
from .dashboard import Dashboard
from .execution import SodexExecutionLayer
from .logger import configure_file_logging
from .instance_lock import InstanceLock
from .state import DEFAULT_PATH, clear_account_safety_latch_if_clean
from .venue_rules import symbol_rules_report


def _print_symbol_rules(cfg: LiveConfig) -> int:
    """Print the venue minimums and the capital this configuration requires.

    `connect(set_leverage=False)` is the point: resolving a symbol is a read, and
    setting leverage is a write this command must never perform.
    """
    log = logging.getLogger("live_trading.run_live")
    try:
        execution = SodexExecutionLayer(cfg)
        execution.connect(set_leverage=False)
    except Exception as exc:  # noqa: BLE001 - a failed read must not look like success
        log.error("读取交易所规则失败: %s", exc)
        print(
            json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2

    reference_prices: dict[str, float] = {}
    for coin, client in execution.clients.items():
        try:
            ticker = client.get_ticker()
        except Exception as exc:  # noqa: BLE001 - the size check degrades, it does not fail
            log.warning("%s ticker unavailable: %s", coin, exc)
            continue
        price = ticker.get("last") or ticker.get("mid")
        if price:
            reference_prices[coin] = float(price)

    report = symbol_rules_report(cfg, execution, reference_prices=reference_prices)
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    if not report["sufficient"]:
        log.error(
            "在 leverage=%s 下本金不足以满足交易所最小下单要求；不要用提高杠杆来解决",
            report["leverage"],
        )
        return 3
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Live grid controller")
    parser.add_argument("--dry-run", action="store_true", help="只读，不真实下单")
    parser.add_argument("--live", action="store_true", help="真实下单；需同时满足 live_confirm=YES")
    parser.add_argument("--run-once", action="store_true", help="运行一次信号快照后退出")
    parser.add_argument("--loop", action="store_true", help="持续循环")
    parser.add_argument("--flatten", action="store_true", help="撤销所有挂单并平掉所有仓位")
    parser.add_argument(
        "--config",
        default=None,
        help="配置文件路径（默认仓库根目录 live_config.json）",
    )
    parser.add_argument(
        "--clear-account-safety-latch",
        action="store_true",
        help="在只读核对交易所仓位/挂单后显式解除持久化安全锁；必须同时指定 --live",
    )
    parser.add_argument(
        "--symbols",
        action="store_true",
        help="只读打印交易所最小下单规则与本配置所需本金，不下单、不设杠杆",
    )
    parser.add_argument("--tick-seconds", type=int, default=None)
    parser.add_argument("--full-snapshot", action="store_true", help="使用旧的高频全量快照模式，默认使用低频事件驱动")
    args = parser.parse_args(argv)

    # The legacy full-snapshot path does not execute the same runtime risk
    # checks as low_freq_tick(). Keep it diagnostic/dry-run only until those
    # semantics are unified; never permit it to become an account-mutating
    # execution path with weaker risk enforcement.
    if args.full_snapshot and args.live:
        parser.error("--full-snapshot 仅允许 dry-run/诊断；实盘必须使用默认低频风险检查路径")
    if args.clear_account_safety_latch and not args.live:
        parser.error("--clear-account-safety-latch 必须同时指定 --live")
    if args.clear_account_safety_latch and args.flatten:
        parser.error("--clear-account-safety-latch 不能与 --flatten 同时使用")
    if args.symbols and (
        args.live
        or args.flatten
        or args.clear_account_safety_latch
        or args.loop
        or args.run_once
        or args.full_snapshot
    ):
        parser.error("--symbols 是只读查询，不能与其他运行模式同时使用")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    configure_file_logging()
    cfg = LiveConfig.load(args.config)
    # Validate before anything connects. The configuration is authoritative
    # (docs/DECISIONS.md D11), so a typo in it is a trading decision no one made:
    # a margin_mode that is not exactly "isolated" silently means cross, and an
    # enabled-but-unusable gate section used to deploy the grid ungated
    # (findings §37.3). A misconfiguration refuses to start.
    problems = validate_live_config(cfg)
    if problems:
        for problem in problems:
            logging.getLogger("live_trading.run_live").error("配置校验失败: %s", problem)
        print(
            json.dumps({"config_invalid": problems}, ensure_ascii=False, indent=2),
            file=sys.stderr,
        )
        return 2
    if args.symbols:
        # Read-only by construction: it resolves symbols and reads the ticker,
        # never sets leverage and never places an order. It deliberately does
        # not take the trading instance lock, because the question it answers
        # ("does this account clear the venue minimums right now?") is most
        # useful while the engine is running.
        return _print_symbol_rules(cfg)
    if args.dry_run and args.live:
        parser.error("--dry-run 和 --live 不能同时使用")
    dry_run = True
    if args.live:
        if not cfg.raw.get("runtime", {}).get("live_confirm", False):
            parser.error("live_confirm 未开启，禁止真实下单")
        dry_run = False
    if args.flatten:
        if not args.live:
            parser.error("--flatten 是真实交易操作，必须同时指定 --live")

    lock_name = "live_trading" if args.live or args.flatten else "dry_run"
    instance_lock = InstanceLock(lock_name)
    with instance_lock:
        # The lock is held before constructing anything that can connect to or
        # mutate the exchange.  Port binding is not a process-safety mechanism.
        controller = LiveController(cfg, dry_run=dry_run)
        if args.flatten:
            print(controller.flatten())
            return
        if args.clear_account_safety_latch:
            controller.execution.connect(set_leverage=False)
            cleared, detail = clear_account_safety_latch_if_clean(
                controller.execution, DEFAULT_PATH
            )
            print(json.dumps({"cleared": cleared, "detail": detail}, ensure_ascii=False))
            if not cleared:
                raise SystemExit(2)
            return
        engine = LiveEngine(
            cfg, dry_run=controller.dry_run, instance_lock=instance_lock
        )
        # Which code and which configuration this process is running, said once
        # at startup and repeated into state by every save. Without it, a live
        # log cannot be tied to a commit, and an audit of "what actually ran"
        # has to guess (audit finding, 2026-09-16). The digest is of the whole
        # file; no configuration value is ever logged.
        identity = engine.deployment
        engine.logger.event("deployment_identity", **identity)
        logging.getLogger(__name__).info(
            "deployment git=%s dirty=%s config=%s sha256=%s pid=%s",
            identity.get("git_sha"), identity.get("git_dirty"),
            identity.get("config_file"), str(identity.get("config_sha256"))[:12],
            identity.get("pid"),
        )
        # Say out loud how far behind the frozen ETH semantic cache is. The rank it produces cannot move
        # once live time passes its last session, so a stale cache refuses the ETH grid -- a reason that is
        # indistinguishable from a strategy signal unless it is printed (audit finding, 2026-09-16).
        try:
            from .signals import eth_semantic_history_status

            status = eth_semantic_history_status()
            engine.logger.event("eth_semantic_history_status", **status)
            if status.get("sessions_behind"):
                logging.getLogger(__name__).warning(
                    "ETH semantic history is %s session(s) behind (last %s); rows are rebuilt from hourly "
                    "bars while the gap fits the fetched history", status["sessions_behind"],
                    status["last_session"])
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).warning("ETH semantic history status unavailable: %s", exc)
        dashboard = Dashboard(
            int(cfg.raw.get("runtime", {}).get("dashboard_port", 0)),
            host=cfg.raw.get("runtime", {}).get("dashboard_host", "127.0.0.1"),
            # The page must read the state file this process actually writes
            # (dry-run writes `dry_run_state.json`), or it describes a different
            # engine than the one running.
            state_path=engine.state_path,
        )
        dashboard.start()
        try:
            if args.loop:
                while True:
                    try:
                        print(engine.tick() if args.full_snapshot else engine.low_freq_tick())
                    except Exception as exc:
                        logging.getLogger("live_trading.run_live").exception("tick failed: %s", exc)
                    time.sleep(
                        args.tick_seconds
                        if args.tick_seconds
                        else engine.recommended_sleep_seconds()
                    )
            else:
                print(engine.tick() if args.full_snapshot else engine.low_freq_tick())
        finally:
            dashboard.stop()


if __name__ == "__main__":
    # The exit code is part of the contract: 2 means "refused to start" (config
    # validation, missing live_confirm, unusable state), which a supervisor must
    # be able to tell apart from a successful run.
    raise SystemExit(main())
