"""Pre-Publish Original-Content Policy Guard — rejects any external creator clips, unoriginal reuploads, silent audio, or safety risks."""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.ig_common import (  # noqa: E402
    IG_DATA_DIR,
    POLICY_LOGS_FILE,
    REVIEW_HOLD_DIR,
    has_banned_clip_reference,
    now_ist_iso,
    read_json,
    write_json,
)

MUSIC_COPYRIGHT_FLAGS = [
    r"\bofficial\s+music\s+video\b",
    r"\blyric\s+video\b",
    r"\bfull\s+song\b",
    r"\bvevo\b",
    r"\bt-series\b",
    r"\bsony\s+music\b",
    r"\bzee\s+music\b",
    r"\byrf\s+music\b",
    r"\bkaraoke\b",
    r"\bk-?pop\b",
    r"\baudio\s+track\b",
]

SAFETY_SLUR_PATTERNS = [
    r"\bn+i+g+g+[aeo]+r?s?\b",
    r"\bf+a+g+g*o*t+s?\b",
    r"\br+e+t+a+r+d+\b",
    r"\bkill\s+yourself\b",
    r"\bkys\b",
    r"\bsuicide\b",
    r"\brape\b",
    r"\bporn\b",
    r"\bnude\b",
    r"\bbhenchod\b",
    r"\bmadarchod\b",
    r"\bchutiya\b",
    r"\bgandu\b",
]


def _append_policy_log(entry: dict[str, Any]) -> None:
    IG_DATA_DIR.mkdir(parents=True, exist_ok=True)
    data = read_json(POLICY_LOGS_FILE, {"logs": []})
    logs = list(data.get("logs") or [])
    logs.insert(0, entry)
    data["logs"] = logs[:120]
    write_json(POLICY_LOGS_FILE, data)


def audit_reel_candidate(
    candidate: dict[str, Any],
    video_path: Path,
    *,
    dry_run: bool = False,
) -> tuple[bool, list[str], dict[str, Any]]:
    """
    Validate 100% original-content compliance, audio/visual production quality, and safety.
    Returns (approved, reasons, metrics); quarantines rejected clips into review_hold/<niche>/.
    """
    reasons: list[str] = []
    niche = str(candidate.get("niche", "original")).lower()
    clip_id = str(candidate.get("clip_id", video_path.stem))

    if str(candidate.get("source_type", "")).strip() != "original_ai":
        reasons.append("Non-original source_type detected; only 'original_ai' Reels are permitted.")
    if candidate.get("creator") or candidate.get("source_video"):
        reasons.append("Legacy external creator/clip field present; external clipping is strictly blocked.")

    blob = " ".join(
        [
            niche,
            str(candidate.get("topic", "")),
            str(candidate.get("hook_caption", "")),
            str(candidate.get("post_caption", "")),
            str(candidate.get("spoken_script", "")),
            str(candidate.get("source_title", "")),
        ]
    )
    banned_hit = has_banned_clip_reference(blob)
    if banned_hit:
        reasons.append(f"Blocked external creator / clip-reupload reference detected: '{banned_hit}'.")

    if not video_path.exists() or video_path.stat().st_size < 50_000:
        reasons.append("Rendered MP4 file missing or smaller than 50 KB.")

    dur = float(candidate.get("duration_sec", 0))
    if dur < 15.0 or dur > 55.0:
        reasons.append(f"Reel duration {dur:.1f}s outside target 15-55s Reels window.")

    audio_mode = str(candidate.get("audio_mode", ""))
    if not dry_run and "silent_test" in audio_mode:
        reasons.append("Silent test audio is blocked from live publishing.")

    cap_count = len(candidate.get("word_captions") or [])
    scene_count = len(candidate.get("scenes") or [])
    has_hook = bool(str(candidate.get("hook_caption", "")).strip())
    speech_words = int(candidate.get("speech_word_count", 0))

    production_score = 0
    if cap_count >= 3:
        production_score += 30
    if scene_count >= 3:
        production_score += 30
    if has_hook:
        production_score += 20
    if speech_words >= 25:
        production_score += 20
    if production_score < 60:
        reasons.append(
            f"Low production completeness (score={production_score}/100; scenes={scene_count}, captions={cap_count}, words={speech_words})."
        )

    low_blob = blob.lower()
    for rx in MUSIC_COPYRIGHT_FLAGS:
        if re.search(rx, low_blob):
            reasons.append(f"Copyright / BGM risk indicator matched: {rx}")
            break

    for rx in SAFETY_SLUR_PATTERNS:
        if re.search(rx, low_blob):
            reasons.append("Content safety / severe profanity or slur policy risk detected.")
            break

    approved = len(reasons) == 0
    metrics = {
        "clip_id": clip_id,
        "niche": niche,
        "topic": candidate.get("topic", ""),
        "source_id": candidate.get("source_id", ""),
        "duration_sec": dur,
        "production_score": production_score,
        "approved": approved,
        "reasons": reasons,
        "checked_at": now_ist_iso(),
    }

    if not approved:
        hold_dir = REVIEW_HOLD_DIR / (niche or "unknown")
        hold_dir.mkdir(parents=True, exist_ok=True)
        if video_path.exists():
            dest_mp4 = hold_dir / video_path.name
            shutil.move(str(video_path), str(dest_mp4))
            metrics["held_file"] = str(dest_mp4.relative_to(ROOT_DIR)).replace("\\", "/")
        write_json(hold_dir / f"{clip_id}_reason.json", metrics)
        print(f"[POLICY-HOLD] Held {clip_id} in {hold_dir}: {reasons}")
    else:
        print(f"[POLICY-PASS] Approved {clip_id} (production_score={production_score}/100)")

    _append_policy_log(metrics)
    return approved, reasons, metrics
