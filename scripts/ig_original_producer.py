"""Standalone Original IG Reel Producer — trends, Gen Z English friend scripts, edge-tts voice, Pexels/Pixabay visuals."""

from __future__ import annotations

import argparse
import asyncio
import html
import json
import os
import re
import struct
import wave
import xml.etree.ElementTree as ET
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

ROOT_DIR = Path(__file__).resolve().parent.parent
import sys

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.ig_brain_improver import load_ig_brain  # noqa: E402
from scripts.ig_common import (  # noqa: E402
    DEFAULT_IG_VOICE,
    DEFAULT_NICHES,
    EDIT_PLAN_FILE,
    IST,
    POLICY_LOGS_FILE,
    POSTED_HISTORY_FILE,
    WORK_ASSETS_DIR,
    call_ig_llm,
    call_ig_llm_guarded,
    clean_hashtags,
    ensure_ig_dirs,
    get_ffmpeg_bin,
    has_banned_clip_reference,
    http_request,
    now_ist_iso,
    probe_media_duration,
    read_json,
    write_json,
)
from src.tts_fallback import synthesize_scene_with_fallbacks  # noqa: E402

WIDTH, HEIGHT = 1080, 1920

EVERGREEN_TOPIC_POOL: dict[str, list[dict[str, str]]] = {
    "ai_tech_explained": [
        {
            "topic": "Why tiny AI models on your phone are beating giant cloud bots",
            "context": "On-device AI runs faster with zero server delay and keeps your private chats off external clouds.",
        },
        {
            "topic": "The quiet reason your phone battery drains fast after updates",
            "context": "Background indexing and neural photo tagging run silently for days right after major OS updates.",
        },
        {
            "topic": "How voice clones fool people in 3 seconds of audio",
            "context": "Modern speech models only need three clean seconds of voice audio to copy tone and cadence.",
        },
    ],
    "gst_money_tips": [
        {
            "topic": "The GST invoice mistake freelancers make on their first client",
            "context": "Charging or skipping tax registration thresholds without tracking aggregate turnover triggers penalties later.",
        },
        {
            "topic": "Why keeping all savings in one bank account quietly costs you money",
            "context": "Splitting emergency cash into sweep-in or liquid options beats standard savings interest without locking funds.",
        },
        {
            "topic": "Three expenses people forget to track before tax filing season",
            "context": "Software tools, internet bills, and workspace receipts disappear if you wait until year-end.",
        },
    ],
    "wild_real_facts": [
        {
            "topic": "Why sharks are older than both trees and Saturn's rings",
            "context": "Sharks evolved over 400 million years ago, long before forests or Saturn's icy ring system formed.",
        },
        {
            "topic": "How a 2000-year-old bronze shipwreck turned out to be an analog computer",
            "context": "The Antikythera mechanism used precision bronze gears to predict eclipses centuries ahead.",
        },
        {
            "topic": "Why deep-ocean creatures glow neon blue in pitch darkness",
            "context": "Bioluminescence works like underwater Morse code for hunting, warning, and hiding from predators below.",
        },
    ],
    "genz_psychology": [
        {
            "topic": "Why waiting two seconds before replying changes an argument instantly",
            "context": "A calm pause breaks reactive tension and makes the other person rethink what they just said.",
        },
        {
            "topic": "The Zeigarnik effect: why unfinished tasks hijack your sleep",
            "context": "Your brain keeps looping incomplete tasks until you write down the exact first step for tomorrow.",
        },
        {
            "topic": "Why fake urgency makes you buy stuff you never wanted at 2 AM",
            "context": "Countdown timers trigger scarcity panic in the brain so you skip checking whether you need it.",
        },
    ],
    "trending_breakdowns": [
        {
            "topic": "Why short 25-second videos feel longer when the hook lands in frame one",
            "context": "Pattern interrupts in the first second stop thumb scroll before your brain even decides to skip.",
        },
        {
            "topic": "Why every app is switching to AI summaries instead of blue links",
            "context": "Users want instant answers in plain language rather than opening ten tabs full of popups.",
        },
        {
            "topic": "The real reason brands now test weird micro-trends in 48 hours",
            "context": "Attention cycles move so fast online that small daily experiments beat slow polished campaigns.",
        },
    ],
}


