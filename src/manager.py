"""Manager Agent — Boss of the Office. Coordinates schedule, retries, QA gate, and daily reports."""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any

from .improvement_agent import compute_smart_schedule_slots, run_improvement_review
from .publisher import publish_video
from .quality_checker import check_video_quality
from .script_writer import write_video_script
from .state import (
    RUNS_DIR,
    SCHEDULE_FILE,
    add_dashboard_alert,
    load_config,
    load_performance,
    now_ist,
    post_board_message,
    read_board_messages,
    read_json,
    today_ist,
    update_agent_state,
    write_json,
)
from .trend_researcher import TREND_BRIEF_FILE, run_trend_research
from .visual_voice_producer import produce_visuals_and_voice


def _within_office_hours(cfg: dict[str, Any]) -> bool:
    hhmm = now_ist().strftime("%H:%M")
    return str(cfg.get("work_start", "08:00")) <= hhmm <= str(cfg.get("work_end", "19:00"))


def _save_run_log(date_str: str, schedule: dict[str, Any], summary_text: str) -> None:
    slots = schedule.get("slots", [])
    passed = sum(1 for s in slots if s.get("qa_passed"))
    published = sum(1 for s in slots if s.get("published"))
    run_payload = {
        "date": date_str,
        "dry_run": schedule.get("dry_run", True),
        "videos_planned": len(slots),
        "qa_passed": passed,
        "published": published,
        "summary": summary_text,
        "videos": [
            {
                "video_id": s["video_id"],
                "slot_time": s["slot_time"],
                "character_archetype": s.get("character_archetype", ""),
                "topic": s["topic"],
                "title": s.get("title", ""),
                "qa_passed": s.get("qa_passed", False),
                "qa_reasons": s.get("qa_reasons", []),
                "published": s.get("published", False),
                "youtube_url": s.get("youtube_url", ""),
                "instagram_url": s.get("instagram_url", ""),
                "video_file": s.get("video_file", ""),
            }
            for s in slots
        ],
    }
    write_json(RUNS_DIR / f"{date_str}.json", run_payload)

    # Keep index of last 14 days for the dashboard history table
    run_files = sorted(RUNS_DIR.glob("20*.json"), reverse=True)[:14]
    history = []
    for rf in run_files:
        d = read_json(rf, {})
        if d:
            history.append(
                {
                    "date": d["date"],
                    "planned": d.get("videos_planned", 0),
                    "qa_passed": d.get("qa_passed", 0),
                    "published": d.get("published", 0),
                    "dry_run": d.get("dry_run", True),
                    "summary": d.get("summary", ""),
                }
            )
    write_json(RUNS_DIR / "index.json", {"days": history})


def _produce_slot_with_retries(cfg: dict[str, Any], slot: dict[str, Any], topic_info: dict[str, Any]) -> None:
    max_retries = int(cfg.get("max_retries", 2))
    video_id = slot["video_id"]
    qa_feedback = ""

    for attempt in range(1, max_retries + 2):
        try:
            script_data = write_video_script(cfg, topic_info, video_id, qa_feedback=qa_feedback)
            assets = produce_visuals_and_voice(cfg, script_data, video_id)
            video_path = edit_short_video_safe(cfg, script_data, assets, video_id)
            qa = check_video_quality(cfg, script_data, video_path, video_id)

            slot["title"] = script_data["title"]
            slot["hook"] = script_data["hook"]
            slot["duration_sec"] = qa["duration_sec"]
            slot["script_data"] = script_data
            slot["video_file"] = str(video_path)
            slot["qa_passed"] = qa["passed"]
            slot["qa_reasons"] = qa["reasons"]

            if qa["passed"]:
                return
            qa_feedback = " ".join(qa["reasons"])
        except Exception as exc:
            qa_feedback = str(exc)
            post_board_message(
                "manager",
                "ALL",
                "warning",
                f"Attempt {attempt} failed on {video_id}: {exc}. Retrying...",
                video_id=video_id,
            )

    slot["qa_passed"] = False
    if not slot.get("qa_reasons"):
        slot["qa_reasons"] = [qa_feedback or "Failed after max retries"]


def edit_short_video_safe(cfg: dict[str, Any], script_data: dict[str, Any], assets: dict[str, Any], video_id: str) -> Path:
    from .video_editor import edit_short_video
    return edit_short_video(cfg, script_data, assets, video_id)


