"""High-Graphics 9:16 Original IG Reel Renderer — multi-scene Ken Burns/video, kinetic captions & normalized BGM mix."""

from __future__ import annotations

import math
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageDraw, ImageFont  # type: ignore
except Exception:  # pragma: no cover - guarded for minimal test environments
    Image = None  # type: ignore
    ImageDraw = None  # type: ignore
    ImageFont = None  # type: ignore

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.ig_common import (  # noqa: E402
    ASSETS_MUSIC_DIR,
    DEFAULT_BANNER_TEXT,
    EDIT_PLAN_FILE,
    IG_MAX_DURATION_SEC,
    IG_MIN_DURATION_SEC,
    OUTPUT_DIR,
    RENDERED_FILE,
    SKILL_CONFIGS,
    get_ffmpeg_bin,
    probe_media_info,
    read_json,
    run_ffmpeg_cmd,
    write_json,
)

WIDTH, HEIGHT = 1080, 1920
FPS = 30


def _require_pil() -> None:
    if Image is None or ImageDraw is None or ImageFont is None:
        raise RuntimeError("Pillow (PIL) is required to render graphics overlays.")


def _load_font(size: int):
    _require_pil()
    for p in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
        "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
        "/system/fonts/Roboto-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
    ):
        if Path(p).exists():
            return ImageFont.truetype(p, size=size)
    return ImageFont.load_default()


def _run_ffmpeg(ff: str, args: list[str]) -> None:
    _ = ff
    run_ffmpeg_cmd(args)


def _render_top_banner_png(
    out_path: Path,
    banner_text: str,
    hook_caption: str,
    accent_rgb: list[int],
    edit_skill: str,
) -> None:
    _require_pil()
    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    ar, ag, ab = (int(accent_rgb[0]), int(accent_rgb[1]), int(accent_rgb[2])) if len(accent_rgb) == 3 else (56, 189, 248)

    badge_font = _load_font(32)
    hook_font = _load_font(48)

    badge_txt = banner_text.upper()[:26]
    b_box = draw.textbbox((0, 0), badge_txt, font=badge_font)
    bw = (b_box[2] - b_box[0]) + 56
    bx0 = (WIDTH - bw) // 2
    draw.rounded_rectangle([(bx0, 145), (bx0 + bw, 203)], radius=24, fill=(ar, ag, ab, 240))
    draw.text((bx0 + 28, 155), badge_txt, font=badge_font, fill=(10, 14, 25, 255))

    clean_hook = re.sub(r"\s+", " ", hook_caption).strip().upper()
    hook_lines = textwrap.wrap(clean_hook, width=26, break_long_words=False)[:2]
    y = 224
    for line in hook_lines:
        lb = draw.textbbox((0, 0), line, font=hook_font)
        tx = (WIDTH - (lb[2] - lb[0])) // 2
        draw.text((tx, y), line, font=hook_font, fill=(255, 255, 255, 255), stroke_width=5, stroke_fill=(0, 0, 0, 255))
        y += 58

    if edit_skill == "split_fact_focus":
        draw.rounded_rectangle([(84, 355), (WIDTH - 84, 361)], radius=3, fill=(ar, ag, ab, 210))

    overlay.save(out_path, format="PNG")


def _render_progress_bar_png(out_path: Path, accent_rgb: list[int]) -> None:
    _require_pil()
    ar, ag, ab = (int(accent_rgb[0]), int(accent_rgb[1]), int(accent_rgb[2])) if len(accent_rgb) == 3 else (56, 189, 248)
    bar = Image.new("RGBA", (WIDTH, 12), (ar, ag, ab, 245))
    bar.save(out_path, format="PNG")


