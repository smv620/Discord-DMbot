"""The DM sidebar's game-time tools (#5469, slice 3): constant strict definitions, the runner, the
number check, and the engine's use of them behind the setting (off by default, never for the
table). Invented names only."""

from __future__ import annotations

import asyncio
import json
import unittest
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from dmbot.ai import AIError, Reply, ToolCall, ToolReply, ToolResult, ToolTrace
from dmbot.campaigns import Campaign
from dmbot.rules.house import HouseRule
from dmbot.rules.index import srd
from dmbot.sidebar import time_tools
from dmbot.sidebar.answer import NO_ANSWER, Sidebar
from dmbot.timebot import calendar as cal
from dmbot.timebot.game_time import Event, GameTime, View
from tests.sidebar_brevity_cases import reply
from tests.test_sidebar_answer import campaign

HARPTOS = cal.Calendar(cal.HARPTOS, start=cal.DayOne(1493, 0))
TODAY = {"kind": "today", "text": "", "coming": "none"}
MIDSUMMER = {"kind": "date", "text": "Midsummer", "coming": "next"}


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def trace_of(name: str, text: str) -> ToolTrace:
    return ToolTrace(ToolCall("t1", name, {}), ToolResult(text))


class TheDefinitions(unittest.TestCase):
    def test_three_strict_tools_with_every_field_required(self) -> None:
        self.assertEqual([t.name for t in time_tools.TOOLS], ["calendar", "when", "between"])
        for tool in time_tools.TOOLS:
            body = json.dumps(tool.definition())
            self.assertIn('"strict": true', body)
            self.assertNotIn('"additionalProperties": true', body)

    def test_the_list_is_the_same_bytes_every_time(self) -> None:
        first = json.dumps([t.definition() for t in time_tools.TOOLS], sort_keys=True)
        second = json.dumps([t.definition() for t in time_tools.TOOLS], sort_keys=True)
        self.assertEqual(first, second)

    def test_the_rule_is_numbered_16(self) -> None:
        self.assertIn("\n\n16. ", time_tools.TOOL_RULES)


class TheRunner(unittest.TestCase):
    def call(self, name: str, data: dict[str, Any]) -> ToolResult:
        runner = time_tools.runner_for(GameTime(View(HARPTOS, 0)))
        got: ToolResult = run(runner(ToolCall("t1", name, data)))
        return got

    def test_when_answers_from_the_game_time(self) -> None:
        got = self.call("when", {"what": MIDSUMMER, "plus_days": 0})
        self.assertFalse(got.error)
        self.assertIn("Midsummer", got.text)

    def test_between_counts_in_code(self) -> None:
        got = self.call("between", {"a": TODAY, "b": MIDSUMMER})
        self.assertIn("212", got.text)

    def test_calendar_lists_the_year(self) -> None:
        self.assertIn("Hammer", self.call("calendar", {}).text)

    def test_an_unknown_name_is_a_plain_failure(self) -> None:
        self.assertTrue(self.call("nope", {}).error)


class TheVisitEvent(unittest.TestCase):
    def test_a_visit_becomes_an_event_with_one_short_line_of_words(self) -> None:
        from types import SimpleNamespace

        v = SimpleNamespace(
            label="Mara was in Targos",
            day=None,
            words="last\nwinter " + "x" * 200,
            about=False,
            names=frozenset({"mara"}),
        )
        event = time_tools.visit_event(v)  # type: ignore[arg-type]
        self.assertEqual(
            (event.kind, event.day, event.source), ("visit", None, "a fact you confirmed")
        )
        self.assertTrue(event.words.startswith("last winter xxx"))
        self.assertLessEqual(len(event.words), 80)
        self.assertNotIn("\n", event.words)


