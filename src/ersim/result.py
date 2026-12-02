from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .model import StaffMember
from .notices import Notice


@dataclass(frozen=True)
class TaskLogEntry:
    pid: int
    tid: str
    task_type: str
    start: float
    end: float
    staff_ids: tuple[str, ...]


@dataclass
class PatientHistory:
    arrival: float
    triaged_at: float | None = None
    first_doctor_at: float | None = None
    stabilized_at: float | None = None
    discharged_at: float | None = None
    deadline_at: float | None = None
    acuity_history: list[tuple[float, int, int | None]] = field(default_factory=list)

    def record(self, time: float, true_acuity: int, assigned: int | None) -> None:
        entry = (time, true_acuity, assigned)
        if self.acuity_history and self.acuity_history[-1][1:] == entry[1:]:
            return
        if self.acuity_history and self.acuity_history[-1][0] == time:
            self.acuity_history[-1] = entry
            if len(self.acuity_history) > 1 and self.acuity_history[-2][1:] == entry[1:]:
                self.acuity_history.pop()
            return
        self.acuity_history.append(entry)


@dataclass
class RunResult:
    mode: str
    end_time: float
    staff: tuple[StaffMember, ...]
    task_log: list[TaskLogEntry]
    patients: dict[int, PatientHistory]
    notices: list[Notice]
    epochs: list[float]

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "end_time": self.end_time,
            "staff": [
                {"id": s.id, "role": s.role, "shifts": [[sh.start, sh.end] for sh in s.shifts]}
                for s in self.staff
            ],
            "task_log": [
                {**asdict(e), "staff_ids": list(e.staff_ids)} for e in self.task_log
            ],
            "patients": {
                str(pid): {
                    **{k: v for k, v in asdict(h).items() if k != "acuity_history"},
                    "acuity_history": [list(x) for x in h.acuity_history],
                }
                for pid, h in sorted(self.patients.items())
            },
            "notices": [n.to_dict() for n in self.notices],
            "epochs": list(self.epochs),
        }
