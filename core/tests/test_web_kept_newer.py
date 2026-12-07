"""The DM's "Kept from the players" line on the website (#5418, migration 0668, the web half of
#5417): the door gives a DM a mover's visits and first lines, the API runs the one pure rule and
the card's own words, a player and "See as…" never ask or get it, and a hidden visit that is older,
or none, gives no line. Invented names. Needs Postgres."""

from __future__ import annotations

from typing import Any

from dmbot.memory._changes import RELATIONS
from dmbot.timebot.calendar import minute_of
from dmbot.web import kept_newer, relationships
from tests.test_visit_order import S2, said
from tests.test_web_visit_when import S1, Visits

# (no game clock in this campaign, so the card says the words it was said with, as Discord's does)
LINE = "Kept from the players: last known in Bryn Shander (on Day 12)"


class TheLine(Visits):
    async def hide(self, session_at: int, **when: Any) -> str:
        made = await self.memory.add_relation(
            self.g, self.one.id, self.mara, "located_in", self.bryn, detail="was last seen in",
            source="dm", confidence=1.0, status="confirmed", from_session_at=session_at,
            secret=True,
        )  # fmt: skip
        found = str(made.value[0].id)
        async with self.memory._write(self.g, self.one.id, "dm") as w:
            # (the fixture's shown visit was told with words nothing places, which orders nothing)
            await w.update(RELATIONS, self.visit, {"when_words": ""})
            await w.update(RELATIONS, found, {**when, "learned_game_time": minute_of(13, 12)})
        return found

    async def shown(self, who: Any = None, *, full: bool = True) -> dict[str, Any]:
        page = self.drawn()
        await kept_newer.with_kept_newer(self.web, who or self.session, self.cref, page, full=full)
        return page

    async def test_the_dm_sees_it_under_the_visit_the_players_see(self) -> None:
        await self.hide(S2, **said(12, "on Day 12"))
        page = await self.shown()
        visit, road = page["edges"][0]["links"]
        self.assertEqual(visit["keptNewer"], LINE)
        self.assertNotIn("keptNewer", road)

    async def test_nothing_hidden_gives_no_line(self) -> None:
        page = await self.shown()
        self.assertNotIn("keptNewer", page["edges"][0]["links"][0])

    async def test_a_hidden_visit_that_is_older_gives_no_line(self) -> None:
        await self.hide(S1 - 500, **said(2, "on Day 2"))
        page = await self.shown()
        self.assertNotIn("keptNewer", page["edges"][0]["links"][0])

    async def test_a_players_view_never_asks(self) -> None:
        await self.hide(S2, **said(12, "on Day 12"))
        page = await self.shown(full=False)
        self.assertNotIn("keptNewer", page["edges"][0]["links"][0])

    async def test_the_door_gives_a_player_nothing(self) -> None:
        await self.hide(S2, **said(12, "on Day 12"))
        page = await self.shown(await self.bob_session())
        self.assertNotIn("keptNewer", page["edges"][0]["links"][0])

    async def test_no_row_or_line_number_reaches_the_page(self) -> None:
        await self.hide(S2, **said(12, "on Day 12"))
        page = await self.shown()
        self.assertEqual(sorted(page["edges"][0]["links"][0]), ["id", "keptNewer"])

    async def test_the_dms_graph_page_carries_it(self) -> None:
        await self.hide(S2, **said(12, "on Day 12"))
        mine = await relationships.read_web(
            self.web, self.session, self.cref, center=self.mara, hops=1
        )
        links = [link for e in mine["edges"] for link in e["links"]]
        self.assertTrue(any(link.get("keptNewer") == LINE for link in links))
