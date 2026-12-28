"""Focused-niche topic rules, evergreen fallback pool, and relevance guards (stdlib-only)."""

from __future__ import annotations

import re
from typing import Any

STOPWORDS = {
    "the", "and", "for", "that", "with", "this", "from", "are", "was", "were", "have", "has",
    "into", "about", "what", "when", "why", "how", "who", "you", "your", "can", "will", "not",
    "aap", "aapke", "aapka", "hai", "hain", "aur", "mein", "par", "se", "ko", "ka", "ke", "ki",
    "kya", "kyun", "kaise", "yeh", "woh", "bhi", "toh", "hoga", "hogi", "shorts", "reels",
    "का", "के", "की", "में", "है", "हैं", "और", "को", "से", "पर", "यह", "वह", "क्या", "क्यों", "कैसे", "आपके",
}

_NICHE_KEYWORDS = (
    r"ai", r"artificial intelligence", r"machine learning", r"llms?", r"chatgpt", r"gemini", r"openai", r"chatbots?",
    r"tech(?:nology)?", r"smartphones?", r"smartwatch(?:es)?", r"phones?", r"earbuds?", r"android", r"iphone", r"cameras?", r"batter(?:y|ies)",
    r"sensors?", r"microchips?", r"chips?", r"apps?", r"software", r"internet", r"wi-?fi", r"routers?",
    r"cyber", r"hacks?", r"digital", r"robot(?:s|ics)?", r"future", r"science", r"space", r"isro",
    r"nasa", r"gadgets?", r"laptops?", r"computers?", r"data", r"privacy", r"security", r"scams?",
    r"deepfake", r"algorithms?", r"screens?", r"oled", r"gps", r"satellites?", r"quantum", r"neural",
    r"cloud", r"psychology", r"brain", r"sleep", r"mobile", r"devices?", r"hardware", r"processors?",
    r"gpu", r"cpu", r"flashlight", r"notifications?", r"dopamine", r"whatsapp", r"voice", r"translation",
    r"pdfs?", r"documents?", r"scroll", r"feed", r"photos?", r"passwords?", r"otp", r"phishing",
)
NICHE_RELEVANCE_RE = re.compile(r"\b(?:" + "|".join(_NICHE_KEYWORDS) + r")\b", re.I)

# Obvious non-niche trends: sports, weather, entertainment, politics, finance, exams/lifestyle.
OFF_NICHE_RE = re.compile(
    r"\b(?:cricket|football|soccer|premier league|champions league|world cup|ipl|t20|odi|wicket|"
    r"match score|live score|match result|"
    r"temperature|weather|rainfall|snowfall|monsoon alert|cyclone|heatwave|cold wave|"
    r"bollywood|tollywood|kollywood|box office|web series|harry potter|where to watch|ott release|"
    r"season \d+|episode \d+|lyrics|"
    r"election|constituency|exit poll|bye-?election|minister|parliament|"
    r"stock market|sensex|nifty|share price|ipo|gold rate|petrol price|diesel price|"
    r"horoscope|rashifal|exam result|admit card|recipe|weight loss|diet plan)\b",
    re.I,
)


def tokenize_unicode(text: str) -> set[str]:
    """Extract Latin + Devanagari tokens so Hinglish/Hindi titles dedupe properly."""
    tokens = re.findall(r"[A-Za-z0-9\u0900-\u097F]+", str(text or "").lower())
    return {t for t in tokens if len(t) >= 2 and t not in STOPWORDS}


def is_similar_topic(candidate: str, avoid_list: list[str] | set[str]) -> bool:
    cand_words = tokenize_unicode(candidate)
    if not cand_words:
        return False
    for prev in avoid_list:
        prev_words = tokenize_unicode(str(prev))
        if not prev_words:
            continue
        overlap = len(cand_words & prev_words) / max(1, min(len(cand_words), len(prev_words)))
        if overlap >= 0.50:
            return True
    return False


