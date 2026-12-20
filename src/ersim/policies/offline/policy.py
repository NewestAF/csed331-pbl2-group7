"""OfflinePolicy: plan ahead, follow the plan, replan on surprises."""

from __future__ import annotations

from math import inf
from typing import TYPE_CHECKING

from ...notices import Notice, NoticeKind
from ...triage import TriageRule
from .builder import Memory, build_model
from .capacity import Capacity
from .objective import total_cost
from .plan import PlanModel, Schedule, TaskKey
from .priority import initial_order
from .search import improve
from .sgs import decode

if TYPE_CHECKING:
    from ...sim import World

OFFLINE_MODES = ("observed", "omniscient")

# News that can change which order is best.
REPLAN_ON = frozenset({
    NoticeKind.DETERIORATED,
    NoticeKind.PATH_REVEALED,
    NoticeKind.STAFF_CHANGED,
})


class OfflinePolicy:
    """Pass the same triage rule to the policy and to ``run``:

        triage = OTASTriage()
        run(instance, triage, OfflinePolicy(triage), mode="observed")
    """

    wake_on: frozenset[NoticeKind] | None = None

    def __init__(
        self,
        triage: TriageRule,
        *,
        iters: int = 50,
        seed: int = 0,
        lookahead: float = 60.0,
        replan_drift: float = 5.0,
        do_retriage: bool | None = None,
    ) -> None:
        """
        iters:         search iterations of each replan
        lookahead:     replans cover patients arriving within this many minutes
        replan_drift:  replan when a task ends this many minutes off its planned duration
        do_retriage:   None means yes in observed mode and no in omniscient mode,
                       where a retriage has nothing to reveal
        """
        self.triage = triage
        self.iters = iters
        self.seed = seed
        self.lookahead = lookahead
        self.replan_drift = replan_drift
        self.do_retriage = do_retriage
        self._world: World | None = None
        self.ranking: list[TaskKey] = []

    def _start_run(self, world: World) -> None:
        self._world = world
        self.memory = Memory(self.triage)
        self._planned: dict[TaskKey, float] = {}  # planned duration of each started task

    def step(self, world: World, notices: list[Notice]) -> None:
        if world.mode not in OFFLINE_MODES:
            raise ValueError(f"OfflinePolicy needs a mode in {OFFLINE_MODES}, got {world.mode!r}")
        first = world is not self._world
        if first:
            self._start_run(world)
        self.memory.update(world, notices)
        if first:
            # Priority order of every task of the day.
            self.order = initial_order(build_model(world, self.memory))
        model = build_model(world, self.memory, self.lookahead)
        order = self._current_order(model)
        if self._need_replan(notices) or first:
            order = improve(model, [order, initial_order(model)], total_cost,
                            iters=self.iters, seed=self.seed)
            self._store(order)
        # Decoding again at every step keeps start times in line with what really happened.
        capacity = model.capacity.copy()
        schedule = decode(model, order, capacity)
        self.ranking = sorted(order, key=lambda key: schedule.get(key, inf))
        self._dispatch(world, model, order, schedule)
        if self.do_retriage or (self.do_retriage is None and world.mode == "observed"):
            self._retriage(world, schedule, capacity)
        self._request_wakeup(world, schedule)

    def _need_replan(self, notices: list[Notice]) -> bool:
        for n in notices:
            if n.kind in REPLAN_ON:
                return True
            if n.kind == NoticeKind.TASK_COMPLETED:
                planned = self._planned.pop((n.pid, n.data["tid"]), None)
                if planned is not None and abs(n.data["duration"] - planned) > self.replan_drift:
                    return True
        return False

    def _current_order(self, model: PlanModel) -> list[TaskKey]:
        """The stored order restricted to the model's open tasks. Tasks that
        were unknown so far go where the priority index puts them."""
        open_keys = {t.key for t in model.open_tasks()}
        kept = [k for k in self.order if k in open_keys]
        new = open_keys.difference(kept)
        if new:
            rank = {k: i for i, k in enumerate(initial_order(model))}
            for key in sorted(new, key=rank.get):
                at = next((i for i, k in enumerate(self.order)
                           if k in rank and rank[k] > rank[key]), len(self.order))
                self.order.insert(at, key)
            kept = [k for k in self.order if k in open_keys]
        return kept

    def _store(self, order: list[TaskKey]) -> None:
        """Write a reordered subset back into the positions it occupied."""
        members = set(order)
        source = iter(order)
        self.order = [next(source) if k in members else k for k in self.order]

    def _dispatch(self, world: World, model: PlanModel, order: list[TaskKey],
                  schedule: Schedule) -> None:
        """Start what the plan starts now. Other ready tasks wait even if staff
        are idle, because the plan holds those staff for something else."""
        now = world.now()
        for key in order:
            if schedule[key] <= now and world.can_assign(*key):
                world.assign(*key)
                self._planned[key] = model.task(key).duration

    def _retriage(self, world: World, schedule: Schedule, capacity: Capacity) -> None:
        """Retriage with staff and patient time that the plan leaves unused."""
        now = world.now()
        for task in world.ready_tasks():
            if task.tid != "retriage":
                continue
            exam = schedule.get((task.pid, "exam"), inf)
            need = (task.doctors, task.nurses, task.expected)
            if (exam >= now + task.expected and capacity.earliest_fit(now, *need) == now
                    and world.can_assign(task.pid, task.tid)):
                capacity.reserve(now, *need)
                world.assign(task.pid, task.tid)

    def _request_wakeup(self, world: World, schedule: Schedule) -> None:
        """While a task runs, its completion is the next decision point. Otherwise
        wake at the next planned start of a task that is already available."""
        if world.in_progress():
            return
        now = world.now()
        starts = [schedule.get((t.pid, t.tid), inf) for t in world.ready_tasks()]
        upcoming = [s for s in starts if now < s < inf]
        if upcoming:
            world.request_wakeup(min(upcoming))
