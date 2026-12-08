"""Campaign memory in campaign backups (an `ExportSection`).

Left out: the change log (a restored campaign starts a fresh undo history) and mentions
("this word in this line meant Belleros"), which are by far the largest part and are
rebuilt as new sessions are transcribed. Each row carries a `table` tag; rows from the
file are untrusted and fully checked before anything is written.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import traceback
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from psycopg import errors as pg_errors
from psycopg import sql
from psycopg.types.json import Jsonb

from dmbot import lineage
from dmbot.campaigns.models import CampaignError
from dmbot.db import Conn
from dmbot.maps import weather_note
from dmbot.memory import (
    beliefs,
    biases,
    evidence,
    map_facts,
    notify,
    place_levels,
    place_peoples,
    route_length,
    route_words,
    sheets,
    thread_parts,
    whereabouts,
)
from dmbot.memory import description_from as dfrom
from dmbot.memory import threads as threads_mod
from dmbot.memory import unnamed as unnamed_mod
from dmbot.memory._changes import (
    ALIAS_KNOWERS,
    ALIASES,
    ATTITUDES,
    BELIEFS,
    CLAIMS,
    CORRECTIONS,
    CULTURES,
    ENTITIES,
    EVIDENCE,
    FLAGS,
    IMPRESSIONS,
    KNOWERS,
    MAP_FACTS,
    PARTY_SPANS,
    PERSPECTIVES,
    PREDICATES,
    RELATIONS,
    RULE_LINKS,
    SHEETS,
    STATES,
    STORY_LANGUAGES,
    THREAD_GUESSES,
    THREAD_PARTS,
    TOLD,
    TYPES,
    WEATHER_NOTES,
    Table,
    row_of,
    scoped_select,
)
from dmbot.memory.checks import FLAG_KINDS
from dmbot.memory.models import (
    ALIAS_KINDS,
    BELIEF_STATUSES,
    CHANGE_KINDS,
    CLAIM_STATUSES,
    CONDITIONS,
    DESCRIPTION_MAX,
    DETAIL_MAX,
    END_REASONS,
    ENTITY_STATUSES,
    EVIDENCE_ID_MAX,
    EVIDENCE_MAX,
    FIX,
    GIVEN_BY,
    HOWS,
    KEEP,
    KNOWS_HOWS,
    LIE_STATUSES,
    LINE_REF_MAX,
    LINK_EDITIONS,
    LINK_KINDS,
    LINK_SOURCE_MAX,
    LIST_MAX,
    NAME_MAX,
    PERSPECTIVE_KINDS,
    PLAYER_CHARACTER,
    PLAYERS_TEXT_MAX,
    ROLES,
    SOURCES,
    STORY_LANGUAGE_MAX,
    THREAD_STATES,
    THREAD_TYPES,
    UPLOAD_KINDS,
    WHEN_FROMS,
    WHEN_WORDS_MAX,
    is_id,
    lookup_key,
    name_key,
    new_id,
    when_fits,
)
from dmbot.memory.ontology import (
    ACTIVE,
    CORE_PREDICATES,
    CORE_TYPES,
    DEPRECATED,
    LABEL_MAX,
    MIGRATED_KINDS,
    Ontology,
    PredicateTerm,
    TypeTerm,
    conditions_for,
    god_is_an_npc,
)
from dmbot.memory.sounds import sound_codes
from dmbot.memory.voice import split_effect_note
from dmbot.timebot.named_times import NamedTime

log = logging.getLogger(__name__)

DAMAGED = "This backup file is damaged (bad campaign memory entry)."
INT64_MAX = 2**63 - 1

# Tag in the file → table, in load order (anything a row links to comes first).
_TAGS: dict[str, Table] = {
    "type": TYPES,
    "predicate": PREDICATES,
    "entity": ENTITIES,
    "rule_link": RULE_LINKS,
    "story_language": STORY_LANGUAGES,  # a character's languages from the story (#4229)
    "culture": CULTURES,  # the campaign's named cultures (#4257 slice 3b), before their rows
    "thread_part": THREAD_PARTS,  # a story thread's parts (#4471), after its entries
    "party_span": PARTY_SPANS,  # who was in the party when (#4537), after its characters
    "state": STATES,
    "claim": CLAIMS,
    "alias": ALIASES,
    "relation": RELATIONS,
    # a place's land, climate and who rules it (#4256), after the connections since a road's
    # condition names one (#4258)
    "map_fact": MAP_FACTS,
    "weather_note": WEATHER_NOTES,  # the weather noted for a place (#4748), after its climate
    "perspective": PERSPECTIVES,  # who holds beliefs (#2409)
    "alias_knower": ALIAS_KNOWERS,  # which characters know an other name (#2935)
    "knower": KNOWERS,  # which characters know each statement (#2995)
    "told": TOLD,  # which character was told an other name is an entry (#3089)
    "belief": BELIEFS,
    "evidence": EVIDENCE,  # what a connection or belief stands on (#2662)
    "thread_guess": THREAD_GUESSES,  # which mystery a table's guess is about (#4655), after both
    "impression": IMPRESSIONS,
    "attitude": ATTITUDES,
    "correction": CORRECTIONS,
    "flag": FLAGS,
    "sheet": SHEETS,
}

_TEXT_LIMITS = {
    "label": LABEL_MAX,
    "description": DESCRIPTION_MAX,
    "reason": DESCRIPTION_MAX,
    "name": NAME_MAX,
    "text": NAME_MAX,
    "said_as": 80,
    "key": NAME_MAX,
    "heard": NAME_MAX,
    "heard_key": NAME_MAX,
    "detail": DETAIL_MAX,
    "line_ref": LINE_REF_MAX,
    "parent": 40,
    "inverse_label": LABEL_MAX,
    "rules_source": LINK_SOURCE_MAX,
    "name_key": STORY_LANGUAGE_MAX,  # (a story language's key, #4229)
    "replaced_by": 40,
    "type": 40,
    "predicate": 40,
    "subject": NAME_MAX,
    "relationship": NAME_MAX,
    "object": NAME_MAX,
    "details": DETAIL_MAX,
    "prompt_version": 40,
    "model": 80,
    "unnamed_role": 40,  # a person the story never names (#2790)
    "unnamed_what": NAME_MAX,
    "players_text": PLAYERS_TEXT_MAX,  # the players' line for an entry (#2967)
    "decided": 60,  # how a pronoun was settled (#2790): fixed words and a number
    "length_words": route_length.WORDS_MAX,  # a route's stated length, its own words (#4255)
    # when a fact happened, in the story's words, and the reader's (#5362)
    "when_words": WHEN_WORDS_MAX,
    "when_said": WHEN_WORDS_MAX,
}
_CHOICES: dict[str, Sequence[str]] = {
    "status": (
        *ENTITY_STATUSES,
        ACTIVE,
        DEPRECATED,
        "open",
        "resolved",
        *CLAIM_STATUSES,
        *BELIEF_STATUSES,
        "read",  # (a bias DMbot read, waiting in World notes, #4229; each table's CHECK holds it)
    ),
    "how": HOWS,
    "knows_how": KNOWS_HOWS,
    "route_state": route_words.STATES,  # (a route's state, #4173 slice 6d)
    "toward_lineage": tuple(place_peoples.LINEAGES),  # (a bias toward a lineage, #4229 slice 4)
    "end_reason": (*END_REASONS, whereabouts.MOVED),  # (a move, #4173 slice 5)
    "hand_over": ("", *END_REASONS),  # (a kept hand-over, #4170; "" for any other)
    "when_from": WHEN_FROMS,  # (who said when a fact happened, #5362; "" for none)
    "place_level": place_levels.LEVELS,
    "place_level_from": place_levels.FROM,
    "form": place_levels.FORMS,  # a place's form (#4173 slice 6a)
    "form_from": place_levels.FROM,
    "description_from": dfrom.ORDER,  # (where a description's words came from, #5333)
    "description_upload_kind": tuple(sorted(UPLOAD_KINDS)),
    "length_unit": route_length.UNITS,  # (a route's stated length, #4255)
    "length_from": place_levels.FROM,
    "setting_from": (*place_levels.FROM, "declined"),  # who made it the setting (#4173 slice 2b)
    "kind": (*ALIAS_KINDS, *FLAG_KINDS, *LINK_KINDS, *PERSPECTIVE_KINDS),
    "condition": (*CONDITIONS, *THREAD_STATES),
    "role": ROLES,
    "edition": LINK_EDITIONS,
    "given_by": GIVEN_BY,  # who gave a story language (#4229)
    "action": (FIX, KEEP),
    "source": SOURCES,
    "change_kind": CHANGE_KINDS,
}
_IDS = {"id", "entity_id", "fact_id", "merged_into", "used_by", "subject_id", "object_id",
        "character_id",
        "relation_id", "other_id", "from_set", "viewer_id", "holder_id", "toward_id",
        "perspective_id", "manipulated_by", "unnamed_anchor", "alias_id",
        "via_alias_id", "derived_from", "subject_picked", "object_picked",
        "toward_culture_id"}  # fmt: skip
_INTS = {"played_by", "speaker_id", "session_started_at", "decided_at", "created_at",
         "from_session_at", "to_session_at", "from_game_time", "to_game_time",
         "game_time", "max_per_subject", "closed_at", "session_at", "recorded_at",
         "seq", "when_earliest", "when_latest", "learned_game_time",
         "learned_session_at"}  # fmt: skip
_VERSIONS = {"version", "definition_version"}  # from 1 up (#1189)
_LISTS = {"examples", "subject_types", "object_types", "conflicts_with", "sound_codes",
          "mention_ids", "covers", "not_this", "synonyms", "evidence_ids", "hidden_by"}  # fmt: skip
_NULLABLE = {
    "role", "edition", "described", "played_by", "merged_into", "used_by", "other_id", "entity_id",
    "replaced_by", "parent", "from_session_at", "to_session_at", "from_game_time",
    "to_game_time", "game_time", "max_per_subject", "closed_at", "unique_item", "fact_id",
    "session_started_at", "decided_at", "said_as", "from_set", "session_at", "manipulated_by",
    "unnamed_anchor", "unnamed_role", "unnamed_what", "players_text", "decided", "via_alias_id",
    "derived_from", "change_kind", "subject_picked", "object_picked", "end_reason",
    "place_level", "place_level_from",  # (how big a place is and who said it, #4173)
    "form", "form_from",  # (a place's form and who said it, #4173 slice 6a)
    "setting_from",  # (who made it the campaign's setting, #4173 slice 2b)
    "both_ways",  # (the DM's direction, #4154: None is the kind's default)
    "length_words", "length_amount", "length_unit", "length_from",  # (a route's length, #4255)
    "toward_id", "toward_lineage", "toward_culture_id",  # (an attitude's one target, #4229)
    "when_earliest", "when_latest", "learned_game_time",  # (not known: None, #5362)
    "learned_session_at",  # (a knower's own, #5412: None is as the fact says)
    # (where a description's words came from: None is unknown, #5333)
    "description_from", "description_upload_kind", "description_speakers",
}  # fmt: skip


def _length_whole(r: Mapping[str, Any], *, on_a_route: bool) -> bool:
    """A route's stated length in a file (#4255) as the database holds it: only on a route, its
    words and who gave them together, an amount and its unit together, and no amount or "about"
    without words. A damaged one refuses the file, as the database's own check would."""
    words, amount = r.get("length_words"), r.get("length_amount")
    if words is None:
        return amount is None and r.get("length_from") is None and not r.get("length_approx")
    return (
        on_a_route
        and r.get("length_from") is not None
        and (amount is None) == (r.get("length_unit") is None)
        and (amount is None or (isinstance(amount, (int, float)) and 0 < amount <= 10_000))
    )


