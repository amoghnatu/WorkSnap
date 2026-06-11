"""Screenshot capture using mss. Per-monitor, timestamped filenames, multi-monitor support."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

import mss
import mss.tools

from .utils import (
    MonitorInfo,
    format_ts,
    get_date_dir,
    get_test_dir,
    now_local,
    parse_monitor_index_from_name,
)

logger = logging.getLogger(__name__)


def enumerate_monitors() -> list[MonitorInfo]:
    """Return list of physical monitors (skipping the synthetic 'all monitors' at index 0)."""
    monitors: list[MonitorInfo] = []
    with mss.mss() as sct:
        for idx, mon in enumerate(sct.monitors[1:], start=1):
            monitors.append(
                MonitorInfo(
                    index=idx,
                    left=mon["left"],
                    top=mon["top"],
                    width=mon["width"],
                    height=mon["height"],
                )
            )
    return monitors


def _build_filename(monitor_index: int, dt: datetime) -> str:
    ts = dt.strftime("%Y-%m-%d_%H-%M-%S")
    return f"monitor-{monitor_index}_{ts}.png"


def capture_all_monitors(target_dir: Path | None = None, dt: datetime | None = None) -> list[Path]:
    """Capture every monitor into the given (or auto daily) directory.

    Returns list of saved file paths.
    """
    if dt is None:
        dt = now_local()
    if target_dir is None:
        date_str = dt.strftime("%Y-%m-%d")
        target_dir = get_date_dir(date_str)

    target_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []

    with mss.mss() as sct:
        for idx, mon in enumerate(sct.monitors[1:], start=1):
            try:
                img = sct.grab(mon)
                filename = _build_filename(idx, dt)
                out_path = target_dir / filename
                mss.tools.to_png(img.rgb, img.size, output=str(out_path))
                saved.append(out_path)
                logger.debug("Captured %s", out_path)
            except Exception as exc:
                logger.exception("Failed to capture monitor %s: %s", idx, exc)

    return saved


def capture_test_round(duration_seconds: int = 600, interval_seconds: int = 30) -> list[Path]:
    """Run the exact test the user asked for: 30s interval for 10 minutes, then stop.

    Returns all paths captured during the test.
    """
    import time

    test_dir = get_test_dir()
    all_saved: list[Path] = []
    start = now_local()
    end = start.timestamp() + duration_seconds

    print(f"[WorkSnap Test] Starting capture test (duration={duration_seconds}s, interval={interval_seconds}s).")
    print(f"  Output dir: {test_dir}")
    print(f"  Monitors will be named monitor-1, monitor-2, ... with full timestamps.")

    round_num = 0
    while now_local().timestamp() < end:
        round_num += 1
        dt = now_local()
        saved = capture_all_monitors(target_dir=test_dir, dt=dt)
        all_saved.extend(saved)
        print(f"  [{round_num}] Captured {len(saved)} monitor(s) at {format_ts(dt)} -> {test_dir.name}/")
        # Sleep until next slot (respect wall time)
        remaining = end - now_local().timestamp()
        if remaining <= 0:
            break
        sleep_for = min(interval_seconds, max(1, remaining))
        time.sleep(sleep_for)

    print(f"[WorkSnap Test] Done. Total images: {len(all_saved)}")
    print(f"  Location: {test_dir}")
    return all_saved


def get_latest_screenshot_date() -> str | None:
    """Return most recent YYYY-MM-DD that has real (non-test) screenshots, or None."""
    root = get_date_dir("dummy").parent  # screenshots root
    candidates = []
    for p in root.iterdir():
        if p.is_dir() and not p.name.startswith("test-"):
            if list(p.glob("monitor-*.png")):
                candidates.append(p.name)
    return sorted(candidates)[-1] if candidates else None
