"""The built-in seasons and phases of the moon, read from words and ordered, with no calendar
(#5388, docs/design/fact_times.md 2.4a): pure, no Discord, no database, no AI.

"The 2nd day of summer" comes before "the 3rd day of summer", and within one moon the new moon
comes before the full moon. That is an order inside a named time, kept beside the words; it is
never a day number made up. A campaign's own calendar wins over these words, and that is decided
by the caller, not here.

Strict, like every reader in `timebot`: a season word is read only inside a time phrase ("in the
fall", "last spring", "the 2nd day of summer"). "The fall of the city", "a hot spring" and a bare
"half moon" are never read, and words that hold two times are none. The "which one" words are
kept as said: DMbot never decides that "last summer" and "this summer" are one summer.

Not read in this slice (left as words): a bare quarter moon with no waxing or waning, and the
tie "the full moon after it"; only "that same moon" ties two phases here, or a DM's mark.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Literal

Cycle = Literal["season", "moon"]
Edge = Literal["", "first", "last"]
Part = Literal["", "early", "middle", "late"]
Direction = Literal["before", "same", "after"]

SEASONS = ("spring", "summer", "autumn", "winter")
PHASES = ("new", "waxing", "full", "waning")  # in the order a moon goes through them
PARTS = ("early", "middle", "late")

# DMbot's own stated limits for "the same one" (2.4a): a season does not come round again within
# 30 game days, nor a moon within 7. Kept in one place so a ruling changes one line.
SEASON_SAME_DAYS = 30
MOON_SAME_DAYS = 7

MAX_DAY = 99  # no season is longer than that; a bigger number is a slip of the tongue
MAX_NIGHTS = 7  # nights counted from a phase stay inside it, about a week


@dataclass(frozen=True, slots=True)
class NamedTime:
    """Where a time sits inside a season or a moon, as the words said it.

    `which` is the "which one" words kept as said: "" (summer, this summer, that summer), "last",
    or "N ago" ("2 ago" for "two summers ago"). At most one of `day`, `edge`, `part`, `nights`
    is set. `day` counts from 2 (the first day is `edge="first"`); `nights` is signed (negative
    is before the phase) and only a moon has it; `tied` is only the words "that same moon".
    `apart` is the DM's "a different summer" (fact_times 2.7): a time marked so is never the same
    one as any other.
    """

    cycle: Cycle
    time: str
    which: str = ""
    day: int | None = None
    edge: Edge = ""
    part: Part = ""
    nights: int | None = None
    tied: bool = False
    apart: bool = False

    def __post_init__(self) -> None:
        if self.cycle == "season":
            ok = self.time in SEASONS and self.nights is None and not self.tied
        elif self.cycle == "moon":
            ok = self.time in PHASES and self.day is None and not self.edge and not self.part
        else:
            ok = False
        placed = sum(
            [self.day is not None, bool(self.edge), bool(self.part), self.nights is not None]
        )
        if not ok or placed > 1 or not _which_ok(self.which):
            raise ValueError("not a named time")
        if self.day is not None and not 2 <= self.day <= MAX_DAY:
            raise ValueError("not a named time")
        if self.edge not in ("", "first", "last") or self.part not in ("", *PARTS):
            raise ValueError("not a named time")
        if self.nights is not None and not (0 < abs(self.nights) <= MAX_NIGHTS):
            raise ValueError("not a named time")

    def to_json(self) -> str:
        """The one small value kept on a fact (`when_in`), empty fields left out."""
        data: dict[str, object] = {"cycle": self.cycle, "time": self.time}
        if self.which:
            data["which"] = self.which
        if self.day is not None:
            data["day"] = self.day
        if self.edge:
            data["edge"] = self.edge
        if self.part:
            data["part"] = self.part
        if self.nights is not None:
            data["nights"] = self.nights
        if self.tied:
            data["tied"] = True
        if self.apart:
            data["apart"] = True
        return json.dumps(data, sort_keys=True, separators=(",", ":"))

    @classmethod
    def from_json(cls, text: str | None) -> NamedTime | None:
        """Read it back, checked whole: anything unexpected is None, never a half-read value."""
        if not text:
            return None
        try:
            data = json.loads(text)
        except ValueError:
            return None
        if not isinstance(data, dict) or not set(data) <= _KEYS:
            return None
        day, nights = data.get("day"), data.get("nights")
        for number in (day, nights):
            if number is not None and (type(number) is not int):
                return None
        if not isinstance(data.get("tied", False), bool) or not isinstance(
            data.get("apart", False), bool
        ):
            return None
        try:
            return cls(
                cycle=data.get("cycle"),  # type: ignore[arg-type]  # checked in __post_init__
                time=data.get("time"),  # type: ignore[arg-type]
                which=data.get("which", ""),
                day=day,
                edge=data.get("edge", ""),
                part=data.get("part", ""),
                nights=nights,
                tied=data.get("tied", False),
                apart=data.get("apart", False),
            )
        except (ValueError, TypeError):
            return None


_KEYS = {"cycle", "time", "which", "day", "edge", "part", "nights", "tied", "apart"}
_AGO = re.compile(r"[2-9]\d? ago|1\d{1,2} ago")


def _which_ok(which: object) -> bool:
    return isinstance(which, str) and (which in ("", "last") or bool(_AGO.fullmatch(which)))


@dataclass(frozen=True, slots=True)
class Order:
    """How two times of the same one compare: `distance` is in days (a season) or nights (a
    moon) when the words give it, else None. Two times nothing orders have no Order at all."""

    direction: Direction
    distance: int | None = None


def same_one(
    a: NamedTime,
    b: NamedTime,
    *,
    same_session: bool = False,
    days_apart: float | None = None,
    one_moon: bool = False,
) -> bool:
    """Are these two times the same summer (or the same moon)? All three must hold (2.4a):
    the same season or phase, the same "which one" words, and learned close together: in the same
    session, or, where the game clock knew both moments, within 30 game days (7 for the moon).

    `one_moon` says something else ties two different phases to one moon (the words "that same
    moon", or a mark): then different phases of the moon can be the same one."""
    if a.apart or b.apart:
        return False  # the DM said this is a different one (fact_times 2.7): never tied to another
    if a.cycle != b.cycle or a.which != b.which:
        return False
    if a.time != b.time and not (a.cycle == "moon" and (one_moon or (a.tied and b.tied))):
        return False
    if same_session:
        return True
    limit = SEASON_SAME_DAYS if a.cycle == "season" else MOON_SAME_DAYS
    return days_apart is not None and abs(days_apart) <= limit


def compare(
    a: NamedTime,
    b: NamedTime,
    *,
    same_session: bool = False,
    days_apart: float | None = None,
    one_moon: bool = False,
) -> Order | None:
    """Order two times of the same one, or None when nothing orders them (2.4a's table). `before`
    means `a` came first. Never guesses: a day against a part, or two seasons, is None."""
    one = one_moon or (a.tied and b.tied)
    if not same_one(a, b, same_session=same_session, days_apart=days_apart, one_moon=one):
        return None
    if a.cycle == "moon":
        return _compare_moon(a, b)
    return _compare_season(a, b)


def _direction(first: float, second: float) -> Direction:
    return "before" if first < second else "after" if first > second else "same"


def _compare_season(a: NamedTime, b: NamedTime) -> Order | None:
    if a.day is not None and b.day is not None:
        return Order(_direction(a.day, b.day), abs(a.day - b.day))
    if a.edge and b.edge:  # first, then last
        distance = 0 if a.edge == b.edge else None
        return Order(_direction(a.edge == "last", b.edge == "last"), distance)
    # The first day is day 1, so its distance to a numbered day N is N - 1 (Supervisor, #5390);
    # the last day's day number is not known, so it has no distance.
    if a.edge and b.day is not None:
        return Order(
            "before" if a.edge == "first" else "after", b.day - 1 if a.edge == "first" else None
        )
    if a.day is not None and b.edge:
        return Order(
            "after" if b.edge == "first" else "before", a.day - 1 if b.edge == "first" else None
        )
    if a.part and b.part:
        return Order(_direction(PARTS.index(a.part), PARTS.index(b.part)))
    return None


def _compare_moon(a: NamedTime, b: NamedTime) -> Order | None:
    if a.time == b.time:  # nights counted from one phase: the phase itself is night 0
        first, second = a.nights or 0, b.nights or 0
        return Order(_direction(first, second), abs(first - second))
    if a.nights is not None or b.nights is not None:
        return None  # a night before the new moon is the last cycle's: counts order one phase only
    return Order(_direction(PHASES.index(a.time), PHASES.index(b.time)))


# ---- the reader ----

_SEASON_WORDS = {
    "spring": "spring",
    "summer": "summer",
    "autumn": "autumn",
    "fall": "autumn",
    "winter": "winter",
}
_SEASON = r"(?:spring|summer|autumn|fall|winter)"
_SEASON_PL = r"(?:springs|summers|autumns|falls|winters)"
_NUMBERS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}  # fmt: skip
_NUM = r"(?:\d{1,2}|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
_ORDINALS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7,
    "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12,
}  # fmt: skip
_ORD = (
    r"(?:\d{1,2}(?:st|nd|rd|th)|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth"
    r"|tenth|eleventh|twelfth|last)"
)
_LEAD = r"(?:in|during|at|on|by|since|until|through|last|this|that)"
_TOKENS = re.compile(
    r"\b(?:spring|summer|autumn|fall|winter|midsummer|midwinter|moon"
    r"|springs|summers|autumns|falls|winters|moons)\b"
)
_PHASE = (
    r"(?:new|full|waxing(?:\s+(?:crescent|gibbous|quarter))?"
    r"|waning(?:\s+(?:crescent|gibbous|quarter))?)"
)

