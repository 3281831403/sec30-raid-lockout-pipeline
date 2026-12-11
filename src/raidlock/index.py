"""raid postings over accepted records.

A question names one raid, so every record is filed under the raid it
names.  Each bucket is ordered so a reader may stop as soon as the floor is
crossed or the take is filled.

The payload is one JSON document: rows are positional arrays and the raid
table is the only map, which keeps the bytes close to the data.
"""

from __future__ import annotations

import json
import time

from . import Budget

_MAGIC = 'RL1'
_FIELDS = ('id', 'day', 'raid', 'boss', 'member', 'span', 'tier', 'expiry', 'hold',)


def bucket_of(row):
    """The raid one record belongs to."""
    return row['raid']


def rank_key(row):
    """Ordering key of one record: the standing first, then the tie breakers."""
    return (-row['hold'], row['id'])


def build(records, budget=None):
    """File every record under its raid; one unit per record and per
    filing."""
    budget = budget if budget is not None else Budget()
    postings = {}
    for row in records:
        budget.spend(1)
        bucket = bucket_of(row)
        budget.spend(1)
        postings.setdefault(bucket, []).append(dict(row))
    by_id = {row["id"]: row for row in records}
    for bucket_rows in postings.values():
        bucket_rows.sort(key=lambda row: row["id"])
    return {
        "records": list(records),
        "records_by_id": by_id,
        "postings": postings,
        "vocab": sorted(postings),
    }


def serialize(index):
    """Write the index out as bytes."""
    payload = {
        "m": _MAGIC,
        "f": list(_FIELDS),
        "built_at": "%020.10f" % time.perf_counter(),
        "r": [dict(row) for row in index["records"]],
        "p": {bucket: [dict(row) for row in rows]
              for bucket, rows in index["postings"].items()},
    }
    return json.dumps(payload, indent=1, sort_keys=True).encode("utf-8")


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown index payload")
    names = list(payload["f"])
    records = [dict(zip(names, row)) for row in payload["r"]]
    postings = {bucket: [dict(row) for row in rows]
                for bucket, rows in payload["p"].items()}
    return {
        "records": records,
        "records_by_id": {row["id"]: row for row in records},
        "postings": postings,
        "vocab": sorted(postings),
    }
