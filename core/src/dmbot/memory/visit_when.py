"""What the DM's 📅 Change when writes on a kept visit (fact_times.md 2.7, slice 5): pure, no
database. The store calls `changes` to get the columns to write; the Discord menu and the website
read the DM's words into a `VisitWhen` first, so nothing here reads words."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

from dmbot.memory.models import DM, MemoryRuleError, Relation, when_fits
from dmbot.timebot import named_times
from dmbot.timebot.calendar import minute_of
from dmbot.timebot.clock import MAX_DAY, MINUTES_PER_DAY, day_of

DAY, LEARNED, UNKNOWN, APART = "day", "learned", "unknown", "apart"
KINDS = (DAY, LEARNED, UNKNOWN, APART)

AFTER_LEARNED = "That day is after the table heard about it. Pick Day {day} or earlier."
NO_LEARNED_TIME = "DMbot doesn't know when the table heard about it. Pick a day instead."
NO_SUCH_DAY = "DMbot's calendar has no such day. Try Day 1 or later."
NO_NAMED_TIME = "This visit has no summer or moon to change."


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
        return {"when_from": DM, "when_earliest": span[0], "when_latest": span[1]}
    if choice.kind == LEARNED:
        if learned is None:
            raise MemoryRuleError(NO_LEARNED_TIME)
        return {"when_from": DM, "when_earliest": learned, "when_latest": learned}
    if choice.kind == UNKNOWN:
        # (no span and no named time: only "no later than it was learned" is left, rule 3)
        return {"when_from": DM, "when_earliest": None, "when_latest": None, "when_in": ""}
    named = named_times.NamedTime.from_json(visit.when_in)
    if named is None:
        raise MemoryRuleError(NO_NAMED_TIME)
    return {"when_from": DM, "when_in": dataclasses.replace(named, apart=True).to_json()}
