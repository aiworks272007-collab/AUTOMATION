"""Autonomous Original-Content IG Brain — syncs IG Insights, tunes editing/hooks/hashtags, and steers trend-first Reels."""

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
    EDITING_SKILLS,
    IG_CRITIC_MIN_SCORE,
    IG_GRAPH_BASE,
    IG_MAX_DURATION_SEC,
    IG_MAX_WORDS,
    IG_MICRO_BEATS,
    IG_MIN_DURATION_SEC,
    IG_MIN_STOCK_QUERIES,
    IG_MIN_WORDS,
    IG_TREND_MAX_AGE_HOURS,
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
from src.trend_logic import infer_category  # noqa: E402

TREND_FIRST_HOOK_RULES = [
    "Talk like a sharp best friend sharing something wild and useful, never like a news anchor.",
    "Open in <1.5s with a 3-8 word curiosity/contradiction hook tied to the live trend.",
    "Exactly 8 micro-beats, 78-112 spoken words, 28-38s runtime, zero dead air.",
    "Every claim must stay faithful to the live trend evidence; never invent stats/quotes/guarantees.",
    "Use 5-8 topic-specific hashtags derived from the live trend, not fixed niche tags.",
]

TREND_SOURCES = [
    "GoogleTrendsIndia",
    "GoogleNewsIndia",
    "YouTubeTrendingIN",
    "YouTubeTrendingShorts",
    "RedditIndiaPublic",
    "HackerNews",
]

INSIGHT_METRICS = ("views", "plays", "reach", "likes", "comments", "shares", "saved", "total_interactions")


def _default_ig_brain() -> dict[str, Any]:
    now = now_ist_iso()
    return {
        "updated_at": now,
        "central_strategy_brain": {
            "mission": (
                "Trend-first original English Gen Z Reels: pick every topic from fresh live trend signals "
                "(no fixed niche or evergreen pool), write 100% original friend-style scripts, learn daily "
                "from live Instagram Insights, and scale what actually performs."
            ),
            "topic_mode": "trend_first_all_topics",
            "only_original_content": True,
            "daily_reel_target": MAX_DAILY_POSTS,
            "max_daily_posts": MAX_DAILY_POSTS,
            "voice_language": "English (Gen Z best-friend)",
            "voice_name": DEFAULT_IG_VOICE,
            "min_target_plays": 1000,
            "active_editing_skill": EDITING_SKILLS[0],
            "active_duration_target_sec": 32,
            "active_hypothesis": (
                "A 3-8 word friend-style hook in <1.5s + an 8-beat live-trend story with concrete visuals, "
                "one Agnes hero clip and crisp 1080p30 Lanczos rendering lifts saves and shares."
            ),
            "last_skill_rotation_date": "",
            "quality_gates": {
                "min_duration_sec": int(IG_MIN_DURATION_SEC),
                "max_duration_sec": int(IG_MAX_DURATION_SEC),
                "min_spoken_words": IG_MIN_WORDS,
                "max_spoken_words": IG_MAX_WORDS,
                "micro_beats": IG_MICRO_BEATS,
                "min_stock_queries": IG_MIN_STOCK_QUERIES,
                "critic_min_score": IG_CRITIC_MIN_SCORE,
                "trend_max_age_hours": IG_TREND_MAX_AGE_HOURS,
                "agnes_clips_per_reel": 1,
                "resolution": "1080x1920",
                "fps": 30,
            },
        },
        "trend_brain": {
            "schema_version": 2,
            "sources": list(TREND_SOURCES),
            "hook_rules": list(TREND_FIRST_HOOK_RULES),
            "avoid_patterns": [],
            "fresh_research_per_slot": True,
        },
        "editor_brain": {
            "skill_queue": list(EDITING_SKILLS),
            "skill_stats": {
                s: {"posts": 0, "total_plays": 0, "avg_plays": 0, "status": "ready"} for s in EDITING_SKILLS
            },
            "visual_upgrades": [
                "1080x1920 @ 30 FPS Lanczos-crisp renders",
                "One Agnes cinematic/illustrative hero clip per Reel with safe fallback",
                "Animated top retention progress bar",
                "High-contrast Gen Z kinetic captions in mobile-safe zone",
                "Subtle zoom punches on key moments + -16 LUFS voice over royalty-free BGM",
            ],
        },
        "hashtag_brain": {
            "top_hashtags": [],
            "hashtag_stats": {},
        },
        "topic_brain": {
            "category_stats": {},
            "note": "Dynamic category stats are for learning only; they never restrict live trend topics.",
        },
        "thinking_log": [
            {
                "timestamp": now,
                "trigger": "init",
                "diagnosis": "Initialized trend-first all-topic IG Brain (2 Reels/day, Gen Z English voice, zero creator clipping).",
                "action_taken": "Enabled per-run live trend research, daily skill rotation, and live IG Insights learning loop.",
            }
        ],
    }


