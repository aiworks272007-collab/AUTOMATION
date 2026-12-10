"""Employee 2: Script Writer — writes a unique, original script for every single video."""

from __future__ import annotations

import re
import time
from typing import Any

from .crew_orchestrator import CrewAgent, CrewRunner, CrewTask
from .state import (
    get_agent_brain,
    post_board_message,
    read_board_messages,
    read_playbook,
    update_agent_state,
)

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

CHARACTER_POOL = [
    ("Kavi", "3D stylized confident golden lion in tailored navy suit"),
    ("Bittu", "3D stylized clever silver owl wearing sleek spectacles"),
    ("Tara", "3D stylized fearless red fox explorer in bright adventure jacket"),
    ("Momo", "3D stylized glowing little lantern hero with expressive eyes"),
    ("Veer", "3D stylized futuristic space explorer in sleek white visor suit"),
    ("Noor", "3D stylized deep-sea diver exploring glowing neon coral caves"),
]


def _build_unique_offline_script(topic_info: dict[str, Any], language: str, video_id: str) -> dict[str, Any]:
    topic = re.sub(r"\s+", " ", str(topic_info.get("topic", "Amazing Discovery"))).strip()
    genre = str(topic_info.get("genre", "Discovery"))
    fact = re.sub(r"\s+", " ", str(topic_info.get("fact_context", topic))).strip()
    vis_style = str(topic_info.get("visual_style", "cinematic vibrant 9:16 scene"))
    char_idx = sum(ord(c) for c in video_id) % len(CHARACTER_POOL)
    char_name, char_look = CHARACTER_POOL[char_idx]
    is_hindi = "hindi" in language.lower() or "hinglish" in language.lower()
    slot_num = int(video_id.split("_v")[-1]) if "_v" in video_id else 1

    # Vary opening hook & story structure by slot_num so two offline videos never read alike
    if is_hindi:
        hooks = [
            f"Kya aap jaante hain {topic[:46]} ke peeche ka asli raaz?",
            f"99% log {topic[:42]} ke baare mein yeh sach nahi jaante!",
            f"Bas 30 second mein samjho {topic[:44]} kyun itna viral hai.",
            f"Ek aisi baat jo {topic[:44]} ko sabse alag banati hai!",
        ]
        hook = hooks[(slot_num - 1) % len(hooks)]
        scenes = [
            {"speaker": "narrator", "line": hook, "scene_visual": f"{vis_style}, {char_look}, dramatic opening, no text", "caption": _clean_caption(topic, 4)},
            {"speaker": "narrator", "line": f"Kahani shuru hoti hai {char_name} ke saath: {fact[:130]}", "scene_visual": f"{char_look}, curious discovery in {genre}, vibrant cinematic light, no text", "caption": "ASLI KAHANI SHURU"},
            {"speaker": "narrator", "line": f"Sabse hairaan karne wali baat yeh hai ki {topic[:60]} har kisi ki soch badal deta hai.", "scene_visual": f"{vis_style}, dramatic closeup transformation, glowing contrast, no text", "caption": "SOCH BADAL DEGI"},
            {"speaker": "narrator", "line": "Chhoti si samajh aur sahi waqt par uthaya kadam bada farq la sakta hai.", "scene_visual": f"{char_look}, triumphant bright horizon, cinematic 9:16, no text", "caption": "SAHI WAQT KA KADAM"},
            {"speaker": "narrator", "line": f"Aapka kya khayal hai {topic[:30]} ke baare mein? Comment mein zaroor likho!", "scene_visual": f"{vis_style}, inspiring final shot, golden light, no text", "caption": "COMMENT MEIN LIKHO!"},
        ]
    else:
        hooks = [
            f"Wait—have you heard the real story behind {topic[:44]}?",
            f"99% of people completely miss this truth about {topic[:40]}!",
            f"In 30 seconds, see why {topic[:44]} changes everything.",
            f"One unexpected twist makes {topic[:44]} unforgettable.",
        ]
        hook = hooks[(slot_num - 1) % len(hooks)]
        scenes = [
            {"speaker": "narrator", "line": hook, "scene_visual": f"{vis_style}, {char_look}, dramatic opening, no text", "caption": _clean_caption(topic, 4)},
            {"speaker": "narrator", "line": f"Here is what actually happens: {fact[:140]}", "scene_visual": f"{char_look}, dynamic mid-scene action in {genre}, vibrant lighting, no text", "caption": "WHAT ACTUALLY HAPPENED"},
            {"speaker": "narrator", "line": f"What surprises everyone about {topic[:50]} is how fast one small detail flips the outcome.", "scene_visual": f"{vis_style}, dramatic close-up turning point, cinematic light, no text", "caption": "THE TURNING POINT"},
            {"speaker": "narrator", "line": "Smart observation beats loud guesswork every single time.", "scene_visual": f"{char_look}, confident victorious moment, bright horizon, no text", "caption": "SMART OBSERVATION WINS"},
            {"speaker": "narrator", "line": f"What would you do in {char_name}'s place? Drop your answer below!", "scene_visual": f"{vis_style}, clean closing frame, golden light, no text", "caption": "DROP YOUR ANSWER!"},
        ]

    return {
        "genre": genre,
        "character_name": char_name,
        "title": f"{topic[:58]} #Shorts",
        "hook": hook,
        "spoken_script": " ".join(s["line"] for s in scenes),
        "caption": f"{topic} — {char_name} ({genre}). {topic_info.get('hashtag_pattern', '#Shorts #Reels')}",
        "hashtags": ["#Shorts", "#Reels", "#Story", "#Mindset", "#Trending"],
        "visual_keywords": [topic[:35], genre, vis_style[:35]],
        "captions_segments": [s["caption"] for s in scenes],
        "scenes": scenes,
    }


