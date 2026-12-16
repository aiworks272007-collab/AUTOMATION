"""Employee 2: Script Writer — 3-step Hinglish Editorial Room (Hook Architect + Storyteller + LLM Critic)."""

from __future__ import annotations

import json
import re
import time
from typing import Any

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

BANNED_CLICHES = {
    "ASLI KAHANI SHURU",
    "SAHI WAQT KA KADAM",
    "COMMENT MEIN LIKHO!",
    "EK AISI SACHAI JO 99% LOG",
    "ZYADATAR LOG SIRF UPAR",
    "APNA OPINION ZAROOR LIKHNA",
}

CHARACTER_POOL = [
    ("Aarav", "3D stylized expressive Indian tech explorer with glowing holographic glasses"),
    ("Kavi", "3D stylized sleek futuristic AI drone mascot with bright cyan eyes"),
    ("Tara", "3D stylized bold young inventor in neon cyberpunk lab jacket"),
    ("Veer", "3D stylized futuristic space-tech analyst in glowing dark studio"),
]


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


def _build_unique_offline_script(topic_info: dict[str, Any], language: str, video_id: str) -> dict[str, Any]:
    """8-micro-beat dry-run fallback script (blocked from live publishing by QA)."""
    topic = re.sub(r"\s+", " ", str(topic_info.get("topic", "AI Smart Tech Discovery"))).strip()
    genre = str(topic_info.get("genre", "AI & Future Tech"))
    fact = re.sub(r"\s+", " ", str(topic_info.get("fact_context", topic))).strip()
    vis_style = str(topic_info.get("visual_style", "cinematic futuristic 9:16 scene, dramatic cyan lighting"))
    char_idx = sum(ord(c) for c in video_id) % len(CHARACTER_POOL)
    char_name, char_look = CHARACTER_POOL[char_idx]
    is_hindi = "hindi" in language.lower() or "hinglish" in language.lower()
    kw_clean = re.sub(r"[^A-Za-z0-9 ]+", " ", topic).strip()[:32] or "futuristic smartphone technology"

    if is_hindi:
        hook = f"{topic[:46]}?" if "?" not in topic[:46] else topic[:48]
        scenes = [
            {"speaker": "narrator", "line": hook, "scene_visual": f"{vis_style}, extreme dramatic close-up, no text", "stock_query": "smartphone neon night", "caption": _clean_caption(topic, 3), "energy": "high"},
            {"speaker": "narrator", "line": "Pehle sabko lagta tha yeh sirf ek normal feature hai.", "scene_visual": f"{char_look}, curious look at glowing screen, no text", "stock_query": "person phone night", "caption": "NORMAL FEATURE LAGTA THA", "energy": "normal"},
            {"speaker": "narrator", "line": "Par asli game background mein bilkul alag chal raha hai.", "scene_visual": f"glowing neural data streams inside dark microchip, macro shot, no text", "stock_query": "microchip circuit", "caption": "BACKGROUND KA GAME", "energy": "suspense"},
            {"speaker": "narrator", "line": f"Sach yeh hai: {fact[:115]}", "scene_visual": f"{vis_style}, glowing hologram breakdown, sharp contrast, no text", "stock_query": "digital hologram tech", "caption": "DEKHO ASLI MECHANISM", "energy": "high"},
            {"speaker": "narrator", "line": "Matlab bina aapke jaane har second data process hota hai.", "scene_visual": f"futuristic radar waves scanning smartphone in dark room, no text", "stock_query": "digital screen data", "caption": "HAR SECOND SCAN", "energy": "suspense"},
            {"speaker": "narrator", "line": "Aur smart users isko ek chhoti setting se control kar lete hain.", "scene_visual": f"{char_look}, pressing glowing holographic shield button, no text", "stock_query": "typing laptop dark", "caption": "EK SMART SETTING", "energy": "normal"},
            {"speaker": "narrator", "line": "Isi ek move se speed aur privacy dono double ho jaati hain.", "scene_visual": f"bright golden and cyan futuristic shield energy burst, 9:16, no text", "stock_query": "neon light abstract", "caption": "PRIVACY DOUBLE!", "energy": "high"},
            {"speaker": "narrator", "line": "Kya aapne apne phone mein yeh check kiya hai? Batana zaroor!", "scene_visual": f"{char_look}, confident smile holding glowing phone, 9:16, no text", "stock_query": "person smiling phone", "caption": "CHECK KIYA KYA?", "energy": "normal"},
        ]
        thumb_hook = "ASLI TECH SACH!"
    else:
        hook = f"Wait—did you know this about {topic[:36]}?"
        scenes = [
            {"speaker": "narrator", "line": hook, "scene_visual": f"{vis_style}, dramatic opening close-up, no text", "stock_query": "futuristic technology", "caption": _clean_caption(topic, 3), "energy": "high"},
            {"speaker": "narrator", "line": "Most people scroll past thinking it is completely harmless.", "scene_visual": f"{char_look}, shocked expression looking at screen, no text", "stock_query": "person smartphone", "caption": "HIDDEN IN PLAIN SIGHT", "energy": "normal"},
            {"speaker": "narrator", "line": "Yet behind the glass, something wild happens every second.", "scene_visual": "glowing neural circuit closeup, neon cyan and amber, no text", "stock_query": "circuit board glow", "caption": "EVERY SINGLE SECOND", "energy": "suspense"},
            {"speaker": "narrator", "line": f"Here is the real twist: {fact[:120]}", "scene_visual": f"{vis_style}, vivid hologram reveal, no text", "stock_query": "hologram technology", "caption": "THE REAL TWIST", "energy": "high"},
            {"speaker": "narrator", "line": "That single detail explains why modern AI feels almost unreal.", "scene_visual": "abstract glowing neural network pulse, 9:16, no text", "stock_query": "artificial intelligence", "caption": "ALMOST UNREAL", "energy": "suspense"},
            {"speaker": "narrator", "line": "Once you spot the pattern, you cannot unsee it anywhere.", "scene_visual": f"{char_look}, confident discovery moment, no text", "stock_query": "person thinking tech", "caption": "SPOT THE PATTERN", "energy": "normal"},
            {"speaker": "narrator", "line": "And flipping one habit gives you instant control back.", "scene_visual": "bright futuristic sunrise skyline with glowing digital shield, no text", "stock_query": "city skyline sunrise", "caption": "TAKE CONTROL BACK", "energy": "high"},
            {"speaker": "narrator", "line": "Would you trust AI with this—yes or no?", "scene_visual": f"{char_look}, direct eye contact dramatic rim light, no text", "stock_query": "futuristic portrait", "caption": "YES OR NO?", "energy": "normal"},
        ]
        thumb_hook = "HIDDEN AI TRUTH!"

    return {
        "genre": genre,
        "character_name": char_name,
        "visual_mode": str(topic_info.get("visual_mode", "ai_art")),
        "category_key": str(topic_info.get("category_key", "tech")),
        "title": f"{topic[:62]} #Shorts",
        "hook": hook,
        "thumbnail_hook": thumb_hook,
        "thumbnail_prompt": f"{vis_style}, high-contrast stunned expression, glowing holographic tech, cinematic rim light, no text",
        "spoken_script": " ".join(s["line"] for s in scenes),
        "caption": f"{topic} — {genre}. {topic_info.get('hashtag_pattern', '#Shorts #AI #Tech')}",
        "hashtags": ["#Shorts", "#AI", "#FutureTech", "#HindiTech", "#Facts"],
        "visual_keywords": [kw_clean, "futuristic technology", "smartphone hologram"],
        "captions_segments": [s["caption"] for s in scenes],
        "scenes": scenes,
        "critic_score": 5,
        "is_fallback": True,
    }


