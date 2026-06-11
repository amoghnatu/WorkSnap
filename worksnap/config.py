"""Configuration management for WorkSnap. Local JSON file in tool root."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .utils import get_tool_root


@dataclass
class Config:
    screenshot_interval_minutes: int = 2
    analysis_hour: int = 18  # 6 PM local
    retention_days: int = 7
    ollama_model: str = "llama3.2"
    use_vision: bool = False  # Set True + ollama pull llava (or similar) for image-aware analysis
    use_gpu: bool = True  # Use GPU for OCR (EasyOCR) if available. Greatly reduces CPU load and time.
    ocr_languages: list[str] = field(default_factory=lambda: ["en"])
    # Advanced
    max_ocr_images_per_analysis: int | None = None  # None = all (after dedup)
    sample_minutes_for_analysis: int = 5  # When sampling to reduce load: one shot ~every N minutes


CONFIG_FILE = "config.json"


def get_config_path() -> Path:
    return get_tool_root() / CONFIG_FILE


def load_config() -> Config:
    path = get_config_path()
    if not path.exists():
        cfg = Config()
        save_config(cfg)
        return cfg
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        # Only take known fields
        known = {f.name for f in Config.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in known}
        return Config(**filtered)
    except Exception:
        # Corrupt or partial -> return defaults (don't lose user data)
        return Config()


def save_config(cfg: Config) -> None:
    path = get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = asdict(cfg)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def update_config(key: str, value: Any) -> Config:
    cfg = load_config()
    if not hasattr(cfg, key):
        raise KeyError(f"Unknown config key: {key}")
    # Coerce a few types
    if key in {"screenshot_interval_minutes", "analysis_hour", "retention_days", "sample_minutes_for_analysis"}:
        value = int(value)
    elif key in {"use_vision", "use_gpu"}:
        value = bool(value) if not isinstance(value, bool) else value
    elif key == "ocr_languages":
        if isinstance(value, str):
            value = [v.strip() for v in value.split(",") if v.strip()]
    setattr(cfg, key, value)
    save_config(cfg)
    return cfg
