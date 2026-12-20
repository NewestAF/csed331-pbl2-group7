# Simulator Contract

This document is the public contract of the `ersim` package: what a scenario (instance) contains, what a policy can see and do, and how the simulator behaves. Tests are written against this document, not against the implementation.

All times are in minutes as floats. Patient IDs are integers. Staff IDs are strings.

## 1. Instance

An instance fixes every random quantity in advance. Running the same instance with the same triage rule and the same policy always gives the same result.

Defined in `ersim.model`:

- `Instance(catalog, staff, patients, seed=0, obs_noise={}, duration_sigma=0.0, harm={})`
  - `catalog: Mapping[str, TaskType]` must contain the common task types `"triage"`, `"exam"`, `"retriage"` and every task type used by a patient path.
  - `staff: tuple[StaffMember, ...]`
  - `patients: tuple[PatientRecord, ...]`
  - `seed` drives every quantity whose count depends on the policy (see 1.3).
  - `obs_noise: Mapping[str, float]` standard deviation of observation noise per field (`sbp`, `hr`, `rr`, `spo2`, `temp`, `pain`). Missing fields have no noise.
  - `duration_sigma` spread of the actual duration of triage and retriage tasks. `0` means actual = expected.
  - `harm: Mapping[int, PatientHarm]` hidden harm parameters by `pid`, used only by the harm computation ([harm.md](harm.md)). The simulator never reads it, and no mode exposes it to policies.
- `TaskType(name, doctors, nurses, expected)` — staff required and the expected duration shown to policies. A task type may require zero staff (imaging such as X-ray or CT); it still occupies the patient.
- `StaffMember(id, role, shifts)` — `role` is `"doctor"` or `"nurse"`. `shifts` is a tuple of `Shift(start, end)`; a member is on duty on the half-open interval `[start, end)`.
- `PatientRecord` — hidden truth about one patient:
  - `pid`, `arrival`, `chief_complaint`, `age`, `disease`, `variant`
  - `stages: tuple[Stage, ...]` — `Stage(acuity, vitals)`, `vitals = Vitals(avpu, sbp, hr, rr, spo2, temp, pain)`. The patient starts in `stages[0]`.
  - `deterioration_at: tuple[float, ...]` — minutes after arrival at which the patient moves to the next stage; `len(deterioration_at) == len(stages) - 1`.
  - `exam_duration` — actual duration of the initial exam.
  - `path: tuple[PathTask, ...]` — treatment path revealed after the exam. `PathTask(tid, task_type, duration, preds)`, `duration` is the actual duration, `preds` is a tuple of `Edge(pred, lag)`: the task becomes available only after task `pred` has completed and `lag` more minutes have passed. Path task IDs never equal `"triage"`, `"exam"`, or `"retriage"`.
  - `stabilization: str | None` — the path task ID whose start stops deterioration.
  - `deadline: Deadline | None` — `Deadline(anchor, minutes)`, `anchor` is `"arrival"` or `"recognition"`.
  - `offset`, `bias: Mapping[str, float]` — per-field values added to every observation.

### 1.1 Observations

An observation is an `Observation(chief_complaint, age, pain_score, avpu, sbp, hr, rr, spo2, temp)`.

The k-th observation of a patient (k = 0, 1, 2, ...) is computed from the patient's current true stage:

- for each field `f` in `sbp, hr, rr, spo2, temp, pain`:
  `value = stage.vitals.f + offset.get(f, 0) + bias.get(f, 0) + obs_noise.get(f, 0) * counter_gauss(seed, "obs", pid, k, f)`
- `sbp`, `hr`, `rr`, `spo2`, `pain_score` are rounded half up to integers; `temp` to one decimal.
- clamped to: `sbp` 40–240, `hr` 30–220, `rr` 6–50, `spo2` 50–100, `temp` 33.0–42.0, `pain_score` 0–10.
- `avpu` is copied from the stage. If `avpu` is `"P"` or `"U"`, `pain_score` is 0.
- `chief_complaint` and `age` come from the record and never change.

`counter_gauss` is `ersim.rng.counter_gauss`. An observation is taken (and k increases by one) at: initial triage completion, retriage completion, direct escalation to acuity 1 before the exam, and visible deterioration after the exam start.

### 1.2 Actual durations

