from __future__ import annotations

import pytest

from ersim.generator import parse_spec
from gen_helpers import make_spec, make_variant


def path_with(*entries) -> list[dict]:
    return [{"tid": tid, "task_type": "lab", "preds": [{"pred": p, "lag": None} for p in preds]}
            for tid, preds in entries]


def rejects(spec: dict) -> None:
    with pytest.raises(ValueError):
        parse_spec(spec)


def test_reference_spec_is_accepted():
    parse_spec(make_spec())


def test_missing_common_task_type_is_rejected():
    spec = make_spec()
    del spec["catalog"]["retriage"]
    rejects(spec)


def test_path_task_type_not_in_catalog_is_rejected():
    variant = make_variant(path=[{"tid": "draw", "task_type": "mri", "preds": []}], stabilization=None)
    rejects(make_spec(variant))


def test_path_tid_equal_to_common_task_is_rejected():
    variant = make_variant(path=path_with(("exam", ())), stabilization=None)
    rejects(make_spec(variant))


def test_duplicate_path_tid_is_rejected():
    variant = make_variant(path=path_with(("draw", ()), ("draw", ())), stabilization=None)
    rejects(make_spec(variant))


def test_pred_naming_no_task_of_the_variant_is_rejected():
    variant = make_variant(path=path_with(("draw", ("missing",))), stabilization=None)
    rejects(make_spec(variant))


def test_path_cycle_is_rejected():
    variant = make_variant(path=path_with(("a", ("b",)), ("b", ("a",))), stabilization=None)
    rejects(make_spec(variant))


def test_stabilization_not_in_path_is_rejected():
    rejects(make_spec(make_variant(stabilization="missing")))


def test_deterioration_length_not_one_less_than_stages_is_rejected():
    rejects(make_spec(make_variant(deterioration=[{"mean": 30.0, "sigma": 0.5}])))


def test_empty_typical_complaints_are_rejected():
    rejects(make_spec(make_variant(complaints={"typical": [], "atypical": ["fatigue"]})))


def test_negative_weight_is_rejected():
    spec = make_spec()
    spec["diseases"]["other"] = {"weight": -1.0, "age": [20, 30], "variants": {"v": make_variant()}}
    rejects(spec)


def test_all_zero_weights_in_a_group_are_rejected():
    spec = make_spec(diseases={"chest": {"weight": 1.0, "age": [40, 80], "variants": {
        "v1": make_variant(weight=0.0), "v2": make_variant(weight=0.0)}}})
    rejects(spec)
