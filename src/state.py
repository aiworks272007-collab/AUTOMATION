"""Shared state, message board, playbook, IST clock, and free LLM helper."""

from __future__ import annotations

import base64
import json
import os
import re
from datetime import datetime, timedelta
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

STATE_FILE = DATA_DIR / "state.json"
BOARD_FILE = DATA_DIR / "board.json"
SCHEDULE_FILE = DATA_DIR / "schedule.json"
PERF_FILE = DATA_DIR / "performance.json"
PLAYBOOK_FILE = DATA_DIR / "team_playbook.md"
BRAIN_FILE = DATA_DIR / "brain.json"
UPLOAD_COUNTER_FILE = DATA_DIR / "upload_counter.json"

load_dotenv(ROOT_DIR / ".env")
IST = ZoneInfo("Asia/Kolkata")

AGENT_DIRECTORY = [
    ("manager", "Manager Agent", "Boss of the office"),
    ("trend_researcher", "Employee 1: Trend Researcher", "Finds viral formats & topics"),
    ("script_writer", "Employee 2: Script Writer", "Writes 30-45s hook-first scripts"),
    ("visual_producer", "Employee 3: Visual & Voice Producer", "Voiceover & stock/AI visuals"),
    ("video_editor", "Employee 4: Video Editor", "FFmpeg 1080x1920 Ken Burns & captions"),
    ("quality_checker", "Employee 5: Quality Checker", "Safety, claims & spec gatekeeper"),
    ("publisher", "Employee 6: Publisher", "YouTube Shorts & Instagram Reels"),
    ("improvement_agent", "Employee 7: Improvement Agent", "Analytics & playbook coach"),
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
            "- **Hook:** Start in the first 3 seconds with a curiosity question or shocking number (under 10 words).\n"
            "- **Length:** Aim for 30 to 42 seconds spoken at natural energy.\n"
            "- **Visuals:** Cut every 3 to 5 seconds with smooth zoom motion.\n"
            "- **Captions:** Bold high-contrast yellow/white captions centered in mobile safe zone.\n"
            "- **Avoid:** Medical/financial promises, copyrighted clips, slow intros.\n\n"
            "## Changelog\n"
            f"- {today_ist()}: Initialized default playbook.\n",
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
    # Keep last 14 days / max 150 messages so public repo stays fast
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
            "mission": "High-retention, advertiser-safe Shorts & Reels engineered for daily monetization growth.",
            "monetization_guardrails": [
                "Target 28-42s runtime for high completion + replay rate.",
                "Never repeat a topic or story angle within 14 days.",
                "Require real moving stock video or AI scene art—reject purple/blank fallback frames.",
                "Enforce clean mobile-safe captions with whole words only (never clipped mid-word).",
                "Respect exact daily YouTube & Instagram quota caps with zero duplicate runs.",
            ],
            "high_rpm_themes": [
                "AI & Future Tech",
                "Smart Psychology & Mindset",
                "Business & Underdog Strategy",
                "Space & Science Discoveries",
                "Untold History Mysteries",
            ],
            "winning_genres": [],
            "probation_genres": [],
        },
        "thinking_log": [
            {
                "timestamp": iso_ist(),
                "trigger": "init",
                "diagnosis": "Initialized multi-agent Office Brain with 24/7 rolling 4-post tracking and live YT analytics.",
                "action_taken": "Deep research + 3-agent Crew pipeline active.",
            }
        ],
        "agent_brains": {
            "trend_researcher": {
                "focus": "Virality + RPM filter (approve/reject topics before production)",
                "guardrails": ["Must pass non-repeat check", "Must carry curiosity gap or high-save takeaway", "Mix genres across all 4 daily slots"],
                "learned_rules": [],
            },
            "script_writer": {
                "focus": "First-2-second retention hook + unique story per slot + save/comment CTA",
                "guardrails": ["Hook <= 10 words", "Unique character/angle per slot", "Whole-word 3-5 word captions only"],
                "learned_rules": [],
            },
            "visual_producer": {
                "focus": "Visual diversity & expressive voice cadence",
                "guardrails": ["Prefer real vertical stock clips or generated scene frames", "Never ship pure procedural circles alone"],
                "learned_rules": [],
            },
            "video_editor": {
                "focus": "Dynamic 3-4s pacing + clean readable subtitles above platform UI",
                "guardrails": ["Captions in safe zone (y <= HEIGHT - 720)", "Normalized -16 LUFS voice over 0.08 BGM"],
                "learned_rules": [],
            },
            "quality_checker": {
                "focus": "Strict monetization, copyright, safety & visual gatekeeper",
                "guardrails": ["Reject placeholder visuals", "Reject truncated captions or risky claims", "Require 25s+ unless short punchy format"],
                "learned_rules": [],
            },
            "publisher": {
                "focus": "Dual-platform delivery (YouTube Shorts + Instagram Reels) within strict daily cap",
                "guardrails": ["Check live YouTube uploads today before posting", "Track YT and IG status independently per slot"],
                "learned_rules": [],
            },
            "improvement_agent": {
                "focus": "Daily performance loop updating central & agent brains from real views/likes",
                "guardrails": ["Never weaken QA safety", "Log rejected & top-performing patterns into brain.json"],
                "learned_rules": [],
            },
        },
        "recent_decisions": [],
        "rejected_topics": [],
    }


