from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class NoticeKind(str, Enum):
    ARRIVED = "arrived"
    TRIAGED = "triaged"
    RETRIAGE_DUE = "retriage_due"
    RETRIAGED = "retriaged"
    TASK_COMPLETED = "task_completed"
    PATH_REVEALED = "path_revealed"
    TASK_READY = "task_ready"
    DETERIORATED = "deteriorated"
    DISCHARGED = "discharged"
    STAFF_CHANGED = "staff_changed"
    WAKEUP = "wakeup"


@dataclass(frozen=True)
class Notice:
    time: float
    kind: NoticeKind
    pid: int | None = None
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"time": self.time, "kind": self.kind.value, "pid": self.pid, "data": dict(self.data)}