def _when_whole(r: Mapping[str, Any]) -> bool:
    """A fact's times in a file (#5362) as the database holds them: a span that does not end
    before it starts, and nothing happened after it was learned (fact_times.md, rule 3). A damaged
    one refuses the file, as the database's own check would. (Each value's shape is `_valid`'s.)"""
    earliest, latest, learned = (
        r.get("when_earliest"),
        r.get("when_latest"),
        r.get("learned_game_time"),
    )
    numbers = [n for n in (earliest, latest, learned) if n is not None]
    if not all(isinstance(n, int) and not isinstance(n, bool) for n in numbers):
        return True  # (not numbers: `_valid` refuses the file for its column)
    return when_fits(earliest, latest, learned)


def _valid(column: str, value: object) -> bool:
    """Is a value from an untrusted backup file the right shape for its column?"""
    if value is None:
        return column in _NULLABLE
    if column in _IDS:
        return is_id(value)
    if column == "hand_over_from":  # (who a kept hand-over came from, #4170; "" for none)
        return value == "" or is_id(value)
    if column in _VERSIONS:
        return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 10_000
    if column == "played_by":
        # A Discord user (positive), or a speaker of this campaign without Discord (negative,
        # #3690): that one is checked against the restored speakers when they load.
        return (
            isinstance(value, int)
            and not isinstance(value, bool)
            and (0 <= value <= INT64_MAX or -INT64_MAX <= value < 0)
        )
    if column in _INTS:
        return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= INT64_MAX
    if column in _LISTS:
        return (
            isinstance(value, list)
            and len(value) <= LIST_MAX
            and all(isinstance(v, str) and 0 < len(v) <= DESCRIPTION_MAX for v in value)
        )
    if column == "lines":  # transcript line references
        return (
            isinstance(value, list)
            and len(value) <= LIST_MAX
            and all(isinstance(v, str) and 0 < len(v) <= LINE_REF_MAX for v in value)
        )
    if column in ("speaker_ids", "description_speakers"):
        # Discord ids, or a negative placeholder for a speaker with no Discord account (an
        # import's, #3690): the bot writes those itself, so its own file must pass (#4858, where
        # every claim of an imported session refused the restore)
        return (
            isinstance(value, list)
            and len(value) <= LIST_MAX
            and all(
                isinstance(v, int)
                and not isinstance(v, bool)
                and (0 < v <= INT64_MAX or -INT64_MAX <= v < 0)
                for v in value
            )
        )
    if column in (
        "secret",
        "is_symmetric",
        "needs_look",
        "known",
        "unique_item",
        "audience_limited",
        "party",
        "hidden_from_players",
        "made_before_name_gate",
        "unnamed",
        "unrevealed",
        "directional",
        "pinned",
        "added_entry",
        "both_ways",
        "assumed",
        "setting",
        "srd",
        "length_approx",  # (a route's length said "about", #4255)
        "when_seen",  # (the table saw it happen, #5362)
    ):
        return isinstance(value, bool)
    if column == "when_in":  # where a time sits in a season or a moon (#5362): read back whole
        return isinstance(value, str) and (
            value == "" or (len(value) <= WHEN_WORDS_MAX and NamedTime.from_json(value) is not None)
        )
    if column == "described":  # the story's words for a thing with no name (None: a name, #5173)
        return isinstance(value, str) and 0 < len(value) <= NAME_MAX
    if column == "length_amount":  # a route's stated length (#4255)
        return (
            isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value <= 10_000
        )
    if column == "score":  # an impression's or attitude's feeling (#1655)
        return isinstance(value, int) and not isinstance(value, bool) and -100 <= value <= 100
    if column == "weight":  # how much evidence is behind it
        return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 100
    if column == "confidence":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1
    if column in _CHOICES:
        return isinstance(value, str) and value in _CHOICES[column]
    limit = _TEXT_LIMITS.get(column)
    if column == "players_text":  # the column refuses an empty line: none is NULL (#2967)
        return isinstance(value, str) and 1 <= len(value) <= PLAYERS_TEXT_MAX
    if column == "length_words":  # the same: no length is NULL (#4255)
        return isinstance(value, str) and 1 <= len(value) <= route_length.WORDS_MAX
    return limit is not None and isinstance(value, str) and len(value) <= limit


async def bump_version(conn: Conn, guild_id: int, campaign_id: str) -> None:
    """Tell copies held in memory that this campaign's memory changed wholesale."""
    cur = await conn.execute(
        "UPDATE campaigns SET memory_version = memory_version + 1"
        " WHERE guild_id = %s AND id = %s RETURNING memory_version",
        (guild_id, campaign_id),
    )
    row = await cur.fetchone()
    if row is not None:
        await notify.send(conn, campaign_id, int(row["memory_version"]), names_changed=True)


class MemorySection:
    name = "memory"

    async def dump(self, conn: Conn, guild_id: int, campaign_id: str) -> list[Any]:
        out: list[Any] = []
        for tag, table in _TAGS.items():
            order = sql.SQL(" ORDER BY {}").format(sql.Identifier(table.key))
            cur = await conn.execute(
                scoped_select(table, order, stamp=table.name in lineage.STAMPED),
                (guild_id, campaign_id),
            )
            raws = await cur.fetchall()
            # Building the rows is pure CPU (a big campaign takes a good fraction of a
            # second): off the event loop, so voice and other servers don't wait (#164).
            # One table at a time, so only one table's raw rows are held at once (#393).
            out += await asyncio.to_thread(_dump_rows, [(tag, table, raws)])
            del raws
        # (once for the whole section, not for each table: one default row, #4060)
        return await asyncio.to_thread(_with_default_stamp, out)

    def check(self, rows: list[Any]) -> dict[str, list[dict[str, Any]]]:
        """Every value checked and sound codes worked out: pure CPU, which the store
        runs in a worker thread before its transaction (#164)."""
        return _checked_rows(rows)

    async def load(self, conn: Conn, guild_id: int, campaign_id: str, rows: Any) -> None:
        """`rows` as `check` returned them, or straight from a file (checked here)."""
        by_tag = rows if isinstance(rows, dict) else await asyncio.to_thread(_checked_rows, rows)
        try:
            if by_tag["perspective"]:
                # the file brings its own; the two a new campaign was made with have no beliefs yet
                await conn.execute(
                    "DELETE FROM memory_perspectives WHERE guild_id = %s AND campaign_id = %s",
                    (guild_id, campaign_id),
                )
            for tag, table in _TAGS.items():
                if not by_tag[tag]:
                    continue
                stamped = table.name in lineage.STAMPED
                cols = (
                    "guild_id",
                    "campaign_id",
                    *table.columns,
                    *(("made_by_commit",) if stamped else ()),
                )
                query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                    sql.Identifier(table.name),
                    sql.SQL(", ").join(sql.Identifier(c) for c in cols),
                    sql.SQL(", ").join(sql.Placeholder() * len(cols)),
                )
                async with conn.cursor() as cur:
                    await cur.executemany(
                        query,
                        [
                            (
                                guild_id,
                                campaign_id,
                                *(_db_value(c, r[c]) for c in table.columns),
                                *((r.get("made_by"),) if stamped else ()),
                            )
                            for r in _load_order(tag, by_tag[tag])
                        ],
                    )
            # Check links now, not at commit, so a broken file gives a plain message.
            await conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
            # a file from before beliefs, or a connection its file gave none: worked out from the
            # connections, as the migration did (a belief the file has is left as it is)
            await beliefs.backfill(conn, guild_id, campaign_id)
        except (pg_errors.IntegrityError, pg_errors.DataError) as exc:
            # The file passed its checks and the database still refused a row: say which table and
            # rule (names only, never a value: #4858, where "damaged" hid it)
            where = getattr(exc, "diag", None)
            log.warning(
                "Backup memory restore: the database refused a row (%s, table %s, rule %s)",
                type(exc).__name__,
                getattr(where, "table_name", None),
                getattr(where, "constraint_name", None),
            )
            raise CampaignError(DAMAGED) from exc
        await bump_version(conn, guild_id, campaign_id)

    async def clear(self, conn: Conn, guild_id: int, campaign_id: str) -> None:
        names = (
            "memory_changes",
            "merge_restores",
            "memory_mentions",
            *(t.name for t in reversed(_TAGS.values())),
        )
        for name in names:
            await conn.execute(
                sql.SQL("DELETE FROM {} WHERE guild_id = %s AND campaign_id = %s").format(
                    sql.Identifier(name)
                ),
                (guild_id, campaign_id),
            )
        await bump_version(conn, guild_id, campaign_id)