def _clean_text(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))).strip()


def _niche_meta(brain: dict[str, Any], niche_key: str) -> dict[str, Any]:
    custom = (brain.get("niche_brain") or {}).get("custom_niches") or {}
    if niche_key in custom:
        return custom[niche_key]
    return DEFAULT_NICHES.get(niche_key, DEFAULT_NICHES["ai_tech_explained"])


def _select_niche(brain: dict[str, Any], niche_arg: str) -> str:
    req = niche_arg.strip().lower()
    active = (brain.get("niche_brain") or {}).get("active_niches") or list(DEFAULT_NICHES.keys())
    if req and req != "auto":
        if has_banned_clip_reference(req):
            raise ValueError(f"Rejected non-original niche '{niche_arg}'.")
        return req if (req in DEFAULT_NICHES or req in active) else "ai_tech_explained"
    chosen = str((brain.get("central_strategy_brain") or {}).get("active_niche", "")).strip()
    return chosen if chosen in active else active[0]


def _recent_used_topics() -> set[str]:
    seen: set[str] = set()
    hist = read_json(POSTED_HISTORY_FILE, {"posts": []})
    pol = read_json(POLICY_LOGS_FILE, {"logs": []})
    for row in hist.get("posts", [])[-60:] + pol.get("logs", [])[-40:]:
        for key in ("topic", "source_id"):
            val = str(row.get(key, "")).strip().lower()
            if val:
                seen.add(val)
    return seen


def _fetch_google_news_rss(queries: list[str]) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for q in queries[:2]:
        url = f"https://news.google.com/rss/search?q={quote_plus(q)}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            code, raw = http_request("GET", url, headers={"User-Agent": "Mozilla/5.0"}, timeout=7)
            if code != 200:
                continue
            root = ET.fromstring(raw.decode("utf-8", errors="ignore"))
            for elem in root.findall(".//item")[:6]:
                title = _clean_text(elem.findtext("title") or "").split(" - ")[0].strip()
                desc = _clean_text(elem.findtext("description") or "")
                if len(title) >= 15 and not has_banned_clip_reference(title):
                    items.append({"title": title[:110], "context": (desc or title)[:240], "source": "GoogleNewsRSS"})
        except Exception:
            continue
    return items


def _fetch_reddit_public(subs: list[str]) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for sub in subs[:3]:
        try:
            code, raw = http_request(
                "GET",
                f"https://www.reddit.com/r/{sub}/hot.json?limit=5",
                headers={"User-Agent": "ig-original-brain/1.0"},
                timeout=6,
            )
            if code != 200:
                continue
            data = json.loads(raw.decode("utf-8", errors="ignore"))
            for child in (data.get("data") or {}).get("children", []):
                post = child.get("data") or {}
                title = _clean_text(post.get("title", ""))
                if len(title) >= 15 and not post.get("over_18") and not has_banned_clip_reference(title):
                    items.append({"title": title[:110], "context": title[:220], "source": f"Reddit:{sub}"})
        except Exception:
            continue
    return items


def _gather_trend_signals(meta: dict[str, Any]) -> list[dict[str, str]]:
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_news = pool.submit(_fetch_google_news_rss, list(meta.get("news_queries") or ["viral tech fact"]))
        f_red = pool.submit(_fetch_reddit_public, list(meta.get("reddit_subs") or ["todayilearned"]))
        return f_news.result() + f_red.result()


def _pick_topics(
    niche_key: str,
    meta: dict[str, Any],
    signals: list[dict[str, str]],
    used_topics: set[str],
    max_candidates: int,
) -> list[dict[str, str]]:
    picked: list[dict[str, str]] = []
    seen_local = set(used_topics)

    for sig in signals:
        if len(picked) >= max_candidates:
            break
        t_low = sig["title"].lower()
        if t_low not in seen_local:
            seen_local.add(t_low)
            picked.append({"topic": sig["title"], "context": sig["context"], "signal_source": sig["source"]})

    pool = EVERGREEN_TOPIC_POOL.get(niche_key, EVERGREEN_TOPIC_POOL["ai_tech_explained"])
    day_shift = datetime.now(IST).timetuple().tm_yday % len(pool)
    rotated = pool[day_shift:] + pool[:day_shift]
    for item in rotated:
        if len(picked) >= max_candidates:
            break
        if item["topic"].lower() not in seen_local:
            seen_local.add(item["topic"].lower())
            picked.append({"topic": item["topic"], "context": item["context"], "signal_source": "evergreen-niche-pool"})

    while len(picked) < max_candidates:
        item = rotated[len(picked) % len(rotated)]
        picked.append({"topic": item["topic"], "context": item["context"], "signal_source": "evergreen-niche-pool"})
    return picked[:max_candidates]


