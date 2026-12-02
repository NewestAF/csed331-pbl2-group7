from __future__ import annotations

import dataclasses

import pytest

from conftest import make_instance, make_patient, make_stage, path_task
from ersim import run
from ersim.generator import GeneratorConfig, generate, load_spec
from ersim.harm import compute_harm
from ersim.model import HarmCurve, HarmSegment, HarmWindow, PatientHarm
from ersim.result import PatientHistory, RunResult, TaskLogEntry
from test_mock_spec import MOCK_SPEC, ConstantTriage, Greedy

PATH = (
    path_task("m1", "draw", 10.0),
    path_task("m2", "meds", 10.0),
    path_task("treat", "stab", 10.0),
)


def patient(pid=1, arrival=0.0, acuities=(3,), deterioration_at=(), stabilization=None):
    return make_patient(pid=pid, arrival=arrival, stages=[make_stage(a) for a in acuities],
                        deterioration_at=deterioration_at, path=PATH, stabilization=stabilization)


def curve(segments, milestones=(), multipliers=(1.0,), window=None):
    return HarmCurve(tuple(milestones), tuple(HarmSegment(g, s) for g, s in segments),
                     tuple(multipliers), window)


def instance_with(records, harm):
    return dataclasses.replace(make_instance(records), harm=harm)


def entry(pid, tid, start, end=None):
    return TaskLogEntry(pid, tid, tid, start, start + 5.0 if end is None else end, ())


def run_result(histories, task_log=(), end_time=None):
    if end_time is None:
        end_time = max(h.discharged_at or 0.0 for h in histories.values())
    return RunResult(mode="online", end_time=end_time, staff=(), task_log=list(task_log),
                     patients=histories, notices=[], epochs=[])


def single(harm, discharged_at, task_log=(), arrival=0.0, stabilized_at=None, end_time=None, **record):
    instance = instance_with([patient(arrival=arrival, **record)], {1: harm})
    history = PatientHistory(arrival=arrival, stabilized_at=stabilized_at, discharged_at=discharged_at)
    return compute_harm(instance, run_result({1: history}, task_log, end_time))[1]


def test_patient_without_harm_entry_has_zero_harm():
    instance = instance_with([patient(1), patient(2)], {1: PatientHarm(curve([(0.0, 1.0)]))})
    histories = {1: PatientHistory(arrival=0.0, discharged_at=50.0),
                 2: PatientHistory(arrival=0.0, discharged_at=50.0)}
    harm = compute_harm(instance, run_result(histories))
    assert harm[1] == pytest.approx(50.0)
    assert harm[2] == 0.0


def test_harm_after_grace_grows_linearly_at_the_segment_slope():
    harm = PatientHarm(curve([(30.0, 2.0)]))
    assert single(harm, discharged_at=50.0) == pytest.approx(40.0)
    assert single(harm, discharged_at=100.0) == pytest.approx(140.0)


def test_segment_index_counts_started_milestones_and_grace_restarts_at_each_segment_start():
    harm = PatientHarm(curve([(10.0, 1.0), (20.0, 3.0), (0.0, 0.5)], milestones=("m1", "m2")))
    log = [entry(1, "triage", 0.0), entry(1, "exam", 20.0), entry(1, "m1", 40.0, 70.0),
           entry(1, "m2", 100.0, 130.0)]
    assert single(harm, discharged_at=150.0, task_log=log) == pytest.approx(30.0 + 120.0 + 25.0)


def test_milestones_are_counted_in_time_order_regardless_of_listed_order():
    harm = PatientHarm(curve([(10.0, 1.0), (20.0, 3.0), (0.0, 0.5)], milestones=("m1", "m2")))
    log = [entry(1, "m2", 40.0, 70.0), entry(1, "m1", 100.0, 130.0)]
    assert single(harm, discharged_at=150.0, task_log=log) == pytest.approx(30.0 + 120.0 + 25.0)


def test_stage_multiplier_applies_after_a_hidden_deterioration_while_waiting():
    harm = PatientHarm(curve([(10.0, 2.0)], multipliers=(1.0, 3.0)))
    log = [entry(1, "triage", 0.0), entry(1, "exam", 70.0, 80.0), entry(1, "m1", 80.0, 100.0)]
    value = single(harm, discharged_at=100.0, task_log=log, acuities=(3, 2), deterioration_at=(50.0,))
    assert value == pytest.approx(2.0 * 40.0 + 6.0 * 50.0)


def test_deterioration_stops_at_stabilization_start_but_a_transition_at_that_instant_happens():
    harm = PatientHarm(curve([(0.0, 1.0)], multipliers=(1.0, 2.0, 4.0)))
    log = [entry(1, "treat", 30.0, 40.0)]
    value = single(harm, discharged_at=100.0, task_log=log, stabilized_at=30.0, acuities=(3, 2, 1),
                   deterioration_at=(30.0, 60.0), stabilization="treat")
    assert value == pytest.approx(30.0 + 2.0 * 70.0)


def test_stage_multiplier_does_not_apply_inside_grace():
    harm = PatientHarm(curve([(40.0, 1.0)], multipliers=(1.0, 5.0)))
    value = single(harm, discharged_at=100.0, acuities=(3, 2), deterioration_at=(10.0,))
    assert value == pytest.approx(5.0 * 60.0)


def test_grace_multiplier_scales_the_grace_of_every_segment():
    harm = PatientHarm(curve([(10.0, 1.0), (20.0, 2.0)], milestones=("m1",)), grace_multiplier=1.5)
    log = [entry(1, "m1", 50.0, 60.0)]
    assert single(harm, discharged_at=120.0, task_log=log) == pytest.approx(35.0 + 2.0 * 40.0)


def test_window_milestone_after_close_adds_lump_and_zero_rate_until_the_milestone_starts():
    window = HarmWindow("m1", 30.0, 50.0)
    harm = PatientHarm(curve([(0.0, 1.0), (0.0, 2.0)], milestones=("m1",), window=window))
    log = [entry(1, "m1", 70.0, 80.0)]
    assert single(harm, discharged_at=100.0, task_log=log) == pytest.approx(30.0 + 50.0 + 2.0 * 30.0)


def test_window_milestone_at_or_before_close_has_no_effect():
    window = HarmWindow("m1", 30.0, 50.0)
    harm = PatientHarm(curve([(0.0, 1.0), (0.0, 2.0)], milestones=("m1",), window=window))
    at_close = single(harm, discharged_at=100.0, task_log=[entry(1, "m1", 30.0)])
    before = single(harm, discharged_at=100.0, task_log=[entry(1, "m1", 20.0)])
    assert at_close == pytest.approx(30.0 + 2.0 * 70.0)
    assert before == pytest.approx(20.0 + 2.0 * 80.0)


def test_integration_runs_from_arrival_to_discharge():
    harm = PatientHarm(curve([(0.0, 1.0)]))
    assert single(harm, discharged_at=120.0, arrival=20.0, end_time=500.0) == pytest.approx(100.0)


def test_integration_ends_at_run_end_time_when_the_patient_was_not_discharged():
    harm = PatientHarm(curve([(0.0, 1.0)]))
    assert single(harm, discharged_at=None, arrival=20.0, end_time=200.0) == pytest.approx(180.0)


def test_harm_of_a_mock_spec_run_is_non_negative_for_every_patient():
    instance = generate(load_spec(str(MOCK_SPEC)), GeneratorConfig(seed=1))
    harm = compute_harm(instance, run(instance, ConstantTriage(), Greedy()))
    assert set(harm) == {p.pid for p in instance.patients}
    assert all(isinstance(v, float) and v >= 0.0 for v in harm.values())
