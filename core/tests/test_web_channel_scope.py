"""Who can see a campaign's channels, on the website's Settings tab (#3894; the rule is #3891): the
read door (the choice for the campaign's people, the by-hand list for a DM), the search, the two
queued choices and the bot's apply. Invented names throughout."""

from __future__ import annotations

from typing import Any, ClassVar

from dmbot.dm_screen import web_settings as ws
from dmbot.members import MemberDirectory
from dmbot.web import campaign_settings, channel_scope
from dmbot.web.recaps import RecapError
from tests.test_recap_web import BOB, NOW
from tests.test_web_api import ALICE, THURSDAY
from tests.test_web_game_masters import CARL, DANA, ELI, GameMastersBase
from tests.test_web_settings import FakeBot

HELPER = 7001  # a bot in the server


class ScopeBot(FakeBot):
    """The bot as `apply` sees it: the server's people are Dana and a bot called Helper."""

    PEOPLE: ClassVar[dict[int, ws.Member]] = {
        DANA: ws.Member("Dana", False),
        HELPER: ws.Member("Helper", True),
    }

    async def find_member(self, guild_id: int, user_id: int) -> ws.Member | None:
        return self.PEOPLE.get(user_id)


class ScopeBase(GameMastersBase):
    async def member(self, user_id: int, name: str) -> None:
        """A member of the server DMbot knows by name: the directory keeps only people who agreed
        to be recorded here and the campaigns' DMs, so that is who a search can offer."""
        await self.agreed(user_id, name)

    async def scope(self, session: Any = None) -> dict[str, Any]:
        return await channel_scope.read_scope(self.web, session or self.session, self.cref())

    async def scope_refused(self, session: Any, ref: str | None = None) -> str:
        with self.assertRaises(RecapError) as caught:
            await channel_scope.read_scope(self.web, session, ref or self.cref())
        return str(caught.exception.code)

    async def choose(self, **body: Any) -> str:
        return await campaign_settings.queue_setting(self.web, self.session, self.cref(), body)

    async def choose_refused(self, session: Any = None, **body: Any) -> str:
        with self.assertRaises(RecapError) as caught:
            await campaign_settings.queue_setting(
                self.web, session or self.session, self.cref(), body
            )
        return str(caught.exception.code)

    async def added(self, user_id: int) -> None:
        await self.campaigns.add_channel_person(THURSDAY.id, self.one.id, user_id, ALICE.id, NOW)


class TheScope(ScopeBase):
    async def test_a_dm_reads_the_choice_and_the_list_with_names(self) -> None:
        got = await self.scope()
        self.assertEqual(got, {"visibility": "people", "max": 25, "byHand": []})
        await self.member(DANA, "Dana")
        await self.added(DANA)
        got = await self.scope()
        self.assertEqual(got["byHand"], [{"userId": str(DANA), "name": "Dana"}])

    async def test_a_person_nothing_knows_by_name_is_still_listed(self) -> None:
        await self.added(ELI)
        got = await self.scope()
        self.assertEqual(got["byHand"], [{"userId": str(ELI), "name": channel_scope.NAMELESS}])

    async def test_the_choice_follows_the_campaign(self) -> None:
        await self.campaigns.set_channels_visibility(THURSDAY.id, self.one.id, "everyone")
        self.assertEqual((await self.scope())["visibility"], "everyone")

    async def test_a_person_on_the_list_sees_the_choice_but_never_the_list(self) -> None:
        await self.added(CARL.id)
        carl = await self.signed(CARL, False)
        self.assertEqual(await self.scope(carl), {"visibility": "people"})

    async def test_a_member_outside_the_campaigns_people_is_told_nothing(self) -> None:
        carl = await self.signed(CARL, False)
        self.assertEqual(await self.scope_refused(carl), "not_found")

    async def test_when_it_is_open_to_everyone_any_member_sees_the_choice_alone(self) -> None:
        await self.campaigns.set_channels_visibility(THURSDAY.id, self.one.id, "everyone")
        carl = await self.signed(CARL, False)
        self.assertEqual(await self.scope(carl), {"visibility": "everyone"})

    async def test_a_server_the_session_does_not_have_is_not_found(self) -> None:
        self.assertEqual(await self.scope_refused(self.session, "999.abc"), "not_found")

    async def test_another_campaigns_dm_is_not_found_and_gets_no_list(self) -> None:
        bob = await self.signed(BOB, False)  # DMs Two, not One
        self.assertEqual(await self.scope_refused(bob), "not_found")


