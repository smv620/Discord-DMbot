"""The Maps page's doors (#4347, migration 0487): the read door that cuts by the player rule itself,
and the five queue actions the bot applies through the map store, each one Undo. Invented names.
Needs Postgres."""

from __future__ import annotations

from typing import Any

from dmbot import images
from dmbot.maps import store as map_store
from dmbot.maps.store import MapStore
from dmbot.memory import web_actions as wa
from dmbot.pictures.store import MB, PictureStore
from dmbot.web import maps as web_maps
from dmbot.web import relationships
from dmbot.web.recaps import RecapError, _scoped
from tests.test_map_pins import close_answer
from tests.test_recap_web import BOB
from tests.test_web_api import ALICE, THURSDAY
from tests.test_web_name_actions import Acting


class MapsDoor(Acting):
    """Alice is the DM of campaign One. Bob is a member of the server and the DM of its sibling
    "Two", and he uploaded a map to One: until a test makes him one of One's people (a player of a
    character, or on the by-hand list) he is not one of them, so he reads none of One's tables."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.pictures = PictureStore(self.db, clock=lambda: 1000.0)
        self.maps = MapStore(self.db, self.memory, clock=lambda: 2000.0)
        self.player = await self.signed(BOB, THURSDAY)
        self.n = 0
        # a DM's own map (usable), a player's map still waiting, one shown to the table, one hidden
        self.dm_map = await self.make_map(ALICE.id, "The Keep", dm=True)
        self.bobs = await self.make_map(BOB.id, "Bob's sketch", dm=False)
        self.shown = await self.make_map(ALICE.id, "Icewind Dale", dm=True)
        await self.maps.set_audience(self.g, self.one.id, self.shown, "table")

    async def make_map(self, user: int, title: str, *, dm: bool) -> str:
        self.n += 1
        added = await self.pictures.add(
            self.g, self.one.id, poster_id=user, session_id="", line_id=None, message_id=self.n,
            description="", consent_version=7, right_granted_at=900, sha256=f"{self.n:064x}",
            object_key=f"{self.g}/{self.one.id}/{self.n:064x}.png", preview_key="",
            size_bytes=MB, preview_bytes=0, storage_mb=10,
        )  # fmt: skip
        assert added.picture is not None
        made = await self.maps.add_map(
            self.g, self.one.id, picture_id=added.picture.id, uploader_id=user,
            uploader_is_dm=dm, right_to_use=True, kind="region", came_from="website",
            storage_mb=10, title=title,
        )  # fmt: skip
        return made.value.id

    async def make_bob_a_player(self) -> None:
        hero = await self.add("Hero", "character")
        await self.sql(
            "UPDATE memory_entities SET played_by = %s WHERE guild_id = %s AND id = %s",
            BOB.id, self.g, hero,
        )  # fmt: skip

    async def door(self, who: Any = None) -> Any:
        session = who or self.session
        async with self.web.user(session.user_id, session=session.id_hash) as conn:
            await _scoped(conn, self.g)
            cur = await conn.execute("SELECT dmbot_web_maps(%s, %s) AS r", (self.g, self.one.id))
            found = await cur.fetchone()
        return found["r"] if found else None

    async def add_action(self, action: str, text: str, who: Any = None) -> Any:
        session = who or self.session
        async with self.web.user(session.user_id, session=session.id_hash) as conn:
            await _scoped(conn, self.g)
            cur = await conn.execute(
                "SELECT dmbot_web_name_action_add(%s, %s, %s, %s, %s, %s, %s, %s) AS r",
                (self.g, self.one.id, None, action, "", "", text, False),
            )
            found = await cur.fetchone()
        return found["r"] if found else None

    async def act(self, action: str, text: str, user: int = ALICE.id) -> wa.Outcome:
        got = await self.add_action(action, text)
        self.assertEqual(got["status"], "ok", got)
        claimed = await self.actions.claim_next(self.g)
        assert claimed is not None
        outcome = await wa.apply(
            self.memory, self.g, {ALICE.id}, claimed, actions=self.actions, maps=self.maps
        )
        await self.actions.finish(
            self.g, claimed, error=outcome.error, result_batches=outcome.batches
        )
        return outcome

    async def state_of(self, map_id: str) -> Any:
        return await self.maps.get(self.g, self.one.id, map_id, map_store.Viewer(dm=True))


class TheReadDoor(MapsDoor):
    async def test_a_dm_gets_every_map_with_its_state_and_whether_it_is_shown(self) -> None:
        got = await self.door()
        self.assertTrue(got["isDm"])
        by_id = {m["id"]: m for m in got["maps"]}
        self.assertEqual(set(by_id), {self.dm_map, self.bobs, self.shown})
        self.assertEqual(
            (by_id[self.dm_map]["state"], by_id[self.dm_map]["shown"]), ("usable", False)
        )
        self.assertEqual((by_id[self.bobs]["state"], by_id[self.bobs]["shown"]), ("waiting", False))
        self.assertEqual((by_id[self.shown]["state"], by_id[self.shown]["shown"]), ("usable", True))

    async def test_a_player_gets_the_shown_usable_maps_and_their_own_and_nothing_else(self) -> None:
        await self.make_bob_a_player()
        got = await self.door(self.player)
        self.assertFalse(got["isDm"])
        by_id = {m["id"]: m for m in got["maps"]}
        # the shown one (not theirs) and their own waiting one; never the DM's hidden map
        self.assertEqual(set(by_id), {self.shown, self.bobs})
        self.assertNotIn("state", by_id[self.shown])  # (a player is not told another map's state)
        self.assertNotIn("shown", by_id[self.shown])
        self.assertEqual((by_id[self.bobs]["state"], by_id[self.bobs]["mine"]), ("waiting", True))

    async def test_a_hidden_map_never_reaches_a_player_in_any_form(self) -> None:
        await self.make_bob_a_player()
        got = await self.door(self.player)
        text = repr(got)
        self.assertNotIn(self.dm_map, text)
        self.assertNotIn("The Keep", text)

    async def ids_for_bob(self) -> set[str]:
        return {m["id"] for m in (await self.door(self.player))["maps"]}

    async def test_a_member_who_is_not_one_of_the_campaigns_people_gets_no_shown_map(self) -> None:
        # (the transcripts' rule, #3891: the table's maps reach only who may read its transcripts)
        self.assertEqual(await self.ids_for_bob(), {self.bobs})  # (their own, still listed)

    async def test_a_player_of_the_campaign_gets_the_shown_map(self) -> None:
        await self.make_bob_a_player()
        self.assertEqual(await self.ids_for_bob(), {self.shown, self.bobs})

    async def test_with_everyone_any_member_gets_it_and_their_own_is_still_listed(self) -> None:
        await self.sql(
            "UPDATE campaigns SET channels_visibility = 'everyone' WHERE guild_id = %s AND id = %s",
            self.g, self.one.id,
        )  # fmt: skip
        self.assertEqual(await self.ids_for_bob(), {self.shown, self.bobs})
        self.assertNotIn(self.dm_map, await self.ids_for_bob())  # (a hidden map: never)

    async def test_someone_a_dm_added_by_hand_gets_it(self) -> None:
        await self.sql(
            "INSERT INTO campaign_channel_people (guild_id, campaign_id, user_id, added_by,"
            " added_at) VALUES (%s, %s, %s, %s, 0)",
            self.g, self.one.id, BOB.id, ALICE.id,
        )  # fmt: skip
        self.assertEqual(await self.ids_for_bob(), {self.shown, self.bobs})

    async def test_a_map_a_dm_said_no_to_or_one_still_waiting_is_not_shown_to_others(self) -> None:
        await self.make_bob_a_player()
        other = await self.make_map(ALICE.id, "Old road", dm=False)  # (waiting, not Bob's)
        await self.maps.set_audience(self.g, self.one.id, other, "table")
        ids = {m["id"] for m in (await self.door(self.player))["maps"]}
        self.assertNotIn(other, ids)  # shown but not yet usable: still hidden
        await self.maps.answer_use(self.g, self.one.id, other, dm_id=ALICE.id, yes=False)
        ids = {m["id"] for m in (await self.door(self.player))["maps"]}
        self.assertNotIn(other, ids)  # a no: never used, so never shown

    async def test_a_stranger_to_the_server_gets_nothing(self) -> None:
        async with self.web.user(999, session="x" * 64) as conn:
            cur = await conn.execute("SELECT dmbot_web_maps(%s, %s) AS r", (self.g, self.one.id))
            found = await cur.fetchone()
        self.assertTrue(found is None or found["r"] is None)

    async def test_the_web_module_shapes_the_door(self) -> None:
        got = await web_maps.read(self.web, self.session, self.cref)
        self.assertTrue(got["canManage"])
        first = got["maps"][0]
        self.assertTrue(first["openUrl"].startswith("/pictures/"))
        self.assertEqual(first["via"], "website")
        with self.assertRaises(RecapError):
            await web_maps.read(self.web, self.session, f"999999.{self.one.id}")


class TheActions(MapsDoor):
    async def test_a_dms_yes_makes_the_map_usable_and_undo_puts_it_back(self) -> None:
        done = await self.act("maps-use", f"{self.bobs} yes")
        self.assertEqual(done.error, "")
        self.assertTrue(map_store.may_use_map(await self.state_of(self.bobs)))
        (batch,) = done.batches
        undone = await self.act("maps-undo", str(batch))
        self.assertEqual(undone.error, "")
        self.assertIsNone((await self.state_of(self.bobs)).use_ok)

    async def test_a_second_answer_changes_nothing_the_first_stands(self) -> None:
        await self.act("maps-use", f"{self.bobs} no")
        again = await self.act("maps-use", f"{self.bobs} yes")
        self.assertEqual((again.error, again.batches), ("", ()))
        self.assertIs((await self.state_of(self.bobs)).use_ok, False)

    async def test_show_and_hide_and_undo(self) -> None:
        done = await self.act("maps-show", f"{self.dm_map} shown")
        self.assertEqual((await self.state_of(self.dm_map)).audience, "table")
        await self.act("maps-show", f"{self.dm_map} hidden")
        self.assertEqual((await self.state_of(self.dm_map)).audience, "dm")
        (batch,) = done.batches
        await self.act("maps-undo", str(batch))
        self.assertEqual((await self.state_of(self.dm_map)).audience, "dm")

    async def test_remove_takes_only_the_map_and_undo_brings_it_back(self) -> None:
        done = await self.act("maps-remove", self.dm_map)
        self.assertIsNone(await self.state_of(self.dm_map))
        (batch,) = done.batches
        await self.act("maps-undo", str(batch))
        self.assertIsNotNone(await self.state_of(self.dm_map))

    async def test_a_gone_map_is_answered_gone(self) -> None:
        await self.act("maps-remove", self.dm_map)
        again = await self.act("maps-show", f"{self.dm_map} shown")
        self.assertEqual(again.error, wa.GONE)

    async def test_undo_takes_back_only_a_change_the_sender_made(self) -> None:
        done = await self.act("maps-show", f"{self.dm_map} shown")
        (batch,) = done.batches
        # a made-up number, and a real one that no Maps press of this person made
        self.assertEqual((await self.act("maps-undo", "99999")).error, wa.GONE)
        other = await self.maps.set_audience(self.g, self.one.id, self.bobs, "table")
        assert other.batch is not None
        self.assertEqual((await self.act("maps-undo", str(other.batch))).error, wa.GONE)
        self.assertEqual((await self.act("maps-undo", str(batch))).error, "")

    async def test_the_door_refuses_a_bad_shape_and_a_non_dm_cannot_queue(self) -> None:
        self.assertEqual((await self.add_action("maps-use", "nope"))["status"], "bad_text")
        self.assertEqual(
            (await self.add_action("maps-show", f"{self.dm_map} maybe"))["status"], "bad_text"
        )
        self.assertEqual((await self.add_action("maps-undo", "-1"))["status"], "bad_text")
        # (the queue door is for a campaign's DMs only today; a player's Take it back comes
        # with the upload slice)
        self.assertIsNone(await self.add_action("maps-remove", self.dm_map, who=self.player))

    async def test_the_bot_refuses_a_press_from_someone_who_is_not_a_dm(self) -> None:
        got = await self.add_action("maps-remove", self.dm_map)
        self.assertEqual(got["status"], "ok")
        claimed = await self.actions.claim_next(self.g)
        assert claimed is not None
        outcome = await wa.apply(
            self.memory, self.g, {BOB.id}, claimed, actions=self.actions, maps=self.maps
        )  # (the sender, Alice, is not in this set)
        self.assertEqual(outcome.error, wa.NOT_ALLOWED)
        self.assertIsNotNone(await self.state_of(self.dm_map))

    async def test_the_poster_takes_their_own_map_back_and_nobody_else_can(self) -> None:
        got = await self.add_action("maps-takeback", self.bobs)  # (Alice queues it: a DM)
        self.assertEqual(got["status"], "ok")
        claimed = await self.actions.claim_next(self.g)
        assert claimed is not None
        refused = await wa.apply(
            self.memory, self.g, {ALICE.id}, claimed, actions=self.actions, maps=self.maps
        )
        self.assertEqual(refused.error, wa.NOT_ALLOWED)  # (Alice did not post it)
        self.assertIsNotNone(await self.state_of(self.bobs))


class TheWorkbench(MapsDoor):
    """The DM's scale and a dragged pin through the queue (#5523, migration 0688): the door checks
    only each text's shape, the bot applies them through the map store, and each is one Undo."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await self.sql(
            "UPDATE campaign_maps SET width = 1000, height = 800 WHERE guild_id = %s AND id = %s",
            self.g, self.dm_map,
        )  # fmt: skip
        read = images.parse_close_map(close_answer())
        assert read is not None
        await self.add_place("Targos")
        await self.maps.record_positions(self.g, self.one.id, self.dm_map, read)
        pins = await self.sql_rows("SELECT id FROM map_features WHERE map_id = %s", self.dm_map)
        self.pin: str = pins[0]["id"]

    async def add_place(self, name: str) -> None:
        await self.memory.add_entity(
            self.g, self.one.id, name=name, type="place", status="confirmed", source="dm"
        )

    async def sql_rows(self, query: str, *args: Any) -> list[Any]:
        async with self.db.guild(self.g) as conn:
            cur = await conn.execute(query, args)
            return list(await cur.fetchall())

    async def test_a_scale_from_two_points_is_set_and_undone(self) -> None:
        done = await self.act("maps-scale", f"{self.dm_map} 0.2 0.5 0.7 0.5 40 miles")
        self.assertEqual(done.error, "")
        (row,) = await self.sql_rows(
            "SELECT scale_unit, scale_from FROM campaign_maps WHERE id = %s", self.dm_map
        )
        self.assertEqual((row["scale_unit"], row["scale_from"]), ("miles", "dm"))
        (batch,) = done.batches
        self.assertEqual((await self.act("maps-undo", str(batch))).error, "")
        (back,) = await self.sql_rows(
            "SELECT scale_from FROM campaign_maps WHERE id = %s", self.dm_map
        )
        self.assertEqual(back["scale_from"], "read")  # (the close read's own scale is back)

    async def test_a_pin_is_moved_and_undone(self) -> None:
        done = await self.act("maps-pin", f"{self.dm_map} {self.pin} 0.7 0.1")
        self.assertEqual(done.error, "")
        (row,) = await self.sql_rows(
            "SELECT points, source FROM map_features WHERE id = %s", self.pin
        )
        self.assertEqual((row["points"], row["source"]), ([0.7, 0.1], "dm"))
        (batch,) = done.batches
        await self.act("maps-undo", str(batch))
        (back,) = await self.sql_rows(
            "SELECT points, source FROM map_features WHERE id = %s", self.pin
        )
        self.assertEqual((back["points"], back["source"]), ([0.2, 0.5], "read"))

    async def test_each_refusal_comes_back_as_a_code_the_page_words(self) -> None:
        same = await self.act("maps-scale", f"{self.dm_map} 0.5 0.5 0.5 0.5 40 miles")
        self.assertEqual(same.error, "map_same_point")
        away = await self.act("maps-pin", f"{self.dm_map} {'0' * 32} 0.5 0.5")
        self.assertEqual(away.error, "map_no_pin")
        waiting = await self.act("maps-scale", f"{self.bobs} 0.1 0.1 0.9 0.9 5 feet")
        self.assertEqual(waiting.error, "map_not_yet")  # (no DM yes to using that map yet)
        await self.act("maps-remove", self.dm_map)
        self.assertEqual(
            (await self.act("maps-scale", f"{self.dm_map} 0.1 0.1 0.9 0.9 5 feet")).error, wa.GONE
        )

    async def test_the_door_refuses_a_bad_shape_and_a_player_cannot_queue(self) -> None:
        pin = f"{self.dm_map} {self.pin}"
        for action, text in (
            ("maps-scale", f"{self.dm_map} 0.2 0.5 0.7 0.5 40 furlongs"),
            ("maps-scale", f"{self.dm_map} 0.2 0.5 0.7 1.5 40 miles"),
            ("maps-scale", f"{self.dm_map} 0.2 0.5 0.7 0.5 -4 miles"),
            ("maps-scale", f"{self.dm_map} 0.2 0.5 0.7 40 miles"),
            ("maps-scale", f"{self.dm_map} 0.123456 0.5 0.7 0.5 40 miles"),
            ("maps-pin", f"{pin} 1.5 0.5"),
            ("maps-pin", f"{pin} 0.5"),
            ("maps-pin", f"{self.dm_map} nope 0.5 0.5"),
        ):
            self.assertEqual((await self.add_action(action, text))["status"], "bad_text", text)
        self.assertEqual(
            (await self.add_action("maps-pin", f"{pin} 1 0"))["status"], "ok"
        )  # (the edges of the picture are fine)
        self.assertIsNone(
            await self.add_action("maps-scale", f"{self.dm_map} 0 0 1 1 5 feet", who=self.player)
        )

    async def test_the_web_module_words_the_texts_exactly(self) -> None:
        sent: list[tuple[str, str]] = []

        async def record(_db: Any, _s: Any, _ref: str, *, action: str, text: str, **_k: Any) -> str:
            sent.append((action, text))
            return "a"

        from unittest.mock import patch

        with patch.object(relationships, "_queue", record):
            await web_maps.queue_scale(
                self.web, self.session, self.cref, self.dm_map,
                {"ends": [0.2, 0.5, 0.7345678, 0.5], "distance": 40, "unit": "miles"},
            )  # fmt: skip
            await web_maps.queue_pin(
                self.web, self.session, self.cref, self.dm_map, {"pin": self.pin, "at": [1, 0.25]}
            )
        self.assertEqual(
            sent,
            [
                ("maps-scale", f"{self.dm_map} 0.2 0.5 0.7346 0.5 40 miles"),
                ("maps-pin", f"{self.dm_map} {self.pin} 1 0.25"),
            ],
        )
        bad_scales: list[object] = [
            None, {}, {"ends": [0, 0, 1], "distance": 5, "unit": "feet"},
            {"ends": [0, 0, 1, 1], "distance": True, "unit": "feet"},
            {"ends": [0, 0, 1, 1], "distance": 0, "unit": "feet"},
            {"ends": [0, 0, 1, 1], "distance": 5, "unit": "yards"},
            {"ends": [0, 0, 1, 1], "distance": 10**400, "unit": "feet"},
            {"ends": [0, 0, 1, "1"], "distance": 5, "unit": "feet"},
        ]  # fmt: skip
        for body in bad_scales:
            with self.assertRaises(RecapError, msg=body):
                await web_maps.queue_scale(self.web, self.session, self.cref, self.dm_map, body)
        bad_pins: list[object] = [{"pin": "x", "at": [0, 0]}, {"pin": self.pin, "at": [0]}]
        for body in bad_pins:
            with self.assertRaises(RecapError, msg=body):
                await web_maps.queue_pin(self.web, self.session, self.cref, self.dm_map, body)

    async def road(self) -> str:
        """A kept road from Targos (pinned on the map) to another kept place."""
        targos = (await self.sql_rows("SELECT id FROM memory_entities WHERE name = 'Targos'"))[0]
        await self.add_place("Bryn Shander")
        bryn = (await self.sql_rows("SELECT id FROM memory_entities WHERE name = 'Bryn Shander'"))[
            0
        ]
        made = await self.memory.add_relation(
            self.g, self.one.id, targos["id"], "route_to", bryn["id"], source="dm",
            confidence=1.0, status="confirmed",
        )  # fmt: skip
        return made.value[0].id

    async def test_a_road_is_traced_listed_with_its_length_and_taken_off_with_undo(self) -> None:
        road = await self.road()
        listed = (await web_maps.read_features(self.web, self.session, self.cref, self.dm_map))[
            "roads"
        ]
        self.assertEqual(
            listed,
            [{"id": road, "label": "Bryn Shander to Targos", "traced": False, "current": True}],
        )
        done = await self.act("maps-trace", f"{self.dm_map} {road} 0.2 0.5 0.5 0.1 0.8 0.5")
        self.assertEqual(done.error, "")
        (row,) = await self.sql_rows(
            "SELECT points, source, relation_id FROM map_features WHERE shape = 'path'"
        )
        self.assertEqual(
            (row["points"], row["source"], row["relation_id"]),
            ([0.2, 0.5, 0.5, 0.1, 0.8, 0.5], "dm", road),
        )
        (traced,) = (await web_maps.read_features(self.web, self.session, self.cref, self.dm_map))[
            "roads"
        ]
        self.assertEqual((traced["traced"], traced["lengthWords"]), (True, "about 88 miles"))
        (batch,) = done.batches
        self.assertEqual((await self.act("maps-undo", str(batch))).error, "")
        self.assertEqual(await self.sql_rows("SELECT 1 FROM map_features WHERE shape = 'path'"), [])
        again = await self.act("maps-trace", f"{self.dm_map} {road} 0.2 0.5 0.8 0.5")
        cleared = await self.act("maps-trace-clear", f"{self.dm_map} {road}")
        self.assertEqual((again.error, cleared.error), ("", ""))
        self.assertEqual(await self.sql_rows("SELECT 1 FROM map_features WHERE shape = 'path'"), [])

    async def test_a_road_that_ended_stays_listed_with_its_trace_so_it_can_be_removed(self) -> None:
        road = await self.road()
        await self.act("maps-trace", f"{self.dm_map} {road} 0.2 0.5 0.8 0.5")
        await self.sql("UPDATE memory_relations SET to_session_at = 1 WHERE id = %s", road)
        (listed,) = (await web_maps.read_features(self.web, self.session, self.cref, self.dm_map))[
            "roads"
        ]
        self.assertEqual((listed["traced"], listed["current"]), (True, False))
        self.assertEqual((await self.act("maps-trace-clear", f"{self.dm_map} {road}")).error, "")

    async def test_each_trace_refusal_comes_back_as_a_code_the_page_words(self) -> None:
        road = await self.road()
        none = await self.act("maps-trace", f"{self.dm_map} {'0' * 32} 0.2 0.5 0.8 0.5")
        self.assertEqual(none.error, "map_no_road")
        nothing = await self.act("maps-trace-clear", f"{self.dm_map} {road}")
        self.assertEqual(nothing.error, "map_no_road")  # (nothing traced to take off)
        waiting = await self.act("maps-trace", f"{self.bobs} {road} 0.2 0.5 0.8 0.5")
        self.assertEqual(waiting.error, "map_not_yet")

    async def test_the_door_refuses_a_bad_trace_shape_and_a_player_cannot_queue_one(self) -> None:
        road = "1" * 32
        points = " ".join(["0.5 0.5"] * 61)
        for action, text in (
            ("maps-trace", f"{self.dm_map} {road} 0.5 0.5"),  # (one point)
            ("maps-trace", f"{self.dm_map} {road} {points}"),  # (61 points)
            ("maps-trace", f"{self.dm_map} {road} 0.5 0.5 0.5"),  # (half a point)
            ("maps-trace", f"{self.dm_map} {road} 0.5 1.5"),
            ("maps-trace", f"{self.dm_map} nope 0.5 0.5 0.6 0.6"),
            ("maps-trace-clear", f"{self.dm_map}"),
            ("maps-trace-clear", f"{self.dm_map} {road} 0.5"),
        ):
            self.assertEqual((await self.add_action(action, text))["status"], "bad_text", text)
        sixty = " ".join(["0.5 0.5"] * 60)
        self.assertEqual(
            (await self.add_action("maps-trace", f"{self.dm_map} {road} {sixty}"))["status"], "ok"
        )  # (the cap itself is allowed, and fits the table's text limit)
        self.assertIsNone(
            await self.add_action(
                "maps-trace", f"{self.dm_map} {road} 0.1 0.1 0.2 0.2", who=self.player
            )
        )

    async def test_the_web_module_words_a_trace_exactly(self) -> None:
        sent: list[tuple[str, str]] = []

        async def record(_db: Any, _s: Any, _ref: str, *, action: str, text: str, **_k: Any) -> str:
            sent.append((action, text))
            return "a"

        from unittest.mock import patch

        road = "2" * 32
        with patch.object(relationships, "_queue", record):
            await web_maps.queue_trace(
                self.web, self.session, self.cref, self.dm_map,
                {"road": road, "points": [[0.1, 0.2], [0.3456789, 1]]},
            )  # fmt: skip
            await web_maps.queue_trace_clear(
                self.web, self.session, self.cref, self.dm_map, {"road": road}
            )
        self.assertEqual(
            sent,
            [
                ("maps-trace", f"{self.dm_map} {road} 0.1 0.2 0.3457 1"),
                ("maps-trace-clear", f"{self.dm_map} {road}"),
            ],
        )
        for body in (
            None, {}, {"road": road}, {"road": "x", "points": [[0, 0], [1, 1]]},
            {"road": road, "points": [[0, 0]]},
            {"road": road, "points": [[0, 0]] * 61},
            {"road": road, "points": [[0, 0], [1]]},
            {"road": road, "points": [[0, 0], [1, "1"]]},
        ):  # fmt: skip
            with self.assertRaises(RecapError, msg=body):
                await web_maps.queue_trace(self.web, self.session, self.cref, self.dm_map, body)
        with self.assertRaises(RecapError):
            await web_maps.queue_trace_clear(self.web, self.session, self.cref, self.dm_map, {})

    async def test_the_roads_door_answers_only_a_dm_of_this_campaign_and_this_map(self) -> None:
        from dmbot.web.recaps import _scoped

        async def call(session: Any, campaign: str, map_id: str) -> Any:
            async with self.web.user(session.user_id, session=session.id_hash) as conn:
                await _scoped(conn, self.g)
                cur = await conn.execute(
                    "SELECT dmbot_web_map_roads(%s, %s, %s) AS r", (self.g, campaign, map_id)
                )
                found = await cur.fetchone()
                return found["r"] if found else None

        self.assertEqual((await call(self.session, self.one.id, self.dm_map))["status"], "ok")
        self.assertEqual(
            (await call(self.session, self.one.id, "0" * 32))["status"], "not_found"
        )  # (a map that is not in this campaign)
        self.assertIsNone(await call(self.session, "not-a-campaign", self.dm_map))
        self.assertIsNone(await call(self.player, self.one.id, self.dm_map))  # (not a DM)

    def test_the_cap_is_one_number_in_the_page_the_store_and_the_door(self) -> None:
        import importlib

        from dmbot.maps import store as map_store

        self.assertEqual(web_maps.TRACE_MAX, map_store.TRACE_MAX_POINTS)
        door = importlib.import_module("dmbot.migrations.0689_web_map_trace")
        self.assertIn(f"{{1,{map_store.TRACE_MAX_POINTS - 1}}}", door._QUEUE_SWAPS[2][1])

    # --- draw an area (#5535, migration 0690) ---

    async def a_place(self, name: str) -> str:
        await self.add_place(name)
        (row,) = await self.sql_rows(
            "SELECT id FROM memory_entities WHERE name = %s AND type = 'place'", name
        )
        return str(row["id"])

    async def places(self) -> Any:
        return await web_maps._places(self.web, self.session, self.g, self.one.id, self.dm_map)

    async def test_an_area_is_outlined_listed_and_taken_off_with_undo(self) -> None:
        wood = await self.a_place("Kelvin's Wood")
        (listed, more) = await self.places()
        self.assertFalse(more)
        by_name = {p["name"]: p for p in listed}
        self.assertEqual(
            by_name["Kelvin's Wood"],
            {"id": wood, "name": "Kelvin's Wood", "outlined": False, "pinned": False,
             "current": True},
        )  # fmt: skip
        self.assertTrue(by_name["Targos"]["pinned"])  # (the read put a pin on Targos)
        text = f"{self.dm_map} {wood} 0.2 0.2 0.6 0.2 0.6 0.6"
        done = await self.act("maps-area", text)
        self.assertEqual(done.error, "")
        (row,) = await self.sql_rows(
            "SELECT points, source, place_id, fact_id FROM map_features WHERE shape = 'area'"
        )
        self.assertEqual(
            (row["points"], row["source"], row["place_id"], row["fact_id"]),
            ([0.2, 0.2, 0.6, 0.2, 0.6, 0.6], "dm", wood, None),
        )
        (listed, _) = await self.places()
        self.assertEqual(listed[0]["id"], wood)  # (outlined first)
        self.assertEqual(listed[0]["points"], [0.2, 0.2, 0.6, 0.2, 0.6, 0.6])
        (batch,) = done.batches
        self.assertEqual((await self.act("maps-undo", str(batch))).error, "")
        self.assertEqual(await self.sql_rows("SELECT 1 FROM map_features WHERE shape = 'area'"), [])
        await self.act("maps-area", text)
        cleared = await self.act("maps-area-clear", f"{self.dm_map} {wood}")
        self.assertEqual(cleared.error, "")
        self.assertEqual(await self.sql_rows("SELECT 1 FROM map_features WHERE shape = 'area'"), [])

    async def test_the_place_list_is_cut_at_200_with_a_flag_and_keeps_outlined_ones(self) -> None:
        for n in range(205):
            await self.add_place(f"Hill {n:03d}")
        late = await self.a_place("Zzz Wood")  # (last by name: would fall off the cut)
        await self.act("maps-area", f"{self.dm_map} {late} 0.2 0.2 0.6 0.2 0.6 0.6")
        (listed, more) = await self.places()
        self.assertEqual((len(listed), more), (200, True))
        self.assertEqual(listed[0]["id"], late)  # (outlined first, so never cut)
        self.assertEqual(listed[1]["name"], "Targos")  # (pinned on this map next)

    async def test_a_place_that_stopped_being_an_area_stays_listed_with_its_outline(self) -> None:
        lake = await self.a_place("Lac Dinneshere")
        await self.act("maps-area", f"{self.dm_map} {lake} 0.2 0.2 0.6 0.2 0.6 0.6")
        await self.memory.set_place_form(self.g, self.one.id, lake, "water", source="dm")
        (listed, _) = await self.places()
        got = next(p for p in listed if p["id"] == lake)
        self.assertEqual((got["outlined"], got["current"]), (True, False))
        self.assertEqual((await self.act("maps-area-clear", f"{self.dm_map} {lake}")).error, "")

    async def test_each_area_refusal_comes_back_as_a_code_the_page_words(self) -> None:
        wood = await self.a_place("Kelvin's Wood")
        none = await self.act("maps-area", f"{self.dm_map} {'0' * 32} 0.2 0.2 0.6 0.2 0.6 0.6")
        self.assertEqual(none.error, "map_no_area")
        nothing = await self.act("maps-area-clear", f"{self.dm_map} {wood}")
        self.assertEqual(nothing.error, "map_no_area")
        waiting = await self.act("maps-area", f"{self.bobs} {wood} 0.2 0.2 0.6 0.2 0.6 0.6")
        self.assertEqual(waiting.error, "map_not_yet")

    async def test_the_door_refuses_a_bad_area_shape_and_a_player_cannot_queue_one(self) -> None:
        place = "1" * 32
        points = " ".join(["0.5 0.5"] * 61)
        for action, text in (
            ("maps-area", f"{self.dm_map} {place} 0.5 0.5 0.6 0.6"),  # (two points)
            ("maps-area", f"{self.dm_map} {place} {points}"),  # (61 points)
            ("maps-area", f"{self.dm_map} {place} 0.5 0.5 0.6 0.6 0.7"),  # (half a point)
            ("maps-area", f"{self.dm_map} {place} 0.5 0.5 0.6 0.6 0.7 1.5"),
            ("maps-area", f"{self.dm_map} nope 0.5 0.5 0.6 0.6 0.7 0.7"),
            ("maps-area-clear", f"{self.dm_map}"),
            ("maps-area-clear", f"{self.dm_map} {place} 0.5"),
        ):
            self.assertEqual((await self.add_action(action, text))["status"], "bad_text", text)
        three = " ".join(["0.5 0.5"] * 3)
        sixty = " ".join(["0.5 0.5"] * 60)
        for text in (three, sixty):  # (both ends of the range are allowed)
            self.assertEqual(
                (await self.add_action("maps-area", f"{self.dm_map} {place} {text}"))["status"],
                "ok",
            )
        self.assertIsNone(
            await self.add_action("maps-area", f"{self.dm_map} {place} {three}", who=self.player)
        )

    async def test_the_web_module_words_an_area_exactly(self) -> None:
        sent: list[tuple[str, str]] = []

        async def record(_db: Any, _s: Any, _ref: str, *, action: str, text: str, **_k: Any) -> str:
            sent.append((action, text))
            return "a"

        from unittest.mock import patch

        place = "2" * 32
        with patch.object(relationships, "_queue", record):
            await web_maps.queue_area(
                self.web, self.session, self.cref, self.dm_map,
                {"place": place, "points": [[0.1, 0.2], [0.3456789, 1], [0, 0]]},
            )  # fmt: skip
            await web_maps.queue_area_clear(
                self.web, self.session, self.cref, self.dm_map, {"place": place}
            )
        self.assertEqual(
            sent,
            [
                ("maps-area", f"{self.dm_map} {place} 0.1 0.2 0.3457 1 0 0"),
                ("maps-area-clear", f"{self.dm_map} {place}"),
            ],
        )
        for body in (
            None, {}, {"place": place}, {"place": "x", "points": [[0, 0], [1, 1], [0, 1]]},
            {"place": place, "points": [[0, 0], [1, 1]]},
            {"place": place, "points": [[0, 0]] * 61},
            {"place": place, "points": [[0, 0], [1, 1], [1]]},
        ):  # fmt: skip
            with self.assertRaises(RecapError, msg=body):
                await web_maps.queue_area(self.web, self.session, self.cref, self.dm_map, body)
        with self.assertRaises(RecapError):
            await web_maps.queue_area_clear(self.web, self.session, self.cref, self.dm_map, {})

    async def test_the_places_door_answers_only_a_dm_of_this_campaign_and_this_map(self) -> None:
        from dmbot.web.recaps import _scoped

        async def call(session: Any, campaign: str, map_id: str) -> Any:
            async with self.web.user(session.user_id, session=session.id_hash) as conn:
                await _scoped(conn, self.g)
                cur = await conn.execute(
                    "SELECT dmbot_web_map_places(%s, %s, %s) AS r", (self.g, campaign, map_id)
                )
                found = await cur.fetchone()
                return found["r"] if found else None

        self.assertEqual((await call(self.session, self.one.id, self.dm_map))["status"], "ok")
        self.assertEqual((await call(self.session, self.one.id, "0" * 32))["status"], "not_found")
        self.assertIsNone(await call(self.session, "not-a-campaign", self.dm_map))
        self.assertIsNone(await call(self.player, self.one.id, self.dm_map))  # (not a DM)

    def test_the_area_cap_is_one_number_in_the_page_the_store_and_the_door(self) -> None:
        import importlib

        from dmbot.maps import store as map_store

        self.assertEqual(web_maps.AREA_MAX, map_store.AREA_MAX_POINTS)
        door = importlib.import_module("dmbot.migrations.0690_web_map_area")
        self.assertIn(f"{{2,{map_store.AREA_MAX_POINTS - 1}}}", door._QUEUE_SWAPS[2][1])

    async def test_the_places_door_never_lists_another_campaigns_place_and_pins_are_exact(
        self,
    ) -> None:
        await self.memory.add_entity(
            self.g, self.two.id, name="Dougan's Wood", type="place", source="dm"
        )
        hill = await self.a_place("Targos Hill")
        wood = await self.a_place("Kelvin's Wood")
        for place, status in ((hill, "confirmed"), (wood, "rejected")):
            await self.sql(
                "INSERT INTO map_features (guild_id, campaign_id, id, map_id, shape, points,"
                " place_id, label, status, source, created_at) VALUES (%s, %s, md5(random()::text),"
                " %s, 'pin', %s, %s, '', %s, 'dm', 1)",
                self.g, self.one.id, self.dm_map, [0.5, 0.5], place, status,
            )  # fmt: skip
        (listed, _) = await self.places()
        pinned = {p["name"]: p["pinned"] for p in listed}
        self.assertNotIn("Dougan's Wood", pinned)
        self.assertTrue(pinned["Targos Hill"])
        self.assertFalse(pinned["Kelvin's Wood"])  # (a rejected pin does not count)