def _render_scene_caption_png(
    out_path: Path,
    phrase: str,
    accent_rgb: list[int],
    highlight_mode: str,
    scene_idx: int,
) -> None:
    _require_pil()
    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    ar, ag, ab = (int(accent_rgb[0]), int(accent_rgb[1]), int(accent_rgb[2])) if len(accent_rgb) == 3 else (56, 189, 248)

    # Bottom gradient scrim keeping captions crisp above IG Reels UI controls
    for y in range(HEIGHT - 860, HEIGHT):
        alpha = int(170 * ((y - (HEIGHT - 860)) / 860))
        draw.line([(0, y), (WIDTH, y)], fill=(6, 10, 22, alpha))

    font = _load_font(68)
    words = re.sub(r"\s+", " ", phrase).strip().upper().split() or ["WATCH"]
    lines = textwrap.wrap(" ".join(words), width=17, break_long_words=False)[:2]

    line_h = 84
    top_y = HEIGHT - 700
    draw.rounded_rectangle(
        [(95, top_y - 18), (WIDTH - 95, top_y + len(lines) * line_h + 18)],
        radius=24,
        fill=(8, 12, 26, 175),
    )

    highlight_last = (scene_idx % 2 == 1) if highlight_mode == "alternate" else (highlight_mode == "last")
    y = top_y
    for idx_l, line in enumerate(lines):
        line_words = line.split()
        total_w = draw.textbbox((0, 0), line, font=font)[2]
        cx = (WIDTH - total_w) // 2
        for idx_w, w in enumerate(line_words):
            is_hi = (idx_l == len(lines) - 1 and idx_w == len(line_words) - 1) if highlight_last else (idx_l == 0 and idx_w == 0)
            color = (ar, ag, ab, 255) if is_hi else (255, 255, 255, 255)
            draw.text((cx, y), w, font=font, fill=color, stroke_width=6, stroke_fill=(0, 0, 0, 255))
            wb = draw.textbbox((0, 0), w + " ", font=font)
            cx += wb[2] - wb[0]
        y += line_h

    overlay.save(out_path, format="PNG")


def _select_bgm_path(category: str) -> Path | None:
    if not ASSETS_MUSIC_DIR.exists():
        return None
    calm_categories = {"tech", "science", "education", "business", "health"}
    preferred = "calm_tech.wav" if category in calm_categories else "upbeat_pulse.wav"
    cand = ASSETS_MUSIC_DIR / preferred
    if cand.exists() and cand.stat().st_size > 10_000:
        return cand
    wavs = sorted(ASSETS_MUSIC_DIR.glob("*.wav"))
    return wavs[0] if wavs else None


def _video_media_filter(grade_f: str) -> str:
    return (
        f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={WIDTH}:{HEIGHT},{grade_f},fps={FPS},format=yuv420p"
    )


def _ken_burns_filter(idx: int, frames: int, grade_f: str) -> str:
    mode = idx % 4
    out_size = f"{WIDTH}x{HEIGHT}"
    scale_in = "scale=1620:-2:flags=lanczos"
    if mode == 0:
        zp = f"zoompan=z='min(zoom+0.0009,1.15)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={out_size}:fps={FPS}"
    elif mode == 1:
        zp = f"zoompan=z='1.12':x='(iw-iw/zoom)*(on/{frames})':y='ih/2-(ih/zoom/2)':d={frames}:s={out_size}:fps={FPS}"
    elif mode == 2:
        zp = f"zoompan=z='max(1.15-0.0009*on,1.02)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={out_size}:fps={FPS}"
    else:
        zp = f"zoompan=z='1.12':x='(iw-iw/zoom)*(1-on/{frames})':y='ih/2-(ih/zoom/2)':d={frames}:s={out_size}:fps={FPS}"
    return (
        f"[0:v]{scale_in},{zp},scale={WIDTH}:{HEIGHT}:flags=lanczos,"
        f"{grade_f},fps={FPS},format=yuv420p[bg]"
    )


