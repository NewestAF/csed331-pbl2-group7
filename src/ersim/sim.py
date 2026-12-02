from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

from .errors import AssignmentError, DeadlockError
from .events import Event, EventKind, EventQueue
from .model import Instance, Observation, PatientRecord, StaffMember, TaskType
from .notices import Notice, NoticeKind
from .result import PatientHistory, RunResult, TaskLogEntry
from .rng import counter_gauss, lognormal_factor
from .views import (
    FutureArrival,
    PathTaskView,
    PatientStatus,
    PatientView,
    RunningTaskView,
    TaskView,
)

MODES = ("online", "observed", "omniscient")
CLAMPS = {
    "sbp": (40, 240),
    "hr": (30, 220),
    "rr": (6, 50),
    "spo2": (50, 100),
    "temp": (33.0, 42.0),
    "pain": (0, 10),
}
PRE_EXAM = (PatientStatus.WAITING_TRIAGE, PatientStatus.WAITING_EXAM)


def _round_half_up(x: float, digits: int = 0) -> float | int:
    if digits == 0:
        return int(math.floor(x + 0.5))
    scale = 10 ** digits
    return math.floor(x * scale + 0.5) / scale


def observe(record: PatientRecord, stage_index: int, k: int, seed: int,
            noise: Mapping[str, float]) -> Observation:
    vitals = record.stages[stage_index].vitals
    values: dict[str, Any] = {}
    for f, (lo, hi) in CLAMPS.items():
        raw = getattr(vitals, f) + record.offset.get(f, 0.0) + record.bias.get(f, 0.0)
        sd = noise.get(f, 0.0)
        if sd:
            raw += sd * counter_gauss(seed, "obs", record.pid, k, f)
        rounded = _round_half_up(raw, 1 if f == "temp" else 0)
        values[f] = min(max(rounded, lo), hi)
    pain = 0 if vitals.avpu in ("P", "U") else values["pain"]
    return Observation(
        chief_complaint=record.chief_complaint,
        age=record.age,
        pain_score=pain,
        avpu=vitals.avpu,
        sbp=values["sbp"],
        hr=values["hr"],
        rr=values["rr"],
        spo2=values["spo2"],
        temp=float(values["temp"]),
    )


@dataclass
class _Running:
    pid: int
    tid: str
    task_type: str
    start: float
    end: float
    staff_ids: tuple[str, ...]


@dataclass
class _Patient:
    rec: PatientRecord
    history: PatientHistory
    arrived: bool = False
    status: PatientStatus | None = None
    stage: int = 0
    acuity: int | None = None
    obs: Observation | None = None
    observed_at: float | None = None
    k: int = 0
    running: _Running | None = None
    triage_available: bool = False
    exam_available: bool = False
    retriage_pending: bool = False
    retriage_event: Event | None = None
    retriage_due_at: float | None = None
    retriage_count: int = 0
    det_events: list[Event] = field(default_factory=list)
    det_stopped: bool = False
    path_state: dict[str, str] = field(default_factory=dict)
    done_at: dict[str, float] = field(default_factory=dict)
    recognized_at: float | None = None
    deadline_at: float | None = None
    revealed: bool = False

    @property
    def true_acuity(self) -> int:
        return self.rec.stages[self.stage].acuity

    @property
    def active(self) -> bool:
        return self.arrived and self.status != PatientStatus.DISCHARGED


