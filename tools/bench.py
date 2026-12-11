"""Print the current value of every counted target next to its threshold.

Run from the repository root::

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold, verdict.
The last line repeats the readings in machine readable form.
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from raidlock import Budget, index, pipeline  # noqa: E402

NAME = "sec30-raid-lockout-pipeline"
CORPUS = 360
BAD = 14
QUERIES = 30
CAPACITY = 8

LARGE_CORPUS = 3600
LARGE_BAD = 140
LARGE_QUERIES = 300

ACC_MIN = 0.95
QOPS_MAX = 281
QOPS_ONE_MAX = 84
WARM_RATIO_MAX = 0.05
BYTES_MAX = 20174
BUILD_MAX = 1832
LARGE_QOPS_MAX = 2651
LARGE_MEM_MAX = 2114742
ACCEPTED = 346
LARGE_ACCEPTED = 3460

CAPACITIES = (0, 2, 4, 6)

RAIDS = ('R01', 'R02', 'R03', 'R04', 'R05', 'R06')
BOSSES = ('B01', 'B03', 'B05', 'B07', 'B09', 'B11', 'B12')
MEMBERS = ('M0104', 'M0118', 'M0129', 'M0146', 'M0203', 'M0215', 'M0227', 'M0238')

BUCKETS = RAIDS  # the buckets a question may name
BOUNDS = (20260101, 20260220, 20260410, 20260515)
TAKE_MAX = 24

BAD_LINES = [
    'not-a-record',
    '20260615;R03;B04;M0117;7',
    '2026041;R03;B04;M0117;7;2',
    '20261340;R03;B04;M0117;7;2',
    '20260615;R3;B04;M0117;7;2',
    '20260615;X03;B04;M0117;7;2',
    '20260615;R03;B4;M0117;7;2',
    '20260615;R03;Q04;M0117;7;2',
    '20260615;R03;B04;M117;7;2',
    '20260615;R03;B04;M0117X;7;2',
    '20260615;R03;B04;M0117;0;2',
    '20260615;R03;B04;M0117;15;2',
    '20260615;R03;B04;M0117;7;5',
    '20260615;R03;B04;M0117;7;0',
]

MALFORMED = BAD_LINES * 2

FIELDS = ('id', 'day', 'raid', 'boss', 'member', 'span', 'tier', 'expiry', 'hold',)

EXPECTED_FIELDS = {
    'accepted',
    'rejected',
    'reject_reasons',
    'entries',
    'raids',
    'lookups',
    'shown',
    'warm_hits',
    'warm_misses',
    'top_bosses',
    'version',
}

CODES = ('bad_fields', 'bad_day', 'bad_raid', 'bad_boss', 'bad_member', 'bad_span', 'bad_tier')

BUCKET_KEY = 'raid'
BOUND_KEY = 'after_day'
BOUND_FIELD = 'expiry'
SCORE = 'hold'
BUCKET_PLURAL = 'raids'
TOP_KEY = 'top_bosses'
ROLLUP = 'boss'

def make_lines(seed, n):
    """Deterministic batch of well formed 团本锁授予登记 records."""
    rng = random.Random(seed)

    def vary(text):
        return text.lower() if rng.random() < 0.10 else text

    out = []
    for _ in range(n):
        out.append("%s;%s;%s;%s;%s;%s" % (str(20260101 + rng.randint(0, 699)), rng.choice(RAIDS), rng.choice(BOSSES), vary(rng.choice(MEMBERS)), str(rng.randint(1, 14)), str(rng.randint(1, 4))))
    return out


def bad_lines():
    """Broken lines spread over the seven refusal codes."""
    return list(BAD_LINES)


def batch_with_rejects(seed, total, broken):
    """A batch of ``total`` lines that carries ``broken`` broken ones."""
    good = make_lines(seed, total - broken)
    half = len(good) // 2
    noisy = bad_lines() * (broken // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def case_variant(seed, n):
    """The batch with the folded column spelled the other way."""
    out = []
    for line in make_lines(seed, n):
        parts = line.split(';')
        parts[3] = parts[3].lower()
        out.append(';'.join(parts))
    return out


_RAID = re.compile('^R\\d{2}$')
_BOSS = re.compile('^B\\d{2}$')
_MEMBER = re.compile('^M\\d{4}$', re.I)


def score_of(row):
    """Standing of one record, read straight off the printed columns."""
    return 9 * row['span'] + 3 * row['tier'] + (int(row['boss'][1:]) % 5)


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    records = []
    for line in lines:
        parts = line.strip().split(';')
        if len(parts) != 6:
            continue
        day, raid, boss, member, span, tier = parts
        if not (day.isdigit() and len(day) <= 8):
            continue
        day = int(day)
        if not 20260101 <= day <= 20261231:
            continue
        if not _RAID.match(raid):
            continue
        if not _BOSS.match(boss):
            continue
        member = member.upper()
        if not _MEMBER.match(member):
            continue
        if not span.isdigit():
            continue
        span = int(span)
        if not 1 <= span <= 14:
            continue
        if not tier.isdigit():
            continue
        tier = int(tier)
        if not 1 <= tier <= 4:
            continue
        row = {"id": len(records), 'day': day, 'raid': raid, 'boss': boss, 'member': member.upper(), 'span': span, 'tier': tier}
        row['expiry'] = row['day'] + row['span']
        row['hold'] = score_of(row)
        records.append(row)
    return records


def sort_key(row):
    return (-row['hold'], row['id'])


def reference_hits(records, spec):
    hits = [
        {name: row[name] for name in FIELDS}
        for row in records
        if row[BUCKET_KEY] == spec[BUCKET_KEY]
        and row[BOUND_FIELD] >= spec[BOUND_KEY]
    ]
    hits.sort(key=sort_key)
    return hits[: spec["want"]]


def spec_at(bucket, bound, take):
    return {BUCKET_KEY: bucket, BOUND_KEY: bound, "want": take}


def make_specs(seed, n, take=5):
    rng = random.Random(seed)
    return [spec_at(rng.choice(BUCKETS), rng.choice(BOUNDS), take)
            for _ in range(n)]


def f1(got, want):
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(hits):
    return [hit["id"] for hit in hits]


BAD_SPECS = [
    "not a question",
    None,
    17,
    {},
    {BUCKET_KEY: BUCKETS[0], BOUND_KEY: BOUNDS[1]},
    {BUCKET_KEY: BUCKETS[0], BOUND_KEY: BOUNDS[1], "want": 5, "extra": 1},
    {BUCKET_KEY: "", BOUND_KEY: BOUNDS[1], "want": 5},
    {BUCKET_KEY: "nope", BOUND_KEY: BOUNDS[1], "want": 5},
    {BUCKET_KEY: BUCKETS[0], BOUND_KEY: BOUNDS[1], "want": 0},
    {BUCKET_KEY: BUCKETS[0], BOUND_KEY: BOUNDS[1], "want": TAKE_MAX + 1},
    {BUCKET_KEY: BUCKETS[0], BOUND_KEY: 20260101 - 1, "want": 5},
    {BUCKET_KEY: BUCKETS[0], BOUND_KEY: 20261231 + 1, "want": 5},
    {BUCKET_KEY: BUCKETS[0], BOUND_KEY: True, "want": 5},
    {BUCKET_KEY: BUCKETS[0], BOUND_KEY: BOUNDS[1], "want": True},
    {BUCKET_KEY: 7, BOUND_KEY: BOUNDS[1], "want": 5},
]


def warm_specs():
    return [spec_at(BUCKETS[i % 3], BOUNDS[i % 4], 5) for i in range(8)]




def rows():
    out = []
    lines = batch_with_rejects(21, CORPUS, BAD)
    reference = parse_reference(lines)

    budget = Budget()
    state = pipeline.build(lines, capacity=CAPACITY, budget=budget)
    out.append(("intake units", budget.units, "<=", BUILD_MAX))
    report = pipeline.summarize(state)
    out.append(("accepted lines", report.get("accepted", -1), "==", ACCEPTED))
    out.append(("payload bytes", len(index.serialize(state["index"])), "<=", BYTES_MAX))

    asked = pipeline.build(lines, capacity=CAPACITY)
    scores = []
    for spec in make_specs(31, QUERIES):
        scores.append(f1(pipeline.search(asked, spec)["hits"],
                         reference_hits(reference, spec)))
    out.append(("mean overlap", round(sum(scores) / len(scores), 4), ">=", ACC_MIN))
    out.append(("question units", asked["budget"].units, "<=", QOPS_MAX))

    tight = pipeline.build(lines, capacity=CAPACITY)
    for spec in make_specs(32, QUERIES, take=1):
        pipeline.search(tight, spec)
    out.append(("take1 units", tight["budget"].units, "<=", QOPS_ONE_MAX))

    warm = pipeline.build(lines, capacity=CAPACITY)
    specs = warm_specs()
    before = warm["budget"].units
    first = [pipeline.search(warm, spec)["hits"] for spec in specs]
    first_cost = warm["budget"].units - before
    before = warm["budget"].units
    second = [pipeline.search(warm, spec)["hits"] for spec in specs]
    second_cost = warm["budget"].units - before
    out.append(("warm ratio",
                round(0.0 if not first_cost else second_cost / first_cost, 3),
                "<=", WARM_RATIO_MAX))
    wrong = sum(1 for spec, hits in zip(specs, second)
                if ids(hits) != ids(reference_hits(reference, spec)))
    out.append(("warm mismatch", wrong + (0 if first == second else 1), "==", 0))

    large_lines = batch_with_rejects(71, LARGE_CORPUS, LARGE_BAD)
    large_reference = parse_reference(large_lines)
    large = pipeline.build(large_lines, capacity=CAPACITY)
    large_scores = []
    for spec in make_specs(201, LARGE_QUERIES):
        large_scores.append(f1(pipeline.search(large, spec)["hits"],
                               reference_hits(large_reference, spec)))
    out.append(("tenfold overlap",
                round(sum(large_scores) / len(large_scores), 4), ">=", ACC_MIN))
    out.append(("tenfold units", large["budget"].units, "<=", LARGE_QOPS_MAX))

    memory_lines = batch_with_rejects(72, LARGE_CORPUS, LARGE_BAD)
    gc.collect()
    tracemalloc.start()
    memory_state = pipeline.build(memory_lines, capacity=CAPACITY)
    for spec in make_specs(202, 100):
        pipeline.search(memory_state, spec)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    out.append(("tenfold peak", peak, "<=", LARGE_MEM_MAX))

    faulty = pipeline.build(bad_lines())
    out.append(("faulty refused", pipeline.summarize(faulty).get("rejected", -1),
                "==", BAD))

    probe = pipeline.build(make_lines(22, 80), capacity=CAPACITY)
    leaked = 0
    for spec in BAD_SPECS:
        try:
            if pipeline.search(probe, spec).get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    out.append(("invalid accepted", leaked, "==", 0))

    one = pipeline.build(make_lines(23, CORPUS), capacity=CAPACITY)
    two = pipeline.build(make_lines(23, CORPUS), capacity=CAPACITY)
    out.append(("same payload",
                1 if index.serialize(one["index"]) == index.serialize(two["index"]) else 0,
                "==", 1))
    out.append(("same summary", 1 if pipeline.text(one) == pipeline.text(two) else 0,
                "==", 1))
    out.append(("summary keys", len(pipeline.summarize(one)), "==", 11))
    return out


def main():
    print("%-22s %14s   %-12s %s" % ("target", "value", "threshold", "verdict"))
    failures = 0
    try:
        measured = rows()
    except Exception as exc:  # pragma: no cover - the shipped build can raise
        print("measurement failed: %r" % (exc,))
        return 1
    metrics = {}
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        metrics[name] = value
        print("%-22s %14s   %-12s %s" % (name, value, op + " " + str(limit),
                                         "PASS" if ok else "FAIL"))
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    print("METRICS " + json.dumps(metrics, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
