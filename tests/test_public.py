"""团本锁授予登记: the shipped suite.

Targets
  accuracy      an answer agrees with a second reading of the same batch
  latency       a floor and a take compose, and the take is never exceeded
  payload       broken lines never reach the index
  intake        accepted, refused and filed counts line up
  consistency   the summary carries every documented column
"""

from __future__ import annotations

import json
import random
import re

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


from raidlock import pipeline  # noqa: E402




def test_intake_splits_good_from_broken():
    lines = make_lines(11, 47) + bad_lines()
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 47
    assert report["rejected"] == BAD
    assert report["entries"] == 47
    assert sum(report["reject_reasons"].values()) == BAD


def test_answer_agrees_with_a_second_reading():
    lines = make_lines(12, 120)
    reference = parse_reference(lines)
    state = pipeline.build(lines)
    spec = spec_at(BUCKETS[0], BOUNDS[0], 5)
    answer = pipeline.search(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    want = reference_hits(reference, spec)
    assert isinstance(hits, list)
    assert hits
    assert len(hits) <= 5
    for hit in hits:
        assert set(hit) == set(FIELDS)
        assert isinstance(hit["id"], int) and not isinstance(hit["id"], bool)
        assert hit[BUCKET_KEY] == BUCKETS[0]
    assert [sort_key(hit) for hit in hits] == [sort_key(hit) for hit in want]


def test_floor_and_take_compose():
    lines = make_lines(13, 160)
    reference = parse_reference(lines)
    state = pipeline.build(lines)
    spec = spec_at(BUCKETS[1], BOUNDS[2], 8)
    hits = pipeline.search(state, spec)["hits"]
    assert ids(hits) == ids(reference_hits(reference, spec))
    assert all(hit[BOUND_FIELD] >= BOUNDS[2] for hit in hits)
    assert len(hits) <= 8


def test_broken_lines_never_reach_the_index():
    good = make_lines(14, 24)
    lines = good[:12] + bad_lines() + good[12:]
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 24
    assert report["rejected"] == BAD
    assert report["entries"] == 24


def test_summary_columns_and_text_form():
    lines = make_lines(15, 40)
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["version"] == "1"
    assert report["accepted"] == 40
    assert isinstance(report[TOP_KEY], list)
    assert len(report[TOP_KEY]) <= 3
    assert json.loads(pipeline.text(state)) == report