def _default_skill_stats() -> dict[str, dict[str, Any]]:
    return {s: {"posts": 0, "total_plays": 0, "avg_plays": 0, "status": "ready"} for s in EDITING_SKILLS}


def _enforce_fixed_guardrails(brain: dict[str, Any]) -> dict[str, Any]:
    """Ensure immutable safety, quality & quota rules cannot be overridden by LLM or legacy data."""
    cs = brain.setdefault("central_strategy_brain", {})
    cs["topic_mode"] = "trend_first_all_topics"
    cs["only_original_content"] = True
    cs["daily_reel_target"] = MAX_DAILY_POSTS
    cs["max_daily_posts"] = MAX_DAILY_POSTS
    cs.setdefault("voice_language", "English (Gen Z best-friend)")
    cs.setdefault("voice_name", DEFAULT_IG_VOICE)
    cs.pop("active_niche", None)
    cs.pop("niche", None)
    try:
        dur = int(cs.get("active_duration_target_sec", 32) or 32)
    except (TypeError, ValueError):
        dur = 32
    cs["active_duration_target_sec"] = max(int(IG_MIN_DURATION_SEC), min(int(IG_MAX_DURATION_SEC), dur))
    if cs.get("active_editing_skill") not in EDITING_SKILLS:
        cs["active_editing_skill"] = EDITING_SKILLS[0]
    defaults = _default_ig_brain()["central_strategy_brain"]
    cs.setdefault("quality_gates", defaults["quality_gates"])
    cs["quality_gates"].update(
        {
            "min_duration_sec": int(IG_MIN_DURATION_SEC),
            "max_duration_sec": int(IG_MAX_DURATION_SEC),
            "min_spoken_words": IG_MIN_WORDS,
            "max_spoken_words": IG_MAX_WORDS,
            "micro_beats": IG_MICRO_BEATS,
            "min_stock_queries": IG_MIN_STOCK_QUERIES,
            "critic_min_score": IG_CRITIC_MIN_SCORE,
            "trend_max_age_hours": IG_TREND_MAX_AGE_HOURS,
            "agnes_clips_per_reel": 1,
            "resolution": "1080x1920",
            "fps": 30,
        }
    )

    tb = brain.setdefault("trend_brain", {})
    if int(tb.get("schema_version", 0) or 0) < 2:
        # Migrate legacy niche-era hook rules to the trend-first 28-38s standard once.
        tb["hook_rules"] = list(TREND_FIRST_HOOK_RULES)
        tb["schema_version"] = 2
        if not cs.get("active_hypothesis") or "niche" in str(cs.get("active_hypothesis", "")).lower():
            cs["active_hypothesis"] = defaults["active_hypothesis"]
    tb["sources"] = list(TREND_SOURCES)
    tb["fresh_research_per_slot"] = True
    clean_rules: list[str] = []
    for rule in list(tb.get("hook_rules") or []) + list(TREND_FIRST_HOOK_RULES):
        txt = re.sub(r"\s+", " ", str(rule or "")).strip()[:160]
        if not txt or has_banned_clip_reference(txt) or txt in clean_rules:
            continue
        clean_rules.append(txt)
    tb["hook_rules"] = clean_rules[:10]
    tb["avoid_patterns"] = [str(x)[:160] for x in (tb.get("avoid_patterns") or []) if str(x).strip()][-25:]

    eb = brain.setdefault("editor_brain", {})
    eb["skill_queue"] = list(EDITING_SKILLS)
    stats = eb.get("skill_stats") if isinstance(eb.get("skill_stats"), dict) else {}
    merged_stats = _default_skill_stats()
    for skill, row in stats.items():
        if skill in merged_stats and isinstance(row, dict):
            merged_stats[skill].update(row)
    eb["skill_stats"] = merged_stats
    upgrades = eb.get("visual_upgrades") if isinstance(eb.get("visual_upgrades"), list) else []
    for up in _default_ig_brain()["editor_brain"]["visual_upgrades"]:
        if up not in upgrades:
            upgrades.append(up)
    eb["visual_upgrades"] = upgrades[:10]

    hb = brain.setdefault("hashtag_brain", {})
    hb.setdefault("top_hashtags", [])
    hb.setdefault("hashtag_stats", {})

    brain.setdefault(
        "topic_brain",
        {
            "category_stats": {},
            "note": "Dynamic category stats are for learning only; they never restrict live trend topics.",
        },
    )
    brain["topic_brain"].setdefault("category_stats", {})

    brain.pop("niche_brain", None)
    brain.pop("creator_brains", None)
    return brain