def write_video_script(
    cfg: dict[str, Any],
    topic_info: dict[str, Any],
    video_id: str,
    qa_feedback: str = "",
) -> dict[str, Any]:
    start = time.perf_counter()
    genre = str(topic_info.get("genre", "AI & Future Tech"))
    update_agent_state("script_writer", "working", f"3-step script & critic for {video_id}", f"Topic: {topic_info['topic'][:50]}")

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

    # Call 1: Hook Architect + Hinglish Storyteller (generates 3 hooks + 8 fast micro-beats + thumbnail spec)
    writer_agent = CrewAgent(
        agent_id="script_writer",
        role="Hook Architect & Viral Hinglish Shorts Storyteller",
        goal="Write an addictive 28-36s, 8-micro-beat Hinglish/Hindi Short with a scroll-stopping 1.5s hook and twist payoff.",
        backstory="Crafts crisp spoken Hindi/Hinglish Shorts that feel like a smart friend revealing an insane secret—never textbook or generic.",
    )
    writer_sys = (
        "You are an elite YouTube Shorts Hook Architect & Script Writer optimizing for retention & subscriber growth. "
        "First brainstorm 3 hooks internally and pick the sharpest <= 8-word pattern-interrupt opener. "
        "Write 8 FAST micro-scenes (75-100 spoken words TOTAL, ~3-4.5s per scene) following: "
        "Scene 1: Shocking/curiosity hook (0-2s, NO greetings, NO '99% log ignore karte hain') -> "
        "Scenes 2-3: Relatable everyday stakes -> "
        "Scenes 4-6: Escalation & concrete proof/hack -> "
        "Scene 7: Unexpected twist / payoff -> "
        "Scene 8: Loopable ending + topic-specific debate question. "
        "If Language is Hindi, write natural spoken Hinglish/Hindi (Latin Hinglish or clean everyday Hindi—never awkward translated headlines). "
        "Return ONLY valid JSON with keys: "
        "hook_candidates (3 strings), character_name, title (<=65 chars ending with #Shorts), hook (<=8 words), "
        "thumbnail_hook (2-4 punchy uppercase/Hindi words for cover), thumbnail_prompt (vivid English AI image prompt, no text), "
        "visual_mode ('ai_art' or 'stock_mix'), category_key ('tech'|'education'|'entertainment'), "
        "spoken_script, caption, hashtags (6 relevant strings), visual_keywords (3 concrete 2-word English queries), "
        "scenes (8 objects, each: speaker ['narrator'], line, scene_visual [concrete English visual prompt, no text], "
        "stock_query [2-3 literal English nouns], caption [2-4 words], energy ['high'|'suspense'|'normal'])."
    )
    fix_note = f"\nMUST FIX FROM QA: {qa_feedback}" if qa_feedback else ""
    writer_payload = (
        f"Language: {cfg['language']} (natural conversational Hinglish/Hindi)\n"
        f"Focused Pillar: {genre}\n"
        f"Topic: {topic_info['topic']}\n"
        f"Verified Context: {topic_info.get('fact_context', '')}\n"
        f"Visual Style: {topic_info.get('visual_style', '')}\n"
        f"Winning Hooks on Channel: {winning_hooks}\n"
        f"Top Performing Reference Scripts: {json.dumps(best_scripts, ensure_ascii=False)[:550]}\n"
        f"Avoid Weak Patterns: {avoid_patterns}\n"
        f"Recent Views: {[{'title': v.get('title','')[:40], 'views': v.get('yt_views',0)} for v in perf_videos[-5:]]}\n"
        f"Guardrails: {guardrails[:5]}\nPlaybook: {playbook[:350]}\nBoard: {board_context}{fix_note}"
    )

    required = {"title", "hook", "spoken_script", "caption", "hashtags", "scenes"}

    def _draft_guardrail(data: dict) -> tuple[bool, str]:
        if not required.issubset(data.keys()):
            return False, f"Missing keys: {sorted(required - set(data.keys()))}."
        sc_list = data.get("scenes")
        if not isinstance(sc_list, list) or len(sc_list) < 6:
            return False, "Must return at least 6 micro-scenes (target 8)."
        if not all(isinstance(s, dict) and {"line", "scene_visual", "caption"}.issubset(s.keys()) for s in sc_list):
            return False, "Each scene must include 'line', 'scene_visual', and 'caption'."
        if len(str(data.get("hook", "")).split()) > 12:
            return False, "Hook must stay punchy (<= 12 words)."
        if _has_banned_cliche(data):
            return False, "Detected banned cliché phrase; write fresh conversational lines."
        return True, "OK"

    writer_task = CrewTask(
        description=f"Write an 8-scene viral micro-beat script for '{topic_info['topic']}'.",
        expected_output="Valid JSON matching viral Shorts schema.",
        agent=writer_agent,
        system_prompt=writer_sys,
        user_payload=writer_payload,
        guardrail_fn=_draft_guardrail,
        max_retries=1,
        task_role="creative",
    )

    # Call 2: AI Retention Critic — scores 0-10 and returns revised_script inline if score < 8 (saves quota!)
    critic_agent = CrewAgent(
        agent_id="quality_checker",
        role="AI Retention Critic & Punch-Up Editor",
        goal="Score draft scripts ruthlessly (0-10) and upgrade weak hooks, robotic wording, or flat endings inline.",
        backstory="Knows exactly why Hindi Shorts drop off at second 2 and rewrites flat lines into sharp curiosity beats.",
    )
    critic_sys = (
        "You are a ruthless YouTube Shorts Retention Critic. Review the draft script in PREVIOUS_CREW_OUTPUT. "
        "Score 0-10 on: hook_strength, natural_hinglish, visual_clarity, twist_payoff, overall_score. "
        "If overall_score < 8 OR if any line sounds robotic/generic/preachy, rewrite and return an upgraded full script inside 'revised_script' "
        "(keeping all required schema keys and 8 micro-scenes). "
        "Return ONLY valid JSON: {\"overall_score\": int, \"critique\": str, \"approved\": bool, \"revised_script\": dict | null}."
    )
    critic_task = CrewTask(
        description="Audit retention, Hinglish naturalness, and hook strength; polish inline if score < 8.",
        expected_output="JSON with overall_score, critique, approved, and optional revised_script.",
        agent=critic_agent,
        system_prompt=critic_sys,
        user_payload=f"Topic: {topic_info['topic']}\nLanguage: {cfg['language']}\nEnsure 8 punchy scenes and bold 2-4 word thumbnail_hook.",
        guardrail_fn=lambda d: ("overall_score" in d, "Need integer overall_score."),
        max_retries=0,
        task_role="critic",
    )

    crew_out = CrewRunner([writer_agent, critic_agent], [writer_task, critic_task]).kickoff()
    draft_data = crew_out[0]["output"]
    provider = crew_out[0]["provider"]
    critic_out = crew_out[1]["output"] if len(crew_out) > 1 else None
    critic_score = 0

    script_data = draft_data
    if isinstance(critic_out, dict):
        critic_score = int(critic_out.get("overall_score", 7) or 7)
        revised = critic_out.get("revised_script")
        if isinstance(revised, dict) and required.issubset(revised.keys()):
            sc_rev = revised.get("scenes")
            if isinstance(sc_rev, list) and len(sc_rev) >= 6 and not _has_banned_cliche(revised):
                script_data = revised
                provider = f"{provider}+{crew_out[1]['provider']}"
                critic_score = max(critic_score, 8)
        record_brain_decision(
            "script_writer",
            "approved" if critic_score >= 7 else "polished",
            topic_info["topic"],
            f"Critic score={critic_score}/10: {str(critic_out.get('critique', ''))[:100]}",
            score=critic_score * 10,
        )

    valid_scenes = (
        isinstance(script_data, dict)
        and isinstance(script_data.get("scenes"), list)
        and len(script_data["scenes"]) >= 6
        and all(isinstance(s, dict) and {"line", "scene_visual", "caption"}.issubset(s.keys()) for s in script_data["scenes"])
    )
    if not script_data or not required.issubset(script_data.keys()) or not valid_scenes:
        script_data = _build_unique_offline_script(topic_info, cfg["language"], video_id)
        provider = "topic-template"
    else:
        script_data["genre"] = genre
        script_data["is_fallback"] = False
        script_data["critic_score"] = critic_score or 8
        script_data.setdefault("character_name", "Aarav")
        script_data.setdefault("visual_mode", str(topic_info.get("visual_mode", "ai_art")))
        script_data.setdefault("category_key", str(topic_info.get("category_key", "tech")))
        script_data.setdefault("thumbnail_hook", _clean_caption(script_data.get("hook", "TECH TRUTH"), 3))
        script_data.setdefault(
            "thumbnail_prompt",
            f"{topic_info.get('visual_style', 'cinematic tech close-up')}, stunned expression, neon rim lighting, no text",
        )
        script_data.setdefault("visual_keywords", [topic_info["topic"][:32], "futuristic technology", "smartphone screen"])
        for sc in script_data["scenes"]:
            sc["caption"] = _clean_caption(sc.get("caption", ""), 4)
            sc.setdefault("energy", "normal")
            sc.setdefault("stock_query", "futuristic technology")
        script_data["captions_segments"] = [s["caption"] for s in script_data["scenes"]]
        script_data["spoken_script"] = " ".join(str(s["line"]) for s in script_data["scenes"])
        if "#shorts" not in str(script_data.get("title", "")).lower():
            script_data["title"] = f"{str(script_data['title'])[:62]} #Shorts"

    post_board_message(
        "script_writer",
        "visual_producer",
        "info",
        f"Script {video_id} ({provider}, critic={script_data.get('critic_score')}/10, scenes={len(script_data['scenes'])}): '{script_data['hook'][:45]}'.",
        video_id=video_id,
    )
    update_agent_state(
        "script_writer",
        "done",
        f"Scripted {video_id} ({provider})",
        f"{len(script_data['scenes'])} micro-beats · Critic {script_data.get('critic_score', '-')}/10 · Hook: {script_data['hook'][:45]}",
        time_taken_sec=time.perf_counter() - start,
    )
    return script_data