- Path tasks: `PathTask.duration`. Initial exam: `PatientRecord.exam_duration`.
- Triage and the n-th retriage (n = 0, 1, ...): `catalog[type].expected * lognormal_factor(seed, duration_sigma, "duration", pid, tid, n)` where `tid` is `"triage"` or `"retriage"` and `n` is 0 for triage.

### 1.3 Determinism

No randomness is drawn during a run except through the counter-based functions above, keyed by the instance seed.

## 2. Plug-in contracts

### 2.1 Triage rule

```python
class TriageRule(Protocol):
    def classify(self, obs: Observation) -> int: ...
    def retriage_intervals(self) -> dict[int, float]: ...
```

- `classify` must return an integer 1–5 (1 = most urgent). Any other return value raises `ValueError` from the simulator.
- `retriage_intervals` is called once when the simulator is created. It must contain the keys 1–5 (otherwise `ValueError`). A value `<= 0` means no retriage for that acuity.

### 2.2 Policy

```python
class Policy(Protocol):
    wake_on: frozenset[NoticeKind] | None
    def step(self, world: World, notices: list[Notice]) -> None: ...
```

- `wake_on` is optional. Missing or `None` means the policy wakes on every notice kind. `WAKEUP` always wakes the policy regardless of `wake_on`.
- `step` receives every notice published since the previous call, including kinds it did not subscribe to.
- `ranking` is optional: a list of `(pid, tid)` in the order the policy would start tasks, updated by `step`. The simulator ignores it; [replay videos](replay.md) use it to draw the waiting queue.

## 3. Running

```python
from ersim import run, Simulator

result = run(instance, triage, policy, mode="online")
```

- `mode` is `"online"`, `"observed"`, or `"omniscient"`.
- `Simulator(instance, triage, mode="online")` exposes the same loop for fine-grained control:
  - `sim.world` — the `World` handed to policies.
  - `sim.next_epoch(wake_on=None) -> list[Notice] | None` — advances time to the next decision point and returns the notices published since the previous return. Returns `None` when the run has finished. Raises `DeadlockError` (see 5.6).
  - `sim.result() -> RunResult`.
- `run` repeats `notices = sim.next_epoch(policy.wake_on)` / `policy.step(sim.world, notices)` until `next_epoch` returns `None`, then returns `sim.result()`.

## 4. What a policy sees and does (`World`)

### 4.1 Reads (all modes)

- `now() -> float`
- `mode -> str`
- `available_staff() -> dict[str, list[str]]` — on-duty, idle staff IDs by role (`"doctor"`, `"nurse"`), each list sorted.
- `staff_schedule() -> tuple[StaffMember, ...]`
- `task_catalog() -> Mapping[str, TaskType]`
- `patients() -> list[PatientView]` — arrived and not discharged, sorted by `pid`.
- `patient(pid) -> PatientView` — any arrived patient, including discharged. `KeyError` for a patient that has not arrived.
- `ready_tasks() -> list[TaskView]` — every task that is available for a patient who is not currently busy, whether or not enough staff are idle; sorted by `(pid, tid)`.
- `in_progress() -> list[RunningTaskView]` — sorted by `(pid, tid)`.

### 4.2 Actions

- `can_assign(pid, tid) -> bool`
- `assign(pid, tid) -> None` — starts the task now. Raises `AssignmentError` (a `ValueError`) if the patient is unknown, not arrived, discharged, busy, the task is not available for that patient, or not enough on-duty idle staff exist. On success, staff are taken immediately: the lowest IDs among idle on-duty staff of each required role.
- `request_wakeup(t) -> None` — the policy is called at time `t` even if nothing else happens. `ValueError` if `t <= now()`.

### 4.3 Mode-restricted reads

- `future_arrivals() -> list[FutureArrival]` — `"observed"` and `"omniscient"` only, otherwise `PermissionError`. Patients not yet arrived, sorted by arrival. Each has `pid`, `arrival`, `observation` (observation k = 0 computed from `stages[0]`), and `path` (tuple of `PathTaskView` with expected durations, state `"pending"`).
- `omniscient(pid) -> PatientRecord` — `"omniscient"` only, otherwise `PermissionError`. Works for any patient in the instance.

### 4.4 Views

