"""Employee 1: Trend Researcher — focused India viral topic discovery + Unicode deduplication + story gate."""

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

STOPWORDS = {
    "the", "and", "for", "that", "with", "this", "from", "are", "was", "were", "have", "has",
    "into", "about", "what", "when", "why", "how", "who", "you", "your", "can", "will", "not",
    "aap", "aapke", "aapka", "hai", "hain", "aur", "mein", "par", "se", "ko", "ka", "ke", "ki",
    "kya", "kyun", "kaise", "yeh", "woh", "bhi", "toh", "hoga", "hogi", "shorts", "reels",
    "का", "के", "की", "में", "है", "हैं", "और", "को", "से", "पर", "यह", "वह", "क्या", "क्यों", "कैसे", "आपके",
}

# Focused sub-pillars within one cohesive AI / Future Tech & Mind-Blowing Facts channel identity
FOCUSED_PILLAR_POOL = [
    {
        "genre": "Everyday AI Life Hacks & Tools",
        "visual_mode": "ai_art",
        "category_key": "tech",
        "visual_style": "Vibrant futuristic Indian tech creator desk, glowing holographic phone screen, moody cyan & gold rim light, 9:16",
        "tone": "Fast, practical, exciting",
        "pacing": "8 tight 3s cuts with real-life demo payoff",
        "hashtag_pattern": "#Shorts #AITools #HindiTech #FutureTech #TechHacks",
        "topic": "3 Free AI Smartphone Tricks Jo Roz Ka 2 Ghante Kaam 5 Minute Mein Karengi",
        "hook_style": "Instant time-saver promise under 8 words",
        "target_length_sec": 32,
        "reason": "Actionable AI tricks drive high saves, shares, and repeat viewers.",
        "fact_context": "Voice-to-notes, instant photo cleanup, and smart PDF summary tools save real daily time.",
    },
    {
        "genre": "Future AI Scenarios",
        "visual_mode": "ai_art",
        "category_key": "tech",
        "visual_style": "Cinematic sci-fi dramatic close-up, glowing neural hologram, intense high-contrast neon shadows, 9:16",
        "tone": "Suspenseful, thought-provoking storytelling",
        "pacing": "Immediate conflict hook + escalating twists every 3.5s",
        "hashtag_pattern": "#Shorts #AI #FutureAI #HindiFacts #TechStory",
        "topic": "Agar AI Aapki Voice 3 Second Mein Copy Kar Le Toh Real Scam Kaise Pakdoge?",
        "hook_style": "Personal threat curiosity hook",
        "target_length_sec": 34,
        "reason": "Relatable AI scam/risk scenarios hold high completion and comment debates.",
        "fact_context": "3-second voice cloning scams fool families on phone calls; a secret family safety word stops them.",
    },
    {
        "genre": "Hidden Tech & Science Truths",
        "visual_mode": "ai_art",
        "category_key": "education",
        "visual_style": "Ultra-detailed futuristic laboratory & glowing microchip macro shot, dramatic warm amber light, 9:16",
        "tone": "Curious, awe-inspiring, fast reveal",
        "pacing": "Rapid 3s escalation leading to unexpected twist",
        "hashtag_pattern": "#Shorts #ScienceFacts #TechSecrets #HindiFacts #MindBlown",
        "topic": "Aapke Phone Ka Camera Band Hone Par Bhi Yeh Sensor Kya Track Karta Hai?",
        "hook_style": "Counter-intuitive everyday mystery hook",
        "target_length_sec": 31,
        "reason": "Hidden smartphone hardware truths spark instant curiosity and shares.",
        "fact_context": "Accelerometer and ambient light sensors work silently in the background; permissions show how to lock them down.",
    },
    {
        "genre": "Tech & Digital Psychology",
        "visual_mode": "ai_art",
        "category_key": "education",
        "visual_style": "Stylized dark neon smartphone glow reflecting on stunned person face at night, cinematic, 9:16",
        "tone": "Sharp, eye-opening, relatable",
        "pacing": "Punchy pattern-interrupt opener + 3 fast rules",
        "hashtag_pattern": "#Shorts #Psychology #DigitalMindset #HindiTech #Algorithm",
        "topic": "Shopping Apps Raat 11 Baje Fake Countdown Kyun Dikhati Hain?",
        "hook_style": "Exposed dark-pattern hook",
        "target_length_sec": 30,
        "reason": "Everyday dark-pattern breakdowns earn strong saves and comments.",
        "fact_context": "Fake urgency timers trigger FOMO dopamine so buyers skip checking real prices; waiting 10 minutes breaks the trap.",
    },
]


def _clean(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))).strip()


