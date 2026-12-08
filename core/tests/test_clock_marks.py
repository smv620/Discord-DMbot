"""The DM's marks on the game clock (#5416, migration 0663): stored beside the calendar, set only
by a DM (the button or the DM's own clear words, never a player's), replaced per season or moon,
undone, isolated per campaign and carried by backups. Invented names."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

from dmbot.campaigns.models import CampaignError
from dmbot.dm_screen import clock as ui
from dmbot.dm_screen import clock_marks
from dmbot.timebot import mark_phrases
from dmbot.timebot.clock import MINUTES_PER_DAY, Clock
from dmbot.timebot.marks import Mark
from dmbot.timebot.named_times import NamedTime
from dmbot.timebot.store import NO_MARK_CLOCK, NOT_A_DM, ClockSection, marks_token
from tests import test_gametime, test_timebot
from tests.test_clock_calendar import ClockCase
from tests.test_timebot import DM, GUILD_A, GUILD_B, NOON4, OTHER_DM, PLAYER


def place(text: str) -> NamedTime:
    found = mark_phrases.find_mark(text)
    assert found is not None, text
    return found


SUMMER_10 = place("today is the 10th day of summer")
SUMMER_12 = place("today is the 12th day of summer")
WINTER_1 = place("today is the first day of winter")
FULL_MOON = place("tonight is the full moon")


class Store(ClockCase):
    async def start(self, day: int = 5, guild: int = GUILD_A, campaign: str | None = None) -> None:
        await self.clocks.change(
            guild, campaign or self.a.id, DM, lambda _c: Clock((day - 1) * MINUTES_PER_DAY, 0)
        )

    async def test_a_new_campaign_has_no_marks_and_the_columns_have_defaults(self) -> None:
        self.assertEqual(await self.clocks.marks(GUILD_A, self.a.id), [])
        await self.start()
        self.assertEqual(await self.clocks.marks(GUILD_A, self.a.id), [])

    async def test_a_dm_marks_today_with_the_clocks_own_day(self) -> None:
        await self.start(day=5)
        change = await self.clocks.set_mark(GUILD_A, self.a.id, DM, SUMMER_10)
        self.assertTrue(change.changed)
        self.assertEqual(await self.clocks.marks(GUILD_A, self.a.id), [Mark(5, SUMMER_10)])

    async def test_a_mark_for_the_same_season_replaces_the_old_one(self) -> None:
        await self.start(day=5)
        await self.clocks.set_mark(GUILD_A, self.a.id, DM, SUMMER_10)
        await self.clocks.change(GUILD_A, self.a.id, DM, lambda _c: Clock(8 * MINUTES_PER_DAY, 0))
        change = await self.clocks.set_mark(GUILD_A, self.a.id, DM, SUMMER_12)
        self.assertEqual(await self.clocks.marks(GUILD_A, self.a.id), [Mark(9, SUMMER_12)])
        self.assertEqual(change.before, (Mark(5, SUMMER_10),))

    async def test_a_season_and_a_moon_each_keep_one_mark(self) -> None:
        await self.start()
        for said in (SUMMER_10, FULL_MOON, WINTER_1):  # (the winter mark replaces the summer one)
            await self.clocks.set_mark(GUILD_A, self.a.id, DM, said)
        got = await self.clocks.marks(GUILD_A, self.a.id)
        self.assertEqual({m.key for m in got}, {("season", ""), ("moon", "")})
        self.assertEqual({m.time for m in got}, {WINTER_1, FULL_MOON})

    async def test_only_a_dm_and_only_once_there_is_a_clock(self) -> None:
        with self.assertRaises(CampaignError) as no_clock:
            await self.clocks.set_mark(GUILD_A, self.a.id, DM, SUMMER_10)
        self.assertEqual(str(no_clock.exception), NO_MARK_CLOCK)
        await self.start()
        with self.assertRaises(CampaignError) as not_dm:
            await self.clocks.set_mark(GUILD_A, self.a.id, PLAYER, SUMMER_10)
        self.assertEqual(str(not_dm.exception), NOT_A_DM)
        self.assertEqual(await self.clocks.marks(GUILD_A, self.a.id), [])

    async def test_the_same_mark_again_changes_nothing(self) -> None:
        await self.start()
        await self.clocks.set_mark(GUILD_A, self.a.id, DM, SUMMER_10)
        again = await self.clocks.set_mark(GUILD_A, self.a.id, DM, SUMMER_10)
        self.assertFalse(again.changed)

    async def test_clearing_takes_one_mark_away(self) -> None:
        await self.start()
        await self.clocks.set_mark(GUILD_A, self.a.id, DM, SUMMER_10)
        await self.clocks.set_mark(GUILD_A, self.a.id, DM, FULL_MOON)
        await self.clocks.clear_mark(GUILD_A, self.a.id, DM, ("season", ""))
        self.assertEqual(
            [m.key for m in await self.clocks.marks(GUILD_A, self.a.id)], [("moon", "")]
        )
        with self.assertRaises(CampaignError):
            await self.clocks.clear_mark(GUILD_A, self.a.id, PLAYER, ("moon", ""))
        nothing = await self.clocks.clear_mark(GUILD_A, self.a.id, DM, ("season", ""))
        self.assertFalse(nothing.changed)

    async def test_undo_brings_back_the_old_mark_once(self) -> None:
        await self.start(day=5)
        await self.clocks.set_mark(GUILD_A, self.a.id, DM, SUMMER_10)
        await self.clocks.change(GUILD_A, self.a.id, DM, lambda _c: Clock(8 * MINUTES_PER_DAY, 0))
        change = await self.clocks.set_mark(GUILD_A, self.a.id, DM, SUMMER_12)
        self.assertTrue(await self.clocks.undo_marks(GUILD_A, self.a.id, OTHER_DM, change.token))
        self.assertEqual(await self.clocks.marks(GUILD_A, self.a.id), [Mark(5, SUMMER_10)])
        self.assertFalse(await self.clocks.undo_marks(GUILD_A, self.a.id, OTHER_DM, change.token))

    async def test_undo_is_refused_when_the_marks_changed_since_and_for_a_player(self) -> None:
        await self.start()
        first = await self.clocks.set_mark(GUILD_A, self.a.id, DM, SUMMER_10)
        await self.clocks.set_mark(GUILD_A, self.a.id, DM, FULL_MOON)
        self.assertFalse(await self.clocks.undo_marks(GUILD_A, self.a.id, DM, first.token))
        self.assertEqual(len(await self.clocks.marks(GUILD_A, self.a.id)), 2)
        last = await self.clocks.set_mark(GUILD_A, self.a.id, DM, WINTER_1)
        with self.assertRaises(CampaignError):
            await self.clocks.undo_marks(GUILD_A, self.a.id, PLAYER, last.token)

    async def test_one_campaigns_marks_are_not_anothers(self) -> None:
        await self.start()
        await self.start(guild=GUILD_B, campaign=self.b.id)
        await self.clocks.set_mark(GUILD_A, self.a.id, DM, SUMMER_10)
        self.assertEqual(await self.clocks.marks(GUILD_B, self.b.id), [])

    async def test_a_value_that_no_longer_reads_counts_as_no_marks(self) -> None:
        await self.start()
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute(
                "UPDATE game_clocks SET marks = %s WHERE guild_id = %s", ("not json", GUILD_A)
            )
        self.assertEqual(await self.clocks.marks(GUILD_A, self.a.id), [])
        change = await self.clocks.set_mark(GUILD_A, self.a.id, DM, SUMMER_10)  # (and can be set)
        self.assertTrue(change.changed)

    async def test_the_marks_ride_a_backup(self) -> None:
        await self.start()
        await self.clocks.set_mark(GUILD_A, self.a.id, DM, SUMMER_10)
        async with self.db.guild(GUILD_A) as conn:
            rows = await ClockSection().dump(conn, GUILD_A, self.a.id)
        self.assertEqual(rows[0]["marks"][0]["day"], 5)
        restored = ClockSection().check(json.loads(json.dumps(rows)))
        assert restored is not None
        self.assertEqual(restored.marks, (Mark(5, SUMMER_10),))
        async with self.db.guild(GUILD_B) as conn:
            await ClockSection().load(conn, GUILD_B, self.b.id, restored)
        self.assertEqual(await self.clocks.marks(GUILD_B, self.b.id), [Mark(5, SUMMER_10)])

    async def test_a_backup_without_marks_or_with_damaged_ones_still_loads(self) -> None:
        await self.start()
        async with self.db.guild(GUILD_A) as conn:
            rows = await ClockSection().dump(conn, GUILD_A, self.a.id)
        self.assertNotIn("marks", rows[0])
        damaged = [{**rows[0], "marks": [{"day": 0}]}]
        restored = ClockSection().check(damaged)
        assert restored is not None
        self.assertEqual(restored.marks, ())
        with self.assertRaises(CampaignError):
            ClockSection().check([{**rows[0], "marks": "x"}])

    async def test_the_token_names_the_list(self) -> None:
        self.assertEqual(marks_token(""), marks_token(""))
        self.assertNotEqual(marks_token(""), marks_token("[]x"))
        self.assertEqual(len(marks_token("anything")), 8)


class AtTheTableMarks(test_timebot.AtTheTable):
    """The DM's own clear words at the table mark the day; a player's never do."""

    async def say(self, user: int, line: str) -> None:
        await self.bot._note_clock_phrase(cast(Any, self.table), user, line)

    async def marks(self) -> list[Mark]:
        return await self.clocks.marks(GUILD_A, self.a.id)

    async def test_a_dms_words_mark_the_day_and_say_so_with_undo(self) -> None:
        await self.press("set", set_to=NOON4)
        await self.say(DM, "Today is the 10th day of summer.")
        self.assertEqual([m.time for m in await self.marks()], [SUMMER_10])
        self.assertTrue(
            any('Heard "today is the 10th day of summer" and marked it' in t for t in self.posted)
        )

    async def test_a_players_words_set_no_mark(self) -> None:
        await self.press("set", set_to=NOON4)
        await self.say(PLAYER, "Today is the 10th day of summer.")
        self.assertEqual(await self.marks(), [])
        self.assertEqual(self.posted, [])

    async def test_a_question_or_a_maybe_sets_none(self) -> None:
        await self.press("set", set_to=NOON4)
        await self.say(DM, "Is today the 10th day of summer?")
        await self.say(DM, "Maybe today is the 10th day of summer")
        self.assertEqual(await self.marks(), [])

    async def test_without_a_clock_nothing_is_marked_or_said(self) -> None:
        await self.say(DM, "Today is the 10th day of summer.")
        self.assertEqual(await self.marks(), [])
        self.assertEqual(self.posted, [])

    async def test_the_same_words_twice_count_once(self) -> None:
        await self.press("set", set_to=NOON4)
        await self.say(DM, "Today is the 10th day of summer.")
        await self.say(DM, "It is the 10th day of summer")
        self.assertEqual(len([t for t in self.posted if "marked it" in t]), 1)

    async def test_a_correction_said_right_after_is_a_new_mark(self) -> None:
        await self.press("set", set_to=NOON4)
        await self.say(DM, "Today is the 10th day of summer.")
        await self.say(DM, "Today is the 11th day of summer.")  # (no clear(): a real gap)
        self.assertEqual([m.time.day for m in await self.marks()], [11])

    async def test_a_clock_phrase_is_still_a_clock_phrase(self) -> None:
        await self.press("set", set_to=NOON4)
        await self.say(DM, "you take a short rest")
        self.assertEqual(await self.marks(), [])

    async def test_saying_it_again_after_the_day_moved_replaces_the_mark(self) -> None:
        await self.press("set", set_to=NOON4)
        await self.say(DM, "Today is the 10th day of summer.")
        first_day = (await self.marks())[0].game_day
        self.table.clock_said.clear()
        await self.press("set", set_to=NOON4 + 2 * MINUTES_PER_DAY)
        await self.say(DM, "Today is the 12th day of summer.")
        got = await self.marks()
        self.assertEqual([(m.game_day, m.time) for m in got], [(first_day + 2, SUMMER_12)])
        self.assertTrue(any("It replaces the 10th day of summer" in t for t in self.posted))

    # The re-date of the told visits after a mark (#5428)
    def memory(self, fails: bool = False) -> AsyncMock:
        mem = AsyncMock()
        if fails:
            mem.redate_named.side_effect = RuntimeError("boom")
        self.bot.memory = cast(Any, mem)
        return mem

    async def test_a_spoken_mark_re_dates_once_and_a_repeat_or_a_player_does_not(self) -> None:
        mem = self.memory()
        await self.press("set", set_to=NOON4)
        await self.say(PLAYER, "Today is the 10th day of summer.")
        mem.redate_named.assert_not_awaited()
        await self.say(DM, "Today is the 10th day of summer.")
        mem.redate_named.assert_awaited_once_with(GUILD_A, self.a.id)
        self.table.clock_said.clear()
        await self.say(DM, "Today is the 10th day of summer.")  # (nothing changed)
        mem.redate_named.assert_awaited_once()

    async def test_the_spoken_re_date_runs_even_when_the_screen_line_fails(self) -> None:
        mem = self.memory()
        await self.press("set", set_to=NOON4)
        self.bot.post_message = AsyncMock(side_effect=RuntimeError("down"))  # type: ignore[method-assign]
        await self.say(DM, "Today is the 10th day of summer.")
        mem.redate_named.assert_awaited_once_with(GUILD_A, self.a.id)

    async def test_a_failed_re_date_leaves_the_spoken_mark_and_its_line(self) -> None:
        self.memory(fails=True)
        await self.press("set", set_to=NOON4)
        await self.say(DM, "Today is the 10th day of summer.")
        self.assertEqual([m.time for m in await self.marks()], [SUMMER_10])
        self.assertTrue(any("marked it" in t for t in self.posted))

    async def test_the_bots_web_runner_re_dates_once_after_a_change_only(self) -> None:
        """The website's mark runner (#5428) re-dates only after a mark that changed."""
        mem = self.memory()
        await self.press("set", set_to=NOON4)
        run = self.bot._clock_marks_of(GUILD_A)
        # A player's words are refused, and nothing is re-dated.
        self.assertEqual(
            await run(self.a.id, PLAYER, "clock-mark", "the 10th day of summer"), "not_allowed"
        )
        mem.redate_named.assert_not_awaited()
        # The DM's words change the mark, so the re-date runs once.
        self.assertEqual(await run(self.a.id, DM, "clock-mark", "the 10th day of summer"), "")
        mem.redate_named.assert_awaited_once_with(GUILD_A, self.a.id)
        # The same words again change nothing, so no second re-date.
        self.assertEqual(await run(self.a.id, DM, "clock-mark", "the 10th day of summer"), "")
        mem.redate_named.assert_awaited_once()
        # Clearing the season is a change, so the re-date runs a second time.
        self.assertEqual(await run(self.a.id, DM, "clock-mark-clear", "season"), "")
        self.assertEqual(mem.redate_named.await_count, 2)


