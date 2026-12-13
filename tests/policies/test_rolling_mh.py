from pathlib import Path

import pytest

from ersim import Simulator, run
from ersim.generator import GeneratorConfig, generate, load_spec
from ersim.policies.rolling_mh import RollingMooreHodgson
from ersim.triage.otas import OTASTriage

MOCK_SPEC = Path(__file__).resolve().parents[2] / "data" / "mock_spec.json"


@pytest.fixture(scope="module")
def instance():
    return generate(load_spec(MOCK_SPEC), GeneratorConfig(seed=3, horizon=360.0, rate_scale=2.0))


@pytest.mark.parametrize("late", ["backfill", "append"])
def test_discharges_everyone_and_is_deterministic(instance, late):
    first = run(instance, OTASTriage(), RollingMooreHodgson(late=late))
    second = run(instance, OTASTriage(), RollingMooreHodgson(late=late))
    assert all(h.discharged_at is not None for h in first.patients.values())
    assert first.to_dict() == second.to_dict()


def test_replans_on_multiples_of_interval(instance):
    seen = []

    class Spy(RollingMooreHodgson):
        def _replan(self, world):
            seen.append(world.now())
            super()._replan(world)

    run(instance, OTASTriage(), Spy(interval=30.0))
    assert seen
    assert all(t % 30.0 == 0 for t in seen)
    assert seen == sorted(set(seen))


def test_planned_tasks_never_start_early(instance):
    policy = RollingMooreHodgson()
    sim = Simulator(instance, OTASTriage())
    planned = {}
    while (notices := sim.next_epoch(policy.wake_on)) is not None:
        before = len(sim.task_log)
        policy.step(sim.world, notices)
        planned.update({k: e.start for k, e in policy.plan.items()})
        for run_ in sim.patients.values():
            r = run_.running
            if r is not None and r.start == sim.now and (r.pid, r.tid) in planned:
                assert r.start >= planned[(r.pid, r.tid)] - 1e-9
        assert len(sim.task_log) >= before


def test_impossible_deadlines_drop_everything_to_backfill(instance):
    policy = RollingMooreHodgson(deadlines={a: -1e9 for a in range(1, 6)})
    result = run(instance, OTASTriage(), policy)
    assert policy.plan == {}
    assert all(h.discharged_at is not None for h in result.patients.values())


def test_loose_deadlines_drop_nothing(instance):
    drops = []

    class Spy(RollingMooreHodgson):
        def _replan(self, world):
            super()._replan(world)
            drops.append(len(self.dropped))

    run(instance, OTASTriage(), Spy(deadlines={a: 1e9 for a in range(1, 6)}))
    assert drops and max(drops) == 0


def test_rejects_unknown_late_mode():
    with pytest.raises(ValueError):
        RollingMooreHodgson(late="ignore")
