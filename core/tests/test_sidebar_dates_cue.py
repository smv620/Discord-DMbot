"""Which questions get the calendar section in the sidebar (#5475, #5465 and #5469): a golden list
for `dates.asks_about_dates`, so the word cue can be widened or replaced later without a silent
change. The lists are fixed questions with invented campaign words only."""

from __future__ import annotations

import unittest

from dmbot.sidebar import dates
from dmbot.timebot import calendar as cal
from dmbot.timebot import layout as lay

HARPTOS = cal.Calendar(cal.HARPTOS, start=cal.DayOne(1493, 0))  # Hammer 1st, a common year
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

DATE_QUESTIONS = [
    "what's the date?",
    "what is today's date",
    "what day is it",
    "what month is it",
    "what year is it",
    "how long until Midsummer?",
    "how many days until Greengrass",
    "when is Midwinter",
    "is it a leap year?",
    "when is Shieldmeet",
    "explain the calendar",
    "what are the months",
    "what are the festivals",
    "how long is a week",
    "how long is a year?",
    "when is the next festival",
    "what comes after Hammer",
    "is today a holiday",
    "what is tomorrow",
    "how many days left in Flamerule",
]

RULES_QUESTIONS = [
    "can I cast Shield as a reaction?",
    "how does fireball work?",
    "what is the AC of a goblin",
    "can I grapple while prone",
    "how many hit points does a dire wolf have",
    "does the rogue get Sneak Attack twice",
    "what does the Dodge action do",
    "how far can I jump",
    "what is a short rest",
    "who is the innkeeper",
]

# Known gaps (#5469: the tool replaces the cue, so flip these when it lands). Pinned as they are
# today, so a change shows up here.
NOT_YET = [
    ("how long ago did we meet Mira?", False),  # a past-time question, no cue word
    ("is the deadline before the full moon?", False),  # "full moon" is not a calendar name
    ("when does winter end?", False),  # "winter" is a season, not a Harptos name
]

CUSTOM_DATE_QUESTIONS = ["what comes after Soot", "is the market open on Bee", "when is Ember"]


class DatesAreADateQuestion(unittest.TestCase):
    def test_dates_are_a_date_question(self) -> None:
        for question in DATE_QUESTIONS:
            with self.subTest(question):
                self.assertIs(dates.asks_about_dates(question, HARPTOS), True)


class RulesAreNot(unittest.TestCase):
    def test_rules_questions_are_not(self) -> None:
        for question in RULES_QUESTIONS:
            with self.subTest(question):
                self.assertIs(dates.asks_about_dates(question, HARPTOS), False)


class KnownGaps(unittest.TestCase):
    def test_known_gaps_pinned(self) -> None:
        for question, expected in NOT_YET:
            with self.subTest(question):
                self.assertIs(dates.asks_about_dates(question, HARPTOS), expected)


# Each cue word on its own, so a one-word edit to `_CUES` shows up here (#5475 review, ruling 1).
CUE_WORD_QUESTIONS = [
    "is there a holiday soon?",
    "what was yesterday like?",
    "does a leap happen this time?",
    "which season is next?",
    "what weekday is it?",
    "how long is a tenday?",
    "how many days has the fair run?",
    "how long until the fair?",
    "which day is the fair?",
    "What is the date?",
]


class ACustomCalendarsOwnNames(unittest.TestCase):
    def test_a_custom_calendars_own_names(self) -> None:
        for question in CUSTOM_DATE_QUESTIONS:
            with self.subTest(question):
                self.assertIs(dates.asks_about_dates(question, CUSTOM), True)
        with self.subTest("can I cast Shield as a reaction? (custom)"):
            self.assertIs(dates.asks_about_dates("can I cast Shield as a reaction?", CUSTOM), False)
        # The Harptos names are not this calendar's names (ruling 2).
        with self.subTest("what comes after Hammer (custom)"):
            self.assertIs(dates.asks_about_dates("what comes after Hammer", CUSTOM), False)


class EachCueWordIsPinned(unittest.TestCase):
    def test_each_cue_word_is_pinned(self) -> None:
        for question in CUE_WORD_QUESTIONS:
            with self.subTest(question):
                self.assertIs(dates.asks_about_dates(question, HARPTOS), True)
