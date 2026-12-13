from pathlib import Path

import pytest

from conftest import (GreedyPolicy, StubTriage, make_instance, make_patient, make_stage, path_task,
                      staff)

from ersim import Simulator, run
from ersim.generator import GeneratorConfig, generate, load_spec
from ersim.harm import compute_harm
from ersim.policies.offline import OfflinePolicy
from ersim.triage.otas import OTASTriage

MOCK_SPEC = Path(__file__).resolve().parents[2] / "data" / "mock_spec.json"
MODES = ("observed", "omniscient")


def mock_instance(seed, horizon=480.0, rate_scale=1.0):
    return generate(load_spec(MOCK_SPEC),
                    GeneratorConfig(seed=seed, horizon=horizon, rate_scale=rate_scale))


def run_offline(instance, mode, triage=None, **kwargs):
    triage = triage or OTASTriage()
    return run(instance, triage, OfflinePolicy(triage, **kwargs), mode=mode)


def starts(result):
    return {(e.pid, e.tid): e.start for e in result.task_log}


def test_rejects_online_mode():
    sim = Simulator(mock_instance(0), OTASTriage(), mode="online")
    with pytest.raises(ValueError, match="online"):
        OfflinePolicy(OTASTriage()).step(sim.world, sim.next_epoch())


@pytest.mark.parametrize("mode", MODES)
def test_keeps_the_doctor_for_an_urgent_arrival(mode):
    # At 6 the doctor is free and patient 1 is ready. A 10-minute exam would
    # make patient 2, ready at 12, wait. Greedy starts it; the plan does not.
    mild = make_patient(pid=1, arrival=1.0, stages=(make_stage(5),), exam_duration=10.0)
    urgent = make_patient(pid=2, arrival=7.0, stages=(make_stage(1),), exam_duration=10.0)
    instance = make_instance((mild, urgent))

    greedy = run(instance, StubTriage(), GreedyPolicy())
    offline = run_offline(instance, mode, StubTriage())

    assert greedy.patients[2].first_doctor_at == 16.0
    assert offline.patients[2].first_doctor_at == 12.0
    assert offline.patients[1].first_doctor_at == 22.0


@pytest.mark.parametrize("mode", MODES)
def test_fills_the_gap_before_an_urgent_arrival(mode):
    mild = make_patient(pid=1, arrival=1.0, stages=(make_stage(5),), exam_duration=10.0)
    urgent = make_patient(pid=2, arrival=11.0, stages=(make_stage(1),), exam_duration=10.0)
    result = run_offline(make_instance((mild, urgent)), mode, StubTriage())
    assert result.patients[1].first_doctor_at == 6.0
    assert result.patients[2].first_doctor_at == 16.0


def test_omniscient_mode_stabilizes_before_a_hidden_deterioration():
    path = (path_task("care", "consult", 25.0),)

    def care_starts(**hidden):
        steady = make_patient(pid=1, arrival=1.0, path=path, exam_duration=10.0)
        other = make_patient(pid=2, arrival=2.0, path=path, exam_duration=10.0,
                             stabilization="care", **hidden)
        result = run_offline(make_instance((steady, other)), "omniscient", StubTriage(), iters=100)
        return [starts(result)[pid, "care"] for pid in (1, 2)]

    first, second = care_starts()
    assert first < second
    first, second = care_starts(stages=(make_stage(3), make_stage(1)), deterioration_at=(30.0,))
    assert second < first


def test_retriage_only_where_it_can_reveal_something():
    # The doctor comes at 60, so patient 1 waits long enough for retriages.
    instance = make_instance(make_patient(pid=1),
                             staff_members=(staff("D1", shifts=[(60.0, 1000.0)]), staff("N1")))
    triage = StubTriage(intervals={1: 0, 2: 10, 3: 10, 4: 10, 5: 10})
    assert (1, "retriage") in starts(run_offline(instance, "observed", triage))
    assert (1, "retriage") not in starts(run_offline(instance, "omniscient", triage))
    assert (1, "retriage") not in starts(
        run_offline(instance, "observed", triage, do_retriage=False))


@pytest.mark.parametrize("mode", MODES)
def test_direct_escalation_during_triage(mode):
    patient = make_patient(pid=1, arrival=1.0, stages=(make_stage(3), make_stage(1)),
                           deterioration_at=(2.0,), path=(path_task("care", "meds", 5.0),))
    result = run_offline(make_instance(patient), mode, StubTriage())
    assert result.patients[1].discharged_at == 31.0


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("seed", range(2))
def test_everyone_is_discharged_and_runs_repeat(mode, seed):
    instance = mock_instance(seed, rate_scale=1.6)
    triage = OTASTriage()
    policy = OfflinePolicy(triage)
    first = run(instance, triage, policy, mode=mode)
    assert all(h.discharged_at is not None for h in first.patients.values())
    # A policy object can be used again.
    assert run(instance, triage, policy, mode=mode).to_dict() == first.to_dict()


@pytest.mark.parametrize("mode", MODES)
def test_less_harm_than_greedy(mode):
    instances = [mock_instance(seed, horizon=1440.0, rate_scale=1.3) for seed in range(2)]
    greedy = offline = 0.0
    for instance in instances:
        result = run(instance, OTASTriage(), GreedyPolicy())
        greedy += sum(compute_harm(instance, result).values())
        offline += sum(compute_harm(instance, run_offline(instance, mode, iters=10)).values())
    assert offline < greedy
