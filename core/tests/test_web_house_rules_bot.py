"""The bot's side of the website's house rule editor (#3775): add, change and remove applied with
the same store calls as Discord's buttons and their refusals, the clash check run through the one
function Discord uses (no second path), what the result carries, a check that fails never failing
the save, the DM check again at the moment of use, the words blanked when a row ends, and a row
retaken after it was saved never saving twice. Invented names and rules."""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

from dmbot.campaigns import CampaignStore
from dmbot.rules import house
from dmbot.rules import web_house_rules as wh
from dmbot.rules.conflicts import Checked, Disagreement, Existing
from dmbot.rules.house import HouseRuleStore
from tests.pg import DatabaseTest

GUILD = 111
DM, PLAYER = 7, 9
RULE = "A natural 20 on a death save brings the character back with 2 hit points."
NEWER = "Falling damage is capped at 20."
FOUND = Checked(
    disagreements=(
        Disagreement(new=1, other=Existing(2, "words", None)),
        Disagreement(new=1, other=Existing(2, "words", None)),  # (twice: said once)
        Disagreement(new=1, other=Existing(5, "words", "Dale's table")),
    )
)


class Applying(DatabaseTest):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.campaigns = CampaignStore(self.db)
        self.campaign = await self.campaigns.create(GUILD, "Frostmaiden", DM)
        self.other = await self.campaigns.create(GUILD, "Strahd", DM)
        self.rules = HouseRuleStore(self.db)
        self.found = Checked()
        self.look = AsyncMock(side_effect=lambda *_a: self.found)
        self.host = cast(
            wh.Host,
            SimpleNamespace(
                house_rules=self.rules,
                get_campaign=self.campaigns.get,
                house_rule_look=self.look,
            ),
        )
        self.queue = wh.ActionQueue(self.db)

    async def put(
        self,
        action: str,
        *,
        number: int = 0,
        version: int = 0,
        rule: str = "",
        instead: str = "",
        user: int = DM,
        campaign: Any = None,
    ) -> str:
        now = int(time.time())
        async with self.db.guild(GUILD) as conn:
            cur = await conn.execute(
                "INSERT INTO web_house_rule_actions (guild_id, campaign_id, id, user_id, action,"
                " number, version, rule, instead, created_at, updated_at) VALUES (%s, %s,"
                " replace(gen_random_uuid()::text, '-', ''), %s, %s, %s, %s, %s, %s, %s, %s)"
                " RETURNING id",
                (
                    GUILD, (campaign or self.campaign).id, user, action, number, version,
                    rule, instead, now, now,
                ),
            )  # fmt: skip
            row = await cur.fetchone()
        assert row is not None
        return str(row["id"])

    async def row(self, request_id: str) -> dict[str, Any]:
        async with self.db.guild(GUILD) as conn:
            cur = await conn.execute(
                "SELECT * FROM web_house_rule_actions WHERE guild_id = %s AND id = %s",
                (GUILD, request_id),
            )
            return dict(await cur.fetchone() or {})

    async def work(self) -> bool:
        claim = await self.queue.claim_next(GUILD)
        assert claim is not None
        return await wh.run_one(self.host, self.queue, GUILD, claim)

    async def kept(self) -> list[Any]:
        return await self.rules.list(GUILD, self.campaign.id)


