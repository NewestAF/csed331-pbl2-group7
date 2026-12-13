"""Builds the plan model from what the World reveals in each mode."""

from __future__ import annotations

from math import inf
from typing import TYPE_CHECKING

from ...model import Edge, PatientRecord
from ...notices import Notice, NoticeKind
from ...triage import TriageRule
from ...views import FutureArrival, PatientStatus, PatientView
from .capacity import Capacity
from .plan import PlanModel, PlanPatient, PlanTask

if TYPE_CHECKING:
    from ...sim import World

# A task running past its expected duration is assumed to need this much longer.
OVERDUE_MINUTES = 1.0

# Acuity of an arrived patient that has neither a level nor a prediction.
DEFAULT_ACUITY = 3


class Memory:
    """What the World showed earlier but no longer does: the paths of future
    arrivals, which are hidden between arrival and the end of the exam, and
    the times of past events."""

    def __init__(self, triage: TriageRule) -> None:
        self._triage = triage
        self._loaded = False
        self.arrivals: dict[int, FutureArrival] = {}
        self.predicted: dict[int, int] = {}  # triage level of the first observation
        self.done_at: dict[tuple[int, str], float] = {}
        self.recognized_at: dict[int, float] = {}

    def update(self, world: World, notices: list[Notice]) -> None:
        if not self._loaded:
            # Later calls can only show a subset of the first one.
            for f in world.future_arrivals():
                self.arrivals[f.pid] = f
                self.predicted[f.pid] = self._triage.classify(f.observation)
            self._loaded = True
        for n in notices:
            if n.kind == NoticeKind.TASK_COMPLETED:
                self.done_at[n.pid, n.data["tid"]] = n.time
            elif n.kind in (NoticeKind.TRIAGED, NoticeKind.DETERIORATED):
                self.recognized_at.setdefault(n.pid, n.time)


def build_model(world: World, memory: Memory, lookahead: float = inf) -> PlanModel:
    """Every patient in the department, and those arriving within ``lookahead`` minutes."""
    now = world.now()
    capacity = Capacity.from_world(world)
    patients = {}
    for view in world.patients():
        p = _arrived_patient(view, world, memory)
        patients[p.pid] = p
        if view.current_task is not None:
            running = p.tasks[view.current_task.tid]
            capacity.hold(view.current_task.staff_ids, now, running.fixed_start + running.duration)
    for f in memory.arrivals.values():
        if now < f.arrival <= now + lookahead:
            patients[f.pid] = _future_patient(f, world, memory)
    return PlanModel(now, patients, capacity)


def _record(world: World, pid: int) -> PatientRecord | None:
    return world.omniscient(pid) if world.mode == "omniscient" else None


def _task(world: World, pid: int, tid: str, task_type: str, release: float,
          preds: tuple[Edge, ...] = (), duration: float | None = None) -> PlanTask:
    spec = world.task_catalog()[task_type]
    return PlanTask(pid, tid, spec.doctors, spec.nurses,
                    spec.expected if duration is None else duration, preds, release)


def _future_patient(f: FutureArrival, world: World, memory: Memory) -> PlanPatient:
    p = PlanPatient(f.pid, f.arrival, memory.predicted[f.pid])
    rec = _record(world, f.pid)
    p.tasks["triage"] = _task(world, f.pid, "triage", "triage", f.arrival)
    _add_exam(p, world, rec)
    _add_path(p, world, memory, f.path, rec)
    if rec is not None:
        _add_hidden_state(p, world, memory, rec)
    return p


def _arrived_patient(view: PatientView, world: World, memory: Memory) -> PlanPatient:
    pid, now = view.pid, world.now()
    acuity = view.acuity
    if acuity is None:
        acuity = memory.predicted.get(pid, DEFAULT_ACUITY)
    p = PlanPatient(pid, view.arrival, acuity, deadline_at=view.deadline_at)
    rec = _record(world, pid)
    run = view.current_task
    if view.status == PatientStatus.WAITING_TRIAGE:
        p.tasks["triage"] = _task(world, pid, "triage", "triage", now)
    if view.status != PatientStatus.IN_TREATMENT or (run is not None and run.tid == "exam"):
        _add_exam(p, world, rec)
    path = view.path
    if not path and pid in memory.arrivals:
        path = memory.arrivals[pid].path
    _add_path(p, world, memory, path, rec)
    if run is not None:
        # Also covers a retriage, and a triage that a direct escalation made obsolete.
        task = p.tasks.get(run.tid)
        if task is None:
            task = p.tasks[run.tid] = _task(world, pid, run.tid, run.task_type, now)
        task.fixed_start = run.start
        task.duration = max(task.duration, run.elapsed + OVERDUE_MINUTES)
    if rec is not None:
        _add_hidden_state(p, world, memory, rec)
    return p


def _add_exam(p: PlanPatient, world: World, rec: PatientRecord | None) -> None:
    preds = (Edge("triage"),) if "triage" in p.tasks else ()
    p.tasks["exam"] = _task(world, p.pid, "exam", "exam", p.arrival, preds,
                            None if rec is None else rec.exam_duration)


def _add_path(p: PlanPatient, world: World, memory: Memory, path, rec) -> None:
    """Unfinished path tasks. ``path`` holds views; a record, if any, replaces
    it because it also covers patients that were never seen as future arrivals."""
    states = {t.tid: t.state for t in path}
    actual: dict[str, float] = {}
    if rec is not None:
        path = rec.path
        actual = {t.tid: t.duration for t in rec.path}
    p.path_size = len(path)
    for t in path:
        if states.get(t.tid) == "done":
            continue
        release = p.arrival
        preds = []
        for edge in t.preds:
            if states.get(edge.pred) == "done":
                release = max(release, memory.done_at[p.pid, edge.pred] + edge.lag)
            else:
                preds.append(edge)
        if not t.preds and "exam" in p.tasks:
            preds.append(Edge("exam"))
        p.tasks[t.tid] = _task(world, p.pid, t.tid, t.task_type, release, tuple(preds),
                               actual.get(t.tid))


def _add_hidden_state(p: PlanPatient, world: World, memory: Memory, rec: PatientRecord) -> None:
    now = world.now()
    changes = [rec.arrival + d for d in rec.deterioration_at]
    p.acuity = rec.stages[sum(1 for t in changes if t <= now)].acuity
    p.stabilization = rec.stabilization
    p.deteriorations = tuple((t, stage.acuity) for t, stage in zip(changes, rec.stages[1:])
                             if t > now)
    if p.deadline_at is None and rec.deadline is not None:
        anchor = rec.arrival
        if rec.deadline.anchor == "recognition":
            # Not recognized yet: assume triage right at arrival.
            triaged = max(now, rec.arrival + world.task_catalog()["triage"].expected)
            anchor = memory.recognized_at.get(p.pid, triaged)
        p.deadline_at = anchor + rec.deadline.minutes
