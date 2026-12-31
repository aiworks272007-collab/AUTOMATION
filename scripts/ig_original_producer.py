"""Standalone Trend-First Original IG Reel Producer.

Every Reel topic comes from fresh live trend signals (Google Trends/News India,
YouTube Trending/Shorts, optional public signals). There is NO fixed niche,
pillar, category allowlist, evergreen topic pool, or offline script fallback.

Output contract: 8 micro-beats, 78-112 spoken words, 28-38s pacing, concrete
distinct visuals, >=6 stock queries, critic >=8/10, and one Agnes hero clip
(cinematic/illustrative only, with automatic fallback to stock visuals).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import html
import json
import math
import os
import re
import struct
import subprocess
import sys
import wave
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.ig_brain_improver import load_ig_brain  # noqa: E402
from scripts.ig_common import (  # noqa: E402
    CATEGORY_ACCENTS,
    DEFAULT_ACCENT_RGB,
    DEFAULT_BANNER_TEXT,
    DEFAULT_IG_VOICE,
    EDIT_PLAN_FILE,
    IG_CRITIC_MIN_SCORE,
    IG_MAX_DURATION_SEC,
    IG_MAX_WORDS,
    IG_MICRO_BEATS,
    IG_MIN_DURATION_SEC,
    IG_MIN_STOCK_QUERIES,
    IG_MIN_WORDS,
    IG_TREND_MAX_AGE_HOURS,
    IST,
    POLICY_LOGS_FILE,
    POSTED_HISTORY_FILE,
    SKILL_CONFIGS,
    WORK_ASSETS_DIR,
    call_ig_llm_guarded,
    clean_hashtags,
    ensure_ig_dirs,
    get_ffmpeg_bin,
    has_banned_clip_reference,
    http_request,
    now_ist_iso,
    probe_media_duration,
    read_json,
    write_json,
)
from src.agnes_provider import (  # noqa: E402
    agnes_clip_budget,
    build_agnes_prompt,
    generate_agnes_clip,
    is_agnes_available,
    pick_agnes_scene_indices,
)
from src.quality_rules import compute_voice_tempo, validate_ig_script_quality  # noqa: E402
from src.trend_logic import (  # noqa: E402
    category_meta,
    filter_live_signals,
    infer_category,
    select_diverse_signals,
    synthesize_topic_from_signal,
)
from src.trend_sources import collect_live_trend_signals  # noqa: E402
from src.tts_fallback import synthesize_scene_with_fallbacks  # noqa: E402

WIDTH, HEIGHT = 1080, 1920
TARGET_DURATION_SEC = 32.0
_ALLOWED_EDIT_SKILLS = set(SKILL_CONFIGS.keys())


def _clean_text(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))).strip()


def _recent_used_topics() -> set[str]:
    seen: set[str] = set()
    hist = read_json(POSTED_HISTORY_FILE, {"posts": []})
    pol = read_json(POLICY_LOGS_FILE, {"logs": []})
    for row in hist.get("posts", [])[-60:] + pol.get("logs", [])[-40:]:
        for key in ("topic", "source_id", "trend_signal_title"):
            val = str(row.get(key, "")).strip().lower()
            if val:
                seen.add(val)
    return seen


def _build_trend_anchor(topic_obj: dict[str, Any]) -> dict[str, str]:
    existing = topic_obj.get("trend_anchor")
    if isinstance(existing, dict):
        source = str(existing.get("source") or topic_obj.get("trend_source") or "").strip()
        signal_title = str(
            existing.get("signal_title") or topic_obj.get("trend_signal_title") or topic_obj.get("topic") or ""
        ).strip()
        url = str(existing.get("url") or topic_obj.get("trend_url") or "").strip()
        evidence = str(
            existing.get("evidence")
            or topic_obj.get("trend_evidence")
            or f"{source}: {signal_title}"
        ).strip()
        fetched_at = str(existing.get("fetched_at") or topic_obj.get("trend_fetched_at") or "").strip()
    else:
        source = str(topic_obj.get("trend_source") or topic_obj.get("signal_source") or "").strip()
        signal_title = str(topic_obj.get("trend_signal_title") or topic_obj.get("topic") or "").strip()
        url = str(topic_obj.get("trend_url") or "").strip()
        evidence = str(topic_obj.get("trend_evidence") or "").strip()
        fetched_at = str(topic_obj.get("trend_fetched_at") or "").strip()
    if not evidence and (source or signal_title):
        evidence = f"{source}: {signal_title}" + (f" ({url})" if url else "")
    return {
        "source": source,
        "signal_title": signal_title,
        "url": url,
        "evidence": evidence,
        "fetched_at": fetched_at,
    }


def _select_live_topics(
    max_candidates: int,
    used_topics: set[str] | list[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch fresh broad live signals and build anchored topics. Never uses a static pool."""
    raw_signals, source_counts, source_errors = collect_live_trend_signals(
        include_youtube=True,
        include_optional_public=True,
    )
    telemetry: dict[str, Any] = {
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "raw_signals": len(raw_signals),
        "source_counts": dict(source_counts or {}),
        "source_errors": dict(source_errors or {}),
        "safe_signals": 0,
        "selected_signals": 0,
    }
    if not raw_signals:
        raise RuntimeError(
            "No live trend signals returned by any source; static/evergreen fallback is disabled."
        )

    avoid = list(used_topics or [])
    filtered = filter_live_signals(
        raw_signals,
        avoid_topics=avoid,
        per_source_limit=max(8, max_candidates * 4),
    )
    if not filtered:
        # Live signals existed, but recent-topic dedupe emptied the list. Keep safety
        # and concrete-anchor filtering; never fabricate a fallback topic.
        filtered = filter_live_signals(raw_signals, avoid_topics=[], per_source_limit=max(8, max_candidates * 4))

    with_url = [s for s in filtered if str(s.get("url", "")).strip()]
    if with_url:
        filtered = with_url
    telemetry["safe_signals"] = len(filtered)
    if not filtered:
        raise RuntimeError(
            "Live trend sources returned no safe, concrete, URL-backed signals; static fallback is disabled."
        )

    picked = select_diverse_signals(filtered, max(1, max_candidates + 3))
    telemetry["selected_signals"] = len(picked)
    topics: list[dict[str, Any]] = []
    for idx, sig in enumerate(picked):
        topic_obj = synthesize_topic_from_signal(sig, index=idx)
        anchor = _build_trend_anchor(topic_obj)
        topic_obj.update(
            {
                "trend_anchor": anchor,
                "signal_source": anchor["source"],
                "trend_source": anchor["source"],
                "trend_signal_title": anchor["signal_title"],
                "trend_url": anchor["url"],
                "trend_evidence": anchor["evidence"],
                "trend_fetched_at": anchor["fetched_at"],
            }
        )
        topics.append(topic_obj)
    return topics, telemetry


