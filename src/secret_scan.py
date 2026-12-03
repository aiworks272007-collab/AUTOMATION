"""Pre-commit secret scanner so public repo commits can never leak API keys or tokens."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SCAN_DIRS = [ROOT_DIR / "data", ROOT_DIR / "config", ROOT_DIR / "dashboard", ROOT_DIR / "src"]

PATTERNS = [
    ("Google API Key", re.compile(r"AIza[0-9A-Za-z\-_]{20,}")),
    ("Groq API Key", re.compile(r"gsk_[0-9A-Za-z]{20,}")),
    ("GitHub Classic PAT", re.compile(r"ghp_[0-9A-Za-z]{20,}")),
    ("GitHub Fine-Grained PAT", re.compile(r"github_pat_[0-9A-Za-z_]{20,}")),
    ("Meta/Instagram Token", re.compile(r"EAAG[0-9A-Za-z]{20,}")),
    ("Google OAuth Refresh Token", re.compile(r"1//[0-9A-Za-z\-_]{20,}")),
    ("Private Key Block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]


def scan_repository() -> list[str]:
    findings: list[str] = []
    for base in SCAN_DIRS:
        if not base.exists():
            continue
        for file_path in base.rglob("*"):
            if not file_path.is_file() or file_path.suffix in {".mp4", ".mp3", ".wav", ".png", ".jpg"}:
                continue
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
