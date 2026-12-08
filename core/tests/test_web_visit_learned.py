"""When the table learned a visit, on the website (#5393, migration 0662, web half of #5362): the
door gives the learned time of the visits a page draws and the calendar, the API words it as
Discord's name card does, a player who may read the campaign gets the same words, and a visit with
no learned time (or a line that is no visit) gets none. Invented names. Needs Postgres."""

from __future__ import annotations

from typing import Any

from dmbot.memory import visit_when as vw
from dmbot.memory._changes import RELATIONS
from dmbot.timebot.calendar import minute_of
from dmbot.web import relationships, visit_learned
from tests.test_web_visit_when import Visits


class TheWords(Visits):
    async def shown(self, who: Any = None) -> dict[str, Any]:
        page = self.drawn()
        await visit_learned.with_visit_learned(self.web, who or self.session, self.cref, page)
        return page

    async def test_the_dm_sees_when_the_table_learned_it(self) -> None:
        page = await self.shown()
        visit, road = page["edges"][0]["links"]
        self.assertEqual(
            visit["learned"], vw.LEARNED_AFTER.format(day="Day 10").removeprefix(" · ")
        )
        self.assertNotIn("learned", road)

    async def test_a_player_who_reads_the_campaign_sees_the_same_words(self) -> None:
        page = await self.shown(await self.bob_session())
        self.assertEqual(page["edges"][0]["links"][0]["learned"], "learned on Day 10")

    async def test_a_visit_with_no_learned_time_says_nothing(self) -> None:
        async with self.memory._write(self.g, self.one.id, "dm") as w:
            await w.update(
                RELATIONS, self.visit, {"learned_game_time": None, "when_earliest": None}
            )
        page = await self.shown()
        self.assertNotIn("learned", page["edges"][0]["links"][0])

    async def test_the_minute_never_reaches_the_page(self) -> None:
        page = await self.shown()
        self.assertNotIn(str(minute_of(10, 12)), str(page))

    async def test_the_graph_page_carries_it(self) -> None:
        got = await relationships.read_web(
            self.web, self.session, self.cref, center=self.mara, hops=1
        )
        links = [link for e in got["edges"] for link in e["links"]]
        self.assertTrue(any(link.get("learned") == "learned on Day 10" for link in links))

    async def test_a_line_that_is_no_visit_or_not_confirmed_gets_none(self) -> None:
        async with self.memory._write(self.g, self.one.id, "dm") as w:
            await w.update(RELATIONS, self.visit, {"status": "proposed"})
        page = await self.shown()
        self.assertNotIn("learned", page["edges"][0]["links"][0])  # (unconfirmed)
        self.assertNotIn("learned", page["edges"][0]["links"][1])  # (a road)

    async def test_an_id_of_another_campaign_and_a_made_up_one_get_none(self) -> None:
        page = {"edges": [{"links": [{"id": "a" * 32}]}]}
        await visit_learned.with_visit_learned(self.web, self.session, self.cref, page)
        self.assertNotIn("learned", page["edges"][0]["links"][0])