_AFTER = (
    r"(?=\s*(?:$|[,.;:!?)])|\s+(?:and|or|but|when|while|we|they|he|she|i|you|it|there|the|a|an"
    r"|then|so|because|until|before|after|since|as|with|to|for|at|on|in|by|from|which|who|had"
    r"|has|have|did|ran|met|went|came|saw)\b)"
)  # what may follow a season word: "summer festival", "spring's" and "fall of" are not times
_SEASON_AGO = re.compile(rf"\b({_NUM})\s+({_SEASON_PL})\s+(?:ago|back)\b")
_SEASON_DAY = re.compile(
    rf"\b(?:the\s+)?({_ORD})\s+day\s+of\s+(?:(this|that|last|the)\s+)?({_SEASON})\b{_AFTER}"
)
_SEASON_PART = re.compile(
    rf"\b(?:(last|this|that)\s+)?(early|late)\s+(?:(last|this|that)\s+)?({_SEASON})\b{_AFTER}"
)
_SEASON_MIDDLE = re.compile(
    rf"\b(?:the\s+)?(middle|start|beginning|end)\s+of\s+(?:(this|that|last|the)\s+)?"
    rf"({_SEASON})\b{_AFTER}"
)
_SEASON_PLAIN = re.compile(
    rf"\b({_LEAD})\s+(?:(the|this|that|last)\s+)?(mid\s?)?({_SEASON})\b{_AFTER}"
)
_MOON_NIGHTS = re.compile(
    rf"\b(?:(the)\s+night|({_NUM}|a|one)\s+nights?)\s+(after|before)\s+(?:the|that)\s+({_PHASE})\s+moon\b"
)
_MOON_AGO = re.compile(rf"\b({_NUM})\s+({_PHASE})\s+moons\s+(?:ago|back)\b")
_MOON_PLAIN = re.compile(
    rf"\b(in|during|under|at|on|by|since|until|last|this|that)\s+(?:(the|this|that|last)\s+)?"
    rf"(?:({_PHASE})\s+moon|(dark)\s+of\s+the\s+moon)\b"
)


