"""Employee 7: Improvement Agent — collects YT/IG analytics, updates playbook, plans smart slots."""

from __future__ import annotations

import os
import time
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from .state import (
    add_dashboard_alert,
    append_brain_thought,
    call_free_llm,
    load_brain,
    load_performance,
    post_board_message,
    read_board_messages,
    read_playbook,
    save_brain,
    save_performance,
    today_ist,
    update_agent_state,
    write_playbook,
)

IG_GRAPH_BASE = "https://graph.facebook.com/v21.0"


def _sync_youtube_stats(video_records: list[dict[str, Any]]) -> None:
    cid = os.getenv("YT_CLIENT_ID", "").strip()
    cs = os.getenv("YT_CLIENT_SECRET", "").strip()
    rt = os.getenv("YT_REFRESH_TOKEN", "").strip()
    if not (cid and cs and rt) or "your_" in rt:
        return

    ids = [v["youtube_id"] for v in video_records if v.get("youtube_id") and not str(v["youtube_id"]).startswith("dryrun_")]
    if not ids:
        return

    try:
        creds = Credentials(
            token=None,
            refresh_token=rt,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=cid,
            client_secret=cs,
            scopes=["https://www.googleapis.com/auth/youtube.readonly"],
        )
        creds.refresh(Request())
        yt = build("youtube", "v3", credentials=creds)
        resp = yt.videos().list(part="statistics", id=",".join(ids[:25])).execute()
        by_id = {item["id"]: item.get("statistics", {}) for item in resp.get("items", [])}
        for v in video_records:
            st = by_id.get(v.get("youtube_id", ""))
            if st:
                v["yt_views"] = int(st.get("viewCount", 0))
                v["yt_likes"] = int(st.get("likeCount", 0))
                v["yt_comments"] = int(st.get("commentCount", 0))
    except Exception:
        pass


def _sync_instagram_stats(video_records: list[dict[str, Any]]) -> None:
    token = os.getenv("IG_ACCESS_TOKEN", "").strip()
    if not token or "your_" in token:
        return
    for v in video_records[-15:]:
        ig_id = str(v.get("instagram_id", ""))
        if not ig_id or ig_id.startswith("dryrun_"):
            continue
        try:
            r = requests.get(
                f"{IG_GRAPH_BASE}/{ig_id}/insights",
                params={"metric": "plays,reach,likes,comments", "access_token": token},
                timeout=15,
            )
            if r.status_code == 200:
                for item in r.json().get("data", []):
                    name = item.get("name")
                    val = (item.get("values") or [{}])[0].get("value", 0)
                    if name == "plays":
                        v["ig_plays"] = int(val)
                    elif name == "reach":
                        v["ig_reach"] = int(val)
        except Exception:
            continue


