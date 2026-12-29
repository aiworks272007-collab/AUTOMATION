"""Employee 3: Visual & Voice Producer — FLUX/AI art, stock routing, WordBoundary sync & custom thumbnails."""

from __future__ import annotations

import asyncio
import base64
import math
import os
import re
import struct
import subprocess
import textwrap
import time
import wave
import zlib
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import quote

import edge_tts
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps
import requests

from .agnes_provider import (
    agnes_clip_budget,
    build_agnes_prompt,
    generate_agnes_clip,
    is_agnes_available,
    pick_agnes_scene_indices,
)
from .ffmpeg_engine import get_ffmpeg_bin, probe_media
from .quality_rules import compute_voice_tempo
from .tts_fallback import synthesize_scene_with_fallbacks, synthesize_windows_sapi
from .state import (
    MUSIC_DIR,
    SFX_DIR,
    WORK_DIR,
    post_board_message,
    read_board_messages,
    update_agent_state,
)

WIDTH, HEIGHT = 1080, 1920
_POLLINATIONS_DOWN = False
_HF_THROTTLED = False


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in (
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
        "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/system/fonts/Roboto-Bold.ttf",
        "C:/Windows/Fonts/Nirmala.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ):
        if Path(p).exists():
            return ImageFont.truetype(p, size=size)
    return ImageFont.load_default()


def _synth_warm_bgm_ffmpeg(target: Path, bass_hz: float, pad_hz: float) -> bool:
    """Synthesize a warm, low-passed ambient sub-bass pulse track via FFmpeg (zero beepy high sine tones)."""
    try:
        ff = get_ffmpeg_bin()
        expr = (
            f"0.22*sin(2*PI*{bass_hz}*t)*(0.6+0.4*sin(2*PI*2.0*t))"
            f"+0.12*sin(2*PI*{pad_hz}*t)"
            f"+0.08*sin(2*PI*{pad_hz * 1.498:.2f}*t)"
        )
        proc = subprocess.run(
            [
                ff,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"aevalsrc={expr}:s=44100:d=45",
                "-af",
                "lowpass=f=520,aecho=0.6:0.7:180:0.35,afade=t=in:st=0:d=1.2,afade=t=out:st=43:d=2",
                "-c:a",
                "pcm_s16le",
                str(target),
            ],
            capture_output=True,
            check=False,
        )
        return proc.returncode == 0 and target.exists() and target.stat().st_size > 20_000
    except Exception:
        return False


def ensure_royalty_free_music() -> list[Path]:
    """Ensure warm cinematic ambient/pulse royalty-free tracks exist in assets/music/."""
    MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    specs = [
        ("calm_tech.wav", 55.0, 110.0),
        ("upbeat_pulse.wav", 65.41, 130.81),
    ]
    paths: list[Path] = []
    for fname, bass_hz, pad_hz in specs:
        target = MUSIC_DIR / fname
        paths.append(target)
        if target.exists() and target.stat().st_size > 20_000:
            continue
        if _synth_warm_bgm_ffmpeg(target, bass_hz, pad_hz):
            continue
        # Fallback pure Python soft low-frequency ambient pad
        sr = 22050
        total = sr * 40
        with wave.open(str(target), "w") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            buf = bytearray()
            for i in range(total):
                t = i / sr
                env = 0.65 + 0.35 * math.sin(2 * math.pi * 0.5 * t)
                val = 0.6 * math.sin(2 * math.pi * bass_hz * t) + 0.4 * math.sin(2 * math.pi * pad_hz * t)
                sample = int(max(-1.0, min(1.0, val * env * 0.16)) * 32767)
                buf.extend(struct.pack("<h", sample))
            wf.writeframes(bytes(buf))
    return paths


def ensure_sfx_pack() -> dict[str, Path]:
    """Ensure crisp hook boom, transition whoosh, and pop SFX files exist in assets/sfx/."""
    SFX_DIR.mkdir(parents=True, exist_ok=True)
    ff = get_ffmpeg_bin()
    sfx_specs = {
        "boom": [
            "-f", "lavfi", "-i", "aevalsrc=0.75*sin(2*PI*(115*exp(-5.5*t)+42)*t)*exp(-4.2*t):s=44100:d=0.65",
            "-af", "lowpass=f=280",
        ],
        "whoosh": [
            "-f", "lavfi", "-i", "anoisesrc=c=pink:r=44100:d=0.35",
            "-af", "bandpass=f=900:w=600,afade=t=in:st=0:d=0.08,afade=t=out:st=0.14:d=0.20,volume=0.55",
        ],
        "pop": [
            "-f", "lavfi", "-i", "aevalsrc=0.6*sin(2*PI*(620-320*t)*t)*exp(-28*t):s=44100:d=0.16",
            "-af", "lowpass=f=1800",
        ],
    }
    out: dict[str, Path] = {}
    for name, args in sfx_specs.items():
        p = SFX_DIR / f"{name}.wav"
        if not (p.exists() and p.stat().st_size > 1_000):
            subprocess.run(
                [ff, "-hide_banner", "-loglevel", "error", "-y", *args, "-c:a", "pcm_s16le", str(p)],
                capture_output=True,
                check=False,
            )
        if p.exists() and p.stat().st_size > 500:
            out[name] = p
    return out


def _create_fallback_frame(idx: int, out_path: Path) -> None:
    palettes = [
        ((10, 18, 42), (37, 99, 235)),
        ((9, 32, 54), (6, 182, 212)),
        ((35, 14, 52), (168, 85, 247)),
        ((15, 38, 36), (16, 185, 129)),
    ]
    c1, c2 = palettes[idx % len(palettes)]
    img = Image.new("RGB", (WIDTH, HEIGHT), c1)
    draw = ImageDraw.Draw(img)
    for y in range(HEIGHT):
        ratio = y / HEIGHT
        col = tuple(int(c1[i] + (c2[i] - c1[i]) * ratio) for i in range(3))
        draw.line([(0, y), (WIDTH, y)], fill=col)
    img.save(out_path, format="PNG")


def _clean_stock_query(raw_query: str) -> str:
    """Keep concrete literal visual nouns for stock video search."""
    stop = {
        "3d", "animated", "animation", "pixar", "comedy", "dramatic", "cinematic", "ultra",
        "detailed", "no", "text", "vibrant", "lighting", "movie", "still", "scene", "shot",
        "9:16", "hd", "vertical", "stylized", "neon", "glowing", "rim", "light",
    }
    words = [w for w in re.findall(r"[A-Za-z]{3,}", str(raw_query or "")) if w.lower() not in stop]
    return " ".join(words[:3]) or "technology smartphone night"


def _fetch_pexels_video(query: str, out_mp4: Path, page: int = 1) -> bool:
    key = os.getenv("PEXELS_API_KEY", "").strip()
    if not key or "your_" in key:
        return False
    try:
        r = requests.get(
            "https://api.pexels.com/videos/search",
            headers={"Authorization": key},
            params={"query": query, "orientation": "portrait", "per_page": 4, "page": 1},
            timeout=15,
        )
        if r.status_code != 200:
            return False
        videos = r.json().get("videos") or []
        if not videos:
            return False
        vid = videos[page % len(videos)]
        files = sorted(
            [f for f in (vid.get("video_files") or []) if f.get("file_type") == "video/mp4"],
            key=lambda f: abs((f.get("width") or 0) - 1080),
        )
        if not files:
            return False
        vr = requests.get(files[0]["link"], timeout=30)
        if vr.status_code == 200 and len(vr.content) > 50_000:
            out_mp4.write_bytes(vr.content)
            return True
    except Exception:
        pass
    return False


def _fetch_pixabay_video(query: str, out_mp4: Path, idx: int = 0) -> bool:
    key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not key or "your_" in key:
        return False
    try:
        r = requests.get(
            "https://pixabay.com/api/videos/",
            params={"key": key, "q": query, "per_page": 4},
            timeout=15,
        )
        if r.status_code != 200:
            return False
        hits = r.json().get("hits") or []
        if not hits:
            return False
        hit = hits[idx % len(hits)]
        vids = hit.get("videos") or {}
        choice = vids.get("large") or vids.get("medium") or vids.get("small")
        if choice and choice.get("url"):
            vr = requests.get(choice["url"], timeout=30)
            if vr.status_code == 200 and len(vr.content) > 50_000:
                out_mp4.write_bytes(vr.content)
                return True
    except Exception:
        pass
    return False


def _fetch_hf_3d_character(prompt: str, portrait: bool = True) -> bytes | None:
    """Generate crisp AI art via Hugging Face Router (FLUX.1-schnell -> SDXL)."""
    global _HF_THROTTLED
    if _HF_THROTTLED:
        return None
    token = os.getenv("HF_TOKEN", "").strip()
    if not token or "your_" in token:
        return None
    aspect = "vertical 9:16 portrait" if portrait else "16:9 widescreen cinematic thumbnail"
    full_prompt = f"{prompt}, ultra sharp 3D digital art, dramatic volumetric lighting, {aspect}, no text, no watermark"
    params = {"width": 768, "height": 1344} if portrait else {"width": 1280, "height": 720}
    for model in ("black-forest-labs/FLUX.1-schnell", "stabilityai/stable-diffusion-xl-base-1.0"):
        for use_params in (True, False):
            try:
                body: dict[str, Any] = {"inputs": full_prompt}
                if use_params:
                    body["parameters"] = params
                r = requests.post(
                    f"https://router.huggingface.co/hf-inference/models/{model}",
                    headers={"Authorization": f"Bearer {token}", "Accept": "image/png"},
                    json=body,
                    timeout=40,
                )
                if r.status_code == 200 and "image" in r.headers.get("content-type", "") and len(r.content) > 10_000:
                    return r.content
                if r.status_code in {401, 402, 403}:
                    _HF_THROTTLED = True
                    return None
                if r.status_code == 429:
                    break
            except Exception:
                break
    return None


def _fetch_pollinations_image(prompt: str, seed: int, portrait: bool = True) -> bytes | None:
    global _POLLINATIONS_DOWN
    if _POLLINATIONS_DOWN:
        return None
    w, h = (720, 1280) if portrait else (1280, 720)
    try:
        url = (
            f"https://image.pollinations.ai/prompt/{quote(prompt[:260], safe='')}"
            f"?width={w}&height={h}&nologo=true&seed={seed}"
        )
        r = requests.get(url, headers={"User-Agent": "automation-office/2.0"}, timeout=18)
        if r.status_code == 200 and "image" in r.headers.get("content-type", "") and len(r.content) > 8_000:
            return r.content
        if r.status_code in {402, 429}:
            _POLLINATIONS_DOWN = True
    except Exception:
        pass
    return None


def _fetch_ai_horde_free_art(prompt: str, seed: int) -> bytes | None:
    """Zero-key community Stable Diffusion fallback."""
    try:
        r = requests.post(
            "https://stablehorde.net/api/v2/generate/async",
            headers={"apikey": "0000000000", "Client-Agent": "automation-office:2.0"},
            json={
                "prompt": f"{prompt}, cinematic digital art, vibrant sharp focus",
                "params": {"width": 512, "height": 576, "steps": 18, "n": 1, "seed": str(seed)},
            },
            timeout=15,
        )
        if r.status_code != 202:
            return None
        jid = r.json()["id"]
        for _ in range(18):
            time.sleep(3)
            chk = requests.get(f"https://stablehorde.net/api/v2/generate/check/{jid}", timeout=10)
            if chk.status_code == 200 and chk.json().get("done"):
                st = requests.get(f"https://stablehorde.net/api/v2/generate/status/{jid}", timeout=15)
                gens = (st.json().get("generations") or []) if st.status_code == 200 else []
                if gens and gens[0].get("img"):
                    img_ref = gens[0]["img"]
                    if str(img_ref).startswith("http"):
                        ir = requests.get(img_ref, timeout=20)
                        return ir.content if ir.status_code == 200 else None
                    return base64.b64decode(img_ref)
                break
    except Exception:
        pass
    return None


def _fetch_pexels_image(query: str, idx: int = 0, portrait: bool = True) -> bytes | None:
    key = os.getenv("PEXELS_API_KEY", "").strip()
    if not key or "your_" in key:
        return None
    try:
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers={"Authorization": key},
            params={"query": query, "orientation": "portrait" if portrait else "landscape", "per_page": 5},
            timeout=12,
        )
        photos = (r.json().get("photos") or []) if r.status_code == 200 else []
        if photos:
            url = (photos[idx % len(photos)].get("src") or {}).get("large2x")
            if url:
                ir = requests.get(url, timeout=12)
                if ir.status_code == 200:
                    return ir.content
    except Exception:
        pass
    return None


