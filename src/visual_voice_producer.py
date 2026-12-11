"""Employee 3: Visual & Voice Producer — Pexels/Pixabay moving video clips, HF/AI Horde 3D art, & consistent voice."""

from __future__ import annotations

import asyncio
import base64
import math
import os
import struct
import subprocess
import time
import wave
import zlib
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import quote

import edge_tts
import imageio_ffmpeg
import requests
from PIL import Image, ImageDraw

from .state import (
    MUSIC_DIR,
    WORK_DIR,
    post_board_message,
    read_board_messages,
    update_agent_state,
)

WIDTH, HEIGHT = 1080, 1920
_POLLINATIONS_DOWN = False


def ensure_royalty_free_music() -> list[Path]:
    MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    specs = [
        ("calm_tech.wav", [(220.0, 261.63, 329.63), (174.61, 220.0, 261.63), (196.0, 246.94, 293.66)], 0.20),
        ("upbeat_pulse.wav", [(261.63, 329.63, 392.0), (220.0, 261.63, 329.63), (246.94, 293.66, 392.0)], 0.25),
    ]
    paths: list[Path] = []
    for fname, chords, amp in specs:
        target = MUSIC_DIR / fname
        paths.append(target)
        if target.exists() and target.stat().st_size > 10_000:
            continue
        sr = 22050
        total = sr * 65
        chord_len = sr * 4
        with wave.open(str(target), "w") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            buf = bytearray()
            for i in range(total):
                t = i / sr
                freqs = chords[(i // chord_len) % len(chords)]
                env = 0.72 + 0.28 * math.sin(2 * math.pi * 0.5 * t)
                val = sum(math.sin(2 * math.pi * f * t) for f in freqs) / len(freqs)
                sample = int(max(-1.0, min(1.0, val * env * amp)) * 32767)
                buf.extend(struct.pack("<h", sample))
            wf.writeframes(bytes(buf))
    return paths


def _create_fallback_frame(idx: int, out_path: Path) -> None:
    palettes = [
        ((14, 22, 48), (109, 40, 217)),
        ((9, 43, 68), (8, 145, 178)),
        ((46, 16, 48), (219, 39, 119)),
        ((17, 45, 38), (5, 150, 105)),
        ((41, 24, 15), (217, 119, 6)),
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
    """Keep literal visual nouns for stock APIs so abstract words don't return random text graphics."""
    import re
    stop = {"3d", "animated", "animation", "pixar", "comedy", "dramatic", "cinematic", "ultra", "detailed", "no", "text", "vibrant", "lighting", "movie", "still", "scene", "shot", "9:16", "hd", "vertical"}
    words = [w for w in re.findall(r"[A-Za-z]{3,}", str(raw_query or "")) if w.lower() not in stop]
    return " ".join(words[:3]) or "modern city night"


def _fetch_pexels_video(query: str, out_mp4: Path, page: int = 1) -> bool:
    """Download a REAL vertical moving HD video clip from Pexels Free Videos API."""
    key = os.getenv("PEXELS_API_KEY", "").strip()
    if not key or "your_" in key:
        return False
    try:
        r = requests.get(
            "https://api.pexels.com/videos/search",
            headers={"Authorization": key},
            params={"query": query, "orientation": "portrait", "per_page": 3, "page": page},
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
            key=lambda f: abs((f.get("width") or 0) - 720),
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
    """Download a REAL moving HD video clip from Pixabay Free Videos API."""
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
        choice = vids.get("medium") or vids.get("small") or vids.get("large")
        if choice and choice.get("url"):
            vr = requests.get(choice["url"], timeout=30)
            if vr.status_code == 200 and len(vr.content) > 50_000:
                out_mp4.write_bytes(vr.content)
                return True
    except Exception:
        pass
    return False


def _fetch_hf_3d_character(prompt: str) -> bytes | None:
    token = os.getenv("HF_TOKEN", "").strip()
    if not token or "your_" in token:
        return None
    for model in ("black-forest-labs/FLUX.1-schnell", "stabilityai/stable-diffusion-xl-base-1.0"):
        try:
            r = requests.post(
                f"https://router.huggingface.co/hf-inference/models/{model}",
                headers={"Authorization": f"Bearer {token}"},
                json={"inputs": f"{prompt}, 3D Pixar animation movie still, vertical 9:16, ultra detailed, no text"},
                timeout=35,
            )
            if r.status_code == 200 and "image" in r.headers.get("content-type", ""):
                return r.content
        except Exception:
            continue
    return None


def _fetch_ai_horde_free_art(prompt: str, seed: int) -> bytes | None:
    """100% free, zero-key community Stable Diffusion generation (512x576 stays within anonymous kudos)."""
    try:
        r = requests.post(
            "https://stablehorde.net/api/v2/generate/async",
            headers={"apikey": "0000000000", "Client-Agent": "automation-office:1.0"},
            json={
                "prompt": f"{prompt}, 3D animated movie still, cinematic lighting, vibrant",
                "params": {"width": 512, "height": 576, "steps": 16, "n": 1, "seed": str(seed)},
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


def _fetch_pollinations_image(prompt: str, seed: int) -> bytes | None:
    global _POLLINATIONS_DOWN
    if _POLLINATIONS_DOWN:
        return None
    try:
        url = f"https://image.pollinations.ai/prompt/{quote(prompt[:260], safe='')}?width=540&height=960&nologo=true&seed={seed}"
        r = requests.get(url, headers={"User-Agent": "automation-office/1.0"}, timeout=15)
        if r.status_code == 200 and "image" in r.headers.get("content-type", ""):
            return r.content
        if r.status_code in {402, 429}:
            _POLLINATIONS_DOWN = True
    except Exception:
        pass
    return None


def _fetch_pexels_image(query: str, idx: int = 0) -> bytes | None:
    key = os.getenv("PEXELS_API_KEY", "").strip()
    if not key or "your_" in key:
        return None
    try:
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers={"Authorization": key},
            params={"query": query, "orientation": "portrait", "per_page": 5},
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


def _fetch_pixabay_image(query: str, idx: int = 0) -> bytes | None:
    key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not key or "your_" in key:
        return None
    try:
        r = requests.get(
            "https://pixabay.com/api/",
            params={"key": key, "q": query, "image_type": "photo", "orientation": "vertical", "per_page": 5},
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


def _speaker_voice_params(cfg: dict[str, Any]) -> tuple[str, str, str]:
    lang = str(cfg.get("language", "Hindi")).lower()
    is_hindi = "hindi" in lang or "hinglish" in lang
    voice = str(cfg.get("voice", "hi-IN-MadhurNeural" if is_hindi else "en-US-AndrewNeural"))
    return voice, "+6%", "-2Hz"


async def _tts_edge(text: str, voice: str, rate: str, pitch: str, out_mp3: Path) -> None:
    await edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch).save(str(out_mp3))


def _tts_offline_windows(text: str, out_mp3: Path) -> bool:
    wav = out_mp3.with_suffix(".wav")
    safe = text.replace("'", " ").replace('"', " ")
    ps = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.SetOutputToWaveFile('{wav}'); $s.Speak('{safe}'); $s.Dispose()"
    )
    proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, check=False)
    if proc.returncode == 0 and wav.exists() and wav.stat().st_size > 1000:
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        subprocess.run([ffmpeg, "-y", "-i", str(wav), "-c:a", "libmp3lame", "-b:a", "192k", str(out_mp3)], capture_output=True, check=False)
        return out_mp3.exists()
    return False


def produce_visuals_and_voice(
    cfg: dict[str, Any],
    script_data: dict[str, Any],
    video_id: str,
) -> dict[str, Any]:
    start = time.perf_counter()
    update_agent_state("visual_producer", "working", f"Producing moving clips/art & voice for {video_id}", "Fetching real visuals...")
    _ = read_board_messages("visual_producer", days=7)
    music_tracks = ensure_royalty_free_music()

    job_dir = WORK_DIR / video_id
    job_dir.mkdir(parents=True, exist_ok=True)
    scenes = list(script_data.get("scenes") or [])
    if not scenes:
        scenes = [{"speaker": "narrator", "line": script_data["spoken_script"], "scene_visual": script_data["title"], "caption": script_data["hook"]}]

    scene_audios: list[str] = []
    media_items: list[dict[str, str]] = []
    voice_sources: set[str] = set()
    visual_sources: set[str] = set()

    consistent_seed = (zlib.crc32(video_id.encode("utf-8")) % 90000) + 1000
    voice, rate, pitch = _speaker_voice_params(cfg)
    keywords = list(script_data.get("visual_keywords") or [script_data.get("genre", "nature")])

    for idx, sc in enumerate(scenes):
        sc_mp3 = job_dir / f"voice_{idx}.mp3"
        ok_tts = False
        for _ in range(2):
            try:
                asyncio.run(_tts_edge(str(sc["line"]), voice, rate, pitch, sc_mp3))
                voice_sources.add(f"edge-tts:{voice}")
                ok_tts = True
                break
            except Exception:
                time.sleep(1)
        if not ok_tts:
            if _tts_offline_windows(str(sc["line"]), sc_mp3):
                voice_sources.add("windows-sapi-offline")
            else:
                raise RuntimeError(f"TTS failed on scene {idx}")
        scene_audios.append(str(sc_mp3))

        # 1) Try REAL moving HD video clips first using literal scene visual keywords (Pexels Video -> Pixabay Video)
        raw_scene_q = str(sc.get("scene_visual", ""))
        kw_src = raw_scene_q if raw_scene_q else str(keywords[idx % len(keywords)])
        kw = _clean_stock_query(kw_src)
        clip_mp4 = job_dir / f"clip_{idx}.mp4"
        if _fetch_pexels_video(kw, clip_mp4, page=idx + 1):
            media_items.append({"type": "video", "path": str(clip_mp4), "source": "pexels-video"})
            visual_sources.add("pexels-video")
            continue
        if _fetch_pixabay_video(kw, clip_mp4, idx=idx):
            media_items.append({"type": "video", "path": str(clip_mp4), "source": "pixabay-video"})
            visual_sources.add("pixabay-video")
            continue

        # 2) Otherwise generate AI art (HF_TOKEN -> zero-key AI Horde -> Pollinations -> Pexels/Pixabay photo)
        vis_prompt = str(sc.get("scene_visual", script_data["title"]))
        img_bytes = (
            _fetch_hf_3d_character(vis_prompt)
            or _fetch_ai_horde_free_art(vis_prompt, seed=consistent_seed + idx)
            or _fetch_pollinations_image(vis_prompt, seed=consistent_seed)
            or _fetch_pexels_image(kw, idx=idx)
            or _fetch_pixabay_image(kw, idx=idx)
        )
        out_img = job_dir / f"frame_{idx}.png"
        if img_bytes:
            try:
                Image.open(BytesIO(img_bytes)).convert("RGB").resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS).save(out_img, format="PNG")
                media_items.append({"type": "image", "path": str(out_img), "source": "ai-or-stock-image"})
                visual_sources.add("ai-or-stock-image")
                continue
            except Exception:
                pass

        _create_fallback_frame(idx, out_img)
        media_items.append({"type": "image", "path": str(out_img), "source": "procedural"})
        visual_sources.add("procedural")

    voiceover_mp3 = job_dir / "voiceover.mp3"
    concat_a = job_dir / "audio_concat.txt"
    concat_a.write_text("\n".join(f"file '{Path(p).as_posix()}'" for p in scene_audios), encoding="utf-8")
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_a), "-c", "copy", str(voiceover_mp3)], capture_output=True, check=False)

    post_board_message(
        "visual_producer",
        "video_editor",
        "info",
        f"Assets ready for {video_id}: voices={','.join(sorted(voice_sources))}, visuals={','.join(sorted(visual_sources))}.",
        video_id=video_id,
    )
    update_agent_state(
        "visual_producer",
        "done",
        f"Produced {len(scenes)} scenes",
        f"Visuals: {','.join(sorted(visual_sources))}; Voices: {','.join(sorted(voice_sources))}.",
        time_taken_sec=time.perf_counter() - start,
    )
    return {
        "audio_path": str(voiceover_mp3),
        "scene_audios": scene_audios,
        "media_items": media_items,
        "image_paths": [m["path"] for m in media_items],
        "music_path": str(music_tracks[1]),
        "visual_sources": sorted(visual_sources),
    }
