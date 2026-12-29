"""Shared state, message board, playbook, IST clock, brain memory, and quota-safe free LLM router."""

from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests
import yaml
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT_DIR / "config" / "config.yaml"
DATA_DIR = ROOT_DIR / "data"
RUNS_DIR = DATA_DIR / "runs"
WORK_DIR = DATA_DIR / "work"
MUSIC_DIR = ROOT_DIR / "assets" / "music"
SFX_DIR = ROOT_DIR / "assets" / "sfx"

STATE_FILE = DATA_DIR / "state.json"
BOARD_FILE = DATA_DIR / "board.json"
SCHEDULE_FILE = DATA_DIR / "schedule.json"
PERF_FILE = DATA_DIR / "performance.json"
PLAYBOOK_FILE = DATA_DIR / "team_playbook.md"
BRAIN_FILE = DATA_DIR / "brain.json"
UPLOAD_COUNTER_FILE = DATA_DIR / "upload_counter.json"
LLM_USAGE_FILE = DATA_DIR / "llm_usage.json"
DRY_RUN_DIR = DATA_DIR / "dry_run"
_DRY_RUN_ISOLATED = False

load_dotenv(ROOT_DIR / ".env")
try:
    IST = ZoneInfo("Asia/Kolkata")
except Exception:
    IST = timezone(timedelta(hours=5, minutes=30), name="IST")

AGENT_DIRECTORY = [
    ("manager", "Manager Agent", "Boss of the office"),
    ("trend_researcher", "Employee 1: Trend Researcher", "Scans fresh all-topic live trends per slot"),
    ("script_writer", "Employee 2: Script Writer", "3-agent Hinglish hook & micro-beat room"),
    ("visual_producer", "Employee 3: Visual & Voice Producer", "Agnes hero clips, AI art, thumbnails & WordBoundary TTS"),
    ("video_editor", "Employee 4: Video Editor", "1080p30 FFmpeg motion, synced captions & SFX"),
    ("quality_checker", "Employee 5: Quality Checker", "Strict hook, visual, sync & safety gatekeeper"),
    ("publisher", "Employee 6: Publisher", "YouTube Shorts + thumbnail & IG Reels upload"),
    ("improvement_agent", "Employee 7: Improvement Agent", "Auto-syncs channel views & teaches brain"),
]

SECRET_PATTERNS = [
    r"AIza[0-9A-Za-z\-_]{20,}",
    r"gsk_[0-9A-Za-z]{20,}",
    r"ghp_[0-9A-Za-z]{20,}",
    r"github_pat_[0-9A-Za-z_]{20,}",
    r"sk-[0-9A-Za-z\-_]{20,}",
    r"EAAG[0-9A-Za-z]{20,}",
    r"1//[0-9A-Za-z\-_]{20,}",
]

# Conservative daily soft caps well inside free-tier limits so quotas never exhaust
PROVIDER_DAILY_CAPS = {
    "gemini": 85,
    "groq": 40,
    "openrouter": 40,  # OpenRouter :free allows 50 requests/day (failed attempts count too)
}

PROVIDER_MIN_INTERVAL_SEC = {
    "gemini": 1.5,
    "groq": 4.5,
    "openrouter": 3.5,  # 20 requests/minute ceiling
}

_PROVIDER_COOLDOWN_UNTIL: dict[str, float] = {}
_MODEL_COOLDOWN_UNTIL: dict[str, float] = {}
_PROVIDER_LAST_CALL: dict[str, float] = {}


def now_ist() -> datetime:
    return datetime.now(IST)


def iso_ist() -> str:
    return now_ist().isoformat(timespec="seconds")


def today_ist() -> str:
    return now_ist().strftime("%Y-%m-%d")


def sanitize_public_text(text: str) -> str:
    """Remove any accidental token/email patterns before writing public JSON logs."""
    cleaned = str(text or "")
    for pat in SECRET_PATTERNS:
        cleaned = re.sub(pat, "[REDACTED]", cleaned)
    cleaned = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[REDACTED_EMAIL]", cleaned)
    return cleaned


