"""Employee 2: Script Writer — trend-grounded 3-step Hinglish Editorial Room.

Draft (Hook Architect + Storyteller) -> ruthless Retention Critic (>=8/10 gate).
No fixed niche, no boilerplate/offline fallback pretending to be a script.
"""

from __future__ import annotations

import json
import math
import re
import time
from typing import Any

from .brain_high import feeling_scores, predict_views
from .crew_orchestrator import CrewAgent, CrewRunner, CrewTask
from .state import (
    get_agent_brain,
    load_performance,
    post_board_message,
    read_board_messages,
    read_playbook,
    record_brain_decision,
    update_agent_state,
)
from .trend_logic import (
    HOOK_STYLE_ROTATION,
    category_meta,
    infer_category,
    parse_iso_utc,
)
from .quality_rules import TITLE_CLICHE_PATTERNS, normalize_script_payload

BANNED_CLICHES = {
    "ASLI KAHANI SHURU",
    "SAHI WAQT KA KADAM",
    "COMMENT MEIN LIKHO!",
    "EK AISI SACHAI JO 99% LOG",
    "ZYADATAR LOG SIRF UPAR",
    "APNA OPINION ZAROOR LIKHNA",
    "WAIT DID YOU KNOW",
    "YOU WON'T BELIEVE",
    "KYA AAPNE SOCHA",
}
RISKY_CLAIM_RES = (
    r"guaranteed\s+(?:income|profit|money|returns?)",
    r"get\s+rich\s+quick",
    r"100\s*%\s*cure",
    r"cures?\s+(?:cancer|diabetes|disease)",
    r"financial\s+advice",
    r"(?:sure[- ]?shot|confirmed)\s+(?:ipo|stock|lottery|profit)",
)
ALLOWED_CATEGORY_KEYS = {"tech", "science", "education", "business", "entertainment", "news", "sports", "health", "general"}


def _clean_caption(text: str, max_words: int = 4) -> str:
    """Keep whole words only and strip trailing dangling prepositions/articles."""
    words = re.sub(r"\s+", " ", str(text or "")).strip().split()
    out: list[str] = []
    for w in words[:max_words]:
        if len(" ".join(out + [w])) <= 24:
            out.append(w)
    dangling = {"in", "on", "to", "of", "for", "at", "by", "the", "a", "an", "and", "or", "mein", "ka", "ke", "ki", "ko", "se"}
    while len(out) > 2 and out[-1].lower().strip("?!.,") in dangling:
        out.pop()
    return (" ".join(out) if out else (words[0][:20] if words else "WATCH NOW")).upper()


def _has_banned_cliche(script_data: dict[str, Any]) -> bool:
    blob = " ".join(
        [
            str(script_data.get("hook", "")),
            str(script_data.get("spoken_script", "")),
            " ".join(str(s.get("line", "")) + " " + str(s.get("caption", "")) for s in (script_data.get("scenes") or [])),
        ]
    ).upper()
    return any(b in blob for b in BANNED_CLICHES)


def _build_trend_anchor(topic_info: dict[str, Any]) -> dict[str, str]:
    existing = topic_info.get("trend_anchor")
    if isinstance(existing, dict):
        src = str(existing.get("source") or topic_info.get("trend_source") or "").strip()
        title = str(existing.get("signal_title") or topic_info.get("trend_signal_title") or topic_info.get("topic") or "").strip()
        url = str(existing.get("url") or topic_info.get("trend_url") or "").strip()
        evidence = str(existing.get("evidence") or topic_info.get("trend_evidence") or f"{src}: {title}").strip()
        fetched = str(existing.get("fetched_at") or topic_info.get("trend_fetched_at") or "").strip()
    else:
        src = str(topic_info.get("trend_source") or "").strip()
        title = str(topic_info.get("trend_signal_title") or topic_info.get("topic") or "").strip()
        url = str(topic_info.get("trend_url") or "").strip()
        evidence = str(topic_info.get("trend_evidence") or "").strip()
        fetched = str(topic_info.get("trend_fetched_at") or "").strip()
    if not evidence and (src or title):
        evidence = f"{src}: {title}" + (f" ({url})" if url else "")
    return {
        "source": src,
        "signal_title": title,
        "url": url,
        "evidence": evidence,
        "fetched_at": fetched,
    }