def read(text: str | None) -> NamedTime | None:
    """The one season or moon time the words say, or None. Words that name two times, or a season
    word that is not in a time phrase, are None."""
    if not text:
        return None
    low = " ".join(text.lower().replace("-", " ").split())
    tied = bool(re.search(r"\bsame moon\b", low))
    low = re.sub(r"\bsame moon\b", "", low)
    if len(_TOKENS.findall(low)) != 1:
        return None
    return _read_season(low) or _read_moon(low, tied)


def _number(word: str) -> int:
    return int(word) if word.isdigit() else _NUMBERS[word]


def _which(*words: str | None) -> str:
    return "last" if "last" in words else ""


def _read_season(low: str) -> NamedTime | None:
    if m := _SEASON_AGO.search(low):
        count = _number(m.group(1))
        time = _SEASON_WORDS[m.group(2)[:-1]]
        return _try(cycle="season", time=time, which=f"{count} ago")
    if m := _SEASON_DAY.search(low):
        word = m.group(1)
        time = _SEASON_WORDS[m.group(3)]
        which = _which(m.group(2))
        if word == "last":
            return _try(cycle="season", time=time, which=which, edge="last")
        number = int(word[:-2]) if word[0].isdigit() else _ORDINALS[word]
        if number == 1:
            return _try(cycle="season", time=time, which=which, edge="first")
        return _try(cycle="season", time=time, which=which, day=number)
    if m := _SEASON_PART.search(low):
        return _try(
            cycle="season", time=_SEASON_WORDS[m.group(4)], part=m.group(2),
            which=_which(m.group(1), m.group(3)),
        )  # fmt: skip
    if m := _SEASON_MIDDLE.search(low):
        part = {"middle": "middle", "start": "early", "beginning": "early", "end": "late"}[
            m.group(1)
        ]
        return _try(
            cycle="season", time=_SEASON_WORDS[m.group(3)],
            which=_which(m.group(2)), part=part,
        )  # fmt: skip
    if m := _SEASON_PLAIN.search(low):
        lead, article, mid, word = m.groups()
        which = _which(lead, article)
        time = _SEASON_WORDS[word]
        if mid:  # midsummer, midwinter: the middle of that season
            if time not in ("summer", "winter"):
                return None
            return _try(cycle="season", time=time, which=which, part="middle")
        return _try(cycle="season", time=time, which=which)
    return None


def _read_moon(low: str, tied: bool) -> NamedTime | None:
    if m := _MOON_NIGHTS.search(low):
        the, count, direction, phase = m.groups()
        nights = 1 if the or count in ("a", "one") else _number(count)
        if direction == "before":
            nights = -nights
        return _try(cycle="moon", time=_phase(phase), nights=nights, tied=tied)
    if m := _MOON_AGO.search(low):
        return _try(
            cycle="moon", time=_phase(m.group(2)), which=f"{_number(m.group(1))} ago",
            tied=tied,
        )  # fmt: skip
    if m := _MOON_PLAIN.search(low):
        lead, article, phase, dark = m.groups()
        time = "new" if dark else _phase(phase)
        return _try(cycle="moon", time=time, which=_which(lead, article), tied=tied)
    return None


def _phase(words: str) -> str:
    first = words.split()[0]
    return first if first in PHASES else "new"


def _try(**fields: object) -> NamedTime | None:
    """Build it, or None when the words said something the shape does not allow ("two moons ago"
    is fine; "1 summers ago", a day past 99 and the like are not read)."""
    try:
        return NamedTime(**fields)  # type: ignore[arg-type]  # checked in __post_init__
    except ValueError:
        return None
