"""when_words.read_when: time words to a span, a said date or a season/moon time (pure)."""

from __future__ import annotations

import json

import pytest

from dmbot.timebot import calendar as cal
from dmbot.timebot import layout as lay
from dmbot.timebot import named_times
from dmbot.timebot.clock import MINUTES_PER_DAY as DAY
from dmbot.timebot.clock import from_day_and_time
from dmbot.timebot.marks import Mark
from dmbot.timebot.when_words import SAID, WORKED_OUT, When, read_when

LEARNED = from_day_and_time(10, 15)  # Day 10, 3 pm
EMPTY = When()


def day(n: int) -> tuple[int, int]:
    first = cal.minute_of(n)
    return first, first + DAY - 1


def harptos(year: int, month: str, number: int) -> cal.Calendar:
    return cal.Calendar(cal.HARPTOS, cal.day_one(year, month, number))


class TestCountedBack:
    @pytest.mark.parametrize(
        ("words", "back"),
        [
            ("two days ago", 2),
            ("3 days ago", 3),
            ("a day ago", 1),
            ("a week ago", 7),
            ("1 week ago", 7),
            ("yesterday", 1),
            ("Last night", 1),
        ],
    )
    def test_whole_days_before_the_learned_day(self, words: str, back: int) -> None:
        first, last = day(10 - back)
        assert read_when(words, LEARNED) == When(first, last, WORKED_OUT)

    @pytest.mark.parametrize("words", ["today", "this morning"])
    def test_today_ends_at_the_learned_minute(self, words: str) -> None:
        assert read_when(words, LEARNED) == When(day(10)[0], LEARNED, WORKED_OUT)

    @pytest.mark.parametrize(
        "words", ["two days ago", "a week ago", "yesterday", "last night", "today", "this morning"]
    )
    def test_no_learned_minute_gives_no_number(self, words: str) -> None:
        assert read_when(words, None) == EMPTY

    def test_before_day_one_is_no_day(self) -> None:
        assert read_when("two weeks ago", LEARNED) == EMPTY

    @pytest.mark.parametrize(
        "words",
        [
            "half a day ago",
            "a week and a day ago",
            "two weeks and three days ago",
            "the day before yesterday",
            "1.5 days ago",
            "about two days ago",
            "at least a week ago",
            "a days ago",
            "\u0663 days ago",
            "it was today's fight",
        ],
    )
    def test_longer_or_hedged_phrases_give_nothing(self, words: str) -> None:
        assert read_when(words, LEARNED) == EMPTY

    def test_two_different_counts_give_nothing(self) -> None:
        assert read_when("yesterday, or three days ago", LEARNED) == EMPTY

    def test_a_count_and_a_date_give_nothing(self) -> None:
        assert read_when("on Day 3, two days ago", LEARNED) == EMPTY


class TestDayN:
    def test_day_n_is_said(self) -> None:
        first, last = day(3)
        assert read_when("on Day 3", LEARNED) == When(first, last, SAID)

    def test_day_n_needs_no_learned_minute(self) -> None:
        assert read_when("Day 3", None) == When(*day(3), SAID)

    def test_the_learned_day_ends_at_the_learned_minute(self) -> None:
        assert read_when("Day 10", LEARNED) == When(day(10)[0], LEARNED, SAID)

    def test_a_date_after_learning_is_dropped(self) -> None:
        assert read_when("Day 11", LEARNED) == EMPTY

    def test_two_days_give_nothing(self) -> None:
        assert read_when("Day 3 or Day 4", LEARNED) == EMPTY


class TestCalendarDate:
    # Day 1 is 1 Flamerule... Harptos: Day 1 = Flamerule 1, 1492 DR
    CAL = harptos(1492, "Flamerule", 1)

    def test_date_with_a_year(self) -> None:
        got = read_when("the 3rd of Flamerule, 1492 DR", LEARNED, self.CAL)
        assert got == When(*day(3), SAID)

    def test_date_with_no_year_is_its_last_coming(self) -> None:
        assert read_when("the 3rd of Flamerule", LEARNED, self.CAL) == When(*day(3), SAID)

    def test_last_coming_is_this_years_when_it_has_passed(self) -> None:
        # Day 1 is 1 Mirtul 1492; learned Day 40: "the 5th of Mirtul" last came on Day 5
        cal2 = harptos(1492, "Mirtul", 1)
        got = read_when("the 5th of Mirtul", from_day_and_time(40, 9), cal2)
        assert got == When(*day(5), SAID)

    def test_last_coming_is_last_year_when_this_years_is_ahead(self) -> None:
        # Day 1 is 1 Hammer 1492; learned on Day 400 (Hammer 1493 is day 366+): "Flamerule 20"
        # last came on 20 Flamerule 1492, not the 1493 one still ahead
        cal2 = harptos(1492, "Hammer", 1)
        learned = from_day_and_time(400, 9)  # 1493, Hammer 35 -> Feb; Flamerule 1493 is ahead
        got = read_when("the 20th of Flamerule", learned, cal2)
        want = cal.day_number_of(1492, "Flamerule", 20, cal.day_one(1492, "Hammer", 1))
        assert got == When(*day(want), SAID)

    def test_date_still_to_come_this_year_is_last_years(self) -> None:
        # learned on Flamerule 10, 1492: "the 20th of Flamerule" last came in 1491
        got = read_when("the 20th of Flamerule", LEARNED, self.CAL)
        assert got == EMPTY  # last year's is before Day 1 of the campaign: no such day

    def test_date_with_no_year_needs_a_learned_minute(self) -> None:
        assert read_when("the 3rd of Flamerule", None, self.CAL) == EMPTY

    def test_date_with_a_year_needs_no_learned_minute(self) -> None:
        got = read_when("the 3rd of Flamerule, 1492 DR", None, self.CAL)
        assert got == When(*day(3), SAID)

    def test_a_date_after_learning_is_dropped(self) -> None:
        assert read_when("the 12th of Flamerule, 1492 DR", LEARNED, self.CAL) == EMPTY

    def test_harptos_date_is_not_read_in_the_default_calendar(self) -> None:
        assert read_when("the 3rd of Flamerule, 1492 DR", LEARNED) == EMPTY