def _dump_rows(fetched: list[tuple[str, Table, list[Any]]]) -> list[Any]:
    """The file's rows from the database's, each with its table tag."""
    out: list[Any] = []
    for tag, table, raws in fetched:
        for raw in raws:
            row = row_of(raw, table)
            if table.name in lineage.STAMPED:
                # the build that made the row travels with it (#3739); None for an old row
                row["made_by"] = raw["made_by_commit"]
            if table is RELATIONS:
                row["mention_ids"] = []  # mentions aren't backed up
            if table is CLAIMS:
                # a claim's line references name their speakers (#2676); a restored campaign has
                # none of those lines, and a backup is read by the whole server
                row["lines"] = []
            if table is BELIEFS:
                # the old list can hold a line's reference, which names its speaker; the typed
                # links (a line's as a placeholder) carry the evidence now, and a backup is read
                # by the whole server
                row["evidence_ids"] = []
            if table is EVIDENCE and row["kind"] == evidence.LINE:
                # A line of this server's transcripts: its reference names the speaker, and a
                # restored campaign has none of these lines, so the link goes as a placeholder
                # (it keeps the kind and the session). A backup is read by the whole server.
                row["target_id"] = None
            out.append({"table": tag, **row})
    return out


# The row that carries the build stamp most rows share (#4060): written first, once, so a row holds
# its own `made_by` only when it differs (an explicit null for "none"). A file from before has no
# such row and a stamp on every row.
DEFAULTS_TAG = "defaults"


def _with_default_stamp(rows: list[Any]) -> list[Any]:
    """The rows with the most common build stamp written once, ahead of them, and left off the rows
    that have it."""
    stamps = Counter(r["made_by"] for r in rows if r.get("made_by"))
    if not stamps:
        return rows
    default = stamps.most_common(1)[0][0]
    shared = [({k: v for k, v in r.items() if k != "made_by"} if r.get("made_by") == default else r)
              for r in rows]  # fmt: skip
    return [{"table": DEFAULTS_TAG, "made_by": default}, *shared]


def _expand_default_stamp(rows: list[Any]) -> list[Any]:
    """The rows as before the default was taken off them. Untrusted: a default that is not a stamp
    (40 lower-case hex characters), or that is not alone in its row, refuses the whole backup."""
    if not isinstance(rows, list):
        return rows
    heads = [r for r in rows if isinstance(r, dict) and r.get("table") == DEFAULTS_TAG]
    if not heads:
        return rows
    head = heads[0]
    default = head.get("made_by")
    if (
        len(heads) != 1
        or set(head) != {"table", "made_by"}
        or not isinstance(default, str)
        or not lineage.valid(default)
    ):
        raise CampaignError(DAMAGED)
    out: list[Any] = []
    for r in rows:
        if r is head:
            continue
        table = _TAGS.get(str(r.get("table"))) if isinstance(r, dict) else None
        if table is not None and table.name in lineage.STAMPED and "made_by" not in r:
            r = {**r, "made_by": default}
        out.append(r)
    return out


def damaged_tags(rows: list[Any]) -> list[str]:
    """Which table's rows a damaged memory section breaks on, found by leaving each table out in
    turn: the tags whose absence makes the rest pass (a table whose rows are refused, or whose
    absence the rest does not mind). The tags only, never a row or a value (#4858: "bad campaign
    memory entry" alone says nothing about which of ~30 checks refused it)."""
    out: list[str] = []
    for tag in _TAGS:
        rest = [r for r in rows if not (isinstance(r, dict) and r.get("table") == tag)]
        if len(rest) == len(rows):
            continue
        try:
            # (a copy: a pass fills in and tidies rows in place, which would hide the next pass's
            # refusal and make a table look guilty that is not)
            _check_rows(copy.deepcopy(rest))
        except CampaignError:
            continue
        out.append(tag)
    return out


_OWN_CHECKS = (
    SHEETS, EVIDENCE, MAP_FACTS, CULTURES, THREAD_PARTS, WEATHER_NOTES, PARTY_SPANS,
    THREAD_GUESSES, KNOWERS,
)  # fmt: skip


def refusing_columns(rows: list[Any]) -> list[str]:
    """Every `table.column` whose value a row of the file breaks, in one pass (#4858: one rule per
    deploy was too slow). Names only, never a value. A table with the wrong set of columns or a bad
    lineage stamp is named `table.*`; a row that is not a row of a known table is `?`. Rules that
    compare rows with each other have no column: `damaged_tags` names those tables."""
    out: list[str] = []

    def add(name: str) -> None:
        if name not in out:
            out.append(name)

    try:
        rows = _expand_default_stamp(rows)
        rows = _with_definition_fields(_gods_are_npcs(_from_before_kinds(_unnamed_names(rows))))
    except Exception:  # (a file too odd to prepare is named below, row by row)
        pass
    for raw in rows:
        if not isinstance(raw, dict) or raw.get("table") not in _TAGS:
            add("?")
            continue
        table = _TAGS[raw["table"]]
        if set(raw) - {"made_by"} != {"table", *table.columns}:
            add(f"{table.name}.*")
            continue
        if not lineage.valid(raw.get("made_by")):
            add(f"{table.name}.made_by")
        if table in _OWN_CHECKS:  # (their columns mean other things: `damaged_tags` names them)
            continue
        for c in table.columns:
            try:
                bad = c != "reading" and not _valid(c, raw[c])
            except Exception:
                bad = True
            if bad:
                add(f"{table.name}.{c}")
    return out


def _checked_rows(rows: list[Any]) -> dict[str, list[dict[str, Any]]]:
    """`_check_rows`, and when it refuses the file, the log says which columns and tables it breaks
    on (names only, #4858) before the refusal goes on."""
    try:
        return _check_rows(rows)
    except CampaignError as exc:
        try:
            # where the refusal was raised (function and line of the check, never a value)
            site = traceback.extract_tb(exc.__traceback__)[-1]
            log.warning(
                "Backup memory check refused the file: columns %s; tables %s; raised in %s line %d",
                ", ".join(refusing_columns(copy.deepcopy(rows))) or "none by column",
                ", ".join(damaged_tags(copy.deepcopy(rows))) or "none alone",
                site.name,
                site.lineno,
            )
        except Exception:  # (a diagnosis never changes the refusal)
            log.warning("Backup memory check refused the file")
        raise


