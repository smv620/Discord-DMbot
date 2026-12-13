"""Date questions in the sidebar (#5465): the CALENDAR section is sent only for a date question,
the sum "how long until Midsummer?" is worked out in code, a table question gets the date but never
a split party's time, and the answer is sourced "your calendar". Invented names only."""

from __future__ import annotations

import asyncio
import unittest
from collections.abc import Sequence
from typing import Any

from dmbot.campaigns import Campaign
from dmbot.rules.house import HouseRule
from dmbot.rules.index import srd
from dmbot.sidebar import dates
from dmbot.sidebar.answer import Sidebar
from dmbot.timebot import calendar as cal
from dmbot.timebot import layout as lay
from dmbot.timebot.clock import MINUTES_PER_DAY
from tests.sidebar_brevity_cases import reply
from tests.test_sidebar_answer import FakeAI, campaign

HARPTOS = cal.Calendar(cal.HARPTOS, start=cal.DayOne(1493, 0))  # Hammer 1st, a common year
CUSTOM_DAYS = cal.Calendar()
CUSTOM = cal.Calendar(
    cal.CUSTOM,
    layout=lay.Layout(
        "Cinder",
        (lay.Part("Ash", 3), lay.Part("Ember", 1, lay.FESTIVAL), lay.Part("Soot", 2)),
        None,
        ("Ant", "Bee", "Cat"),
        "CY",
    ),
    layout_start=lay.Start(10, 0, 0),
)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


class TheQuestionsAboutDates(unittest.TestCase):
    def test_cue_words_and_the_calendars_own_names_make_a_date_question(self) -> None:
        for question in (
            "what's the date?",
            "how long until Midsummer?",
            "when is Greengrass",
            "explain the calendar",
            "is it a leap year?",
        ):
            self.assertTrue(dates.asks_about_dates(question, HARPTOS), question)

    def test_a_rules_question_is_not_one(self) -> None:
        for question in ("how does fireball work?", "can I grapple while prone"):
            self.assertFalse(dates.asks_about_dates(question, HARPTOS), question)
            self.assertIsNone(dates.section(question, HARPTOS, 0))


class TheSum(unittest.TestCase):
    def test_days_until_a_festival_is_worked_out_in_code(self) -> None:
        # Day 1 is Hammer 1st; Midsummer is the 213th day of a common year (index 212).
        found = dates.days_until("how long until Midsummer?", HARPTOS, 0)
        self.assertIsNotNone(found)
        assert found is not None
        self.assertTrue(found.startswith("Midsummer is in 212 days"), found)

    def test_a_month_counts_to_its_first_day_and_a_passed_one_to_next_year(self) -> None:
        later = 40 * MINUTES_PER_DAY  # (day 41, Alturiak 9th or so)
        found = dates.days_until("how many days until Hammer", HARPTOS, later)
        assert found is not None
        self.assertIn("1494 DR", found)

    def test_an_extra_day_four_years_off_is_found(self) -> None:
        found = dates.days_until(
            "how long until Shieldmeet?", HARPTOS, 0
        )  # (1493: not a leap year)
        assert found is not None
        self.assertIn("1496 DR", found)

    def test_only_a_bare_name_is_counted_never_a_day_inside_the_month(self) -> None:
        for question in (
            "how long until the 3rd of Mirtul?",
            "how long until the end of Mirtul",
            "how long until Mirtul 20th",
            "how long until Midsummer or Greengrass",
        ):
            self.assertIsNone(dates.days_until(question, HARPTOS, 0), question)
        found = dates.days_until("how long until the Midsummer?", HARPTOS, 0)
        assert found is not None
        self.assertTrue(found.startswith("Midsummer is in"), found)

    def test_tomorrow_and_a_clock_past_the_end(self) -> None:
        found = dates.days_until("how long until Alturiak", HARPTOS, 30 * MINUTES_PER_DAY)
        assert found is not None
        self.assertTrue(found.startswith("Alturiak is tomorrow"), found)

    def test_today_and_unknown_names(self) -> None:
        found = dates.days_until("how long until Hammer", HARPTOS, 0)
        assert found is not None
        self.assertTrue(found.startswith("Hammer is today."), found)
        self.assertIsNone(dates.days_until("how long until Tuesday", HARPTOS, 0))
        self.assertIsNone(dates.days_until("how long until Hammer", HARPTOS, None))


