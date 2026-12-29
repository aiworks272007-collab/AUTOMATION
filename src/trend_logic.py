"""Pure trend-first logic: signal filtering, live anchoring, and topic synthesis (stdlib-only)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from .niche_rules import (
    has_concrete_topic_anchor,
    is_safe_trend_signal,
    is_similar_topic,
    is_valid_trend_topic,
    tokenize_unicode,
)

IST = timezone(timedelta(hours=5, minutes=30))

HOOK_STYLE_ROTATION = [
    "Question hook: open with a sharp topic-specific question",
    "Myth-buster hook: correct one common assumption in the first line",
    "Consequence hook: show the immediate stake for the viewer",
    "Contrast hook: compare what people expect vs what actually happened",
    "Number/detail hook: lead with one concrete detail from the story",
    "Direct claim hook: make one specific factual claim without clickbait",
]

# Dynamic category labels are inferred from live topic text for metadata, color
# palettes, and YouTube category IDs. They never filter or restrict topics.
CATEGORY_META: dict[str, dict[str, str]] = {
    "sports": {
        "genre": "Sports",
        "category_key": "sports",
        "tone": "Energetic, fast, fact-led",
        "visual_mode": "stock_mix",
    },
    "politics": {
        "genre": "Politics & Policy",
        "category_key": "news",
        "tone": "Neutral, clear, explanatory",
        "visual_mode": "stock_mix",
    },
    "business": {
        "genre": "Business & Money",
        "category_key": "business",
        "tone": "Practical, clear, useful",
        "visual_mode": "stock_mix",
    },
    "tech": {
        "genre": "Tech & AI",
        "category_key": "tech",
        "tone": "Curious, practical, fast",
        "visual_mode": "ai_art",
    },
    "science": {
        "genre": "Science & Space",
        "category_key": "science",
        "tone": "Curious, awe-inspiring",
        "visual_mode": "ai_art",
    },
    "health": {
        "genre": "Health & Wellbeing",
        "category_key": "health",
        "tone": "Helpful, careful, factual",
        "visual_mode": "stock_mix",
    },
    "entertainment": {
        "genre": "Entertainment & Culture",
        "category_key": "entertainment",
        "tone": "Fun, conversational, quick",
        "visual_mode": "stock_mix",
    },
    "weather": {
        "genre": "Weather & Environment",
        "category_key": "news",
        "tone": "Urgent, practical, factual",
        "visual_mode": "stock_mix",
    },
    "education": {
        "genre": "Education & Exams",
        "category_key": "education",
        "tone": "Helpful, crisp, actionable",
        "visual_mode": "stock_mix",
    },
    "crime": {
        "genre": "Crime & Law",
        "category_key": "news",
        "tone": "Serious, factual, clear",
        "visual_mode": "ai_art",
    },
    "world": {
        "genre": "World News",
        "category_key": "news",
        "tone": "Clear, global, factual",
        "visual_mode": "stock_mix",
    },
    "culture": {
        "genre": "Culture & Society",
        "category_key": "education",
        "tone": "Warm, informative, relatable",
        "visual_mode": "ai_art",
    },
    "general": {
        "genre": "Trending Now",
        "category_key": "general",
        "tone": "Curious, fast, factual",
        "visual_mode": "stock_mix",
    },
}

_CATEGORY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("sports", ("cricket", "football", "soccer", "ipl", "t20", "odi", "wicket", "match", "score", "olympic",
                "kohli", "rohit", "dhoni", "messi", "ronaldo", "tennis", "badminton", "hockey", "kabaddi",
                "champions league", "premier league", "world cup", "fifa", "bcci", "icc", "player", "team")),
    ("politics", ("election", "parliament", "minister", "government", "policy", "bill", "supreme court",
                  "high court", "president", "prime minister", "cm ", "bjp", "congress", "aap", "vote",
                  "constituency", "cabinet", "governor", "diplomat")),
    ("business", ("stock", "sensex", "nifty", "share", "ipo", "market", "rupee", "dollar", "gst", "tax",
                  "bank", "rbi", "loan", "gold", "petrol", "diesel", "startup", "company", "business",
                  "profit", "revenue", "salary", "invest", "mutual fund", "tariff", "trade")),
    ("tech", ("ai", "artificial intelligence", "chatgpt", "gemini", "openai", "smartphone", "iphone",
              "android", "google", "apple", "meta", "microsoft", "cyber", "hack", "app", "software",
              "internet", "5g", "6g", "robot", "chip", "laptop", "gadget", "whatsapp", "instagram",
              "youtube", "deepfake", "satellite", "isro", "nasa", "spacex")),
    ("science", ("science", "research", "study", "discovery", "space", "moon", "mars", "planet", "galaxy",
                 "nasa", "isro", "physics", "biology", "climate", "fossil", "dinosaur", "ocean", "animal",
                 "species", "experiment", "scientist", "asteroid", "solar", "eclipse")),
    ("health", ("health", "hospital", "doctor", "disease", "virus", "vaccine", "cancer", "diabetes",
                "diet", "sleep", "mental health", "fitness", "medicine", "drug", "infection", "who",
                "nutrition", "weight", "stress", "anxiety")),
    ("entertainment", ("movie", "film", "bollywood", "tollywood", "kollywood", "actor", "actress", "song",
                       "music", "album", "ott", "netflix", "series", "trailer", "box office", "celebrity",
                       "director", "web series", "concert", "award", "grammy", "oscar", "viral video")),
    ("weather", ("weather", "rain", "rainfall", "monsoon", "cyclone", "heatwave", "cold wave", "temperature",
                 "flood", "storm", "imd", "alert", "snowfall", "fog", "air quality", "aqi")),
    ("education", ("exam", "result", "student", "school", "college", "university", "admission", "neet",
                   "jee", "upsc", "ssc", "board exam", "syllabus", "scholarship", "degree", "course")),
    ("crime", ("police", "arrest", "murder", "scam", "fraud", "cheat", "court", "fir", "cbi", "ed ",
               "enforcement directorate", "encounter", "theft", "robbery", "cyber crime", "case registered")),
    ("world", ("world", "global", "china", "russia", "ukraine", "israel", "gaza", "iran", "pakistan",
               "bangladesh", "america", "usa", "trump", "united nations", "nato", "europe", "japan",
               "britain", "uk ")),
    ("culture", ("festival", "diwali", "holi", "eid", "navratri", "durga", "temple", "mosque", "church",
                 "wedding", "tradition", "recipe", "food", "travel", "tourism", "history", "heritage")),
]


def _clean(text: str, max_len: int = 600) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:max_len]


def infer_category(text: str) -> str:
    low = f" {re.sub(r'[^a-z0-9 ]+', ' ', str(text or '').lower())} "
    for category, words in _CATEGORY_KEYWORDS:
        for word in words:
            clean_word = word.strip()
            if not clean_word:
                continue
            pattern = rf"(?<![a-z0-9]){re.escape(clean_word)}(?![a-z0-9])"
            if re.search(pattern, low):
                return category
    return "general"


def category_meta(category: str) -> dict[str, str]:
    return dict(CATEGORY_META.get(category, CATEGORY_META["general"]))


def normalize_signal(
    *,
    title: str,
    source: str,
    context: str = "",
    url: str = "",
    published_at: str = "",
    fetched_at: str = "",
    views: int | str | None = None,
) -> dict[str, Any]:
    clean_title = _clean(title, 220)
    clean_context = _clean(context, 600)
    return {
        "title": clean_title,
        "context": clean_context or clean_title,
        "source": _clean(source, 80) or "LiveTrend",
        "url": str(url or "").strip()[:500],
        "published_at": str(published_at or "").strip()[:80],
        "fetched_at": str(fetched_at or "").strip(),
        "views": int(views) if str(views or "").isdigit() else 0,
    }


def filter_live_signals(
    raw_signals: list[dict[str, Any]],
    avoid_topics: list[str] | set[str] | None = None,
    *,
    per_source_limit: int = 20,
) -> list[dict[str, Any]]:
    """Keep only safe, non-duplicate live signals; never reject by niche."""
    avoid = [str(t) for t in (avoid_topics or []) if str(t).strip()]
    kept: list[dict[str, Any]] = []
    kept_titles: list[str] = []
    source_counts: dict[str, int] = {}

    for raw in raw_signals:
        sig = raw if isinstance(raw, dict) else {}
        title = _clean(sig.get("title", ""), 220)
        context = _clean(sig.get("context", ""), 600) or title
        source = _clean(sig.get("source", ""), 80) or "LiveTrend"
        if len(title) < 10 or not has_concrete_topic_anchor(title):
            continue
        if not is_safe_trend_signal(title) or not is_safe_trend_signal(context):
            continue
        if is_similar_topic(title, avoid) or is_similar_topic(title, kept_titles):
            continue
        if source_counts.get(source, 0) >= per_source_limit:
            continue
        norm = normalize_signal(
            title=title,
            source=source,
            context=context,
            url=str(sig.get("url", "")),
            published_at=str(sig.get("published_at", "")),
            fetched_at=str(sig.get("fetched_at", "")) or datetime.now(timezone.utc).isoformat(timespec="seconds"),
            views=sig.get("views"),
        )
        kept.append(norm)
        kept_titles.append(title)
        source_counts[source] = source_counts.get(source, 0) + 1
    return kept


def _match_score(text: str, signal: dict[str, Any]) -> float:
    t_tokens = tokenize_unicode(text)
    s_tokens = tokenize_unicode(f"{signal.get('title', '')} {signal.get('context', '')}")
    if not t_tokens or not s_tokens:
        return 0.0
    common = t_tokens & s_tokens
    if not common:
        return 0.0
    return len(common) / max(1, min(len(t_tokens), len(s_tokens)))


def _signal_anchor_fields(signal: dict[str, Any], fetched_at: str = "") -> dict[str, str]:
    title = _clean(signal.get("title", ""), 200)
    source = _clean(signal.get("source", ""), 80) or "LiveTrend"
    url = str(signal.get("url", "")).strip()
    evidence = f"{source}: {title}"
    if url:
        evidence += f" ({url})"
    return {
        "trend_source": source,
        "trend_signal_title": title,
        "trend_url": url,
        "trend_evidence": evidence[:700],
        "trend_fetched_at": str(fetched_at or signal.get("fetched_at", "") or datetime.now(timezone.utc).isoformat(timespec="seconds")),
    }


def anchor_topic_to_live_signal(
    topic_obj: dict[str, Any],
    live_signals: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Attach a topic to a real fetched signal. Returns None if no live signal supports it."""
    if not isinstance(topic_obj, dict) or not live_signals:
        return None
    title = _clean(topic_obj.get("topic", ""), 220)
    fact = _clean(topic_obj.get("fact_context", ""), 900)
    if not is_valid_trend_topic(title, fact, []):
        return None

    provided_signal = _clean(topic_obj.get("trend_signal_title", ""), 220)
    best_sig: dict[str, Any] | None = None
    best_score = 0.0
    for sig in live_signals:
        if not is_safe_trend_signal(str(sig.get("title", ""))):
            continue
        sig_title = _clean(sig.get("title", ""), 220)
        score = 0.0
        if provided_signal:
            score += 1.5 * _match_score(provided_signal, sig)
            if sig_title.lower() == provided_signal.lower():
                score += 2.0
        score += 0.65 * _match_score(title, sig)
        score += 0.35 * _match_score(fact, sig)
        if score > best_score:
            best_score = score
            best_sig = sig

    if not best_sig or best_score < 0.35:
        return None

    anchored = dict(topic_obj)
    anchored.setdefault("trend_evidence", "")
    anchored.update(_signal_anchor_fields(best_sig))
    anchored["trend_match_score"] = round(best_score, 3)
    anchored["topic"] = title
    anchored["fact_context"] = fact
    return anchored