class Simulator:
    def __init__(self, instance: Instance, triage: Any, mode: str = "online") -> None:
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r}")
        self.instance = instance
        self.triage = triage
        self.mode = mode
        intervals = triage.retriage_intervals()
        missing = [a for a in range(1, 6) if a not in intervals]
        if missing:
            raise ValueError(f"retriage_intervals missing acuity levels {missing}")
        self.intervals = {a: float(intervals[a]) for a in range(1, 6)}
        self.catalog: Mapping[str, TaskType] = instance.catalog
        self.staff: dict[str, StaffMember] = {s.id: s for s in instance.staff}
        self.busy_staff: set[str] = set()
        self.now = 0.0
        self.queue = EventQueue()
        self.pending: list[Notice] = []
        self.notices: list[Notice] = []
        self.epochs: list[float] = []
        self.task_log: list[TaskLogEntry] = []
        self.wakeups: set[float] = set()
        self.finished = False
        self.patients: dict[int, _Patient] = {}
        self.paths: dict[int, dict[str, Any]] = {}
        for rec in instance.patients:
            p = _Patient(rec=rec, history=PatientHistory(arrival=rec.arrival))
            p.path_state = {t.tid: "pending" for t in rec.path}
            self.patients[rec.pid] = p
            self.paths[rec.pid] = {t.tid: t for t in rec.path}
            self.queue.push(rec.arrival, EventKind.ARRIVAL, rec.pid)
            for i, delay in enumerate(rec.deterioration_at):
                ev = self.queue.push(rec.arrival + delay, EventKind.DETERIORATION, rec.pid, index=i)
                p.det_events.append(ev)
        boundaries = sorted({t for s in instance.staff for sh in s.shifts for t in (sh.start, sh.end)
                             if t > 0})
        for t in boundaries:
            self.queue.push(t, EventKind.SHIFT_CHANGE)
        self.world = World(self)

    def next_epoch(self, wake_on: Iterable[NoticeKind] | None = None) -> list[Notice] | None:
        if self.finished:
            return None
        subscribed = None if wake_on is None else frozenset(wake_on)
        while True:
            if self._all_discharged():
                self.finished = True
                return None
            if self.queue.empty():
                raise DeadlockError(f"no event can occur at t={self.now} with patients remaining")
            self.now = self.queue.peek_time()
            new: list[Notice] = []
            woke = False
            for event in self.queue.pop_batch():
                if event.kind == EventKind.WAKEUP:
                    woke = True
                new.extend(self._handle(event))
            self.pending.extend(new)
            self.notices.extend(new)
            if self._all_discharged():
                self.finished = True
                return None
            if woke or any(subscribed is None or n.kind in subscribed for n in new):
                out, self.pending = self.pending, []
                self.epochs.append(self.now)
                return out

    def result(self) -> RunResult:
        discharged = [p.history.discharged_at for p in self.patients.values()
                      if p.history.discharged_at is not None]
        return RunResult(
            mode=self.mode,
            end_time=max(discharged) if discharged else 0.0,
            staff=tuple(self.instance.staff),
            task_log=list(self.task_log),
            patients={pid: p.history for pid, p in self.patients.items()},
            notices=list(self.notices),
            epochs=list(self.epochs),
        )

    def _all_discharged(self) -> bool:
        return all(p.status == PatientStatus.DISCHARGED for p in self.patients.values())

    def _notice(self, kind: NoticeKind, pid: int | None = None, **data: Any) -> Notice:
        return Notice(self.now, kind, pid, data)

    def _handle(self, event: Event) -> list[Notice]:
        if event.kind == EventKind.SHIFT_CHANGE:
            return [self._notice(NoticeKind.STAFF_CHANGED)]
        if event.kind == EventKind.WAKEUP:
            self.wakeups.discard(event.time)
            return [self._notice(NoticeKind.WAKEUP)]
        p = self.patients[event.pid]
        if event.kind == EventKind.ARRIVAL:
            return self._arrive(p)
        if event.kind == EventKind.TASK_COMPLETE:
            return self._complete(p)
        if event.kind == EventKind.LAG_COMPLETE:
            return self._lag_done(p, event.data["tid"])
        if event.kind == EventKind.DETERIORATION:
            return self._deteriorate(p, event.data["index"])
        if event.kind == EventKind.RETRIAGE_DUE:
            return self._retriage_due(p)
        raise AssertionError(event.kind)

    def _record_acuity(self, p: _Patient) -> None:
        p.history.record(self.now, p.true_acuity, p.acuity)

    def _arrive(self, p: _Patient) -> list[Notice]:
        p.arrived = True
        p.status = PatientStatus.WAITING_TRIAGE
        p.triage_available = True
        self._record_acuity(p)
        return [self._notice(NoticeKind.ARRIVED, p.rec.pid)]

    def _take_observation(self, p: _Patient) -> Observation:
        obs = observe(p.rec, p.stage, p.k, self.instance.seed, self.instance.obs_noise)
        p.k += 1
        p.obs = obs
        p.observed_at = self.now
        return obs

    def _classify(self, obs: Observation) -> int:
        value = self.triage.classify(obs)
        if type(value) is not int or not 1 <= value <= 5:
            raise ValueError(f"classify returned {value!r}; expected an int in 1-5")
        return value

    def _set_acuity(self, p: _Patient, value: int) -> None:
        p.acuity = value if p.acuity is None else min(p.acuity, value)
        if p.recognized_at is None:
            p.recognized_at = self.now
        self._record_acuity(p)

    def _schedule_retriage(self, p: _Patient) -> None:
        self.queue.cancel(p.retriage_event)
        p.retriage_event = None
        interval = self.intervals[p.acuity]
        if interval > 0 and p.status in PRE_EXAM:
            due = self.now + interval
            p.retriage_event = self.queue.push(due, EventKind.RETRIAGE_DUE, p.rec.pid)
            p.retriage_due_at = due
        elif not p.retriage_pending:
            p.retriage_due_at = None

    def _cancel_retriage(self, p: _Patient) -> None:
        self.queue.cancel(p.retriage_event)
        p.retriage_event = None
        p.retriage_pending = False
        p.retriage_due_at = None

    def _retriage_due(self, p: _Patient) -> list[Notice]:
        p.retriage_event = None
        if p.status not in PRE_EXAM or p.retriage_pending:
            return []
        p.retriage_pending = True
        p.retriage_due_at = self.now
        return [self._notice(NoticeKind.RETRIAGE_DUE, p.rec.pid)]

    def _deteriorate(self, p: _Patient, index: int) -> list[Notice]:
        if p.det_stopped or p.status == PatientStatus.DISCHARGED:
            return []
        p.stage = index + 1
        if not p.arrived:
            return []
        if p.status in PRE_EXAM:
            if p.true_acuity != 1:
                self._record_acuity(p)
                return []
            self._take_observation(p)
            self._set_acuity(p, 1)
            if p.status == PatientStatus.WAITING_TRIAGE:
                p.status = PatientStatus.WAITING_EXAM
                p.triage_available = False
                p.exam_available = True
            self._schedule_retriage(p)
            return [self._notice(NoticeKind.DETERIORATED, p.rec.pid, acuity=p.acuity)]
        obs = self._take_observation(p)
        self._set_acuity(p, self._classify(obs))
        return [self._notice(NoticeKind.DETERIORATED, p.rec.pid, acuity=p.acuity)]

    def _complete(self, p: _Patient) -> list[Notice]:
        run = p.running
        assert run is not None
        p.running = None
        self.busy_staff.difference_update(run.staff_ids)
        self.task_log.append(TaskLogEntry(run.pid, run.tid, run.task_type, run.start, run.end,
                                          run.staff_ids))
        pid = p.rec.pid
        out = [self._notice(NoticeKind.TASK_COMPLETED, pid, tid=run.tid, task_type=run.task_type,
                            duration=run.end - run.start)]
        if run.tid == "triage":
            obs = self._take_observation(p)
            self._set_acuity(p, self._classify(obs))
            p.history.triaged_at = self.now
            if p.status == PatientStatus.WAITING_TRIAGE:
                p.status = PatientStatus.WAITING_EXAM
            p.exam_available = True
            out.append(self._notice(NoticeKind.TRIAGED, pid, acuity=p.acuity))
            self._schedule_retriage(p)
        elif run.tid == "retriage":
            obs = self._take_observation(p)
            self._set_acuity(p, self._classify(obs))
            out.append(self._notice(NoticeKind.RETRIAGED, pid, acuity=p.acuity))
            self._schedule_retriage(p)
        elif run.tid == "exam":
            out.extend(self._reveal_path(p))
        else:
            out.extend(self._path_task_done(p, run.tid))
        return out

    def _reveal_path(self, p: _Patient) -> list[Notice]:
        rec = p.rec
        p.revealed = True
        if rec.deadline is not None:
            base = rec.arrival if rec.deadline.anchor == "arrival" else p.recognized_at
            p.deadline_at = base + rec.deadline.minutes
        p.history.deadline_at = p.deadline_at
        out = [self._notice(NoticeKind.PATH_REVEALED, rec.pid, deadline_at=p.deadline_at)]
        if not rec.path:
            return out + self._discharge(p)
        for task in rec.path:
            if not task.preds:
                p.path_state[task.tid] = "ready"
                out.append(self._notice(NoticeKind.TASK_READY, rec.pid, tid=task.tid))
        return out

    def _path_task_done(self, p: _Patient, tid: str) -> list[Notice]:
        p.path_state[tid] = "done"
        p.done_at[tid] = self.now
        if all(s == "done" for s in p.path_state.values()):
            return self._discharge(p)
        out: list[Notice] = []
        for task in p.rec.path:
            if p.path_state[task.tid] != "pending" or not task.preds:
                continue
            if tid not in {e.pred for e in task.preds}:
                continue
            if any(p.path_state[e.pred] != "done" for e in task.preds):
                continue
            ready_at = max(p.done_at[e.pred] + e.lag for e in task.preds)
            if ready_at <= self.now:
                p.path_state[task.tid] = "ready"
                out.append(self._notice(NoticeKind.TASK_READY, p.rec.pid, tid=task.tid))
            else:
                self.queue.push(ready_at, EventKind.LAG_COMPLETE, p.rec.pid, tid=task.tid)
        return out

    def _lag_done(self, p: _Patient, tid: str) -> list[Notice]:
        if p.path_state.get(tid) != "pending":
            return []
        p.path_state[tid] = "ready"
        return [self._notice(NoticeKind.TASK_READY, p.rec.pid, tid=tid)]

    def _discharge(self, p: _Patient) -> list[Notice]:
        p.status = PatientStatus.DISCHARGED
        p.history.discharged_at = self.now
        for ev in p.det_events:
            self.queue.cancel(ev)
        self._cancel_retriage(p)
        return [self._notice(NoticeKind.DISCHARGED, p.rec.pid)]

    def _task_type_of(self, p: _Patient, tid: str) -> str | None:
        if tid in ("triage", "exam", "retriage"):
            return tid
        task = self.paths[p.rec.pid].get(tid)
        return task.task_type if task is not None else None

    def _available(self, p: _Patient, tid: str) -> bool:
        if tid == "triage":
            return p.triage_available
        if tid == "exam":
            return p.exam_available
        if tid == "retriage":
            return p.retriage_pending
        return p.path_state.get(tid) == "ready"

    def idle_staff(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {"doctor": [], "nurse": []}
        for sid in sorted(self.staff):
            s = self.staff[sid]
            if sid not in self.busy_staff and s.on_duty(self.now):
                out.setdefault(s.role, []).append(sid)
        return out

    def check_assign(self, pid: int, tid: str) -> str | None:
        p = self.patients.get(pid)
        if p is None:
            return f"unknown patient {pid}"
        if not p.arrived:
            return f"patient {pid} has not arrived"
        if p.status == PatientStatus.DISCHARGED:
            return f"patient {pid} is discharged"
        if p.running is not None:
            return f"patient {pid} is busy"
        task_type = self._task_type_of(p, tid)
        if task_type is None or not self._available(p, tid):
            return f"task {tid!r} is not available for patient {pid}"
        spec = self.catalog[task_type]
        idle = self.idle_staff()
        if len(idle["doctor"]) < spec.doctors or len(idle["nurse"]) < spec.nurses:
            return f"not enough staff for {tid!r}"
        return None

    def _duration(self, p: _Patient, tid: str, task_type: str) -> float:
        if tid == "exam":
            return p.rec.exam_duration
        if tid in ("triage", "retriage"):
            n = 0 if tid == "triage" else p.retriage_count
            factor = lognormal_factor(self.instance.seed, self.instance.duration_sigma,
                                      "duration", p.rec.pid, tid, n)
            return self.catalog[task_type].expected * factor
        return self.paths[p.rec.pid][tid].duration

    def assign(self, pid: int, tid: str) -> None:
        reason = self.check_assign(pid, tid)
        if reason is not None:
            raise AssignmentError(reason)
        p = self.patients[pid]
        task_type = self._task_type_of(p, tid)
        spec = self.catalog[task_type]
        idle = self.idle_staff()
        staff_ids = tuple(idle["doctor"][:spec.doctors] + idle["nurse"][:spec.nurses])
        duration = self._duration(p, tid, task_type)
        self.busy_staff.update(staff_ids)
        p.running = _Running(pid, tid, task_type, self.now, self.now + duration, staff_ids)
        if tid == "triage":
            p.triage_available = False
        elif tid == "exam":
            p.exam_available = False
            p.status = PatientStatus.IN_TREATMENT
            p.history.first_doctor_at = self.now
            self._cancel_retriage(p)
        elif tid == "retriage":
            p.retriage_pending = False
            p.retriage_due_at = None
            p.retriage_count += 1
        else:
            p.path_state[tid] = "running"
            if tid == p.rec.stabilization:
                p.det_stopped = True
                p.history.stabilized_at = self.now
                for ev in p.det_events:
                    self.queue.cancel(ev)
        self.queue.push(self.now + duration, EventKind.TASK_COMPLETE, pid, tid=tid)

    def request_wakeup(self, t: float) -> None:
        if t <= self.now:
            raise ValueError(f"wakeup time {t} must be after now ({self.now})")
        if t in self.wakeups:
            return
        self.wakeups.add(t)
        self.queue.push(t, EventKind.WAKEUP)

    def path_views(self, p: _Patient) -> tuple[PathTaskView, ...]:
        return tuple(
            PathTaskView(t.tid, t.task_type, self.catalog[t.task_type].expected, t.preds,
                         p.path_state[t.tid])
            for t in p.rec.path
        )

    def running_view(self, run: _Running) -> RunningTaskView:
        return RunningTaskView(run.pid, run.tid, run.task_type, run.start, self.now - run.start,
                               run.staff_ids)

    def patient_view(self, p: _Patient) -> PatientView:
        return PatientView(
            pid=p.rec.pid,
            arrival=p.rec.arrival,
            status=p.status,
            acuity=p.acuity,
            observation=p.obs,
            observed_at=p.observed_at,
            current_task=self.running_view(p.running) if p.running else None,
            retriage_due_at=p.retriage_due_at,
            path=self.path_views(p) if p.revealed else (),
            deadline_at=p.deadline_at,
        )


class World:
    def __init__(self, sim: Simulator) -> None:
        self._sim = sim

    @property
    def mode(self) -> str:
        return self._sim.mode

    def now(self) -> float:
        return self._sim.now

    def available_staff(self) -> dict[str, list[str]]:
        return self._sim.idle_staff()

    def staff_schedule(self) -> tuple[StaffMember, ...]:
        return tuple(self._sim.instance.staff)

    def task_catalog(self) -> Mapping[str, TaskType]:
        return self._sim.catalog

    def patients(self) -> list[PatientView]:
        return [self._sim.patient_view(p) for pid, p in sorted(self._sim.patients.items())
                if p.active]

    def patient(self, pid: int) -> PatientView:
        p = self._sim.patients.get(pid)
        if p is None or not p.arrived:
            raise KeyError(pid)
        return self._sim.patient_view(p)

    def ready_tasks(self) -> list[TaskView]:
        sim = self._sim
        out: list[TaskView] = []
        for pid, p in sorted(sim.patients.items()):
            if not p.active or p.running is not None:
                continue
            tids = [t for t in ("triage", "exam", "retriage") if sim._available(p, t)]
            tids += [t.tid for t in p.rec.path if p.path_state[t.tid] == "ready"]
            for tid in tids:
                task_type = sim._task_type_of(p, tid)
                spec = sim.catalog[task_type]
                out.append(TaskView(pid, tid, task_type, spec.doctors, spec.nurses, spec.expected))
        return sorted(out, key=lambda t: (t.pid, t.tid))

    def in_progress(self) -> list[RunningTaskView]:
        runs = [p.running for p in self._sim.patients.values() if p.running is not None]
        return [self._sim.running_view(r) for r in sorted(runs, key=lambda r: (r.pid, r.tid))]

    def can_assign(self, pid: int, tid: str) -> bool:
        try:
            return self._sim.check_assign(pid, tid) is None
        except Exception:
            return False

    def assign(self, pid: int, tid: str) -> None:
        self._sim.assign(pid, tid)

    def request_wakeup(self, t: float) -> None:
        self._sim.request_wakeup(t)

    def future_arrivals(self) -> list[FutureArrival]:
        sim = self._sim
        if sim.mode == "online":
            raise PermissionError("future_arrivals is not available in online mode")
        out = []
        for p in sorted(sim.patients.values(), key=lambda q: (q.rec.arrival, q.rec.pid)):
            if p.arrived:
                continue
            obs = observe(p.rec, 0, 0, sim.instance.seed, sim.instance.obs_noise)
            path = tuple(
                PathTaskView(t.tid, t.task_type, sim.catalog[t.task_type].expected, t.preds,
                             "pending")
                for t in p.rec.path
            )
            out.append(FutureArrival(p.rec.pid, p.rec.arrival, obs, path))
        return out

    def omniscient(self, pid: int) -> PatientRecord:
        sim = self._sim
        if sim.mode != "omniscient":
            raise PermissionError("omniscient is only available in omniscient mode")
        return sim.patients[pid].rec
