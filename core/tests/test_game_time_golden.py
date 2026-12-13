"""Golden answers for the game-time executor (#5474, golden set layer 1): a fixed made-up campaign
on the Harptos calendar, one table per family, so a change that moves a date or a count by accident
fails here. The expected values are pinned as literal strings on purpose: a renamed constant must
not quietly change an answer. Invented names only."""

from __future__ import annotations

import unittest

from dmbot.timebot import calendar as cal
from dmbot.timebot import game_time as gt
from dmbot.timebot.clock import MINUTES_PER_DAY

HARPTOS = cal.Calendar(cal.HARPTOS, start=cal.DayOne(1493, 0))  # Day 1 = Hammer 1st, 1493 DR


def tool(day: int | None = 1) -> gt.GameTime:
    minute = None if day is None else (day - 1) * MINUTES_PER_DAY
    return gt.GameTime(gt.View(HARPTOS, minute))


# (today day, text, coming, expected days, expected first: "a" = today first, "b" = the date first)
# Two rows from the issue are left out on purpose, pending a ruling on the issue: Greengrass is 121
# days from Hammer 1st (not 90), and Midwinter was 69 days before day 100 (not 70).
BETWEEN: list[tuple[int, str, str, int, str]] = [
    (1, "Midwinter", "next", 30, "a"),
    (1, "Midsummer", "next", 212, "a"),
    (100, "Midwinter", "next", 296, "a"),  # the next Midwinter is in 1494 (365 - 99 + 30)
    (213, "Midsummer", "next", 0, "same"),
    (213, "Midsummer", "last", 0, "same"),
    (250, "Midsummer", "last", 37, "b"),
    (5, "Day 40", "next", 35, "a"),
    (50, "Day 40", "next", 10, "b"),
]

# (today day, what, plus days, expected date words)
WHEN: list[tuple[int, dict[str, str], int, str]] = [
    (1, {"kind": "today"}, 0, "Hammer 1st, 1493 DR"),
    (5, {"kind": "today"}, 0, "Hammer 5th, 1493 DR"),
    (1, {"kind": "date", "text": "Midwinter"}, 0, "Midwinter, 1493 DR"),
    (1, {"kind": "date", "text": "Day 31"}, 0, "Midwinter, 1493 DR"),
    (1, {"kind": "date", "text": "Day 32"}, 0, "Alturiak 1st, 1493 DR"),
    (1, {"kind": "today"}, 10, "Hammer 11th, 1493 DR"),
    (31, {"kind": "today"}, -1, "Hammer 30th, 1493 DR"),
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


class WhenCases(unittest.TestCase):
    def test_when_cases(self) -> None:
        for today, what, plus, expected in WHEN:
            case = (today, what, plus)
            with self.subTest(case):
                got = tool(today).when(what, plus_days=plus)
                self.assertIs(got["found"], True)
                self.assertEqual(got["matches"][0]["date"], expected)


class Misses(unittest.TestCase):
    def test_misses(self) -> None:
        for what, expected in MISSES:
            with self.subTest(what):
                self.assertEqual(tool(1).when(what), expected)


class NotKnown(unittest.TestCase):
    def test_not_known(self) -> None:
        got = tool(1).between({"kind": "today"}, {"kind": "event", "text": "the war"})
        self.assertEqual(
            got, {"known": False, "sure": "not_known", "reason": "nothing_by_that_name"}
        )
