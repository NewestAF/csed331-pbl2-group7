import pytest

from ersim.model import Observation
from ersim.triage.otas import OTASTriage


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
def test_classify(complaint, spo2, expected):
    obs = Observation(
        chief_complaint=complaint,
        age=40,
        pain_score=0,
        avpu="A",
        sbp=120,
        hr=80,
        rr=16,
        spo2=spo2,
        temp=36.5,
    )

    assert OTASTriage().classify(obs) == expected