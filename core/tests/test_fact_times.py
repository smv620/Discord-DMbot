"""When a fact happened and when it was learned (#5362, docs/design/fact_times.md slice 2): the
storage, the learned time a kept visit gets from the clock at its first line, the backup, and the
card's words. Invented names. The store and migration tests need Postgres."""

from __future__ import annotations

import dataclasses
import unittest
import uuid
from types import SimpleNamespace
from typing import Any
from unittest import mock

from psycopg import errors as pg_errors

from dmbot.campaigns import CampaignStore
from dmbot.campaigns.models import CampaignError
from dmbot.campaigns.store import decode_backup, encode_backup
from dmbot.db import Database, drop_schema
from dmbot.memory import backup as backup_mod
from dmbot.memory.claims import ClaimStore
from dmbot.memory.models import CONFIRMED, Relation, new_id
from dmbot.memory.whereabouts import is_visit
from dmbot.schema import MIGRATIONS
from dmbot.timebot.calendar import Calendar, minute_of
from dmbot.ui import name_card
from dmbot.ui.name_card import Row, connection_line, learned_after
from tests.pg import REQUIRE_DB, TEST_URL
from tests.test_memory_claims import EVERYONE, said
from tests.test_memory_store import DM, GUILD_A, GUILD_B, ConfirmedMemoryTest

DAY_5 = minute_of(5)  # (the game minute of Day 5's start: "Day 5" with no calendar set)
DAY_7 = minute_of(7)
CAMPAIGN: Any = SimpleNamespace(guild_id=GUILD_A, id="c" * 32)  # (only its two ids are read)


def visit(learned: int | None) -> Relation:
    """Bram's visit to Veldmoor, kept, learned at `learned` (None: not known)."""
    made = Relation(
        "f" * 32, "a" * 32, "located_in", "b" * 32, "was last seen in", 1.0, CONFIRMED, "dm",
        (), None, None, None, None, False, 0,
    )  # fmt: skip
    return dataclasses.replace(made, learned_game_time=learned)


class TheCardWords(unittest.TestCase):
    def test_a_learned_visit_says_its_day_in_the_campaigns_calendar(self) -> None:
        self.assertEqual(learned_after(visit(DAY_5), Calendar()), " · learned on Day 5")

    def test_no_learned_time_or_no_calendar_says_nothing(self) -> None:
        self.assertEqual(learned_after(visit(None), Calendar()), "")
        self.assertEqual(learned_after(visit(DAY_5), None), "")

    def test_the_line_carries_it_after_the_place(self) -> None:
        r = visit(DAY_5)
        row = Row(r.id, "was last seen in", "Veldmoor", False, r, "", learned_after(r, Calendar()))
        self.assertEqual(connection_line(row), "was last seen in **Veldmoor** · learned on Day 5")
        plain = dataclasses.replace(row, learned="")
        self.assertEqual(connection_line(plain), "was last seen in **Veldmoor**")


class TheCardsCalendar(unittest.IsolatedAsyncioTestCase):
    """The name card reads the calendar only when a line has a learned day, and a read that fails
    leaves the line without it, never stopping the card."""

    def interaction(self, calendar: Any) -> Any:
        clocks = SimpleNamespace(calendar=calendar)
        return SimpleNamespace(client=SimpleNamespace(clocks=clocks))

    async def test_no_learned_day_reads_nothing(self) -> None:
        read = mock.AsyncMock(return_value=Calendar())
        got = await name_card._calendar(self.interaction(read), CAMPAIGN, [visit(None)])
        self.assertIsNone(got)
        read.assert_not_called()

    async def test_a_learned_day_reads_the_campaigns_calendar(self) -> None:
        read = mock.AsyncMock(return_value=Calendar())
        got = await name_card._calendar(self.interaction(read), CAMPAIGN, [visit(DAY_5)])
        self.assertEqual(got, Calendar())

    async def test_a_failed_read_gives_none(self) -> None:
        read = mock.AsyncMock(side_effect=RuntimeError("down"))
        with self.assertLogs("dmbot.ui.name_card", "WARNING"):
            got = await name_card._calendar(self.interaction(read), CAMPAIGN, [visit(DAY_5)])
        self.assertIsNone(got)
        self.assertEqual(learned_after(visit(DAY_5), got), "")