@contextlib.contextmanager
def isolated_dry_run_state():
    """Redirect all persisted office state into an untracked data/dry_run sandbox.

    Dry-runs still render media into the gitignored data/work folder for artifact
    inspection, but never modify tracked state, brain, playbook, board, schedule,
    run history, performance, upload counters, or the optional private brain repo.
    """
    global _DRY_RUN_ISOLATED
    import sys

    from .dry_run_sandbox import (
        apply_module_path_patches,
        prepare_dry_run_sandbox,
        restore_module_path_patches,
    )

    mapping = prepare_dry_run_sandbox(DATA_DIR, RUNS_DIR, DRY_RUN_DIR)
    sandbox = mapping["sandbox"]

    # Include __main__ because `python -m src.manager` executes manager as __main__
    # rather than sys.modules["src.manager"].
    modules: list[Any] = [sys.modules[__name__]]
    for mod_name in ("src.manager", "src.trend_researcher", "__main__"):
        modules.append(sys.modules.get(mod_name))
    patches = apply_module_path_patches(mapping, modules)

    old_isolated = _DRY_RUN_ISOLATED
    _DRY_RUN_ISOLATED = True
    try:
        yield sandbox
    finally:
        _DRY_RUN_ISOLATED = old_isolated
        restore_module_path_patches(patches)


def ensure_data_files() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    SFX_DIR.mkdir(parents=True, exist_ok=True)

    if not STATE_FILE.exists():
        agents = {
            aid: {
                "id": aid,
                "name": name,
                "role": role,
                "status": "idle",
                "last_task": "Waiting for office hours",
                "time_taken_sec": 0,
                "message": "Ready",
                "updated_at": iso_ist(),
            }
            for aid, name, role in AGENT_DIRECTORY
        }
        write_json(STATE_FILE, {"updated_at": iso_ist(), "alerts": [], "agents": agents})

    if not BOARD_FILE.exists():
        write_json(BOARD_FILE, {"messages": []})

    if not SCHEDULE_FILE.exists():
        write_json(SCHEDULE_FILE, {"date": "", "slots": []})

    if not PERF_FILE.exists():
        write_json(PERF_FILE, {"videos": [], "weekly_summary": {}})

    if not PLAYBOOK_FILE.exists():
        PLAYBOOK_FILE.write_text(
            "# Team Playbook\n\n"
            "## Current Best Rules\n"
            "- **Topics:** Trend-first all-topic — every slot uses a fresh live signal with source/evidence/timestamp; no fixed niche or evergreen pool.\n"
            "- **Hook:** Start in the first 1.5 seconds with a concrete pattern-interrupt question or twist (3-8 words).\n"
            "- **Structure:** 8 micro-beats (28-38s total, ~78-112 spoken words) -> Hook, Stakes, Escalation, Twist Payoff, Loop CTA.\n"
            "- **Visuals:** Sharp 1080x1920 Agnes hero clips + AI art / matched clips with zero 540p blur.\n"
            "- **Captions:** 2-3 word WordBoundary synced pop captions in mobile safe zone.\n"
            "- **Avoid:** Boilerplate lines, dry English news headlines, random unrelated genres.\n\n"
            "## Changelog\n"
            f"- {today_ist()}: Initialized growth-focused playbook.\n",
            encoding="utf-8",
        )

    if not BRAIN_FILE.exists():
        write_json(BRAIN_FILE, _default_brain())

    if not UPLOAD_COUNTER_FILE.exists():
        write_json(UPLOAD_COUNTER_FILE, {"uploads": []})


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def load_config(ensure_state: bool = True) -> dict[str, Any]:
    if ensure_state:
        ensure_data_files()
    cfg = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    if os.getenv("OFFICE_LANGUAGE", "").strip():
        cfg["language"] = os.environ["OFFICE_LANGUAGE"].strip()
    if os.getenv("DRY_RUN", "").strip():
        cfg["dry_run"] = os.environ["DRY_RUN"].strip().lower() in {"1", "true", "yes"}
    return cfg


