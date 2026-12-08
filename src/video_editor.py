"""Employee 4: Video Editor — renders moving video clips & AI scenes with mobile-safe captions & normalized voice."""

from __future__ import annotations

import math
import re
import subprocess
import textwrap
import time
from pathlib import Path
from typing import Any

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

from .state import (
    WORK_DIR,
    post_board_message,
    read_board_messages,
    read_playbook,
    update_agent_state,
)

WIDTH, HEIGHT = 1080, 1920
FPS = 24


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in ("C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if Path(p).exists():
            return ImageFont.truetype(p, size=size)
    return ImageFont.load_default()


def _probe_duration(path: Path) -> float:
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    proc = subprocess.run([ffmpeg, "-i", str(path)], capture_output=True, text=True, check=False)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr)
    if not m:
        return 4.5
    h, mn, s = m.groups()
    return max(2.2, int(h) * 3600 + int(mn) * 60 + float(s))


def _run_ffmpeg(args: list[str]) -> None:
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    proc = subprocess.run([ffmpeg, "-y", *args], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg error ({proc.returncode}): {proc.stderr[-600:]}")


def _render_caption_overlay(out_path: Path, text: str, progress: float) -> None:
    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Bottom vignette keeping caption area readable above YouTube/IG UI bars
    for y in range(HEIGHT - 920, HEIGHT):
        alpha = int(175 * ((y - (HEIGHT - 920)) / 920))
        draw.line([(0, y), (WIDTH, y)], fill=(5, 8, 20, alpha))

    draw.rectangle([(0, 0), (WIDTH, 14)], fill=(255, 255, 255, 55))
    draw.rectangle([(0, 0), (max(20, int(WIDTH * progress)), 14)], fill=(250, 204, 21, 245))

    font = _load_font(68)
    lines = textwrap.wrap(re.sub(r"\s+", " ", text).strip().upper(), width=18, break_long_words=False)[:2]
    if not lines:
        lines = ["WATCH NOW"]
    line_h = 84
    box_h = len(lines) * line_h + 34
    # Sleek modern viral caption card positioned safely above YouTube/IG UI bars
    top_y = HEIGHT - 760
    draw.rounded_rectangle(
        [(110, top_y), (WIDTH - 110, top_y + box_h)],
        radius=24,
        fill=(8, 11, 24, 175),
    )

    y = top_y + 16
    for idx_line, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font)
        tx = (WIDTH - (bbox[2] - bbox[0])) // 2
        text_color = (250, 204, 21, 255) if idx_line == 0 else (255, 255, 255, 255)
        draw.text((tx, y), line, font=font, fill=text_color, stroke_width=5, stroke_fill=(0, 0, 0, 255))
        y += line_h

    overlay.save(out_path, format="PNG")


