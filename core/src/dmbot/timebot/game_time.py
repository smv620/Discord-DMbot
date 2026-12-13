"""The game-time tools' executor (#5469, slice 1; the Expert's design note is on that issue).

Three calls the sidebar's AI may be offered later: `calendar`, `when` and `between`. All the
arithmetic is here, in code, so the model only words what comes back (docs/design/calendars.md,
section 8: no AI date sums). Slice 1 knows today, dates and the DM's marks; events (visits, time
limits, sessions) come in slice 4, and until then an event is "nothing by that name".

Pure and strict: no Discord, no database, no AI. The executor is built for ONE question with a
fixed view (the calendar, today's day and the marks); no call has an input for who is asking or
which campaign, so a model cannot ask its way past the scope. Every result is a plain dict carrying
its `source` in the words the answer must cite, and a miss has one short `reason` that is the same
whatever was missing, so a hidden thing can never be told apart from one that is not there.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from dmbot.timebot import calendar_setting, named_times
from dmbot.timebot import layout as lay
from dmbot.timebot.calendar import Calendar
from dmbot.timebot.clock import MINUTES_PER_DAY, day_of
from dmbot.timebot.marks import Mark

SOURCE_CALENDAR = "your calendar"
SOURCE_CLOCK = "the game clock"
SOURCE_MARK = "a mark you set"

NOTHING = "nothing_by_that_name"  # the same reason for a true miss and for a hidden thing
NOT_KNOWN = "time_not_known"
MAX_MATCHES = 3  # (a `when` gives at most this many)

_DAY_N = re.compile(r"^\s*day\s+(\d{1,5})\s*$", re.IGNORECASE)
KINDS = ("today", "date", "event")


@dataclass(frozen=True, slots=True)
class View:
    """What the tools may read, fixed when the executor is made: the calendar, today's game minute
    (None with no clock, or for a split party whose time the asker may not have) and the marks."""

    calendar: Calendar
    minute: int | None
    marks: Sequence[Mark] = ()


def days_words(n: int) -> str:
    """ "12 days (1 week and 5 days)": a count of days as it should be said, worded here so the
    model never has to do the sum. Weeks are given only for a seven-day week."""
    plain = "1 day" if n == 1 else f"{n} days"
    if n < 7:
        return plain
    weeks, rest = divmod(n, 7)
    part = f"{weeks} week" + ("s" if weeks != 1 else "")
    if rest:
        part += f" and {rest} day" + ("s" if rest != 1 else "")
    return f"{plain} ({part})"


@dataclass(slots=True)
class GameTime:
    """One question's executor. `refs` are the short names (`t1`, `t2`) `when` hands out so that
    `between` can name a thing again; they live for this one answer."""

    view: View
    refs: dict[str, int] = field(default_factory=dict)

    # -- the three calls ---------------------------------------------------------------------

    def calendar(self) -> dict[str, Any]:
        """The calendar, in order, with today: `calendar_setting.reference_lines`' own words."""
        lines = calendar_setting.reference_lines(self.view.calendar, self.view.minute)
        out: dict[str, Any] = {"found": True, "lines": lines, "source": SOURCE_CALENDAR}
        marks = [self._mark_words(m) for m in self.view.marks]
        if marks:
            out["marks"] = marks
        return out

    def when(self, what: Mapping[str, Any], plus_days: int = 0) -> dict[str, Any]:
        """When a moment is (or is due), with `plus_days` added (may be negative)."""
        if type(plus_days) is not int:
            return _miss(NOTHING)
        found = self._resolve(what)
        if found is None:
            return _miss(self._why(what))
        number, label, source = found
        number += plus_days
        if not 1 <= number <= lay.MAX_DAY_NUMBER:
            return _miss(NOT_KNOWN)
        ref = f"t{len(self.refs) + 1}"
        if len(self.refs) >= MAX_MATCHES * 3:  # (a runaway loop of calls gets no more names)
            return _miss(NOTHING)
        self.refs[ref] = number
        return {
            "found": True,
            "matches": [
                {
                    "ref": ref,
                    "label": label + (f" {_signed(plus_days)} days" if plus_days else ""),
                    "date": self._words(number),
                    "about": False,
                    "source": source,
                }
            ],
        }

    def between(self, a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, Any]:
        """Which of two moments comes first and how many days apart, already worded."""
        first, second = self._resolve(a), self._resolve(b)
        if first is None or second is None:
            return {
                "known": False,
                "sure": "not_known",
                "reason": NOT_KNOWN if (first is None and second is None) else NOTHING,
            }
        x, y = first[0], second[0]
        gap = abs(y - x)
        order = "same" if x == y else ("a" if x < y else "b")
        return {
            "known": True,
            "sure": "exact",
            "first": order,
            "days": gap,
            "apart": "the same day" if gap == 0 else days_words(gap),
            "source": sorted({first[2], second[2]}),
        }

    # -- reading a moment ---------------------------------------------------------------------

    def _today(self) -> int | None:
        return None if self.view.minute is None else day_of(self.view.minute)

    def _resolve(self, what: Mapping[str, Any]) -> tuple[int, str, str] | None:
        """(game day, label, source) of a moment `{kind, text}`, or None. A ref from `when` also
        stands for its day. Strict: anything else (an unknown kind, a missing text) is None."""
        if not isinstance(what, Mapping):
            return None
        kind, text = what.get("kind"), what.get("text")
        if text is not None and not isinstance(text, str):
            return None
        if kind == "today":
            today = self._today()
            return None if today is None else (today, "today", SOURCE_CLOCK)
        if kind == "ref" and text in self.refs:
            return self.refs[text], text, SOURCE_CALENDAR
        if kind == "date" and text:
            return self._date(text)
        return None  # ("event": slice 4)

    def _date(self, text: str) -> tuple[int, str, str] | None:
        said = _DAY_N.match(text)
        if said is not None:
            counted = int(said.group(1))
            return (counted, f"Day {counted}", SOURCE_CALENDAR) if counted >= 1 else None
        today = self._today()
        found = calendar_setting.layout_and_start(self.view.calendar)
        if found is not None:
            layout, start = found
            number = layout.parse(text, start, today=today or 1, direction=lay.NEXT)
            if number is not None:
                return number, text.strip(), SOURCE_CALENDAR
        return self._by_mark(text, today)

    def _by_mark(self, text: str, today: int | None) -> tuple[int, str, str] | None:
        """ "the 2nd day of summer" a mark pins to a real day (fact_times 2.4a)."""
        named = named_times.read(text)
        if named is None:
            return None
        for mark in self.view.marks:
            apart = None if today is None else abs(today - mark.game_day)
            number = mark.game_day_of(named, days_apart=None if apart is None else float(apart))
            if number is not None:
                return number, text.strip(), SOURCE_MARK
        return None

    def _why(self, what: Mapping[str, Any]) -> str:
        if isinstance(what, Mapping) and what.get("kind") == "today":
            return NOT_KNOWN  # (no clock)
        return NOTHING

    def _words(self, number: int) -> str:
        return self.view.calendar.words((number - 1) * MINUTES_PER_DAY)

    def _mark_words(self, mark: Mark) -> str:
        return f"{self._words(mark.game_day)} is marked as {mark.time.time}"


def _miss(reason: str) -> dict[str, Any]:
    return {"found": False, "reason": reason}


def _signed(n: int) -> str:
    return f"+{n}" if n > 0 else str(n)
