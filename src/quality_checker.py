"""Employee 5: Quality Checker — strict trend, script, visual, audio, thumbnail & safety gatekeeper."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from .ffmpeg_engine import probe_media
from .quality_rules import validate_script_quality
from .state import get_agent_brain, post_board_message, read_board_messages, record_brain_decision, update_agent_state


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
    visual_source_counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    start = time.perf_counter()
    update_agent_state("quality_checker", "working", f"Checking {video_id}", "Auditing trend anchor, specs, visuals, audio, hook & thumbnail...")
    _ = read_board_messages("quality_checker", days=7)
    _ = get_agent_brain("quality_checker")

    reasons: list[str] = []
    is_dry_run = bool(cfg.get("dry_run", True))

    if thumb_path is not None and (not thumb_path.exists() or thumb_path.stat().st_size < 3_000):
        reasons.append("Custom thumbnail file missing or corrupt.")

    if not video_path.exists() or video_path.stat().st_size < 10_000:
        reasons.append("Output MP4 file missing or corrupt.")
        dur, w, h, has_audio = 0.0, 0, 0, False
    else:
        dur, w, h, has_audio = probe_video(video_path)

    reasons.extend(
        validate_script_quality(
            cfg,
            script_data,
            duration_sec=dur,
            width=w,
            height=h,
            has_audio=has_audio,
            visual_sources=visual_sources,
            visual_source_counts=visual_source_counts,
            is_dry_run=is_dry_run,
        )
    )

    # Preserve order while removing exact duplicates from combined checks.
    reasons = list(dict.fromkeys(reasons))
    scenes = list(script_data.get("scenes") or [])
    passed = len(reasons) == 0
    try:
        critic_score = float(script_data.get("critic_score", 0) or 0)
    except (TypeError, ValueError):
        critic_score = 0.0
    record_brain_decision(
        "quality_checker",
        "approved" if passed else "rejected",
        str(script_data.get("title", video_id)),
        "Passed strict trend/script/visual/audio/thumbnail checks" if passed else "; ".join(reasons),
        score=int(round(critic_score * 10)) if passed else 0,
    )
    if passed:
        post_board_message(
            "quality_checker",
            "publisher",
            "info",
            f"QA PASSED for {video_id} ({dur:.1f}s, {w}x{h}, scenes={len(scenes)}, "
            f"critic={critic_score:g}/10, thumb={'yes' if thumb_path else 'no'}).",
            video_id=video_id,
        )
        update_agent_state(
            "quality_checker",
            "done",
            f"QA passed {video_id}",
            f"Approved ({dur:.1f}s, {w}x{h}, {len(scenes)} beats, critic {critic_score:g}/10).",
            time_taken_sec=time.perf_counter() - start,
        )
    else:
        reason_str = " ".join(reasons)
        post_board_message("quality_checker", "script_writer", "feedback", f"{video_id} failed QA: {reason_str}", video_id=video_id)
        post_board_message("quality_checker", "video_editor", "feedback", f"{video_id} failed QA: {reason_str}", video_id=video_id)
        update_agent_state("quality_checker", "failed", f"QA rejected {video_id}", reason_str, time_taken_sec=time.perf_counter() - start)

    return {
        "passed": passed,
        "reasons": reasons,
        "duration_sec": round(dur, 1),
        "resolution": f"{w}x{h}",
    }
