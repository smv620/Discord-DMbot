"""📅 Change when on the website (#5408, migration 0660, the web half of #5407): the door marks a
DM's kept visits and says what the panel offers (a player is given nothing), the one action runs
the store's own `set_visit_when`, the four choices pass through, and every refusal comes back in
the store's own words. Invented names. Needs Postgres."""

from __future__ import annotations

from typing import Any

from dmbot.memory import visit_when as vw
from dmbot.memory import web_actions as wa
from dmbot.memory._changes import RELATIONS
from dmbot.timebot.calendar import minute_of
from dmbot.web import relationships, sessions, visit_whens
from dmbot.web.recaps import RecapError
from tests.test_recap_web import BOB, NOW
from tests.test_web_api import THURSDAY
from tests.test_web_thread_state import ThreadWeb

S1 = 1_000


class Visits(ThreadWeb):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.mara = await self.add("Mara", "character")
        self.targos = await self.add("Targos", "place")
        self.bryn = await self.add("Bryn Shander", "place")
        self.learned = minute_of(10, 12)
        async with self.memory._write(self.g, self.one.id, "dm") as w:
            made, _ = await self.memory.add_relation_in(
                w, self.mara, "located_in", self.targos, confidence=1.0, status="confirmed",
                from_session_at=S1, learned_game_time=self.learned, when_words="a while back",
            )  # fmt: skip
        self.visit: str = made.id
        # (a route is no visit: the door must not mark it)
        road = await self.memory.add_relation(
            self.g, self.one.id, self.targos, "route_to", self.bryn, detail="road",
            source="dm", confidence=1.0, status="confirmed",
        )  # fmt: skip
        self.road: str = road.value[0].id

    def drawn(self) -> dict[str, Any]:
        return {"edges": [{"links": [{"id": self.visit}, {"id": self.road}]}]}

    async def marked(self, who: Any = None, *, full: bool = True) -> dict[str, Any]:
        page = self.drawn()
        await visit_whens.with_visit_whens(
            self.web, who or self.session, self.cref, page, full=full
        )
        return page

    async def bob_session(self) -> Any:
        who: Any = BOB
        found = await sessions.find(
            self.web, await sessions.sign_in(self.web, who, [THURSDAY], now=NOW, days=30), now=NOW
        )
        assert found is not None
        return found

    async def press(self, choice: str, day: str | None = None, target: str | None = None) -> Any:
        body: dict[str, Any] = {"id": target or self.visit, "choice": choice}
        if day is not None:
            body["day"] = day
        await visit_whens.queue_set(self.web, self.session, self.cref, body)
        (outcome,) = await self.bot_loop()
        return outcome

    async def stored(self) -> Any:
        return await self.memory.relation(self.g, self.one.id, self.visit)


class TheDoor(Visits):
    async def test_the_dm_sees_a_kept_visit_marked_and_nothing_else(self) -> None:
        page = await self.marked()
        visit, road = page["edges"][0]["links"]
        self.assertEqual(visit["when"], {"learned": True, "different": ""})
        self.assertNotIn("when", road)

    async def test_a_season_time_offers_a_different_summer(self) -> None:
        async with self.memory._write(self.g, self.one.id, "dm") as w:
            await w.update(RELATIONS, self.visit, {"when_in": '{"cycle":"season","time":"summer"}'})
        page = await self.marked()
        self.assertEqual(page["edges"][0]["links"][0]["when"]["different"], "A different summer")

    async def test_a_player_and_a_players_view_are_given_nothing(self) -> None:
        page = await self.marked(await self.bob_session())
        self.assertNotIn("when", page["edges"][0]["links"][0])
        page = await self.marked(full=False)
        self.assertNotIn("when", page["edges"][0]["links"][0])

    async def test_the_page_read_carries_it(self) -> None:
        got = await relationships.read_web(
            self.web, self.session, self.cref, center=self.mara, hops=1
        )
        links = [link for e in got["edges"] for link in e["links"]]
        self.assertTrue(any("when" in link for link in links))


