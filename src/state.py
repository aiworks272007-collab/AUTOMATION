"""Shared state, message board, playbook, IST clock, brain memory, and quota-safe free LLM router."""

from __future__ import annotations

import base64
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

load_dotenv(ROOT_DIR / ".env")
try:
    IST = ZoneInfo("Asia/Kolkata")
except Exception:
    IST = timezone(timedelta(hours=5, minutes=30), name="IST")

AGENT_DIRECTORY = [
    ("manager", "Manager Agent", "Boss of the office"),
    ("trend_researcher", "Employee 1: Trend Researcher", "Finds focused India viral topics & angles"),
    ("script_writer", "Employee 2: Script Writer", "3-agent Hinglish hook & micro-beat room"),
    ("visual_producer", "Employee 3: Visual & Voice Producer", "FLUX art, thumbnails & WordBoundary TTS"),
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
            "- **Hook:** Start in the first 1.5 seconds with a concrete pattern-interrupt question or twist (under 8 words).\n"
            "- **Structure:** 8 micro-beats (~28-36s total) -> Hook, Stakes, Escalation, Twist Payoff, Loop CTA.\n"
            "- **Visuals:** Sharp 1080x1920 AI art / matched clips with zero 540p blur.\n"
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


def load_config() -> dict[str, Any]:
    ensure_data_files()
    cfg = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    if os.getenv("OFFICE_NICHE", "").strip():
        cfg["niche"] = os.environ["OFFICE_NICHE"].strip()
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
            "mission": "Focused, high-retention Hinglish/Hindi Shorts engineered for subscriber growth and monetization.",
            "monetization_guardrails": [
                "Keep channel focused on cohesive AI/Future Tech & Mind-Blowing Real Facts pillars.",
                "Target 26-38s runtime across 8 fast micro-beats with zero dead air.",
                "Never repeat a topic or story angle within 14 days (Unicode Hindi + English check).",
                "Require real crisp 1080p AI art or matched vertical clips—reject fallback boilerplate in live mode.",
                "Enforce 2-3 word WordBoundary synced captions in mobile safe zone + custom thumbnail.",
            ],
            "high_rpm_themes": [
                "Everyday AI Life Hacks & Tools",
                "Mind-Blowing Future Tech Scenarios",
                "Hidden Tech & Science Truths",
                "Smart Tech & Digital Psychology",
            ],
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
                "focus": "India viral trends + visualizable story-worthy topics within focused channel niche",
                "guardrails": [
                    "Must pass Unicode Hindi + English non-repeat check",
                    "Must have clear stakes, conflict, or concrete curiosity gap",
                    "Reject vague abstract concepts without visual payoff",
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
                "focus": "Sharp FLUX AI art / matched stock video + WordBoundary timing + Pillow custom thumbnail",
                "guardrails": [
                    "Consistent style seed across all 8 scenes",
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
                "focus": "Strict monetization, originality, visual sharpness & script critic gatekeeper",
                "guardrails": [
                    "Reject offline topic-template fallback in live mode",
                    "Require >= 6 scenes, valid thumbnail, and zero boilerplate phrases",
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
            """Shared state, message board, playbook, IST clock, brain memory, and quota-safe free LLM router."""

from __future__ import annotations

import base64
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

load_dotenv(ROOT_DIR / ".env")
try:
    IST = ZoneInfo("Asia/Kolkata")
except Exception:
    IST = timezone(timedelta(hours=5, minutes=30), name="IST")

AGENT_DIRECTORY = [
    ("manager", "Manager Agent", "Boss of the office"),
    ("trend_researcher", "Employee 1: Trend Researcher", "Finds focused India viral topics & angles"),
    ("script_writer", "Employee 2: Script Writer", "3-agent Hinglish hook & micro-beat room"),
    ("visual_producer", "Employee 3: Visual & Voice Producer", "FLUX art, thumbnails & WordBoundary TTS"),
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
            "- **Hook:** Start in the first 1.5 seconds with a concrete pattern-interrupt question or twist (under 8 words).\n"
            "- **Structure:** 8 micro-beats (~28-36s total) -> Hook, Stakes, Escalation, Twist Payoff, Loop CTA.\n"
            "- **Visuals:** Sharp 1080x1920 AI art / matched clips with zero 540p blur.\n"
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


def load_config() -> dict[str, Any]:
    ensure_data_files()
    cfg = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    if os.getenv("OFFICE_NICHE", "").strip():
        cfg["niche"] = os.environ["OFFICE_NICHE"].strip()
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
            "mission": "Focused, high-retention Hinglish/Hindi Shorts engineered for subscriber growth and monetization.",
            "monetization_guardrails": [
                "Keep channel focused on cohesive AI/Future Tech & Mind-Blowing Real Facts pillars.",
                "Target 26-38s runtime across 8 fast micro-beats with zero dead air.",
                "Never repeat a topic or story angle within 14 days (Unicode Hindi + English check).",
                "Require real crisp 1080p AI art or matched vertical clips—reject fallback boilerplate in live mode.",
                "Enforce 2-3 word WordBoundary synced captions in mobile safe zone + custom thumbnail.",
            ],
            "high_rpm_themes": [
                "Everyday AI Life Hacks & Tools",
                "Mind-Blowing Future Tech Scenarios",
                "Hidden Tech & Science Truths",
                "Smart Tech & Digital Psychology",
            ],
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
                "focus": "India viral trends + visualizable story-worthy topics within focused channel niche",
                "guardrails": [
                    "Must pass Unicode Hindi + English non-repeat check",
                    "Must have clear stakes, conflict, or concrete curiosity gap",
                    "Reject vague abstract concepts without visual payoff",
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
                "focus": "Sharp FLUX AI art / matched stock video + WordBoundary timing + Pillow custom thumbnail",
                "guardrails": [
                    "Consistent style seed across all 8 scenes",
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
                "focus": "Strict monetization, originality, visual sharpness & script critic gatekeeper",
                "guardrails": [
                    "Reject offline topic-template fallback in live mode",
                    "Require >= 6 scenes, valid thumbnail, and zero boilerplate phrases",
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
            