def _fetch_pixabay_image(query: str, idx: int = 0, portrait: bool = True) -> bytes | None:
    key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not key or "your_" in key:
        return None
    try:
        r = requests.get(
            "https://pixabay.com/api/",
            params={"key": key, "q": query, "image_type": "photo", "orientation": "vertical" if portrait else "horizontal", "per_page": 5},
            timeout=12,
        )
        hits = (r.json().get("hits") or []) if r.status_code == 200 else []
        if hits:
            url = hits[idx % len(hits)].get("largeImageURL")
            if url:
                ir = requests.get(url, timeout=12)
                if ir.status_code == 200:
                    return ir.content
    except Exception:
        pass
    return None


def _speaker_voice_params(cfg: dict[str, Any], energy: str = "normal") -> tuple[str, str, str]:
    lang = str(cfg.get("language", "Hindi")).lower()
    is_hindi = "hindi" in lang or "hinglish" in lang
    voice = str(cfg.get("voice", "hi-IN-MadhurNeural" if is_hindi else "en-US-AndrewNeural"))
    if energy == "high":
        return voice, "+12%", "+1Hz"
    if energy == "suspense":
        return voice, "+6%", "-3Hz"
    return voice, "+10%", "-1Hz"


async def _tts_edge_with_timings(text: str, voice: str, rate: str, pitch: str, out_mp3: Path) -> list[dict[str, Any]]:
    """Synthesize speech with Edge-TTS and capture WordBoundary offsets (100-ns ticks -> seconds)."""
    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    word_timings: list[dict[str, Any]] = []
    with out_mp3.open("wb") as f_audio:
        async for chunk in comm.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                f_audio.write(chunk["data"])
            elif ctype == "WordBoundary":
                w_txt = str(chunk.get("text", "")).strip()
                if not w_txt:
                    continue
                start_s = float(chunk.get("offset", 0)) / 10_000_000.0
                dur_s = max(0.08, float(chunk.get("duration", 1_500_000)) / 10_000_000.0)
                word_timings.append({"word": w_txt, "start": round(start_s, 3), "end": round(start_s + dur_s, 3)})
    return word_timings


