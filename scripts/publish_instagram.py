"""Isolated Original IG Reels Publisher — enforces MAX_DAILY_POSTS=2, original-only policy guard & IG Graph publish."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.ig_common import (  # noqa: E402
    IG_GRAPH_BASE,
    MAX_DAILY_POSTS,
    POSTED_HISTORY_FILE,
    RENDERED_FILE,
    clean_hashtags,
    ensure_ig_dirs,
    http_request,
    now_ist_iso,
    read_json,
    today_ist_str,
    write_json,
)
from scripts.ig_policy_guard import audit_reel_candidate  # noqa: E402

TEMP_RELEASE_TAG = "ig-reels-temp"


def _build_original_caption(cand: dict[str, Any]) -> str:
    body = str(cand.get("post_caption") or cand.get("hook_caption") or cand.get("topic") or "Wait till the end!").strip()
    tags = clean_hashtags(cand.get("hashtags"))
    tag_line = " ".join(tags)
    return f"{body}\n\n{tag_line}"[:2100]


def _upload_to_r2_optional(video_path: Path, clip_id: str) -> str:
    acct = os.getenv("R2_ACCOUNT_ID", "").strip()
    ak = os.getenv("R2_ACCESS_KEY_ID", "").strip()
    sk = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
    bucket = os.getenv("R2_BUCKET_NAME", "").strip()
    pub_base = os.getenv("R2_PUBLIC_BASE_URL", "").strip().rstrip("/")
    if not (acct and ak and sk and bucket and pub_base) or "your_" in acct:
        return ""
    try:
        import boto3  # type: ignore

        s3 = boto3.client(
            "s3",
            endpoint_url=f"https://{acct}.r2.cloudflarestorage.com",
            aws_access_key_id=ak,
            aws_secret_access_key=sk,
            region_name="auto",
        )
        key = f"ig_reels/{clip_id}.mp4"
        s3.upload_file(str(video_path), bucket, key, ExtraArgs={"ContentType": "video/mp4"})
        return f"{pub_base}/{key}"
    except Exception:
        return ""


def _upload_to_github_release_temp(video_path: Path, clip_id: str) -> tuple[str, int]:
    token = os.getenv("GITHUB_TOKEN", "").strip()
    repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    if not token or not repo:
        raise RuntimeError("GITHUB_TOKEN and GITHUB_REPOSITORY (or R2_* secrets) are required to host temp Reel MP4 URL.")

    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    rel_url = f"https://api.github.com/repos/{repo}/releases/tags/{TEMP_RELEASE_TAG}"
    code, raw = http_request("GET", rel_url, headers=headers, timeout=15)
    if code == 404:
        cc, craw = http_request(
            "POST",
            f"https://api.github.com/repos/{repo}/releases",
            headers=headers,
            json_body={"tag_name": TEMP_RELEASE_TAG, "name": "Temp IG Reels Hosting", "prerelease": True},
            timeout=15,
        )
        if cc not in {200, 201}:
            raise RuntimeError(f"Failed creating temp GH release ({cc}): {craw.decode('utf-8', 'ignore')[:200]}")
        rel = json.loads(craw.decode("utf-8"))
    elif code == 200:
        rel = json.loads(raw.decode("utf-8"))
    else:
        raise RuntimeError(f"GitHub release lookup failed ({code}): {raw.decode('utf-8', 'ignore')[:200]}")

    upload_url = rel["upload_url"].split("{")[0]
    asset_name = f"{clip_id}.mp4"
    for existing in rel.get("assets", []):
        if existing.get("name") == asset_name:
            http_request("DELETE", existing["url"], headers=headers, timeout=10)

    up_code, up_raw = http_request(
        "POST",
        f"{upload_url}?name={asset_name}",
        headers={**headers, "Content-Type": "video/mp4"},
        data=video_path.read_bytes(),
        timeout=90,
    )
    if up_code not in {200, 201}:
        raise RuntimeError(f"Temp GH asset upload failed ({up_code}): {up_raw.decode('utf-8', 'ignore')[:200]}")
    asset = json.loads(up_raw.decode("utf-8"))
    return str(asset["browser_download_url"]), int(asset["id"])


def _delete_github_release_asset(asset_id: int | None) -> None:
    if not asset_id:
        return
    token = os.getenv("GITHUB_TOKEN", "").strip()
    repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    if token and repo:
        try:
            http_request(
                "DELETE",
                f"https://api.github.com/repos/{repo}/releases/assets/{asset_id}",
                headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
                timeout=12,
            )
        except Exception:
            pass


def _publish_to_ig_graph(video_path: Path, clip_id: str, caption: str) -> tuple[str, str]:
    ig_uid = os.getenv("IG_USER_ID", "").strip()
    token = os.getenv("IG_ACCESS_TOKEN", "").strip()
    if not ig_uid or not token or "your_" in token:
        raise RuntimeError("Missing IG_USER_ID or IG_ACCESS_TOKEN in GitHub Secrets.")

    asset_id: int | None = None
    try:
        public_url = _upload_to_r2_optional(video_path, clip_id)
        if not public_url:
            public_url, asset_id = _upload_to_github_release_temp(video_path, clip_id)

        cc, craw = http_request(
            "POST",
            f"{IG_GRAPH_BASE}/{ig_uid}/media",
            params={
                "media_type": "REELS",
                "video_url": public_url,
                "caption": caption,
                "share_to_feed": "true",
                "access_token": token,
            },
            timeout=30,
        )
        if cc >= 400:
            raise RuntimeError(f"IG /{ig_uid}/media error {cc}: {craw.decode('utf-8', 'ignore')[:300]}")
        creation_id = str(json.loads(craw.decode("utf-8"))["id"])

        # Poll the SAME container (creation_id) with backoff for up to ~10
        # minutes: slow IG processing must not lose an approved reel, and
        # reusing the container id means no duplicate publish.
        finished = False
        delay = 5
        waited = 0
        transient_errors = 0
        while waited < 600:
            time.sleep(delay)
            waited += delay
            try:
                sc, sraw = http_request(
                    "GET",
                    f"{IG_GRAPH_BASE}/{creation_id}",
                    params={"fields": "status_code,status", "access_token": token},
                    timeout=20,
                )
            except Exception as exc:  # transient network error: keep polling
                transient_errors += 1
                print(f"[IG-PUBLISH] status check error ({transient_errors}): {exc}; retrying container {creation_id}")
                if transient_errors > 6:
                    raise
                delay = min(delay * 2, 30)
                continue
            if sc >= 400:
                transient_errors += 1
                print(f"[IG-PUBLISH] status check HTTP {sc} ({transient_errors}); retrying container {creation_id}")
                if transient_errors > 6:
                    raise RuntimeError(f"IG status check failed ({sc}): {sraw.decode('utf-8', 'ignore')[:200]}")
                delay = min(delay * 2, 30)
                continue
            transient_errors = 0
            payload = json.loads(sraw.decode("utf-8"))
            code = payload.get("status_code")
            print(f"[IG-PUBLISH] container {creation_id} status={code} waited={waited}s")
            if code == "FINISHED":
                finished = True
                break
            if code in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"IG container processing failed: {payload}")
            delay = min(delay + 5, 30)
        if not finished:
            raise RuntimeError(
                f"IG container {creation_id} timed out after {waited}s before FINISHED; "
                "container not re-created, so no duplicate was published."
            )

        pc, praw = http_request(
            "POST",
            f"{IG_GRAPH_BASE}/{ig_uid}/media_publish",
            params={"creation_id": creation_id, "access_token": token},
            timeout=30,
        )
        if pc >= 400:
            raise RuntimeError(f"IG /{ig_uid}/media_publish error {pc}: {praw.decode('utf-8', 'ignore')[:300]}")
        ig_id = str(json.loads(praw.decode("utf-8"))["id"])
        return ig_id, f"https://www.instagram.com/reel/{ig_id}/"
    finally:
        _delete_github_release_asset(asset_id)


def run_publish(dry_run: bool = False) -> dict[str, Any]:
    if not dry_run:
        ensure_ig_dirs()
    today = today_ist_str()
    history = read_json(POSTED_HISTORY_FILE, {"posts": []})
    posts = list(history.get("posts") or [])
    today_posts = [p for p in posts if p.get("date") == today and not p.get("dry_run")]

    if not dry_run and len(today_posts) >= MAX_DAILY_POSTS:
        print(f"[IG-PUBLISH] MAX_DAILY_POSTS={MAX_DAILY_POSTS} already reached for {today}. Skipping.")
        return {"status": "cap_reached", "today_count": len(today_posts)}

    rendered_doc = read_json(RENDERED_FILE, None)
    if not rendered_doc:
        raise FileNotFoundError("ig_data/rendered_candidates.json not found. Run ig_reel_renderer.py first.")

    rendered = rendered_doc.get("rendered", [])
    posted_clip_ids = {str(p.get("clip_id", "")) for p in posts if not p.get("dry_run")}
    posted_source_ids = {str(p.get("source_id", "")) for p in posts if not p.get("dry_run")}

    chosen: dict[str, Any] | None = None
    chosen_path: Path | None = None
    chosen_metrics: dict[str, Any] = {}

    for cand in rendered:
        cid = str(cand.get("clip_id", ""))
        sid = str(cand.get("source_id", ""))
        mp4_path = ROOT_DIR / str(cand.get("rendered_mp4", ""))
        # Mirror live duplicate history even in dry-run so previews match real eligibility.
        if cid in posted_clip_ids or (sid and sid in posted_source_ids):
            print(f"[IG-PUBLISH] Skipping duplicate candidate {cid} (source={sid}).")
            continue

        approved, reasons, metrics = audit_reel_candidate(cand, mp4_path, dry_run=dry_run)
        if approved:
            chosen = cand
            chosen_path = mp4_path
            chosen_metrics = metrics
            break
        print(f"[IG-PUBLISH] Rejected candidate {cid}: {reasons}")

    if not chosen or not chosen_path:
        print("[IG-PUBLISH] No candidates approved by ig_policy_guard. Check review_hold/ for details.")
        return {"status": "all_held"}

    caption = _build_original_caption(chosen)
    anchor = chosen.get("trend_anchor") if isinstance(chosen.get("trend_anchor"), dict) else {}
    if dry_run:
        print(f"[IG-PUBLISH][DRY-RUN] Approved original Reel: {chosen['clip_id']} -> {chosen_path}")
        print(f"[IG-PUBLISH][DRY-RUN] Trend: {chosen.get('trend_source') or anchor.get('source', '')} | "
              f"Critic: {chosen.get('critic_score', 0)}/10 | Production score: {chosen_metrics.get('production_score', 0)}/100")
        print(f"[IG-PUBLISH][DRY-RUN] Caption preview:\n{caption}")
        # Dry-run is strictly read-only for published-post history.
        return {
            "status": "dry_run_approved",
            "clip_id": chosen["clip_id"],
            "file": str(chosen_path),
            "caption": caption,
            "policy_metrics": chosen_metrics,
            "trend_anchor": anchor,
            "history_mutated": False,
        }

    ig_id, ig_url = _publish_to_ig_graph(chosen_path, chosen["clip_id"], caption)
    category = str(chosen.get("category") or chosen.get("niche") or anchor.get("category") or "trending")
    record = {
        "date": today,
        "published_at": now_ist_iso(),
        "mode": "trend_first_all_topics",
        "source_type": chosen.get("source_type", "original_ai"),
        "category": category,
        "genre": chosen.get("genre", ""),
        # Legacy compatibility field: derived dynamically from the live trend, never a fixed niche.
        "niche": category,
        "topic": chosen.get("topic", ""),
        "edit_skill": chosen.get("edit_skill", "kinetic_broll_pulse"),
        "hook_caption": chosen.get("hook_caption", ""),
        "post_caption": chosen.get("post_caption") or chosen.get("caption", ""),
        "hashtags": chosen.get("hashtags", []),
        "clip_id": chosen["clip_id"],
        "source_id": chosen.get("source_id", ""),
        "trend_source": chosen.get("trend_source") or anchor.get("source", ""),
        "trend_signal_title": chosen.get("trend_signal_title") or anchor.get("signal_title", ""),
        "trend_url": chosen.get("trend_url") or anchor.get("url", ""),
        "trend_evidence": chosen.get("trend_evidence") or anchor.get("evidence", ""),
        "trend_fetched_at": chosen.get("trend_fetched_at") or anchor.get("fetched_at", ""),
        "trend_anchor": anchor,
        "critic_score": chosen.get("critic_score", chosen_metrics.get("critic_score", 0)),
        "critic_critique": chosen.get("critic_critique", ""),
        "agnes_enabled": bool(chosen.get("agnes_enabled", False)),
        "agnes_clips": chosen.get("agnes_clips", []),
        "visual_sources": chosen.get("visual_sources", []),
        "visual_source_counts": chosen.get("visual_source_counts", {}),
        "production_score": chosen_metrics.get("production_score", 0),
        "duration_sec": chosen_metrics.get("duration_sec", chosen.get("duration_sec", 0)),
        "instagram_id": ig_id,
        "instagram_url": ig_url,
        "dry_run": False,
    }
    posts.append(record)
    history["posts"] = posts[-200:]
    write_json(POSTED_HISTORY_FILE, history)
    print(f"[IG-PUBLISH] Live published ({len(today_posts) + 1}/{MAX_DAILY_POSTS} today): {ig_url}")
    return {"status": "published", **record}


def main() -> None:
    parser = argparse.ArgumentParser(description="Isolated Original IG Reels Publisher (2 Reels/day cap)")
    parser.add_argument("--dry-run", action="store_true", help="Audit & preview without uploading live")
    args = parser.parse_args()
    run_publish(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