class TheAction(Visits):
    async def test_a_day_passes_through_with_one_undo(self) -> None:
        outcome = await self.press(vw.DAY, "Day 3")
        self.assertFalse(outcome.error)
        (batch,) = outcome.batches
        got = await self.stored()
        self.assertEqual(
            (got.when_from, got.when_earliest, got.when_latest),
            ("dm", minute_of(3), minute_of(4) - 1),
        )
        self.assertTrue(batch)

    async def test_as_learned_and_not_known_pass_through(self) -> None:
        self.assertFalse((await self.press(vw.LEARNED)).error)
        got = await self.stored()
        self.assertEqual((got.when_earliest, got.when_latest), (self.learned, self.learned))
        self.assertFalse((await self.press(vw.UNKNOWN)).error)
        got = await self.stored()
        self.assertEqual((got.when_from, got.when_earliest, got.when_in), ("dm", None, ""))

    async def test_a_different_summer_passes_through(self) -> None:
        async with self.memory._write(self.g, self.one.id, "dm") as w:
            await w.update(RELATIONS, self.visit, {"when_in": '{"cycle":"season","time":"summer"}'})
        self.assertFalse((await self.press(vw.APART)).error)
        self.assertIn('"apart"', (await self.stored()).when_in)

    async def test_a_day_after_the_table_heard_is_refused_in_the_stores_words(self) -> None:
        outcome = await self.press(vw.DAY, "Day 40")
        self.assertEqual(outcome.error, "visit_when_after_10")
        self.assertEqual(wa.visit_when_words(outcome.error), vw.AFTER_LEARNED.format(day=10))

    async def test_other_refusals_are_the_stores_words(self) -> None:
        outcome = await self.press(vw.DAY, "banana split")
        self.assertEqual(wa.visit_when_words(outcome.error), vw.CANT_READ)
        outcome = await self.press(vw.APART)  # (no summer or moon in this one)
        self.assertEqual(wa.visit_when_words(outcome.error), vw.NO_NAMED_TIME)
        async with self.memory._write(self.g, self.one.id, "dm") as w:
            await w.update(RELATIONS, self.visit, {"learned_game_time": None})
        outcome = await self.press(vw.LEARNED)
        self.assertEqual(wa.visit_when_words(outcome.error), vw.NO_LEARNED_TIME)

    async def test_a_line_that_is_no_visit_or_not_there_is_gone(self) -> None:
        self.assertEqual((await self.press(vw.UNKNOWN, target=self.road)).error, wa.GONE)
        self.assertEqual((await self.press(vw.UNKNOWN, target="a" * 32)).error, wa.GONE)

    async def test_the_answer_read_says_why_and_nothing_raw(self) -> None:
        answer = await visit_whens.queue_set(
            self.web, self.session, self.cref, {"id": self.visit, "choice": "day", "day": "Day 40"}
        )
        await self.bot_loop()
        got = await relationships.read_answer(self.web, self.session, self.cref, answer)
        self.assertEqual(
            (got["error"], got["why"]), ("visit_when", vw.AFTER_LEARNED.format(day=10))
        )

    async def test_only_a_dm_queues_and_bad_bodies_are_refused(self) -> None:
        bob = await self.bob_session()
        with self.assertRaises(RecapError) as err:
            await visit_whens.queue_set(
                self.web, bob, self.cref, {"id": self.visit, "choice": "unknown"}
            )
        self.assertEqual(err.exception.code, "not_allowed")
        for body in (
            {"id": "nope", "choice": "unknown"}, {"id": self.visit, "choice": "soon"},
            {"id": self.visit, "choice": "day"}, {"id": self.visit, "choice": "day", "day": 5},
            {"id": self.visit, "choice": "learned", "day": "Day 3"}, {"choice": "unknown"}, 5,
        ):  # fmt: skip
            with self.assertRaises(RecapError) as bad:
                await visit_whens.queue_set(self.web, self.session, self.cref, body)
            self.assertEqual(bad.exception.code, "bad_action")
        with self.assertRaises(RecapError) as long:
            await visit_whens.queue_set(
                self.web, self.session, self.cref,
                {"id": self.visit, "choice": "day", "day": "x" * 61},
            )  # fmt: skip
        self.assertEqual(long.exception.code, "too_long")
        self.assertIsNone(await self.actions.claim_next(self.g))