def _trim_whole_words(text: str, max_chars: int = 44) -> str:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(clean) <= max_chars:
        return clean
    trimmed = clean[:max_chars].rsplit(" ", 1)[0].strip(" ,:-—")
    return trimmed or clean[:max_chars]


def _build_offline_genz_script(
    topic_obj: dict[str, str],
    niche_key: str,
    meta: dict[str, Any],
    cand_idx: int,
    top_hashtags: list[str],
) -> dict[str, Any]:
    topic = topic_obj["topic"]
    ctx = topic_obj["context"]
    short_topic = _trim_whole_words(topic, 72)
    openers = [
        (f"Okay wait, hear me out on {short_topic}—this actually blew my mind.", "WAIT HEAR ME OUT ON THIS"),
        (f"Bro stop scrolling for 20 seconds, nobody talks about {short_topic}.", "NOBODY TALKS ABOUT THIS"),
        (f"Lowkey, once you hear the truth behind {short_topic}, you cannot unsee it.", "YOU CANNOT UNSEE THIS"),
    ]
    hook, hook_banner = openers[cand_idx % len(openers)]
    scenes = [
        {
            "line": hook,
            "visual_query": f"{meta['display_name']} neon aesthetic",
            "caption": "WAIT HEAR ME OUT",
        },
        {
            "line": f"So here is the real tea: {ctx[:135]}",
            "visual_query": f"{_trim_whole_words(topic, 32)} close up",
            "caption": "HERE IS THE TEA",
        },
        {
            "line": "Most people scroll right past that part, and that is literally why they get caught off guard later.",
            "visual_query": "person thinking smartphone night",
            "caption": "MOST PEOPLE MISS THIS",
        },
        {
            "line": "Save this so you remember it next time, and send it to that one friend who always asks.",
            "visual_query": "friends laughing city lights",
            "caption": "SEND TO A FRIEND",
        },
    ]
    tags = clean_hashtags(top_hashtags[:3], meta.get("default_hashtags"))
    spoken = " ".join(s["line"] for s in scenes)
    return {
        "hook_caption": hook_banner,
        "caption": f"{hook}\n\n{ctx[:160]}\n\nSave & share with your friend 👀",
        "hashtags": tags,
        "scenes": scenes,
        "spoken_script": spoken,
        "provider": "genz-offline-fallback",
    }