def _check_rows(rows: list[Any]) -> dict[str, list[dict[str, Any]]]:
    """A backup's memory rows, every value checked, grouped by table tag. Untrusted:
    raises CampaignError(DAMAGED) on anything out of shape.

    A loop among the "led to" links is not out of shape (#2673): the restore trusts the backup
    for that, on purpose. A backup holds the whole campaign and must always be loadable (CLAUDE.md:
    a campaign is never lost), and a file written before the loop checks could hold one; refusing
    it would strand the campaign, while a loop only shows as a neighbour on a card (the readers
    follow one link, not a chain) and a new link or a merge can't add to it."""
    by_tag: dict[str, list[dict[str, Any]]] = {tag: [] for tag in _TAGS}
    rows = _expand_default_stamp(rows)
    rows = _with_definition_fields(_gods_are_npcs(_from_before_kinds(_unnamed_names(rows))))
    for raw in rows:
        if not isinstance(raw, dict) or raw.get("table") not in _TAGS:
            raise CampaignError(DAMAGED)
        table = _TAGS[raw["table"]]
        # `made_by` (#3739) is optional: a file from before versions were recorded has none, and
        # is read as made before versions were recorded. It is checked, as the file is untrusted.
        made_by = raw.get("made_by")
        stamped = table.name in lineage.STAMPED
        if set(raw) - {"made_by"} != {"table", *table.columns} or (
            "made_by" in raw and not stamped
        ):
            raise CampaignError(DAMAGED)
        if not lineage.valid(made_by):
            raise CampaignError(DAMAGED)
        if table is RELATIONS and raw["mention_ids"]:
            raise CampaignError(DAMAGED)
        # whether two people met is a `knows` thing only (#3881): the database refuses it elsewhere,
        # so a hand-edited file says "damaged" here instead of failing mid-restore
        if table is RELATIONS and raw.get("knows_how") and raw.get("predicate") != "knows":
            raise CampaignError(DAMAGED)
        # and a route's state is on a route only (#4173 slice 6d), as the database says
        if table is RELATIONS and raw.get("route_state") and raw.get("predicate") != "route_to":
            raise CampaignError(DAMAGED)
        # and why a tie ended is on an ended owns or carries only (#4115), or a move on an ended
        # located_in (#4173 slice 5), as the database says
        if (
            table is RELATIONS
            and raw.get("end_reason") is not None
            and (
                raw.get("predicate")
                not in (
                    ("located_in",)
                    if raw["end_reason"] == whereabouts.MOVED
                    else ("owns", "carries")
                )
                or raw.get("to_session_at") is None
            )
        ):
            raise CampaignError(DAMAGED)
        # and nothing happened after it was learned, nor ends before it starts (#5362, rule 3), as
        # the database says
        if table is RELATIONS and not _when_whole(raw):
            raise CampaignError(DAMAGED)
        # and a kept hand-over is whole, on an owns or carries only (#4170), as the database says
        if table is RELATIONS and (
            bool(raw.get("hand_over")) != bool(raw.get("hand_over_from"))
            or (raw.get("hand_over") and raw.get("predicate") not in ("owns", "carries"))
        ):
            raise CampaignError(DAMAGED)
        if table is SHEETS:
            raw = _checked_sheet(raw)
        elif table is EVIDENCE:
            _check_evidence(raw)
        elif table is MAP_FACTS:
            # (its own check: its `how`, `status` and `source` mean other things than elsewhere)
            _check_map_fact(raw)
        elif table is CULTURES:
            _check_culture(raw)
        elif table is THREAD_PARTS:
            _check_thread_part(raw)  # (its own words for `kind`, `state`, `status` and `source`)
        elif table is WEATHER_NOTES:  # (ids, two fixed words and a time, #4748)
            if not (
                all(is_id(raw[c]) for c in ("id", "place_id", "climate_id"))
                and isinstance(raw["kind"], str)
                and isinstance(raw["climate"], str)
                and raw["kind"] in weather_note.KINDS
                and raw["climate"] in weather_note.CLIMATE_SAID
                and _valid("created_at", raw["created_at"])
            ):
                raise CampaignError(DAMAGED)
        elif table is PARTY_SPANS:  # (ids, times and two fixed words, #4537)
            if not (
                all(is_id(raw[c]) for c in ("id", "entity_id"))
                and all(
                    raw[c] is None
                    or (isinstance(raw[c], int) and not isinstance(raw[c], bool)
                        and 0 <= raw[c] <= INT64_MAX)
                    for c in ("to_at", "from_minute", "to_minute")
                )
                and isinstance(raw["from_at"], int) and not isinstance(raw["from_at"], bool)
                and 0 <= raw["from_at"] <= INT64_MAX
                and raw["ended"] in (None, "left", "retired", "died", "away")
                and (raw["to_at"] is None) == (raw["ended"] is None)
                and (raw["to_at"] is None or raw["to_at"] >= raw["from_at"])
                and (raw["to_minute"] is None or raw["to_at"] is not None)
                and raw["source"] in ("dm", "start")
                and _valid("created_at", raw["created_at"])
            ):  # fmt: skip
                raise CampaignError(DAMAGED)
        elif table is THREAD_GUESSES:  # (ids and a time only)
            if not (
                all(is_id(raw[c]) for c in ("id", "thread_id", "belief_id"))
                and _valid("created_at", raw["created_at"])
            ):
                raise CampaignError(DAMAGED)
        elif table is KNOWERS:  # four statement columns, exactly one set (`_check_knowers`)
            if not all(
                raw[c] is None or is_id(raw[c])
                for c in ("about_entity_id", "state_id", "relation_id", "alias_id", "backstory_of")
            ) or not all(
                _valid(c, raw[c])
                for c in (
                    "id",
                    "perspective_id",
                    "created_at",
                    "confidence",
                    "hidden_by",
                    "learned_session_at",
                    "learned_game_time",
                )
            ):
                raise CampaignError(DAMAGED)
        elif not all(_valid(c, raw[c]) for c in table.columns if c != "reading"):
            # (a claim's reading has its own check, `_check_claim`)
            raise CampaignError(DAMAGED)
        if table is CLAIMS:
            _check_claim(raw)
        elif raw.get("status") == "dropped":
            raise CampaignError(DAMAGED)  # only a claim can be dropped
        if table is BELIEFS and raw["derived_from"] is not None and raw["change_kind"] is None:
            raise CampaignError(DAMAGED)  # a belief came from another, so it says how
        if table is BELIEFS and (
            len(raw["evidence_ids"]) > EVIDENCE_MAX
            or any(len(e) > EVIDENCE_ID_MAX for e in raw["evidence_ids"])
        ):
            raise CampaignError(DAMAGED)
        if table is PERSPECTIVES and (raw["kind"] in ("truth", "party", "everyone")) != (
            raw["entity_id"] is None
        ):
            raise CampaignError(DAMAGED)  # only a character's perspective points at an entry
        if table is ALIASES and raw["secret"] and raw["said_as"] is not None:
            raise CampaignError(DAMAGED)  # a secret name is never given to the narrator
        if table is ALIASES:  # worked out again, not taken from the file
            raw = {**raw, "sound_codes": list(sound_codes(raw["text"]))}
        by_tag[raw["table"]].append(raw)
    _tidy_evidence(by_tag)
    _check_terms(by_tag)
    _check_placed_readings(by_tag)
    # A sheet belongs to the player playing the character, as everywhere else (#723).
    # One left from another player, or on an entry with no player (an undone merge), is
    # shown nowhere: dropped, not a reason to refuse the backup. One for an entry not in
    # the file is damage.
    secret = {r["id"] for r in by_tag["relation"] if r["secret"] or r["unrevealed"]}
    party = {p["id"] for p in by_tag["perspective"] if p["kind"] == "party"}
    newest: dict[str, dict[str, Any]] = {}  # the players' current belief in each connection
    for b in sorted(by_tag["belief"], key=lambda b: b["seq"]):
        if b["perspective_id"] in party:
            newest[b["relation_id"]] = b
    if any(b["confidence"] >= 1.0 and rel in secret for rel, b in newest.items()):
        raise CampaignError(DAMAGED)  # the players would hold a secret connection as fact now
    # (an older belief of theirs in one that is hidden again is history, and is kept)
    # Who knows an other name (#2935): a row for a name or a character the file does not hold is
    # damage; one for a name that is no longer secret, or a point of view that is not a player
    # character's, is history and dropped (a backup must always be loadable).
    aliases = {r["id"]: r for r in by_tag["alias"]}
    views = {r["id"]: r for r in by_tag["perspective"]}
    if any(k["alias_id"] not in aliases or k["perspective_id"] not in views
           for k in by_tag["alias_knower"]):  # fmt: skip
        raise CampaignError(DAMAGED)
    by_tag["alias_knower"] = [
        k
        for k in by_tag["alias_knower"]
        if aliases[k["alias_id"]]["secret"] and views[k["perspective_id"]]["kind"] == "pc"
    ]
    # Who knows each statement (#2995): a row must name exactly one statement the file holds and a
    # point of view the file holds; anything else is damage. A row for a point of view that is not
    # a character's cannot exist (the party is never a knower), so it is damage too.
    _check_knowers(by_tag, views)
    # Who was told an other name is an entry (#3089): a row for a name or a character the file does
    # not hold is damage.
    held_entities = {r["id"] for r in by_tag["entity"]}
    if any(t["alias_id"] not in aliases or t["character_id"] not in held_entities
           for t in by_tag["told"]):  # fmt: skip
        raise CampaignError(DAMAGED)
    # A belief that someone lied names who: a source link beside it, as the writer requires (#3091).
    # One that lost it (an Undo and a redo once did) loads with a placeholder liar, "someone, no
    # longer known", never a reason to refuse the file.
    told = {r["belief_id"] for r in by_tag["evidence"] if r["kind"] == evidence.SOURCE}
    for b in by_tag["belief"]:
        if b["status"] in LIE_STATUSES and b["id"] not in told:
            by_tag["evidence"].append(
                {
                    "table": "evidence", "id": new_id(), "relation_id": None, "belief_id": b["id"],
                    "kind": evidence.SOURCE, "target_id": None, "session_started_at": None,
                    "added_at": 0,
                }
            )  # fmt: skip
    _check_thread_guesses(by_tag)  # which mystery a guess is about (#4655)
    # The weather already noted (#4748): one for a place or a climate row the file doesn't hold is
    # dropped, never a reason to refuse it (the note may only come once more).
    facts = {r["id"] for r in by_tag["map_fact"]}
    entries = {r["id"] for r in by_tag["entity"]}
    seen: set[tuple[str, str]] = set()
    noted = []
    for w in by_tag["weather_note"]:
        key = (w["place_id"], w["kind"])
        if w["place_id"] in entries and w["climate_id"] in facts and key not in seen:
            seen.add(key)
            noted.append(w)
    by_tag["weather_note"] = noted
    # A row asleep waits for entries of this campaign: a name in the mark that is not an entry of
    # the file is dropped from it (a row left with none is awake), never a reason to refuse. A
    # who-knows row may also be marked with its own statement (a character who had left the party
    # when it was hidden, #4537 §6): that mark is kept.
    entry_ids = {r["id"] for r in by_tag["entity"]}
    for tag in ("knower", "belief"):
        for row in by_tag[tag]:
            own = {row.get(c) for c in ("about_entity_id", "state_id", "relation_id", "alias_id")}
            row["hidden_by"] = [h for h in row["hidden_by"] if h in entry_ids or h in own]
    entities = {r["id"]: r for r in by_tag["entity"]}
    if any(r["entity_id"] not in entities for r in by_tag["sheet"]):
        raise CampaignError(DAMAGED)
    by_tag["sheet"] = [
        r for r in by_tag["sheet"] if entities[r["entity_id"]]["played_by"] == r["player_id"]
    ]
    return by_tag


def _check_thread_guesses(by_tag: dict[str, list[dict[str, Any]]]) -> None:
    """Which mystery a table's guess is about (#4655): a row names a story thread and a belief
    the file holds, one row for each belief, or the file is damaged (the database would refuse it
    mid-restore otherwise)."""
    entries = {r["id"]: r for r in by_tag["entity"]}
    held = {r["id"] for r in by_tag["belief"]}
    beliefs = [g["belief_id"] for g in by_tag["thread_guess"]]
    if len(beliefs) != len(set(beliefs)) or any(
        g["thread_id"] not in entries or g["belief_id"] not in held for g in by_tag["thread_guess"]
    ):
        raise CampaignError(DAMAGED)
    # (one on an entry the DM has since made something other than a story thread is history, and
    # dropped: a backup must always be loadable)
    by_tag["thread_guess"] = [
        g for g in by_tag["thread_guess"] if entries[g["thread_id"]]["type"] in THREAD_TYPES
    ]


def _check_knowers(
    by_tag: dict[str, list[dict[str, Any]]], views: dict[str, dict[str, Any]]
) -> None:
    """Every `memory_knowers` row names one statement in the file and a character's point of
    view in the file (#2995), or the campaign's "everyone" view (common knowledge, #4537). A
    backup must hold the whole list or none of it, so damage refuses the file."""
    held = {
        "about_entity_id": {r["id"] for r in by_tag["entity"]},
        "state_id": {r["id"] for r in by_tag["state"]},
        "relation_id": {r["id"] for r in by_tag["relation"]},
        "alias_id": {r["id"] for r in by_tag["alias"]},
    }
    for k in by_tag["knower"]:
        named = [c for c in held if k[c] is not None]
        if len(named) != 1 or k[named[0]] not in held[named[0]]:
            raise CampaignError(DAMAGED)
        view = views.get(k["perspective_id"])
        # (a character's point of view, or common knowledge's, #4537: carried like the others)
        if view is None or view["kind"] not in ("pc", "npc", "everyone"):
            raise CampaignError(DAMAGED)
        # (whose backstory it came from, #4795: a character in the file, or none)
        if k.get("backstory_of") is not None and k["backstory_of"] not in held["about_entity_id"]:
            raise CampaignError(DAMAGED)


_OLD_PARENTS = {k: v[0] for k, v in MIGRATED_KINDS.items()}
_NEW_PREDICATE_FIELDS: dict[str, Any] = {
    "covers": [], "not_this": [], "inverse_label": "", "synonyms": [], "version": 1,
    "from_set": None,  # from before a set could lend relationships (#1456)
}  # fmt: skip