class TheSearch(ScopeBase):
    async def test_members_are_found_by_name_and_those_on_the_list_are_left_out(self) -> None:
        await self.member(DANA, "Dana")
        await self.member(ELI, "Eli")
        got = await channel_scope.read_candidates(self.web, self.session, self.cref(), "")
        self.assertEqual(sorted(p["name"] for p in got["people"]), ["Dana", "Eli"])
        await self.added(DANA)
        got = await channel_scope.read_candidates(self.web, self.session, self.cref(), "an")
        self.assertEqual(got["people"], [])
        got = await channel_scope.read_candidates(self.web, self.session, self.cref(), "ELI")
        self.assertEqual(got["people"], [{"userId": str(ELI), "name": "Eli"}])

    async def test_someone_the_directory_does_not_hold_is_never_offered(self) -> None:
        # (it keeps only people who agreed to be recorded here, and DMs: nobody else's name is
        # kept, so a member who never agreed is added in Discord, where the server lists them)
        await self.member(DANA, "Dana")
        await MemberDirectory(self.db).remember(THURSDAY.id, ELI, "Eli", "eli")
        names = [p["name"] for p in (await self.candidates())["people"]]
        self.assertEqual(names, ["Dana"])

    async def candidates(self) -> dict[str, Any]:
        return await channel_scope.read_candidates(self.web, self.session, self.cref(), "")

    async def test_a_player_and_another_campaigns_dm_are_refused(self) -> None:
        await self.added(CARL.id)
        for who in (await self.signed(CARL, False), await self.signed(BOB, False)):
            with self.assertRaises(RecapError) as caught:
                await channel_scope.read_candidates(self.web, who, self.cref(), "")
            self.assertEqual(caught.exception.code, "not_allowed")

    async def test_at_most_twenty_five_and_only_ids_and_names(self) -> None:
        for i in range(30):
            await self.member(9000 + i, f"Person {i:02d}")
        got = await self.candidates()
        self.assertEqual(len(got["people"]), 25)
        self.assertEqual(set(got["people"][0]), {"userId", "name"})


class Queueing(ScopeBase):
    async def test_the_choice_is_queued_for_the_bot(self) -> None:
        answer = await self.choose(setting="channels_visibility", value="everyone")
        self.assertRegex(answer, r"^[0-9a-f]{32}$")
        (row,) = await self.rows()
        self.assertEqual(
            (row["setting"], row["value"], row["turn_on"]),
            ("channels_visibility", "everyone", None),
        )

    async def test_only_the_two_choices_discord_offers(self) -> None:
        self.assertEqual(
            await self.choose_refused(setting="channels_visibility", value="nobody"), "bad_value"
        )
        self.assertEqual(await self.rows(), [])

    async def test_a_player_and_another_campaigns_dm_cannot_change_it(self) -> None:
        await self.added(CARL.id)
        for who in (await self.signed(CARL, False), await self.signed(BOB, False)):
            self.assertEqual(
                await self.choose_refused(who, setting="channels_visibility", value="everyone"),
                "not_allowed",
            )

    async def test_an_add_and_a_removal_are_queued_with_the_id_and_which_way(self) -> None:
        await self.member(DANA, "Dana")
        await self.choose(setting="channel_person", value=str(DANA), on=True)
        await self.choose(setting="channel_person", value=str(DANA), on=False)
        rows = await self.rows()
        self.assertEqual(
            [(r["setting"], r["value"], r["turn_on"]) for r in rows],
            [("channel_person", str(DANA), True), ("channel_person", str(DANA), False)],
        )

    async def test_a_person_the_server_has_not_seen_is_not_queued(self) -> None:
        self.assertEqual(
            await self.choose_refused(setting="channel_person", value=str(ELI), on=True),
            "unknown_person",
        )
        self.assertEqual(await self.rows(), [])

    async def test_a_bad_id_or_no_yes_or_no_is_a_bad_value(self) -> None:
        for body in (
            {"setting": "channel_person", "value": "dana", "on": True},
            {"setting": "channel_person", "value": "0", "on": True},
            {"setting": "channel_person", "value": str(DANA)},
            {"setting": "channel_person", "value": str(DANA), "on": "yes"},
        ):
            self.assertEqual(await self.choose_refused(**body), "bad_value")

    async def test_an_add_at_the_limit_is_turned_away_but_a_removal_is_not(self) -> None:
        await self.member(DANA, "Dana")
        for i in range(channel_scope.MAX_BY_HAND):
            await self.added(8000 + i)
        self.assertEqual(
            await self.choose_refused(setting="channel_person", value=str(DANA), on=True),
            "too_many",
        )
        await self.choose(setting="channel_person", value="8000", on=False)

    async def test_a_player_cannot_change_the_list(self) -> None:
        await self.added(CARL.id)
        await self.member(DANA, "Dana")
        carl = await self.signed(CARL, False)
        self.assertEqual(
            await self.choose_refused(carl, setting="channel_person", value=str(DANA), on=True),
            "not_allowed",
        )


