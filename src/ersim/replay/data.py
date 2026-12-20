from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

from ..harm import _patient_harm
from ..model import Instance
from ..result import RunResult
from .record import Snapshot

FPS = 30
BASE_SPEED = 3.0
SLOW_SPEED = 0.75
INTRO_SECONDS = 2.0
END_SECONDS = 6.0
JUMP_PLACES = 4
CAPTION_GAP = 6.0


@dataclass(frozen=True)
class Window:
    start: float
    end: float


def harm_at(instance: Instance, result: RunResult, pid: int, t: float) -> float:
    ph = instance.harm.get(pid)
    if ph is None:
        return 0.0
    rec = next(r for r in instance.patients if r.pid == pid)
    history = result.patients.get(pid)
    end = result.end_time
    stabilized_at = None
    if history is not None:
        if history.discharged_at is not None:
            end = history.discharged_at
        stabilized_at = history.stabilized_at
    starts: dict[str, float] = {}
    for e in result.task_log:
        if e.pid == pid and e.start < t and (e.tid not in starts or e.start < starts[e.tid]):
            starts[e.tid] = e.start
    if stabilized_at is not None and stabilized_at >= t:
        stabilized_at = None
    return _patient_harm(rec, ph, starts, stabilized_at, min(end, t))


def harm_series(instance: Instance, result: RunResult, pid: int, grid: list[float]) -> list[float]:
    rec = next(r for r in instance.patients if r.pid == pid)
    return [round(harm_at(instance, result, pid, t), 2) if t > rec.arrival else 0.0 for t in grid]


def time_map(window: Window, slow: list[tuple[float, float]]) -> list[float]:
    frames = [window.start] * int(INTRO_SECONDS * FPS)
    t = window.start
    while t < window.end:
        frames.append(round(t, 3))
        speed = SLOW_SPEED if any(a <= t < b for a, b in slow) else BASE_SPEED
        t += speed / FPS
    frames.append(window.end)
    return frames


def slow_intervals(instance: Instance, highlights: list[int]) -> list[tuple[float, float]]:
    arrival = {r.pid: r.arrival for r in instance.patients}
    return sorted((arrival[p] - 1.0, arrival[p] + 5.0) for p in highlights)


def pick_highlights(instance: Instance, harms: list[dict[int, float]], window: Window,
                    count: int = 3) -> list[int]:
    candidates = [r.pid for r in instance.patients
                  if window.start <= r.arrival <= window.end - 30.0]
    def spread(pid: int) -> tuple[float, float, int]:
        values = [h.get(pid, 0.0) for h in harms]
        return (-(max(values) - min(values)), -max(values), pid)
    return sorted(sorted(candidates, key=spread)[:count])


def _staff_rows(result: RunResult, window: Window) -> list[dict]:
    members = [s for s in result.staff
               if any(sh.start < window.end and sh.end > window.start for sh in s.shifts)]
    members.sort(key=lambda s: (s.role != "doctor", s.id))
    rows, counts = [], {"doctor": 0, "nurse": 0}
    for s in members:
        counts[s.role] += 1
        rows.append({"id": s.id, "label": f"{s.role.title()} {counts[s.role]}",
                     "role": s.role, "shifts": [[sh.start, sh.end] for sh in s.shifts]})
    return rows


def _tasks(result: RunResult, window: Window, rows: list[dict]) -> tuple[list[list], int]:
    row_of = {r["id"]: i for i, r in enumerate(rows)}
    lanes_end: list[float] = []
    out = []
    for e in sorted(result.task_log, key=lambda e: (e.start, e.pid, e.tid)):
        if e.start >= window.end or e.end <= window.start:
            continue
        if e.staff_ids:
            lanes = [row_of[s] for s in e.staff_ids if s in row_of]
        else:
            lane = next((i for i, end in enumerate(lanes_end) if end <= e.start), None)
            if lane is None:
                lane = len(lanes_end)
                lanes_end.append(e.end)
            lanes_end[lane] = e.end
            lanes = [len(rows) + lane]
        out.append([e.pid, e.tid, e.task_type, e.start, e.end, lanes])
    return out, len(lanes_end)


def _running(tasks: list[list], time: float, key: tuple[int, str]) -> list:
    pid, tid = key
    for t in tasks:
        if t[0] == pid and t[1] == tid and t[3] <= time + 1e-9 < t[4] + 1e-9:
            return [pid, tid, t[5], t[3], t[4]]
    return [pid, tid, [], time, time]


def _moves(prev: tuple, cur: tuple) -> dict:
    before = {k: i for i, k in enumerate(prev)}
    out = {}
    for i, k in enumerate(cur):
        ahead, behind = cur[:i], cur[i + 1:]
        if k in before:
            pushed = sum(1 for x in ahead if before.get(x, len(prev)) > before[k])
            jumped = sum(1 for x in behind if x in before and before[x] < before[k])
        else:
            pushed = 0
            jumped = sum(1 for x in behind if x in before)
        out[k] = (pushed, jumped)
    return out


