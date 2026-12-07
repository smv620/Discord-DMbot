"""A player's own "learned on" day on the website (#5413, migration 0669, the web half of #5412):
a character told a kept visit later than the table gets their own day (or none, when their moment
had no clock); one who learned it with the table keeps the table's; the DM's own view keeps the
table's day; the DM's "See as..." a character uses that character's rows and a player cannot ask
for another's. Invented names. Needs Postgres."""

from __future__ import annotations

from typing import Any

from dmbot.memory.gate import CONNECTION
from dmbot.timebot.calendar import minute_of
from dmbot.web import relationships, see_as, visit_learned
from dmbot.web.recaps import RecapError
from tests.test_recap_web import BOB
from tests.test_web_visit_when import Visits

SESSION = 1_699_000_000
TABLE = "learned on Day 10"


class OwnDay(Visits):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        # Bob plays "Bob's hero"; Rook (the Web fixture's) is another player character
        self.bobs = await self.add(
            "Bob's hero", "character", role="player_character", played_by=BOB.id
        )

    async def told(self, character: str, game_time: int | None = None) -> None:
        """The character is told the visit apart from the table, at `game_time` on their clock.
        A new player character starts out knowing what the table knows, so that row goes first."""
        async with self.db.guild(self.g) as conn:
            await conn.execute(
                "DELETE FROM memory_knowers k USING memory_perspectives p WHERE k.relation_id = %s"
                " AND p.id = k.perspective_id AND p.entity_id = %s",
                (self.visit, character),
            )
        await self.memory.learn_statement(
            self.g, self.one.id, CONNECTION, self.visit, character, source="dm",
            heard_in=(SESSION, ["1"]),
        )  # fmt: skip
        if game_time is not None:
            async with self.db.guild(self.g) as conn:
                await conn.execute(
                    "UPDATE memory_knowers k SET learned_game_time = %s FROM memory_perspectives p"
                    " WHERE k.relation_id = %s AND p.id = k.perspective_id AND p.entity_id = %s",
                    (game_time, self.visit, character),
                )

    async def own(self, who: Any = None, character: str | None = None) -> dict[str, Any]:
        page = self.drawn()
        await visit_learned.with_visit_learned(self.web, who or self.session, self.cref, page)
        await visit_learned.with_own_learned(
            self.web, who or self.session, self.cref, page, character=character
        )
        link: dict[str, Any] = page["edges"][0]["links"][0]
        return link

    async def test_a_player_told_it_later_sees_their_own_day(self) -> None:
        await self.told(self.bobs, minute_of(14, 12))
        link = await self.own(await self.bob_session())
        self.assertEqual(link["learned"], "learned on Day 14")

    async def test_a_moment_with_no_clock_shows_no_day(self) -> None:
        await self.told(self.bobs)
        link = await self.own(await self.bob_session())
        self.assertNotIn("learned", link)

    async def test_a_player_who_learned_it_with_the_table_keeps_the_tables_day(self) -> None:
        link = await self.own(await self.bob_session())
        self.assertEqual(link["learned"], TABLE)

    async def test_the_minute_never_reaches_the_page(self) -> None:
        await self.told(self.bobs, minute_of(14, 12))
        link = await self.own(await self.bob_session())
        self.assertNotIn(str(minute_of(14, 12)), str(link))

    async def test_the_graph_page_of_a_player_carries_it(self) -> None:
        await self.told(self.bobs, minute_of(14, 12))
        got = await relationships.read_web(
            self.web, await self.bob_session(), self.cref, center=self.mara, hops=1
        )
        days = [link.get("learned") for e in got["edges"] for link in e["links"]]
        self.assertIn("learned on Day 14", days)
        self.assertNotIn(TABLE, days)

    async def test_the_dms_own_view_keeps_the_tables_day(self) -> None:
        await self.told(self.bobs, minute_of(14, 12))
        got = await relationships.read_web(
            self.web, self.session, self.cref, center=self.mara, hops=1
        )
        days = [link.get("learned") for e in got["edges"] for link in e["links"]]
        self.assertIn(TABLE, days)
        self.assertNotIn("learned on Day 14", days)

    async def test_see_as_a_character_uses_their_rows(self) -> None:
        await self.told(self.bobs, minute_of(14, 12))
        link = await self.own(character=self.bobs)
        self.assertEqual(link["learned"], "learned on Day 14")
        other = await self.own(character=self.rook)  # (no row of their own: the table's day)
        self.assertEqual(other["learned"], TABLE)

    async def test_the_see_as_page_carries_it_and_the_party_keeps_the_tables_day(self) -> None:
        await self.told(self.bobs, minute_of(14, 12))
        as_hero = await see_as.read_see_as(
            self.web, self.session, self.cref, self.bobs, center=self.mara, hops=1
        )
        party = await see_as.read_see_as(
            self.web, self.session, self.cref, see_as.PARTY, center=self.mara, hops=1
        )
        for page, expected in ((as_hero, "learned on Day 14"), (party, TABLE)):
            days = [link.get("learned") for e in page["edges"] for link in e["links"]]
            self.assertIn(expected, days)

    async def test_a_player_cannot_ask_for_another_characters_rows(self) -> None:
        await self.told(self.bobs, minute_of(14, 12))
        # (the door gives a player nothing when they name a character: the table's day stays)
        link = await self.own(await self.bob_session(), character=self.bobs)
        self.assertEqual(link["learned"], TABLE)

    async def test_a_player_without_a_character_gets_the_tables_day(self) -> None:
        await self.told(self.bobs, minute_of(14, 12))
        link = await self.own(self.session, character=None)  # (the DM plays no character)
        self.assertEqual(link["learned"], TABLE)

    async def test_a_made_up_id_changes_nothing(self) -> None:
        page = {"edges": [{"links": [{"id": "a" * 32, "learned": "x"}]}]}
        await visit_learned.with_own_learned(self.web, await self.bob_session(), self.cref, page)
        self.assertEqual(page["edges"][0]["links"][0]["learned"], "x")

    async def test_see_as_is_still_dm_only(self) -> None:
        with self.assertRaises(RecapError):
            await see_as.read_see_as(self.web, await self.bob_session(), self.cref, self.bobs)

    async def test_the_door_itself_gives_a_player_nothing_for_a_named_character(self) -> None:
        bob = await self.bob_session()
        async with self.web.user(bob.user_id, session=bob.id_hash) as conn:
            await conn.execute("SELECT set_config('dmbot.guild_id', %s, true)", (str(self.g),))
            cur = await conn.execute(
                "SELECT dmbot_web_own_learned(%s, %s, %s, %s) AS r",
                (self.g, self.one.id, [self.visit], self.bobs),
            )
            self.assertIsNone((await cur.fetchone() or {}).get("r"))

    async def test_two_characters_one_told_with_the_table_keep_the_tables_day(self) -> None:
        other = await self.add(
            "Bob's second", "character", role="player_character", played_by=BOB.id
        )
        await self.told(self.bobs, minute_of(14, 12))
        await self.told(other)  # (no own time: a row with the table's)
        async with self.db.guild(self.g) as conn:
            await conn.execute(
                "UPDATE memory_knowers k SET learned_session_at = NULL, learned_game_time = NULL"
                " FROM memory_perspectives p WHERE k.relation_id = %s AND p.id = k.perspective_id"
                " AND p.entity_id = %s",
                (self.visit, other),
            )
        link = await self.own(await self.bob_session())
        self.assertEqual(link["learned"], TABLE)
