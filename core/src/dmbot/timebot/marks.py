"""The DM's mark: "today is the 10th day of summer" (#5389, docs/design/fact_times.md 2.4a, 7a).

A mark pins one game day to a place inside a season or a moon. From then on a time of that same
summer ("the 2nd day of summer") is a real game day, and two phases of the same moon are ordered.
Pure: the shape, its checks and the arithmetic only. Who may set a mark (only the DM's clear words
or button), where it is stored and how the parser uses it come later (7b); nothing here reads
Discord or a database.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass

from dmbot.timebot.named_times import NamedTime, Order, compare, same_one


@dataclass(frozen=True, slots=True)
class Mark:
    """This game day (`game_day`, the clock's "Day N", from 1) sits at `time` in its cycle.

    A season mark must say which day of the season it is (the first day counts as day 1); a part
    or "the last day" gives no number to count from, so it is not a mark. A moon mark is a phase,
    with the nights after or before it when said."""

    game_day: int
    time: NamedTime

    def __post_init__(self) -> None:
        if self.game_day < 1 or self.position is None:
            raise ValueError("not a mark")

    @property
    def position(self) -> int | None:
        """The day of the season (1 for the first day), or the nights from the moon phase (0 on
        the phase itself); None when the words give nothing to count from."""
        t = self.time
        if t.cycle == "moon":
            return t.nights or 0
        if t.day is not None:
            return t.day
        return 1 if t.edge == "first" else None

    @property
    def key(self) -> tuple[str, str]:
        """At most one mark per cycle and "which one" words."""
        return (self.time.cycle, self.time.which)

    def game_day_of(
        self,
        other: NamedTime,
        *,
        same_session: bool = False,
        days_apart: float | None = None,
    ) -> int | None:
        """The game day of a time of the same summer (or moon) as this mark, or None when it is
        not the same one, or the words give no distance (a part, the last day, another phase).
        `same_session` and `days_apart` are how close `other` was learned to the mark (2.4a)."""
        if not same_one(self.time, other, same_session=same_session, days_apart=days_apart):
            return None
        ours = self.position
        if ours is None:
            return None
        if other.cycle == "moon":
            if other.time != self.time.time:
                return None
            theirs: int | None = other.nights or 0
        elif other.day is not None:
            theirs = other.day
        else:
            theirs = 1 if other.edge == "first" else None
        if theirs is None:
            return None
        day = self.game_day + (theirs - ours)
        return day if day >= 1 else None  # before Day 1 is not a day the clock has

    def compare(
        self,
        a: NamedTime,
        b: NamedTime,
        *,
        same_session: bool = False,
        days_apart: float | None = None,
        a_same_session: bool = False,
        a_days_apart: float | None = None,
        b_same_session: bool = False,
        b_days_apart: float | None = None,
    ) -> Order | None:
        """Order two times, with this mark tying them to one moon: two different phases that are
        each the mark's moon are ordered, which nothing else orders (2.4a). `same_session` and
        `days_apart` say how close `a` and `b` were learned to each other; the `a_` and `b_` ones
        how close each was learned to the mark, since those are three different pairs."""
        one_moon = (
            a.cycle == "moon"
            and same_one(
                self.time, a, same_session=a_same_session, days_apart=a_days_apart, one_moon=True
            )
            and same_one(
                self.time, b, same_session=b_same_session, days_apart=b_days_apart, one_moon=True
            )
        )
        return compare(a, b, same_session=same_session, days_apart=days_apart, one_moon=one_moon)

    def to_json(self) -> str:
        return json.dumps(
            {"day": self.game_day, "in": json.loads(self.time.to_json())},
            sort_keys=True,
            separators=(",", ":"),
        )

    @classmethod
    def from_json(cls, text: str | None) -> Mark | None:
        if not text:
            return None
        try:
            data = json.loads(text)
        except ValueError:
            return None
        return cls._from_data(data)

    @classmethod
    def _from_data(cls, data: object) -> Mark | None:
        if not isinstance(data, dict) or set(data) != {"day", "in"}:
            return None
        day = data["day"]
        if type(day) is not int or not isinstance(data["in"], dict):
            return None
        time = NamedTime.from_json(json.dumps(data["in"]))
        if time is None:
            return None
        try:
            return cls(game_day=day, time=time)
        except ValueError:
            return None


def marks_ok(marks: Iterable[Mark]) -> bool:
    """At most one mark per cycle and "which one" (a second would say two things about the same
    summer)."""
    keys = [m.key for m in marks]
    return len(keys) == len(set(keys))


def marks_to_json(marks: Iterable[Mark]) -> str:
    """The short list kept beside the calendar columns; refuses a list that breaks the rule."""
    items = list(marks)
    if not marks_ok(items):
        raise ValueError("two marks for one cycle")
    return json.dumps(
        [json.loads(m.to_json()) for m in items], sort_keys=True, separators=(",", ":")
    )


def marks_from_json(text: str | None) -> list[Mark] | None:
    """Read the list back whole: a bad entry, or two for one cycle, makes it None, never a part."""
    if not text:
        return []
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, list):
        return None
    marks = [Mark._from_data(item) for item in data]
    if any(m is None for m in marks):
        return None
    found = [m for m in marks if m is not None]
    return found if marks_ok(found) else None
