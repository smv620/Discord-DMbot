"""The website's 📅 Calendar card (#5464): a DM or a player of the campaign reads the campaign's
calendar as plain lines worded by core (the same words as Discord's card); a stranger gets nothing,
and a split party's time never leaves the database. Real Postgres; invented names."""

from __future__ import annotations

from typing import Any

from psycopg.types.json import Jsonb

from dmbot.timebot import calendar as cal
from dmbot.timebot import layout as lay
from dmbot.web import calendar_card
from dmbot.web.discord import DiscordUser
from dmbot.web.recaps import RecapError, _scoped
from tests.test_web_all_names import MEMBER
from tests.test_web_relationships import Web

STRANGER = DiscordUser(id=4040, name="Passerby", email="passerby@example.com")
SEASONS = lay.four_seasons(90)


class OnTheCard(Web):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.cref = f"{self.g}.{self.one.id}"

    async def put_clock(self, minute: int = 0) -> None:
        async with self.db.guild(self.g) as conn:
            await conn.execute(
                "INSERT INTO game_clocks (guild_id, campaign_id, minute, last_long_rest,"
                " updated_at) VALUES (%s, %s, %s, 0, 1)",
                (self.g, self.one.id, minute),
            )

    async def sql(self, query: str, *args: Any) -> None:
        async with self.db.guild(self.g) as conn:
            await conn.execute(query, args)

    async def door(self, who: Any) -> Any:
        async with self.web.user(who.user_id, session=who.id_hash) as conn:
            await _scoped(conn, self.g)
            cur = await conn.execute(
                "SELECT dmbot_web_calendar_card(%s, %s) AS r", (self.g, self.one.id)
            )
            return (await cur.fetchone() or {}).get("r")

    async def test_a_campaign_with_no_clock_says_it_counts_days(self) -> None:
        got = await calendar_card.read(self.web, self.session, self.cref)
        self.assertEqual(len(got["lines"]), 1)
        self.assertIn("counts days", got["lines"][0])

    async def test_a_dm_and_a_player_read_the_same_card(self) -> None:
        await self.put_clock(10 * 1440)
        await self.sql(
            "UPDATE game_clocks SET calendar_kind = 'harptos', calendar_year = 1492,"
            " calendar_ordinal = 100 WHERE guild_id = %s",
            self.g,
        )
        dm = await calendar_card.read(self.web, self.session, self.cref)
        player = await calendar_card.read(self.web, self.player, self.cref)
        self.assertEqual(dm, player)
        text = "\n".join(dm["lines"])
        self.assertIn("Harptos", text)
        self.assertIn("◀ today", text)  # (the website bolds lines holding this marker)

    async def test_a_calendar_of_its_own_lists_its_parts(self) -> None:
        await self.put_clock(0)
        mine = cal.Calendar(
            cal.CUSTOM, layout=SEASONS, layout_start=SEASONS.start_on(1201, "Summer", 2)
        )
        await self.sql(
            "UPDATE game_clocks SET calendar_kind = 'custom', calendar_year = 1201,"
            " calendar_ordinal = 91, calendar_def = %s WHERE guild_id = %s",
            Jsonb(cal.def_of(mine)),
            self.g,
        )
        got = await calendar_card.read(self.web, self.session, self.cref)
        text = "\n".join(got["lines"])
        for season in ("Spring", "Summer", "Autumn", "Winter"):
            self.assertIn(season, text)

    async def test_a_split_party_keeps_its_time_out_of_the_door_and_the_card(self) -> None:
        await self.put_clock(10 * 1440)
        await self.sql(
            "UPDATE game_clocks SET calendar_kind = 'harptos', calendar_year = 1492,"
            " calendar_ordinal = 100 WHERE guild_id = %s",
            self.g,
        )
        await self.sql(
            "INSERT INTO game_clock_groups (guild_id, campaign_id, position, name, minute,"
            " last_long_rest) VALUES (%s, %s, 1, 'North', 99999, 0)",
            self.g,
            self.one.id,
        )
        raw = await self.door(self.player)
        self.assertTrue(raw["split"])
        self.assertNotIn("minute", raw)
        got = await calendar_card.read(self.web, self.player, self.cref)
        self.assertNotIn("◀ today", "\n".join(got["lines"]))
        self.assertIn("hidden", "\n".join(got["lines"]))

    async def test_a_stranger_or_another_server_gets_nothing(self) -> None:
        await self.put_clock()
        async with self.web.user(self.session.user_id, session=self.session.id_hash) as conn:
            await _scoped(conn, self.g)
            cur = await conn.execute(
                "SELECT dmbot_web_calendar_card(%s, %s) AS r", (self.g + 1, self.one.id)
            )
            other = await cur.fetchone()
        self.assertIsNone(other and other["r"])
        stranger = await self.signed(STRANGER, MEMBER)
        self.assertIsNone(await self.door(stranger))
        with self.assertRaises(RecapError) as caught:
            await calendar_card.read(self.web, stranger, self.cref)
        self.assertEqual(caught.exception.code, "not_found")
