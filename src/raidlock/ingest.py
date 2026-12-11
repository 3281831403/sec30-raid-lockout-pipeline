"""Intake for 团本锁授予登记.

One line carries 6 facts between the documented separators::

    20260615;R03;B05;M0118;7;2

The numeric columns are plain decimals; a negative amount keeps its sign and the
day column is at most 8 digits.  One column is printed the way the caller spelled
it and is folded to upper on the way in.

A tap forwards a clipped line now and then when the buffer wraps, so a line is
taken whole or refused under the code of the first rule it broke.
"""

from __future__ import annotations

import re

from . import Budget

_RAID = re.compile('^R\\d{2}$')
_BOSS = re.compile('^B\\d{2}$')
_MEMBER = re.compile('^M\\d{4}$', re.I)


def score_of(row):
    """Standing of one record; it is the number its raid bucket is ranked
    by, and every question names a floor on it.
    """
    return 9 * row['span'] + 3 * row['tier']


def parse(lines, budget=None):
    """Split raw lines into records; returns ``(records, reasons)``."""
    budget = budget if budget is not None else Budget()
    records = []
    reasons = {}

    def refuse(code):
        reasons[code] = reasons.get(code, 0) + 1

    for line in lines:
        budget.spend(1)
        parts = line.strip().split(";")
        if len(parts) != 6:
            refuse("bad_fields")
            continue
        day, raid, boss, member, span, tier = parts
        if not day.isdigit() or len(day) > 8:
            refuse("bad_day")
            continue
        day = int(day)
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
        row = {"id": len(records), 'day': day, 'raid': raid, 'boss': boss, 'member': member, 'span': span, 'tier': tier}
        row['expiry'] = row['day'] + row['span']
        row['hold'] = score_of(row)
        budget.spend(2)
        records.append(row)
    return records, reasons
