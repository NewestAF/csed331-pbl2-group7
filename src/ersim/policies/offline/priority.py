"""Initial task order: by acuity, then by due time."""

from __future__ import annotations

from .objective import TARGET
from .plan import PlanModel, PlanPatient, TaskKey


def due_times(p: PlanPatient) -> dict[str, float]:
    """Latest start of each task that keeps the patient on target: the exam at
    the target time, path tasks as soon after it as the path allows. A deadline
    caps the due time of every path task."""
    exam_due = p.arrival + TARGET[p.acuity]
    due: dict[str, float] = {}

    def visit(tid: str) -> float:
        if tid not in due:
            task = p.tasks[tid]
            if tid == "triage":
                due[tid] = exam_due - task.duration
            elif tid == "exam":
                due[tid] = exam_due
            else:
                at = max([exam_due] + [visit(e.pred) + p.tasks[e.pred].duration + e.lag
                                       for e in task.preds])
                due[tid] = at if p.deadline_at is None else min(at, p.deadline_at)
        return due[tid]

    for tid in p.tasks:
        visit(tid)
    return due


def initial_order(model: PlanModel) -> list[TaskKey]:
    """Open tasks by acuity, due time, patient and task ID.

    Acuity comes strictly first. Trading it off against slack and duration, as
    the ATC index does, delays severe patients when the department is crowded.
    """
    due = {pid: due_times(p) for pid, p in model.patients.items()}
    return sorted(
        (t.key for t in model.open_tasks()),
        key=lambda k: (model.patients[k[0]].acuity, due[k[0]][k[1]], k),
    )
