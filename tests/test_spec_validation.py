from __future__ import annotations

import pytest

from ersim.generator import parse_spec
from gen_helpers import make_harm, make_spec, make_variant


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


def with_harm(**overrides) -> dict:
    return make_spec(make_variant(harm=make_harm(**overrides)))


def test_spec_with_harm_is_accepted():
    parse_spec(with_harm())


def test_harm_milestone_not_in_path_is_rejected():
    rejects(with_harm(milestones=["draw", "missing"], window=None))


def test_repeated_harm_milestone_is_rejected():
    rejects(with_harm(milestones=["draw", "draw"]))


def test_harm_segment_count_not_one_more_than_milestones_is_rejected():
    rejects(with_harm(segments=[{"grace": 30.0, "slope": 1.0}, {"grace": 0.0, "slope": 0.0}]))


def test_harm_stage_multiplier_count_not_equal_to_stages_is_rejected():
    rejects(with_harm(stage_multipliers=[1.0, 1.5]))


@pytest.mark.parametrize("overrides", [
    {"segments": [{"grace": -1.0, "slope": 1.0}, {"grace": 20.0, "slope": 2.0}, {"grace": 0.0, "slope": 0.0}]},
    {"segments": [{"grace": 30.0, "slope": -1.0}, {"grace": 20.0, "slope": 2.0}, {"grace": 0.0, "slope": 0.0}]},
    {"stage_multipliers": [1.0, -1.5, 2.0]},
    {"window": {"milestone": "draw", "minutes": 60.0, "lump": -5.0}},
], ids=["grace", "slope", "multiplier", "lump"])
def test_negative_harm_parameter_is_rejected(overrides):
    rejects(with_harm(**overrides))


def test_harm_window_milestone_not_among_milestones_is_rejected():
    rejects(with_harm(window={"milestone": "scan", "minutes": 60.0, "lump": 5.0}))
