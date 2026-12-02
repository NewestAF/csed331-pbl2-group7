from __future__ import annotations

import json
from pathlib import Path

from ersim import run
from ersim.generator import GeneratorConfig, generate, load_spec

MOCK_SPEC = Path(__file__).resolve().parents[1] / "data" / "mock_spec.json"


class ConstantTriage:
    def classify(self, obs) -> int:
        return 3

    def retriage_intervals(self) -> dict[int, float]:
        return {a: 0.0 for a in range(1, 6)}


class Greedy:
    wake_on = None

    def step(self, world, notices) -> None:
        for task in world.ready_tasks():
            if world.can_assign(task.pid, task.tid):
                world.assign(task.pid, task.tid)


def test_mock_spec_validates_and_covers_13_diseases_and_22_variants():
    load_spec(str(MOCK_SPEC))
    raw = json.loads(MOCK_SPEC.read_text(encoding="utf-8"))
    assert len(raw["diseases"]) == 13
    assert sum(len(d["variants"]) for d in raw["diseases"].values()) == 22


def test_instance_from_mock_spec_runs_to_completion():
    instance = generate(load_spec(str(MOCK_SPEC)), GeneratorConfig(seed=1))
    assert instance.patients
    result = run(instance, ConstantTriage(), Greedy())
    assert set(result.patients) == {p.pid for p in instance.patients}
    assert all(h.discharged_at is not None for h in result.patients.values())


def test_every_mock_variant_has_a_harm_curve():
    raw = json.loads(MOCK_SPEC.read_text(encoding="utf-8"))
    assert all("harm" in v for d in raw["diseases"].values() for v in d["variants"].values())
    instance = generate(load_spec(str(MOCK_SPEC)), GeneratorConfig(seed=1))
    assert set(instance.harm) == {p.pid for p in instance.patients}