class EachChoice(Applying):
    async def test_an_added_rule_is_stored_checked_and_its_words_are_blanked(self) -> None:
        rid = await self.put(wh.ADD, rule=RULE, instead="Regaining 1 hit point")
        await self.work()
        [kept] = await self.kept()
        self.assertEqual(
            (kept.rule, kept.supersedes, kept.source), (RULE, "Regaining 1 hit point", "typed")
        )
        done = await self.row(rid)
        self.assertEqual((done["state"], done["stage"], done["error"]), ("done", "done", ""))
        self.assertEqual((done["rule"], done["instead"]), ("", ""))
        self.assertEqual(
            done["result"],
            {"number": kept.number, "version": kept.version, "clashes": [], "unchecked": False},
        )

    async def test_the_clash_check_is_discords_function_on_the_new_words(self) -> None:
        await self.put(wh.ADD, rule=f"  {RULE}  ")
        await self.work()
        [kept] = await self.kept()
        self.look.assert_awaited_once()
        assert self.look.await_args is not None
        campaign, words, skip = self.look.await_args.args
        self.assertEqual(
            (campaign.id, words, tuple(skip)), (self.campaign.id, RULE, (kept.number,))
        )

    async def test_the_clashes_are_numbers_and_a_set_name_each_once(self) -> None:
        self.found = FOUND
        rid = await self.put(wh.ADD, rule=RULE)
        await self.work()
        got = (await self.row(rid))["result"]
        self.assertEqual(
            got["clashes"], [{"other": 2, "set": ""}, {"other": 5, "set": "Dale's table"}]
        )
        self.assertNotIn("words", repr(got))

    async def test_a_failed_check_is_done_with_unchecked_never_failed(self) -> None:
        self.found = Checked(unchecked=True)
        rid = await self.put(wh.ADD, rule=RULE)
        await self.work()
        done = await self.row(rid)
        self.assertEqual((done["state"], done["result"]["unchecked"]), ("done", True))
        self.look.side_effect = RuntimeError("the AI is down")
        rid = await self.put(wh.ADD, rule=NEWER)
        await self.work()
        done = await self.row(rid)
        self.assertEqual((done["state"], done["result"]["unchecked"]), ("done", True))
        self.assertEqual(done["result"]["clashes"], [])
        self.assertEqual(len(await self.kept()), 2)  # both are saved

    async def test_a_changed_rule_skips_itself_in_the_check(self) -> None:
        first = await self.rules.add(GUILD, self.campaign.id, DM, RULE, "")
        rid = await self.put(wh.EDIT, number=first.number, version=first.version, rule=NEWER)
        await self.work()
        [kept] = await self.kept()
        self.assertEqual((kept.rule, kept.version), (NEWER, first.version + 1))
        assert self.look.await_args is not None
        self.assertEqual(tuple(self.look.await_args.args[2]), (first.number,))
        done = await self.row(rid)
        self.assertEqual(done["result"]["version"], kept.version)

    async def test_a_removed_rule_goes_and_is_not_checked(self) -> None:
        first = await self.rules.add(GUILD, self.campaign.id, DM, RULE, "")
        rid = await self.put(wh.REMOVE, number=first.number, version=first.version)
        await self.work()
        self.assertEqual(await self.kept(), [])
        self.look.assert_not_awaited()
        done = await self.row(rid)
        self.assertEqual((done["state"], done["result"]), ("done", {"number": first.number}))

    async def test_removing_a_rule_that_is_already_gone_is_done(self) -> None:
        rid = await self.put(wh.REMOVE, number=99, version=1)
        await self.work()
        self.assertEqual((await self.row(rid))["state"], "done")


