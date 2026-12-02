from ersim.events import EventKind, EventQueue
from ersim.rng import counter_gauss, counter_uniform
from ersim.model import Shift, StaffMember


def test_events_pop_in_time_order():
    q = EventQueue()
    q.push(5.0, EventKind.ARRIVAL, pid=1)
    q.push(2.0, EventKind.ARRIVAL, pid=2)
    assert q.pop().time == 2.0
    assert q.pop().time == 5.0
    assert q.empty()


def test_same_time_events_follow_fixed_kind_order():
    q = EventQueue()
    for kind in [EventKind.WAKEUP, EventKind.ARRIVAL, EventKind.RETRIAGE_DUE,
                 EventKind.DETERIORATION, EventKind.LAG_COMPLETE,
                 EventKind.TASK_COMPLETE, EventKind.SHIFT_CHANGE]:
        q.push(10.0, kind, pid=0)
    kinds = [q.pop().kind for _ in range(7)]
    assert kinds == [EventKind.SHIFT_CHANGE, EventKind.TASK_COMPLETE,
                     EventKind.LAG_COMPLETE, EventKind.DETERIORATION,
                     EventKind.RETRIAGE_DUE, EventKind.ARRIVAL, EventKind.WAKEUP]


def test_same_kind_same_time_orders_by_patient_id():
    q = EventQueue()
    q.push(1.0, EventKind.ARRIVAL, pid=7)
    q.push(1.0, EventKind.ARRIVAL, pid=3)
    q.push(1.0, EventKind.ARRIVAL, pid=5)
    assert [q.pop().pid for _ in range(3)] == [3, 5, 7]


def test_pop_batch_returns_all_events_at_earliest_time():
    q = EventQueue()
    q.push(1.0, EventKind.ARRIVAL, pid=1)
    q.push(1.0, EventKind.TASK_COMPLETE, pid=2)
    q.push(3.0, EventKind.ARRIVAL, pid=3)
    batch = q.pop_batch()
    assert [e.pid for e in batch] == [2, 1]
    assert q.peek_time() == 3.0


def test_cancelled_events_are_skipped():
    q = EventQueue()
    handle = q.push(1.0, EventKind.DETERIORATION, pid=1)
    q.push(2.0, EventKind.ARRIVAL, pid=2)
    q.cancel(handle)
    assert q.pop().pid == 2
    assert q.empty()


def test_counter_rng_is_reproducible_and_key_sensitive():
    a = counter_gauss(42, "obs", 1, 0)
    assert a == counter_gauss(42, "obs", 1, 0)
    assert a != counter_gauss(42, "obs", 1, 1)
    assert a != counter_gauss(43, "obs", 1, 0)
    u = counter_uniform(42, "x", 3)
    assert 0.0 <= u < 1.0


def test_staff_on_duty_by_shift_half_open_interval():
    s = StaffMember("N01", "nurse", (Shift(0.0, 480.0), Shift(960.0, 1440.0)))
    assert s.on_duty(0.0)
    assert s.on_duty(479.9)
    assert not s.on_duty(480.0)
    assert s.on_duty(1000.0)
