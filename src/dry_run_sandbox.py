"""Stdlib-only snapshot helper for non-mutating dry-run office state.

The real office persists schedule/brain/board/performance state under ``data/``.
Dry-runs snapshot those files into an untracked sandbox and redirect writes there,
so local or CI dry-runs never alter committed repository state.
"""

from __future__ import annotations

import shutil
from pathlib import Path

DRY_RUN_STATE_FILES: tuple[str, ...] = (
    "state.json",
    "board.json",
    "schedule.json",
    "performance.json",
    "team_playbook.md",
    "brain.json",
    "upload_counter.json",
    "llm_usage.json",
    "trend_brief.json",
)


def prepare_dry_run_sandbox(
    data_dir: Path,
    runs_dir: Path,
    sandbox_dir: Path,
) -> dict[str, Path]:
    """Create a fresh sandbox with copies of persisted state and recent run logs."""
    data_dir = Path(data_dir)
    runs_dir = Path(runs_dir)
    sandbox_dir = Path(sandbox_dir)
    if sandbox_dir.exists():
        shutil.rmtree(sandbox_dir)
    sandbox_dir.mkdir(parents=True, exist_ok=True)
    sandbox_runs = sandbox_dir / "runs"
    sandbox_runs.mkdir(parents=True, exist_ok=True)

    for fname in DRY_RUN_STATE_FILES:
        src = data_dir / fname
        if src.exists():
            shutil.copy2(src, sandbox_dir / fname)
    if runs_dir.exists():
        for src in runs_dir.glob("*.json"):
            if src.name.startswith("20") or src.name == "index.json":
                shutil.copy2(src, sandbox_runs / src.name)

    return {
        "sandbox": sandbox_dir,
        "STATE_FILE": sandbox_dir / "state.json",
        "BOARD_FILE": sandbox_dir / "board.json",
        "SCHEDULE_FILE": sandbox_dir / "schedule.json",
        "PERF_FILE": sandbox_dir / "performance.json",
        "PLAYBOOK_FILE": sandbox_dir / "team_playbook.md",
        "BRAIN_FILE": sandbox_dir / "brain.json",
        "UPLOAD_COUNTER_FILE": sandbox_dir / "upload_counter.json",
        "LLM_USAGE_FILE": sandbox_dir / "llm_usage.json",
        "TREND_BRIEF_FILE": sandbox_dir / "trend_brief.json",
        "RUNS_DIR": sandbox_runs,
    }
