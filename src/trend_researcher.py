"""Employee 1: Trend Researcher — dynamically discovers viral AI formats each day (never fixed to one genre)."""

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
    read_playbook,
    today_ist,
    update_agent_state,
    write_json,
)

TREND_BRIEF_FILE = DATA_DIR / "trend_brief.json"

# Multi-genre dynamic pool (used only to interpret live trends or as diverse fallback — never locked to one genre)
DYNAMIC_GENRE_POOL = [
    {
        "genre": "3D Luxury Animal Comedy",
        "visual_style": "3D animated anthropomorphic animal character in luxury mansion or sports car setting, bright expressive lighting",
        "tone": "Confident, witty, aspirational comedy",
        "pacing": "Fast 3-4s visual cuts with punchy twist ending",
        "hashtag_pattern": "#Shorts #Reels #3DAnimation #AnimatedComedy",
        "topic": "When the Humble Underdog Outsmarts the Arrogant Rich Rival",
        "hook_style": "Status-reversal opener under 8 words",
        "target_length_sec": 34,
        "reason": "Aspirational animated comedy twists score strong replay rates.",
        "fact_context": "An original animal character turns an awkward setback into a clever comeback.",
    },
    {
        "genre": "Talking Object Moral Parable",
        "visual_style": "3D stylized talking everyday object hero with big expressive eyes in dramatic outdoor adventure",
        "tone": "Warm, suspenseful, heartfelt",
        "pacing": "Cliffhanger start with 4-5s story beats",
        "hashtag_pattern": "#Shorts #Reels #3DStory #MoralStory",
        "topic": "Why Small Acts of Kindness Return When You Need Them Most",
        "hook_style": "Cliffhanger rescue hook",
        "target_length_sec": 35,
        "reason": "Talking object moral cliffhangers perform strongly with broad audiences.",
        "fact_context": "An original tiny hero chooses kindness over greed during a sudden test.",
    },
    {
        "genre": "Futuristic AI & Space Discovery",
        "visual_style": "Cinematic sci-fi digital explorer inside glowing neon observatory and deep cosmos",
        "tone": "Curious, energetic, awe-inspiring",
        "pacing": "Rapid 3s fact escalation with bold numbers",
        "hashtag_pattern": "#Shorts #Reels #FutureTech #ScienceFacts",
        "topic": "3 Real Tech Breakthroughs That Sound Like Science Fiction",
        "hook_style": "Shocking number curiosity gap",
        "target_length_sec": 33,
        "reason": "High-curiosity future tech Shorts trigger high saves and shares.",
        "fact_context": "Real advances in robotics, quantum chips, and space telescopes explained simply.",
    },
    {
        "genre": "Dark Mystery & Untold History",
        "visual_style": "Moody cinematic ancient library and glowing artifact discovery, dramatic chiaroscuro lighting",
        "tone": "Intriguing, dramatic storytelling",
        "pacing": "Suspenseful 4s reveals leading to final answer",
        "hashtag_pattern": "#Shorts #Reels #Mystery #UntoldHistory",
        "topic": "The Strange Real Mystery Scientists Still Debate Today",
        "hook_style": "Wait-for-the-answer mystery question",
        "target_length_sec": 36,
        "reason": "Mystery-loop scripts encourage viewers to watch through the ending.",
        "fact_context": "An intriguing historical anomaly presented as an original mini-narrative.",
    },
]


def _clean(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))).strip()


def _fetch_youtube_viral_patterns() -> list[dict[str, str]]:
    """Scan live YouTube Shorts/trending patterns (genre, pacing, view counts — never creator words)."""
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
        resp = yt.videos().list(part="snippet,statistics", chart="mostPopular", regionCode="IN", maxResults=8).execute()
        for item in resp.get("items", []):
            sn = item.get("snippet", {})
            st = item.get("statistics", {})
            out.append(
                {
                    "title": _clean(sn.get("title", "")),
                    "views": str(st.get("viewCount", "0")),
                    "source": "YouTubeMostPopular",
                }
            )
    except Exception:
        pass
    return out


