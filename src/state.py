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
    """Call free LLMs (Groq -> GitHub Models -> Gemini) returning (json_dict, provider_name)."""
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
                    return _extract_json_block(r.json()["choices"][0]["message"]["content"]), f"groq:{model}"
            except Exception:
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
                    return _extract_json_block(r.json()["choices"][0]["message"]["content"]), f"github:{model}"
            except Exception:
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
                    return _extract_json_block(text), f"gemini:{model}"
            except Exception:
                continue

    return None, "offline-fallback"
