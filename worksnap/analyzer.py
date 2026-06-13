"""Daily analysis: dedup + OCR + (optional local Ollama) -> thorough Markdown report.

Everything is strictly local. Falls back gracefully to heuristics if Ollama unavailable.
"""

from __future__ import annotations

import json
import logging
import shutil
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import imagehash
from PIL import Image

from .config import load_config
from .utils import (
    format_ts,
    get_date_dir,
    get_report_path,
    get_reports_root,
    get_screenshots_root,
    get_test_report_path,
    get_valid_monitor_screenshots,
    is_test_dir,
    list_monitor_screenshots,
    now_local,
    parse_monitor_index_from_name,
    parse_ts_from_filename,
)

logger = logging.getLogger(__name__)


@dataclass
class Shot:
    path: Path
    dt: datetime
    monitor: int
    phash: str | None = None  # perceptual hash string for dedup


def _compute_phash(path: Path) -> str | None:
    try:
        with Image.open(path) as im:
            # average_hash is fast and good enough for idle screen detection
            h = imagehash.average_hash(im)
            return str(h)
    except Exception:
        return None


def _hamming(a: str, b: str) -> int:
    # Hex strings from imagehash; compare as int
    try:
        return bin(int(a, 16) ^ int(b, 16)).count("1")
    except Exception:
        return 999