def _trim_whole_words(text: str, max_chars: int = 44) -> str:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(clean) <= max_chars:
        return clean
    trimmed = clean[:max_chars].rsplit(" ", 1)[0].strip(" ,:-—")
    return trimmed or clean[:max_chars]


def _with_anchor(payload: dict[str, Any], topic_obj: dict[str, Any], anchor: dict[str, str]) -> dict[str, Any]:
    out = dict(payload)
    out["topic"] = str(topic_obj.get("topic", ""))
    out["trend_evidence"] = anchor.get("evidence", "")
    out["trend_anchor"] = anchor
    return out


_VISUAL_QUERY_STOP = {
    "the", "and", "with", "from", "into", "over", "under", "this", "that",
    "cinematic", "scene", "shot", "visual", "image", "editorial", "illustration",
    "detailed", "dramatic", "vibrant", "vertical", "portrait", "style", "photo",
    "video", "clip", "realistic", "background", "foreground", "wide", "close",
}


def _derive_visual_query(scene_visual: str) -> str:
    words: list[str] = []
    for raw in re.findall(r"[A-Za-z]{3,}", scene_visual or ""):
        word = raw.lower()
        if word in _VISUAL_QUERY_STOP or word in words:
            continue
        words.append(word)
        if len(words) >= 3:
            break
    return " ".join(words)


def _repair_visual_query(
    raw_query: str,
    scene_visual: str,
    topic_obj: dict[str, Any],
) -> str:
    """Keep a stock search literal and valid: 2-5 words, <=42 chars.

    LLMs sometimes return one vague word or a long phrase; derive a concrete
    replacement from the already-approved scene_visual / live topic instead of
    rejecting an otherwise valid script.
    """
    def _tokens(text: str) -> list[str]:
        return [w.lower() for w in re.findall(r"[A-Za-z0-9]{2,}", str(text or ""))]

    raw_tokens = _tokens(raw_query)
    raw_joined = " ".join(raw_tokens)
    if 2 <= len(raw_tokens) <= 5 and len(raw_joined) <= 42:
        return raw_joined

    candidates: list[str] = []
    ordered = (
        raw_tokens[:2]
        + _tokens(_derive_visual_query(scene_visual))
        + _tokens(str(topic_obj.get("topic", "")))
        + _tokens(str(topic_obj.get("fact_context", "")))
    )
    for word in ordered:
        if len(word) < 2 or word in _VISUAL_QUERY_STOP or word in candidates:
            continue
        if candidates and len(" ".join(candidates + [word])) > 42:
            continue
        candidates.append(word)
        if len(candidates) >= 4:
            break
    for fallback in ("trending", "visual"):
        if len(candidates) >= 2:
            break
        if fallback not in candidates and len(" ".join(candidates + [fallback])) <= 42:
            candidates.append(fallback)
    if len(candidates) < 2:
        return "trending visual"
    while len(candidates) > 2 and (len(candidates) > 5 or len(" ".join(candidates)) > 42):
        candidates.pop()
    return " ".join(candidates[:5])


def _sanitize_script_payload(
    payload: dict[str, Any],
    topic_obj: dict[str, Any],
    anchor: dict[str, str],
    fallback_hashtags: list[str],
) -> dict[str, Any]:
    raw_scenes = payload.get("scenes") if isinstance(payload.get("scenes"), list) else []
    scenes: list[dict[str, str]] = []
    for sc in raw_scenes:
        if not isinstance(sc, dict):
            continue
        line = re.sub(r"\s+", " ", str(sc.get("line") or sc.get("spoken_line") or sc.get("narration") or "")).strip()
        scene_visual = re.sub(
            r"\s+",
            " ",
            str(sc.get("scene_visual") or sc.get("visual") or sc.get("visual_prompt") or ""),
        ).strip()
        visual_query = _repair_visual_query(
            str(sc.get("visual_query") or sc.get("stock_query") or sc.get("search_query") or ""),
            scene_visual,
            topic_obj,
        )
        caption = re.sub(r"\s+", " ", str(sc.get("caption") or sc.get("on_screen_text") or "")).strip().upper()
        if caption:
            caption = " ".join(caption.split()[:6])
        if not caption and line:
            words = re.findall(r"[^\W_]+", line, flags=re.UNICODE)
            caption = " ".join(words[:3]).upper()[:24]
        if not caption:
            caption = "LIVE UPDATE"
        scenes.append(
            {
                "line": line,
                "scene_visual": scene_visual,
                "visual_query": visual_query,
                "stock_query": visual_query,
                "caption": caption,
            }
        )
    hook_caption = _trim_whole_words(
        re.sub(r"\s+", " ", str(payload.get("hook_caption") or payload.get("hook") or "")).strip(),
        44,
    )
    if len(hook_caption.split()) > 8:
        hook_caption = _trim_whole_words(" ".join(hook_caption.split()[:8]), 44)
    post_caption = re.sub(
        r"\s+",
        " ",
        str(payload.get("post_caption") or payload.get("caption") or "").strip(),
    ).strip()
    if len(post_caption) < 8:
        topic_line = re.sub(r"\s+", " ", str(topic_obj.get("topic", ""))).strip()
        post_caption = (
            f"{topic_line}. Here is what is actually happening and why it matters — save this for later."
            if topic_line
            else "Here is what is actually happening in this live trend and why it matters — save this for later."
        )
    if hook_caption and post_caption.strip().lower() == hook_caption.strip().lower():
        post_caption = f"{post_caption} — here is the context you need before you scroll."
    if len(post_caption) > 2100:
        post_caption = post_caption[:2100].rsplit(" ", 1)[0].strip()
    hashtags = clean_hashtags(payload.get("hashtags") or [], fallback_hashtags)
    spoken = " ".join(str(sc.get("line", "")).strip() for sc in scenes if str(sc.get("line", "")).strip())
    return {
        "hook_caption": hook_caption,
        "post_caption": post_caption,
        "caption": post_caption,
        "hashtags": hashtags,
        "scenes": scenes,
        "spoken_script": spoken,
        "topic": str(topic_obj.get("topic", "")),
        "trend_evidence": anchor.get("evidence", ""),
        "trend_anchor": anchor,
        "is_fallback": False,
    }