def edit_short_video(
    cfg: dict[str, Any],
    script_data: dict[str, Any],
    assets: dict[str, Any],
    video_id: str,
) -> Path:
    start = time.perf_counter()
    update_agent_state("video_editor", "working", f"Editing {video_id}", "Rendering clips, captions & normalized audio...")

    messages = read_board_messages("video_editor", days=7)
    _ = read_playbook()
    acted_note = messages[-1]["text"][:80] if messages else "Dynamic pacing"

    job_dir = WORK_DIR / video_id
    job_dir.mkdir(parents=True, exist_ok=True)
    output_mp4 = job_dir / f"{video_id}_final.mp4"

    music_path = Path(assets["music_path"])
    media_items = assets.get("media_items") or [{"type": "image", "path": p} for p in assets["image_paths"]]
    scene_audios = [Path(p) for p in (assets.get("scene_audios") or [])]
    scenes = list(script_data.get("scenes") or [])
    captions = list(script_data.get("captions_segments") or [script_data.get("hook", "Watch!")])

    seg_videos: list[Path] = []
    total_dur = 0.0
    seg_count = len(media_items)

    for idx, media in enumerate(media_items):
        media_path = Path(media["path"])
        is_video = media.get("type") == "video"
        audio_p = scene_audios[idx] if idx < len(scene_audios) else Path(assets["audio_path"])
        sc_dur = _probe_duration(audio_p)
        pad = 0.30 if idx == seg_count - 1 else 0.08
        dur = sc_dur + pad
        total_dur += dur
        frames = max(24, int(math.ceil(dur * FPS)))

        cap_text = str(scenes[idx].get("caption", captions[idx % len(captions)])) if idx < len(scenes) else captions[idx % len(captions)]
        ov_path = job_dir / f"cap_{idx}.png"
        _render_caption_overlay(ov_path, cap_text, (idx + 1) / seg_count)

        seg_mp4 = job_dir / f"seg_{idx}.mp4"
        if is_video:
            # Real moving vertical video clip cropped cleanly to 1080x1920
            bg_filter = f"[0:v]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT},fps={FPS},format=yuv420p[bg]"
            in_args = ["-stream_loop", "-1", "-i", str(media_path)]
        else:
            mode = idx % 4
            if mode == 0:
                bg_filter = f"[0:v]scale=620:-1,zoompan=z='min(zoom+0.0009,1.15)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=540x960:fps={FPS},scale={WIDTH}:{HEIGHT}:flags=bilinear,format=yuv420p[bg]"
            elif mode == 1:
                bg_filter = f"[0:v]scale=650:-1,zoompan=z='1.12':x='(iw-iw/zoom)*(on/{frames})':y='ih/2-(ih/zoom/2)':d={frames}:s=540x960:fps={FPS},scale={WIDTH}:{HEIGHT}:flags=bilinear,format=yuv420p[bg]"
            elif mode == 2:
                bg_filter = f"[0:v]scale=620:-1,zoompan=z='max(1.15-0.0009*on,1.02)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=540x960:fps={FPS},scale={WIDTH}:{HEIGHT}:flags=bilinear,format=yuv420p[bg]"
            else:
                bg_filter = f"[0:v]scale=650:-1,zoompan=z='1.12':x='(iw-iw/zoom)*(1-on/{frames})':y='ih/2-(ih/zoom/2)':d={frames}:s=540x960:fps={FPS},scale={WIDTH}:{HEIGHT}:flags=bilinear,format=yuv420p[bg]"
            in_args = ["-i", str(media_path)]

        _run_ffmpeg(
            [
                *in_args,
                "-i",
                str(ov_path),
                "-i",
                str(audio_p),
                "-filter_complex",
                f"{bg_filter};[bg][1:v]overlay=0:0[v];[2:a]apad=pad_dur={pad}[a]",
                "-map",
                "[v]",
                "-map",
                "[a]",
                "-t",
                f"{dur:.3f}",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "24000",
                str(seg_mp4),
            ]
        )
        seg_videos.append(seg_mp4)

    concat_txt = job_dir / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_videos), encoding="utf-8")
    merged_mp4 = job_dir / "merged_scenes.mp4"
    _run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(merged_mp4)])

    _run_ffmpeg(
        [
            "-i",
            str(merged_mp4),
            "-i",
            str(music_path),
            "-filter_complex",
            "[0:a]acompressor=threshold=-18dB:ratio=3:attack=10:release=120,loudnorm=I=-16:TP=-1.5:LRA=11[vo];[1:a]volume=0.08[bgm];[vo][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]",
            "-map",
            "0:v",
            "-map",
            "[aout]",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-shortest",
            "-movflags",
            "+faststart",
            str(output_mp4),
        ]
    )

    post_board_message(
        "video_editor",
        "quality_checker",
        "request",
        f"Edited {video_id} ({total_dur:.1f}s, mobile-safe captions + normalized voice; {acted_note}). Verify quality.",
        video_id=video_id,
    )
    update_agent_state(
        "video_editor",
        "done",
        f"Edited {video_id}",
        f"Rendered 1080x1920 MP4 ({total_dur:.1f}s) with captions & BGM.",
        time_taken_sec=time.perf_counter() - start,
    )
    return output_mp4