def synthesize_topic_from_signal(signal: dict[str, Any], index: int = 0) -> dict[str, Any]:
    """Build a valid topic dict directly from a live signal when the LLM is unavailable.

    This is still fully live-trend-driven: no static/evergreen topic pool exists.
    """
    title = _clean(signal.get("title", ""), 190)
    context = _clean(signal.get("context", ""), 600)
    source = _clean(signal.get("source", ""), 80) or "LiveTrend"
    fetched_at = str(signal.get("fetched_at", "") or datetime.now(timezone.utc).isoformat(timespec="seconds"))
    category = infer_category(f"{title} {context}")
    meta = category_meta(category)
    fact = context if len(context) >= 40 else f"{title}. Live signal via {source}."
    if not is_valid_trend_topic(title, fact, []):
        # Use a concrete editorial framing while still citing the real signal.
        title = f"{title} — what the live trend actually says"
        fact = context if len(context) >= 40 else f"{source} live signal: {title}."
    anchor = _signal_anchor_fields(signal, fetched_at)
    style = (
        f"Cinematic editorial illustration inspired by the live trend '{title[:90]}', "
        "stylized symbolic scene, realistic lighting, clean vertical composition, 9:16"
    )
    hashtags = f"#Shorts #{meta['category_key'].title()} #Trending #LiveUpdate #HindiShorts"
    return {
        "genre": meta["genre"],
        "category_key": meta["category_key"],
        "category": category,
        "visual_mode": meta["visual_mode"],
        "visual_style": style,
        "tone": meta["tone"],
        "pacing": "8 tight micro-beats, 28-36s total, fresh cut every 3-4s",
        "hashtag_pattern": hashtags,
        "topic": title,
        "hook_style": HOOK_STYLE_ROTATION[int(index) % len(HOOK_STYLE_ROTATION)],
        "target_length_sec": 30 + (int(index) % 5),
        "reason": f"Anchored to a live {source} trend signal fetched at {fetched_at}.",
        "fact_context": fact,
        **anchor,
    }