def _write_and_critique_genz_script(
    topic_obj: dict[str, Any],
    brain: dict[str, Any],
    idx: int,
) -> dict[str, Any]:
    """Write an 8-beat trend-grounded script, then pass a real >=8/10 critic gate."""
    cs = brain.get("central_strategy_brain", {})
    tb = brain.get("trend_brain", {})
    top_tags = (brain.get("hashtag_brain") or {}).get("top_hashtags") or []
    try:
        target_dur = int(cs.get("active_duration_target_sec", TARGET_DURATION_SEC) or TARGET_DURATION_SEC)
    except (TypeError, ValueError):
        target_dur = int(TARGET_DURATION_SEC)
    target_dur = max(int(IG_MIN_DURATION_SEC), min(int(IG_MAX_DURATION_SEC), target_dur))

    anchor = _build_trend_anchor(topic_obj)
    category = str(topic_obj.get("category") or "").strip() or infer_category(
        f"{topic_obj.get('topic', '')} {topic_obj.get('fact_context', '')}"
    )
    meta = category_meta(category)
    fallback_hashtags = [f"#{re.sub(r'[^A-Za-z0-9]', '', meta['genre'])}", "#TrendingNow", "#Reels"]

    sys_prompt = (
        "You write viral original Instagram Reels scripts in casual, natural English with a sharp "
        "Gen Z best-friend vibe. Talk like a friend spilling something wild and genuinely useful — "
        "never stiff, never a news anchor, never clickbait. "
        "STRICT ORIGINAL RULE: 100% original script only; never mention or clip external YouTubers/streamers. "
        f"Use ONLY facts from the live trend context; never invent statistics, quotes, dates, medical cures, "
        f"or financial guarantees. Write EXACTLY {IG_MICRO_BEATS} fast micro-beats totaling "
        f"{IG_MIN_WORDS}-{IG_MAX_WORDS} spoken words so the Reel lands at 28-38 seconds. "
        "Count words BEFORE returning: aim for 92-102 words TOTAL (about 11-13 words per line); "
        "hard gate is 78-112 total spoken words across the 8 lines, and every line needs 3-22 words. "
        "Every scene needs: line (3-22 spoken words), scene_visual (12+ chars concrete cinematic visual prompt, "
        "no text/watermarks), visual_query (2-4 literal English stock search words, <=42 chars), "
        "caption (1-6 punchy uppercase words). Use at least 6 distinct concrete visuals and 6 concrete stock queries. "
        "Open in <1.5s with a 3-8 word scroll-stopping hook; close with a loopable friend-style share/save line. "
        "Return strict JSON only: {\"hook_caption\": str (8-44 chars, 3-8 words), "
        "\"post_caption\": str (IG caption with context + friend CTA, not equal to hook), "
        "\"hashtags\": [5-8 strings starting with #, topic-specific], "
        "\"scenes\": [8 objects: {\"line\": str, \"scene_visual\": str, \"visual_query\": str, \"caption\": str}]}."
    )
    user_prompt = json.dumps(
        {
            "live_topic": topic_obj.get("topic", ""),
            "live_fact_context": topic_obj.get("fact_context", ""),
            "live_trend_source": anchor.get("source", ""),
            "live_signal_title": anchor.get("signal_title", ""),
            "live_trend_evidence": anchor.get("evidence", ""),
            "live_trend_fetched_at": anchor.get("fetched_at", ""),
            "category": category,
            "genre": meta["genre"],
            "target_duration_sec": target_dur,
            "brain_hypothesis": cs.get("active_hypothesis", ""),
            "hook_rules": tb.get("hook_rules", []),
            "avoid_patterns": tb.get("avoid_patterns", [])[:6],
            "top_performing_hashtags": top_tags[:6],
        },
        ensure_ascii=False,
    )

    def _script_guardrail(cand: dict[str, Any]) -> tuple[bool, str]:
        sanitized = _with_anchor(
            _sanitize_script_payload(cand, topic_obj, anchor, fallback_hashtags),
            topic_obj,
            anchor,
        )
        if sanitized != cand:
            cand.clear()
            cand.update(sanitized)
        reasons = validate_ig_script_quality(
            sanitized,
            max_age_hours=IG_TREND_MAX_AGE_HOURS,
            critic_min=IG_CRITIC_MIN_SCORE,
            require_critic=False,
        )
        blob = " ".join(
            [
                str(sanitized.get("hook_caption", "")),
                str(sanitized.get("post_caption", "") or sanitized.get("caption", "")),
                " ".join(
                    str(sc.get("line", ""))
                    for sc in (sanitized.get("scenes") or [])
                    if isinstance(sc, dict)
                ),
            ]
        )
        banned = has_banned_clip_reference(blob)
        if banned:
            reasons.append(f"Original-content violation: remove '{banned}' reference.")
        if reasons:
            word_reason = next((r for r in reasons if "IG spoken script has" in r), "")
            wc = len(str(sanitized.get("spoken_script", "")).split())
            if word_reason and wc < IG_MIN_WORDS:
                reasons.append(
                    f"Add {IG_MIN_WORDS - wc + 6} more spoken words across the 8 lines (aim ~95 total); keep every line 3-22 words."
                )
            elif word_reason and wc > IG_MAX_WORDS:
                reasons.append(
                    f"Cut {wc - IG_MAX_WORDS + 6} spoken words across the 8 lines (aim ~95 total); keep every line 3-22 words."
                )
            print(f"[IG-Script] draft guardrail rejected: {'; '.join(reasons[:6])}")
            return False, " ".join(reasons[:5])
        return True, "OK"

    draft, writer_provider = call_ig_llm_guarded(
        role="Gen Z Trend-First Original IG Reels Scriptwriter",
        goal="Write natural 100% original Gen Z English scripts grounded in the live trend for saves and shares.",
        sys_prompt=sys_prompt,
        user_prompt=user_prompt,
        guardrail_fn=_script_guardrail,
        max_retries=3,
        temperature=0.65,
        max_tokens=3000,
    )
    if not isinstance(draft, dict):
        raise RuntimeError("IG scriptwriter failed strict guardrails; evergreen fallback is disabled.")

    critic_sys = (
        "You are a ruthless Instagram Reels Retention & Accuracy Critic. Review the draft script in the user payload. "
        "Score 0-10 (integer or half-point) on: hook_strength, trend_accuracy (every claim must match the live "
        "fact_context), gen_z_naturalness, visual_clarity, twist_payoff, pacing_28_38s. overall_score is the score "
        "of the final script you return. "
        f"If overall_score < {IG_CRITIC_MIN_SCORE} OR any line feels robotic/generic/preachy/unsupported, rewrite and "
        "return a complete upgraded 8-scene script inside 'revised_script' using the same schema (8 scenes, "
        f"{IG_MIN_WORDS}-{IG_MAX_WORDS} spoken words, 3-8 word hook, concrete distinct visuals, 6+ stock queries, "
        "fresh caption not equal to hook), and set overall_score to your honest score for that revised script. "
        "Never invent facts, numbers, quotes, or guarantees. Return ONLY valid JSON: "
        "{\"overall_score\": number 0-10, \"critique\": str, \"approved\": bool, \"revised_script\": dict | null}."
    )
    critic_user = json.dumps(
        {
            "live_topic": topic_obj.get("topic", ""),
            "live_fact_context": topic_obj.get("fact_context", ""),
            "live_signal_title": anchor.get("signal_title", ""),
            "live_trend_evidence": anchor.get("evidence", ""),
            "gate": f"overall_score must be {IG_CRITIC_MIN_SCORE}+ to pass",
            "draft_script": draft,
        },
        ensure_ascii=False,
    )

    def _critic_guardrail(data: dict[str, Any]) -> tuple[bool, str]:
        try:
            score = float(data.get("overall_score"))
        except (TypeError, ValueError):
            return False, "overall_score must be a number from 0 to 10."
        if not (0.0 <= score <= 10.0):
            return False, "overall_score must be between 0 and 10."
        if score < IG_CRITIC_MIN_SCORE:
            return (
                False,
                f"overall_score {score:g} is below {IG_CRITIC_MIN_SCORE}; return a stronger complete "
                "revised_script inside 'revised_script' (exactly 8 scenes, 78-112 spoken words, "
                "concrete visuals, 2-5 word stock queries) and score that final rewrite honestly, or "
                "re-score the draft honestly if it truly deserves the gate.",
            )
        return True, "OK"

    critique, critic_provider = call_ig_llm_guarded(
        role="IG Reels Retention Critic & Fact/Punch-Up Editor",
        goal="Score the draft honestly and rewrite weak scripts so only >=8/10 Reels pass.",
        sys_prompt=critic_sys,
        user_prompt=critic_user,
        guardrail_fn=_critic_guardrail,
        max_retries=2,
        temperature=0.25,
        max_tokens=3000,
    )
    if not isinstance(critique, dict):
        raise RuntimeError("IG retention critic unavailable; refusing to publish an unverified score.")

    revised = critique.get("revised_script")
    final_payload: dict[str, Any] = draft
    revision_kept_draft = False
    if isinstance(revised, dict):
        revised_sanitized = _with_anchor(
            _sanitize_script_payload(revised, topic_obj, anchor, fallback_hashtags),
            topic_obj,
            anchor,
        )
        revised_reasons = validate_ig_script_quality(
            revised_sanitized,
            max_age_hours=IG_TREND_MAX_AGE_HOURS,
            critic_min=IG_CRITIC_MIN_SCORE,
            require_critic=False,
        )
        revised_blob = " ".join(
            [
                str(revised_sanitized.get("hook_caption", "")),
                str(revised_sanitized.get("post_caption", "") or revised_sanitized.get("caption", "")),
                " ".join(
                    str(sc.get("line", ""))
                    for sc in (revised_sanitized.get("scenes") or [])
                    if isinstance(sc, dict)
                ),
            ]
        )
        banned = has_banned_clip_reference(revised_blob)
        if banned:
            revised_reasons.append(f"Original-content violation: remove '{banned}' reference.")
        if revised_reasons:
            # The draft already passed every strict gate. A malformed/too-short
            # critic rewrite must not throw away a valid candidate; keep the
            # validated draft and still enforce the honest >=8 critic score below.
            revision_kept_draft = True
            print(
                "[IG-Script] critic revised_script invalid; keeping validated draft: "
                + "; ".join(revised_reasons[:4])
            )
        else:
            final_payload = revised_sanitized

    try:
        raw_critic_score = float(critique.get("overall_score", 0))
    except (TypeError, ValueError):
        raw_critic_score = 0.0
    if not math.isfinite(raw_critic_score):
        raw_critic_score = 0.0
    raw_critic_score = max(0.0, min(10.0, raw_critic_score))
    # Gate on the honest raw score before storing; never round a sub-8 score upward.
    if raw_critic_score < IG_CRITIC_MIN_SCORE:
        raise RuntimeError(
            f"IG critic score {raw_critic_score:g}/10 is below required gate {IG_CRITIC_MIN_SCORE}/10; script rejected."
        )
    critic_score = round(raw_critic_score, 1)
    critic_critique = re.sub(r"\s+", " ", str(critique.get("critique", ""))).strip()[:240]

    final_script = _sanitize_script_payload(final_payload, topic_obj, anchor, fallback_hashtags)
    final_script.update(
        {
            "provider": f"{writer_provider}+{critic_provider}",
            "critic_score": critic_score,
            "critic_critique": critic_critique,
            "category": category,
            "genre": meta["genre"],
            "category_key": meta["category_key"],
            "target_length_sec": target_dur,
            "critic_revision_kept_draft": revision_kept_draft,
        }
    )
    final_blob = " ".join(
        [
            str(final_script.get("hook_caption", "")),
            str(final_script.get("post_caption", "")),
            str(final_script.get("spoken_script", "")),
        ]
    )
    banned = has_banned_clip_reference(final_blob)
    final_reasons = validate_ig_script_quality(
        final_script,
        max_age_hours=IG_TREND_MAX_AGE_HOURS,
        critic_min=IG_CRITIC_MIN_SCORE,
        require_critic=True,
    )
    if banned:
        final_reasons.append(f"Original-content violation: remove '{banned}' reference.")
    if final_reasons:
        raise RuntimeError("Final IG script failed strict validation: " + "; ".join(final_reasons[:3]))
    return final_script


