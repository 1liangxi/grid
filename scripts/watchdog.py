"""无人值守看门狗：bot 卡死/崩溃时自动处理，不依赖人工响应。

三级策略：
  1. 心跳（成功 tick 才更新）过期 -> 先平仓撤单（有暴露时），再按原启动命令重启 bot；
  2. 连续多次检测仍卡死 -> 停止自动重启，保持空仓，等待人工；
  3. 恢复后自动复位。

用法：
  python scripts/watchdog.py            # 前台运行
  python scripts/watchdog.py --once      # 只检查一次（供计划任务/调试）

暂停本看门狗：在 weekend_grid_bot/data 下创建文件 watchdog.off
（例如用户手动暂停 bot 前，先建该文件，避免看门狗把 bot 拉起来）。
"""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BOT_DIR = ROOT / "weekend_grid_bot"
DATA_DIR = BOT_DIR / "data"
HEARTBEAT = DATA_DIR / "heartbeat"
PID_FILE = DATA_DIR / "bot.pid"
LAUNCH_CMD = DATA_DIR / "launch_cmd.txt"
OFF_FLAG = DATA_DIR / "watchdog.off"
WATCHDOG_PID = DATA_DIR / "watchdog.pid"
LOG_FILE = DATA_DIR / "watchdog.log"

LOOP_SECONDS = int(os.environ.get("WATCHDOG_LOOP_SECONDS", "30"))
HEARTBEAT_TIMEOUT = int(os.environ.get("WATCHDOG_HEARTBEAT_TIMEOUT", "90"))
RESTART_OBSERVE = int(os.environ.get("WATCHDOG_RESTART_OBSERVE", "120"))
MAX_CONSECUTIVE_STALE = int(os.environ.get("WATCHDOG_MAX_STALE", "3"))
PYTHON = sys.executable

log = logging.getLogger("watchdog")


def setup_logging() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(LOG_FILE, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )


def heartbeat_age() -> float | None:
    try:
        return time.time() - HEARTBEAT.stat().st_mtime
    except OSError:
        return None


def bot_intended_running() -> bool:
    return PID_FILE.exists()


def bot_process_alive() -> bool:
    if not PID_FILE.exists():
        return False
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
    except (ValueError, OSError):
        return False
    if os.name == "nt":
        try:
            import ctypes

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = ctypes.windll.kernel32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION, False, pid
            )
            if not handle:
                return False
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        except Exception:  # noqa: BLE001
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def watchdog_disabled() -> bool:
    return OFF_FLAG.exists()


def flatten_bot() -> bool:
    """撤单 + 市价平仓（独立于 bot 进程）。返回是否成功。"""
    try:
        sys.path.insert(0, str(BOT_DIR))
        from weekend_grid_bot.bot import flatten_now
        from weekend_grid_bot.config import load_config

        cfg = load_config()
        flatten_now(cfg)
        return True
    except Exception as exc:  # noqa: BLE001
        log.error("自动平仓失败: %s", exc)
        return False


def restart_bot() -> bool:
    args = ["run.py"]
    try:
        cmd = LAUNCH_CMD.read_text(encoding="utf-8").strip()
        if cmd:
            args += cmd.split()
    except OSError:
        pass
    try:
        kwargs: dict[str, Any] = {"cwd": str(BOT_DIR)}
        if os.name == "nt":
            kwargs["creationflags"] = (
                subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW
            )
        subprocess.Popen([PYTHON, *args], **kwargs)
        log.info("已重启 bot: %s", " ".join(args))
        return True
    except Exception as exc:  # noqa: BLE001
        log.error("重启 bot 失败: %s", exc)
        return False


def kill_bot() -> None:
    if not PID_FILE.exists():
        return
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
    except (ValueError, OSError):
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/F"],
                capture_output=True,
                timeout=10,
            )
        else:
            os.kill(pid, 9)
        log.info("已终止旧 bot 进程 %s", pid)
    except Exception as exc:  # noqa: BLE001
        log.error("终止进程失败: %s", exc)


def notify(title: str, body: str) -> None:
    try:
        sys.path.insert(0, str(BOT_DIR))
        from weekend_grid_bot.config import load_config
        from weekend_grid_bot.notify import Notifier

        cfg = load_config()
        Notifier(cfg.wechat_webhook, cfg.proxy_url).send(title, body)
    except Exception as exc:  # noqa: BLE001
        log.error("发送通知失败: %s", exc)


def acquire_watchdog_lock() -> Path | None:
    if WATCHDOG_PID.exists():
        try:
            pid = int(WATCHDOG_PID.read_text(encoding="utf-8").strip())
            if os.name == "nt":
                import ctypes

                h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
                if h:
                    ctypes.windll.kernel32.CloseHandle(h)
                    return None
            else:
                os.kill(pid, 0)
                return None
        except (ValueError, OSError):
            pass
    WATCHDOG_PID.write_text(str(os.getpid()), encoding="utf-8")
    return WATCHDOG_PID


def decide(
    pid_exists: bool,
    heartbeat_age_s: float | None,
    disabled: bool,
    timeout: int,
) -> str:
    """纯判断逻辑：disabled / no-bot / healthy / stale。"""
    if disabled:
        return "disabled"
    if not pid_exists:
        return "no-bot"
    if heartbeat_age_s is not None and heartbeat_age_s < timeout:
        return "healthy"
    return "stale"


def run_once() -> str:
    """检查一次，返回状态。"""
    return decide(
        bot_intended_running(),
        heartbeat_age(),
        watchdog_disabled(),
        HEARTBEAT_TIMEOUT,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Bot watchdog")
    parser.add_argument("--once", action="store_true", help="只检查一次")
    args = parser.parse_args()
    setup_logging()
    lock = acquire_watchdog_lock()
    if lock is None:
        log.warning("另一个看门狗已在运行，退出")
        return
    log.info(
        "看门狗启动: 心跳阈值=%ss 循环=%ss 最多连续卡死=%s",
        HEARTBEAT_TIMEOUT,
        LOOP_SECONDS,
        MAX_CONSECUTIVE_STALE,
    )
    consecutive = 0
    last_restart = 0.0
    while True:
        try:
            status = run_once()
            if status == "healthy":
                if consecutive:
                    log.info("bot 已恢复，复位计数器")
                    consecutive = 0
            elif status == "stale":
                consecutive += 1
                age = heartbeat_age()
                log.warning(
                    "检测到 bot 卡死(心跳 %s 秒未更新, 连续第 %s 次)",
                    int(age) if age is not None else -1,
                    consecutive,
                )
                if consecutive >= MAX_CONSECUTIVE_STALE:
                    notify(
                        "⚠️ bot 反复卡死",
                        f"连续 {consecutive} 次检测到卡死，已停止自动重启并保持空仓，请人工检查。",
                    )
                    log.error("连续卡死 %s 次，停止自动重启", consecutive)
                    consecutive = 0
                else:
                    if time.time() - last_restart < RESTART_OBSERVE:
                        continue
                    # 有暴露先平仓，再重启
                    flatten_bot()
                    kill_bot()
                    PID_FILE.unlink(missing_ok=True)
                    if restart_bot():
                        last_restart = time.time()
                    notify(
                        "🔧 bot 已自动重启",
                        "检测到卡死，已自动平仓并重启。请抽空查看。",
                    )
            # else: disabled / no-bot -> 正常待机
        except Exception as exc:  # noqa: BLE001
            log.error("看门狗异常: %s", exc, exc_info=True)
        if args.once:
            break
        time.sleep(LOOP_SECONDS)


if __name__ == "__main__":
    main()
