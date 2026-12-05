"""Employee 3: Visual & Voice Producer — multi-character edge-tts voices + 3D character art (HF/Pollinations/Pexels)."""

from __future__ import annotations

import asyncio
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
    cx, cy = WIDTH // 2, HEIGHT // 2 - 100
    for rad in (400, 270, 150):
        ring = tuple(min(255, c2[i] + 45) for i in range(3))
        draw.ellipse([(cx - rad, cy - rad), (cx + rad, cy + rad)], outline=ring, width=4)
    img.save(out_path, format="PNG")


def _fetch_hf_3d_character(prompt: str) -> bytes | None:
    """Free 3D animated character image generation via HuggingFace Inference API (HF_TOKEN)."""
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


def _fetch_pexels_image(query: str) -> bytes | None:
    key = os.getenv("PEXELS_API_KEY", "").strip()
    if not key or "your_" in key:
        return None
    try:
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers={"Authorization": key},
            params={"query": query, "orientation": "portrait", "per_page": 1},
            timeout=12,
        )
        if r.status_code == 200 and r.json().get("photos"):
            url = (r.json()["photos"][0].get("src") or {}).get("large2x")
            if url:
                ir = requests.get(url, timeout=12)
                if ir.status_code == 200:
                    return ir.content
    except Exception:
        pass
    return None


def _fetch_pixabay_image(query: str) -> bytes | None:
    key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not key or "your_" in key:
        return None
    try:
        r = requests.get(
            "https://pixabay.com/api/",
            params={"key": key, "q": query, "image_type": "photo", "orientation": "vertical", "per_page": 1},
            timeout=12,
        )
        if r.status_code == 200 and r.json().get("hits"):
            url = r.json()["hits"][0].get("largeImageURL")
            if url:
                ir = requests.get(url, timeout=12)
                if ir.status_code == 200:
                    return ir.content
    except Exception:
        pass
    return None


def _speaker_voice_params(cfg: dict[str, Any]) -> tuple[str, str, str]:
    """Pick one consistent expressive personality voice per series, tuned for confident pacing."""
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
    update_agent_state("visual_producer", "working", f"Producing 3D visuals & character voices for {video_id}", "Reading board...")
    _ = read_board_messages("visual_producer", days=7)
    music_tracks = ensure_royalty_free_music()

    job_dir = WORK_DIR / video_id
    job_dir.mkdir(parents=True, exist_ok=True)
    scenes = list(script_data.get("scenes") or [])
    if not scenes:
        scenes = [{"speaker": "narrator", "line": script_data["spoken_script"], "scene_visual": script_data["title"], "caption": script_data["hook"]}]

    scene_audios: list[str] = []
    image_paths: list[str] = []
    voice_sources: set[str] = set()
    visual_sources: set[str] = set()

    # Deterministic seed per video_id across every scene frame for visual character consistency
    consistent_seed = (zlib.crc32(video_id.encode("utf-8")) % 90000) + 1000
    voice, rate, pitch = _speaker_voice_params(cfg)

    for idx, sc in enumerate(scenes):
        sc_mp3 = job_dir / f"voice_{idx}.mp3"
        try:
            asyncio.run(_tts_edge(str(sc["line"]), voice, rate, pitch, sc_mp3))
            voice_sources.add(f"edge-tts:{voice}")
        except Exception:
            if _tts_offline_windows(str(sc["line"]), sc_mp3):
                voice_sources.add("windows-sapi-offline")
            else:
                raise RuntimeError(f"TTS failed on scene {idx}")
        scene_audios.append(str(sc_mp3))

        # Generate scene image using the same seed & prompt DNA across every frame for consistency
        vis_prompt = str(sc.get("scene_visual", script_data["title"]))
        img_bytes = (
            _fetch_hf_3d_character(vis_prompt)
            or _fetch_pollinations_image(vis_prompt, seed=consistent_seed)
            or _fetch_pexels_image(vis_prompt[:40])
            or _fetch_pixabay_image(vis_prompt[:40])
        )
        out_img = job_dir / f"frame_{idx}.png"
        if img_bytes:
            try:
                Image.open(BytesIO(img_bytes)).convert("RGB").resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS).save(out_img, format="PNG")
                image_paths.append(str(out_img))
                visual_sources.add("ai-3d-art")
                continue
            except Exception:
                pass
        _create_fallback_frame(idx, out_img)
        image_paths.append(str(out_img))
        visual_sources.add("procedural")

    # Concatenate scene audios into voiceover.mp3 for reference
    voiceover_mp3 = job_dir / "voiceover.mp3"
    concat_a = job_dir / "audio_concat.txt"
    concat_a.write_text("\n".join(f"file '{Path(p).as_posix()}'" for p in scene_audios), encoding="utf-8")
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_a), "-c", "copy", str(voiceover_mp3)], capture_output=True, check=False)

    post_board_message(
        "visual_producer",
        "video_editor",
        "info",
        f"Multi-character assets ready for {video_id}: voices={','.join(sorted(voice_sources))}, visuals={','.join(sorted(visual_sources))}.",
        video_id=video_id,
    )
    update_agent_state(
        "visual_producer",
        "done",
        f"Produced {len(scenes)} character scenes",
        f"Voices: {','.join(sorted(voice_sources))}; Visuals: {','.join(sorted(visual_sources))}.",
        time_taken_sec=time.perf_counter() - start,
    )
    return {
        "audio_path": str(voiceover_mp3),
        "scene_audios": scene_audios,
        "image_paths": image_paths,
        "music_path": str(music_tracks[1]),
        "visual_sources": sorted(visual_sources),
    }
