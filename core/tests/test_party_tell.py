"""Catching one party member up from a card (#4537, party knowledge slice 4b;
`docs/design/party_knowledge.md` §5; Supervisor's ruling on #4537, 2026-11-19; the ux-critic's
words): what all the other members know on the card and the member doesn't, one change with one
Undo, never what only some know. Invented names and ids only."""

from __future__ import annotations

import unittest
from typing import Any

from dmbot.memory.gate import CONNECTION, ENTRY
from dmbot.memory.models import CONFIRMED, DM, MemoryRuleError
from dmbot.ui import party_tell
from tests.test_party_join import CARA, DAN, GUILD, Party


class TheWords(unittest.TestCase):
    def test_the_label_keeps_the_start_and_cuts_the_name(self) -> None:
        self.assertEqual(party_tell.one_label("Mira"), "📖 Catch up: Mira")
        long = party_tell.one_label("Mira Stormborn-of-the-Northern-Wastes")
        self.assertLessEqual(len(long), party_tell.LABEL_MAX)
        self.assertTrue(long.startswith("📖 Catch up: Mira") and long.endswith("…"))
        picked = party_tell.pick_label("Mira Stormborn-of-the-Northern-Wastes", 6)
        self.assertTrue(picked.endswith(" (6 things)"))  # (the name is cut, never the count)
        self.assertEqual(party_tell.pick_label("Mira", 1), "Mira (1 thing)")

    def test_the_card_line_names_who_is_missing_something(self) -> None:
        self.assertEqual(party_tell.card_line([]), "")
        self.assertEqual(
            party_tell.card_line([("Mira", 6)]),
            "\nMira is missing 6 things on this card that the rest of the party knows.",
        )
        self.assertIn(
            "Mira and Tavin are missing things", party_tell.card_line([("Mira", 6), ("Tavin", 2)])
        )
        import re

        words = [v for k, v in vars(party_tell).items() if k.isupper() and isinstance(v, str)]
        pronoun = re.compile(r"\b(she|he|her|hers|him|his|they|them|their)\b", re.IGNORECASE)
        for text in words:
            self.assertIsNone(pronoun.search(text), text)  # (ruling C: named, no pronoun)