def load_ig_brain() -> dict[str, Any]:
    ensure_ig_dirs()
    data = read_json(BRAIN_FILE, None)
    if isinstance(data, dict) and "central_strategy_brain" in data:
        return _enforce_fixed_guardrails(data)
    brain = _default_ig_brain()
    save_ig_brain(brain)
    return brain


def _ig_dry_run() -> bool:
    return os.getenv("IG_DRY_RUN", "").strip().lower() in {"1", "true", "yes"}


def save_ig_brain(brain: dict[str, Any]) -> None:
    ensure_ig_dirs()
    _enforce_fixed_guardrails(brain)
    brain["updated_at"] = now_ist_iso()
    if _ig_dry_run():
        print("[IG-BRAIN][DRY-RUN] Brain update kept in memory; persisted ig_brain.json untouched.")
        return
    write_json(BRAIN_FILE, brain)


def _metric_int(item: dict[str, Any]) -> int:
    values = item.get("values")
    if isinstance(values, list) and values:
        val = values[-1].get("value", 0) if isinstance(values[-1], dict) else values[-1]
        if isinstance(val, dict):
            val = val.get("value", 0)
    else:
        total = item.get("total_value")
        val = total.get("value", 0) if isinstance(total, dict) else total
    try:
        return int(float(val or 0))
    except (TypeError, ValueError):
        return 0


def _store_insight_metrics(row: dict[str, Any], items: list[dict[str, Any]]) -> int:
    """Merge lifetime insight metrics without letting a transient zero erase valid counts.

    Returns how many positive ``views``/``plays`` values were observed so callers
    keep probing legacy metric names even when a batch only returned reach/likes.
    """
    positive_play = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip().lower()
        if name not in INSIGHT_METRICS:
            continue
        val = _metric_int(item)
        key = f"ig_{name}"
        old = int(row.get(key, 0) or 0)
        if val > 0:
            row[key] = max(old, val)
            if name in {"views", "plays"}:
                positive_play += 1
        elif key not in row:
            row[key] = 0
        # Lifetime IG counters are cumulative; never overwrite a valid count with a transient zero.
    if positive_play:
        v = max(int(row.get("ig_views", 0) or 0), int(row.get("ig_plays", 0) or 0))
        if v > 0:
            row["ig_views"] = v
            row["ig_plays"] = v
    return positive_play


def _fetch_insights_metrics(ig_id: str, token: str, metrics_csv: str) -> tuple[int, list[dict[str, Any]], str]:
    try:
        code, raw = http_request(
            "GET",
            f"{IG_GRAPH_BASE}/{ig_id}/insights",
            params={"metric": metrics_csv, "period": "lifetime", "access_token": token},
            timeout=15,
        )
        if code != 200:
            return code, [], raw.decode("utf-8", "ignore")[:160]
        payload = json.loads(raw.decode("utf-8"))
        data = payload.get("data") if isinstance(payload, dict) else []
        return code, data if isinstance(data, list) else [], ""
    except Exception as exc:
        return 0, [], f"{type(exc).__name__}: {str(exc)[:120]}"


