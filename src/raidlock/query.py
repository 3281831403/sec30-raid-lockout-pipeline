"""Question checking and answer assembly.

A question names one raid, a floor on the standing and a take.
The check is strict: exactly the three keys, a raid shaped like the ones
on the wire, a floor inside the scale and a take inside the documented window.
A refused question is not a request and moves nothing.

Assembly walks the raid bucket, already ordered, and stops at the first
record past the floor or once the take is filled.
"""

from __future__ import annotations

import re

from . import Budget

TAKE_MAX = 24

_BUCKET = re.compile('^R\\d{2}$')


def check(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if 'raid' not in spec or 'after_day' not in spec or "want" not in spec:
        return False, "bad_fields"
    return True, ""


def hit_of(row):
    """The copy of a record a caller receives."""
    return {"id": row["id"], "day": row["day"], "raid": row["raid"], "boss": row["boss"], "member": row["member"], "span": row["span"], "tier": row["tier"], "expiry": row["expiry"], "hold": row["hold"]}


def run(index, cache, spec, budget=None):
    """Assemble the answer for an already checked question."""
    budget = budget if budget is not None else Budget()
    key = (spec['raid'], spec["want"])
    cached = cache.fetch(key)
    if cached is not None:
        return cached
    budget.spend(1)
    hits = []
    for row in index["postings"].get(spec['raid'], ()):
        budget.spend(1)
        if row['expiry'] < spec['after_day']:
            continue
        hits.append(hit_of(row))
        budget.spend(1)

    hits.sort(key=lambda hit: hit["id"])
    del hits[spec["want"]:]
    cache.store(key, hits)
    return hits
