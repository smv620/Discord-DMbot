"""The game-time tools' executor (#5469, slice 1; the Expert's design note is on that issue).

Three calls the sidebar's AI may be offered later: `calendar`, `when` and `between`. All the
arithmetic is here, in code, so the model only words what comes back (docs/design/calendars.md,
section 8: no AI date sums). Slice 1 knows today, dates and the DM's marks; slice 4 adds events
(a confirmed visit, a time limit, a session, the last long rest), handed in by the caller in the
view: this module still reads nothing.

Pure and strict: no Discord, no database, no AI. The executor is built for ONE question with a
fixed view (the calendar, today's day and the marks); no call has an input for who is asking or
which campaign, so a model cannot ask its way past the scope. Every result is a plain dict carrying
its `source` in the words the answer must cite, and a miss has one short `reason` that is the same
whatever was missing, so a hidden thing can never be told apart from one that is not there.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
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
MAX_REFS = 9  # (names one answer's calls may hand out)

_DAY_N = re.compile(r"^\s*day\s+(\d+)\s*$", re.IGNORECASE)
KINDS = ("today", "date", "event")


@dataclass(frozen=True, slots=True)
class View:
    """What the tools may read, fixed when the executor is made: the calendar, today's game minute
    (None with no clock, or for a split party whose time the asker may not have) and the marks."""

    calendar: Calendar
    minute: int | None
    marks: Sequence[Mark] = ()
    events: Sequence[Event] = ()


EVENT_KINDS = ("visit", "limit", "session", "rest")
# Words that say which kind of event a question means; the rest of its words name the thing.
_KIND_WORDS = {
    "limit": ("deadline", "limit", "due", "expires", "expire"),
    "rest": ("rest",),
    "session": ("session",),
    "visit": (
        "visit",
        "visited",
        "seen",
        "arrived",
        "arrive",
        "left",
        "leave",
        "leaving",
        "was",
        "met",
        "travelled",
        "traveled",
    ),
}
_SKIP = frozenset(
    [
        "the",
        "a",
        "an",
        "we",
        "our",
        "us",
        "of",
        "when",
        "did",
        "do",
        "does",
        "is",
        "are",
        "was",
        "were",
        "in",
        "at",
        "to",
        "on",
        "for",
        "from",
        "long",
        "last",
        "first",
        "next",
        "time",
        "day",
        "days",
        "happen",
        "happened",
        "go",
        "went",
        "get",
        "got",
        "how",
        "what",
        "which",
        "before",
        "after",
    ]
)
MAX_MATCHES = 3


@dataclass(frozen=True, slots=True)
class Event:
    """Something in the story with a time, as the caller read it for this one question: `day` is
    its game day (None when the story only has words for it, which go in `words`). The `label` is
    a DM-confirmed name or place, never free text from a transcript or a note, so a line in the
    story cannot steer the model through a tool."""

    label: str
    kind: str
    day: int | None
    source: str
    words: str = ""
    about: bool = False
    # Other names the event may be asked by (a character's other name, a place's spelling),
    # lowercased, so "the missing brother" can find the thread named for Garret (#5469 4b).
    names: frozenset[str] = frozenset()
    # What the caller's `later` needs to order this event against another with no day (a visit's
    # own record); opaque here and never shown to the model.
    order: Any = field(default=None, compare=False, repr=False)


# The full value lists, declared now so the tool definitions never change later and the remembered
# prompt stays remembered (slice 1 only gives some of them).
SURE = ("exact", "about", "order_only", "not_known")
COMING = ("next", "last")


def week_length(calendar: Calendar) -> int | None:
    """Days in the calendar's week, or None where it is not known: the count of its weekday names
    when it has them, 7 for plain days and a calendar of seasons only. Harptos has no weekday
    names (its week is a tenday), so it is counted in days only."""
    found = calendar_setting.layout_and_start(calendar)
    if found is None:
        return 7
    layout = found[0]
    if layout.weekdays:
        return len(layout.weekdays)
    if all(p.kind == lay.SEASON for p in layout.parts):
        return 7
    return None


def days_words(n: int, week: int | None = 7) -> str:
    """ "12 days (1 week and 5 days)": a count of days as it should be said, worded here so the
    model never has to do the sum. Weeks are given only where the week's length is known."""
    plain = "1 day" if n == 1 else f"{n} days"
    if week is None or n < week:
        return plain
    weeks, rest = divmod(n, week)
    part = f"{weeks} week" + ("s" if weeks != 1 else "")
    if rest:
        part += f" and {rest} day" + ("s" if rest != 1 else "")
    return f"{plain} ({part})"


