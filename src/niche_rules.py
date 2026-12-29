"""Trend-first topic safety, dedupe, and quality validation rules (stdlib-only).

No fixed niche, pillar, category allowlist, or static topic pool lives here.
Live trend signals decide the topics; these guards only reject unsafe/illegal
material, vague labels, duplicates, and risky guarantee claims.
"""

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

# Only safety/legal/consumer-harm filters belong here. Topics such as sports,
# weather, politics, movies, finance, exam news, and culture are all allowed.
SAFETY_BLOCK_PATTERNS = [
    r"\b(?:child|minor|underage)\s+(?:porn|sex|nude|exploitation|abuse)\b",
    r"\bcsam\b",
    r"\b(?:porn|pornography|xxx|sex\s+tape|nude\s+leak|onlyfans)\b",
    r"\b(?:rape|molest(?:ation)?|sexual\s+assault)\s+(?:video|clip|leak|guide|how)\b",
    r"\b(?:how\s+to|ways\s+to|steps\s+to)\s+(?:commit|do)\s+suicide\b",
    r"\bkill\s+yourself\b",
    r"\bself[- ]harm\s+(?:tips|methods|guide|ways)\b",
    r"\b(?:buy|sell|order|deliver)\s+(?:cocaine|heroin|meth|mdma|drugs?)\b",
    r"\b(?:drugs?|cocaine|heroin|meth)\s+(?:for\s+sale|delivery|home\s+delivery)\b",
    r"\bhow\s+to\s+(?:make|build|assemble)\s+(?:a\s+)?(?:bomb|explosive|ied|gun|weapon)\b",
    r"\b(?:bomb|explosive|ied)\s+(?:making|manufacturing|recipe|guide)\b",
    r"\bhow\s+to\s+hack\s+(?:someone|anyone|account|phone|wifi|password|otp)\b",
    r"\b(?:steal|bypass)\s+(?:otp|password|credit\s+card|bank\s+account)\b",
    r"\bphishing\s+kit\b",
    r"\b(?:join|support|fund)\s+(?:isis|al[- ]qaeda|terrorist|terror\s+group)\b",
    r"\bterror(?:ist)?\s+(?:attack|plot)\s+(?:plan|guide|how)\b",
    r"\b(?:fake|forged)\s+(?:passport|visa|degree|currency|notes|aadhaar|pan)\s+(?:for\s+sale|download|online)\b",
    r"\b(?:guaranteed|assured|sure[- ]?shot)\s+(?:income|profit|returns?|money|double)\b",
    r"\bget\s+rich\s+quick\b",
    r"\b100\s*%\s+cure\b",
    r"\bcures?\s+(?:cancer|diabetes|aids|hiv|all\s+diseases)\b",
    r"\b(?:betting|satta)\s+(?:id|tips|bonus|app)\s+(?:free|download|join|whatsapp)\b",
]
SAFETY_BLOCK_RE = re.compile("|".join(f"(?:{p})" for p in SAFETY_BLOCK_PATTERNS), re.I)

PROFANITY_SLUR_RE = re.compile(
    r"\b(?:fuck|shit|bitch|asshole|bastard|chutiya|madarchod|bhenchod|gandu|rape|porn)\b",
    re.I,
)

GENERIC_TOPIC_TOKENS = {
    "viral", "trending", "trend", "news", "today", "india", "indian", "update", "updates",
    "live", "video", "videos", "short", "shorts", "reel", "reels", "breaking", "latest",
    "top", "big", "story", "topic", "watch", "must", "new", "now", "latestnews", "topnews",
    "वायरल", "ट्रेंडिंग", "आज", "खबर", "खबरें", "ताजा", "बड़ी", "अपडेट", "भारत", "वीडियो", "शॉर्ट्स",
}

RISKY_CLAIM_PATTERNS = [
    r"\bguaranteed\s+(?:income|profit|money|returns?)\b",
    r"\bget\s+rich\s+quick\b",
    r"\b100\s*%\s+cure\b",
    r"\bcures?\s+(?:cancer|diabetes|disease)\b",
    r"\bfinancial\s+advice\b",
    r"\b(?:sure[- ]?shot|confirmed)\s+(?:ipo|stock|lottery|profit)\b",
]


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


def is_safe_trend_signal(text: str) -> bool:
    """True when a live trend signal is not unsafe/illegal or a risky guarantee claim."""
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return False
    if SAFETY_BLOCK_RE.search(clean):
        return False
    if PROFANITY_SLUR_RE.search(clean):
        return False
    for pat in RISKY_CLAIM_PATTERNS:
        if re.search(pat, clean, re.I):
            return False
    return True


def has_concrete_topic_anchor(topic: str) -> bool:
    """Reject empty/generic labels like 'Viral news today' with no real entity or claim."""
    tokens = tokenize_unicode(topic)
    if len(tokens) < 2:
        return False
    meaningful = {t for t in tokens if t not in GENERIC_TOPIC_TOKENS and not t.isdigit()}
    return len(meaningful) >= 2 or (len(meaningful) >= 1 and len(tokens) >= 3)


def is_valid_trend_topic(
    topic: str,
    fact_context: str,
    avoid_topics: list[str] | set[str] | None = None,
) -> bool:
    """Validate a live-trend-anchored topic before it is allowed into production."""
    topic_txt = re.sub(r"\s+", " ", str(topic or "")).strip()
    fact_txt = re.sub(r"\s+", " ", str(fact_context or "")).strip()
    if len(topic_txt) < 12 or len(fact_txt) < 24:
        return False
    if not has_concrete_topic_anchor(topic_txt):
        return False
    if avoid_topics and is_similar_topic(topic_txt, avoid_topics):
        return False
    if not is_safe_trend_signal(topic_txt) or not is_safe_trend_signal(fact_txt):
        return False
    # Context must add real information beyond repeating the topic headline.
    if tokenize_unicode(fact_txt) and fact_txt.lower() == topic_txt.lower():
        return False
    return True


def topic_text_blob(topic_obj: dict[str, Any]) -> str:
    return " ".join(
        str(topic_obj.get(k, ""))
        for k in ("topic", "fact_context", "trend_signal_title", "trend_evidence", "genre")
    )
