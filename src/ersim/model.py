from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

VITAL_FIELDS = ("sbp", "hr", "rr", "spo2", "temp", "pain")
COMMON_TASKS = ("triage", "exam", "retriage")


@dataclass(frozen=True)
class TaskType:
    name: str
    doctors: int
    nurses: int
    expected: float


@dataclass(frozen=True)
class Shift:
    start: float
    end: float

    def covers(self, t: float) -> bool:
        return self.start <= t < self.end


@dataclass(frozen=True)
class StaffMember:
    id: str
    role: str
    shifts: tuple[Shift, ...]

    def on_duty(self, t: float) -> bool:
        return any(s.covers(t) for s in self.shifts)


@dataclass(frozen=True)
class Vitals:
    avpu: str
    sbp: float
    hr: float
    rr: float
    spo2: float
    temp: float
    pain: float


@dataclass(frozen=True)
class Stage:
    acuity: int
    vitals: Vitals


@dataclass(frozen=True)
class Edge:
    pred: str
    lag: float = 0.0


@dataclass(frozen=True)
class PathTask:
    tid: str
    task_type: str
    duration: float
    preds: tuple[Edge, ...] = ()


@dataclass(frozen=True)
class Deadline:
    anchor: str
    minutes: float


@dataclass(frozen=True)
class PatientRecord:
    pid: int
    arrival: float
    chief_complaint: str
    age: int
    disease: str
    variant: str
    stages: tuple[Stage, ...]
    deterioration_at: tuple[float, ...]
    exam_duration: float
    path: tuple[PathTask, ...]
    stabilization: str | None = None
    deadline: Deadline | None = None
    offset: Mapping[str, float] = field(default_factory=dict)
    bias: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class HarmSegment:
    grace: float
    slope: float


@dataclass(frozen=True)
class HarmWindow:
    milestone: str
    minutes: float
    lump: float


@dataclass(frozen=True)
class HarmCurve:
    milestones: tuple[str, ...]
    segments: tuple[HarmSegment, ...]
    stage_multipliers: tuple[float, ...]
    window: HarmWindow | None = None


@dataclass(frozen=True)
class PatientHarm:
    curve: HarmCurve
    grace_multiplier: float = 1.0


@dataclass(frozen=True)
class Instance:
    catalog: Mapping[str, TaskType]
    staff: tuple[StaffMember, ...]
    patients: tuple[PatientRecord, ...]
    seed: int = 0
    obs_noise: Mapping[str, float] = field(default_factory=dict)
    duration_sigma: float = 0.0
    harm: Mapping[int, PatientHarm] = field(default_factory=dict)


@dataclass(frozen=True)
class Observation:
    chief_complaint: str
    age: int
    pain_score: int
    avpu: str
    sbp: int
    hr: int
    rr: int
    spo2: int
    temp: float
