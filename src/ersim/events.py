from __future__ import annotations

import heapq
import itertools
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any


class EventKind(IntEnum):
    SHIFT_CHANGE = 0
    TASK_COMPLETE = 1
    LAG_COMPLETE = 2
    DETERIORATION = 3
    RETRIAGE_DUE = 4
    ARRIVAL = 5
    WAKEUP = 6


@dataclass
class Event:
    time: float
    kind: EventKind
    pid: int
    data: dict[str, Any] = field(default_factory=dict)
    seq: int = 0
    cancelled: bool = False


class EventQueue:
    def __init__(self) -> None:
        self._heap: list[tuple[float, int, int, int, Event]] = []
        self._seq = itertools.count()

    def push(self, time: float, kind: EventKind, pid: int = -1, **data: Any) -> Event:
        seq = next(self._seq)
        event = Event(time, kind, pid, data, seq)
        heapq.heappush(self._heap, (time, int(kind), pid, seq, event))
        return event

    def cancel(self, event: Event | None) -> None:
        if event is not None:
            event.cancelled = True

    def _drop_cancelled(self) -> None:
        while self._heap and self._heap[0][4].cancelled:
            heapq.heappop(self._heap)

    def empty(self) -> bool:
        self._drop_cancelled()
        return not self._heap

    def peek_time(self) -> float | None:
        self._drop_cancelled()
        return self._heap[0][0] if self._heap else None

    def pop(self) -> Event:
        self._drop_cancelled()
        return heapq.heappop(self._heap)[4]

    def pop_batch(self) -> list[Event]:
        t = self.peek_time()
        batch: list[Event] = []
        while not self.empty() and self.peek_time() == t:
            batch.append(self.pop())
        return batch