def _proportional_word_timings(text: str, total_dur: float) -> list[dict[str, Any]]:
    words = [w for w in re.sub(r"\s+", " ", text).strip().split() if w]
    if not words:
        return [{"word": "WATCH", "start": 0.0, "end": max(0.5, total_dur)}]
    weights = [max(2, len(w)) for w in words]
    w_sum = sum(weights)
    cur = 0.05
    usable = max(0.5, total_dur - 0.1)
    out: list[dict[str, Any]] = []
    for w, wt in zip(words, weights):
        seg = usable * (wt / w_sum)
        out.append({"word": w, "start": round(cur, 3), "end": round(cur + seg, 3)})
        cur += seg
    return out


def _tts_offline_windows(text: str, out_mp3: Path) -> bool:
    """Backwards-compatible guarded Windows SAPI fallback (never crashes on Linux)."""
    try:
        return synthesize_windows_sapi(text, out_mp3, ffmpeg_bin=get_ffmpeg_bin())
    except Exception:
        return False


def _synthesize_scene_voice(
    text: str,
    out_mp3: Path,
    voice: str,
    rate: str,
    pitch: str,
    language: str,
) -> tuple[list[dict[str, Any]], str]:
    """Edge-TTS with alternate voice + timeout, then espeak-ng / Windows SAPI fallbacks."""

    def _edge_call(candidate_voice: str) -> list[dict[str, Any]]:
        coro = _tts_edge_with_timings(text, candidate_voice, rate, pitch, out_mp3)
        timings = asyncio.run(asyncio.wait_for(coro, timeout=15.0))
        return timings or []

    try:
        ff = get_ffmpeg_bin()
    except Exception:
        ff = None
    src, timings = synthesize_scene_with_fallbacks(
        text,
        out_mp3,
        voice,
        language,
        _edge_call,
        ffmpeg_bin=ff,
        edge_attempts=2,
        retry_delay=1.2,
    )
    return list(timings or []), src


