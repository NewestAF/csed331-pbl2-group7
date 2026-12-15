# Instance Generator and Instance Files

This document is the contract for turning a scenario specification (a JSON data file) into a simulator `Instance`, and for saving and loading instances as JSON. Tests are written against this document. The simulator contract is in [contract.md](contract.md).

All times are minutes. Numbers in the bundled specification are mock values checked for plausibility; sources are in [data-sources.md](data-sources.md).

## 1. Random draws

Every random duration in this document is drawn as `mean * exp(sigma * Z - sigma^2 / 2)` with `Z` standard normal, so its expected value is `mean`. `sigma = 0` gives exactly `mean`. This document calls this a *lognormal draw with (mean, sigma)*.

## 2. Specification file

A JSON object with these keys.

### 2.1 `catalog`

`{task_type: {"doctors": int, "nurses": int, "expected": float, "sigma": float}}`. Must contain `"triage"`, `"exam"`, `"retriage"`. `expected` is shown to policies and is the mean of the actual duration; `sigma` is the spread of the actual duration.

### 2.2 `roster`

`{"period": float, "blocks": [{"start": float, "end": float, "doctors": int, "nurses": int}, ...]}`. Blocks are given within one period (normally 1440, one day) and repeat every period. Each block occurrence creates `doctors` doctors and `nurses` nurses who are on duty exactly for that occurrence.

### 2.3 `arrivals`

`{"period": float, "rates": [float, ...]}` — the period is split into `len(rates)` equal slots; `rates[i]` is the arrival rate in patients per hour during slot i. The pattern repeats every period.

### 2.4 `obs_noise`, `offset_sd`

`{field: float}` for fields `sbp`, `hr`, `rr`, `spo2`, `temp`, `pain`. `obs_noise` is the per-observation noise passed to the instance. `offset_sd` is the standard deviation of each patient's personal offset. Missing fields mean 0.

### 2.5 `diseases`

`{disease: {"weight": float, "age": [min, max], "variants": {variant: VariantSpec}}}`. Disease weights are relative (they need not sum to 1). Ages are integers drawn uniformly from the inclusive range.

`VariantSpec`:

- `weight` — relative weight within the disease.
- `stages` — list of `{"acuity": int, "vitals": {"avpu", "sbp", "hr", "rr", "spo2", "temp", "pain"}}`. The patient starts in the first stage.
- `deterioration` — list of `{"mean": float, "sigma": float}`, one per transition, `len == len(stages) - 1`. Transition i happens a lognormal draw after transition i-1 (or after arrival for i = 0).
- `path` — list of `{"tid": str, "task_type": str, "preds": [{"pred": str, "lag": null | {"mean": float, "sigma": float}}]}`. A `null` lag is 0. A non-null lag is a lognormal draw per patient.
- `stabilization` — a path `tid` or `null`.
- `deadline` — `{"anchor": "arrival" | "recognition", "minutes": float}` or `null`.
- `complaints` — `{"typical": [code, ...], "atypical": [code, ...]}`. `typical` is non-empty.
- `atypical_bias` — `{field: float}` added to observations of atypical patients.
- `harm` — optional; the hidden harm curve ([harm.md](harm.md)). `{"milestones": [tid, ...], "segments": [{"grace": float, "slope": float}, ...], "stage_multipliers": [float, ...], "window": null | {"milestone": tid, "minutes": float, "lump": float}}`. A variant without `harm` gives its patients no harm entry.

### 2.6 `grace_multiplier`

Optional `{"sd": float}`. Each patient with a harm entry gets `grace_multiplier = 1 + sd * |Z|`. Missing means `sd = 0`, so every multiplier is 1.

### 2.7 Validation

`load_spec` / `parse_spec` raise `ValueError` when: a common task type is missing from the catalog; a path uses a task type not in the catalog; a path `tid` is `"triage"`, `"exam"`, `"retriage"` or duplicated within a variant; a `pred` names no task of the same variant; a path has a cycle; `stabilization` is not a `tid` of the path; `len(deterioration) != len(stages) - 1`; `typical` complaints are empty; a weight is negative or all weights in a group are zero; in `harm`, a milestone is not a path `tid` or is repeated, `len(segments) != len(milestones) + 1`, `len(stage_multipliers) != len(stages)`, a grace, slope, multiplier or lump is negative, or the window milestone is not one of the milestones.

