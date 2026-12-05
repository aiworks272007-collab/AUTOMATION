"""Employee 2: Script Writer — invents wholly original characters, names & storylines per slot."""

from __future__ import annotations

import re
import time
from typing import Any

from .state import (
    call_free_llm,
    post_board_message,
    read_board_messages,
    read_playbook,
    update_agent_state,
)

ORIGINAL_CHARACTER_SEEDS = [
    ("Raja", "3D animated confident royal tiger in tailored emerald blazer"),
    ("Momo", "3D animated curious little glowing lantern sprite with big expressive eyes"),
    ("Zeno", "3D animated clever silver cyber-owl wearing sleek goggles"),
    ("Tara", "3D animated fearless young explorer fox in a golden scarf"),
]


def _fallback_original_script(topic_info: dict[str, Any], language: str, video_id: str) -> dict[str, Any]:
    topic = re.sub(r"\s+", " ", str(topic_info.get("topic", "Life Lesson"))).strip()
    genre = str(topic_info.get("genre", "Animated Story"))
    vis_style = str(topic_info.get("visual_style", "3D stylized cinematic scene"))
    char_idx = sum(ord(c) for c in video_id) % len(ORIGINAL_CHARACTER_SEEDS)
    char_name, char_look = ORIGINAL_CHARACTER_SEEDS[char_idx]
    visual_anchor = f"{char_name}, {char_look}, {vis_style}"
    is_hindi = "hindi" in language.lower() or "hinglish" in language.lower()

    if is_hindi:
        scenes = [
            {
                "speaker": "narrator",
                "line": f"Sabne socha {char_name} aaj haar maan lega, par kisi ko asli sach nahi pata tha.",
                "scene_visual": f"{visual_anchor}, tense opening moment, dramatic golden lighting, 3D render, no text",
                "caption": "ASLI SACH KYA THA?",
            },
            {
                "speaker": "narrator",
                "line": f"Log sirf baatein bana rahe the, aur {char_name} chupchaap apni taiyari mein laga tha.",
                "scene_visual": f"{visual_anchor}, focused determination in grand sunlit hall, cinematic depth, no text",
                "caption": "KHAMOSH TAIYARI",
            },
            {
                "speaker": "narrator",
                "line": f"Jab sahi waqt aaya toh {char_name} ke ek faisle ne poora khel palat diya.",
                "scene_visual": f"{visual_anchor}, triumphant turning point with glowing particles, vibrant contrast, no text",
                "caption": "EK FAISLE NE KHEL PALTA",
            },
            {
                "speaker": "narrator",
                "line": "Shor machane wale peeche reh gaye aur mehnat karne wala sabse aage nikal gaya.",
                "scene_visual": f"{visual_anchor}, confident victorious stance overlooking bright horizon, no text",
                "caption": "MEHNAT SABSE AAGE",
            },
            {
                "speaker": "narrator",
                "line": "Yaad rakhna, asli pehchaan kaam se banti hai. Agar baat sahi lagi toh comment mein zaroor batana!",
                "scene_visual": f"{visual_anchor}, warm inspiring closing shot walking forward, cinematic 3D art, no text",
                "caption": "COMMENT MEIN BATANA!",
            },
        ]
        title = f"{char_name}: {topic[:42]} #Shorts"
        caption = f"{topic} — {char_name} ki original kahani. {topic_info.get('hashtag_pattern', '#Shorts #Reels #Hindi')}"
    else:
        scenes = [
            {
                "speaker": "narrator",
                "line": f"Everyone expected {char_name} to quit today, until one unexpected move changed everything.",
                "scene_visual": f"{visual_anchor}, dramatic opening tension, cinematic spotlight, 3D render, no text",
                "caption": "NOBODY EXPECTED THIS",
            },
            {
                "speaker": "narrator",
                "line": f"While loud critics doubted every step, {char_name} quietly mastered the details.",
                "scene_visual": f"{visual_anchor}, focused preparation in detailed studio environment, no text",
                "caption": "QUIET DISCIPLINE",
            },
            {
                "speaker": "narrator",
                "line": f"The moment the lights came on, {char_name} proved why patience always wins.",
                "scene_visual": f"{visual_anchor}, bold triumphant reveal with golden glow, 3D art, no text",
                "caption": "PATIENCE ALWAYS WINS",
            },
            {
                "speaker": "narrator",
                "line": "Respect is earned by consistency, never by empty noise.",
                "scene_visual": f"{visual_anchor}, standing confident overlooking futuristic skyline, no text",
                "caption": "CONSISTENCY OVER NOISE",
            },
            {
                "speaker": "narrator",
                "line": "Would you stay quiet and let your work speak? Drop your answer below!",
                "scene_visual": f"{visual_anchor}, inspiring closing frame walking toward bright sunrise, no text",
                "caption": "DROP YOUR ANSWER!",
            },
        ]
        title = f"{char_name}: {topic[:42]} #Shorts"
        caption = f"{topic} — an original {genre} story. {topic_info.get('hashtag_pattern', '#Shorts #Reels')}"

    spoken = " ".join(s["line"] for s in scenes)
    return {
        "genre": genre,
        "character_name": char_name,
        "title": title[:75],
        "hook": scenes[0]["line"],
        "spoken_script": spoken,
        "caption": caption,
        "hashtags": ["#Shorts", "#Reels", "#OriginalStory", "#Animation", "#Mindset"],
        "visual_keywords": [genre, char_name, vis_style[:40]],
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
    genre = str(topic_info.get("genre", "Animated Short"))
    update_agent_state("script_writer", "working", f"Writing original {genre} script for {video_id}", "Reading board & playbook...")

    messages = read_board_messages("script_writer", days=7)
    playbook = read_playbook()
    board_context = "\n".join(f"- {m['sender']}: {m['text']}" for m in messages[-6:]) or "No warnings."

    sys_prompt = (
        "You are an original short-form Script Writer. For the assigned genre and topic, invent a WHOLLY ORIGINAL "
        "character (unique name, visual appearance, personality, and storyline—never copy any existing channel's character or catchphrases). "
        "Keep spoken_script 75 to 105 words (30-42s), confident comedic/storytelling tone, strong 3-second hook, clean ending. "
        "Repeat the invented character's visual description in every scene_visual for consistency. "
        "Return ONLY valid JSON with keys: character_name, title, hook, spoken_script, caption, hashtags (5 strings), "
        "visual_keywords (3 strings), captions_segments (5 short subtitle strings), "
        "scenes (5 objects each with: speaker ['narrator'], line, scene_visual, caption)."
    )
    fix_note = f"\nMUST FIX FROM QA REJECTION: {qa_feedback}" if qa_feedback else ""
    user_prompt = (
        f"Language: {cfg['language']}\n"
        f"Assigned Genre: {genre}\n"
        f"Visual Style Pattern: {topic_info.get('visual_style', '')}\n"
        f"Tone: {topic_info.get('tone', 'Confident, engaging')}\n"
        f"Pacing: {topic_info.get('pacing', '3-5s visual cuts')}\n"
        f"Topic: {topic_info['topic']}\n"
        f"Premise: {topic_info.get('fact_context', '')}\n"
        f"Playbook:\n{playbook[:600]}\nBoard feedback:\n{board_context}{fix_note}"
    )

    script_data, provider = call_free_llm(sys_prompt, user_prompt)
    required = {"title", "hook", "spoken_script", "caption", "hashtags", "scenes"}
    valid_scenes = (
        isinstance(script_data, dict)
        and isinstance(script_data.get("scenes"), list)
        and len(script_data["scenes"]) >= 4
        and all({"line", "scene_visual", "caption"}.issubset(s.keys()) for s in script_data["scenes"])
    )
    if not script_data or not required.issubset(script_data.keys()) or not valid_scenes:
        script_data = _fallback_original_script(topic_info, cfg["language"], video_id)
        provider = "original-story-template"
    else:
        script_data["genre"] = genre
        script_data.setdefault("character_name", "OriginalHero")
        script_data.setdefault("visual_keywords", [genre, script_data["character_name"]])
        script_data.setdefault("captions_segments", [s["caption"] for s in script_data["scenes"]])
        script_data["spoken_script"] = " ".join(s["line"] for s in script_data["scenes"])

    post_board_message(
        "script_writer",
        "visual_producer",
        "info",
        f"Original {genre} script {video_id} ({script_data['character_name']}) ready via {provider}. Use same seed across all {len(script_data['scenes'])} frames for character consistency.",
        video_id=video_id,
    )
    update_agent_state(
        "script_writer",
        "done",
        f"Scripted {video_id} ({script_data['character_name']})",
        f"Original {genre} story ready via {provider}.",
        time_taken_sec=time.perf_counter() - start,
    )
    return script_data
