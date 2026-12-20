from __future__ import annotations

from dataclasses import dataclass

from ..result import RunResult
from ..sim import Simulator

TaskKey = tuple[int, str]


@dataclass(frozen=True)
class Snapshot:
    time: float
    queue: tuple[TaskKey, ...]
    held: tuple[TaskKey, ...] = ()
    running: tuple[TaskKey, ...] = ()


def record(instance, triage, policy, mode: str = "online",
           max_epochs: int = 100000) -> tuple[RunResult, list[Snapshot]]:
    sim = Simulator(instance, triage, mode=mode)
    snapshots: list[Snapshot] = []
    for _ in range(max_epochs):
        notices = sim.next_epoch(getattr(policy, "wake_on", None))
        if notices is None:
            return sim.result(), snapshots
        policy.step(sim.world, notices)
        ready = [(t.pid, t.tid) for t in sim.world.ready_tasks()]
        queue = order_queue(ready, getattr(policy, "ranking", None))
        running = tuple((r.pid, r.tid) for r in sim.world.in_progress())
        snapshots.append(Snapshot(sim.world.now(), tuple(queue), held(sim.world, ready), running))
    raise RuntimeError("max_epochs exceeded")


def held(world, ready: list[TaskKey]) -> tuple[TaskKey, ...]:
    waiting = {pid for pid, _ in ready}
    out: list[TaskKey] = []
    for p in world.patients():
        if p.current_task is not None:
            out.extend((p.pid, t.tid) for t in p.path if t.state == "ready")
        elif p.pid not in waiting:
            pending = [t.tid for t in p.path if t.state == "pending"]
            if pending:
                out.append((p.pid, pending[0]))
    return tuple(out)


def order_queue(ready: list[TaskKey], ranking) -> list[TaskKey]:
    waiting = set(ready)
    ranked = [k for k in dict.fromkeys(tuple(k) for k in ranking or ()) if k in waiting]
    seen = set(ranked)
    return ranked + [k for k in ready if k not in seen]
