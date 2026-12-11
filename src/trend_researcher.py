"""Employee 1: Trend Researcher — dynamically discovers fresh, non-repeating viral AI formats each day."""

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

from .crew_orchestrator import CrewAgent, CrewRunner, CrewTask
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

TREND_BRIEF_FILE = DATA_DIR / "trend_brief.json"

DYNAMIC_GENRE_POOL = [
    {
        "genre": "3D Animated Animal Comedy",
        "visual_style": "3D Pixar-style animated animal character in modern luxury villa and sports car, expressive face, vibrant lighting",
        "tone": "Witty, confident, aspirational comedy",
        "pacing": "Fast 3-4s visual cuts with punchy twist ending",
        "hashtag_pattern": "#Shorts #Reels #3DAnimation #ComedyStory",
        "topic": "When the Underdog Outsmarts the Arrogant Rich Rival",
        "hook_style": "Status-reversal opener under 8 words",
        "target_length_sec": 34,
        "reason": "Animated animal comedy twists earn strong replay rates.",
        "fact_context": "A clever underdog turns a public insult into an unforgettable comeback.",
    },
    {
        "genre": "Talking Object Moral Parable",
        "visual_style": "3D stylized cute talking object character with big expressive eyes on a dramatic cliffside adventure",
        "tone": "Warm, suspenseful, heartfelt",
        "pacing": "Cliffhanger start with 4-5s story beats",
        "hashtag_pattern": "#Shorts #Reels #3DStory #MoralStory",
        "topic": "The Tiny Kindness That Saved Everything at the Last Second",
        "hook_style": "Cliffhanger rescue hook",
        "target_length_sec": 35,
        "reason": "Talking object cliffhanger rescues hold retention till the final twist.",
        "fact_context": "A humble small character picks honesty over gold when danger strikes.",
    },
    {
        "genre": "Futuristic AI & Space Discovery",
        "visual_style": "Cinematic neon space observatory, glowing hologram planets, futuristic robotics lab",
        "tone": "Curious, energetic, awe-inspiring",
        "pacing": "Rapid 3s fact escalation with bold numbers",
        "hashtag_pattern": "#Shorts #Reels #FutureTech #SpaceFacts",
        "topic": "3 Real Space Discoveries That Sound Like Science Fiction",
        "hook_style": "Shocking number curiosity gap",
        "target_length_sec": 33,
        "reason": "Mind-bending space facts earn high shares and saves.",
        "fact_context": "Diamond planets, rogue worlds without stars, and giant cosmic structures.",
    },
    {
        "genre": "Dark Mystery & Untold History",
        "visual_style": "Moody ancient stone library, glowing golden artifact, dramatic torchlight shadows",
        "tone": "Intriguing, dramatic storytelling",
        "pacing": "Suspenseful 4s reveals leading to final answer",
        "hashtag_pattern": "#Shorts #Reels #Mystery #HistoryShorts",
        "topic": "The Unexplained Ancient Mechanism Found Under the Ocean",
        "hook_style": "Wait-for-the-answer mystery question",
        "target_length_sec": 36,
        "reason": "Mystery-loop scripts drive full watch completion.",
        "fact_context": "The 2000-year-old Antikythera bronze gear computer stunned modern engineers.",
    },
    {
        "genre": "Deep Ocean & Wildlife Secrets",
        "visual_style": "Glowing bioluminescent deep ocean creatures in dark abyssal blue water, BBC documentary style",
        "tone": "Awe-inspiring, fast-paced discovery",
        "pacing": "3-4s visual wonder cuts",
        "hashtag_pattern": "#Shorts #Reels #Ocean #Wildlife",
        "topic": "Why Creatures 3000 Meters Underwater Glow Like Neon Lights",
        "hook_style": "Visual mystery question",
        "target_length_sec": 33,
        "reason": "Bioluminescent wildlife Shorts attract global viewers across YT and IG.",
        "fact_context": "Deep-sea creatures create chemical light to hunt, camouflage, and communicate.",
    },
    {
        "genre": "Smart Psychology & Daily Mindset",
        "visual_style": "Cinematic modern city skyline at dusk, dramatic silhouette thinking, warm golden rim light",
        "tone": "Sharp, relatable, confident",
        "pacing": "3 punchy psychological rules in 32s",
        "hashtag_pattern": "#Shorts #Reels #Mindset #Psychology",
        "topic": "Why Staying Quiet in an Argument Gives You Instant Power",
        "hook_style": "Counter-intuitive psychology hook",
        "target_length_sec": 32,
        "reason": "Actionable psychology tricks generate high comment debates and saves.",
        "fact_context": "Calm silence forces impulsive speakers to reveal their real intent.",
    },
]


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
        ch = yt.channels().list(part="contentDetails", mine=True).execute()
        items = ch.get("items") or []
        if not items:
            return []
        uploads_pl = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        pl = yt.playlistItems().list(part="snippet", playlistId=uploads_pl, maxResults=25).execute()
        return [
            re.sub(r"#\w+", "", str(it["snippet"].get("title", ""))).strip()
            for it in pl.get("items", [])
            if it.get("snippet", {}).get("title")
        ]
    except Exception:
        return []


