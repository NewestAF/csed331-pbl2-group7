from __future__ import annotations

import dataclasses
import json

from ersim.io import instance_from_dict, instance_to_dict, load_instance, save_instance
from ersim.model import Deadline, Edge, Instance, PathTask, PatientRecord, Shift, Stage, StaffMember, TaskType, Vitals


def handmade_instance() -> Instance:
    catalog = {
        "triage": TaskType("triage", 0, 1, 5.0),
        "exam": TaskType("exam", 1, 0, 10.0),
        "retriage": TaskType("retriage", 0, 1, 3.0),
        "xray": TaskType("xray", 0, 0, 15.5),
    }
    staff = (
        StaffMember("D001", "doctor", (Shift(0.0, 480.0), Shift(1440.0, 1920.0))),
        StaffMember("N001", "nurse", (Shift(0.0, 720.0),)),
    )
    stages = (Stage(3, Vitals("A", 130.0, 95.0, 18.0, 97.0, 36.8, 6.0)),
              Stage(1, Vitals("V", 85.0, 130.0, 28.0, 89.0, 38.9, 3.0)))
    full = PatientRecord(
        pid=1, arrival=12.25, chief_complaint="chest_pain", age=61, disease="acs", variant="stemi",
        stages=stages, deterioration_at=(42.5,), exam_duration=11.75,
        path=(PathTask("film", "xray", 14.0), PathTask("read", "exam", 6.5, (Edge("film", 3.25),))),
        stabilization="read", deadline=Deadline("recognition", 90.0),
        offset={"hr": 2.5}, bias={"sbp": -7.0},
    )
    bare = PatientRecord(
        pid=2, arrival=30.0, chief_complaint="fatigue", age=35, disease="minor", variant="simple",
        stages=stages[:1], deterioration_at=(), exam_duration=9.0, path=(),
    )
    return Instance(catalog=catalog, staff=staff, patients=(full, bare), seed=7,
                    obs_noise={"hr": 1.5, "temp": 0.1}, duration_sigma=0.2)


def test_dict_round_trip_restores_an_equal_instance():
    instance = handmade_instance()
    assert instance_from_dict(instance_to_dict(instance)) == instance


def test_save_and_load_through_utf8_json_file(tmp_path):
    instance = handmade_instance()
    patient = dataclasses.replace(instance.patients[0], chief_complaint="douleur_thoracique_" + chr(0xE9))
    instance = dataclasses.replace(instance, patients=(patient,) + instance.patients[1:])
    path = tmp_path / "instance.json"
    save_instance(instance, str(path))
    json.loads(path.read_bytes().decode("utf-8"))
    assert load_instance(str(path)) == instance


def test_dict_round_trip_keeps_harm_entries():
    from ersim.model import HarmCurve, HarmSegment, HarmWindow, PatientHarm

    segments = (HarmSegment(45.0, 0.5), HarmSegment(15.25, 1.75), HarmSegment(0.0, 0.0))
    harm = {
        1: PatientHarm(HarmCurve(("film", "read"), segments, (1.0, 2.5), HarmWindow("film", 60.0, 12.5)), 1.375),
        2: PatientHarm(HarmCurve((), (HarmSegment(120.0, 0.1),), (1.0,))),
    }
    instance = dataclasses.replace(handmade_instance(), harm=harm)
    data = instance_to_dict(instance)
    json.dumps(data)
    assert instance_from_dict(data) == instance
