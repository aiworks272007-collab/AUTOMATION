"""Optional extra tools inspired by public GitHub projects (own implementation).

Covers, in a GitHub-Actions-safe way (no login, no cookies, no paid keys,
stdlib only, every call timed out and failure-isolated):
- Agent Reach / hidrix-tools idea: public trend reading (GitHub, web search).
  The upstream packages themselves are NOT installed.
- last30days idea: engagement-scored recent discussion (Hacker News 30d).
- unbrowse idea (public pages only): read a public URL as plain text.
  Logged-in browsing is intentionally not supported on a server.
- purffle-shorts / ShortPulse idea: karaoke ASS captions from word timings.
- ai-shorts-generator / ViralMint idea: virality scoring of transcript clips.
voice-pro style voice cloning needs heavy GPU models and is not included;
the pipeline keeps using free Edge TTS.
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

from .trend_logic import normalize_signal

_UA = {"User-Agent": "Mozilla/5.0 (compatible; AUTOMATION-trend/1.0)"}


def _get(url: str, timeout: float = 8.0) -> bytes:
    req = urllib.request.Request(url, headers=_UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(2_000_000)


def fetch_github_public_trending(limit: int = 8) -> list[dict[str, Any]]:
    """Public GitHub search: fresh, starred AI/phone repos (no auth)."""
    since = (datetime.now(timezone.utc) - timedelta(days=14)).date().isoformat()
    q = urllib.parse.quote(f"topic:ai created:>{since} stars:>50")
    url = f"https://api.github.com/search/repositories?q={q}&sort=stars&order=desc&per_page={limit}"
    data = json.loads(_get(url).decode("utf-8", "ignore"))
    out = []
    for repo in data.get("items", [])[:limit]:
        title = str(repo.get("name") or "").replace("-", " ").strip()
        desc = str(repo.get("description") or "")[:160]
        if title:
            out.append(normalize_signal(
                title=f"New AI tool: {title}", context=desc,
                source="GitHubPublicTrending",
                url=str(repo.get("html_url") or "")))
    return out


def fetch_hn_last30_engagement(limit: int = 8) -> list[dict[str, Any]]:
    """last30days-style: recent stories scored by real engagement (points)."""
    since = int((datetime.now(timezone.utc) - timedelta(days=30)).timestamp())
    q = urllib.parse.quote("AI phone India")
    url = (f"https://hn.algolia.com/api/v1/search?query={q}&tags=story"
           f"&numericFilters=created_at_i>{since},points>20&hitsPerPage={limit}")
    data = json.loads(_get(url).decode("utf-8", "ignore"))
    out = []
    for hit in data.get("hits", [])[:limit]:
        title = str(hit.get("title") or "").strip()
        if title:
            out.append(normalize_signal(
                title=title,
                context=f"Hacker News {hit.get('points', 0)} points, "
                        f"{hit.get('num_comments', 0)} comments in last 30 days",
                source="HNLast30Engagement",
                url=str(hit.get("url") or "")))
    return out


def fetch_ddg_public_search(limit: int = 8) -> list[dict[str, Any]]:
    """hidrix-style free web search via DuckDuckGo HTML (no API key)."""
    q = urllib.parse.quote("viral AI phone hack India today")
    html = _get(f"https://html.duckduckgo.com/html/?q={q}").decode("utf-8", "ignore")
    titles = re.findall(r'class="result__a"[^>]*>(.*?)</a>', html, re.S)
    out = []
    for raw in titles[:limit]:
        title = re.sub(r"<[^>]+>", "", raw).strip()
        if title:
            out.append(normalize_signal(title=title, context="DuckDuckGo public web search",
                                        source="DDGPublicSearch", url=""))
    return out


def read_public_text(url: str, max_chars: int = 4000) -> str:
    """unbrowse-style public page reading. Public URLs only, no login."""
    if not url.startswith(("http://", "https://")):
        return ""
    html = _get(url).decode("utf-8", "ignore")
    html = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", text).strip()[:max_chars]


def engagement_score(signal: dict[str, Any]) -> float:
    """Score a signal by engagement numbers mentioned in its context."""
    ctx = str(signal.get("context") or "")
    score = 0.0
    for num, weight in ((r"([\d,]+)\s*points", 1.0), (r"([\d,]+)\s*comments", 2.0),
                        (r"([\d,]+)\s*searches", 0.01), (r"([\d,]+)\s*views", 0.001)):
        m = re.search(num, ctx, re.I)
        if m:
            score += int(m.group(1).replace(",", "")) * weight
    return round(score, 2)


def karaoke_ass(word_timings: list[dict[str, Any]], title: str = "captions") -> str:
    """purffle/ShortPulse-style word-by-word karaoke ASS subtitle text."""
    def ts(sec: float) -> str:
        h = int(sec // 3600); m = int(sec % 3600 // 60); s = sec % 60
        return f"{h}:{m:02d}:{s:05.2f}"
    lines = ["[Script Info]", f"Title: {title}", "ScriptType: v4.00+", "",
             "[V4+ Styles]",
             "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
             "OutlineColour, BackColour, Bold, Alignment, MarginV",
             "Style: Karaoke,Arial,64,&H00FFFFFF,&H0000FFFF,&H00000000,&H64000000,-1,2,120",
             "", "[Events]",
             "Format: Layer, Start, End, Style, Text"]
    words = [w for w in word_timings if str(w.get("word") or "").strip()]
    for i in range(0, len(words), 4):
        grp = words[i:i + 4]
        start = float(grp[0].get("start") or 0)
        end = float(grp[-1].get("end") or start + 1)
        parts = []
        for w in grp:
            dur_cs = max(1, int(round((float(w.get("end") or 0) - float(w.get("start") or 0)) * 100)))
            parts.append("{\\kf" + str(dur_cs) + "}" + str(w["word"]).strip())
        lines.append(f"Dialogue: 0,{ts(start)},{ts(end)},Karaoke,{' '.join(parts)}")
    return "\n".join(lines) + "\n"


_HOOK_WORDS = ("secret", "hack", "galti", "band", "free", "turant", "kyun",
               "kaise", "shock", "warning", "trick", "setting", "code")


def clip_virality_score(text: str) -> dict[str, Any]:
    """ai-shorts/ViralMint-style clip score: hook words, numbers, questions."""
    low = (text or "").lower()
    words = low.split()
    score = 0.0
    reasons = []
    hooks = [w for w in _HOOK_WORDS if w in low]
    if hooks:
        score += min(4.0, len(hooks) * 1.2); reasons.append(f"hook words {hooks[:3]}")
    if re.search(r"\d", low):
        score += 1.5; reasons.append("has number")
    if "?" in text:
        score += 1.0; reasons.append("has question")
    if 12 <= len(words) <= 45:
        score += 2.0; reasons.append("short-form length")
    elif len(words) > 90:
        score -= 1.5; reasons.append("too long")
    return {"score": round(max(0.0, min(10.0, score)), 1), "reasons": reasons}