## 3. Generating

```python
from ersim.generator import GeneratorConfig, generate, load_spec, parse_spec

spec = load_spec("data/mock_spec.json")
instance = generate(spec, GeneratorConfig(seed=1))
```

`GeneratorConfig` fields and defaults:

| field | default | meaning |
| --- | --- | --- |
| `seed` | `0` | the only source of randomness; also becomes `Instance.seed` |
| `horizon` | `1440.0` | arrivals happen in `[0, horizon)` |
| `rate_scale` | `1.0` | multiplies every arrival rate |
| `atypical_rate` | `0.0` | probability that a patient of a variant with a non-empty `atypical` list is atypical |
| `noise_scale` | `1.0` | multiplies `obs_noise` and `offset_sd` |
| `sigma_scale` | `1.0` | multiplies every duration sigma (catalog, deterioration, lags); `0` makes every actual duration equal its mean |
| `roster_until` | `None` | roster is generated for `[0, roster_until)`; `None` means `horizon + 1440` |

Rules:

- **Determinism.** The same spec and the same config give an `Instance` equal under `==`. Different seeds give different instances (for any non-trivial spec).
- **Arrivals.** Non-homogeneous Poisson process with the piecewise-constant rate from `arrivals`, scaled by `rate_scale`, on `[0, horizon)`. A slot with rate 0 gets no arrivals. Patients are numbered `1, 2, ...` in arrival order; `PatientRecord.arrival` is strictly increasing in `pid` (ties are impossible in practice; if two draws coincide the later pid still comes later).
- **Disease and variant.** Drawn independently per patient from the weights. `PatientRecord.disease` and `variant` are the spec keys.
- **Stages.** Copied from the variant. `deterioration_at[i]` is the cumulative sum of the first i+1 transition draws.
- **Exam duration.** Lognormal draw with `catalog["exam"]` `expected` and `sigma * sigma_scale`.
- **Path.** One `PathTask` per path entry, in spec order, with `duration` a lognormal draw from its task type, and `preds` as `Edge(pred, lag)` with the drawn lag.
- **Complaint and bias.** A patient is atypical with probability `atypical_rate` if the variant has atypical complaints, otherwise never. Atypical patients get a complaint drawn uniformly from `atypical` and `bias = atypical_bias`; others get a complaint drawn uniformly from `typical` and an empty bias.
- **Offset.** `offset[f] = offset_sd[f] * noise_scale * Z` for each field with a non-zero sd.
- **Harm.** For a variant with `harm`, `Instance.harm[pid] = PatientHarm(HarmCurve(...), grace_multiplier)` with the curve copied from the spec. Harm parameters are not affected by `sigma_scale` or `noise_scale`.
- **Instance fields.** `catalog` is converted to `TaskType`s; `obs_noise` is the spec's scaled by `noise_scale`; `duration_sigma` is `catalog["triage"]["sigma"] * sigma_scale`.
- **Roster.** Block occurrences are expanded in order of start time (ties by spec order); within an occurrence doctors are created before nurses. Doctor IDs are `D001, D002, ...` and nurse IDs `N001, N002, ...`, numbered in that order. Occurrences that start at or after `roster_until` are not created; one that crosses it is kept whole. Each occurrence creates its own staff members, each with exactly one shift (the occurrence); no member spans occurrences. `Instance.staff` lists members in creation order.

## 4. Instance files

```python
from ersim.io import instance_to_dict, instance_from_dict, save_instance, load_instance
```

- `instance_to_dict(instance) -> dict` — JSON-serialisable.
- `instance_from_dict(d) -> Instance` — inverse: `instance_from_dict(instance_to_dict(x)) == x` for every instance.
- `save_instance(instance, path)`, `load_instance(path)` — the same through a UTF-8 JSON file.

## 5. Command line

```
python -m ersim.generate --spec data/mock_spec.json --seed 1 --out instance.json [--horizon 1440] [--rate-scale 1.0] [--atypical-rate 0.0] [--noise-scale 1.0] [--sigma-scale 1.0]
```

Writes the generated instance with `save_instance` and exits with status 0.

## 6. Bundled specification

`data/mock_spec.json` covers the 13 diseases and 22 variants of the design, with mock numbers. Every variant has a harm curve. It must pass validation, and generating from it with default config must give an instance that the simulator accepts.
