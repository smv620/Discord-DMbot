"""The sidebar's game-time tools (#5469, slice 3): the three tool definitions the model may call,
the runner that answers them from `timebot.game_time` (all date arithmetic in code), and the
number check that refuses an answer holding a date or count no tool or summary gave.

The definitions are constants: the list is the same bytes on every call, so the service's
remembered system text stays remembered. Every field is always sent (strict tools have no optional
ones): `plus_days` is 0 and `coming` is "none" when they do not apply. Nothing here reads Discord
or a database; who is asking is fixed in the `GameTime` the runner is built with."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence

from dmbot.ai import Tool, ToolCall, ToolResult, ToolRunner, ToolTrace
from dmbot.timebot.game_time import GameTime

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


def runner_for(game: GameTime) -> ToolRunner:
    """The runner for one question: each call is answered by the one `GameTime` made for it."""

    async def run(call: ToolCall) -> ToolResult:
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


def unsupported_numbers(
    answer: str, question: str, trace: Sequence[ToolTrace], summary: str
) -> list[str]:
    """The numbers in the answer that no tool result, the summary or the question holds: a date
    or a count the model made up or summed itself. Digits only (a number in words is not checked).
    Empty when every number is accounted for."""
    given = {n for n in _NUMBER.findall(question + " " + summary)}
    for item in trace:
        given.update(_NUMBER.findall(item.result.text))
    return sorted({n for n in _NUMBER.findall(answer) if n not in given}, key=int)


def results_text(trace: Sequence[ToolTrace]) -> str:
    """The tool results as a block for a second try's prompt (which has no tools)."""
    return "\n".join(f"{t.call.name}: {t.result.text}" for t in trace)
