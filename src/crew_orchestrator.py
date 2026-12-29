"""Lightweight CrewAI-style Orchestrator: Agent roles, guarded Tasks, self-correction retries & Brain Memory."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Callable

from .state import call_free_llm, record_brain_decision

GuardrailFn = Callable[[dict[str, Any]], tuple[bool, str]]


@dataclass
class CrewAgent:
    """Role-playing AI agent definition modeled after CrewAI Agent semantics."""

    agent_id: str
    role: str
    goal: str
    backstory: str


@dataclass
class CrewTask:
    """Guarded agent task with automatic validation and retry critique."""

    description: str
    expected_output: str
    agent: CrewAgent
    guardrail_fn: GuardrailFn | None = None
    max_retries: int = 1
    system_prompt: str = ""
    user_payload: str = ""
    task_role: str = "creative"
    temperature: float | None = None
    context: dict[str, Any] = field(default_factory=dict)


class CrewRunner:
    """Executes sequential guarded tasks over the quota-safe multi-provider LLM router."""

    def __init__(self, agents: list[CrewAgent], tasks: list[CrewTask]) -> None:
        self.agents = agents
        self.tasks = tasks

    def run_task(self, task: CrewTask) -> tuple[dict[str, Any] | None, str, list[str]]:
        feedback_history: list[str] = []
        base_sys = (
            f"Role: {task.agent.role}\n"
            f"Goal: {task.agent.goal}\n"
            f"Backstory: {task.agent.backstory}\n"
            f"Expected Output: {task.expected_output}\n"
            f"{task.system_prompt}"
        ).strip()

        for attempt in range(1, task.max_retries + 2):
            critique = ""
            if feedback_history:
                critique = (
                    "\n\nPREVIOUS ATTEMPT FAILED GUARDRAIL VALIDATION. FIX ALL ISSUES BELOW:\n- "
                    + "\n- ".join(feedback_history[-2:])
                )
            prompt = f"{task.description}\n\n{task.user_payload}{critique}".strip()
            parsed, provider = call_free_llm(
                base_sys,
                prompt,
                task_role=task.task_role,
                temperature=task.temperature,
            )
            if not isinstance(parsed, dict):
                note = f"Attempt {attempt}: Response was not valid JSON ({provider})."
                feedback_history.append(note)
                print(f"[Crew] {task.agent.agent_id} {note}")
                if provider == "offline-fallback":
                    break
                continue

            if task.guardrail_fn is None:
                return parsed, provider, feedback_history

            ok, reason = task.guardrail_fn(parsed)
            if ok:
                return parsed, provider, feedback_history
            safe_reason = str(reason or "guardrail rejected output")[:280]
            feedback_history.append(f"Attempt {attempt} guardrail critique: {safe_reason}")
            print(
                f"[Crew] {task.agent.agent_id} attempt {attempt}/{task.max_retries + 1} "
                f"({provider}) rejected: {safe_reason}"
            )
            record_brain_decision(task.agent.agent_id, "retry", task.description[:60], safe_reason, score=40)

        print(f"[Crew] {task.agent.agent_id} exhausted retries; last issue: {feedback_history[-1][:280] if feedback_history else 'unknown'}")
        return None, "offline-fallback", feedback_history

    def kickoff(self) -> list[dict[str, Any]]:
        """Run all crew tasks sequentially, forwarding prior outputs into downstream task payloads."""
        results: list[dict[str, Any]] = []
        prior_summary: dict[str, Any] = {}
        for task in self.tasks:
            if prior_summary and "PREVIOUS_CREW_OUTPUT" not in task.user_payload:
                task.user_payload = (
                    f"{task.user_payload}\nPREVIOUS_CREW_OUTPUT={json.dumps(prior_summary, ensure_ascii=False)[:1800]}"
                )
            out, provider, notes = self.run_task(task)
            if out:
                prior_summary[task.agent.agent_id] = out
            results.append({"agent": task.agent.agent_id, "provider": provider, "output": out, "notes": notes})
        return results


def sdk_bridge_available() -> bool:
    """Report whether optional heavy upstream CrewAI SDK is installed & explicitly enabled."""
    if os.getenv("USE_CREWAI_SDK", "").strip().lower() not in {"1", "true", "yes"}:
        return False
    try:
        import crewai  # type: ignore  # noqa: F401
        return True
    except Exception:
        return False
