"""The sidebar's game-time tools (#5469, slice 3): the three tool definitions the model may call,
the runner that answers them from `timebot.game_time` (all date arithmetic in code), and the
number check that refuses an answer holding a date or count no tool or summary gave.

The definitions are constants: the list is the same bytes on every call, so the service's
remembered system text stays remembered. Every field is always sent (strict tools have no optional
ones): `plus_days` is 0 and `coming` is "none" when they do not apply. Nothing here reads Discord
or a database; who is asking is fixed in the `GameTime` the runner is built with."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace

from dmbot.ai import Tool, ToolCall, ToolResult, ToolRunner, ToolTrace
from dmbot.memory.visit_times import VisitTime
from dmbot.sidebar import stage
from dmbot.timebot.game_time import Event, GameTime

_MOMENT = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["today", "date", "ref", "event"]},
        "text": {"type": "string"},
        "coming": {"type": "string", "enum": ["next", "last", "none"]},
    },
}

TOOLS: tuple[Tool, ...] = (
    Tool(
        "calendar",
        "The campaign's calendar: its months and festivals in order with their days, the extra "
        "day, the weekdays, and today's date. Use it for a question about the calendar itself.",
        {"type": "object", "properties": {}},
    ),
    Tool(
        "when",
        "When one moment is. kind is today, date (the calendar's own words, like Midsummer or "
        "Day 40 or the 2nd day of summer), ref (a ref from an earlier call) or event (something "
        "in the story). For a date, coming is next (until, upcoming) or last (ago, past); use "
        "none for any other kind. plus_days is days to add to the moment (0 for none).",
        {
            "type": "object",
            "properties": {"what": _MOMENT, "plus_days": {"type": "integer"}},
        },
    ),
    Tool(
        "between",
        "Which of two moments comes first and how many days apart, worked out for you. Each "
        "moment is as for `when`. Use it for how long until, how long ago, and which is first.",
        {"type": "object", "properties": {"a": _MOMENT, "b": _MOMENT}},
    ),
)

TOOL_RULES = """

16. You may call the tools calendar, when and between for any question about time: the date, \
the calendar, how long until or ago, which comes first. Use their words and numbers exactly as \
given; never work out a date or a count yourself. Always send every field: plus_days 0 and \
coming "none" when they do not apply. If a tool says it is not known, answer "Not known: \
<what is missing>." with no apology and no guess. Give the date or count first, in one line, \
with no lead-in. Cite SOURCE as the tool's source ("your calendar", "the game clock"), \
CONFIDENCE confident."""


SOURCE_VISIT = "a fact you confirmed"
WORDS_MAX = 80  # (the one free text that reaches a tool result: one short line)


def visit_event(v: VisitTime) -> Event:
    """A confirmed visit as the tools' event. Its words are the story's own, so they are cut to
    one short line; its label and names are confirmed ones (the DM's audience only)."""
    return Event(
        v.label,
        "visit",
        v.day,
        SOURCE_VISIT,
        words=" ".join(v.words.split())[:WORDS_MAX],
        about=v.about,
        names=v.names,
        order=v,
    )


def _asks_for_an_event(call: ToolCall) -> bool:
    """Does this call name an event (so the events must be read)? Looks at the moments only."""
    moments = [call.input.get(k) for k in ("what", "a", "b")]
    return any(isinstance(m, dict) and m.get("kind") == "event" for m in moments)