def _sync_ig_insights(posts: list[dict[str, Any]]) -> int:
    """Sync IG Reel insights metric-by-metric tolerant of Graph API version metric changes.

    A 200 response containing only zeros is NOT treated as a successful sync: older
    API versions return 0 for ``views`` while ``plays`` holds the real count (or vice
    versa), so we keep probing batch/individual metric names until a positive value
    arrives. Valid historical counts are never overwritten with zeros.
    """
    token = os.getenv("IG_ACCESS_TOKEN", "").strip()
    if not token or "your_" in token:
        return 0
    synced = 0
    batch_queries = [
        "views,reach,likes,comments,shares,saved,total_interactions",
        "plays,reach,likes,comments,shares,saved,total_interactions",
        "views,plays,reach,likes,comments,shares,saved",
        "views,reach,likes,comments",
        "plays,reach,likes,comments",
    ]
    for row in posts[-20:]:
        ig_id = str(row.get("instagram_id", "")).strip()
        if not ig_id or row.get("dry_run"):
            continue
        got_positive = False
        got_response = False
        last_err = ""
        for metrics_csv in batch_queries:
            code, items, err = _fetch_insights_metrics(ig_id, token, metrics_csv)
            if code == 200 and items:
                got_response = True
                if _store_insight_metrics(row, items) > 0:
                    got_positive = True
                    break
            elif err:
                last_err = err
        if not got_positive:
            # Fallback: query each metric separately so one unsupported metric cannot zero the whole post.
            fallback_errs: list[str] = []
            for metric in INSIGHT_METRICS:
                code, items, err = _fetch_insights_metrics(ig_id, token, metric)
                if code == 200 and items:
                    got_response = True
                    if _store_insight_metrics(row, items) > 0:
                        got_positive = True
                elif err:
                    fallback_errs.append(f"{metric}: {err}")
            if fallback_errs:
                last_err = fallback_errs[-1]
        existing_positive = any(int(row.get(f"ig_{m}", 0) or 0) > 0 for m in ("views", "plays"))
        if got_positive or got_response or existing_positive:
            row["ig_insights_synced_at"] = now_ist_iso()
            row.pop("ig_insights_error", None)
            synced += 1
        elif last_err:
            row["ig_insights_error"] = re.sub(r"\s+", " ", last_err)[:180]
    return synced


def _post_plays(post: dict[str, Any]) -> int:
    return max(int(post.get("ig_views", 0) or 0), int(post.get("ig_plays", 0) or 0))


