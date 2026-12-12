"""Intake for 团本锁授予登记.

One line carries 6 facts between the documented separators::

    20260615;R03;B05;M0118;7;2

The numeric columns are plain decimals and the day column is at most 8 digits
inside the documented year window.  The member column is printed the way the
caller spelled it and is folded to upper on the way in.

A line is taken whole or refused under the code of the first rule it broke, so
the refusal counts always add up to the refused line count, one cell per line.
"""

from __future__ import annotations

import re

from . import Budget

_DAY_MIN = 20260101
_DAY_MAX = 20261231

_RAID = re.compile(r'^R\d{2}$')
_BOSS = re.compile(r'^B\d{2}$')
_MEMBER = re.compile(r'^M\d{4}$', re.I)


def score_of(row):
    """Standing of one record; it is the number its raid bucket is ranked
    by, and every question names a floor on the expiry column.
    """
    return 9 * row['span'] + 3 * row['tier'] + (int(row['boss'][1:]) % 5)


def parse(lines, budget=None):
    """Split raw lines into records; returns ``(records, reasons)``.

    Refused lines never produce a record and never touch an index.  Each
    refusal adds exactly one cell to ``reasons`` under its first broken rule,
    so ``sum(reasons.values())`` equals the number of refused lines.
    """
    budget = budget if budget is not None else Budget()
    records = []
    reasons = {}

    def refuse(code):
        reasons[code] = reasons.get(code, 0) + 1

    for line in lines:
        budget.spend(1)
        if not isinstance(line, str):
            refuse("bad_fields")
            continue
        parts = line.strip().split(";")
        if len(parts) != 6:
            refuse("bad_fields")
            continue
        day, raid, boss, member, span, tier = parts
        if not (day.isdigit() and len(day) <= 8):
            refuse("bad_day")
            continue
        day = int(day)
        if not _DAY_MIN <= day <= _DAY_MAX:
            refuse("bad_day")
            continue
        if not _RAID.match(raid):
            refuse("bad_raid")
            continue
        if not _BOSS.match(boss):
            refuse("bad_boss")
            continue
        if not _MEMBER.match(member):
            refuse("bad_member")
            continue
        if not span.isdigit():
            refuse("bad_span")
            continue
        span = int(span)
        if not 1 <= span <= 14:
            refuse("bad_span")
            continue
        if not tier.isdigit():
            refuse("bad_tier")
            continue
        tier = int(tier)
        if not 1 <= tier <= 4:
            refuse("bad_tier")
            continue
        member = member.upper()
        row = {
            "id": len(records),
            "day": day,
            "raid": raid,
            "boss": boss,
            "member": member,
            "span": span,
            "tier": tier,
        }
        row['expiry'] = row['day'] + row['span']
        row['hold'] = score_of(row)
        budget.spend(2)
        records.append(row)
    return records, reasons