def update_agent_state(
    agent_id: str,
    status: str,
    last_task: str,
    message: str,
    time_taken_sec: float = 0.0,
) -> None:
    ensure_data_files()
    state = read_json(STATE_FILE, {})
    agents = state.setdefault("agents", {})
    meta = next((a for a in AGENT_DIRECTORY if a[0] == agent_id), (agent_id, agent_id, "Agent"))
    agents[agent_id] = {
        "id": agent_id,
        "name": meta[1],
        "role": meta[2],
        "status": status,
        "last_task": sanitize_public_text(last_task)[:140],
        "time_taken_sec": round(time_taken_sec, 1),
        "message": sanitize_public_text(message)[:280],
        "updated_at": iso_ist(),
    }
    state["updated_at"] = iso_ist()
    write_json(STATE_FILE, state)


def add_dashboard_alert(level: str, title: str, fix_hint: str) -> None:
    ensure_data_files()
    state = read_json(STATE_FILE, {})
    alerts = state.setdefault("alerts", [])
    alerts.insert(
        0,
        {
            "level": level,
            "title": sanitize_public_text(title),
            "fix": sanitize_public_text(fix_hint),
            "timestamp": iso_ist(),
        },
    )
    state["alerts"] = alerts[:10]
    write_json(STATE_FILE, state)


def post_board_message(
    sender: str,
    receiver: str,
    msg_type: str,
    text: str,
    video_id: str = "",
) -> None:
    ensure_data_files()
    board = read_json(BOARD_FILE, {"messages": []})
    msgs = board.get("messages", [])
    msgs.append(
        {
            "sender": sender,
            "receiver": receiver,
            "type": msg_type,
            "text": sanitize_public_text(text)[:600],
            "video_id": video_id,
            "timestamp": iso_ist(),
        }
    )
    cutoff = (now_ist() - timedelta(days=14)).isoformat()
    msgs = [m for m in msgs if m.get("timestamp", "") >= cutoff][-150:]
    board["messages"] = msgs
    write_json(BOARD_FILE, board)


def read_board_messages(receiver: str, days: int = 7) -> list[dict[str, Any]]:
    ensure_data_files()
    board = read_json(BOARD_FILE, {"messages": []})
    cutoff = (now_ist() - timedelta(days=days)).isoformat()
    return [
        m
        for m in board.get("messages", [])
        if m.get("timestamp", "") >= cutoff and m.get("receiver") in {receiver, "ALL"}
    ]


def _private_brain_sync(filename: str, content: str | None = None) -> str | None:
    """Optional free private-repo storage for playbook & performance when PRIVATE_BRAIN_REPO is set."""
    if _DRY_RUN_ISOLATED:
        return None
    repo = os.getenv("PRIVATE_BRAIN_REPO", "").strip()
    token = os.getenv("PRIVATE_BRAIN_TOKEN", "").strip()
    if not repo or not token:
        return None
    url = f"https://api.github.com/repos/{repo}/contents/{filename}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    try:
        r = requests.get(url, headers=headers, timeout=12)
        sha = r.json().get("sha") if r.status_code == 200 else None
        if content is None:
            if r.status_code == 200:
                return base64.b64decode(r.json()["content"]).decode("utf-8")
            return None
        payload: dict[str, Any] = {
            "message": f"Update {filename} from office workflow",
            "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
        }
        if sha:
            payload["sha"] = sha
        requests.put(url, headers=headers, json=payload, timeout=12).raise_for_status()
        return content
    except Exception:
        return None


def read_playbook() -> str:
    ensure_data_files()
    remote = _private_brain_sync("team_playbook.md")
    if remote:
        return remote
    return PLAYBOOK_FILE.read_text(encoding="utf-8")


def write_playbook(markdown_text: str) -> None:
    ensure_data_files()
    safe_md = sanitize_public_text(markdown_text)
    if _private_brain_sync("team_playbook.md", safe_md) is None:
        PLAYBOOK_FILE.write_text(safe_md, encoding="utf-8")