def validate_rendered_info(info: dict[str, Any]) -> list[str]:
    """Pure spec check for the final rendered Reel (also used by tests)."""
    reasons: list[str] = []
    try:
        dur = float(info.get("duration_sec") or 0.0)
    except (TypeError, ValueError):
        dur = 0.0
    width = int(info.get("width") or 0)
    height = int(info.get("height") or 0)
    if dur <= 0:
        reasons.append("Rendered MP4 duration could not be probed.")
    elif dur < IG_MIN_DURATION_SEC or dur > IG_MAX_DURATION_SEC:
        reasons.append(
            f"Rendered duration {dur:.2f}s outside strict {IG_MIN_DURATION_SEC:g}-{IG_MAX_DURATION_SEC:g}s Reel window."
        )
    if width != WIDTH or height != HEIGHT:
        reasons.append(f"Rendered resolution {width}x{height} is not {WIDTH}x{HEIGHT}.")
    if not bool(info.get("has_audio")):
        reasons.append("Rendered MP4 has no audio stream.")
    return reasons


def verify_rendered_reel(path: Path) -> dict[str, Any]:
    info = probe_media_info(path)
    reasons = validate_rendered_info(info)
    if reasons:
        raise RuntimeError("Final Reel failed render verification: " + "; ".join(reasons))
    return info


def _output_slug(candidate: dict[str, Any]) -> str:
    raw = str(candidate.get("category") or candidate.get("niche") or "trending").strip().lower()
    slug = re.sub(r"[^a-z0-9_]+", "_", raw).strip("_")
    return slug or "trending"


