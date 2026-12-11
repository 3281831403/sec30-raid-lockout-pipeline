"""团本锁授予登记.

Stages pass plain dicts.  These shapes are the frozen contract:

    Record = {"id": int, "day": int, "raid": str, "boss": str, "member": str, "span": int, "tier": int, "expiry": int, "hold": int}
    Hit    = the same keys as Record
    Spec   = {'raid': str, 'after_day': int, "want": int}

hold is what a raid bucket is ranked by, and a question names one
raid, a floor on that number and a take.

Every stage charges abstract units for the items it touches.  A caller may hand
in a :class:`Budget`; without one the stage charges a throw-away Budget, so
accounting never survives a call and two runs of the same batch read the same.
"""

from __future__ import annotations

__all__ = ["Budget", "__version__"]

__version__ = "1"


class Budget:
    """Accumulates abstract work units for the stages that touch items."""

    __slots__ = ("units",)

    def __init__(self):
        self.units = 0

    def spend(self, amount=1):
        amount = int(amount)
        if amount > 0:
            self.units += amount

    def clear(self):
        self.units = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Budget(units=%d)" % self.units
