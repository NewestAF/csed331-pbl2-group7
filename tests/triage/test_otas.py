import json
from dataclasses import replace
from pathlib import Path

import pytest

from ersim.model import Observation
from ersim.triage.otas import COMPLAINT_LEVEL, OTASTriage

MOCK_SPEC = Path(__file__).resolve().parents[2] / "data" / "mock_spec.json"


@pytest.fixture
def baseline_observation():
    return Observation(
        chief_complaint="uri_symptoms",
        age=40,
        pain_score=0,
        avpu="A",
        sbp=120,
        hr=80,
        rr=16,
        spo2=98,
        temp=36.5,
    )


@pytest.mark.parametrize(
    "complaint, spo2, expected",
    [
        ("uri_symptoms", 89, 1),
        ("uri_symptoms", 90, 2),
        ("uri_symptoms", 92, 3),
        ("uri_symptoms", 94, 5),
        ("cardiac_chest_pain", 98, 2),
    ],
)
def test_classify(baseline_observation, complaint, spo2, expected):
    obs = replace(baseline_observation, chief_complaint=complaint, spo2=spo2)
    assert OTASTriage().classify(obs) == expected


@pytest.mark.parametrize(
    "sbp, hr, expected",
    [
        (79, 80, 1),
        (80, 80, 3),
        (99, 80, 3),
        (100, 80, 5),
        (79, 101, 1),
        (80, 59, 2),
        (80, 60, 3),
        (99, 100, 3),
        (99, 101, 2),
        (100, 59, 3),
        (100, 60, 5),
        (100, 100, 5),
        (100, 101, 3),
    ],
)
def test_classify_circulation_boundaries(baseline_observation, sbp, hr, expected):
    # Kim et al., Table 1 and Methods (including SBP 80–99 with HR 60–100).
    obs = replace(baseline_observation, sbp=sbp, hr=hr)
    assert OTASTriage().classify(obs) == expected


@pytest.mark.parametrize("avpu, expected", [("A", 5), ("V", 2), ("P", 2), ("U", 1)])
def test_classify_avpu(baseline_observation, avpu, expected):
    obs = replace(baseline_observation, avpu=avpu)
    assert OTASTriage().classify(obs) == expected


@pytest.mark.parametrize(
    "temp, hr, rr, expected",
    [
        (35.9, 90, 20, 4),
        (36.0, 91, 21, 5),
        (37.0, 90, 21, 5),
        (37.0, 91, 20, 5),
        (38.0, 91, 21, 5),
        (38.1, 90, 20, 4),
        (38.1, 91, 20, 3),
        (38.1, 90, 21, 3),
        (38.1, 91, 21, 2),
        (35.9, 91, 21, 2),
    ],
)
def test_classify_temperature_sirs(baseline_observation, temp, hr, rr, expected):
    obs = replace(baseline_observation, temp=temp, hr=hr, rr=rr)
    assert OTASTriage().classify(obs) == expected


def test_classify_uses_most_urgent_modifier(baseline_observation):
    obs = replace(
        baseline_observation,
        chief_complaint="cardiac_chest_pain",
        spo2=92,
        sbp=79,
        hr=91,
        avpu="P",
        temp=38.1,
        rr=21,
    )
    assert OTASTriage().classify(obs) == 1


def test_classify_ignores_subjective_pain_score(baseline_observation):
    obs = replace(baseline_observation, pain_score=10)
    assert OTASTriage().classify(obs) == 5


def test_retriage_intervals_match_all_level_defaults():
    assert OTASTriage().retriage_intervals() == {1: -1, 2: 10, 3: 30, 4: 60, 5: 120}


def test_complaint_levels_cover_mock_spec():
    spec = json.loads(MOCK_SPEC.read_text(encoding="utf-8"))
    complaints = {
        code
        for disease in spec["diseases"].values()
        for variant in disease["variants"].values()
        for code in variant["complaints"]["typical"] + variant["complaints"]["atypical"]
    }
    missing = complaints - COMPLAINT_LEVEL.keys()
    assert not missing, f"Missing mocked chief-complaint codes: {sorted(missing)}"
