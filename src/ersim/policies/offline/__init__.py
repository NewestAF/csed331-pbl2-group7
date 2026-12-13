"""Offline scheduling policy. See docs/offline-policy.md.

Only ``policy.py``, ``builder.py`` and ``Capacity.from_world`` read the
``World``. The other modules work on the plan model alone.
"""

from .policy import OfflinePolicy

__all__ = ["OfflinePolicy"]
