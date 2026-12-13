from math import inf

import pytest

from conftest import staff

from ersim.policies.offline.capacity import Capacity


def roster():
    return (
        staff("D1", shifts=[(0.0, 480.0)]),
        staff("D2", shifts=[(240.0, 720.0)]),
        staff("N1", shifts=[(0.0, 720.0)]),
    )


def test_available_follows_half_open_shifts():
    cap = Capacity(roster())
    assert [cap.available(t, "doctor") for t in (239.9, 240.0, 479.9, 480.0, 720.0)] == [1, 2, 2, 1, 0]


def test_reserve_takes_staff_only_inside_interval():
    cap = Capacity(roster())
    cap.reserve(10.0, doctors=1, nurses=0, duration=20.0)
    assert [cap.available(t, "doctor") for t in (9.9, 10.0, 29.9, 30.0)] == [1, 0, 0, 1]


def test_reserve_rejects_overbooking():
    cap = Capacity(roster())
    with pytest.raises(ValueError):
        cap.reserve(0.0, doctors=2, nurses=0, duration=5.0)


def test_earliest_fit_waits_for_release():
    cap = Capacity(roster())
    cap.reserve(0.0, doctors=1, nurses=0, duration=50.0)
    assert cap.earliest_fit(0.0, doctors=1, nurses=0, duration=10.0) == 50.0


def test_earliest_fit_skips_gap_shorter_than_task():
    cap = Capacity(roster())
    cap.reserve(0.0, doctors=0, nurses=1, duration=10.0)
    cap.reserve(15.0, doctors=0, nurses=1, duration=10.0)
    assert cap.earliest_fit(0.0, doctors=0, nurses=1, duration=5.0) == 10.0
    assert cap.earliest_fit(0.0, doctors=0, nurses=1, duration=6.0) == 25.0


def test_earliest_fit_needs_both_roles_at_once():
    cap = Capacity(roster())
    cap.reserve(0.0, doctors=1, nurses=0, duration=20.0)
    cap.reserve(20.0, doctors=0, nurses=1, duration=20.0)
    assert cap.earliest_fit(0.0, doctors=1, nurses=1, duration=5.0) == 40.0


def test_earliest_fit_is_inf_without_enough_staff():
    assert Capacity(roster()).earliest_fit(0.0, doctors=3, nurses=0, duration=10.0) == inf


def test_task_without_staff_starts_at_once():
    assert Capacity(()).earliest_fit(7.0, doctors=0, nurses=0, duration=10.0) == 7.0


def test_task_across_shift_end_leaves_next_shift_free():
    cap = Capacity((staff("D1", shifts=[(0.0, 100.0)]), staff("D2", shifts=[(100.0, 200.0)])))
    assert cap.earliest_fit(95.0, doctors=1, nurses=0, duration=20.0) == 95.0
    cap.reserve(95.0, doctors=1, nurses=0, duration=20.0)
    assert cap.earliest_fit(95.0, doctors=1, nurses=0, duration=20.0) == 100.0


def test_back_to_back_shifts_of_one_member_count_as_one():
    cap = Capacity((staff("D1", shifts=[(0.0, 100.0), (100.0, 200.0)]),))
    cap.reserve(95.0, doctors=1, nurses=0, duration=20.0)
    assert cap.available(100.0, "doctor") == 0
    assert cap.available(115.0, "doctor") == 1


def test_hold_takes_named_staff_and_ignores_finished_shifts():
    cap = Capacity(roster(), now=480.0)
    cap.hold(("D1", "D2"), 480.0, 500.0)
    assert cap.available(480.0, "doctor") == 0
    assert cap.available(500.0, "doctor") == 1


def test_copy_is_independent():
    cap = Capacity(roster())
    cap.copy().reserve(0.0, doctors=1, nurses=0, duration=10.0)
    assert cap.available(0.0, "doctor") == 1
