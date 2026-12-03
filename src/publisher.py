"""Employee 6: Publisher — YouTube Shorts (refresh token) + Cloudflare R2 + Instagram Reels."""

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

from .state import add_dashboard_alert, post_board_message, read_board_messages, update_agent_state

YT_SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
IG_GRAPH_BASE = "https://graph.facebook.com/v21.0"


def _upload_youtube(video_path: Path, script_data: dict[str, Any]) -> tuple[str, str]:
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
    yt = build("youtube", "v3", credentials=creds)

    tags = [t.lstrip("#") for t in (script_data.get("hashtags") or [])]
    body = {
        "snippet": {
            "title": str(script_data["title"])[:95],
            "description": str(script_data["caption"])[:4800],
            "tags": tags[:12],
            "categoryId": "28",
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
    return vid_id, f"https://youtube.com/shorts/{vid_id}"


def _upload_to_r2(video_path: Path, video_id: str) -> str:
    acct = os.getenv("R2_ACCOUNT_ID", "").strip()
    ak = os.getenv("R2_ACCESS_KEY_ID", "").strip()
    sk = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
    bucket = os.getenv("R2_BUCKET_NAME", "").strip()
    pub_base = os.getenv("R2_PUBLIC_BASE_URL", "").strip().rstrip("/")
    if not (acct and ak and sk and bucket and pub_base) or "your_" in acct:
        raise RuntimeError("Missing Cloudflare R2 secrets for Instagram public video URL.")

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


def _upload_instagram(video_path: Path, script_data: dict[str, Any], video_id: str) -> tuple[str, str]:
    token = os.getenv("IG_ACCESS_TOKEN", "").strip()
    ig_uid = os.getenv("IG_USER_ID", "").strip()
    if not (token and ig_uid) or "your_" in token:
        raise RuntimeError("Missing Instagram secrets (IG_ACCESS_TOKEN, IG_USER_ID).")

    public_mp4_url = _upload_to_r2(video_path, video_id)
    caption = f"{script_data['title']}\n\n{script_data['caption']}"[:2100]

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
    create.raise_for_status()
    creation_id = create.json()["id"]

    for _ in range(18):
        time.sleep(5)
        st = requests.get(
            f"{IG_GRAPH_BASE}/{creation_id}",
            params={"fields": "status_code", "access_token": token},
            timeout=20,
        )
        st.raise_for_status()
        code = st.json().get("status_code")
        if code == "FINISHED":
            break
        if code == "ERROR":
            raise RuntimeError("Instagram Graph API failed processing Reel video.")

    pub = requests.post(
        f"{IG_GRAPH_BASE}/{ig_uid}/media_publish",
        params={"creation_id": creation_id, "access_token": token},
        timeout=30,
    )
    pub.raise_for_status()
    ig_id = str(pub.json()["id"])
    return ig_id, f"https://www.instagram.com/reel/{ig_id}/"


def publish_video(
    cfg: dict[str, Any],
    script_data: dict[str, Any],
    video_path: Path,
    video_id: str,
    allow_instagram: bool = True,
) -> dict[str, Any]:
    start = time.perf_counter()
    update_agent_state("publisher", "working", f"Publishing {video_id}", "Checking dry_run & platform settings...")
    _ = read_board_messages("publisher", days=7)

    dry_run = bool(cfg.get("dry_run", True))
    platforms = cfg.get("platforms", {})
    do_yt = bool(platforms.get("youtube", True))
    do_ig = bool(platforms.get("instagram", True)) and allow_instagram

    result = {
        "dry_run": dry_run,
        "youtube_id": "",
        "youtube_url": "",
        "instagram_id": "",
        "instagram_url": "",
        "errors": [],
    }

    if dry_run:
        result["youtube_id"] = f"dryrun_yt_{video_id}"
        result["youtube_url"] = f"#dry-run-yt-{video_id}"
        if do_ig:
            result["instagram_id"] = f"dryrun_ig_{video_id}"
            result["instagram_url"] = f"#dry-run-ig-{video_id}"
        post_board_message(
            "publisher",
            "manager",
            "info",
            f"Dry-run completed for {video_id} (video verified locally, nothing uploaded publicly).",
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

    if do_yt:
        try:
            yt_id, yt_url = _upload_youtube(video_path, script_data)
            result["youtube_id"] = yt_id
            result["youtube_url"] = yt_url
        except Exception as exc:
            err = f"YouTube upload failed for {video_id}: {exc}"
            result["errors"].append(err)
            add_dashboard_alert("red", f"YouTube Upload Blocked ({video_id})", "Refresh YT_REFRESH_TOKEN in GitHub Secrets and re-run.")

    if do_ig:
        try:
            ig_id, ig_url = _upload_instagram(video_path, script_data, video_id)
            result["instagram_id"] = ig_id
            result["instagram_url"] = ig_url
        except Exception as exc:
            err = f"Instagram upload failed for {video_id}: {exc}"
            result["errors"].append(err)
            add_dashboard_alert("red", f"Instagram Upload Blocked ({video_id})", "Renew IG_ACCESS_TOKEN or check R2 public URL in GitHub Secrets.")

    status = "done" if not result["errors"] else "failed"
    summary = (
        f"YouTube={result['youtube_url'] or 'skipped'}, Instagram={result['instagram_url'] or 'skipped'}"
        if not result["errors"]
        else "; ".join(result["errors"])
    )
    post_board_message("publisher", "manager", "warning" if result["errors"] else "info", summary, video_id=video_id)
    update_agent_state("publisher", status, f"Published {video_id}", summary, time_taken_sec=time.perf_counter() - start)
    return result
