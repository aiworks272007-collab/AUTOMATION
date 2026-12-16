"""Employee 5: Quality Checker — strict hook, script originality, visual sharpness, thumbnail & safety gatekeeper."""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from .ffmpeg_engine import probe_media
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
CLICHE_PHRASES = [
    "ek aisi sachai jo 99% log",
    "zyadatar log sirf upar",
    "comment mein zaroor likhna",
    "asli kahani shuru",
]


def probe_video(video_path: Path) -> tuple[float, int, int, bool]:
    info = probe_media(video_path, default_dur=0.0)
    return float(info["duration_sec"]), int(info["width"]), int(info["height"]), bool(info["has_audio"])


def check_video_quality(
    cfg: dict[str, Any],
    script_data: dict[str, Any],
    video_path: Path,
    video_id: str,
    visual_sources: list[str] | None = None,
    thumb_path: Path | None = None,
) -> dict[str, Any]:
    start = time.perf_counter()
    update_agent_state("quality_checker", "working", f"Checking {video_id}", "Auditing specs, visuals, hook & thumbnail...")
    _ = read_board_messages("quality_checker", days=7)
    _ = get_agent_brain("quality_checker")

    reasons: list[str] = []
    is_dry_run = bool(cfg.get("dry_run", True))

    if not is_dry_run and script_data.get("is_fallback"):
        reasons.append("Offline boilerplate script fallback is blocked in live publishing mode.")

    scenes = list(script_data.get("scenes") or [])
    if len(scenes) < 5:
        reasons.append(f"Only {len(scenes)} scenes generated; need >= 6 fast micro-beats for retention.")

    if visual_sources and "procedural" in visual_sources and len(visual_sources) == 1:
        reasons.append("Only placeholder gradient visuals were produced (real AI art or stock clips required).")

    if thumb_path is not None and (not thumb_path.exists() or thumb_path.stat().st_size < 3_000):
        reasons.append("Custom thumbnail file missing or corrupt.")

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

    if not is_dry_run:
        for phrase in CLICHE_PHRASES:
            if phrase in text_blob:
                reasons.append(f"Generic boilerplate phrase detected: '{phrase}'.")
                break

    hook_txt = str(script_data.get("hook", "")).strip()
    if len(hook_txt) < 8 or len(hook_txt.split()) > 13:
        reasons.append("Opening hook must be punchy (8+ chars and <= 13 words).")

    passed = len(reasons) == 0
    record_brain_decision(
        "quality_checker",
        "approved" if passed else "rejected",
        str(script_data.get("title", video_id)),
        "Passed strict hook, real visuals, thumbnail & monetization checks" if passed else "; ".join(reasons),
        score=92 if passed else 25,
    )
    if passed:
        post_board_message(
            "quality_checker",
            "publisher",
            "info",
            f"QA PASSED for {video_id} ({dur:.1f}s, {w}x{h}, scenes={len(scenes)}, thumb={'yes' if thumb_path else 'no'}).",
            video_id=video_id,
        )
        update_agent_state(
            "quality_checker",
            "done",
            f"QA passed {video_id}",
            f"Approved ({dur:.1f}s, {w}x{h}, {len(scenes)} beats).",
            time_taken_sec=time.perf_counter() - start,
        )
    else:
        reason_str = " ".join(reasons)
        post_board_message("quality_checker", "script_writer", "feedback", f"{video_id} failed QA: {reason_str}", video_id=video_id)
        post_board_message("quality_checker", "video_editor", "feedback", f"{video_id} failed QA: {reason_str}", video_id=video_id)
        update_agent_state("quality_checker", "failed", f"QA rejected {video_id}", reason_str, time_taken_sec=time.perf_counter() - start)

    return {"passed": passed, "reasons": reasons, "duration_sec": round(dur, 1), "resolution": f"{w}x{h}"}
