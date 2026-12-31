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
# Overscan margin lets impact shake crop WITHOUT a per-frame scale pass.
BG_OVERSCAN = 24
BG_W, BG_H = WIDTH + BG_OVERSCAN, HEIGHT + BG_OVERSCAN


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


def _vfx_enabled(cfg: dict[str, Any] | None, name: str) -> bool:
    """Every VFX is independently toggleable under config's ``vfx:`` section (default on)."""
    vfx = (cfg or {}).get("vfx") or {}
    return bool(vfx.get(name, True))


def _ken_burns_bg_filter(idx: int, frames: int, is_video: bool) -> str:
    """Smooth 1.00x -> 1.08x zoom with alternating left/right pan on every background."""
    safe_frames = max(1, int(frames))
    pan_expr = "(on/{f})".format(f=safe_frames) if idx % 2 == 0 else "(1-on/{f})".format(f=safe_frames)
    z_expr = f"'1+0.08*(on/{safe_frames})'"
    x_expr = f"'(iw-iw/zoom)*{pan_expr}'"
    y_expr = "'ih/2-(ih/zoom/2)'"
    d = 1 if is_video else safe_frames
    pre = (
        f"[0:v]scale=1160:2062:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop=1160:2062,fps={FPS}"
        if is_video
        else f"[0:v]scale=1160:2062:force_original_aspect_ratio=increase:flags=lanczos,crop=1160:2062"
    )
    return (
        f"{pre},zoompan=z={z_expr}:x={x_expr}:y={y_expr}:d={d}:"
        f"s={BG_W}x{BG_H}:fps={FPS},format=yuv420p[bg0]"
    )


def _legacy_bg_filter(idx: int, frames: int, is_video: bool) -> str:
    """Original background motion (used when vfx.ken_burns is disabled)."""
    if is_video:
        return (
            f"[0:v]scale={BG_W}:{BG_H}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={BG_W}:{BG_H},fps={FPS},format=yuv420p[bg0]"
        )
    mode = idx % 4
    if mode == 0:
        return f"[0:v]scale=1240:2204:force_original_aspect_ratio=increase:flags=lanczos,crop=1240:2204,zoompan=z='min(zoom+0.0008,1.14)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={BG_W}x{BG_H}:fps={FPS},format=yuv420p[bg0]"
    if mode == 1:
        return f"[0:v]scale=1260:2240:force_original_aspect_ratio=increase:flags=lanczos,crop=1260:2240,zoompan=z='1.12':x='(iw-iw/zoom)*(on/{frames})':y='ih/2-(ih/zoom/2)':d={frames}:s={BG_W}x{BG_H}:fps={FPS},format=yuv420p[bg0]"
    if mode == 2:
        return f"[0:v]scale=1240:2204:force_original_aspect_ratio=increase:flags=lanczos,crop=1240:2204,zoompan=z='max(1.14-0.0008*on,1.02)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={BG_W}x{BG_H}:fps={FPS},format=yuv420p[bg0]"
    return f"[0:v]scale=1260:2240:force_original_aspect_ratio=increase:flags=lanczos,crop=1260:2240,zoompan=z='1.12':x='(iw-iw/zoom)*(1-on/{frames})':y='ih/2-(ih/zoom/2)':d={frames}:s={BG_W}x{BG_H}:fps={FPS},format=yuv420p[bg0]"