class WhatIsAVisit(unittest.TestCase):
    def test_only_something_that_moves_in_a_place_as_a_sighting(self) -> None:
        self.assertTrue(is_visit("located_in", "", "character", "place"))
        self.assertTrue(is_visit("located_in", "was last seen in", "character", "place"))
        self.assertFalse(is_visit("located_in", "lives in", "character", "place"))  # (a home)
        self.assertFalse(is_visit("located_in", "", "place", "place"))  # (a place's parent)
        self.assertFalse(is_visit("located_in", "", "character", "item"))
        self.assertFalse(is_visit("knows", "", "character", "character"))


class TheBackupChecks(unittest.TestCase):
    def test_each_new_column_is_checked(self) -> None:
        valid = backup_mod._valid
        self.assertTrue(valid("when_words", "two days ago"))
        self.assertFalse(valid("when_words", "x" * 201))
        self.assertTrue(valid("when_from", "said"))
        self.assertFalse(valid("when_from", "guessed"))
        self.assertTrue(valid("learned_game_time", None))
        self.assertTrue(valid("learned_game_time", 7200))
        self.assertFalse(valid("learned_game_time", -1))
        self.assertTrue(valid("when_in", ""))
        self.assertTrue(valid("when_in", '{"cycle":"season","time":"summer"}'))
        self.assertFalse(valid("when_in", '{"cycle":"season","time":"lunch"}'))
        self.assertTrue(valid("when_seen", True))
        self.assertTrue(valid("when_said", ""))

    def test_nothing_happens_after_it_was_learned(self) -> None:
        whole = backup_mod._when_whole
        self.assertTrue(whole({}))
        self.assertTrue(whole({"when_latest": 10, "learned_game_time": 10}))
        self.assertFalse(whole({"when_latest": 11, "learned_game_time": 10}))
        self.assertFalse(whole({"when_earliest": 12, "when_latest": 11}))
        self.assertFalse(whole({"when_earliest": 11, "learned_game_time": 10}))  # (only a start)