class Refusals(Applying):
    async def refused(self, rid: str, word: str) -> None:
        done = await self.row(rid)
        self.assertEqual((done["state"], done["stage"], done["error"]), ("failed", "failed", word))
        self.assertEqual((done["rule"], done["instead"]), ("", ""))
        self.look.assert_not_awaited()

    async def test_someone_changed_it_meanwhile(self) -> None:
        first = await self.rules.add(GUILD, self.campaign.id, DM, RULE, "")
        await self.rules.edit(GUILD, self.campaign.id, DM, first.number, NEWER, "")
        rid = await self.put(wh.EDIT, number=first.number, version=first.version, rule=RULE)
        await self.work()
        await self.refused(rid, wh.CHANGED)
        self.assertEqual([r.rule for r in await self.kept()], [NEWER])

    async def test_a_rule_that_is_not_there_cannot_be_changed(self) -> None:
        rid = await self.put(wh.EDIT, number=42, version=1, rule=RULE)
        await self.work()
        await self.refused(rid, wh.GONE)

    async def test_the_two_hundred_rule_cap_is_the_stores(self) -> None:
        async with self.db.guild(GUILD) as conn:
            await conn.execute(
                "INSERT INTO house_rules (guild_id, campaign_id, number, rule, created_by,"
                " created_at, updated_at) SELECT %s, %s, n, 'r' || n, %s, 1, 1"
                " FROM generate_series(1, %s) AS n",
                (GUILD, self.campaign.id, DM, house.HOUSE_RULES_MAX),
            )
        rid = await self.put(wh.ADD, rule=RULE)
        await self.work()
        await self.refused(rid, wh.FULL)

    async def test_too_long_and_empty_words_are_the_stores_refusals(self) -> None:
        async with self.db.guild(GUILD) as conn:  # (past the door, as a stale queue could be)
            now = int(time.time())
            await conn.execute(
                "INSERT INTO web_house_rule_actions (guild_id, campaign_id, id, user_id, action,"
                " rule, created_at, updated_at) VALUES (%s, %s, %s, %s, 'add', %s, %s, %s)",
                (GUILD, self.campaign.id, "a" * 32, DM, "   ", now, now),
            )
        await self.work()
        await self.refused("a" * 32, wh.EMPTY)

    async def test_a_person_who_is_not_a_dm_any_more_is_refused_and_nothing_is_saved(self) -> None:
        rid = await self.put(wh.ADD, rule=RULE, user=PLAYER)
        await self.work()
        await self.refused(rid, wh.NOT_A_DM)
        self.assertEqual(await self.kept(), [])

    async def test_a_dm_of_another_campaign_cannot_write_here(self) -> None:
        other_dm = 8
        await self.campaigns.add_dm(GUILD, self.other.id, other_dm)
        rid = await self.put(wh.ADD, rule=RULE, user=other_dm)
        await self.work()
        await self.refused(rid, wh.NOT_A_DM)

    async def test_a_bug_ends_the_row_as_failed_never_working(self) -> None:
        self.host.house_rules = SimpleNamespace(add=AsyncMock(side_effect=RuntimeError("boom")))
        rid = await self.put(wh.ADD, rule=RULE)
        await self.work()
        await self.refused(rid, wh.FAILED)


class Retakes(Applying):
    async def test_a_retake_that_already_saved_goes_straight_to_the_check(self) -> None:
        saved = await self.rules.add(GUILD, self.campaign.id, DM, RULE, "")
        rid = await self.put(wh.ADD, rule=RULE)
        async with self.db.guild(GUILD) as conn:
            await conn.execute(
                "UPDATE web_house_rule_actions SET result = %s::jsonb WHERE id = %s",
                (f'{{"number": {saved.number}, "version": {saved.version}}}', rid),
            )
        await self.work()
        self.assertEqual(len(await self.kept()), 1)  # not added a second time
        done = await self.row(rid)
        self.assertEqual((done["state"], done["result"]["number"]), ("done", saved.number))
        self.look.assert_awaited_once()

    async def test_the_number_is_remembered_the_moment_it_is_saved(self) -> None:
        seen: list[dict[str, Any]] = []

        async def look(*_a: Any) -> Checked:
            seen.append(dict(await self.row(rid)))
            return Checked()

        self.look.side_effect = look
        rid = await self.put(wh.ADD, rule=RULE)
        await self.work()
        [mid] = seen
        self.assertEqual((mid["state"], mid["stage"]), ("working", "checking_rule"))
        self.assertEqual(mid["result"]["number"], (await self.kept())[0].number)

    async def test_only_the_holder_of_the_claim_can_write(self) -> None:
        rid = await self.put(wh.ADD, rule=RULE)
        claim = await self.queue.claim_next(GUILD)
        assert claim is not None
        async with self.db.guild(GUILD) as conn:
            await conn.execute("UPDATE web_house_rule_actions SET claimed_at = claimed_at + 1")
        self.assertFalse(await self.queue.hold(GUILD, claim))
        self.assertFalse(await self.queue.finish(GUILD, claim))
        self.assertEqual((await self.row(rid))["state"], "working")
        self.assertEqual(await self.kept(), [])

    async def test_the_sweep_blanks_words_puts_back_a_quiet_claim_and_ends_an_untaken_one(
        self,
    ) -> None:
        quiet = await self.put(wh.ADD, rule=RULE)
        await self.queue.claim_next(GUILD)
        untaken = await self.put(wh.ADD, rule=NEWER)
        async with self.db.guild(GUILD) as conn:
            await conn.execute("UPDATE web_house_rule_actions SET updated_at = updated_at - 700")
            await conn.execute(
                "UPDATE web_house_rule_actions SET updated_at = updated_at - 2000 WHERE id = %s",
                (untaken,),
            )
        await self.queue.sweep(GUILD)
        self.assertEqual((await self.row(quiet))["state"], "waiting")
        gone = await self.row(untaken)
        self.assertEqual((gone["state"], gone["error"], gone["rule"]), ("failed", "not_taken", ""))