- `PatientView`: `pid`, `arrival`, `status` (`PatientStatus.WAITING_TRIAGE`, `WAITING_EXAM`, `IN_TREATMENT`, `DISCHARGED`), `acuity: int | None` (None before any acuity is assigned), `observation: Observation | None` (latest; None before the first observation), `observed_at: float | None`, `current_task: RunningTaskView | None`, `retriage_due_at: float | None`, `path: tuple[PathTaskView, ...]` (empty before the exam completes), `deadline_at: float | None` (None until the exam completes, and for patients without a deadline).
- `TaskView`: `pid`, `tid`, `task_type`, `doctors`, `nurses`, `expected`.
- `RunningTaskView`: `pid`, `tid`, `task_type`, `start`, `elapsed`, `staff_ids`.
- `PathTaskView`: `tid`, `task_type`, `expected`, `preds`, `state` (`"pending"`, `"ready"`, `"running"`, `"done"`).

Views never expose disease, variant, true acuity, true stage, actual durations of unfinished tasks, or the deterioration schedule.

## 5. Behaviour

### 5.1 Time and events

- Discrete-event simulation. Events at the same time are applied in this order: staff shift change, task completion, lag completion, deterioration, retriage due, arrival, wakeup; ties within a kind by patient ID.
- A task assigned at time t with actual duration d completes at t + d. Staff and the patient are released at completion.

### 5.2 Notices

`Notice(time, kind, pid, data)`; `NoticeKind` members and `data`:

| kind | when | data |
| --- | --- | --- |
| `ARRIVED` | patient arrives | — |
| `TRIAGED` | initial triage completes | `acuity` |
| `RETRIAGE_DUE` | a retriage becomes available | — |
| `RETRIAGED` | retriage completes | `acuity` |
| `TASK_COMPLETED` | any task completes | `tid`, `task_type`, `duration` (actual) |
| `PATH_REVEALED` | initial exam completes | `deadline_at` |
| `TASK_READY` | a path task becomes available | `tid` |
| `DETERIORATED` | a deterioration becomes visible | `acuity` |
| `DISCHARGED` | last path task completes | — |
| `STAFF_CHANGED` | any shift starts or ends | — (`pid` is None) |
| `WAKEUP` | a requested wakeup time is reached | — (`pid` is None) |

A deterioration that is not visible (see 5.4) produces no notice.

### 5.3 Patient flow

1. On arrival the patient is `WAITING_TRIAGE` and task `"triage"` is available.
2. When triage completes: an observation is taken, `acuity = classify(obs)` (if the patient already has an acuity, the smaller number is kept), status `WAITING_EXAM`, task `"exam"` becomes available, and a retriage is scheduled (5.5).
3. When the exam starts: status `IN_TREATMENT`; any pending or scheduled retriage is cancelled.
4. When the exam completes: the path is revealed (`PATH_REVEALED`), `deadline_at` is fixed (5.7), and path tasks without predecessors become available (`TASK_READY`).
5. A path task becomes available when all its predecessors are done and each edge's lag has elapsed since that predecessor completed. Each newly available path task produces `TASK_READY`.
6. A patient runs at most one task at a time.
7. When the last path task completes the patient is `DISCHARGED`. A patient with an empty path is discharged when the exam completes.

### 5.4 Deterioration

- At `arrival + deterioration_at[i]` the patient moves from stage i to stage i+1, unless deterioration has stopped.
- Deterioration stops permanently when the patient's stabilization task starts; remaining deteriorations never happen.
- Before the exam starts (including before triage) and the new stage acuity is not 1: invisible. Nothing visible changes.
- Before the exam starts and the new stage acuity is 1: visible. An observation is taken, acuity becomes 1 directly without calling `classify`, `DETERIORATED` is published. If the patient was `WAITING_TRIAGE` and triage has not started, the triage task is removed and the patient becomes `WAITING_EXAM` with task `"exam"` available. If triage or retriage is running, it continues; its result can never raise the acuity number above 1.
- After the exam starts: always visible. An observation is taken, `classify` is called, acuity becomes `min(old, new)`, `DETERIORATED` is published.

### 5.5 Retriage

- Applies only to patients who have not started the exam.
- After an acuity is assigned or updated before the exam, the next retriage is scheduled at `now + interval[acuity]` if that interval is positive; any previously scheduled retriage is replaced.
- At that time task `"retriage"` becomes available and `RETRIAGE_DUE` is published. At most one retriage is pending per patient.
- When retriage completes: an observation is taken, acuity becomes `min(old, classify(obs))`, `RETRIAGED` is published, and the next retriage is scheduled.

### 5.6 Decision points, idling, deadlock, termination