def _write_genz_script(
    topic_obj: dict[str, str],
    niche_key: str,
    meta: dict[str, Any],
    brain: dict[str, Any],
    cand_idx: int,
) -> dict[str, Any]:
    cs = brain.get("central_strategy_brain", {})
    tb = brain.get("trend_brain", {})
    top_tags = (brain.get("hashtag_brain") or {}).get("top_hashtags") or []
    target_dur = int(cs.get("active_duration_target_sec", 26) or 26)

    sys_prompt = (
        "You write viral Instagram Reels scripts in casual, natural English with a Gen Z best-friend vibe. "
        "Talk like a sharp friend spilling wild, actually useful info—never stiff, never news-anchor robotic. "
        "STRICT ORIGINAL RULE: 100% original script only; never mention or clip external YouTubers/streamers. "
        "Write 4 punchy scenes totaling 58-82 spoken words so the Reel runs ~22-30 seconds. "
        "Return strict JSON: {\"hook_caption\": str (<=44 chars), \"caption\": str (IG post caption with friend CTA), "
        "\"hashtags\": [5 to 8 strings starting with #], "
        "\"scenes\": [{\"line\": str, \"visual_query\": str (2-4 stock search words), \"caption\": str (2-4 uppercase words)}]}."
    )
    user_prompt = json.dumps(
        {
            "niche": niche_key,
            "niche_angle": meta.get("angle", ""),
            "topic": topic_obj["topic"],
            "context": topic_obj["context"],
            "target_duration_sec": target_dur,
            "brain_hypothesis": cs.get("active_hypothesis", ""),
            "hook_rules": tb.get("hook_rules", []),
            "avoid_patterns": tb.get("avoid_patterns", [])[:6],
            "top_performing_hashtags": top_tags[:6],
        },
        ensure_ascii=False,
    )

    def _ig_script_guardrail(cand: dict[str, Any]) -> tuple[bool, str]:
        sc_list = cand.get("scenes")
        if not isinstance(sc_list, list) or len(sc_list) < 3:
            return False, "Need at least 3 scene objects in 'scenes'."
        if not all(isinstance(s, dict) and str(s.get("line", "")).strip() for s in sc_list):
            return False, "Every scene needs non-empty spoken 'line'."
        spoken_chk = " ".join(str(s["line"]) for s in sc_list)
        banned = has_banned_clip_reference(spoken_chk)
        if banned:
            return False, f"Original-content violation: remove '{banned}' reference."
        return True, "OK"

    parsed, provider = call_ig_llm_guarded(
        role="Gen Z Original IG Reels Scriptwriter",
        goal="Write natural 100% original Gen Z English scripts optimized for Reel saves and shares.",
        sys_prompt=sys_prompt,
        user_prompt=user_prompt,
        guardrail_fn=_ig_script_guardrail,
        max_retries=1,
        temperature=0.65,
        max_tokens=1000,
    )
    scenes = parsed.get("scenes") if isinstance(parsed, dict) else None
    valid = (
        isinstance(parsed, dict)
        and isinstance(scenes, list)
        and len(scenes) >= 3
        and all(isinstance(s, dict) and str(s.get("line", "")).strip() for s in scenes)
    )
    if not valid:
        return _build_offline_genz_script(topic_obj, niche_key, meta, cand_idx, top_tags)

    cleaned_scenes = []
    for sc in scenes[:5]:
        line = re.sub(r"\s+", " ", str(sc["line"])).strip()
        vq = re.sub(r"\s+", " ", str(sc.get("visual_query") or meta["display_name"])).strip()[:42]
        cap = re.sub(r"\s+", " ", str(sc.get("caption") or "WATCH THIS")).strip().upper()[:28]
        cleaned_scenes.append({"line": line, "visual_query": vq, "caption": cap})

    spoken = " ".join(s["line"] for s in cleaned_scenes)
    if has_banned_clip_reference(spoken):
        return _build_offline_genz_script(topic_obj, niche_key, meta, cand_idx, top_tags)

    tags = clean_hashtags(list(parsed.get("hashtags") or []), list(meta.get("default_hashtags") or []) + top_tags[:3])
    return {
        "hook_caption": _trim_whole_words(str(parsed.get("hook_caption") or cleaned_scenes[0]["caption"]), 44),
        "caption": str(parsed.get("caption") or f"{cleaned_scenes[0]['line']} 👀").strip()[:1600],
        "hashtags": tags,
        "scenes": cleaned_scenes,
        "spoken_script": spoken,
        "provider": provider,
    }


def _write_silent_wav(out_wav: Path, duration_sec: float = 5.5) -> None:
    sr = 22050
    frames = int(sr * max(2.0, duration_sec))
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(b"\x00\x00" * frames)


def _synthesize_scene_voice(text: str, out_base: Path, voice: str, allow_silent_fallback: bool) -> tuple[Path, str]:
    out_mp3 = out_base.with_suffix(".mp3")

    def _edge_call(candidate_voice: str) -> None:
        import edge_tts  # type: ignore

        async def _save() -> None:
            await edge_tts.Communicate(text=text, voice=candidate_voice, rate="+6%", pitch="-1Hz").save(str(out_mp3))

        asyncio.run(asyncio.wait_for(_save(), timeout=15.0))
        return None

    try:
        ffmpeg_bin = get_ffmpeg_bin()
    except Exception:
        ffmpeg_bin = None
    try:
        src, _ = synthesize_scene_with_fallbacks(
            text,
            out_mp3,
            voice,
            "English",
            _edge_call,
            ffmpeg_bin=ffmpeg_bin,
            edge_attempts=2,
            retry_delay=1.2,
        )
        return out_mp3, src
    except Exception as exc:
        if not allow_silent_fallback:
            raise RuntimeError(
                f"TTS voice synthesis failed ({exc}). Install espeak-ng (recommended) or edge-tts; "
                "pass --allow-silent-fallback for offline tests only."
            ) from exc

    out_wav = out_base.with_suffix(".wav")
    est_sec = max(4.8, min(9.5, len(text.split()) / 2.4))
    _write_silent_wav(out_wav, est_sec)
    return out_wav, "silent_test"


