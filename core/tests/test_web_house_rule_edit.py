"""The house rule editor on the website (#3775): the DM-only doors, the shapes and limits the door
checks, isolation, nothing of the words in what comes back about a queued change, the stale-change
sweep and the routes behind their switch. Invented names and rules."""

from __future__ import annotations

import importlib
from typing import Any

import httpx

from dmbot.rules.house import NUMBER_MAX, RULE_MAX
from dmbot.web import house_rule_edit, sessions
from dmbot.web.app import create_app
from dmbot.web.payments import FakeProvider
from dmbot.web.recaps import RecapError
from tests.test_recap_web import BOB, NOW
from tests.test_web_api import ALICE, THURSDAY, FakeDiscord, settings
from tests.test_web_report import GUILD, Reading

RULE = "A natural 20 on a death save brings the character back with 2 hit points."
INSTEAD = "Regaining 1 hit point on a natural 20"


class TheDoors(Reading):
    async def put(self, action: str, who: Any = None, **fields: Any) -> dict[str, Any]:
        body = {"action": action, **fields}
        return await house_rule_edit.add(self.web, who or self.session, self.cref, body)

    async def turned_away(self, action: str, who: Any = None, **fields: Any) -> str:
        with self.assertRaises(RecapError) as err:
            await self.put(action, who, **fields)
        return err.exception.code

    async def rows(self) -> list[Any]:
        async with self.db.guild(GUILD) as conn:
            cur = await conn.execute(
                "SELECT action, number, version, rule, instead, state, stage, error, user_id"
                " FROM web_house_rule_actions ORDER BY seq"
            )
            return list(await cur.fetchall())

    async def test_the_limits_match_the_stores(self) -> None:
        migration = importlib.import_module("dmbot.migrations.0677_web_house_rule_actions")
        self.assertEqual(migration.RULE_CHARS, RULE_MAX)
        self.assertEqual(house_rule_edit.RULE_CHARS, RULE_MAX)
        self.assertEqual(house_rule_edit.NUMBER_MAX, NUMBER_MAX)

    async def test_a_change_is_queued_for_the_bot_and_polled_without_its_words(self) -> None:
        got = await self.put("add", rule=RULE, instead=INSTEAD)
        [row] = await self.rows()
        self.assertEqual(
            (row["action"], row["rule"], row["instead"], row["state"], row["stage"]),
            ("add", RULE, INSTEAD, "waiting", "waiting"),
        )
        self.assertEqual(row["user_id"], ALICE.id)
        seen = await house_rule_edit.action(self.web, self.session, self.cref, got["id"])
        self.assertEqual(
            (seen["state"], seen["stage"], seen["action"], seen["result"]),
            ("running", "waiting", "add", {}),
        )
        self.assertIn("startedAt", seen)
        self.assertNotIn("death save", repr(seen))

    async def test_edit_and_remove_say_which_rule_the_page_showed(self) -> None:
        await self.put("edit", number=4, version=2, rule=RULE)
        await self.put("remove", number=4, version=2)
        edit, remove = await self.rows()
        self.assertEqual((edit["number"], edit["version"], edit["instead"]), (4, 2, ""))
        self.assertEqual((remove["number"], remove["version"], remove["rule"]), (4, 2, ""))

    async def test_each_action_has_its_shape(self) -> None:
        for fields, word in (
            ({"action": "explode"}, "bad_action"),
            ({"action": "add", "rule": "   "}, "empty"),
            ({"action": "add", "rule": "x" * (RULE_MAX + 1)}, "too_long"),
            ({"action": "add", "rule": RULE, "instead": "x" * (RULE_MAX + 1)}, "too_long"),
            ({"action": "add", "rule": RULE, "number": 3, "version": 1}, "bad_arg"),
            ({"action": "edit", "rule": RULE}, "bad_arg"),  # no rule number or version
            ({"action": "edit", "rule": RULE, "number": 3, "version": 0}, "bad_arg"),
            ({"action": "edit", "rule": "", "number": 3, "version": 1}, "empty"),
            ({"action": "remove", "number": 3, "version": 1, "rule": RULE}, "bad_arg"),
            ({"action": "remove"}, "bad_arg"),
            ({"action": "remove", "number": -1, "version": 1}, "bad_arg"),
            ({"action": "remove", "number": True, "version": 1}, "bad_arg"),
            (
                {"action": "remove", "number": house_rule_edit.NUMBER_MAX + 1, "version": 1},
                "bad_arg",
            ),
            ({"action": "add", "rule": ["not", "text"]}, "bad_arg"),
            ({"action": "add", "rule": "a\x00b"}, "bad_arg"),
            ({"action": "add", "rule": "a\ud800b"}, "bad_arg"),
        ):
            with self.subTest(fields=repr(fields)[:60]):
                with self.assertRaises(RecapError) as err:
                    await house_rule_edit.add(self.web, self.session, self.cref, fields)
                self.assertEqual(err.exception.code, word)
        with self.assertRaises(RecapError) as err:
            await house_rule_edit.add(self.web, self.session, self.cref, ["not", "an", "object"])
        self.assertEqual(err.exception.code, "bad_arg")
        self.assertEqual(await self.rows(), [])

    async def test_white_space_is_made_one_line_before_it_is_counted(self) -> None:
        got = await self.put("add", rule=f"  {RULE}\n\n  {RULE[:20]} \t")
        self.assertEqual(len(got["id"]), 32)
        [row] = await self.rows()
        self.assertNotIn("\n", row["rule"])
        self.assertEqual(row["rule"], f"{RULE} {RULE[:20]}")
        # the longest rule the store keeps is taken, with room for the spaces typed around it
        self.assertEqual(len((await self.put("add", rule="x " * 250 + "\n"))["id"]), 32)

    async def test_the_door_itself_refuses_a_shape_a_caller_got_past_the_page(self) -> None:
        async with self.web.user(ALICE.id, session=self.session.id_hash) as conn:
            await conn.execute("SELECT set_config('dmbot.guild_id', %s, true)", (str(GUILD),))
            cur = await conn.execute(
                "SELECT dmbot_web_house_rule_action_add(%s, %s, 'add', 0, 0, %s, '') AS r",
                (GUILD, self.one.id, "x" * (RULE_MAX + 1)),
            )
            got = (await cur.fetchone() or {})["r"]
        self.assertEqual(got, {"status": "bad_arg"})

    async def test_the_same_press_twice_is_one_choice(self) -> None:
        first = await self.put("remove", number=2, version=1)
        again = await self.put("remove", number=2, version=1)
        other = await self.put("remove", number=2, version=2)
        self.assertEqual(first["id"], again["id"])
        self.assertNotEqual(first["id"], other["id"])
        self.assertEqual(len(await self.rows()), 2)

    async def test_ten_open_at_once_is_the_most(self) -> None:
        for n in range(1, 11):
            await self.put("remove", number=n, version=1)
        self.assertEqual(await self.turned_away("remove", number=11, version=1), "too_soon")

    async def test_a_finished_change_loses_any_words_it_still_held(self) -> None:
        got = await self.put("add", rule=RULE, instead=INSTEAD)
        await self.sql("UPDATE web_house_rule_actions SET state = 'done', stage = 'done'")
        await house_rule_edit.action(self.web, self.session, self.cref, got["id"])
        [row] = await self.rows()
        self.assertEqual((row["rule"], row["instead"]), ("", ""))

    async def test_a_taken_change_gone_quiet_goes_back_to_waiting(self) -> None:
        got = await self.put("add", rule=RULE)
        await self.sql(
            "UPDATE web_house_rule_actions SET state = 'working', stage = 'saving_rule',"
            " claimed_at = 1, updated_at = updated_at - 700"
        )
        seen = await house_rule_edit.action(self.web, self.session, self.cref, got["id"])
        self.assertEqual((seen["state"], seen["stage"]), ("running", "waiting"))

    async def test_a_change_nobody_took_ends_as_failed_and_loses_its_words_on_read(self) -> None:
        got = await self.put("add", rule=RULE)
        await self.sql("UPDATE web_house_rule_actions SET updated_at = updated_at - 2000")
        seen = await house_rule_edit.action(self.web, self.session, self.cref, got["id"])
        self.assertEqual((seen["state"], seen["error"]), ("failed", "not_taken"))
        [row] = await self.rows()
        self.assertEqual(row["rule"], "")

    async def test_rows_older_than_a_day_are_gone_on_the_next_add(self) -> None:
        await self.put("remove", number=1, version=1)
        await self.sql("UPDATE web_house_rule_actions SET created_at = created_at - 90000")
        await self.put("remove", number=2, version=1)
        self.assertEqual(len(await self.rows()), 1)

    async def test_the_result_the_bot_wrote_comes_back_and_the_stage_is_the_page_s_progress(
        self,
    ) -> None:
        got = await self.put("add", rule=RULE)
        await self.sql(
            "UPDATE web_house_rule_actions SET state = 'working', stage = 'checking_rule',"
            ' result = \'{"number": 7, "version": 1}\'::jsonb'
        )
        seen = await house_rule_edit.action(self.web, self.session, self.cref, got["id"])
        self.assertEqual(seen["stage"], "checking_rule")
        self.assertEqual(seen["result"], {"number": 7, "version": 1})
        later = await house_rule_edit.action(
            self.web, self.session, self.cref, got["id"], moment=seen["updatedAt"] + 301
        )
        self.assertEqual(later["state"], "stalled")  # five minutes without a move says so

    async def test_only_the_campaigns_dm_can_change_or_poll(self) -> None:
        who: Any = BOB
        bob = await sessions.find(
            self.web, await sessions.sign_in(self.web, who, [THURSDAY], now=NOW, days=30), now=NOW
        )
        assert bob is not None
        got = await self.put("add", rule=RULE)
        self.assertEqual(await self.turned_away("add", who=bob, rule=RULE), "not_allowed")
        with self.assertRaises(RecapError) as err:
            await house_rule_edit.action(self.web, bob, self.cref, got["id"])
        self.assertEqual(err.exception.code, "not_allowed")
        other = f"{GUILD}.{self.two.id}"
        with self.assertRaises(RecapError):  # the DM of one campaign polling another's id
            await house_rule_edit.action(self.web, self.session, other, got["id"])
        self.assertEqual(len(await self.rows()), 1)

    async def test_the_page_may_ask_whether_it_can_edit(self) -> None:
        self.assertEqual(
            await house_rule_edit.can_edit(self.web, self.session, self.cref), {"canEdit": True}
        )
        who: Any = BOB
        bob = await sessions.find(
            self.web, await sessions.sign_in(self.web, who, [THURSDAY], now=NOW, days=30), now=NOW
        )
        assert bob is not None
        with self.assertRaises(RecapError) as err:
            await house_rule_edit.can_edit(self.web, bob, self.cref)
        self.assertEqual(err.exception.code, "not_allowed")

    async def test_a_bad_id_is_not_found(self) -> None:
        with self.assertRaises(RecapError) as err:
            await house_rule_edit.action(self.web, self.session, self.cref, "nope")
        self.assertEqual(err.exception.code, "not_found")


