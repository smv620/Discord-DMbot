"""What the DM's 📅 Change when writes on a kept visit (fact_times.md 2.7, slice 5): pure, no
database. The store calls `changes` to get the columns to write; the Discord menu and the website
read the DM's words into a `VisitWhen` first, so nothing here reads words."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

from dmbot.memory.models import DM, MemoryRuleError, Relation, when_fits
from dmbot.timebot import named_times
from dmbot.timebot import when_words as when_words_mod
from dmbot.timebot.calendar import Calendar, minute_of
from dmbot.timebot.clock import MAX_DAY, MINUTES_PER_DAY, day_of

DAY, LEARNED, UNKNOWN, APART = "day", "learned", "unknown", "apart"
KINDS = (DAY, LEARNED, UNKNOWN, APART)

AFTER_LEARNED = "That day is after the table heard about it. Pick Day {day} or earlier."
NO_LEARNED_TIME = "DMbot doesn't know when the table heard about it. Pick a day instead."
NO_SUCH_DAY = "DMbot's calendar has no such day. Try Day 1 or later."
NO_NAMED_TIME = "This visit has no summer or moon to change."
LEARNED_AFTER = " · learned on {day}"  # (after a visit's line: when the table learned it, #5362)
CANT_READ = "I couldn't read that. Try “Day 12” or a date from your calendar."


@dataclass(frozen=True, slots=True)
class VisitWhen:
    """The DM's choice: a game day (`day`), as it was learned, not known, or, for a season or moon
    time, a different one from the others (`apart`)."""

    kind: str
    day: int | None = None

    def __post_init__(self) -> None:
        if self.kind not in KINDS or (self.kind == DAY) != (self.day is not None):
            raise ValueError("visit when")
        if self.day is not None and not (type(self.day) is int and 1 <= self.day <= MAX_DAY):
            raise ValueError("visit when")


def changes(visit: Relation, choice: VisitWhen) -> dict[str, object]:
    """The columns to write on `visit` for this choice, always `when_from` "dm" (the DM's word
    outranks the reader's and the parser's). Raises `MemoryRuleError`, in plain words, for a day
    after the table learned it (rule 3: refused, never clipped), as learned with no learned time,
    or "different" on a visit with no season or moon in it."""
    learned = visit.learned_game_time
    if choice.kind == DAY:
        assert choice.day is not None
        first = minute_of(choice.day)
        span = (first, first + MINUTES_PER_DAY - 1)
        if learned is not None and first > learned:
            raise MemoryRuleError(AFTER_LEARNED.format(day=day_of(learned)))
        if learned is not None:
            span = (span[0], min(span[1], learned))  # (the day it was learned ends there)
        if not when_fits(span[0], span[1], learned):
            raise MemoryRuleError(NO_SUCH_DAY)
        # (`from_game_time` is the known day, fact_times 2.2, so an as-of reading sees it, #5429)
        return {
            "when_from": DM,
            "when_earliest": span[0],
            "when_latest": span[1],
            "from_game_time": span[0],
        }
    if choice.kind == LEARNED:
        if learned is None:
            raise MemoryRuleError(NO_LEARNED_TIME)
        return {
            "when_from": DM,
            "when_earliest": learned,
            "when_latest": learned,
            "from_game_time": learned,
        }
    if choice.kind == UNKNOWN:
        # (no span and no named time: only "no later than it was learned" is left, rule 3)
        return {
            "when_from": DM,
            "when_earliest": None,
            "when_latest": None,
            "when_in": "",
            "from_game_time": None,  # (no known day: an old one must not outlive the choice)
        }
    named = named_times.NamedTime.from_json(visit.when_in)
    if named is None:
        raise MemoryRuleError(NO_NAMED_TIME)
    return {"when_from": DM, "when_in": dataclasses.replace(named, apart=True).to_json()}


def day_from_text(text: str, calendar: Calendar, learned: int | None) -> int | None:
    """The game day the DM's box says: a bare number is "Day N", otherwise "Day 12", a date of the
    campaign's calendar, or a count back ("two days ago"), read by code (`when_words`), never the
    AI. None when it can't be read. A date after the table learned it is still returned: the
    store refuses it in plain words (rule 3), so the DM learns why."""
    words = " ".join(text.split())
    if not words or not words.isprintable():
        return None
    if words.isdigit() and len(words) <= 5:
        words = f"Day {words}"
    for at in (learned, None):  # (a count back needs the learned time; a date said never does)
        got = when_words_mod.read_when(words, at, calendar)
        if got.earliest is not None:
            return day_of(got.earliest)
    return None


def different_label(when_in: str) -> str:
    """The words of the "different" choice ("A different summer", "A different moon"), or "" when
    the visit has no season or moon time in it (or the DM has already split it off)."""
    named = named_times.NamedTime.from_json(when_in)
    if named is None or named.apart:
        return ""
    label = f"A different {named.time if named.cycle == 'season' else 'moon'}"
    return label if len(label) <= 25 else "A different season"  # (a menu label's limit)