def load_brain() -> dict[str, Any]:
    ensure_data_files()
    remote = _private_brain_sync("brain.json")
    if remote:
        try:
            data = json.loads(remote)
            if isinstance(data, dict) and "agent_brains" in data:
                return data
        except Exception:
            pass
    data = read_json(BRAIN_FILE, None)
    if not isinstance(data, dict) or "agent_brains" not in data:
        data = _default_brain()
        write_json(BRAIN_FILE, data)
    return data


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
    return json.loads(raw)


def call_free_llm(system_prompt: str, user_prompt: str) -> tuple[dict[str, Any] | None, str]:
    """Call ChatGPT (if OPENAI_API_KEY set) or free LLMs (Groq -> GitHub Models -> Gemini)."""
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    if openai_key and "your_" not in openai_key:
        for model in ("gpt-4o-mini", "gpt-4.1-mini"):
            try:
                r = requests.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {openai_key}"},
                    json={
                        "model": model,
                        "temperature": 0.75,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    },
                    timeout=35,
                )
                if r.status_code == 200:
                    print(f"[LLM] Using openai:{model}")
                    return _extract_json_block(r.json()["choices"][0]["message"]["content"]), f"openai:{model}"
                print(f"[LLM] openai:{model} HTTP {r.status_code}: {r.text[:140]}")
            except Exception as exc:
                print(f"[LLM] openai:{model} error: {exc}")
                continue

    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if groq_key and "your_" not in groq_key:
        for model in ("llama-3.3-70b-versatile", "llama-3.1-8b-instant"):
            try:
                r = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {groq_key}"},
                    json={
                        "model": model,
                        "temperature": 0.6,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    },
                    timeout=35,
                )
                if r.status_code == 200:
                    print(f"[LLM] Using groq:{model}")
                    return _extract_json_block(r.json()["choices"][0]["message"]["content"]), f"groq:{model}"
                print(f"[LLM] groq:{model} HTTP {r.status_code}: {r.text[:140]}")
            except Exception as exc:
                print(f"[LLM] groq:{model} error: {exc}")
                continue

    gh_token = os.getenv("GITHUB_TOKEN", "").strip()
    if gh_token:
        for model in ("gpt-4o-mini", "Meta-Llama-3.3-70B-Instruct"):
            try:
                r = requests.post(
                    "https://models.inference.ai.azure.com/chat/completions",
                    headers={"Authorization": f"Bearer {gh_token}"},
                    json={
                        "model": model,
                        "temperature": 0.6,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    },
                    timeout=35,
                )
                if r.status_code == 200:
                    print(f"[LLM] Using github:{model}")
                    return _extract_json_block(r.json()["choices"][0]["message"]["content"]), f"github:{model}"
                print(f"[LLM] github:{model} HTTP {r.status_code}: {r.text[:120]}")
            except Exception as exc:
                print(f"[LLM] github:{model} error: {exc}")
                continue

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_key and "your_" not in gemini_key:
        for model in ("gemini-2.5-flash-lite", "gemini-2.0-flash-lite", "gemini-2.5-flash"):
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
                r = requests.post(
                    url,
                    json={
                        "systemInstruction": {"parts": [{"text": system_prompt}]},
                        "contents": [{"parts": [{"text": user_prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.6},
                    },
                    timeout=35,
                )
                if r.status_code == 200:
                    text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    print(f"[LLM] Using gemini:{model}")
                    return _extract_json_block(text), f"gemini:{model}"
                print(f"[LLM] gemini:{model} HTTP {r.status_code}: {r.text[:140]}")
            except Exception as exc:
                print(f"[LLM] gemini:{model} error: {exc}")
                continue

    print("[LLM] All providers unavailable/failed -> falling back to offline-fallback")
    return None, "offline-fallback"
