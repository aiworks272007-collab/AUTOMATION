"""Manual health check: can this repo read YouTube views and Instagram insights?

Run it from GitHub Actions ("Check Views Sync (manual)"). It prints the exact reason when
something fails. It never prints secret values and never changes any data.

Instagram insights are probed batch-first and then metric-by-metric (Graph API versions
rename ``views`` <-> ``plays`` and reject unknown metrics in combined queries). A 200
response containing only zeros is never treated as proof of success until legacy/metric
fallbacks are exhausted; existing counting logic is also zero-safe.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
GRAPH = "https://graph.facebook.com/v21.0"
INSIGHT_METRICS = ("views", "plays", "reach", "likes", "comments", "shares", "saved", "total_interactions")
BATCH_INSIGHT_QUERIES = (
    "views,reach,likes,comments,shares,saved,total_interactions",
    "plays,reach,likes,comments,shares,saved,total_interactions",
    "views,plays,reach,likes,comments,shares,saved",
    "views,reach,likes,comments",
    "plays,reach,likes,comments",
)
results: list[tuple[str, str]] = []


def short(exc: Exception) -> str:
    return f"{type(exc).__name__}: {str(exc)[:220]}"


def present(name: str) -> bool:
    val = os.getenv(name, "").strip()
    return bool(val) and "your_" not in val


def _http_json(
    url: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: int = 20,
) -> tuple[int, dict[str, Any], str]:
    """GET JSON via requests if installed, otherwise stdlib urllib. Never raises on HTTP errors."""
    full_url = url
    if params:
        qs = urllib.parse.urlencode(params)
        full_url = f"{url}{'&' if '?' in url else '?'}{qs}"
    try:
        import requests  # type: ignore

        r = requests.get(full_url, timeout=timeout)
        text = r.text or ""
        try:
            payload = r.json() if isinstance(r.json(), dict) else {}
        except Exception:
            payload = {}
        return int(r.status_code), payload, text[:300]
    except ImportError:
        pass
    except Exception as exc:
        return 0, {}, short(exc)

    req = urllib.request.Request(full_url, headers={"User-Agent": "AI-Shorts-Office/3.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            try:
                payload = json.loads(raw) if raw.strip() else {}
            except Exception:
                payload = {}
            return int(getattr(resp, "status", 200) or 200), payload if isinstance(payload, dict) else {}, raw[:300]
    except urllib.error.HTTPError as err:
        raw = ""
        try:
            raw = err.read().decode("utf-8", errors="ignore")
        except Exception:
            pass
        payload = {}
        try:
            parsed = json.loads(raw) if raw.strip() else {}
            payload = parsed if isinstance(parsed, dict) else {}
        except Exception:
            pass
        return int(err.code), payload, raw[:300]
    except Exception as exc:
        return 0, {}, short(exc)


def extract_metric_value(item: dict[str, Any]) -> int:
    """Read Reel insight metric value from values[] (latest) or total_value."""
    if not isinstance(item, dict):
        return 0
    values = item.get("values")
    if isinstance(values, list) and values:
        last = values[-1]
        val = last.get("value", 0) if isinstance(last, dict) else last
        if isinstance(val, dict):
            val = val.get("value", 0)
    else:
        total = item.get("total_value")
        val = total.get("value", 0) if isinstance(total, dict) else total
    try:
        return int(float(val or 0))
    except (TypeError, ValueError):
        return 0


def merge_insight_payload(acc: dict[str, int], payload: dict[str, Any]) -> tuple[int, int]:
    """Merge metrics without letting zeros erase positive lifetime counts.

    Returns (positive_play_values, metrics_seen) where positive_play_values counts
    positive ``views``/``plays`` values specifically so callers keep probing legacy
    metric names when a batch only returned reach/likes.
    """
    positive_play = 0
    seen = 0
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        return 0, 0
    for item in data:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip().lower()
        if name not in INSIGHT_METRICS:
            continue
        seen += 1
        val = extract_metric_value(item)
        if val > 0:
            acc[name] = max(int(acc.get(name, 0) or 0), val)
            if name in {"views", "plays"}:
                positive_play += 1
        else:
            acc.setdefault(name, 0)
    if positive_play:
        v = max(int(acc.get("views", 0) or 0), int(acc.get("plays", 0) or 0))
        acc["views"] = v
        acc["plays"] = v
    return positive_play, seen


def probe_media_insights(
    media_id: str,
    token: str,
    fetch: Callable[[str, dict[str, Any]], tuple[int, dict[str, Any], str]] | None = None,
) -> dict[str, Any]:
    """Probe IG Reel insights batch-first then metric-by-metric; zero-safe & version tolerant."""
    http_get = fetch or (lambda url, params: _http_json(url, params, timeout=20))
    values: dict[str, int] = {}
    errors: list[str] = []
    saw_200_data = False
    stop = False

    def _try(metrics_csv: str, *, require_period: bool) -> int:
        nonlocal saw_200_data
        params: dict[str, Any] = {"metric": metrics_csv, "access_token": token}
        if require_period:
            params["period"] = "lifetime"
        code, payload, text = http_get(f"{GRAPH}/{media_id}/insights", params)
        if code == 200 and isinstance(payload.get("data"), list) and payload.get("data"):
            saw_200_data = True
            pos_play, _seen = merge_insight_payload(values, payload)
            return pos_play
        if code != 200:
            errors.append(f"{metrics_csv}: HTTP {code} {str(text or '')[:120]}")
        return 0

    for require_period in (True, False):
        for metrics_csv in BATCH_INSIGHT_QUERIES:
            if _try(metrics_csv, require_period=require_period) > 0:
                stop = True
                break
        if stop:
            break
    if not stop:
        # Metric-by-metric fallback so one unsupported/renamed metric cannot hide the rest.
        for require_period in (True, False):
            for metric in INSIGHT_METRICS:
                if _try(metric, require_period=require_period) > 0:
                    stop = True
            if stop:
                break
    return {
        "values": values,
        "saw_200_data": saw_200_data,
        "positive_plays": max(int(values.get("views", 0) or 0), int(values.get("plays", 0) or 0)),
        "errors": errors[-4:],
    }


def check_youtube() -> None:
    print("\n=== YOUTUBE ===")
    missing = [n for n in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN") if not present(n)]
    if missing:
        print("Missing secrets:", ", ".join(missing))
        results.append(("YouTube views", "FAIL - secrets missing: " + ", ".join(missing)))
        return
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
    except Exception as exc:
        print("Google libraries not installed:", short(exc))
        results.append(("YouTube views", "FAIL - libraries missing"))
        return
    try:
        creds = Credentials(
            token=None,
            refresh_token=os.environ["YT_REFRESH_TOKEN"].strip(),
            token_uri="https://oauth2.googleapis.com/token",
            client_id=os.environ["YT_CLIENT_ID"].strip(),
            client_secret=os.environ["YT_CLIENT_SECRET"].strip(),
        )
        creds.refresh(Request())
        print("Token refresh: OK")
    except Exception as exc:
        print("Token refresh FAILED:", short(exc))
        results.append(("YouTube views", "FAIL - refresh token rejected (create a new one with src/get_yt_token.py)"))
        return
    try:
        code, info, _ = _http_json("https://oauth2.googleapis.com/tokeninfo", {"access_token": creds.token}, timeout=15)
        if code != 200:
            raise RuntimeError(f"tokeninfo HTTP {code}")
        scopes = [s.rsplit("/", 1)[-1] for s in str(info.get("scope", "")).split()]
        print("Scopes granted to this token:", scopes)
        if not any(s in ("youtube.readonly", "youtube", "youtube.force-ssl") for s in scopes):
            print("PROBLEM: token has no read scope, so views cannot be read.")
            results.append(("YouTube views", "FAIL - token has no youtube.readonly scope; create a new refresh token"))
            return
    except Exception as exc:
        print("Could not read token scopes:", short(exc))
    try:
        yt = build("youtube", "v3", credentials=creds)
        ch = yt.channels().list(part="snippet,statistics,contentDetails", mine=True).execute()
        items = ch.get("items") or []
        if not items:
            print("No channel found for this token.")
            results.append(("YouTube views", "FAIL - token has no channel"))
            return
        c = items[0]
        st = c.get("statistics", {})
        print(f"Channel: {c['snippet']['title']} | subscribers={st.get('subscriberCount')} | videos={st.get('videoCount')} | total views={st.get('viewCount')}")
        pl = c["contentDetails"]["relatedPlaylists"]["uploads"]
        up = yt.playlistItems().list(part="snippet", playlistId=pl, maxResults=10).execute()
        ids = [i["snippet"]["resourceId"]["videoId"] for i in up.get("items", [])]
        vids = yt.videos().list(part="snippet,statistics", id=",".join(ids)).execute().get("items", []) if ids else []
        print("Latest uploads (views | likes | title):")
        for v in vids:
            s = v.get("statistics", {})
            print(f"  {s.get('viewCount', '?'):>7} | {s.get('likeCount', '?'):>5} | {v['snippet']['title'][:55]}")
        results.append(("YouTube views", f"OK - read {len(vids)} videos"))
    except Exception as exc:
        print("YouTube API call FAILED:", short(exc))
        results.append(("YouTube views", "FAIL - " + short(exc)[:120]))


def check_local_data() -> None:
    print("\n=== WHAT THE BRAIN HAS SAVED ===")
    for base in (ROOT / "data", ROOT / "ai-shorts-office" / "data"):
        perf = base / "performance.json"
        if not perf.exists():
            continue
        try:
            videos = json.loads(perf.read_text(encoding="utf-8")).get("videos", [])
            live = [v for v in videos if v.get("youtube_id") and not str(v["youtube_id"]).startswith("dryrun_")]
            with_views = [v for v in live if int(v.get("yt_views", 0) or 0) > 0]
            print(f"{perf.relative_to(ROOT)}: {len(videos)} rows, {len(live)} live, {len(with_views)} with views > 0")
            results.append(("Saved performance data", f"{len(live)} live videos, {len(with_views)} with views"))
        except Exception as exc:
            print("Could not read performance.json:", short(exc))
        brain = base / "brain.json"
        if brain.exists():
            try:
                cb = json.loads(brain.read_text(encoding="utf-8")).get("central_brain", {})
                print("Brain baseline views:", cb.get("channel_baseline_views"), "| winning genres:", cb.get("winning_genres"))
            except Exception as exc:
                print("Could not read brain.json:", short(exc))
        return
    print("No data/performance.json found in this checkout.")
    results.append(("Saved performance data", "not found"))


def check_instagram() -> None:
    print("\n=== INSTAGRAM ===")
    missing = [n for n in ("IG_ACCESS_TOKEN", "IG_USER_ID") if not present(n)]
    if missing:
        print("Missing secrets:", ", ".join(missing))
        results.append(("Instagram insights", "FAIL - secrets missing: " + ", ".join(missing)))
        return
    token, uid = os.environ["IG_ACCESS_TOKEN"].strip(), os.environ["IG_USER_ID"].strip()
    code, payload, text = _http_json(
        f"{GRAPH}/{uid}/media",
        {"fields": "id,media_product_type,timestamp,permalink", "limit": 5, "access_token": token},
        timeout=20,
    )
    if code != 200:
        print(f"Media list FAILED: HTTP {code}: {str(text)[:240]}")
        results.append(("Instagram insights", f"FAIL - media list HTTP {code} (token expired or wrong account id?)"))
        return
    media = payload.get("data", []) if isinstance(payload.get("data"), list) else []
    print(f"Recent media found: {len(media)}")
    readable = 0
    with_views = 0
    for m in media[:3]:
        result = probe_media_insights(str(m.get("id", "")), token)
        label = str(m.get("permalink") or m.get("id") or "")[:60]
        if result["saw_200_data"]:
            readable += 1
            vals = result["values"]
            print(f"  {label} -> {vals}")
            if result["positive_plays"] > 0:
                with_views += 1
            else:
                print("    (HTTP 200 but zero views/plays across batch + metric-by-metric probes; not counted as a failure)")
        else:
            err = "; ".join(result["errors"]) or "no insight payload returned"
            print(f"  insights FAILED for {m.get('id')}: {err[:240]}")
    if readable:
        if with_views:
            results.append(("Instagram insights", f"OK - {with_views}/{readable} readable Reel(s) returned positive views/plays"))
        else:
            results.append(("Instagram insights", "OK (warning) - insights readable but views/plays are zero; check Graph API metric names/permissions"))
    else:
        results.append(("Instagram insights", "FAIL - media readable but insights blocked (token needs instagram_manage_insights permission)"))


def main() -> int:
    check_youtube()
    check_local_data()
    check_instagram()
    print("\n=== SUMMARY ===")
    for name, status in results:
        print(f"{name}: {status}")
    # Fail loudly: a green run must mean views/insights are actually readable.
    return 1 if any(status.startswith("FAIL") for _, status in results) else 0


if __name__ == "__main__":
    sys.exit(main())
