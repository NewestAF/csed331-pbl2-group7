# Harm

This document is the contract for the cumulative harm of each patient: the hidden loss used to evaluate scheduling. Tests are written against this document. Instances are described in [contract.md](contract.md), and the generator that fills the harm parameters in [generator.md](generator.md).

Harm is computed after a run from the instance and the run result. The simulator does not know it, so it cannot influence any decision. Other metrics (waiting times, KTAS compliance, length of stay) are not part of this package.

## 1. Parameters

Defined in `ersim.model`:

- `HarmSegment(grace, slope)` — `grace` minutes of no harm, then harm at `slope` per minute.
- `HarmWindow(milestone, minutes, lump)` — a treatment window that closes `minutes` after arrival.
- `HarmCurve(milestones, segments, stage_multipliers, window=None)`
  - `milestones: tuple[str, ...]` — path task IDs.
  - `segments: tuple[HarmSegment, ...]` — `len(segments) == len(milestones) + 1`.
  - `stage_multipliers: tuple[float, ...]` — one per stage of the patient (`len == len(stages)`).
  - `window: HarmWindow | None` — `window.milestone` is one of `milestones`.
- `PatientHarm(curve, grace_multiplier=1.0)` — `grace_multiplier >= 1` multiplies every `grace` of the curve for this patient.

`Instance.harm` maps `pid` to `PatientHarm`. A patient without an entry has harm 0.

## 2. Definition

For one patient with arrival `a` and discharge `d`, harm is the integral of a harm rate over `[a, d]`, plus the lump of a closed window.

- **Milestone start.** A milestone is passed when its task starts (`TaskLogEntry.start`).
- **Current segment.** At time `t` the current segment index `k` is the number of milestones that started at or before `t`. Segment `k` starts at `s_k`: `s_0 = a`, and `s_k` is the start of the k-th milestone in time order. Milestones are counted, not matched to their position in `milestones`.
- **Current stage.** The patient is in stage `i` from `a + deterioration_at[i-1]` (stage 0 from `a`). A transition at time `x` happens only if `x <= stabilized_at` (the start of the stabilization task) or the patient has no stabilization task start; otherwise the patient stays in the last stage reached. This matches the simulator.
- **Rate.** At time `t` in segment `k` and stage `i`, the rate is `0` while `t < s_k + grace_k * grace_multiplier`, and `slope_k * stage_multipliers[i]` afterwards.
- **Window.** With `close = a + window.minutes`: if the window milestone starts after `close` (strictly), the harm increases by `lump` at `close`, and the rate is `0` from `close` until that milestone starts. If it starts at or before `close`, the window has no effect. A window milestone that never starts is treated as starting after `close`: the lump is added and the rate stays `0` from `close` to the end. A window that would close after the end of integration has no effect.
- **End.** Integration stops at the patient's `discharged_at`; if the patient was not discharged, at the run's `end_time`.

All quantities are exact piecewise-linear integrals, not time-stepped approximations.

## 3. Interface

```python
from ersim.harm import compute_harm

harm = compute_harm(instance, result)
```

- `compute_harm(instance, result) -> dict[int, float]` — harm of every patient in `instance.patients`, by `pid`.

## 4. Data authoring rules

These are rules for the specification data, not checked by code:

- The first segment's grace is at least the KTAS target time of the patient's initial true acuity.
- The segment after the stabilization milestone has slope 0 or close to 0.