class Hardening(ScopeBase):
    async def test_an_id_beyond_the_databases_range_is_a_bad_value_not_a_crash(self) -> None:
        for big in ("9999999999999999999", "9223372036854775808"):
            self.assertEqual(
                await self.choose_refused(setting="channel_person", value=big, on=True),
                "bad_value",
            )
            self.assertEqual(await self.person_door(big, True), {"status": "bad_value"})

    async def person_door(self, uid: str, on: bool) -> Any:
        async with self.web.user(self.session.user_id, session=self.session.id_hash) as conn:
            await conn.execute("SELECT set_config('dmbot.guild_id', %s, true)", (str(THURSDAY.id),))
            cur = await conn.execute(
                "SELECT dmbot_web_channel_person_add(%s, %s, %s, %s, %s) AS r",
                (THURSDAY.id, self.one.id, uid, on, channel_scope.MAX_BY_HAND),
            )
            row = await cur.fetchone()
        assert row is not None
        return row["r"]

    async def test_a_stale_directory_row_without_consent_is_never_named_or_offered(self) -> None:
        await MemberDirectory(self.db).remember(THURSDAY.id, DANA, "Dana", "dana")
        async with self.db.guild(THURSDAY.id) as conn:  # (consent withdrawn while the bot was down)
            await conn.execute("DELETE FROM consent WHERE user_id = %s", (DANA,))
        await self.agreed(ELI, "Eli")
        async with self.db.guild(THURSDAY.id) as conn:
            await conn.execute("DELETE FROM consent WHERE user_id = %s", (ELI,))
        await self.added(ELI)
        got = await channel_scope.read_candidates(self.web, self.session, self.cref(), "")
        self.assertEqual(got["people"], [])
        self.assertEqual((await self.scope())["byHand"][0]["name"], channel_scope.NAMELESS)
        self.assertEqual(
            await self.choose_refused(setting="channel_person", value=str(ELI), on=True),
            "unknown_person",
        )

    async def test_the_generic_door_takes_the_choice_and_not_the_person_change(self) -> None:
        got = {}
        async with self.web.user(self.session.user_id, session=self.session.id_hash) as conn:
            await conn.execute("SELECT set_config('dmbot.guild_id', %s, true)", (str(THURSDAY.id),))
            for setting, value in (("channels_visibility", "people"), ("channel_person", "1")):
                cur = await conn.execute(
                    "SELECT dmbot_web_setting_add(%s, %s, %s, %s, false) AS r",
                    (THURSDAY.id, self.one.id, setting, value),
                )
                row = await cur.fetchone()
                assert row is not None
                got[setting] = row["r"]["status"]
        self.assertEqual(got, {"channels_visibility": "ok", "channel_person": "bad_setting"})

    async def test_the_queue_keeps_turn_on_for_the_person_change_only(self) -> None:
        import psycopg

        async with self.db.guild(THURSDAY.id) as conn:
            for setting, value, turn_on in (
                ("channel_person", "5", None),
                ("channels_visibility", "people", True),
            ):
                with self.assertRaises(psycopg.errors.CheckViolation):
                    async with conn.transaction():
                        await conn.execute(
                            "INSERT INTO setting_actions (guild_id, campaign_id, id, user_id,"
                            " setting, value, turn_on, created_at)"
                            " VALUES (%s, %s, %s, 1, %s, %s, %s, 1)",
                            (THURSDAY.id, self.one.id, "b" * 32, setting, value, turn_on),
                        )

    async def test_ten_waiting_changes_is_too_soon(self) -> None:
        await self.member(DANA, "Dana")
        for _ in range(10):
            await self.choose(setting="channel_person", value=str(DANA), on=True)
        self.assertEqual(
            await self.choose_refused(setting="channel_person", value=str(DANA), on=True),
            "too_soon",
        )

    async def test_the_limit_is_the_same_in_the_three_places(self) -> None:
        from dmbot.dm_screen import channel_sync_ui

        self.assertEqual(
            {channel_scope.MAX_BY_HAND, ws.MAX_BY_HAND, channel_sync_ui.MAX_BY_HAND}, {25}
        )


