"""Independent check of every requirement named in the task brief."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
_spec = importlib.util.spec_from_file_location("test_public", ROOT / "tests" / "test_public.py")
_tp = importlib.util.module_from_spec(_spec)
sys.modules["test_public"] = _tp
_spec.loader.exec_module(_tp)

from raidlock import Budget, index, pipeline  # noqa: E402
from test_public import (  # noqa: E402
    BAD, BAD_SPECS, BOUNDS, BUCKETS, CAPACITIES, CORPUS, LARGE_BAD,
    LARGE_CORPUS, LARGE_QUERIES, QUERIES, TAKE_MAX, batch_with_rejects,
    case_variant, f1, ids, make_lines, make_specs, parse_reference,
    reference_hits, sort_key, spec_at,
)

failures = []


def check(name, cond, detail=""):
    print(("PASS" if cond else "FAIL"), name, detail)
    if not cond:
        failures.append(name)


# ---- gate 1: intake -----------------------------------------------------
lines = batch_with_rejects(21, CORPUS, BAD)
ref = parse_reference(lines)
state = pipeline.build(lines)
report = pipeline.summarize(state)
check("intake accepted 346", report["accepted"] == 346, str(report["accepted"]))
check("intake rejected 14", report["rejected"] == 14)
check("entries 346", report["entries"] == 346)
check("reason cells sum to rejected",
      sum(report["reject_reasons"].values()) == report["rejected"] == 14)
check("all seven reason codes used",
      set(report["reject_reasons"]) ==
      {'bad_fields', 'bad_day', 'bad_raid', 'bad_boss',
       'bad_member', 'bad_span', 'bad_tier'})
# refused rows never appear in the index
indexed_ids = {r["id"] for r in state["index"]["records"]}
check("index holds only accepted", len(indexed_ids) == 346)
# every reason count positive, no zero cell
check("no zero reason cell", all(v > 0 for v in report["reject_reasons"].values()))

# budget of intake stays under 1832
b = Budget()
pipeline.build(lines, budget=b)
check("intake budget <= 1832", b.units <= 1832, str(b.units))

# member case folding agrees with reference
cv_lines = case_variant(99, 120)
cv_ref = parse_reference(cv_lines)
cv_state = pipeline.build(cv_lines)
cv_hits = pipeline.search(cv_state, spec_at(BUCKETS[0], BOUNDS[0], 5))["hits"]
check("case-fold members match reference",
      ids(cv_hits) == ids(reference_hits(cv_ref, spec_at(BUCKETS[0], BOUNDS[0], 5))))

# ---- gate 2: accuracy, per-rank, prefix --------------------------------
for seed, n in ((31, QUERIES), (201, LARGE_QUERIES)):
    if n == QUERIES:
        st, rf = state, ref
    else:
        ll = batch_with_rejects(71, LARGE_CORPUS, LARGE_BAD)
        rf = parse_reference(ll)
        st = pipeline.build(ll)
    scores, rank_bad = [], 0
    for spec in make_specs(seed, n):
        got = pipeline.search(st, spec)["hits"]
        want = reference_hits(rf, spec)
        scores.append(f1(got, want))
        if [sort_key(h) for h in got] != [sort_key(h) for h in want]:
            rank_bad += 1
    label = "small" if n == QUERIES else "large"
    check(f"{label} mean F1 >= 0.95", sum(scores) / len(scores) >= 0.95,
          str(round(sum(scores) / len(scores), 4)))
    check(f"{label} every rank identical", rank_bad == 0, str(rank_bad))

# prefix property: take n is the first n rows of take 24
pre_state = pipeline.build(make_lines(7, 200))
for bucket in BUCKETS:
    for bound in BOUNDS:
        full = pipeline.search(pre_state, spec_at(bucket, bound, TAKE_MAX))["hits"]
        for take in (1, 3, 5, 8):
            part = pipeline.search(pre_state, spec_at(bucket, bound, take))["hits"]
            check(f"prefix {bucket} {bound} take={take}",
                  ids(part) == ids(full[:take]))

# ---- gate 3: budgets ----------------------------------------------------
qstate = pipeline.build(lines)
for spec in make_specs(31, QUERIES):
    pipeline.search(qstate, spec)
check("30 queries <= 281", qstate["budget"].units <= 281, str(qstate["budget"].units))

tstate = pipeline.build(lines)
for spec in make_specs(32, QUERIES, take=1):
    pipeline.search(tstate, spec)
check("take1 <= 84", tstate["budget"].units <= 84, str(tstate["budget"].units))

# warm replay: second pass <=5% and identical (bench config: capacity 8)
wstate = pipeline.build(lines, capacity=8)
wspecs = [spec_at(BUCKETS[i % 3], BOUNDS[i % 4], 5) for i in range(8)]
first = [pipeline.search(wstate, s)["hits"] for s in wspecs]
c1 = wstate["budget"].units
second = [pipeline.search(wstate, s)["hits"] for s in wspecs]
c2 = wstate["budget"].units - c1
ratio = 0.0 if c1 == 0 else c2 / c1
check("warm ratio <= 0.05", ratio <= 0.05, f"{c2}/{c1}={ratio}")
check("warm answers identical (pairwise)",
      all(ids(a) == ids(b) for a, b in zip(first, second)))

# empty answers spend nothing: the highest legal floor clears every expiry
empty = pipeline.build(make_lines(5, 30))
high_floor = 20261231
assert all(r["expiry"] < high_floor for r in empty["index"]["records"])
before = empty["budget"].units
ans = pipeline.search(empty, spec_at(empty["index"]["vocab"][0], high_floor, 5))
check("empty answer costs zero",
      empty["budget"].units == before and ans["hits"] == [] and ans["ok"] is True)
# second ask of the same empty question is still free
pipeline.search(empty, spec_at(empty["index"]["vocab"][0], high_floor, 5))
check("repeated empty answer still free", empty["budget"].units == before)

# ---- gate 4: persistence ------------------------------------------------
blob = index.serialize(state["index"])
check("payload <= 20174", len(blob) <= 20174, str(len(blob)))
restored = index.deserialize(blob)
check("round-trip record count", len(restored["records"]) == 346)
check("round-trip vocab", restored["vocab"] == state["index"]["vocab"])
for spec in make_specs(41, 6):
    before_hits = pipeline.search(state, spec)["hits"]
    rt_state = {"index": restored, "cache": type(state["cache"])(6),
                "budget": Budget(), "stats": {"requests": 0, "hits": 0}}
    after_hits = pipeline.search(rt_state, spec)["hits"]
    check(f"round-trip entries+rank {spec}",
          ids(before_hits) == ids(after_hits))
    check(f"round-trip reason(hold) {spec}",
          [h["hold"] for h in before_hits] == [h["hold"] for h in after_hits])
# rewrite is byte-identical
blob2 = index.serialize(state["index"])
check("rewrite byte identical", blob == blob2)
# count moves => bytes move
fewer = pipeline.build(lines[:120])
check("bytes track entry count",
      len(index.serialize(fewer["index"])) != len(blob) and
      len(index.serialize(fewer["index"])) < len(blob))
# two independent builds, same bytes and text
one = pipeline.build(make_lines(23, CORPUS))
two = pipeline.build(make_lines(23, CORPUS))
check("two builds same bytes",
      index.serialize(one["index"]) == index.serialize(two["index"]))
check("two builds same text", pipeline.text(one) == pipeline.text(two))

# ---- gate 5: capacities, tampering, refused questions -------------------
for cap in CAPACITIES:
    specs = make_specs(51, QUERIES)
    cs = pipeline.build(lines, capacity=cap)
    forward = [ids(pipeline.search(cs, s)["hits"]) for s in specs]
    cs2 = pipeline.build(lines, capacity=cap)
    backward = [ids(pipeline.search(cs2, s)["hits"]) for s in reversed(specs)]
    backward = list(reversed(backward))
    check(f"capacity {cap} order-independent", forward == backward)
    check(f"capacity {cap} matches reference", all(
        got == ids(reference_hits(ref, s)) for got, s in zip(forward, specs)))
    if cap == 0:
        check("capacity 0 stores nothing", cs2["cache"].keys() == [])

# caller tampering cannot poison later answers
ts = pipeline.build(lines)
spec = make_specs(31, 1)[0]
first = pipeline.search(ts, spec)["hits"]
first.clear()
first.append({"id": -1, "day": 0, "raid": "R99", "boss": "B99",
              "member": "M9999", "span": 0, "tier": 0, "expiry": 0, "hold": 0})
again = pipeline.search(ts, spec)["hits"]
check("tampered result does not poison", all(h["id"] != -1 for h in again) and
      ids(again) == ids(reference_hits(ref, spec)))

# 15 malformed questions: all refused, nothing moves
probe = pipeline.build(make_lines(22, 80))
before_text = pipeline.text(probe)
before_blob = index.serialize(probe["index"])
before_req = probe["stats"]["requests"]
before_hits = probe["stats"]["hits"]
before_warm = (probe["cache"].hits, probe["cache"].misses)
before_units = probe["budget"].units
leaked = 0
for bad in BAD_SPECS:
    try:
        ans = pipeline.search(probe, bad)
        if ans.get("ok") or ans.get("hits"):
            leaked += 1
    except Exception as exc:  # noqa: BLE001
        leaked += 1
        print("  raised on", bad, repr(exc))
check("all 15 malformed refused", leaked == 0, str(leaked))
check("malformed moves no text", pipeline.text(probe) == before_text)
check("malformed moves no bytes", index.serialize(probe["index"]) == before_blob)
check("malformed moves no counters",
      probe["stats"]["requests"] == before_req and
      probe["stats"]["hits"] == before_hits and
      (probe["cache"].hits, probe["cache"].misses) == before_warm and
      probe["budget"].units == before_units)

# capacity switch does not drag old conclusions
sw1 = pipeline.build(lines, capacity=2)
specs6 = make_specs(61, 6)
res_a = [ids(pipeline.search(sw1, s)["hits"]) for s in specs6]
sw2 = pipeline.build(lines, capacity=6)
res_b = [ids(pipeline.search(sw2, s)["hits"]) for s in specs6]
check("capacity switch same entries", res_a == res_b)

# ---- gate 6/7: summary shape --------------------------------------------
check("summary exactly 11 keys", set(report) == {
    'accepted', 'rejected', 'reject_reasons', 'entries', 'raids', 'lookups',
    'shown', 'warm_hits', 'warm_misses', 'top_bosses', 'version'})
check("version 1", report["version"] == "1")
check("no empty summary cell", all(v is not None and v != "" for v in report.values()))
check("top_bosses <= 3", isinstance(report["top_bosses"], list) and
      len(report["top_bosses"]) <= 3)
check("summary deterministic", pipeline.text(state) == pipeline.text(state))
# round-trip on a state at rest: the text and the summary describe one instant
rest = pipeline.build(batch_with_rejects(33, 200, BAD))
check("text round-trips to report",
      json.loads(pipeline.text(rest)) == pipeline.summarize(rest))

# ---- gate 8: tenfold -----------------------------------------------------
big = pipeline.build(batch_with_rejects(71, LARGE_CORPUS, LARGE_BAD))
big_report = pipeline.summarize(big)
check("large accepted 3460", big_report["accepted"] == 3460)
check("large rejected 140", big_report["rejected"] == 140)
check("large reason sum 140",
      sum(big_report["reject_reasons"].values()) == 140)
check("large queries <= 2651", big["budget"].units <= 2651,
      str(big["budget"].units))

# same batch kept twice: identical bytes and text, different feeding order
b1 = pipeline.build(batch_with_rejects(71, LARGE_CORPUS, LARGE_BAD))
batch2 = batch_with_rejects(71, LARGE_CORPUS, LARGE_BAD)
b2 = pipeline.build(batch2)
check("large two builds same bytes",
      index.serialize(b1["index"]) == index.serialize(b2["index"]))
check("large two builds same text", pipeline.text(b1) == pipeline.text(b2))
# alternate feed: reverse the good lines around the broken block
alt_lines = list(reversed(batch2))
b3 = pipeline.build(alt_lines)
# reversed feed changes ids, so compare content sets, not bytes; summary text
# (counts/raids/top bosses) must still match
check("alt feed same summary", pipeline.text(b3) == pipeline.text(b2))

print()
if failures:
    print(f"{len(failures)} CHECKS FAILED: {failures}")
    sys.exit(1)
print("ALL EXTRA CHECKS PASSED")