def _is_similar_topic(candidate: str, avoid_list: list[str] | set[str]) -> bool:
    cand_words = {w for w in re.findall(r"[a-z0-9]+", candidate.lower()) if len(w) > 2}
    if not cand_words:
        return False
    for prev in avoid_list:
        prev_words = {w for w in re.findall(r"[a-z0-9]+", str(prev).lower()) if len(w) > 2}
        if not prev_words:
            continue
        overlap = len(cand_words & prev_words) / max(1, min(len(cand_words), len(prev_words)))
        if overlap >= 0.55:
            return True
    return False


def _recent_used_topics(brain: dict | None = None) -> list[str]:
    perf = load_performance()
    sched = read_json(SCHEDULE_FILE, {})
    seen = [str(v.get("topic", "")) for v in perf.get("videos", [])[-40:]]
    seen += [str(s.get("topic", "")) for s in sched.get("slots", [])]
    seen += _fetch_recent_yt_channel_titles()
    if brain:
        seen += list(brain.get("rejected_topics") or [])
    return [t for t in dict.fromkeys(seen) if t]


def _score_monetization_fit(topic_obj: dict) -> int:
    score = 70
    txt = f"{topic_obj.get('topic', '')} {topic_obj.get('reason', '')} {topic_obj.get('genre', '')}".lower()
    for kw in ("why", "3 ", "secret", "mindset", "ai", "space", "outsmart", "discovered", "truth", "never"):
        if kw in txt:
            score += 5
    return min(98, score)


def _fetch_youtube_viral_patterns() -> list[dict[str, str]]:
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
        resp = yt.videos().list(part="snippet,statistics", chart="mostPopular", regionCode="IN", maxResults=10).execute()
        for item in resp.get("items", []):
            sn = item.get("snippet", {})
            st = item.get("statistics", {})
            out.append({"title": _clean(sn.get("title", "")), "views": str(st.get("viewCount", "0")), "source": "YouTubeMostPopular"})
    except Exception:
        pass
    return out


def _fetch_rss(niche: str) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    urls = [
        ("GoogleNewsNiche", f"https://news.google.com/rss/search?q={quote_plus(niche + ' discovery')}&hl=en-IN&gl=IN&ceid=IN:en"),
        ("ScienceNewsRSS", "https://news.google.com/rss/search?q=amazing+science+space+AI+breakthrough&hl=en-IN&gl=IN&ceid=IN:en"),
        ("IndiaTechViral", "https://news.google.com/rss/search?q=India+technology+mystery+viral+fact&hl=en-IN&gl=IN&ceid=IN:en"),
        ("PsychologyStudy", "https://news.google.com/rss/search?q=human+psychology+behavior+surprising+study&hl=en-IN&gl=IN&ceid=IN:en"),
    ]
    for src, url in urls:
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=(4, 6))
            if r.status_code != 200:
                continue
            root = ET.fromstring(r.text)
            for elem in root.findall(".//item")[:7]:
                title = _clean(elem.findtext("title") or "").split(" - ")[0].strip()
                desc = _clean(elem.findtext("description") or "")
                if title:
                    items.append({"title": title, "context": desc or title, "source": src})
        except Exception:
            continue
    return items