def is_niche_relevant(text: str) -> bool:
    """True only when the signal is in-niche (AI/tech/science/phone/digital) and not off-niche."""
    low = re.sub(r"\s+", " ", str(text or "")).strip()
    if not low or OFF_NICHE_RE.search(low):
        return False
    return bool(NICHE_RELEVANCE_RE.search(low))


def is_valid_focused_topic(
    topic: str,
    fact_context: str,
    avoid_topics: list[str] | set[str] | None = None,
) -> bool:
    """Validate an LLM/fallback topic: concrete, fresh, in-niche (topic itself, not just genre)."""
    topic_txt = str(topic or "").strip()
    fact_txt = str(fact_context or "").strip()
    if len(topic_txt) < 14 or len(fact_txt) < 18:
        return False
    if avoid_topics and is_similar_topic(topic_txt, avoid_topics):
        return False
    if not is_niche_relevant(topic_txt):
        return False
    return is_niche_relevant(f"{topic_txt} {fact_txt}")


_PILLAR_DEFAULTS: dict[str, dict[str, Any]] = {
    "Everyday AI Life Hacks & Tools": {
        "visual_mode": "ai_art",
        "category_key": "tech",
        "visual_style": "Vibrant futuristic Indian tech creator desk, glowing holographic phone screen, moody cyan & gold rim light, 9:16",
        "tone": "Fast, practical, exciting",
        "pacing": "8 tight 3s cuts with real-life demo payoff",
        "hashtag_pattern": "#Shorts #AITools #HindiTech #FutureTech #TechHacks",
        "hook_style": "Instant time-saver promise under 8 words",
        "target_length_sec": 32,
        "reason": "Actionable AI tricks drive high saves, shares, and repeat viewers.",
    },
    "Future AI Scenarios": {
        "visual_mode": "ai_art",
        "category_key": "tech",
        "visual_style": "Cinematic sci-fi dramatic close-up, glowing neural hologram, intense high-contrast neon shadows, 9:16",
        "tone": "Suspenseful, thought-provoking storytelling",
        "pacing": "Immediate conflict hook + escalating twists every 3.5s",
        "hashtag_pattern": "#Shorts #AI #FutureAI #HindiFacts #TechStory",
        "hook_style": "Personal threat curiosity hook",
        "target_length_sec": 34,
        "reason": "Relatable AI scam/risk scenarios hold high completion and comment debates.",
    },
    "Hidden Tech & Science Truths": {
        "visual_mode": "ai_art",
        "category_key": "education",
        "visual_style": "Ultra-detailed futuristic laboratory & glowing microchip macro shot, dramatic warm amber light, 9:16",
        "tone": "Curious, awe-inspiring, fast reveal",
        "pacing": "Rapid 3s escalation leading to unexpected twist",
        "hashtag_pattern": "#Shorts #ScienceFacts #TechSecrets #HindiFacts #MindBlown",
        "hook_style": "Counter-intuitive everyday mystery hook",
        "target_length_sec": 31,
        "reason": "Hidden smartphone hardware truths spark instant curiosity and shares.",
    },
    "Tech & Digital Psychology": {
        "visual_mode": "ai_art",
        "category_key": "education",
        "visual_style": "Stylized dark neon smartphone glow reflecting on stunned person face at night, cinematic, 9:16",
        "tone": "Sharp, eye-opening, relatable",
        "pacing": "Punchy pattern-interrupt opener + 3 fast rules",
        "hashtag_pattern": "#Shorts #Psychology #DigitalMindset #HindiTech #Algorithm",
        "hook_style": "Exposed dark-pattern hook",
        "target_length_sec": 30,
        "reason": "Everyday dark-pattern breakdowns earn strong saves and comments.",
    },
}


def _topic(genre: str, topic: str, fact_context: str) -> dict[str, Any]:
    return {
        "genre": genre,
        **_PILLAR_DEFAULTS[genre],
        "topic": topic,
        "fact_context": fact_context,
    }


