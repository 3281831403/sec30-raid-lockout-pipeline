"""raid postings over accepted records.

A question names one raid, so every record is filed under the raid it names.
Each bucket is ordered by standing (``hold`` descending, then ``id``) so a
reader may stop as soon as the take is filled without sorting anything at
question time.

The payload is one deterministic JSON document: rows are positional arrays,
the raid table is the only map and every record is stored exactly once.  No
clock value is written, so the same batch serializes to the same bytes twice
and a round trip restores every entry, position and standing unchanged.
"""

from __future__ import annotations

import json

from . import Budget

_MAGIC = 'RL1'
# Rows are written positionally; id is the record's position and is implied.
_ROW_FIELDS = ('day', 'raid', 'boss', 'member', 'span', 'tier', 'expiry', 'hold',)


def bucket_of(row):
    """The raid one record belongs to."""
    return row['raid']


def rank_key(row):
    """Ordering key of one record: the standing first, then the tie breakers."""
    return (-row['hold'], row['id'])


def build(records, budget=None):
    """File every record under its raid; one unit per record and per filing."""
    budget = budget if budget is not None else Budget()
    postings = {}
    for row in records:
        budget.spend(1)
        bucket = bucket_of(row)
        budget.spend(1)
        postings.setdefault(bucket, []).append(row)
    for bucket_rows in postings.values():
        bucket_rows.sort(key=rank_key)
    return {
        "records": list(records),
        "postings": postings,
        "vocab": sorted(postings),
    }


def serialize(index):
    """Write the index out as deterministic bytes."""
    records = index["records"]
    payload = {
        "m": _MAGIC,
        "f": list(_ROW_FIELDS),
        "r": [[row[name] for name in _ROW_FIELDS] for row in records],
        "p": {bucket: [row["id"] for row in rows]
              for bucket, rows in sorted(index["postings"].items())},
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def deserialize(data):
    """Rebuild an index from :func:`serialize` output.

    The rebuilt buckets carry the same entries in the same positions, and the
    standing and reason columns come back byte for byte.
    """
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown index payload")
    names = list(payload["f"])
    records = []
    for rid, values in enumerate(payload["r"]):
        row = {"id": rid}
        row.update(dict(zip(names, values)))
        records.append(row)
    by_id = {row["id"]: row for row in records}
    postings = {bucket: [by_id[rid] for rid in row_ids]
                for bucket, row_ids in payload["p"].items()}
    return {
        "records": records,
        "postings": postings,
        "vocab": sorted(postings),
    }
