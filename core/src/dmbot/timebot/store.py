"""Where a campaign's game clock is kept (#965): one row per campaign, in that campaign's
own server scope, changed only by a DM of the campaign (checked in the same transaction as
the change), carried in backups and deleted with the campaign. See `timebot.clock` for the
arithmetic and docs/PLAN.md, "TimeBot".

While the party is split (#1607) the campaign also has two or three rows in
`game_clock_groups`; `Stored.clock` is then the **picked group's** clock, so everything that
reads or changes "the clock" (the buttons, Undo, combat, the recap) acts on the group the DM
picked without knowing about groups. The row in `game_clocks` keeps the clock from before the
split, which is the clock again at Rejoin.
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from psycopg.types.json import Jsonb

from dmbot.campaigns.models import CampaignError
from dmbot.db import Conn, Database
from dmbot.timebot import calendar as calendar_mod
from dmbot.timebot import clock as game
from dmbot.timebot import marks as marks_mod
from dmbot.timebot import split, stamp
from dmbot.timebot.calendar import Calendar, DayOne
from dmbot.timebot.clock import Clock
from dmbot.timebot.layout import Layout
from dmbot.timebot.marks import Mark
from dmbot.timebot.named_times import NamedTime
from dmbot.timebot.split import Group

log = logging.getLogger(__name__)

NOT_A_DM = "Only this campaign's DMs can use the clock."
DAMAGED = "That backup file's game clock is damaged, so nothing was restored."
NO_CLOCK = "Set the game clock first (⚙️ Manage DMbot, then Game clock)."
NOT_A_PLAYER_CHARACTER = "Only this campaign's player characters can be placed in a group."
BAD_CALENDAR = "That is not a date this calendar has. Check the year, the month and the day."
GONE = "That group is gone. The party may have rejoined, so check the clock message."
NO_MARK_CLOCK = "Set the game clock first, then mark the day."
MOVED_ON = (
    "The clocks have moved on since, so there is nothing to undo. "
    "Use **Rejoin the party** to bring them together."
)


@dataclass(frozen=True, slots=True)
class Stored:
    """A campaign's clock and where its pinned message is (None until it is posted)."""

    clock: Clock
    channel_id: int | None
    message_id: int | None
    # The players' pinned clock in the old game-time channel (#1116). Nothing writes them since
    # #2877 (the clock is a small line in the chat channel); a later migration drops the columns.
    players_channel_id: int | None = None
    players_message_id: int | None = None
    # Split party (#1607): the groups (empty when not split), the position of the one the
    # buttons act on (its clock is `clock`), and whether the two once-per-split lines were said.
    groups: tuple[Group, ...] = ()
    picked: int | None = None
    phrase_told: bool = False
    drift_told: bool = False
    # The campaign's calendar, which words every date the clock says (#5364). Read with the clock
    # so a line is never worded in one calendar and counted in another.
    calendar: Calendar = field(default_factory=Calendar)

    @property
    def split(self) -> bool:
        return bool(self.groups)

    @property
    def picked_group(self) -> Group | None:
        return next((g for g in self.groups if g.position == self.picked), None)


NOT_A_MARK = "That is not a day DMbot can count from."


@dataclass(frozen=True, slots=True)
class MarksChange:
    """What setting or clearing a mark did (#5416): the list before and after, the token the Undo
    carries (it names the list as it now stands, so an Undo made stale by a later change is
    refused), and whether anything changed at all."""

    before: tuple[Mark, ...]
    after: tuple[Mark, ...]
    token: str
    changed: bool = False


def marks_token(text: str) -> str:
    """A short name for a stored list of marks, for an Undo button (a custom id has little room;
    eight hex letters is enough to tell one list from the one a later change left)."""
    return hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()[:8]


@dataclass(frozen=True, slots=True)
class Rejoined:
    """What Rejoin did: the groups it joined, the clock it left, and Undo's token."""

    groups: tuple[Group, ...]
    kept: Group
    clock: Clock
    token: str
    dropped_fights: tuple[str, ...] = ()  # names of other groups that were in a fight


@dataclass(frozen=True, slots=True)
class Restored:
    """A checked backup's clock: the one clock, and the groups if the party was split."""

    clock: Clock
    groups: tuple[Group, ...] = ()
    picked: int | None = None
    # the clock's log (#3091): (position or None, real time, game minute), oldest first
    log: tuple[tuple[int | None, int, int], ...] = ()
    calendar: Calendar = field(default_factory=Calendar)  # (#3091)
    marks: tuple[Mark, ...] = ()  # the DM's marks (#5416); none from a file that had none


def _pack(clock: Clock) -> list[int | None]:
    return [
        clock.minute,
        clock.last_long_rest,
        clock.tired_told_for,
        clock.combat_round,
        clock.combat_secs,
    ]


def _unpack(values: list[Any]) -> Clock:
    minute, rest, tired, round_, secs = values
    return Clock(int(minute), int(rest), tired, round_, int(secs))


def _group(row: dict[str, Any]) -> Group:
    tired = row["tired_told_for"]
    return Group(
        int(row["position"]),
        row["name"],
        Clock(
            int(row["minute"]),
            int(row["last_long_rest"]),
            None if tired is None else int(tired),
            None if row["combat_round"] is None else int(row["combat_round"]),
            int(row["combat_secs"]),
        ),
    )


_GROUP_COLS = "position, name, minute, last_long_rest, tired_told_for, combat_round, combat_secs"


def _stored(row: dict[str, Any]) -> Stored:
    tired = row["tired_told_for"]
    return Stored(
        Clock(
            int(row["minute"]),
            int(row["last_long_rest"]),
            None if tired is None else int(tired),
            None if row["combat_round"] is None else int(row["combat_round"]),
            int(row["combat_secs"]),
        ),
        None if row["channel_id"] is None else int(row["channel_id"]),
        None if row["message_id"] is None else int(row["message_id"]),
        None if row["players_channel_id"] is None else int(row["players_channel_id"]),
        None if row["players_message_id"] is None else int(row["players_message_id"]),
    )


