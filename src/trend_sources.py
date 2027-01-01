"""Broad live trend source collectors for India/all topics (stdlib-only; optional APIs lazy-loaded).

Sources:
- Google Trends India RSS
- YouTube Trending India (all categories)
- YouTube trending Shorts (broad searches)
- Google News India top stories (English + Hindi)
- Optional public signals: Reddit India hot + Hacker News
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any

from .trend_logic import normalize_signal
from .extra_tools import (
    fetch_ddg_public_search,
    fetch_github_public_trending,
    fetch_hn_last30_engagement,
)

UA = "Mozilla/5.0 (compatible; TrendFirstShortsOffice/3.0; +https://github.com)"


def _http_get(url: str, timeout: float = 8.0, headers: dict[str, str] | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _clean(raw: Any) -> str:
    import html as _html

    txt = re.sub(r"<[^>]+>", " ", str(raw or ""))
    return re.sub(r"\s+", " ", _html.unescape(txt)).strip()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_rss_items(
    xml_bytes: bytes,
    source: str,
    limit: int,
    context_from_desc: bool = True,
    feed_url: str = "",
) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_bytes)
    ht_ns = "{https://trends.google.com/trending/rss}"
    out: list[dict[str, Any]] = []
    fetched = _now_iso()
    for elem in root.findall(".//item")[:limit]:
        title = _clean(elem.findtext("title") or "")
        if not title:
            continue
        desc = _clean(elem.findtext("description") or "")
        link = _clean(elem.findtext("link") or "")
        pub = _clean(elem.findtext("pubDate") or "")
        if source.startswith("GoogleTrends"):
            traffic = _clean(elem.findtext(f"{ht_ns}approx_traffic") or "")
            news_items = elem.findall(f"{ht_ns}news_item")
            first_news = news_items[0] if news_items else None
            news_title = _clean(first_news.findtext(f"{ht_ns}news_item_title") or "") if first_news is not None else ""
            news_source = _clean(first_news.findtext(f"{ht_ns}news_item_source") or "") if first_news is not None else ""
            news_url = _clean(first_news.findtext(f"{ht_ns}news_item_url") or "") if first_news is not None else ""
            bits: list[str] = []
            if traffic:
                bits.append(f"Google Trends India approx {traffic} searches")
            if news_title:
                bits.append(f"Top news: {news_title}" + (f" ({news_source})" if news_source else ""))
            if bits:
                desc = " | ".join(bits)
            if news_url:
                link = news_url
        if title.count(" - ") >= 1 and source.startswith("GoogleNews"):
            # Google News appends " - Publisher" to titles.
            title = title.rsplit(" - ", 1)[0].strip() or title
        if not link:
            link = feed_url
        out.append(
            normalize_signal(
                title=title,
                context=desc if context_from_desc and desc else title,
                source=source,
                url=link,
                published_at=pub,
                fetched_at=fetched,
            )
        )
    return out


def fetch_google_trends_india(limit: int = 20) -> list[dict[str, Any]]:
    try:
        raw = _http_get("https://trends.google.com/trending/rss?geo=IN", timeout=8)
        return _parse_rss_items(
            raw,
            "GoogleTrendsIndia",
            limit,
            feed_url="https://trends.google.com/trends/?geo=IN",
        )
    except Exception:
        return []


def fetch_pytrends_modern_india(limit: int = 12) -> list[dict[str, Any]]:
    """Optional pytrends-modern source (India, YouTube-leaning context).

    Fail-soft: missing package / network error / timeout -> [] so the
    pipeline keeps running on the older sources. No login, no cookies.
    """
    try:
        from concurrent.futures import ThreadPoolExecutor as _Pool
        from pytrends_modern import TrendsRSS  # type: ignore

        def _fetch():
            return TrendsRSS().get_trends(geo="IN")

        with _Pool(max_workers=1) as pool:
            items = pool.submit(_fetch).result(timeout=10)
        out: list[dict[str, Any]] = []
        for it in (items or [])[:limit]:
            if not isinstance(it, dict):
                continue
            title = _clean(it.get("title") or "")
            if not title:
                continue
            traffic = it.get("traffic")
            arts = it.get("articles") or []
            top = _clean(arts[0].get("title") or "") if arts and isinstance(arts[0], dict) else ""
            ctx = " | ".join(x for x in [
                f"pytrends-modern India approx {traffic} searches" if traffic else "",
                f"Top news: {top}" if top else "",
                "Check YouTube search demand for this topic before scripting.",
            ] if x)
            out.append(normalize_signal(title=title, context=ctx, source="PyTrendsModernIN",
                                        url=str(it.get("link") or "https://trends.google.com/trends/?geo=IN"),
                                        published_at=str(it.get("pub_date") or ""), fetched_at=_now_iso()))
        return out
    except Exception as exc:
        print(f"[PyTrendsModernIN] unavailable: {type(exc).__name__}: {str(exc)[:140]}", flush=True)
        return []

def fetch_google_news_india(limit_per_feed: int = 12) -> list[dict[str, Any]]:
    feeds = [
        ("GoogleNewsIndiaEN", "https://news.google.com/rss?hl=en-IN&gl=IN&ceid=IN:en"),
        ("GoogleNewsIndiaHI", "https://news.google.com/rss?hl=hi&gl=IN&ceid=IN:hi"),
        ("GoogleNewsIndiaTop", "https://news.google.com/rss/headlines/section/topic/NATION?hl=en-IN&gl=IN&ceid=IN:en"),
        ("GoogleNewsWorld", "https://news.google.com/rss/headlines/section/topic/WORLD?hl=en-IN&gl=IN&ceid=IN:en"),
    ]
    out: list[dict[str, Any]] = []
    for source, url in feeds:
        try:
            raw = _http_get(url, timeout=8)
            out.extend(_parse_rss_items(raw, source, limit_per_feed, feed_url=url))
        except Exception:
            continue
    return out


def _build_youtube_readonly():
    cid = os.getenv("YT_CLIENT_ID", "").strip()
    cs = os.getenv("YT_CLIENT_SECRET", "").strip()
    rt = os.getenv("YT_REFRESH_TOKEN", "").strip()
    if not (cid and cs and rt) or "your_" in rt:
        return None
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        creds = Credentials(
            token=None,
            refresh_token=rt,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=cid,
            client_secret=cs,
            scopes=["https://www.googleapis.com/auth/youtube.readonly"],
        )
        creds.refresh(Request())
        return build("youtube", "v3", credentials=creds, cache_discovery=False)
    except Exception:
        return None


def fetch_youtube_trending_all(limit: int = 20) -> list[dict[str, Any]]:
    yt = _build_youtube_readonly()
    if yt is None:
        return []
    out: list[dict[str, Any]] = []
    fetched = _now_iso()
    try:
        resp = yt.videos().list(
            part="snippet,statistics",
            chart="mostPopular",
            regionCode="IN",
            maxResults=min(50, max(1, limit)),
        ).execute()
        for item in resp.get("items", []):
            sn = item.get("snippet", {})
            st = item.get("statistics", {})
            title = _clean(sn.get("title", ""))
            if not title:
                continue
            channel = _clean(sn.get("channelTitle", ""))
            views = st.get("viewCount", "0")
            desc = _clean(sn.get("description", ""))[:260]
            context = f"Trending on YouTube India (#{sn.get('categoryId', '')}) from {channel} with {views} views. {desc}".strip()
            out.append(
                normalize_signal(
                    title=title,
                    context=context,
                    source="YouTubeTrendingIN",
                    url=f"https://www.youtube.com/watch?v={item.get('id', '')}",
                    published_at=str(sn.get("publishedAt", "")),
                    fetched_at=fetched,
                    views=views,
                )
            )
    except Exception:
        pass
    return out


def fetch_youtube_trending_shorts(limit_per_query: int = 8) -> list[dict[str, Any]]:
    yt = _build_youtube_readonly()
    if yt is None:
        return []
    since = (datetime.now(timezone.utc) - timedelta(days=4)).strftime("%Y-%m-%dT%H:%M:%SZ")
    queries = [
        "trending india shorts",
        "viral shorts india today",
        "breaking news india shorts",
    ]
    out: list[dict[str, Any]] = []
    fetched = _now_iso()
    for q in queries:
        try:
            sr = yt.search().list(
                part="snippet",
                q=q,
                type="video",
                videoDuration="short",
                order="viewCount",
                regionCode="IN",
                publishedAfter=since,
                maxResults=max(1, min(15, limit_per_query)),
            ).execute()
            ids = [i["id"]["videoId"] for i in sr.get("items", []) if i.get("id", {}).get("videoId")]
            if not ids:
                continue
            vr = yt.videos().list(part="snippet,statistics", id=",".join(ids)).execute()
            for item in vr.get("items", []):
                sn = item.get("snippet", {})
                st = item.get("statistics", {})
                title = _clean(sn.get("title", ""))
                if not title:
                    continue
                views = st.get("viewCount", "0")
                context = f"Fast-rising YouTube Short from {_clean(sn.get('channelTitle', ''))} with {views} views. {_clean(sn.get('description', ''))[:220]}".strip()
                out.append(
                    normalize_signal(
                        title=title,
                        context=context,
                        source="YouTubeTrendingShorts",
                        url=f"https://www.youtube.com/shorts/{item.get('id', '')}",
                        published_at=str(sn.get("publishedAt", "")),
                        fetched_at=fetched,
                        views=views,
                    )
                )
        except Exception:
            continue
    return out


def fetch_reddit_india_public(limit: int = 10) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    fetched = _now_iso()
    for sub in ("india", "IndiaSpeaks", "worldnews"):
        try:
            raw = _http_get(
                f"https://www.reddit.com/r/{sub}/hot.json?limit={max(1, min(15, limit))}",
                timeout=7,
                headers={"Accept": "application/json"},
            )
            data = json.loads(raw.decode("utf-8", errors="ignore"))
            for child in (data.get("data") or {}).get("children", []):
                post = child.get("data") or {}
                if post.get("over_18") or post.get("stickied"):
                    continue
                title = _clean(post.get("title", ""))
                if len(title) < 12:
                    continue
                context = f"Hot post on r/{sub} ({post.get('ups', 0)} upvotes, {post.get('num_comments', 0)} comments)."
                permalink = str(post.get("permalink", "") or "").strip()
                out.append(
                    normalize_signal(
                        title=title,
                        context=context,
                        source=f"Reddit:{sub}",
                        url=f"https://www.reddit.com{permalink}" if permalink else f"https://www.reddit.com/r/{sub}/",
                        fetched_at=fetched,
                    )
                )
        except Exception:
            continue
    return out


def fetch_hacker_news_public(limit: int = 8) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        ids_raw = _http_get("https://hacker-news.firebaseio.com/v0/topstories.json", timeout=6)
        ids = json.loads(ids_raw.decode("utf-8"))[: max(1, min(15, limit))]
        fetched = _now_iso()
        for tid in ids:
            try:
                item = json.loads(
                    _http_get(f"https://hacker-news.firebaseio.com/v0/item/{tid}.json", timeout=4).decode("utf-8")
                )
                title = _clean(item.get("title", ""))
                if len(title) < 14:
                    continue
                context = f"Top Hacker News story ({item.get('score', 0)} points, {item.get('descendants', 0)} comments)."
                out.append(
                    normalize_signal(
                        title=title,
                        context=context,
                        source="HackerNews",
                        url=str(item.get("url") or f"https://news.ycombinator.com/item?id={tid}"),
                        fetched_at=fetched,
                    )
                )
            except Exception:
                continue
    except Exception:
        pass
    return out


def collect_live_trend_signals(
    *,
    include_youtube: bool = True,
    include_optional_public: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, int], dict[str, str]]:
    """Fetch all broad sources concurrently.

    Returns (signals, source_counts, source_errors). Fetch failures are reported
    but never replaced with static/evergreen topics.
    """
    tasks: dict[str, Any] = {
        "GoogleTrendsIndia": fetch_google_trends_india,
        "PyTrendsModernIN": fetch_pytrends_modern_india,
        "GoogleNewsIndia": fetch_google_news_india,
    }
    if include_youtube:
        tasks["YouTubeTrendingIN"] = fetch_youtube_trending_all
        tasks["YouTubeTrendingShorts"] = fetch_youtube_trending_shorts
    if include_optional_public:
        tasks["RedditIndiaPublic"] = fetch_reddit_india_public
        tasks["HackerNews"] = fetch_hacker_news_public
        tasks["GitHubPublicTrending"] = fetch_github_public_trending
        tasks["HNLast30Engagement"] = fetch_hn_last30_engagement
        tasks["DDGPublicSearch"] = fetch_ddg_public_search

    signals: list[dict[str, Any]] = []
    source_counts: dict[str, int] = {}
    source_errors: dict[str, str] = {}

    with ThreadPoolExecutor(max_workers=min(8, max(1, len(tasks)))) as pool:
        futures = {pool.submit(fn): name for name, fn in tasks.items()}
        results: dict[str, list[dict[str, Any]]] = {}
        for fut in as_completed(futures):
            name = futures[fut]
            try:
                items = fut.result()
                results[name] = items or []
                for item in items or []:
                    source_counts[str(item.get("source", name))] = source_counts.get(str(item.get("source", name)), 0) + 1
            except Exception as exc:
                source_errors[name] = f"{type(exc).__name__}: {str(exc)[:160]}"
                results[name] = []

    # Deterministic priority order: search trends -> video trends -> news -> public.
    order = [
        "GoogleTrendsIndia",
        "PyTrendsModernIN",
        "YouTubeTrendingIN",
        "YouTubeTrendingShorts",
        "GoogleNewsIndia",
        "RedditIndiaPublic",
        "HackerNews",
        "GitHubPublicTrending",
        "HNLast30Engagement",
        "DDGPublicSearch",
    ]
    for key in order:
        signals.extend(results.get(key, []))
    for key, items in results.items():
        if key not in order:
            signals.extend(items)
    print(f"[TREND-SOURCES] counts={source_counts} errors={source_errors}", flush=True)
    return signals, source_counts, source_errors