def _replaced_by_core(row: Mapping[str, Any]) -> bool:
    return row.get("status") == DEPRECATED and row.get("replaced_by") == row.get("key")


def _with_definition_fields(rows: list[Any]) -> list[Any]:
    """A backup from before definitions were versioned (#1189) has none of the new columns:
    its relationships get empty definitions at version 1 and its facts version 1. A fact
    that names a version this DMbot doesn't know (a backup from a newer release) is read as
    the oldest known version, 1; the after-session check then looks at it again against the
    definition it is held to now."""
    known = {p.key: p.version for p in CORE_PREDICATES}
    core_predicates = frozenset(known)
    for raw in rows:
        if isinstance(raw, dict) and raw.get("table") == "predicate":
            version = raw.get("version", 1)
            if isinstance(raw.get("key"), str) and isinstance(version, int):
                known.setdefault(raw["key"], version)
    out: list[Any] = []
    for raw in rows:
        if isinstance(raw, dict) and raw.get("table") == "entity":
            # from before one-of-a-kind items (#1267) and before a clue's audience (#1649)
            raw = {
                "unique_item": None,
                "audience_limited": False,
                "party": False,
                "hidden_from_players": False,  # from before #2321
                "made_before_name_gate": True,  # a file from before the gate holds old rows (#2358)
                "manipulated_by": None,  # from before beliefs (#2409)
                "unnamed": False,  # everyone was named before #2790
                "unnamed_anchor": None,
                "unnamed_role": None,
                "unnamed_what": None,
                "place_level": None,  # from before #4173: no place had a size
                "place_level_from": None,
                "setting": False,  # from before #4173: no campaign had a setting
                "form": None,  # from before #4173 slice 6a: every place an area
                "form_from": None,
                "length_words": None,  # from before #4255: no route had a stated length
                "length_amount": None,
                "length_unit": None,
                "length_approx": False,
                "length_from": None,
                "players_text": None,  # from before the players' line (#2967)
                "described": None,  # from before #5173: every entry's name was a name
                # from before #5333: where a description's words came from is unknown
                "description_from": None,
                "description_upload_kind": None,
                "description_speakers": None,
                **raw,
            }
            if "setting_from" not in raw:  # (from before #4173 slice 2b: a setting was the DM's)
                raw = {**raw, "setting_from": "dm" if raw.get("setting") else None}
        elif isinstance(raw, dict) and raw.get("table") == "belief":
            # from before the pin (#2447), a hide's sleep (#3082) and lineage (#3091)
            raw = {
                "pinned": False,
                "hidden_by": [],
                "derived_from": None,
                "change_kind": None,
                "game_time": None,  # from before beliefs knew the game time (#3091)
                **raw,
            }
        elif isinstance(raw, dict) and raw.get("table") == "knower":
            # from before a hide could put a row to sleep (#3082) and before a backstory's rows were
            # marked (#4795: unmarked, as the migration leaves a row it can't trace)
            # (and before a character's own learned time, #5412: as the fact says)
            raw = {
                "hidden_by": [],
                "backstory_of": None,
                "learned_session_at": None,
                "learned_game_time": None,
                **raw,
            }
        elif isinstance(raw, dict) and raw.get("table") == "claim":
            raw = {
                "reading": None,
                "subject_picked": None,
                "object_picked": None,
                "when_said": "",  # (from before #5362: the reader gave no time)
                "when_seen": False,
                # (from before #5424: worked out when read. A file keeps it though a claim's lines
                # are left out: a game minute names nobody, and it is when the table learned it)
                "learned_game_time": None,
                **raw,
            }  # (older files)
        elif isinstance(raw, dict) and raw.get("table") == "alias":
            raw = {"said_as": None, **raw}  # from before the narrator's spelling (#1419)
        elif isinstance(raw, dict) and raw.get("table") == "attitude":
            # (from before #4229 slice 4: every attitude was the DM's, toward an entry)
            raw = {"toward_lineage": None, "toward_culture_id": None, "status": "confirmed", **raw}
        elif isinstance(raw, dict) and raw.get("table") == "map_fact":
            # (from before named cultures, #4257 slice 3b, and road conditions, #4258). The map a
            # row rests on (#4259) is never restored: maps are not in a backup yet (OWED_TO_BACKUP),
            # so the row comes back as the DM's or the text's, as when a map is dropped for room.
            raw = {"culture_id": None, "relation_id": None, **raw, "map_id": None}
        elif isinstance(raw, dict) and raw.get("table") == "predicate":
            raw = {**_NEW_PREDICATE_FIELDS, **raw}
            if raw.get("key") in core_predicates:
                # A campaign's own relationship whose name the core has taken since (from an old
                # file, or a current one made before a release added the term, #3035): never
                # refused. The campaign's row is kept as replaced by the core one, its
                # connections use the core term, and `recheck_definitions` looks at its facts
                # against the core meaning.
                raw = {**raw, "status": DEPRECATED, "replaced_by": raw["key"], "version": 1}
        elif isinstance(raw, dict) and raw.get("table") == "relation":
            version = raw.get("definition_version", 1)
            name = raw.get("predicate")
            top = known.get(name, 1) if isinstance(name, str) else 1
            if isinstance(version, int) and not isinstance(version, bool) and version > top:
                version = 1
            # from before #2404: every connection a file holds had been shown to the players;
            # from before #2457: no family role had a direction
            # from before #2790: no connection had a pronoun DMbot settled
            raw = {
                "unrevealed": False,
                "directional": False,
                "decided": None,
                "via_alias_id": None,  # from before #3037: no connection came through a name
                "knows_how": "",  # from before #3881: the story's word on how was not kept
                "end_reason": None,  # from before #4115: why a tie ended was not kept
                "both_ways": None,  # from before #4154: every direction was its kind's default
                "assumed": False,  # from before #4173 slice 3: every connection was stated
                "route_state": "",  # from before #4173 slice 6d: no route had a state
                "length_words": None,  # from before #4255: no route had a stated length
                "length_amount": None,
                "length_unit": None,
                "length_approx": False,
                "length_from": None,
                "hand_over": "",  # from before #4170: a kept hand-over didn't say how
                "hand_over_from": "",
                # from before #5362: no fact kept when it happened or was learned
                "when_words": "",
                "when_earliest": None,
                "when_latest": None,
                "when_from": "",
                "when_in": "",
                "learned_game_time": None,
                **raw,
                "definition_version": version,
            }
            if isinstance(raw.get("detail"), str):
                # from before #3628: a kept connection carried the claim's "happened to them" note
                # on its detail; it is not a detail, and a feeling word with it was no word (#3650)
                raw["detail"] = split_effect_note(raw["detail"])[0]
        out.append(raw)
    return out


def _unnamed_names(rows: list[Any]) -> list[Any]:
    """A backup from before #3736 reads as migration 0379 left the database: each unnamed person's
    stored "<description> (name unknown)" becomes "unnamed - <description>", and so does the label a
    joined person left on the entry it was joined into (its key worked out again; its sound codes
    are worked out again on load anyway). Two live people whose names would then read the same are
    told apart by when they were made, as a new one is. A current backup passes through as it is.
    Malformed rows are left for the checks after this to refuse."""
    entities = [
        r for r in rows if isinstance(r, dict) and r.get("table") == "entity" and r.get("unnamed")
    ]
    old = [
        r
        for r in entities
        if isinstance(r.get("name"), str) and unnamed_mod.is_old_label(r["name"])
    ]
    if not old:
        return rows
    gone = {
        (str(r["name"]), str(r.get("merged_into"))) for r in old if r.get("merged_into") is not None
    }
    old_rows = {id(r) for r in old}  # (by identity: two rows could be equal)
    renamed: dict[int, dict[str, Any]] = {}
    for i, raw in enumerate(rows):
        if not isinstance(raw, dict):
            continue
        if id(raw) in old_rows:
            renamed[i] = {**raw, "name": unnamed_mod.from_old_label(raw["name"])}
        elif (
            raw.get("table") == "alias"
            and isinstance(raw.get("text"), str)
            and (raw["text"], str(raw.get("entity_id"))) in gone
        ):
            text = unnamed_mod.from_old_label(raw["text"])
            renamed[i] = {**raw, "text": text, "key": lookup_key(text)}
    out = [renamed.get(i, raw) for i, raw in enumerate(rows)]
    return _unique_unnamed(out)


def _unique_unnamed(rows: list[Any]) -> list[Any]:
    """Live unnamed people whose names read the same: the later ones (by when they were made) get
    "(first seen …)" in their description and their name, as `unnamed.unique_what` gives a new one
    (migration 0379 does the same in the database)."""
    live = sorted(
        (
            (int(r.get("created_at") or 0), str(r.get("id")), i)
            for i, r in enumerate(rows)
            if isinstance(r, dict)
            and r.get("table") == "entity"
            and r.get("unnamed")
            and r.get("merged_into") is None
            and r.get("status") in ("proposed", "confirmed")
            and isinstance(r.get("name"), str)
            and isinstance(r.get("unnamed_what"), str)
        )
    )
    taken: set[str] = set()
    out = list(rows)
    for at, _, i in live:
        row = out[i]
        if name_key(row["name"]) in taken:
            for with_time in (False, True):
                tag = f" (first seen {unnamed_mod.first_seen(at, with_time=with_time)})"
                name = unnamed_mod.without_tag(row["name"])[: NAME_MAX - len(tag)] + tag
                if name_key(name) not in taken:
                    break
            what = unnamed_mod.without_tag(row["unnamed_what"])
            row = {
                **row,
                "name": name,
                "unnamed_what": what[: unnamed_mod.MAX_WHAT - len(tag)] + tag,
            }
            out[i] = row
        taken.add(name_key(row["name"]))
    return out


def _gods_are_npcs(rows: list[Any]) -> list[Any]:
    """A backup made while a god was a role (#2562) reads as the migration moved it: an NPC,
    with "god" kept in its description. Any other backup passes through as it is."""
    return [
        {
            **r,
            "role": "npc",
            "description": god_is_an_npc(str(r.get("description") or "")),
        }
        if isinstance(r, dict) and r.get("table") == "entity" and r.get("role") == "god"
        else r
        for r in rows
    ]