def _script_word_count(script_data: dict[str, Any]) -> int:
    scenes = script_data.get("scenes") if isinstance(script_data.get("scenes"), list) else []
    lines = [str(sc.get("line", "")).strip() for sc in scenes if isinstance(sc, dict)]
    spoken = " ".join(x for x in lines if x).strip()
    if not spoken:
        spoken = str(script_data.get("spoken_script") or "").strip()
    return len(spoken.split())


def _validate_script_payload(
    script_data: Any,
    cfg: dict[str, Any],
    topic_info: dict[str, Any],
    *,
    require_trend_anchor: bool = False,
) -> list[str]:
    """Strict pure validation shared by writer guardrail, critic revision & final gate."""
    reasons: list[str] = []
    if not isinstance(script_data, dict):
        return ["Script payload is not a JSON object."]

    required = {"title", "hook", "spoken_script", "caption", "hashtags", "scenes"}
    missing = sorted(required - set(script_data.keys()))
    if missing:
        reasons.append(f"Missing keys: {missing}.")

    scenes = script_data.get("scenes")
    if not isinstance(scenes, list) or len(scenes) != 8:
        reasons.append(f"Need exactly 8 micro-beats for 28-38s pacing; found {len(scenes) if isinstance(scenes, list) else 0}.")
        scenes = scenes if isinstance(scenes, list) else []

    distinct_visuals: set[str] = set()
    stock_queries = 0
    for idx, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            reasons.append(f"Scene {idx + 1} is not an object.")
            continue
        line = str(sc.get("line", "")).strip()
        vis = str(sc.get("scene_visual", "")).strip()
        cap = str(sc.get("caption", "")).strip()
        sq = str(sc.get("stock_query", "")).strip()
        if not line or not vis or not cap:
            reasons.append(f"Scene {idx + 1} needs spoken line, concrete scene_visual, and caption.")
        if len(vis) < 12:
            reasons.append(f"Scene {idx + 1} scene_visual is too vague (need 12+ chars of concrete visual).")
        if vis:
            distinct_visuals.add(vis.lower())
        if sq:
            stock_queries += 1
        wc = len(line.split())
        if wc < 3 or wc > 22:
            reasons.append(f"Scene {idx + 1} line has {wc} words; keep every beat 3-22 words.")
    if len(distinct_visuals) < 6:
        reasons.append("Scene visual prompts are repeated/generic; need at least 6 distinct concrete visuals.")
    if scenes and stock_queries < 6:
        reasons.append("Most scenes lack concrete stock/visual search queries.")

    anchor = _build_trend_anchor(topic_info) if topic_info else {}
    if require_trend_anchor and not str(anchor.get("fetched_at", "")).strip():
        reasons.append("Trend anchor timestamp missing for this slot.")
    if anchor.get("fetched_at") and parse_iso_utc(anchor["fetched_at"]) is None:
        reasons.append("Trend anchor timestamp is not valid ISO UTC.")

    spoken = " ".join(str(sc.get("line", "")).strip() for sc in scenes if isinstance(sc, dict)).strip()
    if not spoken:
        spoken = str(script_data.get("spoken_script") or "").strip()
    words = spoken.split()
    min_words = int(cfg.get("min_script_words", 78))
    max_words = int(cfg.get("max_script_words", 112))
    if len(words) < min_words or len(words) > max_words:
        reasons.append(f"Spoken script has {len(words)} words; target is {min_words}-{max_words} words for 28-38s.")

    hook = str(script_data.get("hook", "")).strip()
    hook_words = hook.split()
    if len(hook) < 8 or len(hook_words) < 3 or len(hook_words) > 8:
        reasons.append("Opening hook must be punchy (8+ chars and 3-8 words).")

    title = str(script_data.get("title", "")).strip()
    if len(title) < 12 or len(title) > 75:
        reasons.append("Title must be 12-75 characters.")
    if "#shorts" not in title.lower():
        reasons.append("Title must include #Shorts.")
    for pat in TITLE_CLICHE_PATTERNS:
        if re.search(pat, title, re.I):
            reasons.append("Title uses a repetitive clickbait cliché template; write a fresh specific title.")
            break
    title_without_tag = re.sub(r"#shorts\b", "", title, flags=re.I).strip(" -—|")
    if title_without_tag and title_without_tag.lower() == hook.lower().strip(" ?!.,"):
        reasons.append("Title simply repeats the hook; vary the title/hook angle.")

    hashtags = script_data.get("hashtags")
    if not isinstance(hashtags, list) or len([h for h in hashtags if str(h).strip()]) < 4:
        reasons.append("At least 4 relevant hashtags are required.")

    if _has_banned_cliche(script_data):
        reasons.append("Banned cliché/boilerplate phrase detected; write fresh conversational lines.")

    blob = f"{title} {hook} {spoken} {script_data.get('caption', '')}".lower()
    for pat in RISKY_CLAIM_RES:
        if re.search(pat, blob):
            reasons.append("Risky medical/financial guarantee claim detected.")
            break
    return reasons