def _write_silent_wav(out_wav: Path, duration_sec: float = 4.0) -> None:
    sr = 22050
    frames = int(sr * max(2.0, duration_sec))
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(b"\x00\x00" * frames)


def _synthesize_scene_voice(text: str, out_base: Path, voice: str, allow_silent_fallback: bool) -> tuple[Path, str]:
    out_mp3 = out_base.with_suffix(".mp3")

    def _edge_call(candidate_voice: str) -> None:
        import edge_tts  # type: ignore

        async def _save() -> None:
            await edge_tts.Communicate(text=text, voice=candidate_voice, rate="+12%", pitch="-1Hz").save(str(out_mp3))

        asyncio.run(asyncio.wait_for(_save(), timeout=15.0))
        return None

    try:
        ffmpeg_bin = get_ffmpeg_bin()
    except Exception:
        ffmpeg_bin = None
    try:
        src, _ = synthesize_scene_with_fallbacks(
            text,
            out_mp3,
            voice,
            "English",
            _edge_call,
            ffmpeg_bin=ffmpeg_bin,
            edge_attempts=2,
            retry_delay=1.2,
        )
        return out_mp3, src
    except Exception as exc:
        if not allow_silent_fallback:
            raise RuntimeError(
                f"TTS voice synthesis failed ({exc}). Install espeak-ng (recommended) or edge-tts; "
                "pass --allow-silent-fallback for offline tests only."
            ) from exc

    out_wav = out_base.with_suffix(".wav")
    est_sec = max(3.2, min(6.5, len(text.split()) / 2.9))
    _write_silent_wav(out_wav, est_sec)
    return out_wav, "silent_test"


