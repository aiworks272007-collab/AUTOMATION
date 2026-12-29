"""Pre-Publish Original-Content & Quality Policy Guard for trend-first IG Reels.

Rejects external creator clips, unoriginal reuploads, stale/unanchored trends,
low-critic scripts, placeholder visuals, wrong specs/audio, and safety risks.
"""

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
    IG_CRITIC_MIN_SCORE,
    IG_DATA_DIR,
    IG_MAX_DURATION_SEC,
    IG_MIN_DURATION_SEC,
    IG_TREND_MAX_AGE_HOURS,
    POLICY_LOGS_FILE,
    REVIEW_HOLD_DIR,
    has_banned_clip_reference,
    now_ist_iso,
    probe_media_info,
    read_json,
    write_json,
)
from src.quality_rules import (  # noqa: E402
    placeholder_visual_reasons,
    validate_ig_script_quality,
    validate_trend_anchor,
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


def _production_score(candidate: dict[str, Any], media_info: dict[str, Any]) -> int:
    """Compute a real rubric score from actual candidate/media gates (never a count-only fake 100)."""
    score = 0
    anchor = candidate.get("trend_anchor")
    if isinstance(anchor, dict) and not validate_trend_anchor(
        anchor, max_age_hours=IG_TREND_MAX_AGE_HOURS
    ):
        score += 20

    try:
        critic = float(candidate.get("critic_score", 0) or 0)
    except (TypeError, ValueError):
        critic = 0.0
    score += max(0, min(20, int(round(max(0.0, min(10.0, critic)) * 2))))

    scenes = [s for s in (candidate.get("scenes") or []) if isinstance(s, dict)]
    required = ("line", "scene_visual", "visual_query", "caption")
    if len(scenes) == 8 and all(all(str(s.get(k, "")).strip() for k in required) for s in scenes):
        score += 15

    spoken = str(candidate.get("spoken_script") or "").strip()
    if not spoken:
        spoken = " ".join(str(s.get("line", "")).strip() for s in scenes)
    if 78 <= len(spoken.split()) <= 112:
        score += 10

    distinct_visuals = {
        str(s.get("scene_visual", "")).strip().lower()
        for s in scenes
        if str(s.get("scene_visual", "")).strip()
    }
    distinct_queries = {
        str(s.get("visual_query") or s.get("stock_query") or "").strip().lower()
        for s in scenes
        if str(s.get("visual_query") or s.get("stock_query") or "").strip()
    }
    if len(distinct_visuals) >= 6 and len(distinct_queries) >= 6:
        score += 15

    try:
        dur = float(media_info.get("duration_sec") or candidate.get("duration_sec", 0) or 0)
    except (TypeError, ValueError):
        dur = 0.0
    if IG_MIN_DURATION_SEC <= dur <= IG_MAX_DURATION_SEC:
        score += 10
    if (
        int(media_info.get("width", 0) or 0) == 1080
        and int(media_info.get("height", 0) or 0) == 1920
    ):
        score += 5
    if bool(media_info.get("has_audio")):
        score += 5
    return max(0, min(100, score))


def audit_reel_candidate(
    candidate: dict[str, Any],
    video_path: Path,
    *,
    dry_run: bool = False,
) -> tuple[bool, list[str], dict[str, Any]]:
    """Validate trend-first original-content compliance, specs, audio, visuals, and safety.

    Returns (approved, reasons, metrics); quarantines rejected clips into review_hold/<category>/.
    """
    reasons: list[str] = []
    category = re.sub(
        r"[^a-z0-9_]+",
        "_",
        str(candidate.get("category") or candidate.get("niche") or "trending").lower(),
    ).strip("_") or "trending"
    clip_id = str(candidate.get("clip_id", video_path.stem))

    if str(candidate.get("source_type", "")).strip() != "original_ai":
        reasons.append("Non-original source_type detected; only 'original_ai' Reels are permitted.")
    if candidate.get("creator") or candidate.get("source_video"):
        reasons.append("Legacy external creator/clip field present; external clipping is strictly blocked.")

    blob = " ".join(
        [
            category,
            str(candidate.get("topic", "")),
            str(candidate.get("hook_caption", "")),
            str(candidate.get("post_caption", "") or candidate.get("caption", "")),
            str(candidate.get("spoken_script", "")),
            str(candidate.get("source_title", "")),
            " ".join(
                f"{sc.get('line', '')} {sc.get('caption', '')} {sc.get('scene_visual', '')}"
                for sc in (candidate.get("scenes") or [])
                if isinstance(sc, dict)
            ),
        ]
    )
    banned_hit = has_banned_clip_reference(blob)
    if banned_hit:
        reasons.append(f"Blocked external creator / clip-reupload reference detected: '{banned_hit}'.")

    exists = video_path.exists()
    file_ok = exists and video_path.stat().st_size >= 50_000
    if not file_ok:
        reasons.append("Rendered MP4 file missing or smaller than 50 KB.")

    media = probe_media_info(video_path) if exists else {
        "duration_sec": 0.0,
        "width": 0,
        "height": 0,
        "has_audio": False,
    }
    try:
        actual_dur = float(media.get("duration_sec") or 0.0)
    except (TypeError, ValueError):
        actual_dur = 0.0
    width = int(media.get("width") or 0)
    height = int(media.get("height") or 0)
    has_audio = bool(media.get("has_audio"))

    if exists:
        if actual_dur <= 0:
            reasons.append("Rendered MP4 duration could not be probed.")
        elif actual_dur < IG_MIN_DURATION_SEC or actual_dur > IG_MAX_DURATION_SEC:
            reasons.append(
                f"Reel duration {actual_dur:.1f}s outside strict {IG_MIN_DURATION_SEC:g}-{IG_MAX_DURATION_SEC:g}s window."
            )
        if width != 1080 or height != 1920:
            reasons.append(f"Resolution {width}x{height} is not 1080x1920 vertical.")
        if not has_audio:
            reasons.append("No audio stream found in rendered MP4.")

    audio_mode = str(candidate.get("audio_mode", ""))
    if not dry_run and ("silent_test" in audio_mode or candidate.get("allow_silent_fallback")):
        reasons.append("Silent test audio is blocked from live publishing.")

    script_reasons = validate_ig_script_quality(
        candidate,
        max_age_hours=IG_TREND_MAX_AGE_HOURS,
        critic_min=IG_CRITIC_MIN_SCORE,
        require_critic=True,
    )
    reasons.extend(script_reasons)

    visual_counts = candidate.get("visual_source_counts")
    visual_sources = candidate.get("visual_sources")
    reasons.extend(
        placeholder_visual_reasons(
            visual_sources=visual_sources if isinstance(visual_sources, list) else None,
            visual_source_counts=visual_counts if isinstance(visual_counts, dict) and visual_counts else None,
        )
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

    reasons = list(dict.fromkeys(reasons))
    approved = len(reasons) == 0
    production_score = _production_score(candidate, media)
    anchor = candidate.get("trend_anchor") if isinstance(candidate.get("trend_anchor"), dict) else {}
    metrics = {
        "clip_id": clip_id,
        "category": category,
        "genre": candidate.get("genre", ""),
        # Legacy field kept for dashboard/history compatibility; it is derived per live trend, not a fixed niche.
        "niche": candidate.get("niche", category),
        "topic": candidate.get("topic", ""),
        "source_id": candidate.get("source_id", ""),
        "trend_source": candidate.get("trend_source") or anchor.get("source", ""),
        "trend_signal_title": candidate.get("trend_signal_title") or anchor.get("signal_title", ""),
        "trend_url": candidate.get("trend_url") or anchor.get("url", ""),
        "trend_fetched_at": candidate.get("trend_fetched_at") or anchor.get("fetched_at", ""),
        "critic_score": candidate.get("critic_score", 0),
        "duration_sec": round(actual_dur, 2) if actual_dur > 0 else float(candidate.get("duration_sec", 0) or 0),
        "resolution": f"{width}x{height}" if width and height else "",
        "has_audio": has_audio,
        "visual_sources": candidate.get("visual_sources", []),
        "agnes_clips": candidate.get("agnes_clips", []),
        "production_score": production_score,
        "approved": approved,
        "reasons": reasons,
        "dry_run": bool(dry_run),
        "checked_at": now_ist_iso(),
    }

    if not approved:
        if dry_run:
            # Dry-run is strictly non-mutating: never quarantine/move rendered files or write logs.
            print(f"[POLICY-HOLD][DRY-RUN] Would hold {clip_id} (files untouched): {reasons}")
        else:
            hold_dir = REVIEW_HOLD_DIR / category
            hold_dir.mkdir(parents=True, exist_ok=True)
            if exists:
                dest_mp4 = hold_dir / video_path.name
                shutil.move(str(video_path), str(dest_mp4))
                try:
                    metrics["held_file"] = str(dest_mp4.relative_to(ROOT_DIR)).replace("\\", "/")
                except ValueError:
                    metrics["held_file"] = str(dest_mp4)
            write_json(hold_dir / f"{clip_id}_reason.json", metrics)
            print(f"[POLICY-HOLD] Held {clip_id} in {hold_dir}: {reasons}")
    else:
        if dry_run:
            print(f"[POLICY-PASS][DRY-RUN] Approved {clip_id} (production_score={production_score}/100)")
        else:
            print(f"[POLICY-PASS] Approved {clip_id} (production_score={production_score}/100)")

    if not dry_run:
        _append_policy_log(metrics)
    return approved, reasons, metrics