def write_video_script(
    cfg: dict[str, Any],
    topic_info: dict[str, Any],
    video_id: str,
    qa_feedback: str = "",
) -> dict[str, Any]:
    start = time.perf_counter()
    topic_title = str(topic_info.get("topic", "")).strip()
    if not topic_title or not str(topic_info.get("trend_fetched_at", "")).strip():
        raise RuntimeError("Trend-anchored topic metadata missing; refusing to script without a fresh live trend.")
    update_agent_state("script_writer", "working", f"3-step script & critic for {video_id}", f"Topic: {topic_title[:50]}")

    messages = read_board_messages("script_writer", days=7)
    playbook = read_playbook()
    brain = get_agent_brain("script_writer")
    central = brain.get("central", {})
    perf_videos = load_performance().get("videos", [])[-8:]
    guardrails = brain.get("agent", {}).get("guardrails", []) + brain.get("agent", {}).get("learned_rules", [])
    best_scripts = central.get("best_scripts", [])[:2]
    winning_hooks = central.get("winning_hooks", [])[:4]
    avoid_patterns = central.get("avoid_patterns", [])[:4]
    board_context = "\n".join(f"- {m['sender']}: {m['text']}" for m in messages[-4:]) or "None"

    category = str(topic_info.get("category", "")).strip() or infer_category(
        f"{topic_title} {topic_info.get('fact_context', '')}"
    )
    meta = category_meta(category)
    genre = str(topic_info.get("genre") or meta["genre"])
    category_key = str(topic_info.get("category_key") or meta["category_key"])
    if category_key not in ALLOWED_CATEGORY_KEYS:
        category_key = str(meta["category_key"])
    hook_style = str(topic_info.get("hook_style") or HOOK_STYLE_ROTATION[len(video_id) % len(HOOK_STYLE_ROTATION)])
    min_words = int(cfg.get("min_script_words", 78))
    max_words = int(cfg.get("max_script_words", 112))
    critic_min = int(cfg.get("critic_min_score", 8))
    trend_anchor = _build_trend_anchor(topic_info)

    writer_agent = CrewAgent(
        agent_id="script_writer",
        role="Hook Architect & Viral Hinglish Shorts Storyteller",
        goal="Write an addictive 28-38s, 8-micro-beat Hinglish/Hindi Short grounded in the live trend, with a scroll-stopping 3-8 word hook and a clear payoff.",
        backstory="Crafts crisp spoken Hinglish/Hindi Shorts that feel like a smart friend explaining a live story — never textbook, generic, or clickbait.",
    )
    writer_sys = (
        "You are an elite YouTube Shorts Hook Architect & Script Writer optimizing for retention, accuracy and shares. "
        "There is NO fixed niche: the provided live trend topic can belong to any safe category (sports, weather, politics, movies, "
        "money, science, tech, culture, exams, etc.). Stay 100% faithful to the live fact_context; never invent numbers, quotes, dates, "
        "cures, or guarantees. First brainstorm 3 hooks internally and pick the sharpest 3-8 word pattern-interrupt opener. "
        f"Write EXACTLY 8 fast micro-beats ({min_words}-{max_words} spoken words TOTAL, natural pace ~28-38s). "
        "Structure: Scene 1 = hook (no greetings, no '99% log ignore karte hain'); Scenes 2-3 = relatable stake/details; "
        "Scenes 4-6 = escalation with concrete facts/practical takeaway; Scene 7 = twist/payoff; Scene 8 = loopable ending + topic-specific question. "
        "Language: natural spoken Hinglish/Hindi (Latin Hinglish or clean everyday Hindi, never awkward translated headlines). "
        "Every scene must have a concrete, practical/visual scene_visual (>=12 chars, no text in image) and a literal stock_query. "
        "Titles must be fresh and specific (12-70 chars, end with #Shorts, NEVER equal the hook, no clickbait clichés). "
        "Return ONLY valid JSON with keys: hook_candidates (3 strings), character_name, title, hook, thumbnail_hook (2-4 punchy words), "
        "thumbnail_prompt (vivid English image prompt, no text), visual_mode ('ai_art' or 'stock_mix'), category_key "
        "('tech'|'science'|'education'|'business'|'entertainment'|'news'|'sports'|'health'|'general'), "
        "spoken_script, caption, hashtags (6 relevant strings), visual_keywords (3 concrete English queries), "
        "scenes (8 objects, each: speaker ['narrator'], line, scene_visual [concrete English visual prompt, no text], "
        "stock_query [2-4 literal English nouns], caption [2-4 words], energy ['high'|'suspense'|'normal'])."
    )
    fix_note = f"\nMUST FIX FROM QA: {qa_feedback}" if qa_feedback else ""
    writer_payload = (
        f"Language: {cfg.get('language', 'Hindi')} (natural conversational Hinglish/Hindi)\n"
        f"Live Trend Category: {genre} (dynamic, not a niche restriction)\n"
        f"Live Topic: {topic_title}\n"
        f"Live Fact Context (only source of truth): {topic_info.get('fact_context', '')}\n"
        f"Live Trend Source: {trend_anchor.get('source', '')}\n"
        f"Live Signal Title: {trend_anchor.get('signal_title', '')}\n"
        f"Trend Evidence: {trend_anchor.get('evidence', '')}\n"
        f"Trend Fetched At: {trend_anchor.get('fetched_at', '')}\n"
        f"Suggested Hook Style: {hook_style}\n"
        f"Visual Style Direction: {topic_info.get('visual_style', '')}\n"
        f"Tone: {topic_info.get('tone', '')}\n"
        f"Suggested Category Key: {category_key}\n"
        f"Winning Hooks on Channel: {winning_hooks}\n"
        f"Top Performing Reference Scripts: {json.dumps(best_scripts, ensure_ascii=False)[:520]}\n"
        f"Avoid Weak Patterns: {avoid_patterns}\n"
        f"Brain experiment directive: {central.get('next_experiment', '')}\n"
        f"Audience feeling target: {feeling_scores(topic_title + ' ' + str(topic_info.get('fact_context',''))[:200])}\n"
        f"Brain weekly plan: {str((central.get('high_level') or {}).get('weekly_plan', ''))[:220]}\n"
        f"Permanent avoid patterns: {str((central.get('high_level') or {}).get('permanent_avoid', []))[:220]}\n"
        f"Recent Views: {[{'title': v.get('title', '')[:40], 'views': v.get('yt_views', 0)} for v in perf_videos[-5:]]}\n"
        f"Guardrails: {guardrails[:5]}\nPlaybook: {playbook[:330]}\nBoard: {board_context}{fix_note}"
    )

    def _apply_normalization(data: dict, label: str) -> None:
        normalized, repairs = normalize_script_payload(data, cfg, topic_info)
        if isinstance(normalized, dict) and normalized != data:
            data.clear()
            data.update(normalized)
        if repairs:
            print(f"[Script] {label} repaired: {'; '.join(dict.fromkeys(repairs))[:300]}")

    def _draft_guardrail(data: dict) -> tuple[bool, str]:
        if not isinstance(data, dict):
            print(f"[Script] draft guardrail rejected: output is not a JSON object ({type(data).__name__})")
            return False, "Script payload must be a JSON object."
        _apply_normalization(data, "draft")
        reasons = _validate_script_payload(data, cfg, topic_info, require_trend_anchor=True)
        if reasons:
            print(
                "[Script] draft guardrail rejected: "
                f"{'; '.join(reasons[:6])} | scenes={len(data.get('scenes') or [])} "
                f"words={_script_word_count(data)} title={str(data.get('title', ''))[:50]!r}"
            )
            return False, " ".join(reasons[:4])
        print(
            f"[Script] draft guardrail passed: scenes={len(data.get('scenes') or [])} "
            f"words={_script_word_count(data)}"
        )
        return True, "OK"

    writer_task = CrewTask(
        description=f"Write an 8-scene trend-grounded micro-beat script for '{topic_title}'.",
        expected_output="Valid JSON matching the strict 28-38s Hinglish Shorts schema.",
        agent=writer_agent,
        system_prompt=writer_sys,
        user_payload=writer_payload,
        guardrail_fn=_draft_guardrail,
        max_retries=2,
        task_role="creative",
    )

    critic_agent = CrewAgent(
        agent_id="quality_checker",
        role="AI Retention Critic & Fact/Punch-Up Editor",
        goal="Score the draft ruthlessly (0-10) on hook, trend accuracy, natural Hinglish, visual clarity, payoff & pacing; rewrite inline if weak.",
        backstory="Knows exactly why Hinglish Shorts drop off at second 2 and rewrites flat or unsupported lines into sharp, accurate curiosity beats.",
    )
    critic_sys = (
        "You are a ruthless YouTube Shorts Retention & Accuracy Critic. Review the draft script in PREVIOUS_CREW_OUTPUT. "
        f"Score 0-10 on: hook_strength, trend_accuracy (every claim must match the live fact_context), natural_hinglish, "
        "visual_clarity, twist_payoff, pacing_28_38s, feeling_strength (first-1.5s hook emotion, "
        "mid-video boredom risk, end comment urge). overall_score is the score of the final script you return. "
        f"If overall_score < {critic_min} OR any line sounds robotic/generic/preachy/unsupported, rewrite and return a full upgraded "
        "8-scene script inside 'revised_script' (same schema, 78-112 spoken words, concrete visuals, fresh title not equal to hook), "
        "and set overall_score to your honest score for the revised script. Never invent facts, numbers, quotes or guarantees. "
        "Return ONLY valid JSON: {\"overall_score\": int, \"critique\": str, \"approved\": bool, \"revised_script\": dict | null}."
    )
    def _critic_guardrail(d: dict) -> tuple[bool, str]:
        if not isinstance(d, dict):
            return False, "Critic output must be a JSON object."
        score = d.get("overall_score")
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            return False, "overall_score must be a number from 0 to 10."
        score_f = float(score)
        if not math.isfinite(score_f) or score_f < 0 or score_f > 10:
            return False, "overall_score must be between 0 and 10."
        return True, "OK"

    critic_task = CrewTask(
        description="Audit retention, live-trend accuracy, Hinglish naturalness and pacing; polish inline if needed.",
        expected_output="JSON with overall_score, critique, approved, and optional revised_script.",
        agent=critic_agent,
        system_prompt=critic_sys,
        user_payload=(
            f"Live Topic: {topic_title}\nLive Fact Context: {topic_info.get('fact_context', '')}\n"
            f"Language: {cfg.get('language', 'Hindi')}\nGate: overall_score must be {critic_min}+ to pass; "
            "ensure exactly 8 scenes and 78-112 spoken words."
        ),
        guardrail_fn=_critic_guardrail,
        max_retries=1,
        task_role="critic",
    )

    crew_out = CrewRunner([writer_agent, critic_agent], [writer_task, critic_task]).kickoff()
    draft_data = crew_out[0]["output"]
    provider = crew_out[0]["provider"]
    critic_out = crew_out[1]["output"] if len(crew_out) > 1 else None

    if not draft_data:
        raise RuntimeError(
            "LLM script generation failed guardrails; boilerplate fallback is disabled. "
            f"Writer notes: {'; '.join(crew_out[0].get('notes', [])[-2:])[:240]}"
        )
    _apply_normalization(draft_data, "post-crew draft")
    draft_reasons = _validate_script_payload(draft_data, cfg, topic_info, require_trend_anchor=False)
    if draft_reasons:
        raise RuntimeError(f"Draft script failed strict validation: {'; '.join(draft_reasons[:3])}")

    script_data = dict(draft_data)
    critic_score = 0.0
    critic_critique = ""
    if not isinstance(critic_out, dict):
        record_brain_decision(
            "script_writer",
            "rejected",
            topic_title,
            "Critic pass unavailable; strict gate blocks publishing.",
            score=0,
        )
        raise RuntimeError("Critic pass unavailable; refusing to return an unverified script.")
    try:
        raw_score = float(critic_out.get("overall_score", 0) or 0)
    except (TypeError, ValueError):
        raw_score = 0.0
    if not math.isfinite(raw_score) or raw_score < 0 or raw_score > 10:
        raw_score = 0.0
    critic_critique = str(critic_out.get("critique", ""))[:180]
    revised = critic_out.get("revised_script")
    if isinstance(revised, dict):
        revised = dict(revised)
        # Critic revisions often omit mechanical metadata (hashtags/title tag) that the
        # already-validated draft had. Inherit those instead of failing a good polish.
        if len([h for h in (revised.get("hashtags") or []) if str(h).strip()]) < 4:
            draft_tags = draft_data.get("hashtags")
            if isinstance(draft_tags, list) and len([h for h in draft_tags if str(h).strip()]) >= 4:
                revised["hashtags"] = list(draft_tags)
        _apply_normalization(revised, "critic revised_script")
        revised_reasons = _validate_script_payload(revised, cfg, topic_info, require_trend_anchor=False)
        if revised_reasons:
            # If the critic's polish only missed the spoken word-count window, keep the
            # draft that already passed the full strict guardrail and critic score gate.
            only_length = all(r.startswith("Spoken script has ") for r in revised_reasons)
            if only_length:
                print(
                    "[Script] critic revised_script failed pacing length only, keeping validated draft: "
                    f"{'; '.join(revised_reasons[:3])}"
                )
                record_brain_decision(
                    "script_writer",
                    "retry",
                    topic_title,
                    "Critic revised_script missed word-count window; kept validated draft.",
                    score=raw_score * 10,
                )
            else:
                print(f"[Script] critic revised_script rejected: {'; '.join(revised_reasons[:6])}")
                record_brain_decision(
                    "script_writer",
                    "rejected",
                    topic_title,
                    f"Critic revised_script failed strict validation: {'; '.join(revised_reasons[:2])}",
                    score=0,
                )
                raise RuntimeError(
                    "Critic revised_script failed strict validation: " + "; ".join(revised_reasons[:3])
                )
        else:
            script_data = dict(revised)
            provider = f"{provider}+{crew_out[1]['provider']}"
    if raw_score < critic_min:
        record_brain_decision(
            "script_writer",
            "rejected",
            topic_title,
            f"Critic score={raw_score:g}/10: {critic_critique[:100]}",
            score=raw_score * 10,
        )
        raise RuntimeError(
            f"Critic score {raw_score:g}/10 is below required gate {critic_min}/10; script rejected."
        )
    critic_score = round(raw_score, 1)
    record_brain_decision(
        "script_writer",
        "approved",
        topic_title,
        f"Critic score={critic_score:g}/10: {critic_critique[:100]}",
        score=critic_score * 10,
    )

    # Local hard gates after critic (never fudge the score upward).
    final_reasons = _validate_script_payload(script_data, cfg, topic_info, require_trend_anchor=True)
    if final_reasons:
        raise RuntimeError(f"Final script failed strict validation: {'; '.join(final_reasons[:3])}")

    script_data["genre"] = genre
    script_data["category"] = category
    script_data["is_fallback"] = False
    script_data["critic_score"] = max(0, min(10, critic_score))
    script_data["critic_critique"] = critic_critique
    script_data["trend_anchor"] = trend_anchor
    script_data["topic"] = topic_title
    script_data["fact_context"] = str(topic_info.get("fact_context", ""))[:900]
    script_data["hook_style"] = hook_style
    _feeling = feeling_scores(str(script_data.get("hook", "")) + " " + str(script_data.get("title", "")))
    script_data["feeling"] = _feeling
    script_data["prediction"] = predict_views(
        float(central.get("channel_baseline_views", 15) or 15), _feeling,
        winning_genre=genre in (central.get("winning_genres") or []))
    print(f"[BRAIN-HIGH] feeling={_feeling['dominant']} {_feeling['strength']}/10 "
          f"energy={_feeling['voice_energy']} predicted_views={script_data['prediction']['predicted_views']}")
    script_data["target_length_sec"] = max(28, min(36, int(topic_info.get("target_length_sec", 32) or 32)))
    script_data["character_name"] = str(script_data.get("character_name") or "narrator")
    script_data["visual_mode"] = str(script_data.get("visual_mode") or topic_info.get("visual_mode") or meta["visual_mode"])
    chosen_key = str(script_data.get("category_key") or category_key).strip().lower()
    script_data["category_key"] = chosen_key if chosen_key in ALLOWED_CATEGORY_KEYS else category_key
    script_data["thumbnail_hook"] = str(
        script_data.get("thumbnail_hook") or _clean_caption(script_data.get("hook", "LIVE UPDATE"), 3)
    )
    script_data["thumbnail_prompt"] = str(
        script_data.get("thumbnail_prompt")
        or f"{topic_info.get('visual_style', 'cinematic editorial scene')}, bold high-contrast composition, no text"
    )
    script_data["visual_keywords"] = list(
        script_data.get("visual_keywords") or [topic_info.get("category", "trending story"), "cinematic news visual", "editorial illustration"]
    )
    for sc in script_data["scenes"]:
        sc["caption"] = _clean_caption(sc.get("caption", ""), 4)
        sc.setdefault("energy", "normal")
        sc.setdefault("speaker", "narrator")
    script_data["captions_segments"] = [s["caption"] for s in script_data["scenes"]]
    script_data["spoken_script"] = " ".join(str(s["line"]) for s in script_data["scenes"])
    if "#shorts" not in str(script_data.get("title", "")).lower():
        base_title = str(script_data["title"]).strip()[:65].rstrip(" -—|")
        script_data["title"] = f"{base_title} #Shorts"[:75]
    if not any("shorts" in str(h).lower() for h in script_data.get("hashtags", [])):
        script_data["hashtags"] = list(script_data.get("hashtags", [])) + ["#Shorts"]

    post_board_message(
        "script_writer",
        "visual_producer",
        "info",
        f"Script {video_id} ({provider}, critic={script_data.get('critic_score')}/10, "
        f"words={_script_word_count(script_data)}, scenes={len(script_data['scenes'])}): "
        f"'{script_data['hook'][:45]}'.",
        video_id=video_id,
    )
    update_agent_state(
        "script_writer",
        "done",
        f"Scripted {video_id} ({provider})",
        f"{len(script_data['scenes'])} micro-beats · {_script_word_count(script_data)} words · "
        f"Critic {script_data.get('critic_score', '-')}/10 · Hook: {script_data['hook'][:45]}",
        time_taken_sec=time.perf_counter() - start,
    )
    return script_data
