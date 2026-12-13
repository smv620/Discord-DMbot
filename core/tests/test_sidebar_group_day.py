"""A split party's table question gets only its asker's own group's day (#5469 slice 5b): the
leak cases of `dates.own_group_day`, pure and with no database."""

from __future__ import annotations

import unittest

from dmbot.sidebar import dates
from dmbot.timebot import calendar as cal
from dmbot.timebot.clock import MINUTES_PER_DAY as DAY
from dmbot.timebot.clock import Clock
from dmbot.timebot.split import Group

CAL = cal.Calendar()


def clock(minute: int) -> Clock:
    return Clock(minute=minute, last_long_rest=0)


GROUPS = (
    Group(1, "Tower", clock(3 * DAY + 14 * 60 + 30)),  # Day 4, half past two
    Group(2, "Camp", clock(9 * DAY + 3 * 60)),  # Day 10
)


class TheGroupDay(unittest.TestCase):
    def test_the_asker_s_group_day_and_name_only(self) -> None:
        got = dates.own_group_day(CAL, GROUPS, 1, players_see=True)
        assert got is not None
        calendar, minute, name = got
        self.assertEqual((calendar, name), (CAL, "Tower"))
        self.assertEqual(minute, 3 * DAY)  # Day 4's start: the hour is gone
        self.assertEqual(minute % DAY, 0)

    def test_the_other_group_is_never_given(self) -> None:
        got = dates.own_group_day(CAL, GROUPS, 2, players_see=True)
        assert got is not None
        self.assertEqual((got[1], got[2]), (9 * DAY, "Camp"))
        self.assertNotIn("Tower", repr(got))

    def test_no_clock_shown_to_the_players_is_no_date(self) -> None:
        self.assertIsNone(dates.own_group_day(CAL, GROUPS, 1, players_see=False))

    def test_an_unknown_group_is_no_date(self) -> None:
        for position in (None, 3, 0):
            with self.subTest(position):
                self.assertIsNone(dates.own_group_day(CAL, GROUPS, position, players_see=True))

    def test_the_group_s_current_name_is_the_one_told(self) -> None:
        renamed = (Group(1, "Watchtower", GROUPS[0].clock), GROUPS[1])
        got = dates.own_group_day(CAL, renamed, 1, players_see=True)
        assert got is not None
        self.assertEqual(got[2], "Watchtower")

    def test_the_summary_names_the_group_and_says_no_hour(self) -> None:
        line = dates.summary(CAL, 3 * DAY, group="Tower")
        self.assertIn("“Tower” is on", line)
        self.assertNotIn("Today is", line)
        self.assertTrue("“Tower” is on Day 4." in line, line)  # (no time of day)
        self.assertIn("not the whole party's", line)
