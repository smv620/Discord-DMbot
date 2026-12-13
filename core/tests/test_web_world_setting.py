"""Where the story is set, chosen on the website (#4292): the queued `world` choice (keep DMbot's
guess, a listed world by key, or a typed name), the bot applying it with Discord's own calls and
words, and the DM-only list of worlds on the campaign page. Invented names throughout."""

from __future__ import annotations

from dmbot.dm_screen import web_settings as ws
from dmbot.memory.setting_worlds import BY_KEY, WORLDS
from dmbot.web import campaign_page
from tests.test_recap_web import BOB
from tests.test_web_api import ALICE, THURSDAY
from tests.test_web_channel_scope import ScopeBase, ScopeBot
from tests.test_web_game_masters import CARL

KEEP = "keep:" + "ab" * 16  # (a guess's own id)


class World(ScopeBase):
    async def queue_world(self, value: object) -> str:
        return await self.choose(setting="world", value=value)

    async def world_refused(self, value: object) -> str:
        return await self.choose_refused(setting="world", value=value)

    def item(self, value: str) -> ws.Setting:
        return ws.Setting("a" * 32, self.one.id, ALICE.id, "world", value)

    async def test_each_shape_is_queued_as_it_is(self) -> None:
        key = WORLDS[1].key
        for value in (KEEP, f"world:{key}", "own:Golarion"):
            await self.queue_world(value)
        self.assertEqual(
            [r["value"] for r in await self.rows()], [KEEP, f"world:{key}", "own:Golarion"]
        )

    async def test_a_typed_name_is_tidied_and_kept_to_eighty_characters(self) -> None:
        await self.queue_world("own:  Middle   Vale ")
        self.assertEqual([r["value"] for r in await self.rows()], ["own:Middle Vale"])
        await self.queue_world("own:" + "x" * 80)
        self.assertEqual(await self.world_refused("own:" + "x" * 81), "bad_value")

    async def test_anything_else_is_a_bad_value(self) -> None:
        for value in (
            "",
            "own:",
            "own:   ",
            "world:nowhere",
            "world:",
            "keep",
            "keep:xyz",
            "Faerûn",
            "KEEP",
            5,
            None,
        ):
            self.assertEqual(await self.world_refused(value), "bad_value")
        self.assertEqual(await self.rows(), [])

    async def test_a_player_and_another_campaigns_dm_cannot_change_it(self) -> None:
        await self.added(7001)
        for who in (await self.signed(CARL, False), await self.signed(BOB, False)):
            self.assertEqual(
                await self.choose_refused(who, setting="world", value=KEEP), "not_allowed"
            )

    async def test_the_door_itself_refuses_a_shape_the_page_would_not_send(self) -> None:
        async with self.web.user(self.session.user_id, session=self.session.id_hash) as conn:
            await conn.execute("SELECT set_config('dmbot.guild_id', %s, true)", (str(THURSDAY.id),))
            got = {}
            for value in (KEEP, "keep", "world:x", "own:", "own:" + "y" * 81, "other"):
                cur = await conn.execute(
                    "SELECT dmbot_web_setting_add(%s, %s, 'world', %s, false) AS r",
                    (THURSDAY.id, self.one.id, value),
                )
                row = await cur.fetchone()
                assert row is not None
                got[value] = row["r"]["status"]
        self.assertEqual(
            got,
            {
                KEEP: "ok",
                "keep": "bad_value",  # (the bare word: a guess is kept by its id)
                "world:x": "ok",  # (a key's shape only: the bot checks it against the list)
                "own:": "bad_value",
                "own:" + "y" * 81: "bad_value",
                "other": "bad_value",
            },
        )

    async def test_the_page_gives_a_dm_the_worlds_and_a_player_nothing(self) -> None:
        got = await campaign_page.read_campaign(self.web, self.session, self.cref())
        choices = got["settings"]["worldChoices"]
        self.assertEqual([c["key"] for c in choices], [w.key for w in WORLDS])
        self.assertEqual(set(choices[0]), {"key", "label", "description"})
        await self.added(CARL.id)
        carl = await self.signed(CARL, False)
        player = await campaign_page.read_campaign(self.web, carl, self.cref())
        self.assertNotIn("worldChoices", str(player))


class TheBot(ScopeBase):
    def item(self, value: str) -> ws.Setting:
        return ws.Setting("a" * 32, self.one.id, ALICE.id, "world", value)

    async def test_keep_uses_discords_call(self) -> None:
        bot = ScopeBot(self.campaigns)
        out = await ws.apply(bot, THURSDAY.id, self.item(KEEP))
        self.assertEqual((out.error, bot.calls), ("", [("keep_setting", "ab" * 16)]))

    async def test_a_listed_world_is_picked_by_the_place_discord_would_use(self) -> None:
        bot = ScopeBot(self.campaigns)
        for world in WORLDS:
            out = await ws.apply(bot, THURSDAY.id, self.item(f"world:{world.key}"))
            self.assertEqual(out.error, "")
        self.assertEqual(bot.calls, [("choose_setting", w.place) for w in WORLDS])
        self.assertEqual(BY_KEY["greyhawk"].place, "the Flanaess")

    async def test_a_typed_world_is_picked_by_its_name(self) -> None:
        bot = ScopeBot(self.campaigns)
        await ws.apply(bot, THURSDAY.id, self.item("own:Golarion"))
        self.assertEqual(bot.calls, [("choose_setting", "Golarion")])

    async def test_the_stores_words_are_said_when_it_refuses(self) -> None:
        bot = ScopeBot(self.campaigns)
        bot.world_refusal = "That guess had already changed."
        out = await ws.apply(bot, THURSDAY.id, self.item(KEEP))
        self.assertEqual((out.error, out.note), (ws.REFUSED, "That guess had already changed."))

    async def test_an_unknown_key_or_empty_name_is_a_bad_value_and_changes_nothing(self) -> None:
        bot = ScopeBot(self.campaigns)
        for value in ("world:nowhere", "own:", "keep:short", "x"):
            out = await ws.apply(bot, THURSDAY.id, self.item(value))
            self.assertEqual(out.error, ws.BAD_VALUE)
        self.assertEqual(bot.calls, [])
