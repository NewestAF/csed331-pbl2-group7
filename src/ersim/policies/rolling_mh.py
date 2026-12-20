"""Rolling-horizon Moore-Hodgson scheduling with backfilling.

Every ``interval`` minutes (30, 60, 90, ...) the policy builds a static plan:

1. Each patient whose treatment path is revealed is one job (a *bundle*): the
   remaining path tasks. Its due date is ``arrival + deadlines[acuity]``; each
   task gets its own due date by subtracting the expected durations and lags of
   the tasks that must follow it.
2. Bundles are placed greedily in EDD order (bundle due date, then earliest task
   due date, then pid) onto a virtual timetable of every doctor and nurse,
   respecting precedence, lags, shifts and one task per patient at a time.
3. Moore-Hodgson: whenever a bundle finishes after its due date, the bundle
   with the most remaining work is removed from the plan, and the plan is
   rebuilt. Removed bundles are *dropped*: they are served by backfilling
   (``late="backfill"``) or appended after the on-time bundles
   (``late="append"``).

Between plans the policy wakes on every notice and

1. starts planned tasks whose planned start time has come (never earlier),
2. backfills idle staff with exams, triage, retriage, unplanned path tasks and
   then dropped path tasks, but only when the task is expected to finish before
   the plan needs that staff again.

The planner uses expected durations only. Staff IDs in the plan are virtual:
the simulator always takes the lowest idle IDs, so reservations are checked by
counting idle staff that are not reserved.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..notices import NoticeKind
from ..views import PathTaskView, PatientStatus

DEFAULT_DEADLINES = {1: 120.0, 2: 150.0, 3: 180.0, 4: 240.0, 5: 300.0}
EPS = 1e-9
ROLES = ("doctor", "nurse")


@dataclass
class _Bundle:
    pid: int
    deadline: float
    first_task_deadline: float
    work: float
    tasks: list[PathTaskView]


@dataclass(frozen=True)
class _Planned:
    pid: int
    tid: str
    start: float
    end: float
    staff: tuple[str, ...]


class _Timetable:
    """Virtual per-staff timetable used while building one plan."""

    def __init__(self, staff, busy, patient_free, end_of):
        self.staff = {s.id: s for s in staff}
        self.by_role = {r: sorted(s.id for s in staff if s.role == r) for r in ROLES}
        self.shift_starts = {r: sorted({sh.start for s in staff if s.role == r for sh in s.shifts})
                             for r in ROLES}
        self.busy = {sid: list(iv) for sid, iv in busy.items()}
        self.patient_free = dict(patient_free)
        self.end_of = dict(end_of)
        self.entries: list[_Planned] = []

    def _free(self, sid: str, s: float, e: float) -> bool:
        if not self.staff[sid].on_duty(s):
            return False
        return all(e <= bs + EPS or be <= s + EPS for bs, be in self.busy[sid])

    def earliest(self, need: dict[str, int], est: float, dur: float):
        roles = [r for r in ROLES if need.get(r, 0) > 0]
        if not roles:
            return est, ()
        times = {est}
        for r in roles:
            for sid in self.by_role[r]:
                times.update(be for _, be in self.busy[sid] if be > est)
            times.update(t for t in self.shift_starts[r] if t > est)
        for t in sorted(times):
            picks: list[str] = []
            for r in roles:
                free = [sid for sid in self.by_role[r] if self._free(sid, t, t + dur)]
                if len(free) < need[r]:
                    break
                picks += free[:need[r]]
            else:
                return t, tuple(picks)
        return None

    def place(self, bundle: _Bundle, catalog, done_at, now: float) -> float:
        """Place every task of the bundle; return its completion (inf if impossible)."""
        pid = bundle.pid
        completion = now
        for task in bundle.tasks:
            est = max(now, self.patient_free.get(pid, now))
            for edge in task.preds:
                key = (pid, edge.pred)
                if key in self.end_of:
                    est = max(est, self.end_of[key] + edge.lag)
                elif key in done_at:
                    est = max(est, done_at[key] + edge.lag)
            spec = catalog[task.task_type]
            dur = spec.expected
            slot = self.earliest({"doctor": spec.doctors, "nurse": spec.nurses}, est, dur)
            if slot is None:
                return math.inf
            start, staff_ids = slot
            for sid in staff_ids:
                self.busy[sid].append((start, start + dur))
            self.patient_free[pid] = start + dur
            self.end_of[(pid, task.tid)] = start + dur
            self.entries.append(_Planned(pid, task.tid, start, start + dur, staff_ids))
            completion = start + dur
        return completion


class RollingMooreHodgson:
    """Replan every ``interval`` minutes with EDD greedy + Moore-Hodgson, backfill in between."""

    wake_on = None

    def __init__(self, interval: float = 30.0, deadlines: dict[int, float] | None = None,
                 late: str = "backfill") -> None:
        if late not in ("backfill", "append"):
            raise ValueError(f"unknown late handling {late!r}")
        self.interval = float(interval)
        self.deadlines = dict(DEFAULT_DEADLINES if deadlines is None else deadlines)
        self.late = late
        self.next_replan = self.interval
        self.plan: dict[tuple[int, str], _Planned] = {}
        self.dropped: set[int] = set()
        self.done_at: dict[tuple[int, str], float] = {}
        self.replans = 0
        self.ranking: list[tuple[int, str]] = []

    # ------------------------------------------------------------------ loop
    def step(self, world, notices) -> None:
        for n in notices:
            if n.kind == NoticeKind.TASK_COMPLETED:
                self.done_at[(n.pid, n.data["tid"])] = n.time
        now = world.now()
        if now + EPS >= self.next_replan:
            self._replan(world)
            self.next_replan = (math.floor(now / self.interval + EPS) + 1) * self.interval
        if self.next_replan > now:
            world.request_wakeup(self.next_replan)
        self.ranking = self._ranking(world)
        self._run_planned(world)
        self._backfill(world)

    # -------------------------------------------------------------- planning
    def _bundle(self, p, catalog) -> _Bundle | None:
        remaining = [t for t in p.path if t.state in ("pending", "ready")]
        if not remaining:
            return None
        deadline = p.arrival + self.deadlines[p.acuity]
        index = {t.tid: i for i, t in enumerate(remaining)}
        succs: dict[str, list[tuple[str, float]]] = {t.tid: [] for t in remaining}
        indeg = {t.tid: 0 for t in remaining}
        for t in remaining:
            for e in t.preds:
                if e.pred in index:
                    succs[e.pred].append((t.tid, e.lag))
                    indeg[t.tid] += 1
        # Topological order (ties by path order) for the backward pass.
        order, deg = [], dict(indeg)
        frontier = sorted((t for t in remaining if deg[t.tid] == 0), key=lambda t: index[t.tid])
        while frontier:
            t = frontier.pop(0)
            order.append(t)
            for u, _ in succs[t.tid]:
                deg[u] -= 1
                if deg[u] == 0:
                    frontier.append(remaining[index[u]])
            frontier.sort(key=lambda x: index[x.tid])
        due: dict[str, float] = {}
        for t in reversed(order):
            due[t.tid] = min([due[u] - catalog[remaining[index[u]].task_type].expected - lag
                              for u, lag in succs[t.tid]] or [deadline])
        # Placement order: topological, ties by own due date then path order.
        placed, deg, seq = set(), dict(indeg), []
        while len(seq) < len(remaining):
            avail = [t for t in remaining if t.tid not in placed and deg[t.tid] == 0]
            t = min(avail, key=lambda x: (due[x.tid], index[x.tid]))
            seq.append(t)
            placed.add(t.tid)
            for u, _ in succs[t.tid]:
                deg[u] -= 1
        work = sum(catalog[t.task_type].expected for t in remaining)
        return _Bundle(p.pid, deadline, min(due.values()), work, seq)

    def _replan(self, world) -> None:
        now = world.now()
        catalog = world.task_catalog()
        staff = world.staff_schedule()
        busy = {s.id: [] for s in staff}
        patient_free: dict[int, float] = {}
        end_of: dict[tuple[int, str], float] = {}
        for r in world.in_progress():
            end = max(now, r.start + catalog[r.task_type].expected)
            for sid in r.staff_ids:
                busy[sid].append((now, end))
            patient_free[r.pid] = end
            end_of[(r.pid, r.tid)] = end

        bundles = [b for p in world.patients()
                   if p.status == PatientStatus.IN_TREATMENT and p.path
                   for b in [self._bundle(p, catalog)] if b is not None]
        bundles.sort(key=lambda b: (b.deadline, b.first_task_deadline, b.pid))

        def build(chosen: list[_Bundle]) -> tuple[_Timetable, dict[int, float]]:
            tt = _Timetable(staff, busy, patient_free, end_of)
            done = {b.pid: tt.place(b, catalog, self.done_at, now) for b in chosen}
            return tt, done

        accepted: list[_Bundle] = []
        dropped: list[_Bundle] = []
        tt, completion = build([])
        for b in bundles:
            accepted.append(b)
            completion[b.pid] = tt.place(b, catalog, self.done_at, now)
            if completion[b.pid] <= b.deadline + EPS:
                continue
            # Moore-Hodgson: remove the longest job until the set is on time again.
            while any(completion[a.pid] > a.deadline + EPS for a in accepted):
                longest = max(accepted, key=lambda a: (a.work, a.pid))
                accepted.remove(longest)
                dropped.append(longest)
                tt, completion = build(accepted)

        if self.late == "append":
            for b in sorted(dropped, key=lambda b: (b.deadline, b.first_task_deadline, b.pid)):
                tt.place(b, catalog, self.done_at, now)
            dropped = []

        self.plan = {(e.pid, e.tid): e for e in tt.entries}
        self.dropped = {b.pid for b in dropped}
        self.replans += 1
        for e in tt.entries:
            if e.start > now + EPS:
                world.request_wakeup(e.start)

    # ------------------------------------------------------------- execution
    def _run_planned(self, world) -> None:
        now = world.now()
        due = sorted((e for e in self.plan.values() if e.start <= now + EPS),
                     key=lambda e: (e.start, e.pid, e.tid))
        for e in due:
            view = world.patient(e.pid)
            state = next((t.state for t in view.path if t.tid == e.tid), None)
            if view.status == PatientStatus.DISCHARGED or state in (None, "running", "done"):
                del self.plan[(e.pid, e.tid)]
                continue
            if state == "ready" and world.can_assign(e.pid, e.tid):
                world.assign(e.pid, e.tid)
                del self.plan[(e.pid, e.tid)]

    def _reserved_staff(self, start: float, end: float) -> set[str]:
        out: set[str] = set()
        for e in self.plan.values():
            s = max(e.start, start)
            if s < end - EPS and s + (e.end - e.start) > start + EPS:
                out.update(e.staff)
        return out

    def _safe(self, world, task) -> bool:
        if task.doctors == 0 and task.nurses == 0:
            return True
        now = world.now()
        reserved = self._reserved_staff(now, now + task.expected)
        idle = world.available_staff()
        for role, need in (("doctor", task.doctors), ("nurse", task.nurses)):
            if need and len([s for s in idle[role] if s not in reserved]) < need:
                return False
        return True

    def _backfill_key(self, t, p) -> tuple:
        if t.tid == "exam":
            cls = 0
        elif t.tid == "triage":
            cls = 1
        elif t.tid == "retriage":
            cls = 2
        else:
            cls = 4 if t.pid in self.dropped else 3
        acuity = p.acuity if p.acuity is not None else 0
        return (cls, acuity, p.arrival, t.pid, t.tid)

    def _ranking(self, world) -> list[tuple[int, str]]:
        patients = {p.pid: p for p in world.patients()}
        planned, rest = [], []
        for t in world.ready_tasks():
            e = self.plan.get((t.pid, t.tid))
            if e is not None:
                planned.append((e.start, t.pid, t.tid))
            else:
                rest.append(self._backfill_key(t, patients[t.pid]))
        return [(pid, tid) for _, pid, tid in sorted(planned)] + [
            (key[-2], key[-1]) for key in sorted(rest)]

    def _backfill(self, world) -> None:
        patients = {p.pid: p for p in world.patients()}
        cands = []
        for t in world.ready_tasks():
            if (t.pid, t.tid) in self.plan:
                continue
            cands.append((self._backfill_key(t, patients[t.pid]), t))
        for _, t in sorted(cands, key=lambda c: c[0]):
            if world.can_assign(t.pid, t.tid) and self._safe(world, t):
                world.assign(t.pid, t.tid)


__all__ = ["RollingMooreHodgson", "DEFAULT_DEADLINES"]
