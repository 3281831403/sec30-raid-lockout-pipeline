"""Question checking and answer assembly.

A question names one raid, a floor on the expiry day and a take.  The check is
strict: exactly the three keys, a raid shaped like the ones on the wire, a
floor inside the year window and a take inside the documented window.  A
refused question is not a request: it reaches neither the budget, the cache
nor any counter.

Assembly walks the raid bucket, already ranked by standing, and stops the
moment the take is filled, so the take is never exceeded and no answer-time
sorting is needed.  Billing follows the questions themselves: a miss that
returns at least one record costs one unit, while a warm hit and an empty
answer cost nothing.
"""

from __future__ import annotations

import re

from . import Budget

TAKE_MAX = 24
_DAY_MIN = 20260101
_DAY_MAX = 20261231

_BUCKET = re.compile(r'^R\d{2}$')
_KEYS = frozenset(('raid', 'after_day', 'want'))


def check(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if set(spec) != _KEYS:
        return False, "bad_fields"
    raid, after_day, want = spec['raid'], spec['after_day'], spec['want']
    if not isinstance(raid, str) or not _BUCKET.match(raid):
        return False, "bad_raid"
    if isinstance(after_day, bool) or not isinstance(after_day, int):
        return False, "bad_day"
    if not _DAY_MIN <= after_day <= _DAY_MAX:
        return False, "bad_day"
    if isinstance(want, bool) or not isinstance(want, int):
        return False, "bad_take"
    if not 1 <= want <= TAKE_MAX:
        return False, "bad_take"
    return True, ""


def hit_of(row):
    """The copy of a record a caller receives."""
    return {
        "id": row["id"],
        "day": row["day"],
        "raid": row["raid"],
        "boss": row["boss"],
        "member": row["member"],
        "span": row["span"],
        "tier": row["tier"],
        "expiry": row["expiry"],
        "hold": row["hold"],
    }


def run(index, cache, spec, budget=None):
    """Assemble the answer for an already checked question."""
    budget = budget if budget is not None else Budget()
    key = (spec['raid'], spec['after_day'], spec['want'])
    cached = cache.fetch(key)
    if cached is not None:
        return cached

    want = spec['want']
    floor = spec['after_day']
    hits = []
    for row in index["postings"].get(spec['raid'], ()):
        if row['expiry'] < floor:
            continue
        hits.append(hit_of(row))
        if len(hits) == want:
            break

    if hits:
        # One unit per answered miss.  A warm hit returned above spends
        # nothing, and an empty answer is free: no request worth billing ever
        # saw a record.
        budget.spend(1)
    cache.store(key, hits)
    return hits