def _fetch_wikipedia_and_hackernews() -> list[dict[str, str]]:
    """Fetch 100% free live knowledge & tech breakthroughs from Wikipedia Featured/MostRead & HackerNews."""
    items: list[dict[str, str]] = []
    try:
        from datetime import datetime, timezone
        now_utc = datetime.now(timezone.utc)
        url = f"https://en.wikipedia.org/api/rest_v1/feed/featured/{now_utc:%Y/%m/%d}"
        r = requests.get(url, headers={"User-Agent": "ai-shorts-office/1.0"}, timeout=(4, 6))
        if r.status_code == 200:
            data = r.json()
            for art in (data.get("mostread") or {}).get("articles", [])[:6]:
                title = _clean(art.get("normalizedtitle") or art.get("title", ""))
                extract = _clean(art.get("extract") or "")
                if title and "Main Page" not in title and len(extract) > 40:
                    items.append({"title": f"Why Everyone Is Searching {title} Right Now", "context": extract[:260], "source": "WikipediaMostRead"})
            for dyk in data.get("onthisday", [])[:4]:
                txt = _clean(dyk.get("text") or "")
                yr = dyk.get("year", "")
                if len(txt) > 30:
                    items.append({"title": f"Unbelievable Event From {yr}: {txt[:58]}", "context": txt[:260], "source": "WikipediaHistory"})
    except Exception:
        pass

    try:
        top_ids = requests.get("https://hacker-news.firebaseio.com/v0/topstories.json", timeout=(4, 5)).json()[:8]
        for tid in top_ids[:5]:
            item = requests.get(f"https://hacker-news.firebaseio.com/v0/item/{tid}.json", timeout=(3, 4)).json() or {}
            title = _clean(item.get("title", ""))
            if len(title) > 22:
                items.append({"title": title[:85], "context": f"Trending tech discussion ({item.get('score', 0)} upvotes): {title}", "source": "HackerNews"})
    except Exception:
        pass
    return items


def _fetch_reddit_public() -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for sub in ("todayilearned", "Damnthatsinteresting", "technology", "science"):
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