class TestCustomCalendar:
    # four seasons of 90 days; Day 1 is Summer 2nd, 1201, so Summer 5th, 1201 is Day 4
    SEASONS = lay.four_seasons(90)
    CAL = cal.Calendar(cal.CUSTOM, layout=SEASONS, layout_start=SEASONS.start_on(1201, "Summer", 2))

    def test_a_dated_year(self) -> None:
        assert read_when("Summer 5th, 1201", LEARNED, self.CAL) == When(*day(4), SAID)

    def test_no_year_is_the_last_coming(self) -> None:
        assert read_when("Summer 5th", LEARNED, self.CAL) == When(*day(4), SAID)

    def test_no_year_is_last_years_when_this_years_is_ahead(self) -> None:
        # learned Day 360 (1201): Summer 5th, 1202 (Day 364) is still ahead
        assert read_when("Summer 5th", from_day_and_time(360, 9), self.CAL) == When(*day(4), SAID)

    def test_no_year_is_this_years_once_it_has_passed(self) -> None:
        assert read_when("Summer 5th", from_day_and_time(370, 9), self.CAL) == When(*day(364), SAID)

    def test_the_calendars_own_part_beats_the_built_in_season_words(self) -> None:
        got = read_when("Summer 5th", LEARNED, self.CAL)
        assert got.when_in == "" and got.earliest is not None


class TestSeasonAndMoon:
    def test_season_time_fills_when_in_with_no_number(self) -> None:
        got = read_when("on the 2nd day of summer", LEARNED)
        named = named_times.read("on the 2nd day of summer")
        assert named is not None
        assert got == When(when_in=named.to_json())
        assert json.loads(got.when_in)["cycle"] == "season"

    def test_moon_time_fills_when_in(self) -> None:
        got = read_when("under the full moon", LEARNED)
        assert json.loads(got.when_in)["cycle"] == "moon"
        assert got.earliest is None and got.latest is None and got.when_from == ""

    def test_a_mark_of_the_same_cycle_gives_a_day(self) -> None:
        named = named_times.read("the 1st day of summer")
        assert named is not None
        mark = Mark(5, named)  # Day 5 is the first day of summer
        got = read_when("the 3rd day of summer", LEARNED, marks=[mark])
        assert (got.earliest, got.latest, got.when_from) == (*day(7), WORKED_OUT)
        assert json.loads(got.when_in)["day"] == 3

    def test_a_mark_of_another_cycle_gives_no_day(self) -> None:
        named = named_times.read("the 1st day of summer")
        assert named is not None
        got = read_when("under the full moon", LEARNED, marks=[Mark(5, named)])
        assert got.earliest is None and got.when_in

    def test_a_mark_day_after_learning_drops_the_number_only(self) -> None:
        named = named_times.read("the 1st day of summer")
        assert named is not None
        got = read_when("the 20th day of summer", LEARNED, marks=[Mark(5, named)])
        assert got.earliest is None and got.when_from == "" and got.when_in

    def test_a_mark_learned_too_long_ago_is_not_the_same_summer(self) -> None:
        named = named_times.read("the 1st day of summer")
        assert named is not None
        got = read_when("the 3rd day of summer", from_day_and_time(60, 9), marks=[Mark(5, named)])
        assert got.earliest is None and got.when_in

    def test_no_learned_minute_trusts_no_mark(self) -> None:
        named = named_times.read("the 1st day of summer")
        assert named is not None
        got = read_when("the 3rd day of summer", None, marks=[Mark(5, named)])
        assert got.earliest is None and got.when_in


class TestNothing:
    @pytest.mark.parametrize(
        "words",
        ["years ago", "long ago", "before the war", "some time back", "", "   ", "soon"],
    )
    def test_unknown_words_give_nothing(self, words: str) -> None:
        assert read_when(words, LEARNED) == EMPTY

    def test_none_gives_nothing(self) -> None:
        assert read_when(None, LEARNED) == EMPTY

    @pytest.mark.parametrize("learned", [-1, True])
    def test_a_bad_learned_minute_counts_as_unknown(self, learned: int) -> None:
        assert read_when("yesterday", learned) == EMPTY
