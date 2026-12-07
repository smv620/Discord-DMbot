"""A character's own learned time (#5412, fact_times slice 6; docs/design/fact_times.md 2.9): a row
written when a character learned something apart from the table carries the session and the clock of
their own group then, empty is "as the fact says", a fold keeps the earlier time, a player's card
shows their own day, and backups carry it (an older one restores it empty). Invented names and ids;
the store tests need Postgres."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from typing import Any

from dmbot.campaigns.store import decode_backup, encode_backup
from dmbot.memory import knowers
from dmbot.memory.gate import CONNECTION
from dmbot.memory.models import CONFIRMED
from dmbot.transcript.store import TranscriptStore
from dmbot.ui import name_card
from tests.test_gate import Helpers
from tests.test_memory_store import DM, GUILD_A, GUILD_B

SESSION = 1_699_000_000  # (an invented session start, before the tests' clock)
DAY_5 = 4 * 24 * 60  # (a game minute: the table learned it on Day 5)


class TheFold(unittest.TestCase):
    def test_the_earlier_moment_is_kept(self) -> None:
        late = {"learned_session_at": 300, "learned_game_time": 9_000}
        early = {"learned_session_at": 200, "learned_game_time": 7_000}
        self.assertEqual(knowers._earlier(late, early), early)

    def test_with_the_table_is_the_earliest_of_all(self) -> None:
        told = {"learned_session_at": 300, "learned_game_time": 9_000}
        table = {"learned_session_at": None, "learned_game_time": None}
        self.assertEqual(knowers._earlier(told, table), table)
        self.assertEqual(knowers._earlier(table, told), table)

    def test_a_pair_is_never_split_between_two_moments(self) -> None:
        """A session with no clock and an earlier session with one: the earlier pair, whole."""
        no_clock = {"learned_session_at": 300, "learned_game_time": None}
        earlier = {"learned_session_at": 200, "learned_game_time": 9_000}
        self.assertEqual(knowers._earlier(no_clock, earlier), earlier)
        self.assertEqual(knowers._earlier(earlier, no_clock), earlier)

    def test_the_columns(self) -> None:
        self.assertEqual(
            knowers.Learned(SESSION, 60).columns(),
            {"learned_session_at": SESSION, "learned_game_time": 60},
        )
        self.assertEqual(
            knowers.AS_THE_FACT.columns(), {"learned_session_at": None, "learned_game_time": None}
        )


class OwnTimes(Helpers):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.ids = await self.table()
        self.mara, self.ok = self.ids["mara"], self.ids["okthandom"]  # (played by 2 and 1)
        self.targos = await self.add("Targos", type="place", status=CONFIRMED)
        made = await self.memory.add_relation(
            GUILD_A, self.c, self.ids["bruno"], "located_in", self.targos, source="dm",
            confidence=1.0, status=CONFIRMED, secret=True,
        )  # fmt: skip
        self.visit = str(made.value[0].id)

    async def times(self, character: str) -> tuple[Any, Any] | None:
        async with self.db.guild(GUILD_A) as conn:
            cur = await conn.execute(
                "SELECT k.learned_session_at, k.learned_game_time FROM memory_knowers k"
                " JOIN memory_perspectives p ON p.id = k.perspective_id"
                " AND p.guild_id = k.guild_id AND p.campaign_id = k.campaign_id"
                " WHERE k.relation_id = %s AND p.entity_id = %s",
                (self.visit, character),
            )
            row = await cur.fetchone()
        return None if row is None else (row["learned_session_at"], row["learned_game_time"])

    async def learn(self, character: str, heard_in: Any = None) -> bool:
        done = await self.memory.learn_statement(
            GUILD_A, self.c, CONNECTION, self.visit, character, source="dm", heard_in=heard_in
        )
        return bool(done.value)

    async def test_a_kept_who_learned_what_carries_its_own_session(self) -> None:
        self.assertTrue(await self.learn(self.mara, (SESSION, ["1"])))
        # (no clock ran then: the session is known, the game minute is not, never a guess)
        self.assertEqual(await self.times(self.mara), (SESSION, None))

    async def test_without_a_moment_it_is_as_the_fact_says(self) -> None:
        self.assertTrue(await self.learn(self.ok))
        self.assertEqual(await self.times(self.ok), (None, None))

    async def test_a_row_already_there_keeps_its_own_time(self) -> None:
        await self.know(CONNECTION, self.visit, [self.mara])  # (the DM's list: with the table)
        await self.learn(self.mara, (SESSION, ["1"]))
        self.assertEqual(await self.times(self.mara), (None, None))

    async def test_now_is_the_latest_session_and_the_clock(self) -> None:
        async with self.memory._write(GUILD_A, self.c, "dm") as w:
            self.assertEqual(await knowers.learned_now(w, self.mara), knowers.AS_THE_FACT)
        await TranscriptStore(self.db).open_session(GUILD_A, self.c, SESSION)
        async with self.memory._write(GUILD_A, self.c, "dm") as w:
            self.assertEqual(await knowers.learned_now(w, self.mara), knowers.Learned(SESSION))

    async def test_a_players_own_time_is_read_for_their_characters_only(self) -> None:
        await self.learn(self.mara, (SESSION, ["1"]))
        await self.learn(self.ok)
        own = self.memory.own_learned_times
        self.assertEqual(await own(GUILD_A, self.c, 2, [self.visit]), {self.visit: None})
        self.assertEqual(await own(GUILD_A, self.c, 1, [self.visit]), {})  # (with the table)
        self.assertEqual(await own(GUILD_A, self.c, 3, [self.visit]), {})  # (no character)

    async def test_a_players_card_shows_their_own_day_and_the_dms_the_tables(self) -> None:
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute(
                "UPDATE memory_relations SET learned_game_time = %s WHERE id = %s",
                (DAY_5, self.visit),
            )
        await self.learn(self.mara, (SESSION, ["1"]))
        connections = await self.memory.relations(
            GUILD_A, self.c, entity_id=self.targos, include_secret=True
        )
        campaign = SimpleNamespace(guild_id=GUILD_A, id=self.c)

        async def seen(user: int, secrets: bool) -> list[Any]:
            it: Any = SimpleNamespace(user=SimpleNamespace(id=user))
            got = await name_card._own_times(it, self.memory, campaign, connections, secrets)  # type: ignore[arg-type]
            return [r.learned_game_time for r in got if r.id == self.visit]

        self.assertEqual(await seen(2, False), [None])  # (Mara's own moment had no clock)
        self.assertEqual(await seen(1, False), [DAY_5])  # (no row of their own: the table's)
        self.assertEqual(await seen(2, True), [DAY_5])  # (the DM's card: the table's)

    async def test_a_backup_carries_it_and_an_older_one_restores_it_empty(self) -> None:
        await self.learn(self.mara, (SESSION, ["1"]))
        raw = encode_backup(await self.campaigns.export(GUILD_A, self.c))
        restored = await self.campaigns.import_backup(GUILD_B, decode_backup(raw), DM)
        copy = await self.snapshot(GUILD_B, restored.id)
        self.assertIn(SESSION, [r["learned_session_at"] for r in copy["memory_knowers"]])

        data = await self.campaigns.export(GUILD_A, self.c)
        older = [
            {k: v for k, v in r.items() if k not in knowers.LEARNED_COLUMNS}
            if r["table"] == "knower"
            else r
            for r in data["sections"]["memory"]
        ]
        data = {**data, "sections": {**data["sections"], "memory": older}}
        again = await self.campaigns.import_backup(GUILD_B, data, DM)
        copy = await self.snapshot(GUILD_B, again.id)
        self.assertTrue(copy["memory_knowers"])
        self.assertEqual(
            {(r["learned_session_at"], r["learned_game_time"]) for r in copy["memory_knowers"]},
            {(None, None)},
        )

    async def test_a_merge_keeps_the_earlier_of_two_characters_times(self) -> None:
        tran = await self.add("Tran", type="character", role="npc", status=CONFIRMED)
        clyde = await self.add("Clyde", type="character", role="npc", status=CONFIRMED)
        await self.learn(tran, (SESSION + 500, ["1"]))
        await self.learn(clyde, (SESSION, ["1"]))
        await self.memory.merge(GUILD_A, self.c, tran, clyde, source="dm", dm_said_same=True)
        self.assertEqual(await self.times(tran), (SESSION, None))

    async def test_undo_takes_the_row_and_its_time_back(self) -> None:
        done = await self.memory.learn_statement(
            GUILD_A, self.c, CONNECTION, self.visit, self.mara, source="dm",
            heard_in=(SESSION, ["1"]),
        )  # fmt: skip
        assert done.batch is not None
        await self.memory.undo(GUILD_A, self.c, done.batch)
        self.assertIsNone(await self.times(self.mara))
