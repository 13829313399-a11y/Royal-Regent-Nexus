"""Configure the existing OCR engines and language data."""
from __future__ import annotations

import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from app.services.carton_mark_types import TESSERACT_CANDIDATE_PATHS


@lru_cache(maxsize=1)
def find_tesseract_cmd() -> str:
    env_cmd = os.getenv("TESSERACT_CMD", "").strip()
    if env_cmd and Path(env_cmd).exists():
        return env_cmd

    path_cmd = shutil.which("tesseract")
    if path_cmd:
        return path_cmd

    for candidate in TESSERACT_CANDIDATE_PATHS:
        if candidate.exists():
            return str(candidate)

    return ""


@lru_cache(maxsize=8)
def get_tesseract_languages(tesseract_cmd: str) -> tuple[str, ...]:
    try:
        completed = subprocess.run(
            [tesseract_cmd, "--list-langs"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except Exception:
        return ()

    languages = []
    for line in f"{completed.stdout}\n{completed.stderr}".splitlines():
        value = line.strip()
        if not value or value.startswith("List of available"):
            continue
        languages.append(value)

    return tuple(languages)


def select_tesseract_language(tesseract_cmd: str) -> str:
    languages = set(get_tesseract_languages(tesseract_cmd))
    if "eng" in languages and "chi_sim" in languages:
        return "eng+chi_sim"
    if "eng" in languages:
        return "eng"

    for language in languages:
        if language != "osd":
            return language

    return "eng"


def configure_tesseract(pytesseract_module) -> tuple[str, str]:
    tesseract_cmd = find_tesseract_cmd()
    if not tesseract_cmd:
        return "", ""

    pytesseract_module.pytesseract.tesseract_cmd = tesseract_cmd
    return tesseract_cmd, select_tesseract_language(tesseract_cmd)


def missing_tesseract_message() -> str:
    checked_paths = "、".join(str(path) for path in TESSERACT_CANDIDATE_PATHS)
    return f"未找到 tesseract.exe。已检查 PATH、TESSERACT_CMD 和 {checked_paths}。"


@lru_cache(maxsize=1)
def get_rapidocr_engine():
    try:
        from rapidocr import RapidOCR  # type: ignore

        return RapidOCR()
    except Exception:
        return None
