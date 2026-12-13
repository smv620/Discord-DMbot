"""Migration 0684 (`drop_retired_channels`, #2892) upgrades a database that holds rows.

The migration drops the retired game-time, rules and NPC channels: one table, and eight columns
on three tables. It must keep every row and remove only those things, and the website's delete
door must still exist afterwards, because the migration replaces its function. This plants rows
in the tables it touches as the superuser (row-level security is forced, so a row planted as the
app's role could be hidden), runs the migration, and checks what is left.

Needs `DMBOT_TEST_SUPERUSER_URL` (CI sets it). Without it the test is skipped, like the other
database tests that need one.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import psycopg
from psycopg import sql

from dmbot.db import Database, drop_schema
from dmbot.schema import MIGRATIONS
from tests.pg import REQUIRE_DB, SUPERUSER_URL, TEST_URL, DatabaseTest

MIGRATION = "0684_drop_retired_channels"
GUILD = 1
CAMPAIGN = "c1"
# web_delete_notices.id must be 32 lowercase hex digits (0218's CHECK).
NOTICE = "a" * 32

# (table, column) pairs the migration must remove.
DROPPED_COLUMNS: tuple[tuple[str, str], ...] = (
    ("campaigns", "rules_channel_id"),
    ("campaigns", "npcs_channel_id"),
    ("campaigns", "gametime_channel_id"),
    ("game_clocks", "players_channel_id"),
    ("game_clocks", "players_message_id"),
    ("web_delete_notices", "gametime_channel_id"),
    ("web_delete_notices", "rules_channel_id"),
    ("web_delete_notices", "npcs_channel_id"),
)


def connect(schema: str) -> psycopg.Connection[Any]:
    """A superuser connection that sees the test schema (the app's role would be filtered)."""
    conn = psycopg.connect(SUPERUSER_URL, autocommit=True)
    conn.execute(sql.SQL("SET search_path = {}").format(sql.Identifier(schema)))
    return conn


def plant(schema: str) -> None:
    """One row in each table the migration touches, with the retired channel ids set."""
    with connect(schema) as conn:
        conn.execute(
            "INSERT INTO campaigns (id, guild_id, name, name_key, created_at, target_ruleset,"
            " fallback_ruleset, rules_channel_id, npcs_channel_id, gametime_channel_id,"
            " dm_bot_channel_id) VALUES (%s, %s, 'N', 'n', 0, '2024', '2014', 11, 12, 13, 14)",
            (CAMPAIGN, GUILD),
        )
        conn.execute(
            "INSERT INTO game_clocks (guild_id, campaign_id, minute, last_long_rest, channel_id,"
            " message_id, players_channel_id, players_message_id, updated_at)"
            " VALUES (%s, %s, 0, 0, 5, 6, 21, 22, 1)",
            (GUILD, CAMPAIGN),
        )
        conn.execute(
            "INSERT INTO npcs_channel_messages (guild_id, campaign_id, entry_id, message_id)"
            " VALUES (%s, %s, 'e1', 7)",
            (GUILD, CAMPAIGN),
        )
        conn.execute(
            "INSERT INTO web_delete_notices (guild_id, id, gone_id, campaign_name, by_user_id,"
            " created_at, gametime_channel_id, rules_channel_id, npcs_channel_id,"
            " dm_screen_channel_id) VALUES (%s, %s, %s, 'x', 9, 1, 31, 32, 33, 34)",
            (GUILD, NOTICE, CAMPAIGN),
        )


def count(schema: str, table: str) -> int:
    with connect(schema) as conn:
        row = conn.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table)))
        return int(row.fetchone()[0])  # type: ignore[index]


def column_exists(schema: str, table: str, column: str) -> bool:
    with connect(schema) as conn:
        row = conn.execute(
            "SELECT 1 FROM information_schema.columns"
            " WHERE table_schema = current_schema() AND table_name = %s AND column_name = %s",
            (table, column),
        ).fetchone()
        return row is not None


def value(schema: str, sql_text: str, params: tuple[Any, ...]) -> Any:
    with connect(schema) as conn:
        row = conn.execute(sql_text, params).fetchone()
        return None if row is None else row[0]


class DropRetiredChannels(DatabaseTest):
    async def asyncSetUp(self) -> None:
        if not SUPERUSER_URL:
            if REQUIRE_DB:  # CI must not skip this one quietly
                self.fail("DMBOT_TEST_SUPERUSER_URL is not set but DMBOT_REQUIRE_DB_TESTS=1")
            self.skipTest("set DMBOT_TEST_SUPERUSER_URL to run the migration test")
        await super().asyncSetUp()

    async def upgraded_schema(self) -> str:
        """Builds the schema as it is before 0684, plants rows, then runs the rest of MIGRATIONS."""
        names = [n for n, _ in MIGRATIONS]
        before = MIGRATIONS[: names.index(MIGRATION)]
        await self.db.close()
        await drop_schema(TEST_URL, self.schema)
        schema = f"t_{uuid.uuid4().hex[:16]}"
        self.schema = schema
        self.db = await Database.open(TEST_URL, schema=schema, migrations=before)
        await asyncio.to_thread(plant, schema)
        await self.db.migrate()
        return schema

    async def test_the_rows_survive_and_the_retired_names_are_gone(self) -> None:
        schema = await self.upgraded_schema()
        # The rows are kept: the campaign, its clock and the delete notice are each still one row,
        # and the channel ids that stay are still there.
        self.assertEqual(await asyncio.to_thread(count, schema, "campaigns"), 1)
        self.assertEqual(await asyncio.to_thread(count, schema, "game_clocks"), 1)
        self.assertEqual(await asyncio.to_thread(count, schema, "web_delete_notices"), 1)
        kept = await asyncio.to_thread(
            value,
            schema,
            "SELECT dm_bot_channel_id FROM campaigns WHERE id = %s",
            (CAMPAIGN,),
        )
        self.assertEqual(kept, 14)
        kept_notice = await asyncio.to_thread(
            value,
            schema,
            "SELECT dm_screen_channel_id FROM web_delete_notices WHERE id = %s",
            (NOTICE,),
        )
        self.assertEqual(kept_notice, 34)
        # The table is gone, and so are the eight columns the migration names.
        table = await asyncio.to_thread(
            value, schema, "SELECT to_regclass('npcs_channel_messages')::text", ()
        )
        self.assertIsNone(table)
        for table_name, column in DROPPED_COLUMNS:
            present = await asyncio.to_thread(column_exists, schema, table_name, column)
            self.assertFalse(present, f"{table_name}.{column} is still there")

    async def test_the_delete_door_is_still_there(self) -> None:
        schema = await self.upgraded_schema()
        door = await asyncio.to_thread(
            value,
            schema,
            "SELECT to_regprocedure('dmbot_web_delete_campaign(bigint,text,text)')::text",
            (),
        )
        self.assertIsNotNone(door)
        # The migration replaces the function so it no longer names the three dropped channel
        # columns; with the old definition this check fails.
        body = await asyncio.to_thread(
            value,
            schema,
            "SELECT pg_get_functiondef("
            "to_regprocedure('dmbot_web_delete_campaign(bigint,text,text)'))",
            (),
        )
        for name in ("rules_channel_id", "npcs_channel_id", "gametime_channel_id"):
            self.assertNotIn(name, body)