class Words(ClockCase):
    def test_what_dmbot_says_back(self) -> None:
        self.assertEqual(
            clock_marks.done_line("the 10th day of summer", None),
            "📌 Marked: today is the 10th day of summer. DMbot will remember this.",
        )
        self.assertIn(
            "It replaces the 8th day of summer.",
            clock_marks.done_line("x", "the 8th day of summer"),
        )
        self.assertIn("Undo", clock_marks.heard_line("x", None))

    def test_every_example_in_the_misread_message_is_a_mark(self) -> None:
        for words in (
            "the 10th day of summer",
            "the first day of winter",
            "two nights after the full moon",
        ):
            self.assertIsNotNone(mark_phrases.read_words(words), words)
            self.assertIn(words, clock_marks.NOT_READ)


class Buttons(test_gametime.PlayersClock):
    """The 📌 Mark today button, its form and the ↩ Undo under a mark."""

    def interaction(self, user_id: int = test_gametime.DM) -> Any:
        self.discord.campaigns.get = self.campaigns.get
        return SimpleNamespace(
            client=self.discord,
            guild=SimpleNamespace(id=test_gametime.GUILD),
            user=SimpleNamespace(id=user_id),
            message=None,
            response=SimpleNamespace(
                defer=AsyncMock(),
                send_message=AsyncMock(),
                send_modal=AsyncMock(),
                is_done=lambda: False,
            ),
            followup=SimpleNamespace(send=AsyncMock()),
            edit_original_response=AsyncMock(),
        )

    @staticmethod
    def said(it: Any) -> str:
        """The one private reply (a form's answer arrives after a defer, a press's before)."""
        call = it.followup.send.await_args or it.response.send_message.await_args
        return str(call.args[0])

    async def marks(self) -> list[Mark]:
        return await self.clocks.marks(test_gametime.GUILD, self.a.id)

    async def test_the_button_is_in_the_panel_and_fits_its_template(self) -> None:
        self.assertIn("mark", ui.PANEL)
        custom_id = ui.ClockButton(self.a.id, "mark").item.custom_id
        assert custom_id is not None and len(custom_id) <= 100
        self.assertIsNotNone(ui.ClockButton.__discord_ui_compiled_template__.fullmatch(custom_id))
        undo = clock_marks.ClockMarkUndoButton(self.a.id, "0123abcd").item.custom_id
        assert undo is not None and len(undo) <= 100
        self.assertIsNotNone(
            clock_marks.ClockMarkUndoButton.__discord_ui_compiled_template__.fullmatch(undo)
        )

    async def test_a_dm_gets_the_form_and_a_player_does_not(self) -> None:
        await self.press("set", set_to=test_gametime.NOON4)
        it = self.interaction()
        await ui.ClockButton(self.a.id, "mark").callback(cast(Any, it))
        self.assertIsInstance(it.response.send_modal.await_args.args[0], clock_marks.MarkTodayForm)
        player = self.interaction(test_gametime.PLAYER)
        await ui.ClockButton(self.a.id, "mark").callback(cast(Any, player))
        player.response.send_modal.assert_not_awaited()
        self.assertIn("Only this campaign's DMs", player.response.send_message.await_args.args[0])

    async def test_the_form_marks_today_and_answers_privately_with_undo(self) -> None:
        await self.press("set", set_to=test_gametime.NOON4)
        it = self.interaction()
        await clock_marks.mark_today(cast(Any, it), self.a.id, "the 10th day of summer")
        self.assertEqual([m.time for m in await self.marks()], [SUMMER_10])
        sent = it.followup.send.await_args
        self.assertTrue(sent.kwargs["ephemeral"])
        self.assertIn("📌 Marked: today is the 10th day of summer", sent.args[0])
        undo = sent.kwargs["view"].children[0]
        self.assertEqual(undo.item.label, "Undo mark")

    async def test_words_that_are_not_a_mark_set_none_and_say_how(self) -> None:
        await self.press("set", set_to=test_gametime.NOON4)
        it = self.interaction()
        await clock_marks.mark_today(cast(Any, it), self.a.id, "the middle of summer")
        self.assertEqual(await self.marks(), [])
        self.assertEqual(self.said(it), clock_marks.NOT_READ)

    async def test_a_player_pressing_the_form_answer_sets_none(self) -> None:
        await self.press("set", set_to=test_gametime.NOON4)
        it = self.interaction(test_gametime.PLAYER)
        await clock_marks.mark_today(cast(Any, it), self.a.id, "the 10th day of summer")
        self.assertEqual(await self.marks(), [])

    async def test_undo_takes_it_back_and_a_stale_undo_says_so(self) -> None:
        await self.press("set", set_to=test_gametime.NOON4)
        change = await self.clocks.set_mark(
            test_gametime.GUILD, self.a.id, test_gametime.DM, SUMMER_10
        )
        it = self.interaction()
        await clock_marks.ClockMarkUndoButton(self.a.id, change.token).callback(cast(Any, it))
        self.assertEqual(await self.marks(), [])
        self.assertEqual(it.edit_original_response.await_args.kwargs["content"], clock_marks.UNDONE)
        again = self.interaction()
        await clock_marks.ClockMarkUndoButton(self.a.id, change.token).callback(cast(Any, again))
        self.assertEqual(self.said(again), clock_marks.STALE)

    # The re-date of the told visits after a mark (#5428)
    def memory(self, fails: bool = False) -> AsyncMock:
        mem = AsyncMock()
        if fails:
            mem.redate_named.side_effect = RuntimeError("boom")
        cast(Any, self.discord).memory = mem
        return mem

    async def test_the_form_re_dates_once_after_a_change_and_not_after_none(self) -> None:
        mem = self.memory()
        await self.press("set", set_to=test_gametime.NOON4)
        await clock_marks.mark_today(
            cast(Any, self.interaction()), self.a.id, "the middle of summer"
        )
        await clock_marks.mark_today(
            cast(Any, self.interaction(test_gametime.PLAYER)), self.a.id, "the 10th day of summer"
        )
        mem.redate_named.assert_not_awaited()
        await clock_marks.mark_today(cast(Any, self.interaction()), self.a.id, "10th of summer")
        await clock_marks.mark_today(
            cast(Any, self.interaction()), self.a.id, "the 10th day of summer"
        )
        mem.redate_named.assert_awaited_once_with(test_gametime.GUILD, self.a.id)
        await clock_marks.mark_today(
            cast(Any, self.interaction()), self.a.id, "the 10th day of summer"
        )  # (the same again changes nothing)
        mem.redate_named.assert_awaited_once()

    async def test_undo_re_dates_once_and_a_stale_or_player_undo_does_not(self) -> None:
        mem = self.memory()
        await self.press("set", set_to=test_gametime.NOON4)
        change = await self.clocks.set_mark(
            test_gametime.GUILD, self.a.id, test_gametime.DM, SUMMER_10
        )
        undo = clock_marks.ClockMarkUndoButton(self.a.id, change.token)
        await undo.callback(cast(Any, self.interaction(test_gametime.PLAYER)))
        mem.redate_named.assert_not_awaited()
        await undo.callback(cast(Any, self.interaction()))
        mem.redate_named.assert_awaited_once_with(test_gametime.GUILD, self.a.id)
        await undo.callback(cast(Any, self.interaction()))  # (stale now)
        mem.redate_named.assert_awaited_once()

    async def test_a_failed_re_date_still_gives_the_dm_the_usual_answer(self) -> None:
        self.memory(fails=True)
        await self.press("set", set_to=test_gametime.NOON4)
        it = self.interaction()
        await clock_marks.mark_today(cast(Any, it), self.a.id, "the 10th day of summer")
        self.assertIn(
            "📌 Marked: today is the 10th day of summer", it.followup.send.await_args.args[0]
        )
        self.assertEqual([m.time for m in await self.marks()], [SUMMER_10])
        change = await self.clocks.set_mark(
            test_gametime.GUILD, self.a.id, test_gametime.DM, SUMMER_12
        )
        undo = self.interaction()
        await clock_marks.ClockMarkUndoButton(self.a.id, change.token).callback(cast(Any, undo))
        self.assertEqual(
            undo.edit_original_response.await_args.kwargs["content"], clock_marks.UNDONE
        )
        self.assertEqual([m.time for m in await self.marks()], [SUMMER_10])

    async def test_a_player_cannot_press_undo(self) -> None:
        await self.press("set", set_to=test_gametime.NOON4)
        change = await self.clocks.set_mark(
            test_gametime.GUILD, self.a.id, test_gametime.DM, SUMMER_10
        )
        it = self.interaction(test_gametime.PLAYER)
        await clock_marks.ClockMarkUndoButton(self.a.id, change.token).callback(cast(Any, it))
        self.assertEqual(len(await self.marks()), 1)