def _save_high_res_image(img_bytes: bytes, out_path: Path, w: int, h: int) -> bool:
    try:
        im = Image.open(BytesIO(img_bytes)).convert("RGB")
        fitted = ImageOps.fit(im, (w, h), method=Image.Resampling.LANCZOS)
        fitted = ImageEnhance.Contrast(fitted).enhance(1.06)
        fitted = ImageEnhance.Sharpness(fitted).enhance(1.12)
        fitted.save(out_path, format="PNG")
        return True
    except Exception:
        return False


def _render_thumbnail_and_cover(
    bg_bytes: bytes | None,
    fallback_img_path: Path | None,
    thumb_hook: str,
    genre: str,
    out_thumb_jpg: Path,
    out_cover_png: Path,
) -> None:
    """Build both a 1280x720 YouTube thumbnail and a 1080x1920 Shorts 0.55s opening cover card."""
    base_img: Image.Image
    if bg_bytes:
        try:
            base_img = Image.open(BytesIO(bg_bytes)).convert("RGB")
        except Exception:
            base_img = Image.new("RGB", (1280, 720), (14, 24, 52))
    elif fallback_img_path and fallback_img_path.exists():
        base_img = Image.open(fallback_img_path).convert("RGB")
    else:
        base_img = Image.new("RGB", (1280, 720), (14, 24, 52))

    # 1) 1280x720 Custom YouTube Thumbnail
    thumb = ImageOps.fit(base_img, (1280, 720), method=Image.Resampling.LANCZOS)
    thumb = ImageEnhance.Contrast(thumb).enhance(1.14)
    overlay = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for x in range(760):
        alpha = int(195 * (1.0 - x / 760))
        od.line([(x, 0), (x, 720)], fill=(6, 10, 24, alpha))
    od.rectangle([(0, 0), (14, 720)], fill=(250, 204, 21, 255))
    thumb = Image.alpha_composite(thumb.convert("RGBA"), overlay)
    td = ImageDraw.Draw(thumb)

    badge_font = _load_font(30)
    badge = (genre or "AI TECH").upper()[:22]
    td.rounded_rectangle([(46, 56), (46 + len(badge) * 18 + 36, 106)], radius=18, fill=(250, 204, 21, 245))
    td.text((64, 65), badge, font=badge_font, fill=(10, 14, 28, 255))

    hook_font = _load_font(86)
    lines = textwrap.wrap(re.sub(r"\s+", " ", thumb_hook or "AI TRUTH!").strip().upper(), width=14, break_long_words=False)[:3]
    y = 165
    for idx_l, line in enumerate(lines):
        col = (250, 204, 21, 255) if idx_l == 0 else (255, 255, 255, 255)
        td.text((52, y), line, font=hook_font, fill=col, stroke_width=8, stroke_fill=(0, 0, 0, 255))
        y += 105
    thumb.convert("RGB").save(out_thumb_jpg, format="JPEG", quality=92)

    # 2) 1080x1920 Shorts Feed Opening Cover Overlay (transparent PNG layered over Scene 0 first 0.6s)
    cover = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    cd = ImageDraw.Draw(cover)
    cover_font = _load_font(82)
    c_lines = textwrap.wrap(re.sub(r"\s+", " ", thumb_hook or "WAIT FOR IT").strip().upper(), width=15, break_long_words=False)[:2]
    box_h = len(c_lines) * 98 + 48
    top_y = 430
    cd.rounded_rectangle([(70, top_y), (WIDTH - 70, top_y + box_h)], radius=28, fill=(8, 12, 26, 205), outline=(250, 204, 21, 245), width=5)
    cy = top_y + 22
    for idx_l, line in enumerate(c_lines):
        lb = cd.textbbox((0, 0), line, font=cover_font)
        tx = (WIDTH - (lb[2] - lb[0])) // 2
        col = (250, 204, 21, 255) if idx_l == 0 else (255, 255, 255, 255)
        cd.text((tx, cy), line, font=cover_font, fill=col, stroke_width=7, stroke_fill=(0, 0, 0, 255))
        cy += 98
    cover.save(out_cover_png, format="PNG")


