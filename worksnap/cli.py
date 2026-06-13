"""Typer CLI for WorkSnap. Simple, friendly commands as requested."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import psutil
import typer
from rich import print as rprint
from rich.console import Console
from rich.table import Table

# Heavy imports are done lazily inside the commands that need them (test/status/report etc.)
# This lets `worksnap test` and light commands work without pulling EasyOCR/torch/ollama.
from .capture import enumerate_monitors
from .config import load_config, update_config
from .state import (
    get_runner_pid,
    is_enabled,
    is_paused,
    is_runner_alive,
    load_state,
    set_enabled,
    set_paused,
    set_runner_pid,
)
from .utils import (
    get_date_dir,
    get_report_path,
    get_reports_root,
    get_screenshots_root,
    get_tool_root,
)

app = typer.Typer(
    name="worksnap",
    help="Local-only multi-monitor screenshot capture + intelligent daily work reports (6 PM).",
    add_completion=False,
    rich_markup_mode="rich",
)
console = Console()


def _print_status() -> None:
    st = load_state()
    cfg = load_config()
    root = get_tool_root()

    rprint(f"[bold]WorkSnap status[/bold]  (root: {root})")
    rprint(f"  Enabled: {'[green]YES[/green]' if st.enabled else '[red]NO[/red]'}")
    alive = is_runner_alive()
    pid = get_runner_pid()
    rprint(f"  Runner:  {'[green]RUNNING[/green]' if alive else '[yellow]STOPPED[/yellow]'} (pid={pid})")

    if is_paused():
        rprint("  Paused:  [yellow]YES[/yellow] (use `worksnap resume` to continue)")
    else:
        rprint("  Paused:  [green]NO[/green]")

    rprint(f"  Interval: {cfg.screenshot_interval_minutes} min")
    rprint(f"  Analysis hour: {cfg.analysis_hour}:00 local")
    rprint(f"  Retention: {cfg.retention_days} days")
    rprint(f"  Ollama model: {cfg.ollama_model} (use_vision={cfg.use_vision})")

    # Recent activity
    last_date = None
    try:
        shots_root = get_screenshots_root()
        for p in sorted(shots_root.iterdir(), reverse=True):
            if p.is_dir() and not p.name.startswith("test-"):
                last_date = p.name
                break
    except Exception:
        pass
    rprint(f"  Latest screenshot day: {last_date or 'none'}")

    last_report = st.last_report_date
    rprint(f"  Last report date: {last_report or 'none'}")

    # Monitors
    try:
        mons = enumerate_monitors()
        rprint(f"  Monitors detected right now: {len(mons)}")
        for m in mons:
            rprint(f"    - monitor-{m.index}: {m.width}x{m.height} @ ({m.left},{m.top})")
    except Exception as e:
        rprint(f"  [yellow]Monitor detection issue:[/yellow] {e}")

    rprint(f"  Screenshots: {get_screenshots_root()}")
    rprint(f"  Reports:     {get_reports_root()}")


@app.command()
def status():
    """Show current state, runner health, config, and monitors."""
    _print_status()


@app.command()
def enable():
    """Enable the tool (captures + scheduled analysis will run when started)."""
    set_enabled(True)
    rprint("[green]WorkSnap enabled.[/green] Use 'worksnap start' to launch the background capturer.")


@app.command()
def disable():
    """Disable the tool. Stops future captures and analysis (current runner can be stopped with 'stop')."""
    set_enabled(False)
    rprint("[yellow]WorkSnap disabled.[/yellow] Existing runner (if any) will notice on next loop.")


@app.command()
def start(foreground: bool = typer.Option(False, "--foreground", "-f", help="Run in foreground instead of detached.")):
    """Launch the background screenshot + analysis runner (respects enabled and paused state)."""
    if not is_enabled():
        rprint("[red]Tool is disabled.[/red] Run 'worksnap enable' first.")
        raise typer.Exit(1)

    if is_paused():
        rprint("[yellow]WorkSnap is currently paused.[/yellow] Use `worksnap resume` to continue.")
        raise typer.Exit(1)

    if is_runner_alive():
        rprint("[green]Runner is already alive.[/green]")
        return

    root = get_tool_root()
    python = sys.executable

    if foreground:
        rprint("[cyan]Starting runner in FOREGROUND (Ctrl-C to stop)...[/cyan]")
        # Import here to avoid circulars in some packaging cases
        from .runner import run_forever
        run_forever()
        return

    # Detached launch (Windows-friendly)
    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS  # type: ignore[attr-defined]

    cmd = [python, "-m", "worksnap.runner"]
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(root),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        set_runner_pid(proc.pid)
        rprint(f"[green]Runner launched[/green] (detached, pid={proc.pid}).")
        rprint("Use 'worksnap status' or check logs/ for activity.")
    except Exception as exc:
        rprint(f"[red]Failed to launch runner:[/red] {exc}")
        raise typer.Exit(1)


@app.command()
def stop():
    """Stop the background runner (by stored PID)."""
    pid = get_runner_pid()
    if not pid:
        rprint("[yellow]No runner PID recorded.[/yellow]")
        return

    try:
        p = psutil.Process(pid)
        p.terminate()
        try:
            p.wait(timeout=3)
        except psutil.TimeoutExpired:
            p.kill()
        rprint(f"[green]Runner (pid={pid}) stopped.[/green]")
    except psutil.NoSuchProcess:
        rprint("[yellow]Process already gone.[/yellow]")
    except Exception as exc:
        rprint(f"[red]Error stopping:[/red] {exc}")
    finally:
        set_runner_pid(None)


@app.command()
def test(
    duration: int = typer.Option(600, "--duration", "-d", help="Duration in seconds (default 10 minutes = 600)"),
    interval: int = typer.Option(30, "--interval", "-i", help="Seconds between captures (default 30)"),
    no_report: bool = typer.Option(
        False,
        "--no-report",
        "--skip-report",
        help="Capture screenshots only and skip generating the analysis report afterward.",
    ),
):
    """Test mode: capture every N seconds for M seconds across ALL monitors, then stop.

    By default, after the capture finishes, an analysis report is automatically generated
    for the test data (using the same local OCR + optional Ollama pipeline as daily reports).

    Screenshots are saved into a dedicated `screenshots/test-*/` folder.
    The report (if generated) is saved as `reports/<same-test-folder-name>.md`.

    Use --no-report to perform pure capture (original behavior).
    """
    from .capture import capture_test_round

    rprint("[bold cyan]WorkSnap TEST CAPTURE[/bold cyan]")
    rprint(f"Duration: {duration}s | Interval: {interval}s")
    if no_report:
        rprint("[yellow]--no-report: Analysis will be skipped.[/yellow]")
    else:
        rprint("[green]A report will be generated after capture (use --no-report to skip).[/green]")

    paths = capture_test_round(duration_seconds=duration, interval_seconds=interval)

    if paths:
        rprint(f"\n[green]Test complete.[/green] {len(paths)} images saved.")
        test_dir = paths[0].parent
        rprint(f"  Screenshots: {test_dir}")

        if not no_report:
            try:
                from .analyzer import generate_report
                rprint("\n[cyan]Generating analysis report for the test capture...[/cyan]")
                # For short test runs, use minimal sampling so most/all captured frames are analyzed
                report_path = generate_report(screenshots_dir=test_dir, force=True, fast=False)
                rprint(f"[green]Report generated:[/green] {report_path}")
            except RuntimeError as exc:
                # The RuntimeError from ocr.py / analyzer now contains full Windows-friendly instructions
                rprint(f"[red]{exc}[/red]")
            except Exception as exc:
                rprint(f"[red]Report generation after test failed:[/red] {exc}")

        rprint("\nExample screenshot files:")
        for p in paths[:4]:
            rprint(f"  {p}")
        if len(paths) > 4:
            rprint(f"  ... and {len(paths)-4} more")
    else:
        rprint("[yellow]No images captured (unexpected).[/yellow]")


@app.command()
def report(
    date: str | None = typer.Option(None, "--date", help="YYYY-MM-DD (defaults to today). Mutually exclusive with --folder."),
    folder: Path | None = typer.Option(
        None,
        "--folder",
        "-F",
        help="Path to a folder that already contains screenshots in the expected format (monitor-N_YYYY-MM-DD_HH-MM-SS.png). "
             "Generates a report directly from these files. Mutually exclusive with --date.",
        exists=True,
        file_okay=False,
        dir_okay=True,
        resolve_path=True,
    ),
    force: bool = typer.Option(False, "--force", "-f", help="Overwrite existing report"),
    fast: bool = typer.Option(False, "--fast", help="Use coarser sampling (faster, less detail)"),
):
    """Generate (or re-generate) the analysis report.

    - By default or with --date: for a calendar day (looks in screenshots/YYYY-MM-DD/).
    - With --folder: analyze any folder you point at that contains ready screenshots.
      The folder must contain files following the naming convention, otherwise it will error immediately.

    This can be used for test captures, manual dumps, or any pre-existing set of screenshots.
    """
    from .analyzer import generate_report

    if date and folder:
        rprint("[red]--date and --folder are mutually exclusive. Use only one.[/red]")
        raise typer.Exit(1)

    if date:
        # Basic validation
        try:
            datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            rprint("[red]Invalid date. Use YYYY-MM-DD.[/red]")
            raise typer.Exit(1)

    try:
        if folder:
            rprint(f"[cyan]Generating report from custom folder:[/cyan] {folder}")
            path = generate_report(
                screenshots_dir=folder,
                force=force,
                fast=fast,
                require_valid_format=True,   # Strict: must match expected monitor-*.png naming
            )
        else:
            path = generate_report(date_str=date, force=force, fast=fast)

        rprint(f"[green]Report ready:[/green] {path}")

        # Show first few lines of the generated report
        try:
            head = path.read_text(encoding="utf-8").splitlines()[:12]
            rprint("\n[dim]Preview:[/dim]")
            for line in head:
                rprint(f"  {line}")
        except Exception:
            pass
    except ValueError as ve:
        # Strict format validation error from --folder
        rprint(f"[red]{ve}[/red]")
        raise typer.Exit(1)
    except Exception as exc:
        rprint(f"[red]Report generation failed:[/red] {exc}")
        raise typer.Exit(1)


@app.command()
def config(
    action: str | None = typer.Argument(None, help="get, set, list, or a config key"),
    key: str | None = typer.Argument(None, help="Config key (for get/set)"),
    value: str | None = typer.Argument(None, help="Value (for set)"),
    set_value: str | None = typer.Option(None, "--set", help="Value to set (alternative syntax)"),
    list_all: bool = typer.Option(False, "--list", "-l", help="List all configuration"),
):
    """View or change configuration (persisted in config.json).

    Supported (all of these work):
      worksnap config
      worksnap config --list
      worksnap config list

      worksnap config ollama_model
      worksnap config get ollama_model

      worksnap config set ollama_model llama3.2
      worksnap config ollama_model --set llama3.2
    """
    # Normalize "list" action
    if action in (None, "list") and key is None and not list_all:
        if action == "list" or list_all or (action is None and key is None and value is None and set_value is None):
            cfg = load_config()
            rprint(cfg)
            return

    # Handle list via flag or action
    if list_all or action == "list":
        cfg = load_config()
        rprint(cfg)
        return

    # Normalize get/set
    actual_key = None
    actual_value = None
    is_get = False
    is_set = False

    if action == "get":
        is_get = True
        actual_key = key
    elif action == "set":
        is_set = True
        actual_key = key
        actual_value = value
    elif action and key is None and value is None and set_value is None:
        # Backward compat: `config KEY` means show KEY
        actual_key = action
        is_get = True
    else:
        actual_key = key or action
        actual_value = value or set_value

    if actual_key and (actual_value is not None or is_set or set_value is not None):
        # Set path
        val_to_set = actual_value or set_value or value
        if val_to_set is None:
            rprint("[red]No value provided to set.[/red]")
            raise typer.Exit(1)
        try:
            new_cfg = update_config(actual_key, val_to_set)
            rprint(f"[green]Updated[/green] {actual_key} = {getattr(new_cfg, actual_key)}")
        except Exception as exc:
            rprint(f"[red]Failed to set {actual_key}:[/red] {exc}")
            raise typer.Exit(1)
        return

    if actual_key:
        # Get / show path
        cfg = load_config()
        if hasattr(cfg, actual_key):
            rprint(f"{actual_key} = {getattr(cfg, actual_key)}")
        else:
            rprint(f"[red]Unknown key '{actual_key}'.[/red] Use `worksnap config` (no args) to see available keys.")
            raise typer.Exit(1)
        return

    # Fallback to list
    cfg = load_config()
    rprint(cfg)


@app.command()
def pause(
    minutes: int | None = typer.Argument(None, help="Pause for this many minutes (optional). Pauses until `resume` if omitted."),
):
    """Temporarily pause capturing (e.g. during sensitive work or meetings).

    Examples:
      worksnap pause          # pause until you run `resume`
      worksnap pause 45       # pause for 45 minutes, then auto-resume
    """
    set_paused(True, minutes)
    if minutes and minutes > 0:
        until = datetime.now() + timedelta(minutes=minutes)
        rprint(f"[yellow]WorkSnap paused for {minutes} minutes (until ~{until.strftime('%H:%M')}).[/yellow]")
        rprint("It will auto-resume after the time elapses, or use `worksnap resume` to unpause early.")
    else:
        rprint("[yellow]WorkSnap paused until you run `worksnap resume`.[/yellow]")


@app.command()
def resume():
    """Resume capturing after a pause."""
    set_paused(False)
    rprint("[green]WorkSnap resumed.[/green]")


@app.command(hidden=True)
def run():
    """Internal: the actual long-running loop. Launched by 'start' and by scheduled tasks."""
    from .runner import run_forever
    run_forever()


@app.command("download-models")
def download_models():
    """One-time command: download EasyOCR models (requires internet).

    Run this **once while online**. After success, reports work fully offline.
    """
    rprint("[cyan]Downloading EasyOCR models (~100-300 MB, one time only)...[/cyan]")
    try:
        from .ocr import get_reader
        get_reader()
        rprint("[green]✓ Models cached locally. Future reports will work offline.[/green]")
    except RuntimeError as exc:
        rprint(f"[red]{exc}[/red]")
        raise typer.Exit(1)
    except Exception as exc:
        rprint(f"[red]Download failed:[/red] {exc}")
        raise typer.Exit(1)


@app.command("setup")
def setup():
    """One-command first-time / recovery setup (strongly recommended).

    This makes the tool as self-contained as possible for your current Python:

    1. Ensures the package is properly installed (`pip install -e .` using the
       current Python — avoids "pip not recognized" and missing-dep problems).
    2. Downloads the EasyOCR models if they are not yet cached (one-time,
       requires internet the first time).

    After `worksnap setup` succeeds, you should not need to manually run pip,
    create venvs specifically for this, or remember separate steps. The tool
    becomes much closer to "clone → run setup → use".

    The command is idempotent — you can safely run it again later and it will
    do nothing harmful (and usually finish very quickly once models are cached).

    One-time setup steps are acceptable; ongoing tweaking is not.
    """
    import subprocess
    import sys

    rprint("[bold cyan]WorkSnap Setup[/bold cyan]")
    rprint("Using current Python to make everything self-contained.\n")
    python_exe = sys.executable
    rprint(f"Python: {python_exe}\n")

    # 1. Make sure the tool itself is installed in this environment
    rprint("[1/2] Ensuring the package is installed (python -m pip install -e .) ...")
    try:
        subprocess.check_call([python_exe, "-m", "pip", "install", "-e", "."])
        rprint("[green]✓ Package ready.[/green]")
    except subprocess.CalledProcessError:
        rprint("[red]Package installation step failed.[/red]")
        rprint("You may need to run this manually once:")
        rprint(f"    {python_exe} -m pip install -e .")
        raise typer.Exit(1)

    # 2. Ensure models are present (the part that previously surprised users)
    rprint("\n[2/2] Checking EasyOCR models...")
    try:
        # Force fresh import in case the pip step just made things available
        import importlib
        import worksnap.ocr as ocr_module
        importlib.reload(ocr_module)
        from worksnap.ocr import get_reader

        # Idempotency: 
        # - If models are already cached locally → this returns almost instantly, no network.
        # - If models are missing but we have internet → EasyOCR will download them now.
        # - If models are missing and offline → raises our clear error message.
        get_reader()

        rprint("[green]✓ Models are available (fast path if they were already cached).[/green]")

    except RuntimeError as exc:
        rprint(f"[red]{exc}[/red]")
        raise typer.Exit(1)
    except Exception as exc:
        rprint(f"[red]Model initialization failed:[/red] {exc}")
        raise typer.Exit(1)

    rprint("\n[bold green]Setup finished.[/bold green]")
    rprint("The tool should now be much more self-contained.")
    rprint("You can safely re-run `worksnap setup` any time — it is idempotent.")
    rprint("Test with:")
    rprint("  worksnap status")
    rprint("  worksnap test")
    rprint("\nAfter models are cached, normal use (including reports) requires no network.")


if __name__ == "__main__":
    app()
