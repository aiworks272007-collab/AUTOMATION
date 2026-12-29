"""Pure helpers for schedule/summary accounting across fresh CI runners."""

from __future__ import annotations

from typing import Any


def slot_was_rendered(slot: dict[str, Any]) -> bool:
    """True once a slot was rendered, even if transient data/work artifacts expired."""
    qa_or_published = bool(slot.get("qa_passed") or slot.get("published"))
    if isinstance(slot.get("rendered"), bool):
        return bool(slot["rendered"]) or qa_or_published
    if qa_or_published:
        return True
    return bool(str(slot.get("video_file", "")).strip())


def count_rendered_slots(slots: list[dict[str, Any]] | None) -> int:
    return sum(1 for s in (slots or []) if isinstance(s, dict) and slot_was_rendered(s))


def count_scripted_slots(slots: list[dict[str, Any]] | None) -> int:
    count = 0
    for s in slots or []:
        if not isinstance(s, dict):
            continue
        if s.get("title") or s.get("qa_passed") or s.get("video_file") or s.get("rendered") or s.get("script_data"):
            count += 1
    return count


def slot_was_attempted(slot: dict[str, Any]) -> bool:
    """True once a slot consumed production/research budget (even if it failed)."""
    if not isinstance(slot, dict):
        return False
    if slot.get("production_attempted") or slot.get("title") or slot_was_rendered(slot):
        return True
    stage = str(slot.get("stage", "")).strip().lower()
    return bool(stage) and stage not in {"awaiting_live_trend_research"}


def count_attempted_slots(slots: list[dict[str, Any]] | None) -> int:
    return sum(1 for s in (slots or []) if isinstance(s, dict) and slot_was_attempted(s))
