"""Small utilities: paths, timestamps, monitor naming, etc."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import NamedTuple


class MonitorInfo(NamedTuple):
    index: int  # 1-based as shown to user
    left: int
    top: int
    width: int
    height: int


def get_tool_root() -> Path:
    """Return the tool's root directory (where screenshots/, reports/, config.json live).

    Strategy:
    - Walk up from this file until we find pyproject.toml or a marker.
    - Fallback to current working directory.
    This makes it work nicely both in editable source layout and when installed.
    """
    here = Path(__file__).resolve()
    for parent in [here.parent] + list(here.parents):
        if (parent / "pyproject.toml").exists() or (parent / "screenshots").exists():
            return parent
    # Last resort: CWD (user is expected to run from tool root or have data there)
    cwd = Path.cwd()
    return cwd


def now_local() -> datetime:
    return datetime.now()


def format_ts(dt: datetime | None = None) -> str:
    if dt is None:
        dt = now_local()
    return dt.strftime("%Y-%m-%d_%H-%M-%S")


def parse_ts_from_filename(name: str) -> datetime | None:
    """Extract timestamp from monitor-N_YYYY-MM-DD_HH-MM-SS.png style names."""
    m = re.search(r"(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})", name)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%Y-%m-%d_%H-%M-%S")
    except ValueError:
        return None


def get_screenshots_root() -> Path:
    root = get_tool_root() / "screenshots"
    root.mkdir(parents=True, exist_ok=True)
    return root


def get_reports_root() -> Path:
    root = get_tool_root() / "reports"
    root.mkdir(parents=True, exist_ok=True)
    return root


def get_logs_root() -> Path:
    root = get_tool_root() / "logs"
    root.mkdir(parents=True, exist_ok=True)
    return root


def get_date_dir(date_str: str) -> Path:
    """Return (and create) screenshots/YYYY-MM-DD/"""
    d = get_screenshots_root() / date_str
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_test_dir() -> Path:
    ts = format_ts()
    d = get_screenshots_root() / f"test-{ts}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_monitor_screenshots(date_dir: Path) -> list[Path]:
    return sorted(date_dir.glob("monitor-*.png"))


def is_test_dir(path: Path) -> bool:
    return path.name.startswith("test-")


def get_report_path(date_str: str) -> Path:
    return get_reports_root() / f"{date_str}.md"


def get_test_report_path(test_dir_name: str) -> Path:
    """Return reports/<test-folder-name>.md for a test capture directory."""
    return get_reports_root() / f"{test_dir_name}.md"


def parse_monitor_index_from_name(name: str) -> int:
    m = re.search(r"monitor-(\d+)", name)
    return int(m.group(1)) if m else 0


def get_valid_monitor_screenshots(directory: Path) -> list[Path]:
    """Return screenshot files that match the expected naming format with parsable timestamp.

    Only files like monitor-1_2026-06-11_14-30-00.png (with valid datetime in name) are returned.
    This is used for strict validation when user explicitly points to a folder.
    """
    valid = []
    for p in sorted(directory.glob("monitor-*.png")):
        if parse_ts_from_filename(p.name) is not None:
            valid.append(p)
    return valid