def _captions(instance: Instance, result: RunResult, snapshots: list[Snapshot],
              window: Window, highlights: list[int], tags: dict[int, str],
              harm_end: dict[int, float]) -> list[list]:
    rec = {r.pid: r for r in instance.patients}
    name = lambda pid: (f"Patient {tags[pid]} (#{pid}, {rec[pid].age}y)" if pid in tags
                        else f"Patient #{pid} ({rec[pid].age}y)")
    events: list[list] = []
    for pid in highlights:
        h = result.patients[pid]
        events.append([h.arrival, f"{name(pid)} arrives", pid, 2])
        last = None
        for t, _, assigned in h.acuity_history:
            if assigned is not None and last is not None and assigned != last and t > h.arrival:
                events.append([t, f"{name(pid)} re-triaged from level {last} to {assigned}", pid, 2])
            if assigned is not None:
                last = assigned
        if h.first_doctor_at is not None:
            wait = round(h.first_doctor_at - h.arrival)
            events.append([h.first_doctor_at, f"{name(pid)} sees a doctor after {wait} min", pid, 2])
        if h.stabilized_at is not None:
            task = next(r.task_type for r in rec[pid].path if r.tid == rec[pid].stabilization)
            events.append([h.stabilized_at, f"{name(pid)}: {task.replace('_', ' ')} starts "
                           f"{round(h.stabilized_at - h.arrival)} min after arrival", pid, 2])
        if h.discharged_at is not None:
            events.append([h.discharged_at, f"{name(pid)} leaves the ED with harm "
                           f"{harm_end.get(pid, 0.0):.1f}", pid, 2])
    for prev, cur in zip(snapshots, snapshots[1:]):
        if not window.start <= cur.time <= window.end:
            continue
        moves = _moves(prev.queue, cur.queue)
        for (pid, tid), (passed, jumped) in moves.items():
            task = tid if tid in ("triage", "exam", "retriage") else next(
                (p.task_type for p in rec[pid].path if p.tid == tid), tid)
            label = task.replace("_", " ")
            if pid in tags and passed >= 2:
                events.append([cur.time, f"{name(pid)}: {label} pushed back by {passed} tasks", pid, 1])
            elif jumped >= JUMP_PLACES:
                events.append([cur.time, f"{name(pid)}: {label} goes ahead of {jumped} waiting tasks",
                               pid, 0])
    events = [e for e in events if window.start <= e[0] <= window.end]
    events.sort(key=lambda e: (e[0], -e[3]))
    out, last = [], -1e9
    for t, text, pid, weight in events:
        if weight == 0 and t - last < CAPTION_GAP:
            continue
        out.append([t, text, pid])
        last = t
    return out


def build_replay(instance: Instance, result: RunResult, snapshots: list[Snapshot], *,
                 window: Window, highlights: list[int], title: str, subtitle: str) -> dict:
    tags = {pid: chr(ord("A") + i) for i, pid in enumerate(highlights)}
    rows = _staff_rows(result, window)
    tasks, imaging = _tasks(result, window, rows)
    grid = [window.start + m for m in range(int(window.end - window.start) + 1)]
    shown = sorted({pid for pid, h in result.patients.items()
                    if h.arrival < window.end
                    and (h.discharged_at is None or h.discharged_at > window.start)})
    rec = {r.pid: r for r in instance.patients}
    harm_end = {pid: harm_at(instance, result, pid, result.end_time + 1.0) for pid in result.patients}
    patients = {}
    for pid in shown:
        h = result.patients[pid]
        patients[pid] = {
            "age": rec[pid].age,
            "arr": h.arrival,
            "dis": h.discharged_at,
            "acu": [[t, a] for t, _, a in h.acuity_history],
            "tru": [[t, tr] for t, tr, _ in h.acuity_history],
            "harm": harm_series(instance, result, pid, grid),
        }
    total = [round(sum(harm_at(instance, result, pid, t) for pid in result.patients), 1)
             for t in grid]
    start = bisect_right([s.time for s in snapshots], window.start) - 1
    shown_snaps = [s for s in snapshots[max(start, 0):] if s.time <= window.end]
    queue = [[s.time, [list(k) for k in s.queue], [list(k) for k in s.held],
              [_running(tasks, s.time, k) for k in s.running]] for s in shown_snaps]
    path_type = {(r.pid, p.tid): p.task_type for r in instance.patients for p in r.path}
    task_types = {f"{pid}|{tid}": path_type.get((pid, tid), tid)
                  for s in shown_snaps for pid, tid in (*s.queue, *s.held, *s.running)}
    frames = time_map(window, slow_intervals(instance, highlights))
    window_harm = {pid: round(harm_end.get(pid, 0.0), 1) for pid in highlights}
    return {
        "title": title,
        "subtitle": subtitle,
        "window": [window.start, window.end],
        "fps": FPS,
        "frames": frames,
        "end_frames": int(END_SECONDS * FPS),
        "catalog": {k: [v.doctors, v.nurses] for k, v in instance.catalog.items()},
        "rows": rows,
        "imaging": imaging,
        "tasks": tasks,
        "task_types": task_types,
        "patients": patients,
        "total": total,
        "queue": queue,
        "highlights": [[pid, tags[pid]] for pid in highlights],
        "captions": _captions(instance, result, snapshots, window, highlights, tags, harm_end),
        "summary": {
            "total_harm": round(sum(harm_end.values()), 1),
            "patients": len(result.patients),
            "highlights": [{"pid": pid, "tag": tags[pid], "age": rec[pid].age,
                            "harm": window_harm[pid],
                            "exam_wait": None if result.patients[pid].first_doctor_at is None
                            else round(result.patients[pid].first_doctor_at - rec[pid].arrival),
                            "stay": None if result.patients[pid].discharged_at is None
                            else round(result.patients[pid].discharged_at - rec[pid].arrival)}
                           for pid in highlights],
        },
    }
