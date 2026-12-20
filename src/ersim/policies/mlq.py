from math import isfinite

from ..notices import Notice, NoticeKind
from ..sim import World
from ..views import PatientStatus, PatientView, TaskView

# Pending initial triage has its own queue after levels 1 and 2.
QUEUE_ORDER = (1, 2, None, 3, 4, 5)
ASSESSMENT_AGING_MINUTES = 30.0
ASSESSMENT_AGING_FLOOR = 3
DETERIORATION_HALF_LIFE = 10.0
READY_TASK_BY_NOTICE = {
    NoticeKind.ARRIVED: "triage",
    NoticeKind.TRIAGED: "exam",
    NoticeKind.RETRIAGE_DUE: "retriage",
}


class MultiLevelPriorityPolicy:
    """Dispatch by acuity, using task waiting before the exam and arrival after it."""

    wake_on: frozenset[NoticeKind] | None = None

    def __init__(
        self,
        deadline_window: float = 5.0,
        *,
        deadline_weight: float = 5.0,
        deterioration_weight: float = 5.0,
    ) -> None:
        """Set the half-credit slack window and the maximum priority bonuses in minutes."""
        settings = (
            ("deadline_window", deadline_window),
            ("deadline_weight", deadline_weight),
            ("deterioration_weight", deterioration_weight),
        )
        for name, value in settings:
            if not isfinite(value) or value < 0:
                raise ValueError(f"{name} must be finite and nonnegative")
        self._deadline_window = deadline_window
        self._deadline_weight = deadline_weight
        self._deterioration_weight = deterioration_weight
        self._ready_since: dict[tuple[int, str], float] = {}
        self._deteriorated_at: dict[int, float] = {}
        self.ranking: list[tuple[int, str]] = []

    def step(self, world: World, notices: list[Notice]) -> None:
        self._record_notices(world, notices)
        now = world.now()
        queues: dict[int | None, list[tuple[TaskView, PatientView]]] = {
            level: [] for level in QUEUE_ORDER
        }

        # Rebuild from current acuity and age only pending assessments.
        for task in world.ready_tasks():
            patient = world.patient(task.pid)
            queue_level = patient.acuity
            if patient.status != PatientStatus.IN_TREATMENT:
                ready_since = self._ready_since.setdefault((task.pid, task.tid), now)
                if queue_level is not None and queue_level > ASSESSMENT_AGING_FLOOR:
                    waited = now - ready_since
                    levels_up = int(waited / ASSESSMENT_AGING_MINUTES)
                    queue_level = max(ASSESSMENT_AGING_FLOOR, queue_level - levels_up)
            queues[queue_level].append((task, patient))

        # Freeze priorities before assigning an exam can cancel a queued re-triage.
        for queue in queues.values():
            queue.sort(key=lambda entry: self._priority(entry[0], entry[1], now))
        self.ranking = [
            (task.pid, task.tid) for level in QUEUE_ORDER for task, _ in queues[level]
        ]

        for level in QUEUE_ORDER:
            queue = queues[level]
            for task, _ in queue:
                if world.can_assign(task.pid, task.tid):
                    world.assign(task.pid, task.tid)
                    self._ready_since.pop((task.pid, task.tid), None)
                    if task.tid == "exam":
                        self._ready_since.pop((task.pid, "retriage"), None)

    def _record_notices(self, world: World, notices: list[Notice]) -> None:
        for notice in notices:
            pid = notice.pid
            if pid is None:
                continue
            if notice.kind == NoticeKind.DISCHARGED:
                self._deteriorated_at.pop(pid, None)
                continue
            if notice.kind == NoticeKind.ARRIVED:
                self._deteriorated_at.pop(pid, None)

            tid = READY_TASK_BY_NOTICE.get(notice.kind)
            if notice.kind == NoticeKind.DETERIORATED:
                self._deteriorated_at[pid] = notice.time
                patient = world.patient(pid)
                if patient.status != PatientStatus.WAITING_EXAM:
                    continue

                # Direct escalation can release the exam without an initial triage.
                self._ready_since.pop((pid, "triage"), None)
                if patient.current_task is not None and patient.current_task.tid == "triage":
                    continue
                tid = "exam"

            if tid is not None:
                self._ready_since.setdefault((pid, tid), notice.time)

    def _priority(
        self, task: TaskView, patient: PatientView, now: float
    ) -> tuple[float, int, int, str]:
        if patient.status == PatientStatus.IN_TREATMENT:
            # Carry prior waiting across the patient's treatment tasks.
            score = now - patient.arrival
        else:
            score = now - self._ready_since[task.pid, task.tid]

        if patient.deadline_at is not None and self._deadline_window > 0:
            slack = patient.deadline_at - now - task.expected
            scaled_slack = slack / self._deadline_window
            # The bonus peaks at zero slack and fades on either side.
            score += self._deadline_weight / (1 + scaled_slack * scaled_slack)

        deteriorated_at = self._deteriorated_at.get(task.pid)
        if deteriorated_at is not None:
            elapsed = now - deteriorated_at
            score += self._deterioration_weight * 0.5 ** (elapsed / DETERIORATION_HALF_LIFE)

        pain = patient.observation.pain_score if patient.observation is not None else 0
        return (-score, -pain, task.pid, task.tid)