def _aggregate_stats(
    brain: dict[str, Any],
    live_posts: list[dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    skill_stats = _default_skill_stats()
    tag_stats: dict[str, dict[str, int]] = {}
    category_stats: dict[str, dict[str, Any]] = {}

    for p in live_posts:
        plays = _post_plays(p)
        saves = int(p.get("ig_saved", 0) or 0)
        shares = int(p.get("ig_shares", 0) or 0)

        cat = str(p.get("category") or "").strip().lower()
        if not cat or cat == "original":
            cat = infer_category(f"{p.get('topic', '')} {p.get('hook_caption', '')}")
        cs = category_stats.setdefault(cat, {"posts": 0, "total_plays": 0, "total_saves": 0, "total_shares": 0, "avg_plays": 0})
        cs["posts"] += 1
        cs["total_plays"] += plays
        cs["total_saves"] += saves
        cs["total_shares"] += shares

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

    for cs in category_stats.values():
        if cs["posts"] > 0:
            cs["avg_plays"] = cs["total_plays"] // cs["posts"]

    for _, row in skill_stats.items():
        if row["posts"] > 0:
            row["avg_plays"] = row["total_plays"] // row["posts"]
            row["status"] = "promoted" if row["avg_plays"] >= 1000 else "probation"

    for _, row in tag_stats.items():
        if row["posts"] > 0:
            row["avg_plays"] = row["total_plays"] // row["posts"]

    ranked_tags = sorted(tag_stats.items(), key=lambda kv: (kv[1]["avg_plays"], kv[1]["posts"]), reverse=True)
    brain.setdefault("topic_brain", {})["category_stats"] = category_stats
    brain.setdefault("editor_brain", {})["skill_stats"] = skill_stats
    brain["hashtag_brain"] = {
        "top_hashtags": [k for k, v in ranked_tags[:12] if v["avg_plays"] >= 300],
        "hashtag_stats": dict(ranked_tags[:30]),
    }
    return skill_stats, category_stats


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
        "You are the Autonomous Strategy Brain for a trend-first original English Instagram Reels account "
        "(Gen Z best-friend style). FIXED RULES: 100% original content only — NEVER suggest creator clipping, "
        "stream reuploads, external YouTubers, fixed niches, pillars, or category restrictions. Topics always come "
        "from fresh live trend signals each run. Analyze skill_stats, category_stats, top_hashtags, and recent_posts. "
        "Decide what editing style, hook rule and duration target (strictly 28-38s) to use next. "
        "Return strict JSON: {\"diagnosis\": str, \"next_hypothesis\": str, \"recommended_skill\": str, "
        "\"recommended_duration_sec\": int, \"new_hook_rule\": str}."
    )
    parsed, _ = call_ig_llm(sys_prompt, json.dumps(payload, ensure_ascii=False)[:5500], temperature=0.4, max_tokens=900)
    return parsed


def _apply_llm_strategy(brain: dict[str, Any], llm_plan: dict[str, Any], needs_pivot: bool) -> str:
    cs = brain["central_strategy_brain"]
    tb = brain["trend_brain"]

    rec_sk = str(llm_plan.get("recommended_skill", "")).strip()
    if rec_sk in EDITING_SKILLS and needs_pivot:
        cs["active_editing_skill"] = rec_sk

    try:
        rec_dur = int(llm_plan.get("recommended_duration_sec", cs.get("active_duration_target_sec", 32)) or 32)
    except (TypeError, ValueError):
        rec_dur = 32
    cs["active_duration_target_sec"] = max(int(IG_MIN_DURATION_SEC), min(int(IG_MAX_DURATION_SEC), rec_dur))

    hyp = str(llm_plan.get("next_hypothesis") or "").strip()
    if hyp and not has_banned_clip_reference(" ".join(EDITING_SKILLS) + hyp):
        cs["active_hypothesis"] = hyp[:240]

    new_rule = str(llm_plan.get("new_hook_rule", "")).strip()
    if new_rule and not has_banned_clip_reference(new_rule) and new_rule not in tb["hook_rules"]:
        tb["hook_rules"].append(new_rule[:150])
        tb["hook_rules"] = tb["hook_rules"][-8:]

    return str(llm_plan.get("diagnosis") or "Autonomous brain updated strategy.")[:240]


def run_pre_run_strategy() -> dict[str, Any]:
    brain = load_ig_brain()
    today = today_ist_str()
    hist = read_json(POSTED_HISTORY_FILE, {"posts": []})
    posts = hist.get("posts", [])

    synced = _sync_ig_insights(posts)
    if synced and not _ig_dry_run():
        write_json(POSTED_HISTORY_FILE, hist)

    live_posts = [p for p in posts if not p.get("dry_run")]
    skill_stats, category_stats = _aggregate_stats(brain, live_posts)

    recent_measured = [p for p in live_posts[-6:] if "ig_plays" in p or "ig_views" in p]
    low_views = len(recent_measured) >= 2 and all(_post_plays(p) < 500 for p in recent_measured[-2:])
    dropping = (
        len(recent_measured) >= 3
        and _post_plays(recent_measured[-3]) > _post_plays(recent_measured[-2]) > _post_plays(recent_measured[-1])
    )
    needs_pivot = low_views or dropping

    cs = brain["central_strategy_brain"]
    active_skill = _rotate_daily_skill(brain, today, needs_pivot)

    if needs_pivot:
        cur_dur = int(cs.get("active_duration_target_sec", 32))
        cs["active_duration_target_sec"] = 30 if cur_dur >= 34 else 34
    cs["active_duration_target_sec"] = max(int(IG_MIN_DURATION_SEC), min(int(IG_MAX_DURATION_SEC), int(cs.get("active_duration_target_sec", 32))))

    # Proxy learning: when IG insights are blocked (synced=0), borrow the
    # YouTube brain's proven genre/hooks instead of rotating skills blind.
    proxy_signal = ""
    if synced == 0 and live_posts:
        try:
            yt_brain = read_json(ROOT_DIR / "data" / "brain.json", {})
            cb = yt_brain.get("central_brain", {}) if isinstance(yt_brain, dict) else {}
            wg = cb.get("winning_genres") or []
            wh = cb.get("winning_hooks") or []
            hl = cb.get("high_level") or {}
            weekly = hl.get("weekly_plan") or {}
            sequel = hl.get("sequel_plan") or {}
            if wg or wh:
                proxy_signal = (
                    f"IG insights blocked; proxy from YouTube brain: winning genres={wg}, "
                    f"proven hooks={wh[:3]}. Mirror that utility-first angle in Gen Z English. "
                    f"YT weekly plan={str(weekly)[:180]} sequel={str(sequel)[:120]} "
                    f"Lead with the strongest audience feeling in first 1.5s."
                )
                cs["proxy_signal"] = proxy_signal
                cs["active_hypothesis"] = (
                    f"Proxy mode (no IG insights): {proxy_signal} "
                    f"Skill={cs.get('active_editing_skill')}, target={cs.get('active_duration_target_sec')}s."
                )
        except Exception:
            proxy_signal = ""
    llm_plan = _ask_deep_strategy_llm(
        {
            "today": today,
            "synced_insights": synced,
            "low_views_alert": needs_pivot,
            "topic_mode": cs.get("topic_mode", "trend_first_all_topics"),
            "skill_stats": skill_stats,
            "category_stats": category_stats,
            "top_hashtags": brain["hashtag_brain"].get("top_hashtags", []),
            "recent_posts": live_posts[-8:],
            "current_skill": active_skill,
            "target_duration_sec": cs["active_duration_target_sec"],
            "hook_rules": brain["trend_brain"]["hook_rules"],
            "quality_gates": cs.get("quality_gates", {}),
            "proxy_signal": proxy_signal,
        }
    )

    if llm_plan and llm_plan.get("diagnosis"):
        diag = _apply_llm_strategy(brain, llm_plan, needs_pivot)
    elif needs_pivot:
        diag = (
            f"Low/dropping views detected. Keeping trend-first all-topic mode, "
            f"skill='{cs['active_editing_skill']}', target={cs['active_duration_target_sec']}s."
        )
        cs["active_hypothesis"] = (
            f"Fast {cs['active_duration_target_sec']}s Gen Z friend hook on a fresh live trend with "
            f"{cs['active_editing_skill']} and one Agnes hero clip."
        )
    else:
        diag = (
            f"Daily autonomous check ({today}): trend-first all-topic mode, "
            f"skill='{cs['active_editing_skill']}', insights synced={synced}."
        )

    if proxy_signal:
        # Producer reads active_hypothesis only; LLM/pivot branches above may
        # have overwritten it, so re-apply proxy cross-learning last.
        cs["proxy_signal"] = proxy_signal
        cs["active_hypothesis"] = (
            f"Proxy mode (no IG insights): {proxy_signal} "
            f"Skill={cs.get('active_editing_skill')}, target={cs.get('active_duration_target_sec')}s."
        )
        print(f"[IG-BRAIN][PROXY] insights_synced={synced} cross-learning from YT brain active")
        print(f"[IG-BRAIN][PROXY] {proxy_signal[:300]}")

    thoughts = brain.setdefault("thinking_log", [])
    thoughts.insert(
        0,
        {
            "timestamp": now_ist_iso(),
            "trigger": "low_views_pivot" if needs_pivot else "daily_pre_run",
            "diagnosis": diag,
            "action_taken": (
                f"Mode=trend_first_all_topics, skill={cs['active_editing_skill']}, "
                f"target_dur={cs['active_duration_target_sec']}s, categories_seen={list(category_stats.keys())}"
            ),
        },
    )
    brain["thinking_log"] = thoughts[:40]
    save_ig_brain(brain)
    print(
        f"[IG-BRAIN] Ready: mode=trend_first_all_topics, skill={cs['active_editing_skill']}, "
        f"target={cs['active_duration_target_sec']}s, pivot={needs_pivot}, insights_synced={synced}"
    )
    return brain


def run_post_run_reflection() -> dict[str, Any]:
    brain = load_ig_brain()
    pol = read_json(POLICY_LOGS_FILE, {"logs": []})
    recent_holds = [x for x in pol.get("logs", [])[:10] if not x.get("approved")]
    avoid = brain["trend_brain"].setdefault("avoid_patterns", [])
    for h in recent_holds:
        label = h.get("category") or h.get("niche") or str(h.get("topic", ""))[:18]
        for r in h.get("reasons", []):
            short = f"{label}:{str(r)[:75]}"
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
    parser = argparse.ArgumentParser(description="Autonomous Trend-First Original IG Reels Brain")
    parser.add_argument("--pre-run", action="store_true", help="Sync IG insights, tune strategy for trend-first Reels")
    parser.add_argument("--post-run", action="store_true", help="Record post-run policy/performance lessons")
    args = parser.parse_args()
    if args.post_run:
        run_post_run_reflection()
    else:
        run_pre_run_strategy()


if __name__ == "__main__":
    main()
