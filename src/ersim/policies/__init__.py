from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from ..notices import Notice, NoticeKind

if TYPE_CHECKING:
    from ..sim import World


class Policy(Protocol):
    wake_on: frozenset[NoticeKind] | None

    def step(self, world: World, notices: list[Notice]) -> None: ...


__all__ = ["Policy"]