class TheBot(ScopeBase):
    """The bot applies each by the store's own calls, as Discord's buttons do, and says Discord's
    own words when the channels could not be changed yet."""

    def bot(self) -> ScopeBot:
        return ScopeBot(self.campaigns)

    def item(self, setting: str, value: str, on: bool | None = None) -> ws.Setting:
        return ws.Setting("a" * 32, self.one.id, ALICE.id, setting, value, turn_on=on)

    async def test_the_choice_is_saved_and_the_channels_follow(self) -> None:
        bot = self.bot()
        out = await ws.apply(bot, THURSDAY.id, self.item("channels_visibility", "everyone"))
        self.assertEqual((out.error, out.note), ("", ""))
        again = await self.campaigns.get(THURSDAY.id, self.one.id)
        assert again is not None
        self.assertEqual(again.channels_visibility, "everyone")
        self.assertEqual(bot.calls, [("channels_visibility", "everyone")])

    async def test_a_cause_the_channels_could_not_change_is_said_in_plain_words(self) -> None:
        bot = self.bot()
        bot.channels_problem = "DMbot needs **Manage Channels**."
        out = await ws.apply(bot, THURSDAY.id, self.item("channels_visibility", "everyone"))
        self.assertEqual(out.error, "")
        self.assertEqual(
            out.note, "Saved, but the channels haven't changed yet. DMbot needs Manage Channels."
        )

    async def test_a_role_that_still_sees_the_channels_is_said_in_discords_words(self) -> None:
        bot = self.bot()
        bot.channels_exposed_by_a_role = True
        for item in (
            self.item("channels_visibility", "people"),
            self.item("channel_person", str(DANA), on=True),
        ):
            out = await ws.apply(bot, THURSDAY.id, item)
            self.assertEqual(out.error, "")
            self.assertEqual(
                out.note,
                "A role in this server still lets its members see these channels. "
                "Ask a server admin to take it off the channels' permissions.",
            )

    async def test_no_role_note_when_none_sees_them_or_when_the_channels_did_not_change(
        self,
    ) -> None:
        bot = self.bot()
        out = await ws.apply(bot, THURSDAY.id, self.item("channels_visibility", "people"))
        self.assertEqual(out.note, "")
        bot.channels_exposed_by_a_role = True
        bot.channels_problem = "DMbot needs **Manage Channels**."
        out = await ws.apply(bot, THURSDAY.id, self.item("channels_visibility", "people"))
        self.assertTrue(out.note.startswith("Saved, but the channels haven't changed yet."))
        self.assertNotIn("role", out.note)

    async def test_a_choice_discord_does_not_offer_is_a_bad_value(self) -> None:
        out = await ws.apply(self.bot(), THURSDAY.id, self.item("channels_visibility", "all"))
        self.assertEqual(out.error, ws.BAD_VALUE)

    async def test_a_person_is_added_and_taken_off(self) -> None:
        bot = self.bot()
        out = await ws.apply(bot, THURSDAY.id, self.item("channel_person", str(DANA), True))
        self.assertEqual(out.error, "")
        self.assertEqual(
            await self.campaigns.channel_people_by_hand(THURSDAY.id, self.one.id), [DANA]
        )
        out = await ws.apply(bot, THURSDAY.id, self.item("channel_person", str(DANA), False))
        self.assertEqual(out.error, "")
        self.assertEqual(await self.campaigns.channel_people_by_hand(THURSDAY.id, self.one.id), [])

    async def test_a_bot_and_a_person_who_left_are_refused_in_discords_words(self) -> None:
        bot = self.bot()
        gone = await ws.apply(bot, THURSDAY.id, self.item("channel_person", str(ELI), True))
        self.assertEqual((gone.error, gone.note), (ws.REFUSED, "That person isn't in this server."))
        helper = await ws.apply(bot, THURSDAY.id, self.item("channel_person", str(HELPER), True))
        self.assertEqual(
            (helper.error, helper.note), (ws.REFUSED, "Bots can't be added. Pick a person.")
        )
        self.assertEqual(await self.campaigns.channel_people_by_hand(THURSDAY.id, self.one.id), [])

    async def test_a_full_list_refuses_one_more(self) -> None:
        for i in range(ws.MAX_BY_HAND):
            await self.added(8000 + i)
        out = await ws.apply(self.bot(), THURSDAY.id, self.item("channel_person", str(DANA), True))
        self.assertEqual(out.error, ws.REFUSED)
        self.assertIn("The list is full", out.note)

    async def test_no_yes_or_no_or_a_bad_id_is_a_bad_value(self) -> None:
        bot = self.bot()
        for value, on in (("x", True), (str(DANA), None), ("0", True)):
            out = await ws.apply(bot, THURSDAY.id, self.item("channel_person", value, on))
            self.assertEqual(out.error, ws.BAD_VALUE)
