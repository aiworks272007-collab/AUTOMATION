"""Cross-platform TTS fallback chain (Edge-TTS retries -> espeak-ng -> Windows SAPI).

Stdlib-only so it can be shared by the office pipeline and isolated IG scripts
without importing Pillow/requests/YAML.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

_EDGE_VOICE_FALLBACKS: dict[str, tuple[str, ...]] = {
    "hi-IN": ("hi-IN-SwaraNeural", "hi-IN-MadhurNeural"),
    "en-US": ("en-US-GuyNeural", "en-US-AriaNeural", "en-US-BrianNeural", "en-US-AndrewNeural"),
    "en-IN": ("en-IN-NeerjaNeural", "en-IN-PrabhatNeural"),
    "en-GB": ("en-GB-RyanNeural", "en-GB-SoniaNeural"),
}


def edge_voice_candidates(voice: str, attempts: int = 2, language: str = "") -> list[str]:
    """Return primary voice first, then known-good alternates for the same locale."""
    primary = (voice or "").strip() or "hi-IN-MadhurNeural"
    attempts = max(1, int(attempts))
    prefix = "-".join(primary.split("-")[:2]) if "-" in primary else ""
    pool = list(_EDGE_VOICE_FALLBACKS.get(prefix, ()))
    if not pool:
        lang = (language or "").lower()
        pool = list(_EDGE_VOICE_FALLBACKS["hi-IN" if ("hindi" in lang or "hinglish" in lang) else "en-US"])
    out = [primary]
    for cand in pool:
        if cand not in out:
            out.append(cand)
        if len(out) >= attempts:
            break
    return out[:attempts]


def _resolve_ffmpeg(ffmpeg_bin: str | None = None) -> str | None:
    if ffmpeg_bin:
        return ffmpeg_bin
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _espeak_voice_for(text: str, language: str) -> str:
    override = os.getenv("ESPEAK_VOICE", "").strip()
    if override:
        return override
    if re.search(r"[\u0900-\u097F]", text or ""):
        return "hi"
    return "en-us"


def _wav_to_mp3(ff: str, wav_path: Path, out_mp3: Path) -> bool:
    try:
        _safe_unlink(out_mp3)
        conv = subprocess.run(
            [ff, "-y", "-hide_banner", "-loglevel", "error", "-i", str(wav_path), "-c:a", "libmp3lame", "-b:a", "192k", str(out_mp3)],
            capture_output=True,
            text=True,
            check=False,
            timeout=90,
        )
        return conv.returncode == 0 and out_mp3.exists() and out_mp3.stat().st_size > 1000
    except Exception:
        _safe_unlink(out_mp3)
        return False


def synthesize_espeak(
    text: str,
    out_mp3: Path,
    language: str = "Hindi",
    ffmpeg_bin: str | None = None,
) -> tuple[bool, str]:
    """Offline local TTS fallback using espeak-ng/espeak (works on Linux + Windows)."""
    clean = str(text or "").strip()
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if not clean or not exe:
        return False, ""
    ff = _resolve_ffmpeg(ffmpeg_bin)
    if not ff:
        return False, ""
    out_mp3 = Path(out_mp3)
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    base = out_mp3.with_suffix("")
    wav_path = Path(f"{base}.espeak.wav")
    txt_path = Path(f"{base}.espeak.txt")
    voice = _espeak_voice_for(clean, language)
    try:
        txt_path.write_text(clean, encoding="utf-8")
        _safe_unlink(wav_path)
        proc = subprocess.run(
            [exe, "-v", voice, "-s", "165", "-p", "40", "-f", str(txt_path), "-w", str(wav_path)],
            capture_output=True,
            text=True,
            check=False,
            timeout=90,
        )
        if proc.returncode == 0 and wav_path.exists() and wav_path.stat().st_size > 1000 and _wav_to_mp3(ff, wav_path, out_mp3):
            return True, f"espeak:{voice}"
        _safe_unlink(out_mp3)
        return False, ""
    except Exception:
        _safe_unlink(out_mp3)
        return False, ""
    finally:
        _safe_unlink(wav_path)
        _safe_unlink(txt_path)


def synthesize_windows_sapi(text: str, out_mp3: Path, ffmpeg_bin: str | None = None) -> bool:
    """Windows PowerShell System.Speech fallback. Never raises when PowerShell is absent."""
    clean = str(text or "").strip()
    ps_exe = shutil.which("powershell") or shutil.which("pwsh")
    if not clean or not ps_exe:
        return False
    ff = _resolve_ffmpeg(ffmpeg_bin)
    if not ff:
        return False
    out_mp3 = Path(out_mp3)
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    base = out_mp3.with_suffix("")
    wav_path = Path(f"{base}.sapi.wav")
    txt_path = Path(f"{base}.sapi.txt")

    def _ps_quote(path: Path) -> str:
        return str(path.resolve()).replace("'", "''")

    ps = (
        "$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.SetOutputToWaveFile('{_ps_quote(wav_path)}'); "
        f"$s.Speak([System.IO.File]::ReadAllText('{_ps_quote(txt_path)}')); $s.Dispose()"
    )
    try:
        txt_path.write_text(clean, encoding="utf-8")
        _safe_unlink(wav_path)
        proc = subprocess.run(
            [ps_exe, "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        if proc.returncode == 0 and wav_path.exists() and wav_path.stat().st_size > 1000 and _wav_to_mp3(ff, wav_path, out_mp3):
            return True
        _safe_unlink(out_mp3)
        return False
    except Exception:
        _safe_unlink(out_mp3)
        return False
    finally:
        _safe_unlink(wav_path)
        _safe_unlink(txt_path)


def synthesize_scene_with_fallbacks(
    text: str,
    out_mp3: Path,
    primary_voice: str,
    language: str,
    edge_fn: Callable[[str], Any],
    *,
    ffmpeg_bin: str | None = None,
    edge_attempts: int = 2,
    retry_delay: float = 1.0,
) -> tuple[str, Any]:
    """Try Edge-TTS voices, then local espeak-ng, then Windows SAPI.

    ``edge_fn(candidate_voice)`` must write final audio to ``out_mp3`` and may
    return extra metadata (e.g. word timings). Raises RuntimeError if all paths fail.
    """
    out_mp3 = Path(out_mp3)
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    voices = edge_voice_candidates(primary_voice, edge_attempts, language=language)
    for idx, cand in enumerate(voices):
        _safe_unlink(out_mp3)
        try:
            result = edge_fn(cand)
            if out_mp3.exists() and out_mp3.stat().st_size > 1000:
                return f"edge-tts:{cand}", result
            errors.append(f"{cand}: empty audio")
        except Exception as exc:
            msg = re.sub(r"\s+", " ", str(exc))[:160]
            errors.append(f"{cand}: {type(exc).__name__}: {msg}")
        _safe_unlink(out_mp3)
        if idx < len(voices) - 1 and retry_delay > 0:
            time.sleep(retry_delay)

    ok, src = synthesize_espeak(text, out_mp3, language=language, ffmpeg_bin=ffmpeg_bin)
    if ok:
        return src, None
    errors.append("espeak-ng/espeak unavailable or failed")

    if synthesize_windows_sapi(text, out_mp3, ffmpeg_bin=ffmpeg_bin):
        return "windows-sapi-offline", None
    errors.append("Windows SAPI unavailable or failed")
    raise RuntimeError("; ".join(errors))
