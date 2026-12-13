"""Data types of the planning model. Times are absolute simulation minutes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ...model import Edge

if TYPE_CHECKING:
    from .capacity import Capacity

# (pid, tid) identifies one task of one patient.
TaskKey = tuple[int, str]

# Planned start time of each task.
Schedule = dict[TaskKey, float]


@dataclass
class PlanTask:
    pid: int
    tid: str  # "triage", "exam", "retriage" (only while running), or a path task ID
    doctors: int
    nurses: int
    duration: float
    preds: tuple[Edge, ...] = ()  # unfinished predecessors of the same patient
    release: float = 0.0  # arrival, or the end of a lag after a finished predecessor
    fixed_start: float | None = None  # set for a running task

    @property
    def key(self) -> TaskKey:
        return (self.pid, self.tid)

    @property
    def is_fixed(self) -> bool:
        return self.fixed_start is not None


@dataclass
class PlanPatient:
    pid: int
    arrival: float
    acuity: int
    tasks: dict[str, PlanTask] = field(default_factory=dict)  # finished tasks are left out
    path_size: int = 0  # number of path tasks, finished ones included
    deadline_at: float | None = None
    # Omniscient mode only.
    stabilization: str | None = None
    deteriorations: tuple[tuple[float, int], ...] = ()  # (time, new acuity) still to come


@dataclass
class PlanModel:
    now: float
    patients: dict[int, PlanPatient]
    capacity: Capacity  # staff held by running tasks are already taken out

    def task(self, key: TaskKey) -> PlanTask:
        pid, tid = key
        return self.patients[pid].tasks[tid]

    def open_tasks(self) -> list[PlanTask]:
        """Tasks that still need a start time."""
        return [t for p in self.patients.values() for t in p.tasks.values() if not t.is_fixed]