class TheNumberCheck(unittest.TestCase):
    def test_numbers_from_a_tool_the_question_or_the_summary_pass(self) -> None:
        trace = [trace_of("between", '{"days": 212}')]
        self.assertEqual(
            time_tools.unsupported_numbers("In 212 days.", "how long?", trace, "Today is 1."), []
        )
        self.assertEqual(time_tools.unsupported_numbers("Day 40.", "is it day 40?", [], ""), [])
        self.assertEqual(time_tools.unsupported_numbers("Day 1.", "date?", [], "Today is 1."), [])

    def test_a_date_or_count_nobody_gave_is_named(self) -> None:
        trace = [trace_of("between", '{"days": 212}')]
        self.assertEqual(
            time_tools.unsupported_numbers("In 200 days, 1493 DR.", "how long?", trace, ""),
            ["200", "1493"],
        )

    def test_rules_numbers_are_left_alone(self) -> None:
        for text in (
            "Fireball does 8d6 fire damage, DC 15 Dexterity save, 20-foot radius, 150 feet.",
            "A 3rd level spell slot; take 2 actions and 10 minutes.",
        ):
            self.assertEqual(time_tools.unsupported_numbers(text, "how?", [], ""), [], text)

    def test_a_count_in_words_is_checked_too(self) -> None:
        trace = [trace_of("between", '{"days": 12}')]
        self.assertEqual(time_tools.unsupported_numbers("In twelve days.", "q", trace, ""), [])
        self.assertEqual(
            time_tools.unsupported_numbers("In nine days.", "q", trace, ""), ["nine days"]
        )
        self.assertEqual(
            time_tools.unsupported_numbers("In a fortnight.", "q", trace, ""), ["a fortnight"]
        )
        fort = [trace_of("between", '{"days": 14}')]
        self.assertEqual(time_tools.unsupported_numbers("In a fortnight.", "q", fort, ""), [])
        self.assertEqual(time_tools.unsupported_numbers("In 2 weeks.", "q", fort, ""), [])
        week = [trace_of("between", '{"days": 7}')]
        self.assertEqual(time_tools.unsupported_numbers("In a week.", "q", week, ""), [])
        self.assertEqual(time_tools.unsupported_numbers("In 1 week.", "q", week, ""), [])


@dataclass
class ToolAI:
    """A client with tool use: it makes the scripted calls through the runner, then answers."""

    calls: list[ToolCall]
    answers: list[str]
    model: str = "fake-fast-model"
    plain: list[str] = field(default_factory=list)
    offered: list[Sequence[Any]] = field(default_factory=list)
    prompts: list[str] = field(default_factory=list)
    traces: list[tuple[ToolTrace, ...]] = field(default_factory=list)
    systems: list[str] = field(default_factory=list)

    async def complete_with_tools(
        self, system: str, text: str, *, tools: Sequence[Any], run: Any, max_tokens: int = 8000
    ) -> ToolReply:
        self.offered.append(tools)
        self.systems.append(system)
        trace = tuple([ToolTrace(c, await run(c)) for c in self.calls])
        self.traces.append(trace)
        return ToolReply(Reply(self.answers.pop(0), cut=False), trace, 1 if trace else 0)

    async def complete(self, system: str, text: str, *, max_tokens: int = 8000) -> Reply:
        self.prompts.append(text)
        return Reply(self.plain.pop(0), cut=False)


TRY_AGAIN = "I couldn't answer that. Try again, or type it here."


@dataclass
class PlainOnly:
    """A client without tool use: it has `complete` and nothing else."""

    plain: list[str]
    model: str = "fake-fast-model"
    prompts: list[str] = field(default_factory=list)

    async def complete(self, system: str, text: str, *, max_tokens: int = 8000) -> Reply:
        self.prompts.append(text)
        return Reply(self.plain.pop(0), cut=False)


@dataclass
class FailingTools:
    """A client with tool use whose tool call fails."""

    error: AIError = field(default_factory=lambda: AIError(TRY_AGAIN))
    model: str = "fake-fast-model"

    async def complete_with_tools(
        self, system: str, text: str, *, tools: Sequence[Any], run: Any, max_tokens: int = 8000
    ) -> ToolReply:
        raise self.error

    async def complete(self, system: str, text: str, *, max_tokens: int = 8000) -> Reply:
        raise AssertionError("a failed tool call must not fall back to a plain answer")


def engine(
    ai: Any, *, on: bool, events: Any = None, minute: int | None = 0, group_dates: Any = None
) -> Sidebar:
    async def gate(c: Campaign, user: int) -> str | None:
        return None

    async def houses(c: Campaign) -> Sequence[HouseRule]:
        return []

    async def names(c: Campaign) -> None:
        return None

    async def dates(c: Campaign) -> tuple[cal.Calendar, int | None]:
        return (HARPTOS, minute)

    return Sidebar(
        ai,
        srd(),
        gate=gate,
        houses=houses,
        names=names,
        dates=dates,
        events=events,
        group_dates=group_dates,
        time_tools_on=on,
        clock=lambda: 0.0,
    )


def ask(
    ai: Any,
    *,
    on: bool = True,
    table: bool = False,
    q: str = "how long until Midsummer?",
    events: Any = None,
    minute: int | None = 0,
    group_dates: Any = None,
) -> Any:
    sidebar = engine(ai, on=on, events=events, minute=minute, group_dates=group_dates)
    return run(sidebar.answer(campaign(), q, asker_id=7, scene="", table=table))


