from __future__ import annotations

import math
from collections import Counter

from ersim.model import (
    Deadline,
    Edge,
    Instance,
    Observation,
    PathTask,
    PatientRecord,
    Shift,
    Stage,
    StaffMember,
    TaskType,
    Vitals,
)
from ersim.rng import counter_gauss

LONG_SHIFT = (Shift(0.0, 10000.0),)

CLAMPS = {
    "sbp": (40, 240),
    "hr": (30, 220),
    "rr": (6, 50),
    "spo2": (50, 100),
    "temp": (33.0, 42.0),
    "pain": (0, 10),
}


def default_catalog() -> dict[str, TaskType]:
    types = [
        TaskType("triage", 0, 1, 5.0),
        TaskType("exam", 1, 0, 10.0),
        TaskType("retriage", 0, 1, 3.0),
        TaskType("draw", 0, 1, 5.0),
        TaskType("meds", 0, 1, 5.0),
        TaskType("xray", 0, 0, 15.0),
        TaskType("stab", 1, 2, 30.0),
        TaskType("consult", 1, 0, 5.0),
    ]
    return {t.name: t for t in types}


def staff(sid: str, role: str | None = None, shifts=None) -> StaffMember:
    if role is None:
        role = "doctor" if sid.startswith("D") else "nurse"
    if shifts is None:
        shifts = LONG_SHIFT
    shifts = tuple(s if isinstance(s, Shift) else Shift(*s) for s in shifts)
    return StaffMember(sid, role, shifts)


def default_staff() -> tuple[StaffMember, ...]:
    return (staff("D1"), staff("N1"))


def make_stage(acuity: int = 3, seen: int | None = None, avpu: str = "A", sbp: float = 120,
               hr: float = 80, rr: float | None = None, spo2: float = 98, temp: float = 36.5,
               pain: float = 2) -> Stage:
    if rr is None:
        rr = 10 + (acuity if seen is None else seen)
    return Stage(acuity, Vitals(avpu, sbp, hr, rr, spo2, temp, pain))


def path_task(tid: str, task_type: str, duration: float, preds=()) -> PathTask:
    edges = tuple(p if isinstance(p, Edge) else (Edge(p) if isinstance(p, str) else Edge(*p))
                  for p in preds)
    return PathTask(tid, task_type, duration, edges)


def make_patient(pid: int = 1, arrival: float = 1.0, stages=None, deterioration_at=(),
                 exam_duration: float = 20.0, path=(), stabilization=None, deadline=None,
                 chief_complaint: str = "general_weakness", age: int = 50, disease: str = "dz",
                 variant: str = "vt", offset=None, bias=None) -> PatientRecord:
    if stages is None:
        stages = (make_stage(3),)
    if isinstance(deadline, tuple):
        deadline = Deadline(*deadline)
    return PatientRecord(
        pid=pid,
        arrival=arrival,
        chief_complaint=chief_complaint,
        age=age,
        disease=disease,
        variant=variant,
        stages=tuple(stages),
        deterioration_at=tuple(deterioration_at),
        exam_duration=exam_duration,
        path=tuple(path),
        stabilization=stabilization,
        deadline=deadline,
        offset=dict(offset or {}),
        bias=dict(bias or {}),
    )


def make_instance(patients, staff_members=None, catalog=None, seed: int = 0, obs_noise=None,
                  duration_sigma: float = 0.0) -> Instance:
    if isinstance(patients, PatientRecord):
        patients = (patients,)
    return Instance(
        catalog=catalog if catalog is not None else default_catalog(),
        staff=tuple(staff_members) if staff_members is not None else default_staff(),
        patients=tuple(patients),
        seed=seed,
        obs_noise=dict(obs_noise or {}),
        duration_sigma=duration_sigma,
    )


def zero_intervals(**overrides) -> dict[int, float]:
    out = {a: 0.0 for a in range(1, 6)}
    for key, value in overrides.items():
        out[int(key.lstrip("a"))] = value
    return out