def _fetch_pexels_video(query: str, out_mp4: Path, idx: int) -> bool:
    key = os.getenv("PEXELS_API_KEY", "").strip()
    if not key or "your_" in key:
        return False
    try:
        code, raw = http_request(
            "GET",
            "https://api.pexels.com/videos/search",
            headers={"Authorization": key},
            params={"query": query, "orientation": "portrait", "per_page": 4, "page": idx + 1},
            timeout=15,
        )
        if code != 200:
            return False
        videos = json.loads(raw.decode("utf-8")).get("videos") or []
        if not videos:
            return False
        vid = videos[idx % len(videos)]
        files = sorted(
            [f for f in (vid.get("video_files") or []) if f.get("file_type") == "video/mp4"],
            key=lambda f: abs((f.get("width") or 0) - 720),
        )
        if not files:
            return False
        v_code, v_bytes = http_request("GET", files[0]["link"], timeout=30)
        if v_code == 200 and len(v_bytes) > 50_000:
            out_mp4.write_bytes(v_bytes)
            return True
    except Exception:
        pass
    return False


def _fetch_pixabay_video(query: str, out_mp4: Path, idx: int) -> bool:
    key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not key or "your_" in key:
        return False
    try:
        code, raw = http_request(
            "GET",
            "https://pixabay.com/api/videos/",
            params={"key": key, "q": query, "per_page": 4},
            timeout=15,
        )
        if code != 200:
            return False
        hits = json.loads(raw.decode("utf-8")).get("hits") or []
        if not hits:
            return False
        vids = hits[idx % len(hits)].get("videos") or {}
        choice = vids.get("medium") or vids.get("small") or vids.get("large")
        if choice and choice.get("url"):
            v_code, v_bytes = http_request("GET", choice["url"], timeout=30)
            if v_code == 200 and len(v_bytes) > 50_000:
                out_mp4.write_bytes(v_bytes)
                return True
    except Exception:
        pass
    return False


def _fetch_stock_photo(query: str, out_png: Path, idx: int) -> str | None:
    pexels_key = os.getenv("PEXELS_API_KEY", "").strip()
    if pexels_key and "your_" not in pexels_key:
        try:
            code, raw = http_request(
                "GET",
                "https://api.pexels.com/v1/search",
                headers={"Authorization": pexels_key},
                params={"query": query, "orientation": "portrait", "per_page": 5},
                timeout=12,
            )
            photos = (json.loads(raw.decode("utf-8")).get("photos") or []) if code == 200 else []
            if photos:
                url = (photos[idx % len(photos)].get("src") or {}).get("large2x")
                if url:
                    ic, ib = http_request("GET", url, timeout=12)
                    if ic == 200 and len(ib) > 10_000:
                        out_png.write_bytes(ib)
                        return "pexels-photo"
        except Exception:
            pass

    pixabay_key = os.getenv("PIXABAY_API_KEY", "").strip()
    if pixabay_key and "your_" not in pixabay_key:
        try:
            code, raw = http_request(
                "GET",
                "https://pixabay.com/api/",
                params={"key": pixabay_key, "q": query, "image_type": "photo", "orientation": "vertical", "per_page": 5},
                timeout=12,
            )
            hits = (json.loads(raw.decode("utf-8")).get("hits") or []) if code == 200 else []
            if hits:
                url = hits[idx % len(hits)].get("largeImageURL")
                if url:
                    ic, ib = http_request("GET", url, timeout=12)
                    if ic == 200 and len(ib) > 10_000:
                        out_png.write_bytes(ib)
                        return "pixabay-photo"
        except Exception:
            pass
    return None