def _produce_scene_visual(
    sc: dict[str, Any],
    idx: int,
    visual_mode: str,
    seed: int,
    fallback_kw: str,
    job_dir: Path,
    title: str,
) -> tuple[dict[str, str], str]:
    vis_prompt = str(sc.get("scene_visual", title))
    raw_stock = str(sc.get("stock_query") or fallback_kw or vis_prompt)
    kw = _clean_stock_query(raw_stock)

    clip_mp4 = job_dir / f"clip_{idx}.mp4"
    out_img = job_dir / f"frame_{idx}.png"

    # In stock_mix mode, mix AI art on hook/twist scenes with real vertical video clips on middle scenes
    prefer_video = (visual_mode == "stock_mix") and (idx not in {0, 6})
    if prefer_video:
        if _fetch_pexels_video(kw, clip_mp4, page=idx + 1):
            return {"type": "video", "path": str(clip_mp4), "source": "pexels-video"}, "pexels-video"
        if _fetch_pixabay_video(kw, clip_mp4, idx=idx):
            return {"type": "video", "path": str(clip_mp4), "source": "pixabay-video"}, "pixabay-video"

    # Sharp AI Art first (HF FLUX.1-schnell -> Pollinations 720x1280 -> AI Horde)
    img_bytes = (
        _fetch_hf_3d_character(vis_prompt, portrait=True)
        or _fetch_pollinations_image(vis_prompt, seed=seed + idx, portrait=True)
        or _fetch_ai_horde_free_art(vis_prompt, seed=seed + idx)
    )
    if img_bytes and _save_high_res_image(img_bytes, out_img, WIDTH, HEIGHT):
        src_name = "hf-flux" if not _HF_THROTTLED and os.getenv("HF_TOKEN", "").strip() else "ai-art"
        return {"type": "image", "path": str(out_img), "source": src_name}, src_name

    # Fall back to real moving stock video before static stock photo
    if _fetch_pexels_video(kw, clip_mp4, page=idx + 1):
        return {"type": "video", "path": str(clip_mp4), "source": "pexels-video"}, "pexels-video"
    if _fetch_pixabay_video(kw, clip_mp4, idx=idx):
        return {"type": "video", "path": str(clip_mp4), "source": "pixabay-video"}, "pixabay-video"

    stock_bytes = _fetch_pexels_image(kw, idx=idx, portrait=True) or _fetch_pixabay_image(kw, idx=idx, portrait=True)
    if stock_bytes and _save_high_res_image(stock_bytes, out_img, WIDTH, HEIGHT):
        return {"type": "image", "path": str(out_img), "source": "stock-photo"}, "stock-photo"

    _create_fallback_frame(idx, out_img)
    return {"type": "image", "path": str(out_img), "source": "procedural"}, "procedural"