def _vfx_bg_chain(bg_filter: str, cfg: dict[str, Any], chunks: list[tuple[Any, ...]]) -> str:
    """Add impact shake, cinematic grade, vignette & grain beneath captions/chrome."""
    parts = [bg_filter]
    cur = "[bg0]"

    # Impact shake: a 3-frame decaying jitter at each highlighted emphasis word's onset.
    # Background is rendered with a 24px overscan, so this is a pure crop (no per-frame scale).
    # Captions/chrome are composited later, so text stays rock-steady and readable.
    if _vfx_enabled(cfg, "impact_shake") and chunks:
        duration = 0.100  # 3 frames at 30fps
        windows = []
        for ch in chunks:
            st = float(ch[0])
            en = float(ch[1])
            emph_st = float(ch[3]) if len(ch) > 3 else st
            emph_st = min(max(emph_st, st), max(st, en - 0.02))
            windows.append(
                f"between(t,{emph_st:.3f},{emph_st + duration:.3f})*(1-(t-{emph_st:.3f})/{duration})"
            )
        weight = "+".join(windows)
        amp = 5
        parts.append(
            f"{cur}crop=w={WIDTH}:h={HEIGHT}:"
            f"x='(iw-ow)/2+{amp}*({weight})*(sin(t*173)+0.6*sin(t*311))':"
            f"y='(ih-oh)/2+{amp}*({weight})*(cos(t*197)+0.6*cos(t*283))'[bgcrop]"
        )
    else:
        parts.append(f"{cur}crop=w={WIDTH}:h={HEIGHT}:x='(iw-ow)/2':y='(ih-oh)/2'[bgcrop]")
    cur = "[bgcrop]"

    # Color grade / vignette / grain apply to the background BEFORE text overlays,
    # so captions and chrome are never degraded (auto-toned down under caption zones).
    grade = []
    if _vfx_enabled(cfg, "color_grade"):
        grade.append("eq=contrast=1.05:saturation=1.07")
        grade.append("colorbalance=rs=-0.01:bs=0.02:rm=0.02:bm=-0.02")
    if _vfx_enabled(cfg, "vignette"):
        grade.append("vignette=PI/7")
    if _vfx_enabled(cfg, "film_grain"):
        grade.append("noise=alls=2:allf=t+u")
    if grade:
        parts.append(f"{cur}{','.join(grade)},format=yuv420p[bg]")
    else:
        parts.append(f"{cur}format=yuv420p[bg]")
    return ";".join(parts)


def _group_word_chunks_detailed(
    word_timings: list[dict[str, Any]],
    fallback_text: str,
    scene_dur: float,
    chunk_size: int = 3,
) -> list[tuple[float, float, str, float]]:
    """Group WordBoundary cues into graphemes + emphasis-onset time for VFX.

    Each tuple is ``(start_sec, end_sec, phrase, emphasis_onset_sec)``. The
    emphasis word matches the caption renderer: last word on even chunks, first
    word on odd chunks.
    """
    if not word_timings:
        words = [w for w in re.sub(r"\s+", " ", fallback_text).strip().split() if w] or ["WATCH"]
        n_chunks = max(1, math.ceil(len(words) / chunk_size))
        step = scene_dur / n_chunks
        out: list[tuple[float, float, str, float]] = []
        for i in range(n_chunks):
            grp_words = words[i * chunk_size : (i + 1) * chunk_size]
            phrase = " ".join(grp_words)
            st = round(i * step, 3)
            en = round((i + 1) * step, 3)
            if i % 2 == 0 and len(grp_words) > 1:
                emphasis = round(st + ((len(grp_words) - 1) / len(grp_words)) * (en - st), 3)
            else:
                emphasis = st
            out.append((st, en, phrase, emphasis))
        return out

    raw: list[tuple[float, float, str, float]] = []
    chunk_no = 0
    for i in range(0, len(word_timings), chunk_size):
        grp = [x for x in word_timings[i : i + chunk_size] if str(x.get("word", "")).strip()]
        if not grp:
            continue
        st = max(0.0, float(grp[0].get("start", 0.0)))
        en = float(grp[-1].get("end", st + 0.6))
        txt = " ".join(str(x.get("word", "")).strip() for x in grp)
        if chunk_no % 2 == 0 and len(grp) > 1:
            emphasis = max(st, float(grp[-1].get("start", st)))
        else:
            emphasis = st
        raw.append((st, max(st + 0.25, en), txt, emphasis))
        chunk_no += 1

    if not raw:
        return [(0.0, scene_dur, fallback_text[:28] or "WATCH", 0.0)]

    # Ensure gapless continuous subtitle coverage from t=0 to scene_dur
    fixed: list[tuple[float, float, str, float]] = []
    for idx, (st, en, txt, emphasis) in enumerate(raw):
        start_t = 0.0 if idx == 0 else fixed[-1][1]
        if idx < len(raw) - 1:
            next_st = raw[idx + 1][0]
            end_t = max(start_t + 0.22, (en + next_st) / 2.0 if next_st > en else max(en, next_st))
            end_t = min(end_t, scene_dur - 0.05)
        else:
            end_t = scene_dur
        start_r = round(start_t, 3)
        end_r = round(max(start_t + 0.15, end_t), 3)
        emph_r = min(max(round(emphasis, 3), start_r), max(start_r, end_r - 0.05))
        fixed.append((start_r, end_r, txt, emph_r))
    return fixed


def _group_word_chunks(
    word_timings: list[dict[str, Any]],
    fallback_text: str,
    scene_dur: float,
    chunk_size: int = 3,
) -> list[tuple[float, float, str]]:
    """Backward-compatible 3-tuple view of :func:`_group_word_chunks_detailed`."""
    return [
        (st, en, txt)
        for st, en, txt, _ in _group_word_chunks_detailed(
            word_timings, fallback_text, scene_dur, chunk_size=chunk_size
        )
    ]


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