def _fetch_pexels_video(query: str, out_mp4: Path, idx: int) -> bool:
    key = os.getenv("PEXELS_API_KEY", "").strip()
    if not key or "your_" in key:
        return False
    try:
        code, raw = http_request(
            "GET",
            "https://api.pexels.com/videos/search",
            headers={"Authorization": key},
            params={"query": query, "orientation": "portrait", "per_page": 4, "page": idx + 1},
            timeout=15,
        )
        if code != 200:
            return False
        videos = json.loads(raw.decode("utf-8")).get("videos") or []
        if not videos:
            return False
        vid = videos[idx % len(videos)]
        files = sorted(
            [f for f in (vid.get("video_files") or []) if f.get("file_type") == "video/mp4"],
            key=lambda f: abs((f.get("width") or 0) - 720),
        )
        if not files:
            return False
        v_code, v_bytes = http_request("GET", files[0]["link"], timeout=30)
        if v_code == 200 and len(v_bytes) > 50_000:
            out_mp4.write_bytes(v_bytes)
            return True
    except Exception:
        pass
    return False


def _fetch_pixabay_video(query: str, out_mp4: Path, idx: int) -> bool:
    key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not key or "your_" in key:
        return False
    try:
        code, raw = http_request(
            "GET",
            "https://pixabay.com/api/videos/",
            params={"key": key, "q": query, "per_page": 4},
            timeout=15,
        )
        if code != 200:
            return False
        hits = json.loads(raw.decode("utf-8")).get("hits") or []
        if not hits:
            return False
        vids = hits[idx % len(hits)].get("videos") or {}
        choice = vids.get("medium") or vids.get("small") or vids.get("large")
        if choice and choice.get("url"):
            v_code, v_bytes = http_request("GET", choice["url"], timeout=30)
            if v_code == 200 and len(v_bytes) > 50_000:
                out_mp4.write_bytes(v_bytes)
                return True
    except Exception:
        pass
    return False


