from __future__ import annotations

from typing import Protocol

from ..model import Observation


class TriageRule(Protocol):
    def classify(self, obs: Observation) -> int: ...

    def retriage_intervals(self) -> dict[int, float]: ...


__all__ = ["TriageRule"]