def _default_brain() -> dict[str, Any]:
    return {
        "updated_at": iso_ist(),
        "central_brain": {
            "mission": "Trend-first, high-retention Hinglish/Hindi Shorts engineered for subscriber growth and monetization.",
            "monetization_guardrails": [
                "No fixed niche, pillar, category allowlist, or static topic pool: live trend signals decide every slot.",
                "Refresh live trend research before each scheduled slot; never use static/evergreen fallback as trending.",
                "Target 28-38s runtime across exactly 8 fast micro-beats and 78-112 spoken words with zero dead air.",
                "Never repeat a topic or story angle within 14 days (Unicode Hindi + English check).",
                "Require crisp 1080p Agnes hero clips or matched real visuals plus custom thumbnail; reject placeholders.",
                "Enforce 2-3 word WordBoundary synced captions in mobile safe zone and critic score >= 8/10.",
            ],
            "high_rpm_themes": [],
            "winning_genres": [],
            "probation_genres": [],
            "winning_hooks": [],
            "avoid_patterns": [],
            "best_scripts": [],
            "channel_baseline_views": 0,
        },
        "thinking_log": [
            {
                "timestamp": iso_ist(),
                "trigger": "init",
                "diagnosis": "Upgraded Brain v2 with channel auto-sync, relative winner scoring, and quota-safe LLM routing.",
                "action_taken": "3-step Hinglish editorial room, FLUX art + thumbnail pipeline, and WordBoundary sync active.",
            }
        ],
        "agent_brains": {
            "trend_researcher": {
                "focus": "Fresh live all-topic India trend discovery across Google Trends/News, YouTube Trending/Shorts and public signals",
                "guardrails": [
                    "Must pass Unicode Hindi + English non-repeat check",
                    "Must carry a real live source, evidence, URL and fresh fetched_at timestamp",
                    "Reject vague labels, unsafe/illegal signals, and unanchored topics",
                ],
                "learned_rules": [],
            },
            "script_writer": {
                "focus": "8 micro-beat Hinglish/Hindi storytelling + LLM Retention Critic (>=8/10) + custom thumbnail hook",
                "guardrails": [
                    "Hook <= 8 words in first 1.5 seconds",
                    "Conversational Hinglish/Hindi (no robotic translation or preachy filler)",
                    "Concrete visual prompts + 2-4 word thumbnail hook",
                ],
                "learned_rules": [],
            },
            "visual_producer": {
                "focus": "Agnes cinematic/illustrative hero clips (1-2 max) + sharp AI art/stock fallback + WordBoundary timing + thumbnail",
                "guardrails": [
                    "Agnes prompts stay illustrative and never fake real people's likeness or real events",
                    "Fallback cleanly to AI art/stock on Agnes timeout or error",
                    "Never pass gradient fallback as real visuals in live mode",
                ],
                "learned_rules": [],
            },
            "video_editor": {
                "focus": "True 1080x1920 30FPS Lanczos motion + top hook banner + WordBoundary pop captions + SFX",
                "guardrails": [
                    "No 540p bilinear downscale blur",
                    "Normalized -16 LUFS voice over warm BGM + hook/twist SFX",
                ],
                "learned_rules": [],
            },
            "quality_checker": {
                "focus": "Strict trend anchor, 28-38s/8-beat/78-112-word script, critic >=8, visuals, audio & safety gatekeeper",
                "guardrails": [
                    "Reject missing/stale trend anchors, fallback scripts and placeholder-heavy visuals",
                    "Require 1080x1920, audio stream, valid thumbnail, and zero boilerplate phrases",
                ],
                "learned_rules": [],
            },
            "publisher": {
                "focus": "Dual-platform delivery + custom YouTube thumbnail upload within strict 24h cap",
                "guardrails": [
                    "Check live YouTube uploads in 24h before posting",
                    "Dynamic YouTube categoryId + set custom thumbnail safely",
                ],
                "learned_rules": [],
            },
            "improvement_agent": {
                "focus": "Auto-bootstrap live channel stats + relative winner/hook learning + few-shot script memory",
                "guardrails": [
                    "Sync live uploads immediately and auto-pull channel history when performance.json is empty",
                    "Update best_scripts and winning_hooks even on early-stage channels (<70 views)",
                ],
                "learned_rules": [],
            },
        },
        "recent_decisions": [],
        "rejected_topics": [],
    }


