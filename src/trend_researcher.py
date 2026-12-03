"""Employee 1: Trend Researcher — discovers viral 3D character archetypes & allocates daily 2+2 mix."""

from __future__ import annotations

import html
import os
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote_plus

import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from .state import (
    DATA_DIR,
    call_free_llm,
    load_performance,
    post_board_message,
    read_board_messages,
    read_json,
    read_playbook,
    today_ist,
    update_agent_state,
    write_json,
)

TREND_BRIEF_FILE = DATA_DIR / "trend_brief.json"

# Proven viral 3D animated character archetypes (visual archetype ONLY — scripts are always 100% original)
VIRAL_CHARACTER_ARCHETYPES = [
    {
        "character_archetype": "White Lion Boss & Cub (Sheru Style)",
        "visual_dna": "3D Pixar-style anthropomorphic muscular white lion wearing a crisp white tailored suit and gold chain, with a small cute white lion cub sidekick in a luxury golden palace or dramatic cliff",
        "topic": "Loyalty vs Greed: When the Trusted Friend Shows His True Face",
        "winning_format": "3-second betrayal cliffhanger + 32s emotional karma twist",
        "hook_style": "Dramatic betrayal hook under 8 words",
        "target_length_sec": 35,
        "reason": "White Lion Boss + Cub moral drama Shorts consistently hit high retention.",
        "fact_context": "A wise lion boss tests who stands by him when power and wealth seem lost.",
    },
    {
        "character_archetype": "White Lion Boss & Cub (Sheru Style)",
        "visual_dna": "3D Pixar-style anthropomorphic white lion in white designer suit, standing calm in a royal marble hall facing arrogant rivals",
        "topic": "Why Silent Confidence Beats Loud Show-Offs Every Time",
        "winning_format": "Status reversal hook + 35s mindset punchline",
        "hook_style": "Shocking mindset contrast",
        "target_length_sec": 35,
        "reason": "Status-reversal life lessons with the White Lion character drive high shares.",
        "fact_context": "True respect comes from character and discipline rather than loud bragging.",
    },
    {
        "character_archetype": "3D Potato Hero & Red Villain",
        "visual_dna": "3D Pixar-style cute anthropomorphic golden potato boy with expressive big eyes vs a cunning red character holding a glowing treasure chest on a mountain cliff",
        "topic": "The Moment a Small Kind Act Saves Everything",
        "winning_format": "Cliffhanger rescue hook + 34s karma payoff",
        "hook_style": "Wait-for-the-twist story opener",
        "target_length_sec": 34,
        "reason": "Talking food/object 3D characters in cliffhanger rescues attract family & youth viewers.",
        "fact_context": "A small humble character chooses honesty over gold and turns the tables.",
    },
    {
        "character_archetype": "3D Cool Cat & White Bunny Duo",
        "visual_dna": "3D Pixar-style cool white cat wearing sunglasses and blue suit alongside a smart little white bunny student walking through grand golden doors",
        "topic": "3 Mindset Habits That Change Your Life in 30 Days",
        "winning_format": "Character dialogue + 3 crisp life rules",
        "hook_style": "Question with number",
        "target_length_sec": 36,
        "reason": "Duo character dialogue format keeps viewers watching for both voices.",
        "fact_context": "Consistent daily habits and choosing the right company multiply long-term success.",
    },
    {
        "character_archetype": "3D Wise Gorilla Mentor",
        "visual_dna": "3D Pixar-style gentle giant silverback gorilla wearing reading glasses in a cozy glowing workshop, speaking to a young fox",
        "topic": "Never Waste Time Explaining Yourself to People Who Doubt You",
        "winning_format": "Mentor parable + 35s emotional punchline",
        "hook_style": "Stop scrolling mentor line",
        "target_length_sec": 35,
        "reason": "Animal mentor parables earn strong saves and comment engagement.",
        "fact_context": "Focused quiet effort proves more than arguments ever could.",
    },
]


def _clean(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))).strip()


def _fetch_youtube_character_trends() -> list[dict[str, str]]:
    """Use free YouTube Data API search/chart if OAuth refresh token is available to spot viral character formats."""
    cid = os.getenv("YT_CLIENT_ID", "").strip()
    cs = os.getenv("YT_CLIENT_SECRET", "").strip()
    rt = os.getenv("YT_REFRESH_TOKEN", "").strip()
    if not (cid and cs and rt) or "your_" in rt:
        return []
    out: list[dict[str, str]] = []
    try:
        creds = Credentials(
            token=None,
            refresh_token=rt,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=cid,
            client_secret=cs,
            scopes=["https://www.googleapis.com/auth/youtube.readonly"],
        )
        creds.refresh(Request())
        yt = build("youtube", "v3", credentials=creds)
        for q in ("#sheru 3d animated story", "3d animated animal moral story shorts"):
            resp = yt.search().list(part="snippet", q=q, type="video", videoDuration="short", order="viewCount", maxResults=5).execute()
            for item in resp.get("items", []):
                sn = item.get("snippet", {})
                out.append({"title": _clean(sn.get("title", "")), "context": _clean(sn.get("description", ""))[:180], "source": "YouTubeTrending"})
    except Exception:
        pass
    return out