def _load_shots_from_directory(
    source_dir: Path, sample_minutes: int = 5, require_valid_format: bool = False
) -> list[Shot]:
    """General loader: read monitor-*.png from a directory.

    - For normal dated folders: lenient (falls back to file mtime if name can't be parsed).
    - When require_valid_format=True (user-provided folder via --folder): strict.
      If no files match the expected naming (parsable timestamp), immediately error.

    Applies time-based sampling and perceptual hashing for dedup.
    """
    if require_valid_format:
        raw_paths = get_valid_monitor_screenshots(source_dir)
        if not raw_paths:
            raise ValueError(
                f"No screenshots found in the expected format in '{source_dir}'.\n"
                "Expected files named like: monitor-1_2026-06-11_14-30-00.png (or monitor-2_..., etc.)\n"
                "Aborting report generation."
            )
    else:
        raw_paths = list_monitor_screenshots(source_dir)
        if not raw_paths:
            return []

    shots: list[Shot] = []
    for p in raw_paths:
        # When strict, we already know the timestamp is parsable
        dt = parse_ts_from_filename(p.name) or datetime.fromtimestamp(p.stat().st_mtime)
        mon = parse_monitor_index_from_name(p.name)
        shots.append(Shot(path=p, dt=dt, monitor=mon))

    shots.sort(key=lambda s: (s.dt, s.monitor))

    # Optional coarse time sampling (one representative per N minutes)
    if sample_minutes > 0:
        sampled: list[Shot] = []
        last_bucket = None
        for s in shots:
            bucket = (s.dt.hour, s.dt.minute // sample_minutes)
            if bucket != last_bucket:
                sampled.append(s)
                last_bucket = bucket
        shots = sampled

    # Compute perceptual hashes for dedup
    for s in shots:
        s.phash = _compute_phash(s.path)

    return shots


def load_day_shots(date_str: str, sample_minutes: int = 5) -> list[Shot]:
    """Backward-compatible wrapper for normal daily folders (lenient format)."""
    date_dir = get_date_dir(date_str)
    return _load_shots_from_directory(date_dir, sample_minutes=sample_minutes, require_valid_format=False)


def dedup_shots(shots: list[Shot], max_hamming: int = 8) -> list[Shot]:
    """Remove near-identical consecutive screenshots (idle desktop / same app chrome).

    Keeps the first of each similar run.
    """
    if not shots:
        return shots
    kept: list[Shot] = [shots[0]]
    prev_hash = shots[0].phash
    for s in shots[1:]:
        if prev_hash and s.phash:
            if _hamming(prev_hash, s.phash) > max_hamming:
                kept.append(s)
                prev_hash = s.phash
        else:
            kept.append(s)
            prev_hash = s.phash or prev_hash
    return kept


def build_timeline(shots: list[Shot], ocr_texts: dict[Path, str]) -> list[dict]:
    """Create a simple time-ordered list of events for the report."""
    events = []
    for s in shots:
        txt = (ocr_texts.get(s.path) or "").strip()
        preview = txt[:280].replace("\n", " ") if txt else "(no readable text)"
        events.append({
            "time": s.dt.strftime("%H:%M"),
            "monitor": s.monitor,
            "path": str(s.path.relative_to(get_screenshots_root())),
            "preview": preview,
            "full_text": txt,
        })
    return events


def _keyword_app_guess(text: str) -> list[str]:
    """Very rough local heuristics for common apps / contexts from visible text."""
    t = text.lower()
    guesses = []
    mapping = {
        "code": ["visual studio code", "vscode", "def ", "class ", "import ", "function", "console.log", "git "],
        "browser": ["google", "github", "stackoverflow", "docs.google", "notion.so", "linear.app", "figma.com"],
        "mail": ["inbox", "outlook", "gmail", "subject:", "to:", "cc:"],
        "chat": ["slack", "teams", "discord", "zoom", "meet.google", "webex"],
        "office": ["excel", "powerpoint", "word", "sheet1", "presentation"],
        "design": ["figma", "adobe", "photoshop", "illustrator", "sketch"],
        "terminal": ["powershell", "cmd.exe", "bash", "$ ", "C:\\Users"],
    }
    for app, needles in mapping.items():
        if any(n in t for n in needles):
            guesses.append(app)
    return list(dict.fromkeys(guesses))  # dedup preserve order


def _heuristic_report(label: str, events: list[dict], shots_count_before_dedup: int, is_test: bool = False) -> str:
    """Produce a good structured report using only local data + simple stats. No LLM."""
    title = "Test Capture Analysis Report" if is_test else "Daily Work Report"
    if not events:
        return f"# {title} — {label}\n\nNo screenshots found.\n"

    # Time bucketing (per hour)
    by_hour: dict[int, list[dict]] = defaultdict(list)
    app_counter: Counter = Counter()
    monitor_counter: Counter = Counter()

    for e in events:
        hour = int(e["time"].split(":")[0])
        by_hour[hour].append(e)
        for app in _keyword_app_guess(e["full_text"]):
            app_counter[app] += 1
        monitor_counter[e["monitor"]] += 1

    total_events = len(events)
    hours_active = sorted(by_hour.keys())

    lines: list[str] = []
    lines.append(f"# {title} — {label}\n")
    lines.append("**Generated locally by WorkSnap (heuristic mode — no LLM used).**\n")
    lines.append(f"- Raw screenshots captured (pre-deduplication): {shots_count_before_dedup}")
    lines.append(f"- Distinct activity samples after dedup: {total_events}")
    lines.append(f"- Monitors seen: {dict(monitor_counter)}")
    if app_counter:
        top = ", ".join(f"{a} ({c})" for a, c in app_counter.most_common(6))
        lines.append(f"- Likely contexts (heuristic): {top}")
    lines.append("")

    lines.append("## Timeline by Hour\n")
    for h in hours_active:
        evs = by_hour[h]
        lines.append(f"### {h:02d}:00 – {h:02d}:59 ({len(evs)} samples)")
        # Show a couple of representative previews
        for e in evs[:3]:
            lines.append(f"- **{e['time']}** (monitor {e['monitor']}): {e['preview'][:160]}")
        if len(evs) > 3:
            lines.append(f"  … +{len(evs)-3} more samples in this hour")
        lines.append("")

    lines.append("## Notable Extracted Text (first 8 samples)\n")
    for e in events[:8]:
        if e["full_text"]:
            lines.append(f"**{e['time']} m{e['monitor']}**")
            lines.append("```")
            lines.append(e["full_text"][:600])
            lines.append("```\n")

    lines.append("## Summary (Heuristic)\n")
    lines.append(f"Activity was visible across {len(hours_active)} hour(s) during this {'test capture' if is_test else 'day'}. ")
    lines.append("The most frequently detected contexts were based on on-screen text. ")
    lines.append("Note: Full LLM-powered analysis was not available this time (Ollama server not reachable or configured model not ready at report time). ")
    lines.append("For much richer reports, ensure Ollama is running and the model in config is pulled (the tool will attempt to auto-pull if internet is available). See README for details.\n")

    return "\n".join(lines)


def _ollama_available() -> bool:
    try:
        import ollama  # noqa: F401
        # Quick ping
        ollama.list()
        return True
    except Exception:
        return False


def _call_ollama(model: str, prompt: str, images: list[Path] | None = None) -> str:
    """Call local Ollama. Supports vision if images provided and model is vision-capable."""
    import ollama

    messages = [{"role": "user", "content": prompt}]
    if images:
        # ollama python client accepts list of str paths for images in the message
        img_paths = [str(p) for p in images]
        messages[0]["images"] = img_paths  # type: ignore[index]

    resp = ollama.chat(model=model, messages=messages, stream=False)
    # The response shape is {'message': {'content': '...'}}
    return resp.get("message", {}).get("content", "") or "(empty response from Ollama)"


def _build_llm_prompt(label: str, events: list[dict], is_test: bool = False) -> str:
    """Carefully engineered prompt for thorough, useful report (daily or test capture)."""
    # Condense events into a compact log to stay inside context windows
    log_lines = []
    for e in events:
        log_lines.append(f"[{e['time']} m{e['monitor']}] {e['preview']}")
    log = "\n".join(log_lines)

    context_phrase = "a short test capture session" if is_test else f"one workday ({label})"
    title = "Test Capture Analysis Report" if is_test else "Daily Work Report"

    return f"""You are an expert, privacy-respecting productivity analyst.

A user has allowed you to analyze timestamped OCR text extracted from screenshots of ALL their monitors throughout {context_phrase} (label: {label}).

Your job: produce a THOROUGH, intelligent, professional report in clean Markdown.

Rules:
- Everything is local. Be factual but insightful.
- Infer projects, tasks, apps, context switches, deep work vs fragmented time.
- Note any visible code, documents, websites, meetings, design work, communication.
- Estimate focus periods and major activity blocks.
- Be specific where the text allows (file names, function names, repo names, ticket numbers, email subjects, etc.).
- If data is sparse, say so clearly.
- Structure the output exactly like this (use the headings):

# {title} — {label}

## Executive Summary
(2-4 sentences of the overall period)

## Activity Timeline
(Use time blocks. For each block: time range, primary activities, apps/contexts, notes from visible content. Be concrete.)

## Applications & Websites
(Bullet list of detected apps, tools, sites with rough time spent or frequency. Group browsers vs editors vs communication.)

## Key Projects & Tasks
(What the user appears to have worked on. Quote or reference specific visible artifacts when possible.)

## Context Switches & Breaks
(Periods of rapid switching, long idle, meetings, etc.)

## Observations & Insights
(What patterns stand out? Deep work stretches? Distraction sources? Good focus areas?)

## Raw Evidence Excerpts
(2-4 short verbatim interesting text blocks from the OCR with their timestamps.)

Use the following timestamped OCR log (already heavily condensed and deduplicated) as your primary source:

{log}

If the log is very short or uninformative, state the limitations clearly rather than hallucinating.
"""


def generate_report(
    date_str: str | None = None,
    force: bool = False,
    fast: bool = False,
    screenshots_dir: Path | None = None,
    require_valid_format: bool = False,
) -> Path:
    """Main entrypoint. Produces the report file and returns its path.

    Normal usage:
      - generate_report() or generate_report("2026-06-11")

    For test mode or arbitrary folder with ready screenshots:
      - generate_report(screenshots_dir=some_folder, force=True)
      - Use require_valid_format=True when the user explicitly provided the folder
        (via CLI --folder). This enforces the monitor-N_YYYY-...png naming strictly.

    When screenshots_dir is provided:
      - It is used directly.
      - Report filename is based on the directory name (reports/<name>.md).
      - State updates and retention cleanup are skipped (ad-hoc analysis).
    """
    cfg = load_config()
    is_test_run = False
    label: str

    if screenshots_dir is not None:
        source_dir = screenshots_dir
        is_test_run = is_test_dir(source_dir)
        label = source_dir.name
        if is_test_run:
            report_path = get_test_report_path(label)
        else:
            # For a non-test custom dir, fall back to using its name as the report stem
            report_path = get_reports_root() / f"{label}.md"
    else:
        if date_str is None:
            date_str = now_local().strftime("%Y-%m-%d")
        label = date_str
        source_dir = get_date_dir(date_str)
        report_path = get_report_path(date_str)

    if report_path.exists() and not force:
        logger.info("Report already exists for %s: %s", label, report_path)
        return report_path

    # Early strict validation for user-provided folders (before printing "Generating...")
    if require_valid_format and screenshots_dir is not None:
        valid = get_valid_monitor_screenshots(source_dir)
        if not valid:
            raise ValueError(
                f"No screenshots found in the expected format in '{source_dir}'.\n"
                "Expected files named like: monitor-1_2026-06-11_14-30-00.png (or monitor-2_..., etc.)\n"
                "Aborting report generation."
            )

    prefix = "Test capture" if is_test_run else ("Custom folder" if screenshots_dir is not None else "Daily")
    print(f"[WorkSnap] Generating {prefix} report for {label}...")

    sample = cfg.sample_minutes_for_analysis if fast else max(1, cfg.sample_minutes_for_analysis // 2)

    # For test captures (usually short), be more aggressive about keeping samples
    if is_test_run:
        sample = 0 if not fast else 1

    if screenshots_dir is not None:
        # Validation already done above for require_valid_format=True
        shots = _load_shots_from_directory(
            source_dir, sample_minutes=sample, require_valid_format=False
        )
    else:
        shots = load_day_shots(label, sample_minutes=sample)

    if not shots:
        title = "Test Capture Analysis Report" if is_test_run else "Daily Work Report"
        report_path.write_text(f"# {title} — {label}\n\nNo activity captured.\n", encoding="utf-8")
        return report_path

    before = len(shots)
    kept = dedup_shots(shots)
    print(f"  Loaded {before} samples → {len(kept)} after time-sampling + perceptual dedup")

    # OCR the kept shots (this is the expensive local step)
    try:
        from .ocr import ocr_batch
        ocr_map = ocr_batch([s.path for s in kept])
    except (ImportError, ModuleNotFoundError) as import_err:
        if "easyocr" in str(import_err).lower() or "ocr" in str(import_err).lower():
            raise RuntimeError(
                "EasyOCR (and its dependencies) is required for report generation.\n"
                "\n"
                "Best fix (recommended): From the worksnap directory run:\n"
                "    worksnap setup\n\n"
                "This one command handles the installation and model download using your current Python.\n"
                "It is designed to make the tool as self-contained as possible.\n"
                "\n"
                "After setup, you should not need manual pip commands or separate model steps.\n"
                "\n"
                "For pure capture only (no analysis): worksnap test --no-report"
            ) from import_err
        raise

    events = build_timeline(kept, ocr_map)

    # Optionally pick a handful of actual images for vision LLM
    vision_images: list[Path] = []
    if cfg.use_vision and len(kept) > 0:
        step = max(1, len(kept) // 6)
        vision_images = [kept[i].path for i in range(0, len(kept), step)][:6]

    report_md: str

    if _ollama_available():
        model = cfg.ollama_model
        print(f"  Ollama detected — using model '{model}' for intelligent synthesis.")

        # Attempt to auto-pull the model if not present (to make it "just work")
        try:
            import ollama
            available = [m.get("name", "") for m in ollama.list().get("models", [])]
            if not any(m == model or m.startswith(f"{model}:") for m in available):
                print(f"  Model '{model}' not found locally. Pulling it now (one-time, may take several minutes)...")
                ollama.pull(model)
                print(f"  Successfully pulled '{model}'.")
        except Exception as pull_err:
            logger.warning(f"Could not auto-pull model '{model}': {pull_err}")
            # Will likely fail in chat and fall back

        try:
            prompt = _build_llm_prompt(label, events, is_test=is_test_run)
            llm_out = _call_ollama(model, prompt, images=vision_images if cfg.use_vision else None)
            title = "Test Capture Analysis Report" if is_test_run else "Daily Work Report"
            header = f"# {title} — {label}\n\n**Generated with local Ollama model `{model}` (fully on-device).**\n\n"
            report_md = header + llm_out.strip() + "\n\n---\n\n## Source Data Summary\n"
            report_md += f"- Samples after dedup: {len(events)}\n"
            report_md += f"- Vision images sent to model: {len(vision_images) if cfg.use_vision else 0}\n"
        except Exception as exc:
            logger.exception("Ollama call failed after attempting pull, falling back to heuristic: %s", exc)
            report_md = _heuristic_report(label, events, before, is_test=is_test_run)
    else:
        print("  Ollama not reachable — using high-quality local heuristic report.")
        report_md = _heuristic_report(label, events, before, is_test=is_test_run)

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report_md, encoding="utf-8")
    print(f"  Report written: {report_path}")

    # Only update global state + run retention for normal calendar-day reports.
    # Custom folders (including test- dirs) are ad-hoc and should not affect daily state.
    is_ad_hoc = screenshots_dir is not None
    if not is_ad_hoc:
        from .state import update_last_report
        update_last_report(label)
        _run_retention_cleanup(cfg.retention_days)

    return report_path


def _run_retention_cleanup(retention_days: int) -> None:
    """Delete old dated screenshot directories (that have reports) older than retention_days."""
    if retention_days <= 0:
        return
    cutoff = (now_local() - timedelta(days=retention_days)).date()
    shots_root = get_screenshots_root()
    reports_root = get_reports_root()

    for dated_dir in list(shots_root.iterdir()):
        if not dated_dir.is_dir() or is_test_dir(dated_dir):
            continue
        try:
            dir_date = datetime.strptime(dated_dir.name, "%Y-%m-%d").date()
        except ValueError:
            continue
        if dir_date >= cutoff:
            continue
        # Only delete if we have (or had) a report for it
        report = reports_root / f"{dated_dir.name}.md"
        if report.exists():
            try:
                shutil.rmtree(dated_dir)
                logger.info("Cleaned old screenshots: %s", dated_dir)
            except Exception as exc:
                logger.warning("Could not remove %s: %s", dated_dir, exc)
