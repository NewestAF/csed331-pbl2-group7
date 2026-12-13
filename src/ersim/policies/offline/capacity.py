"""Free staff over time.

Staff of one role with the same shift are interchangeable, so they form one
pool with a step function of the free headcount. A task started before the end
of a shift is finished by the same staff (contract 5.8), so it occupies its
pool only until the shift ends and never takes staff from the next shift.
"""

from __future__ import annotations

from bisect import bisect_right
from math import inf
from typing import TYPE_CHECKING

from ...model import StaffMember

if TYPE_CHECKING:
    from ...sim import World


class _Pool:
    """``free[i]`` staff are free on ``[times[i], times[i + 1])``."""

    __slots__ = ("end", "times", "free")

    def __init__(self, end: float, times: list[float], free: list[int]) -> None:
        self.end = end
        self.times = times
        self.free = free

    def copy(self) -> _Pool:
        return _Pool(self.end, self.times[:], self.free[:])

    def scan(self, start: float, end: float) -> tuple[int, float]:
        """Staff free on the whole interval, and the earliest later start at
        which that number can be higher."""
        times, free = self.times, self.free
        i = bisect_right(times, start) - 1
        low, last, n = free[i], i, len(times)
        i += 1
        while i < n and times[i] < end:
            if free[i] <= low:
                low, last = free[i], i
            i += 1
        return low, times[last + 1] if last + 1 < n else self.end

    def take(self, start: float, end: float, count: int) -> None:
        if start >= self.end or end <= start:
            return
        first = self._split(start)
        last = self._split(end) if end < self.end else len(self.times)
        for i in range(first, last):
            self.free[i] -= count

    def _split(self, t: float) -> int:
        i = bisect_right(self.times, t) - 1
        if self.times[i] == t:
            return i
        self.times.insert(i + 1, t)
        self.free.insert(i + 1, self.free[i])
        return i + 1


def _merged_shifts(member: StaffMember) -> list[tuple[float, float]]:
    """Shifts with back-to-back ones joined."""
    out: list[tuple[float, float]] = []
    for shift in sorted(member.shifts, key=lambda s: s.start):
        if out and shift.start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], shift.end))
        else:
            out.append((shift.start, shift.end))
    return out


class Capacity:
    def __init__(self, staff: tuple[StaffMember, ...], now: float = 0.0) -> None:
        counts: dict[str, dict[tuple[float, float], int]] = {"doctor": {}, "nurse": {}}
        current: dict[str, tuple[str, tuple[float, float]]] = {}
        # Pools keep staff ID order because the simulator picks the lowest IDs.
        for member in sorted(staff, key=lambda s: s.id):
            for start, end in _merged_shifts(member):
                if end <= now or end <= start:
                    continue
                key = (max(start, now), end)
                counts[member.role][key] = counts[member.role].get(key, 0) + 1
                if start <= now:
                    current[member.id] = (member.role, key)
        self._pools: dict[str, list[_Pool]] = {}
        by_key = {}
        for role, groups in counts.items():
            self._pools[role] = []
            for (start, end), count in groups.items():
                pool = _Pool(end, [start], [count])
                self._pools[role].append(pool)
                by_key[role, (start, end)] = pool
        self._on_duty = {sid: by_key[key] for sid, key in current.items()}

    @classmethod
    def from_world(cls, world: World) -> Capacity:
        """Capacity from now on. Running tasks still have to be taken out
        with ``hold``."""
        return cls(world.staff_schedule(), world.now())

    def hold(self, staff_ids: tuple[str, ...], start: float, end: float) -> None:
        """Take specific on-duty staff out. Staff past their shift are ignored."""
        for sid in staff_ids:
            pool = self._on_duty.get(sid)
            if pool is not None:
                pool.take(start, end, 1)

    def copy(self) -> Capacity:
        other = Capacity.__new__(Capacity)
        other._pools = {role: [p.copy() for p in pools] for role, pools in self._pools.items()}
        other._on_duty = {}
        return other

    def available(self, t: float, role: str) -> int:
        """Free staff of ``role`` at time ``t``."""
        return sum(p.scan(t, t)[0] for p in self._pools[role] if p.times[0] <= t < p.end)

    def earliest_fit(self, t: float, doctors: int, nurses: int, duration: float) -> float:
        """Earliest start ``>= t`` with enough free staff for the whole task,
        or ``math.inf``."""
        while True:
            later = t
            if doctors:
                later = self._retry_at("doctor", t, doctors, duration)
            if later == t and nurses:
                later = self._retry_at("nurse", t, nurses, duration)
            if later == t or later == inf:
                return later
            t = later

    def _retry_at(self, role: str, t: float, need: int, duration: float) -> float:
        """``t`` if the task fits there, else the next start worth trying."""
        retry = inf
        for pool in self._pools[role]:
            if t >= pool.end:
                continue
            if t < pool.times[0]:
                retry = min(retry, pool.times[0])
                continue
            free, later = pool.scan(t, t + duration)
            need -= free
            if need <= 0:
                return t
            retry = min(retry, later)
        return retry

    def reserve(self, start: float, doctors: int, nurses: int, duration: float) -> None:
        """Take the staff for ``[start, start + duration)``."""
        end = start + duration
        for role, need in (("doctor", doctors), ("nurse", nurses)):
            for pool in self._pools[role]:
                if need <= 0:
                    break
                if pool.times[0] <= start < pool.end:
                    count = min(need, pool.scan(start, end)[0])
                    if count > 0:
                        pool.take(start, end, count)
                        need -= count
            if need > 0:
                raise ValueError(f"not enough free {role}s at {start}")