def compute_smart_schedule_slots(cfg: dict[str, Any], perf_videos: list[dict[str, Any]]) -> list[str]:
    """Compute smart posting times across 24/7 hours (Asia/Kolkata)."""
    count = int(cfg.get("max_posts_24h", cfg.get("videos_per_day", 4)))
    start_s = str(cfg.get("work_start", "00:00"))
    end_s = str(cfg.get("work_end", "23:59"))
    t_start = datetime.strptime(start_s, "%H:%M")
    t_end = datetime.strptime(end_s, "%H:%M")

    # 24/7 even spread across the full 24-hour clock
    real_vids = [v for v in perf_videos if (v.get("yt_views", 0) + v.get("ig_plays", 0)) > 0]
    if len(real_vids) < 6:
        default_slots = ["00:30", "06:30", "12:30", "18:30"]
        if count <= len(default_slots):
            return default_slots[:count]

    # Learn best hours from past performance while spacing evenly inside office hours
    by_hour: dict[int, list[int]] = defaultdict(list)
    for v in real_vids:
        hr = int(str(v.get("scheduled_time", "09:00")).split(":")[0])
        by_hour[hr].append(int(v.get("yt_views", 0)) + int(v.get("ig_plays", 0)))

    span_mins = max(120, int((t_end - t_start - timedelta(minutes=60)).total_seconds() // 60))
    step = span_mins // max(1, count)
    slots: list[str] = []
    for i in range(count):
        base_dt = t_start + timedelta(minutes=45 + i * step)
        # Nudge +-20m toward higher-performing hour if data shows strong preference
        best_hr = max(by_hour, key=lambda h: sum(by_hour[h]) / len(by_hour[h])) if by_hour else base_dt.hour
        if abs(best_hr - base_dt.hour) == 1:
            base_dt += timedelta(minutes=20 if best_hr > base_dt.hour else -20)
        if base_dt >= t_end:
            base_dt = t_end - timedelta(minutes=15)
        slots.append(base_dt.strftime("%H:%M"))
    return slots


def run_pre_run_brain_sync(cfg: dict[str, Any]) -> dict[str, Any]:
    """Run before video planning on every tick: syncs live YT views and triggers low-view pivots immediately."""
    start = time.perf_counter()
    update_agent_state("improvement_agent", "working", "Pre-run live YT views & Brain sync", "Checking channel analytics...")
    perf = load_performance()
    videos = perf.get("videos", [])
    _sync_youtube_stats(videos)
    save_performance(perf)

    brain = load_brain()
    cs = brain.setdefault("central_brain", {})
    by_genre: dict[str, list[int]] = defaultdict(list)
    for v in videos[-25:]:
        g = str(v.get("genre", "")).strip()
        if g and v.get("youtube_id") and not str(v["youtube_id"]).startswith("dryrun_"):
            by_genre[g].append(int(v.get("yt_views", 0)))

    winners = [g for g, vs in by_genre.items() if (sum(vs) / max(1, len(vs))) >= 70]
    probation = [g for g, vs in by_genre.items() if len(vs) >= 2 and (sum(vs) / len(vs)) < 25 and g not in winners]
    cs["winning_genres"] = winners[:6]
    cs["probation_genres"] = probation[:6]
    save_brain(brain)

    measured = [int(v.get("yt_views", 0)) for v in videos[-10:] if v.get("youtube_id") and not str(v["youtube_id"]).startswith("dryrun_")]
    low_views = len(measured) >= 3 and (sum(measured[-3:]) / 3.0) < 50.0
    if low_views:
        diag = f"Last 3 live Shorts averaged {sum(measured[-3:]) // 3} views (<50). Triggering content pivot."
        action = f"Promoting {winners or ['Science/Mystery']}, putting {probation or ['repetitive hooks']} on probation."
        append_brain_thought("low_views_pivot", diag, action)
        post_board_message("improvement_agent", "ALL", "feedback", f"[BRAIN PIVOT] {diag} {action}")
    elif measured:
        append_brain_thought("pre_run_sync", f"Synced {len(measured)} live Shorts (latest={measured[-1]} views).", f"Winners={winners or ['discovering']}.")

    update_agent_state(
        "improvement_agent",
        "done",
        "Pre-run Brain synced",
        f"Synced {len(measured)} live YT Shorts; low_views_pivot={low_views}.",
        time_taken_sec=time.perf_counter() - start,
    )
    return {"synced": len(measured), "low_views_pivot": low_views, "winners": winners, "probation": probation}


def run_improvement_review(cfg: dict[str, Any], todays_videos: list[dict[str, Any]]) -> dict[str, Any]:
    start = time.perf_counter()
    update_agent_state("improvement_agent", "working", "Reviewing views & updating playbook", "Syncing YT/IG stats...")

    perf = load_performance()
    existing = perf.get("videos", [])
    by_vid = {v["video_id"]: v for v in existing if "video_id" in v}
    for tv in todays_videos:
        by_vid[tv["video_id"]] = tv
    all_videos = list(by_vid.values())[-120:]

    _sync_youtube_stats(all_videos)
    _sync_instagram_stats(all_videos)

    # Check 3-day consecutive view drop safety limit
    daily_views: dict[str, int] = defaultdict(int)
    for v in all_videos:
        daily_views[str(v.get("date", ""))] += int(v.get("yt_views", 0)) + int(v.get("ig_plays", 0))
    sorted_days = sorted(d for d in daily_views if d)
    three_day_drop = False
    if len(sorted_days) >= 4:
        last4 = [daily_views[d] for d in sorted_days[-4:]]
        if last4[0] > last4[1] > last4[2] > last4[3] and last4[0] > 0:
            three_day_drop = True
            add_dashboard_alert(
                "yellow",
                "Views dropped 3 days in a row",
                "Improvement Agent paused major playbook changes for Owner review.",
            )
            post_board_message(
                "improvement_agent",
                "ALL",
                "warning",
                "Views dropped 3 days in a row. Pausing major style experiments until Owner checks dashboard.",
            )

    qa_failures = [m["text"] for m in read_board_messages("script_writer", days=7) if m["type"] == "feedback"]
    playbook = read_playbook()
    recent7 = all_videos[-28:]

    # Addition 9: Flag low-engagement/early drop-off as possible voice or pacing issue
    low_eng_videos = [
        v for v in recent7
        if int(v.get("yt_views", 0)) >= 50 and (int(v.get("yt_likes", 0)) / max(1, int(v.get("yt_views", 1)))) < 0.015
    ]
    voice_pacing_note = ""
    if low_eng_videos:
        voice_pacing_note = (
            f"Voice/pacing alert: {len(low_eng_videos)} recent video(s) had low engagement (<1.5% like/view); "
            "review voice energy, 2-second hook speed, and scene pacing."
        )
        post_board_message("improvement_agent", "video_editor", "feedback", voice_pacing_note)

    insight_summary = voice_pacing_note or "First week: gathering baseline metrics from dynamic trend experiments."
    if not three_day_drop and recent7:
        sys_p = (
            "You are the Improvement Agent for a short-video office. Compare top vs weak videos safely. "
            "Never suggest weakening QA or copyright rules. Return JSON: "
            "{\"summary\": str, \"experiment_note\": str, \"best_hook_rule\": str, \"ideal_length_sec\": int}."
        )
        user_p = f"Current playbook:\n{playbook[:900]}\nQA warnings: {qa_failures[-5:]}\nRecent videos: {recent7[-10:]}"
        parsed, provider = call_free_llm(sys_p, user_p)
        if parsed and parsed.get("summary"):
            insight_summary = f"[{provider}] {parsed['summary']}"
            new_line = (
                f"- {today_ist()}: {parsed.get('experiment_note', parsed['summary'])} "
                f"(Hook: {parsed.get('best_hook_rule', 'Question under 8 words')}; Length: {parsed.get('ideal_length_sec', 35)}s)\n"
            )
            write_playbook(playbook.rstrip() + "\n" + new_line)
            brain = load_brain()
            sw_rules = brain.get("agent_brains", {}).get("script_writer", {}).setdefault("learned_rules", [])
            rule_txt = f"{today_ist()}: {parsed.get('best_hook_rule', 'Strong hook under 8 words')}"
            if rule_txt not in sw_rules:
                sw_rules.append(rule_txt)
                brain["agent_brains"]["script_writer"]["learned_rules"] = sw_rules[-8:]
                save_brain(brain)
            post_board_message(
                "improvement_agent",
                "ALL",
                "info",
                f"Playbook updated: {parsed.get('experiment_note', parsed['summary'])}",
            )

    perf["videos"] = all_videos
    perf["weekly_summary"] = {
        "updated_date": today_ist(),
        "total_tracked": len(all_videos),
        "three_day_drop_alert": three_day_drop,
        "insight": insight_summary,
    }
    save_performance(perf)

    next_slots = compute_smart_schedule_slots(cfg, all_videos)
    elapsed = time.perf_counter() - start
    update_agent_state(
        "improvement_agent",
        "done",
        "Updated playbook & smart schedule",
        insight_summary,
        time_taken_sec=elapsed,
    )
    return {"summary": insight_summary, "next_slots": next_slots, "three_day_drop": three_day_drop}