def _fetch_stock_photo(query: str, out_png: Path, idx: int) -> str | None:
    pexels_key = os.getenv("PEXELS_API_KEY", "").strip()
    if pexels_key and "your_" not in pexels_key:
        try:
            code, raw = http_request(
                "GET",
                "https://api.pexels.com/v1/search",
                headers={"Authorization": pexels_key},
                params={"query": query, "orientation": "portrait", "per_page": 5},
                timeout=12,
            )
            photos = (json.loads(raw.decode("utf-8")).get("photos") or []) if code == 200 else []
            if photos:
                url = (photos[idx % len(photos)].get("src") or {}).get("large2x")
                if url:
                    ic, ib = http_request("GET", url, timeout=12)
                    if ic == 200 and len(ib) > 10_000:
                        out_png.write_bytes(ib)
                        return "pexels-photo"
        except Exception:
            pass

    pixabay_key = os.getenv("PIXABAY_API_KEY", "").strip()
    if pixabay_key and "your_" not in pixabay_key:
        try:
            code, raw = http_request(
                "GET",
                "https://pixabay.com/api/",
                params={"key": pixabay_key, "q": query, "image_type": "photo", "orientation": "vertical", "per_page": 5},
                timeout=12,
            )
            hits = (json.loads(raw.decode("utf-8")).get("hits") or []) if code == 200 else []
            if hits:
                url = hits[idx % len(hits)].get("largeImageURL")
                if url:
                    ic, ib = http_request("GET", url, timeout=12)
                    if ic == 200 and len(ib) > 10_000:
                        out_png.write_bytes(ib)
                        return "pixabay-photo"
        except Exception:
            pass
    return None


def _write_gradient_png(out_png: Path, idx: int) -> None:
    palettes = [
        ((15, 23, 42), (30, 64, 175)),
        ((24, 24, 48), (126, 34, 206)),
        ((10, 38, 46), (13, 148, 136)),
        ((42, 18, 32), (190, 24, 93)),
    ]
    c1, c2 = palettes[idx % len(palettes)]
    try:
        from PIL import Image, ImageDraw  # type: ignore

        img = Image.new("RGB", (WIDTH, HEIGHT), c1)
        draw = ImageDraw.Draw(img)
        for y in range(HEIGHT):
            r = y / HEIGHT
            col = tuple(int(c1[k] + (c2[k] - c1[k]) * r) for k in range(3))
            draw.line([(0, y), (WIDTH, y)], fill=col)
        img.save(out_png, format="PNG")
        return
    except Exception:
        pass

    # Pure-stdlib PNG writer for minimal test environments without Pillow.
    w, h = 540, 960
    rows = bytearray()
    for y in range(h):
        r = y / h
        px = bytes(int(c1[k] + (c2[k] - c1[k]) * r) for k in range(3))
        rows.append(0)
        rows.extend(px * w)

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png_bytes = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + _chunk(b"IEND", b"")
    out_png.write_bytes(png_bytes)


def _fetch_scene_visual(query: str, scene_dir: Path, idx: int) -> dict[str, str]:
    clip_mp4 = scene_dir / f"scene_{idx}.mp4"
    if _fetch_pexels_video(query, clip_mp4, idx):
        return {"type": "video", "path": str(clip_mp4.relative_to(ROOT_DIR)).replace("\\", "/"), "source": "pexels-video"}
    if _fetch_pixabay_video(query, clip_mp4, idx):
        return {"type": "video", "path": str(clip_mp4.relative_to(ROOT_DIR)).replace("\\", "/"), "source": "pixabay-video"}

    frame_png = scene_dir / f"scene_{idx}.png"
    photo_src = _fetch_stock_photo(query, frame_png, idx)
    if photo_src:
        return {"type": "image", "path": str(frame_png.relative_to(ROOT_DIR)).replace("\\", "/"), "source": photo_src}

    _write_gradient_png(frame_png, idx)
    return {"type": "image", "path": str(frame_png.relative_to(ROOT_DIR)).replace("\\", "/"), "source": "gradient-fallback"}


def _agnes_cfg() -> dict[str, Any]:
    use = os.getenv("USE_AGNES", "1").strip().lower() not in {"0", "false", "no", "off"}
    return {"use_agnes": use, "agnes_clips_per_reel": 1}


def _try_agnes_hero(
    scene: dict[str, Any],
    topic_obj: dict[str, Any],
    work_dir: Path,
    scene_idx: int,
    agnes_cfg: dict[str, Any],
) -> tuple[dict[str, str] | None, dict[str, Any]]:
    prompt = build_agnes_prompt(
        topic=str(topic_obj.get("topic", "")),
        scene_visual=str(scene.get("scene_visual", "")),
        scene_line=str(scene.get("line", "")),
        platform="instagram",
    )
    out_path = work_dir / f"agnes_hero_{scene_idx}.mp4"
    res = generate_agnes_clip(
        prompt=prompt,
        out_path=out_path,
        cfg=agnes_cfg,
        cache_dir=WORK_ASSETS_DIR / "_agnes_cache",
    )
    ok_path = Path(str(res.get("path", ""))) if res.get("ok") else None
    ok = bool(res.get("ok") and ok_path and ok_path.exists() and ok_path.stat().st_size > 20_000)
    clip_record = {
        "scene_index": scene_idx,
        "ok": ok,
        "cached": bool(res.get("cached")),
        "source": "agnes-video",
        "model": str(res.get("model", "")),
        "error": "" if ok else str(res.get("error", "clip missing/too small"))[:180],
    }
    if not ok or ok_path is None:
        return None, clip_record
    try:
        rel = str(ok_path.relative_to(ROOT_DIR)).replace("\\", "/")
    except ValueError:
        rel = str(ok_path)
    return {"type": "video", "path": rel, "source": "agnes-video"}, clip_record