def render_candidate_reel(candidate: dict[str, Any]) -> Path:
    ff = get_ffmpeg_bin()
    category = str(candidate.get("category") or candidate.get("niche") or "trending")
    clip_id = str(candidate["clip_id"])
    out_dir = OUTPUT_DIR / _output_slug(candidate)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = out_dir / f".tmp_{clip_id}"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    final_mp4 = out_dir / f"{clip_id}.mp4"
    accent = list(candidate.get("accent_rgb") or [56, 189, 248])
    edit_skill = str(candidate.get("edit_skill", "kinetic_broll_pulse"))
    skill_cfg = SKILL_CONFIGS.get(edit_skill, SKILL_CONFIGS["kinetic_broll_pulse"])
    grade_f = str(skill_cfg["grade"])
    hi_mode = str(skill_cfg["caption_highlight"])

    scenes = list(candidate.get("scenes") or [])
    if not scenes:
        raise ValueError(f"Candidate {clip_id} has zero scenes.")

    banner_png = tmp_dir / "banner.png"
    _render_top_banner_png(
        banner_png,
        str(candidate.get("banner_text") or DEFAULT_BANNER_TEXT),
        str(candidate.get("hook_caption", "WAIT FOR THIS")),
        accent,
        edit_skill,
    )
    bar_png = tmp_dir / "progress_bar.png"
    _render_progress_bar_png(bar_png, accent)

    try:
        seg_videos: list[Path] = []
        total_dur = 0.0

        for idx, sc in enumerate(scenes):
            media = sc.get("media") or {}
            media_path = ROOT_DIR / str(media.get("path", ""))
            audio_path = ROOT_DIR / str(sc["audio_path"])
            sc_dur = float(sc.get("audio_duration_sec", 4.5))
            pad = float(sc.get("pad_sec", 0.12))
            slot_dur = sc.get("slot_duration_sec")
            dur = max(2.2, float(slot_dur) if slot_dur else (sc_dur + pad))
            total_dur += dur
            frames = max(1, int(math.ceil(dur * FPS)))

            cap_png = tmp_dir / f"cap_{idx}.png"
            _render_scene_caption_png(cap_png, str(sc.get("caption", "WATCH THIS")), accent, hi_mode, idx)

            if media.get("type") == "video":
                in_args = ["-stream_loop", "-1", "-i", str(media_path)]
                bg_filter = f"[0:v]{_video_media_filter(grade_f)}[bg]"
            else:
                in_args = ["-i", str(media_path)]
                bg_filter = _ken_burns_filter(idx, frames, grade_f)

            seg_mp4 = tmp_dir / f"seg_{idx}.mp4"
            _run_ffmpeg(
                ff,
                [
                    *in_args,
                    "-i",
                    str(cap_png),
                    "-i",
                    str(audio_path),
                    "-filter_complex",
                    f"{bg_filter};[bg][1:v]overlay=0:0[v];[2:a]apad=pad_dur={pad:.2f}[a]",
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
                    "-crf",
                    "20",
                    "-pix_fmt",
                    "yuv420p",
                    "-r",
                    str(FPS),
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-ar",
                    "48000",
                    str(seg_mp4),
                ],
            )
            seg_videos.append(seg_mp4)

        concat_txt = tmp_dir / "concat.txt"
        concat_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_videos), encoding="utf-8")
        merged_mp4 = tmp_dir / "merged.mp4"
        _run_ffmpeg(ff, ["-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(merged_mp4)])

        bgm_path = _select_bgm_path(category.lower())
        bar_expr = f"-{WIDTH}+{WIDTH}*(t/{max(1.0, total_dur):.2f})"
        final_inputs = ["-i", str(merged_mp4), "-i", str(banner_png), "-i", str(bar_png)]
        video_chain = f"[0:v][1:v]overlay=0:0[vban];[vban][2:v]overlay=x='{bar_expr}':y=0[vout]"
        voice_chain = "[0:a]acompressor=threshold=-18dB:ratio=3:attack=10:release=120,loudnorm=I=-16:TP=-1.5:LRA=11"
        if bgm_path:
            final_inputs.extend(["-stream_loop", "-1", "-i", str(bgm_path)])
            audio_chain = f"{voice_chain}[vo];[3:a]volume=0.08[bgm];[vo][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]"
        else:
            audio_chain = f"{voice_chain}[aout]"

        _run_ffmpeg(
            ff,
            [
                *final_inputs,
                "-filter_complex",
                f"{video_chain};{audio_chain}",
                "-map",
                "[vout]",
                "-map",
                "[aout]",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
                "-r",
                str(FPS),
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
                str(final_mp4),
            ],
        )
        try:
            verify_rendered_reel(final_mp4)
        except Exception:
            try:
                final_mp4.unlink()
            except Exception:
                pass
            raise
        return final_mp4
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def render_all_planned_reels() -> list[dict[str, Any]]:
    plan = read_json(EDIT_PLAN_FILE, None)
    if not plan:
        raise FileNotFoundError("ig_data/edit_plan.json not found. Run ig_original_producer.py first.")

    candidates = list(plan.get("candidates", []))
    rendered: list[dict[str, Any]] = []
    render_failures: list[dict[str, Any]] = []
    for idx, cand in enumerate(candidates, start=1):
        clip_id = str(cand.get("clip_id", ""))
        try:
            mp4_path = render_candidate_reel(cand)
            item = dict(cand)
            item["rendered_mp4"] = str(mp4_path.relative_to(ROOT_DIR)).replace("\\", "/")
            item["file_bytes"] = mp4_path.stat().st_size
            info = probe_media_info(mp4_path)
            item["rendered_duration_sec"] = round(float(info.get("duration_sec", 0.0)), 2)
            item["rendered_width"] = int(info.get("width", 0) or 0)
            item["rendered_height"] = int(info.get("height", 0) or 0)
            item["rendered_has_audio"] = bool(info.get("has_audio"))
            item["render_fps"] = FPS
            rendered.append(item)
            print(
                f"[IG-RENDER] Rendered {item['rendered_mp4']} "
                f"({item['file_bytes']} bytes, {item['rendered_width']}x{item['rendered_height']} "
                f"@ {FPS}fps, {item['rendered_duration_sec']}s)"
            )
        except Exception as exc:
            msg = re.sub(r"\s+", " ", str(exc))[:300]
            render_failures.append(
                {"candidate": idx, "clip_id": clip_id, "error": f"{type(exc).__name__}: {msg}"}
            )
            print(f"[IG-RENDER] Candidate {clip_id or idx} failed: {type(exc).__name__}: {msg}", file=sys.stderr)
            continue

    write_json(RENDERED_FILE, {"rendered": rendered, "render_failures": render_failures})
    if candidates and not rendered:
        raise RuntimeError(
            f"All {len(candidates)} Reel candidate(s) failed rendering; see render_failures in rendered_candidates.json."
        )
    return rendered


if __name__ == "__main__":
    render_all_planned_reels()
