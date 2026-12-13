"""The game-time executor (#5469, slice 1): `calendar`, `when` and `between` over today, dates and
marks, all arithmetic in code, a miss that is the same whatever was missing, and nothing a model
can ask its way past the fixed view. Invented names only."""

from __future__ import annotations

import unittest

from dmbot.timebot import calendar as cal
from dmbot.timebot import game_time as gt
from dmbot.timebot import mark_phrases
from dmbot.timebot.clock import MINUTES_PER_DAY
from dmbot.timebot.marks import Mark

HARPTOS = cal.Calendar(cal.HARPTOS, start=cal.DayOne(1493, 0))  # Day 1 = Hammer 1st, 1493 DR
DAYS = cal.Calendar()


def view(
    day: int | None = 1, calendar: cal.Calendar = HARPTOS, marks: tuple[Mark, ...] = ()
) -> gt.View:
    return gt.View(calendar, None if day is None else (day - 1) * MINUTES_PER_DAY, marks)


def tool(day: int | None = 1, **kw: object) -> gt.GameTime:
    return gt.GameTime(view(day, **kw))  # type: ignore[arg-type]


class Words(unittest.TestCase):
    def test_days_are_worded_with_weeks_so_the_model_never_sums(self) -> None:
        self.assertEqual(gt.days_words(1), "1 day")
        self.assertEqual(gt.days_words(5), "5 days")
        self.assertEqual(gt.days_words(7), "7 days (1 week)")
        self.assertEqual(gt.days_words(12), "12 days (1 week and 5 days)")
        self.assertEqual(gt.days_words(15), "15 days (2 weeks and 1 day)")


class TheCalendar(unittest.TestCase):
    def test_the_lines_and_the_source(self) -> None:
        got = tool(5).calendar()
        self.assertTrue(got["found"])
        self.assertEqual(got["source"], gt.SOURCE_CALENDAR)
        self.assertIn("Today is Hammer 5th, 1493 DR", got["lines"])

    def test_days_only_says_so(self) -> None:
        got = tool(3, calendar=DAYS).calendar()
        self.assertIn("counts days", got["lines"][0])

    def test_a_mark_is_listed(self) -> None:
        mark = Mark(5, mark_phrases.find_mark("today is the 10th day of summer"))  # type: ignore[arg-type]
        got = tool(5, marks=(mark,)).calendar()
        self.assertEqual(len(got["marks"]), 1)


class TheWhen(unittest.TestCase):
    def test_a_festival_by_name_with_its_date_and_a_ref(self) -> None:
        got = tool(1).when({"kind": "date", "text": "Midwinter"})
        (match,) = got["matches"]
        self.assertEqual(match["ref"], "t1")
        self.assertEqual(match["date"], "Midwinter, 1493 DR")
        self.assertEqual(match["source"], gt.SOURCE_CALENDAR)

    def test_day_n_and_today(self) -> None:
        got = tool(4).when({"kind": "date", "text": "Day 40"})
        self.assertEqual(got["matches"][0]["date"], "Alturiak 9th, 1493 DR")
        today = tool(4).when({"kind": "today"})
        self.assertEqual(today["matches"][0]["source"], gt.SOURCE_CLOCK)

    def test_plus_days_is_computed_in_code(self) -> None:
        got = tool(1).when({"kind": "today"}, plus_days=10)
        self.assertEqual(got["matches"][0]["date"], "Hammer 11th, 1493 DR")
        before = tool(1).when({"kind": "today"}, plus_days=-1)  # (before Day 1: no such day)
        self.assertEqual(before, {"found": False, "reason": gt.NOT_KNOWN})

    def test_misses_have_one_short_reason(self) -> None:
        for what in (
            {"kind": "date", "text": "the Feast of Nobody"},
            {"kind": "event", "text": "when we left Bryn Shander"},  # (slice 4)
            {"kind": "nonsense", "text": "x"},
            {"kind": "date"},
            {"kind": "date", "text": 5},
        ):
            self.assertEqual(tool().when(what), {"found": False, "reason": gt.NOTHING}, what)

    def test_no_clock_means_today_is_not_known(self) -> None:
        self.assertEqual(
            tool(None).when({"kind": "today"}), {"found": False, "reason": gt.NOT_KNOWN}
        )

    def test_a_non_whole_plus_days_is_a_miss(self) -> None:
        self.assertFalse(tool().when({"kind": "today"}, plus_days=1.5)["found"])  # type: ignore[arg-type]


class TheBetween(unittest.TestCase):
    def test_how_long_until_a_festival(self) -> None:
        got = tool(1).between({"kind": "today"}, {"kind": "date", "text": "Midsummer"})
        self.assertTrue(got["known"])
        self.assertEqual(got["first"], "a")
        self.assertEqual(got["days"], 212)
        self.assertEqual(got["apart"], "212 days (30 weeks and 2 days)")
        self.assertEqual(got["sure"], "exact")

    def test_order_the_other_way_and_the_same_day(self) -> None:
        got = tool(50).between({"kind": "today"}, {"kind": "date", "text": "Day 40"})
        self.assertEqual((got["first"], got["days"]), ("b", 10))
        same = tool(5).between({"kind": "today"}, {"kind": "date", "text": "Day 5"})
        self.assertEqual((same["first"], same["apart"]), ("same", "the same day"))

    def test_a_ref_from_when_names_a_thing_again(self) -> None:
        t = tool(1)
        t.when({"kind": "date", "text": "Midwinter"})
        got = t.between({"kind": "ref", "text": "t1"}, {"kind": "today"})
        self.assertEqual((got["first"], got["days"]), ("b", 30))

    def test_an_unknown_side_is_not_known_and_gives_no_number(self) -> None:
        got = tool(1).between({"kind": "today"}, {"kind": "event", "text": "the war"})
        self.assertEqual(got, {"known": False, "sure": "not_known", "reason": gt.NOTHING})
        self.assertNotIn("days", got)

    def test_a_ref_the_executor_never_gave_is_a_miss(self) -> None:
        got = tool(1).between({"kind": "ref", "text": "t9"}, {"kind": "today"})
        self.assertFalse(got["known"])


class Scope(unittest.TestCase):
    def test_no_call_takes_who_or_which_campaign(self) -> None:
        import inspect

        for name in ("calendar", "when", "between"):
            params = set(inspect.signature(getattr(gt.GameTime, name)).parameters) - {"self"}
            self.assertFalse(
                params & {"campaign", "campaign_id", "audience", "user", "group"}, name
            )

    def test_a_custom_calendar_works_the_same(self) -> None:
        from dmbot.timebot import layout as lay

        custom = cal.Calendar(
            cal.CUSTOM,
            layout=lay.Layout(
                "Cinder",
                (lay.Part("Ash", 3), lay.Part("Ember", 1, lay.FESTIVAL), lay.Part("Soot", 2)),
            ),
            layout_start=lay.Start(10, 0, 0),
        )
        got = tool(1, calendar=custom).between({"kind": "today"}, {"kind": "date", "text": "Ember"})
        self.assertEqual(got["days"], 3)