class ClockStore:
    def __init__(self, db: Database, *, clock: Callable[[], float] = time.time) -> None:
        self._db = db
        self._now = clock

    async def get(self, guild_id: int, campaign_id: str) -> Stored | None:
        async with self._db.guild(guild_id) as conn:
            return await self._read(conn, guild_id, campaign_id, lock=False)

    async def change(
        self,
        guild_id: int,
        campaign_id: str,
        user_id: int,
        fn: Callable[[Clock | None], Clock | None],
    ) -> tuple[Clock | None, Clock | None]:
        """`change_named` without the group's name: (before, after)."""
        before, after, _ = await self.change_named(guild_id, campaign_id, user_id, fn)
        return before, after

    async def change_named(
        self,
        guild_id: int,
        campaign_id: str,
        user_id: int,
        fn: Callable[[Clock | None], Clock | None],
        *,
        group: int | None = None,
        ungrouped: bool = False,
        refuse_if_split: bool = False,
    ) -> tuple[Clock | None, Clock | None, Group | None]:
        """Apply `fn` to the campaign's clock (None if not set yet); it returns the new
        clock, or None to change nothing. Only a DM of the campaign may; the row is locked
        for the change, so two presses never lose one. While the party is split the clock is
        the picked group's (#1607), or `group`'s when one is given (an Undo made for one group).
        A `group` that isn't there (the party rejoined since) is a clock that isn't there: `fn`
        gets None. Returns (before, after, the group it acted on or None); the group is read in
        the same transaction as the change, so it is the one that moved. `ungrouped` is for an
        Undo made while the party was one clock: if it is split now there is no such clock to
        change. `refuse_if_split` is for spoken phrases, which move nothing while split; it is
        checked here under the row lock, so a split just made cannot be raced."""
        async with self._db.guild(guild_id) as conn:
            if not await self._is_dm(conn, guild_id, campaign_id, user_id):
                raise CampaignError(NOT_A_DM)
            current = await self._read(conn, guild_id, campaign_id, lock=True)
            acting = current.picked_group if current is not None else None
            if current is not None and current.split and refuse_if_split:
                return current.clock, current.clock, acting
            if ungrouped and current is not None and current.split:
                current, acting = None, None
            if group is not None and current is not None:
                acting = next((g for g in current.groups if g.position == group), None)
                if acting is None:
                    current = None  # the group is gone: there is no such clock to change
            before = None if current is None else (acting.clock if acting else current.clock)
            after = fn(before)
            if after is None:
                return before, before, acting
            if current is not None and acting is not None:
                await self._write_group(conn, guild_id, campaign_id, acting.position, after)
                await conn.execute(
                    "UPDATE game_clocks SET updated_at = %s"
                    " WHERE guild_id = %s AND campaign_id = %s",
                    (int(self._now()), guild_id, campaign_id),
                )
            else:
                await self._write_main(conn, guild_id, campaign_id, after)
            if before is not None and after.minute < before.minute:
                # The clock went back (Undo, or the time set earlier): a timer whose end is
                # ahead again will be said again when the clock passes it. While split, only
                # the picked group's timers (a timer with no group belongs to the first).
                picked = acting.position if acting is not None else None
                await conn.execute(
                    "UPDATE game_effects SET told = FALSE WHERE guild_id = %s AND campaign_id = %s"
                    " AND ends_minute > %s AND told"
                    + ("" if picked is None else " AND COALESCE(group_position, 1) = %s"),
                    (guild_id, campaign_id, after.minute, *(() if picked is None else (picked,))),
                )
            return before, after, acting

    async def _write_main(self, conn: Conn, guild_id: int, campaign_id: str, after: Clock) -> None:
        await conn.execute(
            "INSERT INTO game_clocks (guild_id, campaign_id, minute, last_long_rest,"
            " tired_told_for, combat_round, combat_secs, updated_at)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
            " ON CONFLICT (guild_id, campaign_id) DO UPDATE SET minute = EXCLUDED.minute,"
            " last_long_rest = EXCLUDED.last_long_rest,"
            " tired_told_for = EXCLUDED.tired_told_for,"
            " combat_round = EXCLUDED.combat_round, combat_secs = EXCLUDED.combat_secs,"
            " updated_at = EXCLUDED.updated_at",
            (
                guild_id,
                campaign_id,
                after.minute,
                after.last_long_rest,
                after.tired_told_for,
                after.combat_round,
                after.combat_secs,
                int(self._now()),
            ),
        )

    @staticmethod
    async def _write_group(
        conn: Conn, guild_id: int, campaign_id: str, position: int | None, after: Clock
    ) -> None:
        await conn.execute(
            "UPDATE game_clock_groups SET minute = %s, last_long_rest = %s, tired_told_for = %s,"
            " combat_round = %s, combat_secs = %s"
            " WHERE guild_id = %s AND campaign_id = %s AND position = %s",
            (
                after.minute,
                after.last_long_rest,
                after.tired_told_for,
                after.combat_round,
                after.combat_secs,
                guild_id,
                campaign_id,
                position,
            ),
        )

    async def calendar(self, guild_id: int, campaign_id: str) -> Calendar:
        """The campaign's calendar. Day N when it has none set (or no clock yet)."""
        async with self._db.guild(guild_id) as conn:
            return await self._read_calendar(conn, guild_id, campaign_id)

    @staticmethod
    async def _read_calendar(conn: Conn, guild_id: int, campaign_id: str) -> Calendar:
        cur = await conn.execute(
            "SELECT calendar_kind, calendar_year, calendar_ordinal, calendar_def FROM game_clocks"
            " WHERE guild_id = %s AND campaign_id = %s",
            (guild_id, campaign_id),
        )
        row = await cur.fetchone()
        if row is None or row["calendar_year"] is None:
            return Calendar()
        try:
            if row["calendar_kind"] == calendar_mod.CUSTOM:
                return calendar_mod.custom_from(
                    int(row["calendar_year"]), int(row["calendar_ordinal"]), row["calendar_def"]
                )
            return Calendar(
                str(row["calendar_kind"]),
                DayOne(int(row["calendar_year"]), int(row["calendar_ordinal"])),
            )
        except (ValueError, TypeError):
            # (a date the calendar has not got, e.g. a leap day in a common year, or a damaged
            # definition)
            # A bad calendar must never stop the clock: it reads as plain Day N, and the log says
            # only that it happened (never the definition's words).
            log.warning("A campaign's calendar no longer reads; the clock says Day N")
            return Calendar()

    async def marks(self, guild_id: int, campaign_id: str) -> list[Mark]:
        """The DM's marks for this campaign (#5416), what the parser reads to turn "the 2nd day of
        summer" into a game day. None set, no clock yet, or a value that no longer reads: no marks,
        never an error (a damaged value must not stop the story reading)."""
        async with self._db.guild(guild_id) as conn:
            return (await self._read_marks(conn, guild_id, campaign_id))[0]

    @staticmethod
    async def _read_marks(
        conn: Conn, guild_id: int, campaign_id: str, *, lock: bool = False
    ) -> tuple[list[Mark], str]:
        """(the marks, the stored text) of the campaign's clock row; ([], "") without a row."""
        cur = await conn.execute(
            "SELECT marks FROM game_clocks WHERE guild_id = %s AND campaign_id = %s"
            + (" FOR UPDATE" if lock else ""),
            (guild_id, campaign_id),
        )
        row = await cur.fetchone()
        text = "" if row is None else str(row["marks"])
        found = marks_mod.marks_from_json(text)
        if found is None:
            log.warning("A campaign's marks no longer read; they count as none")
            return [], text
        return found, text

    async def set_mark(
        self, guild_id: int, campaign_id: str, user_id: int, said: NamedTime
    ) -> MarksChange:
        """Mark today as `said` ("the 10th day of summer"): the clock's game day (the picked
        group's while the party is split) is pinned to that place in its cycle. A mark for the same
        cycle and "which one" is replaced. Only a DM of the campaign, and only once it has a game
        clock; the clock row is locked, so the day and the list are read together. While the party
        is split the day is the picked group's (the clock the buttons act on). Returns what changed,
        with the token its Undo carries."""
        async with self._db.guild(guild_id) as conn:
            if not await self._is_dm(conn, guild_id, campaign_id, user_id):
                raise CampaignError(NOT_A_DM)
            current = await self._read(conn, guild_id, campaign_id, lock=True)
            if current is None:
                raise CampaignError(NO_MARK_CLOCK)
            try:
                mark = Mark(game.day_of(current.clock.minute), said)
            except ValueError:
                raise CampaignError(NOT_A_MARK) from None
            before, text = await self._read_marks(conn, guild_id, campaign_id)
            after = [m for m in before if m.key != mark.key] + [mark]
            return await self._write_marks(conn, guild_id, campaign_id, before, text, after)

    async def clear_mark(
        self, guild_id: int, campaign_id: str, user_id: int, key: tuple[str, str]
    ) -> MarksChange:
        """Take away the mark for one cycle and "which one" (the website's Clear). Nothing to
        clear leaves the list as it was (`changed` is False)."""
        async with self._db.guild(guild_id) as conn:
            if not await self._is_dm(conn, guild_id, campaign_id, user_id):
                raise CampaignError(NOT_A_DM)
            if await self._read(conn, guild_id, campaign_id, lock=True) is None:
                raise CampaignError(NO_MARK_CLOCK)
            before, text = await self._read_marks(conn, guild_id, campaign_id)
            after = [m for m in before if m.key != key]
            return await self._write_marks(conn, guild_id, campaign_id, before, text, after)

    async def _write_marks(
        self,
        conn: Conn,
        guild_id: int,
        campaign_id: str,
        before: list[Mark],
        text: str,
        after: list[Mark],
    ) -> MarksChange:
        if after == before:
            return MarksChange(tuple(before), tuple(after), marks_token(text))
        written = marks_mod.marks_to_json(after) if after else ""
        # (the old text, as stored, is what Undo brings back: even a damaged one, so Undo is exact)
        await conn.execute(
            "UPDATE game_clocks SET marks = %s, marks_undo = %s, updated_at = %s"
            " WHERE guild_id = %s AND campaign_id = %s",
            (written, text, int(self._now()), guild_id, campaign_id),
        )
        return MarksChange(tuple(before), tuple(after), marks_token(written), changed=True)

    async def undo_marks(self, guild_id: int, campaign_id: str, user_id: int, token: str) -> bool:
        """Undo the last change of the marks, if nothing has changed them since (`token` is the
        one that change gave). False when something has: the Undo is stale. Only a DM of the
        campaign."""
        async with self._db.guild(guild_id) as conn:
            if not await self._is_dm(conn, guild_id, campaign_id, user_id):
                raise CampaignError(NOT_A_DM)
            cur = await conn.execute(
                "SELECT marks, marks_undo FROM game_clocks"
                " WHERE guild_id = %s AND campaign_id = %s FOR UPDATE",
                (guild_id, campaign_id),
            )
            row = await cur.fetchone()
            if row is None or marks_token(str(row["marks"])) != token or row["marks_undo"] is None:
                return False
            await conn.execute(
                "UPDATE game_clocks SET marks = marks_undo, marks_undo = NULL, updated_at = %s"
                " WHERE guild_id = %s AND campaign_id = %s",
                (int(self._now()), guild_id, campaign_id),
            )
            return True

    async def set_custom_calendar(
        self,
        guild_id: int,
        campaign_id: str,
        user_id: int,
        layout: Layout,
        *,
        year: int,
        name: str,
        day: int | None = None,
        weekday: str | None = None,
    ) -> None:
        """Give the campaign its own calendar (#5364): a checked `Layout` and the date of Day 1 in
        it (a year, a part and a day, and the weekday when it has weekdays). The same rules as
        `set_calendar`: only a DM of the campaign, only once it has a clock, a value the calendar
        has not got is refused with `BAD_CALENDAR`, and a refused value leaves the row as it was.
        Game time is untouched: only the words for its days change."""
        async with self._db.guild(guild_id) as conn:
            if not await self._is_dm(conn, guild_id, campaign_id, user_id):
                raise CampaignError(NOT_A_DM)
            try:
                if not isinstance(layout, Layout):
                    raise ValueError("layout")
                start = layout.start_on(year, name, day, weekday)
                chosen = Calendar(
                    calendar_mod.CUSTOM, layout=layout, layout_start=start
                )  # (checks the start once more, as a file's would be)
            except (ValueError, TypeError, AttributeError):
                raise CampaignError(BAD_CALENDAR) from None
            cur = await conn.execute(
                "UPDATE game_clocks SET calendar_kind = %s, calendar_year = %s,"
                " calendar_ordinal = %s, calendar_def = %s WHERE guild_id = %s"
                " AND campaign_id = %s",
                (
                    calendar_mod.CUSTOM,
                    start.year,
                    start.ordinal,
                    Jsonb(calendar_mod.def_of(chosen)),
                    guild_id,
                    campaign_id,
                ),
            )
            if cur.rowcount == 0:
                raise CampaignError(NO_CLOCK)

    async def set_calendar(
        self,
        guild_id: int,
        campaign_id: str,
        user_id: int,
        kind: str,
        *,
        year: int | None = None,
        name: str | None = None,
        day: int | None = None,
    ) -> None:
        """Choose the campaign's calendar from what a picker gives: `kind` ("days" or "harptos")
        and, for Harptos, the date of Day 1 as a `year`, a month or festival `name` and a `day`
        (none for a festival). Only a DM of the campaign, and only once it has a clock (a calendar
        gives a clock's days their words). Raises CampaignError for any of these, or for a value
        the calendar has not got; a refused value leaves the row as it was."""
        async with self._db.guild(guild_id) as conn:
            if not await self._is_dm(conn, guild_id, campaign_id, user_id):
                raise CampaignError(NOT_A_DM)
            try:
                start: DayOne | None = None
                if kind == calendar_mod.HARPTOS:
                    if year is None or name is None:
                        raise ValueError("day one")
                    start = calendar_mod.day_one(year, name, day)
                chosen = Calendar(kind, start)  # (refuses a kind the calendar has not got)
            except (ValueError, TypeError, AttributeError):
                raise CampaignError(BAD_CALENDAR) from None
            cur = await conn.execute(
                "UPDATE game_clocks SET calendar_kind = %s, calendar_year = %s,"
                " calendar_ordinal = %s, calendar_def = NULL"
                " WHERE guild_id = %s AND campaign_id = %s",
                (
                    chosen.kind,
                    None if start is None else start.year,
                    None if start is None else start.ordinal,
                    guild_id,
                    campaign_id,
                ),
            )
            if cur.rowcount == 0:
                raise CampaignError(NO_CLOCK)

    async def in_combat(self, guild_id: int, campaign_id: str) -> bool:
        """Is this campaign's table in combat? The one question other parts ask (#1127): the
        15-minute sheet reads pause in combat, and FightBot runs only in combat."""
        stored = await self.get(guild_id, campaign_id)
        if stored is None:
            return False
        # (#1607) split: a fight in any group is a fight at the table
        return game.in_combat(stored.clock) or any(game.in_combat(g.clock) for g in stored.groups)

    async def set_message(
        self, guild_id: int, campaign_id: str, channel_id: int, message_id: int
    ) -> None:
        """Remember the pinned clock message so it can be edited in place."""
        async with self._db.guild(guild_id) as conn:
            await conn.execute(
                "UPDATE game_clocks SET channel_id = %s, message_id = %s"
                " WHERE guild_id = %s AND campaign_id = %s",
                (channel_id, message_id, guild_id, campaign_id),
            )

    # ---- the split party (#1607) ---------------------------------------------------------

    async def split(
        self, guild_id: int, campaign_id: str, user_id: int, names: list[str]
    ) -> tuple[Stored, str]:
        """Split the party into the named groups (already checked by `split.check_names`), each
        at the clock's time and last long rest. Returns the new state and Undo's token. Not
        while a fight is on, and not when it is split already."""
        token = secrets.token_hex(4)
        async with self._db.guild(guild_id) as conn:
            current = await self._locked_dm_state(conn, guild_id, campaign_id, user_id)
            if current is None:
                raise CampaignError(NO_CLOCK)
            if current.split:
                raise CampaignError(split.ALREADY_SPLIT)
            if game.in_combat(current.clock):
                raise CampaignError(split.IN_COMBAT)
            groups = split.start(current.clock, names)
            for g in groups:
                await conn.execute(
                    "INSERT INTO game_clock_groups (guild_id, campaign_id, position, name,"
                    " minute, last_long_rest, tired_told_for, combat_round, combat_secs)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, NULL, 0)",
                    (
                        guild_id,
                        campaign_id,
                        g.position,
                        g.name,
                        g.clock.minute,
                        g.clock.last_long_rest,
                        g.clock.tired_told_for,
                    ),
                )
            await conn.execute(
                "UPDATE game_clocks SET picked_group = 1, split_phrase_told = FALSE,"
                " split_drift_told = FALSE, split_undo = %s, updated_at = %s"
                " WHERE guild_id = %s AND campaign_id = %s",
                (Jsonb({"kind": "split", "token": token}), int(self._now()), guild_id, campaign_id),
            )
            stored = await self._read(conn, guild_id, campaign_id, lock=False)
        assert stored is not None
        return stored, token

    async def player_characters(self, guild_id: int, campaign_id: str) -> list[tuple[str, str]]:
        """The current party (`party_record.current_members`, #4537: a character who left is not
        placed), (entry id, name) by name: who the DM can place in a split-party group (§3)."""
        from dmbot.memory import party_record
        from dmbot.memory._changes import Scope

        async with self._db.guild(guild_id) as conn:
            members = await party_record.current_members(Scope(conn, guild_id, campaign_id, 0))
            if not members:
                return []
            cur = await conn.execute(
                "SELECT id, name FROM memory_entities WHERE guild_id = %s AND campaign_id = %s"
                " AND id = ANY(%s) ORDER BY lower(name), id",
                (guild_id, campaign_id, members),
            )
            return [(str(r["id"]), str(r["name"])) for r in await cur.fetchall()]

    async def group_of_user(self, guild_id: int, campaign_id: str, user_id: int) -> int | None:
        """The split-party group this person's player character is in now (its position), or None
        when that cannot be told: not placed, characters in two groups, no character (the DM).
        Never a guess (`stamp.group_of_speakers`)."""
        async with self._db.guild(guild_id) as conn:
            return await stamp.group_of_speakers(
                conn, guild_id, campaign_id, [user_id], int(self._now())
            )

    async def members(self, guild_id: int, campaign_id: str) -> dict[str, int]:
        """The player characters placed in a group right now (character entry id -> group)."""
        async with self._db.guild(guild_id) as conn:
            return await self._current_members(conn, guild_id, campaign_id)

    @staticmethod
    async def _current_members(conn: Conn, guild_id: int, campaign_id: str) -> dict[str, int]:
        cur = await conn.execute(
            "SELECT character_id, position FROM ("
            " SELECT DISTINCT ON (character_id) character_id, position FROM game_clock_group_log"
            " WHERE guild_id = %s AND campaign_id = %s ORDER BY character_id, seq DESC) x"
            " WHERE position IS NOT NULL",
            (guild_id, campaign_id),
        )
        return {str(r["character_id"]): int(r["position"]) for r in await cur.fetchall()}

    async def _write_members(
        self,
        conn: Conn,
        guild_id: int,
        campaign_id: str,
        rows: list[tuple[str, int | None]],
    ) -> None:
        """Append these (character, group or None) rows. A character the campaign no longer has, or
        that is no longer a kept player character, is skipped (its rows went with it or it can no
        longer be placed), so a late Undo cannot fail or place one."""
        if not rows:
            return
        now = int(self._now())
        async with conn.cursor() as cur:
            await cur.executemany(
                "INSERT INTO game_clock_group_log"
                " (guild_id, campaign_id, character_id, position, at)"
                " SELECT %s, %s, e.id, %s, %s FROM memory_entities e"
                " WHERE e.guild_id = %s AND e.campaign_id = %s AND e.id = %s"
                " AND e.type = 'character' AND e.role = 'player_character'"
                " AND e.status = 'confirmed'",
                [(guild_id, campaign_id, p, now, guild_id, campaign_id, c) for c, p in rows],
            )

    async def place_members(
        self, guild_id: int, campaign_id: str, user_id: int, placements: Mapping[str, int | None]
    ) -> dict[str, int]:
        """The DM says who is in which group while the party is split: character entry id -> the
        group's position, or None for "in no group". Only this campaign's confirmed player
        characters, and only groups that exist. A character left out stays as it was, and one
        already there is not written again. Returns who is placed now. CampaignError for anything
        else, and nothing is written."""
        async with self._db.guild(guild_id) as conn:
            current = await self._locked_dm_state(conn, guild_id, campaign_id, user_id)
            if current is None or not current.split:
                raise CampaignError(split.NOT_SPLIT)
            positions = {g.position for g in current.groups}
            if any(p is not None and p not in positions for p in placements.values()):
                raise CampaignError(GONE)
            cur = await conn.execute(
                "SELECT id FROM memory_entities WHERE guild_id = %s AND campaign_id = %s"
                " AND id = ANY(%s) AND type = 'character' AND role = 'player_character'"
                " AND status = 'confirmed'",
                (guild_id, campaign_id, list(placements)),
            )
            if {str(r["id"]) for r in await cur.fetchall()} != set(placements):
                raise CampaignError(NOT_A_PLAYER_CHARACTER)
            # (only the current party is placed, §3: a stale menu can't place one who left, #4537)
            from dmbot.memory import party_record
            from dmbot.memory._changes import Scope

            party = set(await party_record.current_members(Scope(conn, guild_id, campaign_id, 0)))
            if not set(placements) <= party:
                raise CampaignError(NOT_A_PLAYER_CHARACTER)
            before = await self._current_members(conn, guild_id, campaign_id)
            await self._write_members(
                conn,
                guild_id,
                campaign_id,
                [(c, p) for c, p in sorted(placements.items()) if before.get(c) != p],
            )
            return await self._current_members(conn, guild_id, campaign_id)

    async def pick(self, guild_id: int, campaign_id: str, user_id: int, position: int) -> Stored:
        """The buttons act on this group from now on (remembered across restarts)."""
        async with self._db.guild(guild_id) as conn:
            current = await self._locked_dm_state(conn, guild_id, campaign_id, user_id)
            if current is None or not any(g.position == position for g in current.groups):
                raise CampaignError(GONE)
            await conn.execute(
                "UPDATE game_clocks SET picked_group = %s WHERE guild_id = %s AND campaign_id = %s",
                (position, guild_id, campaign_id),
            )
            stored = await self._read(conn, guild_id, campaign_id, lock=False)
        assert stored is not None
        return stored

    async def rejoin(self, guild_id: int, campaign_id: str, user_id: int, keep: int) -> Rejoined:
        """Back to one clock at group `keep`'s time, with the latest long rest any group had.
        Every timer moves with its group's time to the kept time (the same time left). What
        Undo needs is saved with the clock row."""
        token = secrets.token_hex(4)
        async with self._db.guild(guild_id) as conn:
            current = await self._locked_dm_state(conn, guild_id, campaign_id, user_id)
            if current is None or not current.split:
                raise CampaignError(split.NOT_SPLIT)
            kept = next((g for g in current.groups if g.position == keep), None)
            if kept is None:
                raise CampaignError(GONE)
            clock = split.rejoin(current.groups, keep)
            placed = await self._current_members(conn, guild_id, campaign_id)
            main = await self._read_main(conn, guild_id, campaign_id)
            cur = await conn.execute(
                "SELECT number, group_position, ends_minute, told FROM game_effects"
                " WHERE guild_id = %s AND campaign_id = %s FOR UPDATE",
                (guild_id, campaign_id),
            )
            timers = list(await cur.fetchall())
            minutes = {g.position: g.clock.minute for g in current.groups}
            undo_timers: list[list[Any]] = []
            for row in timers:
                at = minutes.get(row["group_position"] or 1, kept.clock.minute)
                ends = split.shifted(int(row["ends_minute"]), at, clock.minute)
                told = bool(row["told"]) and ends <= clock.minute
                undo_timers.append(
                    [row["number"], row["group_position"], int(row["ends_minute"]), row["told"]]
                )
                await conn.execute(
                    "UPDATE game_effects SET ends_minute = %s, told = %s, group_position = NULL"
                    " WHERE guild_id = %s AND campaign_id = %s AND number = %s",
                    (ends, told, guild_id, campaign_id, row["number"]),
                )
            snapshot = {
                "kind": "rejoin",
                "token": token,
                "after": _pack(clock),
                "main": _pack(main),
                "groups": [[g.position, g.name, *_pack(g.clock)] for g in current.groups],
                "picked": current.picked,
                "phrase": current.phrase_told,
                "drift": current.drift_told,
                "timers": undo_timers,
                "members": sorted(placed.items()),
            }
            await self._write_members(
                conn, guild_id, campaign_id, [(c, None) for c in sorted(placed)]
            )  # (the groups end: nobody is in one now)
            await conn.execute(
                "DELETE FROM game_clock_groups WHERE guild_id = %s AND campaign_id = %s",
                (guild_id, campaign_id),
            )
            await self._write_main(conn, guild_id, campaign_id, clock)
            await conn.execute(
                "UPDATE game_clocks SET picked_group = NULL, split_phrase_told = FALSE,"
                " split_drift_told = FALSE, split_undo = %s WHERE guild_id = %s"
                " AND campaign_id = %s",
                (Jsonb(snapshot), guild_id, campaign_id),
            )
        fights = tuple(
            g.name for g in current.groups if g.position != keep and game.in_combat(g.clock)
        )
        return Rejoined(current.groups, kept, clock, token, fights)

    async def undo_split(self, guild_id: int, campaign_id: str, user_id: int, token: str) -> bool:
        """Take a split back, if it is the last split or rejoin and no group's clock has moved
        since. False when it can't be undone (said in plain words by the caller)."""
        async with self._db.guild(guild_id) as conn:
            current = await self._locked_dm_state(conn, guild_id, campaign_id, user_id)
            if current is None or not current.split:
                return False
            saved = await self._saved_undo(conn, guild_id, campaign_id)
            if saved is None or saved.get("kind") != "split" or saved.get("token") != token:
                return False
            main = await self._read_main(conn, guild_id, campaign_id)
            if any(
                g.clock.minute != main.minute
                or g.clock.last_long_rest != main.last_long_rest
                or game.in_combat(g.clock)  # (a fight would be lost)
                for g in current.groups
            ):
                return False  # a group moved on: Undo would lose that
            placed = await self._current_members(conn, guild_id, campaign_id)
            await self._write_members(
                conn, guild_id, campaign_id, [(c, None) for c in sorted(placed)]
            )
            await conn.execute(
                "DELETE FROM game_clock_groups WHERE guild_id = %s AND campaign_id = %s",
                (guild_id, campaign_id),
            )
            await conn.execute(
                "UPDATE game_effects SET group_position = NULL"
                " WHERE guild_id = %s AND campaign_id = %s",
                (guild_id, campaign_id),
            )
            await conn.execute(
                "UPDATE game_clocks SET picked_group = NULL, split_phrase_told = FALSE,"
                " split_drift_told = FALSE, split_undo = NULL WHERE guild_id = %s"
                " AND campaign_id = %s",
                (guild_id, campaign_id),
            )
        return True

    async def undo_rejoin(self, guild_id: int, campaign_id: str, user_id: int, token: str) -> bool:
        """Take a rejoin back, if it is the last split or rejoin and the clock is still where
        it left it: the groups, their times and their timers come back."""
        async with self._db.guild(guild_id) as conn:
            current = await self._locked_dm_state(conn, guild_id, campaign_id, user_id)
            if current is None or current.split:
                return False
            saved = await self._saved_undo(conn, guild_id, campaign_id)
            if saved is None or saved.get("kind") != "rejoin" or saved.get("token") != token:
                return False
            if _pack(current.clock) != saved["after"]:
                return False  # the clock moved since
            for position, name, *clock in saved["groups"]:
                group = Group(int(position), name, _unpack(clock))
                await conn.execute(
                    "INSERT INTO game_clock_groups (guild_id, campaign_id, position, name,"
                    " minute, last_long_rest, tired_told_for, combat_round, combat_secs)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        guild_id,
                        campaign_id,
                        group.position,
                        group.name,
                        group.clock.minute,
                        group.clock.last_long_rest,
                        group.clock.tired_told_for,
                        group.clock.combat_round,
                        group.clock.combat_secs,
                    ),
                )
            # A timer started after the rejoin counts on the first group now; keep its time left.
            first = next((g for g in saved["groups"] if g[0] == 1), None)
            known = {row[0] for row in saved["timers"]}
            if first is not None:
                shift = int(first[2]) - current.clock.minute
                await conn.execute(
                    "UPDATE game_effects SET ends_minute = LEAST(%s, GREATEST(0, ends_minute + %s))"
                    " WHERE guild_id = %s AND campaign_id = %s AND NOT (number = ANY(%s))",
                    (game.MAX_MINUTE, shift, guild_id, campaign_id, list(known)),
                )
            for number, group_position, ends, told in saved["timers"]:
                await conn.execute(
                    "UPDATE game_effects SET group_position = %s, ends_minute = %s, told = %s"
                    " WHERE guild_id = %s AND campaign_id = %s AND number = %s",
                    (group_position, ends, told, guild_id, campaign_id, number),
                )
            await self._write_main(conn, guild_id, campaign_id, _unpack(saved["main"]))
            await self._write_members(
                conn,
                guild_id,
                campaign_id,
                [(str(c), int(p)) for c, p in saved.get("members", [])],
            )  # (the placements the rejoin closed)
            await conn.execute(
                "UPDATE game_clocks SET picked_group = %s, split_phrase_told = %s,"
                " split_drift_told = %s, split_undo = NULL WHERE guild_id = %s"
                " AND campaign_id = %s",
                (
                    saved["picked"],
                    bool(saved["phrase"]),
                    bool(saved["drift"]),
                    guild_id,
                    campaign_id,
                ),
            )
        return True

    async def claim_phrase_notice(self, guild_id: int, campaign_id: str) -> bool:
        """True once per split: the party is split and the "I didn't move the clock" line has
        not been said yet. Marked in the same statement, so two phrases say it once."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "UPDATE game_clocks SET split_phrase_told = TRUE WHERE guild_id = %s"
                " AND campaign_id = %s AND picked_group IS NOT NULL AND NOT split_phrase_told"
                " RETURNING 1 AS ok",
                (guild_id, campaign_id),
            )
            return await cur.fetchone() is not None

    async def claim_drift(self, guild_id: int, campaign_id: str) -> str | None:
        """The "Tower is 9 hours ahead of Camp." line, once per split, when one group is more
        than 8 game hours ahead of another; None otherwise. A reminder, never a block."""
        async with self._db.guild(guild_id) as conn:
            current = await self._read(conn, guild_id, campaign_id, lock=True)
            if current is None or not current.split or current.drift_told:
                return None
            found = split.drift(current.groups)
            if found is None:
                return None
            await conn.execute(
                "UPDATE game_clocks SET split_drift_told = TRUE"
                " WHERE guild_id = %s AND campaign_id = %s",
                (guild_id, campaign_id),
            )
            return split.drift_line(found)

    async def _locked_dm_state(
        self, conn: Conn, guild_id: int, campaign_id: str, user_id: int
    ) -> Stored | None:
        """The state with the clock row locked, after checking the person is a DM."""
        if not await self._is_dm(conn, guild_id, campaign_id, user_id):
            raise CampaignError(NOT_A_DM)
        return await self._read(conn, guild_id, campaign_id, lock=True)

    @staticmethod
    async def _saved_undo(conn: Conn, guild_id: int, campaign_id: str) -> dict[str, Any] | None:
        cur = await conn.execute(
            "SELECT split_undo FROM game_clocks WHERE guild_id = %s AND campaign_id = %s",
            (guild_id, campaign_id),
        )
        row = await cur.fetchone()
        saved = None if row is None else row["split_undo"]
        return saved if isinstance(saved, dict) else None

    @staticmethod
    async def _is_dm(conn: Conn, guild_id: int, campaign_id: str, user_id: int) -> bool:
        cur = await conn.execute(
            "SELECT 1 FROM campaign_dms WHERE guild_id = %s AND campaign_id = %s AND user_id = %s",
            (guild_id, campaign_id, user_id),
        )
        return await cur.fetchone() is not None

    @staticmethod
    async def _read_main(conn: Conn, guild_id: int, campaign_id: str) -> Clock:
        """The clock row itself: the clock from before a split (the one buttons act on is
        `Stored.clock`, which is a group's while split)."""
        cur = await conn.execute(
            "SELECT minute, last_long_rest, tired_told_for, combat_round, combat_secs"
            " FROM game_clocks WHERE guild_id = %s AND campaign_id = %s",
            (guild_id, campaign_id),
        )
        row = await cur.fetchone()
        assert row is not None
        tired = row["tired_told_for"]
        return Clock(
            int(row["minute"]),
            int(row["last_long_rest"]),
            None if tired is None else int(tired),
            None if row["combat_round"] is None else int(row["combat_round"]),
            int(row["combat_secs"]),
        )

    @staticmethod
    async def _read(conn: Conn, guild_id: int, campaign_id: str, *, lock: bool) -> Stored | None:
        cur = await conn.execute(
            "SELECT minute, last_long_rest, tired_told_for, combat_round, combat_secs,"
            " channel_id, message_id, players_channel_id, players_message_id,"
            " picked_group, split_phrase_told, split_drift_told"
            " FROM game_clocks WHERE guild_id = %s AND campaign_id = %s"
            + (" FOR UPDATE" if lock else ""),
            (guild_id, campaign_id),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        stored = replace(
            _stored(row), calendar=await ClockStore._read_calendar(conn, guild_id, campaign_id)
        )
        if row["picked_group"] is None:
            return stored
        cur = await conn.execute(
            f"SELECT {_GROUP_COLS} FROM game_clock_groups"
            " WHERE guild_id = %s AND campaign_id = %s ORDER BY position",
            (guild_id, campaign_id),
        )
        groups = tuple(_group(r) for r in await cur.fetchall())
        picked = next((g for g in groups if g.position == row["picked_group"]), None)
        if picked is None:  # (a picked group that isn't there: treat the party as not split)
            return stored
        return replace(
            stored,
            clock=picked.clock,
            groups=groups,
            picked=picked.position,
            phrase_told=bool(row["split_phrase_told"]),
            drift_told=bool(row["split_drift_told"]),
        )


class ClockSection:
    """The game clock in campaign backups (an `ExportSection`). No message ids: they mean
    nothing in another server. A backup from before the clock existed has no rows. While the
    party is split (#1607) the backup also carries the groups (position, name, time, last
    long rest) and which one was picked; a backup from before that has none and means one
    clock."""

    name = "game_clock"
    _KEYS = frozenset({"minute", "last_long_rest"})
    _OPTIONAL = frozenset({"groups", "picked", "log", "calendar", "marks"})
    _CALENDAR_KEYS = frozenset({"kind", "year", "ordinal"})
    _CUSTOM_KEYS = _CALENDAR_KEYS | {"def"}  # (a campaign's own calendar, #5364)
    _LOG_KEYS = frozenset({"position", "at", "minute"})
    # A clock changes a few hundred times a session, so this is far above any real log. DMbot
    # writes its backups without a cap, so a longer one is loaded too: only the newest rows are
    # kept, and the oldest moments then read as "not known" (never a refused backup).
    _LOG_MAX = 200_000
    _GROUP_KEYS = frozenset({"position", "name", "minute", "last_long_rest"})

    async def dump(self, conn: Conn, guild_id: int, campaign_id: str) -> list[Any]:
        stored = await ClockStore._read(conn, guild_id, campaign_id, lock=False)
        if stored is None:
            return []
        main = await ClockStore._read_main(conn, guild_id, campaign_id)
        row: dict[str, Any] = {"minute": main.minute, "last_long_rest": main.last_long_rest}
        if stored.split:
            row["groups"] = [
                {
                    "position": g.position,
                    "name": g.name,
                    "minute": g.clock.minute,
                    "last_long_rest": g.clock.last_long_rest,
                }
                for g in stored.groups
            ]
            row["picked"] = stored.picked
        cur = await conn.execute(
            "SELECT position, at, minute FROM game_clock_log"
            " WHERE guild_id = %s AND campaign_id = %s ORDER BY seq",
            (guild_id, campaign_id),
        )
        log = [
            {"position": r["position"], "at": int(r["at"]), "minute": int(r["minute"])}
            for r in await cur.fetchall()
        ]
        if log:
            row["log"] = log
        calendar = await ClockStore._read_calendar(conn, guild_id, campaign_id)
        if calendar.start is not None:  # (Day N with no date is what a file without one means)
            row["calendar"] = {
                "kind": calendar.kind,
                "year": calendar.start.year,
                "ordinal": calendar.start.ordinal,
            }
        elif calendar.layout_start is not None:  # (a campaign's own calendar, #5364)
            row["calendar"] = {
                "kind": calendar.kind,
                "year": calendar.layout_start.year,
                "ordinal": calendar.layout_start.ordinal,
                "def": calendar_mod.def_of(calendar),
            }
        text = (await ClockStore._read_marks(conn, guild_id, campaign_id))[1]
        if text and marks_mod.marks_from_json(text):
            row["marks"] = json.loads(text)  # (the DM's marks go with the campaign, #5416)
        return [row]

    def check(self, rows: list[Any]) -> Restored | None:
        if not rows:
            return None
        if len(rows) != 1 or not isinstance(rows[0], dict):
            raise CampaignError(DAMAGED)
        row = rows[0]
        if not set(row) >= self._KEYS or set(row) - self._KEYS - self._OPTIONAL:
            raise CampaignError(DAMAGED)
        clock = self._clock(row)
        groups = self._groups(row.get("groups", []))
        picked = row.get("picked")
        if groups:
            if type(picked) is not int or picked not in {g.position for g in groups}:
                raise CampaignError(DAMAGED)
        elif "picked" in row:
            raise CampaignError(DAMAGED)
        return Restored(
            Clock(clock[0], clock[1], None),
            groups,
            picked,
            self._log(row.get("log", [])),
            self._calendar(row.get("calendar")),
            self._marks(row.get("marks")),
        )

    @staticmethod
    def _marks(raw: Any) -> tuple[Mark, ...]:
        """The DM's marks from a file: none from a file that had none, and a list that no longer
        reads counts as none, as it does on the clock (never a refused backup for it)."""
        if raw is None:
            return ()
        if not isinstance(raw, list):
            raise CampaignError(DAMAGED)
        found = marks_mod.marks_from_json(json.dumps(raw)) or []
        if (
            len(marks_mod.marks_to_json(found)) > 1_400
        ):  # (under the column's 2,000: none, not a refusal)
            return ()
        return tuple(found)

    def _calendar(self, raw: Any) -> Calendar:
        """The calendar from a file: none (Day N), or a kind and the date of Day 1 as numbers, and
        for a campaign's own calendar its definition. A backup from before custom calendars has
        none of these, and loads as it always did."""
        if raw is None:
            return Calendar()
        if not isinstance(raw, dict):
            raise CampaignError(DAMAGED)
        custom = raw.get("kind") == calendar_mod.CUSTOM
        if set(raw) != (self._CUSTOM_KEYS if custom else self._CALENDAR_KEYS):
            raise CampaignError(DAMAGED)
        kind, year, ordinal = raw["kind"], raw["year"], raw["ordinal"]
        if type(year) is not int or type(ordinal) is not int or not isinstance(kind, str):
            raise CampaignError(DAMAGED)
        try:
            if custom:
                return calendar_mod.custom_from(year, ordinal, raw["def"])
            return Calendar(kind, DayOne(year, ordinal))
        except (ValueError, TypeError):
            raise CampaignError(DAMAGED) from None

    @staticmethod
    def _clock(row: dict[str, Any]) -> tuple[int, int]:
        minute, rest = row["minute"], row["last_long_rest"]
        for value in (minute, rest):
            if type(value) is not int or not 0 <= value <= game.MAX_MINUTE:
                raise CampaignError(DAMAGED)
        if rest > minute:  # a rest can't be in the future
            raise CampaignError(DAMAGED)
        return minute, rest

    def _log(self, raw: Any) -> tuple[tuple[int | None, int, int], ...]:
        """The clock's log from a file: numbers only, each in range, in order."""
        if not isinstance(raw, list):
            raise CampaignError(DAMAGED)
        out: list[tuple[int | None, int, int]] = []
        for item in raw:
            if not isinstance(item, dict) or set(item) != self._LOG_KEYS:
                raise CampaignError(DAMAGED)
            position, at, minute = item["position"], item["at"], item["minute"]
            if position is not None and (
                type(position) is not int or not 1 <= position <= split.MAX_GROUPS
            ):
                raise CampaignError(DAMAGED)
            if type(at) is not int or not 0 < at <= 4_102_444_800:  # (before the year 2100)
                raise CampaignError(DAMAGED)
            if type(minute) is not int or not 0 <= minute <= game.MAX_MINUTE:
                raise CampaignError(DAMAGED)
            out.append((position, at, minute))
        return tuple(out[-self._LOG_MAX :])

    def _groups(self, raw: Any) -> tuple[Group, ...]:
        if not isinstance(raw, list) or len(raw) == 1 or len(raw) > split.MAX_GROUPS:
            raise CampaignError(DAMAGED)
        out: list[Group] = []
        for item in raw:
            if not isinstance(item, dict) or set(item) != self._GROUP_KEYS:
                raise CampaignError(DAMAGED)
            position, name = item["position"], item["name"]
            if type(position) is not int or not 1 <= position <= split.MAX_GROUPS:
                raise CampaignError(DAMAGED)
            if not isinstance(name, str) or not name or split.clean_name(name) != name:
                raise CampaignError(DAMAGED)
            minute, rest = self._clock(item)
            out.append(Group(position, name, Clock(minute, rest, None)))
        if len({g.position for g in out}) != len(out):
            raise CampaignError(DAMAGED)
        if len({g.name.casefold() for g in out}) != len(out):
            raise CampaignError(DAMAGED)
        return tuple(sorted(out, key=lambda g: g.position))

    async def load(self, conn: Conn, guild_id: int, campaign_id: str, rows: Any) -> None:
        restored = rows if isinstance(rows, Restored) or rows is None else self.check(rows)
        if restored is None:
            return
        clock = restored.clock
        await conn.execute(
            "INSERT INTO game_clocks (guild_id, campaign_id, minute, last_long_rest,"
            " tired_told_for, updated_at) VALUES (%s, %s, %s, %s, NULL, %s)"
            " ON CONFLICT (guild_id, campaign_id) DO UPDATE SET minute = EXCLUDED.minute,"
            " last_long_rest = EXCLUDED.last_long_rest, tired_told_for = NULL,"
            " combat_round = NULL, combat_secs = 0,"  # a restored campaign starts out of combat
            " channel_id = NULL, message_id = NULL, players_channel_id = NULL,"
            " players_message_id = NULL, picked_group = NULL, split_phrase_told = FALSE,"
            " split_drift_told = FALSE, split_undo = NULL, updated_at = EXCLUDED.updated_at",
            (guild_id, campaign_id, clock.minute, clock.last_long_rest, int(time.time())),
        )
        calendar = restored.calendar
        start = calendar.start
        year: int | None = None
        ordinal: int | None = None
        if calendar.layout_start is not None:  # (a campaign's own calendar, #5364)
            year, ordinal = calendar.layout_start.year, calendar.layout_start.ordinal
        elif start is not None:
            year, ordinal = start.year, start.ordinal
        await conn.execute(
            "UPDATE game_clocks SET calendar_kind = %s, calendar_year = %s, calendar_ordinal = %s,"
            " calendar_def = %s WHERE guild_id = %s AND campaign_id = %s",
            (
                calendar.kind,
                year,
                ordinal,
                Jsonb(calendar_mod.def_of(calendar))
                if calendar.kind == calendar_mod.CUSTOM
                else None,
                guild_id,
                campaign_id,
            ),
        )
        await conn.execute(
            "UPDATE game_clocks SET marks = %s, marks_undo = NULL WHERE guild_id = %s"
            " AND campaign_id = %s",
            (
                marks_mod.marks_to_json(restored.marks) if restored.marks else "",
                guild_id,
                campaign_id,
            ),
        )
        await conn.execute(
            "DELETE FROM game_clock_groups WHERE guild_id = %s AND campaign_id = %s",
            (guild_id, campaign_id),
        )
        for g in restored.groups:
            await conn.execute(
                "INSERT INTO game_clock_groups (guild_id, campaign_id, position, name, minute,"
                " last_long_rest, tired_told_for, combat_round, combat_secs)"
                " VALUES (%s, %s, %s, %s, %s, %s, NULL, NULL, 0)",
                (
                    guild_id,
                    campaign_id,
                    g.position,
                    g.name,
                    g.clock.minute,
                    g.clock.last_long_rest,
                ),
            )
        if restored.groups:
            await conn.execute(
                "UPDATE game_clocks SET picked_group = %s WHERE guild_id = %s AND campaign_id = %s",
                (restored.picked, guild_id, campaign_id),
            )
        # The inserts above logged "now" for each clock (the log is a trigger's); a restored
        # campaign keeps the file's own log, or none from a file that had none.
        await conn.execute(
            "DELETE FROM game_clock_log WHERE guild_id = %s AND campaign_id = %s",
            (guild_id, campaign_id),
        )
        if restored.log:
            async with conn.cursor() as cur:
                await cur.executemany(
                    "INSERT INTO game_clock_log (guild_id, campaign_id, position, at, minute)"
                    " VALUES (%s, %s, %s, %s, %s)",
                    [(guild_id, campaign_id, p, at, m) for p, at, m in restored.log],
                )

    async def clear(self, conn: Conn, guild_id: int, campaign_id: str) -> None:
        # (The groups go with the campaign anyway; cleared here so a replace starts clean.)
        await conn.execute(
            "DELETE FROM game_clock_log WHERE guild_id = %s AND campaign_id = %s",
            (guild_id, campaign_id),
        )
        await conn.execute(
            "DELETE FROM game_clock_groups WHERE guild_id = %s AND campaign_id = %s",
            (guild_id, campaign_id),
        )
        await conn.execute(
            "DELETE FROM game_clocks WHERE guild_id = %s AND campaign_id = %s",
            (guild_id, campaign_id),
        )
