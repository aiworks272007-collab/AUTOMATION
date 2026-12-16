"""Employee 4: Video Editor — 1080x1920 30FPS Lanczos motion, WordBoundary pop captions, cover hook & SFX."""

from __future__ import annotations

import math
import re
import textwrap
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from .ffmpeg_engine import FFmpegCommand, probe_media
from .state import (
    WORK_DIR,
    post_board_message,
    read_board_messages,
    read_playbook,
    update_agent_state,
)

WIDTH, HEIGHT = 1080, 1920
FPS = 30


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in (
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
        "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/system/fonts/Roboto-Bold.ttf",
        "C:/Windows/Fonts/Nirmala.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
    ):
        if Path(p).exists():
            return ImageFont.truetype(p, size=size)
    return ImageFont.load_default()


def _probe_duration(path: Path) -> float:
    return max(1.6, float(probe_media(path, default_dur=3.2)["duration_sec"]))


def _group_word_chunks(
    word_timings: list[dict[str, Any]],
    fallback_text: str,
    scene_dur: float,
    chunk_size: int = 3,
) -> list[tuple[float, float, str]]:
    """Group WordBoundary cues into punchy 2-3 word display windows spanning the scene."""
    if not word_timings:
        words = [w for w in re.sub(r"\s+", " ", fallback_text).strip().split() if w] or ["WATCH"]
        n_chunks = max(1, math.ceil(len(words) / chunk_size))
        step = scene_dur / n_chunks
        out: list[tuple[float, float, str]] = []
        for i in range(n_chunks):
            grp = " ".join(words[i * chunk_size : (i + 1) * chunk_size])
            out.append((round(i * step, 3), round((i + 1) * step, 3), grp))
        return out

    chunks: list[tuple[float, float, str]] = []
    for i in range(0, len(word_timings), chunk_size):
        grp = word_timings[i : i + chunk_size]
        st = max(0.0, float(grp[0].get("start", 0.0)))
        en = float(grp[-1].get("end", st + 0.6))
        txt = " ".join(str(x.get("word", "")).strip() for x in grp if str(x.get("word", "")).strip())
        if txt:
            chunks.append((st, max(st + 0.25, en), txt))

    if not chunks:
        return [(0.0, scene_dur, fallback_text[:28] or "WATCH")]

    # Ensure gapless continuous subtitle coverage from t=0 to scene_dur
    fixed: list[tuple[float, float, str]] = []
    for idx, (st, en, txt) in enumerate(chunks):
        start_t = 0.0 if idx == 0 else fixed[-1][1]
        if idx < len(chunks) - 1:
            next_st = chunks[idx + 1][0]
            end_t = max(start_t + 0.22, (en + next_st) / 2.0 if next_st > en else max(en, next_st))
            end_t = min(end_t, scene_dur - 0.05)
        else:
            end_t = scene_dur
        fixed.append((round(start_t, 3), round(max(start_t + 0.15, end_t), 3), txt))
    return fixed


def _render_scene_chrome(out_path: Path, genre: str, progress: float) -> None:
    """Render static per-scene frame chrome: subtle bottom scrim, top genre badge & progress bar."""
    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    for y in range(HEIGHT - 860, HEIGHT):
        alpha = int(175 * ((y - (HEIGHT - 860)) / 860))
        draw.line([(0, y), (WIDTH, y)], fill=(5, 8, 20, alpha))

    draw.rectangle([(0, 0), (WIDTH, 12)], fill=(255, 255, 255, 50))
    draw.rectangle([(0, 0), (max(24, int(WIDTH * progress)), 12)], fill=(250, 204, 21, 245))

    badge_txt = re.sub(r"\s+", " ", genre or "AI TECH").strip().upper()[:26]
    badge_font = _load_font(30)
    bb = draw.textbbox((0, 0), badge_txt, font=badge_font)
    bw = (bb[2] - bb[0]) + 48
    bx = (WIDTH - bw) // 2
    draw.rounded_rectangle([(bx, 74), (bx + bw, 126)], radius=22, fill=(10, 15, 32, 185), outline=(250, 204, 21, 220), width=2)
    draw.text((bx + 24, 83), badge_txt, font=badge_font, fill=(250, 204, 21, 255))
    overlay.save(out_path, format="PNG")