def run_trend_research(cfg: dict, count: int = 4) -> dict:
    start = time.perf_counter()
    update_agent_state("trend_researcher", "working", "Scanning fresh viral genres", "Searching live trends & avoiding repeats...")

    messages = read_board_messages("trend_researcher", days=7)
    playbook = read_playbook()
    perf = load_performance()
    brain = get_agent_brain("trend_researcher")
    avoid_topics = _recent_used_topics(brain)
    feedback_notes = [m["text"] for m in messages[-5:]]
    content_mix = str(cfg.get("content_mix", "dynamic"))

    with ThreadPoolExecutor(max_workers=4) as pool:
        f_yt = pool.submit(_fetch_youtube_viral_patterns)
        f_rss = pool.submit(_fetch_rss, cfg["niche"])
        f_wiki = pool.submit(_fetch_wikipedia_and_hackernews)
        f_red = pool.submit(_fetch_reddit_public)
        raw_candidates = f_yt.result() + f_rss.result() + f_wiki.result() + f_red.result()

    topics_out: list[dict] = []
    provider = "dynamic-genre-engine"
    genres_logged: list[str] = []

    sys_prompt = (
        "You are a Viral Shorts & Reels Trend Researcher. Scan today's live trends and create 4 COMPLETELY DIFFERENT, "
        "non-repeating video concepts across trending AI formats/genres. NEVER repeat any topic from avoid_topics. "
        "NEVER copy any existing creator's character name, catchphrase, or storyline—extract ONLY abstract genre patterns. "
        "Return valid JSON: {\"genres_found\": [str], \"topics\": [{\"genre\": str, \"visual_style\": str, \"tone\": str, "
        "\"pacing\": str, \"hashtag_pattern\": str, \"topic\": str, \"hook_style\": str, \"target_length_sec\": int, "
        "\"reason\": str, \"fact_context\": str}]}."
    )
    user_prompt = (
        f"Niche: {cfg['niche']}\nLanguage: {cfg['language']}\nContent mix: {content_mix}\n"
        f"Central Mission: {brain.get('central', {}).get('mission', '')}\n"
        f"Monetization High-RPM Themes: {brain.get('central', {}).get('high_rpm_themes', [])}\n"
        f"Agent Guardrails: {brain.get('agent', {}).get('guardrails', [])}\n"
        f"Playbook:\n{playbook[:600]}\nBoard feedback: {feedback_notes}\n"
        f"Avoid repeating ANY of these recent/rejected topics: {avoid_topics}\n"
        f"Past channel stats: {perf.get('videos', [])[-5:]}\n"
        f"Live trend signals today:\n{raw_candidates[:14]}\n"
        f"Return {count} distinct, original high-retention monetization-friendly topics."
    )
    avoid_l = {t.lower() for t in avoid_topics}

    def _topic_guardrail(data: dict) -> tuple[bool, str]:
        cand = data.get("topics")
        if not isinstance(cand, list) or len(cand) < count:
            return False, f"Need at least {count} distinct topic objects in 'topics'."
        fresh = [
            t for t in cand
            if isinstance(t, dict) and not _is_similar_topic(str(t.get("topic", "")), avoid_l)
        ]
        if len(fresh) < count:
            return False, "One or more topics repeated recently used/rejected/live-channel topics. Provide completely fresh concepts."
        return True, "OK"

    agent = CrewAgent(
        agent_id="trend_researcher",
        role="Viral Shorts & Reels Trend Researcher",
        goal="Discover 4 non-repeating high-RPM video topics across diverse formats.",
        backstory="Tracks live Google/YouTube/Reddit trends and enforces anti-repetition brain guardrails.",
    )
    task = CrewTask(
        description=f"Generate {count} distinct, original high-retention topics.",
        expected_output="JSON with genres_found and topics list.",
        agent=agent,
        system_prompt=sys_prompt,
        user_payload=user_prompt,
        guardrail_fn=_topic_guardrail,
        max_retries=1,
    )
    parsed, llm_used, _ = CrewRunner([agent], [task]).run_task(task)
    if parsed and isinstance(parsed.get("topics"), list):
        fresh = [t for t in parsed["topics"] if not _is_similar_topic(str(t.get("topic", "")), avoid_l)]
        if len(fresh) >= count:
            topics_out = fresh[:count]
            genres_logged = list(parsed.get("genres_found") or [])
            provider = llm_used

    if len(topics_out) < count:
        # Prefer fresh live scraped trends/news BEFORE static fallback pool so channel never repeats
        for raw in raw_candidates:
            if len(topics_out) >= count:
                break
            t_clean = raw["title"][:85]
            if len(t_clean) < 18 or _is_similar_topic(t_clean, avoid_l):
                continue
            avoid_l.add(t_clean.lower())
            topics_out.append(
                {
                    "genre": "Trending Fact & Discovery",
                    "visual_style": "Cinematic clean 9:16 scene illustrating " + t_clean[:40],
                    "tone": "Engaging, curious, energetic",
                    "pacing": "3-4s dynamic scene cuts",
                    "hashtag_pattern": "#Shorts #Trending #Facts #India",
                    "topic": t_clean,
                    "hook_style": "Curiosity opener under 8 words",
                    "target_length_sec": 34,
                    "reason": f"Fresh live trend from {raw['source']}",
                    "fact_context": raw.get("context", t_clean)[:260],
                }
            )
        day_offset = int(time.strftime("%j")) % len(DYNAMIC_GENRE_POOL)
        rotated = DYNAMIC_GENRE_POOL[day_offset:] + DYNAMIC_GENRE_POOL[:day_offset]
        for item in rotated:
            if len(topics_out) >= count:
                break
            if not _is_similar_topic(item["topic"], avoid_l):
                topics_out.append(item)
                avoid_l.add(item["topic"].lower())
        while len(topics_out) < count:
            topics_out.append(rotated[len(topics_out) % len(rotated)])
        genres_logged = [t.get("genre", "Dynamic") for t in topics_out]

    source_counts: dict[str, int] = {}
    for rc in raw_candidates:
        s_name = str(rc.get("source", "Other"))
        source_counts[s_name] = source_counts.get(s_name, 0) + 1

    rejected_dups = [rc["title"][:80] for rc in raw_candidates if _is_similar_topic(rc.get("title", ""), avoid_l)][:12]

    brief = {
        "date": today_ist(),
        "niche": cfg["niche"],
        "content_mix": content_mix,
        "genres_found": genres_logged or [t.get("genre", "Dynamic") for t in topics_out],
        "provider": provider,
        "acted_on_feedback": bool(feedback_notes),
        "research_telemetry": {
            "total_signals_scanned": len(raw_candidates),
            "sources_breakdown": source_counts,
            "rejected_duplicates": rejected_dups,
            "winning_genres": brain.get("central", {}).get("winning_genres", []),
            "probation_genres": brain.get("central", {}).get("probation_genres", []),
            "sample_signals": [
                {"title": rc.get("title", "")[:85], "source": rc.get("source", "")}
                for rc in raw_candidates[:12]
            ],
        },
        "topics": topics_out[:count],
    }
    write_json(TREND_BRIEF_FILE, brief)
    for t in brief["topics"]:
        sc = _score_monetization_fit(t)
        t["monetization_score"] = sc
        record_brain_decision("trend_researcher", "approved", t.get("topic", ""), f"Genre={t.get('genre')} ({provider})", sc)

    genre_summary = ", ".join(dict.fromkeys(t.get("genre", "Short") for t in topics_out))
    post_board_message(
        "trend_researcher",
        "script_writer",
        "info",
        f"4 distinct topics ready ({provider}): {[t['topic'][:35] for t in topics_out]}. Write unique script per slot!",
    )
    update_agent_state(
        "trend_researcher",
        "done",
        f"Found {len(topics_out)} distinct topics",
        f"Genres: {genre_summary} ({provider}).",
        time_taken_sec=time.perf_counter() - start,
    )
    return brief