def produce_visuals_and_voice(
    cfg: dict[str, Any],
    script_data: dict[str, Any],
    video_id: str,
) -> dict[str, Any]:
    start = time.perf_counter()
    update_agent_state("visual_producer", "working", f"Producing AI art, thumbnails & WordBoundary TTS for {video_id}", "Synthesizing scenes...")
    _ = read_board_messages("visual_producer", days=7)
    music_tracks = ensure_royalty_free_music()
    sfx_pack = ensure_sfx_pack()

    job_dir = WORK_DIR / video_id
    job_dir.mkdir(parents=True, exist_ok=True)
    scenes = list(script_data.get("scenes") or [])
    if not scenes:
        scenes = [{"speaker": "narrator", "line": script_data["spoken_script"], "scene_visual": script_data["title"], "caption": script_data["hook"], "energy": "high"}]

    scene_audios: list[str] = []
    scene_word_timings: list[list[dict[str, Any]]] = []
    media_items: list[dict[str, str]] = []
    voice_sources: set[str] = set()
    visual_sources: set[str] = set()
    visual_source_counts: dict[str, int] = {}
    agnes_clips: list[dict[str, Any]] = []

    consistent_seed = (zlib.crc32(video_id.encode("utf-8")) % 90000) + 1000
    visual_mode = str(script_data.get("visual_mode", "ai_art"))
    keywords = list(script_data.get("visual_keywords") or [script_data.get("genre", "technology")])
    language = str(cfg.get("language", "Hindi"))

    agnes_budget = agnes_clip_budget(cfg, "youtube")
    agnes_scene_indices = set(pick_agnes_scene_indices(len(scenes), agnes_budget, "youtube"))
    agnes_cache_dir = WORK_DIR / "_agnes_cache"
    topic_for_visual = str(script_data.get("topic") or script_data.get("title") or "")

    for idx, sc in enumerate(scenes):
        sc_mp3 = job_dir / f"voice_{idx}.mp3"
        energy = str(sc.get("energy", "high" if idx in {0, len(scenes) - 2} else "normal"))
        voice, rate, pitch = _speaker_voice_params(cfg, energy=energy)
        line_txt = str(sc.get("line", "")).strip() or str(script_data.get("hook", "Watch this"))

        try:
            timings, voice_src = _synthesize_scene_voice(line_txt, sc_mp3, voice, rate, pitch, language)
            voice_sources.add(voice_src)
        except Exception as exc:
            raise RuntimeError(f"TTS failed on scene {idx}: {exc}") from exc

        if not timings:
            sc_dur = float(probe_media(sc_mp3, default_dur=3.2)["duration_sec"])
            timings = _proportional_word_timings(line_txt, sc_dur)

        scene_audios.append(str(sc_mp3))
        scene_word_timings.append(timings)

        fb_kw = str(keywords[idx % len(keywords)])
        m_item: dict[str, str] | None = None
        src_tag = ""

        if idx in agnes_scene_indices:
            agnes_prompt = build_agnes_prompt(
                topic=topic_for_visual,
                scene_visual=str(sc.get("scene_visual", "")),
                scene_line=line_txt,
                platform="youtube",
            )
            agnes_path = job_dir / f"agnes_hero_{idx}.mp4"
            agnes_res = generate_agnes_clip(
                prompt=agnes_prompt,
                out_path=agnes_path,
                cfg=cfg,
                cache_dir=agnes_cache_dir,
                seed=consistent_seed + idx,
            )
            agnes_ok = bool(agnes_res.get("ok")) and Path(str(agnes_res.get("path", ""))).exists()
            agnes_clips.append(
                {
                    "scene_index": idx,
                    "ok": agnes_ok,
                    "cached": bool(agnes_res.get("cached")),
                    "error": str(agnes_res.get("error", ""))[:180],
                }
            )
            if agnes_ok:
                m_item = {
                    "type": "video",
                    "path": str(agnes_res["path"]),
                    "source": "agnes-video",
                }
                src_tag = "agnes-video"

        if m_item is None:
            m_item, src_tag = _produce_scene_visual(
                sc=sc,
                idx=idx,
                visual_mode=visual_mode,
                seed=consistent_seed,
                fallback_kw=fb_kw,
                job_dir=job_dir,
                title=str(script_data.get("title", "")),
            )
        media_items.append(m_item)
        visual_sources.add(src_tag)
        visual_source_counts[src_tag] = visual_source_counts.get(src_tag, 0) + 1

    # Custom Thumbnail (1280x720 JPG) & Opening Hook Cover Overlay (1080x1920 PNG)
    thumb_prompt = str(script_data.get("thumbnail_prompt") or scenes[0].get("scene_visual") or script_data["title"])
    thumb_hook = str(script_data.get("thumbnail_hook") or script_data.get("hook") or "AI TRUTH")
    thumb_bg_bytes = (
        _fetch_hf_3d_character(thumb_prompt, portrait=False)
        or _fetch_pollinations_image(thumb_prompt, seed=consistent_seed + 99, portrait=False)
        or _fetch_pexels_image(_clean_stock_query(thumb_prompt), idx=0, portrait=False)
    )
    first_img = next((Path(m["path"]) for m in media_items if m["type"] == "image"), None)
    thumb_jpg = job_dir / f"{video_id}_thumb.jpg"
    cover_png = job_dir / f"{video_id}_cover.png"
    _render_thumbnail_and_cover(
        bg_bytes=thumb_bg_bytes,
        fallback_img_path=first_img,
        thumb_hook=thumb_hook,
        genre=str(script_data.get("genre", "AI & Tech")),
        out_thumb_jpg=thumb_jpg,
        out_cover_png=cover_png,
    )

    # Fit narration into the strict 28-38s QA window without changing pitch.
    # Edge-TTS duration varies by language/voice, so apply one gentle atempo pass
    # when needed and scale WordBoundary captions by the inverse factor.
    scene_durations = [float(probe_media(Path(p), default_dur=3.2)["duration_sec"]) for p in scene_audios]
    pads = [0.03] * max(0, len(scene_audios) - 1) + [0.25]
    tempo = compute_voice_tempo(
        scene_durations,
        pads,
        min_duration=float(cfg.get("min_duration_seconds", 28)),
        max_duration=float(cfg.get("max_duration_seconds", 38)),
        target_sec=33.0,
    )
    if tempo != 1.0:
        fit_ok = True
        for idx, audio_str in enumerate(scene_audios):
            src = Path(audio_str)
            tmp = src.with_name(f"{src.stem}_fit.mp3")
            proc = subprocess.run(
                [
                    ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-i", str(src), "-af", f"atempo={tempo:.4f}",
                    "-c:a", "libmp3lame", "-q:a", "4", str(tmp),
                ],
                capture_output=True,
                check=False,
            )
            if proc.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 500:
                fit_ok = False
                if tmp.exists():
                    try:
                        tmp.unlink()
                    except Exception:
                        pass
                break
            os.replace(tmp, src)
            scene_audios[idx] = str(src)
            scene_word_timings[idx] = [
                {
                    **w,
                    "start": round(float(w.get("start", 0.0)) / tempo, 3),
                    "end": round(float(w.get("end", 0.0)) / tempo, 3),
                }
                for w in scene_word_timings[idx]
            ]
        print(f"[VOICE] Fitted narration to target window (atempo={tempo:.4f}, ok={fit_ok})")

    voiceover_mp3 = job_dir / "voiceover.mp3"
    concat_a = job_dir / "audio_concat.txt"
    concat_a.write_text("\n".join(f"file '{Path(p).as_posix()}'" for p in scene_audios), encoding="utf-8")
    ffmpeg = get_ffmpeg_bin()
    subprocess.run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_a), "-c", "copy", str(voiceover_mp3)], capture_output=True, check=False)

    bgm_idx = 0 if "mystery" in str(script_data.get("genre", "")).lower() or "psychology" in str(script_data.get("genre", "")).lower() else 1
    post_board_message(
        "visual_producer",
        "video_editor",
        "info",
        f"Assets ready for {video_id}: visuals={sorted(visual_sources)}, WordBoundary cues={sum(len(t) for t in scene_word_timings)}, thumb={thumb_jpg.name}.",
        video_id=video_id,
    )
    update_agent_state(
        "visual_producer",
        "done",
        f"Produced {len(scenes)} visuals + thumbnail",
        f"Visuals: {','.join(sorted(visual_sources))}; Voices: {','.join(sorted(voice_sources))}.",
        time_taken_sec=time.perf_counter() - start,
    )
    return {
        "audio_path": str(voiceover_mp3),
        "scene_audios": scene_audios,
        "scene_word_timings": scene_word_timings,
        "media_items": media_items,
        "image_paths": [m["path"] for m in media_items],
        "music_path": str(music_tracks[bgm_idx]),
        "sfx_paths": {k: str(v) for k, v in sfx_pack.items()},
        "thumb_path": str(thumb_jpg),
        "cover_overlay_path": str(cover_png),
        "visual_sources": sorted(visual_sources),
        "visual_source_counts": visual_source_counts,
        "agnes_clips": agnes_clips,
        "agnes_enabled": is_agnes_available(cfg),
        "voice_sources": sorted(voice_sources),
    }