def _tokenize_unicode(text: str) -> set[str]:
    """Extract both Latin and Devanagari tokens so Hindi titles are properly deduplicated."""
    tokens = re.findall(r"[A-Za-z0-9\u0900-\u097F]+", str(text or "").lower())
    return {t for t in tokens if len(t) >= 2 and t not in STOPWORDS}


def _is_similar_topic(candidate: str, avoid_list: list[str] | set[str]) -> bool:
    cand_words = _tokenize_unicode(candidate)
    if not cand_words:
        return False
    for prev in avoid_list:
        prev_words = _tokenize_unicode(str(prev))
        if not prev_words:
            continue
        overlap = len(cand_words & prev_words) / max(1, min(len(cand_words), len(prev_words)))
        if overlap >= 0.50:
            return True
    return False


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
            re.sub(r"#\S+", "", str(it["snippet"].get("title", ""))).strip()
            for it in pl.get("items", [])
            if it.get("snippet", {}).get("title")
        ]
    except Exception:
        return []


def _recent_used_topics(brain: dict | None = None) -> list[str]:
    perf = load_performance()
    sched = read_json(SCHEDULE_FILE, {})
    seen = [str(v.get("topic", "")) for v in perf.get("videos", [])[-40:]]
    seen += [str(v.get("title", "")) for v in perf.get("videos", [])[-25:]]
    seen += [str(s.get("topic", "")) for s in sched.get("slots", [])]
    seen += _fetch_recent_yt_channel_titles()
    if brain:
        seen += list(brain.get("rejected_topics") or [])
        seen += list((brain.get("central") or {}).get("avoid_patterns") or [])
    return [t for t in dict.fromkeys(seen) if t]


def _score_monetization_fit(topic_obj: dict) -> int:
    score = 74
    txt = f"{topic_obj.get('topic', '')} {topic_obj.get('reason', '')} {topic_obj.get('genre', '')}".lower()
    for kw in ("ai", "trick", "secret", "scam", "phone", "future", "kyun", "kaise", "agar", "3 ", "truth"):
        if kw in txt:
            score += 4
    return min(98, score)


def _fetch_google_trends_india() -> list[dict[str, str]]:
    """Fetch 100% free live Google Trends India daily RSS signals."""
    items: list[dict[str, str]] = []
    try:
        r = requests.get(
            "https://trends.google.com/trending/rss?geo=IN",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=(4, 6),
        )
        if r.status_code != 200:
            return items
        root = ET.fromstring(r.text)
        for elem in root.findall(".//item")[:10]:
            title = _clean(elem.findtext("title") or "")
            if title:
                items.append({"title": title, "context": f"Trending in India today: {title}", "source": "GoogleTrendsIndia"})
    except Exception:
        pass
    return items


def _fetch_youtube_viral_patterns() -> list[dict[str, str]]:
    """Low-quota YouTube India MostPopular check (1 quota unit instead of costly 200-unit search loops)."""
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
        resp = yt.videos().list(part="snippet,statistics", chart="mostPopular", regionCode="IN", videoCategoryId="28", maxResults=8).execute()
        for item in resp.get("items", []):
            sn = item.get("snippet", {})
            st = item.get("statistics", {})
            out.append({"title": _clean(sn.get("title", "")), "views": str(st.get("viewCount", "0")), "source": "YouTubeTechIN"})

        # India trending Shorts: recent, most-viewed Hindi shorts (adds ~200 quota units per run)
        try:
            from datetime import datetime, timedelta, timezone
            since = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
            for q in ("viral shorts hindi", "trending shorts india"):
                sr = yt.search().list(
                    part="snippet", q=q, type="video", videoDuration="short", order="viewCount",
                    regionCode="IN", relevanceLanguage="hi", publishedAfter=since, maxResults=8,
                ).execute()
                ids = [i["id"]["videoId"] for i in sr.get("items", []) if i.get("id", {}).get("videoId")]
                if not ids:
                    continue
                vr = yt.videos().list(part="snippet,statistics", id=",".join(ids)).execute()
                for item in vr.get("items", []):
                    sn = item.get("snippet", {})
                    st = item.get("statistics", {})
                    out.append({"title": _clean(sn.get("title", "")), "views": str(st.get("viewCount", "0")), "source": "YouTubeIndiaTrendingShorts"})
        except Exception:
            pass
    except Exception:
        pass
    return out


def _fetch_rss(niche: str) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    urls = [
        ("GoogleNewsHindiTech", "https://news.google.com/rss/search?q=AI+technology+smartphone+india&hl=hi&gl=IN&ceid=IN:hi"),
        ("GoogleNewsNiche", f"https://news.google.com/rss/search?q={quote_plus(niche)}&hl=en-IN&gl=IN&ceid=IN:en"),
        ("IndiaTechDiscovery", "https://news.google.com/rss/search?q=AI+tools+cyber+scam+future+tech+India&hl=en-IN&gl=IN&ceid=IN:en"),
    ]
    for src, url in urls:
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=(4, 6))
            if r.status_code != 200:
                continue
            root = ET.fromstring(r.text)
            for elem in root.findall(".//item")[:6]:
                title = _clean(elem.findtext("title") or "").split(" - ")[0].strip()
                desc = _clean(elem.findtext("description") or "")
                if title and len(title) > 16:
                    items.append({"title": title, "context": desc[:200] or title, "source": src})
        except Exception:
            continue
    return items