# Interleaved by pillar round so any 4 consecutive entries cover all 4 pillars.
FOCUSED_PILLAR_POOL: list[dict[str, Any]] = [
    _topic(
        "Everyday AI Life Hacks & Tools",
        "3 Free AI Smartphone Tricks Jo Roz Ka 2 Ghante Kaam 5 Minute Mein Karengi",
        "Voice-to-notes, instant photo cleanup, and smart PDF summary tools save real daily time.",
    ),
    _topic(
        "Future AI Scenarios",
        "Agar AI Aapki Voice 3 Second Mein Copy Kar Le Toh Real Scam Kaise Pakdoge?",
        "3-second voice cloning scams fool families on phone calls; a secret family safety word stops them.",
    ),
    _topic(
        "Hidden Tech & Science Truths",
        "Aapke Phone Ka Camera Band Hone Par Bhi Yeh Sensor Kya Track Karta Hai?",
        "Accelerometer and ambient light sensors work silently in the background; permissions show how to lock them down.",
    ),
    _topic(
        "Tech & Digital Psychology",
        "Shopping Apps Raat 11 Baje Fake Countdown Kyun Dikhati Hain?",
        "Fake urgency timers trigger FOMO dopamine so buyers skip checking real prices; waiting 10 minutes breaks the trap.",
    ),
    _topic(
        "Everyday AI Life Hacks & Tools",
        "Phone Ki Purani Blurry Photo Ko 5 Second Mein HD Kaise Banayein?",
        "AI photo upscalers reconstruct edges and faces in gallery or cloud apps; check privacy settings before uploading personal photos.",
    ),
    _topic(
        "Future AI Scenarios",
        "Agar AI Aapke WhatsApp Voice Note Ko 10 Second Mein Clone Kar Le Toh?",
        "Voice cloning tools need only a short clean sample; families can agree on a secret code word to verify emergency calls.",
    ),
    _topic(
        "Hidden Tech & Science Truths",
        "Phone Ka Flashlight 30 Second Se Zyada On Kyun Nahi Rakha Jata?",
        "High-power LED flashlights heat up quickly; phones throttle or switch them off automatically to protect the LED and battery.",
    ),
    _topic(
        "Tech & Digital Psychology",
        "Infinite Scroll App Design Aapka Time Kaise Chura Leta Hai?",
        "Endless feeds combine variable rewards and zero stopping cues; keeping the feed to a timer breaks automatic scrolling.",
    ),
    _topic(
        "Everyday AI Life Hacks & Tools",
        "PDF Ka 50 Page Document 30 Second Mein Summary Karne Wala Free AI Tool",
        "AI document assistants extract key points, dates and action items from long PDFs; always verify numbers before sharing.",
    ),
    _topic(
        "Future AI Scenarios",
        "Deepfake Video Call Mein Aapko Kaise Pata Chalega Ki Saamne Insaan Nahi?",
        "Live deepfakes still glitch on side-profile turns, hand-over-face movement and unusual lighting; ask for a random gesture.",
    ),
    _topic(
        "Hidden Tech & Science Truths",
        "Wi-Fi Router Ki Lights Blink Kyun Hoti Hain?",
        "Router LEDs blink as data packets move between devices and the internet; rapid flicker means active traffic, not radiation risk.",
    ),
    _topic(
        "Tech & Digital Psychology",
        "Phone Aapki Neend Se 30 Minute Pehle Kyun Kharab Karta Hai?",
        "Bright screens and exciting feeds delay melatonin and keep the brain alert; dimming screens 30 minutes before bed helps.",
    ),
    _topic(
        "Everyday AI Life Hacks & Tools",
        "Aapke Phone Ka Hidden Translation Mode Jo Offline Bhi Kaam Karta Hai",
        "Camera translation packs download language data so menus and signs translate without internet; enable offline packs in settings.",
    ),
    _topic(
        "Future AI Scenarios",
        "Agar Kal Se Har Phone Mein Built-in AI Agent Ho Jaye Toh Kya Badlega?",
        "On-device AI agents summarize messages, plan tasks and control apps with permission; privacy controls decide what they can access.",
    ),
    _topic(
        "Hidden Tech & Science Truths",
        "Smartphone GPS Bina Internet Ke Kaise Kaam Karta Hai?",
        "GPS satellites broadcast timing signals; the phone's receiver calculates location from travel-time differences without mobile data.",
    ),
    _topic(
        "Tech & Digital Psychology",
        "Notification Badge Red Kyun Hota Hai?",
        "Red badges trigger urgency and make the brain check for social rewards; turning off badges cuts accidental unlocks.",
    ),
    _topic(
        "Everyday AI Life Hacks & Tools",
        "Battery Bachane Ke Liye AI Apps Ko Background Mein Band Karne Ka Sahi Tarika",
        "Background AI indexing, location tracking and auto-sync drain battery; restrict heavy apps to optimized battery mode.",
    ),
    _topic(
        "Future AI Scenarios",
        "AI Deepfake Scam: Emergency Call Aaye Toh Sabse Pehle Kya Karein?",
        "Scammers clone familiar voices from social clips; hang up, call back on the saved number and verify with a family code word.",
    ),
    _topic(
        "Hidden Tech & Science Truths",
        "OLED Screen Ke Dark Mode Se Battery Bachne Ka Asli Science",
        "OLED pixels switch off individually for black areas, saving power; on LCD screens dark mode barely changes battery use.",
    ),
    _topic(
        "Tech & Digital Psychology",
        "Dopamine Detox Trend Kyun Kaam Karta Hai?",
        "Constant notifications spike anticipation loops; reducing high-stimulation cues helps attention reset, though detox is not literal.",
    ),
]