def _from_before_kinds(rows: list[Any]) -> list[Any]:
    """A backup from before #1034 (its entries have no role) read as the migration reads
    the database: npc, player character and god become a character with that role, a named
    creature a character and a spell an idea, both marked "needs a look"; a campaign's own
    kinds and relationships that named an older kind name its replacement. Nothing is
    dropped. A current backup passes through as it is."""
    entities = [r for r in rows if isinstance(r, dict) and r.get("table") == "entity"]
    if not entities or all("role" in r for r in entities):
        return rows
    out: list[Any] = []
    for raw in rows:
        if not isinstance(raw, dict):
            out.append(raw)
            continue
        table = raw.get("table")
        if table == "entity" and "role" not in raw:
            kind, role, look = MIGRATED_KINDS.get(
                str(raw.get("type")), (raw.get("type"), None, False)
            )
            if role is None and raw.get("played_by") is not None:
                role = PLAYER_CHARACTER  # only player characters were played before
            raw = {**raw, "type": kind, "role": role, "needs_look": look}
        elif table == "type" and raw.get("parent") in _OLD_PARENTS:
            raw = {**raw, "parent": _OLD_PARENTS[raw["parent"]]}
        elif table == "predicate":
            raw = {
                **raw,
                **{
                    column: _renamed(raw.get(column))
                    for column in ("subject_types", "object_types")
                    if column in raw
                },
            }
        out.append(raw)
    return out


def _renamed(kinds: Any) -> Any:
    """A list of kinds with the older ones replaced, each once."""
    if not isinstance(kinds, list):
        return kinds
    seen: list[Any] = []
    for kind in kinds:
        now = _OLD_PARENTS.get(kind, kind) if isinstance(kind, str) else kind
        if now not in seen:
            seen.append(now)
    return seen


def _checked_sheet(raw: dict[str, Any]) -> dict[str, Any]:
    """A sheet row from a backup: the link must be a character link, and the snapshot
    goes through the same allow list as one read from D&D Beyond, so a hand-edited file
    can't store anything else (CLAUDE.md, IP rule)."""
    url, snapshot, source, fetched = raw["url"], raw["sheet"], raw["source"], raw["fetched_at"]
    if not is_id(raw["entity_id"]) or not _valid("played_by", raw["player_id"]):
        raise CampaignError(DAMAGED)
    # (a sheet belongs to a Discord player: a speaker without Discord has none, #3690)
    if raw["player_id"] is None or raw["player_id"] <= 0:
        raise CampaignError(DAMAGED)
    if url is not None and (
        not isinstance(url, str) or sheets.sheet_url(sheets.character_id(url) or 0) != url
    ):
        raise CampaignError(DAMAGED)
    cleaned = None if snapshot is None else sheets.clean(snapshot)
    if snapshot is not None and cleaned is None:
        if url is None or not _other_version(snapshot):
            raise CampaignError(DAMAGED)
        # A snapshot from another version of DMbot: keep the link, read it again at the
        # next session, rather than refuse the whole backup.
        return {**raw, "sheet": None, "source": None, "fetched_at": None}
    if url is None and cleaned is None:
        raise CampaignError(DAMAGED)
    if cleaned is not None and (source != cleaned["source"] or not _valid("created_at", fetched)):
        raise CampaignError(DAMAGED)
    if cleaned is None and (source is not None or fetched is not None):
        raise CampaignError(DAMAGED)
    return {**raw, "sheet": cleaned}


def _other_version(snapshot: Any) -> bool:
    return isinstance(snapshot, dict) and snapshot.get("v") != sheets.SNAPSHOT_VERSION