class TheRoutes(TheDoors):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.app = create_app(
            settings(house_rule_edit_on=True), self.web, FakeDiscord(),
            payments=FakeProvider(b"h" * 32, "https://s.example"), clock=lambda: NOW,
        )  # fmt: skip

    async def client(self, user: Any = ALICE, app: Any = None) -> httpx.AsyncClient:
        token = await sessions.sign_in(self.web, user, [THURSDAY], now=NOW, days=30)
        c = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app or self.app),
            base_url="https://web-api.internal.test",
            headers={"X-DMbot-Request": "1"},
        )
        c.cookies.set("__Host-dmbot_session", token, domain="web-api.internal.test")
        self.addAsyncCleanup(c.aclose)
        return c

    async def test_change_and_poll_over_http(self) -> None:
        c = await self.client()
        url = f"/me/campaigns/{self.cref}/house-rules/actions"
        got = await c.post(url, json={"action": "add", "rule": RULE})
        self.assertEqual(got.status_code, 202)
        seen = await c.get(f"{url}/{got.json()['id']}")
        self.assertEqual((seen.status_code, seen.json()["stage"]), (200, "waiting"))
        self.assertNotIn("death save", seen.text)

    async def test_refusals_over_http(self) -> None:
        c = await self.client()
        url = f"/me/campaigns/{self.cref}/house-rules/actions"
        for body, status, word in (
            ({"action": "explode"}, 400, "bad_action"),
            ({"action": "add", "rule": ""}, 422, "empty"),
            ({"action": "add", "rule": "x" * (RULE_MAX + 1)}, 422, "too_long"),
            ({"action": "remove"}, 422, "bad_arg"),
        ):
            got = await c.post(url, json=body)
            self.assertEqual((got.status_code, got.json()), (status, {"error": word}))
        self.assertEqual((await c.post(url, json=["not", "an", "object"])).status_code, 422)
        bob = await self.client(BOB)
        got = await bob.post(url, json={"action": "add", "rule": RULE})
        self.assertEqual((got.status_code, got.json()), (403, {"error": "not_allowed"}))

    async def test_can_edit_over_http(self) -> None:
        url = f"/me/campaigns/{self.cref}/house-rules/actions"
        got = await (await self.client()).get(url)
        self.assertEqual((got.status_code, got.json()), (200, {"canEdit": True}))
        got = await (await self.client(BOB)).get(url)
        self.assertEqual((got.status_code, got.json()), (403, {"error": "not_allowed"}))

    async def test_off_by_default_nothing_is_queued(self) -> None:
        off = create_app(
            settings(), self.web, FakeDiscord(),
            payments=FakeProvider(b"h" * 32, "https://s.example"), clock=lambda: NOW,
        )  # fmt: skip
        c = await self.client(app=off)
        url = f"/me/campaigns/{self.cref}/house-rules/actions"
        self.assertEqual((await c.post(url, json={"action": "add", "rule": RULE})).status_code, 404)
        self.assertEqual((await c.get(f"{url}/{'a' * 32}")).status_code, 404)
        self.assertEqual((await c.get(url)).status_code, 404)
        self.assertEqual(await self.rows(), [])