def _fetch_rss(niche: str) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    urls = [
        ("GoogleNewsRSS", f"https://news.google.com/rss/search?q={quote_plus('3D animated AI shorts viral story')}&hl=en-IN&gl=IN&ceid=IN:en"),
        ("GoogleTrendsRSS", "https://trends.google.com/trending/rss?geo=IN"),
    ]
    for src, url in urls:
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=(4, 6))
            if r.status_code != 200:
                continue
            root = ET.fromstring(r.text)
            for elem in root.findall(".//item")[:8]:
                title = _clean(elem.findtext("title") or "").split(" - ")[0].strip()
                desc = _clean(elem.findtext("description") or "")
                if title:
                    items.append({"title": title, "context": desc or title, "source": src})
        except Exception:
            continue
    return items


def _fetch_pytrends() -> list[dict[str, str]]:
    try:
        from pytrends.request import TrendReq

        pytrends = TrendReq(hl="en-IN", tz=330, timeout=(4, 6))
        df = pytrends.trending_searches(pn="india")
        return [{"title": str(val), "context": "Google Trends India", "source": "pytrends"} for val in df[0].tolist()[:5]]
    except Exception:
        return []


def run_trend_research(cfg: dict, count: int = 4) -> dict:
    start = time.perf_counter()
    update_agent_state("trend_researcher", "working", "Researching viral 3D characters", "Studying viral Shorts characters & patterns...")

    messages = read_board_messages("trend_researcher", days=7)
    playbook = read_playbook()
    perf = load_performance()
    feedback_notes = [m["text"] for m in messages[-5:]]

    # Rank character archetypes using past channel performance if available
    char_scores: dict[str, int] = {}
    for pv in perf.get("videos", []):
        ch = pv.get("character_archetype", "")
        if ch:
            char_scores[ch] = char_scores.get(ch, 0) + int(pv.get("yt_views", 0)) + int(pv.get("ig_plays", 0))
    top_char = max(char_scores, key=lambda k: char_scores[k]) if char_scores else "White Lion Boss & Cub (Sheru Style)"

    with ThreadPoolExecutor(max_workers=3) as pool:
        f_yt = pool.submit(_fetch_youtube_character_trends)
        f_rss = pool.submit(_fetch_rss, cfg["niche"])
        f_py = pool.submit(_fetch_pytrends)
        raw_candidates = f_yt.result() + f_rss.result() + f_py.result()

    topics_out: list[dict] = []
    provider = "character-archetype-engine"

    if raw_candidates:
        sys_prompt = (
            "You are a Viral 3D Animated Shorts Researcher. Study viral character formats (like #sheru White Lion Boss, "
            "talking food/object heroes, cute animal duos). NEVER copy anyone's script or video—only adopt the character archetype "
            "and invent 100% ORIGINAL life/mindset/karma storylines. Allocate 1-2 slots to the #1 top character and 2 slots to other trending characters. "
            "Return valid JSON: {\"topics\": [{\"character_archetype\": str, \"visual_dna\": str, \"topic\": str, "
            "\"winning_format\": str, \"hook_style\": str, \"target_length_sec\": int, \"reason\": str, \"fact_context\": str}]}."
        )
        user_prompt = (
            f"Niche: {cfg['niche']}\nLanguage: {cfg['language']}\n"
            f"Top performing character on our channel: {top_char}\n"
            f"Playbook:\n{playbook[:600]}\nBoard feedback: {feedback_notes}\n"
            f"Live public signals: {raw_candidates[:10]}\n"
            f"Generate {count} distinct original story slots (2x top character + 2x other trending animated characters)."
        )
        parsed, llm_used = call_free_llm(sys_prompt, user_prompt)
        if parsed and isinstance(parsed.get("topics"), list) and len(parsed["topics"]) >= count:
            topics_out = parsed["topics"][:count]
            provider = llm_used

    if len(topics_out) < count:
        # Enforce 2+2 viral character mix: 2 slots for #1 top character + 2 slots for other trending characters
        primary = [a for a in VIRAL_CHARACTER_ARCHETYPES if a["character_archetype"] == top_char]
        others = [a for a in VIRAL_CHARACTER_ARCHETYPES if a["character_archetype"] != top_char]
        mixed = primary[:2] + others[: max(2, count - len(primary[:2]))]
        topics_out = mixed[:count]

    brief = {
        "date": today_ist(),
        "niche": cfg["niche"],
        "top_character": top_char,
        "provider": provider,
        "acted_on_feedback": bool(feedback_notes),
        "topics": topics_out[:count],
    }
    write_json(TREND_BRIEF_FILE, brief)

    char_list = ", ".join(t["character_archetype"] for t in topics_out)
    post_board_message(
        "trend_researcher",
        "script_writer",
        "info",
        f"Character Mix ready ({provider}): {char_list}. Write 100% original life/mindset dialogue keeping each character's visual_dna consistent!",
    )
    update_agent_state(
        "trend_researcher",
        "done",
        f"Picked {len(topics_out)} character stories",
        f"Mix: 2x {top_char} + trending characters ({provider}).",
        time_taken_sec=time.perf_counter() - start,
    )
    return brief
