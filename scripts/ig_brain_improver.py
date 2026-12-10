"""Autonomous Original-Content IG Brain — syncs IG Insights, evaluates niches/hashtags/skills, and steers daily Reels."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.ig_common import (  # noqa: E402
    BRAIN_FILE,
    DEFAULT_IG_VOICE,
    DEFAULT_NICHES,
    EDITING_SKILLS,
    IG_GRAPH_BASE,
    IST,
    MAX_DAILY_POSTS,
    POLICY_LOGS_FILE,
    POSTED_HISTORY_FILE,
    call_ig_llm,
    ensure_ig_dirs,
    has_banned_clip_reference,
    http_request,
    now_ist_iso,
    read_json,
    today_ist_str,
    write_json,
)


def _default_niche_stat() -> dict[str, Any]:
    return {"posts": 0, "total_plays": 0, "total_saves": 0, "total_shares": 0, "avg_plays": 0, "status": "testing"}


def _default_ig_brain() -> dict[str, Any]:
    now = now_ist_iso()
    niche_keys = list(DEFAULT_NICHES.keys())
    return {
        "updated_at": now,
        "central_strategy_brain": {
            "mission": (
                "Independently pick trending topics, write 100% original Gen Z English friend-style Reels, "
                "learn daily from live Instagram Insights, and scale winning monetizable niches."
            ),
            "only_original_content": True,
            "daily_reel_target": MAX_DAILY_POSTS,
            "max_daily_posts": MAX_DAILY_POSTS,
            "voice_language": "English (Gen Z best-friend)",
            "voice_name": DEFAULT_IG_VOICE,
            "min_target_plays": 1000,
            "active_niche": niche_keys[0],
            "active_editing_skill": EDITING_SKILLS[0],
            "active_duration_target_sec": 26,
            "active_hypothesis": "Lead with a casual Gen Z friend hook in <1.5s + dynamic stock B-roll cuts.",
            "last_skill_rotation_date": "",
        },
        "trend_brain": {
            "sources": ["google_news_rss", "reddit_public_json", "ig_insights_feedback"],
            "hook_rules": [
                "Talk like a best friend sharing something wild, never like a news anchor.",
                "Open in <1.5s with curiosity or a relatable contradiction; target 22-32s runtime.",
                "Use 5-8 relevant niche + trend hashtags per Reel.",
            ],
            "avoid_patterns": [],
        },
        "niche_brain": {
            "active_niches": list(niche_keys),
            "dropped_niches": [],
            "custom_niches": {},
            "niche_stats": {k: _default_niche_stat() for k in niche_keys},
        },
        "editor_brain": {
            "skill_queue": list(EDITING_SKILLS),
            "skill_stats": {
                s: {"posts": 0, "total_plays": 0, "avg_plays": 0, "status": "ready"} for s in EDITING_SKILLS
            },
            "visual_upgrades": [
                "Animated top retention progress bar",
                "High-contrast Gen Z kinetic captions in mobile-safe zone",
                "Subtle zoom punches on key moments + -16 LUFS voice over royalty-free BGM",
            ],
        },
        "hashtag_brain": {
            "top_hashtags": [],
            "hashtag_stats": {},
        },
        "thinking_log": [
            {
                "timestamp": now,
                "trigger": "init",
                "diagnosis": "Initialized autonomous original-content IG Brain (2 Reels/day, Gen Z English voice, zero creator clipping).",
                "action_taken": "Enabled niche testing, daily skill rotation, and live IG Insights learning loop.",
            }
        ],
    }


def _enforce_fixed_guardrails(brain: dict[str, Any]) -> dict[str, Any]:
    """Ensure immutable safety & quota rules can never be overridden by LLM or drift."""
    cs = brain.setdefault("central_strategy_brain", {})
    cs["only_original_content"] = True
    cs["daily_reel_target"] = MAX_DAILY_POSTS
    cs["max_daily_posts"] = MAX_DAILY_POSTS
    cs.setdefault("voice_language", "English (Gen Z best-friend)")
    cs.setdefault("voice_name", DEFAULT_IG_VOICE)

    nb = brain.setdefault("niche_brain", {})
    active = [n for n in nb.get("active_niches", []) if not has_banned_clip_reference(n)]
    if not active:
        active = list(DEFAULT_NICHES.keys())
    nb["active_niches"] = active
    nb.setdefault("dropped_niches", [])
    nb.setdefault("custom_niches", {})
    nb.setdefault("niche_stats", {})
    brain.pop("creator_brains", None)
    return brain


def load_ig_brain() -> dict[str, Any]:
    ensure_ig_dirs()
    data = read_json(BRAIN_FILE, None)
    if isinstance(data, dict) and "central_strategy_brain" in data and "niche_brain" in data:
        return _enforce_fixed_guardrails(data)
    brain = _default_ig_brain()
    save_ig_brain(brain)
    return brain


def save_ig_brain(brain: dict[str, Any]) -> None:
    ensure_ig_dirs()
    _enforce_fixed_guardrails(brain)
    brain["updated_at"] = now_ist_iso()
    write_json(BRAIN_FILE, brain)


def _sync_ig_insights(posts: list[dict[str, Any]]) -> int:
    token = os.getenv("IG_ACCESS_TOKEN", "").strip()
    if not token or "your_" in token:
        return 0
    synced = 0
    for row in posts[-20:]:
        ig_id = str(row.get("instagram_id", "")).strip()
        if not ig_id or row.get("dry_run"):
            continue
        for metrics_q in ("views,reach,likes,comments,shares,saved", "plays,reach,likes,comments,shares,saved"):
            try:
                code, raw = http_request(
                    "GET",
                    f"{IG_GRAPH_BASE}/{ig_id}/insights",
                    params={"metric": metrics_q, "access_token": token},
                    timeout=15,
                )
                if code != 200:
                    continue
                payload = json.loads(raw.decode("utf-8"))
                for item in payload.get("data", []):
                    name = str(item.get("name", ""))
                    val = int((item.get("values") or [{}])[0].get("value", 0) or 0)
                    row[f"ig_{name}"] = val
                if "ig_views" in row and "ig_plays" not in row:
                    row["ig_plays"] = row["ig_views"]
                elif "ig_plays" in row and "ig_views" not in row:
                    row["ig_views"] = row["ig_plays"]
                synced += 1
                break
            except Exception:
                continue
    return synced


def _post_plays(post: dict[str, Any]) -> int:
    return int(post.get("ig_plays", post.get("ig_views", 0)) or 0)


def _aggregate_stats(brain: dict[str, Any], live_posts: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    all_niche_keys = list(
        dict.fromkeys(list(DEFAULT_NICHES.keys()) + list(brain["niche_brain"].get("active_niches", [])) + list(brain["niche_brain"].get("dropped_niches", [])))
    )
    niche_stats = {k: _default_niche_stat() for k in all_niche_keys}
    skill_stats = {s: {"posts": 0, "total_plays": 0, "avg_plays": 0, "status": "ready"} for s in EDITING_SKILLS}
    tag_stats: dict[str, dict[str, int]] = {}

    for p in live_posts:
        plays = _post_plays(p)
        saves = int(p.get("ig_saved", 0) or 0)
        shares = int(p.get("ig_shares", 0) or 0)

        niche = str(p.get("niche", "")).strip()
        if niche:
            ns = niche_stats.setdefault(niche, _default_niche_stat())
            ns["posts"] += 1
            ns["total_plays"] += plays
            ns["total_saves"] += saves
            ns["total_shares"] += shares

        sk = str(p.get("edit_skill", "")).strip()
        if sk in skill_stats:
            skill_stats[sk]["posts"] += 1
            skill_stats[sk]["total_plays"] += plays

        for tag in p.get("hashtags") or []:
            t = str(tag).strip()
            if not t:
                continue
            ts = tag_stats.setdefault(t, {"posts": 0, "total_plays": 0, "avg_plays": 0})
            ts["posts"] += 1
            ts["total_plays"] += plays

    for _, row in niche_stats.items():
        if row["posts"] > 0:
            row["avg_plays"] = row["total_plays"] // row["posts"]
            if row["posts"] >= 2 and row["avg_plays"] >= 1000:
                row["status"] = "winner"
            elif row["posts"] >= 3 and row["avg_plays"] < 350:
                row["status"] = "underperforming"
            else:
                row["status"] = "testing"

    for _, row in skill_stats.items():
        if row["posts"] > 0:
            row["avg_plays"] = row["total_plays"] // row["posts"]
            row["status"] = "promoted" if row["avg_plays"] >= 1000 else "probation"

    for _, row in tag_stats.items():
        if row["posts"] > 0:
            row["avg_plays"] = row["total_plays"] // row["posts"]

    ranked_tags = sorted(tag_stats.items(), key=lambda kv: (kv[1]["avg_plays"], kv[1]["posts"]), reverse=True)
    brain["niche_brain"]["niche_stats"] = niche_stats
    brain["editor_brain"]["skill_stats"] = skill_stats
    brain["hashtag_brain"] = {
        "top_hashtags": [k for k, v in ranked_tags[:12] if v["avg_plays"] >= 300],
        "hashtag_stats": dict(ranked_tags[:30]),
    }
    return niche_stats, skill_stats


def _evaluate_and_pick_niche(brain: dict[str, Any], niche_stats: dict[str, Any], live_posts: list[dict[str, Any]]) -> str:
    nb = brain["niche_brain"]
    active: list[str] = list(nb.get("active_niches") or list(DEFAULT_NICHES.keys()))
    dropped: list[str] = list(nb.get("dropped_niches") or [])

    # Drop chronic underperformers only if at least 2 active niches remain
    for n_key in list(active):
        if len(active) <= 2:
            break
        st = niche_stats.get(n_key) or {}
        if int(st.get("posts", 0)) >= 3 and int(st.get("avg_plays", 0)) < 350:
            active.remove(n_key)
            if n_key not in dropped:
                dropped.append(n_key)
            st["status"] = "dropped"

    nb["active_niches"] = active
    nb["dropped_niches"] = dropped

    last_niche = str(live_posts[-1].get("niche", "")) if live_posts else str(brain["central_strategy_brain"].get("active_niche", ""))
    untested = [n for n in active if int((niche_stats.get(n) or {}).get("posts", 0)) < 2]
    if untested:
        # Rotate cleanly across untested niches first
        candidates = [n for n in untested if n != last_niche] or untested
        return candidates[0]

    winners = [n for n in active if (niche_stats.get(n) or {}).get("status") == "winner"]
    if winners and (datetime.now(IST).hour < 14 or len(winners) == len(active)):
        winners_sorted = sorted(winners, key=lambda n: int((niche_stats.get(n) or {}).get("avg_plays", 0)), reverse=True)
        return winners_sorted[0] if winners_sorted[0] != last_niche or len(winners_sorted) == 1 else winners_sorted[1]

    idx = active.index(last_niche) if last_niche in active else -1
    return active[(idx + 1) % len(active)]


def _rotate_daily_skill(brain: dict[str, Any], today: str, low_views: bool) -> str:
    cs = brain["central_strategy_brain"]
    queue = brain["editor_brain"].get("skill_queue") or list(EDITING_SKILLS)
    stats = brain["editor_brain"].get("skill_stats") or {}
    current = cs.get("active_editing_skill", queue[0])

    if cs.get("last_skill_rotation_date") != today or low_views:
        if not low_views:
            best_skill = max(queue, key=lambda s: int((stats.get(s) or {}).get("avg_plays", 0)))
            best_avg = int((stats.get(best_skill) or {}).get("avg_plays", 0))
            if best_avg >= 1200 and best_skill != current and (datetime.now(IST).day % 3 == 0):
                nxt = best_skill
            else:
                idx = queue.index(current) if current in queue else -1
                nxt = queue[(idx + 1) % len(queue)]
        else:
            idx = queue.index(current) if current in queue else -1
            nxt = queue[(idx + 1) % len(queue)]
        cs["active_editing_skill"] = nxt
        cs["last_skill_rotation_date"] = today
    return str(cs["active_editing_skill"])


def _ask_deep_strategy_llm(payload: dict[str, Any]) -> dict[str, Any] | None:
    sys_prompt = (
        "You are the Autonomous Strategy Brain for an original English Instagram Reels account (Gen Z best-friend style). "
        "FIXED RULE: 100% original content only — NEVER suggest creator clipping, stream reuploads, or external YouTubers. "
        "Analyze niche_stats, skill_stats, top_hashtags, and recent_posts. Decide what is working, what to drop, and what to test next. "
        "Return strict JSON: {\"diagnosis\": str, \"next_hypothesis\": str, \"recommended_niche\": str, "
        "\"niche_to_drop\": str, \"recommended_skill\": str, \"recommended_duration_sec\": int, "
        "\"new_hook_rule\": str, \"optional_new_niche\": {\"key\": str, \"display_name\": str, \"angle\": str, \"news_query\": str} | null}."
    )
    parsed, _ = call_ig_llm(sys_prompt, json.dumps(payload, ensure_ascii=False)[:5500], temperature=0.4, max_tokens=900)
    return parsed


def _apply_llm_strategy(brain: dict[str, Any], llm_plan: dict[str, Any], needs_pivot: bool) -> str:
    cs = brain["central_strategy_brain"]
    nb = brain["niche_brain"]
    tb = brain["trend_brain"]

    # Check optional brand-new niche proposed by brain (must pass original-content safety check)
    new_niche = llm_plan.get("optional_new_niche")
    if isinstance(new_niche, dict) and new_niche.get("key") and new_niche.get("angle"):
        raw_blob = json.dumps(new_niche, ensure_ascii=False)
        if not has_banned_clip_reference(raw_blob):
            n_key = re.sub(r"[^a-z0-9_]", "_", str(new_niche["key"]).lower()).strip("_")[:32]
            if n_key and n_key not in nb["active_niches"] and n_key not in nb["dropped_niches"]:
                nb["custom_niches"][n_key] = {
                    "display_name": str(new_niche.get("display_name") or n_key.replace("_", " ").title())[:40],
                    "banner_text": str(new_niche.get("display_name") or n_key)[:18].upper(),
                    "accent_rgb": [56, 189, 248],
                    "news_queries": [str(new_niche.get("news_query") or n_key.replace("_", " "))],
                    "reddit_subs": ["todayilearned", "technology"],
                    "default_hashtags": [f"#{re.sub(r'[^A-Za-z0-9]', '', n_key.title())}", "#Reels", "#DidYouKnow", "#RealTalk", "#OriginalContent"],
                    "angle": str(new_niche["angle"])[:180],
                }
                nb["active_niches"].append(n_key)
                nb["niche_stats"].setdefault(n_key, _default_niche_stat())

    drop_n = str(llm_plan.get("niche_to_drop", "")).strip()
    if drop_n in nb["active_niches"] and len(nb["active_niches"]) > 2:
        st = nb["niche_stats"].get(drop_n) or {}
        if int(st.get("posts", 0)) >= 2:
            nb["active_niches"].remove(drop_n)
            if drop_n not in nb["dropped_niches"]:
                nb["dropped_niches"].append(drop_n)
            st["status"] = "dropped"

    rec_n = str(llm_plan.get("recommended_niche", "")).strip()
    if rec_n in nb["active_niches"] and not has_banned_clip_reference(rec_n):
        cs["active_niche"] = rec_n

    rec_sk = str(llm_plan.get("recommended_skill", "")).strip()
    if rec_sk in EDITING_SKILLS and needs_pivot:
        cs["active_editing_skill"] = rec_sk

    rec_dur = int(llm_plan.get("recommended_duration_sec", cs.get("active_duration_target_sec", 26)) or 26)
    cs["active_duration_target_sec"] = max(20, min(34, rec_dur))

    hyp = str(llm_plan.get("next_hypothesis") or "").strip()
    if hyp and not has_banned_clip_reference(hyp):
        cs["active_hypothesis"] = hyp[:200]

    new_rule = str(llm_plan.get("new_hook_rule", "")).strip()
    if new_rule and not has_banned_clip_reference(new_rule) and new_rule not in tb["hook_rules"]:
        tb["hook_rules"].append(new_rule[:140])
        tb["hook_rules"] = tb["hook_rules"][-8:]

    return str(llm_plan.get("diagnosis") or "Autonomous brain updated strategy.")[:240]


def run_pre_run_strategy() -> dict[str, Any]:
    brain = load_ig_brain()
    today = today_ist_str()
    hist = read_json(POSTED_HISTORY_FILE, {"posts": []})
    posts = hist.get("posts", [])

    synced = _sync_ig_insights(posts)
    if synced:
        write_json(POSTED_HISTORY_FILE, hist)

    live_posts = [p for p in posts if not p.get("dry_run")]
    niche_stats, skill_stats = _aggregate_stats(brain, live_posts)

    recent_measured = [p for p in live_posts[-6:] if "ig_plays" in p or "ig_views" in p]
    low_views = len(recent_measured) >= 2 and all(_post_plays(p) < 500 for p in recent_measured[-2:])
    dropping = (
        len(recent_measured) >= 3
        and _post_plays(recent_measured[-3]) > _post_plays(recent_measured[-2]) > _post_plays(recent_measured[-1])
    )
    needs_pivot = low_views or dropping

    cs = brain["central_strategy_brain"]
    cs["active_niche"] = _evaluate_and_pick_niche(brain, niche_stats, live_posts)
    active_skill = _rotate_daily_skill(brain, today, needs_pivot)

    if needs_pivot:
        cur_dur = int(cs.get("active_duration_target_sec", 26))
        cs["active_duration_target_sec"] = 22 if cur_dur >= 25 else 25

    llm_plan = _ask_deep_strategy_llm(
        {
            "today": today,
            "synced_insights": synced,
            "low_views_alert": needs_pivot,
            "active_niches": brain["niche_brain"]["active_niches"],
            "dropped_niches": brain["niche_brain"]["dropped_niches"],
            "niche_stats": niche_stats,
            "skill_stats": skill_stats,
            "top_hashtags": brain["hashtag_brain"].get("top_hashtags", []),
            "recent_posts": live_posts[-8:],
            "current_niche": cs["active_niche"],
            "current_skill": active_skill,
            "hook_rules": brain["trend_brain"]["hook_rules"],
        }
    )

    if llm_plan and llm_plan.get("diagnosis"):
        diag = _apply_llm_strategy(brain, llm_plan, needs_pivot)
    elif needs_pivot:
        diag = (
            f"Low/dropping views detected. Pivoted to niche='{cs['active_niche']}', "
            f"skill='{cs['active_editing_skill']}', target={cs['active_duration_target_sec']}s."
        )
        cs["active_hypothesis"] = (
            f"Fast {cs['active_duration_target_sec']}s Gen Z friend hook in {cs['active_niche']} with {cs['active_editing_skill']}."
        )
    else:
        diag = (
            f"Daily autonomous check ({today}): niche='{cs['active_niche']}', "
            f"skill='{cs['active_editing_skill']}', insights synced={synced}."
        )

    thoughts = brain.setdefault("thinking_log", [])
    thoughts.insert(
        0,
        {
            "timestamp": now_ist_iso(),
            "trigger": "low_views_pivot" if needs_pivot else "daily_pre_run",
            "diagnosis": diag,
            "action_taken": f"Niche={cs['active_niche']}, skill={cs['active_editing_skill']}, target_dur={cs['active_duration_target_sec']}s",
        },
    )
    brain["thinking_log"] = thoughts[:40]
    save_ig_brain(brain)
    print(
        f"[IG-BRAIN] Ready: niche={cs['active_niche']}, skill={cs['active_editing_skill']}, "
        f"target={cs['active_duration_target_sec']}s, pivot={needs_pivot}"
    )
    return brain


def run_post_run_reflection() -> dict[str, Any]:
    brain = load_ig_brain()
    pol = read_json(POLICY_LOGS_FILE, {"logs": []})
    recent_holds = [x for x in pol.get("logs", [])[:10] if not x.get("approved")]
    avoid = brain["trend_brain"].setdefault("avoid_patterns", [])
    for h in recent_holds:
        for r in h.get("reasons", []):
            short = f"{h.get('niche', '')}:{str(r)[:75]}"
            if short not in avoid:
                avoid.append(short)
    brain["trend_brain"]["avoid_patterns"] = avoid[-25:]

    if recent_holds:
        brain.setdefault("thinking_log", []).insert(
            0,
            {
                "timestamp": now_ist_iso(),
                "trigger": "policy_reflection",
                "diagnosis": f"{len(recent_holds)} recent hold(s) logged in review_hold/.",
                "action_taken": "Updated trend_brain.avoid_patterns to tighten script & policy checks.",
            },
        )
        brain["thinking_log"] = brain["thinking_log"][:40]

    save_ig_brain(brain)
    print(f"[IG-BRAIN] Post-run reflection saved (avoid_patterns={len(avoid)}).")
    return brain


def main() -> None:
    parser = argparse.ArgumentParser(description="Autonomous Original-Content IG Reels Brain")
    parser.add_argument("--pre-run", action="store_true", help="Sync IG insights, evaluate niches, pick daily strategy")
    parser.add_argument("--post-run", action="store_true", help="Record post-run policy/performance lessons")
    args = parser.parse_args()
    if args.post_run:
        run_post_run_reflection()
    else:
        run_pre_run_strategy()


if __name__ == "__main__":
    main()