_POP_CANVAS_X = 60
_POP_CANVAS_Y = HEIGHT - 720
_POP_CANVAS_W = WIDTH - 120
_POP_CANVAS_H = 280


def _render_word_chunk_pop(out_path: Path, text: str, chunk_idx: int, scale: float) -> None:
    """Render the existing caption card scaled around its center for kinetic pop-in.

    At ``scale == 1.0`` the card, text case, font, highlight colour and position
    are identical to :func:`_render_word_chunk_overlay`; smaller/larger scales
    only zoom the same card around its centre.
    """
    clean_txt = re.sub(r"\s+", " ", str(text or "")).strip()
    lines = textwrap.wrap(clean_txt, width=16, break_long_words=False)[:2] or ["WATCH"]
    base_line_h = 92
    base_box_h = len(lines) * base_line_h + 32
    base_top_y = HEIGHT - 690
    base_center_x = WIDTH / 2.0
    base_center_y = base_top_y + base_box_h / 2.0

    overlay = Image.new("RGBA", (_POP_CANVAS_W, _POP_CANVAS_H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    base_font = _load_font(74)
    font = _load_font(max(1, int(round(74 * scale))))

    def sx(global_x: float) -> float:
        return base_center_x + (global_x - base_center_x) * scale - _POP_CANVAS_X

    def sy(global_y: float) -> float:
        return base_center_y + (global_y - base_center_y) * scale - _POP_CANVAS_Y

    # Scale the same full-frame card rectangle (90..990, base_top_y..+box_h) around its centre.
    x0 = sx(90.0)
    x1 = sx(float(WIDTH - 90))
    y0 = sy(float(base_top_y))
    y1 = sy(float(base_top_y + base_box_h))
    draw.rounded_rectangle(
        [(round(x0), round(y0)), (round(x1), round(y1))],
        radius=max(1, int(round(26 * scale))),
        fill=(7, 10, 24, 182),
    )

    stroke = max(1, int(round(6 * scale)))
    for idx_line, line in enumerate(lines):
        words = line.split()
        space_w = draw.textbbox((0, 0), " ", font=base_font)[2]
        word_widths = [draw.textbbox((0, 0), w, font=base_font)[2] for w in words]
        total_w = sum(word_widths) + space_w * max(0, len(words) - 1)
        base_cx = (WIDTH - total_w) // 2
        base_y = base_top_y + 14 + idx_line * base_line_h
        hi_idx = len(words) - 1 if (chunk_idx % 2 == 0) else 0
        for w_i, (w, ww) in enumerate(zip(words, word_widths)):
            is_hi = (idx_line == len(lines) - 1 and w_i == hi_idx) or (len(words) == 1)
            col = (250, 204, 21, 255) if is_hi else (255, 255, 255, 255)
            draw.text(
                (round(sx(float(base_cx))), round(sy(float(base_y)))),
                w,
                font=font,
                fill=col,
                stroke_width=stroke,
                stroke_fill=(0, 0, 0, 255),
            )
            base_cx += ww + space_w
    overlay.save(out_path, format="PNG")


def _write_flash_frames(job_dir: Path) -> tuple[Path, Path]:
    """Create soft + peak white frames for a 2-3 frame flash cross-fade."""
    soft = job_dir / "vfx_flash_soft.png"
    peak = job_dir / "vfx_flash_peak.png"
    for path, alpha in ((soft, 92), (peak, 215)):
        if not path.exists():
            Image.new("RGBA", (WIDTH, HEIGHT), (255, 255, 255, alpha)).save(path, format="PNG")
    return soft, peak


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
    flash_on = _vfx_enabled(cfg, "flash_transition") and seg_count > 1
    flash_soft_p = flash_peak_p = None
    if flash_on:
        flash_soft_p, flash_peak_p = _write_flash_frames(job_dir)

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
        chunks = _group_word_chunks_detailed(timings, line_txt, dur, chunk_size=3)

        cmd = FFmpegCommand()
        in_pre = ["-stream_loop", "-1"] if is_video else []
        cmd.add_input(media_path, pre_args=in_pre)
        cmd.add_input(chrome_path)
        cmd.add_input(audio_p)

        # True 1080x1920 30FPS Lanczos motion + optional VFX beneath captions/chrome.
        base_bg = (
            _ken_burns_bg_filter(idx, frames, is_video)
            if _vfx_enabled(cfg, "ken_burns")
            else _legacy_bg_filter(idx, frames, is_video)
        )
        bg_filter = _vfx_bg_chain(base_bg, cfg, chunks)

        filter_parts = [bg_filter, "[bg][1:v]overlay=0:0[v0]"]
        cur_stream = "[v0]"
        next_input_idx = 3

        if idx == 0 and cover_ov is not None and cover_ov.exists():
            cmd.add_input(cover_ov)
            out_s = f"[vcov]"
            filter_parts.append(f"{cur_stream}[{next_input_idx}:v]overlay=0:0:enable='between(t,0,0.62)'{out_s}")
            cur_stream = out_s
            next_input_idx += 1

        for c_idx, (st, en, phrase, _emphasis_at) in enumerate(chunks):
            is_last_chunk = c_idx == len(chunks) - 1
            if _vfx_enabled(cfg, "caption_pop") and en - st > 0.18:
                # 80% -> 104% bounce -> 100% scale-in, preserving the existing highlight word color.
                pop_frames = (
                    (0.80, st, min(st + 0.045, en)),
                    (1.04, st + 0.045, min(st + 0.095, en)),
                    (1.00, st + 0.095, en),
                )
                for p_idx, (scale, p_st, p_en) in enumerate(pop_frames):
                    if p_en <= p_st:
                        continue
                    ov_path = job_dir / f"cap_{idx}_{c_idx}_p{p_idx}.png"
                    _render_word_chunk_pop(ov_path, phrase, c_idx, scale)
                    cmd.add_input(ov_path)
                    out_s = "[vcap]" if is_last_chunk and p_idx == len(pop_frames) - 1 else f"[vc{c_idx}_{p_idx}]"
                    filter_parts.append(
                        f"{cur_stream}[{next_input_idx}:v]overlay={_POP_CANVAS_X}:{_POP_CANVAS_Y}:"
                        f"enable='between(t,{p_st:.3f},{p_en:.3f})'{out_s}"
                    )
                    cur_stream = out_s
                    next_input_idx += 1
            else:
                ov_path = job_dir / f"cap_{idx}_{c_idx}.png"
                _render_word_chunk_overlay(ov_path, phrase, c_idx)
                cmd.add_input(ov_path)
                out_s = "[vcap]" if is_last_chunk else f"[vc{c_idx}]"
                filter_parts.append(
                    f"{cur_stream}[{next_input_idx}:v]overlay=0:0:enable='between(t,{st:.3f},{en:.3f})'{out_s}"
                )
                cur_stream = out_s
                next_input_idx += 1

        # 3-frame white flash across scene boundaries, baked per scene so the final
        # mux stays stream-copy (no second full-video encode pass).
        # Use frame-time-safe windows (frames land at ~0.000, 0.033, 0.067, ...):
        # frame 0 = peak, frame 1 = soft, and the previous scene's last frame = soft,
        # giving a contiguous 3-frame flash with no skipped frame at the cut.
        if flash_on and idx > 0 and flash_peak_p and flash_soft_p:
            cmd.add_input(flash_peak_p)
            out_s = "[vfl_peak]"
            filter_parts.append(
                f"{cur_stream}[{next_input_idx}:v]overlay=0:0:enable='between(t,0,0.02)'{out_s}"
            )
            cur_stream = out_s
            next_input_idx += 1
            cmd.add_input(flash_soft_p)
            out_s = "[vfl_soft]"
            filter_parts.append(
                f"{cur_stream}[{next_input_idx}:v]overlay=0:0:enable='between(t,0.02,0.05)'{out_s}"
            )
            cur_stream = out_s
            next_input_idx += 1
        if flash_on and idx < seg_count - 1 and flash_soft_p:
            cmd.add_input(flash_soft_p)
            out_s = "[vfl_end]"
            t_flash = max(0.0, dur - 0.04)
            filter_parts.append(
                f"{cur_stream}[{next_input_idx}:v]overlay=0:0:enable='between(t,{t_flash:.3f},{dur + 0.001:.3f})'{out_s}"
            )
            cur_stream = out_s
            next_input_idx += 1

        filter_parts.append(f"[2:a]apad=pad_dur={pad:.2f}[a]")

        seg_mp4 = job_dir / f"seg_{idx}.mp4"
        (
            cmd.filter_complex(";".join(filter_parts))
            .maps(cur_stream, "[a]")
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
        .options(
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-shortest", "-movflags", "+faststart",
        )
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
