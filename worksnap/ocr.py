"""EasyOCR wrapper. Lazy initialization, local-only, configurable languages."""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

from .config import load_config

logger = logging.getLogger(__name__)

# We keep a module-level reader so it is initialized only once per process.
_reader: easyocr.Reader | None = None


def get_reader():
    """Return a (cached) EasyOCR Reader for configured languages. Heavy init happens here once.

    Models are downloaded on first use (one-time, requires internet). After that they
    live in the local EasyOCR cache (~/.EasyOCR) and no network is needed.
    """
    global _reader
    if _reader is not None:
        return _reader

    try:
        import easyocr
    except (ImportError, ModuleNotFoundError) as e:
        raise RuntimeError(
            "easyocr package (or its dependencies) is not installed.\n\n"
            "Best fix: cd to the worksnap directory and run:\n"
            "    worksnap setup\n\n"
            "This single command handles installation + model download using your current Python.\n"
            "It is the recommended way to make the tool self-contained."
        ) from e

    cfg = load_config()
    langs = cfg.ocr_languages or ["en"]

    # Determine GPU usage: respect user config, but only if CUDA is actually available
    try:
        import torch
        has_gpu = bool(cfg.use_gpu and torch.cuda.is_available())
        if has_gpu:
            logger.info("GPU detected (CUDA available). EasyOCR will use GPU to reduce CPU load.")
        else:
            if cfg.use_gpu:
                logger.info("No CUDA GPU detected (or use_gpu disabled in config). Falling back to CPU for OCR (will use significant CPU).")
            else:
                logger.info("use_gpu is disabled in config. Using CPU for OCR.")
    except Exception:
        has_gpu = False
        logger.info("Could not check for GPU (torch not fully available?). Using CPU for OCR.")

    try:
        logger.info("Initializing EasyOCR (languages=%s, gpu=%s).", langs, has_gpu)
        # First run will download models if they are not cached locally.
        # We set verbose=False to reduce noise, but EasyOCR still prints its own
        # "Downloading detection model..." messages when it actually fetches.
        _reader = easyocr.Reader(langs, gpu=has_gpu, verbose=False)
    except Exception as exc:
        # Common case: first run with no internet → urlopen / getaddrinfo errors
        msg = str(exc).lower()
        if any(x in msg for x in ("urlopen", "getaddrinfo", "connection", "network", "download", "timeout")):
            raise RuntimeError(
                "EasyOCR models have not been downloaded yet (one-time ~100-300 MB step).\n\n"
                "Best action: Run this while you have internet:\n"
                "    worksnap setup\n\n"
                "(Or the more targeted `worksnap download-models`).\n\n"
                "After the models are cached locally in ~/.EasyOCR, the tool works fully offline.\n"
                "No user data or screenshots are ever sent anywhere."
            ) from exc
        # Some other initialization failure
        raise RuntimeError(
            f"Failed to initialize EasyOCR: {exc}\n\n"
            "If this is a network/download error, connect to the internet once and run:\n"
            "    worksnap download-models"
        ) from exc

    logger.info("EasyOCR ready. Models are now cached locally. (gpu=%s)", has_gpu)
    return _reader


def ocr_image(path: Path | str) -> str:
    """Run OCR on a single image path. Returns concatenated text (newlines between blocks)."""
    reader = get_reader()
    try:
        results: list[list[Any]] = reader.readtext(str(path), detail=0)  # detail=0 -> just strings
        text = "\n".join(str(r) for r in results if r and str(r).strip())
        return text.strip()
    except Exception as exc:
        logger.warning("OCR failed on %s: %s", path, exc)
        return ""


def ocr_batch(paths: list[Path], show_progress: bool = True) -> dict[Path, str]:
    """OCR many images. Returns mapping path -> extracted text."""
    out: dict[Path, str] = {}
    total = len(paths)
    for i, p in enumerate(paths, 1):
        if show_progress:
            print(f"  OCR [{i}/{total}] {p.name}")
        txt = ocr_image(p)
        out[p] = txt
    return out
