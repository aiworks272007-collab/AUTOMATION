"""Employee 7: Improvement Agent — auto-syncs live channel stats, scores relative winners, and teaches Brain v2."""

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

from .brain_high import feeling_scores, record_prediction, update_high_brain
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


def _build_yt_readonly():
    cid = os.getenv("YT_CLIENT_ID", "").strip()
    cs = os.getenv("YT_CLIENT_SECRET", "").strip()
    rt = os.getenv("YT_REFRESH_TOKEN", "").strip()
    if not (cid and cs and rt) or "your_" in rt:
        return None
    creds = Credentials(
        token=None,
        refresh_token=rt,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=cid,
        client_secret=cs,
        scopes=["https://www.googleapis.com/auth/youtube.readonly"],
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


def _infer_genre_from_text(title: str, tags: list[str] | None = None) -> str:
    blob = f"{title} {' '.join(tags or [])}".lower()
    if any(k in blob for k in ("hack", "tool", "trick", "prompt", "app", "phone", "productivity")):
        return "AI Life Hacks & Tools"
    if any(k in blob for k in ("what if", "sapne", "dream", "future", "robot", "2030", "kya hoga")):
        return "Future AI Scenarios"
    if any(k in blob for k in ("psychology", "mind", "brain", "habit", "silent", "focus")):
        return "Tech & Digital Psychology"
    if any(k in blob for k in ("mystery", "secret", "space", "truth", "sach", "history")):
        return "Hidden Tech & Science Truths"
    return "AI & Future Tech"


def _bootstrap_channel_history(video_records: list[dict[str, Any]]) -> int:
    """Pull up to 15 live uploads from YouTube when local performance.json is empty or sparse."""
    known_yt_ids = {
        str(v.get("youtube_id", ""))
        for v in video_records
        if v.get("youtube_id") and not str(v["youtube_id"]).startswith("dryrun_")
    }
    if len(known_yt_ids) >= 8:
        return 0

    try:
        yt = _build_yt_readonly()
        if yt is None:
            print("[BRAIN] YouTube read access not configured (YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN missing).")
            return 0
        ch = yt.channels().list(part="contentDetails", mine=True).execute()
        items = ch.get("items") or []
        if not items:
            return 0
        uploads_pl = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        pl = yt.playlistItems().list(part="snippet", playlistId=uploads_pl, maxResults=15).execute()
        cand_ids = [
            str(it.get("snippet", {}).get("resourceId", {}).get("videoId", ""))
            for it in pl.get("items", [])
        ]
        missing_ids = [vid for vid in cand_ids if vid and vid not in known_yt_ids]
        if not missing_ids:
            return 0

        vr = yt.videos().list(part="snippet,statistics", id=",".join(missing_ids[:15])).execute()
        added = 0
        for item in vr.get("items", []):
            vid = str(item.get("id", ""))
            if not vid or vid in known_yt_ids:
                continue
            sn = item.get("snippet", {})
            st = item.get("statistics", {})
            title = str(sn.get("title", "")).strip()
            pub_date = str(sn.get("publishedAt", ""))[:10] or today_ist()
            tags = list(sn.get("tags") or [])
            video_records.append(
                {
                    "video_id": f"yt_{vid}",
                    "date": pub_date,
                    "genre": _infer_genre_from_text(title, tags),
                    "topic": title,
                    "title": title,
                    "hook": title,
                    "hook_style": "live-channel-import",
                    "length_sec": 35,
                    "scheduled_time": "12:30",
                    "youtube_id": vid,
                    "yt_views": int(st.get("viewCount", 0)),
                    "yt_likes": int(st.get("likeCount", 0)),
                    "yt_comments": int(st.get("commentCount", 0)),
                }
            )
            known_yt_ids.add(vid)
            added += 1
        return added
    except Exception as exc:
        print(f"[BRAIN] YouTube history import failed: {type(exc).__name__}: {str(exc)[:200]}")
        return 0


def _sync_youtube_stats(video_records: list[dict[str, Any]]) -> int:
    ids = [
        str(v["youtube_id"])
        for v in video_records
        if v.get("youtube_id") and not str(v["youtube_id"]).startswith("dryrun_")
    ]
    if not ids:
        return 0

    try:
        yt = _build_yt_readonly()
        if yt is None:
            print("[BRAIN] YouTube read access not configured, views not refreshed.")
            return 0
        by_id: dict[str, Any] = {}
        for i in range(0, len(ids), 50):
            resp = yt.videos().list(part="statistics", id=",".join(ids[i:i + 50])).execute()
            by_id.update({item["id"]: item.get("statistics", {}) for item in resp.get("items", [])})
        updated = 0
        for v in video_records:
            st = by_id.get(v.get("youtube_id", ""))
            if st:
                v["yt_views"] = int(st.get("viewCount", 0))
                v["yt_likes"] = int(st.get("likeCount", 0))
                v["yt_comments"] = int(st.get("commentCount", 0))
                updated += 1
        return updated
    except Exception as exc:
        print(f"[BRAIN] YouTube views sync failed: {type(exc).__name__}: {str(exc)[:200]}")
        return 0


def _sync_instagram_stats(video_records: list[dict[str, Any]]) -> None:
    token = os.getenv("IG_ACCESS_TOKEN", "").strip()
    if not token or "your_" in token:
        return
    for v in video_records[-15:]:
        ig_id = str(v.get("instagram_id", ""))
        if not ig_id or ig_id.startswith("dryrun_"):
            continue
        got = False
        last_err = ""
        for metrics in ("views,reach,likes,comments", "plays,reach,likes,comments"):
            try:
                r = requests.get(
                    f"{IG_GRAPH_BASE}/{ig_id}/insights",
                    params={"metric": metrics, "access_token": token},
                    timeout=15,
                )
            except Exception as exc:
                last_err = type(exc).__name__
                continue
            if r.status_code == 200:
                for item in r.json().get("data", []):
                    name = item.get("name")
                    val = (item.get("values") or [{}])[0].get("value", 0)
                    if name in ("plays", "views"):
                        v["ig_plays"] = int(val)
                    elif name == "reach":
                        v["ig_reach"] = int(val)
                got = True
                break
            last_err = f"HTTP {r.status_code}: {r.text[:140]}"
        if not got and last_err:
            print(f"[BRAIN] Instagram insights failed for {ig_id}: {last_err}")


def record_published_video_perf(slot: dict[str, Any]) -> None:
    """Persist published video metadata immediately so Brain never misses slots if evening tick doesn't run."""
    perf = load_performance()
    videos = perf.get("videos", [])
    vid = str(slot.get("video_id", ""))
    if not vid:
        return
    sd = slot.get("script_data") or {}
    row = {
        "video_id": vid,
        "date": today_ist(),
        "genre": slot.get("genre", sd.get("genre", "")),
        "character_name": slot.get("character_name", sd.get("character_name", "")),
        "topic": slot.get("topic", ""),
        "title": slot.get("title", sd.get("title", slot.get("topic", ""))),
        "hook": slot.get("hook", sd.get("hook", "")),
        "hook_style": slot.get("hook_style", ""),
        "thumbnail_hook": sd.get("thumbnail_hook", ""),
        "scenes_summary": " -> ".join(str(sc.get("line", ""))[:55] for sc in (sd.get("scenes") or [])[:4]),
        "length_sec": slot.get("duration_sec", 32),
        "scheduled_time": slot.get("slot_time", "12:30"),
        "youtube_id": slot.get("youtube_id", ""),
        "instagram_id": slot.get("instagram_id", ""),
        "yt_views": int(slot.get("yt_views", 0)),
        "yt_likes": int(slot.get("yt_likes", 0)),
        "yt_comments": int(slot.get("yt_comments", 0)),
        "predicted_views": int((sd.get("prediction") or {}).get("predicted_views", 0) or 0),
        "feeling": (sd.get("feeling") or {}).get("dominant", ""),
    }
    replaced = False
    for idx, existing in enumerate(videos):
        if existing.get("video_id") == vid:
            for stat_k in ("yt_views", "yt_likes", "yt_comments", "ig_plays", "ig_reach"):
                if stat_k in existing and not row.get(stat_k):
                    row[stat_k] = existing[stat_k]
            videos[idx] = row
            replaced = True
            break
    if not replaced:
        videos.append(row)
    perf["videos"] = videos[-120:]
    save_performance(perf)
    try:
        brain = load_brain()
        base = float((brain.get("central_brain") or {}).get("channel_baseline_views", 15) or 15)
        record_prediction(brain, row["title"], row["date"], base,
                          sd.get("feeling") or feeling_scores(row["title"]))
        save_brain(brain)
    except Exception as exc:
        print(f"[BRAIN-HIGH] prediction save skipped: {type(exc).__name__}: {str(exc)[:100]}")


def compute_smart_schedule_slots(cfg: dict[str, Any], perf_videos: list[dict[str, Any]]) -> list[str]:
    """Compute smart posting times across 24/7 hours (Asia/Kolkata)."""
    count = int(cfg.get("max_posts_24h", cfg.get("videos_per_day", 4)))
    start_s = str(cfg.get("work_start", "00:00"))
    end_s = str(cfg.get("work_end", "23:59"))
    t_start = datetime.strptime(start_s, "%H:%M")
    t_end = datetime.strptime(end_s, "%H:%M")

    real_vids = [v for v in perf_videos if (v.get("yt_views", 0) + v.get("ig_plays", 0)) > 0]
    if len(real_vids) < 6:
        default_slots = ["08:00", "11:30", "15:00", "18:30"]
        if count <= len(default_slots):
            return default_slots[:count]

    by_hour: dict[int, list[int]] = defaultdict(list)
    for v in real_vids:
        hr = int(str(v.get("scheduled_time", "12:30")).split(":")[0])
        by_hour[hr].append(int(v.get("yt_views", 0)) + int(v.get("ig_plays", 0)))

    span_mins = max(120, int((t_end - t_start - timedelta(minutes=60)).total_seconds() // 60))
    step = span_mins // max(1, count)
    slots: list[str] = []
    for i in range(count):
        base_dt = t_start + timedelta(minutes=45 + i * step)
        best_hr = max(by_hour, key=lambda h: sum(by_hour[h]) / len(by_hour[h])) if by_hour else base_dt.hour
        if abs(best_hr - base_dt.hour) == 1:
            base_dt += timedelta(minutes=20 if best_hr > base_dt.hour else -20)
        if base_dt >= t_end:
            base_dt = t_end - timedelta(minutes=15)
        slots.append(base_dt.strftime("%H:%M"))
    return slots


def _score_video_engagement(v: dict[str, Any]) -> float:
    views = int(v.get("yt_views", 0))
    likes = int(v.get("yt_likes", 0))
    comments = int(v.get("yt_comments", 0))
    return views + (likes * 8.0) + (comments * 15.0)


def run_pre_run_brain_sync(cfg: dict[str, Any]) -> dict[str, Any]:
    """Sync live channel history & views and extract relative winners even on small channels."""
    start = time.perf_counter()
    update_agent_state("improvement_agent", "working", "Pre-run live YT views & Brain sync", "Syncing channel videos & stats...")
    perf = load_performance()
    videos = perf.get("videos", [])
    bootstrapped = _bootstrap_channel_history(videos)
    synced_count = _sync_youtube_stats(videos)
    perf["videos"] = videos[-120:]
    save_performance(perf)

    live_videos = [
        v for v in videos
        if v.get("youtube_id") and not str(v["youtube_id"]).startswith("dryrun_")
    ]
    today = today_ist()
    mature = [v for v in live_videos if str(v.get("date", "")) < today] or live_videos
    measured = [int(v.get("yt_views", 0)) for v in mature[-20:]]
    avg_views = (sum(measured) / len(measured)) if measured else 0.0
    sorted_views = sorted(measured)
    median_views = sorted_views[len(sorted_views) // 2] if sorted_views else 0

    print(
        f"[BRAIN] Tracked {len(live_videos)} live videos (imported {bootstrapped}, views refreshed for {synced_count}); "
        f"avg views {avg_views:.1f}."
    )
    brain = load_brain()
    cs = brain.setdefault("central_brain", {})
    cs["channel_baseline_views"] = round(avg_views, 1)
    cs["channel_median_views"] = median_views
    cs["measured_mature_videos"] = len(measured)

    by_genre: dict[str, list[int]] = defaultdict(list)
    for v in live_videos[-25:]:
        g = str(v.get("genre", "")).strip()
        if g:
            by_genre[g].append(int(v.get("yt_views", 0)))

    # Relative winner threshold works even at early channel stages (<70 views)
    win_floor = max(25.0, avg_views * 1.15)
    prob_floor = max(10.0, avg_views * 0.55)
    winners = [g for g, vs in by_genre.items() if (sum(vs) / max(1, len(vs))) >= win_floor]
    probation = [g for g, vs in by_genre.items() if len(vs) >= 2 and (sum(vs) / len(vs)) < prob_floor and g not in winners]

    ranked = sorted(live_videos, key=_score_video_engagement, reverse=True)
    winning_hooks = [
        str(v.get("hook") or v.get("title", ""))[:85]
        for v in ranked[:4]
        if int(v.get("yt_views", 0)) > 0 and (v.get("hook") or v.get("title"))
    ]
    best_scripts = [
        {
            "title": str(v.get("title", ""))[:70],
            "genre": str(v.get("genre", "")),
            "hook": str(v.get("hook", ""))[:85],
            "scenes_summary": str(v.get("scenes_summary", ""))[:220],
            "yt_views": int(v.get("yt_views", 0)),
        }
        for v in ranked[:3]
        if int(v.get("yt_views", 0)) > 0 and v.get("scenes_summary")
    ]
    avoid_patterns = [
        str(v.get("title", ""))[:70]
        for v in ranked[-3:]
        if len(ranked) >= 4 and int(v.get("yt_views", 0)) < max(15, avg_views * 0.6)
    ]

    cs["winning_genres"] = winners[:6]
    cs["probation_genres"] = probation[:6]
    if winning_hooks:
        cs["winning_hooks"] = winning_hooks
    if best_scripts:
        cs["best_scripts"] = best_scripts
    if avoid_patterns:
        cs["avoid_patterns"] = avoid_patterns

    low_views = len(measured) >= 3 and (sum(measured[-3:]) / 3.0) < max(50.0, avg_views * 0.85)
    if low_views:
        hook_styles = [
            "question hook naming a concrete phone/AI problem in the first 3 words",
            "number hook (1 setting / 1 code / 30 seconds) with a visible payoff",
            "contradiction hook: common belief vs surprising real fact",
            "before/after hook showing the result in scene 1",
        ]
        day_idx = sum(ord(ch) for ch in today) % len(hook_styles)
        focus = winners[0] if winners else "AI Life Hacks & Tools"
        cs["next_experiment"] = (
            f"Low views (avg {avg_views:.1f}, median {median_views}). Test ONE variable today: "
            f"{hook_styles[day_idx]}. Stay inside winning genre '{focus}', avoid probation "
            f"genres {probation or []}, and do not repeat avoid_patterns. Judge success "
            f"against baseline {avg_views:.1f} views after 48h, not same-day numbers."
        )
    else:
        cs["next_experiment"] = "Views healthy vs baseline; keep winning genre/hook patterns and vary only the topic."
    try:
        update_high_brain(brain, live_videos, today, avg_views, winners, probation)
    except Exception as exc:  # high-level brain must never block publishing
        print(f"[BRAIN-HIGH] skipped: {type(exc).__name__}: {str(exc)[:120]}")
    save_brain(brain)
    if bootstrapped or synced_count:
        diag = (
            f"Synced {synced_count} live YT videos (imported {bootstrapped} channel uploads). "
            f"Avg views={avg_views:.1f}."
        )
        action = f"Winners={winners or ['discovering']}, top_hooks={len(winning_hooks)}."
        append_brain_thought("low_views_pivot" if low_views else "pre_run_sync", diag, action)
        if low_views:
            post_board_message("improvement_agent", "ALL", "feedback", f"[BRAIN PIVOT] {diag} {action}")

    update_agent_state(
        "improvement_agent",
        "done",
        "Pre-run Brain synced",
        f"Tracked {len(live_videos)} live Shorts (imported {bootstrapped}, avg {avg_views:.0f} views).",
        time_taken_sec=time.perf_counter() - start,
    )
    return {
        "synced": len(live_videos),
        "bootstrapped": bootstrapped,
        "low_views_pivot": low_views,
        "winners": winners,
        "probation": probation,
        "avg_views": round(avg_views, 1),
    }


def run_improvement_review(cfg: dict[str, Any], todays_videos: list[dict[str, Any]]) -> dict[str, Any]:
    start = time.perf_counter()
    update_agent_state("improvement_agent", "working", "Reviewing views & updating playbook", "Syncing YT/IG stats...")

    perf = load_performance()
    existing = perf.get("videos", [])
    by_vid = {v["video_id"]: v for v in existing if "video_id" in v}
    for tv in todays_videos:
        prev = by_vid.get(tv["video_id"], {})
        merged = {**prev, **tv}
        for stat_k in ("yt_views", "yt_likes", "yt_comments", "ig_plays", "ig_reach"):
            if stat_k in prev and not merged.get(stat_k):
                merged[stat_k] = prev[stat_k]
        by_vid[tv["video_id"]] = merged
    all_videos = list(by_vid.values())[-120:]

    _bootstrap_channel_history(all_videos)
    _sync_youtube_stats(all_videos)
    _sync_instagram_stats(all_videos)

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

    low_eng_videos = [
        v for v in recent7
        if int(v.get("yt_views", 0)) >= 30 and (int(v.get("yt_likes", 0)) / max(1, int(v.get("yt_views", 1)))) < 0.015
    ]
    voice_pacing_note = ""
    if low_eng_videos:
        voice_pacing_note = (
            f"Voice/pacing alert: {len(low_eng_videos)} recent video(s) had low engagement (<1.5% like/view); "
            "tighten first-1.5s hook and increase micro-beat cuts."
        )
        post_board_message("improvement_agent", "video_editor", "feedback", voice_pacing_note)

    insight_summary = voice_pacing_note or "Tracking live Shorts performance to refine hooks & pacing."
    last_review_date = str((perf.get("weekly_summary") or {}).get("updated_date", ""))
    should_call_llm = (not three_day_drop) and bool(recent7) and (last_review_date != today_ist())

    if should_call_llm:
        compact_recent = [
            {
                "title": str(v.get("title", ""))[:55],
                "genre": v.get("genre", ""),
                "hook": str(v.get("hook", ""))[:60],
                "views": v.get("yt_views", 0),
                "likes": v.get("yt_likes", 0),
            }
            for v in recent7[-10:]
        ]
        sys_p = (
            "You are the Improvement Agent for a Hindi/Hinglish YouTube Shorts studio. Compare top vs weak videos safely. "
            "Never suggest weakening QA or copyright rules. Return JSON: "
            "{\"summary\": str, \"experiment_note\": str, \"best_hook_rule\": str, \"ideal_length_sec\": int}."
        )
        user_p = f"Playbook:\n{playbook[:700]}\nQA warnings: {qa_failures[-4:]}\nRecent videos: {compact_recent}"
        parsed, provider = call_free_llm(sys_p, user_p, task_role="fast")
        if parsed and parsed.get("summary"):
            insight_summary = f"[{provider}] {parsed['summary']}"
            new_line = (
                f"- {today_ist()}: {parsed.get('experiment_note', parsed['summary'])} "
                f"(Hook: {parsed.get('best_hook_rule', 'Pattern-interrupt under 8 words')}; "
                f"Length: {parsed.get('ideal_length_sec', 32)}s)\n"
            )
            write_playbook(playbook.rstrip() + "\n" + new_line)
            brain = load_brain()
            sw_rules = brain.get("agent_brains", {}).get("script_writer", {}).setdefault("learned_rules", [])
            rule_txt = f"{today_ist()}: {parsed.get('best_hook_rule', 'Sharp hook under 8 words')}"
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