def _load_order(tag: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A thread's parts load what others stand under first (its foreign key to itself is checked
    row by row): top-level objectives and promises, then sub-steps and rewards given (#4471)."""
    if tag != "thread_part":
        return rows
    return sorted(rows, key=lambda r: r["under_id"] is not None)


_POSITION_MAX = 2_147_483_647  # (the table's INTEGER)


def _check_thread_part(r: Mapping[str, Any]) -> None:
    """One part of a story thread (#4471), as the store writes it: a kind and one of its states,
    each field only on the kinds it belongs to, and its own status, source and story time. Whether
    its thread, the entries it names and what it stands under are in the file is checked with the
    rest (`_check_thread_parts`)."""
    kind = r["kind"]
    ints = ("from_session_at", "to_session_at", "from_game_time", "to_game_time", "due_minute")
    amount, position = r["amount"], r["position"]
    if not (
        is_id(r["id"])
        and is_id(r["thread_id"])
        and is_id(r["first_id"])
        and kind in thread_parts.KINDS
        and r["state"] in thread_parts.STATES[kind]
        and isinstance(r["words"], str)
        and 0 < len(r["words"]) <= thread_parts.WORDS_MAX
        and all(r[c] is None or is_id(r[c]) for c in ("under_id", "who_id", "about_id"))
        and (
            amount is None
            or (
                isinstance(amount, (int, float))
                and not isinstance(amount, bool)
                and 0 < amount <= thread_parts.AMOUNT_MAX
            )
        )
        and isinstance(r["unit"], str)
        and len(r["unit"]) <= thread_parts.UNIT_MAX
        and (
            position is None
            or (
                isinstance(position, int)
                and not isinstance(position, bool)
                and 0 <= position <= _POSITION_MAX
            )
        )
        and r["due"] in ("", thread_parts.UP_FRONT, thread_parts.AFTERWARDS)
        and isinstance(r["terms"], str)
        and len(r["terms"]) <= thread_parts.TERMS_MAX
        and r["limit_kind"] in ("", thread_parts.SOFT, thread_parts.HARD)
        and r["due_from"] in ("", "read", "dm")
        and r["status"] in (thread_parts.READ, "confirmed", thread_parts.REJECTED_PART)
        and r["source"] in (thread_parts.DM_SOURCE, thread_parts.LORE, thread_parts.SESSION)
        and isinstance(r["table_knows"], bool)
        and _valid("created_at", r["created_at"])
        and all(r[c] is None or _valid("from_session_at", r[c]) for c in ints)
    ):
        raise CampaignError(DAMAGED)
    rewards = (thread_parts.REWARD, thread_parts.REWARD_GIVEN)
    if (
        (kind not in rewards and (amount is not None or r["unit"]))
        or (position is not None and kind != thread_parts.OBJECTIVE)
        or (r["due"] and kind != thread_parts.REWARD)
        or (r["terms"] and kind != thread_parts.HELP)
        or (
            r["under_id"] is not None
            and kind not in (thread_parts.OBJECTIVE, thread_parts.REWARD_GIVEN)
        )
        or (r["who_id"] is not None and kind not in (*rewards, thread_parts.HELP))
        or (
            kind != thread_parts.TIME_LIMIT
            and (r["limit_kind"] or r["due_minute"] is not None or r["due_from"])
        )
        or ((r["due_minute"] is None) != (r["due_from"] == ""))
        or r["under_id"] == r["id"]
    ):
        raise CampaignError(DAMAGED)


def _check_thread_parts(by_tag: dict[str, list[dict[str, Any]]], onto: Ontology) -> None:
    """A thread's parts against the rest of the file (#4471): on a thread, naming entries the file
    holds, standing under a part of the same thread of the right kind (one level deep), and one
    open row per thread, kind and words, as the database says."""
    entities = {r["id"]: r for r in by_tag["entity"]}
    parts = {r["id"]: r for r in by_tag["thread_part"]}
    open_keys: set[tuple[str, str, str]] = set()
    for r in by_tag["thread_part"]:
        thread = entities.get(r["thread_id"])
        if thread is None or not onto.is_a(thread["type"], "thread"):
            raise CampaignError(DAMAGED)
        if any(r[c] is not None and r[c] not in entities for c in ("who_id", "about_id")):
            raise CampaignError(DAMAGED)
        first = parts.get(r["first_id"])  # (the first row of its history, on the same thread)
        if first is None or first["thread_id"] != r["thread_id"] or first["kind"] != r["kind"]:
            raise CampaignError(DAMAGED)
        if r["under_id"] is not None:
            parent = parts.get(r["under_id"])
            wanted = (
                thread_parts.OBJECTIVE
                if r["kind"] == thread_parts.OBJECTIVE
                else thread_parts.REWARD
            )
            if (
                parent is None
                or parent["thread_id"] != r["thread_id"]
                or parent["kind"] != wanted
                or parent["under_id"] is not None
            ):
                raise CampaignError(DAMAGED)
        if r["status"] != thread_parts.REJECTED_PART and r["to_session_at"] is None:
            key = (r["thread_id"], r["kind"], r["words"].lower())
            if key in open_keys:
                raise CampaignError(DAMAGED)
            open_keys.add(key)


def _check_branches(by_tag: dict[str, list[dict[str, Any]]], onto: Ontology) -> None:
    """The live "branch of" links (#4471, quests design §6a): between two threads, one bigger
    thread at most for each, and never a loop. Checked on restore as on add and merge (Supervisor's
    ruling on #4471), unlike "led to", whose restore trusts the file (`_checked_rows`)."""
    types = {r["id"]: r["type"] for r in by_tag["entity"]}
    pairs = [
        (r["subject_id"], r["object_id"])
        for r in by_tag["relation"]
        if r["predicate"] == threads_mod.BRANCH_OF
        and r["status"] == "confirmed"
        and r["to_session_at"] is None
    ]
    # (a link whose ends are no longer both threads is left as it is: a kind change takes it off
    # today, but a file from before must still load, CLAUDE.md: a campaign is never lost)
    pairs = [
        (a, b)
        for a, b in pairs
        if onto.is_a(types.get(a, ""), "thread") and onto.is_a(types.get(b, ""), "thread")
    ]
    branches = [a for a, _ in pairs]
    if len(branches) != len(set(branches)) or any(
        threads_mod.loops_through(pairs, a) for a in branches
    ):
        raise CampaignError(DAMAGED)


def _db_value(column: str, value: Any) -> Any:
    return Jsonb(value) if column in ("sheet", "reading") and value is not None else value


def _type_term(r: dict[str, Any]) -> TypeTerm:
    return TypeTerm(
        r["key"], r["parent"], r["label"], r["description"], False, r["status"], r["replaced_by"]
    )


def _predicate_term(r: dict[str, Any]) -> PredicateTerm:
    return PredicateTerm(
        r["key"],
        r["label"],
        r["description"],
        tuple(r["subject_types"]),
        tuple(r["object_types"]),
        r["is_symmetric"],
        r["max_per_subject"],
        tuple(r["conflicts_with"]),
        r["parent"],
        False,
        r["status"],
        r["replaced_by"],
    )


def _check_terms(by_tag: dict[str, list[dict[str, Any]]]) -> None:
    """Entities and facts in a backup must use known kinds; extensions can't replace
    the core."""
    core = {t.key for t in CORE_TYPES} | {p.key for p in CORE_PREDICATES}
    # A campaign's own relationship that the core has since taken the name of is kept as a
    # deprecated row "replaced by" the core one (#1189); any other core key is damage.
    if any(r["key"] in core for r in by_tag["type"]) or any(
        r["key"] in core and not _replaced_by_core(r) for r in by_tag["predicate"]
    ):
        raise CampaignError(DAMAGED)
    onto = Ontology.build(
        (_type_term(r) for r in by_tag["type"]),
        (_predicate_term(r) for r in by_tag["predicate"]),
    )
    if any(r["type"] not in onto.types for r in by_tag["entity"]):
        raise CampaignError(DAMAGED)
    # A campaign's own two-way kind's connection carries its direction (#4388, as migration 0485
    # did for the rows already kept): a file from before has none, which the card reads one way.
    for r in by_tag["relation"]:
        own = onto.predicates.get(r["predicate"])
        if r["both_ways"] is None and own is not None and not own.core and own.symmetric:
            r["both_ways"] = True
    # A role belongs to a character; only a player character (or a person) has a player;
    # a link is on a character that is in the file.
    if any(
        (r["role"] is not None and not onto.is_a(r["type"], "character"))
        or (
            r["played_by"] is not None
            and r["role"] != "player_character"
            and r["type"] != "person"  # a person keeps their Discord ID here (#1188)
        )
        for r in by_tag["entity"]
    ):
        raise CampaignError(DAMAGED)
    # One live person for each Discord user, and a `plays` link goes from a person to a
    # character (the database enforces the first; a damaged file must not reach it).
    live_people = [
        r["played_by"]
        for r in by_tag["entity"]
        if r["type"] == "person" and r["status"] in ("proposed", "confirmed")
    ]
    if len(live_people) != len(set(live_people)) or any(
        r["played_by"] is None for r in by_tag["entity"] if r["type"] == "person"
    ):
        raise CampaignError(DAMAGED)
    kinds = {r["id"]: r["type"] for r in by_tag["entity"]}
    if any(
        kinds.get(r["subject_id"]) != "person"
        or not onto.is_a(kinds.get(r["object_id"], ""), "character")
        for r in by_tag["relation"]
        if r["predicate"] == "plays"
    ):
        raise CampaignError(DAMAGED)
    _check_states(onto, by_tag)
    # A link to the rules on an entry that is no character (#4241): a kind change once left them
    # behind, and a backup downloaded then can't be fixed by a migration, so such a link is left out
    # (and counted in the log) instead of refusing the file. A link to an entry the file doesn't
    # hold is still damage.
    characters = {r["id"] for r in by_tag["entity"] if onto.is_a(r["type"], "character")}
    if any(r["entity_id"] not in kinds for r in by_tag["rule_link"]):
        raise CampaignError(DAMAGED)
    kept = [r for r in by_tag["rule_link"] if r["entity_id"] in characters]
    if len(kept) != len(by_tag["rule_link"]):
        log.info("A restore left out %d rules links on entries that are no character",
                 len(by_tag["rule_link"]) - len(kept))  # fmt: skip
        by_tag["rule_link"] = kept
    if any(r["known"] != bool(r["rules_source"]) for r in by_tag["rule_link"]):
        raise CampaignError(DAMAGED)
    _check_story_languages(by_tag["story_language"], characters)
    _check_thread_parts(by_tag, onto)  # a thread's parts (#4471)
    _check_branches(by_tag, onto)  # a branch of a bigger thread (#4471)
    # a place's land, climate and ruler (#4256): on a place, ruled by a group, allowed there
    places = {r["id"]: r for r in by_tag["entity"] if onto.is_a(r["type"], "place")}
    groups = {r["id"] for r in by_tag["entity"] if onto.is_a(r["type"], "faction")}
    every = {r["id"] for r in by_tag["entity"]}
    open_keys: set[tuple[str, ...]] = set()
    cultures = {r["id"] for r in by_tag["culture"]}
    if len({r["name_key"] for r in by_tag["culture"]}) != len(by_tag["culture"]):
        raise CampaignError(DAMAGED)  # (one culture per name)
    # a road's condition (#4258) names a known road between two places in the file
    roads = {
        r["id"]
        for r in by_tag["relation"]
        if r["predicate"] == "route_to" and r.get("route_state", "") == ""
    }
    for r in by_tag["map_fact"]:
        if r["relation_id"] is not None:
            if r["relation_id"] not in roads:
                raise CampaignError(DAMAGED)
            place: Mapping[str, Any] | None = {"form": place_levels.ROUTE, "place_level": None}
        else:
            place = places.get(r["entity_id"])
        if r["culture_id"] is not None and r["culture_id"] not in cultures:
            raise CampaignError(DAMAGED)
        key = (
            r["entity_id"] or "", r["relation_id"] or "", r["layer"], r["value"],
            r["faction_id"] or "", r["culture_id"] or "", r["part"].lower(),
        )  # fmt: skip
        is_open = r["status"] != map_facts.REJECTED and r["to_session_at"] is None
        if is_open and key in open_keys:
            raise CampaignError(DAMAGED)  # (one open row per place, layer, value and part)
        if is_open:
            open_keys.add(key)
        if not is_open:  # (history: its place or group may have changed since; it must exist)
            if r["relation_id"] is None and (
                r["entity_id"] not in every or (r["faction_id"] or r["entity_id"]) not in every
            ):
                raise CampaignError(DAMAGED)
            continue
        if (
            place is None
            or (r["faction_id"] is not None and r["faction_id"] not in groups)
            or not map_facts.allowed_on(
                r["layer"], form=place.get("form"), level=place.get("place_level")
            )
        ):
            raise CampaignError(DAMAGED)
    if any(
        not _length_whole(r, on_a_route=r["predicate"] == "route_to") for r in by_tag["relation"]
    ):
        raise CampaignError(DAMAGED)  # (a route's stated length, #4255)
    if any(r["predicate"] not in onto.predicates for r in by_tag["relation"]):
        raise CampaignError(DAMAGED)


def _check_map_fact(r: Mapping[str, Any]) -> None:
    """One row of a place's land, climate or ruler (#4256), as the store writes it: a value the
    layer allows, a group for control and a word for the others, the text's words only with
    "other", and its own status, source and story time."""
    words, part = r["words"], r["part"]
    ints = ("from_session_at", "to_session_at", "from_game_time", "to_game_time")
    if not (
        is_id(r["id"])
        # (exactly one of a place or, for a condition only, a road: #4258)
        and (r["entity_id"] is None) != (r["relation_id"] is None)
        and is_id(r["entity_id"] or r["relation_id"])
        and (r["relation_id"] is None or r["layer"] == map_facts.CONDITION)
        and r["layer"] in map_facts.LAYERS
        and isinstance(r["value"], str)
        and isinstance(r["how"], str)
        and isinstance(words, str)
        and isinstance(part, str)
        and len(words) <= map_facts.WORDS_MAX
        and len(part) <= map_facts.WORDS_MAX
        and r["status"] in (map_facts.READ, map_facts.CONFIRMED, map_facts.REJECTED)
        and r["source"] in map_facts.RANK
        and isinstance(r["also_text"], bool)
        and isinstance(r["table_knows"], bool)
        and _valid("created_at", r["created_at"])
        and all(_valid(c, r[c]) for c in ints)
    ):
        raise CampaignError(DAMAGED)
    control = r["layer"] == map_facts.CONTROL
    named = r["culture_id"] is not None  # (a named culture, #4257 slice 3b: its value is '')
    if (
        control != (r["faction_id"] is not None)
        or (r["faction_id"] is not None and not is_id(r["faction_id"]))
        or (named and (r["layer"] != map_facts.CULTURE or not is_id(r["culture_id"])))
        or (control or named) != (r["value"] == "")
        or (r["value"] == map_facts.OTHER) != (words != "")
        or not map_facts.valid(r["layer"], r["culture_id"] or r["value"], r["how"])
    ):
        raise CampaignError(DAMAGED)


def _check_culture(r: Mapping[str, Any]) -> None:
    """One of the campaign's named cultures (#4257 slice 3b), as the store writes it."""
    if not (
        is_id(r["id"])
        and isinstance(r["name"], str)
        and 0 < len(r["name"]) <= map_facts.WORDS_MAX
        and r["name_key"] == place_peoples.culture_key(r["name"])
        and (r["lineage"] == "" or r["lineage"] in place_peoples.LINEAGES)
        and r["status"] in (map_facts.READ, map_facts.CONFIRMED, map_facts.REJECTED)
        and r["source"] in (map_facts.FROM_DM, map_facts.FROM_TEXT)
        and _valid("created_at", r["created_at"])
    ):
        raise CampaignError(DAMAGED)


def _check_story_languages(rows: Sequence[Mapping[str, Any]], characters: set[str]) -> None:
    """A character's languages from the story (#4229), as the store writes them: a character's,
    named in at most STORY_LANGUAGE_MAX characters, each kept once, its key made from its name."""
    seen: set[tuple[str, str]] = set()
    for r in rows:
        key = (r["entity_id"], r["name_key"])
        if (
            r["entity_id"] not in characters
            or not 0 < len(r["name"]) <= STORY_LANGUAGE_MAX
            or r["name_key"] != name_key(r["name"])
            or not r["name_key"]
            or key in seen
        ):
            raise CampaignError(DAMAGED)
        seen.add(key)


def _check_placed_readings(by_tag: dict[str, list[dict[str, Any]]]) -> None:
    """A placed reading (#4663) names the connection it was placed on, and the file holds it: a
    file can't pass a reading off as answered with nothing it became."""
    held = {str(r["id"]) for r in by_tag["relation"]}
    for c in by_tag["claim"]:
        if c["reading"] is not None and c["status"] == "confirmed" and c["fact_id"] not in held:
            raise CampaignError(DAMAGED)


def _check_claim(row: Mapping[str, Any]) -> None:
    """A claim in a file: a status a claim can have, a fact only when it was confirmed, and
    never a plan that someone says is waiting for the DM (a plan is never asked)."""
    if row["status"] not in CLAIM_STATUSES:
        raise CampaignError(DAMAGED)
    if not _reading_ok(row["reading"]):
        raise CampaignError(DAMAGED)
    if row["reading"] is not None and row["status"] == "confirmed" and row["fact_id"] is None:
        # A reading is placed as a belief, never kept as a fact: the DM's place answers it as
        # "confirmed" with the connection it became (`fact_id`, which `_check_placed_readings`
        # finds in the file). Before #4663 every placed reading was refused here, so a campaign
        # whose DM had placed one could not be restored.
        raise CampaignError(DAMAGED)
    if row["fact_id"] is not None and row["status"] != "confirmed":
        raise CampaignError(DAMAGED)
    if row["status"] == "proposed" and row["how"] == "plan":
        raise CampaignError(DAMAGED)


def _check_standing(onto: Ontology, by_tag: dict[str, list[dict[str, Any]]]) -> None:
    """Impressions and attitudes link entries in the file, between the kinds the screen allows,
    and only one of a pair is current (the database enforces the last; a damaged file must not
    reach it). Dates are checked by `_valid`."""
    kinds = {r["id"]: r["type"] for r in by_tag["entity"]}
    open_pairs: set[tuple[str, str, str]] = set()
    cultures = {r["id"] for r in by_tag["culture"]}
    for tag, held, aimed in (
        ("impression", "viewer_id", "subject_id"),
        ("attitude", "holder_id", "toward_id"),
    ):
        for r in by_tag[tag]:
            target = r[aimed]
            # Only what the database holds to: both ends are in the file and differ. (An entry
            # may have changed kind since the DM set this, so the kinds are not checked.)
            if r[held] not in kinds or (
                target is not None and (target not in kinds or r[held] == target)
            ):
                raise CampaignError(DAMAGED)
            if tag == "attitude":
                # (exactly one target: an entry, a lineage or a named culture in the file, #4229)
                others = (r.get("toward_lineage"), r.get("toward_culture_id"))
                if sum(x is not None for x in (target, *others)) != 1:
                    raise CampaignError(DAMAGED)
                if others[1] is not None and others[1] not in cultures:
                    raise CampaignError(DAMAGED)
                if r.get("status", biases.CONFIRMED) not in (biases.READ, biases.CONFIRMED):
                    raise CampaignError(DAMAGED)
                if target is not None and r.get("status") == biases.READ:
                    raise CampaignError(DAMAGED)  # (DMbot reads a bias toward a people only)
                if target is None:
                    if not biases.may_hold(onto, kinds[r[held]]):
                        raise CampaignError(DAMAGED)  # (never a person: the owner's rule)
                    target = f"{others[0] or ''}:{others[1] or ''}"  # (for the one-open check)
            if r["closed_at"] is None:
                key = (tag, r[held], target)
                if key in open_pairs:
                    raise CampaignError(DAMAGED)
                open_pairs.add(key)


def _check_states(onto: Ontology, by_tag: dict[str, list[dict[str, Any]]]) -> None:
    """A condition belongs to an entry in the file, one its kind can have, one current at a
    time (the database enforces the last; a damaged file must not reach it); only an item is
    one of a kind (#1267)."""
    kinds = {r["id"]: r["type"] for r in by_tag["entity"]}
    if any(
        r["unique_item"] is not None and not onto.is_a(r["type"], "item") for r in by_tag["entity"]
    ):
        raise CampaignError(DAMAGED)
    # only a place has a size (#4173), as the store says
    if any(
        (r.get("place_level") is not None and not onto.is_a(r["type"], "place"))
        # a size and who said it come together (#4173)
        or (r.get("place_level") is None) != (r.get("place_level_from") is None)
        # only a place has a form, and a form and who said it come together (#4173 slice 6a)
        or (r.get("form") is not None and not onto.is_a(r["type"], "place"))
        or (r.get("form") is None) != (r.get("form_from") is None)
        or not _length_whole(r, on_a_route=r.get("form") == "route")
        # an upload has its kind and a session its speakers, and nothing else has either (#5333)
        or (r.get("description_upload_kind") is not None) != (r.get("description_from") == "upload")
        or bool(r.get("description_speakers")) != (r.get("description_from") == "session")
        for r in by_tag["entity"]
    ):
        raise CampaignError(DAMAGED)
    if any(r["audience_limited"] and r["type"] != "clue" for r in by_tag["entity"]):
        raise CampaignError(DAMAGED)  # only a clue has an audience (#1649)
    parties = [r for r in by_tag["entity"] if r["party"]]
    if len(parties) > 1 or any(r["type"] != "faction" for r in parties):
        raise CampaignError(DAMAGED)  # at most one party, and it is a group (#1655)
    if any(
        bool(r.get("setting")) != (r.get("setting_from") in place_levels.FROM)
        for r in by_tag["entity"]
    ):
        raise CampaignError(DAMAGED)  # a setting says who set it, and only a setting does (2b)
    settings = [r for r in by_tag["entity"] if r.get("setting")]
    if len(settings) > 1 or any(
        not onto.is_a(r["type"], "place") or r.get("place_level") not in place_levels.SETTING_LEVELS
        for r in settings
    ):
        raise CampaignError(DAMAGED)  # at most one setting, and it is a place (#4173)
    _check_standing(onto, by_tag)
    open_for: set[str] = set()
    for r in by_tag["state"]:
        if r["entity_id"] not in kinds:
            raise CampaignError(DAMAGED)
        if r["closed_at"] is not None:
            continue  # history: an entry that became another kind keeps what it was
        allowed = conditions_for(onto, kinds[r["entity_id"]])
        if allowed is None or r["condition"] not in allowed or r["entity_id"] in open_for:
            raise CampaignError(DAMAGED)
        open_for.add(r["entity_id"])


def _check_evidence(raw: dict[str, Any]) -> None:
    """A link row from a file: one owner (a connection or a belief), a known kind, a short target
    or none (a placeholder), and the session and time as whole numbers. Untrusted."""
    owner_ok = (raw["relation_id"] is None) != (raw["belief_id"] is None)
    ids_ok = all(raw[c] is None or is_id(raw[c]) for c in ("relation_id", "belief_id")) and is_id(
        raw["id"]
    )
    target = raw["target_id"]
    target_ok = target is None or (
        isinstance(target, str) and 1 <= len(target) <= evidence.TARGET_MAX
    )
    ints_ok = (
        all(
            raw[c] is None
            or (isinstance(raw[c], int) and not isinstance(raw[c], bool) and raw[c] >= 0)
            for c in ("session_started_at", "added_at")
        )
        and raw["added_at"] is not None
    )
    if not (owner_ok and ids_ok and target_ok and ints_ok and raw["kind"] in evidence.KINDS):
        raise CampaignError(DAMAGED)


def _tidy_evidence(by_tag: dict[str, list[dict[str, Any]]]) -> None:
    """What a file's links may point at, whatever the file says (it is untrusted): a line is never
    brought back (its reference names a speaker, and a restored campaign has none of those
    lines), and a claim, clue or event must be a row of this same file, else the link is a
    placeholder. A belief's old list and a claim's `lines` are not read from a file for the same
    reason (they hold line references, which name speakers)."""
    held = {r["id"] for r in by_tag["belief"]}
    for row in by_tag["belief"]:
        row["evidence_ids"] = []
        # a lineage link to a belief the file does not hold (or to itself) is a placeholder, and
        # a link always says how (the database's rule); a file is never refused for it
        if row["derived_from"] is not None and (
            row["derived_from"] not in held or row["derived_from"] == row["id"]
        ):
            row["derived_from"] = None
    for row in by_tag["claim"]:  # an older file's references are not brought back (#2676)
        row["lines"] = []
    claims = {r["id"] for r in by_tag["claim"]}
    entity_kind = {r["id"]: r["type"] for r in by_tag["entity"]}
    for row in by_tag["evidence"]:
        if row["kind"] == evidence.SOURCE and row["target_id"] not in entity_kind:
            row["target_id"] = None  # (the entry it names is not in the file)
        kind, target = row["kind"], row["target_id"]
        if (
            kind == evidence.LINE
            or (kind == evidence.CLAIM and target not in claims)
            or (kind in (evidence.CLUE, evidence.EVENT) and entity_kind.get(target) != kind)
        ):
            row["target_id"] = None


_READING_KEYS: dict[str, type | tuple[type, ...]] = {
    "view": str, "confidence": (int, float), "status": str, "because": str, "manipulated_by": str,
    "new_assertion": bool, "dm_confirms": bool,
}  # fmt: skip


def _reading_ok(reading: object) -> bool:
    """A claim's reading from a file: none, or exactly the keys a reading has, each the right kind
    of value, a known status, a confidence from 0 to 1, a view that is the party, the truth or a
    character's, and short words. Untrusted."""
    if reading is None:
        return True
    extra = {"liar", "spoken_at", "thread_id"}  # (each only on some readings)
    if not isinstance(reading, dict) or set(reading) - extra != set(_READING_KEYS):
        return False
    if "thread_id" in reading and not is_id(reading["thread_id"]):
        return False  # the mystery a guess is about (#4655): an entry's id
    optional = tuple(
        (key, kind)
        for key, kind in (("liar", str), ("spoken_at", int), ("thread_id", str))
        if key in reading
    )
    for key, kind in (*_READING_KEYS.items(), *optional):
        value = reading[key]
        if not isinstance(value, kind) or (kind is not bool and isinstance(value, bool)):
            return False
        if isinstance(value, str) and len(value) > NAME_MAX + 3:
            return False
    view = reading["view"]
    return (
        reading["status"] in BELIEF_STATUSES
        and 0 <= reading["confidence"] <= 1
        and (view in ("party", "truth") or (view.startswith("pc:") and len(view) > 3))
    )