def _write_gradient_png(out_png: Path, idx: int) -> None:
    palettes = [
        ((15, 23, 42), (30, 64, 175)),
        ((24, 24, 48), (126, 34, 206)),
        ((10, 38, 46), (13, 148, 136)),
        ((42, 18, 32), (190, 24, 93)),
    ]
    c1, c2 = palettes[idx % len(palettes)]
    try:
        from PIL import Image, ImageDraw  # type: ignore

        img = Image.new("RGB", (WIDTH, HEIGHT), c1)
        draw = ImageDraw.Draw(img)
        for y in range(HEIGHT):
            r = y / HEIGHT
            col = tuple(int(c1[k] + (c2[k] - c1[k]) * r) for k in range(3))
            draw.line([(0, y), (WIDTH, y)], fill=col)
        img.save(out_png, format="PNG")
        return
    except Exception:
        pass

    # Pure-stdlib PNG writer (540x960 scaled by renderer) for minimal test environments without Pillow
    w, h = 540, 960
    rows = bytearray()
    for y in range(h):
        r = y / h
        px = bytes(int(c1[k] + (c2[k] - c1[k]) * r) for k in range(3))
        rows.append(0)
        rows.extend(px * w)

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png_bytes = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + _chunk(b"IEND", b"")
    out_png.write_bytes(png_bytes)


def _fetch_scene_visual(query: str, scene_dir: Path, idx: int) -> dict[str, str]:
    clip_mp4 = scene_dir / f"scene_{idx}.mp4"
    if _fetch_pexels_video(query, clip_mp4, idx):
        return {"type": "video", "path": str(clip_mp4.relative_to(ROOT_DIR)).replace("\\", "/"), "source": "pexels-video"}
    if _fetch_pixabay_video(query, clip_mp4, idx):
        return {"type": "video", "path": str(clip_mp4.relative_to(ROOT_DIR)).replace("\\", "/"), "source": "pixabay-video"}

    frame_png = scene_dir / f"scene_{idx}.png"
    photo_src = _fetch_stock_photo(query, frame_png, idx)
    if photo_src:
        return {"type": "image", "path": str(frame_png.relative_to(ROOT_DIR)).replace("\\", "/"), "source": photo_src}

    _write_gradient_png(frame_png, idx)
    return {"type": "image", "path": str(frame_png.relative_to(ROOT_DIR)).replace("\\", "/"), "source": "gradient-fallback"}