class Sizes(Applying):
    async def test_twenty_long_set_names_are_cut_and_fit_the_result(self) -> None:
        many = tuple(
            Disagreement(new=1, other=Existing(n, "words", f"{n:02d}" + "S" * 190))
            for n in range(1, 31)
        )
        self.found = Checked(disagreements=many)
        rid = await self.put(wh.ADD, rule=RULE)
        await self.work()
        done = await self.row(rid)
        self.assertEqual(done["state"], "done")
        clashes = done["result"]["clashes"]
        self.assertEqual(len(clashes), wh.MAX_CLASHES)
        self.assertTrue(all(len(c["set"]) == wh.SET_NAME_CHARS for c in clashes))

    async def test_a_result_the_column_refuses_still_ends_the_row_saved_but_unchecked(self) -> None:
        real = self.queue.finish
        calls: list[Any] = []

        async def finish(guild_id: int, claim: Any, error: str = "", result: Any = None) -> bool:
            calls.append(result)
            if len(calls) == 1:
                raise RuntimeError("check violation")
            return await real(guild_id, claim, error, result)

        self.queue.finish = finish  # type: ignore[method-assign]
        rid = await self.put(wh.ADD, rule=RULE)
        await self.work()
        done = await self.row(rid)
        self.assertEqual((done["state"], done["result"]["unchecked"]), ("done", True))
        self.assertEqual(done["result"]["clashes"], [])
        [kept] = await self.kept()
        self.assertEqual(done["result"]["number"], kept.number)

    async def test_a_retake_after_the_save_shows_checking_not_saving_and_saves_once(self) -> None:
        rid = await self.put(wh.ADD, rule=RULE)
        claim = await self.queue.claim_next(GUILD)
        assert claim is not None
        await wh.apply(self.host, self.queue, GUILD, claim)  # saved, checked, never finished
        async with self.db.guild(GUILD) as conn:  # the door's ten-minute retake
            await conn.execute(
                "UPDATE web_house_rule_actions SET state = 'waiting', stage = 'waiting',"
                " claimed_at = 0, updated_at = updated_at - 700"
            )
        again = await self.queue.claim_next(GUILD)
        assert again is not None
        self.assertEqual((await self.row(rid))["stage"], "checking_rule")
        await wh.run_one(self.host, self.queue, GUILD, again)
        self.assertEqual(len(await self.kept()), 1)
        self.assertEqual((await self.row(rid))["state"], "done")
        # the first worker's late write is refused: the claim moved on
        self.assertFalse(await self.queue.finish(GUILD, claim))