BETWEEN = ToolCall("t1", "between", {"a": TODAY, "b": MIDSUMMER})


SECRET_EVENT = {"kind": "event", "text": "when is the Garret deadline?", "coming": "none"}
NO_SUCH_EVENT = {"kind": "event", "text": "when is the Zzyzx deadline?", "coming": "none"}


class TheTableAudience(unittest.TestCase):
    """Slice 5a (#5469): the table's tools are the dates only; the leak tests."""

    def table(self, calls: list[ToolCall], **kw: Any) -> tuple[ToolAI, Any]:
        ai = ToolAI(calls, [reply("Not known.", "your calendar", "confident")])
        return ai, ask(ai, table=True, q="when is the Garret deadline?", **kw)

    def test_the_table_gets_the_three_tools_and_no_dm_only_call(self) -> None:
        ai, _ = self.table([])
        self.assertEqual([t.name for t in ai.offered[0]], ["calendar", "when", "between"])

    def test_no_dm_reader_is_ever_called_for_the_table(self) -> None:
        asked: list[str] = []

        async def events(c: Campaign) -> list[Event]:
            asked.append("events")
            raise AssertionError("the table must never read the events")

        calls = [
            ToolCall("t1", "when", {"what": SECRET_EVENT, "plus_days": 0}),
            ToolCall("t2", "between", {"a": SECRET_EVENT, "b": TODAY}),
        ]
        _, got = self.table(calls, events=events)
        self.assertEqual(asked, [])
        self.assertEqual(got.tools, ("when", "between"))

    def test_a_hidden_event_is_the_same_miss_as_one_that_does_not_exist(self) -> None:
        async def would_leak(c: Campaign) -> list[Event]:
            return [Event("Garret time limit", "limit", 30, "a time limit you set")]

        for named in (SECRET_EVENT, NO_SUCH_EVENT):
            ai, _ = self.table(
                [ToolCall("t1", "when", {"what": named, "plus_days": 0})], events=would_leak
            )
            result = ai.traces[0][0].result.text
            self.assertNotIn("Garret", result)
            self.assertEqual(json.loads(result)["found"], False)
        hidden, _ = self.table(
            [ToolCall("t1", "when", {"what": SECRET_EVENT, "plus_days": 0})], events=would_leak
        )
        missing, _ = self.table(
            [ToolCall("t1", "when", {"what": NO_SUCH_EVENT, "plus_days": 0})], events=would_leak
        )
        self.assertEqual(hidden.traces[0][0].result.text, missing.traces[0][0].result.text)

    def test_a_split_party_has_no_today_and_no_date_for_the_table(self) -> None:
        ai, _ = self.table([ToolCall("t1", "when", {"what": TODAY, "plus_days": 0})], minute=None)
        self.assertEqual(json.loads(ai.traces[0][0].result.text)["found"], False)

    def test_the_calendar_tool_for_the_table_has_no_marks_key(self) -> None:
        # (the sidebar's view carries no marks at all, so none can reach the table)
        ai, _ = self.table([ToolCall("t1", "calendar", {})])
        self.assertNotIn("marks", json.loads(ai.traces[0][0].result.text))

    def test_a_table_question_with_a_tool_call_is_answered_and_names_the_tool(self) -> None:
        _, got = self.table([ToolCall("t1", "when", {"what": TODAY, "plus_days": 0})])
        self.assertEqual(got.tools, ("when",))


