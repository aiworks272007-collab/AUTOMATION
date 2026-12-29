"""Manager Agent — Boss of the Office. Coordinates schedule, quota-safe production, QA gate & Brain sync."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any

from .improvement_agent import (
    compute_smart_schedule_slots,
    record_published_video_perf,
    run_improvement_review,
    run_pre_run_brain_sync,
)
from .publisher import count_total_uploads_24h, publish_video
from .quality_checker import check_video_quality
from .schedule_utils import (
    count_attempted_slots,
    count_rendered_slots,
    count_scripted_slots,
    slot_was_rendered,
)
from .script_writer import write_video_script
from .state import (
    ROOT_DIR,
    RUNS_DIR,
    SCHEDULE_FILE,
    STATE_FILE,
    add_dashboard_alert,
    get_uploads_last_24h,
    isolated_dry_run_state,
    iso_ist,
    load_config,
    load_performance,
    now_ist,
    post_board_message,
    read_board_messages,
    read_json,
    record_upload_event,
    today_ist,
    update_agent_state,
    write_json,
)
from .trend_researcher import run_trend_research
from .visual_voice_producer import produce_visuals_and_voice


def _minutes_since_last_upload() -> float:
    recent = get_uploads_last_24h(24)
    if not recent:
        return 9999.0
    from datetime import datetime
    latest_dt = None
    for row in recent:
        try:
            dt = datetime.fromisoformat(str(row.get("timestamp", "")))
            if latest_dt is None or dt > latest_dt:
                latest_dt = dt
        except Exception:
            continue
    if latest_dt is None:
        return 9999.0
    if latest_dt.tzinfo is None:
        latest_dt = latest_dt.replace(tzinfo=now_ist().tzinfo)
    return max(0.0, (now_ist() - latest_dt).total_seconds() / 60.0)


def _save_24h_counter_state(live_24h: int, max_24h: int) -> None:
    state = read_json(STATE_FILE, {})
    state["upload_counter_24h"] = {
        "count": live_24h,
        "limit": max_24h,
        "window_hours": 24,
        "mode": "24/7",
        "updated_at": iso_ist(),
    }
    write_json(STATE_FILE, state)


def _save_run_log(
    date_str: str,
    schedule: dict[str, Any],
    summary_text: str,
    videos_rendered: int,
    live_published: int,
) -> Path:
    slots = schedule.get("slots", [])
    passed = sum(1 for s in slots if s.get("qa_passed"))
    run_file = RUNS_DIR / f"{date_str}.json"
    run_payload = {
        "date": date_str,
        "updated_at": iso_ist(),
        "dry_run": schedule.get("dry_run", True),
        "videos_planned": len(slots),
        "videos_rendered": videos_rendered,
        "qa_passed": passed,
        "published": live_published,
        "summary": summary_text,
        "videos": [
            {
                "video_id": s["video_id"],
                "slot_time": s["slot_time"],
                "genre": s.get("genre", ""),
                "character_name": s.get("character_name", ""),
                "topic": s["topic"],
                "title": s.get("title", ""),
                "critic_score": s.get("critic_score", 0),
                "trend_source": s.get("trend_source", ""),
                "trend_signal_title": s.get("trend_signal_title", ""),
                "trend_url": s.get("trend_url", ""),
                "trend_evidence": s.get("trend_evidence", ""),
                "trend_fetched_at": s.get("trend_fetched_at", ""),
                "trend_research_slot_id": s.get("trend_research_slot_id", ""),
                "visual_sources": s.get("visual_sources", []),
                "agnes_clips": s.get("agnes_clips", []),
                "rendered": slot_was_rendered(s),
                "qa_passed": s.get("qa_passed", False),
                "qa_reasons": s.get("qa_reasons", []),
                "published": s.get("published", False),
                "youtube_url": s.get("youtube_url", ""),
                "instagram_url": s.get("instagram_url", ""),
                "video_file": s.get("video_file", ""),
                "thumb_file": s.get("thumb_file", ""),
            }
            for s in slots
        ],
    }
    write_json(run_file, run_payload)

    run_files = sorted(RUNS_DIR.glob("20*.json"), reverse=True)[:14]
    history = []
    for rf in run_files:
        d = read_json(rf, {})
        if d:
            history.append(
                {
                    "date": d["date"],
                    "planned": d.get("videos_planned", 0),
                    "videos_rendered": d.get("videos_rendered", 0),
                    "qa_passed": d.get("qa_passed", 0),
                    "published": d.get("published", 0),
                    "dry_run": d.get("dry_run", True),
                    "summary": d.get("summary", ""),
                }
            )
    write_json(RUNS_DIR / "index.json", {"days": history})
    return run_file


def _record_last_real_run(
    videos_made: int,
    published_count: int,
    dry_run: bool,
    summary_line: str,
) -> None:
    state = read_json(STATE_FILE, {})
    state["last_real_run"] = {
        "time": iso_ist(),
        "videos_made": videos_made,
        "published": published_count,
        "dry_run": dry_run,
        "summary": summary_line,
    }
    write_json(STATE_FILE, state)


def _produce_slot_with_retries(cfg: dict[str, Any], slot: dict[str, Any], topic_info: dict[str, Any]) -> None:
    max_retries = int(cfg.get("max_retries", 1))
    video_id = slot["video_id"]
    qa_feedback = ""

    for attempt in range(1, max_retries + 2):
        try:
            slot["stage"] = f"scripting (attempt {attempt})"
            script_data = write_video_script(cfg, topic_info, video_id, qa_feedback=qa_feedback)
            slot["stage"] = "producing_assets"
            assets = produce_visuals_and_voice(cfg, script_data, video_id)
            slot["stage"] = "rendering"
            video_path = edit_short_video_safe(cfg, script_data, assets, video_id)
            slot["rendered"] = bool(video_path.exists())
            slot["rendered_at"] = iso_ist()
            thumb_path = Path(assets["thumb_path"]) if assets.get("thumb_path") else None
            slot["stage"] = "qa_checking"
            qa = check_video_quality(
                cfg,
                script_data,
                video_path,
                video_id,
                visual_sources=assets.get("visual_sources", []),
                visual_source_counts=assets.get("visual_source_counts", {}),
                thumb_path=thumb_path,
            )

            slot["title"] = script_data["title"]
            slot["character_name"] = script_data.get("character_name", "")
            slot["genre"] = script_data.get("genre", topic_info.get("genre", ""))
            slot["hook"] = script_data["hook"]
            slot["critic_score"] = script_data.get("critic_score", 0)
            slot["duration_sec"] = qa["duration_sec"]
            slot["visual_sources"] = assets.get("visual_sources", [])
            slot["visual_source_counts"] = assets.get("visual_source_counts", {})
            slot["agnes_clips"] = assets.get("agnes_clips", [])
            slot["voice_sources"] = assets.get("voice_sources", [])
            slot["scenes_preview"] = [
                {"caption": sc.get("caption", ""), "visual": sc.get("scene_visual", "")[:65]}
                for sc in (script_data.get("scenes") or [])[:8]
            ]
            slot["script_data"] = script_data
            try:
                slot["video_file"] = str(Path(video_path).relative_to(ROOT_DIR)).replace("\\", "/")
            except ValueError:
                slot["video_file"] = str(video_path)
            if thumb_path and thumb_path.exists():
                try:
                    slot["thumb_file"] = str(thumb_path.relative_to(ROOT_DIR)).replace("\\", "/")
                except ValueError:
                    slot["thumb_file"] = str(thumb_path)
            slot["qa_passed"] = qa["passed"]
            slot["qa_reasons"] = qa["reasons"]

            if qa["passed"]:
                slot["stage"] = "qa_passed"
                return
            slot["stage"] = "qa_failed"
            qa_feedback = " ".join(qa["reasons"])
        except Exception as exc:
            qa_feedback = str(exc)
            slot["qa_passed"] = False
            slot["qa_reasons"] = [qa_feedback]
            post_board_message(
                "manager",
                "ALL",
                "warning",
                f"Attempt {attempt} failed on {video_id}: {exc}. Retrying...",
                video_id=video_id,
            )
            low = qa_feedback.lower()
            if any(
                marker in low
                for marker in (
                    "llm script generation failed",
                    "critic pass unavailable",
                    "critic score",
                    "all providers unavailable",
                )
            ):
                # Provider exhaustion / critic rejection needs a fresh signal, not an
                # immediate duplicate call that would burn remaining free-tier quota.
                break

    slot["qa_passed"] = False
    slot["stage"] = "qa_failed"
    if not slot.get("qa_reasons"):
        slot["qa_reasons"] = [qa_feedback or "Failed after max retries"]


def edit_short_video_safe(cfg: dict[str, Any], script_data: dict[str, Any], assets: dict[str, Any], video_id: str) -> Path:
    from .video_editor import edit_short_video
    return edit_short_video(cfg, script_data, assets, video_id)


SLOT_TREND_FIELDS = (
    "genre",
    "category",
    "category_key",
    "visual_mode",
    "visual_style",
    "tone",
    "pacing",
    "hashtag_pattern",
    "hook_style",
    "target_length_sec",
    "fact_context",
    "trend_source",
    "trend_signal_title",
    "trend_url",
    "trend_evidence",
    "trend_fetched_at",
    "trend_match_score",
)


def _research_slot_topic(
    cfg: dict[str, Any],
    slot: dict[str, Any],
    extra_avoid: list[str] | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Run a fresh live all-topic trend scan immediately before producing one slot."""
    brief = run_trend_research(
        cfg,
        count=1,
        slot_id=str(slot.get("video_id", "")),
        slot_time=str(slot.get("slot_time", "")),
        platform="youtube",
        extra_avoid=extra_avoid,
    )
    topics = brief.get("topics") or []
    if not topics:
        return None, brief
    t_info = dict(topics[0])
    if not str(t_info.get("topic", "")).strip() or not str(t_info.get("trend_fetched_at", "")).strip():
        return None, brief
    if not str(t_info.get("trend_evidence", "")).strip():
        t_info["trend_evidence"] = (
            f"{t_info.get('trend_source', 'LiveTrend')}: {t_info.get('trend_signal_title', '')}"
            + (f" ({t_info['trend_url']})" if t_info.get("trend_url") else "")
        )
    slot["topic"] = t_info["topic"]
    for key in SLOT_TREND_FIELDS:
        if key in t_info and t_info[key] not in (None, ""):
            slot[key] = t_info[key]
    slot["trend_anchor"] = {
        "source": t_info.get("trend_source", ""),
        "signal_title": t_info.get("trend_signal_title", ""),
        "url": t_info.get("trend_url", ""),
        "evidence": t_info.get("trend_evidence", ""),
        "fetched_at": t_info.get("trend_fetched_at", ""),
    }
    slot["trend_research_slot_id"] = str(slot.get("video_id", ""))
    slot["trend_research_at"] = str(brief.get("fetched_at", t_info.get("trend_fetched_at", "")))
    slot["trend_provider"] = str(brief.get("provider", ""))
    return t_info, brief


