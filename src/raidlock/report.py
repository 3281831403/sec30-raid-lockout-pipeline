'''Run summary.

The fixed eleven columns an operator copies into a ticket: intake counts, the
refusal reason cells (one per refused line, no empty cells), filing and lookup
counters, the warm-store counters, the busiest boss values and the version.
Nothing here reads a clock, so two runs of the same batch render the same text.
'''

from __future__ import annotations

import json

VERSION = "1"
_TOP_N = 3


def _top_bosses(records):
    """The busiest boss values: at most three, busiest first, ties by name."""
    counts = {}
    for row in records:
        counts[row["boss"]] = counts.get(row["boss"], 0) + 1
    ordered = sorted(counts, key=lambda boss: (-counts[boss], boss))
    return ordered[:_TOP_N]


def build(state):
    """Collect the eleven documented counters for a run.

    Every mutable column is copied, so the returned snapshot keeps matching
    its rendered text even if the underlying state is built or queried again.
    """
    stats = state["stats"]
    cache = state["cache"]
    index_obj = state["index"]
    warm = cache.stats()
    return {
        "accepted": int(stats.get("accepted", 0)),
        "rejected": int(stats.get("rejected", 0)),
        "reject_reasons": dict(stats.get("reject_reasons", {})),
        "entries": len(index_obj["records"]),
        "raids": len(index_obj["vocab"]),
        "lookups": int(stats.get("requests", 0)),
        "shown": int(stats.get("hits", 0)),
        "warm_hits": int(warm["hits"]),
        "warm_misses": int(warm["misses"]),
        "top_bosses": list(_top_bosses(index_obj["records"])),
        "version": VERSION,
    }


def render(report):
    """Render a summary as deterministic text."""
    return json.dumps(report, indent=1, sort_keys=True)
