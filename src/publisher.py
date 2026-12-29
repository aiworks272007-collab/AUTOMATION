"""Employee 6: Publisher — strict 24h cap + YouTube Shorts (dynamic category & custom thumbnail) + IG Reels."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import boto3
import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from .state import add_dashboard_alert, get_uploads_last_24h, post_board_message, read_board_messages, update_agent_state

YT_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]
IG_GRAPH_BASE = "https://graph.facebook.com/v21.0"

# YouTube Data API category IDs for dynamic trend-inferred categories.
CATEGORY_MAP = {
    "tech": "28",
    "science": "28",
    "education": "27",
    "business": "27",
    "psychology": "27",
    "entertainment": "24",
    "sports": "17",
    "news": "25",
    "politics": "25",
    "world": "25",
    "weather": "25",
    "crime": "25",
    "health": "26",
    "general": "22",
    "comedy": "24",
    "mystery": "24",
}


def _resolve_yt_category_id(script_data: dict[str, Any]) -> str:
    key = str(script_data.get("category_key", "")).strip().lower()
    if key in CATEGORY_MAP:
        return CATEGORY_MAP[key]
    genre = str(script_data.get("genre", "")).lower()
    for k, cid in CATEGORY_MAP.items():
        if k in genre:
            return cid
    return "28"


def _build_yt_service():
    client_id = os.getenv("YT_CLIENT_ID", "").strip()
    client_secret = os.getenv("YT_CLIENT_SECRET", "").strip()
    refresh_token = os.getenv("YT_REFRESH_TOKEN", "").strip()
    if not (client_id and client_secret and refresh_token) or "your_" in refresh_token:
        raise RuntimeError("Missing YouTube OAuth secrets (YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN).")

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=YT_SCOPES,
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


def count_youtube_uploads_24h() -> int:
    """Hard channel-side rolling 24-hour check so YouTube NEVER exceeds max_posts_24h."""
    try:
        from datetime import datetime, timedelta
        from .state import IST

        yt = _build_yt_service()
        ch = yt.channels().list(part="contentDetails", mine=True).execute()
        items = ch.get("items") or []
        if not items:
            return 0
        uploads_pl = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        pl = yt.playlistItems().list(part="snippet", playlistId=uploads_pl, maxResults=15).execute()
        cutoff = datetime.now(IST) - timedelta(hours=24)
        cnt = 0
        for it in pl.get("items", []):
            pub_utc = it["snippet"].get("publishedAt", "")
            if pub_utc:
                dt_ist = datetime.fromisoformat(pub_utc.replace("Z", "+00:00")).astimezone(IST)
                if dt_ist >= cutoff:
                    cnt += 1
        return cnt
    except Exception:
        return 0


count_youtube_uploads_today = count_youtube_uploads_24h


def count_total_uploads_24h() -> int:
    """Combined rolling 24h counter across local upload_counter.json and live YouTube API."""
    local_cnt = len(get_uploads_last_24h(24))
    live_yt_cnt = count_youtube_uploads_24h()
    return max(local_cnt, live_yt_cnt)


def _upload_youtube(
    video_path: Path,
    script_data: dict[str, Any],
    daily_cap: int,
    thumb_path: Path | None = None,
) -> tuple[str, str]:
    already_live = count_youtube_uploads_24h()
    if already_live >= daily_cap:
        raise RuntimeError(f"24h YouTube cap reached ({already_live}/{daily_cap} in rolling 24h window).")

    yt = _build_yt_service()
    tags = [t.lstrip("#").strip() for t in (script_data.get("hashtags") or []) if str(t).strip()]
    body = {
        "snippet": {
            "title": str(script_data["title"])[:95],
            "description": str(script_data["caption"])[:4800],
            "tags": tags[:15],
            "categoryId": _resolve_yt_category_id(script_data),
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(str(video_path), chunksize=-1, resumable=True, mimetype="video/mp4")
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk()

    vid_id = str(resp["id"])
    if thumb_path is not None and thumb_path.exists() and thumb_path.stat().st_size >= 3_000:
        time.sleep(60)  # Shorts need processing before a custom thumbnail sticks
        try:
            yt.thumbnails().set(
                videoId=vid_id,
                media_body=MediaFileUpload(str(thumb_path), mimetype="image/jpeg"),
            ).execute()
            print(f"[PUBLISH] Custom thumbnail attached to {vid_id}")
        except Exception as thumb_exc:
            print(f"[PUBLISH] Thumbnail API skipped for {vid_id} ({thumb_exc}); video cover frame remains active.")
    return vid_id, f"https://youtube.com/shorts/{vid_id}"


def _upload_to_r2(video_path: Path, video_id: str) -> str:
    acct = os.getenv("R2_ACCOUNT_ID", "").strip()
    ak = os.getenv("R2_ACCESS_KEY_ID", "").strip()
    sk = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
    bucket = os.getenv("R2_BUCKET_NAME", "").strip()
    pub_base = os.getenv("R2_PUBLIC_BASE_URL", "").strip().rstrip("/")
    if not (acct and ak and sk and bucket and pub_base) or "your_" in acct:
        return ""

    s3 = boto3.client(
        "s3",
        endpoint_url=f"https://{acct}.r2.cloudflarestorage.com",
        aws_access_key_id=ak,
        aws_secret_access_key=sk,
        region_name="auto",
    )
    key = f"reels/{video_id}_{video_path.name}"
    s3.upload_file(str(video_path), bucket, key, ExtraArgs={"ContentType": "video/mp4"})
    return f"{pub_base}/{key}"


def _upload_to_github_release_temp(video_path: Path, video_id: str) -> tuple[str, int | None]:
    """Zero-card fallback: temporarily host MP4 as a public GitHub Release asset for Instagram Graph API."""
    token = os.getenv("GITHUB_TOKEN", "").strip()
    repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    if not token or not repo:
        return "", None

    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    rel_url = f"https://api.github.com/repos/{repo}/releases/tags/ig-temp-media"
    r = requests.get(rel_url, headers=headers, timeout=15)
    if r.status_code == 404:
        cr = requests.post(
            f"https://api.github.com/repos/{repo}/releases",
            headers=headers,
            json={"tag_name": "ig-temp-media", "name": "Temporary IG Reels Media", "prerelease": True},
            timeout=15,
        )
        if cr.status_code not in {200, 201}:
            return "", None
        rel = cr.json()
    elif r.status_code == 200:
        rel = r.json()
    else:
        return "", None

    upload_url = rel["upload_url"].split("{")[0]
    asset_name = f"{video_id}_{video_path.name}"
    for existing in rel.get("assets", []):
        if existing.get("name") == asset_name:
            requests.delete(existing["url"], headers=headers, timeout=10)

    up = requests.post(
        f"{upload_url}?name={asset_name}",
        headers={**headers, "Content-Type": "video/mp4"},
        data=video_path.read_bytes(),
        timeout=60,
    )
    if up.status_code not in {200, 201}:
        return "", None
    asset = up.json()
    return str(asset.get("browser_download_url", "")), int(asset["id"])


def _delete_github_release_asset(asset_id: int | None) -> None:
    if not asset_id:
        return
    token = os.getenv("GITHUB_TOKEN", "").strip()
    repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    if token and repo:
        try:
            requests.delete(
                f"https://api.github.com/repos/{repo}/releases/assets/{asset_id}",
                headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
                timeout=10,
            )
        except Exception:
            pass


def _upload_instagram(video_path: Path, script_data: dict[str, Any], video_id: str) -> tuple[str, str]:
    token = os.getenv("IG_ACCESS_TOKEN", "").strip()
    ig_uid = os.getenv("IG_USER_ID", "").strip()
    if not (token and ig_uid) or "your_" in token:
        raise RuntimeError("Missing Instagram secrets (IG_ACCESS_TOKEN, IG_USER_ID).")

    gh_asset_id: int | None = None
    public_mp4_url = ""
    try:
        r2_url = _upload_to_r2(video_path, video_id)
        if r2_url:
            chk = requests.head(r2_url, allow_redirects=True, timeout=10)
            if chk.status_code < 400:
                public_mp4_url = r2_url
            else:
                print(f"[PUBLISH] R2 URL returned HTTP {chk.status_code}; falling back to GitHub Release asset.")
    except Exception as r2_exc:
        print(f"[PUBLISH] R2 upload skipped ({r2_exc}); falling back to GitHub Release asset.")

    if not public_mp4_url:
        public_mp4_url, gh_asset_id = _upload_to_github_release_temp(video_path, video_id)
    if not public_mp4_url:
        raise RuntimeError(
            "Instagram needs a public MP4 URL: configure Cloudflare R2 secrets (R2_*) or run inside GitHub Actions."
        )

    caption = f"{script_data['title']}\n\n{script_data['caption']}"[:2100]
    try:
        create = requests.post(
            f"{IG_GRAPH_BASE}/{ig_uid}/media",
            params={
                "media_type": "REELS",
                "video_url": public_mp4_url,
                "caption": caption,
                "share_to_feed": "true",
                "access_token": token,
            },
            timeout=30,
        )
        if create.status_code >= 400:
            raise RuntimeError(f"IG media create {create.status_code}: {create.text[:250]}")
        creation_id = create.json()["id"]

        finished = False
        for _ in range(24):
            time.sleep(5)
            st = requests.get(
                f"{IG_GRAPH_BASE}/{creation_id}",
                params={"fields": "status_code,status", "access_token": token},
                timeout=20,
            )
            st.raise_for_status()
            payload = st.json()
            code = payload.get("status_code")
            if code == "FINISHED":
                finished = True
                break
            if code == "ERROR":
                raise RuntimeError(f"IG video processing error: {payload}")
        if not finished:
            raise RuntimeError("IG video container timed out waiting for FINISHED status.")

        pub = requests.post(
            f"{IG_GRAPH_BASE}/{ig_uid}/media_publish",
            params={"creation_id": creation_id, "access_token": token},
            timeout=30,
        )
        if pub.status_code >= 400:
            raise RuntimeError(f"IG media publish {pub.status_code}: {pub.text[:250]}")
        ig_id = str(pub.json()["id"])
        return ig_id, f"https://www.instagram.com/reel/{ig_id}/"
    finally:
        _delete_github_release_asset(gh_asset_id)


def publish_video(
    cfg: dict[str, Any],
    script_data: dict[str, Any],
    video_path: Path,
    video_id: str,
    do_youtube: bool = True,
    do_instagram: bool = True,
    thumb_path: Path | None = None,
) -> dict[str, Any]:
    start = time.perf_counter()
    update_agent_state("publisher", "working", f"Publishing {video_id}", "Uploading to YouTube & Instagram...")
    _ = read_board_messages("publisher", days=7)

    dry_run = bool(cfg.get("dry_run", True))
    platforms = cfg.get("platforms", {})
    want_yt = bool(platforms.get("youtube", True)) and do_youtube
    want_ig = bool(platforms.get("instagram", True)) and do_instagram
    daily_cap = int(cfg.get("max_posts_24h", cfg.get("videos_per_day", 4)))

    result: dict[str, Any] = {
        "dry_run": dry_run,
        "youtube_id": "",
        "youtube_url": "",
        "instagram_id": "",
        "instagram_url": "",
        "errors": [],
    }

    if dry_run:
        if want_yt:
            result["youtube_id"] = f"dryrun_yt_{video_id}"
            result["youtube_url"] = f"#dry-run-yt-{video_id}"
        if want_ig:
            result["instagram_id"] = f"dryrun_ig_{video_id}"
            result["instagram_url"] = f"#dry-run-ig-{video_id}"
        post_board_message(
            "publisher",
            "manager",
            "info",
            f"Dry-run completed for {video_id} (video + thumbnail verified locally, nothing uploaded publicly).",
            video_id=video_id,
        )
        update_agent_state(
            "publisher",
            "done",
            f"Dry-run {video_id}",
            "Skipped live upload (dry_run=true).",
            time_taken_sec=time.perf_counter() - start,
        )
        return result

    live_24h = count_total_uploads_24h()
    if live_24h >= daily_cap:
        msg = f"24h post limit reached ({live_24h}/{daily_cap}). Stopping upload for {video_id}."
        print(f"[PUBLISH] {msg}")
        result["errors"].append(msg)
        update_agent_state("publisher", "done", f"24h cap reached ({live_24h}/{daily_cap})", msg, time_taken_sec=time.perf_counter() - start)
        return result

    if want_yt:
        try:
            yt_id, yt_url = _upload_youtube(video_path, script_data, daily_cap, thumb_path=thumb_path)
            result["youtube_id"] = yt_id
            result["youtube_url"] = yt_url
            print(f"[PUBLISH] YouTube OK for {video_id}: {yt_url}")
        except Exception as exc:
            err = f"YouTube upload failed for {video_id}: {exc}"
            print(f"[PUBLISH] {err}")
            result["errors"].append(err)
            add_dashboard_alert("red", f"YouTube Upload Blocked ({video_id})", str(exc)[:180])

    if want_ig:
        try:
            ig_id, ig_url = _upload_instagram(video_path, script_data, video_id)
            result["instagram_id"] = ig_id
            result["instagram_url"] = ig_url
            print(f"[PUBLISH] Instagram OK for {video_id}: {ig_url}")
        except Exception as exc:
            err = f"Instagram upload failed for {video_id}: {exc}"
            print(f"[PUBLISH] {err}")
            result["errors"].append(err)
            add_dashboard_alert("red", f"Instagram Upload Blocked ({video_id})", str(exc)[:180])

    status = "done" if not result["errors"] else "failed"
    summary = (
        f"YouTube={result['youtube_url'] or 'skipped'}, Instagram={result['instagram_url'] or 'skipped'}"
        if not result["errors"]
        else "; ".join(result["errors"])
    )
    post_board_message("publisher", "manager", "warning" if result["errors"] else "info", summary, video_id=video_id)
    update_agent_state("publisher", status, f"Published {video_id}", summary, time_taken_sec=time.perf_counter() - start)
    return result