- After all events at one time are applied, the policy is called if at least one published notice at that time is a kind in `wake_on`, or a requested wakeup is reached. Notices published at times when the policy was not called are delivered at the next call.
- A policy may finish `step` without assigning anything even if staff are idle.
- The run finishes when every patient in the instance has arrived and been discharged; `next_epoch` then returns `None`.
- If no task is running, no event remains, and some patient is not discharged, `next_epoch` raises `DeadlockError`.

### 5.7 Deadlines

Fixed and revealed when the exam completes. `anchor == "arrival"`: `arrival + minutes`. `anchor == "recognition"`: time the patient first received an acuity (triage completion or direct escalation) `+ minutes`.

### 5.8 Staff shifts

- A member is available only while on duty and idle.
- A member whose shift ends while busy finishes the task and is then unavailable.
- Every shift start or end time publishes one `STAFF_CHANGED` notice (one per time, not per member).

## 6. Output (`RunResult`)

- `mode`, `end_time` (time of the last discharge), `staff` (the schedule)
- `task_log: list[TaskLogEntry]` — `pid`, `tid`, `task_type`, `start`, `end`, `staff_ids`, in completion order.
- `patients: dict[int, PatientHistory]` — `arrival`, `triaged_at`, `first_doctor_at` (exam start), `stabilized_at` (stabilization task start), `discharged_at`, `deadline_at`, `acuity_history: list[tuple[float, int, int | None]]` of `(time, true_acuity, assigned_acuity)` recorded at arrival and whenever either value changes.
- `notices: list[Notice]` — every published notice in order.
- `epochs: list[float]` — times at which the policy was called.
- `to_dict()` — JSON-serialisable dictionary of all of the above.

## 7. Errors

`ersim.errors.AssignmentError(ValueError)`, `ersim.errors.DeadlockError(RuntimeError)`. Mode-restricted reads raise the built-in `PermissionError`.

## 8. Clarifications

- The simulation clock starts at 0. Shift boundaries at time 0 are the initial roster and publish no `STAFF_CHANGED`.
- `next_epoch` returns `None` as soon as the run has finished; the policy is not called at the last-discharge time. Notices published at that time are still in `RunResult.notices`. Calling `next_epoch` again keeps returning `None`.
- The `acuity` carried by `TRIAGED`, `RETRIAGED`, and `DETERIORATED` is the patient's acuity after the no-downgrade rule, not the raw `classify` output.
- After the exam starts, every deterioration publishes `DETERIORATED`, even when the acuity does not change.
- Direct escalation to acuity 1 counts as an acuity update for retriage scheduling, and as the recognition time for deadlines if it is the first acuity.
- `retriage_due_at` is the due time while a retriage is scheduled or pending, and `None` once it starts, when retriage is disabled for the current acuity, or after the exam starts. `RETRIAGE_DUE` is published once each time a retriage becomes pending; a due time reached while one is already pending publishes nothing.
- `classify` must return an `int` (not `bool`) in 1–5.
- `can_assign` never raises; it returns `False` for unknown patients and unknown task IDs. `patient(pid)` raises `KeyError` for unknown or not-yet-arrived patients.
- `available_staff()` always has both keys `"doctor"` and `"nurse"`.
- `staff_ids` lists doctors first, then nurses, each in ascending ID order.
- `PatientHistory.triaged_at` is the initial triage completion time (`None` if the patient never completed triage).
- A path task view is `"ready"` when it is available, `"pending"` before that (including during a lag), `"running"` while running, `"done"` after completion.
- `future_arrivals()` does not consume an observation index.
- `RunResult.to_dict()` keys: `mode`, `end_time`, `staff`, `task_log`, `patients`, `notices`, `epochs`.

## 9. Import locations

`ersim`: `run`, `Simulator`, `World`, `RunResult`. `ersim.notices`: `Notice`, `NoticeKind`. `ersim.views`: `PatientView`, `PatientStatus`, `TaskView`, `RunningTaskView`, `PathTaskView`, `FutureArrival`. `ersim.model`: instance types and `Observation`. `ersim.errors`: errors. `ersim.rng`: `counter_gauss`, `lognormal_factor`. `ersim.triage`: `TriageRule`. `ersim.policies`: `Policy`.

Triage rules live in `src/ersim/triage/` and scheduling policies in `src/ersim/policies/`, one module per rule or policy. See [CONTRIBUTING.md](../CONTRIBUTING.md).
