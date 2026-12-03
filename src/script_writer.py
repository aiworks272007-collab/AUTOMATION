"""Employee 2: Script Writer — writes original multi-character 3D story scripts as strict JSON."""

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


def _fallback_character_script(topic_info: dict[str, Any], language: str) -> dict[str, Any]:
    topic = re.sub(r"\s+", " ", str(topic_info.get("topic", "Life Lesson"))).strip()
    char_name = str(topic_info.get("character_archetype", "White Lion Boss (Sheru Style)"))
    visual_dna = str(
        topic_info.get(
            "visual_dna",
            "3D Pixar-style anthropomorphic white lion in white suit inside a golden palace",
        )
    )
    is_hindi = "hindi" in language.lower() or "hinglish" in language.lower()

    if is_hindi:
        scenes = [
            {
                "speaker": "narrator",
                "line": "Jab sabne socha Sheru sab kuch haar chuka hai, tab uska sabse kareebi dost muskurane laga.",
                "scene_visual": f"{visual_dna}, tense dramatic cliffhanger confrontation, cinematic golden sunset lighting, 3D animation",
                "caption": "DOST YA DUSHMAN?",
            },
            {
                "speaker": "sidekick",
                "line": "Boss, aaj hum akele pad gaye hain, ab koi hamari madad nahi karega!",
                "scene_visual": f"{visual_dna}, worried sidekick looking at hero, moody luxury hall, 3D Pixar render",
                "caption": "AAJ HUM AKELE HAIN",
            },
            {
                "speaker": "hero",
                "line": "Sun chhote, bheed tabhi saath hoti hai jab jeb bhari ho. Asli taqat khamoshi mein banti hai.",
                "scene_visual": f"{visual_dna}, hero standing tall with calm fearless eyes, glowing rim light, 3D Pixar style",
                "caption": "ASLI TAQAT KHAMOSHI HAI",
            },
            {
                "speaker": "narrator",
                "line": "Agle hi pal Sheru ne apna asli plan dikhaya aur dhokhebaazon ki bolti band ho gayi.",
                "scene_visual": f"{visual_dna}, dramatic triumphant reveal in grand palace, golden sparkles, 3D animation",
                "caption": "ASLI GAME AB SHURU!",
            },
            {
                "speaker": "hero",
                "line": "Yaad rakhna, waqt sabka hisaab karta hai. Agar baat dil ko lagi toh comment mein Sheru likho!",
                "scene_visual": f"{visual_dna}, hero smiling confidently walking toward golden doors, 3D Pixar render",
                "caption": "COMMENT MEIN LIKHO!",
            },
        ]
        title = f"{topic[:48]} | 3D Story #Shorts"
        caption = f"{topic} — {char_name} ki asli seekh! #Shorts #Reels #Motivation #3DStory #Hindi"
    else:
        scenes = [
            {
                "speaker": "narrator",
                "line": "The moment everyone thought the boss lost everything, his closest ally smiled.",
                "scene_visual": f"{visual_dna}, tense dramatic confrontation, cinematic lighting, 3D Pixar render",
                "caption": "LOYALTY TESTED",
            },
            {
                "speaker": "sidekick",
                "line": "Boss, nobody is answering our calls today. What do we do now?",
                "scene_visual": f"{visual_dna}, worried young sidekick looking up at calm hero, 3D animation",
                "caption": "NOBODY ANSWERED",
            },
            {
                "speaker": "hero",
                "line": "Listen closely. Crowds follow your money, but real strength is built in silence.",
                "scene_visual": f"{visual_dna}, confident hero standing tall with fearless eyes, dramatic spotlight",
                "caption": "STRENGTH IN SILENCE",
            },
            {
                "speaker": "narrator",
                "line": "One calm move turned the entire room upside down in seconds.",
                "scene_visual": f"{visual_dna}, triumphant grand palace reveal, golden light, 3D Pixar style",
                "caption": "TABLES TURNED!",
            },
            {
                "speaker": "hero",
                "line": "Never announce your next move. Agree? Drop a 100 in the comments!",
                "scene_visual": f"{visual_dna}, hero walking calmly through grand doors, cinematic 3D render",
                "caption": "DROP 100 BELOW",
            },
        ]
        title = f"{topic[:48]} #Shorts"
        caption = f"{topic} — {char_name} story. #Shorts #Reels #Mindset #3DAnimation"

    spoken = " ".join(s["line"] for s in scenes)
    return {
        "character_archetype": char_name,
        "title": title,
        "hook": scenes[0]["line"],
        "spoken_script": spoken,
        "caption": caption,
        "hashtags": ["#Shorts", "#Reels", "#3DAnimation", "#Mindset", "#Story"],
        "visual_keywords": [char_name, "3d animated lion palace", "luxury cinematic character"],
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
    update_agent_state("script_writer", "working", f"Writing character story for {video_id}", "Reading board & character DNA...")

    messages = read_board_messages("script_writer", days=7)
    playbook = read_playbook()
    board_context = "\n".join(f"- {m['sender']}: {m['text']}" for m in messages[-6:]) or "No warnings."

    char_name = str(topic_info.get("character_archetype", "White Lion Boss & Cub"))
    visual_dna = str(topic_info.get("visual_dna", "3D Pixar-style anthropomorphic white lion in white suit"))

    sys_prompt = (
        "You are an expert 3D Animated Shorts Storyteller (like viral moral/mindset character Reels). "
        "Write an ORIGINAL 30-42s story (5 scenes, ~75-100 spoken words total) featuring the given character archetype. "
        "Every scene_visual MUST include the exact character visual_dna so the character stays consistent. "
        "Return ONLY valid JSON with keys: title, hook, spoken_script, caption, hashtags (5 strings), "
        "visual_keywords (3 strings), captions_segments (5 short subtitle strings), "
        "scenes (list of 5 objects each with keys: speaker ['hero'|'sidekick'|'narrator'], line, scene_visual, caption)."
    )
    fix_note = f"\nMUST FIX FROM QA REJECTION: {qa_feedback}" if qa_feedback else ""
    user_prompt = (
        f"Language: {cfg['language']} (if Hindi/Hinglish, write natural spoken Roman/Hindi dialogue)\n"
        f"Character Archetype: {char_name}\n"
        f"Character Visual DNA (repeat in every scene_visual): {visual_dna}\n"
        f"Topic: {topic_info['topic']}\n"
        f"Story premise: {topic_info.get('fact_context', '')}\n"
        f"Hook style: {topic_info.get('hook_style', 'Dramatic twist under 8 words')}\n"
        f"Playbook:\n{playbook[:600]}\nBoard feedback:\n{board_context}{fix_note}"
    )

    script_data, provider = call_free_llm(sys_prompt, user_prompt)
    required = {"title", "hook", "spoken_script", "caption", "hashtags", "scenes"}
    valid_scenes = (
        isinstance(script_data, dict)
        and isinstance(script_data.get("scenes"), list)
        and len(script_data["scenes"]) >= 4
        and all({"speaker", "line", "scene_visual", "caption"}.issubset(s.keys()) for s in script_data["scenes"])
    )
    if not script_data or not required.issubset(script_data.keys()) or not valid_scenes:
        script_data = _fallback_character_script(topic_info, cfg["language"])
        provider = "character-story-template"
    else:
        script_data["character_archetype"] = char_name
        script_data.setdefault("visual_keywords", [char_name, "3d animated story", "cinematic palace"])
        script_data.setdefault("captions_segments", [s["caption"] for s in script_data["scenes"]])
        script_data["spoken_script"] = " ".join(s["line"] for s in script_data["scenes"])

    post_board_message(
        "script_writer",
        "visual_producer",
        "info",
        f"Multi-voice story {video_id} ({char_name}) ready via {provider}: {len(script_data['scenes'])} scenes with speaker cues.",
        video_id=video_id,
    )
    update_agent_state(
        "script_writer",
        "done",
        f"Scripted {video_id} ({char_name[:22]})",
        f"5-scene character story ready via {provider}.",
        time_taken_sec=time.perf_counter() - start,
    )
    return script_data
