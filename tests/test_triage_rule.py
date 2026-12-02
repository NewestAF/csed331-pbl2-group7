import pytest

from ersim import Simulator, run

from conftest import GreedyPolicy, StubTriage, make_instance, make_patient


@pytest.mark.parametrize("bad", [0, 6, None])
def test_classify_returning_invalid_value_raises_value_error(bad):
    triage = StubTriage(fn=lambda obs: bad)
    with pytest.raises(ValueError):
        run(make_instance(make_patient()), triage, GreedyPolicy())


def test_missing_interval_key_raises_value_error_at_creation():
    intervals = {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0}
    with pytest.raises(ValueError):
        Simulator(make_instance(make_patient()), StubTriage(intervals=intervals))


def test_retriage_intervals_called_once_at_creation():
    triage = StubTriage()
    Simulator(make_instance(make_patient()), triage)
    assert triage.interval_calls == 1
