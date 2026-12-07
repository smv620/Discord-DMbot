"""The DM's clear words that mark today (#5416): what is read, what is refused, and the words
DMbot says back. Phrase tests need no database."""

from __future__ import annotations

import unittest

from dmbot.timebot.mark_phrases import find_mark, read_words, words
from dmbot.timebot.named_times import NamedTime


class Reads(unittest.TestCase):
    def test_a_numbered_day_of_a_season(self) -> None:
        for line in (
            "Today is the 10th day of summer.",
            "today is the tenth day of summer",
            "Okay, today is the 10th day of summer",
            "It's the 10th day of summer",
            "It is the 10th day of this summer",
        ):
            found = find_mark(line)
            self.assertIsNotNone(found, line)
            assert found is not None
            self.assertEqual((found.cycle, found.time, found.day), ("season", "summer", 10), line)

    def test_the_first_day_and_a_moon(self) -> None:
        first = find_mark("Today is the first day of winter")
        assert first is not None
        self.assertEqual((first.time, first.edge), ("winter", "first"))
        moon = find_mark("Tonight is the full moon")
        assert moon is not None
        self.assertEqual((moon.cycle, moon.time, moon.nights), ("moon", "full", None))
        nights = find_mark("Tonight is two nights after the full moon")
        assert nights is not None
        self.assertEqual(nights.nights, 2)

    def test_what_is_not_a_plain_statement_is_refused(self) -> None:
        for line in (
            "Is today the 10th day of summer?",
            "Maybe today is the 10th day of summer",
            "We think it is the 10th day of summer",
            "If today is the 10th day of summer we are late",
            "He says today is the 10th day of summer",
            'The sign reads "today is the 10th day of summer"',
            "Today is not the 10th day of summer",
            "It is the 10th day of summer and nothing is happening",
            "Today is the 10th day of summer, you wake in a tent",
            "Today is the 10th day of last summer",
            "Yesterday was the 10th day of summer",
            "Tomorrow is the 10th day of summer",
        ):
            self.assertIsNone(find_mark(line), line)

    def test_words_that_give_no_day_to_count_from_are_not_marks(self) -> None:
        for line in (
            "Today is the middle of summer",
            "Today is the last day of summer",
            "It is summer",
            "Today is a waxing moon",
            "I like the 10th day of summer",
            "the 10th day of summer",
        ):
            self.assertIsNone(find_mark(line), line)

    def test_a_long_ramble_is_not_a_mark(self) -> None:
        line = "so " + "and " * 12 + "today is the 10th day of summer"
        self.assertIsNone(find_mark(line))

    def test_the_form_takes_the_words_with_or_without_today_is(self) -> None:
        self.assertEqual(
            read_words("the 10th day of summer"), find_mark("today is the 10th day of summer")
        )
        self.assertEqual(
            read_words("Today is the 10th day of summer"), read_words("10th day of summer")
        )
        self.assertIsNone(read_words("sometime in summer"))
        self.assertIsNone(read_words("the middle of summer"))


class Says(unittest.TestCase):
    def test_words_say_the_place_back(self) -> None:
        cases = {
            "today is the 10th day of summer": "the 10th day of summer",
            "today is the 22nd day of spring": "the 22nd day of spring",
            "today is the 11th day of spring": "the 11th day of spring",
            "it is the first day of winter": "the first day of winter",
            "tonight is the full moon": "the full moon",
            "tonight is two nights after the full moon": "2 nights after the full moon",
            "tonight is a night before the new moon": "1 night before the new moon",
        }
        for line, said in cases.items():
            found = find_mark(line)
            assert isinstance(found, NamedTime), line
            self.assertEqual(words(found), said, line)
