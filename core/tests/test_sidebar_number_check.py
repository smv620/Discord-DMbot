"""The DM sidebar's number check (#5469, slice 4): which dates and counts of time in an answer
need a tool result, the question or the summary behind them, and which numbers (dice, DCs,
feet) are left alone. Invented names only."""

from __future__ import annotations

import unittest

from dmbot.ai import ToolCall, ToolResult, ToolTrace
from dmbot.sidebar import time_tools


def trace_of(name: str, text: str) -> ToolTrace:
    return ToolTrace(ToolCall("t1", name, {}), ToolResult(text))


class TheNumberCheck(unittest.TestCase):
    def test_rules_numbers_are_left_alone(self) -> None:
        for text in (
            "Fireball does 8d6 fire damage.",
            "DC 15 Dexterity save.",
            "The cone is 60 feet long.",
            "A 3rd level slot.",
            "A 3rd-level slot.",
            "You have 2 actions.",
            "It weighs 10 pounds.",
            "Roll 1d20 + 5.",
        ):
            with self.subTest(text):
                self.assertEqual(time_tools.unsupported_numbers(text, "q", [], ""), [])

    def test_a_date_or_count_with_no_source_is_named(self) -> None:
        cases = [
            ("In 12 days.", ["12"]),
            ("It is Day 47.", ["47"]),
            ("On the 3rd of Mirtul.", ["3"]),
            ("In 1493 DR.", ["1493"]),
            ("In 2 weeks.", ["2"]),
            ("Three months ago.", ["Three months"]),
            ("In twelve days.", ["twelve days"]),
            ("In a fortnight.", ["a fortnight"]),
        ]
        for text, expected in cases:
            with self.subTest(text):
                self.assertEqual(time_tools.unsupported_numbers(text, "q", [], ""), expected)

    def test_a_tool_result_makes_it_given(self) -> None:
        twelve = [trace_of("between", '{"days": 12}')]
        seven = [trace_of("between", '{"days": 7}')]
        with self.subTest("In 12 days. (tool gave 12)"):
            self.assertEqual(time_tools.unsupported_numbers("In 12 days.", "q", twelve, ""), [])
        with self.subTest("In twelve days. (tool gave 12)"):
            self.assertEqual(time_tools.unsupported_numbers("In twelve days.", "q", twelve, ""), [])
        with self.subTest("It is Day 47. (tool gave 47)"):
            day = [trace_of("calendar", '{"day": 47}')]
            self.assertEqual(time_tools.unsupported_numbers("It is Day 47.", "q", day, ""), [])
        with self.subTest("In 1493 DR. (tool gave 1493)"):
            year = [trace_of("calendar", '{"year": 1493}')]
            self.assertEqual(time_tools.unsupported_numbers("In 1493 DR.", "q", year, ""), [])
        with self.subTest("In a week. (tool gave 7)"):
            self.assertEqual(time_tools.unsupported_numbers("In a week.", "q", seven, ""), [])
        with self.subTest("In 1 week. (tool gave 7)"):
            self.assertEqual(time_tools.unsupported_numbers("In 1 week.", "q", seven, ""), [])
        with self.subTest("In a fortnight. (tool gave 14)"):
            fortnight = [trace_of("between", '{"days": 14}')]
            self.assertEqual(
                time_tools.unsupported_numbers("In a fortnight.", "q", fortnight, ""), []
            )
        with self.subTest("In a fortnight. (tool gave 12)"):
            twelve = [trace_of("between", '{"days": 12}')]
            self.assertEqual(
                time_tools.unsupported_numbers("In a fortnight.", "q", twelve, ""), ["a fortnight"]
            )

    def test_the_question_and_summary_count_as_given(self) -> None:
        with self.subTest("the question gives 12"):
            self.assertEqual(
                time_tools.unsupported_numbers("In 12 days.", "is it 12 days?", [], ""), []
            )
        with self.subTest("the summary gives 5"):
            self.assertEqual(
                time_tools.unsupported_numbers("Day 5.", "q", [], "Today is Day 5."), []
            )


if __name__ == "__main__":
    unittest.main()