def build_original_edit_plan(
    niche_arg: str = "auto",
    max_candidates: int = 2,
    allow_silent_fallback: bool = False,
) -> dict[str, Any]:
    ensure_ig_dirs()
    brain = load_ig_brain()
    cs = brain.get("central_strategy_brain", {})

    primary_niche = _select_niche(brain, niche_arg)
    active_skill = str(cs.get("active_editing_skill", "kinetic_broll_pulse"))
    voice_name = os.getenv("IG_VOICE", "").strip() or str(cs.get("voice_name") or DEFAULT_IG_VOICE)

    active_list = (brain.get("niche_brain") or {}).get("active_niches") or [primary_niche]
    used_topics = _recent_used_topics()

    candidates: list[dict[str, Any]] = []
    candidate_failures: list[dict[str, Any]] = []
    ts_tag = datetime.now(IST).strftime("%Y%m%d_%H%M%S")

    for idx in range(max_candidates):
        try:
            niche_key = primary_niche if idx == 0 or niche_arg != "auto" else active_list[(active_list.index(primary_niche) + idx) % len(active_list)] if primary_niche in active_list else primary_niche
            meta = _niche_meta(brain, niche_key)
            signals = _gather_trend_signals(meta)
            topic_obj = _pick_topics(niche_key, meta, signals, used_topics, 1)[0]
            used_topics.add(topic_obj["topic"].lower())

            script = _write_genz_script(topic_obj, niche_key, meta, brain, idx)
            clip_id = f"ig_{niche_key}_{ts_tag}_c{idx + 1}"
            work_dir = WORK_ASSETS_DIR / clip_id
            work_dir.mkdir(parents=True, exist_ok=True)

            scene_entries: list[dict[str, Any]] = []
            word_captions: list[dict[str, Any]] = []
            reaction_peaks: list[float] = []
            t_cursor = 0.0
            audio_modes: set[str] = set()
            visual_sources: set[str] = set()

            for s_idx, sc in enumerate(script["scenes"]):
                audio_path, audio_src = _synthesize_scene_voice(sc["line"], work_dir / f"voice_{s_idx}", voice_name, allow_silent_fallback)
                audio_modes.add(audio_src)
                sc_dur = probe_media_duration(audio_path, default=5.0)
                pad = 0.30 if s_idx == len(script["scenes"]) - 1 else 0.12
                slot_dur = round(sc_dur + pad, 2)

                visual = _fetch_scene_visual(sc["visual_query"], work_dir, s_idx)
                visual_sources.add(visual["source"])

                word_captions.append({"t0": round(t_cursor, 2), "t1": round(t_cursor + slot_dur, 2), "text": sc["caption"]})
                if s_idx > 0:
                    reaction_peaks.append(round(t_cursor + 0.15, 2))
                else:
                    reaction_peaks.append(0.6)

                scene_entries.append(
                    {
                        "index": s_idx,
                        "line": sc["line"],
                        "caption": sc["caption"],
                        "visual_query": sc["visual_query"],
                        "audio_path": str(audio_path.relative_to(ROOT_DIR)).replace("\\", "/"),
                        "audio_duration_sec": round(sc_dur, 2),
                        "pad_sec": pad,
                        "slot_duration_sec": slot_dur,
                        "media": visual,
                    }
                )
                t_cursor += slot_dur

            candidates.append(
                {
                    "clip_id": clip_id,
                    "source_type": "original_ai",
                    "niche": niche_key,
                    "niche_display": meta["display_name"],
                    "topic": topic_obj["topic"],
                    "source_id": f"orig_{re.sub(r'[^a-z0-9]+', '_', topic_obj['topic'].lower()).strip('_')[:48]}",
                    "signal_source": topic_obj["signal_source"],
                    "script_provider": script["provider"],
                    "audio_mode": ",".join(sorted(audio_modes)),
                    "visual_sources": sorted(visual_sources),
                    "duration_sec": round(t_cursor, 2),
                    "hook_caption": script["hook_caption"],
                    "post_caption": script["caption"],
                    "spoken_script": script["spoken_script"],
                    "speech_word_count": len(script["spoken_script"].split()),
                    "hashtags": script["hashtags"],
                    "banner_text": meta["banner_text"],
                    "accent_rgb": meta["accent_rgb"],
                    "edit_skill": active_skill,
                    "reaction_peaks": reaction_peaks[:6],
                    "word_captions": word_captions,
                    "scenes": scene_entries,
                }
            )

        except Exception as exc:
            msg = re.sub(r"\s+", " ", str(exc))[:240]
            candidate_failures.append({"candidate": idx + 1, "error": f"{type(exc).__name__}: {msg}", "at": now_ist_iso()})
            print(f"[IG-PRODUCER] Candidate {idx + 1} failed: {type(exc).__name__}: {msg}", file=sys.stderr)
            continue

    plan = {
        "generated_at": now_ist_iso(),
        "pipeline": "original_ig_reels",
        "primary_niche": primary_niche,
        "edit_skill": active_skill,
        "candidates": candidates,
        "candidate_failures": candidate_failures,
    }
    write_json(EDIT_PLAN_FILE, plan)
    print(f"[IG-PRODUCER] Planned {len(candidates)} original candidate(s) (niche={primary_niche}, skill={active_skill})")
    return plan


def main() -> None:
    parser = argparse.ArgumentParser(description="Original IG Reels Producer (Gen Z English + Trends + Voice + Stock Visuals)")
    parser.add_argument("--niche", default="auto", help="auto or specific niche key")
    parser.add_argument("--max-candidates", type=int, default=2, help="Number of original Reel candidates to prepare")
    parser.add_argument("--allow-silent-fallback", action="store_true", help="Use silent WAV if edge-tts is unavailable (offline testing only)")
    args = parser.parse_args()
    build_original_edit_plan(
        niche_arg=args.niche,
        max_candidates=max(1, args.max_candidates),
        allow_silent_fallback=args.allow_silent_fallback,
    )


if __name__ == "__main__":
    main()