def _fetch_rss(niche: str) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    urls = [
        ("GoogleNewsRSS", f"https://news.google.com/rss/search?q={quote_plus(niche + ' viral shorts')}&hl=en-IN&gl=IN&ceid=IN:en"),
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


def _fetch_reddit_public() -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for sub in ("animation", "science", "technology"):
        try:
            r = requests.get(
                f"https://www.reddit.com/r/{sub}/hot.json?limit=4",
                headers={"User-Agent": "automation-office/1.0"},
                timeout=(4, 5),
            )
            if r.status_code != 200:
                break
            for post in (r.json().get("data") or {}).get("children", []):
                d = post.get("data", {})
                if d.get("title"):
                    items.append({"title": _clean(d["title"]), "views": str(d.get("score", 0)), "source": f"Reddit:{sub}"})
        except Exception:
            break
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
    update_agent_state("trend_researcher", "working", "Scanning today's live viral genres", "Analyzing free trend sources...")

    messages = read_board_messages("trend_researcher", days=7)
    playbook = read_playbook()
    perf = load_performance()
    feedback_notes = [m["text"] for m in messages[-5:]]
    content_mix = str(cfg.get("content_mix", "dynamic"))

    with ThreadPoolExecutor(max_workers=4) as pool:
        f_yt = pool.submit(_fetch_youtube_viral_patterns)
        f_rss = pool.submit(_fetch_rss, cfg["niche"])
        f_red = pool.submit(_fetch_reddit_public)
        f_py = pool.submit(_fetch_pytrends)
        raw_candidates = f_yt.result() + f_rss.result() + f_red.result() + f_py.result()

    topics_out: list[dict] = []
    provider = "dynamic-genre-engine"
    genres_logged: list[str] = []

    if raw_candidates:
        sys_prompt = (
            "You are a Viral Shorts & Reels Trend Researcher. Scan today's live trends and identify which AI-generated "
            "content genres/formats are viral RIGHT NOW (visual style, tone, pacing, hashtag pattern, view momentum). "
            "NEVER copy any creator's character name, design, catchphrase, or storyline—extract ONLY abstract genre patterns. "
            "Decide today's dynamic allocation across the 4 slots (1 dominant viral genre OR spread across 2-3 genres). "
            "Return valid JSON: {\"genres_found\": [str], \"topics\": [{\"genre\": str, \"visual_style\": str, \"tone\": str, "
            "\"pacing\": str, \"hashtag_pattern\": str, \"topic\": str, \"hook_style\": str, \"target_length_sec\": int, "
            "\"reason\": str, \"fact_context\": str}]}."
        )
        user_prompt = (
            f"Niche: {cfg['niche']}\nLanguage: {cfg['language']}\nContent mix mode: {content_mix}\n"
            f"Playbook:\n{playbook[:600]}\nBoard feedback: {feedback_notes}\n"
            f"Past channel top performers: {perf.get('videos', [])[-5:]}\n"
            f"Live trend signals today:\n{raw_candidates[:14]}\n"
            f"Assign {count} fresh, completely original video briefs for today."
        )
        parsed, llm_used = call_free_llm(sys_prompt, user_prompt)
        if parsed and isinstance(parsed.get("topics"), list) and len(parsed["topics"]) >= count:
            topics_out = parsed["topics"][:count]
            genres_logged = list(parsed.get("genres_found") or [])
            provider = llm_used

    if len(topics_out) < count:
        # Rotate starting genre by day-of-year so daily mix shifts dynamically even offline
        day_offset = int(time.strftime("%j")) % len(DYNAMIC_GENRE_POOL)
        rotated = DYNAMIC_GENRE_POOL[day_offset:] + DYNAMIC_GENRE_POOL[:day_offset]
        topics_out = rotated[:count]
        genres_logged = [t["genre"] for t in topics_out]

    brief = {
        "date": today_ist(),
        "niche": cfg["niche"],
        "content_mix": content_mix,
        "genres_found": genres_logged or [t.get("genre", "Dynamic") for t in topics_out],
        "provider": provider,
        "acted_on_feedback": bool(feedback_notes),
        "topics": topics_out[:count],
    }
    write_json(TREND_BRIEF_FILE, brief)

    genre_summary = ", ".join(dict.fromkeys(t.get("genre", "Short") for t in topics_out))
    post_board_message(
        "trend_researcher",
        "script_writer",
        "info",
        f"Today's dynamic genres ({provider}): {genre_summary}. Invent wholly original characters, names & storylines for each slot.",
    )
    update_agent_state(
        "trend_researcher",
        "done",
        f"Planned {len(topics_out)} dynamic format slots",
        f"Genres: {genre_summary} ({provider}).",
        time_taken_sec=time.perf_counter() - start,
    )
    return brief
