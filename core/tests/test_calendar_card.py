"""The 📅 Calendar card (#5464): the lines it says, and the button that shows it privately to
anyone in the campaign, with no "today" while the party is split. Invented names only."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

from dmbot.dm_screen import clock as ui
from dmbot.timebot import calendar as cal
from dmbot.timebot import calendar_setting as setting
from dmbot.timebot import layout as lay
from dmbot.timebot.clock import MINUTES_PER_DAY

CID = "a" * 32
HARPTOS = cal.Calendar(cal.HARPTOS, start=cal.DayOne(1492, 0))
# Two ordinary years of 4 days, a festival, a leap day every 2 years, and weekdays.
CUSTOM = cal.Calendar(
    cal.CUSTOM,
    layout=lay.Layout(
        "Cinder",
        (lay.Part("Ash", 3), lay.Part("Ember", 1, lay.FESTIVAL), lay.Part("Soot", 2)),
        lay.Leap(2, "Extra", "Ember"),
        ("Ant", "Bee", "Cat"),
        "CY",
    ),
    layout_start=lay.Start(10, 0, 0),
)


class ReferenceLines(unittest.TestCase):
    def test_days_says_it_counts_days_and_points_to_the_setting(self) -> None:
        (line,) = setting.reference_lines(cal.Calendar(), 5)
        self.assertIn("counts days", line)
        self.assertIn("Ask your DM", line)

    def test_harptos_lists_every_part_in_order_with_its_days(self) -> None:
        common = cal.Calendar(cal.HARPTOS, start=cal.DayOne(1493, 0))  # (not a leap year)
        lines = setting.reference_lines(common, None)
        self.assertEqual(lines[0], "Harptos calendar")
        self.assertEqual(
            lines[1:4], ["Hammer: 30 days", "Midwinter (festival): 1 day", "Alturiak: 30 days"]
        )
        self.assertIn("Shieldmeet comes every 4 years, after Midsummer.", lines)
        self.assertNotIn("Shieldmeet (festival): 1 day", lines)
        self.assertFalse(any("today" in x.lower() for x in lines))
        self.assertFalse(any("Year length" in x for x in lines))

    def test_today_is_marked_on_its_month_and_said_last(self) -> None:
        lines = setting.reference_lines(HARPTOS, 31 * MINUTES_PER_DAY)  # Alturiak 1st... 2nd day
        marked = [x for x in lines if x.endswith("◀ today")]
        self.assertEqual(marked, ["Alturiak: 30 days ◀ today"])
        self.assertTrue(lines[1].startswith("Today is "))

    def test_today_can_be_a_festival_day(self) -> None:
        lines = setting.reference_lines(HARPTOS, 30 * MINUTES_PER_DAY)
        self.assertIn("Midwinter (festival): 1 day ◀ today", lines)

    def test_a_leap_year_lists_the_extra_day_and_counts_it(self) -> None:
        leap = setting.reference_lines(HARPTOS, None)  # (1492 is a leap year: 1492 % 4 == 0)
        self.assertNotIn("Shieldmeet (festival): 1 day", leap)  # (no today: left to its own line)
        today = setting.reference_lines(HARPTOS, 0)
        self.assertIn("Shieldmeet (festival): 1 day", today)
        self.assertIn("Year length: 366 days", today)
        shieldmeet = 30 + 1 + 30 * 3 + 1 + 30 * 3 + 1  # days before Shieldmeet in a leap year
        on_it = setting.reference_lines(HARPTOS, shieldmeet * MINUTES_PER_DAY)
        self.assertIn("Shieldmeet (festival): 1 day ◀ today", on_it)
        past = setting.reference_lines(HARPTOS, 10**9 * MINUTES_PER_DAY)  # (past the clock's end)
        self.assertFalse(any("◀" in x for x in past))

    def test_a_custom_calendar_has_its_weekdays_and_year_label(self) -> None:
        lines = setting.reference_lines(CUSTOM, 0)
        self.assertEqual(lines[0], "Cinder calendar, year 10 CY")
        self.assertIn("Ash: 3 days ◀ today", lines)
        self.assertIn("Weekdays: Ant, Bee, Cat.", lines)
        self.assertIn("Today is " + CUSTOM.words(0), lines)

    def test_no_clock_leaves_out_today(self) -> None:
        lines = setting.reference_lines(CUSTOM, None)
        self.assertFalse(any(x.startswith("Today") or "◀" in x for x in lines))
        self.assertEqual(lines[0], "Cinder calendar")


def interaction(stored: object, *, user: int = 77) -> Any:
    client = SimpleNamespace(
        campaigns=SimpleNamespace(get=AsyncMock(return_value=SimpleNamespace(id=CID))),
        clocks=SimpleNamespace(get=AsyncMock(return_value=stored)),
    )
    response = MagicMock()
    response.is_done.return_value = False
    response.send_message = AsyncMock()
    return SimpleNamespace(
        client=client,
        guild=SimpleNamespace(id=1),
        user=SimpleNamespace(id=user),
        response=response,
        followup=SimpleNamespace(send=AsyncMock()),
    )


def stored_clock(*, split: bool = False) -> Any:
    return SimpleNamespace(
        clock=SimpleNamespace(minute=31 * MINUTES_PER_DAY), calendar=HARPTOS, split=split
    )


class CardButton(unittest.IsolatedAsyncioTestCase):
    async def test_a_player_gets_the_card_privately(self) -> None:
        inter = interaction(stored_clock(), user=999)  # (not a DM)
        await ui.ClockButton(CID, "card").callback(cast(Any, inter))
        text = inter.response.send_message.call_args.args[0]
        self.assertIn("Alturiak: 30 days ◀ today", text)
        self.assertTrue(inter.response.send_message.call_args.kwargs["ephemeral"])

    async def test_a_split_party_gets_no_today(self) -> None:
        inter = interaction(stored_clock(split=True))
        await ui.ClockButton(CID, "card").callback(cast(Any, inter))
        text = inter.response.send_message.call_args.args[0]
        self.assertIn("Hammer: 30 days", text)
        self.assertIn("hidden while the party is split", text)
        self.assertNotIn("◀", text)
        self.assertNotIn("Today is 1", text)

    async def test_a_campaign_that_is_gone_says_so(self) -> None:
        inter = interaction(stored_clock())
        inter.client.campaigns.get = AsyncMock(return_value=None)
        await ui.ClockButton(CID, "card").callback(cast(Any, inter))
        self.assertEqual(inter.response.send_message.call_args.args[0], ui.GONE)

    async def test_no_clock_says_to_start_it(self) -> None:
        inter = interaction(None)
        await ui.ClockButton(CID, "card").callback(cast(Any, inter))
        self.assertEqual(inter.response.send_message.call_args.args[0], ui.SET_FIRST)

    async def test_the_players_clock_line_carries_the_button(self) -> None:
        view = ui.card_view(CID)
        self.assertIsNone(view.timeout)
        (item,) = view.children
        self.assertEqual(getattr(item, "custom_id", None), f"dmbot:clock:{CID}:card")

    def test_the_panel_has_it_on_its_own_row(self) -> None:
        self.assertIn("card", ui.PANEL)
        self.assertEqual(ui.ACTIONS["card"][3], 2)