@dataclass(slots=True)
class GameTime:
    """One question's executor. `refs` are the short names (`t1`, `t2`) `when` hands out so that
    `between` can name a thing again; they live for this one answer."""

    view: View
    refs: dict[str, tuple[int, str]] = field(default_factory=dict)
    # Which of two events with no day came later: 1 the first, -1 the second, 0 or None nothing
    # says (`visit_times.later`). Only used by `between`, for "after, how long isn't known".
    later: Callable[[Any, Any], int | None] | None = None
    # `when` also hands a ref to an event with no day (when it can be ordered), so a ref stands for
    # the same thing as the words did: the answer never depends on the route the model took.
    undated_refs: dict[str, Event] = field(default_factory=dict)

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
        if isinstance(what, Mapping) and what.get("kind") == "event":
            return self._when_event(what, plus_days)
        found = self._resolve(what)
        if found is None:
            return _miss(self._why(what))
        number, label, source = found
        number += plus_days
        if not 1 <= number <= lay.MAX_DAY_NUMBER:
            return _miss(NOT_KNOWN)
        # (a runaway loop of calls gets no more names)
        if len(self.refs) + len(self.undated_refs) >= MAX_REFS:
            return _miss(NOTHING)
        ref = f"t{len(self.refs) + len(self.undated_refs) + 1}"
        self.refs[ref] = (number, source)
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
        which = self._which_one(a, b)
        if which is not None:
            return which
        first, second = self._resolve(a), self._resolve(b)
        if first is None or second is None:
            ordered = self._order_only(a, b)
            if ordered is not None:
                return ordered
            # The reason never depends on which side or how many sides missed: only a clock that
            # is plainly absent on every missing side says "not known"; anything else is the one
            # reason a hidden thing and a missing one share.
            reasons = {self._why(w) for w, found in ((a, first), (b, second)) if found is None}
            return {
                "known": False,
                "sure": "not_known",
                "reason": NOT_KNOWN if reasons == {NOT_KNOWN} else NOTHING,
            }
        x, y = first[0], second[0]
        gap = abs(y - x)
        order = "same" if x == y else ("a" if x < y else "b")
        return {
            "known": True,
            "sure": "exact",
            "first": order,
            "days": gap,
            "apart": "the same day"
            if gap == 0
            else days_words(gap, week_length(self.view.calendar)),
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
            number, source = self.refs[text]
            return number, text, source
        if kind == "date" and text:
            coming = what.get("coming", "next")
            return self._date(text, coming if coming in COMING else "next")
        if kind == "event" and text:
            found = [e for e in self._events(text) if e.day is not None]
            if len(found) == 1 and found[0].day is not None:
                return found[0].day, found[0].label, found[0].source
        return None  # (no match, two or more matches: `between` asks which one first)

    def _date(self, text: str, coming: str = "next") -> tuple[int, str, str] | None:
        said = _DAY_N.match(text)
        if said is not None:
            counted = int(said.group(1))
            ok = 1 <= counted <= lay.MAX_DAY_NUMBER  # (past the clock's limit is not known)
            return (counted, f"Day {counted}", SOURCE_CALENDAR) if ok else None
        today = self._today()
        found = calendar_setting.layout_and_start(self.view.calendar)
        if found is not None:
            layout, start = found
            # "until" is next and "ago" is last, said by the model (intent, not arithmetic); a date
            # that is today is today either way, never a year away.
            if today is None:
                # No clock: a date that carries its own year reads the same whatever "today" is;
                # a yearless one would be counted from a made-up day, so it is not known.
                low = layout.parse(text, start, today=1, direction=lay.NEXT)
                high = layout.parse(text, start, today=lay.MAX_DAY_NUMBER, direction=lay.NEXT)
                return None if low is None or low != high else (low, text.strip(), SOURCE_CALENDAR)
            number = layout.parse(text, start, today=today, direction=lay.LAST)
            if number is None or number != today:
                direction = lay.LAST if coming == "last" else lay.NEXT
                number = layout.parse(text, start, today=today, direction=direction)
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
        if isinstance(what, Mapping) and what.get("kind") == "event":
            text = what.get("text")
            if isinstance(text, str) and any(e.day is None for e in self._events(text)):
                return NOT_KNOWN  # (the thing is there, its time is not)
        text = what.get("text") if isinstance(what, Mapping) else None
        if isinstance(text, str) and _DAY_N.match(text):
            return NOT_KNOWN  # ("Day 0", or past the clock's limit: a time the clock hasn't got)
        return NOTHING

    # -- events (slice 4) ---------------------------------------------------------------------

    def _events(self, text: str) -> list[Event]:
        """The events the free words name, at most `MAX_MATCHES`: first by the kind the words say
        (a deadline, a rest, a session, a visit), then every other word of the question must be a
        word of the label. Words alone, with no kind and nothing to name, match nothing."""
        words = re.findall(r"[a-z0-9']+", text.lower())
        kinds = {k for k, cues in _KIND_WORDS.items() if any(w in cues for w in words)}
        named = [
            w
            for w in words
            if w not in _SKIP and len(w) >= 3 and not any(w in c for c in _KIND_WORDS.values())
        ]
        if not kinds and not named:
            return []
        out: list[Event] = []
        for event in self.view.events:
            if kinds and event.kind not in kinds:
                continue
            label = set(re.findall(r"[a-z0-9']+", event.label.lower()))
            # (the words must fit the label alone, or the label with ONE other name: never a mix
            # of several other names)
            words_of = [label] + [label | set(re.findall(r"[a-z0-9']+", n)) for n in event.names]
            if any(all(w in one for w in named) for one in words_of):
                out.append(event)
        return out

    def _when_event(self, what: Mapping[str, Any], plus_days: int) -> dict[str, Any]:
        text = what.get("text")
        every = self._events(text) if isinstance(text, str) else []
        if not every:
            return _miss(NOTHING)
        found = every[:MAX_MATCHES]  # (the model sees three at most, and is told when more fit)
        matches: list[dict[str, Any]] = []
        for event in found:
            entry: dict[str, Any] = {"label": event.label, "about": event.about}
            number = None if event.day is None else event.day + plus_days
            if number is not None and 1 <= number <= lay.MAX_DAY_NUMBER:
                if len(self.refs) + len(self.undated_refs) >= MAX_REFS:
                    continue
                ref = f"t{len(self.refs) + len(self.undated_refs) + 1}"
                self.refs[ref] = (number, event.source)
                entry.update({"ref": ref, "date": self._words(number)})
            elif event.words or event.order is not None:
                if event.words:
                    entry["words"] = event.words  # (the story's own words: no day to count from)
                if event.order is not None and len(self.refs) + len(self.undated_refs) < MAX_REFS:
                    ref = f"t{len(self.refs) + len(self.undated_refs) + 1}"
                    self.undated_refs[ref] = event
                    entry["ref"] = ref
            else:
                continue
            entry["source"] = event.source
            matches.append(entry)
        if not matches:
            return _miss(NOT_KNOWN)
        out: dict[str, Any] = {"found": True, "matches": matches}
        if len(every) > MAX_MATCHES:
            out["more"] = True
        return out

    def _which_one(self, a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, Any] | None:
        """Two or more events fit one side: tell the model so it asks which, with a ref for each
        so the next call names one. None when neither side has that problem."""
        for what in (a, b):
            if not isinstance(what, Mapping) or what.get("kind") != "event":
                continue
            text = what.get("text")
            dated = [e for e in self._events(text) if e.day is not None] if text else []
            if len(dated) > 1:
                shown = self._when_event(what, 0)
                return {
                    "known": False,
                    "sure": "not_known",
                    "reason": "which_one",
                    "matches": shown.get("matches", []),
                    "more": len(dated) > MAX_MATCHES,
                }
        return None

    def _undated(self, what: Mapping[str, Any]) -> Event | None:
        """The one event a side names when it has no day (and has what `later` needs), else None."""
        if isinstance(what, Mapping) and what.get("kind") == "ref":
            return self.undated_refs.get(str(what.get("text")))
        if not isinstance(what, Mapping) or what.get("kind") != "event":
            return None
        text = what.get("text")
        found = self._events(text) if isinstance(text, str) and text else []
        if len(found) == 1 and found[0].day is None and found[0].order is not None:
            return found[0]
        return None

    def _order_only(self, a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, Any] | None:
        """Two events with no day, put in order by the story's own visit order: which came first,
        and that how long between isn't known. None when nothing orders them (the caller then
        says not known), so a guess is never made."""
        if self.later is None:
            return None
        x, y = self._undated(a), self._undated(b)
        if x is None or y is None:
            return None
        try:
            later = self.later(x.order, y.order)
        except Exception:  # (a record the order can't read is "not known", never a broken call)
            return None
        if later not in (1, -1):
            return None
        return {
            "known": True,
            "sure": "order_only",
            "first": "b" if later == 1 else "a",
            "apart": "how long between them isn't known",
            "source": sorted({x.source, y.source}),
        }

    def _words(self, number: int) -> str:
        return self.view.calendar.words((number - 1) * MINUTES_PER_DAY)

    def _mark_words(self, mark: Mark) -> str:
        return f"{self._words(mark.game_day)} is marked as {mark.time.time}"


def _miss(reason: str) -> dict[str, Any]:
    return {"found": False, "reason": reason}


def _signed(n: int) -> str:
    return f"+{n}" if n > 0 else str(n)