class TheSplitPartyTable(unittest.TestCase):
    """Slice 5b (#5469): a split party's table is told its asker's own group's day, by name."""

    DAY_4 = 3 * 1440  # (the minute a day starts: days are 1440 minutes long)

    def ask(self, group_dates: Any, *, table: bool = True, on: bool = True) -> ToolAI:
        ai = ToolAI(
            [ToolCall("t1", "when", {"what": TODAY, "plus_days": 0})],
            [reply("Not known.", "your calendar", "confident")],
        )
        ai.plain = [reply("Not known.", "your calendar", "confident")]
        ask(ai, table=table, on=on, minute=None, group_dates=group_dates, q="what's the date?")
        return ai

    def test_the_asker_s_group_day_is_told_by_the_group_name(self) -> None:
        asked: list[tuple[int, int]] = []

        async def own(c: Campaign, user: int) -> tuple[cal.Calendar, int, str]:
            asked.append((c.guild_id, user))
            return HARPTOS, self.DAY_4, "Tower"

        ai = self.ask(own)
        self.assertEqual(asked, [(campaign().guild_id, 7)])
        self.assertIn("“Tower” is on", ai.systems[0])
        self.assertNotIn("Today is", ai.systems[0])
        found = json.loads(ai.traces[0][0].result.text)
        self.assertTrue(found["found"])

    def test_no_group_is_no_date(self) -> None:
        async def none(c: Campaign, user: int) -> None:
            return None

        async def broken(c: Campaign, user: int) -> None:
            raise RuntimeError("down")

        for group_dates in (none, broken, None):
            with self.subTest(str(group_dates)):
                ai = self.ask(group_dates)
                self.assertNotIn("Tower", ai.systems[0])
                self.assertNotIn("Today is", ai.systems[0])
                self.assertFalse(json.loads(ai.traces[0][0].result.text)["found"])

    def test_the_dm_and_a_setting_that_is_off_never_ask_for_a_group(self) -> None:
        asked: list[int] = []

        async def boom(c: Campaign, user: int) -> tuple[cal.Calendar, int, str]:
            asked.append(user)
            return HARPTOS, self.DAY_4, "Tower"

        self.ask(boom, table=False)
        ai = ToolAI([], [])
        ai.plain = [reply("Not known.", "your calendar", "confident")]
        ask(ai, table=True, on=False, minute=None, group_dates=boom, q="what's the date?")
        self.assertEqual(asked, [])  # (a raise would have been swallowed: count the calls)

    def test_a_slow_group_read_is_no_date_and_no_wait(self) -> None:
        async def slow(c: Campaign, user: int) -> tuple[cal.Calendar, int, str]:
            await asyncio.sleep(30)
            return HARPTOS, self.DAY_4, "Tower"

        from dmbot.sidebar import answer

        original = answer.GROUP_DAY_WAIT_S
        answer.GROUP_DAY_WAIT_S = 0.05
        try:
            ai = self.ask(slow)
        finally:
            answer.GROUP_DAY_WAIT_S = original
        self.assertNotIn("Tower", ai.systems[0])

    def test_the_prompt_names_only_the_one_group(self) -> None:
        async def own(c: Campaign, user: int) -> tuple[cal.Calendar, int, str]:
            return HARPTOS, self.DAY_4, "Tower"

        ai = self.ask(own)
        self.assertNotIn("Camp", ai.systems[0])
        self.assertNotIn("split", ai.systems[0].lower())


