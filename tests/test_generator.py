from __future__ import annotations

import math
import statistics

import pytest

from ersim.model import Deadline, Edge, PathTask, Shift, Stage, StaffMember, TaskType, Vitals
from gen_helpers import exact, generate_from, make_harm, make_spec, make_variant

BUSY_ARRIVALS = {"period": 1440.0, "rates": [30.0, 0.0, 60.0, 30.0]}


def test_same_spec_and_config_give_equal_instances_with_config_seed():
    spec = make_spec()
    first = generate_from(spec, seed=5, atypical_rate=0.5)
    second = generate_from(spec, seed=5, atypical_rate=0.5)
    assert first == second
    assert first.seed == 5


def test_different_seeds_give_different_instances():
    spec = make_spec()
    assert generate_from(spec, seed=1) != generate_from(spec, seed=2)


def test_arrivals_lie_in_zero_to_horizon():
    instance = generate_from(make_spec(arrivals={"period": 1440.0, "rates": [60.0]}), seed=3, horizon=500.0)
    arrivals = [p.arrival for p in instance.patients]
    assert arrivals
    assert all(0.0 <= t < 500.0 for t in arrivals)


def test_patients_are_numbered_from_one_in_strictly_increasing_arrival_order():
    instance = generate_from(make_spec(), seed=4)
    assert [p.pid for p in instance.patients] == list(range(1, len(instance.patients) + 1))
    arrivals = [p.arrival for p in instance.patients]
    assert all(a < b for a, b in zip(arrivals, arrivals[1:]))


def test_zero_rate_slot_gets_no_arrivals_in_any_period():
    instance = generate_from(make_spec(arrivals=BUSY_ARRIVALS), seed=6, horizon=2880.0)
    phases = [p.arrival % 1440.0 for p in instance.patients]
    assert not [t for t in phases if 360.0 <= t < 720.0]
    assert [p for p in instance.patients if p.arrival >= 1440.0]
    assert [t for t in phases if 720.0 <= t < 1080.0]


def test_arrival_count_matches_piecewise_rate_scaled_by_rate_scale():
    spec = make_spec(arrivals=BUSY_ARRIVALS)
    expected = (30.0 + 0.0 + 60.0 + 30.0) * 6.0
    base = len(generate_from(spec, seed=7).patients)
    halved = len(generate_from(spec, seed=7, rate_scale=0.5).patients)
    assert abs(base - expected) <= 0.2 * expected
    assert abs(halved - expected / 2) <= 0.2 * expected / 2


def test_disease_and_variant_are_drawn_only_from_positive_weights_in_proportion():
    single = make_variant()
    spec = make_spec(arrivals=BUSY_ARRIVALS, diseases={
        "a": {"weight": 1.0, "age": [40, 80],
              "variants": {"a1": make_variant(weight=2.0), "a2": make_variant(weight=0.0)}},
        "b": {"weight": 3.0, "age": [40, 80], "variants": {"b1": single}},
        "c": {"weight": 0.0, "age": [40, 80], "variants": {"c1": single}},
    })
    patients = generate_from(spec, seed=8).patients
    pairs = {(p.disease, p.variant) for p in patients}
    assert pairs == {("a", "a1"), ("b", "b1")}
    share_b = sum(p.disease == "b" for p in patients) / len(patients)
    assert 0.65 <= share_b <= 0.85


def test_age_is_an_integer_drawn_from_the_inclusive_range():
    spec = make_spec(diseases={"chest": {"weight": 1.0, "age": [40, 42], "variants": {"main": make_variant()}}})
    ages = [p.age for p in generate_from(spec, seed=9).patients]
    assert all(isinstance(a, int) for a in ages)
    assert set(ages) == {40, 41, 42}


def test_stages_are_copied_from_the_variant():
    variant = make_variant()
    expected = tuple(Stage(s["acuity"], Vitals(**s["vitals"])) for s in variant["stages"])
    for p in exact(make_spec(variant), seed=10).patients:
        assert p.stages == expected


def test_deterioration_at_is_cumulative_sum_of_transition_means_when_sigma_scale_is_zero():
    for p in exact(make_spec(), seed=11).patients:
        assert p.deterioration_at == (30.0, 75.0)


def test_exam_duration_equals_catalog_expected_when_sigma_scale_is_zero():
    for p in exact(make_spec(), seed=12).patients:
        assert p.exam_duration == 10.0