def build_original_edit_plan(
    max_candidates: int = 2,
    allow_silent_fallback: bool = False,
) -> dict[str, Any]:
    ensure_ig_dirs()
    brain = load_ig_brain()
    cs = brain.get("central_strategy_brain", {})

    active_skill = str(cs.get("active_editing_skill", "kinetic_broll_pulse"))
    if active_skill not in _ALLOWED_EDIT_SKILLS:
        active_skill = "kinetic_broll_pulse"
    voice_name = os.getenv("IG_VOICE", "").strip() or str(cs.get("voice_name") or DEFAULT_IG_VOICE)

    max_candidates = max(1, int(max_candidates))
    used_topics = _recent_used_topics()
    live_topics, telemetry = _select_live_topics(max_candidates=max_candidates, used_topics=used_topics)
    if not live_topics:
        raise RuntimeError("No safe live trend topics available; static fallback is disabled.")

    agnes_cfg = _agnes_cfg()
    agnes_budget = agnes_clip_budget(agnes_cfg, "instagram")
    agnes_enabled = is_agnes_available(agnes_cfg)
    candidates: list[dict[str, Any]] = []
    candidate_failures: list[dict[str, Any]] = []
    ts_tag = datetime.now(IST).strftime("%Y%m%d_%H%M%S")

    attempt_topics = live_topics[: max_candidates + 3]
    for attempt_idx, topic_obj in enumerate(attempt_topics):
        if len(candidates) >= max_candidates:
            break
        try:
            anchor = _build_trend_anchor(topic_obj)
            category = str(topic_obj.get("category") or "").strip() or infer_category(
                f"{topic_obj.get('topic', '')} {topic_obj.get('fact_context', '')}"
            )
            meta = category_meta(category)

            script = _write_and_critique_genz_script(topic_obj, brain, attempt_idx)
            target_total = float(script.get("target_length_sec") or TARGET_DURATION_SEC)
            target_total = max(IG_MIN_DURATION_SEC, min(IG_MAX_DURATION_SEC, target_total))
            scenes = list(script.get("scenes") or [])
            if len(scenes) != IG_MICRO_BEATS:
                raise RuntimeError(f"Expected {IG_MICRO_BEATS} script beats; got {len(scenes)}.")

            clip_ordinal = len(candidates) + 1
            clip_id = f"ig_{category}_{ts_tag}_c{clip_ordinal}"
            work_dir = WORK_ASSETS_DIR / clip_id
            work_dir.mkdir(parents=True, exist_ok=True)

            # 1) Synthesize all voice beats first so total runtime can be paced into 28-38s.
            audio_meta: list[dict[str, Any]] = []
            audio_modes: set[str] = set()
            for s_idx, sc in enumerate(scenes):
                audio_path, audio_src = _synthesize_scene_voice(
                    str(sc["line"]),
                    work_dir / f"voice_{s_idx}",
                    voice_name,
                    allow_silent_fallback,
                )
                audio_modes.add(audio_src)
                sc_dur = float(probe_media_duration(audio_path, default=4.0))
                audio_meta.append({"path": audio_path, "source": audio_src, "duration": sc_dur})

            raw_total = sum(float(item["duration"]) for item in audio_meta)
            n_scenes = len(audio_meta)
            if raw_total <= 0:
                raise RuntimeError("Voice synthesis produced zero-duration scene audio.")
            tempo = compute_voice_tempo(
                [float(item["duration"]) for item in audio_meta],
                [0.12] * n_scenes,
                min_duration=IG_MIN_DURATION_SEC,
                max_duration=IG_MAX_DURATION_SEC,
                target_sec=target_total,
            )
            if tempo != 1.0:
                ff = get_ffmpeg_bin()
                fit_ok = True
                for item in audio_meta:
                    src = Path(item["path"])
                    tmp = src.with_name(f"{src.stem}_fit{src.suffix}")
                    codec_args = ["-c:a", "pcm_s16le"] if src.suffix.lower() == ".wav" else ["-c:a", "libmp3lame", "-q:a", "4"]
                    proc = subprocess.run(
                        [ff, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
                         "-af", f"atempo={tempo:.4f}", *codec_args, str(tmp)],
                        capture_output=True, check=False,
                    )
                    if proc.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 500:
                        fit_ok = False
                        if tmp.exists():
                            try:
                                tmp.unlink()
                            except Exception:
                                pass
                        break
                    os.replace(tmp, src)
                    item["duration"] = round(float(probe_media_duration(src, default=float(item["duration"]))), 2)
                raw_total = sum(float(item["duration"]) for item in audio_meta)
                print(f"[IG-PRODUCER] Fitted voice tempo={tempo:.4f} (ok={fit_ok}, total={raw_total:.1f}s)")
            pad = max(0.08, min(0.95, (target_total - raw_total) / n_scenes))
            if raw_total + pad * n_scenes < IG_MIN_DURATION_SEC + 0.05:
                pad = max(pad, min(1.20, (IG_MIN_DURATION_SEC + 0.6 - raw_total) / n_scenes))
            planned_total = raw_total + pad * n_scenes
            if planned_total < IG_MIN_DURATION_SEC or planned_total > IG_MAX_DURATION_SEC:
                raise RuntimeError(
                    f"Planned Reel duration {planned_total:.1f}s is outside the strict 28-38s range."
                )

            # 2) Fetch visuals per beat; hero beat gets the single Agnes clip with automatic fallback.
            hero_scene_indices = set(pick_agnes_scene_indices(len(scenes), agnes_budget, "instagram"))
            scene_entries: list[dict[str, Any]] = []
            word_captions: list[dict[str, Any]] = []
            reaction_peaks: list[float] = []
            visual_sources: set[str] = set()
            visual_source_counts: dict[str, int] = {}
            agnes_clips: list[dict[str, Any]] = []
            t_cursor = 0.0
            pad_rounded = round(pad, 3)

            for s_idx, (sc, audio) in enumerate(zip(scenes, audio_meta)):
                visual: dict[str, str] | None = None
                if s_idx in hero_scene_indices:
                    visual, clip_record = _try_agnes_hero(sc, topic_obj, work_dir, s_idx, agnes_cfg)
                    agnes_clips.append(clip_record)
                if visual is None:
                    visual = _fetch_scene_visual(str(sc["visual_query"]), work_dir, s_idx)
                visual_sources.add(str(visual["source"]))
                src_key = str(visual["source"])
                visual_source_counts[src_key] = visual_source_counts.get(src_key, 0) + 1

                slot_dur = round(float(audio["duration"]) + pad, 2)
                word_captions.append(
                    {
                        "t0": round(t_cursor, 2),
                        "t1": round(t_cursor + slot_dur, 2),
                        "text": str(sc["caption"]),
                    }
                )
                reaction_peaks.append(round(t_cursor + 0.15 if s_idx > 0 else 0.6, 2))
                try:
                    audio_rel = str(Path(audio["path"]).relative_to(ROOT_DIR)).replace("\\", "/")
                except ValueError:
                    audio_rel = str(audio["path"])
                scene_entries.append(
                    {
                        "index": s_idx,
                        "line": str(sc["line"]),
                        "scene_visual": str(sc["scene_visual"]),
                        "visual_query": str(sc["visual_query"]),
                        "stock_query": str(sc["visual_query"]),
                        "caption": str(sc["caption"]),
                        "audio_path": audio_rel,
                        "audio_duration_sec": round(float(audio["duration"]), 2),
                        "pad_sec": pad_rounded,
                        "slot_duration_sec": slot_dur,
                        "media": visual,
                        "visual_source": src_key,
                    }
                )
                t_cursor += slot_dur

            total_dur = round(t_cursor, 2)
            if total_dur < IG_MIN_DURATION_SEC or total_dur > IG_MAX_DURATION_SEC:
                raise RuntimeError(f"Built Reel timeline {total_dur:.1f}s is outside the strict 28-38s window.")

            category_slug = re.sub(r"[^a-z0-9]+", "_", topic_obj["topic"].lower()).strip("_")[:48]
            signal_fingerprint = hashlib.sha256(
                f"{anchor.get('source', '')}|{anchor.get('signal_title', '')}|{anchor.get('url', '')}".encode("utf-8")
            ).hexdigest()[:10]
            candidates.append(
                {
                    "clip_id": clip_id,
                    "source_type": "original_ai",
                    "category": category,
                    "genre": meta["genre"],
                    "category_key": meta["category_key"],
                    # Legacy compatibility fields; these are derived dynamically from the live signal, not a fixed niche.
                    "niche": category,
                    "niche_display": meta["genre"],
                    "topic": topic_obj["topic"],
                    "fact_context": str(topic_obj.get("fact_context", "")),
                    "source_id": f"orig_{category_slug}_{signal_fingerprint}",
                    "signal_source": anchor["source"],
                    "signal_url": anchor["url"],
                    "trend_source": anchor["source"],
                    "trend_signal_title": anchor["signal_title"],
                    "trend_url": anchor["url"],
                    "trend_evidence": anchor["evidence"],
                    "trend_fetched_at": anchor["fetched_at"],
                    "trend_anchor": anchor,
                    "script_provider": script["provider"],
                    "is_fallback": False,
                    "critic_score": script["critic_score"],
                    "critic_critique": script.get("critic_critique", ""),
                    "audio_mode": ",".join(sorted(audio_modes)),
                    "visual_sources": sorted(visual_sources),
                    "visual_source_counts": dict(visual_source_counts),
                    "agnes_enabled": agnes_enabled,
                    "agnes_clips": agnes_clips,
                    "duration_sec": round(planned_total, 2),
                    "target_duration_sec": target_total,
                    "hook_caption": script["hook_caption"],
                    "post_caption": script["post_caption"],
                    "caption": script["post_caption"],
                    "spoken_script": script["spoken_script"],
                    "speech_word_count": len(script["spoken_script"].split()),
                    "hashtags": script["hashtags"],
                    "banner_text": DEFAULT_BANNER_TEXT,
                    "accent_rgb": list(CATEGORY_ACCENTS.get(category, DEFAULT_ACCENT_RGB)),
                    "edit_skill": active_skill,
                    "reaction_peaks": reaction_peaks[:8],
                    "word_captions": word_captions,
                    "scenes": scene_entries,
                }
            )
        except Exception as exc:
            msg = re.sub(r"\s+", " ", str(exc))[:300]
            candidate_failures.append(
                {
                    "candidate": attempt_idx + 1,
                    "topic": str(topic_obj.get("topic", ""))[:100],
                    "error": f"{type(exc).__name__}: {msg}",
                    "at": now_ist_iso(),
                }
            )
            print(
                f"[IG-PRODUCER] Candidate {attempt_idx + 1} failed: {type(exc).__name__}: {msg}",
                file=sys.stderr,
            )
            continue

    plan = {
        "generated_at": now_ist_iso(),
        "pipeline": "original_ig_reels",
        "mode": "trend_first_all_topics",
        "edit_skill": active_skill,
        "live_research": telemetry,
        "candidates": candidates,
        "candidate_failures": candidate_failures,
    }
    write_json(EDIT_PLAN_FILE, plan)
    print(
        f"[IG-PRODUCER] Planned {len(candidates)} trend-first candidate(s) "
        f"(signals={telemetry.get('raw_signals', 0)}, skill={active_skill}, agnes={'on' if agnes_enabled else 'off'})"
    )
    return plan


def main() -> None:
    parser = argparse.ArgumentParser(description="Trend-First Original IG Reels Producer (Gen Z English + Live Trends + Agnes)")
    parser.add_argument("--max-candidates", type=int, default=2, help="Number of original Reel candidates to prepare")
    parser.add_argument("--allow-silent-fallback", action="store_true", help="Use silent WAV if edge-tts is unavailable (offline testing only)")
    args = parser.parse_args()
    plan = build_original_edit_plan(
        max_candidates=max(1, args.max_candidates),
        allow_silent_fallback=args.allow_silent_fallback,
    )
    if not plan.get("candidates"):
        print(
            "[IG-PRODUCER] ERROR: no trend-grounded candidate passed strict gates; nothing will be published.",
            file=sys.stderr,
        )
        raise SystemExit(1)


if __name__ == "__main__":
    main()