def _merge_brain_defaults(data: dict[str, Any]) -> dict[str, Any]:
    defaults = _default_brain()
    cb_def = defaults["central_brain"]
    cb = data.setdefault("central_brain", {})
    for k, v in cb_def.items():
        if k not in cb:
            cb[k] = v
    ab_def = defaults["agent_brains"]
    ab = data.setdefault("agent_brains", {})
    for k, v in ab_def.items():
        if k not in ab:
            ab[k] = v
    data.setdefault("thinking_log", defaults["thinking_log"])
    data.setdefault("recent_decisions", [])
    data.setdefault("rejected_topics", [])
    return data


def load_brain() -> dict[str, Any]:
    ensure_data_files()
    remote = _private_brain_sync("brain.json")
    if remote:
        try:
            data = json.loads(remote)
            if isinstance(data, dict) and "agent_brains" in data:
                return _merge_brain_defaults(data)
        except Exception:
            pass
    data = read_json(BRAIN_FILE, None)
    if not isinstance(data, dict) or "agent_brains" not in data:
        data = _default_brain()
        write_json(BRAIN_FILE, data)
    return _merge_brain_defaults(data)


def save_brain(brain: dict[str, Any]) -> None:
    ensure_data_files()
    brain["updated_at"] = iso_ist()
    text = json.dumps(brain, indent=2, ensure_ascii=False)
    if _private_brain_sync("brain.json", text) is None:
        BRAIN_FILE.write_text(text, encoding="utf-8")


def get_agent_brain(agent_id: str) -> dict[str, Any]:
    brain = load_brain()
    return {
        "central": brain.get("central_brain", {}),
        "agent": brain.get("agent_brains", {}).get(agent_id, {}),
        "rejected_topics": brain.get("rejected_topics", [])[-20:],
    }


def record_brain_decision(agent_id: str, status: str, topic: str, reason: str, score: int = 0) -> None:
    brain = load_brain()
    decisions = brain.setdefault("recent_decisions", [])
    decisions.insert(
        0,
        {
            "agent": agent_id,
            "status": status,
            "topic": sanitize_public_text(topic)[:90],
            "reason": sanitize_public_text(reason)[:160],
            "score": score,
            "timestamp": iso_ist(),
        },
    )
    brain["recent_decisions"] = decisions[:30]
    if status == "rejected" and topic:
        rej = brain.setdefault("rejected_topics", [])
        clean_t = sanitize_public_text(topic)[:90]
        if clean_t not in rej:
            rej.append(clean_t)
        brain["rejected_topics"] = rej[-40:]
    save_brain(brain)


def append_brain_thought(trigger: str, diagnosis: str, action_taken: str) -> None:
    brain = load_brain()
    logs = brain.setdefault("thinking_log", [])
    logs.insert(
        0,
        {
            "timestamp": iso_ist(),
            "trigger": sanitize_public_text(trigger)[:40],
            "diagnosis": sanitize_public_text(diagnosis)[:240],
            "action_taken": sanitize_public_text(action_taken)[:200],
        },
    )
    brain["thinking_log"] = logs[:40]
    save_brain(brain)


def load_upload_counter() -> dict[str, Any]:
    ensure_data_files()
    remote = _private_brain_sync("upload_counter.json")
    if remote:
        try:
            data = json.loads(remote)
            if isinstance(data, dict) and isinstance(data.get("uploads"), list):
                return data
        except Exception:
            pass
    data = read_json(UPLOAD_COUNTER_FILE, {"uploads": []})
    if not isinstance(data, dict) or not isinstance(data.get("uploads"), list):
        data = {"uploads": []}
    return data


def save_upload_counter(data: dict[str, Any]) -> None:
    ensure_data_files()
    text = json.dumps(data, indent=2, ensure_ascii=False)
    if _private_brain_sync("upload_counter.json", text) is None:
        UPLOAD_COUNTER_FILE.write_text(text, encoding="utf-8")


def get_uploads_last_24h(hours: int = 24) -> list[dict[str, Any]]:
    data = load_upload_counter()
    cutoff = now_ist() - timedelta(hours=hours)
    active: list[dict[str, Any]] = []
    for row in data.get("uploads", []):
        ts = str(row.get("timestamp", ""))
        try:
            dt = datetime.fromisoformat(ts)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=IST)
            if dt >= cutoff:
                active.append(row)
        except Exception:
            continue
    return active


