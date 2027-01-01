"""Employee 1: Trend Researcher — trend-first all-topic live discovery (no fixed niche/pillars/pool).

Every topic MUST be anchored to a real live trend signal fetched for the current
slot. No static/evergreen fallback is allowed to pretend to be trending.
"""

from __future__ import annotations

import html
import os
import re
import time
from datetime import datetime, timezone
from typing import Any

from .crew_orchestrator import CrewAgent, CrewRunner, CrewTask
from .niche_rules import is_safe_trend_signal, is_similar_topic, is_valid_trend_topic
from .state import (
    DATA_DIR,
    SCHEDULE_FILE,
    get_agent_brain,
    load_performance,
    post_board_message,
    read_board_messages,
    read_json,
    read_playbook,
    record_brain_decision,
    today_ist,
    update_agent_state,
    write_json,
)
from .trend_logic import (
    HOOK_STYLE_ROTATION,
    anchor_topic_to_live_signal,
    category_meta,
    filter_live_signals,
    infer_category,
    parse_iso_utc,
    select_diverse_signals,
    synthesize_topic_from_signal,
)
from .trend_sources import collect_live_trend_signals

TREND_BRIEF_FILE = DATA_DIR / "trend_brief.json"


def _clean(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))).strip()


def _fetch_recent_yt_channel_titles() -> list[str]:
    """Fetch last 25 uploaded titles from the user's YouTube channel to guarantee zero repeats."""
    cid = os.getenv("YT_CLIENT_ID", "").strip()
    cs = os.getenv("YT_CLIENT_SECRET", "").strip()
    rt = os.getenv("YT_REFRESH_TOKEN", "").strip()
    if not (cid and cs and rt) or "your_" in rt:
        return []
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        creds = Credentials(
            token=None,
            refresh_token=rt,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=cid,
            client_secret=cs,
            scopes=["https://www.googleapis.com/auth/youtube.readonly"],
        )
        creds.refresh(Request())
        yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
        ch = yt.channels().list(part="contentDetails", mine=True).execute()
        items = ch.get("items") or []
        if not items:
            return []
        uploads_pl = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        pl = yt.playlistItems().list(part="snippet", playlistId=uploads_pl, maxResults=25).execute()
        return [
            _clean(re.sub(r"#\S+", "", str(it["snippet"].get("title", ""))))
            for it in pl.get("items", [])
            if it.get("snippet", {}).get("title")
        ]
    except Exception:
        return []


def _recent_used_topics(brain: dict | None = None, extra_avoid: list[str] | None = None) -> list[str]:
    perf = load_performance()
    sched = read_json(SCHEDULE_FILE, {})
    seen = [str(v.get("topic", "")) for v in perf.get("videos", [])[-40:]]
    seen += [str(v.get("title", "")) for v in perf.get("videos", [])[-25:]]
    seen += [str(s.get("topic", "")) for s in sched.get("slots", []) if s.get("topic")]
    seen += _fetch_recent_yt_channel_titles()
    if brain:
        seen += list(brain.get("rejected_topics") or [])
        seen += list((brain.get("central") or {}).get("avoid_patterns") or [])
    if extra_avoid:
        seen += [str(x) for x in extra_avoid]
    return [t for t in dict.fromkeys(seen) if t]


def _enrich_topic_from_signal(topic_obj: dict[str, Any], signal: dict[str, Any], index: int) -> dict[str, Any]:
    """Fill category/visual/style metadata from the live signal while preserving LLM copy."""
    out = dict(topic_obj)
    category = str(out.get("category", "")).strip() or infer_category(
        f"{out.get('topic', '')} {out.get('fact_context', '')} {signal.get('title', '')} {signal.get('context', '')}"
    )
    meta = category_meta(category)
    base = synthesize_topic_from_signal(signal, index=index)
    out["category"] = category
    out["genre"] = str(out.get("genre") or meta["genre"])
    out["category_key"] = str(out.get("category_key") or meta["category_key"])
    out["visual_mode"] = str(out.get("visual_mode") or meta["visual_mode"])
    out["visual_style"] = str(out.get("visual_style") or base["visual_style"])
    out["tone"] = str(out.get("tone") or meta["tone"])
    out["pacing"] = str(out.get("pacing") or "8 tight micro-beats, 28-38s total, fresh cut every 3-4s")
    out["hashtag_pattern"] = str(out.get("hashtag_pattern") or base["hashtag_pattern"])
    out["hook_style"] = str(out.get("hook_style") or HOOK_STYLE_ROTATION[index % len(HOOK_STYLE_ROTATION)])
    try:
        out["target_length_sec"] = max(28, min(36, int(out.get("target_length_sec") or (30 + index % 5))))
    except (TypeError, ValueError):
        out["target_length_sec"] = 30 + index % 5
    # Anchor fields always come from the real fetched signal (never model-invented source/url/time).
    for key in ("trend_source", "trend_signal_title", "trend_url", "trend_evidence", "trend_fetched_at"):
        out[key] = signal.get(key, out.get(key, ""))
    if not out.get("reason"):
        out["reason"] = f"Anchored to live {out['trend_source']} trend signal fetched at {out['trend_fetched_at']}."
    return out