class StubTriage:
    def __init__(self, fn=None, intervals=None, sequence=None):
        self.fn = fn
        self.sequence = list(sequence) if sequence is not None else None
        self.intervals = dict(intervals) if intervals is not None else zero_intervals()
        self.classified: list[Observation] = []
        self.interval_calls = 0

    def classify(self, obs: Observation) -> int:
        self.classified.append(obs)
        if self.sequence is not None:
            return self.sequence[min(len(self.classified), len(self.sequence)) - 1]
        if self.fn is not None:
            return self.fn(obs)
        seen = obs.rr - 10
        return seen if 1 <= seen <= 5 else 3

    def retriage_intervals(self) -> dict[int, float]:
        self.interval_calls += 1
        return dict(self.intervals)


class GreedyPolicy:
    def __init__(self, wake_on=None, allow=None, wakeups=(), before=None, assign=True):
        self.wake_on = wake_on
        self.allow = allow
        self.pending_wakeups = sorted(wakeups)
        self.before = before
        self.do_assign = assign
        self.calls: list[tuple[float, list]] = []

    def step(self, world, notices) -> None:
        now = world.now()
        self.calls.append((now, list(notices)))
        for t in self.pending_wakeups:
            if t > now:
                world.request_wakeup(t)
        self.pending_wakeups = []
        if self.before is not None:
            self.before(world, notices)
        if not self.do_assign:
            return
        for task in world.ready_tasks():
            if self.allow is not None and not self.allow(world, task):
                continue
            if world.can_assign(task.pid, task.tid):
                world.assign(task.pid, task.tid)

    @property
    def epochs(self) -> list[float]:
        return [t for t, _ in self.calls]

    def received(self) -> list:
        return [n for _, ns in self.calls for n in ns]


def only_tids(*tids):
    allowed = set(tids)
    return lambda world, task: task.tid in allowed


def idle_policy(**kwargs) -> GreedyPolicy:
    return GreedyPolicy(assign=False, **kwargs)


def drive(sim, policy, until=None, step_last=True, max_epochs=100000):
    for _ in range(max_epochs):
        notices = sim.next_epoch(getattr(policy, "wake_on", None))
        if notices is None:
            return None
        reached = until is not None and sim.world.now() >= until
        if not reached or step_last:
            policy.step(sim.world, notices)
        if reached:
            return notices
    raise AssertionError("simulation did not reach the requested time")


def of_kind(notices, kind, pid=None):
    return [n for n in notices if n.kind == kind and (pid is None or n.pid == pid)]


def kinds_at(notices, time, pid=None, exclude=()):
    return Counter(n.kind for n in notices
                   if n.time == time and (pid is None or n.pid == pid) and n.kind not in exclude)


def norm_preds(preds):
    out = []
    for e in preds:
        if hasattr(e, "pred"):
            out.append((e.pred, float(e.lag)))
        else:
            out.append((e[0], float(e[1])))
    return tuple(out)


def round_half_up(x: float, digits: int = 0):
    scale = 10 ** digits
    value = math.floor(x * scale + 0.5) / scale
    return int(value) if digits == 0 else value


def expected_observation(record: PatientRecord, stage_index: int, k: int, seed: int = 0,
                         obs_noise=None) -> Observation:
    noise = obs_noise or {}
    vitals = record.stages[stage_index].vitals
    raw = {}
    for f in ("sbp", "hr", "rr", "spo2", "temp", "pain"):
        value = getattr(vitals, f) + record.offset.get(f, 0) + record.bias.get(f, 0)
        value += noise.get(f, 0) * counter_gauss(seed, "obs", record.pid, k, f)
        digits = 1 if f == "temp" else 0
        lo, hi = CLAMPS[f]
        raw[f] = min(max(round_half_up(value, digits), lo), hi)
    pain = 0 if vitals.avpu in ("P", "U") else raw["pain"]
    return Observation(
        chief_complaint=record.chief_complaint,
        age=record.age,
        pain_score=pain,
        avpu=vitals.avpu,
        sbp=raw["sbp"],
        hr=raw["hr"],
        rr=raw["rr"],
        spo2=raw["spo2"],
        temp=raw["temp"],
    )
