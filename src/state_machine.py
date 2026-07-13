"""Core State Machine for phase lifecycle management."""

from enum import Enum
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, field


class PhaseStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


VALID_TRANSITIONS = {
    PhaseStatus.PENDING: [PhaseStatus.IN_PROGRESS],
    PhaseStatus.IN_PROGRESS: [PhaseStatus.COMPLETED, PhaseStatus.FAILED],
    PhaseStatus.COMPLETED: [],
    PhaseStatus.FAILED: [PhaseStatus.IN_PROGRESS],
}


@dataclass
class Phase:
    id: str
    name: str
    depends_on: list[str] = field(default_factory=list)
    status: PhaseStatus = PhaseStatus.PENDING
    parallel: bool = False
    attempt_count: int = 0
    file_scope: list[str] = field(default_factory=list)


class StateMachine:
    """In-memory state machine for tracking phase lifecycle."""

    def __init__(self) -> None:
        self._phases: dict[str, Phase] = {}
        self._start_commit: dict[str, Optional[str]] = {}
        self._backups: dict[str, str] = {}

    def register_phase(self, phase: Phase) -> None:
        self._phases[phase.id] = phase

    def get_phase(self, phase_id: str) -> Optional[Phase]:
        return self._phases.get(phase_id)

    def get_all_phases(self) -> list[Phase]:
        return list(self._phases.values())

    def get_available_phases(self) -> list[Phase]:
        available = []
        for phase in self._phases.values():
            if phase.status != PhaseStatus.PENDING:
                continue
            deps_met = all(
                self._phases[d].status == PhaseStatus.COMPLETED
                for d in phase.depends_on
                if d in self._phases
            )
            if deps_met:
                available.append(phase)
        return available

    def can_transition(self, phase_id: str, target: PhaseStatus) -> bool:
        phase = self._phases.get(phase_id)
        if not phase:
            return False
        return target in VALID_TRANSITIONS.get(phase.status, [])

    def transition(self, phase_id: str, target: PhaseStatus) -> Phase:
        phase = self._phases.get(phase_id)
        if not phase:
            raise ValueError(f"Phase '{phase_id}' not found")
        if not self.can_transition(phase_id, target):
            raise ValueError(
                f"Invalid transition: {phase.status.value} -> {target.value}"
            )
        phase.status = target
        if target == PhaseStatus.IN_PROGRESS:
            phase.attempt_count += 1
        return phase

    def set_start_commit(self, phase_id: str, commit_hash: str) -> None:
        self._start_commit[phase_id] = commit_hash

    def get_start_commit(self, phase_id: str) -> Optional[str]:
        return self._start_commit.get(phase_id)

    def get_in_progress_parallel_phases(self) -> list[Phase]:
        return [
            p for p in self._phases.values()
            if p.status == PhaseStatus.IN_PROGRESS and p.parallel
        ]

    def check_loop_limit(self, phase_id: str, max_attempts: int = 3) -> bool:
        phase = self._phases.get(phase_id)
        if not phase:
            return False
        return phase.attempt_count >= max_attempts

    def backup_file(self, file_path: str | Path, content: str) -> None:
        self._backups[str(file_path)] = content

    def get_backup(self, file_path: str | Path) -> str | None:
        return self._backups.get(str(file_path))

    def restore_backup(self, file_path: str | Path) -> str | None:
        return self._backups.pop(str(file_path), None)

    def clear_backups(self) -> None:
        self._backups.clear()
