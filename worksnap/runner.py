"""Long-running runner for continuous capture + scheduled analysis.

This is what `worksnap start` and the Windows scheduled task launch.
It is a simple loop (robust, no magic) that respects the enabled flag.
"""

from __future__ import annotations

import logging
import signal
import sys
import time
from datetime import datetime, timedelta

from .capture import capture_all_monitors, enumerate_monitors
from .config import load_config
from .state import (
    is_enabled,
    is_paused,
    is_runner_alive,
    set_runner_pid,
    update_last_capture,
    update_last_report,
)
from .utils import format_ts, get_date_dir, get_report_path, now_local

logger = logging.getLogger(__name__)


def _setup_logging() -> None:
    from .utils import get_logs_root

    logs = get_logs_root()
    log_file = logs / f"worksnap-{datetime.now().strftime('%Y-%m-%d')}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_file, encoding="utf-8"),
        ],
    )


def _should_capture(last_ts: datetime | None, interval_min: int) -> bool:
    if last_ts is None:
        return True
    return (now_local() - last_ts) >= timedelta(minutes=interval_min)


def _maybe_generate_report() -> None:
    """Generate today's report if we are past analysis_hour and no report exists yet."""
    from .analyzer import generate_report

    cfg = load_config()
    now = now_local()
    today = now.strftime("%Y-%m-%d")
    report_path = get_report_path(today)

    if now.hour < cfg.analysis_hour:
        return
    if report_path.exists():
        return

    # Only if we actually have screenshots for today (non-test)
    date_dir = get_date_dir(today)
    if not list(date_dir.glob("monitor-*.png")):
        return

    try:
        generate_report(date_str=today)
        update_last_report(today)
    except Exception as exc:
        logger.exception("Daily analysis failed: %s", exc)


def _catch_up_missed_reports() -> None:
    """If the process starts after 6 PM and previous days have shots but no report, generate them."""
    from .analyzer import generate_report

    cfg = load_config()
    now = now_local()
    # Look back up to 3 days
    for days_back in range(1, 4):
        d = (now - timedelta(days=days_back)).strftime("%Y-%m-%d")
        rp = get_report_path(d)
        if rp.exists():
            continue
        dd = get_date_dir(d)
        if list(dd.glob("monitor-*.png")):
            try:
                print(f"[WorkSnap] Catch-up report for {d} (missed scheduled run)")
                generate_report(date_str=d, force=True)
            except Exception as exc:
                logger.warning("Catch-up report for %s failed: %s", d, exc)


def run_forever() -> None:
    """Main entry for the persistent runner. Blocks until stopped externally or disabled."""
    import os

    _setup_logging()
    logger.info("WorkSnap runner starting (PID=%s)", os.getpid())

    # Windows signal handling is limited; we rely on the CLI stop + flag checks.
    try:
        set_runner_pid(os.getpid())
    except Exception:
        pass

    last_capture: datetime | None = None
    cfg = load_config()
    interval = max(1, cfg.screenshot_interval_minutes)

    # One-time catch-up
    _catch_up_missed_reports()

    # Initial monitor info (useful in logs)
    try:
        mons = enumerate_monitors()
        logger.info("Detected %d monitor(s): %s", len(mons), mons)
    except Exception:
        logger.exception("Monitor enumeration failed (continuing anyway)")

    print("WorkSnap runner active. Capturing every", interval, "minute(s). Press Ctrl-C or use `worksnap stop` to exit.")
    print("Reports will be generated around", cfg.analysis_hour, ":00 local if the process is running.")

    try:
        while True:
            # Re-read config periodically
            if int(time.time()) % 60 == 0:
                cfg = load_config()
                interval = max(1, cfg.screenshot_interval_minutes)

            if not is_enabled():
                logger.info("Disabled via state. Runner will idle.")
                time.sleep(10)
                continue

            if is_paused():
                logger.info("Paused. Runner will idle.")
                time.sleep(10)
                continue

            # Capture?
            if _should_capture(last_capture, interval):
                try:
                    saved = capture_all_monitors()
                    ts = format_ts()
                    update_last_capture(ts)
                    last_capture = now_local()
                    if saved:
                        logger.info("Captured %d monitor(s) -> %s", len(saved), saved[0].parent.name)
                except Exception as exc:
                    logger.exception("Capture round failed: %s", exc)

            # Analysis window (around 6 PM + catch-up)
            try:
                _maybe_generate_report()
            except Exception as exc:
                logger.exception("Analysis check failed: %s", exc)

            # Polite sleep (check often enough to react to disable quickly)
            time.sleep(5)

    except KeyboardInterrupt:
        logger.info("Runner received KeyboardInterrupt, shutting down cleanly.")
    finally:
        try:
            set_runner_pid(None)
        except Exception:
            pass
        logger.info("WorkSnap runner exiting.")


if __name__ == "__main__":
    # Allow python -m worksnap.runner
    run_forever()
