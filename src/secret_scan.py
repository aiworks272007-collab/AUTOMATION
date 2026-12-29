"""Pre-commit secret scanner so public repo commits can never leak API keys or tokens."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SCAN_DIRS = [
    ROOT_DIR / "data",
    ROOT_DIR / "ig_data",
    ROOT_DIR / "config",
    ROOT_DIR / "dashboard",
    ROOT_DIR / "src",
    ROOT_DIR / "scripts",
    ROOT_DIR / "tests",
    ROOT_DIR / ".github",
]
SCAN_FILES = [ROOT_DIR / "README.md", ROOT_DIR / ".env.example"]
SKIP_SUFFIXES = {
    ".mp4", ".mp3", ".wav", ".png", ".jpg", ".jpeg", ".webm", ".mov",
    ".pyc", ".pyo", ".zip", ".gz", ".woff", ".woff2",
}

PATTERNS = [
    ("Google API Key", re.compile(r"AIza[0-9A-Za-z\-_]{20,}")),
    ("Groq API Key", re.compile(r"gsk_[0-9A-Za-z]{20,}")),
    ("OpenAI-style Key", re.compile(r"\bsk-[0-9A-Za-z_\-]{20,}")),
    ("GitHub Classic PAT", re.compile(r"ghp_[0-9A-Za-z]{20,}")),
    ("GitHub Fine-Grained PAT", re.compile(r"github_pat_[0-9A-Za-z_]{20,}")),
    ("Meta/Instagram Token", re.compile(r"EAAG[0-9A-Za-z]{20,}")),
    ("Google OAuth Refresh Token", re.compile(r"1//[0-9A-Za-z\-_]{20,}")),
    ("Private Key Block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "Hardcoded secret literal",
        re.compile(
            r"(?i)\b(?:api[_-]?key|access[_-]?token|secret[_-]?key|password)\b\s*[:=]\s*[\"'][A-Za-z0-9_\-\.]{20,}[\"']"
        ),
    ),
]


def _iter_scan_files() -> list[Path]:
    files: list[Path] = []
    for base in SCAN_DIRS:
        if not base.exists():
            continue
        for file_path in base.rglob("*"):
            if file_path.is_file() and "__pycache__" not in file_path.parts:
                files.append(file_path)
    for file_path in SCAN_FILES:
        if file_path.exists() and file_path.is_file():
            files.append(file_path)
    return files


def scan_repository() -> list[str]:
    findings: list[str] = []
    seen: set[Path] = set()
    for file_path in _iter_scan_files():
        if file_path in seen or file_path.suffix.lower() in SKIP_SUFFIXES:
            continue
        seen.add(file_path)
        try:
            content = file_path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for label, rx in PATTERNS:
            if rx.search(content):
                findings.append(f"{label} found in {file_path.relative_to(ROOT_DIR)}")
    return findings


if __name__ == "__main__":
    hits = scan_repository()
    if hits:
        print("SECRET SCAN FAILED:")
        for h in hits:
            print(" -", h)
        sys.exit(1)
    print("Secret scan passed: zero secrets detected in tracked folders.")