def test_path_follows_spec_order_with_expected_durations_and_lags_when_sigma_scale_is_zero():
    expected = (
        PathTask("draw", "lab", 20.0, ()),
        PathTask("scan", "ct", 30.0, (Edge("draw", 15.0),)),
        PathTask("treat", "lab", 20.0, (Edge("draw", 0.0), Edge("scan", 0.0))),
    )
    for p in exact(make_spec(), seed=13).patients:
        assert p.path == expected


def test_durations_lags_and_deterioration_vary_with_positive_sigma_and_keep_their_mean():
    patients = generate_from(make_spec(arrivals=BUSY_ARRIVALS), seed=14).patients
    exams = [p.exam_duration for p in patients]
    draws = [p.path[0].duration for p in patients]
    lags = [p.path[1].preds[0].lag for p in patients]
    first_transitions = [p.deterioration_at[0] for p in patients]
    for values in (exams, draws, lags, first_transitions):
        assert len(set(values)) > 1
    assert statistics.mean(exams) == pytest.approx(10.0, rel=0.1)
    assert statistics.mean(draws) == pytest.approx(20.0, rel=0.1)
    assert statistics.mean(lags) == pytest.approx(15.0, rel=0.1)
    assert all(p.path[2].preds == (Edge("draw", 0.0), Edge("scan", 0.0)) for p in patients)
    assert all(a < b for p in patients for a, b in zip(p.deterioration_at, p.deterioration_at[1:]))


def test_stabilization_and_deadline_are_taken_from_the_variant():
    spec = make_spec(diseases={"chest": {"weight": 1.0, "age": [40, 80], "variants": {
        "with": make_variant(deadline={"anchor": "recognition", "minutes": 90.0}),
        "without": make_variant(stabilization=None, deadline=None),
    }}})
    patients = exact(spec, seed=15).patients
    assert {p.variant for p in patients} == {"with", "without"}
    for p in patients:
        if p.variant == "with":
            assert p.stabilization == "treat"
            assert p.deadline == Deadline("recognition", 90.0)
        else:
            assert p.stabilization is None
            assert p.deadline is None


def test_atypical_rate_zero_gives_uniform_typical_complaints_and_empty_bias():
    patients = exact(make_spec(), seed=16, atypical_rate=0.0).patients
    assert {p.chief_complaint for p in patients} == {"chest_pain", "dyspnea"}
    assert all(dict(p.bias) == {} for p in patients)


def test_atypical_rate_one_gives_atypical_complaint_and_atypical_bias():
    patients = exact(make_spec(), seed=17, atypical_rate=1.0).patients
    assert all(p.chief_complaint == "fatigue" for p in patients)
    assert all(dict(p.bias) == {"hr": -10.0} for p in patients)


def test_variant_without_atypical_complaints_is_never_atypical():
    variant = make_variant(complaints={"typical": ["chest_pain"], "atypical": []})
    patients = exact(make_spec(variant), seed=18, atypical_rate=1.0).patients
    assert all(p.chief_complaint == "chest_pain" for p in patients)
    assert all(dict(p.bias) == {} for p in patients)


def test_offset_is_zero_when_noise_scale_is_zero():
    for p in exact(make_spec(), seed=19).patients:
        assert all(v == 0.0 for v in p.offset.values())


def test_offset_is_drawn_only_for_fields_with_nonzero_sd_with_that_spread():
    spec = make_spec(arrivals=BUSY_ARRIVALS, offset_sd={"hr": 5.0, "sbp": 0.0})
    patients = generate_from(spec, seed=20).patients
    assert all(set(p.offset) <= {"hr"} for p in patients)
    hr = [p.offset.get("hr", 0.0) for p in patients]
    assert 4.0 <= statistics.pstdev(hr) <= 6.0


def test_instance_catalog_is_converted_to_task_types():
    instance = exact(make_spec(), seed=21)
    assert dict(instance.catalog) == {
        "triage": TaskType("triage", 0, 1, 5.0),
        "exam": TaskType("exam", 1, 0, 10.0),
        "retriage": TaskType("retriage", 0, 1, 3.0),
        "lab": TaskType("lab", 0, 1, 20.0),
        "ct": TaskType("ct", 0, 0, 30.0),
    }