def _render_word_chunk_overlay(out_path: Path, text: str, chunk_idx: int) -> None:
    """Render punchy 2-3 word mobile-safe pop caption PNG with highlighted emphasis word."""
    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    font = _load_font(74)
    clean_txt = re.sub(r"\s+", " ", str(text or "")).strip()
    lines = textwrap.wrap(clean_txt, width=16, break_long_words=False)[:2] or ["WATCH"]

    line_h = 92
    box_h = len(lines) * line_h + 32
    top_y = HEIGHT - 690
    draw.rounded_rectangle(
        [(90, top_y), (WIDTH - 90, top_y + box_h)],
        radius=26,
        fill=(7, 10, 24, 182),
    )

    y = top_y + 14
    for idx_line, line in enumerate(lines):
        words = line.split()
        space_w = draw.textbbox((0, 0), " ", font=font)[2]
        word_widths = [draw.textbbox((0, 0), w, font=font)[2] for w in words]
        total_w = sum(word_widths) + space_w * max(0, len(words) - 1)
        cx = (WIDTH - total_w) // 2
        hi_idx = len(words) - 1 if (chunk_idx % 2 == 0) else 0
        for w_i, (w, ww) in enumerate(zip(words, word_widths)):
            is_hi = (idx_line == len(lines) - 1 and w_i == hi_idx) or (len(words) == 1)
            col = (250, 204, 21, 255) if is_hi else (255, 255, 255, 255)
            draw.text((cx, y), w, font=font, fill=col, stroke_width=6, stroke_fill=(0, 0, 0, 255))
            cx += ww + space_w
        y += line_h

    overlay.save(out_path, format="PNG")