class LearnedTime(ConfirmedMemoryTest):
    """A kept visit learns the clock's minute at its first cited line (the session began at 500;
    its lines were spoken at 510, 520 and 650 s; speaker 7 said lines 1 and 3, 8 line 2)."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.claims = ClaimStore(self.memory)
        self.bram = await self.add("Bram", type="character")
        self.town = await self.add("Veldmoor", type="place")
        self.ally = await self.add("Kesh", type="character")
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute(
                "INSERT INTO transcript_sessions (id, guild_id, campaign_id, started_at)"
                " VALUES ('s500', %s, %s, 500)",
                (GUILD_A, self.c),
            )
            for ms, speaker in ((650_000, 7), (520_000, 8), (510_000, 7)):
                await conn.execute(
                    "INSERT INTO transcript_lines (guild_id, session_id, started_ms, user_id,"
                    " heard) VALUES (%s, 's500', %s, %s, 'x')",
                    (GUILD_A, ms, speaker),
                )

    async def clock_row(self, at: int, position: int | None, minute: int) -> None:
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute(
                "INSERT INTO game_clock_log (guild_id, campaign_id, position, at, minute)"
                " VALUES (%s, %s, %s, %s, %s)",
                (GUILD_A, self.c, position, at, minute),
            )

    async def keep(self, relationship: str, obj: str, *lines: str) -> Relation:
        await self.claims.propose(
            GUILD_A, self.c, [said("Bram", relationship, obj, "dm_said", *lines)],
            {"1": 7, "2": 8, "3": 7}, opted_in={7, 8}, prompt_version="p1", model="m1",
            session_started_at=500,
        )  # fmt: skip
        (waiting,) = await self.claims.waiting(GUILD_A, self.c, opted_in=EVERYONE)
        done = await self.claims.confirm(GUILD_A, self.c, waiting.id, opted_in={7, 8})
        (kept,) = [
            r
            for r in await self.memory.relations(GUILD_A, self.c, include_secret=True)
            if r.id == done.claim.fact_id
        ]
        return kept

    async def test_a_visit_learns_the_clocks_minute_at_its_first_line(self) -> None:
        await self.clock_row(100, None, DAY_5)
        await self.clock_row(600, None, DAY_7)  # (after line 1, before line 3)
        kept = await self.keep("is in", "Veldmoor", "3", "1")
        self.assertEqual(kept.learned_game_time, DAY_5)  # (line 1, the first said)

    async def test_no_clock_is_not_known(self) -> None:
        kept = await self.keep("is in", "Veldmoor", "1")
        self.assertIsNone(kept.learned_game_time)

    async def test_a_line_taken_back_after_filing_keeps_the_minute_stored(self) -> None:
        """The cited line was taken back after the claim was read (a person's lines removed): the
        table learned it then all the same, and Keep writes what the card said (#5424). A claim's
        lines are line numbers, so working it out again could read another line."""
        await self.clock_row(100, None, DAY_5)
        await self.claims.propose(
            GUILD_A, self.c, [said("Bram", "went to", "Veldmoor", "dm_said", "1")],
            {"1": 7, "2": 8, "3": 7}, opted_in={7, 8}, prompt_version="p1", model="m1",
            session_started_at=500,
        )  # fmt: skip
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute("DELETE FROM transcript_lines WHERE guild_id = %s", (GUILD_A,))
        (waiting,) = await self.claims.waiting(GUILD_A, self.c, opted_in=EVERYONE)
        done = await self.claims.confirm(GUILD_A, self.c, waiting.id, opted_in={7, 8})
        (kept,) = [r for r in await self.memory.relations(GUILD_A, self.c, include_secret=True)
                   if r.id == done.claim.fact_id]  # fmt: skip
        self.assertEqual(kept.learned_game_time, DAY_5)

    async def test_a_row_from_before_is_worked_out_and_a_lost_line_is_not_known(self) -> None:
        """A waiting row filed before #5424 has no number: Keep works it out from the lines, as
        before, and a line no longer there is not known."""
        await self.clock_row(100, None, DAY_5)
        waiting = await self.filed("1")
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute(
                "UPDATE memory_claims SET learned_game_time = NULL WHERE id = %s", (waiting.id,)
            )
            await conn.execute("DELETE FROM transcript_lines WHERE guild_id = %s", (GUILD_A,))
        done = await self.claims.confirm(GUILD_A, self.c, waiting.id, opted_in={7, 8})
        (kept,) = [r for r in await self.memory.relations(GUILD_A, self.c, include_secret=True)
                   if r.id == done.claim.fact_id]  # fmt: skip
        self.assertIsNone(kept.learned_game_time)

    async def filed(self, *lines: str) -> Any:
        """A waiting visit, as filed (#5424)."""
        await self.claims.propose(
            GUILD_A, self.c, [said("Bram", "went to", "Veldmoor", "dm_said", *lines)],
            {"1": 7, "2": 8, "3": 7}, opted_in={7, 8}, prompt_version="p1", model="m1",
            session_started_at=500,
        )  # fmt: skip
        (waiting,) = await self.claims.waiting(GUILD_A, self.c, opted_in=EVERYONE)
        return waiting

    async def test_a_waiting_visit_stores_the_minute_visit_times_gives(self) -> None:
        await self.clock_row(100, None, DAY_5)
        waiting = await self.filed("1")
        self.assertEqual(waiting.learned_game_time, DAY_5)
        times = await self.claims.visit_times(GUILD_A, self.c, [waiting])
        self.assertEqual(times[waiting.id][0], "Day 5")

    async def test_with_no_clock_or_from_an_import_none_is_stored(self) -> None:
        self.assertIsNone((await self.filed("1")).learned_game_time)
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute("DELETE FROM memory_claims WHERE guild_id = %s", (GUILD_A,))
            await conn.execute(
                "INSERT INTO session_imports (guild_id, campaign_id, session_id, import_id,"
                " file_name, imported_by, imported_at) VALUES (%s, %s, 's500', %s, 'a.txt', 7, 1)",
                (GUILD_A, self.c, new_id()),
            )
        await self.clock_row(100, None, DAY_5)
        self.assertIsNone((await self.filed("1")).learned_game_time)

    async def test_visit_times_prefers_the_stored_minute(self) -> None:
        await self.clock_row(100, None, DAY_5)
        waiting = await self.filed("1")
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute(
                "UPDATE memory_claims SET learned_game_time = %s WHERE id = %s",
                (DAY_7, waiting.id),
            )
        (again,) = await self.claims.waiting(GUILD_A, self.c, opted_in=EVERYONE)
        times = await self.claims.visit_times(GUILD_A, self.c, [again])
        self.assertEqual(times[again.id][0], "Day 7")

    async def test_only_a_waiting_visit_stores_it(self) -> None:
        await self.clock_row(100, None, DAY_5)
        await self.claims.propose(
            GUILD_A, self.c, [said("Bram", "knows", "Kesh", "dm_said", "1")],
            {"1": 7}, opted_in={7, 8}, prompt_version="p1", model="m1", session_started_at=500,
        )  # fmt: skip
        (knows,) = await self.claims.waiting(GUILD_A, self.c, opted_in=EVERYONE)
        self.assertIsNone(knows.learned_game_time)

    async def split_with_wren(self, at: int) -> None:
        """Wren, played by 7, in group 1 from `at` on, group 1's clock at Day 7; together before,
        at Day 5. Speaker 8 plays nobody."""
        wren = await self.memory.add_entity(
            GUILD_A, self.c, name="Wren", type="character", role="player_character",
            played_by=7, status="confirmed", source="dm",
        )  # fmt: skip
        await self.clock_row(100, None, DAY_5)
        await self.clock_row(at, 1, DAY_7)
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute(
                "INSERT INTO game_clock_group_log (guild_id, campaign_id, character_id,"
                " position, at) VALUES (%s, %s, %s, 1, %s)",
                (GUILD_A, self.c, wren.value.id, at),
            )

    async def test_a_split_party_takes_the_speakers_groups_minute(self) -> None:
        await self.split_with_wren(600)
        kept = await self.keep("is in", "Veldmoor", "3")  # (speaker 7, Wren's, at 650)
        self.assertEqual(kept.learned_game_time, DAY_7)

    async def test_only_the_first_lines_own_speaker_decides_the_group(self) -> None:
        """Line 2 (520 s) was said by 8, who plays nobody; line 3 by Wren's player. The first
        line's group can't be told, so it is not known, never Wren's group's minute."""
        await self.split_with_wren(515)
        kept = await self.keep("is in", "Veldmoor", "2", "3")
        self.assertIsNone(kept.learned_game_time)

    async def test_a_split_party_with_no_group_to_tell_is_not_known(self) -> None:
        await self.clock_row(100, None, DAY_5)
        await self.clock_row(600, 1, DAY_7)  # (split, and nobody placed in a group)
        kept = await self.keep("is in", "Veldmoor", "3")
        self.assertIsNone(kept.learned_game_time)

    async def test_an_imported_session_is_not_known(self) -> None:
        """Its lines carry the dates the DM chose: a live clock running then is a coincidence."""
        await self.clock_row(100, None, DAY_5)
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute(
                "INSERT INTO session_imports (guild_id, campaign_id, session_id, import_id,"
                " file_name, imported_by, imported_at) VALUES (%s, %s, 's500', %s, 'a.txt', 7, 1)",
                (GUILD_A, self.c, new_id()),
            )
        kept = await self.keep("is in", "Veldmoor", "1")
        self.assertIsNone(kept.learned_game_time)

    async def test_any_other_kind_keeps_none(self) -> None:
        await self.clock_row(100, None, DAY_5)
        kept = await self.keep("knows", "Kesh", "1")
        self.assertIsNone(kept.learned_game_time)

    async def test_a_places_own_is_in_is_no_visit(self) -> None:
        """Veldmoor is in Icewind Dale: a place's parent, never a visit, so it learns nothing."""
        await self.add("Icewind Dale", type="place")
        await self.clock_row(100, None, DAY_5)
        await self.claims.propose(
            GUILD_A, self.c, [said("Veldmoor", "is in", "Icewind Dale", "dm_said", "1")],
            {"1": 7, "2": 8, "3": 7}, opted_in={7, 8}, prompt_version="p1", model="m1",
            session_started_at=500,
        )  # fmt: skip
        (waiting,) = await self.claims.waiting(GUILD_A, self.c, opted_in=EVERYONE)
        done = await self.claims.confirm(GUILD_A, self.c, waiting.id, opted_in={7, 8})
        (kept,) = [r for r in await self.memory.relations(GUILD_A, self.c, include_secret=True)
                   if r.id == done.claim.fact_id]  # fmt: skip
        self.assertIsNone(kept.learned_game_time)

    async def write(self, subject: str, predicate: str, obj: str, learned: int | None) -> Relation:
        async with self.memory._write(GUILD_A, self.c, "dm") as w:
            relation, _ = await self.memory.add_relation_in(
                w, subject, predicate, obj, confidence=1.0, status=CONFIRMED,
                learned_game_time=learned,
            )  # fmt: skip
        return relation

    async def learned(self, subject: str, predicate: str, obj: str, at: int | None) -> int | None:
        return (await self.write(subject, predicate, obj, at)).learned_game_time

    async def test_the_store_keeps_it_on_a_visit_only(self) -> None:
        dale = await self.add("Icewind Dale", type="place")
        self.assertEqual(await self.learned(self.bram, "located_in", self.town, DAY_5), DAY_5)
        self.assertIsNone(await self.learned(self.town, "located_in", dale, DAY_5))
        self.assertIsNone(await self.learned(self.bram, "knows", self.ally, DAY_5))

    async def test_a_twin_gains_a_time_once_and_keeps_the_first(self) -> None:
        self.assertIsNone(await self.learned(self.bram, "located_in", self.town, None))
        self.assertEqual(await self.learned(self.bram, "located_in", self.town, DAY_5), DAY_5)
        self.assertEqual(await self.learned(self.bram, "located_in", self.town, DAY_7), DAY_5)

    async def test_a_backup_carries_it_and_an_older_one_has_none(self) -> None:
        await self.clock_row(100, None, DAY_5)
        kept = await self.keep("is in", "Veldmoor", "1")
        self.assertEqual(kept.learned_game_time, DAY_5)
        backup = await self.campaigns.export(GUILD_A, self.c)
        rows = [r for r in backup["sections"]["memory"] if r.get("table") == "relation"]
        self.assertEqual([r["learned_game_time"] for r in rows], [DAY_5])
        restored = await self.campaigns.import_backup(
            GUILD_B, decode_backup(encode_backup(backup)), DM
        )
        (copy,) = await self.memory.relations(GUILD_B, restored.id)
        self.assertEqual((copy.learned_game_time, copy.when_words, copy.when_in), (DAY_5, "", ""))
        for r in rows:  # an older file has none of the six
            for column in ("when_words", "when_earliest", "when_latest", "when_from", "when_in",
                           "learned_game_time"):  # fmt: skip
                del r[column]
        claims = [r for r in backup["sections"]["memory"] if r.get("table") == "claim"]
        self.assertTrue(claims)
        for r in claims:  # nor the claim's two
            del r["when_said"], r["when_seen"]
        older = await self.campaigns.import_backup(
            GUILD_B, decode_backup(encode_backup(backup)), DM
        )
        (old_copy,) = await self.memory.relations(GUILD_B, older.id)
        self.assertEqual(
            (old_copy.when_words, old_copy.when_earliest, old_copy.when_latest,
             old_copy.when_from, old_copy.when_in, old_copy.learned_game_time),
            ("", None, None, "", "", None),
        )  # fmt: skip

    async def test_a_file_saying_it_happened_after_it_was_learned_is_refused(self) -> None:
        await self.clock_row(100, None, DAY_5)
        await self.keep("is in", "Veldmoor", "1")
        backup = await self.campaigns.export(GUILD_A, self.c)
        for r in backup["sections"]["memory"]:
            if r.get("table") == "relation":
                r["when_latest"] = DAY_7
        with self.assertRaises(CampaignError):
            await self.campaigns.import_backup(GUILD_B, decode_backup(encode_backup(backup)), DM)


class TheMigration(unittest.IsolatedAsyncioTestCase):
    """0656 on tables holding rows: the defaults, and the database's own checks."""

    NAME = "0656_fact_times"

    async def asyncSetUp(self) -> None:
        if not TEST_URL:
            if REQUIRE_DB:
                self.fail("DMBOT_TEST_DATABASE_URL is needed")
            self.skipTest("set DMBOT_TEST_DATABASE_URL to test the migration")
        self.schema = f"t_{uuid.uuid4().hex[:16]}"
        self.db = await Database.open(
            TEST_URL, schema=self.schema, max_size=2,
            migrations=tuple(m for m in MIGRATIONS if m[0] < self.NAME),
        )  # fmt: skip

    async def asyncTearDown(self) -> None:
        await self.db.close()
        await drop_schema(TEST_URL, self.schema)

    async def test_rows_get_the_defaults_and_the_checks_hold(self) -> None:
        c = (await CampaignStore(self.db).create(GUILD_A, "Frostmaiden", DM)).id
        a, b, rel, claim = new_id(), new_id(), new_id(), new_id()
        async with self.db.guild(GUILD_A) as conn:
            for eid, name in ((a, "Bram"), (b, "Veldmoor")):
                await conn.execute(
                    "INSERT INTO memory_entities (guild_id, campaign_id, id, type, name,"
                    " description, status, source, created_at)"
                    " VALUES (%s, %s, %s, 'npc', %s, '', 'confirmed', 'dm', 1)",
                    (GUILD_A, c, eid, name),
                )
            await conn.execute(
                "INSERT INTO memory_relations (guild_id, campaign_id, id, subject_id, predicate,"
                " object_id, detail, confidence, status, source, mention_ids, secret, created_at,"
                " definition_version) VALUES (%s, %s, %s, %s, 'knows', %s, '', 1.0, 'confirmed',"
                " 'dm', '{}', false, 1, 1)",
                (GUILD_A, c, rel, a, b),
            )
            await conn.execute(
                "INSERT INTO memory_claims (guild_id, campaign_id, id, subject, relationship,"
                " object, how, lines, source, prompt_version, model, status, created_at)"
                " VALUES (%s, %s, %s, 'Bram', 'knows', 'Veldmoor', 'dm_said', '{}', 'extractor',"
                " 'v1', 'm', 'proposed', 1)",
                (GUILD_A, c, claim),
            )
        await self.db.migrate(MIGRATIONS)
        async with self.db.guild(GUILD_A) as conn:
            cur = await conn.execute(
                "SELECT when_words, when_earliest, when_latest, when_from, when_in,"
                " learned_game_time FROM memory_relations WHERE id = %s",
                (rel,),
            )
            self.assertEqual(
                tuple((await cur.fetchone() or {}).values()), ("", None, None, "", "", None)
            )
            cur = await conn.execute(
                "SELECT when_said, when_seen FROM memory_claims WHERE id = %s", (claim,)
            )
            self.assertEqual(tuple((await cur.fetchone() or {}).values()), ("", False))
            await conn.execute(
                "UPDATE memory_relations SET when_latest = 10, learned_game_time = 10"
                " WHERE id = %s",
                (rel,),
            )
        for change in (
            "when_latest = 11, learned_game_time = 10",  # (after it was learned, rule 3)
            "when_earliest = 12, when_latest = 11",  # (ends before it starts)
            "when_latest = NULL, when_earliest = 11",  # (only a start, after it was learned)
            "when_from = 'guessed'",
            "learned_game_time = -1",
        ):
            with self.subTest(change), self.assertRaises(pg_errors.CheckViolation):
                async with self.db.guild(GUILD_A) as conn:
                    await conn.execute(
                        f"UPDATE memory_relations SET {change} WHERE id = %s",
                        (rel,),
                    )