class CatchingUp(Party):
    """Vell and Tuck know the harbourmaster and the drowned bell; Cara joined and was told only
    what everyone knows."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.bell = await self.made("The drowned bell", "quest")  # (shown: Vell and Tuck know it)
        self.cove = await self.made("Kesh", "npc")  # (named by the quest)
        rel = await self.memory.add_relation(
            GUILD, self.c, self.cove, "knows", self.bell, source=DM, confidence=1.0,
            status=CONFIRMED,
        )  # fmt: skip
        self.at_cove = str(rel.value[0].id)
        self.cara = await self.pc("Cara", CARA)
        [q] = await self.memory.join_questions_to_send(GUILD, self.c)
        assert q.group_id is not None
        await self.memory.join_answer_everyone(GUILD, self.c, q.group_id)

    async def made(self, name: str, kind: str) -> str:
        done = await self.memory.add_entity(
            GUILD, self.c, name=name, type=kind, status=CONFIRMED, source=DM
        )
        return str(done.value.id)

    async def rows(self) -> set[tuple[Any, ...]]:
        async with self.db.guild(GUILD) as conn:
            cur = await conn.execute(
                "SELECT perspective_id, about_entity_id, state_id, relation_id, alias_id,"
                " confidence FROM memory_knowers WHERE guild_id = %s AND campaign_id = %s",
                (GUILD, self.c),
            )
            return {tuple(r.values()) for r in await cur.fetchall()}

    async def test_the_card_offers_whoever_is_missing_what_the_rest_know(self) -> None:
        [(who, name, count)] = await self.memory.tell_choices(GUILD, self.c, self.npc)
        self.assertEqual((who, name), (self.cara, "Cara"))
        self.assertGreater(count, 0)
        self.assertFalse(await self.sees(self.cara, ENTRY, self.npc))

    async def test_catching_up_is_one_change_and_its_undo_puts_the_rows_back(self) -> None:
        before = await self.rows()
        [(_, _, count)] = await self.memory.tell_choices(GUILD, self.c, self.npc)
        done = await self.memory.tell_member(GUILD, self.c, self.cara, self.npc)
        self.assertEqual(done.value, count)  # (the number shown is the number told)
        self.assertTrue(await self.sees(self.cara, ENTRY, self.npc))
        self.assertEqual(await self.memory.tell_choices(GUILD, self.c, self.npc), [])
        again = await self.memory.tell_member(GUILD, self.c, self.cara, self.npc)
        self.assertEqual((again.value, again.batch), (0, None))  # (nothing left: no change)
        assert done.batch is not None
        await self.memory.undo(GUILD, self.c, done.batch)
        self.assertEqual(await self.rows(), before)

    async def test_what_cara_is_told_carries_when_she_was_told(self) -> None:
        """#5412: rows written by the catch-up carry its moment (the session then; no clock ran,
        so no game minute), and the rows Cara already had keep theirs (as the fact says)."""
        await self.played(5_000, 6_000)
        await self.played(9_000, None)  # (the session live now)
        before = await self.times()
        await self.memory.tell_member(GUILD, self.c, self.cara, self.npc)
        after = await self.times()
        new = {k: v for k, v in after.items() if k not in before}
        self.assertTrue(new)
        self.assertEqual(set(new.values()), {(9_000, None)})
        self.assertEqual({k: after[k] for k in before}, before)

    async def times(self) -> dict[str, tuple[Any, Any]]:
        async with self.db.guild(GUILD) as conn:
            cur = await conn.execute(
                "SELECT k.id, k.learned_session_at, k.learned_game_time FROM memory_knowers k"
                " JOIN memory_perspectives p ON p.id = k.perspective_id"
                " AND p.guild_id = k.guild_id AND p.campaign_id = k.campaign_id"
                " WHERE k.guild_id = %s AND k.campaign_id = %s AND p.entity_id = %s",
                (GUILD, self.c, self.cara),
            )
            return {
                str(r["id"]): (r["learned_session_at"], r["learned_game_time"])
                for r in await cur.fetchall()
            }

    async def test_a_quests_card_brings_the_places_it_names(self) -> None:
        done = await self.memory.tell_member(GUILD, self.c, self.cara, self.bell)
        self.assertGreaterEqual(done.value, 3)  # (the quest, its connection, Kesh it names…)
        self.assertTrue(await self.sees(self.cara, ENTRY, self.cove))
        self.assertTrue(await self.sees(self.cara, CONNECTION, self.at_cove))
        self.assertFalse(await self.sees(self.cara, ENTRY, self.npc))  # (not on this card)

    async def test_a_persons_card_doesnt_bring_the_quest_that_names_them(self) -> None:
        before = await self.rows()
        await self.memory.tell_member(GUILD, self.c, self.cara, self.cove)
        self.assertTrue(await self.sees(self.cara, CONNECTION, self.at_cove))
        made = await self.rows() - before
        self.assertNotIn(self.bell, {r[1] for r in made})  # (no row about the quest itself)

    async def test_what_only_some_know_is_never_told(self) -> None:
        secret = await self.made("The harbourmaster's debt", "event")
        await self.memory.set_statement_knowers(
            GUILD, self.c, "entry", secret, [self.vell], source=DM, dm_chose_secret=True
        )
        self.assertEqual(await self.memory.tell_choices(GUILD, self.c, secret), [])
        before = await self.rows()
        done = await self.memory.tell_member(GUILD, self.c, self.cara, secret)
        self.assertEqual((done.value, done.batch), (0, None))
        self.assertEqual(await self.rows(), before)

    async def test_a_party_of_two_catches_up_from_the_other_character(self) -> None:
        # (one other is enough once a backstory's rows are marked, #4795: test_backstory_mark)
        await self.memory.leave_party(GUILD, self.c, self.tuck, "left")
        [(who, _, count)] = await self.memory.tell_choices(GUILD, self.c, self.npc)
        self.assertEqual(who, self.cara)
        done = await self.memory.tell_member(GUILD, self.c, self.cara, self.npc)
        self.assertEqual(done.value, count)

    async def test_one_still_waiting_for_the_join_question_is_not_offered(self) -> None:
        dan = await self.pc("Dan", DAN)  # (asked about, not answered yet)
        offered = [m for m, _, _ in await self.memory.tell_choices(GUILD, self.c, self.npc)]
        self.assertEqual(offered, [self.cara])
        done = await self.memory.tell_member(GUILD, self.c, dan, self.npc)
        self.assertEqual(done.value, 0)

    async def test_one_not_in_the_party_is_refused_and_nobody_is_offered_alone(self) -> None:
        await self.memory.leave_party(GUILD, self.c, self.cara, "left")
        with self.assertRaises(MemoryRuleError):
            await self.memory.tell_member(GUILD, self.c, self.cara, self.npc)
        await self.memory.leave_party(GUILD, self.c, self.tuck, "left")
        self.assertEqual(await self.memory.tell_choices(GUILD, self.c, self.npc), [])


if __name__ == "__main__":
    unittest.main()