class TheEngine(unittest.TestCase):
    def test_a_tool_answer_carries_its_tools_and_source(self) -> None:
        ai = ToolAI([BETWEEN], [reply("212 days.", "the game clock", "confident")])
        got = ask(ai)
        self.assertEqual(got.tools, ("between",))
        self.assertIn("212", got.text)
        self.assertIn("+tools", got.prompt_version)
        self.assertEqual(len(ai.offered), 1)

    def test_a_made_up_number_is_asked_again_then_refused(self) -> None:
        ai = ToolAI([BETWEEN], [reply("Midsummer is in 200 days.", "your calendar", "confident")])
        ai.plain = [reply("Still 200 days.", "your calendar", "confident")]
        with self.assertRaises(AIError) as raised:
            ask(ai)
        self.assertEqual(str(raised.exception), NO_ANSWER)
        self.assertIn("TOOL RESULTS", ai.prompts[0])

    def test_a_made_up_number_fixed_by_the_second_try_is_used(self) -> None:
        ai = ToolAI([BETWEEN], [reply("In 200 days.", "your calendar", "confident")])
        ai.plain = [reply("In 212 days.", "your calendar", "confident")]
        self.assertIn("212", ask(ai).text)

    def test_an_invented_number_is_refused_even_when_no_tool_was_called(self) -> None:
        ai = ToolAI([], [reply("In 47 days.", "your calendar", "confident")])
        ai.plain = [reply("Still 47 days.", "your calendar", "confident")]
        with self.assertRaises(AIError):
            ask(ai)

    def test_the_retry_does_not_offer_the_tool_rule(self) -> None:
        ai = ToolAI([BETWEEN], [reply("In 200 days.", "your calendar", "confident")])
        ai.plain = [reply("In 212 days.", "your calendar", "confident")]
        ask(ai)
        self.assertIn("200", ai.prompts[0])
        self.assertIn("212", ai.prompts[0])

    def test_a_rules_answer_passes_untouched_with_the_setting_on(self) -> None:
        text = "Fireball: 8d6 fire damage, DC 15 Dexterity save, 150 feet."
        ai = ToolAI([], [reply(text, "SRD 5.2", "confident")])
        got = ask(ai, q="how does fireball work?")
        self.assertIn("8d6", got.text)
        self.assertIn("DC 15", got.text)

    def test_the_dms_events_reach_the_tools_and_a_failed_read_is_no_events(self) -> None:
        async def events(c: Campaign) -> list[Event]:
            return [Event("Garret time limit", "limit", 30, "a time limit you set")]

        call = ToolCall(
            "t1",
            "when",
            {
                "what": {"kind": "event", "text": "Garret deadline", "coming": "none"},
                "plus_days": 0,
            },
        )
        ai = ToolAI([call], [reply("Day 30.", "a time limit you set", "confident")])
        got = ask(ai, events=events, q="when is the Garret deadline?")
        self.assertEqual(got.tools, ("when",))
        self.assertIn("a time limit you set", got.sources)

        async def broken(c: Campaign) -> list[Event]:
            raise RuntimeError("down")

        ai = ToolAI([call], [reply("Not known: that deadline.", "your calendar", "confident")])
        self.assertIn("Not known", ask(ai, events=broken, q="when is the Garret deadline?").text)

    def test_events_are_read_only_when_a_call_names_one_and_only_once(self) -> None:
        asked: list[int] = []

        async def events(c: Campaign) -> list[Event]:
            asked.append(1)
            return [Event("Garret time limit", "limit", 30, "a time limit you set")]

        ev = {"kind": "event", "text": "Garret deadline", "coming": "none"}
        ai = ToolAI([], [reply("Hammer 1st.", "your calendar", "confident")])
        ask(ai, events=events, q="what's the date?")
        self.assertEqual(asked, [])  # (no tool call: no read)
        ai = ToolAI([BETWEEN], [reply("212 days.", "the game clock", "confident")])
        ask(ai, events=events)
        self.assertEqual(asked, [])  # (a call about dates only: no read)
        two = [
            ToolCall("t1", "when", {"what": ev, "plus_days": 0}),
            ToolCall("t2", "between", {"a": ev, "b": TODAY}),
        ]
        ai = ToolAI(two, [reply("Day 30.", "a time limit you set", "confident")])
        ask(ai, events=events, q="when is the Garret deadline?")
        self.assertEqual(asked, [1])  # (two calls about events: one read)

    def test_the_stage_line_is_said_once_at_the_first_tool_call_and_never_for_no_tool(self) -> None:
        from dmbot.sidebar import stage

        lines: list[str] = []

        async def speaker(text: str) -> None:
            lines.append(text)

        async def go(calls: list[ToolCall]) -> None:
            async with stage.speaking(speaker):
                ai = ToolAI(calls, [reply("212 days.", "the game clock", "confident")])
                await engine(ai, on=True).answer(
                    campaign(), "how long until Midsummer?", asker_id=7, scene="", table=False
                )

        run(go([BETWEEN, BETWEEN]))
        self.assertEqual(lines, [stage.CALENDAR])
        lines.clear()
        run(go([]))
        self.assertEqual(lines, [])

    def test_one_malformed_match_loses_only_its_own_source(self) -> None:
        from dmbot.sidebar.answer import _sources_of

        text = '{"matches": [7, {"source": "a fact you confirmed"}, {"label": "x"}]}'
        self.assertEqual(_sources_of(trace_of("when", text)), ["a fact you confirmed"])
        self.assertEqual(_sources_of(trace_of("when", "[1]")), [])

    def test_the_setting_off_never_offers_tools(self) -> None:
        ai = ToolAI([], [])
        ai.plain = [reply("Hammer 1st.", "your calendar", "confident")]
        got = ask(ai, on=False, q="what's the date?")
        self.assertEqual(ai.offered, [])
        self.assertEqual(got.tools, ())

    def test_a_client_without_tool_use_answers_plainly(self) -> None:
        ai = PlainOnly(["Hammer, the first day of the year."])
        got = ask(ai, q="what's the date?")
        self.assertEqual(got.tools, ())
        self.assertIn("Hammer", got.text)
        self.assertEqual(len(ai.prompts), 1)

    def test_a_failed_tool_call_is_the_ai_error(self) -> None:
        ai = FailingTools()
        with self.assertRaises(AIError) as raised:
            ask(ai)
        self.assertIs(raised.exception, ai.error)
        self.assertEqual(str(raised.exception), TRY_AGAIN)


if __name__ == "__main__":
    unittest.main()
