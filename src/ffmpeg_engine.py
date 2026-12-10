"""Unified Fluent FFmpeg Engine — resolves system or imageio-ffmpeg binary with timeout & stream probing."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import imageio_ffmpeg


def get_ffmpeg_bin() -> str:
    """Prefer system FFmpeg (faster on Linux CI), falling back to imageio-ffmpeg binary."""
    return shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()


def probe_media(media_path: Path, default_dur: float = 4.5) -> dict[str, Any]:
    """Extract duration, resolution, and audio specs via FFmpeg stderr probe."""
    if not media_path.exists():
        return {"duration_sec": 0.0, "width": 0, "height": 0, "has_audio": False, "audio_hz": 0}

    ff = get_ffmpeg_bin()
    proc = subprocess.run([ff, "-hide_banner", "-i", str(media_path)], capture_output=True, text=True, check=False)
    info = proc.stderr

    dur_m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", info)
    dur = default_dur
    if dur_m:
        h, mn, s = dur_m.groups()
        dur = max(0.5, int(h) * 3600 + int(mn) * 60 + float(s))

    res_m = re.search(r"Video:.*?,\s*(\d{3,4})x(\d{3,4})", info)
    w, h_px = (int(res_m.group(1)), int(res_m.group(2))) if res_m else (0, 0)

    hz_m = re.search(r"Audio:.*?,\s*(\d+)\s*Hz", info)
    audio_hz = int(hz_m.group(1)) if hz_m else 0
    return {
        "duration_sec": dur,
        "width": w,
        "height": h_px,
        "has_audio": "Audio:" in info,
        "audio_hz": audio_hz,
    }


class FFmpegCommand:
    """Fluent FFmpeg filtergraph & encoding command builder with timeout protection."""

    def __init__(self) -> None:
        self._inputs: list[tuple[Path, list[str]]] = []
        self._filter_complex: str = ""
        self._maps: list[str] = []
        self._extra_args: list[str] = []
        self._output: Path | None = None

    def add_input(self, path: Path, pre_args: list[str] | None = None) -> "FFmpegCommand":
        if not path.exists():
            raise FileNotFoundError(f"FFmpeg input missing: {path}")
        self._inputs.append((path, list(pre_args or [])))
        return self

    def filter_complex(self, expr: str) -> "FFmpegCommand":
        self._filter_complex = expr
        return self

    def maps(self, *streams: str) -> "FFmpegCommand":
        for s in streams:
            self._maps.extend(["-map", s])
        return self

    def options(self, *args: str) -> "FFmpegCommand":
        self._extra_args.extend(args)
        return self

    def output(self, out_path: Path) -> "FFmpegCommand":
        out_path.parent.mkdir(parents=True, exist_ok=True)
        self._output = out_path
        return self

    def build_args(self) -> list[str]:
        if self._output is None:
            raise ValueError("FFmpegCommand output path not set.")
        args: list[str] = ["-hide_banner", "-loglevel", "error", "-y", "-threads", "0"]
        for inp, pre in self._inputs:
            args.extend(pre)
            args.extend(["-i", str(inp)])
        if self._filter_complex:
            args.extend(["-filter_complex", self._filter_complex])
        args.extend(self._maps)
        args.extend(self._extra_args)
        args.append(str(self._output))
        return args

    def run(self, timeout_sec: int = 360) -> Path:
        ff = get_ffmpeg_bin()
        args = self.build_args()
        proc = subprocess.run([ff, *args], capture_output=True, text=True, timeout=timeout_sec, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg error ({proc.returncode}): {proc.stderr[-700:]}")
        assert self._output is not None
        return self._output