def _fit_script_beats(topic_obj: dict[str, Any]) -> dict[str, Any]:
    """Ensure every selected topic carries a concrete live-trend evidence string."""
    out = dict(topic_obj)
    src = str(out.get("trend_source") or "LiveTrend")
    title = str(out.get("trend_signal_title") or out.get("topic") or "").strip()
    url = str(out.get("trend_url") or "").strip()
    evidence = f"{src}: {title}"
    if url:
        evidence += f" ({url})"
    out["trend_evidence"] = evidence[:700]
    return out


def _build_live_compact_signals(signals: list[dict[str, Any]], limit: int = 18) -> list[dict[str, Any]]:
    compact: list[dict[str, Any]] = []
    for sig in signals[:limit]:
        compact.append(
            {
                "title": str(sig.get("title", ""))[:120],
                "source": sig.get("source", ""),
                "context": str(sig.get("context", ""))[:280],
                "url": sig.get("url", ""),
                "fetched_at": sig.get("fetched_at", ""),
            }
        )
    return compact


def run_trend_research(
    cfg: dict[str, Any],
    count: int = 1,
    *,
    slot_id: str = "",
    slot_time: str = "",
    platform: str = "youtube",
    extra_avoid: list[str] | None = None,
) -> dict[str, Any]:
    """Fetch fresh live trends for one production slot and synthesise trend-anchored topics."""
    start = time.perf_counter()
    fresh_ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    update_agent_state(
        "trend_researcher",
        "working",
        f"Scanning live all-topic trends for {slot_id or 'slot'}",
        "Collecting Google Trends/News, YouTube Trending/Shorts & public signals...",
    )

    messages = read_board_messages("trend_researcher", days=7)
    playbook = read_playbook()
    perf = load_performance()
    brain = get_agent_brain("trend_researcher")
    central = brain.get("central", {})
    avoid_topics = _recent_used_topics(brain, extra_avoid=extra_avoid)
    feedback_notes = [m["text"] for m in messages[-4:]]

    raw_signals, source_counts, source_errors = collect_live_trend_signals(
        include_youtube=True,
        include_optional_public=True,
    )

    # Drop recent duplicates first, then keep safe/concrete live signals (no niche filtering).
    safe_counts: dict[str, int] = {}
    unsafe_rejected = 0
    for sig in raw_signals:
        if not is_safe_trend_signal(f"{sig.get('title', '')} {sig.get('context', '')}"):
            unsafe_rejected += 1
            continue
        src = str(sig.get("source", "LiveTrend"))
        safe_counts[src] = safe_counts.get(src, 0) + 1

    filtered_signals = filter_live_signals(
        raw_signals,
        avoid_topics=avoid_topics,
        per_source_limit=max(8, min(20, count * 6)),
    )
    # If dedupe against recent history left nothing, still prefer live safety over static fallback.
    if not filtered_signals and raw_signals:
        filtered_signals = filter_live_signals(raw_signals, avoid_topics=[], per_source_limit=8)

    topics_out: list[dict[str, Any]] = []
    provider = "live-trend-synthesizer"
    genres_logged: list[str] = []

    if filtered_signals:
        chosen_for_prompt = select_diverse_signals(filtered_signals, max(count + 4, 8))
        compact_signals = _build_live_compact_signals(chosen_for_prompt, limit=16)
        sys_prompt = (
            "You are a trend-first YouTube Shorts / Instagram Reels editorial researcher for India. "
            "There is NO fixed niche, pillar, category allowlist, or topic pool. Live trend data decides the topic. "
            "Pick topics strictly from the LIVE SIGNALS provided. Every topic must name the exact live signal it is "
            "anchored to in trend_signal_title and use only facts present in that signal's title/context. "
            "Reject vague labels like 'viral news today'; require a concrete entity, event, person, place, number, or claim. "
            "If a signal context is thin, frame the story honestly around what was reported — never invent statistics, quotes, "
            "dates, medical cures, or financial guarantees. Prefer topics with clear viewer stakes and practical visual potential. "
            "Write topic/hook metadata in natural Hinglish/Hindi when language is Hindi, while fact_context can stay factual. "
            "Return ONLY valid JSON: {\"genres_found\": [str], \"topics\": [{\"topic\": str, \"fact_context\": str, "
            "\"trend_signal_title\": str, \"genre\": str, \"category\": str, \"category_key\": str, "
            "\"visual_mode\": \"ai_art\"|\"stock_mix\", \"visual_style\": str, \"tone\": str, \"pacing\": str, "
            "\"hashtag_pattern\": str, \"hook_style\": str, \"target_length_sec\": int, \"reason\": str}]}."
        )
        user_prompt = (
            f"Language: {cfg.get('language', 'Hindi')}\n"
            f"Platform: {platform}\nSlot: {slot_id or 'current'} at {slot_time or 'now'} IST\n"
            f"Mode: trend_first_all_topics (any safe topic category allowed)\n"
            f"Winning Genres: {central.get('winning_genres', [])}\n"
            f"Winning Hooks: {central.get('winning_hooks', [])}\n"
            f"Brain experiment directive: {central.get('next_experiment', '')}\n"
            f"Playbook:\n{playbook[:400]}\nBoard feedback: {feedback_notes}\n"
            f"Avoid repeating ANY of: {avoid_topics[:22]}\n"
            f"Recent channel stats: {[{'title': v.get('title', '')[:45], 'views': v.get('yt_views', 0)} for v in perf.get('videos', [])[-5:]]}\n"
            f"LIVE SIGNALS fetched at {fresh_ts}:\n{compact_signals}\n"
            f"Return {count} distinct, visualizable, high-retention topics; each anchored to one exact live signal title."
        )

        def _anchored_ok(t: Any) -> tuple[dict[str, Any] | None, str]:
            if not isinstance(t, dict):
                return None, "Topic item is not an object."
            topic_txt = str(t.get("topic", "")).strip()
            fact_txt = str(t.get("fact_context", "")).strip()
            if not is_valid_trend_topic(topic_txt, fact_txt, avoid_topics):
                return None, "Topic/fact is vague, unsafe, duplicate, or lacks concrete fact_context."
            anchored = anchor_topic_to_live_signal(t, filtered_signals)
            if anchored is None:
                return None, "Topic is not grounded in any live signal fetched for this slot."
            return anchored, "OK"

        def _topic_guardrail(data: dict) -> tuple[bool, str]:
            cand = data.get("topics")
            if not isinstance(cand, list) or len(cand) < count:
                return False, f"Need at least {count} distinct topic objects in 'topics'."
            unique: list[dict] = []
            for t in cand:
                anchored, reason = _anchored_ok(t)
                if anchored is None:
                    continue
                if is_similar_topic(str(anchored.get("topic", "")), [str(u.get("topic", "")) for u in unique]):
                    continue
                unique.append(anchored)
            if len(unique) < count:
                return False, "Topics repeated, lacked a live trend anchor/evidence, or had weak fact_context."
            return True, "OK"

        agent = CrewAgent(
            agent_id="trend_researcher",
            role="Trend-First All-Topic Editorial Researcher",
            goal="Find non-repeating, concrete, visualizable topics anchored to real live trend signals across every safe category.",
            backstory="Scans broad live Google/YouTube/public trends per slot and blocks vague, unsafe, or unsupported ideas — never restricts to a fixed niche.",
        )
        task = CrewTask(
            description=f"Select {count} live-trend-anchored topic(s) for slot {slot_id or 'current'}.",
            expected_output="JSON with genres_found and topics list including trend_signal_title and fact_context.",
            agent=agent,
            system_prompt=sys_prompt,
            user_payload=user_prompt,
            guardrail_fn=_topic_guardrail,
            max_retries=0,
            task_role="research",
        )
        parsed, llm_used, _ = CrewRunner([agent], [task]).run_task(task)
        if parsed and isinstance(parsed.get("topics"), list):
            fresh: list[dict[str, Any]] = []
            used_titles: list[str] = []
            sig_by_title = {str(s.get("title", "")).strip().lower(): s for s in filtered_signals}
            for idx, t in enumerate(parsed["topics"]):
                anchored, _ = _anchored_ok(t)
                if anchored is None:
                    continue
                if is_similar_topic(str(anchored.get("topic", "")), used_titles):
                    continue
                # Locate the exact matched live signal object to enrich metadata.
                sig_obj = sig_by_title.get(str(anchored.get("trend_signal_title", "")).strip().lower())
                if sig_obj is None:
                    sig_obj = next(
                        (
                            s
                            for s in filtered_signals
                            if str(s.get("title", "")).strip().lower()
                            == str(anchored.get("trend_signal_title", "")).strip().lower()
                        ),
                        None,
                    )
                if sig_obj is None:
                    continue
                enriched = _enrich_topic_from_signal(anchored, sig_obj, idx)
                enriched = _fit_script_beats(enriched)
                fresh.append(enriched)
                used_titles.append(str(enriched.get("topic", "")))
            if len(fresh) >= count:
                topics_out = fresh[:count]
                genres_logged = list(parsed.get("genres_found") or [])
                provider = llm_used

    if len(topics_out) < count:
        need = count - len(topics_out)
        used_titles = [str(t.get("topic", "")) for t in topics_out]
        remaining = [s for s in filtered_signals if not is_similar_topic(str(s.get("title", "")), used_titles)]
        picked_signals = select_diverse_signals(remaining, need)
        for idx, sig in enumerate(picked_signals):
            topic = synthesize_topic_from_signal(sig, index=len(topics_out) + idx)
            topics_out.append(_fit_script_beats(topic))
        if picked_signals:
            provider = f"{provider}+live-signals" if topics_out and provider != "live-trend-synthesizer" else "live-trend-synthesizer"
        genres_logged = [t.get("genre", "Trending Now") for t in topics_out]

    topics_out = topics_out[:count]
    source_breakdown: dict[str, int] = {}
    for sig in raw_signals:
        s_name = str(sig.get("source", "Other"))
        source_breakdown[s_name] = source_breakdown.get(s_name, 0) + 1

    rejected_dups = [
        str(sig.get("title", ""))[:80]
        for sig in raw_signals
        if is_similar_topic(str(sig.get("title", "")), avoid_topics)
    ][:12]

    brief: dict[str, Any] = {
        "date": today_ist(),
        "fetched_at": fresh_ts,
        "fresh_for_slot": slot_id,
        "slot_time": slot_time,
        "platform": platform,
        "mode": "trend_first_all_topics",
        "content_mix": "trend_first",
        "genres_found": genres_logged or [t.get("genre", "Trending Now") for t in topics_out],
        "provider": provider,
        "acted_on_feedback": bool(feedback_notes),
        "research_telemetry": {
            "total_signals_scanned": len(raw_signals),
            "live_signals_safe": sum(safe_counts.values()),
            "live_signals_kept": len(filtered_signals),
            "unsafe_signals_rejected": unsafe_rejected,
            "sources_breakdown": source_counts or source_breakdown,
            "source_errors": source_errors,
            "rejected_duplicates": rejected_dups,
            "winning_genres": central.get("winning_genres", []),
            "probation_genres": central.get("probation_genres", []),
            "sample_signals": [
                {"title": str(s.get("title", ""))[:90], "source": s.get("source", "")}
                for s in filtered_signals[:12]
            ],
        },
        "topics": topics_out,
    }
    if not topics_out:
        brief["error"] = "No safe live trend signals available for this slot; static fallback is disabled."
    write_json(TREND_BRIEF_FILE, brief)

    for t in topics_out:
        record_brain_decision(
            "trend_researcher",
            "approved",
            t.get("topic", ""),
            f"Live anchor={t.get('trend_source', '')} ({provider})",
            85,
        )

    for t in topics_out:
        if not str(t.get("trend_evidence", "")).strip():
            t["trend_evidence"] = f"{t.get('trend_source', 'LiveTrend')}: {t.get('trend_signal_title', '')}"

    genre_summary = ", ".join(dict.fromkeys(str(t.get("genre", "Trending")) for t in topics_out))
    if topics_out:
        post_board_message(
            "trend_researcher",
            "script_writer",
            "info",
            f"{len(topics_out)} live-trend topic(s) ready for {slot_id or 'slot'} ({provider}): "
            f"{[t['topic'][:38] for t in topics_out]}.",
        )
        update_agent_state(
            "trend_researcher",
            "done",
            f"Found {len(topics_out)} live trend topic(s)",
            f"Categories: {genre_summary} ({provider}). Scanned {len(raw_signals)} live signals.",
            time_taken_sec=time.perf_counter() - start,
        )
    else:
        post_board_message(
            "trend_researcher",
            "manager",
            "warning",
            f"No safe live trends available for {slot_id or 'slot'} (scanned {len(raw_signals)} signals). Static fallback disabled.",
        )
        update_agent_state(
            "trend_researcher",
            "failed",
            "No live trend topic",
            "Live trend sources returned zero usable signals for this slot.",
            time_taken_sec=time.perf_counter() - start,
        )
    return brief
