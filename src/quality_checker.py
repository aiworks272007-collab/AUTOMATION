"""Employee 5: Quality Checker — enforces specs, safety, claims, profanity, and copyright rules."""

from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path
from typing import Any

import imageio_ffmpeg

from .state import get_agent_brain, post_board_message, read_board_messages, record_brain_decision, update_agent_state

PROFANITY_WORDS = {"fuck", "shit", "bitch", "asshole", "bastard", "damn"}
RISKY_CLAIM_PATTERNS = [
    r"guaranteed\s+(?:income|profit|money|returns)",
    r"get\s+rich\s+quick",
    r"100%\s+cure",
    r"cures?\s+(?:cancer|diabetes|disease)",
    r"financial\s+advice",
]
COPYRIGHT_FLAGS = ["tiktok", "reels watermark", "downloaded from", "reupload", "copyrighted clip"]


def probe_video(video_path: Path) -> tuple[float, int, int, bool]:
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    proc = subprocess.run([ffmpeg, "-i", str(video_path)], capture_output=True, text=True, check=False)
    info = proc.stderr
    dur_m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", info)
    dur = 0.0
    if dur_m:
        h, mn, s = dur_m.groups()
        dur = int(h) * 3600 + int(mn) * 60 + float(s)
    res_m = re.search(r"Video:.*?,\s*(\d{3,4})x(\d{3,4})", info)
    w, h_px = (int(res_m.group(1)), int(res_m.group(2))) if res_m else (0, 0)
    return dur, w, h_px, ("Audio:" in info)


def check_video_quality(
    cfg: dict[str, Any],
    script_data: dict[str, Any],
    video_path: Path,
    video_id: str,
    visual_sources: list[str] | None = None,
) -> dict[str, Any]:
    start = time.perf_counter()
    update_agent_state("quality_checker", "working", f"Checking {video_id}", "Auditing specs, visuals, audio & claims...")
    _ = read_board_messages("quality_checker", days=7)
    _ = get_agent_brain("quality_checker")

    reasons: list[str] = []
    if visual_sources and "procedural" in visual_sources and len(visual_sources) == 1:
        reasons.append("Only placeholder purple-circle visuals were produced (real AI art or Pexels/Pixabay clips required).")
    if not video_path.exists() or video_path.stat().st_size < 10_000:
        reasons.append("Output MP4 file missing or corrupt.")
        dur, w, h, has_audio = 0.0, 0, 0, False
    else:
        dur, w, h, has_audio = probe_video(video_path)
        min_d = float(cfg.get("min_duration_seconds", 15))
        max_d = float(cfg.get("max_duration_seconds", 90))
        if dur < min_d or dur > max_d:
            reasons.append(f"Duration {dur:.1f}s outside allowed {min_d}-{max_d}s range.")
        if w != 1080 or h != 1920:
            reasons.append(f"Resolution {w}x{h} is not 1080x1920 vertical.")
        if not has_audio:
            reasons.append("No audio stream found.")

    text_blob = f"{script_data.get('title', '')} {script_data.get('spoken_script', '')} {script_data.get('caption', '')}".lower()
    words = set(re.findall(r"[a-z]+", text_blob))
    bad_words = words & PROFANITY_WORDS
    if bad_words:
        reasons.append(f"Profanity detected: {', '.join(sorted(bad_words))}.")

    for pat in RISKY_CLAIM_PATTERNS:
        if re.search(pat, text_blob):
            reasons.append("Risky medical/financial guarantee claim detected.")
            break

    for flag in COPYRIGHT_FLAGS:
        if flag in text_blob:
            reasons.append(f"Copyright/watermark red flag: {flag}.")
            break

    if len(str(script_data.get("hook", "")).strip()) < 8:
        reasons.append("Opening 3-second hook is too short or weak.")

    passed = len(reasons) == 0
    record_brain_decision(
        "quality_checker",
        "approved" if passed else "rejected",
        str(script_data.get("title", video_id)),
        "Passed specs, real visuals & monetization guardrails" if passed else "; ".join(reasons),
        score=90 if passed else 25,
    )
    if passed:
        post_board_message(
            "quality_checker",
            "publisher",
            "info",
            f"QA PASSED for {video_id} ({dur:.1f}s, {w}x{h}, audio OK, policy safe).",
            video_id=video_id,
        )
        update_agent_state(
            "quality_checker",
            "done",
            f"QA passed {video_id}",
            f"Approved ({dur:.1f}s, {w}x{h}). Cleared for publishing.",
            time_taken_sec=time.perf_counter() - start,
        )
    else:
        reason_str = " ".join(reasons)
        post_board_message(
            "quality_checker",
            "script_writer",
            "feedback",
            f"{video_id} failed QA: {reason_str} Fix on retry.",
            video_id=video_id,
        )
        post_board_message(
            "quality_checker",
            "video_editor",
            "feedback",
            f"{video_id} failed QA: {reason_str} Verify framing & audio.",
            video_id=video_id,
        )
        update_agent_state(
            "quality_checker",
            "failed",
            f"QA rejected {video_id}",
            reason_str,
            time_taken_sec=time.perf_counter() - start,
        )

    return {"passed": passed, "reasons": reasons, "duration_sec": round(dur, 1), "resolution": f"{w}x{h}"}
