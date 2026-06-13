"""State management: enabled flag, runner PID tracking. Very simple file-based."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import psutil

from .utils import get_tool_root


@dataclass
class State:
    enabled: bool = False
    runner_pid: int | None = None
    last_capture_ts: str | None = None  # ISO-ish for display
    last_report_date: str | None = None  # YYYY-MM-DD of last successful analysis
    paused: bool = False
    paused_until: str | None = None  # ISO timestamp if temporarily paused


STATE_FILE = "state.json"


def get_state_path() -> Path:
    return get_tool_root() / STATE_FILE


def load_state() -> State:
    path = get_state_path()
    if not path.exists():
        st = State()
        save_state(st)
        return st
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return State(**data)
    except Exception:
        return State()


def save_state(st: State) -> None:
    path = get_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "enabled": st.enabled,
        "runner_pid": st.runner_pid,
        "last_capture_ts": st.last_capture_ts,
        "last_report_date": st.last_report_date,
    }, indent=2), encoding="utf-8")


def is_enabled() -> bool:
    return load_state().enabled


def set_enabled(enabled: bool) -> None:
    st = load_state()
    st.enabled = bool(enabled)
    save_state(st)


def set_runner_pid(pid: int | None) -> None:
    st = load_state()
    st.runner_pid = pid
    save_state(st)


def get_runner_pid() -> int | None:
    return load_state().runner_pid


def is_runner_alive() -> bool:
    pid = get_runner_pid()
    if not pid:
        return False
    try:
        proc = psutil.Process(pid)
        # Heuristic: command line contains "worksnap" or "run"
        cmd = " ".join(proc.cmdline()).lower()
        return proc.is_running() and ("worksnap" in cmd or "run" in cmd)
    except (psutil.NoSuchProcess, psutil.AccessDenied, Exception):
        return False


def update_last_capture(ts: str) -> None:
    st = load_state()
    st.last_capture_ts = ts
    save_state(st)


def update_last_report(date_str: str) -> None:
    st = load_state()
    st.last_report_date = date_str
    save_state(st)


def get_last_report_date() -> str | None:
    return load_state().last_report_date


def is_paused() -> bool:
    st = load_state()
    if not st.paused:
        return False
    if st.paused_until:
        try:
            until = datetime.fromisoformat(st.paused_until)
            if datetime.now() > until:
                # Auto-resume if time has passed
                set_paused(False)
                return False
        except Exception:
            pass
    return True


def set_paused(paused: bool, minutes: int | None = None):
    st = load_state()
    st.paused = bool(paused)
    if paused and minutes and minutes > 0:
        until = datetime.now() + timedelta(minutes=minutes)
        st.paused_until = until.isoformat()
    else:
        st.paused_until = None
    save_state(st)
