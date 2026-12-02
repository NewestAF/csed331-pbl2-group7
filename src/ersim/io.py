from __future__ import annotations

import json
from dataclasses import asdict

from .model import (
    Deadline,
    Edge,
    HarmCurve,
    HarmSegment,
    HarmWindow,
    Instance,
    PathTask,
    PatientHarm,
    PatientRecord,
    Shift,
    Stage,
    StaffMember,
    TaskType,
    Vitals,
)


def instance_to_dict(instance: Instance) -> dict:
    return {
        "seed": instance.seed,
        "duration_sigma": instance.duration_sigma,
        "obs_noise": dict(instance.obs_noise),
        "catalog": {name: asdict(t) for name, t in instance.catalog.items()},
        "staff": [asdict(s) for s in instance.staff],
        "patients": [_patient_to_dict(p) for p in instance.patients],
        "harm": [{"pid": pid, **asdict(h)} for pid, h in instance.harm.items()],
    }


def _patient_to_dict(p: PatientRecord) -> dict:
    d = asdict(p)
    d["offset"] = dict(p.offset)
    d["bias"] = dict(p.bias)
    return d


def instance_from_dict(d: dict) -> Instance:
    return Instance(
        catalog={name: TaskType(**t) for name, t in d["catalog"].items()},
        staff=tuple(
            StaffMember(s["id"], s["role"], tuple(Shift(**x) for x in s["shifts"])) for s in d["staff"]
        ),
        patients=tuple(_patient_from_dict(p) for p in d["patients"]),
        seed=d["seed"],
        obs_noise=dict(d["obs_noise"]),
        duration_sigma=d["duration_sigma"],
        harm={h["pid"]: _harm_from_dict(h) for h in d.get("harm", [])},
    )


def _harm_from_dict(h: dict) -> PatientHarm:
    c = h["curve"]
    window = c["window"]
    return PatientHarm(
        HarmCurve(
            tuple(c["milestones"]),
            tuple(HarmSegment(**s) for s in c["segments"]),
            tuple(c["stage_multipliers"]),
            None if window is None else HarmWindow(**window),
        ),
        h["grace_multiplier"],
    )


def _patient_from_dict(p: dict) -> PatientRecord:
    deadline = p["deadline"]
    return PatientRecord(
        pid=p["pid"],
        arrival=p["arrival"],
        chief_complaint=p["chief_complaint"],
        age=p["age"],
        disease=p["disease"],
        variant=p["variant"],
        stages=tuple(Stage(s["acuity"], Vitals(**s["vitals"])) for s in p["stages"]),
        deterioration_at=tuple(p["deterioration_at"]),
        exam_duration=p["exam_duration"],
        path=tuple(
            PathTask(t["tid"], t["task_type"], t["duration"], tuple(Edge(**e) for e in t["preds"]))
            for t in p["path"]
        ),
        stabilization=p["stabilization"],
        deadline=None if deadline is None else Deadline(**deadline),
        offset=dict(p["offset"]),
        bias=dict(p["bias"]),
    )


def save_instance(instance: Instance, path) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(instance_to_dict(instance), f)


def load_instance(path) -> Instance:
    with open(path, encoding="utf-8") as f:
        return instance_from_dict(json.load(f))
