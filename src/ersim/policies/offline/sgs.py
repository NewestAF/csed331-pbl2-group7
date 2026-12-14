"""Serial schedule generation scheme: turns a priority order into start times."""

from __future__ import annotations

from bisect import insort
from math import inf

from .capacity import Capacity
from .plan import PlanModel, PlanTask, Schedule, TaskKey


def decode(model: PlanModel, order: list[TaskKey], capacity: Capacity | None = None) -> Schedule:
    """Place each task, in order, at its earliest feasible start.

    A start is feasible when the task is released, its predecessors and their
    lags are over, the patient is free, and enough staff are free. A task met
    before its predecessors waits and is placed right after the last of them,
    so every permutation of the open tasks gives a feasible schedule. A task
    that can never be staffed starts at ``math.inf``.

    Reservations go to ``capacity`` if given, else to a copy of the model's.
    """
    if capacity is None:
        capacity = model.capacity.copy()
    schedule: Schedule = {}
    busy: dict[int, list[tuple[float, float]]] = {}  # per patient, sorted
    waiting: dict[TaskKey, list[PlanTask]] = {}  # by a predecessor not placed yet
    ends: dict[TaskKey, float] = {}

    for p in model.patients.values():
        busy[p.pid] = []
        for task in p.tasks.values():
            if task.fixed_start is not None:
                end = task.fixed_start + task.duration
                schedule[task.key] = task.fixed_start
                ends[task.key] = end
                busy[p.pid].append((task.fixed_start, end))

    for key in order:
        stack = [model.patients[key[0]].tasks[key[1]]]
        while stack:
            task = stack.pop()
            pid = task.pid
            start = max(task.release, model.now)
            blocked = False
            for edge in task.preds:
                pred_end = ends.get((pid, edge.pred))
                if pred_end is None:
                    waiting.setdefault((pid, edge.pred), []).append(task)
                    blocked = True
                    break
                start = max(start, pred_end + edge.lag)
            if blocked:
                continue
            intervals = busy[pid]
            while start < inf:
                for lo, hi in intervals:
                    if lo < start + task.duration and start < hi:
                        start = hi
                fit = capacity.earliest_fit(start, task.doctors, task.nurses, task.duration)
                if fit == start:
                    break
                start = fit
            end = start + task.duration
            if start < inf:
                capacity.reserve(start, task.doctors, task.nurses, task.duration)
                insort(intervals, (start, end))
            this = (pid, task.tid)
            schedule[this] = start
            ends[this] = end
            stack.extend(reversed(waiting.pop(this, ())))
    return schedule
