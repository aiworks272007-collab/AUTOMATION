"""Manual health check: can this repo read YouTube views and Instagram insights?

Run it from GitHub Actions ("Check Views Sync (manual)"). It prints the exact reason when
something fails. It never prints secret values and never changes any data.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
GRAPH = "https://graph.facebook.com/v21.0"
results: list[tuple[str, str]] = []


def short(exc: Exception) -> str:
    return f"{type(exc).__name__}: {str(exc)[:220]}"


def present(name: str) -> bool:
    val = os.getenv(name, "").strip()
    return bool(val) and "your_" not in val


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
        info = requests.get("https://oauth2.googleapis.com/tokeninfo", params={"access_token": creds.token}, timeout=15).json()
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
    try:
        r = requests.get(f"{GRAPH}/{uid}/media", params={"fields": "id,media_product_type,timestamp,permalink", "limit": 5, "access_token": token}, timeout=20)
        if r.status_code != 200:
            print(f"Media list FAILED: HTTP {r.status_code}: {r.text[:240]}")
            results.append(("Instagram insights", f"FAIL - media list HTTP {r.status_code} (token expired or wrong account id?)"))
            return
        media = r.json().get("data", [])
        print(f"Recent media found: {len(media)}")
        ok_any = False
        for m in media[:3]:
            done = False
            for metrics in ("views,reach,likes,comments", "plays,reach,likes,comments"):
                ir = requests.get(f"{GRAPH}/{m['id']}/insights", params={"metric": metrics, "access_token": token}, timeout=20)
                if ir.status_code == 200:
                    vals = {d["name"]: (d.get("values") or [{}])[0].get("value") for d in ir.json().get("data", [])}
                    print(f"  {m.get('permalink', m['id'])[:60]} -> {vals}")
                    ok_any = done = True
                    break
                last = f"HTTP {ir.status_code}: {ir.text[:200]}"
            if not done:
                print(f"  insights FAILED for {m['id']}: {last}")
        results.append(("Instagram insights", "OK" if ok_any else "FAIL - media readable but insights blocked (token needs instagram_manage_insights permission)"))
    except Exception as exc:
        print("Instagram check FAILED:", short(exc))
        results.append(("Instagram insights", "FAIL - " + short(exc)[:120]))


def main() -> int:
    check_youtube()
    check_local_data()
    check_instagram()
    print("\n=== SUMMARY ===")
    for name, status in results:
        print(f"{name}: {status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