def runner_for(
    game: GameTime, load: Callable[[], Awaitable[Sequence[Event]]] | None = None
) -> ToolRunner:
    """The runner for one question: each call is answered by the one `GameTime` made for it.
    `load` reads the events, once, on the first call that names one: a question that calls no
    tool, or none about an event, costs no store read (the Expert's note, #5469)."""
    lock = asyncio.Lock()  # (calls of one round run together: the second waits for the read)
    loaded = said = False

    async def run(call: ToolCall) -> ToolResult:
        nonlocal loaded, said
        if not said:  # (the DM is told once, at the first call, that the calendar is being read)
            said = True
            stage.say(stage.CALENDAR)
        if load is not None and _asks_for_an_event(call):
            async with lock:
                if not loaded:
                    loaded = True
                    game.view = replace(game.view, events=await load())
        data = call.input
        if call.name == "calendar":
            found = game.calendar()
        elif call.name == "when":
            found = game.when(data["what"], data["plus_days"])
        elif call.name == "between":
            found = game.between(data["a"], data["b"])
        else:  # (the caller already refuses a name that was not offered)
            return ToolResult("That didn't work.", error=True)
        return ToolResult(json.dumps(found, ensure_ascii=False))

    return run


_NUMBER = re.compile(r"\d+")
_UNITS = r"(?:day|week|tenday|fortnight|month|season|year)s?"
# What counts as a date or a count of time (the Expert's note, #5469): a number with a time unit,
# "Day N", an ordinal day ("3rd of Mirtul", but not "3rd level"), or a year with its era. Every
# other number (dice, a DC, feet) is a rules number and stays with the sidebar's other checks.
_CHECKED = (
    re.compile(r"\bday\s+(\d+)\b", re.I),
    re.compile(r"\b(\d+)(?:st|nd|rd|th)\b(?![\s-]*level)", re.I),
    re.compile(r"\b(\d+)\s*DR\b"),
)
_WORDS = {
    w: i
    for i, w in enumerate(
        [
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
            "thirteen",
            "fourteen",
            "fifteen",
            "sixteen",
            "seventeen",
            "eighteen",
            "nineteen",
            "twenty",
        ]
    )
}
_WORDS.update({"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "a": 1, "an": 1})
_WORD_COUNT = re.compile(rf"\b({'|'.join(_WORDS)})[\s-]+({_UNITS})\b", re.I)
_DIGIT_COUNT = re.compile(rf"\b(\d+)[\s-]*({_UNITS})\b", re.I)


def _options(count: int, unit: str) -> set[str]:
    """The numbers a tool may have given for "<count> <unit>": the count itself, or the same time
    in days ("a week" is 7 days, "a fortnight" 14 days or 2 weeks, a tenday 10 days)."""
    out = {str(count)}
    base = unit.lower().rstrip("s")
    for name, days in (("week", 7), ("fortnight", 14), ("tenday", 10)):
        if base == name:
            out.add(str(count * days))
    if base == "fortnight":
        out.add(str(count * 2))
    return out


def _given(question: str, trace: Sequence[ToolTrace], summary: str) -> set[str]:
    given = set(_NUMBER.findall(question + " " + summary))
    for item in trace:
        given.update(_NUMBER.findall(item.result.text))
    return given


def unsupported_numbers(
    answer: str, question: str, trace: Sequence[ToolTrace], summary: str
) -> list[str]:
    """The dates and counts of time in the answer that no tool result, the summary or the
    question holds: a sum the model made itself. Only a number that is part of a date or stands
    with a time unit is checked (digits or a small word like "twelve days"; "a week" may be
    given as 7 days). Empty when every one is accounted for."""
    given = _given(question, trace, summary)
    wrong: set[str] = set()
    for pattern in _CHECKED:
        wrong.update(n for n in pattern.findall(answer) if n not in given)
    for number, unit in _DIGIT_COUNT.findall(answer):
        if not _options(int(number), unit) & given:
            wrong.add(number)
    for word, unit in _WORD_COUNT.findall(answer):
        if not _options(_WORDS[word.lower()], unit) & given:
            wrong.add(f"{word} {unit}")
    return sorted(wrong, key=lambda n: (not n.isdigit(), int(n) if n.isdigit() else 0, n))


def results_text(trace: Sequence[ToolTrace]) -> str:
    """The tool results as a block for a second try's prompt (which has no tools)."""
    return "\n".join(f"{t.call.name}: {t.result.text}" for t in trace)