def select_diverse_signals(
    signals: list[dict[str, Any]],
    count: int,
    *,
    existing_categories: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Pick up to `count` live signals preferring different categories and sources."""
    if count <= 0:
        return []
    picked: list[dict[str, Any]] = []
    picked_titles: list[str] = []
    categories = set(existing_categories or set())
    sources: set[str] = set()

    def _take(pred) -> None:
        for sig in signals:
            if len(picked) >= count:
                return
            title = str(sig.get("title", ""))
            if is_similar_topic(title, picked_titles):
                continue
            if pred(sig):
                picked.append(sig)
                picked_titles.append(title)
                categories.add(infer_category(f"{title} {sig.get('context', '')}"))
                sources.add(str(sig.get("source", "")))

    _take(lambda s: infer_category(f"{s.get('title', '')} {s.get('context', '')}") not in categories and str(s.get("source", "")) not in sources)
    _take(lambda s: infer_category(f"{s.get('title', '')} {s.get('context', '')}") not in categories)
    _take(lambda s: str(s.get("source", "")) not in sources)
    _take(lambda s: True)
    return picked


def parse_iso_utc(raw: str) -> datetime | None:
    txt = str(raw or "").strip()
    if not txt:
        return None
    try:
        if txt.endswith("Z"):
            txt = txt[:-1] + "+00:00"
        dt = datetime.fromisoformat(txt)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None