def edit_short_video(
    cfg: dict[str, Any],
    script_data: dict[str, Any],
    assets: dict[str, Any],
    video_id: str,
) -> Path:
    start = time.perf_counter()
    update_agent_state("video_editor", "working", f"Editing 1080p30 {video_id}", "Rendering Lanczos motion, WordBoundary captions & SFX...")

    messages = read_board_messages("video_editor", days=7)
    _ = read_playbook()
    acted_note = messages[-1]["text"][:70] if messages else "1080p30 synced pacing"

    job_dir = WORK_DIR / video_id
    job_dir.mkdir(parents=True, exist_ok=True)
    output_mp4 = job_dir / f"{video_id}_final.mp4"

    music_path = Path(assets["music_path"])
    sfx_paths = assets.get("sfx_paths") or {}
    cover_ov = Path(assets["cover_overlay_path"]) if assets.get("cover_overlay_path") else None
    media_items = assets.get("media_items") or [{"type": "image", "path": p} for p in assets["image_paths"]]
    scene_audios = [Path(p) for p in (assets.get("scene_audios") or [])]
    scene_timings = list(assets.get("scene_word_timings") or [])
    scenes = list(script_data.get("scenes") or [])
    captions = list(script_data.get("captions_segments") or [script_data.get("hook", "Watch!")])
    genre = str(script_data.get("genre", "AI & Future Tech"))

    seg_videos: list[Path] = []
    seg_starts: list[float] = []
    total_dur = 0.0
    seg_count = len(media_items)

    for idx, media in enumerate(media_items):
        media_path = Path(media["path"])
        is_video = media.get("type") == "video"
        audio_p = scene_audios[idx] if idx < len(scene_audios) else Path(assets["audio_path"])
        sc_dur = _probe_duration(audio_p)
        pad = 0.25 if idx == seg_count - 1 else 0.03
        dur = sc_dur + pad
        seg_starts.append(total_dur)
        total_dur += dur
        frames = max(30, int(math.ceil(dur * FPS)))

        chrome_path = job_dir / f"chrome_{idx}.png"
        _render_scene_chrome(chrome_path, genre, (idx + 1) / seg_count)

        line_txt = str(scenes[idx].get("line", "")) if idx < len(scenes) else str(captions[idx % len(captions)])
        timings = scene_timings[idx] if idx < len(scene_timings) else []
        chunks = _group_word_chunks(timings, line_txt, dur, chunk_size=3)

        cmd = FFmpegCommand()
        in_pre = ["-stream_loop", "-1"] if is_video else []
        cmd.add_input(media_path, pre_args=in_pre)
        cmd.add_input(chrome_path)
        cmd.add_input(audio_p)

        # True 1080x1920 30FPS Lanczos motion (zero 540p bilinear blur!)
        if is_video:
            bg_filter = (
                f"[0:v]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={WIDTH}:{HEIGHT},fps={FPS},format=yuv420p[bg]"
            )
        else:
            mode = idx % 4
            if mode == 0:
                bg_filter = f"[0:v]scale=1240:2204:force_original_aspect_ratio=increase:flags=lanczos,crop=1240:2204,zoompan=z='min(zoom+0.0008,1.14)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS},format=yuv420p[bg]"
            elif mode == 1:
                bg_filter = f"[0:v]scale=1260:2240:force_original_aspect_ratio=increase:flags=lanczos,crop=1260:2240,zoompan=z='1.12':x='(iw-iw/zoom)*(on/{frames})':y='ih/2-(ih/zoom/2)':d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS},format=yuv420p[bg]"
            elif mode == 2:
                bg_filter = f"[0:v]scale=1240:2204:force_original_aspect_ratio=increase:flags=lanczos,crop=1240:2204,zoompan=z='max(1.14-0.0008*on,1.02)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS},format=yuv420p[bg]"
            else:
                bg_filter = f"[0:v]scale=1260:2240:force_original_aspect_ratio=increase:flags=lanczos,crop=1260:2240,zoompan=z='1.12':x='(iw-iw/zoom)*(1-on/{frames})':y='ih/2-(ih/zoom/2)':d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS},format=yuv420p[bg]"

        filter_parts = [bg_filter, "[bg][1:v]overlay=0:0[v0]"]
        cur_stream = "[v0]"
        next_input_idx = 3

        if idx == 0 and cover_ov is not None and cover_ov.exists():
            cmd.add_input(cover_ov)
            out_s = f"[vcov]"
            filter_parts.append(f"{cur_stream}[{next_input_idx}:v]overlay=0:0:enable='between(t,0,0.62)'{out_s}")
            cur_stream = out_s
            next_input_idx += 1

        for c_idx, (st, en, phrase) in enumerate(chunks):
            ov_path = job_dir / f"cap_{idx}_{c_idx}.png"
            _render_word_chunk_overlay(ov_path, phrase, c_idx)
            cmd.add_input(ov_path)
            out_s = "[v]" if c_idx == len(chunks) - 1 else f"[vc{c_idx}]"
            filter_parts.append(
                f"{cur_stream}[{next_input_idx}:v]overlay=0:0:enable='between(t,{st:.3f},{en:.3f})'{out_s}"
            )
            cur_stream = out_s
            next_input_idx += 1

        filter_parts.append(f"[2:a]apad=pad_dur={pad:.2f}[a]")

        seg_mp4 = job_dir / f"seg_{idx}.mp4"
        (
            cmd.filter_complex(";".join(filter_parts))
            .maps("[v]", "[a]")
            .options("-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2")
            .output(seg_mp4)
            .run()
        )
        seg_videos.append(seg_mp4)

    concat_txt = job_dir / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_videos), encoding="utf-8")
    merged_mp4 = job_dir / "merged_scenes.mp4"
    FFmpegCommand().add_input(concat_txt, pre_args=["-f", "concat", "-safe", "0"]).options("-c", "copy").output(merged_mp4).run()

    # Mix normalized voiceover + warm BGM + hook/twist SFX hits
    mix_cmd = FFmpegCommand().add_input(merged_mp4).add_input(music_path, pre_args=["-stream_loop", "-1"])
    a_filters = [
        "[0:a]acompressor=threshold=-16dB:ratio=3:attack=8:release=100,loudnorm=I=-15:TP=-1.5:LRA=9[vo]",
        "[1:a]volume=0.09[bgm]",
    ]
    mix_inputs = ["[vo]", "[bgm]"]
    in_idx = 2

    boom_p = Path(sfx_paths["boom"]) if sfx_paths.get("boom") else None
    whoosh_p = Path(sfx_paths["whoosh"]) if sfx_paths.get("whoosh") else None
    pop_p = Path(sfx_paths["pop"]) if sfx_paths.get("pop") else None

    if boom_p and boom_p.exists():
        mix_cmd.add_input(boom_p)
        a_filters.append(f"[{in_idx}:a]volume=0.25[sfx_boom]")
        mix_inputs.append("[sfx_boom]")
        in_idx += 1

    if whoosh_p and whoosh_p.exists() and len(seg_starts) >= 4:
        twist_ms = int(seg_starts[min(len(seg_starts) - 2, max(2, len(seg_starts) // 2))] * 1000)
        mix_cmd.add_input(whoosh_p)
        a_filters.append(f"[{in_idx}:a]adelay={twist_ms}|{twist_ms},volume=0.24[sfx_whoosh]")
        mix_inputs.append("[sfx_whoosh]")
        in_idx += 1

    if pop_p and pop_p.exists() and len(seg_starts) >= 6:
        payoff_ms = int(seg_starts[-2] * 1000)
        mix_cmd.add_input(pop_p)
        a_filters.append(f"[{in_idx}:a]adelay={payoff_ms}|{payoff_ms},volume=0.22[sfx_pop]")
        mix_inputs.append("[sfx_pop]")
        in_idx += 1

    a_filters.append(f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:dropout_transition=2:normalize=0[aout]")

    (
        mix_cmd.filter_complex(";".join(a_filters))
        .maps("0:v", "[aout]")
        .options("-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-shortest", "-movflags", "+faststart")
        .output(output_mp4)
        .run()
    )

    post_board_message(
        "video_editor",
        "quality_checker",
        "request",
        f"Edited 1080p30 {video_id} ({total_dur:.1f}s, WordBoundary captions + SFX; {acted_note}). Verify quality.",
        video_id=video_id,
    )
    update_agent_state(
        "video_editor",
        "done",
        f"Edited {video_id}",
        f"Rendered crisp 1080x1920 30FPS ({total_dur:.1f}s) with synced captions & SFX.",
        time_taken_sec=time.perf_counter() - start,
    )
    return output_mp4
