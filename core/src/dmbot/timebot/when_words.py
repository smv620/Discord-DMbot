"""Time words to a span of game minutes, a said date, or a season/moon time (fact_times 2.4).

Pure and strict, in the style of `phrases.py` and `durations.py`: no storage, no Discord, no AI.
Code reads the words, never a model, and anything it is not sure of gives nothing ("years ago",
"long ago", "before the war", two different times in one line). A day is always a whole game day
in clock minutes. Nothing happens after it was learned (rule 3): a result that begins after the
learned minute is dropped to "words only", never clipped to fit; the one day it was learned on
ends at the learned minute, since that is as late as it can be. "last night" is read as the whole
day before, so it is "about" (a line learned just after midnight can mean a night in the same day).
A date said ("Day 3", a date with a year) needs no clock and is `said`; a count back needs the
learned minute (`worked_out`), and so does trusting a mark, whose closeness is the distance between
its day and the learned day.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from dmbot.timebot import calendar as cal
from dmbot.timebot import layout as lay
from dmbot.timebot import named_times
from dmbot.timebot.clock import MAX_DAY, MINUTES_PER_DAY, day_of
from dmbot.timebot.marks import Mark

# `when_from` values this reader gives (the fact's column holds the others)
SAID = "said"
WORKED_OUT = "worked_out"

_COUNTS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}  # fmt: skip
_NUMBER = "|".join([r"[0-9]{1,3}", *(w for w in _COUNTS if w not in ("a", "an"))])
# "a day ago" / "a week ago", but never "a days ago"
_AGO = re.compile(rf"(?<![0-9.])\b(?:({_NUMBER})\s+(days?|weeks?)|(an?)\s+(day|week))\s+ago\b")
_YESTERDAY = re.compile(r"\b(yesterday|last night)\b")
_TODAY = re.compile(r"\b(today|this morning)\b(?!')")
# Words that make a count a guess or a longer phrase ("half a day ago", "a week and a day ago",
# "the day before yesterday", "about two days ago"): the words are kept, no number is worked out.
_HEDGED = re.compile(
    r"\bhalf\b|\band\b|\bbefore yesterday\b|\b(about|around|roughly|nearly|almost|over|"
    r"under|some|several|few|least|most|than|or)\b|[0-9]\.[0-9]"
)


@dataclass(frozen=True, slots=True)
class When:
    """What the words say about when it happened. Every field empty is "words only"."""

    earliest: int | None = None
    latest: int | None = None
    when_from: str = ""
    when_in: str = ""


def read_when(
    words: str | None,
    learned_minute: int | None,
    calendar: cal.Calendar | None = None,
    marks: Iterable[Mark] = (),
) -> When:
    """What the words say about when it happened, learned at `learned_minute` (None when the
    clock did not know). Order: counted back from now, then a day or calendar date, then a season
    or moon time; anything else is `When()`."""
    if not words or not words.strip():
        return When()
    low = " ".join(words.lower().split())
    learned = learned_minute if _is_minute(learned_minute) else None
    calendar = calendar or cal.Calendar()

    back = _days_back(low)
    dated = _said_day(words, calendar, learned)
    if back is not None and dated is not None:
        return When()  # a count and a date in one line: DMbot can't tell which
    if back is not None:
        if back is False or learned is None:
            return When()
        return _span(day_of(learned) - back, learned, WORKED_OUT)
    if dated is not None:
        return _span(dated, learned, SAID)

    named = named_times.read(words)
    if named is None:
        return When()
    when_in = named.to_json()
    # A mark is where the clock stood when that time was said, so how far its day is from the
    # learned day is how close the two were learned (2.4a); with no learned minute nothing says,
    # and no mark is trusted.
    days = (
        {
            d
            for m in marks
            if (d := m.game_day_of(named, days_apart=day_of(learned) - m.game_day)) is not None
        }
        if learned is not None
        else set()
    )
    if len(days) != 1:
        return When(when_in=when_in)
    got = _span(days.pop(), learned, WORKED_OUT)
    return When(got.earliest, got.latest, got.when_from, when_in)


def _is_minute(value: object) -> bool:
    return type(value) is int and value >= 0


def _days_back(low: str) -> int | bool | None:
    """How many days before the learned day the words say: None for no such words, False for
    words that say two different ones or hedge ("about two days ago")."""
    found: set[int] = set()
    for match in _AGO.finditer(low):
        word = match.group(1) or match.group(3)
        unit = match.group(2) or match.group(4)
        count = int(word) if word.isdigit() else _COUNTS[word]
        found.add(count * (7 if unit.startswith("week") else 1))
    if _YESTERDAY.search(low):
        found.add(1)
    if _TODAY.search(low):
        found.add(0)
    if not found:
        return None
    if len(found) != 1 or _HEDGED.search(low):
        return False
    return found.pop()


def _said_day(words: str, calendar: cal.Calendar, learned: int | None) -> int | None:
    """The game day a date in the words names (its last coming at or before the learned day when
    it has no year), or None. Without a learned minute only a date that needs none is read: the
    two readings of "today" must agree."""
    if learned is not None:
        return _date_day(words, calendar, day_of(learned))
    low, high = _date_day(words, calendar, 1), _date_day(words, calendar, MAX_DAY)
    return low if low == high else None


def _date_day(words: str, calendar: cal.Calendar, today: int) -> int | None:
    if calendar.kind == cal.HARPTOS and calendar.start is not None:
        start = lay.Start(calendar.start.year, calendar.start.ordinal)
        return lay.HARPTOS.parse(words, start, today=today, direction=lay.LAST)
    if calendar.layout is not None and calendar.layout_start is not None:
        return calendar.layout.parse(words, calendar.layout_start, today=today, direction=lay.LAST)
    return lay.day_n_in(words)


def _span(day: int, learned: int | None, source: str) -> When:
    """The whole game day as a span, or `When()` when it is not a day the clock has or it began
    after it was learned."""
    if not 1 <= day <= MAX_DAY:
        return When()
    first = cal.minute_of(day)
    last = first + MINUTES_PER_DAY - 1
    if learned is not None:
        if first > learned:
            return When()
        last = min(last, learned)
    return When(first, last, source)
