"""The DM's marks on the website (#5419, migration 0664, the web half of #5416): the marks read
back worded through the DM-only clock door, setting one runs the store's own `set_mark` with the
same strict reading as Discord's form, clearing takes a cycle's mark away, refusals come back in
core's own sentences, and a player queues and reads nothing. Invented names. Needs Postgres."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

from dmbot.memory import mark_redate
from dmbot.memory import web_actions as wa
from dmbot.memory import web_clock_marks as wcm
from dmbot.timebot.store import NO_MARK_CLOCK, ClockStore
from dmbot.web import clock_marks, relationships, sessions
from dmbot.web.recaps import RecapError
from tests.test_recap_web import BOB, NOW
from tests.test_web_api import ALICE, THURSDAY
from tests.test_web_thread_state import ThreadWeb


class Marks(ThreadWeb):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.clocks = ClockStore(self.db)
        self.redater = AsyncMock()  # (stands in for the memory's `redate_named`, #5428)

    async def put_clock(self, day: int = 5) -> None:
        await self.sql(
            "INSERT INTO game_clocks (guild_id, campaign_id, minute, last_long_rest, updated_at)"
            " VALUES (%s, %s, %s, 0, 1)",
            self.g, self.one.id, (day - 1) * 1440,
        )  # fmt: skip

    async def loop(self) -> list[wa.Outcome]:
        done = []

        async def run(cid: str, user: int, action: str, text: str) -> str:
            return await wcm.apply(
                self.clocks,
                self.g,
                cid,
                user,
                action,
                text,
                redate=lambda: mark_redate.after_mark(self.redater, self.g, cid),
            )

        while (action := await self.actions.claim_next(self.g)) is not None:
            outcome = await wa.apply(
                self.memory, self.g, {ALICE.id}, action, actions=self.actions, clock_marks=run
            )
            await self.actions.finish(self.g, action, error=outcome.error)
            done.append(outcome)
        return done

    async def mark(self, words: str) -> wa.Outcome:
        await clock_marks.queue_set(self.web, self.session, self.cref, {"words": words})
        (outcome,) = await self.loop()
        return outcome

    async def clear(self, cycle: str) -> wa.Outcome:
        await clock_marks.queue_clear(self.web, self.session, self.cref, {"cycle": cycle})
        (outcome,) = await self.loop()
        return outcome

    async def read(self, who: Any = None) -> list[dict[str, str]]:
        got = await clock_marks.read(self.web, who or self.session, self.cref)
        marks: list[dict[str, str]] = got["marks"]
        return marks

    async def bob_session(self) -> Any:
        who: Any = BOB
        found = await sessions.find(
            self.web, await sessions.sign_in(self.web, who, [THURSDAY], now=NOW, days=30), now=NOW
        )
        assert found is not None
        return found


class Reading(Marks):
    async def test_no_marks_and_no_clock_read_as_none(self) -> None:
        self.assertEqual(await self.read(), [])
        await self.put_clock()
        self.assertEqual(await self.read(), [])

    async def test_the_marks_come_back_worded_season_first(self) -> None:
        await self.put_clock()
        await self.mark("tonight is the full moon")
        await self.mark("the 10th day of summer")
        self.assertEqual(
            await self.read(),
            [
                {"cycle": "season", "words": "the 10th day of summer"},
                {"cycle": "moon", "words": "the full moon"},
            ],
        )

    async def test_a_player_reads_none(self) -> None:
        await self.put_clock()
        await self.mark("the 10th day of summer")
        self.assertEqual(await self.read(await self.bob_session()), [])

    async def test_a_stored_value_that_no_longer_reads_is_none(self) -> None:
        await self.put_clock()
        await self.sql("UPDATE game_clocks SET marks = %s WHERE guild_id = %s", "garbage", self.g)
        self.assertEqual(await self.read(), [])


class Acting(Marks):
    async def test_the_words_set_the_clocks_own_day(self) -> None:
        await self.put_clock(day=5)
        self.assertFalse((await self.mark("the 10th day of summer")).error)
        (stored,) = await self.clocks.marks(self.g, self.one.id)
        self.assertEqual(stored.game_day, 5)
        self.assertEqual(stored.time.day, 10)

    async def test_a_new_mark_for_the_same_season_replaces_it(self) -> None:
        await self.put_clock()
        await self.mark("the 10th day of summer")
        await self.mark("the 12th day of summer")
        self.assertEqual(
            await self.read(), [{"cycle": "season", "words": "the 12th day of summer"}]
        )

    async def test_clearing_takes_one_cycles_mark_away(self) -> None:
        await self.put_clock()
        await self.mark("the 10th day of summer")
        await self.mark("tonight is the full moon")
        self.assertFalse((await self.clear("season")).error)
        self.assertEqual(await self.read(), [{"cycle": "moon", "words": "the full moon"}])
        self.assertFalse((await self.clear("season")).error)  # (nothing there: still done)

    async def test_words_that_are_not_a_mark_come_back_in_cores_sentence(self) -> None:
        await self.put_clock()
        answer = await clock_marks.queue_set(
            self.web, self.session, self.cref, {"words": "the middle of summer"}
        )
        await self.loop()
        got = await relationships.read_answer(self.web, self.session, self.cref, answer)
        self.assertEqual((got["error"], got["why"]), ("clock_mark", wcm.WORDS[wcm.CANT_READ]))
        self.assertEqual(await self.clocks.marks(self.g, self.one.id), [])

    async def test_no_clock_is_said_in_cores_sentence(self) -> None:
        answer = await clock_marks.queue_set(
            self.web, self.session, self.cref, {"words": "the 10th day of summer"}
        )
        await self.loop()
        got = await relationships.read_answer(self.web, self.session, self.cref, answer)
        self.assertEqual((got["error"], got["why"]), ("clock_mark", NO_MARK_CLOCK))

    async def test_a_player_is_refused_before_anything_is_queued(self) -> None:
        bob = await self.bob_session()
        for call, body in (
            (clock_marks.queue_set, {"words": "the 10th day of summer"}),
            (clock_marks.queue_clear, {"cycle": "season"}),
        ):
            with self.assertRaises(RecapError) as err:
                await call(self.web, bob, self.cref, body)
            self.assertEqual(err.exception.code, "not_allowed")
        self.assertIsNone(await self.actions.claim_next(self.g))

    async def test_the_store_checks_the_sender_again(self) -> None:
        await self.put_clock()
        for action, text in ((wcm.SET, "the 10th day of summer"), (wcm.CLEAR, "season")):
            self.assertEqual(
                await wcm.apply(self.clocks, self.g, self.one.id, 99, action, text),
                wcm.NOT_ALLOWED,
            )
        self.assertEqual(await self.clocks.marks(self.g, self.one.id), [])

    async def test_bad_bodies_are_refused(self) -> None:
        bad_sets: list[object] = [{}, {"words": 5}, {"words": "  "}, 5, None]
        for body in bad_sets:
            with self.assertRaises(RecapError) as bad:
                await clock_marks.queue_set(self.web, self.session, self.cref, body)
            self.assertEqual(bad.exception.code, "bad_action")
        with self.assertRaises(RecapError) as long:
            await clock_marks.queue_set(self.web, self.session, self.cref, {"words": "x" * 61})
        self.assertEqual(long.exception.code, "too_long")
        bad_clears: list[object] = [{}, {"cycle": "year"}, {"cycle": 1}, "season"]
        for body in bad_clears:
            with self.assertRaises(RecapError) as bad:
                await clock_marks.queue_clear(self.web, self.session, self.cref, body)
            self.assertEqual(bad.exception.code, "bad_action")
        self.assertIsNone(await self.actions.claim_next(self.g))

    async def test_an_action_the_bot_cannot_run_fails_politely(self) -> None:
        await clock_marks.queue_set(
            self.web, self.session, self.cref, {"words": "the 10th day of summer"}
        )
        action = await self.actions.claim_next(self.g)
        assert action is not None
        outcome = await wa.apply(self.memory, self.g, {ALICE.id}, action, actions=self.actions)
        self.assertEqual(outcome.error, wa.FAILED)

    async def test_the_words_match_discords(self) -> None:
        from dmbot.dm_screen import clock_marks as discord_marks

        for example in ("the 10th day of summer", "the first day of winter"):
            self.assertIn(example, wcm.WORDS[wcm.CANT_READ])
            self.assertIn(example, discord_marks.NOT_READ)


class ReDating(Marks):
    """The told visits are worked out again after a website mark that did something (#5428)."""

    async def test_a_set_and_a_clear_that_changed_re_date_once_each(self) -> None:
        await self.put_clock()
        await self.mark("the 10th day of summer")
        self.redater.redate_named.assert_awaited_once_with(self.g, self.one.id)
        await self.clear("season")
        self.assertEqual(self.redater.redate_named.await_count, 2)

    async def test_nothing_changed_or_refused_does_not_re_date(self) -> None:
        await self.put_clock()
        await self.mark("the 10th day of summer")
        self.redater.redate_named.reset_mock()
        await self.mark("the 10th day of summer")  # (the same again)
        await self.clear("moon")  # (nothing to clear)
        self.assertEqual((await self.mark("the middle of summer")).error, wcm.CANT_READ)
        self.redater.redate_named.assert_not_awaited()

    async def test_a_failed_re_date_still_gives_the_usual_answer(self) -> None:
        await self.put_clock()
        self.redater.redate_named.side_effect = RuntimeError("boom")
        self.assertEqual((await self.mark("the 10th day of summer")).error, "")
        self.assertEqual(len(await self.read()), 1)
