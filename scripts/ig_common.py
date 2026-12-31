"""Shared constants, LLM helpers, HTTP utilities, and policy guardrails for the isolated IG Reels pipeline."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

try:
    import requests as _requests  # type: ignore
except Exception:  # pragma: no cover - stdlib fallback handles minimal environments
    _requests = None

ROOT_DIR = Path(__file__).resolve().parent.parent
IG_DATA_DIR = ROOT_DIR / "ig_data"
OUTPUT_DIR = ROOT_DIR / "output_ig_reels"
WORK_ASSETS_DIR = OUTPUT_DIR / "_work"
REVIEW_HOLD_DIR = ROOT_DIR / "review_hold"
ASSETS_MUSIC_DIR = ROOT_DIR / "assets" / "music"

BRAIN_FILE = IG_DATA_DIR / "ig_brain.json"
POSTED_HISTORY_FILE = IG_DATA_DIR / "posted_history.json"
POLICY_LOGS_FILE = IG_DATA_DIR / "policy_logs.json"
EDIT_PLAN_FILE = IG_DATA_DIR / "edit_plan.json"
RENDERED_FILE = IG_DATA_DIR / "rendered_candidates.json"


def _load_ist() -> timezone | ZoneInfo:
    try:
        return ZoneInfo("Asia/Kolkata")
    except Exception:
        return timezone(timedelta(hours=5, minutes=30), name="IST")


IST = _load_ist()
IG_GRAPH_BASE = "https://graph.facebook.com/v21.0"
MAX_DAILY_POSTS = 2
DEFAULT_IG_VOICE = "en-US-AndrewNeural"

EDITING_SKILLS = [
    "kinetic_broll_pulse",
    "cinema_zoom_story",
    "split_fact_focus",
    "hype_pop_captions",
    "clean_friend_chat",
]

SKILL_CONFIGS: dict[str, dict[str, Any]] = {
    "kinetic_broll_pulse": {
        "zoom_strength": 0.13,
        "grade": "eq=contrast=1.08:saturation=1.15",
        "caption_highlight": "alternate",
        "description": "Fast 3-4s stock video cuts with pulse zooms on key points.",
    },
    "cinema_zoom_story": {
        "zoom_strength": 0.10,
        "grade": "eq=contrast=1.09:saturation=1.10",
        "caption_highlight": "first",
        "description": "Smooth cinematic Ken Burns + rich film contrast.",
    },
    "split_fact_focus": {
        "zoom_strength": 0.12,
        "grade": "eq=contrast=1.06:saturation=1.12",
        "caption_highlight": "last",
        "description": "Bold top fact card + crisp centered 9:16 visual focus.",
    },
    "hype_pop_captions": {
        "zoom_strength": 0.16,
        "grade": "eq=contrast=1.10:saturation=1.20",
        "caption_highlight": "alternate",
        "description": "High-energy color pop and snappy hook zoom punches.",
    },
    "clean_friend_chat": {
        "zoom_strength": 0.08,
        "grade": "eq=contrast=1.04:saturation=1.08",
        "caption_highlight": "first",
        "description": "Minimal distraction, clean subtitles like a friend storytime.",
    },
}

# No fixed niche, pillar, category allowlist, or evergreen topic pool lives here.
# Every Reel topic is chosen from fresh live trend signals collected per run.
DEFAULT_ACCENT_RGB = [56, 189, 248]
DEFAULT_BANNER_TEXT = "TRENDING NOW"

CATEGORY_ACCENTS: dict[str, list[int]] = {
    "sports": [34, 197, 94],
    "politics": [239, 68, 68],
    "business": [250, 204, 21],
    "tech": [56, 189, 248],
    "science": [168, 85, 247],
    "health": [16, 185, 129],
    "entertainment": [236, 72, 153],
    "weather": [14, 165, 233],
    "education": [99, 102, 241],
    "crime": [249, 115, 22],
    "world": [59, 130, 246],
    "culture": [217, 70, 239],
    "general": [56, 189, 248],
}

IG_MIN_DURATION_SEC = 28.0
IG_MAX_DURATION_SEC = 38.0
IG_MIN_WORDS = 78
IG_MAX_WORDS = 112
IG_MICRO_BEATS = 8
IG_MIN_STOCK_QUERIES = 6
IG_CRITIC_MIN_SCORE = 8
IG_TREND_MAX_AGE_HOURS = 12

# Hard safety blocklist: prevents external creator clipping or reupload references from ever slipping in.
BANNED_CREATOR_TERMS: tuple[str, ...] = (
    "carryminati",
    "ishowspeed",
    "mythpat",
    "technogamerz",
    "techno gamerz",
    "ajey nagar",
    "ujjwal gamer",
    "mithilesh patankar",
    "stream clip",
    "creator clip",
    "twitch clip",
    "reupload",
    "fan page",
    "podcast clip",
    "reaction edit to",
    "yt-dlp",
    "downloaded clip",
)


def now_ist_iso() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


def today_ist_str() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d")


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def ensure_ig_dirs() -> None:
    IG_DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    WORK_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    REVIEW_HOLD_DIR.mkdir(parents=True, exist_ok=True)
    if not POSTED_HISTORY_FILE.exists():
        write_json(POSTED_HISTORY_FILE, {"posts": []})
    if not POLICY_LOGS_FILE.exists():
        write_json(POLICY_LOGS_FILE, {"logs": []})


def get_ffmpeg_bin() -> str:
    sys_ff = shutil.which("ffmpeg")
    if sys_ff:
        return sys_ff
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise RuntimeError("FFmpeg not found in PATH or imageio_ffmpeg.") from exc


def run_ffmpeg_cmd(args: list[str], timeout_sec: int = 360) -> None:
    """Unified FFmpeg runner for isolated IG pipeline with log suppression, threads=0 & timeout."""
    ff = get_ffmpeg_bin()
    proc = subprocess.run(
        [ff, "-hide_banner", "-loglevel", "error", "-y", "-threads", "0", *args],
        capture_output=True,
        text=True,
        timeout=timeout_sec,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg render failed ({proc.returncode}): {proc.stderr[-700:]}")


def probe_media_duration(path: Path, default: float = 4.0) -> float:
    """Return media duration in seconds using WAV header or FFmpeg probe."""
    if path.suffix.lower() == ".wav" and path.exists():
        try:
            import wave

            with wave.open(str(path), "rb") as wf:
                rate = wf.getframerate() or 1
                return max(0.5, wf.getnframes() / rate)
        except Exception:
            pass
    try:
        ff = get_ffmpeg_bin()
        proc = subprocess.run([ff, "-i", str(path)], capture_output=True, text=True, check=False)
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr)
        if m:
            h, mn, s = m.groups()
            return max(0.5, int(h) * 3600 + int(mn) * 60 + float(s))
    except Exception:
        pass
    return default


def probe_media_info(path: Path) -> dict[str, Any]:
    """Return duration/width/height/has_audio via ffprobe (fallback: ffmpeg -i log parse)."""
    info: dict[str, Any] = {"duration_sec": 0.0, "width": 0, "height": 0, "has_audio": False}
    if not path.exists():
        return info
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        try:
            proc = subprocess.run(
                [
                    ffprobe,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration:stream=codec_type,width,height",
                    "-of",
                    "json",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            data = json.loads(proc.stdout or "{}")
            dur = float((data.get("format") or {}).get("duration") or 0.0)
            info["duration_sec"] = dur
            for st in data.get("streams") or []:
                ctype = str(st.get("codec_type", ""))
                if ctype == "video" and not info["width"]:
                    info["width"] = int(st.get("width") or 0)
                    info["height"] = int(st.get("height") or 0)
                elif ctype == "audio":
                    info["has_audio"] = True
            if info["duration_sec"] > 0:
                return info
        except Exception:
            pass
    try:
        ff = get_ffmpeg_bin()
        proc = subprocess.run([ff, "-hide_banner", "-i", str(path)], capture_output=True, text=True, check=False)
        log = proc.stderr or ""
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", log)
        if m:
            h, mn, ssec = m.groups()
            info["duration_sec"] = int(h) * 3600 + int(mn) * 60 + float(ssec)
        vm = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", log)
        if vm:
            info["width"] = int(vm.group(1))
            info["height"] = int(vm.group(2))
        info["has_audio"] = bool(re.search(r"Audio:\s", log))
    except Exception:
        pass
    return info


def has_banned_clip_reference(text: str) -> str | None:
    low = re.sub(r"\s+", " ", str(text or "")).lower()
    for term in BANNED_CREATOR_TERMS:
        if re.search(rf"\b{re.escape(term)}\b", low):
            return term
    return None


def clean_hashtags(tags: list[str] | str | None, fallback: list[str] | None = None) -> list[str]:
    """Normalize and keep 5 to 8 unique hashtags."""
    if isinstance(tags, str):
        tag_items = [t for t in re.split(r"[\s,;]+", tags) if t.strip()]
    else:
        tag_items = list(tags or [])
    merged = tag_items + list(fallback or []) + ["#TrendingNow", "#Reels", "#Explained", "#DidYouKnow", "#OriginalContent"]
    out: list[str] = []
    seen: set[str] = set()
    for raw in merged:
        cleaned = re.sub(r"[^A-Za-z0-9_]", "", str(raw).lstrip("#"))
        if len(cleaned) < 2:
            continue
        tag = f"#{cleaned[:28]}"
        if tag.lower() not in seen:
            seen.add(tag.lower())
            out.append(tag)
        if len(out) >= 8:
            break
    return out[:8]


def http_request(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    data: bytes | None = None,
    timeout: int = 20,
) -> tuple[int, bytes]:
    """Perform HTTP request using requests when available, falling back to urllib."""
    if _requests is not None:
        resp = _requests.request(
            method=method,
            url=url,
            headers=headers,
            params=params,
            json=json_body,
            data=data,
            timeout=timeout,
        )
        return int(resp.status_code), resp.content

    full_url = url
    if params:
        qs = urllib.parse.urlencode(params)
        full_url = f"{url}{'&' if '?' in url else '?'}{qs}"
    req_headers = dict(headers or {})
    body = data
    if json_body is not None:
        body = json.dumps(json_body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(full_url, data=body, headers=req_headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as err:
        return int(err.code), err.read()


def _parse_json_object(raw_text: str) -> dict[str, Any] | None:
    txt = raw_text.strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.S).strip()
    try:
        parsed = json.loads(txt)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        m = re.search(r"\{.*\}", txt, flags=re.S)
        if m:
            try:
                parsed = json.loads(m.group(0))
                return parsed if isinstance(parsed, dict) else None
            except Exception:
                return None
    return None


_IG_MODEL_COOLDOWN: dict[str, float] = {}
_IG_PROVIDER_COOLDOWN: dict[str, float] = {}


def reset_ig_llm_cooldowns() -> None:
    """Clear in-process LLM cooldown state (useful for tests)."""
    _IG_MODEL_COOLDOWN.clear()
    _IG_PROVIDER_COOLDOWN.clear()


def _ig_on_cooldown(provider: str, model: str) -> bool:
    now = time.monotonic()
    return now < _IG_PROVIDER_COOLDOWN.get(provider, 0.0) or now < _IG_MODEL_COOLDOWN.get(f"{provider}:{model}", 0.0)


def _ig_cooldown_model(provider: str, model: str, seconds: float = 90.0) -> None:
    _IG_MODEL_COOLDOWN[f"{provider}:{model}"] = time.monotonic() + max(1.0, seconds)


def _ig_cooldown_provider(provider: str, seconds: float = 1800.0) -> None:
    _IG_PROVIDER_COOLDOWN[provider] = time.monotonic() + max(1.0, seconds)


def call_ig_llm(
    sys_prompt: str,
    user_prompt: str,
    *,
    temperature: float = 0.5,
    max_tokens: int = 1500,
) -> tuple[dict[str, Any] | None, str]:
    """Standalone multi-provider JSON LLM client (Groq -> Gemini), zero src/ imports."""
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if groq_key and "your_" not in groq_key:
        for model in ("openai/gpt-oss-120b", "openai/gpt-oss-20b"):
            if _ig_on_cooldown("groq", model):
                continue
            for json_mode in (True, False):
                try:
                    body: dict[str, Any] = {
                        "model": model,
                        "temperature": temperature,
                        "max_completion_tokens": max(3000, int(max_tokens)),
                        "reasoning_effort": "low",
                        "messages": [
                            {
                                "role": "system",
                                "content": sys_prompt if json_mode else sys_prompt + "\n\nReturn ONLY one JSON object.",
                            },
                            {"role": "user", "content": user_prompt},
                        ],
                    }
                    if json_mode:
                        body["response_format"] = {"type": "json_object"}
                    code, raw = http_request(
                        "POST",
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                        json_body=body,
                        timeout=45,
                    )
                    if code == 200:
                        payload = json.loads(raw.decode("utf-8"))
                        parsed = _parse_json_object(payload["choices"][0]["message"]["content"])
                        if parsed:
                            _IG_MODEL_COOLDOWN.pop(f"groq:{model}", None)
                            print(f"[IG-LLM] Using groq:{model}")
                            return parsed, f"groq:{model}"
                        continue
                    print(f"[IG-LLM] groq:{model} HTTP {code}: {raw.decode('utf-8', 'ignore')[:140]}")
                    if code in {401, 403}:
                        _ig_cooldown_provider("groq")
                        break
                    if code in {429, 503}:
                        _ig_cooldown_model("groq", model, seconds=90.0)
                        break
                    if code == 400 and json_mode:
                        continue
                    break
                except Exception as exc:
                    print(f"[IG-LLM] groq:{model} error: {type(exc).__name__}")
                    _ig_cooldown_model("groq", model, seconds=30.0)
                    break

    gem = os.getenv("GEMINI_API_KEY", "").strip()
    if gem and "your_" not in gem:
        for model in ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.8-flash"):
            if _ig_on_cooldown("gemini", model):
                continue
            try:
                code, raw = http_request(
                    "POST",
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    headers={"x-goog-api-key": gem, "Content-Type": "application/json"},
                    json_body={
                        "systemInstruction": {"parts": [{"text": sys_prompt}]},
                        "contents": [{"parts": [{"text": user_prompt}]}],
                        "generationConfig": {
                            "responseMimeType": "application/json",
                            "temperature": temperature,
                            "maxOutputTokens": max(4096, int(max_tokens)),
                        },
                    },
                    timeout=35,
                )
                if code == 200:
                    payload = json.loads(raw.decode("utf-8"))
                    parsed = _parse_json_object(payload["candidates"][0]["content"]["parts"][0]["text"])
                    if parsed:
                        _IG_MODEL_COOLDOWN.pop(f"gemini:{model}", None)
                        print(f"[IG-LLM] Using gemini:{model}")
                        return parsed, f"gemini:{model}"
                    continue
                print(f"[IG-LLM] gemini:{model} HTTP {code}: {raw.decode('utf-8', 'ignore')[:140]}")
                if code in {401, 403}:
                    _ig_cooldown_provider("gemini")
                    break
                if code in {429, 503}:
                    _ig_cooldown_model("gemini", model, seconds=90.0)
                    continue
            except Exception as exc:
                print(f"[IG-LLM] gemini:{model} error: {type(exc).__name__}")
                _ig_cooldown_model("gemini", model, seconds=30.0)
                continue
    print("[IG-LLM] All providers unavailable/capped -> offline-fallback")
    return None, "offline-fallback"


def call_ig_llm_guarded(
    role: str,
    goal: str,
    sys_prompt: str,
    user_prompt: str,
    *,
    guardrail_fn: Callable[[dict[str, Any]], tuple[bool, str]] | None = None,
    max_retries: int = 1,
    temperature: float = 0.5,
    max_tokens: int = 1500,
) -> tuple[dict[str, Any] | None, str]:
    """CrewAI-pattern guarded task runner for the isolated IG pipeline."""
    full_sys = f"Role: {role}\nGoal: {goal}\n{sys_prompt}".strip()
    critiques: list[str] = []
    for attempt in range(1, max_retries + 2):
        prompt = user_prompt
        if critiques:
            prompt = f"{user_prompt}\n\nPREVIOUS OUTPUT FAILED GUARDRAIL (FIX THIS):\n- " + "\n- ".join(critiques[-2:])
        parsed, provider = call_ig_llm(full_sys, prompt, temperature=temperature, max_tokens=max_tokens)
        if not isinstance(parsed, dict):
            critiques.append(f"Attempt {attempt}: Invalid or non-JSON output.")
            print(f"[IG-LLM] attempt {attempt}/{max_retries + 1} invalid JSON ({provider})")
            continue
        if guardrail_fn is None:
            return parsed, provider
        ok, reason = guardrail_fn(parsed)
        if ok:
            return parsed, provider
        safe_reason = str(reason or "guardrail rejected output")[:260]
        critiques.append(f"Attempt {attempt}: {safe_reason}")
        print(f"[IG-LLM] attempt {attempt}/{max_retries + 1} ({provider}) rejected: {safe_reason}")
    print(f"[IG-LLM] exhausted retries; last issue: {critiques[-1][:260] if critiques else 'unknown'}")
    return None, "offline-fallback"