def record_upload_event(
    video_id: str,
    youtube_id: str = "",
    instagram_id: str = "",
    summary: str = "",
) -> list[dict[str, Any]]:
    data = load_upload_counter()
    cutoff_keep = now_ist() - timedelta(hours=48)
    kept: list[dict[str, Any]] = []
    for row in data.get("uploads", []):
        try:
            dt = datetime.fromisoformat(str(row.get("timestamp", "")))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=IST)
            if dt >= cutoff_keep and row.get("video_id") != video_id:
                kept.append(row)
        except Exception:
            continue
    kept.append(
        {
            "video_id": video_id,
            "timestamp": iso_ist(),
            "youtube_id": youtube_id,
            "instagram_id": instagram_id,
            "summary": sanitize_public_text(summary)[:160],
        }
    )
    data["uploads"] = kept
    save_upload_counter(data)
    return get_uploads_last_24h(24)


def load_performance() -> dict[str, Any]:
    ensure_data_files()
    remote = _private_brain_sync("performance.json")
    if remote:
        try:
            return json.loads(remote)
        except Exception:
            pass
    return read_json(PERF_FILE, {"videos": [], "weekly_summary": {}})


def save_performance(data: dict[str, Any]) -> None:
    ensure_data_files()
    text = json.dumps(data, indent=2, ensure_ascii=False)
    if _private_brain_sync("performance.json", text) is None:
        PERF_FILE.write_text(text, encoding="utf-8")


def _extract_json_block(raw: str) -> dict[str, Any]:
    raw = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, re.DOTALL)
    if fence:
        raw = fence.group(1)
    else:
        brace = re.search(r"(\{.*\})", raw, re.DOTALL)
        if brace:
            raw = brace.group(1)
    return json.loads(raw, strict=False)


def _load_llm_usage() -> dict[str, Any]:
    today = today_ist()
    data = read_json(LLM_USAGE_FILE, {}) if LLM_USAGE_FILE.exists() else {}
    if not isinstance(data, dict) or data.get("date") != today:
        data = {"date": today, "counts": {p: 0 for p in PROVIDER_DAILY_CAPS}}
    counts = data.setdefault("counts", {})
    for p in PROVIDER_DAILY_CAPS:
        counts.setdefault(p, 0)
    return data


def _bump_llm_usage(provider_name: str) -> None:
    data = _load_llm_usage()
    counts = data.setdefault("counts", {})
    counts[provider_name] = int(counts.get(provider_name, 0)) + 1
    write_json(LLM_USAGE_FILE, data)


def _provider_available(provider_name: str, prompt_chars: int = 0) -> bool:
    if time.monotonic() < _PROVIDER_COOLDOWN_UNTIL.get(provider_name, 0.0):
        return False
    usage = _load_llm_usage()
    used = int(usage.get("counts", {}).get(provider_name, 0))
    if used >= PROVIDER_DAILY_CAPS.get(provider_name, 50):
        return False
    if provider_name == "groq" and prompt_chars > 14_000:
        return False
    return True


def _pace_provider(provider_name: str) -> None:
    min_gap = PROVIDER_MIN_INTERVAL_SEC.get(provider_name, 1.0)
    last = _PROVIDER_LAST_CALL.get(provider_name, 0.0)
    elapsed = time.monotonic() - last
    if last > 0 and elapsed < min_gap:
        time.sleep(min_gap - elapsed)
    _PROVIDER_LAST_CALL[provider_name] = time.monotonic()


def _cooldown_provider(provider_name: str, status_code: int) -> None:
    if status_code in {402, 413, 429, 503}:
        _PROVIDER_COOLDOWN_UNTIL[provider_name] = time.monotonic() + (180.0 if status_code == 429 else 90.0)


_KNOWN_PROVIDERS = ("gemini", "groq", "openrouter")

_DEFAULT_ROUTING = {
    "creative": ["gemini", "groq", "openrouter"],
    "critic": ["groq", "gemini", "openrouter"],
    "research": ["gemini", "groq", "openrouter"],
    "fast": ["gemini", "groq", "openrouter"],
    "default": ["gemini", "groq", "openrouter"],
}