class TheCue(unittest.TestCase):
    def test_the_wide_cue(self) -> None:
        for question in (
            "what are the seasons",
            "what are the months",
            "how long is a week",
            "how long is a year?",
            "when is the next festival",
            "is it a leap year",
            "when is Greengrass",
            "what comes after Hammer",
            "what's today",
        ):
            self.assertTrue(dates.asks_about_dates(question, HARPTOS), question)

    def test_a_custom_calendars_names_and_weekdays(self) -> None:
        self.assertTrue(dates.asks_about_dates("what comes after Soot", CUSTOM))
        self.assertTrue(dates.asks_about_dates("is the market open on Bee", CUSTOM))

    def test_a_rules_question_still_pays_nothing(self) -> None:
        self.assertFalse(dates.asks_about_dates("can I cast Shield as a reaction?", HARPTOS))


class TheSummary(unittest.TestCase):
    def test_two_lines_for_a_calendar_with_today_and_counts(self) -> None:
        lines = dates.summary(HARPTOS, 0).splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("Today is Hammer 1st, 1493 DR", lines[0])
        self.assertIn("365 days in a year: 12 months or seasons and 5 festival days", lines[1])
        self.assertTrue(lines[1].endswith("Full list: 📅 Show calendar"))

    def test_split_has_no_today_and_days_is_one_line(self) -> None:
        self.assertNotIn("Today", dates.summary(HARPTOS, None))
        (line,) = dates.summary(cal.Calendar(), 2 * MINUTES_PER_DAY).splitlines()
        self.assertIn("Today is Day 3.", line)


class TheSection(unittest.TestCase):
    def test_days_campaign_says_it_counts_days_and_today(self) -> None:
        text = dates.section("what's the date?", CUSTOM_DAYS, 2 * MINUTES_PER_DAY)
        assert text is not None
        self.assertIn("counts days", text)
        self.assertIn("Today is Day 3.", text)

    def test_no_minute_leaves_out_today(self) -> None:
        text = dates.section("what's the date?", HARPTOS, None)
        assert text is not None
        self.assertNotIn("Today is", text)
        self.assertNotIn("WORKED OUT", text)

    def test_the_sum_is_marked_for_the_model_to_use_as_it_is(self) -> None:
        text = dates.section("how long until Midsummer?", HARPTOS, 0)
        assert text is not None
        self.assertIn("WORKED OUT BY DMBOT, use it as it is: Midsummer is in 212 days", text)


def engine(ai: Any, given: tuple[cal.Calendar, int | None] | None) -> Sidebar:
    async def gate(c: Campaign, user: int) -> str | None:
        return None

    async def houses(c: Campaign) -> Sequence[HouseRule]:
        return []

    async def names(c: Campaign) -> None:
        return None

    async def get_dates(c: Campaign) -> tuple[cal.Calendar, int | None] | None:
        return given

    return Sidebar(ai, srd(), gate=gate, houses=houses, names=names, dates=get_dates)


class TheAnswer(unittest.TestCase):
    def ask(self, question: str, given: Any, *, table: bool = False) -> tuple[FakeAI, Any]:
        ai = FakeAI([reply("Hammer 1st, 1493 DR.", "your calendar", "confident")])
        got = run(engine(ai, given).answer(campaign(), question, asker_id=7, scene="", table=table))
        return ai, got

    def test_a_date_question_gets_the_section_the_rule_and_the_source(self) -> None:
        ai, got = self.ask("what's the date?", (HARPTOS, 0))
        self.assertIn("CALENDAR (DMbot's own", ai.prompts[0])
        self.assertIn("Today is Hammer 1st, 1493 DR", ai.prompts[0])
        self.assertIn("A CALENDAR section", ai.systems[0])
        self.assertIn("your calendar", got.sources)

    def test_a_rules_question_pays_only_for_the_summary(self) -> None:
        ai, _ = self.ask("how does fireball work?", (HARPTOS, 0))
        self.assertNotIn("CALENDAR", ai.prompts[0])
        self.assertNotIn("A CALENDAR section", ai.systems[0])
        self.assertIn("Full list: 📅 Show calendar", ai.systems[0])  # (in the system text)

    def test_the_rule_is_numbered_after_the_others(self) -> None:
        self.assertIn("\n\n15. A CALENDAR section", dates.CALENDAR_RULES)

    def test_the_table_gets_the_date_and_a_split_party_gets_none(self) -> None:
        ai, _ = self.ask("what's the date?", (HARPTOS, 0), table=True)
        self.assertIn("Today is Hammer 1st", ai.prompts[0])
        ai, _ = self.ask("what's the date?", (HARPTOS, None), table=True)
        self.assertNotIn("Today is", ai.prompts[0])
        self.assertNotIn("Today is", ai.systems[0])  # (nor in the summary)

    def test_no_clock_or_no_provider_changes_nothing(self) -> None:
        ai, _ = self.ask("what's the date?", None)
        self.assertNotIn("CALENDAR", ai.prompts[0])
        self.assertNotIn("CALENDAR", ai.systems[0])