def run_office_tick(force_all: bool = False) -> dict[str, Any]:
    # Peek mode without ensure_data_files() so a dry-run cannot create/modify tracked state.
    if load_config(ensure_state=False).get("dry_run", True):
        with isolated_dry_run_state():
            return _run_office_tick(load_config(), force_all)
    return _run_office_tick(load_config(), force_all)


def _run_office_tick(cfg: dict[str, Any], force_all: bool = False) -> dict[str, Any]:
    start = time.perf_counter()
    today = today_ist()
    now_hhmm = now_ist().strftime("%H:%M")
    max_24h = int(cfg.get("max_posts_24h", cfg.get("videos_per_day", 4)))
    live_24h = 0 if cfg["dry_run"] else count_total_uploads_24h()
    _save_24h_counter_state(live_24h, max_24h)

    update_agent_state("manager", "working", f"24/7 Operations ({live_24h}/{max_24h} in 24h)", "Syncing live YT views & Brain v2...")
    if not cfg["dry_run"]:
        run_pre_run_brain_sync(cfg)

    if not cfg["dry_run"] and live_24h >= max_24h:
        stop_msg = f"[24H-LIMIT] {live_24h}/{max_24h} posts uploaded in rolling 24h window. Brain synced; stopping upload tick."
        update_agent_state("manager", "done", f"24h cap reached ({live_24h}/{max_24h})", stop_msg, time_taken_sec=time.perf_counter() - start)
        _record_last_real_run(0, live_24h, False, stop_msg)
        print(stop_msg)
        return read_json(SCHEDULE_FILE, {})

    schedule = read_json(SCHEDULE_FILE, {})

    if schedule.get("date") != today or bool(schedule.get("dry_run", False)) != bool(cfg["dry_run"]):
        yt_count = int(cfg.get("videos_per_day", 4))
        ig_count = int(cfg.get("instagram_reels_per_day", 4))
        total_slots = max(yt_count, ig_count)
        perf = load_performance()
        slot_times = compute_smart_schedule_slots(cfg, perf.get("videos", []))

        slots = []
        for idx in range(total_slots):
            slots.append(
                {
                    "video_id": f"{today}_v{idx + 1}",
                    "slot_index": idx + 1,
                    "slot_time": slot_times[idx % len(slot_times)],
                    "genre": "",
                    "topic": "",
                    "hook_style": "",
                    "allow_instagram": idx < ig_count,
                    "qa_passed": False,
                    "published": False,
                    "stage": "awaiting_live_trend_research",
                }
            )
        schedule = {
            "date": today,
            "dry_run": cfg["dry_run"],
            "mode": "trend_first_all_topics",
            "slots": slots,
            "evening_done": False,
        }
        write_json(SCHEDULE_FILE, schedule)
        post_board_message(
            "manager",
            "ALL",
            "info",
            f"Today's trend-first plan ({today}): {len(slots)} slots at {[s['slot_time'] for s in slots]} IST. "
            "A fresh live trend scan runs immediately before each slot.",
        )

    published_this_tick = 0
    min_gap_mins = float(cfg.get("min_gap_hours", 3.5)) * 60.0
    ig_enabled = bool((cfg.get("platforms") or {}).get("instagram", False))
    dry_run_cap = int(cfg.get("dry_run_max_slots", 0) or 0) if cfg["dry_run"] else 0

    for slot in schedule.get("slots", []):
        if not cfg["dry_run"] and live_24h >= max_24h:
            print(f"[24H-LIMIT] Reached {live_24h}/{max_24h} posts in 24h window. Stopping remaining slots.")
            break
        yt_done = bool(slot.get("youtube_published", slot.get("published", False)))
        ig_done = (not ig_enabled) or bool(slot.get("instagram_published", False)) or not bool(slot.get("allow_instagram", True))
        if yt_done and ig_done:
            continue

        due_now = force_all or (now_hhmm >= slot["slot_time"])
        if not force_all and not cfg["dry_run"]:
            if not due_now:
                continue
            if published_this_tick >= 4:
                print(f"[SPACING] Tick cap (4) reached this run; leaving {slot['video_id']} for next scheduled window.")
                continue
            mins_since = _minutes_since_last_upload()
            if mins_since < min_gap_mins:
                print(f"[SPACING] Only {mins_since:.0f}m since last upload (min {min_gap_mins:.0f}m); waiting before producing {slot['video_id']}.")
                continue

        needs_produce = not slot.get("qa_passed") or not (slot.get("video_file") and Path(slot["video_file"]).exists())
        if needs_produce:
            if dry_run_cap > 0 and count_attempted_slots(schedule.get("slots", [])) >= dry_run_cap:
                print(
                    f"[DRY-RUN CAP] dry_run_max_slots={dry_run_cap} reached; skipping production for {slot['video_id']}."
                )
                continue
            slot["production_attempted"] = True
            used_topics = [
                str(other.get("topic", "")).strip()
                for other in schedule.get("slots", [])
                if other is not slot and str(other.get("topic", "")).strip()
            ]
            t_info, _brief = _research_slot_topic(cfg, slot, extra_avoid=used_topics)
            write_json(SCHEDULE_FILE, schedule)
            if t_info is None:
                slot["qa_passed"] = False
                slot["stage"] = "trend_research_failed"
                slot["qa_reasons"] = ["Fresh live trend research returned no safe live signal; static fallback is disabled."]
                write_json(SCHEDULE_FILE, schedule)
                if due_now:
                    add_dashboard_alert(
                        "yellow",
                        f"{slot['video_id']}: no fresh live trend",
                        "Live trend sources returned no safe usable signal for this slot; nothing was fabricated.",
                    )
                continue
            _produce_slot_with_retries(cfg, slot, t_info)
            write_json(SCHEDULE_FILE, schedule)

        if due_now and slot.get("qa_passed"):
            thumb_p = Path(slot["thumb_file"]) if slot.get("thumb_file") else None
            pub = publish_video(
                cfg,
                slot.get("script_data") or {"title": slot.get("title", slot["topic"]), "caption": slot["topic"], "hashtags": ["#Shorts"]},
                Path(slot["video_file"]),
                slot["video_id"],
                do_youtube=not yt_done,
                do_instagram=not ig_done,
                thumb_path=thumb_p,
            )
            if pub.get("youtube_id"):
                slot["youtube_published"] = True
                slot["youtube_id"] = pub["youtube_id"]
                slot["youtube_url"] = pub["youtube_url"]
            if pub.get("instagram_id"):
                slot["instagram_published"] = True
                slot["instagram_id"] = pub["instagram_id"]
                slot["instagram_url"] = pub["instagram_url"]

            slot["published"] = bool(slot.get("youtube_published") or slot.get("instagram_published"))
            if slot["published"]:
                slot["stage"] = "published"
            slot["publish_errors"] = pub.get("errors", [])
            if not cfg["dry_run"] and (pub.get("youtube_id") or pub.get("instagram_id")):
                published_this_tick += 1
                record_published_video_perf(slot)
                active_24h = record_upload_event(
                    slot["video_id"],
                    youtube_id=str(slot.get("youtube_id", "")),
                    instagram_id=str(slot.get("instagram_id", "")),
                    summary=f"YT={bool(slot.get('youtube_id'))}, IG={bool(slot.get('instagram_id'))}",
                )
                live_24h = max(len(active_24h), count_total_uploads_24h())
                _save_24h_counter_state(live_24h, max_24h)
            if slot.get("youtube_published") and (slot.get("instagram_published") or not ig_enabled or not slot.get("allow_instagram", True)):
                slot.pop("script_data", None)
            write_json(SCHEDULE_FILE, schedule)
        elif due_now and not slot.get("qa_passed"):
            add_dashboard_alert(
                "yellow",
                f"Skipped publishing {slot['video_id']} (Failed QA)",
                f"QA reasons: {'; '.join(slot.get('qa_reasons', []))}",
            )

    slots = schedule.get("slots", [])
    topics_count = len(slots)
    scripts_count = count_scripted_slots(slots)
    videos_rendered = count_rendered_slots(slots)
    qa_passed = sum(1 for s in slots if s.get("qa_passed"))
    live_published = 0 if cfg["dry_run"] else sum(1 for s in slots if s.get("published"))

    all_done = all(s.get("published") or (not s.get("qa_passed") and (force_all or now_hhmm >= s["slot_time"])) for s in slots)
    if (all_done or force_all or now_hhmm >= "18:30" or (not cfg["dry_run"] and live_24h >= max_24h)) and not schedule.get("evening_done"):
        perf_rows = [
            {
                "video_id": s["video_id"],
                "date": today,
                "genre": s.get("genre", ""),
                "character_name": s.get("character_name", ""),
                "topic": s["topic"],
                "title": s.get("title", s["topic"]),
                "hook": s.get("hook", ""),
                "hook_style": s.get("hook_style", ""),
                "length_sec": s.get("duration_sec", 32),
                "scheduled_time": s["slot_time"],
                "youtube_id": s.get("youtube_id", ""),
                "instagram_id": s.get("instagram_id", ""),
            }
            for s in slots
            if s.get("published")
        ]
        rev = run_improvement_review(cfg, perf_rows)
        board_msgs = read_board_messages("manager", days=1)
        summary = (
            f"Daily office summary ({today}): {videos_rendered}/{topics_count} videos rendered, "
            f"{qa_passed} QA passed, {live_published} published (dry_run={cfg['dry_run']}). "
            f"Board notes: {len(board_msgs)}. Growth note: {rev['summary']}"
        )
        post_board_message("manager", "ALL", "info", summary)
        schedule["evening_done"] = True
        write_json(SCHEDULE_FILE, schedule)
        run_log = _save_run_log(today, schedule, summary, videos_rendered, live_published)
    else:
        run_log = _save_run_log(today, schedule, f"In progress at {now_hhmm} IST.", videos_rendered, live_published)

    dry_label = "on" if cfg["dry_run"] else "off"
    summary_line = (
        f"Run summary: topics {topics_count}, scripts {scripts_count}, "
        f"videos rendered {videos_rendered}, QA passed {qa_passed}, "
        f"published {live_published} (dry_run {dry_label})"
    )

    _record_last_real_run(videos_rendered, live_published, bool(cfg["dry_run"]), summary_line)
    _save_24h_counter_state(len(get_uploads_last_24h(24)) if cfg["dry_run"] else live_24h, max_24h)

    if not run_log.exists():
        update_agent_state("manager", "failed", "Missing run log", summary_line, time_taken_sec=time.perf_counter() - start)
        raise SystemExit(1)

    if force_all and (scripts_count == 0 or videos_rendered == 0):
        update_agent_state("manager", "failed", "Empty force-all run", summary_line, time_taken_sec=time.perf_counter() - start)
        print(summary_line)
        print("ERROR: Force-all run produced zero scripts or zero videos.", file=sys.stderr)
        raise SystemExit(1)

    update_agent_state(
        "manager",
        "done",
        f"Coordinated {today} office",
        summary_line,
        time_taken_sec=time.perf_counter() - start,
    )
    print(summary_line)
    return schedule


def main() -> None:
    parser = argparse.ArgumentParser(description="AI Shorts & Reels Office Manager")
    parser.add_argument("--force-all", action="store_true", help="Run all daily slots immediately (for local dry_run test)")
    args = parser.parse_args()
    run_office_tick(force_all=args.force_all)


if __name__ == "__main__":
    main()