def _pick_provider_order(task_role: str) -> list[str]:
    try:
        routing = load_config().get("llm_routing") or {}
    except Exception:
        routing = {}
    wanted = routing.get(task_role) or routing.get("default") or _DEFAULT_ROUTING.get(task_role) or _DEFAULT_ROUTING["default"]
    order: list[str] = []
    for prov in wanted:
        prov = str(prov).strip().lower()
        if prov in _KNOWN_PROVIDERS and prov not in order:
            order.append(prov)
    for prov in _KNOWN_PROVIDERS:
        if prov not in order:
            order.append(prov)
    return order


def _model_on_cooldown(provider: str, model: str) -> bool:
    return time.monotonic() < _MODEL_COOLDOWN_UNTIL.get(f"{provider}:{model}", 0.0)


def _cooldown_model(provider: str, model: str, seconds: float) -> None:
    _MODEL_COOLDOWN_UNTIL[f"{provider}:{model}"] = time.monotonic() + seconds


def _clear_model_cooldown(provider: str, model: str) -> None:
    _MODEL_COOLDOWN_UNTIL.pop(f"{provider}:{model}", None)
    _PROVIDER_COOLDOWN_UNTIL.pop(provider, None)


def _call_groq(system_prompt: str, user_prompt: str, temp: float) -> tuple[dict[str, Any] | None, str]:
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key or "your_" in key:
        return None, ""
    models = (
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
        "llama-3.3-70b-versatile",
        "llama-3.1-8b-instant",
    )
    attempted = 0
    rate_limited = False
    for model in models:
        if _model_on_cooldown("groq", model):
            continue
        for json_mode in (True, False):
            attempted += 1
            try:
                _pace_provider("groq")
                body: dict[str, Any] = {
                    "model": model,
                    "temperature": temp,
                    "messages": [
                        {
                            "role": "system",
                            "content": system_prompt if json_mode else system_prompt + "\n\nReply with a single valid JSON object only.",
                        },
                        {"role": "user", "content": user_prompt},
                    ],
                }
                if model.startswith("openai/gpt-oss"):
                    body["max_completion_tokens"] = 3000
                    body["reasoning_effort"] = "low"
                else:
                    body["max_tokens"] = 3000
                if json_mode:
                    body["response_format"] = {"type": "json_object"}
                r = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json=body,
                    timeout=45,
                )
                if r.status_code == 200:
                    try:
                        parsed = _extract_json_block(r.json()["choices"][0]["message"]["content"] or "")
                    except Exception as exc:
                        print(f"[LLM] groq:{model} reply was not valid JSON ({type(exc).__name__})")
                        continue
                    _clear_model_cooldown("groq", model)
                    _bump_llm_usage("groq")
                    print(f"[LLM] Using groq:{model}")
                    return parsed, f"groq:{model}"
                print(f"[LLM] groq:{model} HTTP {r.status_code}: {r.text[:140]}")
                if r.status_code in {401, 403}:
                    _PROVIDER_COOLDOWN_UNTIL["groq"] = time.monotonic() + 300.0
                    return None, ""
                if r.status_code in {402, 413, 429, 500, 502, 503, 504}:
                    rate_limited = True
                    transient = r.status_code in {500, 502, 503, 504}
                    _cooldown_model("groq", model, 120.0 if r.status_code == 429 else (25.0 if transient else 60.0))
                    break  # try the next model; quotas are often per-model
                if r.status_code == 400 and json_mode:
                    continue  # retry same model without strict JSON mode
                break
            except Exception as exc:
                print(f"[LLM] groq:{model} error: {exc}")
                _cooldown_model("groq", model, 45.0)
                break
    if attempted and rate_limited:
        _PROVIDER_COOLDOWN_UNTIL["groq"] = time.monotonic() + 60.0
    return None, ""


