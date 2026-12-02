from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .model import Edge, Observation


class PatientStatus(str, Enum):
    WAITING_TRIAGE = "waiting_triage"
    WAITING_EXAM = "waiting_exam"
    IN_TREATMENT = "in_treatment"
    DISCHARGED = "discharged"


@dataclass(frozen=True)
class TaskView:
    pid: int
    tid: str
    task_type: str
    doctors: int
    nurses: int
    expected: float


@dataclass(frozen=True)
class RunningTaskView:
    pid: int
    tid: str
    task_type: str
    start: float
    elapsed: float
    staff_ids: tuple[str, ...]


@dataclass(frozen=True)
class PathTaskView:
    tid: str
    task_type: str
    expected: float
    preds: tuple[Edge, ...]
    state: str


@dataclass(frozen=True)
class PatientView:
    pid: int
    arrival: float
    status: PatientStatus
    acuity: int | None
    observation: Observation | None
    observed_at: float | None
    current_task: RunningTaskView | None
    retriage_due_at: float | None
    path: tuple[PathTaskView, ...]
    deadline_at: float | None


@dataclass(frozen=True)
class FutureArrival:
    pid: int
    arrival: float
    observation: Observation
    path: tuple[PathTaskView, ...]
