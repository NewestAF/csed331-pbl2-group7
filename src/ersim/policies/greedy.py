"""Simple reproducible baseline; this is not the proposed S3 queue algorithm."""

from __future__ import annotations

from ..notices import Notice
from ..sim import World


class GreedyPolicy:
    wake_on = None

    def step(self, world: World, notices: list[Notice]) -> None:
        for task in world.ready_tasks():
            if world.can_assign(task.pid, task.tid):
                world.assign(task.pid, task.tid)
