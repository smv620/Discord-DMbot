"""Golden answers for the game-time executor (#5474, golden set layer 1): a fixed made-up campaign
on the Harptos calendar, one table per family, so a change that moves a date or a count by accident
fails here. The expected values are pinned as literal strings on purpose: a renamed constant must
not quietly change an answer, and a "cleanup" must not swap in the constants. Invented names
only."""

from __future__ import annotations

import unittest

from dmbot.timebot import calendar as cal
from dmbot.timebot import calendar_setting as cs
from dmbot.timebot import game_time as gt
from dmbot.timebot import layout as lay
from dmbot.timebot.clock import MINUTES_PER_DAY

HARPTOS = cal.Calendar(cal.HARPTOS, start=cal.DayOne(1493, 0))  # Day 1 = Hammer 1st, 1493 DR
CLOCK = "the game clock"
CALENDAR = "your calendar"


def tool(day: int | None = 1) -> gt.GameTime:
    minute = None if day is None else (day - 1) * MINUTES_PER_DAY
    return gt.GameTime(gt.View(HARPTOS, minute))


# (today day, text, coming, expected days, expected first: "a" = today first, "b" = the date first)
BETWEEN: list[tuple[int, str, str, int, str]] = [
    (1, "Midwinter", "next", 30, "a"),
    (1, "Midsummer", "next", 212, "a"),
    (1, "Greengrass", "next", 121, "a"),  # Greengrass follows Tarsakh (day 122)
    (100, "Midwinter", "next", 296, "a"),  # the next Midwinter is in 1494 (365 - 99 + 31)
    (100, "Midwinter", "last", 69, "b"),  # Midwinter is day 31; 100 - 31
    (213, "Midsummer", "next", 0, "same"),
    (213, "Midsummer", "last", 0, "same"),
    (250, "Midsummer", "last", 37, "b"),
    (250, "Midsummer", "next", 328, "a"),  # the next Midsummer is in 1494 (578 - 250)
    (5, "Day 40", "next", 35, "a"),
    (50, "Day 40", "next", 10, "b"),
]

# (today day, what, plus days, expected date words, expected source)
WHEN: list[tuple[int, dict[str, str], int, str, str]] = [
    (1, {"kind": "today"}, 0, "Hammer 1st, 1493 DR", CLOCK),
    (5, {"kind": "today"}, 0, "Hammer 5th, 1493 DR", CLOCK),
    (1, {"kind": "date", "text": "Midwinter"}, 0, "Midwinter, 1493 DR", CALENDAR),
    (1, {"kind": "date", "text": "Day 31"}, 0, "Midwinter, 1493 DR", CALENDAR),
    (1, {"kind": "date", "text": "Day 32"}, 0, "Alturiak 1st, 1493 DR", CALENDAR),
    (1, {"kind": "date", "text": "Day 92"}, 0, "Tarsakh 1st, 1493 DR", CALENDAR),
    (1, {"kind": "date", "text": "Day 121"}, 0, "Tarsakh 30th, 1493 DR", CALENDAR),
    (1, {"kind": "date", "text": "Day 122"}, 0, "Greengrass, 1493 DR", CALENDAR),
    (1, {"kind": "date", "text": "Day 123"}, 0, "Mirtul 1st, 1493 DR", CALENDAR),
    (1, {"kind": "date", "text": "Day 213"}, 0, "Midsummer, 1493 DR", CALENDAR),
    (1, {"kind": "date", "text": "Day 365"}, 0, "Nightal 30th, 1493 DR", CALENDAR),
    (1, {"kind": "today"}, 10, "Hammer 11th, 1493 DR", CLOCK),
    (31, {"kind": "today"}, -1, "Hammer 30th, 1493 DR", CLOCK),
]

# (what, the exact miss, with today on day 1)
MISSES: list[tuple[dict[str, str], dict[str, object]]] = [
    (
        {"kind": "date", "text": "the Feast of Nobody"},
        {"found": False, "reason": "nothing_by_that_name"},
    ),
    (
        {"kind": "event", "text": "when we left Bryn Shander"},
        {"found": False, "reason": "nothing_by_that_name"},
    ),
    ({"kind": "date", "text": ""}, {"found": False, "reason": "nothing_by_that_name"}),
    ({"kind": "date", "text": "Tuesday"}, {"found": False, "reason": "nothing_by_that_name"}),
    ({"kind": "date", "text": "Day 0"}, {"found": False, "reason": "time_not_known"}),
]


class BetweenCases(unittest.TestCase):
    def test_between_cases(self) -> None:
        for today, text, coming, days, first in BETWEEN:
            case = (today, text, coming)
            with self.subTest(case):
                got = tool(today).between(
                    {"kind": "today"}, {"kind": "date", "text": text, "coming": coming}
                )
                self.assertIs(got["known"], True)
                self.assertEqual(got["sure"], "exact")
                self.assertEqual(got["days"], days)
                self.assertEqual(got["first"], first)
                self.assertEqual(got["apart"], "the same day" if days == 0 else f"{days} days")
                self.assertEqual(got["source"], [CLOCK, CALENDAR])  # (sorted by the executor)


class WhenCases(unittest.TestCase):
    def test_when_cases(self) -> None:
        for today, what, plus, expected, source in WHEN:
            case = (today, what, plus)
            with self.subTest(case):
                got = tool(today).when(what, plus_days=plus)
                self.assertIs(got["found"], True)
                self.assertEqual(got["matches"][0]["date"], expected)
                self.assertEqual(got["matches"][0]["source"], source)


class Misses(unittest.TestCase):
    def test_misses(self) -> None:
        for what, expected in MISSES:
            with self.subTest(what["text"]):
                self.assertEqual(tool(1).when(what), expected)


class UnknownSide(unittest.TestCase):
    def test_not_known(self) -> None:
        got = tool(1).between({"kind": "today"}, {"kind": "event", "text": "the war"})
        self.assertEqual(
            got, {"known": False, "sure": "not_known", "reason": "nothing_by_that_name"}
        )


class WordsAndParseAgree(unittest.TestCase):
    def test_calendar_words_and_layout_parse_agree_for_every_day(self) -> None:
        # Both Harptos definitions (the words shown and the words parsed) must name the same day,
        # so a change to one is caught even when the other is not changed too.
        found = cs.layout_and_start(HARPTOS)
        self.assertIsNotNone(found)
        assert found is not None  # (narrowed for mypy; the assert above already failed if not)
        layout, start = found
        for day in range(1, 366):
            with self.subTest(day):
                words = HARPTOS.words((day - 1) * MINUTES_PER_DAY)
                self.assertEqual(layout.parse(words, start, today=day, direction=lay.NEXT), day)