def write_video_script(
    cfg: dict[str, Any],
    topic_info: dict[str, Any],
    video_id: str,
    qa_feedback: str = "",
) -> dict[str, Any]:
    start = time.perf_counter()
    genre = str(topic_info.get("genre", "Short Story"))
    update_agent_state("script_writer", "working", f"Writing unique script for {video_id}", f"Topic: {topic_info['topic'][:50]}")

    messages = read_board_messages("script_writer", days=7)
    playbook = read_playbook()
    brain = get_agent_brain("script_writer")
    guardrails = brain.get("agent", {}).get("guardrails", []) + brain.get("agent", {}).get("learned_rules", [])
    board_context = "\n".join(f"- {m['sender']}: {m['text']}" for m in messages[-6:]) or "No warnings."

    sys_prompt = (
        "You are an expert viral YouTube Shorts & Instagram Reels Script Writer optimizing for retention & monetization. "
        "Write a COMPLETELY UNIQUE, vivid 30-42 second script (5 scenes, 75-105 spoken words total) specifically about the given topic—never reuse boilerplate lines. "
        "Invent an original character name & visual look matching the assigned genre, and repeat that visual description in every scene_visual. "
        "Return ONLY valid JSON: character_name, title, hook, spoken_script, caption, hashtags (5 strings), "
        "visual_keywords (3 crisp photo/video search queries for Pexels/Pixabay), captions_segments (5 short 2-4 whole-word subtitle phrases), "
        "scenes (5 objects each with: speaker ['narrator'], line, scene_visual, caption)."
    )
    fix_note = f"\nMUST FIX FROM QA REJECTION: {qa_feedback}" if qa_feedback else ""
    user_prompt = (
        f"Language: {cfg['language']} (write crisp spoken Hindi/Hinglish if Hindi, or natural English)\n"
        f"Assigned Genre: {genre}\n"
        f"Topic (MUST be the core focus of all 5 scenes): {topic_info['topic']}\n"
        f"Verified context: {topic_info.get('fact_context', '')}\n"
        f"Visual style: {topic_info.get('visual_style', '')}\n"
        f"Agent Brain Guardrails: {guardrails}\n"
        f"Playbook:\n{playbook[:600]}\nBoard feedback:\n{board_context}{fix_note}"
    )

    required = {"title", "hook", "spoken_script", "caption", "hashtags", "scenes"}

    def _script_guardrail(data: dict) -> tuple[bool, str]:
        if not required.issubset(data.keys()):
            return False, f"Missing required keys: {sorted(required - set(data.keys()))}."
        sc_list = data.get("scenes")
        if not isinstance(sc_list, list) or len(sc_list) < 4:
            return False, "Must return at least 4 scene objects in 'scenes'."
        if not all(isinstance(s, dict) and {"line", "scene_visual", "caption"}.issubset(s.keys()) for s in sc_list):
            return False, "Each scene must contain 'line', 'scene_visual', and 'caption'."
        if len(str(data.get("hook", "")).split()) > 14:
            return False, "Opening 'hook' must stay punchy (<= 14 words)."
        return True, "OK"

    agent = CrewAgent(
        agent_id="script_writer",
        role="Viral Short-Form Story & Hook Writer",
        goal="Write vivid, non-boilerplate 30-42s scripts tailored to the assigned topic and character.",
        backstory="Optimizes opening 2-second retention hooks and clean short subtitle beats.",
    )
    task = CrewTask(
        description=f"Write unique 5-scene script for '{topic_info['topic']}'.",
        expected_output="Valid JSON matching required Shorts/Reels schema.",
        agent=agent,
        system_prompt=sys_prompt,
        user_payload=user_prompt,
        guardrail_fn=_script_guardrail,
        max_retries=1,
    )
    script_data, provider, _ = CrewRunner([agent], [task]).run_task(task)
    valid_scenes = (
        isinstance(script_data, dict)
        and isinstance(script_data.get("scenes"), list)
        and len(script_data["scenes"]) >= 4
        and all({"line", "scene_visual", "caption"}.issubset(s.keys()) for s in script_data["scenes"])
    )
    if not script_data or not required.issubset(script_data.keys()) or not valid_scenes:
        script_data = _build_unique_offline_script(topic_info, cfg["language"], video_id)
        provider = "topic-template"
    else:
        script_data["genre"] = genre
        script_data.setdefault("character_name", "OriginalHero")
        script_data.setdefault("visual_keywords", [topic_info["topic"][:35], genre])
        for sc in script_data["scenes"]:
            sc["caption"] = _clean_caption(sc.get("caption", ""), 4)
        script_data["captions_segments"] = [s["caption"] for s in script_data["scenes"]]
        script_data["spoken_script"] = " ".join(s["line"] for s in script_data["scenes"])

    post_board_message(
        "script_writer",
        "visual_producer",
        "info",
        f"Unique script {video_id} ({provider}) for '{topic_info['topic'][:45]}'. Search keywords: {script_data['visual_keywords']}.",
        video_id=video_id,
    )
    update_agent_state(
        "script_writer",
        "done",
        f"Scripted {video_id} ({provider})",
        f"Topic: {topic_info['topic'][:60]}",
        time_taken_sec=time.perf_counter() - start,
    )
    return script_data