def run_office_tick(force_all: bool = False) -> dict[str, Any]:
    start = time.perf_counter()
    cfg = load_config()
    today = today_ist()
    now_hhmm = now_ist().strftime("%H:%M")

    if not force_all and not _within_office_hours(cfg):
        update_agent_state(
            "manager",
            "idle",
            "Outside office hours",
            f"Current IST {now_hhmm} is outside {cfg['work_start']}-{cfg['work_end']}. Sleeping.",
        )
        return {"status": "outside_office_hours", "time_ist": now_hhmm}

    update_agent_state("manager", "working", f"Managing {today} office operations", "Checking daily plan & schedule...")
    schedule = read_json(SCHEDULE_FILE, {})

    # Morning kickoff: build today's Trend Brief + smart posting schedule
    if schedule.get("date") != today:
        yt_count = int(cfg.get("videos_per_day", 4))
        ig_count = int(cfg.get("instagram_reels_per_day", 4))
        total_slots = max(yt_count, ig_count)
        brief = run_trend_research(cfg, count=max(5, total_slots))
        perf = load_performance()
        slot_times = compute_smart_schedule_slots(cfg, perf.get("videos", []))

        slots = []
        for idx in range(total_slots):
            t_info = brief["topics"][idx % len(brief["topics"])]
            slots.append(
                {
                    "video_id": f"{today}_v{idx + 1}",
                    "slot_index": idx + 1,
                    "slot_time": slot_times[idx % len(slot_times)],
                    "character_archetype": t_info.get("character_archetype", "Animated Character"),
                    "topic": t_info["topic"],
                    "hook_style": t_info.get("hook_style", ""),
                    "allow_instagram": idx < ig_count,
                    "qa_passed": False,
                    "published": False,
                }
            )
        schedule = {"date": today, "dry_run": cfg["dry_run"], "slots": slots, "evening_done": False}
        write_json(SCHEDULE_FILE, schedule)
        post_board_message(
            "manager",
            "ALL",
            "info",
            f"Good morning team! Today's plan: {len(slots)} videos at {[s['slot_time'] for s in slots]} IST.",
        )

    brief = read_json(TREND_BRIEF_FILE, {"topics": []})
    topic_map = {t["topic"]: t for t in brief.get("topics", [])}

    # Produce any unfinished slots & publish slots whose scheduled time has arrived (or all if force_all)
    for slot in schedule.get("slots", []):
        if slot.get("published"):
            continue
        t_info = topic_map.get(slot["topic"], {"topic": slot["topic"], "fact_context": slot["topic"]})

        if not slot.get("qa_passed"):
            _produce_slot_with_retries(cfg, slot, t_info)
            write_json(SCHEDULE_FILE, schedule)

        due_now = force_all or (now_hhmm >= slot["slot_time"])
        if due_now and slot.get("qa_passed"):
            pub = publish_video(
                cfg,
                slot["script_data"],
                Path(slot["video_file"]),
                slot["video_id"],
                allow_instagram=bool(slot.get("allow_instagram", True)),
            )
            slot["published"] = True
            slot["youtube_id"] = pub["youtube_id"]
            slot["youtube_url"] = pub["youtube_url"]
            slot["instagram_id"] = pub["instagram_id"]
            slot["instagram_url"] = pub["instagram_url"]
            # Strip heavy script payload after publishing so schedule.json stays clean & lightweight
            slot.pop("script_data", None)
            write_json(SCHEDULE_FILE, schedule)
        elif due_now and not slot.get("qa_passed"):
            add_dashboard_alert(
                "yellow",
                f"Skipped publishing {slot['video_id']} (Failed QA)",
                f"QA reasons: {'; '.join(slot.get('qa_reasons', []))}",
            )

    all_done = all(s.get("published") or (not s.get("qa_passed") and (force_all or now_hhmm >= s["slot_time"])) for s in schedule["slots"])
    if (all_done or force_all or now_hhmm >= "18:30") and not schedule.get("evening_done"):
        perf_rows = [
            {
                "video_id": s["video_id"],
                "date": today,
                "character_archetype": s.get("character_archetype", ""),
                "topic": s["topic"],
                "title": s.get("title", s["topic"]),
                "hook_style": s.get("hook_style", ""),
                "length_sec": s.get("duration_sec", 35),
                "scheduled_time": s["slot_time"],
                "youtube_id": s.get("youtube_id", ""),
                "instagram_id": s.get("instagram_id", ""),
            }
            for s in schedule["slots"]
            if s.get("published")
        ]
        rev = run_improvement_review(cfg, perf_rows)
        board_msgs = read_board_messages("manager", days=1)
        summary = (
            f"Daily office summary ({today}): {sum(1 for s in schedule['slots'] if s.get('published'))}/"
            f"{len(schedule['slots'])} videos completed (dry_run={cfg['dry_run']}). "
            f"Board notes: {len(board_msgs)}. Growth note: {rev['summary']}"
        )
        post_board_message("manager", "ALL", "info", summary)
        schedule["evening_done"] = True
        write_json(SCHEDULE_FILE, schedule)
        _save_run_log(today, schedule, summary)
    else:
        _save_run_log(today, schedule, f"In progress at {now_hhmm} IST.")

    update_agent_state(
        "manager",
        "done",
        f"Coordinated {today} office",
        f"Office tick complete at {now_hhmm} IST.",
        time_taken_sec=time.perf_counter() - start,
    )
    return schedule


def main() -> None:
    parser = argparse.ArgumentParser(description="AI Shorts & Reels Office Manager")
    parser.add_argument("--force-all", action="store_true", help="Run all daily slots immediately (for local dry_run test)")
    args = parser.parse_args()
    run_office_tick(force_all=args.force_all)


if __name__ == "__main__":
    main()
