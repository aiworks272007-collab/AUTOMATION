"""Agnes AI video provider — submit, poll, download, cache, portrait-rotation fix.

Secrets come only from the ``AGNES_API_KEY`` environment variable (GitHub Actions
secret). The key is never logged, persisted, or echoed in error messages.

Endpoints (REST v1 protocol used by ``agnes-video-2.5-flash``):
    POST {base}/v1/videos           -> {"id" | "video_id" | "task_id": ...}
    GET  {base}/v1/videos/{id}      -> queued / pending / in_progress / completed / failed
    completed payload: metadata.url (or url / video_url / data.url)

The module is stdlib-only so tests run locally without requests/Pillow/etc.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_BASES: tuple[str, ...] = (
    "https://apihub.agnes-ai.com",
    "https://apihub.agnes-ai.cn",
    "https://api.agnes-ai.cn",
)
DEFAULT_MODEL = "agnes-video-2.5-flash"
DEFAULT_SIZE = "720P"
PORTRAIT_ASPECT = "9:16"

AGNES_STYLE_PREFIX = (
    "Stylized cinematic editorial illustration for a short-form explainer video. "
    "Symbolic visual metaphor, practical and easy to understand, cinematic lighting, "
    "vertical 9:16 composition. Do not depict any real person's likeness, public figure, "
    "celebrity, brand logo, readable text, watermark, or screenshot of a real event. "
)


class AgnesError(RuntimeError):
    """Raised when an Agnes task cannot be submitted, polled, or downloaded."""


_REJECTED_KEY_DIGESTS: set[str] = set()


def _key_digest(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]


def reset_rejected_keys() -> None:
    """Clear in-process rejected-key cache (useful for tests)."""
    _REJECTED_KEY_DIGESTS.clear()


def get_api_key() -> str:
    key = os.getenv("AGNES_API_KEY", "").strip()
    if not key or "your_" in key:
        return ""
    return key


def is_agnes_available(cfg: dict[str, Any] | None = None) -> bool:
    if cfg is not None and cfg.get("use_agnes") is False:
        return False
    return bool(get_api_key())


def agnes_configured(cfg: dict[str, Any] | None = None) -> bool:
    """Alias kept for readability at call sites."""
    return is_agnes_available(cfg)


def _cfg_int(cfg: dict[str, Any] | None, key: str, default: int, lo: int, hi: int) -> int:
    raw = None
    if cfg is not None and cfg.get(key) is not None:
        raw = cfg.get(key)
    elif os.getenv(key.upper(), "").strip():
        raw = os.getenv(key.upper(), "").strip()
    try:
        val = int(float(raw)) if raw is not None else default
    except (TypeError, ValueError):
        val = default
    return max(lo, min(hi, val))


def _cfg_float(cfg: dict[str, Any] | None, key: str, default: float, lo: float, hi: float) -> float:
    raw = None
    if cfg is not None and cfg.get(key) is not None:
        raw = cfg.get(key)
    elif os.getenv(key.upper(), "").strip():
        raw = os.getenv(key.upper(), "").strip()
    try:
        val = float(raw) if raw is not None else default
    except (TypeError, ValueError):
        val = default
    return max(lo, min(hi, val))


def agnes_clip_budget(cfg: dict[str, Any] | None, platform: str = "youtube") -> int:
    """Max Agnes clips per video/Reel (YT: 1-2, IG: 1)."""
    if not is_agnes_available(cfg):
        return 0
    key = "agnes_clips_per_reel" if platform == "instagram" else "agnes_clips_per_video"
    return _cfg_int(cfg, key, 1 if platform == "instagram" else 2, 0, 2)


def pick_agnes_scene_indices(scene_count: int, max_clips: int, platform: str = "youtube") -> list[int]:
    """Pick hero scene indices: hook scene + twist/payoff scene (never every scene)."""
    if scene_count <= 0 or max_clips <= 0:
        return []
    if max_clips == 1:
        return [0]
    hook = 0
    payoff = max(1, min(scene_count - 2, int(round(scene_count * 0.75))))
    if scene_count == 1:
        return [0]
    if payoff == hook:
        payoff = scene_count - 1
    return sorted({hook, payoff})


def build_agnes_prompt(
    *,
    topic: str,
    scene_visual: str,
    scene_line: str = "",
    platform: str = "youtube",
) -> str:
    """Create a safe cinematic/illustrative hero-clip prompt (never fake real people)."""
    visual = re.sub(r"\s+", " ", str(scene_visual or "")).strip()
    topic_txt = re.sub(r"\s+", " ", str(topic or "")).strip()
    line_txt = re.sub(r"\s+", " ", str(scene_line or "")).strip()
    body = visual or topic_txt or "abstract symbolic news visual"
    if topic_txt and topic_txt.lower() not in body.lower():
        body = f"{body}. Context: {topic_txt}"
    if line_txt:
        body = f"{body}. Narration beat: {line_txt[:140]}"
    body = re.sub(r"[#*_`<>{}]", " ", body)
    body = re.sub(r"\s+", " ", body).strip()[:900]
    suffix = " Short vertical Instagram Reel hero shot." if platform == "instagram" else " YouTube Shorts hero shot."
    return f"{AGNES_STYLE_PREFIX}{body}.{suffix} No text overlays."


def _api_bases(cfg: dict[str, Any] | None) -> list[str]:
    env_base = os.getenv("AGNES_API_BASE", "").strip()
    if env_base:
        return [env_base.rstrip("/")]
    if cfg and isinstance(cfg.get("agnes_bases"), list) and cfg["agnes_bases"]:
        return [str(b).rstrip("/") for b in cfg["agnes_bases"] if str(b).strip()]
    return list(DEFAULT_BASES)


def _http_json(
    method: str,
    url: str,
    *,
    api_key: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> tuple[int, dict[str, Any], str]:
    data = None
    headers = {"Accept": "application/json", "User-Agent": "AI-Shorts-Office/3.0"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            status = int(getattr(resp, "status", 200) or 200)
    except urllib.error.HTTPError as err:
        status = int(err.code)
        try:
            raw = err.read()
        except Exception:
            raw = b""
    except Exception as exc:
        raise AgnesError(f"network error: {type(exc).__name__}: {str(exc)[:140]}") from exc
    text = raw.decode("utf-8", errors="ignore")
    try:
        parsed = json.loads(text) if text.strip() else {}
    except Exception:
        parsed = {}
    return status, parsed if isinstance(parsed, dict) else {}, text


def _error_message(payload: dict[str, Any], fallback: str = "") -> str:
    err = payload.get("error")
    if isinstance(err, dict):
        msg = str(err.get("message") or err.get("code") or "")
        if msg:
            return msg[:220]
    if isinstance(err, str) and err.strip():
        return err.strip()[:220]
    msg = str(payload.get("message") or payload.get("detail") or payload.get("code") or "")
    return msg[:220] if msg else (fallback or "unknown error")[:220]


def _submit_video(
    payload: dict[str, Any],
    *,
    api_key: str,
    bases: list[str],
    timeout: float,
    attempts: int,
    sleep_fn=time.sleep,
) -> tuple[str, str]:
    last_err = ""
    for attempt in range(1, attempts + 1):
        auth_rejected = 0
        other_failure = False
        auth_err = ""
        for base in bases:
            url = f"{base.rstrip('/')}/v1/videos"
            try:
                status, data, text = _http_json("POST", url, api_key=api_key, payload=payload, timeout=timeout)
            except AgnesError as exc:
                last_err = str(exc)
                other_failure = True
                continue
            if status in {200, 201, 202}:
                vid = data.get("video_id") or data.get("task_id") or data.get("id")
                if isinstance(data.get("data"), dict):
                    vid = vid or data["data"].get("video_id") or data["data"].get("id")
                if vid:
                    return str(vid), base
                last_err = "submit response missing video id"
                other_failure = True
                continue
            last_err = f"HTTP {status}: {_error_message(data, text[:180])}"
            if status in {401, 403}:
                # A key can be valid on one Agnes domain and rejected on another
                # (e.g. .com vs .cn), so probe every base before giving up.
                auth_err = last_err
                auth_rejected += 1
                continue
            other_failure = True
            # Busy/5xx responses can succeed on retry.
            if status in {404, 429, 500, 502, 503, 504}:
                continue
            if status == 400 and data.get("code") in {"task_not_exist", "task_not_found"}:
                continue
            raise AgnesError(f"submit rejected ({last_err})")
        if bases and auth_rejected == len(bases) and not other_failure:
            # Every base rejected the key. Cache it so later clips in this run
            # fall back immediately, and skip pointless extra attempts.
            _REJECTED_KEY_DIGESTS.add(_key_digest(api_key))
            raise AgnesError(
                f"submit rejected ({auth_err}) "
                "(AGNES_API_KEY rejected on all bases; update the GitHub Actions secret)"
            )
        if attempt < attempts:
            sleep_fn(min(4.0, 1.5 * attempt))
    if "HTTP 401" in last_err or "HTTP 403" in last_err:
        _REJECTED_KEY_DIGESTS.add(_key_digest(api_key))
        last_err += " (AGNES_API_KEY rejected; update the GitHub Actions secret)"
    raise AgnesError(f"submit failed after {attempts} attempt(s): {last_err}")


def _extract_video_url(final: dict[str, Any]) -> str:
    for key in ("video_url", "url"):
        val = final.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    data = final.get("data")
    if isinstance(data, dict):
        for key in ("video_url", "url"):
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    meta = final.get("metadata")
    if isinstance(meta, dict):
        for key in ("url", "video_url"):
            val = meta.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return ""


def _poll_video(
    video_id: str,
    *,
    api_key: str,
    base: str,
    timeout_sec: float,
    interval_sec: float,
    sleep_fn=time.sleep,
    now_fn=time.monotonic,
) -> dict[str, Any]:
    url = f"{base.rstrip('/')}/v1/videos/{video_id}"
    deadline = now_fn() + max(5.0, timeout_sec)
    last_status = ""
    not_found = 0
    while now_fn() < deadline:
        try:
            status, data, text = _http_json("GET", url, api_key=api_key, timeout=25.0)
        except AgnesError as exc:
            last_status = str(exc)
            sleep_fn(interval_sec)
            continue
        if status == 200:
            state = str(data.get("status", "")).strip().lower()
            if state and state != last_status:
                print(f"[AGNES] task {video_id[:12]}... status={state} progress={data.get('progress', 0)}")
                last_status = state
            if state in {"completed", "complete", "succeeded", "success"}:
                return data
            if state in {"failed", "error", "cancelled", "canceled"}:
                raise AgnesError(f"task failed: {_error_message(data, text[:180])}")
        elif status in {404, 400}:
            # Task visibility can lag behind submit on the gateway; keep polling until timeout.
            code = str(data.get("code", "")).lower()
            if status == 404 or code in {"task_not_exist", "task_not_found"} or not code:
                not_found += 1
                if not_found == 1 or not_found % 10 == 0:
                    print(f"[AGNES] task {video_id[:12]}... not visible yet (poll {not_found})")
            else:
                last_status = f"HTTP {status}: {_error_message(data, text[:160])}"
        elif status in {401, 403}:
            raise AgnesError(f"poll auth failed (HTTP {status})")
        else:
            last_status = f"HTTP {status}: {_error_message(data, text[:160])}"
        remaining = deadline - now_fn()
        if remaining <= 0:
            break
        sleep_fn(min(interval_sec, max(0.2, remaining)))
    raise AgnesError(
        f"poll timeout after {timeout_sec:.0f}s (last={last_status or 'queued'}); falling back to normal visuals"
    )


def _download_file(url: str, out_path: Path, timeout: float = 120.0) -> None:
    tmp = out_path.with_suffix(out_path.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "AI-Shorts-Office/3.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, tmp.open("wb") as fh:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
        if not tmp.exists() or tmp.stat().st_size < 20_000:
            raise AgnesError("downloaded clip missing or too small")
        os.replace(tmp, out_path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except Exception:
            pass


def _ffmpeg_bin() -> str:
    sys_ff = shutil.which("ffmpeg")
    if sys_ff:
        return sys_ff
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise AgnesError("ffmpeg not available for rotation fix") from exc


def _probe_video_dims(path: Path) -> tuple[int, int]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return 0, 0
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        streams = json.loads(proc.stdout or "{}").get("streams") or []
        if streams:
            return int(streams[0].get("width") or 0), int(streams[0].get("height") or 0)
    except Exception:
        pass
    return 0, 0


def needs_portrait_rotation_fix(perf_w: Any, perf_h: Any, cont_w: Any, cont_h: Any) -> bool:
    """Upstream 2.5 portrait defect signature: internal landscape output in portrait container."""
    try:
        pw, ph, cw, ch = int(perf_w), int(perf_h), int(cont_w), int(cont_h)
    except (TypeError, ValueError):
        return False
    if pw <= 0 or ph <= 0 or cw <= 0 or ch <= 0:
        return False
    return pw > ph and ch > cw


def _maybe_fix_rotation(path: Path, *, perf_params: dict[str, Any] | None, requested_aspect: str = PORTRAIT_ASPECT) -> bool:
    """Apply ffmpeg transpose=2 only when the portrait-rotation defect signature matches."""
    flag = os.getenv("AGNES_FIX_V25_PORTRAIT_ROTATION", "1").strip().lower()
    if flag not in {"1", "true", "yes", "on"}:
        return False
    cont_w, cont_h = _probe_video_dims(path)
    perf = perf_params or {}
    perf_w, perf_h = perf.get("width"), perf.get("height")
    trigger = needs_portrait_rotation_fix(perf_w, perf_h, cont_w, cont_h)
    # Also handle a clearly landscape container for a portrait request.
    if not trigger and requested_aspect == PORTRAIT_ASPECT and cont_w > cont_h > 0:
        trigger = True
    if not trigger:
        return False
    try:
        ff = _ffmpeg_bin()
        tmp = path.with_suffix(path.suffix + ".rotated.mp4")
        proc = subprocess.run(
            [
                ff,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(path),
                "-vf",
                "transpose=2",
                "-c:v",
                "libx264",
                "-crf",
                "18",
                "-preset",
                "fast",
                "-c:a",
                "copy",
                str(tmp),
            ],
            capture_output=True,
            text=True,
            timeout=240,
            check=False,
        )
        if proc.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 20_000:
            try:
                if tmp.exists():
                    tmp.unlink()
            except Exception:
                pass
            return False
        os.replace(tmp, path)
        print(
            f"[AGNES] Fixed portrait rotation for {path.name} "
            f"(perf={perf_w}x{perf_h}, container={cont_w}x{cont_h})"
        )
        return True
    except Exception as exc:
        print(f"[AGNES] rotation fix skipped: {type(exc).__name__}")
        return False


def _cache_key(
    *,
    model: str,
    prompt: str,
    seconds: int,
    aspect_ratio: str,
    size: str,
    seed: int | None,
) -> str:
    raw = json.dumps(
        {
            "model": model,
            "prompt": prompt,
            "seconds": seconds,
            "aspect_ratio": aspect_ratio,
            "size": size,
            "seed": seed,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def generate_agnes_clip(
    *,
    prompt: str,
    out_path: Path,
    cfg: dict[str, Any] | None = None,
    cache_dir: Path | None = None,
    seconds: int | None = None,
    seed: int | None = None,
    aspect_ratio: str = PORTRAIT_ASPECT,
    sleep_fn=time.sleep,
    now_fn=time.monotonic,
) -> dict[str, Any]:
    """Generate a cached Agnes hero clip. Never raises; returns dict with ok/error.

    Callers fall back to their existing AI-art/stock pipeline when ``ok`` is False.
    """
    result: dict[str, Any] = {
        "ok": False,
        "path": "",
        "cached": False,
        "source": "agnes-video",
        "model": str((cfg or {}).get("agnes_model") or os.getenv("AGNES_MODEL", DEFAULT_MODEL)),
        "error": "",
    }
    api_key = get_api_key()
    if not api_key:
        result["error"] = "AGNES_API_KEY missing"
        return result
    if _key_digest(api_key) in _REJECTED_KEY_DIGESTS:
        result["error"] = "AGNES_API_KEY previously rejected in this run (update GitHub Actions secret)"
        return result
    if cfg is not None and cfg.get("use_agnes") is False:
        result["error"] = "use_agnes disabled"
        return result
    clean_prompt = re.sub(r"\s+", " ", str(prompt or "")).strip()[:1600]
    if len(clean_prompt) < 24:
        result["error"] = "prompt too short"
        return result

    model = str((cfg or {}).get("agnes_model") or os.getenv("AGNES_MODEL", DEFAULT_MODEL)).strip() or DEFAULT_MODEL
    size = str((cfg or {}).get("agnes_size") or os.getenv("AGNES_SIZE", DEFAULT_SIZE)).strip() or DEFAULT_SIZE
    secs = seconds if seconds is not None else _cfg_int(cfg, "agnes_clip_seconds", 5, 4, 8)
    secs = max(4, min(8, int(secs)))
    timeout_sec = _cfg_float(cfg, "agnes_poll_timeout_sec", 150.0, 15.0, 900.0)
    interval_sec = _cfg_float(cfg, "agnes_poll_interval_sec", 5.0, 0.2, 30.0)
    submit_timeout = _cfg_float(cfg, "agnes_submit_timeout_sec", 45.0, 5.0, 120.0)
    attempts = _cfg_int(cfg, "agnes_submit_attempts", 2, 1, 4)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cdir = Path(cache_dir) if cache_dir else out_path.parent / "_agnes_cache"
    cdir.mkdir(parents=True, exist_ok=True)
    key = _cache_key(model=model, prompt=clean_prompt, seconds=secs, aspect_ratio=aspect_ratio, size=size, seed=seed)
    cached_file = cdir / f"{key}.mp4"

    if cached_file.exists() and cached_file.stat().st_size > 20_000:
        try:
            shutil.copy2(cached_file, out_path)
            result.update({"ok": True, "path": str(out_path), "cached": True})
            print(f"[AGNES] cache hit {key[:10]} -> {out_path.name}")
            return result
        except Exception as exc:
            result["error"] = f"cache copy failed: {type(exc).__name__}"
            return result

    payload: dict[str, Any] = {
        "model": model,
        "prompt": clean_prompt,
        "mode": "text",
        "seconds": str(secs),
        "size": size,
        "aspect_ratio": aspect_ratio,
    }
    if seed is not None:
        payload["seed"] = int(seed)

    try:
        bases = _api_bases(cfg)
        video_id, base = _submit_video(
            payload,
            api_key=api_key,
            bases=bases,
            timeout=submit_timeout,
            attempts=attempts,
            sleep_fn=sleep_fn,
        )
        print(f"[AGNES] submitted {video_id[:12]}... ({secs}s {aspect_ratio} {size})")
        final = _poll_video(
            video_id,
            api_key=api_key,
            base=base,
            timeout_sec=timeout_sec,
            interval_sec=interval_sec,
            sleep_fn=sleep_fn,
            now_fn=now_fn,
        )
        video_url = _extract_video_url(final)
        if not video_url:
            raise AgnesError("completed task has no video URL")
        tmp_path = out_path.with_suffix(out_path.suffix + ".dl.mp4")
        _download_file(video_url, tmp_path)
        perf_params = final.get("perf_params") if isinstance(final.get("perf_params"), dict) else {}
        if _maybe_fix_rotation(tmp_path, perf_params=perf_params, requested_aspect=aspect_ratio):
            pass
        os.replace(tmp_path, out_path)
        try:
            shutil.copy2(out_path, cached_file)
        except Exception:
            pass
        result.update({"ok": True, "path": str(out_path), "cached": False})
        print(f"[AGNES] clip ready {out_path.name} ({out_path.stat().st_size // 1024} KB)")
        return result
    except Exception as exc:
        msg = re.sub(r"\s+", " ", str(exc))[:240]
        result["error"] = msg
        print(f"[AGNES] fallback to regular visuals: {type(exc).__name__}: {msg}")
        return result


# ---------------------------------------------------------------------------
# Config helpers (pure / testable)
# ---------------------------------------------------------------------------

def agnes_effective_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """Return non-secret Agnes settings for logging/diagnostics."""
    return {
        "enabled": is_agnes_available(cfg),
        "model": str(cfg.get("agnes_model") or DEFAULT_MODEL),
        "clips_per_youtube_video": agnes_clip_budget(cfg, "youtube"),
        "clips_per_instagram_reel": agnes_clip_budget(cfg, "instagram"),
        "clip_seconds": _cfg_int(cfg, "agnes_clip_seconds", 5, 4, 8),
        "poll_timeout_sec": _cfg_float(cfg, "agnes_poll_timeout_sec", 150.0, 15.0, 900.0),
        "rotation_fix": os.getenv("AGNES_FIX_V25_PORTRAIT_ROTATION", "1").strip().lower() in {"1", "true", "yes", "on"},
    }