def test_instance_obs_noise_and_duration_sigma_are_scaled():
    instance = generate_from(make_spec(), seed=22, noise_scale=0.5, sigma_scale=0.5)
    noise = {f: instance.obs_noise.get(f, 0.0) for f in ("sbp", "hr", "rr", "spo2", "temp", "pain")}
    assert noise == {"sbp": 2.0, "hr": 1.0, "rr": 0.0, "spo2": 0.0, "temp": 0.0, "pain": 0.0}
    assert instance.duration_sigma == pytest.approx(0.15)


def test_roster_orders_occurrences_by_start_then_spec_order_and_numbers_ids():
    roster = {"period": 1440.0, "blocks": [
        {"start": 480.0, "end": 960.0, "doctors": 1, "nurses": 0},
        {"start": 0.0, "end": 480.0, "doctors": 1, "nurses": 2},
        {"start": 480.0, "end": 900.0, "doctors": 1, "nurses": 1},
    ]}
    instance = exact(make_spec(roster=roster), seed=23, roster_until=1440.0)
    assert instance.staff == (
        StaffMember("D001", "doctor", (Shift(0.0, 480.0),)),
        StaffMember("N001", "nurse", (Shift(0.0, 480.0),)),
        StaffMember("N002", "nurse", (Shift(0.0, 480.0),)),
        StaffMember("D002", "doctor", (Shift(480.0, 960.0),)),
        StaffMember("D003", "doctor", (Shift(480.0, 900.0),)),
        StaffMember("N003", "nurse", (Shift(480.0, 900.0),)),
    )


def test_roster_repeats_each_period_until_horizon_plus_one_day_keeping_crossing_occurrence_whole():
    roster = {"period": 1440.0, "blocks": [
        {"start": 0.0, "end": 600.0, "doctors": 1, "nurses": 0},
        {"start": 1000.0, "end": 1400.0, "doctors": 0, "nurses": 1},
    ]}
    instance = exact(make_spec(roster=roster), seed=24, horizon=1100.0)
    assert instance.staff == (
        StaffMember("D001", "doctor", (Shift(0.0, 600.0),)),
        StaffMember("N001", "nurse", (Shift(1000.0, 1400.0),)),
        StaffMember("D002", "doctor", (Shift(1440.0, 2040.0),)),
        StaffMember("N002", "nurse", (Shift(2440.0, 2840.0),)),
    )


HARMED_SPEC = make_spec(arrivals=BUSY_ARRIVALS, diseases={"chest": {"weight": 1.0, "age": [40, 80], "variants": {
    "harmed": make_variant(harm=make_harm()),
    "plain": make_variant(),
}}})


def test_harm_curve_is_copied_for_variants_with_harm_and_absent_for_variants_without():
    from ersim.model import HarmCurve, HarmSegment, HarmWindow

    instance = exact(HARMED_SPEC, seed=25)
    expected = HarmCurve(
        ("draw", "treat"),
        (HarmSegment(30.0, 1.0), HarmSegment(20.0, 2.0), HarmSegment(0.0, 0.0)),
        (1.0, 1.5, 2.0),
        HarmWindow("draw", 60.0, 5.0),
    )
    assert {p.variant for p in instance.patients} == {"harmed", "plain"}
    assert set(instance.harm) == {p.pid for p in instance.patients if p.variant == "harmed"}
    assert all(h.curve == expected for h in instance.harm.values())


def test_grace_multiplier_is_one_without_the_spec_key():
    instance = generate_from(HARMED_SPEC, seed=26)
    assert instance.harm
    assert all(h.grace_multiplier == 1.0 for h in instance.harm.values())


def test_grace_multiplier_is_one_plus_sd_times_absolute_normal_draw():
    spec = make_spec(arrivals=BUSY_ARRIVALS, variant=make_variant(harm=make_harm()), grace_multiplier={"sd": 0.5})
    values = [h.grace_multiplier for h in generate_from(spec, seed=27).harm.values()]
    assert all(v >= 1.0 for v in values)
    assert len(set(values)) > 1
    assert statistics.mean(values) == pytest.approx(1.0 + 0.5 * (2.0 / math.pi) ** 0.5, abs=0.05)


def test_harm_parameters_are_unaffected_by_sigma_scale_and_noise_scale():
    spec = dict(HARMED_SPEC, grace_multiplier={"sd": 0.5})
    base = generate_from(spec, seed=28)
    scaled = generate_from(spec, seed=28, sigma_scale=2.0, noise_scale=0.5)
    assert base.harm
    assert scaled.harm == base.harm
