import argparse
import logging
import sys
import time
from pathlib import Path

from .config import StrategyConfig
from .strategy import SchedulerController, StrategyEngine


def setup_logging(log_file: str = ""):
    handlers = [logging.StreamHandler()]
    if log_file:
        path = Path(log_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(path))

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=handlers,
        force=True,
    )
    return logging.getLogger("signal-window-runner")


logger = setup_logging()


class LoopingScheduler(SchedulerController):
    def __init__(self):
        super().__init__()
        self._stop = False

    def request_stop(self, reason: str):
        self._stop = True
        logger.info("Loop stop requested (%s)", reason)

    @property
    def stop_requested(self) -> bool:
        return self._stop


def build_engine(env_file: str) -> StrategyEngine:
    cfg = StrategyConfig.from_env(env_file)
    setup_logging(cfg.log_file)
    scheduler = LoopingScheduler()
    engine = StrategyEngine(cfg, scheduler=scheduler)
    return engine


def run_once(env_file: str):
    engine = build_engine(env_file)
    result = engine.run_cycle()
    if not result.get("ok", False):
        logger.error("Cycle failed: %s", result)
        sys.exit(1)
    logger.info("Cycle OK: %s", result["data"])


def run_loop(env_file: str, interval: int):
    engine = build_engine(env_file)
    scheduler = engine.scheduler
    loop_interval = interval or engine.config.loop_interval_seconds
    logger.info("Starting continuous loop with %ss interval", loop_interval)
    while True:
        result = engine.run_cycle()
        if not result.get("ok", False):
            logger.error("Cycle failed: %s", result)
        if isinstance(scheduler, LoopingScheduler) and scheduler.stop_requested:
            logger.info("Scheduler requested stop; breaking loop")
            break
        time.sleep(loop_interval)


def main():
    parser = argparse.ArgumentParser(description="Run the signal-window strategy on EC2")
    parser.add_argument("--env", dest="env_file", default=".env", help="Path to .env file (default: .env)")
    sub = parser.add_subparsers(dest="command", required=True)

    once = sub.add_parser("once", help="Run a single cycle (useful for cron / debugging)")

    loop = sub.add_parser("loop", help="Run continuously with sleep between cycles")
    loop.add_argument("--interval", type=int, default=0, help="Override sleep seconds between cycles")

    args = parser.parse_args()

    if args.command == "once":
        run_once(args.env_file)
    elif args.command == "loop":
        run_loop(args.env_file, args.interval)
    else:
        parser.error("Unknown command")


if __name__ == "__main__":
    main()
