"""Pure script/video quality validation rules (stdlib-only; testable without FFmpeg/Pillow)."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from .trend_logic import parse_iso_utc

PROFANITY_WORDS = {"fuck", "shit", "bitch", "asshole", "bastard", "damn"}
RISKY_CLAIM_PATTERNS = [
    r"guaranteed\s+(?:income|profit|money|returns?)",
    r"get\s+rich\s+quick",
    r"100\s*%\s*cure",
    r"cures?\s+(?:cancer|diabetes|disease)",
    r"financial\s+advice",
    r"(?:sure[- ]?shot|confirmed)\s+(?:ipo|stock|lottery|profit)",
]
COPYRIGHT_FLAGS = ["tiktok", "reels watermark", "downloaded from", "reupload", "copyrighted clip"]
CLICHE_PHRASES = [
    "ek aisi sachai jo 99% log",
    "zyadatar log sirf upar",
    "comment mein zaroor likhna",
    "asli kahani shuru",
    "sahi waqt ka kadam",
    "comment mein likho!",
]
TITLE_CLICHE_PATTERNS = [
    r"\bka\s+hidden\s+secret\b",
    r"\bhidden\s+secret\b",
    r"\b99\s*%\s*(?:log|people)\b",
    r"\bwait[—\-–, ]+did\s+you\s+know\b",
    r"\byou\s+won'?t\s+believe\b",
    r"\bka\s+asli\s+sach\b",
    r"\bkya\s+aapne\s+socha\b",
    r"\bshocking\s+truth\b",
]
PLACEHOLDER_VISUAL_SOURCES = {"procedural", "gradient-fallback", "silent_test"}


def validate_trend_anchor(
    anchor: Any,
    *,
    max_age_hours: float = 12,
    now: datetime | None = None,
    require_url: bool = True,
) -> list[str]:
    """Validate that a topic is anchored to a real, fresh live trend signal."""
    reasons: list[str] = []
    if not isinstance(anchor, dict):
        return ["Missing live trend anchor metadata."]
    if not str(anchor.get("signal_title", "")).strip() or not str(anchor.get("source", "")).strip():
        reasons.append("Trend anchor must include signal_title and source.")
    if require_url and not str(anchor.get("url", "")).strip():
        reasons.append("Trend anchor missing source URL/evidence reference.")
    evidence = str(anchor.get("evidence", "")).strip()
    if not evidence:
        reasons.append("Trend anchor missing evidence text.")
    fetched = parse_iso_utc(str(anchor.get("fetched_at", "")))
    if fetched is None:
        reasons.append("Trend anchor has no valid fetched_at timestamp.")
    else:
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        age_h = (current.astimezone(timezone.utc) - fetched).total_seconds() / 3600.0
        if age_h > max_age_hours:
            reasons.append(f"Trend anchor is stale ({age_h:.1f}h old; max {max_age_hours:g}h).")
        if age_h < -0.25:
            reasons.append("Trend anchor timestamp is in the future (invalid).")
    return reasons


def placeholder_visual_reasons(
    visual_sources: list[str] | None = None,
    visual_source_counts: dict[str, int] | None = None,
) -> list[str]:
    """Reject placeholder-heavy visual sets while allowing a small fallback margin."""
    reasons: list[str] = []
    if visual_source_counts:
        total_visuals = sum(int(v) for v in visual_source_counts.values() if int(v) >= 0)
        placeholder_count = 0
        for key, count in visual_source_counts.items():
            if str(key).strip().lower() in PLACEHOLDER_VISUAL_SOURCES:
                placeholder_count += int(count)
        if total_visuals > 0 and placeholder_count > max(1, total_visuals // 4):
            reasons.append(
                f"Too many placeholder visuals ({placeholder_count}/{total_visuals}); use real AI/stock/Agnes visuals."
            )
    elif visual_sources:
        low = [str(v).strip().lower() for v in visual_sources]
        if low and all(v in PLACEHOLDER_VISUAL_SOURCES for v in low):
            reasons.append("Only placeholder gradient/silent visuals were produced (real AI, stock, or Agnes clips required).")
    return reasons


def _safety_text_reasons(blob: str, *, check_cliches: bool = True) -> list[str]:
    reasons: list[str] = []
    low = str(blob or "").lower()
    words = set(re.findall(r"[a-z]+", low))
    bad_words = words & PROFANITY_WORDS
    if bad_words:
        reasons.append(f"Profanity detected: {', '.join(sorted(bad_words))}.")
    for pat in RISKY_CLAIM_PATTERNS:
        if re.search(pat, low, re.I):
            reasons.append("Risky medical/financial guarantee claim detected.")
            break
    for flag in COPYRIGHT_FLAGS:
        if flag in low:
            reasons.append(f"Copyright/watermark red flag: {flag}.")
            break
    if check_cliches:
        for phrase in CLICHE_PHRASES:
            if phrase in low:
                reasons.append(f"Generic boilerplate phrase detected: '{phrase}'.")
                break
    return reasons


def validate_ig_script_quality(
    script_data: Any,
    *,
    max_age_hours: float = 12,
    critic_min: int = 8,
    require_critic: bool = True,
) -> list[str]:
    """Strict validation for one trend-first original Instagram Reel script/candidate.

    IG Reels use casual Gen Z English (not YouTube titles/#Shorts), so this validates
    the shared high bars: live anchor, 8 micro-beats, 78-112 spoken words, concrete
    distinct visuals, >=6 stock queries, critic >=8/10, safety and originality terms.
    """
    reasons: list[str] = []
    if not isinstance(script_data, dict):
        return ["IG script/candidate payload is not an object."]
    if script_data.get("is_fallback"):
        reasons.append("Offline/evergreen fallback scripts are blocked; trend-grounded LLM script required.")

    reasons.extend(validate_trend_anchor(script_data.get("trend_anchor"), max_age_hours=max_age_hours))

    if require_critic:
        try:
            critic_score = float(script_data.get("critic_score", 0) or 0)
        except (TypeError, ValueError):
            critic_score = 0.0
        if critic_score < critic_min:
            reasons.append(f"IG critic score {critic_score:g}/10 is below required gate {critic_min}/10.")

    scenes = list(script_data.get("scenes") or [])
    if len(scenes) != 8:
        reasons.append(f"IG Reel needs exactly 8 micro-beats for 28-38s pacing; found {len(scenes)}.")

    distinct_scene_visuals: set[str] = set()
    distinct_queries: set[str] = set()
    stock_queries = 0
    bad_scene = False
    for idx, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            bad_scene = True
            continue
        line = str(sc.get("line", "")).strip()
        vis = str(sc.get("scene_visual", "")).strip()
        vq = str(sc.get("visual_query") or sc.get("stock_query") or "").strip()
        cap = str(sc.get("caption", "")).strip()
        if not line or not vis or not vq or not cap:
            bad_scene = True
            continue
        if len(vis) < 12:
            reasons.append(f"IG scene {idx + 1} scene_visual too vague (need 12+ chars of concrete visual).")
        if len(vq.split()) < 2 or len(vq.split()) > 5 or len(vq) > 42:
            reasons.append(f"IG scene {idx + 1} visual_query must be a concrete 2-5 word stock search.")
        distinct_scene_visuals.add(vis.lower())
        distinct_queries.add(vq.lower())
        stock_queries += 1
        wc = len(line.split())
        if wc < 3 or wc > 22:
            reasons.append(f"IG scene {idx + 1} line has {wc} words; keep every beat 3-22 words.")
            break
        cap_words = len(cap.split())
        if cap_words < 1 or cap_words > 6:
            reasons.append(f"IG scene {idx + 1} caption must be 1-6 punchy words.")
            break
    if bad_scene:
        reasons.append("Every IG scene needs a spoken line, concrete scene_visual, visual_query and caption.")
    if scenes and len(distinct_scene_visuals) < 6:
        reasons.append("IG scene visuals are repeated/generic; need at least 6 distinct concrete visuals.")
    if scenes and stock_queries < 6:
        reasons.append("IG Reel needs at least 6 concrete stock visual queries.")
    if scenes and len(distinct_queries) < 4:
        reasons.append("IG stock visual queries repeat too much; vary at least 4 distinct searches.")

    lines = [str(sc.get("line", "")).strip() for sc in scenes if isinstance(sc, dict)]
    spoken = " ".join(x for x in lines if x).strip() or str(script_data.get("spoken_script") or "").strip()
    spoken_words = len(spoken.split())
    if spoken_words < 78 or spoken_words > 112:
        reasons.append(f"IG spoken script has {spoken_words} words; target is 78-112 words for 28-38s.")

    hook = str(script_data.get("hook_caption") or script_data.get("hook") or "").strip()
    hook_words = len(hook.split())
    if len(hook) < 8 or hook_words < 3 or hook_words > 8 or len(hook) > 44:
        reasons.append("IG hook_caption must be punchy (8-44 chars, 3-8 words).")

    caption = str(script_data.get("post_caption") or script_data.get("caption") or "").strip()
    if len(caption) < 8 or len(caption) > 2200:
        reasons.append("IG post caption must be 8-2200 characters.")
    if hook and caption and caption.strip().lower() == hook.strip().lower():
        reasons.append("IG post caption simply repeats the hook; add context/CTA.")

    hashtags = script_data.get("hashtags")
    valid_tags = [h for h in (hashtags or []) if isinstance(h, str) and h.strip().startswith("#")]
    if len(valid_tags) < 5:
        reasons.append("IG Reel needs at least 5 relevant hashtags.")
    if len(valid_tags) > 8:
        reasons.append("IG Reel has too many hashtags; keep 5-8 relevant tags.")

    blob = " ".join(
        [
            str(script_data.get("topic", "")),
            str(script_data.get("trend_evidence", "")),
            hook,
            caption,
            spoken,
            " ".join(str(sc.get("caption", "")) for sc in scenes if isinstance(sc, dict)),
        ]
    )
    reasons.extend(_safety_text_reasons(blob, check_cliches=True))
    return list(dict.fromkeys(reasons))


def validate_script_quality(
    cfg: dict[str, Any],
    script_data: dict[str, Any],
    *,
    duration_sec: float,
    width: int,
    height: int,
    has_audio: bool,
    visual_sources: list[str] | None = None,
    visual_source_counts: dict[str, int] | None = None,
    is_dry_run: bool = False,
) -> list[str]:
    reasons: list[str] = []

    if script_data.get("is_fallback"):
        reasons.append("Boilerplate/offline script fallback is blocked (trend-grounded LLM script required).")

    min_d = float(cfg.get("min_duration_seconds", 28))
    max_d = float(cfg.get("max_duration_seconds", 38))
    if duration_sec > 0 and (duration_sec < min_d or duration_sec > max_d):
        reasons.append(f"Duration {duration_sec:.1f}s outside allowed {min_d:g}-{max_d:g}s range.")

    if duration_sec > 0:
        if width != 1080 or height != 1920:
            reasons.append(f"Resolution {width}x{height} is not 1080x1920 vertical.")
        if not has_audio:
            reasons.append("No audio stream found.")

    critic_min = int(cfg.get("critic_min_score", 8))
    try:
        critic_score = float(script_data.get("critic_score", 0) or 0)
    except (TypeError, ValueError):
        critic_score = 0.0
    if critic_score < critic_min:
        reasons.append(f"Critic score {critic_score:g}/10 is below required gate {critic_min}/10.")

    scenes = list(script_data.get("scenes") or [])
    if len(scenes) != 8:
        reasons.append(f"Expected exactly 8 micro-beats for 28-38s pacing; found {len(scenes)}.")

    bad_scene = False
    distinct_visuals: set[str] = set()
    stock_queries = 0
    for sc in scenes:
        if not isinstance(sc, dict):
            bad_scene = True
            continue
        line = str(sc.get("line", "")).strip()
        vis = str(sc.get("scene_visual", "")).strip()
        cap = str(sc.get("caption", "")).strip()
        if not line or not vis or not cap or len(vis) < 12:
            bad_scene = True
        if vis:
            distinct_visuals.add(vis.lower())
        if str(sc.get("stock_query", "")).strip():
            stock_queries += 1
        line_words = len(line.split())
        if line_words < 3 or line_words > 22:
            reasons.append(f"Scene line word count {line_words} is outside 3-22 words.")
            break
    if bad_scene:
        reasons.append("Every scene needs a spoken line, concrete scene_visual (12+ chars), and caption.")
    if scenes and len(distinct_visuals) < 6:
        reasons.append("Scene visual prompts are repeated/generic; need at least 6 distinct concrete visuals.")
    if scenes and stock_queries < 6:
        reasons.append("Most scenes lack concrete stock/visual search queries.")

    spoken = str(script_data.get("spoken_script") or "").strip()
    if not spoken:
        spoken = " ".join(str(sc.get("line", "")) for sc in scenes if isinstance(sc, dict))
    spoken_words = len(spoken.split())
    min_words = int(cfg.get("min_script_words", 80))
    max_words = int(cfg.get("max_script_words", 112))
    if spoken_words < min_words or spoken_words > max_words:
        reasons.append(f"Spoken script has {spoken_words} words; target is {min_words}-{max_words} words for 28-38s.")

    hook = str(script_data.get("hook", "")).strip()
    hook_words = len(hook.split())
    if len(hook) < 8 or hook_words < 3 or hook_words > 8:
        reasons.append("Opening hook must be punchy (8+ chars and 3-8 words).")

    title = str(script_data.get("title", "")).strip()
    if len(title) < 12 or len(title) > 75:
        reasons.append("Title must be 12-75 characters.")
    if "#shorts" not in title.lower():
        reasons.append("Title must include #Shorts.")
    for pat in TITLE_CLICHE_PATTERNS:
        if re.search(pat, title, re.I):
            reasons.append("Title uses a repetitive clickbait cliché template; write a fresh specific title.")
            break
    title_without_tag = re.sub(r"#shorts\b", "", title, flags=re.I).strip(" -—|")
    if title_without_tag and title_without_tag.lower() == hook.lower().strip(" ?!.,"):
        reasons.append("Title simply repeats the hook; vary the title/hook angle.")

    hashtags = script_data.get("hashtags")
    if not isinstance(hashtags, list) or len([h for h in hashtags if str(h).strip()]) < 4:
        reasons.append("At least 4 relevant hashtags are required.")

    reasons.extend(
        validate_trend_anchor(
            script_data.get("trend_anchor"),
            max_age_hours=float(cfg.get("trend_max_age_hours", 12)),
        )
    )

    if visual_source_counts:
        total_visuals = sum(int(v) for v in visual_source_counts.values() if int(v) >= 0)
        procedural = 0
        for key, count in visual_source_counts.items():
            if str(key).strip().lower() in PLACEHOLDER_VISUAL_SOURCES:
                procedural += int(count)
        if total_visuals > 0 and procedural > max(1, total_visuals // 4):
            reasons.append(f"Too many placeholder visuals ({procedural}/{total_visuals}); use real AI/stock/Agnes visuals.")
    elif visual_sources:
        low = [str(v).strip().lower() for v in visual_sources]
        if low and all(v in PLACEHOLDER_VISUAL_SOURCES for v in low):
            reasons.append("Only placeholder gradient/silent visuals were produced (real AI, stock, or Agnes clips required).")

    text_blob = f"{title} {spoken} {script_data.get('caption', '')}".lower()
    words = set(re.findall(r"[a-z]+", text_blob))
    bad_words = words & PROFANITY_WORDS
    if bad_words:
        reasons.append(f"Profanity detected: {', '.join(sorted(bad_words))}.")

    for pat in RISKY_CLAIM_PATTERNS:
        if re.search(pat, text_blob, re.I):
            reasons.append("Risky medical/financial guarantee claim detected.")
            break

    for flag in COPYRIGHT_FLAGS:
        if flag in text_blob:
            reasons.append(f"Copyright/watermark red flag: {flag}.")
            break

    for phrase in CLICHE_PHRASES:
        if phrase in text_blob:
            reasons.append(f"Generic boilerplate phrase detected: '{phrase}'.")
            break

    return reasons