def select_focused_fallback(
    count: int,
    avoid_topics: list[str] | set[str] | None = None,
    day_offset: int = 0,
) -> list[dict[str, Any]]:
    """Pick `count` niche-focused evergreen topics, rotating pillars and avoiding repeats when possible."""
    if count <= 0:
        return []
    pool = [dict(item) for item in FOCUSED_PILLAR_POOL]
    count = min(int(count), len(pool))
    avoid = [str(t) for t in (avoid_topics or []) if str(t).strip()]
    pillars_per_round = len(_PILLAR_DEFAULTS)
    cycles = max(1, len(pool) // pillars_per_round)
    shift = (int(day_offset) % cycles) * pillars_per_round
    rotated = pool[shift:] + pool[:shift]

    picked: list[dict[str, Any]] = []
    picked_topics: list[str] = []
    picked_genres: set[str] = set()

    # Pass 1: one fresh topic per pillar (keeps the 4 genres diverse).
    for item in rotated:
        if len(picked) >= count:
            break
        if item["genre"] in picked_genres:
            continue
        if is_similar_topic(item["topic"], avoid) or is_similar_topic(item["topic"], picked_topics):
            continue
        picked.append(dict(item))
        picked_topics.append(item["topic"])
        picked_genres.add(item["genre"])

    # Pass 2: any remaining fresh topic.
    for item in rotated:
        if len(picked) >= count:
            break
        if is_similar_topic(item["topic"], avoid) or is_similar_topic(item["topic"], picked_topics):
            continue
        picked.append(dict(item))
        picked_topics.append(item["topic"])

    # Pass 3: pool exhausted against avoid list -> reuse least-recent pillar topics (still in-niche).
    for item in rotated:
        if len(picked) >= count:
            break
        if is_similar_topic(item["topic"], picked_topics):
            continue
        picked.append(dict(item))
        picked_topics.append(item["topic"])

    # Pass 4: large requests (e.g. count=20) must still return exactly `count` unique in-niche topics.
    for item in rotated:
        if len(picked) >= count:
            break
        if item["topic"] in picked_topics:
            continue
        picked.append(dict(item))
        picked_topics.append(item["topic"])

    return picked[:count]
