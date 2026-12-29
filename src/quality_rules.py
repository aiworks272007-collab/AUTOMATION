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

_QUERY_STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "in", "on", "at", "to", "for", "with",
    "from", "by", "as", "is", "are", "was", "were", "be", "been", "this", "that",
    "these", "those", "into", "over", "under", "after", "before", "while", "very",
    "scene", "shot", "image", "visual", "cinematic", "editorial", "illustration",
    "detailed", "dramatic", "vibrant", "vertical", "portrait", "style", "photo",
}


def _clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _scene_pick(scene: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        val = _clean_text(scene.get(key))
        if val:
            return val
    return ""


def _derive_query_from_visual(visual: str, line: str = "") -> str:
    words: list[str] = []
    for raw in re.findall(r"[A-Za-z]{3,}", f"{visual} {line}"):
        word = raw.lower()
        if word in _QUERY_STOPWORDS or word in words:
            continue
        words.append(word)
        if len(words) >= 3:
            break
    return " ".join(words)


def _derive_caption_from_line(line: str) -> str:
    words = re.findall(r"[A-Za-z0-9\u0900-\u097F]+", line or "")[:4]
    caption = " ".join(words).strip().upper()
    if len(caption) > 24:
        caption = caption[:24].rsplit(" ", 1)[0].strip()
    return caption


def normalize_script_payload(
    script_data: Any,
    cfg: dict[str, Any],
    topic_info: dict[str, Any] | None = None,
) -> tuple[Any, list[str]]:
    """Repair mechanical JSON/schema formatting without inventing facts or lowering quality gates.

    Handles common LLM format slips (aliases, missing #Shorts, hashtags as delimiters,
    short stock queries/captions) so the strict guardrail and critic judge the content
    rather than brittle formatting. Content, safety, facts, word count, scene count and
    visual distinctness are never fabricated or relaxed here.
    """
    repairs: list[str] = []
    if not isinstance(script_data, dict):
        return script_data, repairs

    data = dict(script_data)
    topic_info = topic_info if isinstance(topic_info, dict) else {}
    topic_title = _clean_text(topic_info.get("topic") or data.get("topic") or "")
    cfg = cfg if isinstance(cfg, dict) else {}

    raw_scenes = data.get("scenes")
    if isinstance(raw_scenes, dict):
        try:
            raw_scenes = [raw_scenes[k] for k in sorted(raw_scenes, key=lambda x: int(x))]
        except Exception:
            raw_scenes = list(raw_scenes.values())
        repairs.append("converted scenes map to list")
    if not isinstance(raw_scenes, list):
        raw_scenes = []

    scenes: list[dict[str, Any]] = []
    for idx, sc in enumerate(raw_scenes):
        if not isinstance(sc, dict):
            scenes.append(sc)
            continue
        out = dict(sc)
        line = _scene_pick(sc, ("line", "spoken_line", "narration", "voiceover", "text"))
        visual = _scene_pick(sc, ("scene_visual", "visual", "visual_prompt", "image_prompt", "visual_description"))
        stock_query = _scene_pick(sc, ("stock_query", "visual_query", "search_query", "query"))
        caption = _scene_pick(sc, ("caption", "on_screen_text", "text_overlay"))
        if not stock_query and visual:
            stock_query = _derive_query_from_visual(visual, line)
            if stock_query:
                repairs.append(f"scene {idx + 1}: filled missing stock_query")
        if not caption and line:
            caption = _derive_caption_from_line(line)
            if caption:
                repairs.append(f"scene {idx + 1}: filled missing caption")
        if line != _clean_text(sc.get("line")):
            repairs.append(f"scene {idx + 1}: normalized line field")
        if visual != _clean_text(sc.get("scene_visual")):
            repairs.append(f"scene {idx + 1}: normalized scene_visual field")
        if stock_query != _clean_text(sc.get("stock_query")):
            repairs.append(f"scene {idx + 1}: normalized stock_query field")
        if caption != _clean_text(sc.get("caption")):
            repairs.append(f"scene {idx + 1}: normalized caption field")
        out["line"] = line
        out["scene_visual"] = visual
        out["stock_query"] = stock_query
        out["caption"] = caption
        out["speaker"] = _clean_text(sc.get("speaker")) or "narrator"
        energy = _clean_text(sc.get("energy")).lower()
        out["energy"] = energy if energy in {"high", "suspense", "normal"} else "normal"
        scenes.append(out)
    data["scenes"] = scenes

    joined_lines = " ".join(
        _clean_text(sc.get("line")) for sc in scenes if isinstance(sc, dict) and _clean_text(sc.get("line"))
    )
    if joined_lines and _clean_text(data.get("spoken_script")) != joined_lines:
        data["spoken_script"] = joined_lines
        repairs.append("synced spoken_script with scene lines")

    first_line = next(
        (_clean_text(sc.get("line")) for sc in scenes if isinstance(sc, dict) and _clean_text(sc.get("line"))),
        "",
    )
    original_hook = _clean_text(data.get("hook"))
    hook = original_hook
    hook_words = hook.split()
    if not hook or len(hook) < 8 or len(hook_words) < 3:
        source = first_line or topic_title or hook
        hook = " ".join(source.split()[:8])
        repairs.append("normalized hook length (derived from opening beat)")
    elif len(hook_words) > 8:
        had_question = hook.endswith("?")
        hook = " ".join(hook_words[:8]).rstrip(" ,;:-—")
        if had_question and not hook.endswith("?"):
            hook += "?"
        repairs.append("trimmed hook to 8 words")
    data["hook"] = hook

    original_title = _clean_text(data.get("title"))
    title_base = re.sub(r"#shorts\b", "", original_title, flags=re.I).strip(" -—|")
    topic_base = re.sub(r"#shorts\b", "", topic_title, flags=re.I).strip(" -—|")
    norm_hook = hook.strip(" ?!.,").lower()
    cliche = any(re.search(pat, title_base, re.I) for pat in TITLE_CLICHE_PATTERNS)
    if not title_base or len(title_base) < 10:
        title_base = topic_base or title_base or hook
        cliche = any(re.search(pat, title_base, re.I) for pat in TITLE_CLICHE_PATTERNS)
        repairs.append("rebuilt missing/short title from live topic")
    if cliche:
        replacement = topic_base or f"Live Update: {hook}"
        if any(re.search(pat, replacement, re.I) for pat in TITLE_CLICHE_PATTERNS):
            replacement = f"Live Trend Update: {hook}"
        title_base = replacement
        repairs.append("replaced cliché title template")
    if norm_hook and title_base.strip(" ?!.,").lower() == norm_hook:
        if topic_base and topic_base.strip(" ?!.,").lower() != norm_hook:
            title_base = topic_base
        else:
            title_base = f"{title_base} — Key Details"
        repairs.append("varied title that repeated hook")
    max_base = max(4, 75 - len(" #Shorts"))
    if len(title_base) > max_base:
        cut = title_base[:max_base].rsplit(" ", 1)[0].strip(" -—|") or title_base[:max_base].strip()
        title_base = cut
        repairs.append("trimmed title to fit 75 chars")
    new_title = f"{title_base} #Shorts"
    if new_title != original_title:
        if not original_title.lower().endswith("#shorts"):
            repairs.append("added #Shorts to title")
        data["title"] = new_title

    caption = _clean_text(data.get("caption"))
    if not caption:
        caption = topic_title or hook or first_line
        repairs.append("filled missing caption from live topic")
    data["caption"] = caption

    raw_tags = data.get("hashtags")
    tags: list[str] = []
    tokens: list[str] = []
    if isinstance(raw_tags, str):
        tokens = re.split(r"[\s,;]+", raw_tags)
    elif isinstance(raw_tags, list):
        for item in raw_tags:
            tokens.extend(re.split(r"[\s,;]+", str(item or "")))
    seen: set[str] = set()
    for token in tokens:
        cleaned = token.strip().lstrip("#").strip()
        cleaned = re.sub(r"[^A-Za-z0-9_\u0900-\u097F]", "", cleaned)
        if len(cleaned) < 2:
            continue
        tag = f"#{cleaned[:30]}"
        if tag.lower() not in seen:
            seen.add(tag.lower())
            tags.append(tag)
    if tags and not any("shorts" in t.lower() for t in tags):
        tags.append("#Shorts")
    elif not tags and raw_tags:
        tags = ["#Shorts"]
    if tags != raw_tags:
        data["hashtags"] = tags
        if raw_tags:
            repairs.append("normalized hashtags list")

    _ = cfg
    return data, repairs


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


def compute_voice_tempo(
    scene_durations: list[float],
    pad_secs: list[float] | None = None,
    *,
    min_duration: float = 28.0,
    max_duration: float = 38.0,
    target_sec: float = 33.0,
    max_factor: float = 1.45,
) -> float:
    """Compute a single atempo factor that fits scene audio into the strict QA window.

    Returns 1.0 when the projected runtime already sits safely inside [min, max].
    """
    durations = [max(0.2, float(d)) for d in (scene_durations or [])]
    if not durations:
        return 1.0
    pads = (
        [float(p) for p in pad_secs]
        if pad_secs is not None
        else [0.03] * (len(durations) - 1) + [0.25]
    )
    pad_total = sum(max(0.0, p) for p in pads)
    audio_total = sum(durations)
    projected = audio_total + pad_total
    if projected <= max_duration - 1.5 and projected >= min_duration + 1.5:
        return 1.0
    desired_audio = max(1.0, target_sec - pad_total)
    factor = audio_total / desired_audio
    factor = max(0.75, min(max_factor, factor))
    return 1.0 if abs(factor - 1.0) < 0.02 else round(factor, 4)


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