def _call_openrouter(system_prompt: str, user_prompt: str, temp: float) -> tuple[dict[str, Any] | None, str]:
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key or "your_" in key:
        return None, ""
    try:
        model = str((load_config().get("openrouter_model") or "openrouter/free")).strip()
    except Exception:
        model = "openrouter/free"
    try:
        _pace_provider("openrouter")
        r = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}", "X-Title": "AI Shorts Office"},
            json={
                "model": model,
                "temperature": temp,
                "max_tokens": 2200,
                "messages": [
                    {"role": "system", "content": system_prompt + "\n\nReply with a single valid JSON object only."},
                    {"role": "user", "content": user_prompt},
                ],
            },
            timeout=60,
        )
        if r.status_code == 200:
            text = r.json()["choices"][0]["message"]["content"]
            parsed = _extract_json_block(text)
            _bump_llm_usage("openrouter")
            print(f"[LLM] Using openrouter:{model}")
            return parsed, f"openrouter:{model}"
        _cooldown_provider("openrouter", r.status_code)
        print(f"[LLM] openrouter:{model} HTTP {r.status_code}: {r.text[:140]}")
    except Exception as exc:
        print(f"[LLM] openrouter error: {exc}")
    return None, ""


def _call_gemini(system_prompt: str, user_prompt: str, temp: float, fast_only: bool = False) -> tuple[dict[str, Any] | None, str]:
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key or "your_" in key:
        return None, ""
    # Prefer the flash-lite model that has been reliably available; keep the rest as fallbacks.
    models = ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.8-flash")
    _ = fast_only
    attempted = 0
    rate_limited = False
    for model in models:
        if _model_on_cooldown("gemini", model):
            continue
        attempted += 1
        try:
            _pace_provider("gemini")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            r = requests.post(
                url,
                headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                json={
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"parts": [{"text": user_prompt}]}],
                    "generationConfig": {
                        "responseMimeType": "application/json",
                        "temperature": temp,
                        "maxOutputTokens": 4096,
                    },
                },
                timeout=35,
            )
            if r.status_code == 200:
                try:
                    text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    parsed = _extract_json_block(text)
                except Exception as exc:
                    print(f"[LLM] gemini:{model} reply parse error: {type(exc).__name__}")
                    _cooldown_model("gemini", model, 30.0)
                    continue
                _clear_model_cooldown("gemini", model)
                _bump_llm_usage("gemini")
                print(f"[LLM] Using gemini:{model}")
                return parsed, f"gemini:{model}"
            print(f"[LLM] gemini:{model} HTTP {r.status_code}: {r.text[:140]}")
            if r.status_code in {401, 403}:
                _PROVIDER_COOLDOWN_UNTIL["gemini"] = time.monotonic() + 300.0
                return None, ""
            if r.status_code in {402, 413, 429, 500, 502, 503, 504}:
                rate_limited = True
                transient = r.status_code in {500, 502, 503, 504}
                _cooldown_model("gemini", model, 120.0 if r.status_code == 429 else (25.0 if transient else 60.0))
            elif r.status_code == 404:
                _cooldown_model("gemini", model, 600.0)
            # Always try the remaining models; cooldowns are per-model until one succeeds.
        except Exception as exc:
            msg = str(exc)
            # Never include request URLs/headers; only the exception class + short reason.
            safe_msg = msg.split("?")[0][:120]
            print(f"[LLM] gemini:{model} error: {type(exc).__name__}: {safe_msg}")
            _cooldown_model("gemini", model, 20.0)
    if attempted and rate_limited:
        _PROVIDER_COOLDOWN_UNTIL["gemini"] = time.monotonic() + 25.0
    return None, ""


def call_free_llm(
    system_prompt: str,
    user_prompt: str,
    task_role: str = "creative",
    temperature: float | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """Quota-safe multi-provider LLM router (Gemini / Groq / OpenRouter), order set per agent in config.yaml."""
    temp = temperature if temperature is not None else (0.78 if task_role == "creative" else 0.42)
    total_chars = len(system_prompt) + len(user_prompt)

    for prov in _pick_provider_order(task_role):
        if not _provider_available(prov, total_chars):
            continue
        if prov == "groq":
            parsed, name = _call_groq(system_prompt, user_prompt, temp)
        elif prov == "openrouter":
            parsed, name = _call_openrouter(system_prompt, user_prompt, temp)
        else:
            parsed, name = _call_gemini(system_prompt, user_prompt, temp, fast_only=(task_role == "fast"))
        if isinstance(parsed, dict):
            return parsed, name

    print("[LLM] All providers unavailable/capped -> falling back to offline-fallback")
    return None, "offline-fallback"
            