def _fetch_hackernews_tech() -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    try:
        top_ids = requests.get("https://hacker-news.firebaseio.com/v0/topstories.json", timeout=(4, 5)).json()[:8]
        for tid in top_ids[:5]:
            item = requests.get(f"https://hacker-news.firebaseio.com/v0/item/{tid}.json", timeout=(3, 4)).json() or {}
            title = _clean(item.get("title", ""))
            if len(title) > 20:
                items.append({"title": title[:85], "context": f"High-engagement tech story ({item.get('score', 0)} pts): {title}", "source": "HackerNews"})
    except Exception:
        pass
    return items


def run_trend_research(cfg: dict, count: int = 4) -> dict:
    start = time.perf_counter()
    update_agent_state("trend_researcher", "working", "Scanning focused India trends", "Collecting Google Trends India, YT & Tech signals...")

    messages = read_board_messages("trend_researcher", days=7)
    playbook = read_playbook()
    perf = load_performance()
    brain = get_agent_brain("trend_researcher")
    central = brain.get("central", {})
    avoid_topics = _recent_used_topics(brain)
    feedback_notes = [m["text"] for m in messages[-4:]]
    content_mix = str(cfg.get("content_mix", "focused"))

    with ThreadPoolExecutor(max_workers=4) as pool:
        f_gt = pool.submit(_fetch_google_trends_india)
        f_yt = pool.submit(_fetch_youtube_viral_patterns)
        f_rss = pool.submit(_fetch_rss, cfg["niche"])
        f_hn = pool.submit(_fetch_hackernews_tech)
        raw_candidates = f_gt.result() + f_yt.result() + f_rss.result() + f_hn.result()

    topics_out: list[dict] = []
    provider = "focused-pillar-engine"
    genres_logged: list[str] = []

    sys_prompt = (
        "You are a Viral Indian YouTube Shorts Trend Strategist. Keep ALL 4 topics strictly inside ONE cohesive channel niche "
        "(never mix unrelated genres like random luxury animals with ocean facts). "
        "Instead, create 4 distinct sub-angles within the user's Niche: "
        "(1) Practical AI Life Hack/Tool, (2) Relatable 'What If'/Scam/Risk Future AI Story, "
        "(3) Mind-Blowing Hidden Tech/Science Fact, (4) Digital/AI Psychology Trick. "
        "REJECT vague abstract concepts unless anchored in concrete everyday human stakes and clear visuals. "
        "Write topic titles in crisp Hinglish/Hindi if Language is Hindi. NEVER repeat avoid_topics. "
        "Return ONLY valid JSON: {\"genres_found\": [str], \"topics\": [{\"genre\": str, \"visual_mode\": \"ai_art\"|\"stock_mix\", "
        "\"category_key\": \"tech\"|\"education\"|\"entertainment\", \"visual_style\": str, \"tone\": str, "
        "\"pacing\": str, \"hashtag_pattern\": str, \"topic\": str, \"hook_style\": str, \"target_length_sec\": int, "
        "\"reason\": str, \"fact_context\": str}]}."
    )
    compact_signals = [
        {"title": rc.get("title", "")[:75], "source": rc.get("source", "")}
        for rc in raw_candidates[:12]
    ]
    user_prompt = (
        f"Niche: {cfg['niche']}\nLanguage: {cfg['language']}\nMode: {content_mix}\n"
        f"Winning Genres: {central.get('winning_genres', [])}\n"
        f"Winning Hooks: {central.get('winning_hooks', [])}\n"
        f"Playbook:\n{playbook[:450]}\nBoard feedback: {feedback_notes}\n"
        f"Avoid repeating ANY of: {avoid_topics[:18]}\n"
        f"Recent channel stats: {[{'title': v.get('title','')[:45], 'views': v.get('yt_views',0)} for v in perf.get('videos', [])[-5:]]}\n"
        f"Live India/Tech signals today:\n{compact_signals}\n"
        f"Return {count} distinct, visualizable, high-retention topics inside this single niche."
    )
    avoid_l = {t.lower() for t in avoid_topics}

    def _topic_guardrail(data: dict) -> tuple[bool, str]:
        cand = data.get("topics")
        if not isinstance(cand, list) or len(cand) < count:
            return False, f"Need at least {count} distinct topic objects in 'topics'."
        fresh = [
            t for t in cand
            if isinstance(t, dict)
            and len(str(t.get("topic", "")).strip()) >= 14
            and len(str(t.get("fact_context", "")).strip()) >= 18
            and not _is_similar_topic(str(t.get("topic", "")), avoid_l)
        ]
        if len(fresh) < count:
            return False, "Topics repeated recent channel titles or lacked concrete fact_context."
        return True, "OK"

    agent = CrewAgent(
        agent_id="trend_researcher",
        role="India Viral Niche Trend Strategist",
        goal="Discover 4 non-repeating, concrete, visualizable topics inside the channel's focused niche.",
        backstory="Tracks Google Trends India and Tech signals while blocking vague or repetitive ideas.",
    )
    task = CrewTask(
        description=f"Generate {count} cohesive, high-curiosity topics for the focused channel niche.",
        expected_output="JSON with genres_found and topics list.",
        agent=agent,
        system_prompt=sys_prompt,
        user_payload=user_prompt,
        guardrail_fn=_topic_guardrail,
        max_retries=1,
        task_role="research",
    )
    parsed, llm_used, _ = CrewRunner([agent], [task]).run_task(task)
    if parsed and isinstance(parsed.get("topics"), list):
        fresh = [t for t in parsed["topics"] if not _is_similar_topic(str(t.get("topic", "")), avoid_l)]
        if len(fresh) >= count:
            topics_out = fresh[:count]
            genres_logged = list(parsed.get("genres_found") or [])
            provider = llm_used

    if len(topics_out) < count:
        day_offset = int(time.strftime("%j")) % len(FOCUSED_PILLAR_POOL)
        rotated = FOCUSED_PILLAR_POOL[day_offset:] + FOCUSED_PILLAR_POOL[:day_offset]
        for item in rotated:
            if len(topics_out) >= count:
                break
            if not _is_similar_topic(item["topic"], avoid_l):
                topics_out.append(dict(item))
                avoid_l.add(item["topic"].lower())
        for raw in raw_candidates:
            if len(topics_out) >= count:
                break
            t_clean = raw["title"][:85]
            if len(t_clean) < 18 or _is_similar_topic(t_clean, avoid_l):
                continue
            avoid_l.add(t_clean.lower())
            topics_out.append(
                {
                    "genre": "Hidden Tech & Science Truths",
                    "visual_mode": "ai_art",
                    "category_key": "tech",
                    "visual_style": f"Cinematic 9:16 futuristic illustration of {t_clean[:40]}, dramatic lighting",
                    "tone": "Curious, sharp, engaging",
                    "pacing": "8 fast 3s cuts",
                    "hashtag_pattern": "#Shorts #TechFacts #AI #HindiTech #India",
                    "topic": t_clean,
                    "hook_style": "Curiosity opener under 8 words",
                    "target_length_sec": 32,
                    "reason": f"Live signal from {raw['source']}",
                    "fact_context": raw.get("context", t_clean)[:240],
                }
            )
        while len(topics_out) < count:
            topics_out.append(dict(rotated[len(topics_out) % len(rotated)]))
        genres_logged = [t.get("genre", "FocusedTech") for t in topics_out]

    source_counts: dict[str, int] = {}
    for rc in raw_candidates:
        s_name = str(rc.get("source", "Other"))
        source_counts[s_name] = source_counts.get(s_name, 0) + 1

    rejected_dups = [rc["title"][:80] for rc in raw_candidates if _is_similar_topic(rc.get("title", ""), avoid_l)][:12]

    brief = {
        "date": today_ist(),
        "niche": cfg["niche"],
        "content_mix": content_mix,
        "genres_found": genres_logged or [t.get("genre", "FocusedTech") for t in topics_out],
        "provider": provider,
        "acted_on_feedback": bool(feedback_notes),
        "research_telemetry": {
            "total_signals_scanned": len(raw_candidates),
            "sources_breakdown": source_counts,
            "rejected_duplicates": rejected_dups,
            "winning_genres": central.get("winning_genres", []),
            "probation_genres": central.get("probation_genres", []),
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
        record_brain_decision("trend_researcher", "approved", t.get("topic", ""), f"Pillar={t.get('genre')} ({provider})", sc)

    genre_summary = ", ".join(dict.fromkeys(t.get("genre", "Short") for t in topics_out))
    post_board_message(
        "trend_researcher",
        "script_writer",
        "info",
        f"{len(topics_out)} focused topics ready ({provider}): {[t['topic'][:35] for t in topics_out]}.",
    )
    update_agent_state(
        "trend_researcher",
        "done",
        f"Found {len(topics_out)} focused topics",
        f"Pillars: {genre_summary} ({provider}).",
        time_taken_sec=time.perf_counter() - start,
    )
    return brief
