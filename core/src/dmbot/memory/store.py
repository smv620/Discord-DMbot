"""Campaign memory storage (docs/PLAN.md, "Campaign memory (EntityBot)", #126).

EntityBot is the only writer, through this class. Every write:
- runs in one per-server transaction (`Database.guild`), filters on server AND campaign,
  and can only link rows of the same campaign (composite foreign keys);
- is logged row by row in `memory_changes`, grouped in a numbered batch, so any
  operation can be undone with `undo(batch)`;
- bumps the campaign's `memory_version` and sends a Postgres NOTIFY carrying only the
  campaign ID and version (notifications skip row-level security, so never names), so
  copies held in memory can reload.

Only the DM's word confirms anything (`source="dm"`); other sources propose.
"""

from __future__ import annotations

import asyncio
import dataclasses
import itertools
import logging
import time
import unicodedata
from collections import Counter
from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Awaitable,
    Callable,
    Collection,
    Iterable,
    Mapping,
    Sequence,
)
from contextlib import asynccontextmanager
from typing import Any, LiteralString

from psycopg import errors, sql

from dmbot.db import Conn, Database, row_int
from dmbot.memory import (
    as_of,
    beliefs,
    bias_read,
    biases,
    descriptions,
    evidence,
    gate,
    graph_review,
    heard_rules,
    kin,
    kind_offers,
    knowers,
    language_rows,
    lineage,
    link_words,
    map_fact_store,
    merge_restore,
    notify,
    party_record,
    place_levels,
    place_words,
    report_fixed,
    reputation_words,
    route_length,
    route_words,
    standing,
    states,
    thread_parts,
    thread_read,
    told,
    whereabouts,
    world_notes,
)
from dmbot.memory import description_from as dfrom
from dmbot.memory import hand_over as hand_over_mod
from dmbot.memory import isolated as isolated_mod
from dmbot.memory import join_questions as join_questions_mod
from dmbot.memory import lies as lies_mod
from dmbot.memory import map_facts as mf
from dmbot.memory import name_found as name_found_mod
from dmbot.memory import party as party_mod
from dmbot.memory import same_person as same_person_mod
from dmbot.memory import secret_questions as secret_questions_mod
from dmbot.memory import short_names as short_names_mod
from dmbot.memory import tags as tags_mod
from dmbot.memory import thread_clues as clues_mod
from dmbot.memory import thread_guesses as guesses_mod
from dmbot.memory import thread_progress as tp_mod
from dmbot.memory import threads as threads_mod
from dmbot.memory import unnamed as unnamed_mod
from dmbot.memory import visit_times as visit_times_mod
from dmbot.memory import visit_when as visit_when_mod
from dmbot.memory import worked_out as worked_out_mod
from dmbot.memory._changes import (
    ALIASES,
    ATTITUDES,
    BELIEFS,
    BY_NAME,
    CHANGED_SINCE,
    CLAIMS,
    CORRECTIONS,
    DEPENDENTS,
    ENTITIES,
    FLAGS,
    IMPRESSIONS,
    KNOWERS,
    MENTIONS,
    NOT_FOUND,
    PERSPECTIVES,
    PLAN_SAME_AS,
    PREDICATES,
    RELATIONS,
    RULE_LINKS,
    SHEETS,
    STATES,
    STORY_LANGUAGES,
    THREAD_GUESSES,
    TYPES,
    Changes,
    Scope,
    Table,
    undo_batch,
)
from dmbot.memory.checks import (
    HELD_TWICE,
    NESTS,
    Ended,
    check_relation,
    duplicate_of,
    ordered,
    waiting_guess,
)
from dmbot.memory.clues import CLUE, KNOWS, NEEDS_SOMEONE, ONLY_CHARACTERS, ONLY_CLUES
from dmbot.memory.importance_rank import MET_IN_PLAY
from dmbot.memory.list_names import split_list
from dmbot.memory.lookalikes import Name as LookAlikeName
from dmbot.memory.lookalikes import family_of
from dmbot.memory.lookalikes import find as find_look_alikes
from dmbot.memory.lookalikes import pair as not_same_pair
from dmbot.memory.lookup import CampaignLookup, LookupData
from dmbot.memory.lore_knowledge import SECTION_MAX
from dmbot.memory.models import (
    AFFECTED,
    ALIAS_KINDS,
    BACKGROUND_SOURCE,
    CLAIM_CONFIRMED,
    CLAIM_DROPPED,
    CLAIM_PROPOSED,
    CLASS,
    CONFIRMED,
    CREATURE_TYPE,
    DEED,
    DEED_KINDS,
    DEED_NAME_MAX,
    DEED_TEXT_MAX,
    DEED_VIEWERS_MAX,
    DESCRIPTION_MAX,
    DETAIL_MAX,
    DID,
    DM,
    END_REASONS,
    ENDED,
    FACT_STATUSES,
    FIX,
    KEEP,
    KNOWS_HOWS,
    KNOWS_MET,
    LANGUAGE_NOT,
    LINE_REF_MAX,
    LINK_EDITIONS,
    LINK_KINDS,
    LINK_NAME_MAX,
    LINK_SOURCE_MAX,
    LIST_MAX,
    LIVE,
    MENTION_METHODS,
    MERGE_MANY_MAX,
    MERGED,
    NAME_MAX,
    NPC,
    PARTY_SOURCE,
    PLAYER_CHARACTER,
    PLAYERS_TEXT_MAX,
    PRONOUNCED,
    PROPOSED,
    REJECTED,
    ROLES,
    SEEN,
    SETTING_GUESS_SOURCE,
    SHORT_NAME_SOURCE,
    SOURCES,
    SPECIES,
    STORY_LANGUAGE_MAX,
    THREAD_TYPES,
    UPLOAD_KINDS,
    UPLOAD_OWN_WRITING,
    WHEN_FROMS,
    WHEN_WORDS_MAX,
    WHO_SOURCE,
    WORKED_OUT_SOURCE,
    Alias,
    Belief,
    Correction,
    Entity,
    Flag,
    FoldJoinFailed,
    GroupHint,
    GroupJoined,
    Heard,
    HeardCount,
    Known,
    MemoryRuleError,
    MoreNames,
    NewName,
    Opinion,
    PeopleSuggestion,
    Perspective,
    Relation,
    RuleLink,
    SaidAsSuggestion,
    SplitName,
    State,
    StoryLanguage,
    TooLateToUndo,
    Trait,
    WaitingJoin,
    Written,
    check_status_change,
    clean_text,
    days,
    is_id,
    knows_rank,
    lookup_key,
    name_key,
    new_id,
    spelling_key,
    when_fits,
)
from dmbot.memory.ontology import (
    ACTIVE,
    CORE_PREDICATES,
    DEPRECATED,
    DISGUISED_AS,
    DM_WORD_REFUSED,
    FALLBACK_PREDICATE,
    LABEL_MAX,
    MAX_NEW_TERMS_PER_SESSION,
    PERSON_NOT_LISTED,
    Ontology,
    PredicateTerm,
    TypeTerm,
    check_named,
    decode_not_this,
    encode_not_this,
    is_dm_word,
    resolve_kind,
)
from dmbot.memory.sounds import sound_codes
from dmbot.memory.voice import split_effect_note
from dmbot.names import not_names
from dmbot.timebot import when_words as when_words_mod
from dmbot.timebot.calendar import names_of as calendar_names
from dmbot.timebot.stamp import game_time_at, group_at, group_of_speakers
from dmbot.timebot.store import ClockStore

log = logging.getLogger(__name__)


CHOICES_MAX = 25  # (a Discord menu's options)


@dataclasses.dataclass(frozen=True, slots=True)
class JoinChoices:
    """The "Let me choose" page (#4537 slice 4c): the question's characters (in the party now), the
    sessions (start, number, character → how many) and story threads (id, name, character → how
    many) with something to give, and how many of each there are in all."""

    members: list[str]
    sessions: list[tuple[int, int, dict[str, int]]]
    threads: list[tuple[str, str, dict[str, int]]]
    sessions_in_all: int
    threads_in_all: int
    nobody_caught_up: bool  # (no one else in the party to catch up from yet)


@dataclasses.dataclass(frozen=True, slots=True)
class PartyAndOthers:
    """`MemoryStore.party_and_others`: the current party in order, those who left, NPCs."""

    party: list[tuple[str, str]]
    left: dict[str, tuple[str, str]]
    npcs: dict[str, str]


@dataclasses.dataclass(frozen=True, slots=True)
class PartyAtSession:
    """`MemoryStore.party_at_session`: the party at one session and what it knows (#4877)."""

    members: tuple[str, ...]  # (entry ids; empty when no player character covers the session)
    seen: gate.Visible  # (`Viewer.party_at(members)`: common knowledge only when empty)

    @property
    def entries(self) -> frozenset[str]:
        """The entries that party knows in their own right (`(ENTRY, id)` in its view), and its
        own members: the gate's "all" mode counts a member's own entry as known only when every
        other member holds a row on it, and a joiner is asked, never copied (§5), so without this
        a recap could not name the characters at its own table (#4877 review)."""
        known = frozenset(i for (k, i) in self.seen.sureness if k == gate.ENTRY)
        return known | frozenset(self.members)


PERSON = "person"
PLAYS = "plays"
TRAVELS_WITH = "travels_with"  # a companion goes along with a player character or the party
# The version of the core `plays` definition, so a link made by DMbot is never behind (#1189).
PLAYS_VERSION = next(p.version for p in CORE_PREDICATES if p.key == PLAYS)
NOT_HERE = "That campaign doesn't exist in this server."
# Only a place has a size (#4173)
ONLY_PLACES = "Only a place has a size, and this isn't a place now."
# The campaign's setting (#4173 slice 2): a confirmed place no smaller than a region
SETTING_LEVELS = place_levels.SETTING_LEVELS
SETTING_PLACE = "Confirm this place first, then make it the setting."
SETTING_SIZE = "Tap 📏 Size and kind first and pick Region or bigger."
SETTING_NO_NAME = "Type the world's name, then try again."
SETTING_TYPED_SMALL = (
    "That place is smaller than a region. Open it under Names, tap 📏 Size and kind and pick "
    "Region or bigger, or type another name."
)
SETTING_TWO = (
    "More than one place has that name. Open the one you mean and tap 🌍 Make it the setting."
)
# How two people know each other is a `knows` thing only (#3881).
# A connection's direction set by the DM (#4154), refused in plain words
ROLE_ONE_WAY = "That family role only reads one way (like niece). Pick one of the arrows instead."
DIRECTION_DM_ONLY = "Only the DM can change which way a connection reads."
KNOWS_HOW_ONLY = (
    "That connection isn't about two people knowing each other any more."
    " Open the name card again to see it."
)
ANALYZE_AFTER_NAMES = 500  # a list this long refreshes the planner's statistics (#2376)
INT64_MAX = 2**63 - 1
# For a lookup of a few rows (one key). Reads of a whole campaign's names or facts use
# _live_ids instead: joined to a campaign with no table statistics yet (one just given
# a long list), Postgres compared every name with every entry, 1.4 s for 2,000 (#598).
# The names a yes on the new card may turn into "change to" rules (#5133 slice 3c-2b): heard ones.
HEARD_KINDS = frozenset({"misheard", "old"})

_LIVE_ENTITY_IDS = (
    " (SELECT id FROM memory_entities WHERE guild_id = %s AND campaign_id = %s"
    " AND status IN ('proposed', 'confirmed'))"
)


async def _copy_name_session(w: Scope, from_id: str, to_ids: Sequence[str]) -> None:
    """The parts of a split name were made in the same session as the whole (#4043): without
    this, the split-party check would guess from the time of the split."""
    if not to_ids:
        return
    await w.conn.execute(
        "INSERT INTO memory_name_sessions (guild_id, campaign_id, entity_id, session_started_at)"
        " SELECT s.guild_id, s.campaign_id, t.id, s.session_started_at"
        " FROM memory_name_sessions s CROSS JOIN unnest(%s::text[]) AS t(id)"
        " WHERE s.guild_id = %s AND s.campaign_id = %s AND s.entity_id = %s"
        " ON CONFLICT DO NOTHING",
        (list(to_ids), *w.ids, from_id),
    )


async def _copy_name_sources(w: Scope, from_id: str, to_ids: Sequence[str]) -> None:
    """The uploads one entry was read from, given to entries made out of it in the same change (a
    list split into its names, #3383): each part was read from the same upload (#3675). Not in the
    change log: an Undo removes the parts, and their rows go with them (the foreign key)."""
    if not to_ids:
        return
    await w.conn.execute(
        "INSERT INTO memory_name_sources (guild_id, campaign_id, entity_id, upload_key, label,"
        " created_at, heading)"
        " SELECT s.guild_id, s.campaign_id, t.id, s.upload_key, s.label, s.created_at, s.heading"
        " FROM memory_name_sources s CROSS JOIN unnest(%s::text[]) AS t(id)"
        " WHERE s.guild_id = %s AND s.campaign_id = %s AND s.entity_id = %s"
        " ON CONFLICT DO NOTHING",
        (list(to_ids), *w.ids, from_id),
    )


def _trait_rows(w: Changes, entity_id: str, traits: Sequence[Trait]) -> list[dict[str, Any]]:
    """The rules-link rows for a new character's lineage and classes (#2959 item 3), checked as
    `set_rule_link` checks one: one lineage (the first), classes without repeats, a known link
    only with its source. A trait that fails a check is left out; the name is kept."""
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for t in traits:
        name = clean_text(t.name, LINK_NAME_MAX)
        source = t.rules_source if t.known else ""
        if (
            t.kind not in (SPECIES, CLASS)
            or not name
            or (t.known and not 0 < len(source) <= LINK_SOURCE_MAX)
            or (t.edition is not None and t.edition not in LINK_EDITIONS)
        ):
            continue
        key = (t.kind, source, name_key(name))
        if key in seen or (t.kind == SPECIES and any(k[0] == SPECIES for k in seen)):
            continue
        seen.add(key)
        rows.append(
            {
                "id": new_id(), "entity_id": entity_id, "kind": t.kind, "rules_source": source,
                "name": name, "edition": t.edition, "known": t.known, "created_at": w.now,
            }
        )  # fmt: skip
    return rows


async def _live_ids(scope: Scope, among: Collection[str] | None = None) -> set[str]:
    """The campaign's live entries (proposed or confirmed), or those of `among`, to filter
    its names and facts by in Python: plain reads, never a join that can go quadratic
    (#598). Read in the same snapshot as the rows they filter."""
    if among is not None:
        cur = await scope.conn.execute(
            "SELECT id FROM memory_entities WHERE guild_id = %s AND campaign_id = %s"
            " AND status IN ('proposed', 'confirmed') AND id = ANY(%s)",
            (*scope.ids, sorted(among)),
        )
    else:
        cur = await scope.conn.execute(
            "SELECT id FROM memory_entities WHERE guild_id = %s AND campaign_id = %s"
            " AND status IN ('proposed', 'confirmed')",
            scope.ids,
        )
    return {str(r["id"]) for r in await cur.fetchall()}


PARTY_NAME = "The party"
# (`web_actions` matches this text to give the website its own refusal word: reword both together.)
NAMES_NOT_SHOWN = "Show both names to the players first, then this connection."
ONLY_DM_SAYS = "Only the DM can say that."
NOT_A_VISIT = "That isn't a place someone was seen in. Open the name card again to see the list."
TWO_ENTRIES = "A relationship needs two different entries."
# (#4173 slice 3: an assumed parent never goes over one the story or the DM said)
STATED_PARENT = "That place is already inside another place."
ASSUMED_FIRST = (
    "DMbot assumed where that place is. Tap ✅ That's right on the place's own card first."
)
SAY_WHO_PLAYS = "Say who plays a character on the character itself."
DESCRIBED_AS = "Say who they are described as."
WORD_TOO_LONG = "That relationship word is too long."
COMPANION_NOT_NPC = "Only a character who isn't a player character can be a companion."  # (#5164)
COMPANION_PARTY_SOURCE = "Only the DM or a session can say who travels with the party."
COMPANION_TARGET = "A companion travels with a player character or with the party."
LED_TO_KINDS = "A clue, an event or a thread can lead to a thread or an event."
LED_TO_CONFIRM = "One of them isn't confirmed yet. Confirm it, then try again."
LED_TO_LOOP = "That would make a loop: the other one already led here."
# A branch of a bigger thread (#4471, quests design §6a): one bigger thread at most, never a loop.
BRANCH_KINDS = "Only a story thread can be a branch of another story thread."
BRANCH_LOOP = "That would make a loop: that thread is already a branch of this one."
BRANCH_ONE = "It is already a branch of another thread. Take that off first."
UNDO_BRANCH = (
    "Undoing this would make a loop of branches, or give a thread two bigger ones. Take one of "
    "them away first."
)
MERGE_BRANCH = (
    "These two can't be joined yet: it would make a loop of branches, or give one thread two "
    "bigger ones. Take away one of those branch links first."
)
UNDO_LED_TO_LOOP = "Undoing this would make a loop of 'led to' links. Take one of them away first."
MERGE_LED_TO_LOOP = (
    "These two can't be joined yet: one led to something that led to the other, and joining them "
    "would make a loop. Take away one of those “led to” links first."
)

# An unnamed relative kept as kin with no stated tie to its character (#4636 part 1): it stays a
# question, and the sure step counts it as waiting, never refused.
NO_KIN_TIE = "Nothing in your notes says how they're connected yet, so it's still a question."

# The refusals of `add_relation` and `add_unnamed` that may be written to the log (#4161): fixed
# sentences with no name, alias, role or detail in them, defined above (or `_changes.NOT_FOUND`).
# Anything else, a message built from a value, is logged as "unlisted rule" and its class: logs hold
# ids and codes, never a campaign's words (CLAUDE.md). A new fixed sentence these two paths raise is
# added here; one built from a value never is.
LOGGABLE_REFUSALS: tuple[str, ...] = (
    NOT_FOUND,
    ONLY_DM_SAYS,
    TWO_ENTRIES,
    SAY_WHO_PLAYS,
    DESCRIBED_AS,
    WORD_TOO_LONG,
    COMPANION_NOT_NPC,
    COMPANION_PARTY_SOURCE,
    COMPANION_TARGET,
    LED_TO_KINDS,
    LED_TO_CONFIRM,
    LED_TO_LOOP,
)


def refusal_for_log(exc: BaseException) -> str:
    """A rule's refusal in words the log may hold: its own sentence if it is one of
    `LOGGABLE_REFUSALS`, otherwise "unlisted rule (ClassName)" and nothing of its text."""
    text = str(exc)
    return text if text in LOGGABLE_REFUSALS else f"unlisted rule ({type(exc).__name__})"


DUE_MAX = 120  # letters in a promise's due note
THREAD_KINDS_ONLY = "A thread is a quest, a mystery, a hook, a goal or a promise."
STANDING_VIEWERS = ("character", "faction", "place")
STANDING_SUBJECTS = ("character", "faction", "people")
STANDING_BETWEEN = (
    "Reputation is how a character, group or place feels about a character, group or people."
    " Pick one of those."
)
ATTITUDE_BETWEEN = "An attitude is a group's or a place's feeling toward a whole people."

# ---- conversions ---------------------------------------------------------------------


def _merged_form(kept: dict[str, Any], gone: dict[str, Any]) -> dict[str, Any]:
    """A merged place's form (#4173 slice 6a): the DM's word over DMbot's read, then the kept
    entry's, as for its size."""
    for row in sorted((kept, gone), key=lambda r: r.get("form_from") != place_levels.BY_DM):
        if row.get("form") is not None:
            return {"form": row["form"], "form_from": row["form_from"]}
    return {"form": None, "form_from": None}


_LENGTH = ("length_words", "length_amount", "length_unit", "length_approx", "length_from")
NO_LENGTH: dict[str, Any] = dict.fromkeys(_LENGTH) | {"length_approx": False}


def _length_of(row: Mapping[str, Any]) -> dict[str, Any]:
    """A row's stated route length (#4255), as its five columns."""
    return {k: row.get(k, NO_LENGTH[k]) for k in _LENGTH}


def _merged_length(kept: dict[str, Any], gone: dict[str, Any]) -> dict[str, Any]:
    """A merged route's stated length (#4255): the DM's word over DMbot's read, then the kept
    entry's, as for its form."""
    for row in sorted((kept, gone), key=lambda r: r.get("length_from") != place_levels.BY_DM):
        if row.get("length_words") is not None:
            return _length_of(row)
    return dict(NO_LENGTH)


LENGTH_CHANGED = "That length has changed. Open the card again to see it."
ROUTE_GONE = "That route isn't there any more."


def _stated_length(row: Mapping[str, Any]) -> route_length.Length | None:
    if row.get("length_words") is None:
        return None
    amount = row.get("length_amount")
    return route_length.Length(
        str(row["length_words"]), float(amount) if amount is not None else None,
        row.get("length_unit"), bool(row.get("length_approx")),
    )  # fmt: skip


async def _route_target(w: Changes, target_id: str, on: str) -> tuple[Table, dict[str, Any]]:
    """The row a route's length lives on (#4255): a live `route_to` connection, or a kept route
    place. MemoryRuleError(ROUTE_GONE) for anything else (gone, rejected, or not a route)."""
    if on == "connection":
        row = await w.get(RELATIONS, target_id)
        if row is None or row["predicate"] != route_words.ROUTE_TO or row["status"] == REJECTED:
            raise MemoryRuleError(ROUTE_GONE)
        return RELATIONS, row
    if on == "place":
        row = await w.get(ENTITIES, target_id)
        if row is None or row.get("form") != "route" or row["status"] == REJECTED:
            raise MemoryRuleError(ROUTE_GONE)
        return ENTITIES, row
    raise ValueError(on)


def _check_can_hide(current: Mapping[str, Any]) -> None:
    """The rule of the DM's 👁️ Hide from players, for every way an entry is hidden."""
    if (
        current["type"] == PERSON
        or current["party"]
        or current["role"] == PLAYER_CHARACTER
        or current["played_by"] is not None
    ):  # a player's character is named in the transcript file and the table list
        raise MemoryRuleError("A player's character can't be hidden from the players.")


async def _merged_stays_public(
    w: Changes,
    keep_id: str,
    gone_id: str,
    kept: Mapping[str, Any],
    gone: Mapping[str, Any],
    merged: dict[str, Any],
) -> None:
    """Public never becomes secret by itself (#4524, ruling B): when either entry of a merge is
    shown to the players, the merged one stays shown, and the hiding it would have taken from the
    other is asked as a 🤫 question instead. Only the DM's own choice (`dm_chose_secret`) merges
    into a hidden one. An entry known only to some player characters is not shown to the rest:
    its knowers' rows move with the merge, so they keep knowing, and nothing is unhidden (that
    would tell every player what only some know)."""
    from dmbot.memory import secret_questions

    taking = {f: True for f in ("audience_limited", "hidden_from_players") if merged[f]}
    if not taking:
        return
    if not (knowers.entry_shown(dict(kept)) or knowers.entry_shown(dict(gone))):
        return
    for flag in taking:
        merged[flag] = False
    await secret_questions.ask(w, secret_questions.NARROW, "memory_entities", keep_id, taking)


def _merged_size(kept: dict[str, Any], gone: dict[str, Any]) -> dict[str, Any]:
    """How big a merged place is (#4173): the DM's word over DMbot's read, then the kept entry's."""
    for row in sorted((kept, gone), key=lambda r: r.get("place_level_from") != place_levels.BY_DM):
        if row.get("place_level") is not None:
            return {"place_level": row["place_level"], "place_level_from": row["place_level_from"]}
    return {"place_level": None, "place_level_from": None}


def _entity(r: dict[str, Any]) -> Entity:
    return Entity(
        r["id"], r["type"], r["name"], r["description"], r["status"], r["merged_into"],
        r["source"], r["created_at"], r["played_by"], r["role"], r["needs_look"], r["unique_item"],
        r["audience_limited"], r["party"], r["hidden_from_players"], r["made_before_name_gate"],
        r["manipulated_by"],
        r["unnamed"], r["unnamed_anchor"], r["unnamed_role"], r["unnamed_what"],
        r.get("players_text"), place_level=r.get("place_level"),
        place_level_from=r.get("place_level_from"), setting=bool(r.get("setting")),
        setting_from=r.get("setting_from"),
        form=r.get("form"), form_from=r.get("form_from"),
        length_words=r.get("length_words"), length_amount=r.get("length_amount"),
        length_unit=r.get("length_unit"), length_approx=bool(r.get("length_approx")),
        length_from=r.get("length_from"), described=r.get("described") or None,
    )  # fmt: skip


def _story_language(r: dict[str, Any]) -> StoryLanguage:
    return StoryLanguage(r["id"], r["entity_id"], r["name"], r["srd"], r["given_by"])


# Who understands this? (#4229): a sheet's languages in its own order, then (only for a character
# with no sheet) the story's, oldest first. A sheet whose `languages` is not a list counts as none.
_LANGUAGES_KNOWN: LiteralString = (
    "SELECT s.entity_id, lang.name, 'sheet' AS given_by, lang.n AS seq"
    " FROM character_sheets s,"
    " jsonb_array_elements_text(CASE WHEN jsonb_typeof(s.sheet->'languages') = 'array'"
    "   THEN s.sheet->'languages' ELSE '[]'::jsonb END) WITH ORDINALITY AS lang(name, n)"
    " WHERE s.guild_id = %s AND s.campaign_id = %s AND s.entity_id = ANY(%s)"
    " UNION ALL"
    " SELECT l.entity_id, l.name, l.given_by, l.created_at AS seq"
    " FROM memory_story_languages l"
    " WHERE l.guild_id = %s AND l.campaign_id = %s AND l.entity_id = ANY(%s)"
    "   AND l.given_by <> 'not'"  # (LANGUAGE_NOT, the DM's no: #4362)
    "   AND NOT EXISTS (SELECT 1 FROM character_sheets s2 WHERE s2.guild_id = l.guild_id"
    "     AND s2.campaign_id = l.campaign_id AND s2.entity_id = l.entity_id)"
    " ORDER BY 1, 4, 2"
)


def _rule_link(r: dict[str, Any]) -> RuleLink:
    return RuleLink(
        r["id"], r["entity_id"], r["kind"], r["rules_source"], r["name"], r["edition"], r["known"],
        r["created_at"],
    )  # fmt: skip


SAID_AS_MAX = 80  # characters of a spelling for the narrator


def _alias(r: dict[str, Any]) -> Alias:
    return Alias(
        r["id"], r["entity_id"], r["text"], r["key"], r["kind"], r["used_by"], r["secret"],
        r["status"], tuple(r["sound_codes"]), r["source"], r["created_at"], r["said_as"],
    )  # fmt: skip


def _relation(r: dict[str, Any]) -> Relation:
    # (a connection kept before #3628 may still carry the claim's "happened to them" note if an
    # Undo of an old change put it back: it is not part of the detail, #3650. This covers what reads
    # through here, Discord's cards and checks; the readers with their own SQL rely on migration
    # 0375, and a restored backup is cleaned as it loads)
    detail = split_effect_note(r["detail"])[0] if r["detail"] else r["detail"]
    return Relation(
        r["id"], r["subject_id"], r["predicate"], r["object_id"], detail,
        float(r["confidence"]), r["status"], r["source"], tuple(r["mention_ids"]),
        r["from_session_at"], r["to_session_at"], r["from_game_time"], r["to_game_time"],
        r["secret"], r["created_at"], r["definition_version"], r["unrevealed"], r["directional"],
        r.get("decided"), r.get("via_alias_id"), str(r.get("knows_how") or ""),
        r.get("end_reason"), r.get("both_ways"), bool(r.get("assumed")),
        str(r.get("route_state") or ""),
        length_words=r.get("length_words"), length_amount=r.get("length_amount"),
        length_unit=r.get("length_unit"), length_approx=bool(r.get("length_approx")),
        length_from=r.get("length_from"), hand_over=str(r.get("hand_over") or ""),
        hand_over_from=str(r.get("hand_over_from") or ""),
        when_words=str(r.get("when_words") or ""), when_earliest=r.get("when_earliest"),
        when_latest=r.get("when_latest"), when_from=str(r.get("when_from") or ""),
        when_in=str(r.get("when_in") or ""), learned_game_time=r.get("learned_game_time"),
    )  # fmt: skip


def _relation_row(rel: Relation) -> dict[str, Any]:
    return {
        "id": rel.id,
        "subject_id": rel.subject_id,
        "predicate": rel.predicate,
        "object_id": rel.object_id,
        "detail": rel.detail,
        "confidence": rel.confidence,
        "status": rel.status,
        "source": rel.source,
        "mention_ids": list(rel.mention_ids),
        "from_session_at": rel.from_session_at,
        "to_session_at": rel.to_session_at,
        "from_game_time": rel.from_game_time,
        "to_game_time": rel.to_game_time,
        "secret": rel.secret,
        "created_at": rel.created_at,
        "definition_version": rel.definition_version,
        "unrevealed": rel.unrevealed,
        "directional": rel.directional,
        "decided": rel.decided,
        "via_alias_id": rel.via_alias_id,
        "knows_how": rel.knows_how,
        "end_reason": rel.end_reason,
        "both_ways": rel.both_ways,
        "assumed": rel.assumed,
        "route_state": rel.route_state,
        "length_words": rel.length_words,
        "length_amount": rel.length_amount,
        "length_unit": rel.length_unit,
        "length_approx": rel.length_approx,
        "length_from": rel.length_from,
        "hand_over": rel.hand_over,
        "hand_over_from": rel.hand_over_from,
        "when_words": rel.when_words,
        "when_earliest": rel.when_earliest,
        "when_latest": rel.when_latest,
        "when_from": rel.when_from,
        "when_in": rel.when_in,
        "learned_game_time": rel.learned_game_time,
    }


def _correction(r: dict[str, Any]) -> Correction:
    return Correction(
        r["id"], r["heard"], r["heard_key"], r["entity_id"], r["action"], r["source"],
        r["created_at"],
    )  # fmt: skip


def _flag(r: dict[str, Any]) -> Flag:
    return Flag(r["id"], r["kind"], r["relation_id"], r["other_id"], r["status"], r["created_at"])


def _type_term(r: dict[str, Any]) -> TypeTerm:
    return TypeTerm(
        r["key"], r["parent"], r["label"], r["description"], False, r["status"], r["replaced_by"]
    )


def _predicate_term(r: dict[str, Any]) -> PredicateTerm:
    return PredicateTerm(
        r["key"], r["label"], r["description"], tuple(r["subject_types"]),
        tuple(r["object_types"]), r["is_symmetric"], r["max_per_subject"],
        tuple(r["conflicts_with"]), r["parent"], False, r["status"], r["replaced_by"],
        tuple(r["covers"]), decode_not_this(r["not_this"]), tuple(r["examples"]),
        r["inverse_label"], tuple(r["synonyms"]), r["version"],
    )  # fmt: skip


# ---- checks on arguments -------------------------------------------------------------


def _check_choice(value: str, allowed: Sequence[str], what: str) -> None:
    if value not in allowed:
        raise ValueError(f"Unknown {what}: {value!r}")


def _check_time(value: int | None) -> None:
    if value is not None and not 0 <= value <= INT64_MAX:
        raise ValueError(f"Time out of range: {value}")


def _check_span(lo: int | None, hi: int | None) -> None:
    _check_time(lo)
    _check_time(hi)
    if lo is not None and hi is not None and hi <= lo:
        raise MemoryRuleError("A fact can't end before it starts.")


def _check_confidence(value: float) -> None:
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"Confidence must be between 0 and 1: {value}")


def _check_list(values: Sequence[str], what: str) -> None:
    if len(values) > LIST_MAX or any(not 0 < len(v) <= DESCRIPTION_MAX for v in values):
        raise MemoryRuleError(f"Too many {what} (at most {LIST_MAX}).")


def _stronger(status_a: str, status_b: str) -> str:
    """The status a merged or repeated fact keeps: confirmed beats proposed beats rejected."""
    order = {REJECTED: 0, PROPOSED: 1, CONFIRMED: 2}
    return max(status_a, status_b, key=lambda s: order[s])


DAY = 24 * 60 * 60
PEOPLE_CACHE_MAX = 512  # campaigns whose who-is-who is kept
YIELD_AFTER_S = 0.015  # the flag check gives the event loop a turn this often


@dataclasses.dataclass(frozen=True, slots=True)
class UnnamedAdded:
    """What `add_unnamed` did: the entry (new or the one already there), whether it was made, and
    the earlier unnamed entries with no anchor and the same word from other reads, which the caller
    may ask the DM about joining (two hooded figures a month apart are often two people)."""

    entity: Entity
    created: bool
    similar: tuple[str, ...] = ()
    batch: int | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class PersonAdded:
    """What a player or DM row of a names list did (#1559)."""

    names_added: int
    linked: tuple[str, ...]  # characters now theirs
    flagged: tuple[str, ...]  # characters named but not linked: played by someone else, or unknown


def hidden_old_pronoun(entity: Entity) -> bool:
    """A suggestion from before the pronoun gate that is a pronoun: never offered (#2358)."""
    return (
        entity.status == PROPOSED
        and entity.source != DM
        and entity.made_before_name_gate
        and not_names.is_not_name(entity.name)
    )


NOT_A_LIST = "That name is not a list of names."
SPLIT_REASON = "split into separate names"  # a claim set aside by "These are separate names"
SPELLING_TAKEN = "Pick another spelling."  # a new name that is another entry's secret name
# What a person or group the story never names may be (#2790, groups since #3736): never an item,
# a place or anything else, which have no "unnamed - " form.
UNNAMED_KINDS = frozenset({"character", "faction"})
SAME_KIND_ONLY = "A person can only be joined to a person, and a group to a group."


WORLD_ANSWER = "Answer this one with its own card: its reveal is made with world_reveal.answer."


def _shown_when_said(row: Mapping[str, Any]) -> bool:
    """Whether DMbot may show this entry to the players because the table or a 🌍 World read said
    it (`reveal_said`, #2404, #4524): only what the DM had not made a clue only some know, the
    party, a person at the table or a player's character, and only while it is held back."""
    return bool(
        row["status"] == CONFIRMED
        and row["hidden_from_players"]
        and not row["audience_limited"]
        and not row["party"]
        and row["type"] not in (PERSON, "clue")
        and row["role"] != PLAYER_CHARACTER
        and row["played_by"] is None
    )


class MemoryStore:
    """Reads and writes one campaign's memory at a time. See the module docstring."""

    def __init__(
        self, db: Database, *, clock: Callable[[], float] = time.time, keep_days: int = 30
    ) -> None:
        self._db = db
        self._clock = clock
        self.keep_days = keep_days  # how long Undo works: older change-log rows are pruned
        # `DMBOT_PARTY_JOIN` (#4537 slice 2b): a character joining a party with members is asked
        # about, never silently copied what the party knows. Off: today's copy (#2995).
        self.party_join = False
        # The memory version each campaign's flags were last checked at (#347): nothing
        # changed since, nothing to check. Only in this process; a restart checks again.
        # A deleted campaign's entry stays: a few bytes, and never matched again.
        self._flags_checked: dict[tuple[int, str], int] = {}
        # Who is who, by campaign, at the memory version it was read at (#1208): the sidebar
        # and every table question ask for it, and it only changes with the campaign's memory.
        # Bounded: the oldest entry goes past PEOPLE_CACHE_MAX campaigns.
        self._people: dict[tuple[int, str], tuple[int, list[tuple[int, list[str], list[str]]]]] = {}
        # The look-alike groups of a campaign (#2426), kept while its names are the same: the
        # names panel asks every time a DM opens it, and finding them takes a moment.
        self._look_alikes: dict[
            tuple[int, str], tuple[tuple[int, int, int], list[list[LookAlikeName]]]
        ] = {}

    @asynccontextmanager
    async def _write(
        self,
        guild_id: int,
        campaign_id: str,
        source: str,
        *,
        undoes: int | None = None,
        dm_chose_secret: bool = False,
    ) -> AsyncIterator[Changes]:
        if source not in SOURCES:
            raise ValueError(f"Unknown memory source: {source!r}")
        # Lineage (#3739, `dmbot.lineage`): a write whose source is not the DM is DMbot rewriting
        # its own work, so rows it updates take the running build's stamp; the DM's own edit keeps
        # the stamp the row was made with. An Undo is the DM's act too, so it updates without
        # restamping (the change log holds named columns only, not the stamp, so it cannot hand
        # the older one back); a row it brings back from a delete is a new insert by this build.
        async with self._db.guild(guild_id, by_dmbot=source != DM and undoes is None) as conn:
            # Changes to one campaign's memory happen one at a time, so versions never
            # clash. NO KEY UPDATE still lets other tables add rows that link to the
            # campaign (a session starting) while a long write runs.
            cur = await conn.execute(
                "SELECT memory_version, share_improve FROM campaigns"
                " WHERE guild_id = %s AND id = %s FOR NO KEY UPDATE",
                (guild_id, campaign_id),
            )
            row = await cur.fetchone()
            if row is None:
                raise MemoryRuleError(NOT_HERE)
            start = int(row["memory_version"])
            changes = Changes(
                conn, guild_id, campaign_id, start, source=source, now=int(self._clock()),
                undoes=undoes, dm_chose_secret=dm_chose_secret,
            )  # fmt: skip
            changes.party_join = self.party_join
            # The DM's own fix to a name no chain linked to the party is checked later, 15 minutes
            # after the last one, when the campaign shares its story to improve DMbot (#3741). Who
            # was isolated is read before the write, in its transaction; with the switch off this
            # costs nothing, and with it on it is one read of the characters, groups and links per
            # DM write (the campaigns that asked for it). The note goes in the same transaction,
            # so a failed write records nothing; it is one upsert within the table's own limits.
            review = bool(row["share_improve"]) and source == DM and undoes is None
            isolated_before = (
                isolated_mod.isolated_ids(*await isolated_rows_in(changes)) if review else set()
            )
            yield changes
            if review and (changes.relation_changes or changes.entity_changes):
                fixes = graph_review.fixes_from(
                    isolated_before, changes.relation_changes, changes.entity_changes
                )
                if fixes:
                    await graph_review.note_fixes(conn, guild_id, campaign_id, fixes, changes.now)
            if changes.asked and changes.batch is not None:
                # (a 🤫 question asked before the write's first logged change has no batch yet:
                # every one it asked joins the batch, so its Undo takes them back, #4524)
                await conn.execute(
                    "UPDATE secret_questions SET batch = %s WHERE guild_id = %s"
                    " AND campaign_id = %s AND id = ANY(%s)",
                    (changes.batch, guild_id, campaign_id, changes.asked),
                )
            if changes.join_asked and changes.batch is not None:
                await join_questions_mod.set_batch(changes, changes.join_asked, changes.batch)
            if changes.relation_changes or changes.belief_additions or changes.deleted_items:
                await self._report_fixed(conn, guild_id, campaign_id, changes)
            if changes.restored or changes.unbelieved:
                await self._report_unfixed(conn, guild_id, campaign_id, changes)
            if changes.version != start:
                await conn.execute(
                    "UPDATE campaigns SET memory_version = %s WHERE guild_id = %s AND id = %s",
                    (changes.version, guild_id, campaign_id),
                )
                names_changed = bool(changes.tables & notify.LOOKUP_TABLES)
                kinds_changed = bool(changes.tables & notify.KIND_TABLES)
                await notify.send(conn, campaign_id, changes.version, names_changed, kinds_changed)

    async def _report_fixed(
        self, conn: Any, guild_id: int, campaign_id: str, changes: Changes
    ) -> None:
        """The DM changed a connection: an after-session item that names it is what they fixed
        (#2661). In the same transaction as the change, so a failed write marks nothing."""
        moved: set[str] = set()
        for op, before, after in changes.relation_changes:
            # (a delete was looked up before it ran: see `Changes.deleted_items`)
            if after is not None and report_fixed.changed_meaning(op, before, after):
                moved.add(str(after["id"]))
        keys = set(changes.deleted_items)
        keys |= await report_fixed.names(conn, guild_id, campaign_id, moved)
        keys |= await report_fixed.denied_by(conn, guild_id, campaign_id, changes.belief_additions)
        await report_fixed.record(conn, guild_id, campaign_id, keys, int(self._clock()))

    async def _report_unfixed(
        self, conn: Any, guild_id: int, campaign_id: str, changes: Changes
    ) -> None:
        """An Undo gave connections their old meaning back, or took The truth's belief away: a
        `fixed` answer on an item that change fixed was the change just taken back, so the item
        shows again, with a "remind me" it replaced (#2661). A pin, a secret flag or a reveal
        undone changes none of that. Other answers stay."""
        keys = await report_fixed.names(conn, guild_id, campaign_id, changes.restored)
        if changes.unbelieved:
            cur = await conn.execute(
                "SELECT DISTINCT u.r FROM unnest(%s::text[], %s::text[]) AS u(p, r)"
                " JOIN memory_perspectives t ON t.guild_id = %s AND t.campaign_id = %s"
                " AND t.id = u.p AND t.kind = 'truth'"  # only The truth's beliefs fix an item
                " WHERE NOT EXISTS (SELECT 1 FROM memory_beliefs b"
                " JOIN memory_perspectives p ON p.guild_id = b.guild_id"
                " AND p.campaign_id = b.campaign_id AND p.id = b.perspective_id"
                " AND p.kind = 'truth'"
                " WHERE b.guild_id = %s AND b.campaign_id = %s AND b.relation_id = u.r)",
                (
                    [p for p, _ in changes.unbelieved],
                    [r for _, r in changes.unbelieved],
                    guild_id,
                    campaign_id,
                    guild_id,
                    campaign_id,
                ),
            )  # (a belief of The truth's that is still there keeps the fix)
            bare = [row["r"] for row in await cur.fetchall()]
            keys |= await report_fixed.denied_names(conn, guild_id, campaign_id, bare)
        await report_fixed.give_back(conn, guild_id, campaign_id, [k for _, k in keys])

    @asynccontextmanager
    async def map_write(self, guild_id: int, campaign_id: str) -> AsyncIterator[Changes]:
        """One DM action on a map (`maps/store.py`), as one batch of the change log, so it is one
        Undo (#4346, design rule 8). The map store writes its maps through the `Changes` it is
        handed, taking the picture store's lock first and setting its picture's permanent flag in
        the same transaction; `w.batch` is the Undo's number. A failure anywhere writes nothing."""
        async with self._write(guild_id, campaign_id, DM) as w:
            yield w

    @asynccontextmanager
    async def _read(
        self, guild_id: int, campaign_id: str, *, snapshot: bool = False
    ) -> AsyncIterator[Scope]:
        async with self._db.guild(guild_id, snapshot=snapshot) as conn:
            cur = await conn.execute(
                "SELECT memory_version FROM campaigns WHERE guild_id = %s AND id = %s",
                (guild_id, campaign_id),
            )
            row = await cur.fetchone()
            if row is None:
                raise MemoryRuleError(NOT_HERE)
            yield Scope(conn, guild_id, campaign_id, int(row["memory_version"]))

    def listen(
        self, channel: str, on_listening: Callable[[], None] | None = None
    ) -> AsyncGenerator[str, None]:
        """Change notifications (for `LookupCache.follow`): see `Database.listen`."""
        return self._db.listen(channel, on_listening)

    # ---- reads -------------------------------------------------------------------------

    async def version(self, guild_id: int, campaign_id: str) -> int:
        async with self._read(guild_id, campaign_id) as scope:
            return scope.version

    async def ontology(self, guild_id: int, campaign_id: str) -> Ontology:
        async with self._read(guild_id, campaign_id) as scope:
            return await _load_ontology(scope)

    async def entity(self, guild_id: int, campaign_id: str, entity_id: str) -> Entity | None:
        async with self._read(guild_id, campaign_id) as scope:
            row = await scope.get(ENTITIES, entity_id, lock=False)
            return None if row is None else _entity(row)

    async def defer_name(self, guild_id: int, campaign_id: str, entity_id: str) -> None:
        """The DM pressed "Later" on a suggested name (#2174): it stays in the list but stops
        holding a recap back. Only a name that is still a suggestion; a repeat does nothing."""
        async with self._db.guild(guild_id) as conn:
            await conn.execute(
                "INSERT INTO name_later (guild_id, campaign_id, entity_id, created_at)"
                " SELECT guild_id, campaign_id, id, %s FROM memory_entities"
                " WHERE guild_id = %s AND campaign_id = %s AND id = %s AND status = %s"
                " ON CONFLICT DO NOTHING",
                (int(self._clock()), guild_id, campaign_id, entity_id, PROPOSED),
            )

    async def deferred_names(self, guild_id: int, campaign_id: str) -> set[str]:
        """The suggested names the DM said "Later" to."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT entity_id FROM name_later WHERE guild_id = %s AND campaign_id = %s",
                (guild_id, campaign_id),
            )
            return {str(r["entity_id"]) for r in await cur.fetchall()}

    async def entities(
        self, guild_id: int, campaign_id: str, *, statuses: Sequence[str] = LIVE
    ) -> list[Entity]:
        async with self._read(guild_id, campaign_id) as scope:
            rows = await scope.select(
                ENTITIES, " AND status = ANY(%s) ORDER BY name, id", [list(statuses)]
            )
            found = [_entity(r) for r in rows]
        # Suggestions made before pronouns were kept out ("We", "I'll") are still stored; they
        # are not offered again (#2358). Later ones passed the gate when they were made (a naming
        # cue let "We" through), so only the old ones, marked by the database, are looked at
        # again. A name the DM added or confirmed is never hidden.
        return [e for e in found if not hidden_old_pronoun(e)]

    async def aliases(
        self,
        guild_id: int,
        campaign_id: str,
        *,
        entity_id: str | None = None,
        include_secret: bool = False,
    ) -> list[Alias]:
        """Aliases of live entries, not rejected. Secret ones (DM-only identities) only
        when asked for."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            rows = await scope.select(
                ALIASES,
                " AND status <> 'rejected' AND (%s::text IS NULL OR entity_id = %s)"
                " AND (%s OR NOT secret) ORDER BY key, id",
                [entity_id, entity_id, include_secret],
            )
            live = await _live_ids(scope, None if entity_id is None else [entity_id])
            return [_alias(r) for r in rows if r["entity_id"] in live]

    async def drop_language_suggestions(self, guild_id: int, campaign_id: str) -> int:
        """A waiting suggestion that is one of the SRD's languages ("Elvish") is turned down, just
        as the DM's "Not a name" would (#4227), quote and all: suggested before the rule, it is
        rules vocabulary, never a name in the game. Only a reader's suggestion: the DM's own entry,
        a campaign's invented tongue kept as an idea, is never touched, and the DM brings one back
        by adding the name again. Read again inside the change, under the campaign's lock, so a
        name renamed meanwhile is looked at as it is now. Returns how many (the log gets
        the count only)."""
        waiting = " AND status = %s AND source <> %s"
        async with self._read(guild_id, campaign_id) as scope:  # (most rounds find none: no write)
            rows = await scope.select(ENTITIES, waiting, [PROPOSED, DM])
        if not any(not_names.is_language(str(r["name"])) for r in rows):
            return 0
        async with self._write(guild_id, campaign_id, "scan") as w:  # (the name scan's rule)
            rows = await w.select(ENTITIES, waiting, [PROPOSED, DM])
            done = 0
            for row in rows:
                if not_names.is_language(str(row["name"])):
                    await self._set_status_in(w, str(row["id"]), REJECTED, "scan")
                    done += 1
            return done

    async def suggested_names(self, guild_id: int, campaign_id: str) -> list[tuple[Alias, str]]:
        """The other names an AI read suggested for entries the DM confirmed, still waiting for
        a yes (#3034): each with its entry's name, oldest first. A DM-only reader."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            rows = await scope.select(
                ALIASES,
                " AND status = 'proposed' AND source = %s ORDER BY created_at, id",
                [BACKGROUND_SOURCE],
            )
            wanted = sorted({str(r["entity_id"]) for r in rows})
            owners = {
                str(r["id"]): str(r["name"])
                for r in await scope.select(
                    ENTITIES, " AND id = ANY(%s) AND status = 'confirmed'", [wanted]
                )
            }
            return [
                (_alias(r), owners[str(r["entity_id"])]) for r in rows if r["entity_id"] in owners
            ]

    async def confirmed_name_for(self, guild_id: int, campaign_id: str, key: str) -> str | None:
        """The confirmed entry already called `key` by a name everyone may know (not a
        secret one), if any: its name. Look-ups by key and by ID, never every name of the
        campaign (#580); like `aliases`, the first such name by its ID."""
        # No ORDER BY and one ID at a time: a campaign with no table statistics yet got
        # plans that read every name, or every entry, of the campaign instead (#580 perf).
        # The few rows are sorted here (IDs are lowercase hex, so the same order).
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            cur = await scope.conn.execute(
                "SELECT id, entity_id FROM memory_aliases WHERE guild_id = %s"
                " AND campaign_id = %s AND key = %s AND status = 'confirmed' AND NOT secret",
                (*scope.ids, key),
            )
            rows = sorted((str(r["id"]), str(r["entity_id"])) for r in await cur.fetchall())
            for entity_id in dict.fromkeys(e for _, e in rows):
                cur = await scope.conn.execute(
                    "SELECT name FROM memory_entities WHERE guild_id = %s AND campaign_id = %s"
                    " AND id = %s AND status = 'confirmed'",
                    (*scope.ids, entity_id),
                )
                if row := await cur.fetchone():
                    return str(row["name"])
        return None

    async def name_found(
        self, guild_id: int, campaign_id: str, entity_ids: Collection[str]
    ) -> dict[str, name_found_mod.Found]:
        """What made each of these waiting names a name (#5133 slice 3b, `memory.name_found`):
        how it was found, the pointer to its line, and its counts, for the card."""
        return await name_found_mod.NameFound(self._db).of(guild_id, campaign_id, entity_ids)

    async def keep_name_found(
        self, guild_id: int, campaign_id: str, entity_id: str, found: name_found_mod.Found
    ) -> None:
        """What made a name a name, kept again: an Undo of the new card's yes (#5133 slice 3c-2b)
        puts the name back waiting, and the row went with the yes (0608's trigger)."""
        await name_found_mod.NameFound(self._db).keep(
            guild_id,
            campaign_id,
            entity_id,
            found.how,
            found.line_ref,
            times=found.times,
            typed=found.typed,
        )

    async def sound_alikes(
        self,
        guild_id: int,
        campaign_id: str,
        codes: Sequence[str],
        *,
        limit: int = 500,
        secret: bool = False,
    ) -> list[tuple[str, str, str]]:
        """Confirmed, non-secret names of confirmed entries that share a sound code with
        `codes`, as (entity ID, name as written, the entry's own name): one small query,
        for matching a suggested name without loading the whole campaign (#394).

        `secret`: the secret names instead, only so a caller can tell that a secret one also fits
        and then ask the DM rather than decide (#5215 slice 2). Never shown or logged."""
        if not codes:
            return []
        # Two plain reads, in one snapshot: joined, a campaign with no table statistics
        # yet got a plan comparing every name with every entry, 2.6 s (#598).
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            cur = await scope.conn.execute(
                "SELECT entity_id, text FROM memory_aliases"
                " WHERE guild_id = %s AND campaign_id = %s AND status = 'confirmed'"
                " AND secret = %s AND sound_codes && %s::text[] ORDER BY entity_id, id",
                (*scope.ids, secret, list(codes)),
            )
            found = await cur.fetchall()
            cur = await scope.conn.execute(
                "SELECT id, name FROM memory_entities WHERE guild_id = %s AND campaign_id = %s"
                " AND status = 'confirmed' AND id = ANY(%s)",
                (*scope.ids, sorted({r["entity_id"] for r in found})),
            )
            names = {str(r["id"]): str(r["name"]) for r in await cur.fetchall()}
        out = [
            (r["entity_id"], r["text"], names[r["entity_id"]])
            for r in found
            if r["entity_id"] in names
        ]
        return out[:limit]

    async def relations(
        self,
        guild_id: int,
        campaign_id: str,
        *,
        entity_id: str | None = None,
        confirmed_only: bool = False,
        include_secret: bool = False,
    ) -> list[Relation]:
        """Facts not rejected, between live entries. Helpers that record story (NPC
        tracker, PlotBot) pass `confirmed_only=True`; secret facts only when asked for."""
        statuses = [CONFIRMED] if confirmed_only else list(LIVE)
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            rows = await scope.select(
                RELATIONS,
                " AND status = ANY(%s) AND (%s::text IS NULL OR %s IN (subject_id, object_id))"
                " AND (%s OR (NOT secret AND NOT unrevealed))"
                " AND NOT (status = 'proposed' AND secret AND source = 'extractor')"  # (#2412)
                " ORDER BY created_at, id",
                [statuses, entity_id, entity_id, include_secret],
            )
            ends = {r[end] for r in rows for end in ("subject_id", "object_id")}
            live = await _live_ids(scope, None if entity_id is None else ends)
            return [
                _relation(r) for r in rows if r["subject_id"] in live and r["object_id"] in live
            ]

    async def lookup_data(self, guild_id: int, campaign_id: str) -> LookupData:
        """Everything the in-memory lookup needs, read at one moment (so a write landing
        part-way can't give a half-updated copy)."""
        async with self._db.guild(guild_id, snapshot=True) as conn:
            cur = await conn.execute(
                "SELECT memory_version FROM campaigns WHERE guild_id = %s AND id = %s",
                (guild_id, campaign_id),
            )
            row = await cur.fetchone()
            if row is None:
                raise MemoryRuleError(NOT_HERE)
            scope = Scope(conn, guild_id, campaign_id, int(row["memory_version"]))
            # The table's people are left out of the lookup: a placeholder like "Player
            # 1234" must never be matched in speech or turned into a fix (#1188; their
            # real names come with part 2).
            entities = await scope.select(
                ENTITIES,
                " AND status IN ('proposed', 'confirmed') AND type <> 'person' ORDER BY id",
            )
            # Names and facts of live entries, filtered here against the entries just
            # read (same snapshot): plain reads, never a join that can go quadratic (#598).
            live = {str(r["id"]) for r in entities}
            confirmed = {str(r["id"]) for r in entities if r["status"] == CONFIRMED}
            aliases = [
                r
                for r in await scope.select(ALIASES, " AND status <> 'rejected' ORDER BY id")
                # (a name an AI read suggested for an entry the DM confirmed is not used until
                # the DM says yes: matching, fixes and connection ends all wait, #3034)
                if r["entity_id"] in live
                and not (
                    r["status"] == PROPOSED
                    and r["source"] == BACKGROUND_SOURCE
                    and r["entity_id"] in confirmed
                )
            ]
            # The table's people, apart from the story's entries: only the names the DM
            # confirmed, never the placeholder `Player 1234` (the entry's own name).
            persons = {
                str(r["id"]): r
                for r in await scope.select(
                    ENTITIES, " AND type = 'person' AND status = 'confirmed'"
                )
            }
            people_aliases = [
                r
                for r in await scope.select(
                    ALIASES, " AND status = 'confirmed' AND NOT secret ORDER BY id"
                )
                if r["entity_id"] in persons and r["text"] != persons[r["entity_id"]]["name"]
            ]
            corrections = await scope.select(CORRECTIONS, " ORDER BY id")
            relations = [
                r
                for r in await scope.select(
                    RELATIONS,
                    # a proposed one is shown while it is not secret; a confirmed one when the
                    # players hold it as fact (their belief, #2409)
                    " AND ((status = 'proposed' AND NOT secret AND NOT unrevealed)"
                    f" OR (status = 'confirmed' AND {beliefs.party_knows()})) ORDER BY id",
                )
                if r["subject_id"] in live and r["object_id"] in live
            ]
            # The DM's confirmed secret connections, apart from the rest: only a DM's view of the
            # name dropdown's order reads them (#2321).
            secret_relations = [
                r
                for r in await scope.select(
                    RELATIONS, " AND status = 'confirmed' AND (secret OR unrevealed) ORDER BY id"
                )
                if r["subject_id"] in live and r["object_id"] in live
            ]
            # Counts follow merges (a merged-away name counts for the one it became).
            cur = await conn.execute(
                "SELECT coalesce(e.merged_into, h.entity_id) AS entity_id,"
                " sum(h.times) AS times, max(h.session_started_at) AS last_at"
                " FROM memory_heard h JOIN memory_entities e ON e.guild_id = h.guild_id"
                " AND e.campaign_id = h.campaign_id AND e.id = h.entity_id"
                " WHERE h.guild_id = %s AND h.campaign_id = %s GROUP BY 1",
                scope.ids,
            )
            heard = tuple(
                HeardCount(r["entity_id"], int(r["times"]), row_int(r, "last_at"))
                for r in await cur.fetchall()
            )
            cur = await conn.execute(
                "SELECT DISTINCT session_started_at FROM memory_heard"
                " WHERE guild_id = %s AND campaign_id = %s"
                " ORDER BY session_started_at DESC LIMIT 2",
                scope.ids,
            )
            recent = tuple(int(r["session_started_at"]) for r in await cur.fetchall())
            links = [
                r
                for r in await scope.select(RULE_LINKS, " ORDER BY created_at, id")
                if r["entity_id"] in live
            ]
            # Which entries the players are shown, from the gate (the party's view of the lists).
            # With no player character there is no party to ask, and a suggested entry is on no
            # list yet: both stay on the flags.
            shown_entries = await gate.party_entries(scope)
            if shown_entries is None:
                # (no player character, or a list held by a group: the full gate answers)
                statements = await gate.load(scope)
                if statements.player_characters:
                    full = gate.visible(gate.Viewer.the_party(), statements)
                    shown_entries = frozenset(i for (k, i) in full.sureness if k == gate.ENTRY)
            made = [_entity(r) for r in entities]
            if shown_entries is not None:
                made = [
                    # (the entry's own row: learning a connection or name that mentions an entry
                    # does not show its main name, `gate.display_name`)
                    dataclasses.replace(e, seen_by_party=e.id in shown_entries)
                    if e.status == CONFIRMED
                    else e
                    for e in made
                ]
            return LookupData(
                scope.version,
                tuple(made),
                tuple(_alias(r) for r in aliases),
                tuple(_correction(r) for r in corrections),
                tuple(_relation(r) for r in relations),
                heard,
                recent,
                tuple(_rule_link(r) for r in links),
                tuple(_alias(r) for r in people_aliases),
                tuple(_relation(r) for r in secret_relations),
            )

    async def corrections(self, guild_id: int, campaign_id: str) -> list[Correction]:
        async with self._read(guild_id, campaign_id) as scope:
            rows = await scope.select(CORRECTIONS, " ORDER BY heard_key, id")
            return [_correction(r) for r in rows]

    async def flags(self, guild_id: int, campaign_id: str, *, open_only: bool = True) -> list[Flag]:
        async with self._read(guild_id, campaign_id) as scope:
            rows = await scope.select(
                FLAGS, " AND (NOT %s OR status = 'open') ORDER BY created_at, id", [open_only]
            )
            return [_flag(r) for r in rows]

    # ---- states and one-of-a-kind items (#1267) ------------------------------------------

    async def states(
        self, guild_id: int, campaign_id: str, entity_ids: Collection[str] | None = None
    ) -> dict[str, State]:
        """The current condition of every entry that has one (or of those asked for)."""
        async with self._read(guild_id, campaign_id) as scope:
            if entity_ids is None:
                rows = await scope.select(STATES, " AND closed_at IS NULL")
                return {r["entity_id"]: states.state_of(r) for r in rows}
            return await states.current_states(scope, entity_ids)

    async def state_history(self, guild_id: int, campaign_id: str, entity_id: str) -> list[State]:
        """Everything an entry has been, oldest first: when it changed and who said so."""
        async with self._read(guild_id, campaign_id) as scope:
            rows = await scope.select(
                STATES, " AND entity_id = %s ORDER BY created_at, id", [entity_id]
            )
            return [states.state_of(r) for r in rows]

    async def set_condition(
        self,
        guild_id: int,
        campaign_id: str,
        entity_id: str,
        condition: str,
        *,
        source: str,
        from_session_at: int | None = None,
    ) -> Written[tuple[State | None, list[Flag]]]:
        """Say what a character, item or place is now (alive, dead, intact, destroyed…); the
        old condition closes and stays as history. The way back from dead or destroyed is the
        DM's alone. A fact that a dead or destroyed entry acts in after it ended is flagged
        for the DM, who can answer "brought back" by setting the condition again."""
        async with self._write(guild_id, campaign_id, source) as w:
            value = await self.set_condition_in(w, entity_id, condition, from_session_at)
            return Written(value, w.batch)

    async def set_condition_in(
        self, w: Changes, entity_id: str, condition: str, from_session_at: int | None = None
    ) -> tuple[State | None, list[Flag]]:
        """`set_condition` inside a write that is already open, so a caller can make other
        changes in the same transaction (#1301): all of them happen, or none. The caller opened
        `w` for the right campaign and source."""
        onto = await _load_ontology(w)
        entity = await _entity_row(w, entity_id)
        new = await states.set_condition(
            w, onto, entity, condition, from_session_at=from_session_at
        )
        if new is None:
            return None, []
        touching = [
            _relation(r)
            for r in await w.select(
                RELATIONS,
                " AND (subject_id = %s OR object_id = %s) AND status <> 'rejected'"
                ' ORDER BY id COLLATE "C"',
                [entity_id, entity_id],
            )
        ]
        await states.close_resolved_after_end(w, onto, touching)
        ended = (
            {entity_id: Ended(new.from_session_at, new.created_at)}
            if new.condition in ENDED
            else {}
        )
        rows = await states.flag_acting_after_end(w, onto, touching, ended)
        return new, [_flag(r) for r in rows]

    async def setting(self, guild_id: int, campaign_id: str) -> Entity | None:
        """The campaign's setting (#4173 slice 2): the confirmed place the whole story is in, or
        None when nobody has said."""
        async with self._read(guild_id, campaign_id) as scope:
            rows = await scope.select(ENTITIES, " AND setting AND status = %s", [CONFIRMED])
        return _entity(rows[0]) if rows else None

    async def set_setting(
        self,
        guild_id: int,
        campaign_id: str,
        entity_id: str | None,
        *,
        source: str,
        only_if: str | None = None,
    ) -> Written[Entity | None]:
        """The DM's word on the campaign's setting (#4173 slice 2): this confirmed place, of a
        size no smaller than a region, or None for no setting. One change, so one Undo; the same
        place again writes nothing. A smaller place with no stated parent then counts as inside it
        (`checks.Nesting`): nothing else is written. `only_if` (with None): clear it only while that
        place is the setting, so a stale card or page never clears another place's mark."""
        if source != DM:
            raise MemoryRuleError("Only the DM can say that.")
        async with self._write(guild_id, campaign_id, source) as w:
            now = await w.select(ENTITIES, " AND setting", [])
            if entity_id is None and only_if is not None and [r["id"] for r in now] != [only_if]:
                return Written(None, None)
            row: dict[str, Any] | None = None
            if entity_id is not None:
                onto = await _load_ontology(w)
                row = await _entity_row(w, entity_id)
                if row["status"] != CONFIRMED or not onto.is_a(row["type"], "place"):
                    raise MemoryRuleError(SETTING_PLACE)
                level = row.get("place_level")
                if level not in SETTING_LEVELS:
                    raise MemoryRuleError(SETTING_SIZE)
            if [r["id"] for r in now] == ([entity_id] if entity_id else []) and all(
                r.get("setting_from") == DM for r in now
            ):  # (the same place again, already the DM's word: nothing to write)
                return Written(_entity(row) if row else None, None)
            for r in now:  # (first: one setting at most)
                if r["id"] != entity_id:
                    # (the DM taking away DMbot's guess is a no to it: never guessed again)
                    gone_from = "declined" if r.get("setting_from") == place_levels.READ else None
                    gone: dict[str, Any] = {"setting": False, "setting_from": gone_from}
                    if r.get("setting_from") == place_levels.READ:  # (its place too, as ✖: #4291)
                        gone |= await _guess_place_goes(w, r)
                    await w.update(ENTITIES, r["id"], gone)
            if entity_id is not None:  # (the DM's word: a guess of DMbot's kept is the DM's now)
                row = await w.update(ENTITIES, entity_id, {"setting": True, "setting_from": DM})
            return Written(_entity(row) if row else None, w.batch)

    async def guess_setting(
        self, guild_id: int, campaign_id: str, world: str, *, source: str
    ) -> Written[Entity | None]:
        """DMbot's guess at the campaign's setting, from its shared adventure (#4173 slice 2b,
        `setting_worlds.world_for`): the place named `world` (found by name, or made, hidden from
        the players until the DM keeps it), at world size, marked as DMbot's guess. One change, so
        one Undo. Nothing when the campaign has a setting already or the DM once said ✖ Not the
        setting to a guess: DMbot never guesses twice, and never over the DM."""
        async with self._write(guild_id, campaign_id, source) as w:
            said = await w.select(ENTITIES, " AND (setting OR setting_from = 'declined')", [])
            if said:
                return Written(None, None)
            onto = await _load_ontology(w)

            def bare(name: str) -> str:  # ("the Flanaess" and "Flanaess" are one world)
                key = name_key(name)
                return key[4:] if key.startswith("the ") else key

            key = bare(world)
            found = [
                r
                for r in await w.select(
                    ENTITIES, " AND status = %s AND merged_into IS NULL", [CONFIRMED]
                )
                if bare(str(r["name"])) == key and onto.is_a(str(r["type"]), "place")
            ]
            if len(found) > 1:
                return Written(None, None)  # (two places of that name: DMbot can't tell which)
            if found:
                place = found[0]
                if place.get("place_level") not in SETTING_LEVELS:
                    return Written(None, None)  # (the DM's Faerûn is smaller: never over the DM)
                row = await w.update(
                    ENTITIES, str(place["id"]), {"setting": True, "setting_from": place_levels.READ}
                )
                return Written(_entity(row), w.batch)
            name = clean_text(world)
            row = await w.insert(
                ENTITIES,
                {
                    "id": new_id(), "type": "place", "name": name, "description": "",
                    "status": CONFIRMED, "merged_into": None, "source": SETTING_GUESS_SOURCE,
                    "created_at": w.now, "played_by": None, "role": None, "needs_look": False,
                    "unique_item": None,
                    # (the players hear of it once the DM keeps it: the ux-critic on #4173)
                    "hidden_from_players": True,
                    "place_level": "world", "place_level_from": place_levels.READ,
                    "setting": True, "setting_from": place_levels.READ,
                },
            )  # fmt: skip
            await w.insert(ALIASES, _new_alias(w, row["id"], name, "full", CONFIRMED, False, None))
            return Written(_entity(row), w.batch)

    async def choose_setting(
        self, guild_id: int, campaign_id: str, name: str, *, source: str
    ) -> Written[Entity]:
        """The DM's own pick of the campaign's setting by name (#4291): the confirmed place of
        that name (found as `guess_setting` finds one), or a new place at world size, shown to the
        players (it is the DM's word, not a guess). Any other setting is taken away in the same
        change, so one change, one Undo. A place of that name that is smaller than a region is
        refused, as `set_setting` refuses it, and so are two places of one name (DMbot can't tell
        which: the DM picks from the place's own card)."""
        if source != DM:
            raise MemoryRuleError("Only the DM can say that.")
        try:
            world = clean_text(name)
        except MemoryRuleError:
            raise MemoryRuleError(SETTING_NO_NAME) from None  # (says what to do)
        check_named("place", world)  # (as every typed name: never "DM" or a monster's kind)
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)

            def bare(text: str) -> str:  # ("the Flanaess" and "Flanaess" are one world)
                key = name_key(text)
                return key[4:] if key.startswith("the ") else key

            key = bare(world)
            found = [
                r
                for r in await w.select(
                    ENTITIES, " AND status = %s AND merged_into IS NULL", [CONFIRMED]
                )
                if bare(str(r["name"])) == key and onto.is_a(str(r["type"]), "place")
            ]
            if len(found) > 1:
                raise MemoryRuleError(SETTING_TWO)
            if found and found[0].get("place_level") not in SETTING_LEVELS:
                raise MemoryRuleError(SETTING_TYPED_SMALL)  # (before any write)
            now = await w.select(ENTITIES, " AND setting", [])
            if (
                found
                and [r["id"] for r in now] == [found[0]["id"]]
                and now[0].get("setting_from") == DM
            ):
                return Written(_entity(found[0]), None)  # (already the DM's word: nothing to write)
            for r in now:
                if found and r["id"] == found[0]["id"]:
                    continue
                # (the DM taking away DMbot's guess is a no to it: never guessed again)
                gone_from = "declined" if r.get("setting_from") == place_levels.READ else None
                change: dict[str, Any] = {"setting": False, "setting_from": gone_from}
                # (its place too, as ✖ and `set_setting` do: one rule, #4291)
                if r.get("setting_from") == place_levels.READ:
                    change |= await _guess_place_goes(w, r)
                await w.update(ENTITIES, r["id"], change)
            if found:
                place = found[0]
                change = {"setting": True, "setting_from": DM}
                # (only the place DMbot made for a guess, still hidden for it: never one the DM hid)
                if (
                    place.get("source") == SETTING_GUESS_SOURCE
                    and place.get("setting_from") == place_levels.READ
                    and place.get("hidden_from_players")
                ):
                    change["hidden_from_players"] = False
                row = await w.update(ENTITIES, str(place["id"]), change)
                return Written(_entity(row), w.batch)
            row = await w.insert(
                ENTITIES,
                {
                    "id": new_id(), "type": "place", "name": world, "description": "",
                    "status": CONFIRMED, "merged_into": None, "source": source,
                    "created_at": w.now, "played_by": None, "role": None, "needs_look": False,
                    "unique_item": None, "hidden_from_players": False,
                    "place_level": "world", "place_level_from": DM,
                    "setting": True, "setting_from": DM,
                },
            )  # fmt: skip
            await w.insert(ALIASES, _new_alias(w, row["id"], world, "full", CONFIRMED, False, None))
            return Written(_entity(row), w.batch)

    async def keep_setting(
        self, guild_id: int, campaign_id: str, entity_id: str, *, source: str
    ) -> Written[Entity]:
        """The DM's ✅ Keep as the setting, on DMbot's guess: the DM's word now, so smaller places
        count as inside it, and a place DMbot made for the guess is shown to the players (it was
        hidden only while it was a guess). One change, so one Undo."""
        if source != DM:
            raise MemoryRuleError("Only the DM can say that.")
        async with self._write(guild_id, campaign_id, source) as w:
            row = await _entity_row(w, entity_id)
            if not row.get("setting"):
                raise MemoryRuleError(NOT_FOUND)
            change: dict[str, Any] = {"setting_from": DM}
            # (only the place DMbot made for the guess, hidden for it: never a place the DM or the
            # scene gate hid, which a guess found by name may be)
            if (
                row.get("setting_from") == place_levels.READ
                and row.get("hidden_from_players")
                and row.get("source") == SETTING_GUESS_SOURCE
            ):
                change["hidden_from_players"] = False
            if any(row.get(k) != v for k, v in change.items()):
                row = await w.update(ENTITIES, entity_id, change)
            return Written(_entity(row), w.batch)

    async def decline_setting(
        self, guild_id: int, campaign_id: str, entity_id: str, *, source: str
    ) -> Written[Entity]:
        """The DM's ✖ Not the setting, on DMbot's guess: no setting, and DMbot never guesses again
        for this campaign (the mark stays on the place, `setting_from = 'declined'`). One change,
        so one Undo. A setting the DM made is taken away with 🌍 Remove as setting instead."""
        if source != DM:
            raise MemoryRuleError("Only the DM can say that.")
        async with self._write(guild_id, campaign_id, source) as w:
            row = await _entity_row(w, entity_id)
            if not (row.get("setting") and row.get("setting_from") == place_levels.READ):
                raise MemoryRuleError(NOT_FOUND)
            change: dict[str, Any] = {"setting": False, "setting_from": "declined"}
            change |= await _guess_place_goes(w, row)
            row = await w.update(ENTITIES, entity_id, change)
            return Written(_entity(row), w.batch)

    async def set_place_level(
        self, guild_id: int, campaign_id: str, entity_id: str, level: str | None, *, source: str
    ) -> Written[Entity]:
        """How big a place is, the DM's one tap (#4173): one of `place_levels.LEVELS`, or None
        (nobody knows). One change, so one Undo. The same level again writes nothing."""
        if source != DM:
            raise MemoryRuleError("Only the DM can say that.")
        if level is not None and level not in place_levels.LEVELS:
            raise MemoryRuleError(NOT_FOUND)
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            current = await _entity_row(w, entity_id)
            if not onto.is_a(current["type"], "place"):
                raise MemoryRuleError(ONLY_PLACES)
            row = current
            said = place_levels.BY_DM if level is not None else None
            # (the DM saying what DMbot read is a change too: it is the DM's word now)
            if (current.get("place_level"), current.get("place_level_from")) != (level, said):
                change: dict[str, Any] = {"place_level": level, "place_level_from": said}
                if current.get("setting") and level not in SETTING_LEVELS:
                    change["setting"] = False  # (too small to be the setting now, #4173 slice 2)
                    change["setting_from"] = None
                row = await w.update(ENTITIES, entity_id, change)
                # (a climate only a region or bigger has: #4256, in the same Undo)
                await map_fact_store.prune(w, onto, entity_id)
            return Written(_entity(row), w.batch)

    async def set_place_form(
        self, guild_id: int, campaign_id: str, entity_id: str, form: str | None, *, source: str
    ) -> Written[Entity]:
        """A place's form, the DM's one tap (#4173 slice 6a): "water", "route", or None for an
        area. One change, so one Undo. The same form again writes nothing."""
        if source != DM:
            raise MemoryRuleError("Only the DM can say that.")
        if form is not None and form not in place_levels.FORMS:
            raise MemoryRuleError(NOT_FOUND)
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            current = await _entity_row(w, entity_id)
            if not onto.is_a(current["type"], "place"):
                raise MemoryRuleError(ONLY_PLACES)
            row = current
            said = place_levels.BY_DM if form is not None else None
            if (current.get("form"), current.get("form_from")) != (form, said):
                change: dict[str, Any] = {"form": form, "form_from": said}
                if form != "route" and current.get("length_words") is not None:
                    change.update(NO_LENGTH)  # (only a route has a length, #4255: one Undo)
                row = await w.update(ENTITIES, entity_id, change)
                # (water or a road has no land type: #4256, in the same Undo)
                await map_fact_store.prune(w, onto, entity_id)
            return Written(_entity(row), w.batch)

    # ---- A place's land, climate and who rules it (#4256, MapBot layers slice 2) ----------------

    async def set_route_length(
        self,
        guild_id: int,
        campaign_id: str,
        target_id: str,
        words: str,
        *,
        on: str,
        source: str,
    ) -> Written[route_length.Length | None]:
        """A route's stated length (#4255): `on` is "connection" (a `route_to`) or "place" (a route
        place), `words` as the source or the DM gave them ("two days by cart"; empty takes it off,
        the DM's only). The DM's word is kept as the DM's; anyone else's is DMbot's read, never
        written over the DM's own and never over the same words. One change, so one Undo; nothing
        changed writes nothing (no batch)."""
        length = route_length.parse(words)
        if source != DM and length is None:
            raise MemoryRuleError(ONLY_DM_SAYS)  # (only the DM takes a length off)
        given = place_levels.BY_DM if source == DM else place_levels.READ
        async with self._write(guild_id, campaign_id, source) as w:
            table, row = await _route_target(w, target_id, on)
            if given == place_levels.READ and row.get("length_from") == place_levels.BY_DM:
                return Written(_stated_length(row), None)  # (the DM's word stands)
            fields = (
                dict(NO_LENGTH)
                if length is None
                else {
                    "length_words": length.words, "length_amount": length.amount,
                    "length_unit": length.unit, "length_approx": length.approx,
                    "length_from": given,
                }
            )  # fmt: skip
            if given == place_levels.READ and row.get("length_words") == fields["length_words"]:
                return Written(_stated_length(row), None)  # (read again: nothing new)
            if _length_of(row) != fields:
                await w.update(table, target_id, fields)
            return Written(length, w.batch)

    async def keep_route_length(
        self, guild_id: int, campaign_id: str, target_id: str, *, on: str, source: str
    ) -> Written[route_length.Length]:
        """The DM's ✅ Length is right on a length DMbot read (#4255): it is the DM's from now on,
        so players may see it. One change, one Undo. MemoryRuleError(LENGTH_CHANGED) when the
        length is gone or is the DM's already (the screen was old)."""
        if source != DM:
            raise MemoryRuleError(ONLY_DM_SAYS)
        async with self._write(guild_id, campaign_id, source) as w:
            table, row = await _route_target(w, target_id, on)
            stated = _stated_length(row)
            if stated is None or row.get("length_from") != place_levels.READ:
                raise MemoryRuleError(LENGTH_CHANGED)
            await w.update(table, target_id, {"length_from": place_levels.BY_DM})
            return Written(stated, w.batch)

    async def map_facts(
        self,
        guild_id: int,
        campaign_id: str,
        place_ids: Sequence[str],
        viewer: gate.Viewer,
        shown: Collection[str] | None = None,
    ) -> dict[str, list[mf.Fact]]:
        """Each place's open land, climate and ruler rows, as `viewer` may see them: the one reader
        (`map_fact_store.facts_for`, the players' rule of design §8.3). `shown`: the entries the
        caller's own list shows that viewer, if it has one."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await map_fact_store.facts_for(scope, place_ids, viewer, shown)

    async def recap_colour(
        self,
        guild_id: int,
        campaign_id: str,
        place_ids: Sequence[str],
        names: Mapping[str, str],
        session_at: int | None = None,
        members: Sequence[str] | None = None,
    ) -> list[str]:
        """The background lines of `maps.recap_colour` for the places a session visited, read in
        one snapshot (#4721): the party's view only, under the names the caller gives, the party
        as it was at that session when `session_at` is given (#4537 slice 3b). `members`: that
        party as the caller already read it (`party_at_session`, #4877), so the stage reads it
        once."""
        from dmbot.maps import recap_colour  # (here: `dmbot.maps` imports this module)

        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            if members is None and session_at is not None:
                members = await party_record.session_members(scope, session_at)
            viewer = gate.Viewer.party_at(members) if members is not None else None
            return await recap_colour.lines(scope, place_ids, names, viewer)

    async def entries_held(
        self,
        guild_id: int,
        campaign_id: str,
        viewer: gate.Viewer | None = None,
        *,
        live_at: int | None = None,
    ) -> frozenset[str]:
        """The entries `viewer` holds in their own right (the gate's `entries_for`), read in one
        snapshot and never written (party knowledge slice 5, §9 rules 2 and 6). With no viewer it
        is the table: the party at the live session (`live_at`), else the current party, else
        common knowledge only (`gate.table_viewer`, ruling M). For a card or a list asking "may
        this person see it", where the flags only say what the DM switched on."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await gate.entries_for(scope, viewer or await gate.table_viewer(scope, live_at))

    async def recap_reveals(
        self,
        guild_id: int,
        campaign_id: str,
        session_started_at: int,
        at_session: Collection[str],
        mattering: Collection[str],
        opted_in: Collection[int],
    ) -> list[str]:
        """The sentences for this session's partial reveals (`memory.reveal_markers.words`), read
        in one snapshot (#4737, `DMBOT_RECAP_REVEALS`): who learned something and at most about
        whom, never what. Only people recorded now (`opted_in`)."""
        from dmbot.memory import reveal_markers  # (here: it imports the gate, as this module does)

        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            found = await reveal_markers.session_markers(
                scope, session_started_at, at_session, mattering, opted_in
            )
        return [reveal_markers.words(m) for m in found]

    async def map_facts_up(
        self,
        guild_id: int,
        campaign_id: str,
        place_id: str,
        viewer: gate.Viewer,
        shown: Collection[str] | None = None,
    ) -> dict[str, mf.Held]:
        """For one place, each layer's value: its own, or the nearest bigger place's, read up the
        place tree and never stored (§6). Only places the viewer may see are read up through
        (`shown`, the caller's own list for that viewer, or else the gate)."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            onto = await _load_ontology(scope)
            nesting = await states.place_nesting(scope, onto, players=not viewer.dm)
            seen = None if viewer.dm or shown is not None else await gate.visible_to(scope, viewer)
            inside: dict[str, list[str]] = {}
            reach = {place_id}
            todo = [place_id]
            while todo:
                inner = todo.pop()
                for outer in sorted(nesting.outer(inner)):
                    if not viewer.dm and (
                        (shown is not None and outer not in shown)
                        or (seen is not None and not seen.knows(gate.ENTRY, outer))
                    ):
                        continue  # (a player is never told of a place they don't know)
                    inside.setdefault(inner, []).append(outer)
                    if outer not in reach:
                        reach.add(outer)
                        todo.append(outer)
            levels = nesting.levels
            own = await map_fact_store.facts_for(scope, sorted(reach), viewer, shown)
        out: dict[str, mf.Held] = {}
        for layer in mf.LAYERS:
            held = mf.read_up(place_id, layer, own, inside, levels)
            if held is not None:
                out[layer] = held
        return out

    async def set_map_fact(
        self,
        guild_id: int,
        campaign_id: str,
        place_id: str,
        layer: str,
        value: str | None,
        *,
        how: str = "",
        words: str = "",
        source: str,
    ) -> Written[None]:
        """The DM's word for a place's land, climate, ruler, culture or who lives there (the edit
        screens): one change, so one Undo. None is "Not sure" and clears the layer (for culture and
        who lives there, every lineage). For control, `value` is the group's id; for a named
        culture, the culture's id. `words` are the DM's own for "other" ("duergar", #4257): on a
        culture they make (or find) a named culture, the DM's (#4257 slice 3b)."""
        if source != DM:
            raise MemoryRuleError("Only the DM can say that.")
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            await map_fact_store.set_by_dm(w, onto, place_id, layer, value, how=how, words=words)
            return Written(None, w.batch)

    async def add_thread_part(
        self,
        guild_id: int,
        campaign_id: str,
        thread_id: str,
        kind: str,
        words: str,
        *,
        source: str,
        state: str | None = None,
        under_id: str | None = None,
        who_id: str | None = None,
        about_id: str | None = None,
        due: str = "",
        terms: str = "",
        limit_kind: str = "",
    ) -> Written[thread_parts.Part]:
        """The DM adds an objective, complication, reward promised or given, help or time limit to
        a kept thread (#4471; `thread_parts.add`): one change, one Undo, hidden from players until
        the DM shows it."""
        if source != DM:
            raise MemoryRuleError(thread_parts.ONLY_DM)
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            row = await thread_parts.add(
                w, onto, thread_id, kind, words, state=state, under_id=under_id, who_id=who_id,
                about_id=about_id, due=due, terms=terms, limit_kind=limit_kind,
            )  # fmt: skip
            return Written(thread_parts.from_row(row), w.batch)

    async def correct_thread_part(
        self,
        guild_id: int,
        campaign_id: str,
        part_id: str,
        *,
        source: str,
        in_story: bool = False,
        **changes: Any,
    ) -> Written[thread_parts.Part]:
        """The DM changes a part (#4471; `thread_parts.correct`): a fix in place, or a change in the
        story that keeps the old one as history (`in_story`, or what changing always is)."""
        if source != DM:
            raise MemoryRuleError(thread_parts.ONLY_DM)
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            row = await thread_parts.correct(w, onto, part_id, in_story=in_story, **changes)
            return Written(thread_parts.from_row(row), w.batch)

    async def set_thread_part_state(
        self, guild_id: int, campaign_id: str, part_id: str, state: str, *, source: str
    ) -> Written[thread_parts.Part]:
        """A part's state changes in the story (#4471; `thread_parts.set_state`): the old row is
        history, the new one stands. One change, one Undo."""
        if source != DM:
            raise MemoryRuleError(thread_parts.ONLY_DM)
        async with self._write(guild_id, campaign_id, source) as w:
            row = await thread_parts.set_state(w, part_id, state)
            return Written(thread_parts.from_row(row), w.batch)

    async def set_time_limit_date(
        self,
        guild_id: int,
        campaign_id: str,
        part_id: str,
        minute: int | None,
        *,
        now: int | None,
        source: str,
        given_by: str = thread_parts.DM_SOURCE,
    ) -> Written[thread_parts.Part]:
        """A time limit's game date, or None to make it words only again (quests slice 4; §8.2;
        `thread_parts.set_due`). Only the DM: the one-tap date (`given_by` 'dm'), or DMbot's read
        the DM kept (`given_by` 'read', slice 4c). One change, one Undo."""
        if source != DM:
            raise MemoryRuleError(thread_parts.ONLY_DM)
        async with self._write(guild_id, campaign_id, source) as w:
            row = await thread_parts.set_due(w, part_id, minute, now=now, source=given_by)
            return Written(thread_parts.from_row(row), w.batch)

    async def time_limits_to_tell(
        self, guild_id: int, campaign_id: str, now: int, *, at: int
    ) -> list[tuple[str, str, thread_parts.Part, str]]:
        """After the clock moved to `now` (the group furthest ahead): the dated running limits of
        live threads whose "soon" or "passed" mark the clock has reached and that weren't said
        yet, each claimed now so it is said once (slice 4b, §8.4; `time_limit_told`). As (thread
        id, thread name, the part, the stage). `at` is the wall-clock second, for the record."""
        from dmbot.memory import time_limit_told
        from dmbot.memory import time_limits as tl

        async with self._read(guild_id, campaign_id) as scope:
            dated = await thread_parts.dated_running(scope)
        if not dated:
            return []
        async with self._db.guild(guild_id) as conn:
            said = await time_limit_told.told(conn, guild_id, campaign_id)
        staged = [
            (p, stage)
            for p in dated
            if p.due_minute is not None
            and (stage := tl.stage(p.due_minute, p.set_at, now)) is not None
            and (p.first_id, p.due_minute, stage) not in said
        ]
        if not staged:
            return []  # (nothing new: no threads read, however long ago a limit passed)
        live = {
            t.thread.id: t.thread.name
            for t in await self.threads(guild_id, campaign_id)
            if t.state is not None and t.state.condition in threads_mod.LIVE_STATES
        }
        out: list[tuple[str, str, thread_parts.Part, str]] = []
        async with self._db.guild(guild_id) as conn:
            for p, stage in staged:
                if p.thread_id not in live or p.due_minute is None:
                    continue  # (a finished or dropped thread: its limit says nothing, §8.4)
                if await time_limit_told.claim(
                    conn, guild_id, campaign_id, p.first_id, p.due_minute, stage, at
                ):
                    out.append((p.thread_id, live[p.thread_id], p, stage))
        return out

    async def dated_time_limits(self, guild_id: int, campaign_id: str) -> list[tuple[str, int]]:
        """The DM's view for the sidebar's date tools (#5469, slice 4): each dated running time
        limit of a live thread as (the thread's confirmed name, the minute it falls due). Read
        only: nothing is claimed or marked told, and no words of the limit itself leave."""
        async with self._read(guild_id, campaign_id) as scope:
            dated = await thread_parts.dated_running(scope)
        if not dated:
            return []
        live = {
            t.thread.id: t.thread.name
            for t in await self.threads(guild_id, campaign_id)
            if t.state is not None and t.state.condition in threads_mod.LIVE_STATES
        }
        return [
            (live[p.thread_id], p.due_minute)
            for p in dated
            if p.thread_id in live and p.due_minute is not None
        ]

    async def remove_thread_part(
        self, guild_id: int, campaign_id: str, part_id: str, *, source: str
    ) -> Written[None]:
        """The DM says a part was wrong (#4471; `thread_parts.remove`): taken off, never history."""
        if source != DM:
            raise MemoryRuleError(thread_parts.ONLY_DM)
        async with self._write(guild_id, campaign_id, source) as w:
            await thread_parts.remove(w, part_id)
            return Written(None, w.batch)

    async def show_thread_part(
        self, guild_id: int, campaign_id: str, part_id: str, shown: bool, *, source: str
    ) -> Written[bool]:
        """The DM's 👁️ / 🙈 for one part (#4471, design §10.2). True when anything changed."""
        if source != DM:
            raise MemoryRuleError(thread_parts.ONLY_DM)
        async with self._write(guild_id, campaign_id, source) as w:
            return Written(await thread_parts.show(w, part_id, shown), w.batch)

    async def parts_of_threads(
        self,
        guild_id: int,
        campaign_id: str,
        thread_ids: Sequence[str],
        viewer: gate.Viewer,
        *,
        history: bool = False,
    ) -> list[thread_parts.Part]:
        """The parts of these threads as `viewer` may see them (#4471; `thread_parts.parts_for`,
        the one reader, design §10.2)."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await thread_parts.parts_for(scope, thread_ids, viewer, history=history)

    async def map_cultures(self, guild_id: int, campaign_id: str) -> list[tuple[str, str, str]]:
        """The campaign's named cultures the DM hasn't turned down, (id, name, status), kept ones
        first: the DM's culture picker (#4257 slice 3b). The caller checks a DM is asking."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await map_fact_store.cultures(scope)

    async def show_map_facts(
        self, guild_id: int, campaign_id: str, place_id: str, shown: bool, *, source: str
    ) -> Written[int]:
        """The DM's 🙈 / 👁️: whether players who can see this place see its land, climate and
        ruler. One change, so one Undo."""
        if source != DM:
            raise MemoryRuleError("Only the DM can say that.")
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            changed = await map_fact_store.show_to_table(w, onto, place_id, shown)
            return Written(changed, w.batch)

    async def keep_map_facts(
        self,
        guild_id: int,
        campaign_id: str,
        place_id: str,
        *,
        source: str,
        layers: Collection[str] | None = None,
    ) -> Written[int]:
        """The DM's ✅ Keep what DMbot read, for one place, in `layers` (all when None): one
        change, so one Undo."""
        if source != DM:
            raise MemoryRuleError("Only the DM can say that.")
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            kept = await map_fact_store.keep_read(w, onto, place_id, layers)
            return Written(kept, w.batch)

    # ---- A road's, pass's or bridge's condition (#4258, MapBot layers slice 4a) ---------------

    async def route_conditions(
        self,
        guild_id: int,
        campaign_id: str,
        viewer: gate.Viewer,
        *,
        place_ids: Sequence[str] = (),
        relation_ids: Sequence[str] = (),
        shown: Collection[str] | None = None,
    ) -> dict[str, map_fact_store.Condition]:
        """Each route's condition with what it ended, by place or connection id, as `viewer` may
        see it (`map_fact_store.conditions_for`)."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await map_fact_store.conditions_for(
                scope, viewer, place_ids=place_ids, relation_ids=relation_ids, shown=shown
            )

    async def set_route_condition(
        self,
        guild_id: int,
        campaign_id: str,
        value: str | None,
        *,
        words: str = "",
        place_id: str = "",
        relation_id: str = "",
        source: str,
    ) -> Written[None]:
        """The DM's 🚧 Condition for a route place or a known road between two places: one change,
        so one Undo. A different value keeps the old one as history; None is "Not sure"."""
        if source != DM:
            raise MemoryRuleError("Only the DM can say that.")
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            await map_fact_store.set_condition(
                w, onto, value, words=words, place_id=place_id, relation_id=relation_id
            )
            return Written(None, w.batch)

    async def keep_road_condition(
        self, guild_id: int, campaign_id: str, relation_id: str, *, source: str
    ) -> Written[int]:
        """The DM's ✅ on a road's condition DMbot read: one change, so one Undo."""
        if source != DM:
            raise MemoryRuleError("Only the DM can say that.")
        async with self._write(guild_id, campaign_id, source) as w:
            return Written(await map_fact_store.keep_route(w, relation_id), w.batch)

    async def show_road_condition(
        self, guild_id: int, campaign_id: str, relation_id: str, shown: bool, *, source: str
    ) -> Written[int]:
        """The DM's 🙈 / 👁️ for a road's condition: one change, so one Undo."""
        if source != DM:
            raise MemoryRuleError("Only the DM can say that.")
        async with self._write(guild_id, campaign_id, source) as w:
            return Written(await map_fact_store.show_route(w, relation_id, shown), w.batch)

    # ---- World notes: DMbot's guesses about the world, for the DM to check (#4285) ----------

    async def world_notes(
        self, guild_id: int, campaign_id: str, *, with_roads: bool = False
    ) -> list[world_notes.Note]:
        """Every open World note of the campaign: the DM's own list (the caller checks it is a DM
        of the campaign asking), never a player's. `with_roads`: the road lengths a map disagrees
        with too (#4670 4c, only while DMBOT_MAP_MEASURE is on)."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await world_notes.read(scope, with_roads=with_roads)

    async def keep_world_notes(
        self, guild_id: int, campaign_id: str, line_ids: Sequence[str], *, source: str
    ) -> Written[int]:
        """The DM's ✅ on one line, or ✅ Keep all for a group: one change, so one Undo. Keep all
        passes the ids the DM was shown (`world_notes.of_kind` over the list they saw), so a line
        DMbot added after the list was drawn is never kept unseen."""
        if source != DM:
            raise MemoryRuleError("Only the DM can say that.")
        async with self._write(guild_id, campaign_id, source) as w:
            return Written(await world_notes.keep(w, line_ids), w.batch)

    async def turn_down_world_note(
        self, guild_id: int, campaign_id: str, line_id: str, *, source: str
    ) -> Written[bool]:
        """The DM's 🚫 Not right on one line: one change, so one Undo. True when a named culture
        DMbot read went with it, at every place (#4257 slice 3b)."""
        if source != DM:
            raise MemoryRuleError("Only the DM can say that.")
        async with self._write(guild_id, campaign_id, source) as w:
            everywhere = await world_notes.turn_down(w, line_id)
            return Written(everywhere, w.batch)

    async def change_read_bias(
        self, guild_id: int, campaign_id: str, row_id: str, step: str, *, source: str
    ) -> Written[bool]:
        """The DM's ✏️ Change on a feeling DMbot read (#4229 slice 4): kept at another step as the
        DM's word, one change (one Undo). MemoryRuleError(world_notes.GONE) when it was answered
        meanwhile."""
        if source != DM:
            raise MemoryRuleError("Only the DM can say that.")
        if step not in standing.SCORE_OF:
            raise MemoryRuleError("Pick one of the five: " + ", ".join(standing.STEPS) + ".")
        async with self._write(guild_id, campaign_id, source) as w:
            if not await biases.set_step(w, row_id, step):
                raise MemoryRuleError(world_notes.GONE)
            return Written(True, w.batch)

    async def add_read_biases(
        self, guild_id: int, campaign_id: str, found: Sequence[bias_read.Found], *, source: str
    ) -> Written[int]:
        """The biases a lore reader found (#4229 slice 4), as DMbot's read for the DM to check in
        World notes, in one change of its own (its own Undo). How many were new."""
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            added = 0
            for f in found:
                added += await biases.add_read(
                    w, onto, f.holder_id, f.step, lineage=f.lineage, culture_id=f.culture_id
                )
            return Written(added, w.batch if added else None)

    async def add_read_map_facts(
        self, guild_id: int, campaign_id: str, found: Sequence[map_fact_store.Read], *, source: str
    ) -> Written[Counter[str]]:
        """What a text reader found about places, as `read` for the DM to check (§7.2), in one
        change of its own (its own Undo). Counts only."""
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            counts = await map_fact_store.add_read(w, onto, found)
            return Written(counts, w.batch if counts["written"] or counts["same"] else None)

    async def set_unique(
        self, guild_id: int, campaign_id: str, entity_id: str, unique: bool, *, source: str
    ) -> Written[tuple[Entity, list[Flag]]]:
        """Say whether only one of this item exists (Heartseeker, not a longbow): the DM's
        call. Switching it on flags a unique item that two are already carrying."""
        if source != DM:
            raise MemoryRuleError(ONLY_DM_SAYS)
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            current = await _entity_row(w, entity_id)
            if not onto.is_a(current["type"], "item"):
                raise MemoryRuleError(states.ONLY_ITEMS)
            row = await w.update(ENTITIES, entity_id, {"unique_item": unique})
            flags: list[Flag] = []
            if not unique:  # the alerts about this item's holders no longer hold
                held = [
                    r["id"] for r in await w.select(RELATIONS, " AND object_id = %s", [entity_id])
                ]
                for flag in await w.select(
                    FLAGS,
                    " AND kind = %s AND status = 'open' AND relation_id = ANY(%s)",
                    [HELD_TWICE, held],
                ):
                    await w.update(FLAGS, flag["id"], {"status": "resolved"})
            if unique:
                limited = sorted(k for k, t in onto.predicates.items() if t.max_per_object)
                carried = {
                    r.id: r
                    for r in (
                        _relation(r)
                        for r in await w.select(
                            RELATIONS,
                            " AND object_id = %s AND status <> 'rejected'"
                            ' AND predicate = ANY(%s) ORDER BY id COLLATE "C"',
                            [entity_id, limited],
                        )
                    )
                }
                for rel in carried.values():
                    subject = await _entity_row(w, rel.subject_id)
                    for problem in check_relation(
                        onto, rel, subject["type"], current["type"], list(carried.values()),
                        object_unique=True,
                    ):  # fmt: skip
                        other = carried.get(problem.other_id or "")
                        # Each pair once: the later fact is the one flagged.
                        if (
                            problem.kind == HELD_TWICE
                            and other is not None
                            and (rel.created_at, rel.id) > (other.created_at, other.id)
                        ):
                            made = await states.flag_new(w, rel, problem.kind, other.id)
                            if made is not None:
                                flags.append(_flag(made))
            return Written((_entity(row), flags), w.batch)

    # ---- story threads the DM keeps (#1662) ----

    async def players_of(self, guild_id: int, campaign_id: str) -> set[int]:
        """The members who play a confirmed character in this campaign (#3891: they may see its
        channels). Ids only; a speaker without Discord has a negative number and is left out."""
        async with self._read(guild_id, campaign_id) as scope:
            cur = await scope.conn.execute(
                "SELECT DISTINCT played_by FROM memory_entities WHERE guild_id = %s"
                " AND campaign_id = %s AND played_by > 0 AND type = 'character'"
                " AND status = 'confirmed'",
                scope.ids,
            )
            return {int(r["played_by"]) for r in await cur.fetchall()}

    async def is_player_here(self, guild_id: int, campaign_id: str, user_id: int) -> bool:
        """Whether this person is tied to this campaign (#1666): the player of a confirmed
        character in it, or heard saying a known name in one of its sessions. A merged or
        proposed character does not count, nor does the person's own entry that DMbot makes when a
        character is linked. Nothing about what was said, only that they were here."""
        async with self._read(guild_id, campaign_id) as scope:
            cur = await scope.conn.execute(
                "SELECT EXISTS (SELECT 1 FROM memory_entities WHERE guild_id = %s"
                " AND campaign_id = %s AND played_by = %s AND type = 'character'"
                " AND status = 'confirmed')"
                " OR EXISTS (SELECT 1 FROM memory_heard WHERE guild_id = %s"
                " AND campaign_id = %s AND speaker_id = %s) AS here",
                (*scope.ids, user_id, *scope.ids, user_id),
            )
            row = await cur.fetchone()
            return bool(row and row["here"])

    async def threads(
        self, guild_id: int, campaign_id: str, *, stalled_after: int = threads_mod.STALLED_AFTER
    ) -> list[threads_mod.ThreadInfo]:
        """Every confirmed story thread with its state and history, who is involved, what moved it
        and whether it is stalled (worked out here, never stored), read at one moment. Stalled
        threads first, then by name."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await _threads(scope, stalled_after)

    async def new_thread(
        self,
        guild_id: int,
        campaign_id: str,
        name: str,
        subtype: str,
        state: str,
        *,
        source: str,
        from_session_at: int | None = None,
    ) -> Written[Entity]:
        """The DM starts a story thread: its name, what kind of thread (quest, mystery, hook,
        goal, promise) and where it is now, made in one change."""
        if source != DM:
            raise MemoryRuleError("Only the DM can do that.")
        check_named(subtype, name)
        name = clean_text(name)
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            if subtype not in onto.types or not onto.is_a(subtype, "thread"):
                raise MemoryRuleError(THREAD_KINDS_ONLY)
            onto.active_type(subtype)
            row = await w.insert(
                ENTITIES,
                {
                    "id": new_id(), "type": subtype, "name": name, "description": "",
                    "status": CONFIRMED, "merged_into": None, "source": source,
                    "created_at": w.now, "played_by": None, "role": None, "needs_look": False,
                    "unique_item": None, "audience_limited": False, "party": False,
                },
            )  # fmt: skip
            await w.insert(ALIASES, _new_alias(w, row["id"], name, "full", CONFIRMED, False, None))
            await states.set_condition(w, onto, row, state, from_session_at=from_session_at)
            return Written(_entity(row), w.batch)

    async def check_thread(
        self,
        guild_id: int,
        campaign_id: str,
        thread_id: str,
        *,
        source: str,
        from_session_at: int | None = None,
    ) -> Written[State]:
        """The DM looked at a thread and it is still going: the same state written again, dated
        (it counts as touched; the history says "checked, still going")."""
        if source != DM:
            raise MemoryRuleError("Only the DM can do that.")
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            entity = await _entity_row(w, thread_id)
            made = await states.touch_thread(w, onto, entity, from_session_at=from_session_at)
            return Written(made, w.batch)

    async def keep_thread(
        self,
        guild_id: int,
        campaign_id: str,
        name: str,
        subtype: str,
        state: str,
        *,
        aim: str,
        parts: Sequence[tuple[str, str]],
        source: str,
        suggestion_id: str = "",
        leave_off: Collection[int] = (),
    ) -> Written[Entity]:
        """The DM keeps a story thread DMbot suggested (#4453, quests slice 1): the thread, its
        state and the people the DM left on, in ONE change, so one Undo takes it all back. A person
        merged since is followed to the entry it became; one gone since is skipped. The suggestion's
        row is marked kept in the same transaction, with the change's number for ↩ Undo.

        Slice 3 (#4500): the suggestion's own parts and branches (read from its row here, never
        from the screen) are kept with it, except the lines in `leave_off` (positions in
        `Waiting.lines`): each part as the DM's keep with its source 'lore' (§9.6), each branch as a
        thread of its own with its people and its `branch_of` link (§6a). A part that no longer
        fits (the same words already there, its giver no longer a person or group) is kept without
        what doesn't fit, or left out, never failing the keep."""
        if source != DM:
            raise MemoryRuleError("Only the DM can do that.")
        check_named(subtype, name)
        name = clean_text(name)
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            began: int | None = None
            from dmbot.memory import thread_suggestions

            if suggestion_id:  # (one read from a session starts at that session, #4522)
                began = await thread_suggestions.session_at_in(w, suggestion_id)
            # (#5333: the DM typed the aim of a thread made by hand; one kept from a reading
            # carries DMbot's read words, of no recorded source)
            row = await self._new_thread_in(
                w, onto, name, subtype, state, aim, parts, source, from_session_at=began,
                aim_from=None if suggestion_id else dfrom.BY_DM,
            )  # fmt: skip
            if suggestion_id:
                reads, branches = await thread_suggestions.lines_in(w, suggestion_id)
                clues = await thread_suggestions.clues_in(w, suggestion_id)  # (#4624 6b)
                if not await thread_suggestions.mark_kept(w, suggestion_id, w.batch):
                    raise MemoryRuleError(thread_suggestions.GONE)
                off = set(leave_off)
                for i, part in enumerate(reads):
                    if i not in off:
                        await _keep_read_part(w, onto, str(row["id"]), part)
                for i, branch in enumerate(branches, len(reads)):
                    if i in off:
                        continue
                    made = await self._new_thread_in(
                        w, onto, branch.name, branch.kind, branch.state, branch.aim,
                        branch.parts, source,
                    )  # fmt: skip
                    await self.add_relation_in(
                        w, str(made["id"]), threads_mod.BRANCH_OF, str(row["id"]),
                        confidence=1.0, status=CONFIRMED,
                    )  # fmt: skip
                # (#4624 6b: its clues, after its branches as on the card)
                for i, clue in enumerate(clues, len(reads) + len(branches)):
                    if i not in off:
                        await self._keep_read_clue(w, onto, str(row["id"]), clue)
            return Written(_entity(row), w.batch)

    async def keep_thread_progress(
        self,
        guild_id: int,
        campaign_id: str,
        line_ids: Sequence[str],
        *,
        source: str,
        turn_down: Sequence[str] = (),
    ) -> Written[int]:
        """The DM keeps progress lines the session reader offered on threads the campaign has
        (#4522, quests slice 5b; `thread_progress`): every line left on, in ONE change, so one
        Undo takes them all back (`thread_progress.unkeep_in`). A new part is kept as the DM's
        keep with its source 'session' (§9.6), a part's new state as the story moving on
        (`thread_parts.set_state`), a thread's state as its condition from that session. A line
        that no longer fits (its thread or part gone or changed since, the same part already
        there) is left out, never failing the keep, and answered as turned down (never shown as
        kept). A part and a part's new state are dated at the story's newest moment, as the DM's
        own adds are (`thread_parts.story_now`); a thread's state at the line's session. Returns
        how many were written (no change, and no Undo, when none); raises when none of them still
        waited. `turn_down`: the lines the DM unticked on the same card, turned down in this same
        change when anything is kept, so its Undo brings them back with the rest (the reviewer on
        part 3); with nothing kept they are left for the caller. Consent is read again inside the
        write (`consent.still_recorded`): a line quoting
        someone no longer recorded is deleted, never kept, and the deletion stands even when
        nothing else is left (the keep then writes nothing rather than raising, which would undo
        the deletion)."""
        if source != DM:
            raise MemoryRuleError(thread_parts.ONLY_DM)
        tp = tp_mod
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            lines = await tp.waiting_in(w, line_ids)
            if not lines:
                raise MemoryRuleError(tp.GONE)
            # (consent read again inside this write, after the card's own check: a stop between
            # the card opening and the press, even one `forget` never ran for, keeps the words of
            # whoever stopped out of the story; #4153's way, Supervisor on #4610)
            from dmbot.consent import still_recorded

            speakers = {u for line in lines for u in line.speaker_ids}
            allowed = await still_recorded(w.conn, guild_id, campaign_id, speakers)
            stopped = [line.id for line in lines if not set(line.speaker_ids) <= allowed]
            if stopped:
                await tp.drop_in(w, stopped)
                log.info("Story thread progress: %d line(s) dropped at keep", len(stopped))
                lines = [line for line in lines if line.id not in stopped]
            fits = [line.id for line in lines if await self._keep_progress_line(w, onto, line)]
            await tp.mark_kept(w, fits, w.batch)
            await tp.mark_unfit(w, [line.id for line in lines if line.id not in fits])
            if fits and turn_down:  # (the DM's unticked lines, in this same change: one Undo)
                await tp.turn_down_in(w, turn_down, w.batch)
            return Written(len(fits), w.batch)

    async def _keep_progress_line(self, w: Changes, onto: Ontology, line: tp_mod.Line) -> bool:
        """One progress line inside `keep_thread_progress`'s write: True when it wrote, False when
        it no longer fits. A thread merged since is followed to the one it became. Only the
        thread rules' own refusals (`MemoryRuleError`, raised before any write) mean "no longer
        fits"; anything else fails the keep, so a mistake is never hidden."""
        tp = tp_mod
        thread_id = await _followed(w, line.thread_id)
        thread = await w.get(ENTITIES, thread_id) if thread_id is not None else None
        if thread is None or not onto.is_a(str(thread["type"]), "thread"):
            return False
        thread_id = str(thread["id"])
        change = line.change
        try:
            if change.kind == tp.PART:
                # (a time limit's "when" stays the line's own words: the date is the DM's to give)
                await thread_parts.add(
                    w, onto, thread_id, change.part_kind, change.words,
                    state=change.state or None, source=thread_parts.SESSION,
                )  # fmt: skip
            elif change.kind == tp.PART_STATE:
                await thread_parts.set_state_in_thread(
                    w, thread_id, str(change.part_id), change.state
                )
            elif change.kind == tp.CLUE:
                return await self._keep_found_clue(w, onto, thread_id, change)
            else:
                await states.set_condition(
                    w, onto, thread, change.state, from_session_at=line.session_at
                )
        except MemoryRuleError as exc:
            log.info("A progress line no longer fits (%s)", type(exc).__name__)
            return False
        return True

    async def _keep_found_clue(
        self, w: Changes, onto: Ontology, thread_id: str, change: tp_mod.Change
    ) -> bool:
        """A session's "clue found" inside the progress keep's write (#4624, quests slice 6c; the
        ruled plan and rulings 2 and 3): the clue is tied to the thread like the DM's own
        (`_tie_clue_in`: the campaign's clue, by id or by name, else a new one hidden from the
        players; one tied already stays as it is), and each finder learns it and is listed as
        knowing it. Finders are the line's player characters still in the campaign (merged ones
        followed); with none left the line no longer fits and nothing is written. A clue made
        new that only some of the table found is theirs alone ("Only some people know this"),
        switched on before anyone learns it; the campaign's own clue keeps the audience the DM
        set, its finders only added (never a 🤫 question out of a plain Keep, #4524). False when
        it no longer fits."""
        finders: list[str] = []
        for who in change.finder_ids:
            live = await _followed(w, who)
            row = await w.get(ENTITIES, live) if live is not None else None
            if (
                row is not None
                and row["type"] == "character"
                and row["status"] == CONFIRMED
                and row["role"] == PLAYER_CHARACTER
                and not row["party"]
            ):
                finders.append(str(row["id"]))
        finders = list(dict.fromkeys(finders))
        if not finders:
            return False
        made_new = False
        if change.clue_id is not None:
            clue_id = await _followed(w, change.clue_id) or ""
            # (a clue the DM took off this thread since the read is never tied back by a plain
            # Keep: "Not a clue to this" stands, and the line no longer fits)
            if not clue_id or await _live_clue_tie(w, clue_id, thread_id) is None:
                return False
        else:
            try:
                fact, made_new = await self._tie_clue_in(w, onto, thread_id, new_name=change.words)
                clue_id = fact.subject_id
            except MemoryRuleError as exc:
                if str(exc) != clues_mod.ALREADY_TIED:
                    raise  # (a name that can't be a clue's: the line no longer fits)
                # (the campaign's clue of that name, tied already: `_tie_clue_in`'s own lookup)
                have = await w.select(
                    ENTITIES,
                    " AND type = 'clue' AND status = 'confirmed' AND lower(name) = lower(%s)",
                    [clean_text(change.words)],
                )
                clue_id = str(have[0]["id"])
        # (only some of the current party found it: #4537 rule 13.1)
        if made_new and set(await party_record.current_members(w)) - set(finders):
            await w.update(ENTITIES, clue_id, {"audience_limited": True})
        learned = 0
        for character in finders:
            try:
                await knowers.learn(w, gate.ENTRY, clue_id, character)
                await self.add_knower_in(w, clue_id, character, None)
                learned += 1
            except MemoryRuleError:
                continue  # (the rules refused this one: the others still learn it)
        if not learned:  # (can't happen for checked player characters; counted, never hidden)
            log.info("A found clue was kept with no finder learning it")
        return True

    async def _new_thread_in(
        self,
        w: Changes,
        onto: Ontology,
        name: str,
        subtype: str,
        state: str,
        aim: str,
        parts: Sequence[tuple[str, str]],
        source: str,
        *,
        from_session_at: int | None = None,
        aim_from: dfrom.From | None = None,
    ) -> dict[str, Any]:
        """A kept thread inside the caller's write: the entry, its name, its state and its people
        (merged ones followed, gone ones skipped). For `keep_thread`, its thread and branches;
        `from_session_at` is the session it was read from, if any."""
        if subtype not in onto.types or not onto.is_a(subtype, "thread"):
            raise MemoryRuleError(THREAD_KINDS_ONLY)
        onto.active_type(subtype)
        name = clean_text(name)
        row = await w.insert(
            ENTITIES,
            {
                "id": new_id(), "type": subtype, "name": name,
                "description": clean_text(aim)[:DESCRIPTION_MAX] if aim else "",
                **dfrom.columns(aim_from),  # (where the aim's words came from, #5333)
                "status": CONFIRMED, "merged_into": None, "source": source,
                "created_at": w.now, "played_by": None, "role": None, "needs_look": False,
                "unique_item": None, "audience_limited": False, "party": False,
            },
        )  # fmt: skip
        await w.insert(ALIASES, _new_alias(w, row["id"], name, "full", CONFIRMED, False, None))
        await states.set_condition(w, onto, row, state, from_session_at=from_session_at)
        for role, who in parts:
            live = await _followed(w, who)
            if live is None:
                continue  # (gone since the suggestion was made)
            await self.add_relation_in(
                w, live, "in_thread", str(row["id"]), confidence=1.0, status=CONFIRMED,
                detail=clean_text(role),
            )  # fmt: skip
        return row

    async def involve(
        self,
        guild_id: int,
        campaign_id: str,
        thread_id: str,
        who_id: str,
        role: str,
        *,
        source: str,
        from_session_at: int | None = None,
    ) -> Written[Relation]:
        """The DM says who or what has a part in a thread, and the part (quest giver, target,
        villain, victim, reward, or their own words). The part is optional (the 🧵 card says so):
        an empty one is kept as no part, and only one that is too long is refused (#4937)."""
        if source != DM:
            raise MemoryRuleError("Only the DM can do that.")
        async with self._write(guild_id, campaign_id, source) as w:
            fact, _flags = await self.add_relation_in(
                w, who_id, "in_thread", thread_id, confidence=1.0, status=CONFIRMED,
                detail=clean_text(role) if role.strip() else "", from_session_at=from_session_at,
            )  # fmt: skip
            return Written(fact, w.batch)

    async def promise_party(
        self,
        guild_id: int,
        campaign_id: str,
        promise_id: str,
        who_id: str,
        *,
        to: bool,
        source: str,
        from_session_at: int | None = None,
    ) -> Written[Relation]:
        """The DM says who made a promise (`to` False) or who it was made to (`to` True): their
        word, one fact each (#1674). More than one may be named."""
        if source != DM:
            raise MemoryRuleError("Only the DM can do that.")
        async with self._write(guild_id, campaign_id, source) as w:
            entity = await _entity_row(w, promise_id)
            if entity["type"] != threads_mod.PROMISE:
                raise MemoryRuleError("That is not a promise.")
            onto = await _load_ontology(w)
            who = await _entity_row(w, who_id)
            allowed = ("character", "faction", "place") if to else ("character", "faction")
            if not any(onto.is_a(who["type"], kind) for kind in allowed):
                # (a wrong kind would only be flagged; this is the DM's own tap, so refuse it)
                raise MemoryRuleError(
                    "Pick a character, a group or a place."
                    if to
                    else "Pick a character or a group."
                )
            fact, _flags = await self.add_relation_in(
                w, who_id, "promised_to" if to else "promised_by", promise_id, confidence=1.0,
                status=CONFIRMED, from_session_at=from_session_at,
            )  # fmt: skip
            return Written(fact, w.batch)

    async def led_to(
        self,
        guild_id: int,
        campaign_id: str,
        from_id: str,
        to_id: str,
        *,
        source: str,
        from_session_at: int | None = None,
    ) -> Written[Relation]:
        """The DM says one thing led to another (#1679): a clue, event or thread led to a thread
        or event. Their word only. A link to itself or one that would close a loop (or run more
        than `CHAIN_DEPTH` steps) is refused, not flagged. The fact is kept secret, so it is
        the DM's alone wherever facts are shown."""
        if source != DM:
            raise MemoryRuleError("Only the DM can do that.")
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            a, b = await _entity_row(w, from_id), await _entity_row(w, to_id)
            if a["status"] != CONFIRMED or b["status"] != CONFIRMED:
                raise MemoryRuleError(LED_TO_CONFIRM)
            if not any(onto.is_a(a["type"], k) for k in ("clue", "event", "thread")) or not any(
                onto.is_a(b["type"], k) for k in ("thread", "event")
            ):
                raise MemoryRuleError(LED_TO_KINDS)
            fact, _flags = await self.add_relation_in(
                w, from_id, "led_to", to_id, confidence=1.0, status=CONFIRMED, secret=True,
                from_session_at=from_session_at,
            )  # fmt: skip
            return Written(fact, w.batch)

    async def branch_of(
        self,
        guild_id: int,
        campaign_id: str,
        branch_id: str,
        bigger_id: str,
        *,
        source: str,
        move: bool = False,
        from_session_at: int | None = None,
    ) -> Written[Relation]:
        """The DM says one kept thread is a branch of a bigger one (#4471, quests design §6a): a
        side quest, or a mystery inside a quest. One bigger thread at most and no loop
        (`_check_branch_live`). Players see it only when both threads are shown to them, as any
        connection (Supervisor's ruling on #4471)."""
        if source != DM:
            raise MemoryRuleError("Only the DM can do that.")
        async with self._write(guild_id, campaign_id, source) as w:
            if move:  # ("Move it": the old link is taken off in the same change, one Undo)
                await _take_off_branch(w, branch_id)
            fact, _flags = await self.add_relation_in(
                w, branch_id, threads_mod.BRANCH_OF, bigger_id, confidence=1.0,
                status=CONFIRMED, from_session_at=from_session_at,
            )  # fmt: skip
            return Written(fact, w.batch)

    async def tie_clue(
        self,
        guild_id: int,
        campaign_id: str,
        thread_id: str,
        *,
        clue_id: str = "",
        new_name: str = "",
        false_lead: bool = False,
        source: str,
    ) -> Written[tuple[Relation, bool]]:
        """The DM ties a clue to a kept story thread (#4624, quests slice 6a; design §3, §7): a
        clue entry they picked, or one by its name (the campaign's clue of that name, else a new
        one), in ONE change with one Undo. "points to it" unless they say "false lead". The tie is
        the DM's alone: always secret, never known by a player (`Changes._dm_only_check`). A new
        clue is kept and known by nobody yet: the table finds it when a character comes to know it,
        so it starts hidden from the players (a clue they are shown is one the whole table has).
        Refused when it is tied already. Returns the tie, and whether the clue was made new (the DM
        is told it is hidden, the ux-critic)."""
        if source != DM:
            raise MemoryRuleError("Only the DM can do that.")
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            thread = await _entity_row(w, thread_id)
            if thread["status"] != CONFIRMED or not onto.is_a(str(thread["type"]), "thread"):
                raise MemoryRuleError(thread_parts.NOT_A_THREAD)
            fact, made_new = await self._tie_clue_in(
                w, onto, thread_id, clue_id=clue_id, new_name=new_name, false_lead=false_lead
            )
            return Written((fact, made_new), w.batch)

    async def _tie_clue_in(
        self,
        w: Changes,
        onto: Ontology,
        thread_id: str,
        *,
        clue_id: str = "",
        new_name: str = "",
        false_lead: bool = False,
    ) -> tuple[Relation, bool]:
        """`tie_clue` inside the caller's write, for it and for a kept lore suggestion's clues
        (#4624 6b): the DM's own act both times."""
        # (every refusal before any insert: a keep that skips a clue must leave no stray entry)
        onto.active_predicate(clues_mod.CLUE_TO)
        name = clean_text(new_name) if new_name.strip() else ""
        if name:
            check_named(clues_mod.CLUE, name)
            # (a clue the campaign has by that name is the one meant, never a twin)
            have = await w.select(
                ENTITIES,
                " AND type = 'clue' AND status = 'confirmed' AND lower(name) = lower(%s)",
                [name],
            )
            clue_id = str(have[0]["id"]) if have else ""
        made_new = bool(name) and not clue_id
        if made_new:
            made = await w.insert(
                ENTITIES,
                {
                    "id": new_id(), "type": clues_mod.CLUE, "name": name,
                    "description": "", "status": CONFIRMED, "merged_into": None,
                    "source": DM, "created_at": w.now, "played_by": None, "role": None,
                    "needs_look": False, "unique_item": None, "hidden_from_players": True,
                },
            )  # fmt: skip
            await w.insert(ALIASES, _new_alias(w, made["id"], name, "full", CONFIRMED, False, None))
            clue_id = str(made["id"])
        clue = await _entity_row(w, clue_id)
        if clue["status"] != CONFIRMED or not onto.is_a(str(clue["type"]), clues_mod.CLUE):
            raise MemoryRuleError(clues_mod.ONLY_CLUES)
        if await _live_clue_tie(w, clue_id, thread_id):
            raise MemoryRuleError(clues_mod.ALREADY_TIED)
        word = clues_mod.FALSE_LEAD if false_lead else clues_mod.POINTS_TO
        fact, _flags = await self.add_relation_in(
            w, clue_id, clues_mod.CLUE_TO, thread_id, confidence=1.0, status=CONFIRMED,
            detail=word, by_hand=True,
        )  # fmt: skip
        return fact, made_new

    async def _keep_read_clue(
        self, w: Changes, onto: Ontology, thread_id: str, clue: thread_read.ReadClue
    ) -> None:
        """One clue of a kept lore suggestion (#4624 6b; design §7, §10): tied to the thread like
        the DM's own (`_tie_clue_in`: the campaign's clue of that name, else a new one hidden from
        the players). The characters the text says have it learn it and are listed as knowing it,
        and then only they may (ruling 3 on #4624: "Only some people know this" on); with nobody
        named, nobody has found it yet. Only a clue made new is narrowed: the campaign's own clue
        keeps its audience as the DM set it, its holders only added (never a 🤫 question out of a
        plain Keep, #4524). A clue tied already is left as it is; a holder gone, no longer a
        character or refused is skipped. Never fails the keep."""
        try:
            fact, made_new = await self._tie_clue_in(w, onto, thread_id, new_name=clue.words)
        except MemoryRuleError:
            return  # (tied already, or a name that can't be a clue's: the thread is still kept)
        clue_id = fact.subject_id
        holders: list[str] = []
        for who in clue.who_ids:
            live = await _followed(w, who)
            row = await w.get(ENTITIES, live) if live is not None else None
            if row is not None and row["type"] == "character" and row["status"] == CONFIRMED:
                holders.append(str(row["id"]))
        if not holders:
            return
        if made_new:
            # (switched on first, while nobody at the table knows it: once a player character
            # does, the public guard rightly holds any narrowing for the DM to answer, #4524)
            await w.update(ENTITIES, clue_id, {"audience_limited": True})
        for character in dict.fromkeys(holders):
            try:
                await knowers.learn(w, gate.ENTRY, clue_id, character)
                await self.add_knower_in(w, clue_id, character, None)
            except MemoryRuleError:
                continue  # (refused before it wrote: the rest of the keep goes ahead)

    async def set_clue_word(
        self,
        guild_id: int,
        campaign_id: str,
        thread_id: str,
        clue_id: str,
        *,
        false_lead: bool,
        source: str,
    ) -> Written[str]:
        """The DM marks a tied clue a false lead, or says it points to it after all (#4624). One
        change with one Undo; the tie stays secret. Returns the word now."""
        if source != DM:
            raise MemoryRuleError("Only the DM can do that.")
        async with self._write(guild_id, campaign_id, source) as w:
            tie = await _live_clue_tie(w, clue_id, thread_id)
            if tie is None:
                raise MemoryRuleError(clues_mod.NOT_TIED)
            word = clues_mod.FALSE_LEAD if false_lead else clues_mod.POINTS_TO
            await w.update(RELATIONS, str(tie["id"]), {"detail": word})
            return Written(word, w.batch)

    async def untie_clue(
        self, guild_id: int, campaign_id: str, thread_id: str, clue_id: str, *, source: str
    ) -> Written[None]:
        """ "Not a clue to this" (#4624): the tie is taken off (turned down, logged); the clue entry
        and who knows it stay. One change with one Undo."""
        if source != DM:
            raise MemoryRuleError("Only the DM can do that.")
        async with self._write(guild_id, campaign_id, source) as w:
            tie = await _live_clue_tie(w, clue_id, thread_id)
            if tie is None:
                raise MemoryRuleError(clues_mod.NOT_TIED)
            await w.update(RELATIONS, str(tie["id"]), {"status": "rejected"})
            return Written(None, w.batch)

    async def thread_clues(
        self, guild_id: int, campaign_id: str, thread_id: str, viewer: gate.Viewer
    ) -> list[clues_mod.ThreadClue]:
        """A thread's clues, A to Z (#4624). The DM: every tied clue with its word and whether the
        table has found it (one of the player characters knows it), for the count
        (`clues_mod.found_text`). A player or the party: only the tied clues one of their
        characters knows, through the gate, with no false-lead mark, no tie id and nothing for a
        count (design §10)."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            ties = await scope.select(
                RELATIONS,
                " AND predicate = 'clue_to' AND status = 'confirmed' AND to_session_at IS NULL"
                " AND object_id = %s",
                [thread_id],
            )
            if not ties:  # (no read of who knows what: the 📋 screen and card open quickly)
                return []
            ids = sorted({str(r["subject_id"]) for r in ties})
            rows = {
                str(r["id"]): r
                for r in await scope.select(
                    ENTITIES, " AND id = ANY(%s) AND status = 'confirmed'", [ids]
                )
            }
            # (found: known to ANY player character, ruling 2 on #4624; `the_party` is "every")
            anyone = gate.Viewer(mode="any", party=True)
            seen = await gate.visible_to(scope, anyone if viewer.dm else viewer)
        out = []
        listed: set[str] = set()
        if not viewer.dm and not seen.knows(gate.ENTRY, thread_id):
            return []  # (a thread the player can't see has no clues for them, §10.2)
        for r in ties:
            clue = rows.get(str(r["subject_id"]))
            if clue is None or str(clue["id"]) in listed:  # (once each, whatever came before)
                continue
            listed.add(str(clue["id"]))
            known = seen.knows(gate.ENTRY, str(clue["id"]))
            if not viewer.dm and not known:
                continue
            false_lead = viewer.dm and clues_mod.word_of(r["detail"]) == clues_mod.FALSE_LEAD
            tie_id = str(r["id"]) if viewer.dm else ""
            name = str(clue["name"])
            out.append(clues_mod.ThreadClue(str(clue["id"]), tie_id, name, false_lead, known))
        return sorted(out, key=lambda c: (c.name.lower(), c.clue_id))

    async def thread_guesses(
        self, guild_id: int, campaign_id: str, thread_id: str, viewer: gate.Viewer
    ) -> list[guesses_mod.Guess]:
        """The table's guesses at a thread (#4655), the newest first (`thread_guesses.Guess`).
        Only a guess still current: its belief is the newest of its character's (or the party's)
        on its connection, more than 0.0 sure, and the connection was not turned down. The DM:
        every one. A player: only those held by one of their own characters or by the party, about
        entries they can see, on a thread they can see (Supervisor's condition on #4655), never
        another character's."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            links = await scope.select(THREAD_GUESSES, " AND thread_id = %s", [thread_id])
            if not links:  # (no other read: the card opens quickly)
                return []
            linked = await scope.select(
                BELIEFS, " AND id = ANY(%s)", [[str(r["belief_id"]) for r in links]]
            )
            relation_ids = sorted({str(b["relation_id"]) for b in linked})
            newest: dict[tuple[str, str], int] = {}
            for b in await scope.select(BELIEFS, " AND relation_id = ANY(%s)", [relation_ids]):
                key = (str(b["relation_id"]), str(b["perspective_id"]))
                newest[key] = max(newest.get(key, -1), int(b["seq"]))
            relations = {
                str(r["id"]): r
                for r in await scope.select(
                    RELATIONS, " AND id = ANY(%s) AND status <> 'rejected'", [relation_ids]
                )
            }
            views = {
                str(v["id"]): v
                for v in await scope.select(
                    PERSPECTIVES,
                    " AND id = ANY(%s)",
                    [sorted({str(b["perspective_id"]) for b in linked})],
                )
            }
            named = {str(r[c]) for r in relations.values() for c in ("subject_id", "object_id")}
            named |= {str(v["entity_id"]) for v in views.values() if v["entity_id"]}
            names = {
                str(e["id"]): str(e["name"])
                for e in await scope.select(ENTITIES, " AND id = ANY(%s)", [sorted(named)])
            }
            seen = None if viewer.dm else await gate.visible_to(scope, viewer)
        if seen is not None and not seen.knows(gate.ENTRY, thread_id):
            return []  # (a thread the player can't see has no guesses for them, §10.2)
        out: list[guesses_mod.Guess] = []
        for b in linked:
            rel = relations.get(str(b["relation_id"]))
            view = views.get(str(b["perspective_id"]))
            if (
                rel is None
                or view is None
                or float(b["confidence"]) <= 0.0
                or newest.get((str(b["relation_id"]), str(b["perspective_id"]))) != int(b["seq"])
            ):
                continue
            holder_id = str(view["entity_id"]) if view["entity_id"] else ""
            if view["kind"] == "party":
                holder = ""
            elif view["kind"] in ("pc", "npc") and holder_id in names:
                holder = names[holder_id]
            else:
                continue  # (the truth's or everyone's: no guess of the table's)
            ends = (str(rel["subject_id"]), str(rel["object_id"]))
            if seen is not None and (
                (view["kind"] != "party" and holder_id not in viewer.characters)
                or not all(seen.knows(gate.ENTRY, e) for e in ends)
            ):
                continue  # (another character's guess, or a name the player can't see)
            said = str(rel["detail"] or "") or link_words.connection_words(str(rel["predicate"]))
            if (
                seen is not None
                and rel["status"] != "proposed"
                and (rel["secret"] or rel["unrevealed"])
            ):
                # (a guess placed on a connection the DM keeps hidden: its words are the DM's,
                # so a player gets the plain kind of connection, never them)
                said = link_words.connection_words(str(rel["predicate"]))
            words = f"{names.get(ends[0], '?')} {said} {names.get(ends[1], '?')}"
            guess = guesses_mod.Guess(
                str(b["id"]), holder, words, float(b["confidence"]),
                b["status"] == "accusation", int(b["seq"]),
            )  # fmt: skip
            out.append(guess)
        return sorted(out, key=lambda g: -g.seq)

    async def thread_card(
        self, guild_id: int, campaign_id: str, thread_id: str
    ) -> tuple[list[thread_parts.Part], dict[str, str], str | None, list[str]]:
        """What a thread's card shows of its parts and branches (#4471), the DM's in one read:
        its standing parts (`thread_parts.parts_for`, the DM's view), the names of everyone and
        everything they and its branch links name, the bigger thread it is a branch of, and its
        branches (kept threads), A to Z."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            parts = await thread_parts.parts_for(scope, [thread_id], gate.Viewer.the_dm())
            links = await scope.select(
                RELATIONS,
                " AND predicate = 'branch_of' AND status = 'confirmed' AND to_session_at IS NULL"
                " AND (subject_id = %s OR object_id = %s)",
                [thread_id, thread_id],
            )
            ids = {i for p in parts for i in (p.who_id, p.about_id) if i is not None}
            ids |= {str(r["subject_id"]) for r in links} | {str(r["object_id"]) for r in links}
            names = {
                str(r["id"]): str(r["name"])
                for r in await scope.select(
                    ENTITIES, " AND id = ANY(%s) AND status = 'confirmed'", [sorted(ids)]
                )
            }
        bigger = next(
            (str(r["object_id"]) for r in links if str(r["subject_id"]) == thread_id), None
        )
        branches = sorted(
            (str(r["subject_id"]) for r in links if str(r["object_id"]) == thread_id),
            key=lambda i: names.get(i, "").lower(),
        )
        return (
            parts,
            names,
            bigger if bigger in names else None,
            [b for b in branches if b in names],
        )

    async def bigger_thread(self, guild_id: int, campaign_id: str, thread_id: str) -> str | None:
        """The bigger thread this one is a branch of, if any (#4471): the card's "already a branch
        of …" question. The DM's read."""
        async with self._read(guild_id, campaign_id) as scope:
            rows = await scope.select(
                RELATIONS,
                " AND predicate = 'branch_of' AND status = 'confirmed' AND to_session_at IS NULL"
                " AND subject_id = %s",
                [thread_id],
            )
        return str(rows[0]["object_id"]) if rows else None

    async def not_a_branch(
        self, guild_id: int, campaign_id: str, thread_id: str, *, source: str
    ) -> Written[bool]:
        """ "Not a branch of anything" (#4471): its branch link is taken off. False when it had
        none."""
        if source != DM:
            raise MemoryRuleError("Only the DM can do that.")
        async with self._write(guild_id, campaign_id, source) as w:
            return Written(await _take_off_branch(w, thread_id), w.batch)

    async def health_counts(
        self, guild_id: int, campaign_id: str, *, since: int, recent: int
    ) -> Mapping[str, Any]:
        """The one row of the story graph's health counts (#1699, #1701). The SQL and what each
        number means are in `dmbot.memory.health`; this runs it in a read scoped to this
        campaign, so every count is this campaign's and no other's."""
        from dmbot.memory import health  # (it imports this module: loaded late)

        async with self._read(guild_id, campaign_id) as scope:
            g, c = scope.ids
            cur = await scope.conn.execute(
                health.COUNTS, {"g": g, "c": c, "since": since, "recent": recent}
            )
            row = await cur.fetchone()
        if row is None:  # (a SELECT of scalar subqueries always returns one row)
            raise RuntimeError("The health counts returned no row")
        return row

    async def evidence_audit(self, guild_id: int, campaign_id: str) -> evidence.Audit:
        """Counts of this campaign's evidence links: how many, how many are placeholders, how many
        point at nothing and how many at another campaign's thing (#2662). Counts only."""
        async with self._read(guild_id, campaign_id) as scope:
            return await evidence.audit(scope.conn, guild_id, campaign_id)

    async def chain(
        self, guild_id: int, campaign_id: str, entity_id: str
    ) -> tuple[list[Entity], list[Entity]]:
        """(what led to this, what this led to) for one entry: its live "led to" links, both
        ends confirmed, names by A to Z. One read (#1679). For a thread's own card the thread
        read carries the same; this is for clues and events."""
        async with self._read(guild_id, campaign_id) as scope:
            rows = await scope.select(
                RELATIONS,
                " AND predicate = 'led_to' AND status = 'confirmed' AND to_session_at IS NULL"
                " AND (subject_id = %s OR object_id = %s)",
                [entity_id, entity_id],
            )
            ends = sorted(
                {r["subject_id"] if r["object_id"] == entity_id else r["object_id"] for r in rows}
            )
            found = {
                r["id"]: _entity(r)
                for r in await scope.select(
                    ENTITIES, " AND id = ANY(%s) AND status = 'confirmed'", [ends]
                )
            }
        came = [
            found[r["subject_id"]]
            for r in rows
            if r["object_id"] == entity_id and r["subject_id"] in found
        ]
        went = [
            found[r["object_id"]]
            for r in rows
            if r["subject_id"] == entity_id and r["object_id"] in found
        ]

        def key(e: Entity) -> tuple[str, str]:
            return (name_key(e.name), e.id)

        return sorted(came, key=key), sorted(went, key=key)

    async def set_due(
        self, guild_id: int, campaign_id: str, promise_id: str, due: str, *, source: str
    ) -> Written[Entity]:
        """The DM's free-text note on when a promise is due ("by the full moon"), kept as the
        entry's description and never parsed into a date. Empty clears it (#1674)."""
        if source != DM:
            raise MemoryRuleError("Only the DM can do that.")
        text = " ".join(due.split())
        if len(text) > DUE_MAX:
            raise MemoryRuleError(f"Keep it to {DUE_MAX} letters or fewer.")
        async with self._write(guild_id, campaign_id, source) as w:
            entity = await _entity_row(w, promise_id)
            if entity["type"] != threads_mod.PROMISE:
                raise MemoryRuleError("That is not a promise.")
            row = await w.update(
                ENTITIES, promise_id, {"description": text, **dfrom.columns(dfrom.BY_DM)}
            )
            return Written(_entity(row), w.batch)

    async def link_event(
        self,
        guild_id: int,
        campaign_id: str,
        thread_id: str,
        event_id: str,
        *,
        ends_it: bool,
        source: str,
        from_session_at: int | None = None,
    ) -> Written[Relation]:
        """An event moved a thread along (advances) or ended it (resolves). The state does not
        change by itself: the DM says so."""
        if source != DM:
            raise MemoryRuleError("Only the DM can do that.")
        async with self._write(guild_id, campaign_id, source) as w:
            fact, _flags = await self.add_relation_in(
                w, event_id, "resolves" if ends_it else "advances", thread_id, confidence=1.0,
                status=CONFIRMED, from_session_at=from_session_at,
            )  # fmt: skip
            return Written(fact, w.batch)

    # ---- standing the DM sets (#1655) ----

    async def standing_index(
        self,
        guild_id: int,
        campaign_id: str,
        session_numbers: Mapping[int, int] | None = None,
    ) -> standing.Index:
        """One in-memory copy to work standing out from, read at one moment: the confirmed
        entries, the connections the ladders climb and the current impressions and attitudes. A
        later `Index.standing(a, b)` asks the database nothing."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await _standing_index(scope, session_numbers)

    async def party(self, guild_id: int, campaign_id: str) -> Entity | None:
        async with self._read(guild_id, campaign_id) as scope:
            rows = await scope.select(ENTITIES, " AND party AND status = 'confirmed'")
        return _entity(rows[0]) if rows else None

    async def ensure_party(self, guild_id: int, campaign_id: str, *, source: str) -> Entity:
        """The campaign's party (#3954: the one entry with the `party` flag): the flagged one, or a
        group the campaign already uses for the party, flagged, or a new "The party" (the DM can
        rename it), as `party.fill` finds it. Its members are its confirmed player characters. The
        DM's own choice here also brings back one they rejected or put aside, the flagged one or
        else #3036's linked one."""
        if source != DM:
            raise MemoryRuleError("Only the DM can do that.")
        async with self._write(guild_id, campaign_id, source) as w:
            found = await party_mod.flagged(w)
            if found is not None and found["status"] != CONFIRMED:  # (the DM wants it again)
                await w.update(ENTITIES, found["id"], {"status": CONFIRMED})
            elif found is None:
                gone = sorted(
                    await w.select(
                        ENTITIES, " AND source = %s AND type = 'faction' AND status = %s",
                        [PARTY_SOURCE, REJECTED],
                    ),
                    key=lambda r: (r["created_at"], r["id"]),
                )  # fmt: skip
                if gone:  # (#3036's party, rejected: the DM's press brings it back, flagged)
                    await w.update(ENTITIES, gone[0]["id"], {"status": CONFIRMED})
            filled = await party_mod.fill(w)
            party_id = filled.party_id or await party_mod._make(w)
            row = await w.get(ENTITIES, party_id)
            if row is None:
                raise MemoryRuleError(NOT_FOUND)
            return _entity(row)

    async def party_spans(
        self, guild_id: int, campaign_id: str, entity_id: str
    ) -> list[party_record.Span]:
        """One character's stretches in the party, oldest first (#4537 slice 2a), for its card."""
        async with self._read(guild_id, campaign_id) as scope:
            return await party_record.spans(scope, [entity_id])

    async def party_and_others(self, guild_id: int, campaign_id: str) -> PartyAndOthers:
        """Who may be said to know something, for "Who knows this?" and its icons (#4537 slice
        3a, §7 and §10): the current party (id, name) in the party list's order; characters who
        left (id → (name, why)); and NPCs with a point of view (id → name). One read."""
        async with self._read(guild_id, campaign_id) as scope:
            members = await party_record.current_members(scope)
            everyone = await party_record.player_characters(scope)
            ended = {
                s.entity_id: s.ended or "left"
                for s in await party_record.spans(scope, everyone)
                if not s.open
            }
            views = await scope.select(PERSPECTIVES, " AND kind = 'npc' AND entity_id IS NOT NULL")
            npc_ids = [str(v["entity_id"]) for v in views]
            ids = sorted({*members, *everyone, *npc_ids})
            rows = await scope.select(
                ENTITIES, " AND id = ANY(%s) AND status = 'confirmed' AND merged_into IS NULL",
                [ids],
            )  # fmt: skip
            names = {str(r["id"]): str(r["name"]) for r in rows}
        party = [(i, names[i]) for i in members if i in names]
        inside = set(members)
        left = {
            i: (names[i], ended.get(i, "left")) for i in everyone if i not in inside and i in names
        }
        npcs = {i: names[i] for i in npc_ids if i in names and i not in inside and i not in left}
        return PartyAndOthers(party, left, npcs)

    async def members_at(self, guild_id: int, campaign_id: str, at: int) -> list[str]:
        """The party as it was at the session that started at `at` (`party_record.session_members`,
        #4537 slice 3b, with ruling E's imported history): what is read to the whole table about
        that session is for them (§8)."""
        async with self._read(guild_id, campaign_id) as scope:
            return await party_record.session_members(scope, at)

    async def party_at_session(self, guild_id: int, campaign_id: str, at: int) -> PartyAtSession:
        """The party at the session that started at `at` and what it knows, read once in one
        snapshot (#4877): a recap stage takes both from here, so a join or a leave while it is
        being built can't split its list of player characters from the names it may use."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            members = await party_record.session_members(scope, at)
            seen = await gate.visible_to(scope, gate.Viewer.party_at(members))
            return PartyAtSession(tuple(members), seen)

    async def visible_to_party_at(self, guild_id: int, campaign_id: str, at: int) -> gate.Visible:
        """What the party at `at` knows, the party and its knowledge read in one snapshot so a
        join or a leave between the two can't mismatch them (#4537 slice 3b)."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            members = await party_record.session_members(scope, at)
            return await gate.visible_to(scope, gate.Viewer.party_at(members))

    async def current_party(self, guild_id: int, campaign_id: str) -> list[str]:
        """THE current party (`party_record.current_members`, #4537): entry ids, oldest first."""
        async with self._read(guild_id, campaign_id) as scope:
            return await party_record.current_members(scope)

    async def leave_party(
        self, guild_id: int, campaign_id: str, entity_id: str, ended: str
    ) -> Written[party_record.Span]:
        """ "Has left the party" (#4537 slice 2a, §6): the DM closes the character's stretch, why in
        one word (`party_record.ENDED`). One change, one Undo; every row the character holds stays.
        Refused (`MemoryRuleError`) for a character not in the party now, or a word not offered."""
        async with self._write(guild_id, campaign_id, DM) as w:
            return Written(await _leave_in(w, entity_id, ended), w.batch)

    # The goodbye and death questions (#4537 slice 6a, §4 "Readers only suggest"; Supervisor's
    # ruling on slice 6): "Okthandom is marked dead. Mark Okthandom as no longer in the party?"
    # "Left the party" closes the stretch with the card's own call (`leave_party`), in the same
    # change; "Still in the party" writes nothing and answers the question. Nothing else ever
    # closes a stretch (§11).

    async def staying_questions_to_send(
        self, guild_id: int, campaign_id: str
    ) -> list[join_questions_mod.Question]:
        """Claim the goodbye and death questions not sent yet (one kind per message), none while
        one of the campaign's sessions is running. Give them back with `unclaim_join_questions`."""
        async with self._db.guild(guild_id) as conn:
            return await join_questions_mod.claim(
                conn, guild_id, campaign_id, int(self._clock()), join_questions_mod.STAYING
            )

    async def staying_question_groups_waiting(self, guild_id: int, campaign_id: str) -> list[str]:
        """The sent goodbye and death questions still unanswered (❓ Questions for you)."""
        async with self._db.guild(guild_id) as conn:
            return await join_questions_mod.waiting_groups(
                conn, guild_id, campaign_id, join_questions_mod.STAYING
            )

    async def staying_questions_waiting(
        self, guild_id: int, campaign_id: str
    ) -> tuple[int, int | None]:
        """How many goodbye and death questions wait for the DM, and since when."""
        async with self._db.guild(guild_id) as conn:
            return await join_questions_mod.count_waiting(
                conn, guild_id, campaign_id, join_questions_mod.STAYING
            )

    async def staying_answer_left(
        self, guild_id: int, campaign_id: str, entity_id: str
    ) -> Written[party_record.Span]:
        """ "Left the party" on a goodbye or death question: the card's own call (`leave_party`),
        so one change and one Undo, and the question is answered in it (its Undo asks again). Why
        it ended is the question's own: "died" for a death, "left" for a goodbye (the card can
        say otherwise later). `AlreadyAnswered` when none still waits for this character."""
        async with self._write(guild_id, campaign_id, DM) as w:
            # (one write, the question locked first: a "Still in the party" pressed by another DM
            # meanwhile wins or waits, never both, #4537 6a review)
            cur = await w.conn.execute(
                "SELECT kind FROM memory_join_questions WHERE guild_id = %s AND campaign_id = %s"
                " AND entity_id = %s AND status = 'waiting' AND kind IN ('leave', 'died')"
                " FOR UPDATE",
                (*w.ids, entity_id),
            )
            row = await cur.fetchone()
            if row is None:
                raise join_questions_mod.AlreadyAnswered("Another DM already answered this.")
            ended = "died" if row["kind"] == join_questions_mod.DIED else "left"
            return Written(await _leave_in(w, entity_id, ended), w.batch)

    async def staying_group_for(
        self, guild_id: int, campaign_id: str, entity_id: str
    ) -> str | None:
        """The message (group) this character's latest sent goodbye or death question went in, so
        an answer can redraw that message with the characters still waiting on it."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT group_id FROM memory_join_questions WHERE guild_id = %s"
                " AND campaign_id = %s AND entity_id = %s AND kind IN ('leave', 'died')"
                " AND group_id IS NOT NULL ORDER BY created_at DESC, id LIMIT 1",
                (guild_id, campaign_id, entity_id),
            )
            row = await cur.fetchone()
            return None if row is None else str(row["group_id"])

    async def staying_answered_since(
        self, guild_id: int, campaign_id: str, entity_id: str, since: int
    ) -> bool:
        """Whether a goodbye or death question about this character was answered at or after
        `since` (a message's send time, in seconds; #4908), on a question sent no later than that
        message (an answer to a later question is another message's). A press on a message whose
        question is gone without one was removed by a forget ("Stop recording me", a deleted
        transcript), not answered by another DM."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT 1 FROM memory_join_questions WHERE guild_id = %s AND campaign_id = %s"
                " AND entity_id = %s AND kind IN ('leave', 'died') AND status IN ('left', 'stays')"
                " AND answered_at >= %s AND (sent_at IS NULL OR sent_at <= %s) LIMIT 1",
                (guild_id, campaign_id, entity_id, since, since),
            )
            return await cur.fetchone() is not None

    async def staying_answer_stays(self, guild_id: int, campaign_id: str, entity_id: str) -> None:
        """ "Still in the party": nothing is written but the answer, so the same goodbye or death
        isn't asked again. `AlreadyAnswered` when none still waits for this character."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "UPDATE memory_join_questions SET status = 'stays', answered_at = %s"
                " WHERE guild_id = %s AND campaign_id = %s AND entity_id = %s"
                " AND status = 'waiting' AND kind IN ('leave', 'died') RETURNING id",
                (int(self._clock()), guild_id, campaign_id, entity_id),
            )
            if await cur.fetchone() is None:
                raise join_questions_mod.AlreadyAnswered("Another DM already answered this.")

    async def ask_goodbyes(
        self,
        guild_id: int,
        campaign_id: str,
        goodbyes: Sequence[tuple[str, Sequence[int]]],
        session_id: str,
    ) -> int:
        """Goodbyes heard in a session (#4537 slice 6b): one `leave` question for each character,
        with who said it (ids only), asked only of a character in the party now (read in the same
        transaction) and never twice for one session (`join_questions.ask_heard`). It is sent
        after play like the others. Nothing closes a stretch here (§11). Written only while the
        session is there and everyone it cites still has lines in it and is still recorded, read
        under the session's row lock first (the lock order "Delete my transcripts" and a stop
        take), as the language questions are (#4745): the reader's consent check was several
        awaits ago, and a forget in between must not be outrun. Returns how many were asked."""
        from dmbot.memory.trait_offers import still_there

        if not goodbyes:
            return 0
        async with self._db.guild(guild_id) as conn:
            there = await still_there(conn, guild_id, campaign_id, session_id)
            if there is None:
                return 0
            scope = Scope(conn, guild_id, campaign_id, 0)  # (the version is not read here)
            members = set(await party_record.current_members(scope))
            now = int(self._clock())
            asked = 0
            for entity_id, speakers in goodbyes:
                if not set(speakers) <= there:
                    continue
                if entity_id in members and await join_questions_mod.ask_heard(
                    scope, entity_id, speakers, session_id, now
                ):
                    asked += 1
            return asked

    async def back_in_party(
        self, guild_id: int, campaign_id: str, entity_id: str
    ) -> Written[tuple[party_record.Span, str | None]]:
        """ "Back in the party" (#4537 slice 4a, §6): the DM opens a new stretch for a character
        who left, from the running session's start or now, as for a join. One change, one Undo.
        Every row from before stays; what happened while away is the DM's to answer, asked as a
        join is (`knowers.catch_up_returner`). With the stretch, the kind of the question that now
        waits for the character: BACK, JOIN (one who left before their own join question was
        answered keeps it: it already covers the time away), or None (nothing asked). Refused
        (`MemoryRuleError`) for a character in the party now, or not a confirmed player
        character."""
        async with self._write(guild_id, campaign_id, DM) as w:
            if entity_id not in await party_record.player_characters(w):
                raise MemoryRuleError("That character isn't a player character.")
            try:
                span = await party_record.open_span(w, entity_id)
            except party_record.PartyError as exc:
                raise MemoryRuleError(str(exc)) from exc
            if span is None:
                raise MemoryRuleError("That character is in the party now.")
            await knowers.catch_up_returner(w, entity_id)
            cur = await w.conn.execute(
                "SELECT kind FROM memory_join_questions WHERE guild_id = %s AND campaign_id = %s"
                " AND entity_id = %s AND status = 'waiting' AND kind IN ('join', 'back')",
                (*w.ids, entity_id),
            )
            row = await cur.fetchone()
            return Written((span, None if row is None else str(row["kind"])), w.batch)

    # The join question (#4537 slice 2b, §5; `memory/join_questions.py`). The answers are the
    # DM's: "Only what everyone knows" writes nothing, "What the party knows" and "From the first
    # session" copy what the party knows in one change with its Undo. Answering again is refused
    # (`AlreadyAnswered`), except "What the party knows" after "Only what everyone knows".

    async def join_questions_to_send(
        self, guild_id: int, campaign_id: str
    ) -> list[join_questions_mod.Question]:
        """Claim the join questions not sent yet, to send as one message, with none taken while
        one of the campaign's sessions is running. Give them back with `unclaim_join_questions`
        when no DM could be reached."""
        async with self._db.guild(guild_id) as conn:
            return await join_questions_mod.claim(conn, guild_id, campaign_id, int(self._clock()))

    async def unclaim_join_questions(self, guild_id: int, campaign_id: str, group_id: str) -> None:
        async with self._db.guild(guild_id) as conn:
            await join_questions_mod.unclaim(conn, guild_id, campaign_id, group_id)

    async def join_question_group(
        self, guild_id: int, campaign_id: str, group_id: str
    ) -> list[join_questions_mod.Question]:
        async with self._db.guild(guild_id) as conn:
            return await join_questions_mod.group(conn, guild_id, campaign_id, group_id)

    async def join_question_groups_waiting(self, guild_id: int, campaign_id: str) -> list[str]:
        """The sent join questions still unanswered (❓ Questions for you), oldest first."""
        async with self._db.guild(guild_id) as conn:
            return await join_questions_mod.waiting_groups(conn, guild_id, campaign_id)

    async def join_questions_waiting(
        self, guild_id: int, campaign_id: str
    ) -> tuple[int, int | None]:
        """How many characters wait for the DM's join answer, and since when."""
        async with self._db.guild(guild_id) as conn:
            return await join_questions_mod.count_waiting(conn, guild_id, campaign_id)

    async def party_known_count(
        self, guild_id: int, campaign_id: str, entity_ids: Sequence[str]
    ) -> int:
        """How many things "What the party knows" would give these characters now."""
        async with self._read(guild_id, campaign_id) as scope:
            return await knowers.party_known_count(scope, entity_ids)

    async def join_question_waiting_for(
        self, guild_id: int, campaign_id: str, entity_id: str
    ) -> bool:
        """Whether this character has a join question waiting (the since-when prompt's test)."""
        async with self._db.guild(guild_id) as conn:
            return await join_questions_mod.waiting_for(conn, guild_id, campaign_id, entity_id)

    async def join_answer_everyone(
        self, guild_id: int, campaign_id: str, group_id: str
    ) -> list[join_questions_mod.Question]:
        """ "Only what everyone knows": nothing is written. Returns the questions it answered;
        `AlreadyAnswered` when none was still waiting."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "UPDATE memory_join_questions SET status = 'everyone', answered_at = %s"
                " WHERE guild_id = %s AND campaign_id = %s AND group_id = %s"
                " AND kind IN ('join', 'back')"  # (never a goodbye or death message, 0570)
                f" AND status = 'waiting' RETURNING {join_questions_mod._COLUMNS}",
                (int(self._clock()), guild_id, campaign_id, group_id),
            )
            done = [join_questions_mod._question(r) for r in await cur.fetchall()]
        if not done:
            raise join_questions_mod.AlreadyAnswered("Another DM already answered this.")
        return done

    async def join_answer_party(
        self, guild_id: int, campaign_id: str, group_id: str
    ) -> Written[int]:
        """ "What the party knows": the characters of this message who are still in the party are
        given what every other current member knows (`knowers.inherit_table_rows`), one change,
        one Undo. Allowed after "Only what everyone knows"; `AlreadyAnswered` once copied. When
        there was nothing to copy the question is left as it was, so it can be answered again once
        the party knows something."""
        async with self._write(guild_id, campaign_id, DM) as w:
            cur = await w.conn.execute(
                "SELECT id, entity_id FROM memory_join_questions WHERE guild_id = %s"
                " AND campaign_id = %s AND group_id = %s AND kind IN ('join', 'back')"
                " AND status IN ('waiting', 'everyone', 'chosen')"  # (after picks: the rest, 4c)
                " ORDER BY created_at, id FOR UPDATE",
                (*w.ids, group_id),
            )
            rows = await cur.fetchall()
            if not rows:
                raise join_questions_mod.AlreadyAnswered("Another DM already answered this.")
            given = await knowers.inherit_table_rows(w, [str(r["entity_id"]) for r in rows])
            if given and w.batch is not None:
                await w.conn.execute(
                    "UPDATE memory_join_questions SET status = 'party', answered_at = %s,"
                    " answered_batch = %s WHERE guild_id = %s AND campaign_id = %s"
                    " AND id = ANY(%s)",
                    (w.now, w.batch, *w.ids, [str(r["id"]) for r in rows]),
                )
            return Written(given, w.batch)

    async def join_from_first_session(
        self, guild_id: int, campaign_id: str, entity_id: str
    ) -> Written[int]:
        """ "From the first session" (Supervisor's ruling B on #4537): the character was at the
        table all along, so the stretch is dated from the campaign's first session and, in the
        same change (one Undo), the character is given what the party knows; a join question
        still waiting is answered by it. Refused (`MemoryRuleError`) with no session yet or for a
        character not in the party."""
        async with self._write(guild_id, campaign_id, DM) as w:
            first = await party_record.first_session_start(w)
            if first is None:
                raise MemoryRuleError("This campaign has no sessions yet.")
            try:
                await party_record.move_start(w, entity_id, first)
            except party_record.PartyError as exc:
                raise MemoryRuleError(str(exc)) from exc
            given = await knowers.inherit_table_rows(w, [entity_id])
            # (the stretch moved, so the change has its number: its Undo makes this wait again,
            # still unsent if it was, so it is sent as the DM is then told)
            await w.conn.execute(
                "UPDATE memory_join_questions SET status = 'first', answered_at = %s,"
                " answered_batch = %s WHERE guild_id = %s AND campaign_id = %s"
                " AND entity_id = %s AND status = 'waiting' AND kind IN ('join', 'back')",
                (w.now, w.batch, *w.ids, entity_id),
            )
            return Written(given, w.batch)

    async def tell_choices(
        self, guild_id: int, campaign_id: str, entity_id: str
    ) -> list[tuple[str, str, int]]:
        """ "Tell Mira" on this entry's card (#4537 slice 4b, §5): each current member who lacks
        something on it that the other members know (`knowers.tell_counts`), as (id, name, how
        many) in the party list's order. One snapshot, every row read once, for a card's draw."""
        async with self._read(guild_id, campaign_id) as scope:
            only = await knowers.card_statements(scope, entity_id)
            counts = await knowers.tell_counts(scope, only)
            if not counts:
                return []
            names = {
                str(e["id"]): str(e["name"])
                for e in await scope.select(ENTITIES, " AND id = ANY(%s)", [sorted(counts)])
            }
            order = await party_record.current_members(scope)
            return [(m, names[m], counts[m]) for m in order if m in counts and m in names]

    async def tell_member(
        self, guild_id: int, campaign_id: str, member_id: str, entity_id: str
    ) -> Written[int]:
        """ "Tell Mira": the member is given everything on this entry's card that all the other
        current members know (`knowers.tell_member`), one change with one Undo. 0 (and no change)
        when nothing is left to tell; `MemoryRuleError` for one not in the party now."""
        async with self._write(guild_id, campaign_id, DM) as w:
            if member_id not in await party_record.current_members(w):
                raise MemoryRuleError("That character isn't in the party now.")
            told = await knowers.tell_member(w, member_id, entity_id)
            return Written(told, w.batch if told else None)

    # "Let me choose" (#4537 slice 4c, §5; Supervisor's ruling G on #4537): the question's
    # characters are caught up one session or one story thread at a time, each pick its own change
    # with its own Undo. The first pick answers the question ("chosen", 0558); later ones only add.

    async def _choosing(self, w: Scope, group_id: str, *, lock: bool = False) -> list[str]:
        """The characters of one sent question still to catch up (in the party now). `lock`: a
        pick holds the question's rows, so an Undo of the join or another answer waits for it
        (and then finds nothing to give)."""
        cur = await w.conn.execute(
            "SELECT entity_id FROM memory_join_questions WHERE guild_id = %s AND campaign_id = %s"
            " AND group_id = %s AND kind IN ('join', 'back')"
            " AND status IN ('waiting', 'everyone', 'chosen')"
            " ORDER BY created_at, id" + (" FOR UPDATE" if lock else ""),
            (*w.ids, group_id),
        )
        party = set(await party_record.current_members(w))
        return [str(r["entity_id"]) for r in await cur.fetchall() if str(r["entity_id"]) in party]

    async def join_choices(self, guild_id: int, campaign_id: str, group_id: str) -> JoinChoices:
        """The "Let me choose" page: the question's characters, and the sessions and story threads
        with something to give them, each with how many things for each character. Sessions newest
        first (the last `CHOICES_MAX`); story threads with the most to give first."""
        async with self._read(guild_id, campaign_id) as scope:
            members = await self._choosing(scope, group_id)
            if not members:
                return JoinChoices([], [], [], 0, 0, False)
            cur = await scope.conn.execute(
                "SELECT started_at, number FROM (SELECT started_at, id, line_count,"
                " row_number() OVER (ORDER BY started_at, id) AS number FROM transcript_sessions"
                " WHERE guild_id = %s AND campaign_id = %s"
                " AND (line_count > 0 OR transcripts_deleted_at IS NOT NULL)) AS s"
                " WHERE line_count > 0 ORDER BY started_at DESC, id DESC",
                scope.ids,
            )
            numbers = {int(r["started_at"]): int(r["number"]) for r in await cur.fetchall()}
            nobody = not await knowers.caught_up_others(scope, members)
            groups: dict[str, Mapping[str, Collection[str]]] = {}
            for at, only in (await knowers.sessions_statements(scope, list(numbers))).items():
                groups[f"s{at}"] = only
            threads = {
                str(e["id"]): str(e["name"])
                for e in await scope.select(
                    ENTITIES, " AND type = ANY(%s) AND status = %s", [list(THREAD_TYPES), CONFIRMED]
                )
            }
            for tid, only in (await knowers.cards_statements(scope, list(threads))).items():
                groups[f"t{tid}"] = only
            counts = await knowers.choose_counts(scope, members, groups)
        sessions = [
            (at, numbers[at], counts[f"s{at}"]) for at in numbers if f"s{at}" in counts
        ]  # (newest first)
        stories = sorted(
            ((t, threads[t], counts[f"t{t}"]) for t in threads if f"t{t}" in counts),
            key=lambda x: (-sum(x[2].values()), x[1].casefold()),
        )
        return JoinChoices(
            members, sessions[:CHOICES_MAX], stories[:CHOICES_MAX], len(sessions), len(stories),
            nobody,
        )  # fmt: skip

    async def session_number(self, guild_id: int, campaign_id: str, started_at: int) -> int | None:
        """A session's number as the transcripts count them (a deleted one keeps its place)."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT number FROM (SELECT started_at, row_number() OVER (ORDER BY started_at, id)"
                " AS number FROM transcript_sessions WHERE guild_id = %s AND campaign_id = %s"
                " AND (line_count > 0 OR transcripts_deleted_at IS NOT NULL)) AS s"
                " WHERE started_at = %s LIMIT 1",
                (guild_id, campaign_id, started_at),
            )
            row = await cur.fetchone()
        return None if row is None else int(row["number"])

    async def join_choose(
        self,
        guild_id: int,
        campaign_id: str,
        group_id: str,
        *,
        session_at: int | None = None,
        thread_id: str | None = None,
    ) -> Written[tuple[dict[str, int], bool]]:
        """One "Let me choose" pick (a session's start, or a story thread): each of the question's
        characters is given what the rest of the party knows from it, one change with one Undo.
        Returns how many things each was given, and whether this pick answered the question (its
        Undo then makes it wait again). Nothing given: no change. `AlreadyAnswered` when the
        question has been answered otherwise ("What the party knows") or has no one left."""
        async with self._write(guild_id, campaign_id, DM) as w:
            members = await self._choosing(w, group_id, lock=True)
            if not members:
                raise join_questions_mod.AlreadyAnswered("Another DM already answered this.")
            if session_at is not None:
                only = await knowers.session_statements(w, session_at)
            elif thread_id is not None:
                only = await knowers.card_statements(w, thread_id)
            else:
                raise MemoryRuleError("Pick a session or a story thread.")
            told = await knowers.choose_write(w, members, only)
            first = False
            if told and w.batch is not None:
                # (only a question still waiting is answered by a pick: after "Only what everyone
                # knows" a pick only adds, so its Undo leaves that answer as it was)
                cur = await w.conn.execute(
                    "UPDATE memory_join_questions SET status = 'chosen', answered_at = %s,"
                    " answered_batch = %s WHERE guild_id = %s AND campaign_id = %s"
                    " AND group_id = %s AND status = 'waiting' RETURNING id",
                    (w.now, w.batch, *w.ids, group_id),
                )
                first = bool(await cur.fetchall())
                await w.conn.execute(
                    "UPDATE memory_join_questions SET pick_batches = pick_batches || %s::bigint"
                    " WHERE guild_id = %s AND campaign_id = %s AND group_id = %s"
                    " AND status IN ('waiting', 'everyone', 'chosen')",
                    (w.batch, *w.ids, group_id),
                )
            return Written((told, first), w.batch if told else None)

    async def join_from_session(
        self, guild_id: int, campaign_id: str, entity_id: str, started_at: int
    ) -> Written[party_record.Span]:
        """ "Or pick a session…" with a later session: the stretch is dated from that session's
        start (one change, one Undo). Sessions were missed, so the join question stands."""
        async with self._write(guild_id, campaign_id, DM) as w:
            try:
                span = await party_record.move_start(w, entity_id, started_at)
            except party_record.PartyError as exc:
                raise MemoryRuleError(str(exc)) from exc
            return Written(span, w.batch)

    async def make_party(self, guild_id: int, campaign_id: str) -> party_mod.Filled:
        """The party of a campaign (#3954): made with every new campaign, and once for each
        campaign that has none (the fill at the bot's start). The DM's write, one change (one
        Undo); nothing is written when it is there already. Counts the knower rows a party entry
        holds (Supervisor's ruling: the count first, then a follow-up turns them into the member
        characters' own rows)."""
        async with self._write(guild_id, campaign_id, DM) as w:
            filled = await party_mod.fill(w)
            held = 0
            if filled.party_id is not None:
                cur = await w.conn.execute(
                    "SELECT (SELECT count(*) FROM memory_knowers k WHERE k.guild_id = p.guild_id"
                    "  AND k.campaign_id = p.campaign_id AND k.perspective_id = p.id)"
                    " + (SELECT count(*) FROM memory_alias_knowers a WHERE a.guild_id = p.guild_id"
                    "  AND a.campaign_id = p.campaign_id AND a.perspective_id = p.id) AS n"
                    " FROM memory_perspectives p WHERE p.guild_id = %s AND p.campaign_id = %s"
                    " AND p.entity_id = %s",
                    (guild_id, campaign_id, filled.party_id),
                )
                row = await cur.fetchone()
                held = int(row["n"]) if row else 0
                ended = await party_mod.closed_beside_another(w, filled.party_id)
            else:
                ended = 0
            return party_mod.Filled(filled.step, filled.party_id, held, filled.both, ended)

    async def add_deed(
        self,
        guild_id: int,
        campaign_id: str,
        doer_id: str,
        text: str,
        viewer_ids: Sequence[str],
        effect: str,
        *,
        source: str,
        from_session_at: int | None = None,
        kind: str = "",
        heard_from: Sequence[int] | None = None,
    ) -> Written[Entity]:
        """The DM records a deed (#1732): something a player character or the party did that
        mattered to up to five NPCs, groups or places, and how it landed (`DEED_EFFECTS`). One
        change, so one Undo takes all of it back. The deed is an entry of its own (the words are
        its description), joined to the doer by `did` and to each one it mattered to by `affected`
        with the effect as the detail. `kind` (#3236): one of `DEED_KINDS` or empty, kept in the
        doer's connection for the story graph's summary. Only the DM, and nothing here reads
        speech."""
        if source != DM:
            raise MemoryRuleError("Only the DM can record a deed.")
        try:
            words = clean_text(text, DEED_TEXT_MAX)
        except MemoryRuleError:
            raise MemoryRuleError(
                f"Say what happened in at most {DEED_TEXT_MAX} characters."
            ) from None
        if effect not in standing.DEED_SCORE:
            raise MemoryRuleError("Pick how it landed.")
        if kind and kind not in DEED_KINDS:
            raise MemoryRuleError("Pick what kind of deed it was, or none.")
        wanted = list(dict.fromkeys(viewer_ids))
        if not wanted or len(wanted) > DEED_VIEWERS_MAX:
            raise MemoryRuleError(f"Pick one to {DEED_VIEWERS_MAX} it mattered to.")
        _check_span(from_session_at, None)
        async with self._write(guild_id, campaign_id, source) as w:
            doer = await _entity_row(w, doer_id)
            if doer["status"] != CONFIRMED or not (
                doer["party"] or doer["role"] == PLAYER_CHARACTER
            ):
                raise MemoryRuleError(ONLY_PLAYERS_DO)
            for viewer_id in wanted:
                viewer = await _entity_row(w, viewer_id)
                npc = viewer["type"] == "character" and viewer["role"] != PLAYER_CHARACTER
                if (
                    viewer["status"] != CONFIRMED
                    or viewer_id == doer_id
                    or viewer["party"]
                    or not (npc or viewer["type"] in ("faction", "place"))
                ):
                    raise MemoryRuleError(ONLY_THESE_MATTER)
            row = await w.insert(
                ENTITIES,
                {
                    "id": new_id(), "type": DEED, "name": words[:DEED_NAME_MAX],
                    "description": words, "status": CONFIRMED, "merged_into": None,
                    # (#5333: `heard_from`, a reading's speakers when the words are theirs;
                    # otherwise the DM's own words when the DM wrote it)
                    **dfrom.columns(
                        dfrom.heard_or_unknown(heard_from) if heard_from is not None
                        else dfrom.BY_DM if source == DM else None
                    ),
                    "source": source, "created_at": w.now, "played_by": None, "role": None,
                    "needs_look": False, "unique_item": None, "audience_limited": False,
                    "party": False,
                },
            )  # fmt: skip
            # No alias on purpose: a deed's words are not a name anyone says, so nothing at the
            # table can match it (and no word in it hides a real name, like Brindle).
            if from_session_at is None:
                # No session running: the newest one names were heard in, so a deed recorded
                # between sessions still fades like the rest.
                cur = await w.conn.execute(
                    "SELECT max(session_started_at) AS at FROM memory_heard"
                    " WHERE guild_id = %s AND campaign_id = %s",
                    w.ids,
                )
                newest = await cur.fetchone()
                from_session_at = (
                    None if newest is None or newest["at"] is None else int(newest["at"])
                )
            # Both connections are secret (the DM's alone), on top of the deed being hidden.
            await self.add_relation_in(
                w, doer_id, DID, row["id"], confidence=1.0, status=CONFIRMED, secret=True,
                from_session_at=from_session_at, detail=kind,
            )  # fmt: skip
            for viewer_id in wanted:
                await self.add_relation_in(
                    w, row["id"], AFFECTED, viewer_id, confidence=1.0, status=CONFIRMED,
                    detail=effect, from_session_at=from_session_at, secret=True,
                )  # fmt: skip
            return Written(_entity(row), w.batch)

    async def set_impression(
        self,
        guild_id: int,
        campaign_id: str,
        viewer_id: str,
        subject_id: str,
        step: str,
        *,
        source: str,
        from_session_at: int | None = None,
    ) -> Written[Opinion]:
        """The DM says how a viewer (an NPC, a group or a place) feels about a subject (a
        character, the party, a group or a people): one of the five steps, saved as a dated
        impression. The one before it for the pair is closed, not changed, so the history stays."""
        return await self._set_opinion(
            guild_id, campaign_id, viewer_id, subject_id, step, source, from_session_at, False
        )

    async def add_feeling(
        self,
        guild_id: int,
        campaign_id: str,
        viewer_id: str,
        subject_id: str,
        score: int,
    ) -> int | None:
        """How a viewer feels about a subject, from a connection the DM kept ("knows (hostile)",
        #3175): a dated impression from the story, of weight `standing.FEELING_WEIGHT`. It never
        takes the DM's word's place: a standing the DM set for the pair stays as it is, and one from
        the story is closed (the history stays) and replaced. Nothing is written, and None comes
        back, when the ends cannot hold a standing (a place as the one judged, a person at the
        table), a DM's word is there, or the pair already says so. Returns the change-log batch,
        for Undo."""
        if viewer_id == subject_id or not -100 <= score <= 100:
            return None
        async with self._write(guild_id, campaign_id, BACKGROUND_SOURCE) as w:
            a = await _entity_row(w, viewer_id)
            b = await _entity_row(w, subject_id)
            if (
                a["type"] not in STANDING_VIEWERS
                or b["type"] not in STANDING_SUBJECTS
                or "person" in (a["type"], b["type"])
            ):
                return None
            old = await w.select(
                IMPRESSIONS, " AND viewer_id = %s AND subject_id = %s AND closed_at IS NULL",
                [viewer_id, subject_id],
            )  # fmt: skip
            if any(r["source"] == DM for r in old):
                return None  # the DM's word is there: it always wins
            if any(r["score"] == score and r["weight"] == standing.FEELING_WEIGHT for r in old):
                return None  # already so
            for row in old:
                await w.update(IMPRESSIONS, row["id"], {"closed_at": w.now})
            await w.insert(
                IMPRESSIONS,
                {
                    "id": new_id(), "viewer_id": viewer_id, "subject_id": subject_id,
                    "score": score, "weight": standing.FEELING_WEIGHT,
                    "source": BACKGROUND_SOURCE, "from_session_at": None,
                    "created_at": w.now, "closed_at": None,
                },
            )  # fmt: skip
            return w.batch

    async def set_attitude(
        self,
        guild_id: int,
        campaign_id: str,
        holder_id: str,
        people_id: str,
        step: str,
        *,
        source: str,
        from_session_at: int | None = None,
    ) -> Written[Opinion]:
        """The DM says how a group or place feels about a whole people (Bryn Shander distrusts
        tabaxi): dated, with the history kept."""
        return await self._set_opinion(
            guild_id, campaign_id, holder_id, people_id, step, source, from_session_at, True
        )

    async def _set_opinion(
        self,
        guild_id: int,
        campaign_id: str,
        holder_id: str,
        target_id: str,
        step: str,
        source: str,
        from_session_at: int | None,
        attitude: bool,
    ) -> Written[Opinion]:
        if source != DM:
            raise MemoryRuleError("Only the DM can set that.")
        if step not in standing.SCORE_OF:
            raise MemoryRuleError("Pick one of the five: " + ", ".join(standing.STEPS) + ".")
        if holder_id == target_id:
            raise MemoryRuleError("That needs two different names.")
        table = ATTITUDES if attitude else IMPRESSIONS
        held, aimed = ("holder_id", "toward_id") if attitude else ("viewer_id", "subject_id")
        async with self._write(guild_id, campaign_id, source) as w:
            a = await _entity_row(w, holder_id)
            b = await _entity_row(w, target_id)
            kinds = (a["type"], b["type"])
            if attitude:
                if a["type"] not in ("faction", "place") or b["type"] != "people":
                    raise MemoryRuleError(ATTITUDE_BETWEEN)
            elif a["type"] not in STANDING_VIEWERS or b["type"] not in STANDING_SUBJECTS:
                raise MemoryRuleError(STANDING_BETWEEN)
            if "person" in kinds:
                raise MemoryRuleError(STANDING_BETWEEN)
            score = standing.SCORE_OF[step]
            old = await w.select(
                table, f" AND {held} = %s AND {aimed} = %s AND closed_at IS NULL",
                [holder_id, target_id],
            )  # fmt: skip
            if old and old[0]["score"] == score and old[0]["weight"] == standing.DM_WEIGHT:
                return Written(_opinion(old[0], attitude), w.batch)  # already so
            for row in old:
                await w.update(table, row["id"], {"closed_at": w.now})
            made = await w.insert(
                table,
                {
                    "id": new_id(), held: holder_id, aimed: target_id, "score": score,
                    "weight": standing.DM_WEIGHT, "source": source,
                    "from_session_at": from_session_at, "created_at": w.now, "closed_at": None,
                },
            )  # fmt: skip
            return Written(_opinion(made, attitude), w.batch)

    async def opinion_history(
        self, guild_id: int, campaign_id: str, holder_id: str, target_id: str, *, attitude: bool
    ) -> list[Opinion]:
        """Every impression (or attitude) for a pair, oldest first, the current one last."""
        table = ATTITUDES if attitude else IMPRESSIONS
        held, aimed = ("holder_id", "toward_id") if attitude else ("viewer_id", "subject_id")
        async with self._read(guild_id, campaign_id) as scope:
            rows = await scope.select(
                table,
                f" AND {held} = %s AND {aimed} = %s"
                " ORDER BY created_at, COALESCE(closed_at, 9223372036854775807), id",
                [holder_id, target_id],
            )  # fmt: skip
        return [_opinion(r, attitude) for r in rows]

    async def dm_line_scores(
        self, guild_id: int, campaign_id: str, entity_id: str
    ) -> dict[tuple[str, str], int]:
        """The DM's open impressions that touch one entry, (viewer, subject) to score, for the
        `knows` lines on its card (#3642, `standing.dm_line_word`). Only the DM's own: a standing
        from the story never replaces a line's word. For a DM's screen only."""
        async with self._read(guild_id, campaign_id) as scope:
            rows = await scope.select(
                IMPRESSIONS,
                " AND closed_at IS NULL AND source = %s AND %s IN (viewer_id, subject_id)",
                [DM, entity_id],
            )  # fmt: skip
        return {(str(r["viewer_id"]), str(r["subject_id"])): int(r["score"]) for r in rows}

    async def isolated_rows(
        self, guild_id: int, campaign_id: str
    ) -> tuple[list[isolated_mod.Entry], list[isolated_mod.Link]]:
        """The rows the graph clean-up's rule reads (#3740, `memory/isolated.py`), in one snapshot:
        see `isolated_rows_in`."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await isolated_rows_in(scope)

    async def isolated_count(self, guild_id: int, campaign_id: str) -> int:
        """How many characters and groups no chain links to the party (#3740), for the Discord DM
        screen's count (CloudDev wires it). The same rule as the website's page."""
        return len(isolated_mod.isolated_ids(*await self.isolated_rows(guild_id, campaign_id)))

    async def find_or_add_people(
        self, guild_id: int, campaign_id: str, name: str, *, source: str
    ) -> Entity:
        """The `people` entry called this, made on the spot if there is none (Set attitude…):
        found and made in one write, so two quick presses make one. A waiting one is confirmed,
        since the DM is the one naming it."""
        if source != DM:
            raise MemoryRuleError("Only the DM can do that.")
        check_named("people", name)
        name = clean_text(name)
        async with self._write(guild_id, campaign_id, source) as w:
            key = name_key(name)
            for r in await w.select(
                ENTITIES, " AND type = 'people' AND status IN ('proposed', 'confirmed')"
            ):
                if name_key(r["name"]) == key:
                    if r["status"] != CONFIRMED:
                        r = await w.update(ENTITIES, r["id"], {"status": CONFIRMED})
                    return _entity(r)
            row = await w.insert(
                ENTITIES,
                {
                    "id": new_id(), "type": "people", "name": name, "description": "",
                    "status": CONFIRMED, "merged_into": None, "source": source,
                    "created_at": w.now, "played_by": None, "role": None, "needs_look": False,
                    "unique_item": None, "audience_limited": False, "party": False,
                },
            )  # fmt: skip
            await w.insert(ALIASES, _new_alias(w, row["id"], name, "full", CONFIRMED, False, None))
            return _entity(row)

    # ---- a person the story describes but never names (#2790) ----

    async def add_unnamed(
        self,
        guild_id: int,
        campaign_id: str,
        *,
        what: str,
        anchor_id: str | None = None,
        role: str | None = None,
        details: str = "",
        read: dict[str, str] | None = None,
        seen_at: int | None = None,
        kind: str = "character",
    ) -> UnnamedAdded:
        """The unnamed person a stated relationship needs ("Ken's sister", "a hooded figure"):
        a proposed character with no alias, so no name match can find it.

        The same person is found again, not made twice: with an `anchor_id`, one with the same
        anchor, relationship and word (a second "Ken's sister"; "his other sister" is another
        word, so another person). With no anchor only `read` (this read's own record, key to entry
        id, which the caller keeps) joins them: two hooded figures a month apart are often two
        people, so earlier ones come back as `similar` for the caller to ask the DM about.
        Written as the extractor, so it is a proposal under the DM-confirmed rule."""
        word = unnamed_mod.tidy(what)
        if not word:
            raise MemoryRuleError(DESCRIBED_AS)
        role = (role or "").strip() or None
        if role is not None and len(role) > unnamed_mod.MAX_ROLE:
            raise MemoryRuleError(WORD_TOO_LONG)
        if len(details) > DESCRIPTION_MAX:
            raise MemoryRuleError(f"That's too long (at most {DESCRIPTION_MAX} characters).")
        async with self._write(guild_id, campaign_id, "extractor") as w:
            return await self._add_unnamed_in(
                w, word, role, details, anchor_id, read, seen_at=seen_at, kind=kind
            )

    async def _add_unnamed_in(
        self,
        w: Changes,
        word: str,
        role: str | None,
        details: str,
        anchor_id: str | None,
        read: dict[str, str] | None = None,
        seen_at: int | None = None,
        kind: str = "character",
    ) -> UnnamedAdded:
        """`add_unnamed` inside an open write. `kind`: a person ("character") or a particular group
        the story never names ("faction", "the loud sailors in the corner", #3736). `seen_at`: when
        the session that met them began, for the last-resort "(first seen …)" that keeps the name
        unique (#3736); the write's own time when not given."""
        if kind not in UNNAMED_KINDS:
            raise MemoryRuleError("Only a person or a group can have no name yet.")
        same = f"{kind}|{unnamed_mod.same_person_key(word, role)}"
        anchor_name: str | None = None
        if anchor_id is not None:
            anchor = await _entity_row(w, anchor_id)
            if anchor["status"] not in (PROPOSED, CONFIRMED):
                raise MemoryRuleError("That entry is not in the story any more.")
            anchor_name = anchor["name"]
        live = await w.select(
            ENTITIES, " AND unnamed AND status IN ('proposed', 'confirmed') ORDER BY id"
        )
        found = [
            r
            for r in live
            if r["unnamed_anchor"] == anchor_id
            and f"{r['type']}|{unnamed_mod.same_person_key(r['unnamed_what'], r['unnamed_role'])}"
            == same
        ]
        key = f"{anchor_id or ''}|{same}"
        if anchor_id is not None and found:
            return UnnamedAdded(_entity(found[0]), False)
        if anchor_id is None and read is not None and key in read:
            for r in found:
                if r["id"] == read[key]:
                    return UnnamedAdded(_entity(r), False)
        # a different person whose name would read the same gets the next thing that tells them
        # apart (#3736; under the campaign's write lock, so two reads never take one name)
        taken = {name_key(str(r["name"])) for r in live}
        when = w.now if seen_at is None else seen_at
        word = unnamed_mod.unique_what(word, anchor_name, taken, when)
        row = await w.insert(
            ENTITIES,
            {
                "id": new_id(),
                "type": kind,
                "name": unnamed_mod.stored(word, anchor_name),
                "description": details.strip(),
                # (#5333: no caller gives details today; any that does is of unknown source)
                **dfrom.columns(None),
                "status": PROPOSED,
                "merged_into": None,
                "source": "extractor",
                "created_at": w.now,
                "played_by": None,
                "role": NPC if kind == "character" else None,  # (a group has no role)
                "needs_look": False,
                "unique_item": None,
                "unnamed": True,
                "unnamed_anchor": anchor_id,
                "unnamed_role": role,
                "unnamed_what": word,
            },
        )
        if seen_at is not None:  # (the session that met them, for the split-party check, #4043)
            await record_name_session(w, str(row["id"]), seen_at)
        if read is not None and anchor_id is None:
            read[key] = row["id"]
        similar = tuple(str(r["id"]) for r in found) if anchor_id is None else ()
        return UnnamedAdded(_entity(row), True, similar, w.batch)

    async def unnamed(self, guild_id: int, campaign_id: str) -> list[tuple[Entity, str]]:
        """The campaign's unnamed people, each with the label to show now: built from the anchor's
        present name, never the one stored when they were made."""
        async with self._read(guild_id, campaign_id) as scope:
            rows = await scope.select(
                ENTITIES,
                " AND unnamed AND status IN ('proposed', 'confirmed') ORDER BY created_at, id",
            )
            names = {
                str(r["id"]): str(r["name"])
                for r in await scope.select(ENTITIES, " AND status IN ('proposed', 'confirmed')")
            }
        # one unnamed person may hang off another ("the king's sister"): built from the parts
        for _ in range(2):
            for r in rows:
                names[str(r["id"])] = unnamed_mod.shown(
                    r["unnamed_what"], r["unnamed_anchor"], names
                )
        return [(_entity(r), names[str(r["id"])]) for r in rows]

    async def described_entries(self, guild_id: int, campaign_id: str) -> list[Entity]:
        """Entries whose main name is only a description ("the woman"), made by DMbot rather than
        typed by the DM, with no other name that is a name (#3431). These no longer place lines by
        that name; the DM is asked whether to make each an unnamed person (`make_unnamed`)."""
        async with self._read(guild_id, campaign_id) as scope:
            rows = await scope.select(
                ENTITIES,
                " AND status IN ('proposed', 'confirmed') AND NOT unnamed AND type = 'character'"
                " AND source <> 'dm' ORDER BY created_at, id",
            )
            rows = [r for r in rows if descriptions.is_description(str(r["name"]))]
            if not rows:
                return []
            aliases = await scope.select(
                ALIASES, " AND entity_id = ANY(%s)", [[r["id"] for r in rows]]
            )
        named = {
            str(a["entity_id"]) for a in aliases if not descriptions.is_description(str(a["text"]))
        }
        return [_entity(r) for r in rows if str(r["id"]) not in named]

    async def retag_unnamed(self, guild_id: int, campaign_id: str, *, dry_run: bool = False) -> int:
        """Give a "(first seen …)" to every person the story never named whose stored name reads
        the same as an older one's by Python's `name_key` (#3743, Supervisor's note: migration
        0379 grouped look-alikes by a SQL key that keeps accents and doubled spaces apart). The
        oldest keeps its name. One change, so one Undo. Returns how many were (or, with
        `dry_run`, would be) given a new name; ids and counts only."""
        # (read and written in one change, under the campaign's lock, so a row rejected or renamed
        # meanwhile is never overwritten; the source is DMbot's own bookkeeping, not a DM
        # decision, and the DM can still undo it)
        async with self._write(guild_id, campaign_id, "extractor") as w:
            live = await w.select(
                ENTITIES,
                " AND unnamed AND status IN ('proposed', 'confirmed') ORDER BY created_at, id",
            )
            seen: set[str] = set()
            later: list[dict[str, Any]] = []
            for r in live:
                key = name_key(str(r["name"]))
                if key in seen:
                    later.append(r)
                else:
                    seen.add(key)
            if dry_run or not later:
                return len(later)
            anchors = {  # (live anchors only: a label leaves a gone anchor out, as it is shown)
                str(a["id"]): str(a["name"])
                for a in await w.select(
                    ENTITIES, " AND id = ANY(%s) AND merged_into IS NULL"
                    " AND status IN ('proposed', 'confirmed')",
                    [sorted({str(r["unnamed_anchor"]) for r in later if r["unnamed_anchor"]})],
                )
            }  # fmt: skip
            labels = await _unique_labels(
                w, [(r, anchors.get(str(r["unnamed_anchor"] or ""))) for r in later]
            )
            await w.update_rows(ENTITIES, labels)
        return len(labels)

    async def make_unnamed(
        self, guild_id: int, campaign_id: str, entity_id: str, *, source: str
    ) -> Written[Entity]:
        """The DM says this entry named by a description ("the woman") is a person the story never
        named (#3431): it becomes an unnamed person, shown as "unnamed - the woman", and the
        DM can give them a name later. Only for an entry `described_entries` offers; one undo."""
        if source != DM:
            raise MemoryRuleError(ONLY_DM_SAYS)
        async with self._write(guild_id, campaign_id, source) as w:
            row = await _entity_row(w, entity_id)
            aliases = await w.select(ALIASES, " AND entity_id = %s", [entity_id])
            if (
                row["unnamed"]
                or row["type"] != "character"
                or row["source"] == DM
                or row["played_by"] is not None
                or not descriptions.is_description(str(row["name"]))
                or any(not descriptions.is_description(str(a["text"])) for a in aliases)
            ):
                raise MemoryRuleError("That one has a name, so it can't be made unnamed.")
            word = unnamed_mod.tidy(str(row["name"]))
            # (kept unique in the campaign, #3743, as a person is when made)
            label = (await _unique_labels(w, [({**row, "unnamed_what": word}, None)]))[entity_id]
            updated = await w.update(
                ENTITIES,
                entity_id,
                {**label, "unnamed": True, "unnamed_anchor": None, "unnamed_role": None},
            )
            return Written(_entity(updated), w.batch)

    # ---- a clue only some people know (#1649) ----

    async def clue_audience(self, guild_id: int, campaign_id: str, clue_id: str) -> list[Entity]:
        """Who knows this clue: the characters with a confirmed `knows` fact to it that is still
        true, by name. A missing fact means DMbot doesn't know, never that they don't."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await _audience(scope, clue_id)

    # ---- 🤫 questions: public never becomes secret by itself (#4524) -------------------------

    async def secret_questions_waiting(
        self, guild_id: int, campaign_id: str
    ) -> list[secret_questions_mod.Question]:
        """The 🤫 questions waiting for the DM, oldest first (`secret_questions`)."""
        async with self._db.guild(guild_id) as conn:
            return await secret_questions_mod.waiting(conn, guild_id, campaign_id)

    async def secret_questions_count(self, guild_id: int, campaign_id: str) -> int:
        async with self._db.guild(guild_id) as conn:
            return await secret_questions_mod.count(conn, guild_id, campaign_id)

    async def secret_questions_still_waiting(
        self, guild_id: int, campaign_id: str, ids: Collection[str]
    ) -> int:
        """How many of these 🤫 questions still wait: a run's count for its note, leaving out one a
        refused write or an Undo in the same run took back (#4524 slice 2)."""
        if not ids:
            return 0
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT count(*) AS n FROM secret_questions WHERE guild_id = %s"
                " AND campaign_id = %s AND id = ANY(%s) AND status = 'waiting'",
                (guild_id, campaign_id, sorted(set(ids))),
            )
            row = await cur.fetchone()
        return int(row["n"]) if row is not None else 0

    async def secret_questions_asked_in(
        self, guild_id: int, campaign_id: str, batches: Collection[int | None]
    ) -> int:
        """How many 🤫 questions these writes asked (the guard's count for a caller's notice: "1
        question for you", the ruling's point 1). A change asked before is not asked again, so it
        is not counted again. A write that changed nothing but held something back has no batch:
        its caller reads `Changes.held_back` (or `Written` from `ask_replace`) instead."""
        ids = sorted({b for b in batches if b is not None})
        if not ids:
            return 0
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT count(*) AS n FROM secret_questions WHERE guild_id = %s"
                " AND campaign_id = %s AND batch = ANY(%s)",
                (guild_id, campaign_id, ids),
            )
            row = await cur.fetchone()
        return int(row["n"]) if row is not None else 0

    async def ask_replace(
        self,
        guild_id: int,
        campaign_id: str,
        relation_id: str,
        *,
        by: str,
        end_at: int,
        label: str,
        batch: int | None = None,
    ) -> Written[bool]:
        """A backstory connection the DM just kept (`by`) would have ended this public one at
        `end_at` (`backstory_keep.end_replaced`): it was not ended, and the DM is asked "Did this
        change? Keep both / End the old one" instead (the ruling's E). Asked only once the new one
        is kept, so a keep that fails asks nothing; `batch` is the keep's, so an Undo of the keep
        takes the question back with it. True when the question is new."""
        async with self._write(guild_id, campaign_id, DM) as w:
            w.evidence = {"label": label}
            new = await secret_questions_mod.ask(
                w, secret_questions_mod.REPLACE, "memory_relations", relation_id,
                {"end": True, "by": by, "at": int(end_at)},
            )  # fmt: skip
            if new and batch is not None:
                await w.conn.execute(
                    "UPDATE secret_questions SET batch = %s WHERE guild_id = %s"
                    " AND campaign_id = %s AND id = ANY(%s)",
                    (batch, *w.ids, w.asked),
                )
                w.asked.clear()  # (the keep's batch, not this write's)
            return Written(new, w.batch)

    async def answer_secret_question(
        self, guild_id: int, campaign_id: str, question_id: str, make_secret: bool, *, source: str
    ) -> Written[str]:
        """The DM's answer to a 🤫 question. Keep it known (or Keep both) changes nothing but the
        answer, remembered so the same change is never asked again; Make it secret (or End the
        old one) is the DM's own choice, made with the same rules as their own buttons, in one
        change with one ↩ Undo (which puts the question back to waiting). An item gone since, or
        a replacement no longer kept, is only marked answered."""
        if source != DM:
            raise MemoryRuleError(ONLY_DM_SAYS)
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT kind, change FROM secret_questions WHERE guild_id = %s"
                " AND campaign_id = %s AND id = %s",
                (guild_id, campaign_id, question_id),
            )
            found = await cur.fetchone()
        if found is not None and found["kind"] == secret_questions_mod.REVEAL:
            if not make_secret and "common" in (found["change"] or {}):
                # (a 🌍 World read's reveal is made the way the read makes it, many changes with
                # one Undo: `world_reveal.answer`, which this store can't call)
                raise MemoryRuleError(WORLD_ANSWER)
            # (its default is the secret: Keep it secret only records it, Let them know is the
            # DM's own change, one ↩ Undo)
            if not make_secret:
                return Written(
                    question_id, await self._apply_reveal(guild_id, campaign_id, question_id)
                )
            async with self._db.guild(guild_id) as conn:
                cur = await conn.execute(
                    "UPDATE secret_questions SET status = 'made_secret' WHERE guild_id = %s"
                    " AND campaign_id = %s AND id = %s AND status = 'waiting'",
                    (guild_id, campaign_id, question_id),
                )
                if not cur.rowcount:
                    raise MemoryRuleError(secret_questions_mod.GONE)
            return Written(question_id, None)
        if make_secret:
            return Written(
                question_id, await self._apply_secret(guild_id, campaign_id, question_id)
            )
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "UPDATE secret_questions SET status = 'kept_known' WHERE guild_id = %s"
                " AND campaign_id = %s AND id = %s AND status = 'waiting'",
                (guild_id, campaign_id, question_id),
            )
            if not cur.rowcount:
                raise MemoryRuleError(secret_questions_mod.GONE)
        return Written(question_id, None)

    async def _apply_reveal(self, guild_id: int, campaign_id: str, question_id: str) -> int | None:
        """Let them know (a 🤫 reveal question, #4524): the DM's secret name the players knew on a
        merged-away entry is shown, and the who-knows rows that slept under the question wake.
        The question is locked and answered in the same change; its Undo hides the name again,
        puts the rows back to sleep and the question back to waiting."""
        async with self._write(guild_id, campaign_id, DM) as w:
            cur = await w.conn.execute(
                "SELECT item_id, status FROM secret_questions WHERE guild_id = %s"
                " AND campaign_id = %s AND id = %s FOR UPDATE",
                (*w.ids, question_id),
            )
            q = await cur.fetchone()
            if q is None or q["status"] != secret_questions_mod.WAITING:
                raise MemoryRuleError(secret_questions_mod.GONE)
            alias_id = str(q["item_id"])
            alias = await w.get(ALIASES, alias_id)
            if alias is not None and alias["status"] != REJECTED and alias["secret"]:
                await self._change_alias(w, alias_id, DM, None, False)
            await knowers.wake_under(w, "alias_id", alias_id, question_id)
            await w.conn.execute(
                "UPDATE secret_questions SET status = 'kept_known', answered_batch = %s"
                " WHERE guild_id = %s AND campaign_id = %s AND id = %s",
                (w.batch, *w.ids, question_id),
            )
            return w.batch

    async def _apply_secret(self, guild_id: int, campaign_id: str, question_id: str) -> int | None:
        """Make it secret / End the old one (#4524): the change a 🤫 question held back, as the
        DM's own choice (`dm_chose_secret`), keeping the rules of the DM's own buttons (a player's
        character is never hidden, a clue's audience needs someone, a main name is never secret).
        The question is locked, checked and answered in the same change, so a Keep it known from
        another screen can't cross it, and its Undo puts the question back to waiting. Returns
        the batch; None when there was nothing left to change."""
        async with self._write(guild_id, campaign_id, DM, dm_chose_secret=True) as w:
            cur = await w.conn.execute(
                "SELECT kind, item_table, item_id, change, status FROM secret_questions"
                " WHERE guild_id = %s AND campaign_id = %s AND id = %s FOR UPDATE",
                (*w.ids, question_id),
            )
            q = await cur.fetchone()
            if q is None or q["status"] != secret_questions_mod.WAITING:
                raise MemoryRuleError(secret_questions_mod.GONE)
            await self._make_secret(w, q)
            await w.conn.execute(
                "UPDATE secret_questions SET status = 'made_secret', answered_batch = %s"
                " WHERE guild_id = %s AND campaign_id = %s AND id = %s",
                (w.batch, *w.ids, question_id),
            )
            return w.batch

    async def _make_secret(self, w: Changes, q: Mapping[str, Any]) -> None:
        """The held-back change itself, inside `_apply_secret`'s write."""
        table = BY_NAME[str(q["item_table"])]
        item_id = str(q["item_id"])
        change = dict(q["change"])
        item = await w.get(table, item_id)
        if item is None or item.get("status") in (REJECTED, MERGED):
            return
        if q["kind"] == secret_questions_mod.REPLACE:
            by = await w.get(RELATIONS, str(change.get("by", "")), lock=False)
            if by is None or by["status"] != CONFIRMED or item["to_session_at"] is not None:
                return  # (the new one was taken back, or the old one ended since)
            at = int(change["at"])
            _check_span(item["from_session_at"], at)
            await w.update(RELATIONS, item_id, {"to_session_at": at})
        elif "knowers_off" in change:
            kind = {"memory_entities": "entry", "memory_relations": "connection",
                    "memory_aliases": "alias"}[table.name]  # fmt: skip
            await knowers.take_off(w, kind, item_id, [str(e) for e in change["knowers_off"]])
        elif table is ALIASES:
            if change.get("secret") and not item["secret"]:
                await self._change_alias(w, item_id, DM, None, True)
        elif table is ENTITIES:
            flags: dict[str, Any] = {}
            if change.get("hidden_from_players") and not item["hidden_from_players"]:
                _check_can_hide(item)
                flags["hidden_from_players"] = True
            if change.get("audience_limited") and not item["audience_limited"]:
                if item["type"] != CLUE:
                    raise MemoryRuleError(ONLY_CLUES)
                if not await _audience(w, item_id):
                    raise MemoryRuleError(NEEDS_SOMEONE)
                flags["audience_limited"] = True
            if flags:
                await w.update(ENTITIES, item_id, flags)
        else:
            flags = {c: True for c in ("secret", "unrevealed") if change.get(c) and not item[c]}
            if flags:
                await w.update(RELATIONS, item_id, flags)

    async def set_hidden_from_players(
        self,
        guild_id: int,
        campaign_id: str,
        entity_id: str,
        hidden: bool,
        *,
        source: str,
        dm_chose_secret: bool,
    ) -> Written[Entity]:
        """The DM's switch "Players don't know this one yet" (#2321), on any entry: on, the entry
        is the DM's alone like a clue only some know; off ("Players know it now"), everyone
        sees it. Not a clue's audience (`set_audience_limited`), which has its own rules."""
        if source != DM:
            raise MemoryRuleError(ONLY_DM_SAYS)
        async with self._write(guild_id, campaign_id, source, dm_chose_secret=dm_chose_secret) as w:
            current = await _entity_row(w, entity_id)
            if hidden:
                _check_can_hide(current)
            row = await w.update(ENTITIES, entity_id, {"hidden_from_players": hidden})
            return Written(_entity(row), w.batch)

    async def reveal_said(
        self, guild_id: int, campaign_id: str, entity_ids: Sequence[str]
    ) -> Written[list[str]]:
        """The table said these names (#2404): the ones still held back from the players are shown
        to them, all in one change so one Undo hides them again. Done by DMbot after a session, so
        it only ever shows (never hides), and only what the DM had not made a clue only some know
        or a player's character. Returns the ids it showed; none, no change."""
        async with self._write(guild_id, campaign_id, "scan") as w:
            shown: list[str] = []
            for row in await w.select(ENTITIES, " AND id = ANY(%s)", [sorted(set(entity_ids))]):
                if _shown_when_said(row):
                    await w.update(ENTITIES, row["id"], {"hidden_from_players": False})
                    shown.append(str(row["id"]))
            return Written(shown, w.batch if shown else None)

    async def ask_world_reveals(
        self,
        guild_id: int,
        campaign_id: str,
        *,
        entries: Sequence[str] = (),
        links: Sequence[str] = (),
        aliases: Sequence[str] = (),
        lone: Sequence[str] = (),
    ) -> int:
        """A 🌍 World read that may not reveal by itself (the campaign asks first, the read was cut
        off, or its notice could not be kept) asks instead (#4590 C): one 🤫 reveal question for
        each hidden entry it names, connection it states and secret other name it gives with its
        person, `{"common": true}`. And a secret other name it gives on its own (`lone`) asks
        whether it is the same person (#4590 A), `{"common": true, "lone": true}`. Only what a
        reveal could show is asked about (an entry by `reveal_said`'s own rule); each change is
        asked once. Returns how many new questions."""
        run = secret_questions_mod.current_run()
        stamp = {secret_questions_mod.RUN: run} if run else {}
        common = {**secret_questions_mod.COMMON, **stamp}
        async with self._write(guild_id, campaign_id, DM) as w:
            ask = secret_questions_mod.ask
            new = 0
            for row in await w.select(ENTITIES, " AND id = ANY(%s)", [sorted(set(entries))]):
                if _shown_when_said(row):
                    new += await ask(w, secret_questions_mod.REVEAL, ENTITIES.name, row["id"],
                                     common)  # fmt: skip
            for row in await w.select(RELATIONS, " AND id = ANY(%s)", [sorted(set(links))]):
                if (
                    row["status"] == CONFIRMED
                    and row["to_session_at"] is None
                    and (row["secret"] or row["unrevealed"])
                ):
                    new += await ask(w, secret_questions_mod.REVEAL, RELATIONS.name, row["id"],
                                     common)  # fmt: skip
            alone = set(lone)
            for row in await w.select(ALIASES, " AND id = ANY(%s)", [sorted(set(aliases) | alone)]):
                if row["status"] != REJECTED and row["secret"]:
                    if row["id"] in alone:
                        # (only where "yes" can be done: its person is shown, or may be)
                        owner = await w.get(ENTITIES, row["entity_id"], lock=False)
                        if owner is None or not (
                            _shown_when_said(owner) or knowers.entry_shown(owner)
                        ):
                            continue
                    change = (
                        {**secret_questions_mod.LONE, **stamp} if row["id"] in alone
                        else common
                    )  # fmt: skip
                    new += await ask(
                        w, secret_questions_mod.REVEAL, ALIASES.name, row["id"], change
                    )
            return new

    async def kept_secret_by_the_dm(
        self, guild_id: int, campaign_id: str, items: Collection[tuple[str, str]]
    ) -> set[tuple[str, str]]:
        """The items (entries, connections, other names) whose 🌍 question the DM answered "Keep it
        secret" (#4590, Supervisor's ruling 2 on #4605): a later World read never reveals them by
        itself. The DM can still show one on Who knows this?. By (table, id), as the question
        holds them."""
        if not items:
            return set()
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT DISTINCT item_table, item_id FROM secret_questions WHERE guild_id = %s"
                " AND campaign_id = %s AND item_id = ANY(%s) AND kind = %s AND status = %s"
                " AND change ? 'common'",
                (
                    guild_id,
                    campaign_id,
                    sorted({i for _, i in items}),
                    secret_questions_mod.REVEAL,
                    secret_questions_mod.MADE_SECRET,
                ),
            )
            wanted = set(items)
            found = {(str(r["item_table"]), str(r["item_id"])) for r in await cur.fetchall()}
            return found & wanted

    async def answer_waiting_world_questions(
        self, guild_id: int, campaign_id: str, items: Collection[tuple[str, str]], batch: int
    ) -> int:
        """A World read showed these items by itself: the 🌍 questions still waiting about them
        are answered by its change `batch` (#4590, ruling (b) on #4606), so the card stops
        offering them, and an Undo of that change asks them again; a lone name's "same person?"
        too, once a read gives that name with its person. Only an Undo of the whole read (newest
        first, as the upload's Undo does) reaches `batch`. Returns how many it answered."""
        if not items:
            return 0
        wanted = set(items)
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT id, item_table, item_id FROM secret_questions WHERE guild_id = %s"
                " AND campaign_id = %s AND item_id = ANY(%s) AND kind = %s AND status = %s"
                " AND change ? 'common'",
                (
                    guild_id,
                    campaign_id,
                    sorted({i for _, i in wanted}),
                    secret_questions_mod.REVEAL,
                    secret_questions_mod.WAITING,
                ),
            )
            ids = [
                str(r["id"])
                for r in await cur.fetchall()
                if (str(r["item_table"]), str(r["item_id"])) in wanted
            ]
            if not ids:
                return 0
            cur = await conn.execute(
                "UPDATE secret_questions SET status = %s, answered_batch = %s"
                " WHERE guild_id = %s AND campaign_id = %s AND id = ANY(%s) AND status = %s",
                (
                    secret_questions_mod.KEPT_KNOWN,
                    batch,
                    guild_id,
                    campaign_id,
                    ids,
                    secret_questions_mod.WAITING,
                ),
            )
            return int(cur.rowcount or 0)

    async def claim_secret_questions(
        self, guild_id: int, campaign_id: str, question_ids: Sequence[str]
    ) -> list[secret_questions_mod.Question]:
        """Mark these waiting 🌍 reveal questions answered before their reveal is made (#4590), so
        a second press or another DM can't answer them twice. Returns the ones it took; give them
        back with `unclaim_secret_questions` if the reveal fails, and record the reveal's first
        batch with `secret_questions_answered` so its Undo puts them back to waiting."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "UPDATE secret_questions SET status = %s WHERE guild_id = %s"
                " AND campaign_id = %s AND id = ANY(%s) AND status = %s"
                " AND kind = %s AND change ? 'common'"
                " RETURNING id, kind, item_table, item_id, change, label, created_at",
                (
                    secret_questions_mod.KEPT_KNOWN,
                    guild_id,
                    campaign_id,
                    sorted(set(question_ids)),
                    secret_questions_mod.WAITING,
                    secret_questions_mod.REVEAL,
                ),
            )
            return [secret_questions_mod._question(r) for r in await cur.fetchall()]

    async def unclaim_secret_questions(
        self, guild_id: int, campaign_id: str, question_ids: Sequence[str]
    ) -> None:
        """Give back questions `claim_secret_questions` took when their reveal was not made (it
        failed, or could not show them yet): they wait again."""
        async with self._db.guild(guild_id) as conn:
            await conn.execute(
                "UPDATE secret_questions SET status = 'waiting' WHERE guild_id = %s"
                " AND campaign_id = %s AND id = ANY(%s) AND answered_batch IS NULL",
                (guild_id, campaign_id, sorted(set(question_ids))),
            )

    async def secret_questions_answered(
        self, guild_id: int, campaign_id: str, question_ids: Sequence[str], batch: int
    ) -> None:
        """The change that answered these questions: undoing it puts them back to waiting."""
        async with self._db.guild(guild_id) as conn:
            await conn.execute(
                "UPDATE secret_questions SET answered_batch = %s WHERE guild_id = %s"
                " AND campaign_id = %s AND id = ANY(%s)",
                (batch, guild_id, campaign_id, sorted(set(question_ids))),
            )

    async def split_moments(
        self, guild_id: int, campaign_id: str, times: Collection[int]
    ) -> set[int]:
        """Which of these moments (Unix seconds) the game clock had the party split (#3131): what
        was said then was heard by one group, never the whole table (#4037). A campaign whose party
        was never split costs one read."""
        async with self._read(guild_id, campaign_id) as scope:
            cur = await scope.conn.execute(
                "SELECT 1 FROM game_clock_log WHERE guild_id = %s AND campaign_id = %s"
                " AND position IS NOT NULL LIMIT 1",
                scope.ids,
            )
            if await cur.fetchone() is None:
                return set()
            split: set[int] = set()
            for at in set(times):
                cur = await scope.conn.execute(
                    "SELECT position FROM game_clock_log WHERE guild_id = %s AND campaign_id = %s"
                    " AND at <= %s ORDER BY at DESC, seq DESC LIMIT 1",
                    (*scope.ids, at),
                )
                row = await cur.fetchone()
                if row is not None and row["position"] is not None:
                    split.add(at)
            return split

    async def session_ever_split(
        self, guild_id: int, campaign_id: str, session_started_at: int
    ) -> bool:
        """Was the party split at the session's start or at any time during it (#4037)?"""
        async with self._write(guild_id, campaign_id, "scan") as w:
            return await _split_during_session(w, session_started_at)

    async def waiting_connections(
        self, guild_id: int, campaign_id: str, touching: Sequence[str]
    ) -> int:
        """How many connections the story is holding back (#2404) now join two names the players
        have been shown, one of them just shown (`touching`): the DM may show them from the
        connection's page. A count only."""
        async with self._read(guild_id, campaign_id) as scope:
            cur = await scope.conn.execute(
                "SELECT count(*) AS n FROM memory_relations r WHERE r.guild_id = %s"
                " AND r.campaign_id = %s AND r.status = 'confirmed' AND r.unrevealed"
                " AND (r.subject_id = ANY(%s) OR r.object_id = ANY(%s))"
                " AND NOT r.secret AND (SELECT count(*) FROM memory_entities e"
                "  WHERE e.guild_id = r.guild_id AND e.campaign_id = r.campaign_id"
                "  AND e.id IN (r.subject_id, r.object_id) AND e.status = 'confirmed'"
                "  AND NOT e.hidden_from_players AND NOT e.audience_limited AND NOT e.unnamed) = 2",
                (*scope.ids, list(touching), list(touching)),
            )
            row = await cur.fetchone()
        return int(row["n"]) if row else 0

    async def set_audience_limited(
        self,
        guild_id: int,
        campaign_id: str,
        clue_id: str,
        limited: bool,
        *,
        source: str,
        dm_chose_secret: bool,
    ) -> Written[Entity]:
        """The DM's switch "Only some people know this". Turned on only with at least one
        person listed, because a limited clue nobody is listed for would warn about everyone."""
        if source != DM:
            raise MemoryRuleError(ONLY_DM_SAYS)
        async with self._write(guild_id, campaign_id, source, dm_chose_secret=dm_chose_secret) as w:
            current = await _entity_row(w, clue_id)
            if current["type"] != CLUE:
                raise MemoryRuleError(ONLY_CLUES)
            if limited and not await _audience(w, clue_id):
                raise MemoryRuleError(NEEDS_SOMEONE)
            row = await w.update(ENTITIES, clue_id, {"audience_limited": limited})
            return Written(_entity(row), w.batch)

    async def add_knower(
        self,
        guild_id: int,
        campaign_id: str,
        clue_id: str,
        character_id: str,
        *,
        source: str,
        from_session_at: int | None = None,
    ) -> Written[Relation]:
        """The DM says a character knows this clue: a confirmed, dated `knows` fact. It works
        for any clue; the switch decides whether anyone is warned."""
        if source != DM:
            raise MemoryRuleError(ONLY_DM_SAYS)
        async with self._write(guild_id, campaign_id, source) as w:
            return Written(
                await self.add_knower_in(w, clue_id, character_id, from_session_at),
                w.batch,
            )

    async def add_knower_in(
        self, w: Changes, clue_id: str, character_id: str, from_session_at: int | None
    ) -> Relation:
        """`add_knower` inside a write that is already open (a continuity answer's, #1649)."""
        clue = await _entity_row(w, clue_id)
        who = await _entity_row(w, character_id)
        if clue["type"] != CLUE:
            raise MemoryRuleError(ONLY_CLUES)
        if who["type"] != "character":
            raise MemoryRuleError(ONLY_CHARACTERS)
        fact, _flags = await self.add_relation_in(
            w, character_id, KNOWS, clue_id, confidence=1.0, status=CONFIRMED,
            from_session_at=from_session_at,
        )  # fmt: skip
        if fact.to_session_at is not None:  # they knew once and it was ended: they know it now
            row = await w.update(RELATIONS, fact.id, {"to_session_at": None})
            return _relation(row)
        return fact

    async def remove_knower(
        self,
        guild_id: int,
        campaign_id: str,
        clue_id: str,
        character_id: str,
        *,
        source: str,
        dm_chose_secret: bool,
    ) -> Written[tuple[Entity, bool]]:
        """Take a character off a clue's list (their `knows` fact is removed, like any
        connection, and Undo works). Returns the clue and whether the switch turned itself off
        because nobody is left."""
        if source != DM:
            raise MemoryRuleError(ONLY_DM_SAYS)
        async with self._write(guild_id, campaign_id, source, dm_chose_secret=dm_chose_secret) as w:
            clue = await _entity_row(w, clue_id)
            facts = await w.select(
                RELATIONS,
                " AND subject_id = %s AND predicate = %s AND object_id = %s"
                " AND status <> 'rejected'",
                [character_id, KNOWS, clue_id],
            )
            if not facts:
                raise MemoryRuleError(NOT_FOUND)
            for fact in facts:
                await w.update(RELATIONS, fact["id"], {"status": REJECTED})
            turned_off = False
            if clue["audience_limited"] and not await _audience(w, clue_id):
                clue = await w.update(ENTITIES, clue_id, {"audience_limited": False})
                turned_off = True
            return Written((_entity(clue), turned_off), w.batch)

    async def resolve(self, guild_id: int, campaign_id: str, entity_id: str) -> Entity | None:
        """The entity an ID stands for now, following merges."""
        async with self._read(guild_id, campaign_id) as scope:
            seen: set[str] = set()
            current: str | None = entity_id
            while current is not None and current not in seen:
                seen.add(current)
                row = await scope.get(ENTITIES, current, lock=False)
                if row is None:
                    return None
                if row["status"] != MERGED:
                    return _entity(row)
                current = row["merged_into"]
            return None

    # ---- entities and aliases -----------------------------------------------------------

    async def add_entity(
        self,
        guild_id: int,
        campaign_id: str,
        *,
        type: str,
        name: str,
        source: str,
        status: str = PROPOSED,
        description: str = "",
        played_by: int | None = None,
        role: str | None = None,
        hidden_from_players: bool = False,
        session_started_at: int | None = None,
        described: str | None = None,
        fold: bool = False,
    ) -> Written[Entity]:
        """A new person, place or thing, with its name as the first alias. `described`: for a thing
        or a place the session singled out with no name of its own, the words as the story said
        them, without an article (#5173). `role`: for a
        character, player character, NPC or god (the older kinds npc, player_character,
        deity and creature are read as a character with that role). `played_by`: the
        Discord user playing a player character. `hidden_from_players`: the DM's "Players don't
        know this one yet" (#2321), theirs to say. `session_started_at`: the session a name scan
        found it in, recorded for the split-party check (#4043).

        `fold` (a reader's waiting name, #5215 slice 3): a name of two or more words that is exactly
        one known entry but for a final "s" ("Explorer League" for "Explorer's League") is made and
        then joined to it in the same transaction, the join its own batch with the `who` source:
        the DM sees it in Check guesses, ✅ keeps it, and ↩️ Undo ("Not the same") gives it back as
        its own waiting name, never joined again (`_ai_join_refusal`). Anything else, or a join a
        limit refuses, stays an ordinary waiting name. The entry returned is the one made (its
        `merged_into` set when it was joined), with the make's batch: the join's own Undo is the
        DM's, in Check guesses."""
        if hidden_from_players and source != DM:
            raise MemoryRuleError(ONLY_DM_SAYS)
        check_named(type, name)
        type, role = resolve_kind(type, role)
        if hidden_from_players and (role == PLAYER_CHARACTER or played_by is not None):
            raise MemoryRuleError("A player's character can't be hidden from the players.")
        if type == PERSON:
            raise MemoryRuleError(PERSON_NOT_LISTED)  # only DMbot makes these
        _check_choice(status, LIVE, "entity status")
        check_status_change(None, status, source)
        name = clean_text(name)
        if len(description) > DESCRIPTION_MAX:
            raise MemoryRuleError(f"That's too long (at most {DESCRIPTION_MAX} characters).")
        # (the story's words, at most a name's length: the column's CHECK)
        if described is not None:
            described = " ".join(described.split())[:NAME_MAX] or None
        async with self._write(guild_id, campaign_id, source) as w:
            row = await _make_entity(
                w, type=type, name=name, source=source, status=status, description=description,
                played_by=played_by, role=role, hidden_from_players=hidden_from_players,
                session_started_at=session_started_at, described=described,
            )  # fmt: skip
            made = Written(_entity(row), w.batch)
            # (a reader's plain waiting name only, never the DM's own: a DM write is reviewed by
            # `_write` under its own source, which the join's changing of the source would skip)
            plain = status == PROPOSED and described is None and played_by is None and source != DM
            try:
                joined_now = fold and plain and await self._fold_join_in(w, row)
            except MemoryRuleError:
                raise
            except Exception as exc:  # (the join's own failure: the caller retries without it)
                raise FoldJoinFailed(exc.__class__.__name__) from exc  # (`type` is a kind here)
            if joined_now:
                joined = await w.get(ENTITIES, str(row["id"]))
                assert joined is not None
                return Written(_entity(joined), made.batch)
            return made

    async def _fold_join_in(self, w: Changes, gone: dict[str, Any]) -> bool:
        """`add_entity`'s fold (#5215 slice 3): join the waiting entry just made to the one known
        entry it is but for a final "s", inside the same write, as a new batch with the `who` source
        (`join_by_ai`'s door and limits, any kind). True when joined. A secret name that also fits,
        two that fit, or any refusal leaves it an ordinary waiting name."""
        from dmbot.memory.s_join import JOIN_WORDS, join_target  # (late: s_join imports scan)
        from dmbot.memory.scan import card_sound_keys

        name = str(gone["name"])
        if len(name.split()) < JOIN_WORDS:
            return False
        # (the same names as `sound_alikes` reads, secret ones included only to be counted)
        rows = await w.select(
            ALIASES,
            " AND status = 'confirmed' AND sound_codes && %s::text[] AND entity_id <> %s",
            [list(card_sound_keys(name)), str(gone["id"])],
        )
        if not rows:
            return False
        live = {
            str(e["id"]): str(e["name"])
            for e in await w.select(
                ENTITIES,
                " AND id = ANY(%s) AND status = 'confirmed'",
                [sorted({str(a["entity_id"]) for a in rows})],
            )
        }
        shown: list[tuple[str, str, str]] = []
        hidden: list[tuple[str, str, str]] = []  # (secret names: only counted, never shown)
        for a in rows:
            if str(a["entity_id"]) in live:
                fit = (str(a["entity_id"]), str(a["text"]), live[str(a["entity_id"])])
                (hidden if a["secret"] else shown).append(fit)
        target = join_target(name, shown, hidden)
        if target is None:
            return False
        keep = await _entity_row(w, target)
        if await _ai_join_refusal(w, keep, gone, any_kind=True):
            return False
        if w.asked or w.join_asked:
            return False  # (a question this write asked would move into the join's batch)
        w.new_batch()  # (its own Undo: the waiting entry it was made as stays)
        # (each change row carries the source in force when it is written: the make's rows stay
        # `scan`, the join's are `who`, as Check guesses and the undo-sticks rule read them;
        # `_write`'s own work after the yield never reads the source)
        w.source = WHO_SOURCE
        await self._merge_in(
            w, target, str(gone["id"]), source=WHO_SOURCE, dm_said_same=True, keep_own_flags=True
        )
        return True

    async def link_new_event(
        self,
        guild_id: int,
        campaign_id: str,
        thread_id: str,
        name: str,
        *,
        ends_it: bool,
        source: str,
        from_session_at: int | None = None,
    ) -> Written[Relation]:
        """A new event the DM typed, and its link to the thread (advances or ends it), in ONE write
        (#4950): if the link fails nothing is made, so no unlinked event is left behind, and one
        Undo takes both. Made as any name the DM types: kept, and hidden from the players until
        they learn it (#2404)."""
        if source != DM:
            raise MemoryRuleError("Only the DM can do that.")
        check_named("event", name)
        async with self._write(guild_id, campaign_id, source) as w:
            row = await _make_entity(
                w, type="event", name=clean_text(name), source=source, status=CONFIRMED,
                description="", played_by=None, role=None, hidden_from_players=True,
                session_started_at=None,
            )  # fmt: skip
            fact, _flags = await self.add_relation_in(
                w, str(row["id"]), "resolves" if ends_it else "advances", thread_id,
                confidence=1.0, status=CONFIRMED, from_session_at=from_session_at,
            )  # fmt: skip
            return Written(fact, w.batch)

    async def name_met(
        self,
        guild_id: int,
        campaign_id: str,
        met_id: str,
        name: str,
        *,
        opted_in: Collection[int],
    ) -> Written[Entity]:
        """The DM names a being the party met in play (#4045, "Give them a name" on the "Met but not
        named" list): in ONE write, the entry is made (confirmed, the DM's word: a person for one
        being, a group for more), it is ranked 0 with the reason `met_in_play` (the owner's
        "background", raised later by the story), and the list's row goes. If any part fails,
        none of it happens. Met while the party was split, it is hidden from the players and only
        the group that was there learns it (#4086, the #4037 rule; `Written.split` says so, for the
        DM). A name another live entry has is refused, with the reason
        (`met_name_owner`): one the DM can join ("Same as…"), or one still waiting in the name
        check. `opted_in`: who is recorded now, read at the press; a row citing anyone else is
        deleted and `MET_GONE` (its words must not become an entry's note). Shown to the players
        like any name the DM adds when the party was together: they met them at the table (the
        owner's rule). Met only while split, in the DM's lines alone, it usually can't be placed
        (the DM plays no character), so it is hidden and the DM is told so. An Undo of the batch
        takes the entry (and its rank and knowers, by cascade) back; the row is not put back."""
        name = clean_text(name)
        if not name or PRONOUNCED.search(name):  # how to say it is not how to spell it (#2332)
            raise MemoryRuleError(MET_BAD_NAME)
        await self._purge_met(guild_id, campaign_id, opted_in)
        async with self._write(guild_id, campaign_id, DM) as w:
            row = await _met_row(w, met_id, opted_in)
            group = int(row["count"]) != 1
            kind, role = ("faction", None) if group else ("character", NPC)
            check_named(kind, name)
            owner = await met_name_owner(w, name)
            if owner is not None:
                raise MemoryRuleError(
                    MET_NAME_TAKEN if owner["status"] == CONFIRMED else MET_NAME_WAITING
                )
            onto = await _load_ontology(w)
            onto.active_type(kind)
            _check_role(onto, kind, role, None)
            # Met while the party was split (#4086, the #4037 rule): only the group that was there
            # met them, so the entry is hidden from the players (written so, never shown first) and
            # that group's characters learn it in this same write; nobody when it can't be told.
            scene = await split_scene_at_ms(
                w,
                row["session_started_at"],
                [int(ms) for ms in row["line_ms"]],
                [int(u) for u in row["speaker_ids"]],
            )
            entity = await w.insert(
                ENTITIES,
                {
                    "id": new_id(), "type": kind, "name": name,
                    "description": _met_description(str(row["what"]), int(row["count"])),
                    # (the words the table said when they met them, #5333)
                    **dfrom.columns(dfrom.heard_or_unknown(int(u) for u in row["speaker_ids"])),
                    "status": CONFIRMED, "merged_into": None, "source": DM,
                    "created_at": w.now, "played_by": None, "role": role,
                    "needs_look": False, "unique_item": None,
                    "hidden_from_players": scene is not None,
                },
            )  # fmt: skip
            alias = _new_alias(w, entity["id"], name, "full", CONFIRMED, False, None)
            await w.insert(ALIASES, alias)
            learned = await learn_names_in_scene(w, str(entity["id"]), scene) if scene else 0
            await _met_done(w, row, str(entity["id"]), rank_always=True)
            # (told by who learned it, as `confirm_entity` does: a refused character learns nothing)
            split = "" if scene is None else ("group" if learned else "unknown")
            return Written(_entity(entity), w.batch, split=split)

    async def _purge_met(self, guild_id: int, campaign_id: str, opted_in: Collection[int]) -> None:
        """Rows citing someone not recorded now go first, in their own transaction (the write
        that follows could roll a delete back with its refusal)."""
        from dmbot.memory.met_store import MetStore

        await MetStore(self._db).purge_stopped(guild_id, campaign_id, opted_in)

    async def met_name_owners(self, guild_id: int, campaign_id: str, name: str) -> list[MetOwner]:
        """Who already goes by `name`, for the "Met but not named" list (#4045): the same rule as
        `name_met`'s refusal, so the list asks the right question (Same as… for a person or group
        it can join; check it first for a waiting one; another name for anything else)."""
        async with self._read(guild_id, campaign_id) as scope:
            return [
                MetOwner(str(r["id"]), str(r["name"]), r["status"] == CONFIRMED, met_joinable(r))
                for r in await met_name_owners(scope, name)
            ]

    async def join_met(
        self,
        guild_id: int,
        campaign_id: str,
        met_id: str,
        entity_id: str,
        *,
        opted_in: Collection[int],
    ) -> Written[Entity]:
        """The DM says a being met in play is one the campaign already has (#4045, "Same as…"): in
        ONE write, the list's row goes and, if the entry (with every name merged into it) has no
        rank yet, it is ranked 0 with the reason `met_in_play`. An entry that already has a rank
        keeps it: a join never demotes (an old enemy met again is still Major). Only a live,
        confirmed character or group with a name (`met_joinable`). `opted_in` as in `name_met`."""
        await self._purge_met(guild_id, campaign_id, opted_in)
        async with self._write(guild_id, campaign_id, DM) as w:
            row = await _met_row(w, met_id, opted_in)
            entity = await w.get(ENTITIES, entity_id)
            if entity is None or not met_joinable(entity):
                raise MemoryRuleError(MET_NO_ENTRY)
            await _met_done(w, row, entity_id, rank_always=False)
            return Written(_entity(entity), w.batch)

    async def add_names(
        self,
        guild_id: int,
        campaign_id: str,
        names: Sequence[NewName],
        *,
        source: str,
        secret_clashes: bool = True,
        more: Sequence[MoreNames] = (),
        entity_source: str | None = None,
    ) -> Written[list[str | None]]:
        """`_add_names` (see there), then the memory tables' statistics refreshed after a big
        list (#2376): the next read of a campaign that just grew by thousands of names is planned
        from fresh counts."""
        written = await self._add_names(
            guild_id, campaign_id, names, source=source, secret_clashes=secret_clashes,
            more=more, entity_source=entity_source,
        )  # fmt: skip
        if sum(1 for i in written.value if i is not None) >= ANALYZE_AFTER_NAMES:
            await self.analyze(guild_id)
        return written

    async def analyze(self, guild_id: int) -> None:
        """Refresh the planner's statistics for the memory tables, after a big import or a
        restore (#2376): until the database's own ANALYZE has run, a read over thousands of new
        rows is planned from guesses and can take seconds. Best effort: the database role may not
        be allowed to (then nothing happens), and nothing here may fail the import that called
        it. Only table names are run, never anyone's data."""
        try:
            async with self._db.guild(guild_id) as conn:
                await conn.execute(
                    "ANALYZE memory_entities, memory_aliases, memory_relations,"
                    " memory_beliefs, memory_perspectives"
                )
        except Exception:
            log.warning("Couldn't refresh the memory tables' statistics", exc_info=False)

    async def _add_names(
        self,
        guild_id: int,
        campaign_id: str,
        names: Sequence[NewName],
        *,
        source: str,
        secret_clashes: bool = True,
        more: Sequence[MoreNames] = (),
        entity_source: str | None = None,
    ) -> Written[list[str | None]]:
        """Many names at once (📥 Add many), each with its other and secret names, in one
        change: one Undo (`undo_names`) takes the whole list back, and live transcription
        reloads its names once. Only the DM gives lists. Returns the new entries' IDs, in
        order; None for a name that another entry already has by now (two lists saved at
        once: memory writes for a campaign happen one at a time, so this check is exact).
        Other names already used elsewhere are left out the same way. `secret_clashes`:
        whether a secret name counts as used (False for anyone but the campaign's DMs, who
        must never learn one exists). `more`: other names for names DMbot already knows
        (#369), in the same change, so the same Undo takes them back; one whose entry has
        gone, or whose name is used by now or that entry already has (even as a secret or
        a name the DM said isn't it), is left out quietly. The returned IDs then go on with
        one per `more` entry: its entry's ID if any name was added, else None. `entity_source`:
        what the new entries record as their origin (`BACKGROUND_SOURCE` for names read from the
        DM's story; the change itself is still the DM's)."""
        if source != DM:
            raise MemoryRuleError("Only the DM can add a list of names.")
        if entity_source is not None and entity_source not in SOURCES:
            raise ValueError(f"Unknown memory source: {entity_source!r}")
        for n in names:
            _check_choice(n.status, LIVE, "entity status")
        # Each name's spelling, key and sound codes, before the campaign's write lock and
        # off the event loop (about 100 ms for a 2,000-line list, #598).
        raw = [t for n in names for t in (n.name, *n.others, *n.secrets)]
        raw += [t for m in more for t in (*m.others, *m.secrets)]
        prep = await asyncio.to_thread(_Prepared, raw)
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            # Names in use, in two plain reads joined here: as one query, a campaign just
            # given a long list (no table statistics yet) got a plan comparing every name
            # with every entry, 1.6 s for 2,000 names under the write lock (#253 review).
            cur = await w.conn.execute(
                "SELECT id FROM memory_entities WHERE guild_id = %s AND campaign_id = %s"
                " AND status IN ('proposed', 'confirmed')",
                w.ids,
            )
            live_ids = {str(r["id"]) for r in await cur.fetchall()}
            cur = await w.conn.execute(
                "SELECT entity_id, key FROM memory_aliases WHERE guild_id = %s"
                " AND campaign_id = %s AND status <> 'rejected' AND (%s OR NOT secret)",
                (*w.ids, secret_clashes),
            )
            used = {str(r["key"]) for r in await cur.fetchall() if r["entity_id"] in live_ids}
            folded: list[str | None] = []
            aliases: list[dict[str, Any]] = []  # every new name, written together at the end
            wanted = sorted({m.entity_id for m in more})
            live = {
                str(r["id"]): str(r["status"])
                for r in await w.select(ENTITIES, " AND id = ANY(%s)", [wanted])
                if r["status"] in LIVE
            }
            # Every name they have, secret or turned down too: never a second copy, and
            # never an error that would tell a player a secret name exists.
            has_keys: dict[str, set[str]] = {}
            for r in await w.select(ALIASES, " AND entity_id = ANY(%s)", [sorted(live)]):
                has_keys.setdefault(str(r["entity_id"]), set()).add(str(r["key"]))
            for m in more:
                if m.entity_id not in live:
                    folded.append(None)  # forgotten or joined to another since
                    continue
                status = PROPOSED if m.proposed else live[m.entity_id]
                has = has_keys.setdefault(m.entity_id, set())
                extra = [(t, "nickname", False) for t in m.others]
                extra += [(t, "title", True) for t in m.secrets]
                added = False
                for t, kind, secret in extra:
                    text, key, codes = prep[t]
                    if key in used or key in has:
                        continue
                    used.add(key)
                    has.add(key)
                    aliases.append(
                        _new_alias(
                            w,
                            m.entity_id,
                            text,
                            kind,
                            status,
                            secret,
                            None,
                            codes,
                            BACKGROUND_SOURCE if m.proposed else None,
                        )
                    )
                    added = True
                folded.append(m.entity_id if added else None)
            ids: list[str | None] = []
            entities: list[dict[str, Any]] = []
            links: list[dict[str, Any]] = []
            for n in names:
                check_named(n.type, n.name)
                kind, role = resolve_kind(n.type, n.role)
                onto.active_type(kind)
                is_character = onto.is_a(kind, "character")  # (`kind` is reused for aliases below)
                _check_role(onto, kind, role, None)
                # A waiting suggestion may be read as a player character (#3553: the text says so);
                # it is confirmed only once the DM says who plays it. Anything else needs a player.
                if role == PLAYER_CHARACTER and n.status != PROPOSED:
                    raise MemoryRuleError("A player's character needs its player.")
                name, name_key_, _ = prep[n.name]
                if name_key_ in used:
                    ids.append(None)
                    continue
                entity_id = new_id()
                entities.append(
                    {
                        "id": entity_id, "type": kind, "name": name,
                        "description": n.note[:DESCRIPTION_MAX],
                        **dfrom.columns(n.note_from),
                        "status": n.status, "merged_into": None,
                        "source": entity_source or source,
                        "created_at": w.now, "played_by": None, "role": role,
                        "needs_look": False,
                        "unique_item": True if n.unique and onto.is_a(kind, "item") else None,
                        # how big a place is, as the reader found it (#4173): a place only
                        "place_level": n.place_level if onto.is_a(kind, "place") else None,
                        "place_level_from": (
                            place_levels.READ
                            if n.place_level and onto.is_a(kind, "place")
                            else None
                        ),
                        # a place's form, from its own name (#4173 slice 6a): a place only
                        "form": n.form if onto.is_a(kind, "place") else None,
                        "form_from": (
                            place_levels.READ if n.form and onto.is_a(kind, "place") else None
                        ),
                        # Names from a list, or read from the DM's story, start unrevealed
                        # (#2404): the table's first mention of one shows it to the players.
                        # Only the DM's word that the world knows it (`shown`) opens one (#2959).
                        "hidden_from_players": not n.shown,
                        # (the players' line only for a name the world knows, never cut, #2967)
                        "players_text": n.players_text
                        if n.shown and 0 < len(n.players_text) <= PLAYERS_TEXT_MAX
                        else None,
                    }
                )  # fmt: skip
                seen = {name_key_}
                texts = [(n.name, "full", False)]
                texts += [(t, "nickname", False) for t in n.others]
                texts += [(t, "title", True) for t in n.secrets]
                for t, kind, secret in texts:
                    text, key, codes = prep[t]
                    if (key in seen or key in used) and kind != "full":
                        continue
                    seen.add(key)
                    aliases.append(
                        _new_alias(w, entity_id, text, kind, n.status, secret, None, codes)
                    )
                used |= seen
                ids.append(entity_id)
                if n.traits and is_character:
                    links.extend(_trait_rows(w, entity_id, n.traits))
            # Two statements however long the list (#253): the entries, then all their
            # names, so the campaign's write lock is held for a moment, not seconds.
            await w.insert_many(ENTITIES, entities)
            await w.insert_many(ALIASES, aliases)
            if links:  # (a new character's lineage and classes, in the same change: #2959)
                await w.insert_many(RULE_LINKS, links)
            return Written(ids + folded, w.batch)

    async def undo_names(self, guild_id: int, campaign_id: str, batch: int) -> Written[None]:
        """Take back a whole list from `add_names`. Refused unless that batch only added
        names (from the DM), and, like any undo, if any of them changed or anything links
        to them since (a connection, a mention, a DM fix): nothing is deleted silently."""
        try:
            return await self._undo_names(guild_id, campaign_id, batch)
        except TooLateToUndo:
            raise TooLateToUndo(self._too_late()) from None

    async def _undo_names(self, guild_id: int, campaign_id: str, batch: int) -> Written[None]:
        async with self._write(guild_id, campaign_id, "undo", undoes=batch) as w:
            cur = await w.conn.execute(
                "SELECT bool_and(op = 'insert' AND source = 'dm' AND table_name IN"
                " ('memory_entities', 'memory_aliases', 'memory_rule_links'))"
                # (a name or another name must be in it: a batch of rules links alone is no list)
                " AND bool_or(table_name IN ('memory_entities', 'memory_aliases')) AS names_only,"
                " count(*) AS n"
                " FROM memory_changes WHERE guild_id = %s AND campaign_id = %s AND batch = %s",
                (*w.ids, batch),
            )
            row = await cur.fetchone()
            if row is None or not row["n"]:
                raise TooLateToUndo(NOT_FOUND)
            if not row["names_only"]:
                raise MemoryRuleError(NOT_FOUND)
            cur = await w.conn.execute(
                "SELECT 1 FROM memory_heard h JOIN memory_changes c"
                " ON c.guild_id = h.guild_id AND c.campaign_id = h.campaign_id"
                " AND c.row_id = h.entity_id AND c.table_name = 'memory_entities'"
                " WHERE c.guild_id = %s AND c.campaign_id = %s AND c.batch = %s LIMIT 1",
                (*w.ids, batch),
            )
            if await cur.fetchone() is not None:  # heard in a session since: keep them
                raise MemoryRuleError(CHANGED_SINCE)
            await undo_batch(w, batch)
            return Written(None, w.batch)

    async def set_entity_type(
        self,
        guild_id: int,
        campaign_id: str,
        entity_id: str,
        type: str,
        *,
        source: str,
        role: str | None = None,
    ) -> Written[Entity]:
        """What kind of thing it is (a character, a place…) and, for a character, its role
        (an NPC, a god…): the DM's call. Looking at it clears "needs a look"."""
        if source != DM:
            raise MemoryRuleError("Only the DM can say what something is.")
        asked = type
        type, role = resolve_kind(type, role)
        if type == PERSON:
            raise MemoryRuleError(PERSON_NOT_LISTED)
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            onto.active_type(type)
            current = await _entity_row(w, entity_id)
            if current["type"] == PERSON:
                raise MemoryRuleError(PERSON_NOT_LISTED)
            if current["unnamed"]:
                raise MemoryRuleError(unnamed_mod.NAME_FIRST)
            check_named(asked, current["name"])
            if role is None and type == current["type"]:
                role = current["role"]  # same kind, no new role said: it keeps its role
            _check_role(onto, type, role, None)
            changes: dict[str, Any] = {"type": type, "role": role, "needs_look": False}
            if current["played_by"] is not None and role != PLAYER_CHARACTER:
                changes["played_by"] = None
            row = await w.update(ENTITIES, entity_id, changes)
            await states.settle_kind(w, onto, [entity_id], type)
            row = await _entity_row(w, entity_id)
            await _sync_plays(w, entity_id)
            await _recheck_companions(w, [entity_id])
            return Written(_entity(row), w.batch)

    async def rule_links(
        self, guild_id: int, campaign_id: str, entity_ids: Collection[str] | None = None
    ) -> list[RuleLink]:
        """A campaign's characters' links to the rules (species, creature type, stat
        block, class, background), or those of `entity_ids`."""
        async with self._read(guild_id, campaign_id) as scope:
            if entity_ids is None:
                rows = await scope.select(RULE_LINKS, " ORDER BY created_at, id")
            else:
                rows = await scope.select(
                    RULE_LINKS,
                    " AND entity_id = ANY(%s) ORDER BY created_at, id",
                    [sorted(entity_ids)],
                )
            return [_rule_link(r) for r in rows]

    async def set_rule_link(
        self,
        guild_id: int,
        campaign_id: str,
        entity_id: str,
        kind: str,
        name: str,
        *,
        source: str,
        rules_source: str = "",
        edition: str | None = None,
        known: bool = False,
    ) -> Written[RuleLink]:
        """Link a character to a rules entry by source and name (its species, creature
        type, stat block, class or background). A name the rules data doesn't have keeps its
        plain words with `known` false ("not in DMbot's rules"). A character has one species
        and one creature type: a new one replaces the old; classes and the rest add up.
        The DM's call (there is no screen for it yet; links come from the DM's sheet flow)."""
        if source != DM:
            raise MemoryRuleError("Only the DM can link a character to the rules.")
        _check_choice(kind, LINK_KINDS, "link kind")
        name = clean_text(name, LINK_NAME_MAX)
        if known and not rules_source:
            raise MemoryRuleError("A link to a rules entry needs its source.")
        rules_source = rules_source if known else ""
        if len(rules_source) > LINK_SOURCE_MAX:
            raise MemoryRuleError("That source name is too long.")
        if edition is not None and edition not in LINK_EDITIONS:
            raise MemoryRuleError("The edition is 2014 or 2024.")
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            entity = await _entity_row(w, entity_id)
            if entity["status"] not in LIVE or not onto.is_a(entity["type"], "character"):
                raise MemoryRuleError("Only a character is linked to the rules.")
            if kind in (SPECIES, CREATURE_TYPE):
                for old in await w.select(
                    RULE_LINKS, " AND entity_id = %s AND kind = %s", [entity_id, kind]
                ):
                    await w.delete(RULE_LINKS, old["id"])
            else:
                for old in await w.select(
                    RULE_LINKS,
                    " AND entity_id = %s AND kind = %s AND rules_source = %s AND name = %s",
                    [entity_id, kind, rules_source, name],
                ):
                    return Written(_rule_link(old), w.batch)  # already linked
            row = await w.insert(
                RULE_LINKS,
                {
                    "id": new_id(),
                    "entity_id": entity_id,
                    "kind": kind,
                    "rules_source": rules_source,
                    "name": name,
                    "edition": edition,
                    "known": known,
                    "created_at": w.now,
                },
            )
            return Written(_rule_link(row), w.batch)

    async def add_story_language(
        self, guild_id: int, campaign_id: str, entity_id: str, name: str, *, source: str
    ) -> Written[StoryLanguage | None]:
        """A language a character knows from the story (#4229): the DM's word ("dm"), or DMbot's
        read of the lore or a session ("read", until the DM checks it). Never in the graph: a
        character with a sheet keeps its languages there, so the DM is told to change the sheet and
        a read is skipped (None). A read of one the DM said no to is skipped too (None, #4362); the
        DM's own word turns that no back into a yes. Kept once per character; the DM's word on one
        DMbot read checks it."""
        name = clean_text(name, STORY_LANGUAGE_MAX)
        key = name_key(name)  # (can come out longer than the name: "ß" is "ss")
        if not key:
            raise MemoryRuleError("Give the language a name.")
        if len(key) > STORY_LANGUAGE_MAX:
            raise MemoryRuleError("That language's name is too long.")
        given_by = DM if source == DM else "read"
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            entity = await _entity_row(w, entity_id)
            if not onto.is_a(entity["type"], "character"):
                raise MemoryRuleError("Only a character knows languages.")
            if await w.get(SHEETS, entity_id, lock=False) is not None:
                if source == DM:
                    raise MemoryRuleError("This character has a sheet: change its languages there.")
                return Written(None, w.batch)
            for old in await w.select(
                STORY_LANGUAGES, " AND entity_id = %s AND name_key = %s", [entity_id, key]
            ):
                if old["given_by"] == LANGUAGE_NOT and given_by != DM:
                    return Written(None, w.batch)  # (the DM said no: never read in again, #4362)
                if given_by == DM and old["given_by"] != DM:
                    old = await w.update(STORY_LANGUAGES, old["id"], {"given_by": DM})
                return Written(_story_language(old), w.batch)
            row = await w.insert(
                STORY_LANGUAGES,
                {
                    "id": new_id(),
                    "entity_id": entity_id,
                    "name": name,
                    "name_key": key,
                    "srd": not_names.is_language(name),
                    "given_by": given_by,
                    "created_at": w.now,
                },
            )
            return Written(_story_language(row), w.batch)

    async def remove_story_language(
        self, guild_id: int, campaign_id: str, language_id: str, *, source: str
    ) -> Written[None]:
        """Take a language from the story away (the DM's call, #4229); Undo brings it back. The
        row stays as the DM's no (#4362), so no later read gives it again; the DM's own word can."""
        if source != DM:
            raise MemoryRuleError("Only the DM can change that.")
        async with self._write(guild_id, campaign_id, source) as w:
            await language_rows.say_not(w, language_id)
            return Written(None, w.batch)

    async def check_story_languages(
        self, guild_id: int, campaign_id: str, entity_id: str, *, source: str
    ) -> Written[list[str]]:
        """The DM's "these are right" (#4229): every language DMbot read for this character
        becomes the DM's word, in one change (one Undo). Returns their names."""
        if source != DM:
            raise MemoryRuleError("Only the DM can change that.")
        async with self._write(guild_id, campaign_id, source) as w:
            rows = await w.select(
                STORY_LANGUAGES,
                " AND entity_id = %s AND given_by = 'read' ORDER BY created_at, id",
                [entity_id],
            )
            for row in rows:
                await w.update(STORY_LANGUAGES, row["id"], {"given_by": DM})
            return Written([str(r["name"]) for r in rows], w.batch)

    async def has_sheet(self, guild_id: int, campaign_id: str, entity_id: str) -> bool:
        """Does this character have a sheet (#4229)? Then its languages are the sheet's, never the
        story's. Read from the sheets themselves, so one listing no languages still counts."""
        async with self._read(guild_id, campaign_id) as scope:
            return await scope.get(SHEETS, entity_id, lock=False) is not None

    async def story_languages(
        self, guild_id: int, campaign_id: str, entity_id: str
    ) -> list[StoryLanguage]:
        """One character's languages from the story, in the order they were given (#4229), as
        stored: a character that has a sheet since keeps them, hidden ("Who understands this?"
        reads the sheet). The caller shows them to the campaign's DMs only."""
        async with self._read(guild_id, campaign_id) as scope:
            rows = await scope.select(
                STORY_LANGUAGES,
                # (LANGUAGE_NOT, the DM's no: never shown, #4362)
                " AND entity_id = %s AND given_by <> 'not' ORDER BY created_at, id",
                [entity_id],
            )
        return [_story_language(r) for r in rows]

    async def languages_said_no(
        self, guild_id: int, campaign_id: str, entity_ids: Sequence[str]
    ) -> dict[str, set[str]]:
        """The languages the DM has said no to (#4362), as name keys by character: a lore upload
        never asks about one of these again ("Does Brewner speak Giant?"), since `languages_known`
        leaves them out on purpose. DM-side only."""
        if not entity_ids:
            return {}
        async with self._read(guild_id, campaign_id) as scope:
            rows = await scope.select(
                STORY_LANGUAGES,
                " AND entity_id = ANY(%s) AND given_by = 'not'",  # (LANGUAGE_NOT: a literal here)
                [list(entity_ids)],
            )
        out: dict[str, set[str]] = {}
        for r in rows:
            out.setdefault(str(r["entity_id"]), set()).add(str(r["name_key"]))
        return out

    async def languages_known(
        self, guild_id: int, campaign_id: str, entity_ids: Sequence[str]
    ) -> dict[str, list[Known]]:
        """Who understands this? (#4229): each character's languages, from its sheet when it has
        one (the source of truth) and else from the story, in one query. A character that knows
        none is left out. DM-only: the caller checks it."""
        if not entity_ids:
            return {}
        ids = list(entity_ids)
        async with self._read(guild_id, campaign_id) as scope:
            cur = await scope.conn.execute(_LANGUAGES_KNOWN, (*scope.ids, ids, *scope.ids, ids))
            rows = await cur.fetchall()
        out: dict[str, list[Known]] = {}
        for r in rows:
            name = str(r["name"]).strip()
            if name:
                out.setdefault(str(r["entity_id"]), []).append(Known(name, str(r["given_by"])))
        return out

    async def remove_rule_link(
        self, guild_id: int, campaign_id: str, link_id: str, *, source: str
    ) -> Written[None]:
        """Take a link away (the DM's call)."""
        if source != DM:
            raise MemoryRuleError("Only the DM can change that.")
        async with self._write(guild_id, campaign_id, source) as w:
            await w.delete(RULE_LINKS, link_id)
            return Written(None, w.batch)

    async def name_person(self, guild_id: int, campaign_id: str, user_id: int, name: str) -> bool:
        """Give a person entry that is still only DMbot's `Player 1234` placeholder (or its "left
        the server" wording) a real name (#4225): the member's Discord name, read by the bot with
        no privileged intent. DMbot's own act (the scan's source, logged, one Undo), never a name
        the DM chose: an entry the DM renamed or touched is left alone. The placeholder's own
        listened-for name changes with it, so nothing keeps answering to "Player 1234". Returns
        whether a name was changed."""
        try:
            name = clean_text(name)
        except MemoryRuleError:
            return False  # (nothing to call them)
        key = lookup_key(name)
        if is_dm_word(name):
            return False  # a member called "DM" is no name for an entry
        async with self._write(guild_id, campaign_id, "scan") as w:
            found = await w.select(
                ENTITIES,
                " AND type = 'person' AND played_by = %s AND status IN ('proposed', 'confirmed')",
                [user_id],
            )
            if not found:
                return False
            row = found[0]
            if row["name"] == name or row["name"] not in (
                _placeholder_name(user_id),
                left_name(user_id),
            ):
                return False
            # An entry the DM took the rename back of (an Undo) stays as it is: the sweep must not
            # undo the DM's choice a minute later.
            cur = await w.conn.execute(
                "SELECT 1 FROM memory_changes WHERE guild_id = %s AND campaign_id = %s"
                " AND table_name = 'memory_entities' AND row_id = %s AND source = 'undo' LIMIT 1",
                (*w.ids, row["id"]),
            )
            if await cur.fetchone() is not None:
                return False
            # Never the same key as another entry's secret name (as `rename_entity` refuses).
            taken = await w.select(ALIASES, " AND key = %s AND entity_id <> %s", [key, row["id"]])
            if any(t["secret"] for t in taken):
                return False
            old_key = lookup_key(row["name"])
            own = await w.select(ALIASES, " AND entity_id = %s AND key = %s", [row["id"], old_key])
            await w.update(ENTITIES, row["id"], {"name": name})
            if own:
                await w.update(
                    ALIASES,
                    own[0]["id"],
                    {"text": name, "key": key, "sound_codes": list(sound_codes(name))},
                )
            else:
                await w.insert(
                    ALIASES, _new_alias(w, str(row["id"]), name, "full", CONFIRMED, False, None)
                )
        return True

    async def placeholder_people(
        self, guild_id: int, limit: int, exclude: Sequence[int] = ()
    ) -> list[int]:
        """The first `limit` different people of this server still named `Player 1234` (or "left
        the server"), by Discord id, leaving out `exclude` (#4225): the ones the name sweep looks
        up. Never someone who said no or stopped (a refusal on record: their name is not ours to
        keep), never a player without Discord (a negative number), and never an entry whose
        rename the DM took back."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT DISTINCT e.played_by FROM memory_entities e"
                " WHERE e.guild_id = %s AND e.type = 'person' AND e.played_by > 0"
                " AND e.status IN ('proposed', 'confirmed')"
                " AND e.name IN ('Player ' || right(e.played_by::text, 4),"
                "  'Someone who left the server (' || chr(8230) || right(e.played_by::text, 4)"
                "  || ')')"
                " AND e.played_by <> ALL(%s)"
                " AND NOT EXISTS (SELECT 1 FROM consent_refusals r"
                "  WHERE r.guild_id = e.guild_id AND r.user_id = e.played_by)"
                " AND NOT EXISTS (SELECT 1 FROM memory_changes c WHERE c.guild_id = e.guild_id"
                "  AND c.campaign_id = e.campaign_id AND c.table_name = 'memory_entities'"
                "  AND c.row_id = e.id AND c.source = 'undo')"
                " ORDER BY e.played_by LIMIT %s",
                (guild_id, list(exclude), limit),
            )
            return [int(r["played_by"]) for r in await cur.fetchall()]

    async def placeholder_campaigns(self, guild_id: int, user_id: int) -> list[str]:
        """The campaigns of this server where this person is still a placeholder."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT campaign_id FROM memory_entities WHERE guild_id = %s AND type = 'person'"
                " AND played_by = %s AND status IN ('proposed', 'confirmed')"
                " AND name IN ('Player ' || right(played_by::text, 4), %s) ORDER BY campaign_id",
                (guild_id, user_id, left_name(user_id)),
            )
            return [str(r["campaign_id"]) for r in await cur.fetchall()]

    async def rename_entity(
        self,
        guild_id: int,
        campaign_id: str,
        entity_id: str,
        name: str,
        *,
        source: str,
        keep_old: bool = True,
        also_known_as: str = "",
    ) -> Written[Entity]:
        """Fix how a name is spelled (the DM's call): the entry's name and the name it's
        listened for change together, in one change (one undo). The old spelling stays as an "old
        spelling" other name, unless `keep_old` is False: a name widened to include it ("Harrow"
        to "Harrow's Keep", #2570) must not turn every "Harrow" said alone into the longer name.
        `also_known_as`: how the new name was heard ("Harrow's car" for "Harrow's Caer"), kept in
        the same change as an "old spelling" under the same guards."""
        if source != DM:
            raise MemoryRuleError("Only the DM can change a name.")
        name = clean_text(name)
        key = lookup_key(name)
        async with self._write(guild_id, campaign_id, source) as w:
            current = await _entity_row(w, entity_id)
            if current["type"] != PERSON:
                check_named(current["type"], name)
            old_key = lookup_key(current["name"])
            if key != old_key:  # never the same key as another entry's secret name
                taken = await w.select(
                    ALIASES, " AND key = %s AND entity_id <> %s", [key, entity_id]
                )
                if any(t["secret"] for t in taken):
                    raise MemoryRuleError(SPELLING_TAKEN)
            own = await w.select(ALIASES, " AND entity_id = %s AND key = %s", [entity_id, old_key])
            clash = await w.select(ALIASES, " AND entity_id = %s AND key = %s", [entity_id, key])
            if clash and clash[0]["secret"]:
                # Never turn a secret name into the name everyone hears.
                raise MemoryRuleError(SPELLING_TAKEN)
            changes: dict[str, Any] = {"name": name}
            if current["unnamed"]:
                # The DM giving a person the story never named a name (#2790): they are named now,
                # and the label they had is no name, so it is not kept as an old spelling. What it
                # said of them is kept as their description (#3736): "barmaid at Three Flags
                # Sailing with red hair" is still true of her.
                # (built from the parts and the anchor's name now, never the stored copy, which
                # may be cut short; and without the "(first seen …)", which is no fact about them)
                anchor_name = None
                if current["unnamed_anchor"] is not None:
                    anchor_name = str((await _entity_row(w, current["unnamed_anchor"]))["name"])
                said = unnamed_mod.description(
                    unnamed_mod.label(
                        unnamed_mod.without_tag(str(current["unnamed_what"] or "")), anchor_name
                    )
                )
                had = str(current["description"] or "").strip()
                if not had:
                    description = said[:DESCRIPTION_MAX]
                elif said.casefold() in had.casefold():
                    description = had  # (it says so already)
                else:  # (the DM's own words are kept whole: what the label said is cut to fit)
                    description = f"{said[: max(DESCRIPTION_MAX - len(had) - 2, 0)]}. {had}"
                    description = description.removeprefix(". ")
                changes |= {
                    "unnamed": False,
                    "unnamed_anchor": None,
                    "unnamed_role": None,
                    "unnamed_what": None,
                    "description": description,
                    # (#5333: the label's words have no recorded source, so any of them in it
                    # makes the description's source unknown; kept whole, it keeps its mark)
                    **dfrom.columns(dfrom.of_row(current) if description == had else None),
                }
                keep_old = False
            if current.get("described"):
                # The DM giving a description a name (#5173, "Give it a name…"): a name now. The
                # story's words for it stay as another name, as a merge keeps them, so the reader
                # never offers "the gemstone mine" again as something new.
                changes["described"] = None
            row = await w.update(ENTITIES, entity_id, changes)
            await _relabel_unnamed(
                w,
                name,
                await w.select(ENTITIES, " AND unnamed AND unnamed_anchor = %s", [entity_id]),
            )
            if own and (not clash or clash[0]["id"] == own[0]["id"]):
                # The same name, spelled right (listened for, and never secret).
                await w.update(
                    ALIASES,
                    own[0]["id"],
                    {
                        "text": name,
                        "key": key,
                        "sound_codes": list(sound_codes(name)),
                        "status": CONFIRMED,
                        "secret": False,
                    },
                )
            elif clash:
                # The right spelling was already one of its other names: that becomes
                # its name, and the misspelling stops being listened for.
                # kind too: it may have been an "old spelling" (a rename back, #2170).
                await w.update(
                    ALIASES, clash[0]["id"], {"text": name, "status": CONFIRMED, "kind": "full"}
                )
                if own:
                    await w.update(ALIASES, own[0]["id"], {"status": REJECTED})
            else:
                await w.insert(
                    ALIASES, _new_alias(w, entity_id, name, "full", CONFIRMED, False, None)
                )
            if keep_old:
                await self._keep_old_spelling(w, entity_id, str(current["name"]), old_key, key)
            heard = clean_text(also_known_as) if also_known_as else ""
            if heard and lookup_key(heard) not in (key, old_key):
                await self._keep_old_spelling(w, entity_id, heard, lookup_key(heard), key)
            return Written(_entity(row), w.batch)

    async def _keep_old_spelling(
        self, w: Changes, entity_id: str, old_name: str, old_key: str, new_key: str
    ) -> None:
        """The spelling a fixed name had becomes an "old spelling" other name (#2170): matched, so
        a line that says it is fixed to the new spelling and a search finds the entry, but never
        listened for. Dropped, as the old spelling always was, when it is only the new one
        written differently, when another entry has it as a name (the cleaner would turn that
        entry's lines into this one), when any secret name has it, or when it is a word the DM
        screen uses."""
        if old_key == new_key or is_dm_word(old_name):
            return
        others = await w.select(ALIASES, " AND key = %s AND entity_id <> %s", [old_key, entity_id])
        if any(o["status"] in LIVE or o["secret"] for o in others):
            return
        mine = await w.select(ALIASES, " AND entity_id = %s AND key = %s", [entity_id, old_key])
        if mine:  # it was rejected on the way (the new spelling was already another name)
            await w.update(ALIASES, mine[0]["id"], {"kind": "old", "status": CONFIRMED})
            return
        await w.insert(ALIASES, _new_alias(w, entity_id, old_name, "old", CONFIRMED, False, None))

    async def set_main_name(
        self, guild_id: int, campaign_id: str, entity_id: str, alias_id: str, *, source: str
    ) -> Written[Entity]:
        """Make one of an entry's other names its main name (the DM's call, ⭐ on the
        name card). The old main name stays one of its other names. Never a secret name:
        the main name is the one everyone sees."""
        if source != DM:
            raise MemoryRuleError("Only the DM can change a name.")
        async with self._write(guild_id, campaign_id, source) as w:
            await _entity_row(w, entity_id)
            alias = await w.get(ALIASES, alias_id)
            if alias is None or alias["entity_id"] != entity_id or alias["status"] != CONFIRMED:
                raise MemoryRuleError(NOT_FOUND)
            if alias["secret"]:
                raise MemoryRuleError("A secret name can't be the main name.")
            old = await w.get(ENTITIES, entity_id)
            assert old is not None
            kept = await w.select(
                ALIASES, " AND entity_id = %s AND key = %s", [entity_id, lookup_key(old["name"])]
            )
            if not kept:  # the old main name stays one of its other names
                await w.insert(
                    ALIASES, _new_alias(w, entity_id, old["name"], "full", CONFIRMED, False, None)
                )
            elif kept[0]["status"] != CONFIRMED:
                await w.update(ALIASES, kept[0]["id"], {"status": CONFIRMED})
            if alias["kind"] == "old":  # an old spelling made the name is listened for again
                await w.update(ALIASES, alias_id, {"kind": "full"})
            # (⭐ another name as the main one is the DM naming it: no longer a description, #5173)
            row = await w.update(ENTITIES, entity_id, {"name": alias["text"], "described": None})
            return Written(_entity(row), w.batch)

    async def set_note(
        self,
        guild_id: int,
        campaign_id: str,
        entity_id: str,
        note: str,
        *,
        source: str,
        limit: int = 200,
    ) -> Written[Entity]:
        """The note shown with a suggestion (how it was heard, or spelled out at the table, or
        what the DM wrote about it on the recap page: `limit` letters). Only a suggestion still
        waiting for the DM has one that can change."""
        note = " ".join(note.split())[:limit]
        async with self._write(guild_id, campaign_id, source) as w:
            current = await _entity_row(w, entity_id)
            if current["status"] != PROPOSED:
                raise MemoryRuleError(NOT_FOUND)
            # (#5333: the DM's own words; a scan's note is DMbot's, from lines it keeps no
            # speakers of, so unknown)
            mark = dfrom.BY_DM if source == DM else None
            row = await w.update(ENTITIES, entity_id, {"description": note, **dfrom.columns(mark)})
            return Written(_entity(row), w.batch)

    async def set_players_text(
        self,
        guild_id: int,
        campaign_id: str,
        entity_id: str,
        text: str,
        *,
        source: str,
    ) -> Written[Entity]:
        """The players' line for an entry (#2967): one short line saying what the players know it
        is or does, separate from the DM's own note, which never feeds it. Only the DM. Blank
        clears it. One change, so one Undo. A line of more than `PLAYERS_TEXT_MAX` letters is
        refused, not cut (the DM says what they mean). It is shown to a player only where the gate
        lets them see the entry under its main name."""
        if source != DM:
            raise MemoryRuleError("Only the DM can write that.")
        text = " ".join(text.split())
        if len(text) > PLAYERS_TEXT_MAX:
            raise MemoryRuleError(f"Keep it to {PLAYERS_TEXT_MAX} letters.")
        async with self._write(guild_id, campaign_id, source) as w:
            current = await _entity_row(w, entity_id)
            if current["status"] in (REJECTED, MERGED) or current["type"] == PERSON:
                raise MemoryRuleError(NOT_FOUND)
            row = await w.update(ENTITIES, entity_id, {"players_text": text or None})
            return Written(_entity(row), w.batch)

    async def confirm_entity(
        self,
        guild_id: int,
        campaign_id: str,
        entity_id: str,
        type: str,
        *,
        source: str,
        played_by: int | None = None,
        role: str | None = None,
        as_kin: bool = False,
        heard: Collection[str] | None = None,
        may_rule: Collection[str] = (),
    ) -> Written[Entity]:
        """The DM says a suggested name is real: what it is (and, for a character, its
        role), confirmed with all its names, in one change (one undo, one reload). The DM's own
        stated claims about it whose other end is kept are kept in that same change (#4636,
        `ClaimStore.keep_dm_claims_in`).

        `heard` (the new name card, #5133 slice 3c-2b): the other spellings it was heard as. They
        are not kept as its names: each one in `may_rule` (the pure guard's, `heard_rules`) that
        no other entry has as a name and that has no rule yet becomes a "change to" rule for the
        Cleaner; the rest are dropped. All in this same change, so one Undo takes back the yes and
        the rules; `Written.rules` names the rules made.

        `as_kin` (#4636 part 1): an unnamed person kept because the character it hangs off is
        kept ("Brewner's daughter"). An unnamed person is the DM's alone anyway, but once the DM
        names it, it is never more visible than its tie: it is kept hidden from players, in this
        same change, when its character is, or when any tie between the two (kept or waiting) is
        secret (`_kin_hidden`)."""
        if source != DM:
            raise MemoryRuleError("Only the DM can confirm that.")
        asked = type
        type, role = resolve_kind(type, role)
        if type == PERSON:
            raise MemoryRuleError(PERSON_NOT_LISTED)
        async with self._write(guild_id, campaign_id, source) as w:
            await _check_player(w, played_by)
            onto = await _load_ontology(w)
            onto.active_type(type)
            _check_role(onto, type, role, played_by)
            before = await _entity_row(w, entity_id)
            check_named(asked, before["name"])
            # (only an unnamed person is kept as kin: a named entry passed in is left as it is)
            kin = as_kin and bool(before["unnamed"])
            if kin and not await _kin_ties(w, before):
                raise MemoryRuleError(NO_KIN_TIE)
            hide = kin and await _kin_hidden(w, before)
            # A session's new name said only while the party was split: kept from the players who
            # weren't there (#4037), in this same update (one change per entry, one Undo).
            scene = (
                None
                if role == PLAYER_CHARACTER or played_by is not None
                else await name_scene(w, before)
            )
            row = await w.update(
                ENTITIES,
                entity_id,
                {
                    "type": type,
                    "role": role,
                    "status": CONFIRMED,
                    "played_by": played_by,
                    "needs_look": False,
                    "unique_item": None,
                    **_note_cleared(before),
                    **({"hidden_from_players": True} if scene is not None or hide else {}),
                },
            )
            learned = await learn_names_in_scene(w, entity_id, scene) if scene is not None else 0
            # (never the name itself, nor a one-word spelling of it that differs by capitals only)
            spelled = {
                name_key(h) for h in heard or () if not heard_rules.only_capitals(before["name"], h)
            } - {name_key(before["name"])}
            made = await self._heard_rules(w, entity_id, spelled, may_rule) if spelled else ()
            for alias in await w.select(
                ALIASES, " AND entity_id = %s AND status = 'proposed'", [entity_id]
            ):
                await w.update(ALIASES, alias["id"], {"status": CONFIRMED})
            await states.settle_kind(w, onto, [entity_id], type)
            await _forget_quotes(
                w, [entity_id] if before.get("source") == BACKGROUND_SOURCE else []
            )
            row = await _entity_row(w, entity_id)
            await _sync_plays(w, entity_id)
            if kin:  # (its stated tie to its character, in this same change: #4636 part 1)
                await self._keep_kin_ties(w, before)
            # (#4636: the DM's own words about it, once its other end is kept too, in this same
            # change, never asked as questions any more)
            from dmbot.memory.claims import ClaimStore

            await ClaimStore(self).keep_dm_claims_in(w, [entity_id])
            await _rematch_pins(w, entity_id)  # (a map's pin with its name, #4670)
            said = "" if scene is None else "group" if learned else "unknown"
            return Written(_entity(row), w.batch, split=said, rules=made)

    @staticmethod
    async def _heard_rules(
        w: Changes, entity_id: str, spelled: set[str], may_rule: Collection[str]
    ) -> tuple[str, ...]:
        """`confirm_entity`'s heard spellings (#5133 slice 3c-2b): each of this entry's names with
        one of these keys is dropped, and becomes a "change to" rule when the pure guard allowed it,
        no other entry has it as a name (a name, a "not a name", a secret one: a rule would rewrite
        it) and no rule for those words exists yet (a "keep as heard" wins over any fix)."""
        allowed = {name_key(m) for m in may_rule}
        made: list[str] = []
        for alias in await w.select(ALIASES, " AND entity_id = %s", [entity_id]):
            key = alias["key"]
            # (only what was heard: a misheard spelling, or the one a rename kept; a short form
            # inside the name, "Vane" for "Oskar Vane", or a DM's nickname stays one of its names)
            if key not in spelled or alias["kind"] not in HEARD_KINDS:
                continue
            await w.delete(ALIASES, alias["id"])
            text = clean_text(alias["text"])
            heard_key = lookup_key(text)
            if (
                key not in allowed
                or await w.select(ALIASES, " AND key = %s AND entity_id <> %s", [key, entity_id])
                or await w.select(CORRECTIONS, " AND heard_key = %s", [heard_key])
            ):
                continue
            await w.insert(
                CORRECTIONS,
                {
                    "id": new_id(),
                    "heard": text,
                    "heard_key": heard_key,
                    "entity_id": entity_id,
                    "action": FIX,
                    "source": DM,
                    "created_at": w.now,
                },
            )
            made.append(text)
        return tuple(made)

    async def has_kin_tie(self, guild_id: int, campaign_id: str, entity_id: str) -> bool:
        """Whether an unnamed relative has a stated tie to its character (`_kin_ties`): what a
        dry run of the sure step counts by, as `confirm_entity(as_kin=True)` checks it. Read
        only."""
        async with self._read(guild_id, campaign_id) as scope:
            row = await scope.get(ENTITIES, entity_id, lock=False)
            return row is not None and await _kin_ties(scope, row) > 0  # type: ignore[arg-type]

    async def _keep_kin_ties(self, w: Changes, row: Mapping[str, Any]) -> int:
        """Keep an unnamed relative's stated ties to its character with it, in its keep's own
        write (#4636 part 1, Supervisor's send-back): so the DM is not asked the tie instead of the
        name, and one Undo takes both back. Each waiting one is kept as the backstory keep keeps
        it (`backstory_keep.keep_all`): the DM's, unrevealed (the relative is the DM's alone until
        named, so the table has not said it), secret when the line was, known by the backstory's
        own character, its family role's direction kept. A waiting connection already in the
        graph is kept (its status upgraded, never made secret). One DMbot worked out, assumed or
        handed over stays a question. The waiting rows are taken off the list in this same write.
        How many were kept."""
        anchor_id = str(row["unnamed_anchor"])
        pair = (*w.ids, row["id"], anchor_id, anchor_id, row["id"])
        between = (
            " WHERE guild_id = %s AND campaign_id = %s"
            " AND ((subject_id = %s AND object_id = %s) OR (subject_id = %s AND object_id = %s))"
        )
        kept = 0
        cur = await w.conn.execute(
            "SELECT id, subject_id, predicate, object_id, quote, secret, detail, decided, known_by,"
            " upload FROM backstory_links" + between + " AND inferred_reason = ''"
            " AND NOT assumed AND hand_over = '' ORDER BY created_at",
            pair,
        )
        for link in await cur.fetchall():
            made, _flags = await self.add_relation_in(
                w, str(link["subject_id"]), str(link["predicate"]), str(link["object_id"]),
                confidence=1.0, status=CONFIRMED, detail=str(link["detail"]),
                secret=bool(link["secret"]), unrevealed=True,
                directional=kin.directional(str(link["detail"])),
                decided=str(link["decided"]) or None, keep_flags=True,
            )  # fmt: skip
            known_by = str(link["known_by"])
            if known_by and not link["secret"]:
                # (the uploader's character knows it from the start, as `add_relation` does)
                try:
                    held = (await knowers.connection_knowers(w, [made.id])).get(made.id, [])
                    if known_by not in held:
                        fresh = not await knowers.holds(w, "connection", made.id, known_by)
                        # (`held` is player characters only: an NPC who knows it stays, #4972)
                        await knowers.set_connection_knowers(
                            w, made.id, [*held, known_by], players_only=True
                        )
                        if fresh:  # (the backstory's own character: never copied, #4795)
                            await knowers.mark_backstory(w, "connection", made.id, known_by)
                except MemoryRuleError:
                    log.info("A kept tie's first knower was refused")
            if link["upload"]:  # (where it came from, for the DM's "Why?", #2946)
                # (a waiting backstory link is queued only by the 📜 read or the website's lore
                # upload, both confirmed as the DM's own writing, #3742)
                await w.conn.execute(
                    "INSERT INTO memory_link_sources (guild_id, campaign_id, relation_id, label,"
                    " quote, created_at, inferred_reason, upload_kind)"
                    " VALUES (%s, %s, %s, %s, %s, %s, '', %s) ON CONFLICT DO NOTHING",
                    (
                        *w.ids, made.id, str(link["upload"])[:120], str(link["quote"])[:240],
                        w.now, UPLOAD_OWN_WRITING,
                    ),
                )  # fmt: skip
            # (answered: off the list in this same write, as the DM's own keep takes it off)
            await w.conn.execute(
                "DELETE FROM backstory_links WHERE guild_id = %s AND campaign_id = %s AND id = %s",
                (*w.ids, link["id"]),
            )
            kept += 1
        for rel in await w.select(
            RELATIONS,
            " AND status = %s AND ((subject_id = %s AND object_id = %s)"
            " OR (subject_id = %s AND object_id = %s))",
            [PROPOSED, row["id"], anchor_id, anchor_id, row["id"]],
        ):
            await self.add_relation_in(
                w, str(rel["subject_id"]), str(rel["predicate"]), str(rel["object_id"]),
                confidence=1.0, status=CONFIRMED, detail=str(rel["detail"]), keep_flags=True,
            )  # fmt: skip
            kept += 1
        return kept

    async def confirm_kinds(
        self,
        guild_id: int,
        campaign_id: str,
        entity_ids: Sequence[str],
        type: str,
        *,
        source: str,
        role: str | None = None,
    ) -> Written[int]:
        """The DM says what a whole group of suggested names is (📥 Add many: "every
        'wizard' is an NPC"): each still waiting is confirmed as that kind, with its names,
        in one change. Returns how many were confirmed."""
        if source != DM:
            raise MemoryRuleError("Only the DM can confirm that.")
        asked = type
        type, role = resolve_kind(type, role)
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            onto.active_type(type)
            _check_role(onto, type, role, None)
            if asked == "creature":
                for row in await w.select(ENTITIES, " AND id = ANY(%s)", [sorted(set(entity_ids))]):
                    check_named(asked, row["name"])
            if role == PLAYER_CHARACTER:
                raise MemoryRuleError("A player's character needs its player.")
            # A few statements for the whole group, not a chain per name (#580). Names
            # checked or removed since aren't proposed any more, so they're left alone.
            # Names read from the DM's story lose their quote with the decision (#2167). One
            # change per entry (a second change to the same entry in one batch could not be
            # undone), so the two groups are changed apart.
            wanted = sorted(set(entity_ids))
            quoted_ids = [
                str(r["id"])
                for r in await w.select(
                    ENTITIES,
                    " AND status = 'proposed' AND source = %s AND id = ANY(%s)",
                    [BACKGROUND_SOURCE, wanted],
                )
            ]
            quoted_set = set(quoted_ids)
            plain = [i for i in wanted if i not in quoted_set]
            # A session's new name said only while the party was split (#4037): hidden in the
            # same update, so each entry still changes once in this batch.
            scenes: dict[str, tuple[str, ...]] = {}
            for r in await w.select(ENTITIES, " AND status = 'proposed' AND id = ANY(%s)", [plain]):
                found = await name_scene(w, r)
                if found is not None:
                    scenes[str(r["id"])] = found
            fields = {"type": type, "role": role, "status": CONFIRMED, "needs_look": False}
            confirmed = []
            for group, extra in (
                (quoted_ids, {"description": ""}),
                ([i for i in plain if i not in scenes], {}),
                (sorted(scenes), {"hidden_from_players": True}),
            ):
                confirmed += await w.update_where(
                    ENTITIES,
                    {**fields, **extra},
                    # (a person the story never named is not retyped in bulk: #2790; nor an entry
                    # with a player, which would keep its player on a kind that has none and a
                    # backup refuses: it waits for its own card, #4244)
                    " AND status = 'proposed' AND NOT unnamed AND played_by IS NULL"
                    " AND id = ANY(%s)",
                    [group],
                )
            heard = not_told = 0  # (said only while split: the group knows it / nobody does)
            for row in confirmed:
                if str(row["id"]) in scenes:
                    if await learn_names_in_scene(w, str(row["id"]), scenes[str(row["id"])]):
                        heard += 1
                    else:
                        not_told += 1
            ids = [row["id"] for row in confirmed]
            await states.settle_kind(w, onto, ids, type)
            await _forget_quotes(w, [r["id"] for r in confirmed if r["id"] in quoted_set])
            if ids:
                await w.update_where(
                    ALIASES,
                    {"status": CONFIRMED},
                    " AND status = 'proposed' AND entity_id = ANY(%s)",
                    [ids],
                )
            # (#4636: the DM's own words about each, as `confirm_entity` keeps them)
            from dmbot.memory.claims import ClaimStore

            await ClaimStore(self).keep_dm_claims_in(w, [str(i) for i in ids])
            return Written(len(ids), w.batch, split_counts=(heard, not_told))

    async def rejected_keys(self, guild_id: int, campaign_id: str) -> set[str]:
        """The names the DM said are not names ("Not a name"), as keys: a subset of `known_keys`,
        so a reader can say why it left a name out (docs/design/session_names.md, slice 2)."""
        async with self._read(guild_id, campaign_id) as scope:
            cur = await scope.conn.execute(
                "SELECT a.key FROM memory_aliases a JOIN memory_entities e"
                " ON e.guild_id = a.guild_id AND e.campaign_id = a.campaign_id"
                " AND e.id = a.entity_id"
                " WHERE a.guild_id = %s AND a.campaign_id = %s AND e.status = 'rejected'",
                scope.ids,
            )
            return {str(r["key"]) for r in await cur.fetchall()}

    async def known_keys(self, guild_id: int, campaign_id: str) -> set[str]:
        """Every name and word DMbot already has an answer for in this campaign, whatever
        the answer: names (rejected ones too, so "Not a name" sticks) and "keep as heard"
        and "change to" rules. The after-session scan never suggests these again."""
        async with self._read(guild_id, campaign_id) as scope:
            cur = await scope.conn.execute(
                "SELECT key FROM memory_aliases WHERE guild_id = %s AND campaign_id = %s"
                " UNION SELECT heard_key FROM memory_corrections"
                " WHERE guild_id = %s AND campaign_id = %s",
                (*scope.ids, *scope.ids),
            )
            return {str(r["key"]) for r in await cur.fetchall()}

    async def calendar_keys(self, guild_id: int, campaign_id: str) -> set[str]:
        """The name keys of the campaign's calendar (#5364): its months, seasons, festivals and
        weekdays and the extra day. The name finders leave them out, so "Summer" or "Midwinter" is
        never offered as a new name. **Not** `known_keys`: that is "names DMbot holds", which lore
        reads and the recap treat as entries; a calendar word is not one. A character or place
        that shares a calendar word is added by hand (a known limit). Nothing for Days or a
        definition that no longer reads."""
        async with self._read(guild_id, campaign_id) as scope:
            cur = await scope.conn.execute(
                "SELECT calendar_kind, calendar_def FROM game_clocks"
                " WHERE guild_id = %s AND campaign_id = %s",
                scope.ids,
            )
            clock = await cur.fetchone()
        if clock is None:
            return set()
        return {name_key(n) for n in calendar_names(clock["calendar_kind"], clock["calendar_def"])}

    async def calendar_words(self, guild_id: int, campaign_id: str) -> list[str]:
        """The campaign's calendar words as its calendar spells them ("Ches'tal", "Midwinter"), for
        the name reader, which matches the lines' own spelling (#5378); `calendar_keys` is the same
        set as name keys. Empty for Days, no clock, or a definition that no longer reads."""
        async with self._read(guild_id, campaign_id) as scope:
            cur = await scope.conn.execute(
                "SELECT calendar_kind, calendar_def FROM game_clocks"
                " WHERE guild_id = %s AND campaign_id = %s",
                scope.ids,
            )
            clock = await cur.fetchone()
        if clock is None:
            return []
        return sorted(set(calendar_names(clock["calendar_kind"], clock["calendar_def"])))

    async def refused_spellings(self, guild_id: int, campaign_id: str) -> set[tuple[str, str]]:
        """(entry id, `name_key`) of every other name the DM turned down: "No, two places" (#3037)
        is remembered, so that spelling is never offered as the same place again."""
        async with self._read(guild_id, campaign_id) as scope:
            cur = await scope.conn.execute(
                "SELECT entity_id, text FROM memory_aliases WHERE guild_id = %s"
                " AND campaign_id = %s AND status = 'rejected'",
                scope.ids,
            )
            return {(str(r["entity_id"]), name_key(str(r["text"]))) for r in await cur.fetchall()}

    async def record_link_source(
        self,
        guild_id: int,
        campaign_id: str,
        relation_id: str,
        label: str,
        quote: str = "",
        inferred: str = "",
        *,
        kind: str,
    ) -> None:
        """Remember the upload a connection was kept from (#2946), so the graph's line panel can
        tell the DM. The label is the DM's own name for the upload, cut to the column's limit;
        a connection that has one keeps the first. `quote`: the reader's own quote for the line
        (cut to 240), for the DM's "Why?" on the line panel (#3606), shown to the DM alone.
        `inferred`: why DMbot inferred it (#2959 item 5), "" for a stated one, so the "Why?" never
        reads an inference as the DM's own text. Nothing else about the upload is stored.

        `kind` (#3742): `UPLOAD_OWN_WRITING` for the DM's own lore or backstory (the 📜 read,
        confirmed as own writing), else `UPLOAD_UNKNOWN`. It has no default, so a caller that reads
        any other material (a shared adventure) must say so: the graph-improvement poster posts a
        lore quote only from the DM's own writing."""
        if kind not in UPLOAD_KINDS:
            raise ValueError(f"unknown upload kind {kind!r}")
        label = clean_text(label)[:120]
        # spaces collapsed; control and zero-width characters dropped (the database refuses a NUL)
        quote = " ".join(
            "".join(
                c for c in unicodedata.normalize("NFC", quote) if unicodedata.category(c) != "Cf"
            ).split()
        )
        quote = "".join(c for c in quote if c.isprintable())[:240]
        if not label:
            return
        async with self._db.guild(guild_id) as conn:
            await conn.execute(
                "INSERT INTO memory_link_sources (guild_id, campaign_id, relation_id, label,"
                " quote, created_at, inferred_reason, upload_kind)"
                " SELECT %s, %s, id, %s, %s, %s, %s, %s"
                " FROM memory_relations WHERE guild_id = %s AND campaign_id = %s AND id = %s"
                " ON CONFLICT DO NOTHING",
                (
                    guild_id,
                    campaign_id,
                    label,
                    quote,
                    int(time.time()),
                    " ".join(inferred.split())[:80],
                    kind,
                    guild_id,
                    campaign_id,
                    relation_id,
                ),
            )

    async def record_name_sources(
        self,
        guild_id: int,
        campaign_id: str,
        entity_ids: Collection[str],
        *,
        upload_key: str,
        label: str,
        headings: Mapping[str, str] | None = None,
    ) -> int:
        """Remember the upload a read made these entries from (#3675 Part B), for the Names page's
        "found in this lore document" filter. `upload_key`: the website's lore upload id when there
        is one, else the label, so a re-read of the same upload is one row. The label is the DM's
        own name for the upload (it can name a private backstory), cut to the column's limit, and
        is only ever given to the DM. `headings` (#5050): by entry id, the heading of the upload's
        section the name was read under (`lore_knowledge.first_headings`), for the character
        card's "In your lore: …, under '…'"; the DM's own words, so DM-only like the label; no key
        when there was none. Ids, the label, a heading and a time only. An entry that is gone by
        now is left out quietly. Returns how many rows are new."""
        # (`clean_text` refuses an empty text: no label records nothing, and no key is the label)
        label = clean_text(label)[:120] if label.strip() else ""
        upload_key = clean_text(upload_key)[:120] if upload_key.strip() else label
        ids = sorted(set(entity_ids))
        if not label or not ids:
            return 0
        # (cut to the column's limit; a heading only ever comes from `Sections`, which keeps it
        # under that, so this is a guard, not a rule)
        heads = [
            clean_text(h)[:SECTION_MAX] if (h := (headings or {}).get(i, "")).strip() else ""
            for i in ids
        ]
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "INSERT INTO memory_name_sources (guild_id, campaign_id, entity_id, upload_key,"
                " label, created_at, heading) SELECT %s, %s, e.id, %s, %s, %s, h.heading"
                " FROM memory_entities e JOIN unnest(%s::text[], %s::text[]) AS h(id, heading)"
                " ON h.id = e.id WHERE e.guild_id = %s AND e.campaign_id = %s"
                " ON CONFLICT DO NOTHING",
                (
                    guild_id,
                    campaign_id,
                    upload_key,
                    label,
                    int(time.time()),
                    ids,
                    heads,
                    guild_id,
                    campaign_id,
                ),
            )
            return int(cur.rowcount)

    async def name_sources(
        self, guild_id: int, campaign_id: str, entity_id: str
    ) -> list[tuple[str, str]]:
        """(upload key, label) of each upload one entry was read from, earliest first, including
        what was read into entries merged into it (a merge leaves their rows where they were, so
        its Undo needs nothing here). A DM-only reader: the label can name a private backstory."""
        return [
            (k, label)
            for k, label, _at in await self.name_uploads(guild_id, campaign_id, entity_id)
        ]

    async def name_uploads(
        self, guild_id: int, campaign_id: str, entity_id: str
    ) -> list[tuple[str, str, int]]:
        """`name_sources` with the time each upload was first read for this entry, for "where was
        it said?" when the sentence itself is gone (#4554). Same DM-only rule."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "WITH RECURSIVE family(id) AS ("
                " SELECT %s::text"
                " UNION SELECT e.id FROM memory_entities e JOIN family f ON e.merged_into = f.id"
                " WHERE e.guild_id = %s AND e.campaign_id = %s)"
                " SELECT s.upload_key, min(s.label) AS label, min(s.created_at) AS at"
                " FROM memory_name_sources s JOIN family f ON s.entity_id = f.id"
                " WHERE s.guild_id = %s AND s.campaign_id = %s"
                " GROUP BY s.upload_key ORDER BY at, s.upload_key",
                (entity_id, guild_id, campaign_id, guild_id, campaign_id),
            )
            return [
                (str(r["upload_key"]), str(r["label"]), int(r["at"])) for r in await cur.fetchall()
            ]

    async def lore_origin(
        self, guild_id: int, campaign_id: str, entity_id: str
    ) -> tuple[str, str] | None:
        """(the label, the heading or "") of the earliest upload one entry was read from, merged
        entries' included as `name_uploads` follows them, for the character card's "In your lore:
        *<label>*, under '<heading>'" (#5050); None when no upload made it. DM-only, like the
        label."""
        found = await self.lore_origin_at(guild_id, campaign_id, entity_id)
        return None if found is None else (found[0], found[1])

    async def lore_origin_at(
        self, guild_id: int, campaign_id: str, entity_id: str
    ) -> tuple[str, str, int] | None:
        """`lore_origin`, and when that upload was read (Unix seconds), so the card can say which
        came first, the lore or the table (#5050 ruling)."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "WITH RECURSIVE family(id) AS ("
                " SELECT %s::text"
                " UNION SELECT e.id FROM memory_entities e JOIN family f ON e.merged_into = f.id"
                " WHERE e.guild_id = %s AND e.campaign_id = %s)"
                " SELECT s.label, s.heading, s.created_at FROM memory_name_sources s JOIN family f"
                " ON s.entity_id = f.id WHERE s.guild_id = %s AND s.campaign_id = %s"
                " ORDER BY s.created_at, s.upload_key, (s.heading = ''), s.entity_id LIMIT 1",
                (entity_id, guild_id, campaign_id, guild_id, campaign_id),
            )
            row = await cur.fetchone()
            if row is None:
                return None
            return str(row["label"]), str(row["heading"]), int(row["created_at"])

    async def link_source(
        self, guild_id: int, campaign_id: str, relation_id: str
    ) -> tuple[str, str, str] | None:
        """(the upload's label, the reader's quote, why DMbot inferred it or "") a connection was
        kept from (#2946, #3606, #2959 item 5), or None. A DM-only reader, as the website's
        link-sources door is: the quote is the DM's own text. Read by Discord's connection page
        for its "Why?"."""
        async with self._read(guild_id, campaign_id) as scope:
            cur = await scope.conn.execute(
                "SELECT label, quote, inferred_reason FROM memory_link_sources"
                " WHERE guild_id = %s AND campaign_id = %s AND relation_id = %s",
                (*scope.ids, relation_id),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        return str(row["label"]), str(row["quote"] or ""), str(row["inferred_reason"] or "")

    async def add_npc_guesses(
        self, guild_id: int, campaign_id: str, guesses: Sequence[tuple[str, str, float]]
    ) -> int:
        """DMbot's guesses that an NPC or a group knows a lore name, (entry, knower, certainty),
        kept waiting until the DM confirms the name (#2959; `knowers.apply_waiting_guesses`).
        Ids and a number only. A pair whose entry or knower is gone, or that waits already, is
        left out. Returns how many are new."""
        rows = [(e, k, round(c, 2)) for e, k, c in guesses if e != k and 0.0 < c < 1.0]
        if not rows:
            return 0
        added = 0
        now = int(time.time())
        async with self._db.guild(guild_id) as conn:
            for entity_id, knower_id, sure in rows:
                cur = await conn.execute(
                    "INSERT INTO memory_npc_guesses (guild_id, campaign_id, entity_id, knower_id,"
                    " confidence, created_at) SELECT %s, %s, e.id, k.id, %s, %s"
                    " FROM memory_entities e JOIN memory_entities k"
                    " ON k.guild_id = e.guild_id AND k.campaign_id = e.campaign_id AND k.id = %s"
                    " WHERE e.guild_id = %s AND e.campaign_id = %s AND e.id = %s"
                    " ON CONFLICT DO NOTHING",
                    (guild_id, campaign_id, sure, now, knower_id, guild_id, campaign_id,
                     entity_id),
                )  # fmt: skip
                added += cur.rowcount
        return int(added)

    async def add_guessed_knowers(
        self,
        guild_id: int,
        campaign_id: str,
        kind: str,
        statement_id: str,
        guesses: Mapping[str, float],
        *,
        source: str,
    ) -> Written[int]:
        """DMbot's guesses of which NPCs and groups know a statement the DM just kept (a lore
        connection, #2959): `knowers.add_guessed`, in a change of its own (its Undo takes them
        back). Only on the DM's own press."""
        if source != DM:
            raise MemoryRuleError("Only the DM's press keeps DMbot's guesses.")
        async with self._write(guild_id, campaign_id, source) as w:
            return Written(await knowers.add_guessed(w, kind, statement_id, guesses), w.batch)

    async def _confirm_group_memberships(self, w: Changes, entity_id: str) -> None:
        """A name the DM just confirmed takes the memberships the group button decided for it
        (#3383, part 2): a `member_of` the DM proposed for it while it waited becomes a fact."""
        for r in await w.select(
            RELATIONS,
            " AND subject_id = %s AND predicate = 'member_of' AND status = 'proposed'"
            " AND source = %s",
            [entity_id, DM],
        ):
            await self.add_relation_in(
                w, entity_id, "member_of", str(r["object_id"]), confidence=1.0, status=CONFIRMED
            )

    async def set_entity_status(
        self, guild_id: int, campaign_id: str, entity_id: str, status: str, *, source: str
    ) -> Written[Entity]:
        _check_choice(status, FACT_STATUSES, "entity status")
        async with self._write(guild_id, campaign_id, source) as w:
            return Written(await self._set_status_in(w, entity_id, status, source), w.batch)

    async def _set_status_in(self, w: Changes, entity_id: str, status: str, source: str) -> Entity:
        """`set_entity_status` inside a change already open, so one change can turn down several
        (#4227) with everything a single "Not a name" does."""
        current = await _entity_row(w, entity_id, allow_rejected=True)
        check_status_change(current["status"], status, source)
        row = await w.update(
            ENTITIES,
            entity_id,
            {"status": status, **(_note_cleared(current) if status != PROPOSED else {})},
        )
        if status == CONFIRMED and source == DM:
            await self._confirm_group_memberships(w, entity_id)
            # (DMbot's guesses of who knows this name, waiting for this yes: #2959)
            await knowers.apply_waiting_guesses(w, entity_id)
        if status == CONFIRMED:
            await _rematch_pins(w, entity_id)
        await _forget_quotes(
            w, [entity_id] if status != PROPOSED and _note_cleared(current) else []
        )
        if status == REJECTED:
            # A rejected entry is not a name at the table any more, so the DM's word that it is
            # a book entry (#1715) goes, freeing that book entry for the right one; Undo of
            # this change brings it back.
            for link in await w.select(PLAN_SAME_AS, " AND entity_id = %s", [entity_id]):
                await w.delete(PLAN_SAME_AS, link["id"])
        if current["role"] == PLAYER_CHARACTER:
            await _sync_plays(w, entity_id)  # a rejected character has no player
        if status == REJECTED:
            await _let_go_of_anchored(w, entity_id)
        return _entity(row)

    async def split_waiting_name(
        self, guild_id: int, campaign_id: str, entity_id: str, *, source: str
    ) -> Written[SplitName]:
        """The DM's "These are separate names" (#3383): a name still waiting for an answer that is
        really a list ("Aldmoor, Quillgate, Fenwick") becomes one waiting name for each part, in
        one change (one Undo). A part the campaign already holds is joined to its entry quietly.
        The waiting claims that name the list are made again for each part, and the list itself
        is turned down so no reader offers it again. Refused when the name is not a waiting list
        (nothing is changed). Undo (`undo`) works until any part is answered, as for any batch."""
        if source != DM:
            raise MemoryRuleError("Only the DM can split a name.")
        async with self._write(guild_id, campaign_id, source) as w:
            current = await _entity_row(w, entity_id)
            if current["status"] != PROPOSED:
                raise MemoryRuleError(NOT_FOUND)
            others = await w.select(ENTITIES, " AND status IN ('proposed', 'confirmed')")
            all_aliases = await w.select(ALIASES, " AND status <> 'rejected'")
            held = {lookup_key(str(a["text"])) for a in all_aliases}
            parts = split_list(
                str(current["name"]), known=held - {lookup_key(str(current["name"]))}, dm=True
            )
            if len(parts) < 2:
                raise MemoryRuleError(NOT_A_LIST)
            by_key: dict[str, str] = {}
            for a in all_aliases:
                by_key.setdefault(str(a["key"]), str(a["entity_id"]))
            live = {str(e["id"]) for e in others}
            made: list[str] = []
            joined: list[str] = []
            keep = set(parts)  # the parts that are entries now (claims are made only for those)
            turned_down = {
                str(a["key"]) for a in await w.select(ALIASES, " AND status = 'rejected'")
            } | {
                lookup_key(str(e["name"]))
                for e in await w.select(ENTITIES, " AND status = 'rejected'")
            }
            new_ids: list[str] = []
            for part in parts:
                key = lookup_key(part)
                if by_key.get(key) in live:
                    joined.append(part)
                    continue
                kind = str(current["type"])
                try:
                    check_named(kind, part)
                except MemoryRuleError:
                    keep.discard(part)
                    continue  # not a name DMbot can keep: that part is left out
                if key in turned_down:
                    keep.discard(part)
                    continue  # the DM already said this is not a name: not asked again
                row = await w.insert(
                    ENTITIES,
                    {
                        "id": new_id(), "type": kind, "name": part, "role": current["role"],
                        "description": current["description"], "status": PROPOSED,
                        **{c: current[c] for c in dfrom.COLUMNS},  # (the same words: #5333)
                        "merged_into": None, "source": current["source"],
                        "created_at": w.now, "played_by": None,
                        "needs_look": False, "unique_item": None,
                    },
                )  # fmt: skip
                await w.insert(
                    ALIASES, _new_alias(w, str(row["id"]), part, "full", PROPOSED, False, None)
                )
                new_ids.append(str(row["id"]))
                by_key[key] = str(row["id"])
                made.append(part)
            old_key = lookup_key(str(current["name"]))
            for claim in await w.select(CLAIMS, " AND status = 'proposed'"):
                if (
                    lookup_key(str(claim["subject"])) != old_key
                    and lookup_key(str(claim["object"])) != old_key
                ):
                    continue
                subjects = (
                    parts if lookup_key(str(claim["subject"])) == old_key else [claim["subject"]]
                )
                objects = (
                    parts if lookup_key(str(claim["object"])) == old_key else [claim["object"]]
                )
                for subject in subjects:
                    for obj in objects:
                        await w.insert(
                            CLAIMS, {**claim, "id": new_id(), "subject": subject, "object": obj}
                        )
                # (claims are not in the change log, so the original is kept, set aside, for Undo)
                await w.update(
                    CLAIMS, claim["id"], {"status": CLAIM_DROPPED, "reason": SPLIT_REASON}
                )
            # The list is turned down like any "Not a name" (its own cleanup, its other name too).
            await w.update(ENTITIES, entity_id, {"status": REJECTED, **_note_cleared(current)})
            for link in await w.select(PLAN_SAME_AS, " AND entity_id = %s", [entity_id]):
                await w.delete(PLAN_SAME_AS, link["id"])
            await _let_go_of_anchored(w, entity_id)
            for alias in await w.select(ALIASES, " AND entity_id = %s", [entity_id]):
                await w.update(ALIASES, alias["id"], {"status": REJECTED})
            await _copy_name_sources(w, entity_id, new_ids)  # (each part is from the list's upload)
            await _copy_name_session(w, entity_id, new_ids)  # (and from its session, #4043)
            return Written(SplitName(tuple(parts), tuple(made), tuple(joined)), w.batch)

    async def undo_split(
        self, guild_id: int, campaign_id: str, batch: int, name: str
    ) -> Written[None]:
        """Take back "These are separate names" (#3383): `undo` for the batch, and the waiting
        claims it set aside (claims are not in the change log) come back as they were, with the
        copies made for the parts removed. Refused, like any undo, once any part was answered.
        `name` is the list as it was before the split."""

        async def put_back(w: Changes) -> None:
            key = lookup_key(name)
            parts = set(split_list(name, dm=True))
            for claim in await w.select(
                CLAIMS, " AND status = %s AND reason = %s", [CLAIM_DROPPED, SPLIT_REASON]
            ):
                subject, obj = lookup_key(str(claim["subject"])), lookup_key(str(claim["object"]))
                if key not in (subject, obj):
                    continue
                subjects = parts if subject == key else {str(claim["subject"])}
                objects = parts if obj == key else {str(claim["object"])}
                for copy in await w.select(CLAIMS, " AND status = %s", [CLAIM_PROPOSED]):
                    if (
                        copy["relationship"] == claim["relationship"]
                        and list(copy["lines"]) == list(claim["lines"])
                        and str(copy["subject"]) in subjects
                        and str(copy["object"]) in objects
                    ):
                        await w.delete(CLAIMS, copy["id"])
                await w.update(CLAIMS, claim["id"], {"status": CLAIM_PROPOSED, "reason": ""})

        return await self.undo(guild_id, campaign_id, batch, after=put_back)

    async def group_hints(self, guild_id: int, campaign_id: str, entity_id: str) -> list[GroupHint]:
        """The known groups a waiting list of names may be (#3383, part 2): every listed name, or
        all but one, already belongs to the group (`member_of`). Up to three, the best fit first.
        Read only. Version 1 reads membership only; the cited line naming the parts together is a
        later signal that needs the transcript lines of the waiting name."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            current = await scope.get(ENTITIES, entity_id)
            if current is None or current["status"] != PROPOSED:
                return []
            aliases = await scope.select(ALIASES, " AND status <> 'rejected'")
            held = {lookup_key(str(a["text"])) for a in aliases}
            parts = split_list(
                str(current["name"]), known=held - {lookup_key(str(current["name"]))}, dm=True
            )
            if len(parts) < 2:
                return []
            entities = {
                str(e["id"]): e
                for e in await scope.select(ENTITIES, " AND status IN ('proposed', 'confirmed')")
            }
            by_key: dict[str, str] = {}
            for a in aliases:
                by_key.setdefault(str(a["key"]), str(a["entity_id"]))  # (as `_join_group_in`)
            ids = {p: by_key.get(lookup_key(p)) for p in parts}
            # Only what is plain to everyone, a fact and current: a secret, guessed or ended
            # membership, or a group
            # hidden from the players or unnamed, never gives a hint, so the hint can't spoil what
            # the question would show or state a guess as true (the door rule, #3417).
            member_rows = await scope.select(
                RELATIONS,
                " AND predicate = 'member_of' AND status = 'confirmed'"
                " AND NOT secret AND NOT unrevealed"
                " AND to_session_at IS NULL",  # (a group they left is no hint now, #4134)
            )
            groups = [
                e
                for e in entities.values()
                if e["type"] == "faction"
                and e["status"] == CONFIRMED
                and not e.get("hidden_from_players")
                and not e.get("unnamed")
            ]
            hints: list[GroupHint] = []
            for g in groups:
                belongs = {str(r["subject_id"]) for r in member_rows if r["object_id"] == g["id"]}
                inside = tuple(p for p in parts if ids[p] in belongs)
                if inside and len(inside) >= len(parts) - 1:
                    outside = tuple(p for p in parts if p not in inside)
                    hints.append(GroupHint(str(g["id"]), str(g["name"]), inside, outside))
            hints.sort(key=lambda h: (-len(h.members), h.group_name.casefold()))
            return hints[:3]

    async def join_group(
        self, guild_id: int, campaign_id: str, entity_id: str, group_id: str, *, source: str
    ) -> Written[GroupJoined]:
        """The DM's "Yes, that group" (#3383, part 2): a waiting list of names is a group the
        campaign knows. In one change (one Undo): the list's words become another name of the
        group (a nickname, so it is never split again), each listed name that is a known entry
        becomes a member, and each one that is not becomes a waiting name whose membership the
        DM has already decided: it shows when its name is confirmed and goes with it if the name
        is turned down."""
        if source != DM:
            raise MemoryRuleError(ONLY_DM_SAYS)
        async with self._write(guild_id, campaign_id, source) as w:
            current = await _entity_row(w, entity_id)
            if current["status"] != PROPOSED:
                raise MemoryRuleError(NOT_FOUND)
            group = await _entity_row(w, group_id)
            if group["type"] != "faction" or group["status"] != CONFIRMED:
                raise MemoryRuleError(NOT_FOUND)
            return Written(await self._join_group_in(w, current, group), w.batch)

    async def make_group(
        self, guild_id: int, campaign_id: str, entity_id: str, name: str, *, source: str
    ) -> Written[GroupJoined]:
        """The DM's "They're a group" (#3383, part 2): no group is known, so the DM names it. The
        group is made (confirmed, the DM's), then everything `join_group` does. One change."""
        if source != DM:
            raise MemoryRuleError(ONLY_DM_SAYS)
        name = clean_text(name)
        async with self._write(guild_id, campaign_id, source) as w:
            current = await _entity_row(w, entity_id)
            if current["status"] != PROPOSED:
                raise MemoryRuleError(NOT_FOUND)
            check_named("faction", name)
            key = lookup_key(name)
            for a in await w.select(ALIASES, " AND key = %s AND status <> 'rejected'", [key]):
                if str(a["entity_id"]) != entity_id:
                    raise MemoryRuleError(SPELLING_TAKEN)
            group = await w.insert(
                ENTITIES,
                {
                    "id": new_id(), "type": "faction", "name": name, "role": None,
                    "description": "", "status": CONFIRMED, "merged_into": None,
                    "source": DM, "created_at": w.now, "played_by": None,
                    "needs_look": False, "unique_item": None,
                },
            )  # fmt: skip
            await w.insert(
                ALIASES, _new_alias(w, str(group["id"]), name, "full", CONFIRMED, False, None)
            )
            return Written(await self._join_group_in(w, current, group), w.batch)

    async def _join_group_in(
        self, w: Changes, current: dict[str, Any], group: dict[str, Any]
    ) -> GroupJoined:
        """The shared body of `join_group` and `make_group` inside an open write."""
        listed = str(current["name"])
        if current["type"] in ("place", "item", "event"):
            raise MemoryRuleError(NOT_A_LIST)  # a list of places or things is no group of people
        aliases = await w.select(ALIASES, " AND status <> 'rejected'")
        held = {lookup_key(str(a["text"])) for a in aliases}
        parts = split_list(listed, known=held - {lookup_key(listed)}, dm=True)
        if len(parts) < 2:
            raise MemoryRuleError(NOT_A_LIST)
        # The list is turned down like "Not a name" first, so its own words are free to become the
        # group's other name.
        await w.update(ENTITIES, str(current["id"]), {"status": REJECTED, **_note_cleared(current)})
        for link in await w.select(PLAN_SAME_AS, " AND entity_id = %s", [current["id"]]):
            await w.delete(PLAN_SAME_AS, link["id"])
        await _let_go_of_anchored(w, str(current["id"]))
        for alias in await w.select(ALIASES, " AND entity_id = %s", [current["id"]]):
            await w.update(ALIASES, alias["id"], {"status": REJECTED})
        key = lookup_key(listed)
        for a in await w.select(ALIASES, " AND key = %s AND status <> 'rejected'", [key]):
            if str(a["entity_id"]) != str(group["id"]):
                raise MemoryRuleError(SPELLING_TAKEN)
        if not any(
            str(a["key"]) == key and str(a["entity_id"]) == str(group["id"]) for a in aliases
        ):
            await w.insert(
                ALIASES,
                _new_alias(w, str(group["id"]), listed, "nickname", CONFIRMED, False, None),
            )
        by_key: dict[str, str] = {}
        for a in aliases:
            by_key.setdefault(str(a["key"]), str(a["entity_id"]))
        live = {
            str(e["id"]): e
            for e in await w.select(ENTITIES, " AND status IN ('proposed', 'confirmed')")
        }
        turned_down = {str(a["key"]) for a in await w.select(ALIASES, " AND status = 'rejected'")}
        joined: list[str] = []
        made: list[str] = []
        skipped: list[str] = []
        own_keys = {str(a["key"]) for a in aliases if str(a["entity_id"]) == str(current["id"])}
        for part in parts:
            pkey = lookup_key(part)
            member_id = by_key.get(pkey)
            if member_id in live and member_id != str(current["id"]):
                if live[member_id]["type"] != "character":
                    skipped.append(part)  # a place or a thing is not a member
                    continue
                joined.append(part)
                waiting = False
            else:
                try:
                    check_named("character", part)
                except MemoryRuleError:
                    skipped.append(part)
                    continue
                if pkey in turned_down and pkey not in own_keys:
                    skipped.append(part)  # the DM already said this is not a name
                    continue
                row = await w.insert(
                    ENTITIES,
                    {
                        "id": new_id(), "type": "character", "name": part, "role": "npc",
                        "description": current["description"], "status": PROPOSED,
                        **{c: current[c] for c in dfrom.COLUMNS},  # (the same words: #5333)
                        "merged_into": None, "source": current["source"],
                        "created_at": w.now, "played_by": None,
                        "needs_look": False, "unique_item": None,
                    },
                )  # fmt: skip
                await w.insert(
                    ALIASES, _new_alias(w, str(row["id"]), part, "full", PROPOSED, False, None)
                )
                member_id = str(row["id"])
                made.append(part)
                await _copy_name_sources(w, str(current["id"]), [member_id])  # (the list's upload)
                await _copy_name_session(w, str(current["id"]), [member_id])  # (#4043)
                waiting = True
            # The DM decided this by pressing the button. For a name still waiting it is held as a
            # proposal the DM is not asked about: `set_entity_status` confirms it when the name is
            # confirmed (and it simply stays hidden if the name is turned down), so it is never
            # shown for a name the DM may yet refuse.
            await self.add_relation_in(
                w,
                member_id,
                "member_of",
                str(group["id"]),
                confidence=1.0,
                status=PROPOSED if waiting else CONFIRMED,
            )
        return GroupJoined(
            str(group["id"]),
            str(group["name"]),
            tuple(parts),
            tuple(joined),
            tuple(made),
            tuple(skipped),
        )

    async def add_alias(
        self,
        guild_id: int,
        campaign_id: str,
        entity_id: str,
        text: str,
        *,
        kind: str,
        source: str,
        status: str = PROPOSED,
        secret: bool = False,
        used_by: str | None = None,
        dm_chose_secret: bool = False,
    ) -> Written[Alias]:
        """Another way this entity is said or written. If it's already known, only a
        stronger status (from the DM) or secret=True is applied."""
        _check_choice(kind, ALIAS_KINDS, "alias kind")
        _check_choice(status, LIVE, "alias status")
        check_status_change(None, status, source)
        text = clean_text(text)
        key = lookup_key(text)
        async with self._write(guild_id, campaign_id, source, dm_chose_secret=dm_chose_secret) as w:
            owner = await _entity_row(w, entity_id)
            if owner["type"] != PERSON and is_dm_word(text):
                raise MemoryRuleError(DM_WORD_REFUSED)
            if used_by is not None:
                await _entity_row(w, used_by)
            existing = await w.select(ALIASES, " AND entity_id = %s AND key = %s", [entity_id, key])
            if existing:
                old = existing[0]
                upgrade = _upgrade(old, status, secret, source)
                if old["kind"] == "old" and kind != "old":
                    upgrade = {**upgrade, "kind": kind}  # asked for by name: listened for again
                row = await w.update(ALIASES, old["id"], upgrade) if upgrade else old
                if row["status"] == CONFIRMED:  # (a kept other name: its map pin, #4670)
                    await _rematch_pins(w, entity_id)
                return Written(_alias(row), w.batch)
            row = await w.insert(
                ALIASES, _new_alias(w, entity_id, text, kind, status, secret, used_by)
            )
            if status == CONFIRMED:
                await _rematch_pins(w, entity_id)
            return Written(_alias(row), w.batch)

    async def add_short_names(
        self,
        guild_id: int,
        campaign_id: str,
        texts: Sequence[str],
        *,
        players_before_read: bool = False,
    ) -> Written[list[Alias]]:
        """A person's first name as their short name, by rule (#3880, `short_names.py`): "Tran"
        for Tran Vosk when the text uses "Tran" alone and nothing else in the campaign is called
        that. Proposed other names, never a merge, all in one batch so one Undo takes them back.

        The names are read and the rule run outside the write, so a long lore text never holds
        the campaign's write lock (every DM button waits on it); the write opens only when there
        is something to add, and checks each word again inside it, so two runs at once never add
        the same name twice. A word taken from the public main name is never secret."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            entities = await scope.select(ENTITIES, " AND status IN ('proposed', 'confirmed')")
            live = {str(e["id"]) for e in entities}
            aliases = [a for a in await scope.select(ALIASES) if str(a["entity_id"]) in live]
            # A short name the DM undid stays undone (while the change log keeps it): read back
            # as a name the entry already has, so the rule never adds it again.
            cur = await scope.conn.execute(
                "SELECT c.after->>'entity_id' AS entity_id, c.after->>'text' AS text"
                " FROM memory_changes c WHERE c.guild_id = %s AND c.campaign_id = %s"
                " AND c.table_name = 'memory_aliases' AND c.op = 'insert' AND c.source = %s"
                " AND EXISTS (SELECT 1 FROM memory_changes u WHERE u.guild_id = c.guild_id"
                " AND u.campaign_id = c.campaign_id AND u.undoes = c.batch)",
                (*scope.ids, SHORT_NAME_SOURCE),
            )
            undone = [(str(r["entity_id"]), str(r["text"])) for r in await cur.fetchall()]
        people = [
            (str(e["id"]), str(e["name"]))
            for e in entities
            if e["type"] == "character"
            # Before a lore read (#4224): only the DM's own confirmed player characters, and never a
            # word the text also writes before another name (a namesake not stored yet).
            and (
                not players_before_read
                or (e["role"] == PLAYER_CHARACTER and e["status"] == CONFIRMED)
            )
        ]
        # Every name and other name of a live entry, turned-down other names too: one the DM
        # rejected for this entry is never added again, and a word another entry is called is
        # never taken. An entry the DM rejected outright ("Not a name") blocks nothing.
        names = [(str(e["id"]), str(e["name"])) for e in entities]
        names += [(str(a["entity_id"]), str(a["text"])) for a in aliases]
        found = short_names_mod.short_names(
            people, [*names, *undone], texts, unread=players_before_read
        )
        if not found:
            return Written([], None)
        async with self._write(guild_id, campaign_id, SHORT_NAME_SOURCE) as w:
            keys = sorted({lookup_key(word) for _, word in found})
            rows = await w.select(ALIASES, " AND key = ANY(%s)", [keys])
            owners = sorted({str(a["entity_id"]) for a in rows})
            alive = {
                str(e["id"])
                for e in await w.select(
                    ENTITIES, " AND id = ANY(%s) AND status IN ('proposed', 'confirmed')", [owners]
                )
            }  # (a name of an entry the DM rejected outright blocks nothing, as in the read)
            taken = {str(a["key"]) for a in rows if str(a["entity_id"]) in alive}
            added = []
            for entity_id, word in found:
                if lookup_key(word) in taken or await w.get(ENTITIES, entity_id) is None:
                    continue  # (named since the read, or gone)
                row = await w.insert(
                    ALIASES, _new_alias(w, entity_id, word, "short", PROPOSED, False, None)
                )
                added.append(_alias(row))
            return Written(added, w.batch if added else None)

    # `dm_chose_secret` on update_alias / update_relation / merge / merge_many (#4524): they change
    # many things, so it defaults to False; the DM's own 🤫 buttons pass True. Making a public name
    # or connection secret is otherwise held back and asked (`public_guard`), whatever the source.
    async def update_alias(
        self,
        guild_id: int,
        campaign_id: str,
        alias_id: str,
        *,
        source: str,
        dm_chose_secret: bool = False,
        status: str | None = None,
        secret: bool | None = None,
    ) -> Written[Alias]:
        """Confirm or reject an alias, or mark it DM-only ([🤫 Keep secret from players]).
        Only the DM confirms, or makes a secret visible again."""
        async with self._write(guild_id, campaign_id, source, dm_chose_secret=dm_chose_secret) as w:
            return Written(await self._change_alias(w, alias_id, source, status, secret), w.batch)

    async def make_name_not_secret(
        self, guild_id: int, campaign_id: str, alias_id: str, *, source: str
    ) -> Written[list[Alias]]:
        """The secret-said-aloud question's "Not secret any more" (#1429): this name stops being
        secret, and so does every other confirmed secret name of this campaign that is the same
        spelling (the question was asked once for all of them). One batch, so one undo puts every
        one of them back. The names are read inside the write, so none is missed."""
        async with self._write(guild_id, campaign_id, source) as w:
            current = await w.get(ALIASES, alias_id)
            if current is None:
                raise MemoryRuleError(NOT_FOUND)
            cur = await w.conn.execute(
                "SELECT a.id, a.text FROM memory_aliases a JOIN memory_entities e"
                " ON e.guild_id = a.guild_id AND e.campaign_id = a.campaign_id"
                " AND e.id = a.entity_id WHERE a.guild_id = %s AND a.campaign_id = %s"
                " AND a.secret AND a.status = 'confirmed' AND e.status = 'confirmed'"
                " AND e.type <> 'person' ORDER BY a.id",
                w.ids,
            )
            wanted = spelling_key(str(current["text"]))
            ids = [alias_id]
            for r in await cur.fetchall():
                if str(r["id"]) != alias_id and spelling_key(str(r["text"])) == wanted:
                    ids.append(str(r["id"]))
            done = [await self._change_alias(w, i, source, None, False) for i in ids]
            return Written(done, w.batch)

    async def reveal_exposed(
        self,
        guild_id: int,
        campaign_id: str,
        *,
        spellings: Sequence[str],
        relation_ids: Sequence[str],
    ) -> Written[tuple[int, int]]:
        """The after-session summary (#2410): secrets the table said are shown to the players, all
        in one change so one Undo (the DM's ↩️ Recant) hides exactly these again. `spellings`:
        secret names, by `spelling_key`, every confirmed secret name with that spelling; and
        `relation_ids`: secret connections, whose party belief follows the flag. Written as the
        scan (DMbot's own check, like `reveal_said`), only ever showing, never hiding, and only
        what is still secret and confirmed: a "led to" link stays the DM's alone. Returns
        (names shown, connections shown); none, no change."""
        wanted = set(spellings)
        async with self._write(guild_id, campaign_id, "scan") as w:
            cur = await w.conn.execute(
                "SELECT a.id, a.text FROM memory_aliases a JOIN memory_entities e"
                " ON e.guild_id = a.guild_id AND e.campaign_id = a.campaign_id"
                " AND e.id = a.entity_id WHERE a.guild_id = %s AND a.campaign_id = %s"
                " AND a.secret AND a.status = 'confirmed' AND e.status = 'confirmed'"
                " AND e.type <> 'person' ORDER BY a.id",
                w.ids,
            )
            names = 0
            for r in await cur.fetchall():
                if spelling_key(str(r["text"])) not in wanted:
                    continue
                await w.update(ALIASES, str(r["id"]), {"secret": False})
                names += 1
            shown = 0
            for row in await w.select(RELATIONS, " AND id = ANY(%s)", [list(relation_ids)]):
                if (
                    row["secret"]
                    and row["status"] == CONFIRMED
                    and row["predicate"] != threads_mod.LED_TO
                    # (a clue's tie to a thread stays the DM's, whatever was said aloud: #4624)
                    and row["predicate"] not in clues_mod.DM_ONLY_PREDICATES
                ):
                    await w.update(RELATIONS, row["id"], {"secret": False})
                    shown += 1
            return Written((names, shown), w.batch if names or shown else None)

    async def _change_alias(
        self, w: Changes, alias_id: str, source: str, status: str | None, secret: bool | None
    ) -> Alias:
        current = await w.get(ALIASES, alias_id)
        if current is None:
            raise MemoryRuleError(NOT_FOUND)
        owner = await w.get(ENTITIES, current["entity_id"])
        if (
            owner is not None
            and current["key"] == lookup_key(owner["name"])
            and (secret or status == REJECTED)
        ):
            # The main name is the one everyone sees and DMbot listens for.
            raise MemoryRuleError("That's the main name. Make another name the main one first.")
        changes: dict[str, Any] = {}
        if status is not None:
            _check_choice(status, FACT_STATUSES, "alias status")
            check_status_change(current["status"], status, source)
            changes["status"] = status
        if secret is not None:
            if current["secret"] and not secret and source != DM:
                raise MemoryRuleError("Only the DM can stop keeping that secret.")
            changes["secret"] = secret
            if secret:
                changes["said_as"] = None  # a secret name is never sent to the narrator
        return _alias(await w.update(ALIASES, alias_id, changes))

    async def said_as(self, guild_id: int, campaign_id: str, entity_id: str) -> str | None:
        """How the narrator says an entry's main name, if the DM gave a spelling (#1419)."""
        async with self._read(guild_id, campaign_id) as scope:
            entity = (await scope.select(ENTITIES, " AND id = %s", [entity_id]))[:1]
            if not entity:
                return None
            rows = await scope.select(
                ALIASES,
                " AND entity_id = %s AND key = %s",
                [entity_id, lookup_key(entity[0]["name"])],
            )
        return None if not rows or rows[0]["secret"] else rows[0]["said_as"]

    async def set_said_as(
        self,
        guild_id: int,
        campaign_id: str,
        entity_id: str,
        spelling: str | None,
        *,
        source: str,
    ) -> Written[Alias]:
        """The DM's spelling of an entry's main name for the recap's narrator ("Kah-zeth" for
        Ka'zeth), or none to clear it. Changed through the usual path, so it can be undone.
        Refused on a secret name: the narrator's dictionary goes to the voice company."""
        if source != DM:
            raise MemoryRuleError("Only the DM can change how recaps say a name.")
        clean = " ".join((spelling or "").split()) or None
        if clean is not None and (len(clean) > SAID_AS_MAX or not clean.isprintable()):
            raise MemoryRuleError(f"Use up to {SAID_AS_MAX} letters, with no odd characters.")
        async with self._write(guild_id, campaign_id, source) as w:
            return await self._change_said_as(w, entity_id, clean)

    @staticmethod
    async def _change_said_as(w: Changes, entity_id: str, clean: str | None) -> Written[Alias]:
        """Set (or clear) the main name's "said as" inside a write that is already open."""
        owner = await w.get(ENTITIES, entity_id)
        if owner is None:
            raise MemoryRuleError(NOT_FOUND)
        rows = await w.select(
            ALIASES, " AND entity_id = %s AND key = %s", [entity_id, lookup_key(owner["name"])]
        )
        if not rows:
            raise MemoryRuleError(NOT_FOUND)
        if rows[0]["secret"] and clean is not None:
            raise MemoryRuleError(
                "That name is secret, so recaps never say it. "
                "Make it public first, or leave this empty."
            )
        row = await w.update(ALIASES, rows[0]["id"], {"said_as": clean})
        return Written(_alias(row), w.batch)

    async def add_said_as_suggestions(
        self, guild_id: int, campaign_id: str, found: Sequence[tuple[str, str, str, int]]
    ) -> int:
        """Keep (entity ID, the spelling it is heard as, the name it was fixed to, how often) as
        "say it this way?" offers. Only for a confirmed name whose main name is public and has no
        "said as" yet, only when the fixes were to that main name (a fix to an alias says nothing
        about the main name), never for a person at the table (how a real person's name was
        misheard is of no use to the narrator), and not one the DM already turned down or was
        already asked about. An observation, not an edit: no change log and no reload. Returns how
        many were kept."""
        async with self._read(guild_id, campaign_id) as scope:
            entities = {
                str(r["id"]): r for r in await scope.select(ENTITIES, " AND status = 'confirmed'")
            }
            mains = {(str(a["entity_id"]), a["key"]): a for a in await scope.select(ALIASES)}
        rows = []
        for entity_id, heard, written, times in found:
            entity = entities.get(entity_id)
            heard = " ".join(heard.split())
            if entity is None or not heard or len(heard) > SAID_AS_MAX or times <= 0:
                continue
            if entity["type"] == "person" or lookup_key(written) != lookup_key(entity["name"]):
                continue
            main = mains.get((entity_id, lookup_key(entity["name"])))
            if main is None or main["secret"] or main["said_as"]:
                continue  # a secret name is never sent to the narrator; one with a spelling has it
            if lookup_key(heard) == lookup_key(entity["name"]):
                continue
            rows.append((entity_id, heard, times))
        if not rows:
            return 0
        kept = 0
        async with self._db.guild(guild_id, by_dmbot=True) as conn:
            for entity_id, heard, times in rows:
                cur = await conn.execute(
                    "INSERT INTO said_as_suggestions"
                    " (guild_id, campaign_id, entity_id, heard, times, created_at)"
                    " VALUES (%s, %s, %s, %s, %s, %s)"
                    " ON CONFLICT (guild_id, campaign_id, entity_id) DO NOTHING",
                    (guild_id, campaign_id, entity_id, heard, times, int(self._clock())),
                )
                kept += cur.rowcount
        return kept

    async def said_as_suggestions(self, guild_id: int, campaign_id: str) -> list[SaidAsSuggestion]:
        """The offers still waiting, oldest first. One whose name has changed since (secret now,
        or given a "said as" some other way) is not offered."""
        async with self._read(guild_id, campaign_id) as scope:
            cur = await scope.conn.execute(
                "SELECT entity_id, heard, times FROM said_as_suggestions"
                " WHERE guild_id = %s AND campaign_id = %s AND state = 'waiting'"
                " ORDER BY created_at, entity_id",
                scope.ids,
            )
            waiting = await cur.fetchall()
            entities = {
                str(r["id"]): r for r in await scope.select(ENTITIES, " AND status = 'confirmed'")
            }
            mains = {(str(a["entity_id"]), a["key"]): a for a in await scope.select(ALIASES)}
        out = []
        for r in waiting:
            entity = entities.get(str(r["entity_id"]))
            if entity is None:
                continue
            main = mains.get((str(r["entity_id"]), lookup_key(entity["name"])))
            if main is None or main["secret"] or main["said_as"]:
                continue
            out.append(
                SaidAsSuggestion(str(r["entity_id"]), entity["name"], r["heard"], r["times"])
            )
        return out

    async def answer_said_as(
        self, guild_id: int, campaign_id: str, entity_id: str, spelling: str | None
    ) -> None:
        """The DM's answer to an offer: a spelling (the offered one or one they typed) sets the
        name's "said as" and ends the offer; None is a "no" that is remembered, so the same offer
        never comes back. Only the DM's answer reaches here (the caller checks)."""
        # One transaction: the offer is claimed and the spelling set together, so a failure (the
        # name made secret meanwhile) leaves the offer waiting, and two DMs answering at once
        # cannot both win.
        if spelling is None:
            async with self._db.guild(guild_id) as conn:
                cur = await conn.execute(
                    "UPDATE said_as_suggestions SET state = 'no' WHERE guild_id = %s"
                    " AND campaign_id = %s AND entity_id = %s AND state = 'waiting'"
                    " RETURNING entity_id",
                    (guild_id, campaign_id, entity_id),
                )
                if await cur.fetchone() is None:
                    raise MemoryRuleError(NOT_FOUND)
            return
        clean = " ".join(spelling.split()) or None
        if clean is not None and (len(clean) > SAID_AS_MAX or not clean.isprintable()):
            raise MemoryRuleError(f"Use up to {SAID_AS_MAX} letters, with no odd characters.")
        async with self._write(guild_id, campaign_id, DM) as w:
            cur = await w.conn.execute(
                "DELETE FROM said_as_suggestions WHERE guild_id = %s AND campaign_id = %s"
                " AND entity_id = %s AND state = 'waiting' RETURNING entity_id",
                (guild_id, campaign_id, entity_id),
            )
            if await cur.fetchone() is None:
                raise MemoryRuleError(NOT_FOUND)
            await self._change_said_as(w, entity_id, clean)

    async def merge(
        self,
        guild_id: int,
        campaign_id: str,
        keep_id: str,
        gone_id: str,
        *,
        source: str,
        dm_said_same: bool = False,
        confirm_keys: Collection[str] = (),
        dm_chose_secret: bool = False,
    ) -> Written[Entity]:
        """Two entries are the same person or thing: move everything onto `keep_id`.

        Two proposed entries of the same kind may merge on strong evidence. If either is
        confirmed, or their kinds differ, only the DM can say they're the same. Facts
        moved over are checked again (duplicates folded, problems flagged). Undo splits
        them again. `confirm_keys`: names the DM just said mean `keep_id` (from a
        suggestion), confirmed in the same change, so one undo takes it all back.
        """
        if keep_id == gone_id:
            raise MemoryRuleError("That's the same entry.")
        if dm_said_same and source != DM:
            raise ValueError("Only a DM source can say two entries are the same")
        async with self._write(guild_id, campaign_id, source, dm_chose_secret=dm_chose_secret) as w:
            split: list[str] = []
            kept = await self._merge_in(
                w,
                keep_id,
                gone_id,
                source=source,
                dm_said_same=dm_said_same,
                confirm_keys=confirm_keys,
                split_out=split,
            )
            final = await w.get(ENTITIES, kept)
            assert final is not None
            return Written(_entity(final), w.batch, split=_one_split(split))

    async def merge_many(
        self,
        guild_id: int,
        campaign_id: str,
        keep_id: str,
        other_ids: Sequence[str],
        *,
        source: str,
        dm_chose_secret: bool = False,
    ) -> Written[Entity]:
        """Several entries are one: merge each of `other_ids` into `keep_id` in one write.

        The same rules as `merge` for each name (the DM said they are the same, so kinds may
        differ), in one change-log batch so one Undo takes the whole thing back, and all or
        nothing: a name the rules refuse fails the lot. Nothing is deleted. (#2426)
        """
        if source != DM:
            raise ValueError("Only a DM source can say entries are the same")
        gone = list(dict.fromkeys(other_ids))
        if not gone or keep_id in gone:
            raise MemoryRuleError("Pick the other names to merge into the kept one.")
        if len(gone) > MERGE_MANY_MAX:
            raise MemoryRuleError(f"Merge up to {MERGE_MANY_MAX} names at a time.")
        async with self._write(guild_id, campaign_id, source, dm_chose_secret=dm_chose_secret) as w:
            split: list[str] = []  # (#4043: one per name said only in a split scene)
            for gone_id in gone:
                # (a named entry is kept over an unnamed one, whichever way round: #2790)
                keep_id = await self._merge_in(
                    w, keep_id, gone_id, source=source, dm_said_same=True, split_out=split
                )
            final = await w.get(ENTITIES, keep_id)
            assert final is not None
            return Written(
                _entity(final), w.batch, split=_one_split(split), split_counts=_split_counts(split)
            )

    async def look_alikes(
        self, guild_id: int, campaign_id: str, *, only: Collection[str] | None = None
    ) -> list[list[LookAlikeName]]:
        """Groups of confirmed names that may be one name written several ways, most heard
        name first in each (the finder is `memory/lookalikes.py`). Pairs the DM said are
        "Not the same" are left apart. `only`: just the groups holding one of these entries
        (a card shows the look-alikes of its own name). For the DM; the caller checks."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            cur = await scope.conn.execute(
                "SELECT memory_version FROM campaigns WHERE guild_id = %s AND id = %s",
                scope.ids,
            )
            row = await cur.fetchone()
            version = int(row["memory_version"]) if row else -1
            cur = await scope.conn.execute(
                "SELECT e.id, e.name, e.type, (SELECT count(*) FROM memory_mentions m"
                " WHERE m.guild_id = e.guild_id AND m.campaign_id = e.campaign_id"
                " AND m.entity_id = e.id) AS heard FROM memory_entities e"
                " WHERE e.guild_id = %s AND e.campaign_id = %s AND e.status = 'confirmed'"
                " AND e.type <> %s AND NOT e.unnamed",  # (no name to be alike: #2790)
                (*scope.ids, PERSON),
            )
            names = [
                LookAlikeName(
                    str(r["id"]), str(r["name"]), int(r["heard"]), family_of(str(r["type"]))
                )  # (a story thread or deed is compared only within its own family, #4553)
                for r in await cur.fetchall()
            ]
            cur = await scope.conn.execute(
                "SELECT a_id, b_id FROM name_not_same WHERE guild_id = %s AND campaign_id = %s",
                scope.ids,
            )
            apart = {(str(r["a_id"]), str(r["b_id"])) for r in await cur.fetchall()}
        key = (guild_id, campaign_id)
        stamp = (version, len(names), len(apart))
        cached = self._look_alikes.get(key)
        if cached is not None and cached[0] == stamp:
            found = cached[1]
        else:
            # Off the event loop: a campaign of thousands of names takes a moment, and the
            # bot's other work (voice, consent) must not wait for it.
            found = await asyncio.to_thread(lambda: find_look_alikes(names, apart=apart))
            if len(self._look_alikes) > 64:
                self._look_alikes.clear()
            self._look_alikes[key] = (stamp, found)
        if only is not None:
            wanted = set(only)
            found = [g for g in found if wanted & {n.id for n in g}]
        return found

    async def same_person_offers(
        self, guild_id: int, campaign_id: str
    ) -> list[same_person_mod.Offer]:
        """The unnamed people ("the guard at the gate") who may be a named one (#3037), with the
        evidence, best first. Only offers: nothing is joined here. A DM-only reader: the evidence is
        fixed phrases, but it is worked out from secret names and notes. Reads one campaign, and a
        pair the DM said "not the same" to (`name_not_same`) is never offered again."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            entries = await scope.select(
                ENTITIES, " AND status IN ('proposed', 'confirmed') AND type <> %s", [PERSON]
            )
            aliases = await scope.select(ALIASES, " AND status = 'confirmed'")
            links = await scope.select(RELATIONS, " AND status = 'confirmed'")
            # A disguise joins two people at any status but rejected (a proposed one is a guess
            # the DM has not judged yet), and is read apart: a proposed link is no evidence of
            # "the same person", only a reason never to offer it (#3091)
            disguises = {
                (str(r["subject_id"]), str(r["object_id"]))
                for r in await scope.select(
                    RELATIONS, " AND predicate = %s AND status <> 'rejected'", [DISGUISED_AS]
                )
            }
            cur = await scope.conn.execute(
                "SELECT a_id, b_id FROM name_not_same WHERE guild_id = %s AND campaign_id = %s",
                scope.ids,
            )
            apart = {(str(r["a_id"]), str(r["b_id"])) for r in await cur.fetchall()}
        # Off the event loop: it compares every unnamed entry with every named one, and the bot's
        # other work (voice, consent) must not wait for a campaign of thousands.
        return await asyncio.to_thread(
            same_person_mod.from_rows, entries, aliases, links, apart, disguises
        )

    async def tag_ties(
        self, guild_id: int, campaign_id: str, entity_ids: Sequence[str]
    ) -> dict[str, list[tags_mod.TagTie]]:
        """Each entry's confirmed, current ties as `tags.tag_for` reads them, for the DM's private
        questions (#3431, #3447; current: #4134): the other end's shown name, whether the entry is
        the subject, whether the tie is secret. DM-only by its caller; a tie to an entry that is not
        live is left out."""
        wanted = sorted(set(entity_ids))
        if not wanted:
            return {}
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            rows = await scope.select(
                RELATIONS,
                " AND status = 'confirmed' AND (subject_id = ANY(%s) OR object_id = ANY(%s))"
                # (a tag says who they are now: "in Termalaine" is never a town they left, #4134)
                " AND to_session_at IS NULL",
                [wanted, wanted],
            )
            ends = sorted({str(r[k]) for r in rows for k in ("subject_id", "object_id")})
            names = {
                str(e["id"]): str(e["name"])
                for e in await scope.select(
                    ENTITIES, " AND status IN ('proposed', 'confirmed') AND id = ANY(%s)", [ends]
                )
            }
        found: dict[str, list[tags_mod.TagTie]] = {i: [] for i in wanted}
        for r in rows:
            for mine, other, outgoing in (
                (str(r["subject_id"]), str(r["object_id"]), True),
                (str(r["object_id"]), str(r["subject_id"]), False),
            ):
                if mine in found and other in names:
                    found[mine].append(
                        tags_mod.TagTie(
                            str(r["predicate"]),
                            names[other],
                            outgoing,
                            confirmed=True,
                            secret=bool(r["secret"]),
                            detail=str(r["detail"] or ""),
                        )
                    )
        return found

    async def not_the_same_person(
        self, guild_id: int, campaign_id: str, unnamed_id: str, named_id: str, *, user_id: int
    ) -> None:
        """The DM says this unnamed person is not that named one: remembered, so the pair is never
        offered again. Not in the change log (nothing changed; the DM can still merge by hand)."""
        if unnamed_id == named_id:
            raise MemoryRuleError("That's the same entry.")
        a, b = not_same_pair(unnamed_id, named_id)
        async with self._db.guild(guild_id) as conn:
            # exactly the kind of pair the offers make: one live unnamed person and one confirmed
            # named entry that is not a player, both in this campaign (a stray pair would also
            # hide a real look-alike offer, since the finder shares this table)
            cur = await conn.execute(
                "SELECT id, unnamed, status FROM memory_entities WHERE guild_id = %s"
                " AND campaign_id = %s AND type <> %s AND id = ANY(%s)",
                (guild_id, campaign_id, PERSON, [unnamed_id, named_id]),
            )
            rows = {str(r["id"]): r for r in await cur.fetchall()}
            first, second = rows.get(unnamed_id), rows.get(named_id)
            live = ("proposed", "confirmed")
            # (the second may be another unnamed person, #3447: two people described the same way)
            if (
                first is None
                or second is None
                or not (first["unnamed"] and first["status"] in live)
                or not (
                    (second["unnamed"] and second["status"] in live)
                    or (not second["unnamed"] and second["status"] == "confirmed")
                )
            ):
                raise MemoryRuleError(NOT_FOUND)
            # (the look-alike finder only reads named entries, so its cache needs no clearing)
            await conn.execute(
                "INSERT INTO name_not_same (guild_id, campaign_id, a_id, b_id, decided_by,"
                " created_at) VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                (guild_id, campaign_id, a, b, user_id, int(self._clock())),
            )

    async def join_same_person(
        self, guild_id: int, campaign_id: str, unnamed_id: str, named_id: str
    ) -> Written[Entity]:
        """The DM says this unnamed person ("the guard at the gate") is that named one (#3037).
        The named entry is kept; the unnamed one's description becomes a secret other name of it;
        every connection and fact moves over. Nothing widens (Supervisor's ruling): whoever knew
        only the unnamed person knows that secret name and not the real one, and every other
        who-knows row keeps its own scope. One change, so one Undo puts both entries back, lists
        included. Only the DM can ask for this, so the source is the DM's."""
        async with self._write(guild_id, campaign_id, DM) as w:
            unnamed = await _entity_row(w, unnamed_id)
            named = await _entity_row(w, named_id)
            if unnamed["unnamed"] and named["unnamed"]:
                if unnamed_id == named_id:
                    raise MemoryRuleError("That's the same entry.")
                return await self._join_two_unnamed(w, unnamed, named)
            if not unnamed["unnamed"] or named["unnamed"] or named["status"] != CONFIRMED:
                raise MemoryRuleError("That isn't an unnamed person and a named one.")
            if PERSON in (unnamed["type"], named["type"]):
                raise MemoryRuleError("A player or the DM can't be joined this way.")
            if unnamed["type"] not in UNNAMED_KINDS or unnamed["type"] != named["type"]:
                raise MemoryRuleError(SAME_KIND_ONLY)  # (a group joins a group, #3736)
            hanging = await w.select(
                ENTITIES,
                " AND unnamed_anchor = %s AND status IN ('proposed', 'confirmed')",
                [unnamed_id],
            )
            if hanging:  # their wording is built on this person ("the guard's dog")
                raise MemoryRuleError(
                    "Something is described through this person "
                    f"(the {hanging[0]['unnamed_what']}). Name it or remove it first, so it "
                    f"isn't described through {named['name']}."
                )
            text = clean_text(str(unnamed["name"]))
            existing = await w.select(
                ALIASES, " AND entity_id = %s AND key = %s", [named_id, lookup_key(text)]
            )
            if existing:
                alias_id = str(existing[0]["id"])
            else:
                row = await w.insert(
                    ALIASES, _new_alias(w, named_id, text, "old", CONFIRMED, True, None)
                )
                alias_id = str(row["id"])
            # What the unnamed person was connected to was never shown to the players under that
            # description; once it hangs off the named entry the old readers (which look at the
            # flag, not at who knows) would show it as the named one's. It starts secret, so the
            # join teaches nobody anything; the DM can show it again as usual.
            # (the connections and the other names are made secret AS they move, in the same single
            # update of each row: the unnamed end still keeps the flag sync from treating them as
            # shown, and a second update of one row would make Undo refuse)
            # Likewise its condition ("dead"): moving it would show the players the named one's
            # condition, which they were not told. It is closed and stays as history; the DM sets
            # the named entry's condition as usual.
            for state in await w.select(
                STATES, " AND closed_at IS NULL AND entity_id = %s", [unnamed_id]
            ):
                await w.update(STATES, state["id"], {"closed_at": w.now})
            # (a join makes what moves secret so the players aren't told who the stranger was: it
            # takes nothing they knew away, so the guard lets it through, #4524)
            w.joining = True
            try:
                kept = await self._merge_in(
                    w, named_id, unnamed_id, source=DM, dm_said_same=True, join_alias=alias_id
                )
            finally:
                w.joining = False
            final = await w.get(ENTITIES, kept)
            assert final is not None
            return Written(_entity(final), w.batch)

    async def _join_two_unnamed(
        self, w: Changes, older: dict[str, Any], newer: dict[str, Any]
    ) -> Written[Entity]:
        """The DM says two people the story never named are one (#3447): the older is kept and the
        newer's connections and facts move onto it, as in any merge, in one change (one Undo).
        Nothing else is guessed: each had no name, so there is no other name to carry, and nobody
        learns anything they did not know."""
        if older["type"] not in UNNAMED_KINDS or older["type"] != newer["type"]:
            raise MemoryRuleError(SAME_KIND_ONLY)
        for one in (older, newer):
            hanging = await w.select(
                ENTITIES,
                " AND unnamed_anchor = %s AND status IN ('proposed', 'confirmed')",
                [one["id"]],
            )
            if hanging:  # their wording is built on this person ("the guard's dog")
                raise MemoryRuleError(
                    "Something is described through this person "
                    f"(the {hanging[0]['unnamed_what']}). Name it or remove it first."
                )
        kept = await self._merge_in(w, older["id"], newer["id"], source=DM, dm_said_same=True)
        final = await w.get(ENTITIES, kept)
        assert final is not None
        return Written(_entity(final), w.batch)

    async def display_names(
        self,
        guild_id: int,
        campaign_id: str,
        viewer: gate.Viewer,
        entity_ids: Sequence[str],
        *,
        public: bool = False,
    ) -> dict[str, str | None]:
        """The name each of these entries is shown by to this viewer (#3037): see
        `gate.display_name`. The other names are taken in the order the viewer's characters learned
        them. `public`: a place that is not one character's (a table answer, a recap): pass the
        party as the viewer, and an entry nobody may name comes back as "someone", never None.
        One campaign; the DM gets the main name. No Discord view shows one character's names to a
        player today (the name card and lists are for the DM and managers, table answers and
        recaps are party-wide and follow the flags); a Discord view that ever does must take its
        names from here or `gate.display_name`, never from the main name (Supervisor, #3037)."""
        if not entity_ids:
            return {}
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await gate.names_for(scope, viewer, entity_ids, public=public)

    async def not_the_same(
        self, guild_id: int, campaign_id: str, ids: Sequence[str], *, user_id: int
    ) -> int:
        """The DM says these names are not the same: every pair among them is remembered so
        the look-alike finder never offers it again. Returns how many pairs were new. Not in the
        change log (there is nothing to undo: the DM can still merge them by hand)."""
        keep = list(dict.fromkeys(ids))
        if len(keep) > MERGE_MANY_MAX + 1:
            raise MemoryRuleError(f"Pick up to {MERGE_MANY_MAX + 1} names at a time.")
        self._look_alikes.pop((guild_id, campaign_id), None)
        pairs = [not_same_pair(a, b) for i, a in enumerate(keep) for b in keep[i + 1 :]]
        if not pairs:
            return 0
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT count(*) AS n FROM memory_entities WHERE guild_id = %s AND campaign_id = %s"
                " AND status = 'confirmed' AND type <> %s AND id = ANY(%s)",
                (guild_id, campaign_id, PERSON, keep),
            )
            row = await cur.fetchone()
            if row is None or int(row["n"]) != len(keep):
                raise MemoryRuleError(NOT_FOUND)
            added = 0
            for a, b in pairs:
                cur = await conn.execute(
                    "INSERT INTO name_not_same (guild_id, campaign_id, a_id, b_id, decided_by,"
                    " created_at) VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                    (guild_id, campaign_id, a, b, user_id, int(self._clock())),
                )
                added += cur.rowcount
            return added

    async def _merge_in(
        self,
        w: Changes,
        keep_id: str,
        gone_id: str,
        *,
        source: str,
        dm_said_same: bool,
        confirm_keys: Collection[str] = (),
        join_alias: str | None = None,
        keep_own_flags: bool = False,
        split_out: list[str] | None = None,
    ) -> str:
        """One merge inside an open write (see `merge`). `split_out`: told "group" or "unknown"
        when the joined name was said only while the party was split (#4043), so the caller can
        tell the DM; its spellings then join as secret other names (see below). `keep_own_flags`:
        the kept entry's "hidden from players" and "limited to some" stay as they are (DMbot's own
        join, #3602: a name read from a session starts hidden, and joining it must never hide the
        confirmed entry). `join_alias`: the merge joins an unnamed
        person to the named one it turned out to be (#3037), and this is the secret other name made
        from the description; who knew the unnamed person now know that name and nothing more.
        Returns the id that was kept: a named entry is always the one kept when the other has no
        name (#2790), so the DM giving a name to "Ken's sister" keeps the real name whichever way
        round the merge was asked."""
        onto = await _load_ontology(w)
        keep = await _entity_row(w, keep_id)
        gone = await _entity_row(w, gone_id)
        if keep["unnamed"] and not gone["unnamed"]:
            keep_id, gone_id, keep, gone = gone_id, keep_id, gone, keep
        elif keep.get("described") and not gone.get("described") and not gone["unnamed"]:
            # A description joined with a real name (#5173): the name is kept, whichever way round
            # the merge was asked, as for an unnamed person, so the mark goes with the description
            keep_id, gone_id, keep, gone = gone_id, keep_id, gone, keep
        elif (
            join_alias is None
            and keep["status"] == PROPOSED
            and gone["status"] == CONFIRMED
            and await name_scene(w, keep) is not None
        ):
            # A waiting name said only in a split scene, kept over a confirmed entry (#4043, the
            # reviewer): kept, it would become the main name everyone sees, and hiding the entry
            # instead would take the confirmed one away from the players. The confirmed entry is
            # kept and the waiting name joins it as a secret name, as the other way round does.
            keep_id, gone_id, keep, gone = gone_id, keep_id, gone, keep
        if (keep["type"] == PERSON) != (gone["type"] == PERSON):
            raise MemoryRuleError("A player or the DM can't be the same as a character.")
        needs_dm = CONFIRMED in (keep["status"], gone["status"]) or (
            keep["type"],
            keep["role"],
        ) != (gone["type"], gone["role"])
        if needs_dm and not dm_said_same:
            raise MemoryRuleError("Only the DM can say these two are the same.")
        players = {keep["played_by"], gone["played_by"]} - {None}
        if len(players) > 1:
            raise MemoryRuleError("Those are two different players' characters.")
        if gone["played_by"] is not None and keep["played_by"] is None:
            # A player's character stays one, whichever name is kept.
            await w.update(
                ENTITIES,
                keep_id,
                {"type": gone["type"], "role": gone["role"], "played_by": gone["played_by"]},
            )
            await states.settle_kind(w, onto, [keep_id], gone["type"])
        kept = await _entity_row(w, keep_id)
        if kept["type"] == gone["type"]:  # one role, one look: neither is lost or invented
            merged = {
                "role": kept["role"] or gone["role"],
                "needs_look": kept["needs_look"] and gone["needs_look"],
                # The kept entry's word on one of a kind, else the merged one's.
                "unique_item": (
                    kept["unique_item"] if kept["unique_item"] is not None else gone["unique_item"]
                ),
                # and how big a place is, the same way (#4173)
                **_merged_size(kept, gone),
                **_merged_form(kept, gone),
                # (a route's stated length goes with it, but only onto a route, #4255)
                **(
                    _merged_length(kept, gone)
                    if _merged_form(kept, gone)["form"] == "route"
                    else NO_LENGTH
                ),
                # A clue only some people know stays so if either was (#1649).
                "audience_limited": kept["audience_limited"] or gone["audience_limited"],
                # And so does an entry the players don't know yet (#2321).
                "hidden_from_players": (kept["hidden_from_players"] or gone["hidden_from_players"]),
            }
            if join_alias is not None or keep_own_flags:
                # A join keeps the named entry's own flags: the unnamed person's would close the
                # named entry to every character who knew it (#3037).
                merged["audience_limited"] = kept["audience_limited"]
                merged["hidden_from_players"] = kept["hidden_from_players"]
            elif not w.dm_chose_secret and w.undoes is None:
                await _merged_stays_public(w, keep_id, gone_id, kept, gone, merged)
            if merged != {k: kept[k] for k in merged}:
                await w.update(ENTITIES, keep_id, merged)
        if gone.get("setting"):  # the campaign's setting follows the place it is (#4173)
            # (first: one setting at most; the kept place takes who said it, a guess stays a guess)
            await w.update(ENTITIES, gone_id, {"setting": False, "setting_from": None})
            now = await _entity_row(w, keep_id)  # (with the merged size: a setting stays big)
            if (
                not now.get("setting")
                and now["status"] == CONFIRMED
                and onto.is_a(now["type"], "place")
                and now.get("place_level") in SETTING_LEVELS
            ):
                await w.update(
                    ENTITIES, keep_id, {"setting": True, "setting_from": gone.get("setting_from")}
                )
        before_moves = await merge_restore.snapshot(
            w.conn, w.ids, keep_id, gone_id, kept["played_by"]
        )
        await _move_rule_links(w, onto.is_a(kept["type"], "character"), keep_id, gone_id)
        await _move_story_languages(w, onto.is_a(kept["type"], "character"), keep_id, gone_id)
        await map_fact_store.move_on_merge(  # land, climate, ruler (#4256)
            w, onto, str(kept["type"]), keep_id, gone_id
        )
        await thread_parts.move_on_merge(  # a thread's parts (#4471)
            w, keep_id, gone_id, onto.is_a(str(kept["type"]), "thread")
        )
        from dmbot.maps import positions as map_positions  # (maps builds on this module)

        await map_positions.move_on_merge(w, keep_id, gone_id)  # its pins on maps (#4670)
        if onto.is_a(str(kept["type"]), "thread"):
            # The table's guesses at the thread merged away go on the kept one (#4655). Unlogged,
            # like the link itself: an Undo of the merge leaves them on the kept thread.
            await w.conn.execute(
                "UPDATE memory_thread_guesses SET thread_id = %s"
                " WHERE guild_id = %s AND campaign_id = %s AND thread_id = %s",
                (keep_id, *w.ids, gone_id),
            )
        await _move_plan_links(w, keep_id, gone_id)
        # a kept hand-over from the one merged away is from the one kept now (#4170), as a waiting
        # one is followed through `merged_into`; through `w`, so an Undo of the merge puts it back
        for row in await w.select(RELATIONS, " AND hand_over_from = %s", [gone_id]):
            await w.update(RELATIONS, row["id"], {"hand_over_from": keep_id})
        await states.move_states(w, onto, keep_id, kept["type"], gone_id)
        if confirm_keys and source != DM:
            raise ValueError("Only the DM confirms names")
        # A session's waiting name said only while the party was split (#4043): joined into a
        # confirmed entry, its spellings would be open other names every player sees, so the other
        # group would learn the entry goes by them. They join as secret names instead, known to
        # the group that heard them, or to nobody when that can't be told (the DM decides). Read
        # before anything moves: the lines are matched on the waiting name's own spellings.
        # Whatever the kept entry's status (the reviewer of #4043): its spellings arrive secret, so
        # a later confirm of a waiting kept entry never opens them. (A waiting split name kept over
        # a confirmed one was swapped above, so it is always the one merged away.)
        scene = None
        if join_alias is None and not gone["unnamed"]:
            scene = await name_scene(w, gone)
        if scene is not None and source != DM:
            raise MemoryRuleError(AI_JOIN_REFUSED)  # (only the DM says who knows a name)
        arriving: list[str] = []
        if scene is not None:  # (read only then: a merge is counted in statements, #164)
            have = {a["key"] for a in await w.select(ALIASES, " AND entity_id = %s", [keep_id])}
            arriving = [
                str(a["id"])
                for a in await w.select(ALIASES, " AND entity_id = %s", [gone_id])
                if a["key"] not in have and a["status"] != "rejected"  # (turned down: no name)
            ]
        await _move_aliases(
            w,
            keep_id,
            gone_id,
            frozenset(confirm_keys),
            join=join_alias is not None,
            secret=scene is not None,
        )
        if scene is not None and arriving:
            for alias_id in arriving:
                for character in scene:
                    try:
                        await knowers.learn(w, "alias", alias_id, character)
                    except MemoryRuleError:
                        continue  # (as `learn_names_in_scene`: one refused is skipped)
            if split_out is not None:
                split_out.append("group" if scene else "unknown")
        await merge_restore.move_sheets(w.conn, w.ids, keep_id, gone_id)
        own = await w.select(
            ALIASES, " AND entity_id = %s AND key = %s", [keep_id, lookup_key(keep["name"])]
        )
        if own and own[0]["secret"]:
            # The other entry's name was a secret one: the main name everyone sees
            # must never be.
            raise MemoryRuleError("A secret name can't be the main name.")
        moved_companions = await _move_relations(
            w, keep_id, gone_id, join=join_alias is not None, via=join_alias
        )
        await _move_standing(w, keep_id, gone_id)
        await merge_restore.move_notes(w.conn, w.ids, keep_id, gone_id)
        await merge_restore.move_links(w.conn, w.ids, keep_id, gone_id, kept["type"])
        await knowers.fold_knowers(
            w,
            keep_id,
            gone_id,
            await beliefs.fold_perspective(w, keep_id, gone_id),
            as_alias=join_alias,
        )
        for table in (MENTIONS, CORRECTIONS):  # one statement each (#164)
            await w.update_where(table, {"entity_id": keep_id}, " AND entity_id = %s", [gone_id])
        await w.update(ENTITIES, keep_id, {"status": _stronger(keep["status"], gone["status"])})
        # People who hang off the merged-away entry now hang off the kept one (#2790): "Ken's
        # sister" follows Ken when two Kens are one. One statement, because a merge is counted in
        # statements; an unnamed entry that hung off the one it was merged with just keeps pointing
        # at the merged-away entry (still there), and its label leaves the anchor out.
        # (the new anchor and the new stored label in ONE update of each row: a second change to
        # the same entry in one batch could not be undone)
        hanging = (
            []  # (a join leaves them: live ones are refused before, the rest keep their wording)
            if join_alias is not None
            else await w.select(
                ENTITIES, " AND unnamed_anchor = %s AND id <> %s", [gone_id, keep_id]
            )
        )
        if hanging:
            # (kept unique in the campaign, #3743: two Kens' "sister"s both hang off one Ken now)
            labels = await _unique_labels(w, [(r, str(kept["name"])) for r in hanging])
            await w.update_rows(
                ENTITIES,
                {
                    str(r["id"]): {"unnamed_anchor": keep_id, **labels[str(r["id"])]}
                    for r in hanging
                },
            )
        # Older merges pointing at gone_id now chain to keep_id; `resolve` follows it.
        await w.update(
            ENTITIES,
            gone_id,
            {"status": MERGED, "merged_into": keep_id, **_note_cleared(gone)},
        )
        await _forget_quotes(w, [gone_id] if _note_cleared(gone) else [])
        await _sync_plays(w, keep_id)
        await _sync_plays(w, gone_id)
        # The merged entry's status change above always logs (it was not merged yet), so the
        # batch is known.
        assert w.batch is not None
        await merge_restore.save(w.conn, w.ids, w.batch, keep_id, gone_id, before_moves)
        if moved_companions:  # (read from the merge's own rows: no extra statement for most merges)
            await _recheck_companions(w, [keep_id])
        return keep_id

    async def check_people(
        self, guild_id: int, campaign_id: str, dm_ids: Collection[int]
    ) -> Written[int]:
        """After a session (#1188): make every played character have its person and
        `plays` link (a backup from before people were entries has none), then mark a
        person who plays nothing and isn't a DM as "needs a look", so the DM can say who
        they are. Returns how many are marked. A person already looked at is left alone."""
        # DMbot's own check, written as the scan: it must not look like something the DM did
        # (Stop recording me keeps what the DM touched).
        async with self._write(guild_id, campaign_id, "scan") as w:
            for row in await w.select(
                ENTITIES,
                " AND role = %s AND played_by IS NOT NULL AND status IN ('proposed', 'confirmed')",
                [PLAYER_CHARACTER],
            ):
                await _sync_plays(w, row["id"])
            playing = {
                r["subject_id"] for r in await w.select(RELATIONS, " AND predicate = %s", [PLAYS])
            }
            marked = 0
            for row in await w.select(
                ENTITIES,
                " AND type = 'person' AND status IN ('proposed', 'confirmed')",
                [],
            ):
                if row["id"] in playing or row["needs_look"] or row["played_by"] in dm_ids:
                    continue
                await w.update(ENTITIES, row["id"], {"needs_look": True})
                marked += 1
            return Written(marked, w.batch)

    # ---- people learned from "a name, then an answer" (#1188 part 2) ---------------------

    async def learn_people(
        self,
        guild_id: int,
        campaign_id: str,
        answered: Sequence[tuple[str, int, int]],
        *,
        limit: int,
    ) -> Written[list[PeopleSuggestion]]:
        """After a session: `answered` is (name said, Discord user who answered, times).
        A name nothing knows becomes a waiting name on that person; a character nobody
        plays becomes a waiting "plays" link. Anything else (a character someone else
        plays, a name that is already known) changes nothing: it is only counted by the
        caller. At most `limit`, nothing is true until the DM says so, and a name or link
        the DM already turned down is never asked again."""
        made: list[PeopleSuggestion] = []
        async with self._write(guild_id, campaign_id, "scan") as w:
            known = {str(r["key"]) for r in await w.select(ALIASES, "")} | {
                str(r["heard_key"]) for r in await w.select(CORRECTIONS, "")
            }
            live = {
                str(r["id"]): r
                for r in await w.select(ENTITIES, " AND status IN ('proposed', 'confirmed')")
            }
            by_key: dict[str, set[str]] = {}
            for r in await w.select(ALIASES, " AND status <> 'rejected' AND NOT secret"):
                if str(r["entity_id"]) in live:
                    by_key.setdefault(str(r["key"]), set()).add(str(r["entity_id"]))
            played = {
                str(r["object_id"])
                for r in await w.select(RELATIONS, " AND predicate = %s", [PLAYS])
            }
            asked: set[tuple[str, str]] = set()  # one question for each pair
            # Questions still waiting from earlier sessions count toward the cap.
            waiting = len(
                await w.select(ALIASES, " AND status = 'proposed' AND source = 'scan'")
            ) + len(
                await w.select(
                    RELATIONS,
                    " AND predicate = %s AND status = 'proposed' AND source = 'scan'",
                    [PLAYS],
                )
            )
            for name, user_id, times in answered:
                if len(made) + waiting >= limit:
                    break
                try:
                    key = lookup_key(name)
                    name = clean_text(name)
                except MemoryRuleError:
                    continue
                if is_dm_word(name) or (key, str(user_id)) in asked:
                    continue
                asked.add((key, str(user_id)))
                owners = by_key.get(key, set())
                if key not in known:
                    person = await _ensure_person(w, user_id)
                    row = await w.insert(
                        ALIASES, _new_alias(w, person, name, "nickname", PROPOSED, False, None)
                    )
                    made.append(PeopleSuggestion("name", user_id, name, row["id"], None, times))
                    known.add(key)
                elif len(owners) == 1:
                    (character,) = owners
                    entity = live[character]
                    if entity["type"] == PERSON or character in played:
                        continue
                    if entity["played_by"] is not None:
                        continue  # someone plays it already
                    if not _is_character(entity):
                        continue
                    person = await _ensure_person(w, user_id)
                    link = Relation(
                        new_id(), person, PLAYS, character, "", 0.5, PROPOSED, w.source,
                        (), None, None, None, None, False, w.now, PLAYS_VERSION,
                    )  # fmt: skip
                    await w.insert(RELATIONS, _relation_row(link))
                    played.add(character)
                    made.append(
                        PeopleSuggestion(
                            "plays", user_id, entity["name"], link.id, character, times
                        )
                    )
            return Written(made, w.batch)

    async def people_suggestions(self, guild_id: int, campaign_id: str) -> list[PeopleSuggestion]:
        """The questions still waiting, oldest first (Later keeps one waiting)."""
        async with self._read(guild_id, campaign_id) as scope:
            people = {
                str(r["id"]): r
                for r in await scope.select(
                    ENTITIES, " AND type = 'person' AND status IN ('proposed', 'confirmed')"
                )
            }
            out: list[PeopleSuggestion] = []
            for a in await scope.select(
                ALIASES, " AND status = 'proposed' AND source = 'scan' ORDER BY created_at, id"
            ):
                person = people.get(str(a["entity_id"]))
                if person is not None and person["played_by"] is not None:
                    out.append(
                        PeopleSuggestion(
                            "name",
                            int(person["played_by"]),
                            a["text"],
                            a["id"],
                            None,
                            0,
                            person["name"],
                        )
                    )
            entities = {
                str(r["id"]): r for r in await scope.select(ENTITIES, " AND status <> 'merged'")
            }
            for r in await scope.select(
                RELATIONS,
                " AND predicate = %s AND status = 'proposed' AND source = 'scan'"
                " ORDER BY created_at, id",
                [PLAYS],
            ):
                person = people.get(str(r["subject_id"]))
                character = entities.get(str(r["object_id"]))
                if person is not None and person["played_by"] is not None and character is not None:
                    out.append(
                        PeopleSuggestion(
                            "plays", int(person["played_by"]), character["name"], r["id"],
                            character["id"], 0, person["name"],
                        )
                    )  # fmt: skip
            return out

    async def table_people(
        self, guild_id: int, campaign_id: str
    ) -> list[tuple[int, list[str], list[str]]]:
        """Who is who at this table (#1188): for each person, their Discord user, the
        characters they play (the confirmed `plays` links) and the other names the DM
        confirmed for them. Names only, no secret names. Not the person's own (placeholder)
        name: the caller shows the Discord name. Kept per campaign until its memory changes
        (one cheap version read decides), so a busy table doesn't rebuild it for every question."""
        key = (guild_id, campaign_id)
        cached = self._people.get(key)
        if cached is not None and cached[0] == await self.version(guild_id, campaign_id):
            return [(u, list(c), list(a)) for u, c, a in cached[1]]
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            # Two people made in the same second keep a fixed order: ties fall to the Discord id,
            # never to a random entry id (#1241).
            people = {
                str(r["id"]): r
                for r in await scope.select(
                    ENTITIES,
                    " AND type = 'person' AND status = 'confirmed'"
                    " ORDER BY created_at, played_by, id",
                )
            }
            if not people:
                self._keep_people(key, scope.version, [])
                return []
            live = await scope.select(
                ENTITIES, " AND status IN ('proposed', 'confirmed') AND type <> 'person'"
            )
            characters = {str(r["id"]): str(r["name"]) for r in live}
            plays: dict[str, list[str]] = {}
            for r in await scope.select(
                RELATIONS,
                " AND predicate = %s AND status = 'confirmed' AND NOT secret ORDER BY created_at",
                [PLAYS],
            ):
                name = characters.get(str(r["object_id"]))
                if name is not None and str(r["subject_id"]) in people:
                    plays.setdefault(str(r["subject_id"]), []).append(name)
            # The player kept on the character itself (the mirror) counts too, so a character
            # linked only that way is not missed; each name once.
            by_user = {int(r["played_by"]): pid for pid, r in people.items() if r["played_by"]}
            for r in live:
                pid = by_user.get(int(r["played_by"])) if r["played_by"] is not None else None
                if pid is not None and r["role"] == PLAYER_CHARACTER:
                    names = plays.setdefault(pid, [])
                    if str(r["name"]) not in names:
                        names.append(str(r["name"]))
            also: dict[str, list[str]] = {}
            for a in await scope.select(
                ALIASES, " AND status = 'confirmed' AND NOT secret ORDER BY created_at, id"
            ):
                owner = people.get(str(a["entity_id"]))
                if owner is not None and a["text"] != owner["name"]:
                    also.setdefault(str(a["entity_id"]), []).append(str(a["text"]))
            result = [
                (int(r["played_by"]), plays.get(pid, []), also.get(pid, []))
                for pid, r in people.items()
                if r["played_by"] is not None
            ]
            self._keep_people(key, scope.version, result)
            return result

    def _keep_people(
        self, key: tuple[int, str], version: int, result: list[tuple[int, list[str], list[str]]]
    ) -> None:
        """Remember who is who at the version of the snapshot just read (so a change after it
        is never hidden). Past the limit the oldest entry goes, not the whole cache."""
        self._people.pop(key, None)
        if len(self._people) >= PEOPLE_CACHE_MAX:
            del self._people[next(iter(self._people))]
        self._people[key] = (version, [(u, list(c), list(a)) for u, c, a in result])

    async def add_person_names(
        self,
        guild_id: int,
        campaign_id: str,
        user_id: int,
        names: Sequence[str],
        plays: Sequence[str] = (),
    ) -> Written[PersonAdded]:
        """A campaign DM's list says what the table calls a person and which characters they
        play (#1559). The person is made if there is none. Each name is added as one the DM
        confirmed, never replacing, never twice, and never the `Player 1234` placeholder. A
        character that exists and has no player (or is already theirs) is linked as theirs;
        any other (played by someone else, or not known) is left alone and the person is marked
        "needs a look", as the learner does. This is a change of its own per person: the list's Undo
        does not take it back."""
        async with self._write(guild_id, campaign_id, DM) as w:
            person = await _ensure_person(w, user_id)
            entry = await w.get(ENTITIES, person)
            if entry is not None and entry["status"] != CONFIRMED:  # DMbot only suggested it
                await w.update(ENTITIES, person, {"status": CONFIRMED})
            seen = {
                str(r["key"]): r for r in await w.select(ALIASES, " AND entity_id = %s", [person])
            }
            seen[lookup_key(_placeholder_name(user_id))] = {"status": CONFIRMED}
            added = 0
            for text in names:
                key = lookup_key(text)
                old = seen.get(key)
                if old is None:
                    seen[key] = {"status": CONFIRMED}
                    await w.insert(
                        ALIASES, _new_alias(w, person, text, "nickname", CONFIRMED, False, None)
                    )
                    added += 1
                elif old["status"] == PROPOSED:  # DMbot only guessed it: the DM has said it now
                    await w.update(ALIASES, str(old["id"]), {"status": CONFIRMED, "source": DM})
                    old["status"] = CONFIRMED
                    added += 1
            characters = {
                lookup_key(str(r["name"])): r
                for r in await w.select(
                    ENTITIES, " AND type = 'character' AND status IN ('proposed', 'confirmed')", []
                )
            }
            linked: list[str] = []
            flagged: list[str] = []
            for text in plays:
                row = characters.get(lookup_key(text))
                # An NPC or a god is not turned into a player character by a list: it is left
                # alone and flagged like any other character that can't be linked.
                if (
                    row is not None
                    and row["played_by"] in (None, user_id)
                    and row["role"] in (None, PLAYER_CHARACTER)
                ):
                    if row["played_by"] is None or row["role"] != PLAYER_CHARACTER:
                        await w.update(
                            ENTITIES, row["id"], {"role": PLAYER_CHARACTER, "played_by": user_id}
                        )
                    await _sync_plays(w, str(row["id"]))
                    linked.append(str(row["name"]))
                else:
                    flagged.append(text)
            if flagged:
                await w.update(ENTITIES, person, {"needs_look": True})
            return Written(PersonAdded(added, tuple(linked), tuple(flagged)), w.batch)

    async def accept_person_name(
        self, guild_id: int, campaign_id: str, alias_id: str, *, user_id: int | None = None
    ) -> Written[None]:
        """The DM says "yes, that's them" (or, with `user_id`, "it's someone else": the
        name moves to that person). Now it is the DM's own: Stop recording me no longer
        removes it."""
        async with self._write(guild_id, campaign_id, DM) as w:
            alias = await w.get(ALIASES, alias_id)
            if alias is None or alias["status"] != PROPOSED or not await _on_person(w, alias):
                raise MemoryRuleError(NOT_FOUND)
            if user_id is None:
                await w.update(ALIASES, alias_id, {"status": CONFIRMED, "source": DM})
                return Written(None, w.batch)
            person = await _ensure_person(w, user_id)
            await w.delete(ALIASES, alias_id)
            if not await w.select(
                ALIASES, " AND entity_id = %s AND key = %s", [person, alias["key"]]
            ):
                await w.insert(
                    ALIASES,
                    _new_alias(w, person, alias["text"], "nickname", CONFIRMED, False, None),
                )
            return Written(None, w.batch)

    async def reject_person_name(
        self, guild_id: int, campaign_id: str, alias_id: str
    ) -> Written[None]:
        """ "Not a player": the name goes, and is never asked again (a keep-as-heard rule)."""
        async with self._write(guild_id, campaign_id, DM) as w:
            alias = await w.get(ALIASES, alias_id)
            if alias is None or alias["status"] != PROPOSED or not await _on_person(w, alias):
                raise MemoryRuleError(NOT_FOUND)
            await w.delete(ALIASES, alias_id)
            await w.insert(
                CORRECTIONS,
                {
                    "id": new_id(),
                    "heard": alias["text"],
                    "heard_key": alias["key"],
                    "entity_id": None,
                    "action": KEEP,
                    "source": DM,
                    "created_at": w.now,
                },
            )
            return Written(None, w.batch)

    async def decide_plays(
        self, guild_id: int, campaign_id: str, relation_id: str, *, yes: bool
    ) -> Written[None]:
        """ "Does Mia play Cerric?" Yes: the character becomes a player character played by
        that person, set by the DM. No: the link is kept as turned down, so it isn't asked
        again."""
        async with self._write(guild_id, campaign_id, DM) as w:
            link = await w.get(RELATIONS, relation_id)
            if link is None or link["predicate"] != PLAYS or link["status"] != PROPOSED:
                raise MemoryRuleError(NOT_FOUND)
            if not yes:
                await w.update(RELATIONS, relation_id, {"status": "rejected", "source": DM})
                return Written(None, w.batch)
            person = await _entity_row(w, link["subject_id"])
            character = await _entity_row(w, link["object_id"])
            if character["played_by"] is not None:
                raise MemoryRuleError(CHANGED_SINCE)  # the DM gave it to someone meanwhile
            await w.update(
                ENTITIES,
                link["object_id"],
                {"role": PLAYER_CHARACTER, "played_by": person["played_by"], "needs_look": False},
            )
            await w.delete(RELATIONS, relation_id)  # _sync_plays makes the DM's own link
            await _sync_plays(w, link["object_id"])
            return Written(None, w.batch)

    async def apply_import_plays(
        self, guild_id: int, campaign_id: str, character_id: str, user_id: int
    ) -> Written[bool]:
        """The DM's "plays which character" choice from the import page (#2135), made a link when
        the bot gets to it. The DM may have changed things since, so it is judged again here,
        in one write: the character must still be a confirmed character that nobody plays, that
        everyone may know, whose own name is a confirmed, non-secret one (the transcript-export
        rule). Anything else leaves it alone and returns False. It sets the role and the player
        only: names waiting for the DM stay waiting."""
        if not 0 < user_id <= INT64_MAX:
            raise ValueError("Bad Discord user ID")
        async with self._write(guild_id, campaign_id, DM) as w:
            rows = await w.select(ENTITIES, " AND id = %s", [character_id])
            if not rows:
                return Written(False, w.batch)
            row = rows[0]
            if (
                row["type"] != "character"
                or row["status"] != CONFIRMED
                or row["played_by"] is not None
                or row["audience_limited"]
            ):
                return Written(False, w.batch)
            named = sorted(
                await w.select(
                    ALIASES,
                    " AND entity_id = %s AND text = %s AND status <> 'rejected'",
                    [character_id, row["name"]],
                ),
                key=lambda a: str(a["id"]),
            )
            own = named[0]["key"] if named else None
            if not any(
                a["status"] == CONFIRMED and not a["secret"] and a["key"] == own for a in named
            ):
                return Written(False, w.batch)
            await w.update(
                ENTITIES,
                character_id,
                {"role": PLAYER_CHARACTER, "played_by": user_id, "needs_look": False},
            )
            await _sync_plays(w, character_id)
            return Written(True, w.batch)

    async def forget_learned(self, guild_id: int, user_id: int) -> int:
        """Stop recording me (#1188): in every campaign of the server, remove the names
        and links DMbot *learned* for this person (not yet accepted), also from the
        change log so an Undo can't bring them back. What the DM set by hand stays."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT DISTINCT campaign_id FROM memory_entities WHERE guild_id = %s"
                " AND type = 'person' AND played_by = %s",
                (guild_id, user_id),
            )
            campaigns = [str(r["campaign_id"]) for r in await cur.fetchall()]
        removed = 0
        for campaign_id in campaigns:
            async with self._write(guild_id, campaign_id, "scan") as w:
                people = [
                    str(r["id"])
                    for r in await w.select(
                        ENTITIES, " AND type = 'person' AND played_by = %s", [user_id]
                    )
                ]
                if not people:
                    continue
                aliases = [
                    str(r["id"])
                    for r in await w.select(
                        ALIASES,
                        " AND entity_id = ANY(%s) AND source = 'scan' AND status = 'proposed'",
                        [people],
                    )
                ]
                links = [
                    str(r["id"])
                    for r in await w.select(
                        RELATIONS,
                        " AND subject_id = ANY(%s) AND predicate = %s AND source = 'scan'"
                        " AND status = 'proposed'",
                        [people, PLAYS],
                    )
                ]
                if aliases:
                    await w.conn.execute(
                        "DELETE FROM memory_aliases WHERE guild_id = %s AND campaign_id = %s"
                        " AND id = ANY(%s)",
                        (*w.ids, aliases),
                    )
                if links:
                    await w.conn.execute(
                        "DELETE FROM memory_relations WHERE guild_id = %s AND campaign_id = %s"
                        " AND id = ANY(%s)",
                        (*w.ids, links),
                    )
                for table_name, ids in (("memory_aliases", aliases), ("memory_relations", links)):
                    if ids:
                        await w.conn.execute(
                            "DELETE FROM memory_changes WHERE guild_id = %s AND campaign_id = %s"
                            " AND table_name = %s AND row_id = ANY(%s)",
                            (*w.ids, table_name, ids),
                        )
                removed += len(aliases) + len(links)
                # The placeholder entry DMbot made for them (`Player 1234`), when nothing
                # else hangs on it, goes too: a stopped speaker leaves no entry behind.
                for person_id in people:
                    if await _unused_placeholder(w, person_id, user_id):
                        await _drop_person(w, person_id)
                        removed += 1
                    else:  # kept for what hangs on it: it must not keep their Discord name
                        removed += await _unname_person(w, person_id, user_id)
        return removed

    async def forget_alias_user(self, guild_id: int, user_id: int) -> int:
        """Delete my past transcripts (#1532): in every campaign of the server, take this person
        out of any alias's "who uses it" field (the aliases whose user is one of the player
        characters they play). The alias and its name stay: the name is the campaign's. Goes
        through the write path, so the version moves and running copies reload, and the edit is
        dropped from the undo log so an Undo can't put the person back. Returns how many
        aliases changed."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT DISTINCT campaign_id FROM memory_entities WHERE guild_id = %s"
                " AND played_by = %s",
                (guild_id, user_id),
            )
            campaigns = [str(r["campaign_id"]) for r in await cur.fetchall()]
        changed = 0
        for campaign_id in campaigns:
            async with self._write(guild_id, campaign_id, "scan") as w:
                people = [
                    str(r["id"]) for r in await w.select(ENTITIES, " AND played_by = %s", [user_id])
                ]
                aliases = [
                    str(r["id"])
                    for r in await w.select(ALIASES, " AND used_by = ANY(%s)", [people])
                ]
                for alias_id in aliases:
                    await w.update(ALIASES, alias_id, {"used_by": None})
                if aliases:
                    await w.conn.execute(
                        "DELETE FROM memory_changes WHERE guild_id = %s AND campaign_id = %s"
                        " AND batch = %s",
                        (*w.ids, w.batch),
                    )
                changed += len(aliases)
        return changed

    async def recheck_definitions(self, guild_id: int, campaign_id: str) -> Written[int]:
        """After a session (#1189): facts written under an older version of a relationship
        whose meaning has changed are checked against the definition they are held to now. One
        that no longer fits becomes a flag for the DM, never a silent fix; the fact then
        carries the current version so it is looked at once. Returns how many facts were
        looked at."""
        async with self._write(guild_id, campaign_id, "scan") as w:
            onto = await _load_ontology(w)
            # A campaign's own relationship the core has since taken the name of (a custom
            # `sworn_to`): the core one replaces it. The campaign's row is kept as deprecated
            # ("replaced by" the core key, version 1 = not looked at yet) and its facts are
            # looked at against the core meaning below; version 2 marks that it was done.
            core_keys = {p.key for p in CORE_PREDICATES}
            replaced: set[str] = set()
            for r in await w.select(PREDICATES):
                key = str(r["key"])
                if key not in core_keys:
                    continue
                if r["status"] == ACTIVE:
                    await w.update(
                        PREDICATES, key, {"status": DEPRECATED, "replaced_by": key, "version": 1}
                    )
                    replaced.add(key)
                elif r["replaced_by"] == key and int(r["version"]) == 1:
                    replaced.add(key)
            behind = [
                r
                for r in await w.select(RELATIONS, " AND status IN ('proposed', 'confirmed')")
                if r["predicate"] in onto.predicates
                and (
                    r["predicate"] in replaced
                    or int(r["definition_version"]) < onto.predicates[r["predicate"]].version
                )
            ]
            if not behind and not replaced:
                return Written(0, None)
            types = {
                str(r["id"]): str(r["type"])
                for r in await w.select(ENTITIES, " AND status IN ('proposed', 'confirmed')")
            }
            for row in behind:
                rel = _relation(row)
                if rel.subject_id in types and rel.object_id in types:
                    existing = [
                        e for e in await _relations_touching(w, rel.subject_id, rel.object_id)
                        if e.id != rel.id
                    ]  # fmt: skip
                    await _flag_problems(
                        w, onto, rel, types[rel.subject_id], types[rel.object_id], existing
                    )
                await w.update(
                    RELATIONS,
                    rel.id,
                    {"definition_version": onto.predicates[rel.predicate].version},
                )
            for key in replaced:
                await w.update(PREDICATES, key, {"version": 2})  # looked at: not again
            return Written(len(behind), w.batch)

    # ---- relationships ----------------------------------------------------------------

    async def rework_family(self, guild_id: int, campaign_id: str) -> worked_out_mod.Reworked:
        """Family links worked out from the stated ones (#2960), kept as suggestions for the DM:
        proposed, source `worked_out`, never confirmed here. One change. Idempotent; a suggestion
        whose source link went is taken away, a confirmed or rejected one is left alone."""
        async with self._write(guild_id, campaign_id, DM) as w:

            async def add(a: str, role: str, b: str, secret: bool) -> None:
                await self.add_relation_in(
                    w, a, worked_out_mod.KIN, b, confidence=1.0, status=PROPOSED, detail=role,
                    directional=True, secret=secret, made_by=WORKED_OUT_SOURCE, leave=True,
                )  # fmt: skip

            async def drop(relation_id: str) -> None:
                await _delete_relation(w, relation_id)

            done = await worked_out_mod.rework(w, add, drop)
            if done.added or done.removed:  # (only when something changed)
                log.info(  # counts only, never names (#2564)
                    "Worked-out family links: %d added, %d removed, %d waiting",
                    done.added, done.removed, done.waiting,
                )  # fmt: skip
            return done

    async def worked_out_waiting(
        self, guild_id: int, campaign_id: str
    ) -> list[worked_out_mod.Suggestion]:
        """The suggestions waiting for a yes, oldest first, each with the words of the two links it
        was worked out from. A DM-only reader."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await worked_out_mod.waiting(scope)

    # ---- a one-of-a-kind item changing hands (#4115) ---------------------------------------------

    async def hand_over_waiting(
        self, guild_id: int, campaign_id: str, *, source: str
    ) -> list[hand_over_mod.Question]:
        """The "Does A still have it?" questions waiting for the DM, ids only. A DM-only reader:
        it can name a secret tie."""
        if source != DM:
            raise MemoryRuleError("Only the DM can see those questions.")
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await hand_over_mod.waiting(scope, await _load_ontology(scope))

    async def answer_hand_over(
        self,
        guild_id: int,
        campaign_id: str,
        question: hand_over_mod.Question,
        *,
        still_has: bool,
        source: str,
    ) -> Written[list[str]]:
        """The DM's answer (#4115): "No, not any more" ends A's tie as history, one change so one
        Undo reopens it; "Yes, both have it" is remembered. Returns the ties it ended."""
        if source != DM:
            raise MemoryRuleError("Only the DM can answer that.")
        async with self._write(guild_id, campaign_id, source) as w:
            ended = await hand_over_mod.answer(
                w, await _load_ontology(w), question, still_has=still_has
            )
            return Written(ended, w.batch)

    async def party_on_assignment(self, guild_id: int, campaign_id: str) -> None:
        """The DM gave a player their character (#3036, Supervisor's ruling 2026-11-02): while the
        campaign has had no session and no import, the players are the party being set up, so the
        same step that follows a session links them now (a lore-only start). After the first
        session it adds membership only (#3363: the party is who the DM assigned), and the
        characters "know" each other only from a session they were in together. Never fails the
        assignment; a failure is logged by class and the next session's step makes the links."""
        try:
            async with self._read(guild_id, campaign_id) as scope:
                cur = await scope.conn.execute(
                    "SELECT 1 FROM transcript_sessions WHERE guild_id = %s AND campaign_id = %s"
                    " LIMIT 1",
                    (guild_id, campaign_id),
                )
                had_session = await cur.fetchone() is not None
                cur = await scope.conn.execute(
                    "SELECT played_by FROM memory_entities WHERE guild_id = %s"
                    " AND campaign_id = %s AND role = %s AND status = %s AND merged_into IS NULL",
                    (guild_id, campaign_id, PLAYER_CHARACTER, CONFIRMED),
                )
                rows = await cur.fetchall()
                players = {int(r["played_by"]) for r in rows if r["played_by"] is not None}
            # Every player character is a member, a "pending" one too (#3995). Before the first
            # session those with a player know each other; after it they have not all met, so
            # membership only (#3363), no `knows`.
            if rows:
                linked = await self.link_party(
                    guild_id, campaign_id, set() if had_session else players
                )
                log.info(
                    "Party on assignment: %d characters, %d pairs, %d members",
                    linked.characters, linked.pairs, linked.members,
                )  # fmt: skip
        except Exception as exc:
            log.warning("The party could not be linked on assignment (%s)", type(exc).__name__)

    async def link_party(
        self, guild_id: int, campaign_id: str, user_ids: Collection[int]
    ) -> party_mod.PartyLinked:
        """The party (#3036, and #3363 for who is in it). The player characters whose players took
        part in a session (`user_ids`, every character each of them plays: a player may play
        several at once, the owner 2026-11-10, #3998) know each other; **every** confirmed player
        character is a member of "The party" (`party_mod.members_of`, its player "pending" too,
        #3995), whether or not its player spoke in this session, so lore first, a session first or
        an assignment later give the same members. A character leaves the party only when the DM
        removes it. By rule, as the DM's standing choice, never by the AI: see `memory.party`. One
        change (one Undo), idempotent, and a connection that exists in any state, a removed or
        ended one included, is left as it is."""
        async with self._write(guild_id, campaign_id, DM) as w:
            chars = await party_mod.characters_of(w, user_ids)
            member_ids = await party_mod.members_of(w)
            if not chars and not member_ids:
                return party_mod.PartyLinked(0, 0, 0, False)
            faction, made = await party_mod.find_or_make(w)
            held = await w.select(
                RELATIONS,
                " AND ((predicate = %s AND subject_id = ANY(%s) AND object_id = ANY(%s))"
                " OR (predicate = %s AND object_id = %s))",
                [party_mod.KNOWS, chars, chars, party_mod.MEMBER_OF, faction or ""],
            )  # (every status: a connection the DM removed is still "had")
            have = {(r["subject_id"], r["predicate"], r["object_id"]) for r in held}
            # A character the DM took out of the party (removed, or its membership ended) is not at
            # the table any more: it makes no new "played together" links (#3998, the reviewer;
            # one player may play several, so DMbot can't tell a retired one by its player).
            out = {
                str(r["subject_id"])
                for r in held
                if r["predicate"] == party_mod.MEMBER_OF
                and (r["status"] != CONFIRMED or r["to_session_at"] is not None)
            }
            chars = [c for c in chars if c not in out]
            pairs = members = 0
            for a, b in itertools.combinations(chars, 2):
                if (a, party_mod.KNOWS, b) in have or (b, party_mod.KNOWS, a) in have:
                    continue
                await self.add_relation_in(
                    w, a, party_mod.KNOWS, b, confidence=1.0, status=CONFIRMED, leave=True
                )
                pairs += 1
            if faction is not None:  # (none: the DM rejected the party, so nobody is added to it)
                for c in member_ids:
                    if (c, party_mod.MEMBER_OF, faction) in have:
                        continue
                    await self.add_relation_in(
                        w, c, party_mod.MEMBER_OF, faction,
                        confidence=1.0, status=CONFIRMED, leave=True,
                    )  # fmt: skip
                    members += 1
            return party_mod.PartyLinked(len(chars), pairs, members, made)

    async def add_relation(
        self,
        guild_id: int,
        campaign_id: str,
        subject_id: str,
        predicate: str,
        object_id: str,
        *,
        source: str,
        confidence: float,
        status: str = PROPOSED,
        detail: str = "",
        from_session_at: int | None = None,
        to_session_at: int | None = None,
        secret: bool = False,
        mention_ids: Sequence[str] = (),
        unrevealed: bool = False,
        directional: bool = False,
        decided: str | None = None,
        known_by: Sequence[str] = (),
        backstory_of: str | None = None,
        keep_flags: bool = False,
        dm_chose_secret: bool = False,
        by_hand: bool = False,
        knows_how: str = "",
        assumed: bool = False,
        route_state: str = "",
        hand_over: str = "",
        hand_over_from: str = "",
        end_reason: str | None = None,
        when_words: str = "",
        when_from: str = "",
    ) -> Written[tuple[Relation, list[Flag]]]:
        """Store a fact, checked against the rules. Problems become flags for the DM to
        review; the fact is stored as given either way. A fact already known is only
        upgraded (the DM's confirmation, or secret=True); one the DM rejected stays
        rejected unless the DM says it again. `unrevealed`: the story holds it back from the
        players until the table has said it (#2404), the DM's to say. `directional`: a family
        connection whose detail is a role that reads one way, so the first name is the one who
        holds it (#2457); the DM's to say, and kept in the order given. `keep_flags`: restating a
        fact that already exists never makes it secret (an upload never hides what the players
        were already shown, #3025); its status still upgrades as usual, and a new fact is made as
        asked. `dm_chose_secret`: the DM's own
        🤫 on the card (#4524), which may make an existing public one secret. `hand_over` and
        `hand_over_from` (#4170): a kept hand-over, how and from whom; `end_reason`: a tie kept
        already ended (with `to_session_at`) because a kept hand-over took it away."""
        async with self._write(guild_id, campaign_id, source, dm_chose_secret=dm_chose_secret) as w:
            value = await self.add_relation_in(
                w, subject_id, predicate, object_id, confidence=confidence, status=status,
                detail=detail, from_session_at=from_session_at, to_session_at=to_session_at,
                secret=secret, mention_ids=mention_ids, unrevealed=unrevealed,
                directional=directional, decided=decided, keep_flags=keep_flags,
                by_hand=by_hand, knows_how=knows_how, assumed=assumed, route_state=route_state,
                hand_over=hand_over, hand_over_from=hand_over_from, end_reason=end_reason,
                when_words=when_words, when_from=when_from,
            )  # fmt: skip
            if known_by and w.source == DM and (value[0].secret or value[0].unrevealed):
                # The characters who know it from the start (#2935): the same change as the
                # connection, so one Undo takes both. A pick the rules refuse (a character since
                # demoted) only leaves the connection with the DM alone, as before.
                try:
                    # (a connection that already existed keeps the characters the DM chose)
                    held = (await knowers.connection_knowers(w, [value[0].id])).get(value[0].id, [])
                    fresh = backstory_of is not None and not await knowers.holds(
                        w, "connection", value[0].id, backstory_of
                    )  # (only a row this write makes is the backstory's, #4795)
                    # (`held` is player characters only: an NPC who knows it keeps knowing, #4972)
                    await knowers.set_connection_knowers(
                        w,
                        value[0].id,
                        [*held, *(k for k in known_by if k not in held)],
                        players_only=True,
                    )
                    if fresh and backstory_of is not None and backstory_of in known_by:
                        await knowers.mark_backstory(w, "connection", value[0].id, backstory_of)
                except MemoryRuleError:
                    log.info("A connection's first knowers were refused")
            return Written(value, w.batch)

    async def add_relation_in(
        self,
        w: Changes,
        subject_id: str,
        predicate: str,
        object_id: str,
        *,
        confidence: float,
        status: str = PROPOSED,
        detail: str = "",
        from_session_at: int | None = None,
        to_session_at: int | None = None,
        secret: bool = False,
        mention_ids: Sequence[str] = (),
        unrevealed: bool = False,
        directional: bool = False,
        decided: str | None = None,
        fresh: bool = False,
        leave: bool = False,
        made_by: str | None = None,
        keep_flags: bool = False,
        by_hand: bool = False,
        knows_how: str = "",
        both_ways: bool | None = None,
        assumed: bool = False,
        route_state: str = "",
        hand_over: str = "",
        hand_over_from: str = "",
        end_reason: str | None = None,
        learned_game_time: int | None = None,
        when_words: str = "",
        when_from: str = "",
        when_earliest: int | None = None,
        when_latest: int | None = None,
        when_in: str = "",
    ) -> tuple[Relation, list[Flag]]:
        """`add_relation` inside a write that is already open (#1301), with the same checks;
        the write's own source is the fact's source. The caller opened `w` for the right
        campaign. `fresh`: a twin the DM rejected is not brought back by this (#2412: a theory
        about a rejected fact is a new proposal, not a revival). `leave`: a twin that is there
        is returned as it is, never upgraded (a belief is hung on it, the fact is not restated).
        `made_by`: the source to record when it is not the write's own (a guess a player voiced is
        the extractor's, whoever pressed the button). `knows_how` (#3881): on a `knows` only, how
        the two know each other ("met", "aware" or ""); restating a known one only ever moves it up,
        and "met" moves the other's existing `knows` back up too. `both_ways` (#4154): the DM's
        direction for a new row (None: its kind's default; stored as True for a campaign's own
        two-way kind, #4388), which also decides its stored order.
        `assumed` (#4173 slice 3): a place's parent DMbot assumed from where the story was, kept
        held back, never flagged and never written over a stated parent; a stated parent written
        here replaces the place's assumed one (see `_replace_assumed`). `route_state` (#4173 slice
        6d): on a `route_to` only, known (""), travelled or planned (`route_words`).
        `hand_over`, `hand_over_from` and `end_reason`: see `add_relation` (#4170); a twin already
        there gains the hand-over when it has none, and a twin is never ended here.
        `learned_game_time` (#5362): the game minute the table learned it (`learned_at`), kept on a
        visit only in this slice (fact_times.md, slice 2); any other kind keeps None. A twin that
        has none gains it; one that has one keeps it (the first time it was learned).
        `when_words` and `when_from` (#5398): when the visit happened, in the story's own words, and
        who said it (`models.WHEN_FROMS`); `when_earliest`, `when_latest` and `when_in` are code's
        reading of them (`timebot.when_words.read_when`, never the AI's). On a visit only, as the
        learned time, and a twin with none gains them. Numbers that would put it after it was
        learned (rule 3) are dropped and the words kept: never a time DMbot can't stand behind."""
        source = made_by or w.source
        if bool(hand_over) != bool(hand_over_from) or (hand_over and hand_over not in END_REASONS):
            raise ValueError("A hand-over is a reason and who it came from.")
        if hand_over_from and not is_id(hand_over_from):
            raise ValueError("Bad hand-over ID")
        if end_reason is not None and (to_session_at is None or end_reason not in END_REASONS):
            raise ValueError("An end reason goes with an end.")
        if (hand_over or end_reason is not None) and predicate not in hand_over_mod.HELD:
            raise MemoryRuleError("Only owning or holding something ends with a reason.")
        _check_choice(route_state, route_words.STATES, "route state")
        _check_choice(knows_how, KNOWS_HOWS, "how they know each other")
        if unrevealed and source != DM:
            raise MemoryRuleError(ONLY_DM_SAYS)
        _check_choice(status, LIVE, "relation status")
        check_status_change(None, status, source)
        _check_confidence(confidence)
        _check_span(from_session_at, to_session_at)
        _check_list(mention_ids, "mentions")
        if len(detail) > DETAIL_MAX:
            raise MemoryRuleError(f"That's too long (at most {DETAIL_MAX} characters).")
        if not all(is_id(m) for m in mention_ids):
            raise ValueError("Bad mention ID")
        if subject_id == object_id:
            raise MemoryRuleError(TWO_ENTRIES)
        onto = await _load_ontology(w)
        pred = onto.active_predicate(predicate)
        if both_ways is None and not pred.core and pred.symmetric:
            # (a campaign's own two-way kind: its default is in its own table, which the card's
            # words never read, so its row says it, as migration 0485 did for the older rows, #4388)
            both_ways = True
        if pred.key == PLAYS:
            # Who plays a character is set on the character, then kept here (#1188).
            raise MemoryRuleError(SAY_WHO_PLAYS)
        if pred.key == TRAVELS_WITH:
            await _check_travels_with(w, source, subject_id, object_id)
        if pred.key == threads_mod.LED_TO:
            # Whatever the path (extractor, "Connect to…"), a "led to" link is the DM's secret
            # and may not close a loop (#1679).
            secret = True
            await _check_led_to_live(w, None, subject_id, object_id)
        if pred.key == clues_mod.CLUE_TO:
            # (#4624) whatever the path, the DM's alone: only their own tie (`tie_clue`, by hand;
            # never a reader's claim kept), always secret, one of two words, one live tie per clue
            # and thread whatever its word
            if source != DM or not by_hand:
                raise MemoryRuleError(ONLY_DM_SAYS)
            if await _live_clue_tie(w, subject_id, object_id):
                raise MemoryRuleError(clues_mod.ALREADY_TIED)
            secret = True
            if detail.strip() and detail.strip().lower() not in clues_mod.WORDS:
                raise MemoryRuleError(clues_mod.NOT_A_CLUE_WORD)
            detail = clues_mod.word_of(detail)
        if pred.key == threads_mod.BRANCH_OF:
            # (#4471) whatever the path, one bigger thread at most and never a loop. Not secret
            # (Supervisor's ruling): players see it as any connection, only when both threads are
            # shown to them.
            await _check_branch_live(w, None, subject_id, object_id)
        types = {
            subject_id: (await _entity_row(w, subject_id))["type"],
            object_id: (await _entity_row(w, object_id))["type"],
        }
        # (#5362: only a visit carries when it was learned in this slice; other kinds wait for their
        # own ruling, so their value is dropped here whoever passed it)
        learned = (
            learned_game_time
            if whereabouts.is_visit(pred.key, detail, types[subject_id], types[object_id])
            else None
        )
        if learned is not None and (isinstance(learned, bool) or learned < 0):
            raise ValueError("A game time is a minute from Day 1.")
        _check_choice(when_from, WHEN_FROMS, "when it happened")
        is_visit = whereabouts.is_visit(pred.key, detail, types[subject_id], types[object_id])
        happened_words = " ".join(when_words.split())[:WHEN_WORDS_MAX] if is_visit else ""
        # (who said it goes with words, or alone for "seen": it happened as it was learned)
        happened_from = when_from if is_visit and (happened_words or when_from == SEEN) else ""
        span: tuple[int | None, int | None] = (when_earliest, when_latest)
        happened_in = when_in
        if not is_visit:
            span, happened_in = (None, None), ""
        elif happened_from == SEEN:
            span, happened_in = (learned, learned), ""  # (it happened as the table learned it)
        elif happened_words and span == (None, None) and not happened_in:
            # code reads the words, never the AI (rule 2): a day said or counted back from when it
            # was learned, or a season or moon time; anything else stays words, `when_from` ""
            # (with the DM's marks, #5423: a season or moon time in a marked summer is a day)
            got = when_words_mod.read_when(
                happened_words, learned, await ClockStore._read_calendar(w.conn, *w.ids),
                (await ClockStore._read_marks(w.conn, *w.ids))[0],
            )  # fmt: skip
            # (a season or moon time alone is a time said too: Supervisor's ruling 4 on #5398)
            span, happened_in = (got.earliest, got.latest), got.when_in
            happened_from = got.when_from or (when_words_mod.SAID if got.when_in else "")
        if len(happened_in) > WHEN_WORDS_MAX:
            happened_in = ""
        if not when_fits(span[0], span[1], learned):
            # (rule 3: nothing happened after it was learned; the words stay, the numbers go)
            span, happened_in = (None, None), ""
            happened_from = "" if happened_from != SEEN else happened_from
        if pred.key == route_words.ROUTE_TO:
            detail = route_words.canonical(detail)  # ("by road" and "highway" are one road)
        elif route_state:
            raise ValueError("Only a route has a state")
        if assumed:
            if pred.key != NESTS or set(types.values()) != {"place"}:
                raise ValueError("Only a place's parent place is ever assumed")
            if await _has_parent(w, subject_id, object_id):
                raise MemoryRuleError(STATED_PARENT)
            unrevealed = True  # (players see it only once the DM says it's right: Supervisor)
        found: list[dict[str, Any]] = []
        if mention_ids:
            found = await w.select(MENTIONS, " AND id = ANY(%s)", [list(mention_ids)])
            if len(found) != len(set(mention_ids)):
                raise MemoryRuleError(NOT_FOUND)
        # Only the DM gives a role a direction, and only a family role (#2457)
        directional = bool(
            directional
            and source in (DM, WORKED_OUT_SOURCE)  # (a worked-out parent has a direction too)
            and pred.key == "kin_of"
            and kin.role_of(detail)
        )
        s, o = ordered(pred, subject_id, object_id, detail, directional, both_ways, route_state)
        # A disguise is hidden by nature (#3091): a NEW one is made secret however it is made, and
        # the DM reveals it with the connection's own switch. One that already exists keeps the
        # DM's choice (the upgrade below reads the caller's `secret`).
        new = Relation(
            new_id(), s, predicate, o, " ".join(detail.split()), confidence, status, source,
            # (the game day it happened, when code knows it: fact_times.md 2.2, #5398)
            tuple(mention_ids), from_session_at, to_session_at, span[0], None,
            secret or pred.key == DISGUISED_AS, w.now,
            pred.version, unrevealed, directional, (decided or None),
            # (between two people only: a character "knows" a place or a secret, never "met" it)
            knows_how=knows_how if pred.key == KNOWS and _people(types.values()) else "",
            both_ways=both_ways, assumed=assumed, route_state=route_state,
            end_reason=end_reason, hand_over=hand_over, hand_over_from=hand_over_from,
            learned_game_time=learned,
            when_words=happened_words, when_from=happened_from,
            when_earliest=span[0], when_latest=span[1], when_in=happened_in,
        )  # fmt: skip
        existing = await _relations_touching(w, s, o)
        same = duplicate_of(
            new, [r for r in existing if r.status != REJECTED] if fresh else existing
        )
        if same is not None and leave:
            return same, []
        if same is not None:
            upgrade = _upgrade(_relation_row(same), status, secret, source)
            if keep_flags and upgrade.get("secret") is True:
                # (`keep_flags`: an upload's secret spelling never HIDES a fact the players were
                # shown. Only that raise is dropped: the rest of `_upgrade` stays as it is, so a
                # secret proposal the DM keeps still follows the #2412 rule.)
                del upgrade["secret"]
            if new.directional and not same.directional:  # the DM's word on the direction wins
                upgrade = {
                    **upgrade, "directional": True, "subject_id": s, "object_id": o,
                }  # fmt: skip
            # only ever up (#3881), and never on a fact that stays rejected
            live = (upgrade.get("status") or same.status) != REJECTED
            if live and knows_rank(new.knows_how) > knows_rank(same.knows_how):
                upgrade = {**upgrade, "knows_how": new.knows_how}
            if live and new.knows_how == KNOWS_MET:
                hidden = bool(upgrade.get("secret", same.secret)) or same.unrevealed
                await _met_back(w, s, o, existing, hidden=hidden)
            if hand_over and live and not same.hand_over and same.to_session_at is None:
                # (a live twin kept by the sale's press now says how it came, #4170)
                upgrade = {**upgrade, "hand_over": hand_over, "hand_over_from": hand_over_from}
            if (
                learned is not None
                and live
                and same.learned_game_time is None
                and when_fits(same.when_earliest, same.when_latest, learned)  # (rule 3)
            ):
                # (a visit kept before the clock ran, or before #5362, learns when it was learned;
                # one that has a time keeps the first)
                upgrade = {**upgrade, "learned_game_time": learned}
            if (
                (happened_words or happened_from)
                and live
                and not (same.when_words or same.when_from)
            ):
                # (a visit kept again with words for when it happened, where it had none, #5398).
                # The twin keeps the first learned time, so rule 3 is held to that one: a "two
                # days ago" said later may be after it, and then only the words are kept
                first = same.learned_game_time if same.learned_game_time is not None else learned
                twin_span, twin_in, twin_from = span, happened_in, happened_from
                if twin_from == SEEN:
                    twin_span = (first, first)
                elif not when_fits(twin_span[0], twin_span[1], first):
                    twin_span, twin_in, twin_from = (None, None), "", ""
                upgrade = {
                    **upgrade, "when_words": happened_words, "when_from": twin_from,
                    "when_earliest": twin_span[0], "when_latest": twin_span[1], "when_in": twin_in,
                }  # fmt: skip
                if same.from_game_time is None and twin_span[0] is not None:
                    upgrade["from_game_time"] = twin_span[0]  # (a known day: 2.2)
            if same.assumed and not assumed and live and status == CONFIRMED:
                # (stated and kept now: the guess was right; a mere proposal changes nothing)
                upgrade = {**upgrade, "assumed": False}
            if not upgrade:
                return same, []
            row = await w.update(RELATIONS, same.id, upgrade)
            revived, _ = await _settle_whereabouts(w, _relation(row), types, by_hand=by_hand)
            return revived, []
        if pred.key == NESTS and not assumed and status == CONFIRMED and to_session_at is None:
            gone = await _replace_assumed(w, s, types)
            existing = [r for r in existing if r.id not in gone]
        await w.insert(RELATIONS, _relation_row(new))
        if new.knows_how == KNOWS_MET:
            await _met_back(w, s, o, existing, hidden=new.secret or new.unrevealed)
        # An item has one current whereabouts (#3363): see `whereabouts`
        new, ended = await _settle_whereabouts(w, new, types, by_hand=by_hand)
        existing = [r for r in existing if r.id not in ended]
        if pred.key == DISGUISED_AS:  # the one in disguise knows it, on every path (#3091)
            await knowers.know_own_disguise(w, new.id, s)
        for mention in found:  # what it was said in: typed links (#2662), beside the old list
            await evidence.add_in(
                w, kind=evidence.LINE, target_id=str(mention["line_ref"]), relation_id=new.id,
                session_started_at=mention["session_started_at"], trusted=True,
            )  # fmt: skip
        await _reopen_if_nested(w, new)  # (#4173 slice 5: the smaller place is in the bigger)
        if assumed:  # (never an alert or a question on its own: Supervisor's condition)
            return new, []
        flags = await _flag_problems(w, onto, new, types[s], types[o], existing)
        return new, flags

    async def confirm_assumed(
        self, guild_id: int, campaign_id: str, relation_id: str, *, source: str
    ) -> Written[Relation]:
        """The DM's ✅ That's right on a place's assumed parent (#4173 slice 3): the mark goes and
        the connection is the DM's own from now on, with the usual rule for what players see (it
        stays held back until said at the table or revealed). Only the DM; one change, one Undo."""
        if source != DM:
            raise MemoryRuleError(ONLY_DM_SAYS)
        async with self._write(guild_id, campaign_id, source) as w:
            current = await w.get(RELATIONS, relation_id)
            if current is None or current["status"] == REJECTED:
                raise MemoryRuleError(NOT_FOUND)
            if not current["assumed"]:
                return Written(_relation(current), None)
            row = await w.update(RELATIONS, relation_id, {"assumed": False})
            await _reopen_if_nested(w, _relation(row))  # (now the DM's own: #4173 slice 5)
            return Written(_relation(row), w.batch)

    async def set_knows_how(
        self, guild_id: int, campaign_id: str, relation_id: str, how: str, *, source: str
    ) -> Written[Relation]:
        """How two people know each other, on one `knows` (#3881): "met", "aware" or "" (not
        said). The DM may set it either way; anything else only moves it up. "Met" moves the
        other's existing `knows` back up too, and never makes one. One change, so one Undo."""
        _check_choice(how, KNOWS_HOWS, "how they know each other")
        async with self._write(guild_id, campaign_id, source) as w:
            current = await w.get(RELATIONS, relation_id)
            if current is None:
                raise MemoryRuleError(NOT_FOUND)
            ends = [str(current["subject_id"]), str(current["object_id"])]
            kinds = [str((await _entity_row(w, e))["type"]) for e in ends]
            if current["predicate"] != KNOWS or not _people(kinds):
                raise MemoryRuleError(KNOWS_HOW_ONLY)
            row = current
            if how != current["knows_how"] and (
                source == DM or knows_rank(how) > knows_rank(str(current["knows_how"]))
            ):
                row = await w.update(RELATIONS, relation_id, {"knows_how": how})
            if how == KNOWS_MET:
                s_id, o_id = ends
                await _met_back(
                    w, s_id, o_id, await _relations_touching(w, s_id, o_id),
                    hidden=bool(current["secret"]) or bool(current["unrevealed"]),
                )  # fmt: skip
            return Written(_relation(row), w.batch)

    async def set_direction(
        self, guild_id: int, campaign_id: str, relation_id: str, first: str | None, *, source: str
    ) -> Written[Relation]:
        """Which way one connection reads, the DM's choice (#4154): `first` the name it reads from
        (A → B), or None for both ways (A ↔ B). One change, so one Undo puts it back.

        Both ways is the row's own `both_ways` mark, stored only where it differs from its kind's
        default (`link_words.BOTH_WAYS`), so a kind's default can still change for every row that
        never had one; a campaign's own kind that reads both ways stores the DM's choice either way
        (#4354: its default is in its own table, which the card's words never read). Turning it
        round is the words change's own path (Supervisor's ruling): the connection is written
        anew the other way, through every check a new connection gets (the kinds of names each
        end may be, the travel and "led to" rules, flags), keeping who sees it
        and what is believed of it, and the old one is ended as a correction (rejected, never a
        "used to" line). A twin that already reads that way takes over, as for new words. A
        family role turns round with its names: "Mira is the niece of Aldric" turned is "Aldric
        is the niece of Mira", the correction a DM makes when it was written the wrong way round,
        never a guessed opposite. A role true of one name only can't read both ways. The direction
        it already has writes nothing (an empty batch)."""
        if source != DM:
            raise MemoryRuleError(DIRECTION_DM_ONLY)
        async with self._write(guild_id, campaign_id, source) as w:
            current = await w.get(RELATIONS, relation_id)
            if current is None or current["status"] != CONFIRMED:
                raise MemoryRuleError(NOT_FOUND)
            predicate, detail = str(current["predicate"]), str(current["detail"] or "")
            subject, other = str(current["subject_id"]), str(current["object_id"])
            role = kin.role_of(detail) if predicate == link_words.KIN else None
            one_way_role = role is not None and kin.directional(role)
            directional = bool(current["directional"])
            # A campaign's own kind that reads both ways (#4354) has that default in its own table
            # (`is_symmetric`), which the card's `link_words` never reads: its row always carries
            # the DM's choice, so the card, the search text and the website read the same way. An
            # own kind that reads one way already reads one way everywhere with no mark.
            own_kind = False
            if predicate not in link_words.CORE_KEYS:
                term = (await _load_ontology(w)).predicates.get(predicate)
                own_kind = term is not None and not term.core and term.symmetric
            if first is None:
                if one_way_role and directional:
                    raise MemoryRuleError(ROLE_ONE_WAY)
                mark = None if predicate in link_words.BOTH_WAYS and not own_kind else True
            else:
                if first not in (subject, other):
                    raise MemoryRuleError(NOT_FOUND)
                if one_way_role:
                    # (an arrow on "niece" says who the niece is: the role takes the direction,
                    # #2457, and needs no mark of its own)
                    directional, mark = True, None
                else:
                    mark = False if predicate in link_words.BOTH_WAYS or own_kind else None
            changes = {
                k: v
                for k, v in (("both_ways", mark), ("directional", directional))
                if current[k] != v
            }
            if changes:
                # (first on the row as it stands, in this same change: turned round, it must no
                # longer read both ways, or it would be its own twin the other way round)
                current = await w.update(RELATIONS, relation_id, changes)
            if first is None or first == subject:
                return Written(_relation(current), w.batch)
            new = await self._replace_relation_in(
                w, current, predicate, detail, directional=directional, swap=True, both_ways=mark
            )
            return Written(new, w.batch)

    async def update_relation(
        self,
        guild_id: int,
        campaign_id: str,
        relation_id: str,
        *,
        source: str,
        dm_chose_secret: bool = False,
        status: str | None = None,
        to_session_at: int | None = None,
        secret: bool | None = None,
        unrevealed: bool | None = None,
        end_reason: str | None = None,
    ) -> Written[Relation]:
        """Confirm or reject a fact, mark it secret, or end it (history is kept: a new
        fact replaces it rather than overwriting it). `unrevealed=False` is the DM's 👁️ Reveal
        to players on a connection (#2404): both its ends must be shown to the players first.
        `end_reason` (#4115): why an `owns` or `carries` ends, given with `to_session_at`."""
        async with self._write(guild_id, campaign_id, source, dm_chose_secret=dm_chose_secret) as w:
            current = await w.get(RELATIONS, relation_id)
            if current is None:
                raise MemoryRuleError(NOT_FOUND)
            changes: dict[str, Any] = {}
            if status is not None:
                _check_choice(status, FACT_STATUSES, "relation status")
                check_status_change(current["status"], status, source)
                changes["status"] = status
                if (
                    status == CONFIRMED
                    and current["predicate"] == NESTS
                    and not current["assumed"]
                    and current["to_session_at"] is None
                ):
                    # (a stated parent kept now replaces DMbot's assumed one: #4173 slice 3)
                    subject = current["subject_id"]
                    kind = (await _entity_row(w, subject))["type"]
                    await _replace_assumed(w, subject, {subject: kind})
            if secret is not None:
                if current["predicate"] == threads_mod.LED_TO and not secret:
                    raise MemoryRuleError("A “led to” link stays the DM's alone.")
                if current["secret"] and not secret and source != DM:
                    raise MemoryRuleError("Only the DM can stop keeping that secret.")
                changes["secret"] = secret
            if unrevealed is not None and unrevealed != current["unrevealed"]:
                if source != DM:
                    raise MemoryRuleError(ONLY_DM_SAYS)
                if not unrevealed:
                    ends = await w.select(
                        ENTITIES,
                        " AND id = ANY(%s) AND NOT hidden_from_players AND NOT audience_limited"
                        " AND NOT unnamed",
                        [[current["subject_id"], current["object_id"]]],
                    )
                    if len(ends) < 2:
                        # Two different refusals, so the website can say which (#3426): an end the
                        # story never named is given a name first; any other end is shown first.
                        both = await w.select(
                            ENTITIES,
                            " AND id = ANY(%s)",
                            [[current["subject_id"], current["object_id"]]],
                        )
                        if any(e["unnamed"] for e in both):
                            raise MemoryRuleError(unnamed_mod.NAME_BEFORE_SHOWING)
                        raise MemoryRuleError(NAMES_NOT_SHOWN)
                changes["unrevealed"] = unrevealed
                if not unrevealed and current.get("assumed"):
                    changes["assumed"] = False  # (the DM's own 👁️ Reveal says it's right)
            if to_session_at is not None:
                _check_span(current["from_session_at"], to_session_at)
                changes["to_session_at"] = to_session_at
            if end_reason is not None:
                if to_session_at is None or end_reason not in END_REASONS:
                    raise ValueError("An end reason goes with an end.")
                if current["predicate"] not in hand_over_mod.HELD:
                    raise MemoryRuleError("Only owning or holding something ends with a reason.")
                changes["end_reason"] = end_reason
            if (
                current["predicate"] == threads_mod.LED_TO
                and changes.get("status") == CONFIRMED
                and current["status"] != CONFIRMED
                and changes.get("to_session_at", current["to_session_at"]) is None
            ):
                # Confirming a "led to" link makes it live, so it gets the checks a new one gets
                # (#2673): both ends confirmed, and no loop with the links already live.
                await _check_led_to_live(
                    w, relation_id, current["subject_id"], current["object_id"]
                )
            if (
                current["predicate"] == threads_mod.BRANCH_OF
                and changes.get("status") == CONFIRMED
                and current["status"] != CONFIRMED
                and changes.get("to_session_at", current["to_session_at"]) is None
            ):  # (#4471: confirming a "branch of" makes it live, with a new one's checks)
                await _check_branch_live(
                    w, relation_id, current["subject_id"], current["object_id"]
                )
            row = await w.update(RELATIONS, relation_id, changes)
            if waiting_guess(_relation(current)) and row["status"] == CONFIRMED:
                await flag_kept(w, relation_id)  # (only a guess host was never judged as a fact)
            made = _relation(row)
            if (
                made.status == CONFIRMED
                and made.to_session_at is None
                and (changes.keys() & {"status", "to_session_at"})
            ):  # (it just became live: an item's other whereabouts settle, #3363)
                made, _ = await _settle_whereabouts(w, made)
            if changes.keys() & {"status", "to_session_at", "assumed"}:
                await _reopen_if_nested(w, made)  # (kept or revealed: #4173 slice 5)
            return Written(made, w.batch)

    # ---- beliefs: who believes a connection (#2409; docs/STORY_MEMORY.md, section 9) -----------

    async def what_rests_on(
        self,
        guild_id: int,
        campaign_id: str,
        *,
        source: str,
        entity_id: str | None = None,
        belief_id: str | None = None,
    ) -> list[lineage.Resting]:
        """The DM's finder (#3091): every current belief that rests on this entry (it said it, or
        a belief that did was revised, retracted, branched or passed on into this one), or on
        this belief. Only the DM asks; nothing is changed, and nothing returned holds a word."""
        if source != DM:
            raise MemoryRuleError("Only the DM can ask what rests on this.")
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await lineage.resting_on(scope, source_id=entity_id, belief_id=belief_id)

    async def lies(self, guild_id: int, campaign_id: str, *, source: str) -> list[lies_mod.Lie]:
        """Who thinks a speaker lied (#3091): every current lie, for the DM only. Ids and numbers;
        the caller makes the words from names it may use."""
        if source != DM:
            raise MemoryRuleError("Only the DM can see every lie.")
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await lies_mod.all_lies(scope)

    async def lies_my_characters_think(
        self, guild_id: int, campaign_id: str, user_id: int
    ) -> list[lies_mod.Lie]:
        """What this player's own characters think about who lied, and nothing else: through the
        gate, so it names only a connection and a character they may know. `user_id` must be the
        signed-in person's own (it trusts it, like `what_my_characters_know`)."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            mine = await knowers.characters_of(scope, user_id)
            return await lies_mod.lies_my_characters_think(scope, list(mine))

    async def believed_at(
        self, guild_id: int, campaign_id: str, perspective_id: str, game_time: int, *, source: str
    ) -> list[as_of.Believed]:
        """What a point of view believed as of a game time (#3091): for the DM only, any point of
        view. A belief with no game time is never in it (see `memory/as_of.py`)."""
        if source != DM:
            raise MemoryRuleError("Only the DM can see any point of view.")
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await as_of.believed_at(scope, perspective_id, game_time)

    async def my_characters_believed_at(
        self, guild_id: int, campaign_id: str, user_id: int, game_time: int
    ) -> list[as_of.Believed]:
        """What this player's own characters believed as of a game time, through the gate and
        nothing of anyone else's. `user_id` must be the signed-in person's own (it trusts it, like
        `what_my_characters_know`)."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            mine = await knowers.characters_of(scope, user_id)
            return await as_of.my_characters_believed_at(scope, list(mine), game_time)

    async def perspectives(self, guild_id: int, campaign_id: str) -> list[Perspective]:
        """Who holds beliefs in this campaign: The truth and The party, then any character's."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            rows = await scope.select(PERSPECTIVES, " ORDER BY created_at, id")
        return [Perspective(r["id"], r["kind"], r["entity_id"], r["created_at"]) for r in rows]

    async def believe(
        self,
        guild_id: int,
        campaign_id: str,
        perspective_id: str,
        relation_id: str,
        confidence: float,
        status: str,
        *,
        source: str,
        evidence: Sequence[str] = (),
        session_at: int | None = None,
        derived_from: str | None = None,
        change_kind: str | None = None,
        sources: Sequence[str] = (),
        game_time: int | None = None,
    ) -> Written[Belief]:
        """A perspective comes to believe a connection at `confidence` (0.0 certainly false to 1.0
        certainly true), with a status and the evidence it points at by id. A new row, never an
        edit, so the history stays; logged, so Undo takes it back. Only the DM writes The truth.
        The one way every writer records a belief. `derived_from` and `change_kind` say which
        belief this one revises or came from, and how; `sources` are the entries that said it
        (#3091)."""
        async with self._write(guild_id, campaign_id, source) as w:
            await beliefs.perspective_ids(w)  # The truth and The party exist before anything else
            belief = await beliefs.believe_in(
                w, perspective_id, relation_id, confidence, status,
                evidence=evidence, session_at=session_at, derived_from=derived_from,
                change_kind=change_kind, sources=sources, game_time=game_time,
            )  # fmt: skip
            return Written(belief, w.batch)

    async def set_connection_knowers(
        self,
        guild_id: int,
        campaign_id: str,
        relation_id: str,
        character_ids: Sequence[str],
        *,
        source: str,
        dm_chose_secret: bool,
        players_only: bool = False,
        listed: Collection[str] | None = None,
    ) -> Written[list[str]]:
        """ "Who knows this?" for a hidden connection (#2935): exactly these player characters know
        it, or only the DM when none. One change, so Undo takes it back. Only the DM. `listed`: the
        characters the DM's list showed (`knowers.set_connection_knowers`, #4968)."""
        async with self._write(guild_id, campaign_id, source, dm_chose_secret=dm_chose_secret) as w:
            await beliefs.perspective_ids(w)
            chosen = await knowers.set_connection_knowers(
                w, relation_id, character_ids, players_only=players_only, listed=listed
            )
            return Written(chosen, w.batch)

    async def set_alias_knowers(
        self,
        guild_id: int,
        campaign_id: str,
        alias_id: str,
        character_ids: Sequence[str],
        *,
        source: str,
        dm_chose_secret: bool,
        players_only: bool = False,
        backstory_of: str | None = None,
        adding: bool = False,
    ) -> Written[list[str]]:
        """ "Who knows this?" for a secret other name (#2935). Only the DM. `players_only`: the
        list holds player characters only, so an NPC who knows it keeps knowing (#3197).
        `backstory_of`: the name came from that character's backstory, so that character's row
        is marked and never copied to another (#4795). `adding`: these characters learn it on top
        of everyone who knows it already (an upload's first knower, #4977), never in their place."""
        async with self._write(guild_id, campaign_id, source, dm_chose_secret=dm_chose_secret) as w:
            if adding:  # (read in the same write, so nobody told meanwhile is dropped)
                held = (await knowers.alias_knowers(w, [alias_id])).get(alias_id, [])
                character_ids = [*held, *(c for c in character_ids if c not in held)]
                players_only = True
            fresh = backstory_of is not None and not await knowers.holds(
                w, "alias", alias_id, backstory_of
            )
            chosen = await knowers.set_alias_knowers(
                w, alias_id, character_ids, players_only=players_only
            )
            if fresh and backstory_of is not None and backstory_of in chosen:
                await knowers.mark_backstory(w, "alias", alias_id, backstory_of)
            return Written(chosen, w.batch)

    async def set_statement_knowers(
        self,
        guild_id: int,
        campaign_id: str,
        kind: str,
        statement_id: str,
        character_ids: Sequence[str] | Mapping[str, float],
        *,
        source: str,
        dm_chose_secret: bool,
    ) -> Written[list[str]]:
        """Who knows an entry, a property, a connection or an other name (#2995, §9b): exactly
        these characters (player characters, NPCs) or groups, each sure (a list) or with a
        certainty from 0.0 to 1.0 (a mapping); none: only the DM. One change, so Undo takes
        it back. Only the DM."""
        async with self._write(guild_id, campaign_id, source, dm_chose_secret=dm_chose_secret) as w:
            chosen = await knowers.set_statement_knowers(w, kind, statement_id, character_ids)
            if kind == gate.CONNECTION and chosen:
                # (the DM saying who knows DMbot's assumed place is the DM's word on it: #4173)
                row = await w.get(RELATIONS, statement_id)
                if row is not None and row["assumed"]:
                    await w.update(RELATIONS, statement_id, {"assumed": False})
            return Written(chosen, w.batch)

    async def set_visit_when(
        self,
        guild_id: int,
        campaign_id: str,
        relation_id: str,
        choice: visit_when_mod.VisitWhen,
        *,
        source: str,
    ) -> Written[Relation]:
        """📅 Change when (#5407, fact_times.md 2.7): the DM says when a kept visit happened: a game
        day, as it was learned, not known, or (a season or moon time) a different one from the
        others. Written with `when_from` "dm" (`visit_when.changes`), and the mover's visits are put
        in order again in the same change, so one Undo takes both back. The replay runs even for
        the DM's own word: this is the DM setting *when*, not the by-hand *place* that #4571 makes
        newest. Only the DM, and only a confirmed "was last seen in" visit of this campaign; a day
        after the table learned it is refused in plain words (rule 3). Returns the visit as it
        now stands."""
        if source != DM:
            raise MemoryRuleError(ONLY_DM_SAYS)
        async with self._write(guild_id, campaign_id, source) as w:
            row = await w.get(RELATIONS, relation_id)
            if row is None:
                raise MemoryRuleError(NOT_A_VISIT)
            rel = _relation(row)
            kind = str((await _entity_row(w, rel.subject_id))["type"])
            if (
                rel.predicate != whereabouts.LOCATED
                or rel.status != CONFIRMED
                or kind == "item"
                or not whereabouts._moves(kind)
                or place_words.slot(rel.detail, kind)[0] != place_words.LAST_SEEN
            ):
                raise MemoryRuleError(NOT_A_VISIT)
            await w.update(RELATIONS, rel.id, visit_when_mod.changes(rel, choice))
            nesting = await states.place_nesting(w, await _load_ontology(w))
            await _resettle(w, rel, kind, nesting.relation)
            return Written(_relation(await w.get(RELATIONS, rel.id) or {}), w.batch)

    async def redate_named(self, guild_id: int, campaign_id: str) -> int:
        """The DM's marks changed (#5423, fact_times.md 2.4a; Supervisor's ruling on #5423, point
        4): every kept visit told with a season or moon time is worked out again against the
        marks as they are now, so a mark set after "the 2nd day of summer" was told places it, and
        a mark cleared or undone takes it back to words. Only a told time moves (`when_from`
        `said` or `worked_out`, with `when_in` and a learned minute): the DM's own (`dm`) and a seen
        one never do (2.7). The movers it touched are put in order again (`_resettle`, rule 7
        holds). One change, written as the DM's, since the DM changed the mark. Safe to call
        again: a damaged marks value counts as none, so a visit a mark placed goes back to words
        until the marks read again. Returns how many visits changed."""
        async with self._write(guild_id, campaign_id, DM) as w:
            rows = await w.select(
                RELATIONS,
                " AND predicate = %s AND status = %s AND when_in <> ''"
                " AND when_from = ANY(%s) AND learned_game_time IS NOT NULL",
                [whereabouts.LOCATED, CONFIRMED, [when_words_mod.SAID, when_words_mod.WORKED_OUT]],
            )
            if not rows:
                return 0
            calendar = await ClockStore._read_calendar(w.conn, *w.ids)
            marks = (await ClockStore._read_marks(w.conn, *w.ids))[0]
            moved: dict[str, Relation] = {}
            changed = 0
            for rel in map(_relation, rows):
                got = when_words_mod.read_when(
                    rel.when_words, rel.learned_game_time, calendar, marks
                )
                if not got.when_in:
                    # (its words now read as something else, such as a date of a calendar set
                    # since: that is no mark's to change, the reviewer; left as it is)
                    continue
                span = (got.earliest, got.latest)
                if not when_fits(span[0], span[1], rel.learned_game_time):
                    span = (None, None)  # (rule 3: nothing happened after it was learned)
                # (as the keep path words it: worked out from a mark, else a named time said)
                happened_from = (got.when_from if span[0] is not None else "") or (
                    when_words_mod.SAID
                )
                # (`from_game_time` is the known day, 2.2, so an as-of reading sees it too)
                now = (rel.when_earliest, rel.when_latest, rel.when_from, rel.from_game_time)
                if now == (*span, happened_from, span[0]):
                    continue
                await w.update(
                    RELATIONS, rel.id,
                    {"when_earliest": span[0], "when_latest": span[1],
                     "when_from": happened_from, "from_game_time": span[0]},
                )  # fmt: skip
                changed += 1
                moved.setdefault(rel.subject_id, rel)
            if moved:
                nesting = await states.place_nesting(w, await _load_ontology(w))
                for rel in moved.values():
                    kind = str((await _entity_row(w, rel.subject_id))["type"])
                    current = _relation(await w.get(RELATIONS, rel.id) or {})
                    await _resettle(w, current, kind, nesting.relation)
            # (counts only, never a word of the story)
            log.info("Re-dated %d of %d visit(s) after a mark", changed, len(rows))
            return changed

    async def learn_statement(
        self,
        guild_id: int,
        campaign_id: str,
        kind: str,
        statement_id: str,
        character_id: str,
        *,
        source: str,
        heard_in: tuple[int | None, Sequence[str]] | None = None,
    ) -> Written[bool]:
        """One character learns one statement (#2996): the DM keeps a "who learned what"
        proposal. One row at that character's own point of view, sure; nobody else changes. Once
        kept, the gate shows the statement (and the entries it names) to that character's player.
        One change, so one Undo. Only the DM. Returns whether anything changed.

        `heard_in` (#5412, fact_times slice 6): the proposal's session and lines, so the row
        carries when this character learned it: that session, and the clock at its first line
        still there by its speaker's group (`learned_at`, as a fact's own time)."""
        async with self._write(guild_id, campaign_id, source) as w:
            await _not_assumed(w, kind, statement_id)
            when = None
            if heard_in is not None:
                session_at, lines = heard_in
                when = knowers.Learned(session_at, await learned_at(w, session_at, lines))
            changed = await knowers.learn(w, kind, statement_id, character_id, when)
            return Written(changed, w.batch)

    async def learn_statements(
        self,
        guild_id: int,
        campaign_id: str,
        kind: str,
        pairs: Sequence[tuple[str, str]],
        *,
        source: str,
        backstory: bool = False,
    ) -> Written[int]:
        """Several (statement, character) pairs learned at once (#3963 b: a backstory section's
        names, by their own character), each as `learn_statement`, in ONE change, so one Undo
        takes them all back. A pair that is refused (a name gone meanwhile) is skipped and the
        rest are kept. Only the DM. Returns how many changed. `backstory`: each character learns
        it from its own backstory, so a row this makes is marked and never copied (#4795)."""
        async with self._write(guild_id, campaign_id, source) as w:
            changed = 0
            for statement_id, character_id in pairs:
                try:  # (`learn` checks before it writes: a refused one leaves the others)
                    await _not_assumed(w, kind, statement_id)
                    fresh = backstory and not await knowers.holds(
                        w, kind, statement_id, character_id
                    )
                    changed += int(await knowers.learn(w, kind, statement_id, character_id))
                    if fresh:
                        await knowers.mark_backstory(w, kind, statement_id, character_id)
                except MemoryRuleError:
                    continue
            return Written(changed, w.batch if changed else None)

    async def tell_character(
        self, guild_id: int, campaign_id: str, alias_id: str, character_id: str, *, source: str
    ) -> Written[bool]:
        """ "Tavin now knows the guard is Ken" (#3089): tell one character that a secret other
        name is the entry it belongs to, the entry's name only. One change, so one Undo. Only the
        DM. Returns whether anything changed."""
        async with self._write(guild_id, campaign_id, source) as w:
            changed = await told.tell(w, alias_id, character_id)
            return Written(changed, w.batch)

    async def told_characters(self, guild_id: int, campaign_id: str, alias_id: str) -> list[str]:
        """The characters told that this secret name is its entry (#3542): the DM's page offers
        Take back for each, and "Tell" for the others who hold the name."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await told.told_characters(scope, alias_id)

    async def take_back_told(
        self, guild_id: int, campaign_id: str, alias_id: str, character_id: str, *, source: str
    ) -> Written[bool]:
        """The DM takes a telling back (#3089), without Undo: the character holds the name and
        nothing more. Only the DM; refused when the character was not told."""
        async with self._write(guild_id, campaign_id, source) as w:
            await told.take_back(w, alias_id, character_id)
            return Written(True, w.batch)

    async def add_common_knowledge(
        self,
        guild_id: int,
        campaign_id: str,
        kind: str,
        statement_ids: Sequence[str],
        certainty: float = 1.0,
        *,
        source: str,
    ) -> Written[int]:
        """Common knowledge (#4537): these statements are known to every character, now or later
        (`knowers.add_common`). Written by a World read and a smart guess's "world" statements;
        only adds, one change with its own Undo. Returns how many rows it added or raised."""
        async with self._write(guild_id, campaign_id, source) as w:
            added = await knowers.add_common(w, kind, statement_ids, certainty)
            return Written(added, w.batch)

    async def remove_common_knowledge(
        self, guild_id: int, campaign_id: str, kind: str, statement_ids: Sequence[str]
    ) -> Written[int]:
        """The DM takes common knowledge back (#4537 slice 1b: another answer on "Who knows this?"):
        their own choice, one change with its own Undo. Returns how many rows went."""
        async with self._write(guild_id, campaign_id, DM, dm_chose_secret=True) as w:
            gone = await knowers.remove_common(w, kind, statement_ids)
            return Written(gone, w.batch)

    async def common_knowledge(
        self, guild_id: int, campaign_id: str, kind: str, statement_ids: Sequence[str]
    ) -> set[str]:
        """Which of these statements are common knowledge (#4537), for the DM's own page."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await knowers.common_of(scope, kind, statement_ids)

    async def entries_shown(
        self, guild_id: int, campaign_id: str, entity_ids: Sequence[str]
    ) -> set[str]:
        """Which of these entries the players are shown (`knowers.entry_shown`, the gate's rule):
        🌍 Common knowledge is refused for anything that hangs off one they aren't (#4537)."""
        if not entity_ids:
            return set()
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            rows = await scope.select(ENTITIES, " AND id = ANY(%s)", [list(entity_ids)])
        return {str(r["id"]) for r in rows if knowers.entry_shown(r)}

    async def mark_guess(
        self,
        guild_id: int,
        campaign_id: str,
        kind: str,
        statement_ids: Sequence[str],
        certainty: float,
        *,
        source: str,
        made_since: int,
    ) -> int:
        """Record that the player characters who know these statements know them as a guess
        (`certainty`, below 1.0), not as the DM's word (#2959). It changes only the certainty of
        rows that exist, and only those written from `made_since` (the caller's own keep, which ran
        in an earlier write: #4524): who knows what is the old flags' business until the readers
        move."""
        async with self._write(guild_id, campaign_id, source) as w:
            return await knowers.mark_guess(w, kind, statement_ids, certainty, made_since)

    async def statement_knowers(
        self, guild_id: int, campaign_id: str, kind: str, statement_ids: Sequence[str]
    ) -> dict[str, list[str]]:
        """The characters (entry ids) who know each of these statements."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await knowers.statement_knowers(scope, kind, statement_ids)

    async def visible_to(
        self, guild_id: int, campaign_id: str, viewer: gate.Viewer
    ) -> gate.Visible:
        """What this viewer may know of the campaign: the one gate (#2995)."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await gate.visible_to(scope, viewer)

    async def entries_shown_to_table(self, guild_id: int, campaign_id: str) -> frozenset[str]:
        """The entries the table holds now (`gate.table_viewer` with no live session: the current
        party, or common knowledge only with nobody in it; Supervisor's ruling M on #4537): what
        a keep may treat as "shown to the players" (#4823). Reads only (§9 rule 6)."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await gate.entries_for(scope, await gate.table_viewer(scope))

    async def entries_seen_by(
        self, guild_id: int, campaign_id: str, user_id: int
    ) -> frozenset[str]:
        """The one answer to "what does this person (not a DM) hold" for the names lists, cards and
        files built from the lookup (party knowledge slice 5b, #4537; Supervisor's rulings O and P):
        what their own player characters know, each character's own entry included, and with no
        character in this campaign, common knowledge only (failing closed, ruling M). Who plays a
        character is read here, from the database, never from the request. Reads only (§9 rule 6).
        Not for a DM, who sees everything."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            mine = frozenset(await knowers.characters_of(scope, user_id))
            viewer = gate.Viewer.player(mine) if mine else gate.Viewer.the_world()
            return await gate.entries_for(scope, viewer) | mine

    async def kept_newer_visit(
        self, guild_id: int, campaign_id: str, mover_id: str
    ) -> tuple[Relation, Relation] | None:
        """For the DM's card only (#5417, fact_times.md 8, answer 2): (the visit the players see as
        last known, the newer one kept from them), by `whereabouts.kept_newer`, or None. Reads
        only; never for a player's view."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            mover = await scope.get(ENTITIES, mover_id, lock=False)
            if mover is None:
                return None
            rows = await scope.select(
                RELATIONS, " AND subject_id = %s AND predicate = %s AND status = %s",
                [mover_id, whereabouts.LOCATED, CONFIRMED],
            )  # fmt: skip
            visits = [_relation(r) for r in rows]
            if sum(1 for v in visits if v.secret or v.unrevealed) == 0:
                return None  # (nothing kept from the players: the common case, one read)
            lines = await _first_lines(scope, visits)
            return whereabouts.kept_newer(visits, str(mover["type"]), lines.get)

    async def dm_visit_times(
        self, guild_id: int, campaign_id: str, lookup: CampaignLookup
    ) -> list[visit_times_mod.VisitTime]:
        """For the DM's date tools only (#5469 slice 4b): every confirmed visit of this campaign
        with its time, by `visit_times.build` (secret ones included: never for a table question).
        `lookup` is this campaign's, for the names. One read."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            rows = await scope.select(
                RELATIONS, " AND predicate = %s AND status = %s", [whereabouts.LOCATED, CONFIRMED]
            )
            visits = [_relation(r) for r in rows]
            if not visits:
                return []
            ids = sorted({v.subject_id for v in visits} | {v.object_id for v in visits})
            kinds = {
                str(e["id"]): str(e["type"])
                for e in await scope.select(ENTITIES, " AND id = ANY(%s)", [ids])
            }
            lines = await _first_lines(scope, visits)
        return visit_times_mod.build(visits, kinds, lines, lookup)

    async def own_learned_times(
        self, guild_id: int, campaign_id: str, user_id: int, relation_ids: Sequence[str]
    ) -> dict[str, int | None]:
        """For a player (not a DM): when their own characters learned each of these connections,
        where that was not with the table (#5412: told later, caught up, joined): the game minute,
        or None when it wasn't told. A connection they learned with the table is left out, so its
        own learned time stands. Who plays a character is read here, never from the request."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            mine = await knowers.characters_of(scope, user_id)
            return await knowers.own_learned(scope, mine, relation_ids)

    async def connection_knowers(
        self, guild_id: int, campaign_id: str, relation_ids: Sequence[str]
    ) -> dict[str, list[str]]:
        """Which player characters (entry ids) know each of these hidden connections. For the
        DM's views and a player's own; no public reader asks."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await knowers.connection_knowers(scope, relation_ids)

    async def alias_knowers(
        self, guild_id: int, campaign_id: str, alias_ids: Sequence[str]
    ) -> dict[str, list[str]]:
        """Which player characters (entry ids) know each of these secret other names."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await knowers.alias_knowers(scope, alias_ids)

    async def check_knowers(
        self, guild_id: int, campaign_id: str, character_ids: Sequence[str]
    ) -> None:
        """Raise `MemoryRuleError` if these are not all this campaign's confirmed characters
        (NPCs included, at most 60), writing nothing (#2935, #3197)."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            await knowers.check_characters(scope, character_ids)

    async def what_my_characters_know(
        self, guild_id: int, campaign_id: str, user_id: int
    ) -> knowers.Mine:
        """What this person's own characters know that the table does not (#2935): the one reader
        a player's page asks for it. Nothing of anyone else's, and nothing public."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await knowers.what_my_characters_know(scope, user_id)

    async def characters_of(self, guild_id: int, campaign_id: str, user_id: int) -> list[str]:
        """The player characters this person plays (entry ids)."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            return await knowers.characters_of(scope, user_id)

    async def pin(
        self, guild_id: int, campaign_id: str, relation_id: str, pinned: bool, *, source: str
    ) -> Written[Belief]:
        """📌 Pin as 100% truth, or Unpin (#2447): the DM's word that this connection is true in the
        story. A new belief of The truth's in one change, so one Undo takes it back. DM only."""
        async with self._write(guild_id, campaign_id, source) as w:
            await beliefs.perspective_ids(w)
            belief = await beliefs.set_pin(w, relation_id, pinned)
            return Written(belief, w.batch)

    async def pinned_connections(self, guild_id: int, campaign_id: str) -> set[str]:
        """The ids of the confirmed connections the DM has pinned as 100% truth now."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            cur = await scope.conn.execute(
                "SELECT b.relation_id FROM memory_beliefs b JOIN memory_perspectives p"
                " ON p.guild_id = b.guild_id AND p.campaign_id = b.campaign_id"
                " AND p.id = b.perspective_id JOIN memory_relations r"
                " ON r.guild_id = b.guild_id AND r.campaign_id = b.campaign_id"
                " AND r.id = b.relation_id WHERE b.guild_id = %s AND b.campaign_id = %s"
                " AND p.kind = 'truth' AND b.pinned AND r.status = 'confirmed'"
                " AND r.to_session_at IS NULL"
                " AND b.seq = (SELECT max(x.seq) FROM memory_beliefs x WHERE"
                " x.guild_id = b.guild_id AND x.campaign_id = b.campaign_id"
                " AND x.perspective_id = b.perspective_id AND x.relation_id = b.relation_id)",
                scope.ids,
            )
            return {str(r["relation_id"]) for r in await cur.fetchall()}

    async def party_view(
        self, guild_id: int, campaign_id: str, *, known_only: bool = True
    ) -> list[Belief]:
        """What The party believes of the confirmed connections: the current belief for each. With
        `known_only` (what players are shown today) just those held as fact, at 1.0; without, the
        party's theories too. A connection with no party belief is not in it (a secret one)."""
        return await self._view(guild_id, campaign_id, "party", known_only)

    async def table_names(self, guild_id: int, campaign_id: str) -> list[str]:
        """The names and things the *table* knows (#3244): every entry the party (what every
        player character knows) may see, each by the name the party is shown, never a secret one
        and never an entry the party has no name for. This is the only list the theatrical
        transcript's AI is given to resolve a "him" or an "it" with. Sorted, no repeats."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            viewer = gate.Viewer.the_party()
            seen = await gate.visible_to(scope, viewer)
            ids = sorted(seen.entries)
            if not ids:
                return []
            shown = await gate.names_for(scope, viewer, ids)
            return sorted({name for name in shown.values() if name})

    async def truth_view(self, guild_id: int, campaign_id: str) -> list[Belief]:
        """What The truth holds of the confirmed connections, secret ones included: the current
        belief for each, the DM's view."""
        return await self._view(guild_id, campaign_id, "truth", False)

    async def _view(
        self, guild_id: int, campaign_id: str, kind: str, known_only: bool
    ) -> list[Belief]:
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            cur = await scope.conn.execute(
                "SELECT b.id, b.perspective_id, b.relation_id, b.confidence, b.status,"
                " b.session_at, b.evidence_ids, b.seq, b.recorded_at FROM ("
                "  SELECT DISTINCT ON (b.relation_id) b.*, r.secret AS relation_secret"
                "    FROM memory_beliefs b"
                "    JOIN memory_perspectives p ON p.guild_id = b.guild_id"
                "     AND p.campaign_id = b.campaign_id AND p.id = b.perspective_id"
                "    JOIN memory_relations r ON r.guild_id = b.guild_id"
                "     AND r.campaign_id = b.campaign_id AND r.id = b.relation_id"
                "   WHERE b.guild_id = %s AND b.campaign_id = %s AND p.kind = %s"
                "     AND r.status = 'confirmed'"
                "   ORDER BY b.relation_id, b.seq DESC) b"
                " WHERE (NOT %s OR b.confidence >= 1.0) AND b.confidence > 0"
                # defence in depth: the players never hold a secret connection as fact
                " AND (%s <> 'party' OR NOT (b.confidence >= 1.0 AND b.relation_secret))"
                " ORDER BY b.relation_id",
                (*scope.ids, kind, known_only, kind),
            )
            return [beliefs.belief_of(r) for r in await cur.fetchall()]

    async def relation(self, guild_id: int, campaign_id: str, relation_id: str) -> Relation | None:
        """One connection of any status (rejected ones too), or None. For a retried job to tell
        "already done" from "never there"; nothing else lists a rejected connection."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            rows = await scope.select(RELATIONS, " AND id = %s", [relation_id])
            return _relation(rows[0]) if rows else None

    async def change_relation_words(
        self,
        guild_id: int,
        campaign_id: str,
        relation_id: str,
        predicate: str,
        detail: str,
        *,
        source: str,
        directional: bool = False,
        swap: bool = False,
        dm_feeling: bool = False,
    ) -> Written[Relation]:
        """New words between the same two names, in ONE change, so one Undo puts the old words
        back whole. The new connection is added (keeping who sees it) and the old one ended in the
        same write, so a refusal leaves the old as it was. Words that only differ in capitals are
        the same connection (the duplicate rule): nothing is ended, and the connection comes back
        as it is. Words that already exist between the two names reuse that connection, and a
        secret one never becomes public. `dm_feeling`: the DM picked a feeling on a `knows` line
        (#3642), so their own Reputation for the pair is written in the same change and the line
        never seems to ignore the pick (`_dm_feeling_in`)."""
        async with self._write(guild_id, campaign_id, source) as w:
            current = await w.get(RELATIONS, relation_id)
            if current is None or current["status"] != CONFIRMED:
                raise MemoryRuleError(NOT_FOUND)
            # The DM's direction for it (#4154) stays with the same kind; a new kind starts from its
            # own default (a one-way rival made an enemy reads both ways, as every enemy does)
            mark = current["both_ways"] if predicate == current["predicate"] else None
            new = await self._replace_relation_in(
                w, current, predicate, detail, directional=directional, swap=swap,
                dm_feeling=dm_feeling, both_ways=mark,
            )  # fmt: skip
            return Written(new, w.batch)

    async def _replace_relation_in(
        self,
        w: Changes,
        current: dict[str, Any],
        predicate: str,
        detail: str,
        *,
        directional: bool,
        swap: bool,
        dm_feeling: bool = False,
        both_ways: bool | None = None,
    ) -> Relation:
        """`change_relation_words`'s work in a write already open: the connection written anew with
        every check `add_relation_in` makes, keeping who sees it and what is believed of it, and
        the old one ended (rejected: a correction, never history). Also a turn round (#4154)."""
        relation_id = str(current["id"])
        before = {
            r.id: r.status
            for r in await _relations_touching(w, current["subject_id"], current["object_id"])
        }
        # `swap`: the DM's words name the other name first ("Mira is the niece of Aldric" over a
        # connection stored the other way round, #2457), or the DM turned it round (#4154)
        first, second = (
            (current["object_id"], current["subject_id"])
            if swap
            else (current["subject_id"], current["object_id"])
        )
        new, _ = await self.add_relation_in(
            w, first, predicate, second, confidence=1.0,
            status=CONFIRMED, detail=detail, secret=bool(current["secret"]),
            unrevealed=bool(current["unrevealed"]), directional=directional,
            # new words or a new feeling keep whether they met (#3881)
            knows_how=str(current["knows_how"] or "") if predicate == KNOWS else "",
            both_ways=both_ways,
        )  # fmt: skip
        if dm_feeling and predicate == "knows" and w.source == DM:
            await _dm_feeling_in(w, new.subject_id, new.object_id, detail)
        if new.id == relation_id:
            return new
        # The words are new, or match a duplicate only proposed so far (the upgrade just made it
        # the DM's, with no beliefs yet): the new connection takes over (#2409)
        if before.get(new.id) != CONFIRMED:
            await beliefs.carry(w, current, new.id)
            moved = await w.get(RELATIONS, new.id)
            assert moved is not None
            new = _relation(moved)
        if current["secret"] and not new.secret:
            new = _relation(await w.update(RELATIONS, new.id, {"secret": True}))
        if (
            current.get("length_words") is not None
            and new.predicate == route_words.ROUTE_TO
            and new.length_words is None
        ):
            # a route's stated length follows it to its new words or its turn (#4255)
            new = _relation(await w.update(RELATIONS, new.id, _length_of(current)))
        # and who knows it (#2935): the list follows the statement to its new row, so new words or
        # a turn never quietly tell nobody or everybody (#4154, the reviewer's finding)
        await knowers.move_rows(w, "relation_id", relation_id, new.id)
        # and a road's condition (#4258), as its length does
        await map_fact_store.move_road(w, relation_id, new.id)
        check_status_change(current["status"], REJECTED, w.source)
        await w.update(RELATIONS, relation_id, {"status": REJECTED})
        return new

    async def resolve_flag(
        self, guild_id: int, campaign_id: str, flag_id: str, *, source: str
    ) -> Written[Flag]:
        async with self._write(guild_id, campaign_id, source) as w:
            row = await w.update(FLAGS, flag_id, {"status": "resolved"})
            return Written(_flag(row), w.batch)

    async def prune_changes(self, guild_id: int, campaign_id: str) -> int:
        """Delete this campaign's change-log rows older than `keep_days` (#164), so the
        log doesn't outgrow the memory. Whole batches go together (a batch's rows share
        one time), and an undo is never older than what it undid, so "already undone"
        stays true; Undo on a pruned batch says it's too late (`TooLateToUndo`). Runs only
        after a session, so Undo works for at least `keep_days`. Returns how many rows
        went."""
        cutoff = int(self._clock()) - self.keep_days * DAY
        # A plain server-scoped transaction, no campaign lock: it touches only rows too old
        # for any write in progress, and an undo reading them sees all of a batch or none.
        async with self._read(guild_id, campaign_id) as scope:
            cur = await scope.conn.execute(
                "DELETE FROM memory_changes"
                " WHERE guild_id = %s AND campaign_id = %s AND made_at < %s",
                (*scope.ids, cutoff),
            )
            pruned = cur.rowcount
            # what a merge moved goes with the batch it belongs to (#2438)
            await scope.conn.execute(
                "DELETE FROM merge_restores r WHERE r.guild_id = %s AND r.campaign_id = %s"
                " AND NOT EXISTS (SELECT 1 FROM memory_changes c WHERE c.guild_id = r.guild_id"
                " AND c.campaign_id = r.campaign_id AND c.batch = r.batch)",
                scope.ids,
            )
            return pruned

    async def resolve_stale_flags(self, guild_id: int, campaign_id: str) -> Written[list[Flag]]:
        """Close the open flags whose problem is gone (#164): an undo, a merge, an edit
        or a rejected fact can end a clash without touching the flag. Each flagged fact
        is checked again exactly as when it was flagged; a flag whose problem is still
        found stays open. Logged like any change (as EntityBot's upkeep), so it can be
        undone. A few statements however many flags are open. Skipped when the memory
        hasn't changed since the last check (#347); the same flag found twice (a fact
        moved by a merge is checked again) is closed but for the oldest. The closed flags
        come back in id order."""
        checked = (guild_id, campaign_id)
        async with self._read(guild_id, campaign_id) as scope:  # no lock if nothing's open
            if self._flags_checked.get(checked) == scope.version:
                return Written([], None)
            if not await scope.select(FLAGS, " AND status = 'open' LIMIT 1"):
                self._flags_checked[checked] = scope.version
                return Written([], None)
        async with self._write(guild_id, campaign_id, "entitybot") as w:
            closed = await _close_stale_flags(w)
        self._flags_checked[checked] = w.version  # after its own closes, if any
        return Written(closed, w.batch)

    # ---- mentions and corrections -------------------------------------------------------

    async def replace_session_heard(
        self, guild_id: int, campaign_id: str, session_started_at: int, heard: Sequence[Heard]
    ) -> int:
        """Put a session's counts of names said in the place of what was kept, in one transaction
        (#3172 item d's correction pass): running it twice gives the same rows, and a failure
        leaves the old counts. No rows (every line was retold) leaves the session with none.
        How many rows were written. Observations, not edits, as `add_session_heard`."""
        _check_time(session_started_at)
        rows = [
            h
            for h in heard
            if is_id(h.entity_id) and 0 < h.times <= 2**31 - 1 and 0 < h.speaker_id <= INT64_MAX
        ]
        async with self._db.guild(guild_id) as conn:
            await conn.execute(
                "DELETE FROM memory_heard WHERE guild_id = %s AND campaign_id = %s"
                " AND session_started_at = %s",
                (guild_id, campaign_id, session_started_at),
            )
            if not rows:
                return 0
            return await self._insert_heard(conn, guild_id, campaign_id, session_started_at, rows)

    async def add_session_heard(
        self, guild_id: int, campaign_id: str, session_started_at: int, heard: Sequence[Heard]
    ) -> int:
        """Keep how often names were said in a session, written once at its end; how
        many rows were written.

        Observations, not edits: no change log (nothing to undo) and no version change,
        so running copies don't reload (the caller drops its copy for next time). A name
        merged meanwhile counts for the one it was merged into; removed names are
        skipped. The caller has already left out people who stopped being recorded.
        """
        _check_time(session_started_at)
        rows = [
            h
            for h in heard
            if is_id(h.entity_id) and 0 < h.times <= 2**31 - 1 and 0 < h.speaker_id <= INT64_MAX
        ]
        if not rows:
            return 0
        async with self._db.guild(guild_id) as conn:
            return await self._insert_heard(conn, guild_id, campaign_id, session_started_at, rows)

    async def _insert_heard(
        self,
        conn: Conn,
        guild_id: int,
        campaign_id: str,
        session_started_at: int,
        rows: Sequence[Heard],
    ) -> int:
        """The insert both writers share: a name merged meanwhile counts for the one it was
        merged into, a removed one is skipped."""
        cur = await conn.execute(
            "INSERT INTO memory_heard"
            " (guild_id, campaign_id, entity_id, session_started_at, speaker_id, times)"
            " SELECT %s, %s, coalesce(e.merged_into, e.id), %s, h.speaker_id,"
            " sum(h.times)"
            " FROM unnest(%s::text[], %s::bigint[], %s::int[])"
            " AS h(entity_id, speaker_id, times)"
            " JOIN memory_entities e ON e.guild_id = %s AND e.campaign_id = %s"
            " AND e.id = h.entity_id AND e.status IN ('proposed', 'confirmed', 'merged')"
            " GROUP BY 3, 5"
            " ON CONFLICT (guild_id, campaign_id, session_started_at, entity_id, speaker_id)"
            " DO UPDATE SET times = memory_heard.times + EXCLUDED.times",
            (
                guild_id,
                campaign_id,
                session_started_at,
                [h.entity_id for h in rows],
                [h.speaker_id for h in rows],
                [h.times for h in rows],
                guild_id,
                campaign_id,
            ),
        )
        return cur.rowcount

    # `memory_mentions` holds pointers, never words (#2329): the after-session name scan keeps
    # where a suggested name was said (a line reference and the place in it, `memory/places.py`),
    # and the review card reads the words from the session's own transcript when it is drawn.
    # (Until then nothing wrote it, #1740; "was this name heard in a session?" is still
    # `memory_heard`.)
    async def mentions(
        self, guild_id: int, campaign_id: str, entity_id: str
    ) -> list[tuple[str, int | None]]:
        """The pointers kept for one entry: (line reference, the session's start), earliest
        session first."""
        async with self._read(guild_id, campaign_id, snapshot=True) as scope:
            rows = await scope.select(
                MENTIONS,
                " AND entity_id = %s ORDER BY session_started_at NULLS LAST, created_at, id",
                [entity_id],
            )
            return [
                (
                    str(r["line_ref"]),
                    None if r["session_started_at"] is None else int(r["session_started_at"]),
                )
                for r in rows
            ]

    async def add_mention(
        self,
        guild_id: int,
        campaign_id: str,
        entity_id: str,
        *,
        line_ref: str,
        span: tuple[int, int],
        confidence: float,
        method: str,
        source: str,
        session_started_at: int | None = None,
    ) -> Written[str]:
        _check_choice(method, MENTION_METHODS, "mention method")
        _check_confidence(confidence)
        _check_time(session_started_at)
        if not 0 < len(line_ref) <= LINE_REF_MAX or not 0 <= span[0] < span[1] <= 2**31 - 1:
            raise ValueError("Bad line reference or span")
        async with self._write(guild_id, campaign_id, source) as w:
            await _entity_row(w, entity_id)
            row = await w.insert(
                MENTIONS,
                {
                    "id": new_id(),
                    "entity_id": entity_id,
                    "session_started_at": session_started_at,
                    "line_ref": line_ref,
                    "span_start": span[0],
                    "span_end": span[1],
                    "confidence": confidence,
                    "method": method,
                    "created_at": w.now,
                },
            )
            return Written(str(row["id"]), w.batch)

    async def add_correction(
        self,
        guild_id: int,
        campaign_id: str,
        heard: str,
        *,
        action: str,
        source: str,
        entity_id: str | None = None,
    ) -> Written[Correction]:
        """A word heard should become an entity's name (`fix`), or must stay as heard
        (`keep`: from an Undo or "Keep as heard"). Already known: nothing changes.
        When both exist for the same words, `keep` wins (a wrong fix is worse than a
        missed one); the Transcript Cleaner applies that."""
        _check_choice(action, (FIX, KEEP), "correction action")
        if (action == FIX) != (entity_id is not None):
            raise ValueError("A fix needs an entity; a keep must not have one")
        heard = clean_text(heard)
        key = lookup_key(heard)
        async with self._write(guild_id, campaign_id, source) as w:
            if entity_id is not None:
                await _entity_row(w, entity_id)
            for row in await w.select(CORRECTIONS, " AND heard_key = %s", [key]):
                if (row["action"], row["entity_id"]) == (action, entity_id):
                    return Written(_correction(row), w.batch)
            row = await w.insert(
                CORRECTIONS,
                {
                    "id": new_id(),
                    "heard": heard,
                    "heard_key": key,
                    "entity_id": entity_id,
                    "action": action,
                    "source": source,
                    "created_at": w.now,
                },
            )
            return Written(_correction(row), w.batch)

    async def add_typed_name(
        self, guild_id: int, campaign_id: str, heard: str, name: str
    ) -> Written[Entity]:
        """A name the DM typed for words heard, that DMbot didn't know (#503): a new
        name to check in 📝 Check new names, and the rule that those words are written
        that way, in one change (one Undo takes back both)."""
        name, heard = clean_text(name), clean_text(heard)
        key = lookup_key(heard)
        typed_key = lookup_key(name)  # too long: refused before anything is written
        async with self._write(guild_id, campaign_id, DM) as w:
            onto = await _load_ontology(w)
            onto.active_type("concept")
            # Checked here, not only in the session's copy of the names: never a second
            # copy of a name, and never a secret one written as a new public name.
            cur = await w.conn.execute(
                "SELECT 1 FROM memory_aliases WHERE guild_id = %s AND campaign_id = %s"
                " AND key = %s AND status <> 'rejected' AND entity_id IN"
                + _LIVE_ENTITY_IDS
                + " LIMIT 1",
                (*w.ids, typed_key, *w.ids),
            )
            if await cur.fetchone() is not None:
                raise MemoryRuleError("That name is already in this campaign.")
            row = await w.insert(
                ENTITIES,
                {
                    "id": new_id(),
                    "type": "concept",
                    "name": name,
                    "description": "Typed by the DM for a misheard word",
                    **dfrom.columns(None),  # (DMbot's own words: no one's to quote, #5333)
                    "status": PROPOSED,
                    "merged_into": None,
                    "source": DM,
                    "created_at": w.now,
                    "played_by": None,
                    "role": None,
                    "needs_look": False,
                    "unique_item": None,
                },
            )
            await w.insert(ALIASES, _new_alias(w, row["id"], name, "full", PROPOSED, False, None))
            await w.insert(
                CORRECTIONS,
                {
                    "id": new_id(),
                    "heard": heard,
                    "heard_key": key,
                    "entity_id": row["id"],
                    "action": FIX,
                    "source": DM,
                    "created_at": w.now,
                },
            )
            return Written(_entity(row), w.batch)

    # ---- extending the rules ----------------------------------------------------------

    async def add_type(
        self,
        guild_id: int,
        campaign_id: str,
        term: TypeTerm,
        *,
        examples: Sequence[str],
        reason: str,
        source: str,
        session_started_at: int | None = None,
    ) -> Written[TypeTerm]:
        """A new kind of thing for this campaign only. Refused when an existing one
        fits, or when this session already added its share of new terms."""
        _check_list(examples, "examples")
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            onto.check_new_term(term.key, term.label, term.description, examples, reason)
            onto.check_new_type(term)
            await _check_growth(w, session_started_at)
            row = await w.insert(
                TYPES,
                {
                    "key": term.key,
                    "parent": term.parent,
                    "label": term.label.strip(),
                    "description": term.description.strip(),
                    "examples": [e.strip() for e in examples],
                    "reason": reason.strip(),
                    "status": ACTIVE,
                    "replaced_by": None,
                    "created_at": w.now,
                },
            )
            return Written(_type_term(row), w.batch)

    async def add_predicate(
        self,
        guild_id: int,
        campaign_id: str,
        term: PredicateTerm,
        *,
        examples: Sequence[str],
        reason: str,
        source: str,
        session_started_at: int | None = None,
    ) -> Written[PredicateTerm]:
        """A new kind of relationship for this campaign only (see `add_type`)."""
        _check_list(examples, "examples")
        async with self._write(guild_id, campaign_id, source) as w:
            return await _insert_predicate(w, term, examples, reason, session_started_at)

    async def kind_offer(self, guild_id: int, campaign_id: str) -> kind_offers.Offer | None:
        """The one offer to put to the DM now: see `kind_offer_list`."""
        return next(iter(await self.kind_offer_list(guild_id, campaign_id)), None)

    async def kind_offer_list(self, guild_id: int, campaign_id: str) -> list[kind_offers.Offer]:
        """The offers to put to the DM, most-said first (#3033): the words on the campaign's
        catch-all connections that no kind covers, that could become a kind (the rules on new
        kinds would accept them) and that the DM has not turned down. Also deletes the
        answers whose words have left the campaign. Counts only. (The sweep's writes run outside
        `_write` on purpose: they are only this bookkeeping, and one landing beside a Yes at worst
        leaves a row the next sweep deletes.)"""
        async with self._read(guild_id, campaign_id) as scope:
            onto = await _load_ontology(scope)
            found = await kind_offers.sweep(scope, await _covered_words(scope, onto))
        return [o for o in found if _kind_problem(onto, o) is None]

    async def answer_kind_offer(
        self, guild_id: int, campaign_id: str, words_key: str, state: str, *, seen: int
    ) -> None:
        """The DM's Not now (`later`: asked again once the count is `seen` + 3) or Never."""
        if state not in (kind_offers.LATER, kind_offers.NEVER):
            raise MemoryRuleError("Pick Not now or Never.")
        async with self._read(guild_id, campaign_id) as scope:
            await kind_offers.answer(scope, words_key, state, seen, int(self._clock()))

    async def clear_kind_offer(self, guild_id: int, campaign_id: str, words_key: str) -> bool:
        """The DM lifts a Never: these words may be offered again."""
        async with self._read(guild_id, campaign_id) as scope:
            return await kind_offers.clear(scope, words_key)

    async def make_kind_of_words(
        self, guild_id: int, campaign_id: str, words_key: str, *, source: str
    ) -> Written[PredicateTerm]:
        """The DM said Yes (#3033): the words become a kind of connection for this campaign, and
        every catch-all connection with those words moves to it, in ONE change (one Undo). The
        kind reads forward as the words and back as "is linked (“…”) to" (no reverse words are
        invented). Refused when the words are no longer offered (they changed since the question,
        or a kind now covers them) or a rule on new kinds says no; then nothing is written."""
        if source != DM:
            raise MemoryRuleError("Only the DM can make a kind of connection.")
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            found = await kind_offers.sweep(w, await _covered_words(w, onto))
            offer = next((o for o in found if o.words_key == words_key), None)
            if offer is None:
                raise MemoryRuleError("Those words have changed since DMbot asked. Ask again.")
            problem = _kind_problem(onto, offer)
            if problem is not None:
                raise MemoryRuleError(problem)
            term = _kind_term(offer)
            written = await _insert_predicate(
                w, term, [f"{offer.words} (the table said it {offer.count} times)"],
                "The same words were kept three times.", None,
            )  # fmt: skip
            for rid in offer.relation_ids:
                current = await w.get(RELATIONS, rid)
                if current is None or current["status"] != CONFIRMED:
                    continue
                before = {
                    r.id: r.status
                    for r in await _relations_touching(
                        w, current["subject_id"], current["object_id"]
                    )
                }
                new, _ = await self.add_relation_in(
                    w, current["subject_id"], term.key, current["object_id"], confidence=1.0,
                    status=CONFIRMED, detail="", secret=bool(current["secret"]),
                    unrevealed=bool(current["unrevealed"]), directional=True,
                )  # fmt: skip
                # (two old connections that fold to one new one: only the first carries its beliefs)
                if before.get(new.id) != CONFIRMED:
                    await beliefs.carry(w, current, new.id)
                    moved = await w.get(RELATIONS, new.id)
                    assert moved is not None
                    new = _relation(moved)
                if current["secret"] and not new.secret:  # (a secret never leaves a public twin)
                    await w.update(RELATIONS, new.id, {"secret": True})
                check_status_change(current["status"], REJECTED, source)
                await w.update(RELATIONS, rid, {"status": REJECTED})
            return written

    async def deprecate_term(
        self,
        guild_id: int,
        campaign_id: str,
        key: str,
        *,
        source: str,
        replaced_by: str | None = None,
    ) -> Written[None]:
        """Retire a campaign's own term. It stays, so old facts still read; the core
        can't be retired here."""
        async with self._write(guild_id, campaign_id, source) as w:
            onto = await _load_ontology(w)
            term: TypeTerm | PredicateTerm | None = onto.types.get(key) or onto.predicates.get(key)
            if term is None or term.core:
                raise MemoryRuleError(f"{key} can't be retired.")
            borrowed = await w.conn.execute(
                "SELECT 1 FROM memory_predicates WHERE guild_id = %s AND campaign_id = %s"
                " AND key = %s AND from_set IS NOT NULL",
                (*w.ids, key),
            )
            if await borrowed.fetchone() is not None:
                raise MemoryRuleError(
                    f"{term.label} comes from a shared set, so only the set can change it. "
                    "Unfollow the set to be rid of it."
                )
            if isinstance(term, TypeTerm):
                if replaced_by is not None:
                    onto.active_type(replaced_by)
                await w.update(TYPES, key, {"status": DEPRECATED, "replaced_by": replaced_by})
            else:
                if replaced_by is not None:
                    onto.active_predicate(replaced_by)
                await w.update(PREDICATES, key, {"status": DEPRECATED, "replaced_by": replaced_by})
            return Written(None, w.batch)

    # ---- undo -------------------------------------------------------------------------

    async def join_by_ai(
        self,
        guild_id: int,
        campaign_id: str,
        keep_id: str,
        gone_id: str,
        *,
        any_kind: bool = False,
    ) -> Written[Entity]:
        """DMbot's own answer to "Who is this?" (#3602): a waiting name is another name of a
        confirmed entry of the same kind. The DM never said it, so this is the one narrow case
        `merge` refuses to anyone but the DM, and it is its own method so that rule stays put.

        What it will not do (the owner's rule): nothing secret, hidden from players, limited to
        some characters, in disguise, a player or a player's character, unnamed, or of two
        different kinds; never a split, a merge of two confirmed entries or a removal. All of it
        is read again inside the write, at the moment of use. The moved names stay *waiting* (no
        `confirm_keys`), so players, the recap and table answers do not use the spelling until the
        DM confirms it; it is one change, so one Undo takes it all back.

        `any_kind`: a name of two or more words that is the known one but for a final "s" (#5215,
        slice 2): its waiting kind is only the reader's guess, so a different kind doesn't refuse
        it. Every other limit holds."""
        async with self._write(guild_id, campaign_id, WHO_SOURCE) as w:
            keep = await _entity_row(w, keep_id)
            gone = await _entity_row(w, gone_id)
            why = await _ai_join_refusal(w, keep, gone, any_kind=any_kind)
            if why:
                raise MemoryRuleError(why)
            kept = await self._merge_in(
                w, keep_id, gone_id, source=WHO_SOURCE, dm_said_same=True, keep_own_flags=True
            )
            final = await w.get(ENTITIES, kept)
            assert final is not None
            return Written(_entity(final), w.batch)

    async def waiting_joins(self, guild_id: int, campaign_id: str) -> list[WaitingJoin]:
        """The joins DMbot made by itself (`join_by_ai`) that the DM has neither confirmed nor
        undone, oldest first: what the after-session card lists ("DMbot answered N names itself;
        check them"). Read from the change log, so nothing else is stored. A join is waiting while
        its batch is not undone and a name it moved is still waiting on the entry."""
        async with self._read(guild_id, campaign_id) as scope:
            rows = await _moved_by_join(scope.conn, scope.ids)
            found: dict[int, WaitingJoin] = {}
            for r in rows:
                batch = int(r["batch"])
                if batch in found:
                    continue
                gone = (await scope.select(ENTITIES, " AND id = %s", [r["gone_id"]]))[:1]
                keep = (await scope.select(ENTITIES, " AND id = %s", [r["keep_id"]]))[:1]
                if gone and keep:
                    found[batch] = WaitingJoin(
                        batch, str(r["keep_id"]), str(r["gone_id"]),
                        str(gone[0]["name"]), str(keep[0]["name"]), int(r["made_at"]),
                    )  # fmt: skip
            return sorted(found.values(), key=lambda j: j.batch)

    async def confirm_join(self, guild_id: int, campaign_id: str, batch: int) -> int:
        """The DM says DMbot's own join was right (✅ / All fine): the names it moved onto the
        entry are confirmed, in one change by the DM. Only a name that join moved from the joined
        entry onto the kept one is touched (the same rows `waiting_joins` lists, read again inside
        the write). Raises "not found" when that batch is not one of DMbot's joins still waiting
        (undone, already confirmed, or not a join). Returns how many names were confirmed."""
        async with self._write(guild_id, campaign_id, DM) as w:
            ids = sorted({str(r["alias_id"]) for r in await _moved_by_join(w.conn, w.ids, batch)})
            confirmed = 0
            for alias_id in ids:
                current = await w.get(ALIASES, alias_id)
                if current is None or current["status"] != PROPOSED or current["secret"]:
                    continue
                await self._change_alias(w, alias_id, DM, CONFIRMED, None)
                confirmed += 1
            if not confirmed:
                raise MemoryRuleError(NOT_FOUND)
            return confirmed

    async def undo(
        self,
        guild_id: int,
        campaign_id: str,
        batch: int,
        *,
        source: str = "undo",
        after: Callable[[Changes], Awaitable[None]] | None = None,
    ) -> Written[None]:
        """Reverse one operation (see `undo_batch`). Returns the undo's own batch, which
        can be undone in turn to redo. `after` runs in the same write once the batch is reversed
        (a question the answer had closed is opened again, #2410): all of it happens, or none."""
        try:
            async with self._write(guild_id, campaign_id, source, undoes=batch) as w:
                await undo_batch(w, batch)
                await secret_questions_mod.undo(w, batch)
                await join_questions_mod.undo(w, batch)
                await _recheck_led_to_after_undo(w, batch)
                await _settle_kinds_after_undo(w, batch)
                await _reopen_claims_after_undo(w, batch)
                await _reopen_after_hand_over_undo(w, batch)
                if after is not None:
                    await after(w)
                return Written(None, w.batch)
        except TooLateToUndo:
            raise TooLateToUndo(self._too_late()) from None
        except (errors.UniqueViolation, errors.ForeignKeyViolation):
            # What the undo would put back clashes with something done since (a book entry taken
            # by another name), or what it points to is gone: not a crash, "changed since".
            raise MemoryRuleError(CHANGED_SINCE) from None

    async def undo_connection(
        self, guild_id: int, campaign_id: str, batch: int, *, within: int, secrets: bool
    ) -> Written[Relation]:
        """Put back a connection the DM removed or reworded (#1566, #2323): reverses that one
        batch, which must hold only changes to connections made by the DM, one of them ending a
        connection, no more than `within` seconds ago. A reworded one is the new connection added
        and the old one ended in that one batch, so both go back together. The ended row comes
        back exactly as it was (secret flag, source, status, detail). A secret one is only put
        back for someone who may see secrets (`secrets`), so a manager who isn't a DM can't touch
        it. Refused, with nothing written, if the connection changed since."""
        async with self._write(guild_id, campaign_id, "undo", undoes=batch) as w:
            cur = await w.conn.execute(
                "SELECT row_id, op, source, made_at, before, after FROM memory_changes"
                " WHERE guild_id = %s AND campaign_id = %s AND batch = %s AND table_name = %s",
                (*w.ids, batch, RELATIONS.name),
            )
            rows = await cur.fetchall()
            cur = await w.conn.execute(
                "SELECT table_name, op FROM memory_changes"
                " WHERE guild_id = %s AND campaign_id = %s AND batch = %s AND table_name <> %s",
                (*w.ids, batch, RELATIONS.name),
            )
            # (new words can raise a check's flag in the same change: it goes back with them, and
            # so do the beliefs written for the connections it added or ended, #2409)
            others = await cur.fetchall()
            # (and who knows each, #2995: the lists follow a connection ending or starting, each
            # write logged in the same batch, so they go back with it)
            if not rows or any(
                o["table_name"] not in (FLAGS.name, BELIEFS.name, KNOWERS.name)
                or (o["op"] != "insert" and o["table_name"] != KNOWERS.name)
                for o in others
            ):
                raise TooLateToUndo(self._too_late())
            ended = [
                r
                for r in rows
                if r["op"] == "update" and (r["after"] or {}).get("status") == REJECTED
            ]
            if not ended and _is_a_reveal(rows):  # 👁️ Show to players on a held-back one (#2404)
                ended = rows
            if not ended and _is_a_length_change(rows):  # the DM's 🛣️ Length (#4255)
                ended = rows
            when_row = None if ended else _visit_when_change(rows)  # 📅 Change when (#5407)
            if when_row is not None:
                ended = [when_row]
            if len(ended) != 1 or any(r["source"] != DM for r in rows):
                raise MemoryRuleError(NOT_FOUND)  # only a removal, rewording or reveal by the DM
            for r in rows:  # a secret is not even mentioned, old or not
                secret = (r["before"] or {}).get("secret") or (r["after"] or {}).get("secret")
                if secret and not secrets:
                    raise MemoryRuleError(NOT_FOUND)
            if any(w.now - r["made_at"] > within for r in rows):
                raise TooLateToUndo(self._too_late())
            await undo_batch(w, batch)
            await _recheck_led_to_after_undo(w, batch)
            back = await w.get(RELATIONS, ended[0]["row_id"])
            if back is None:
                raise MemoryRuleError(NOT_FOUND)
            restored = _relation(back)
            if when_row is None and restored.status == CONFIRMED and restored.to_session_at is None:
                # The DM took a removal back: an item has one current whereabouts (#3375), and
                # what the DM brings back counts as the newest word.
                restored, _ = await _settle_whereabouts(w, restored, by_hand=True)
            return Written(restored, w.batch)

    def _too_late(self) -> str:
        # Also true after a backup replaced the campaign: that starts a fresh log.
        return (
            f"Too late to undo: Undo works for {days(self.keep_days)}, and not from before a "
            "backup was loaded."
        )


async def _close_stale_flags(w: Changes) -> list[Flag]:
    """The cleanup's work, inside its write: see MemoryStore.resolve_stale_flags."""
    by_fact: dict[str, list[dict[str, Any]]] = {}
    for flag in await w.select(FLAGS, " AND status = 'open' ORDER BY created_at, id"):
        by_fact.setdefault(flag["relation_id"], []).append(flag)
    if not by_fact:
        return []
    onto = await _load_ontology(w)
    facts = [
        _relation(r) for r in await w.select(RELATIONS, " AND id = ANY(%s)", [sorted(by_fact)])
    ]
    ends = sorted({e for f in facts for e in (f.subject_id, f.object_id)})
    types = {e["id"]: e["type"] for e in await w.select(ENTITIES, " AND id = ANY(%s)", [ends])}
    # Only the facts a check can use (#347 perf-qa): the same pair (contradictions) and,
    # for a "how many" rule, the same end with the same term. Not every fact on both
    # ends, which made a busy name cost flags times facts.
    by_end: dict[tuple[str, str], list[Relation]] = {}
    by_pair: dict[frozenset[str], list[Relation]] = {}
    for r in await _relations_touching(w, *ends):
        for e in {r.subject_id, r.object_id}:
            by_end.setdefault((e, r.predicate), []).append(r)
        by_pair.setdefault(frozenset((r.subject_id, r.object_id)), []).append(r)
    extra = await states.load_extras(w, onto, [f for f in facts if f.status != REJECTED])
    stale: list[str] = []
    mark = time.perf_counter()
    for fact in facts:
        if time.perf_counter() - mark > YIELD_AFTER_S:
            await asyncio.sleep(0)  # a long check lets voice and other servers in
            mark = time.perf_counter()
        still: set[tuple[str, str | None]] = set()
        if fact.predicate not in onto.predicates:  # a term DMbot can't check any more:
            still = {(f["kind"], f["other_id"]) for f in by_fact[fact.id]}  # the DM's call
        elif fact.status != REJECTED:  # a rejected fact clashes with nothing
            term = onto.predicates[fact.predicate]
            others = {
                r.id: r for r in by_pair.get(frozenset((fact.subject_id, fact.object_id)), [])
            }
            if term.max_per_subject is not None:
                for end in (
                    (fact.subject_id, fact.object_id) if term.symmetric else (fact.subject_id,)
                ):
                    others.update((r.id, r) for r in by_end.get((end, term.key), []))
            if term.max_per_object is not None:
                others.update((r.id, r) for r in by_end.get((fact.object_id, term.key), []))
            others.pop(fact.id, None)
            problems = check_relation(
                onto,
                fact,
                types[fact.subject_id],
                types[fact.object_id],
                list(others.values()),
                object_unique=fact.object_id in extra.unique,
                nesting=extra.nesting,
                ended=extra.ended,
            )
            still = {(p.kind, p.other_id) for p in problems}
        seen: set[tuple[str, str | None]] = set()
        for f in by_fact[fact.id]:  # oldest first
            problem = (f["kind"], f["other_id"])
            if problem not in still or problem in seen:  # gone, or found twice
                stale.append(f["id"])
            seen.add(problem)
    rows = await w.update_rows(FLAGS, {flag_id: {"status": "resolved"} for flag_id in stale})
    return [_flag(r) for r in rows]


# ---- helpers (inside a write) ----------------------------------------------------------


async def _move_rule_links(w: Changes, to_character: bool, keep_id: str, gone_id: str) -> None:
    """A merged entry's links to the rules go with it, unless the kept entry already has
    that species or creature type, or the very same link (then they stay behind, unseen), or
    the kept entry is no character (#4241: only a character is linked to the rules, and a
    backup holding one on anything else would be refused)."""
    if not to_character:
        return
    mine = await w.select(RULE_LINKS, " AND entity_id = %s", [keep_id])
    has_one = {r["kind"] for r in mine if r["kind"] in (SPECIES, CREATURE_TYPE)}
    has_same = {(r["kind"], r["rules_source"], r["name"]) for r in mine}
    for link in await w.select(RULE_LINKS, " AND entity_id = %s", [gone_id]):
        if (
            link["kind"] in has_one
            or (link["kind"], link["rules_source"], link["name"]) in has_same
        ):
            continue
        await w.update(RULE_LINKS, link["id"], {"entity_id": keep_id})
        if link["kind"] in (SPECIES, CREATURE_TYPE):
            has_one.add(link["kind"])
        has_same.add((link["kind"], link["rules_source"], link["name"]))


async def _move_story_languages(w: Changes, to_character: bool, keep_id: str, gone_id: str) -> None:
    """A merged entry's languages from the story (#4229) go with it, unless the kept entry is not a
    character (only a character knows languages), has a sheet (the sheet is the source of truth) or
    already has a row for that language. Then the strongest word is kept: the DM's yes over the DM's
    no (#4362) over DMbot's read, whichever entry it was on. What isn't moved stays
    behind on the merged entry, unseen. The sheet moves later in a merge, so a kept entry may hold
    story rows and a sheet at once: "Who understands this?" then reads only the sheet. One read of
    both entries' rows, so a merge with none costs one statement."""
    rows = await w.select(STORY_LANGUAGES, " AND entity_id = ANY(%s)", [[keep_id, gone_id]])
    moving = [r for r in rows if r["entity_id"] == gone_id]
    if not moving or not to_character or await w.get(SHEETS, keep_id, lock=False) is not None:
        return
    mine = {r["name_key"]: r for r in rows if r["entity_id"] == keep_id}
    for row in moving:
        have = mine.get(row["name_key"])
        if have is None:
            await w.update(STORY_LANGUAGES, row["id"], {"entity_id": keep_id})
        elif row["given_by"] == DM and have["given_by"] != DM:
            # (the DM's word wins over DMbot's read, and over the DM's own no on the other entry)
            await w.update(STORY_LANGUAGES, have["id"], {"given_by": DM})
        elif row["given_by"] == LANGUAGE_NOT and have["given_by"] == "read":
            # (the DM said no on the merged entry: DMbot's read of it on the kept one goes, #4362)
            await w.update(STORY_LANGUAGES, have["id"], {"given_by": LANGUAGE_NOT})


async def _move_plan_links(w: Changes, keep_id: str, gone_id: str) -> None:
    """The DM's word that a merged entry is a book entry (#1715) goes with it. If the kept entry is
    already linked in that file, or already has an answer for that book entry, the merged entry's
    link is deleted instead (a Same beats a Not the same). Logged, so Undo of the merge restores
    it."""
    for link in await w.select(PLAN_SAME_AS, " AND entity_id = %s", [gone_id]):
        linked_docs = {
            r["document_id"]
            for r in await w.select(
                PLAN_SAME_AS, " AND entity_id = %s AND status = 'same'", [keep_id]
            )
        }
        have = await w.select(
            PLAN_SAME_AS, " AND entity_id = %s AND plan_id = %s", [keep_id, link["plan_id"]]
        )
        if link["status"] == "same" and link["document_id"] in linked_docs:
            await w.delete(PLAN_SAME_AS, link["id"])
        elif have:
            await w.delete(PLAN_SAME_AS, link["id"])
            if link["status"] == "same" and have[0]["status"] != "same":
                await w.update(PLAN_SAME_AS, have[0]["id"], {"status": "same"})
        else:
            await w.update(PLAN_SAME_AS, link["id"], {"entity_id": keep_id})


async def _on_person(w: Changes, alias: dict[str, Any]) -> bool:
    """Only a name waiting on a person can be answered as one."""
    owner = await w.get(ENTITIES, alias["entity_id"])
    return owner is not None and bool(owner["type"] == PERSON)


def _is_character(row: dict[str, Any]) -> bool:
    """A story character (any role), not a place, thing or person."""
    return bool(row["type"] == "character")


async def _check_player(w: Changes, played_by: int | None) -> None:
    """Who may play a character (#3690): a Discord user (a positive id), or a speaker of THIS
    campaign who has no Discord, the negative number the import gave them (#3305). The row is read
    here, in the write's own transaction and scope, so an id from another campaign or server is
    refused like any bad id. A player without Discord is never messaged or mentioned."""
    if played_by is None:
        return
    if 0 < played_by <= INT64_MAX:
        return
    if -INT64_MAX <= played_by < 0:
        cur = await w.conn.execute(
            "SELECT 1 FROM campaign_speakers WHERE guild_id = %s AND campaign_id = %s"
            " AND user_id = %s",
            (*w.ids, played_by),
        )
        if await cur.fetchone() is not None:
            return
    raise ValueError("Bad Discord user ID")


async def _ensure_person(w: Changes, user_id: int) -> str:
    # (Callers pass a transcript speaker or an existing `played_by`; the rule that a negative
    # number must be this campaign's own speaker is `_check_player`, in `add_entity` and
    # `confirm_entity` where a player is set.)
    """The campaign's entry for this Discord user, made if there is none. A person made
    here is named `Player 1234` (the last four digits of their ID) until a better name is known
    (#1188); the bot gives it the member's Discord name by a slow lookup (`member_names`, #4225),
    and takes that name off again if they stop."""
    found = await w.select(
        ENTITIES,
        " AND type = 'person' AND played_by = %s AND status IN ('proposed', 'confirmed')",
        [user_id],
    )
    if found:
        return str(found[0]["id"])
    name = _placeholder_name(user_id)
    row = await w.insert(
        ENTITIES,
        {
            "id": new_id(),
            "type": PERSON,
            "name": name,
            "description": "",
            "status": CONFIRMED,
            "merged_into": None,
            "source": w.source,
            "created_at": w.now,
            "played_by": user_id,
            "role": None,
            "needs_look": False,
            "unique_item": None,
        },
    )
    await w.insert(ALIASES, _new_alias(w, row["id"], name, "full", CONFIRMED, False, None))
    return str(row["id"])


def _placeholder_name(user_id: int) -> str:
    if user_id < 0:  # a player without Discord (#3690): never a made-up piece of a Discord id
        return f"Player {-user_id} (no Discord)"
    return f"Player {str(user_id)[-4:]}"


placeholder_name = _placeholder_name  # for a names download (#1559)


def left_name(user_id: int) -> str:
    """What a person who has left the server is called until they come back (#4225): worded so it
    can't be taken for a name, with the last four digits to tell two of them apart."""
    return f"Someone who left the server (\u2026{str(abs(user_id))[-4:]})"


async def _unname_person(w: Changes, person_id: str, user_id: int) -> int:
    """A person who stopped (#4225): an entry that stays still carries the Discord name DMbot gave
    it, which is theirs and goes with their consent, so it is the placeholder again, and what logged
    the rename is dropped (it holds the name, and an Undo must not bring it back). A name the DM
    chose is the campaign's own and stays. Returns 1 when a name was put back."""
    row = await w.get(ENTITIES, person_id)
    if (
        row is None
        or row["type"] != PERSON
        or row["name"]
        in (
            _placeholder_name(user_id),
            left_name(user_id),
        )
    ):
        return 0
    cur = await w.conn.execute(
        "SELECT 1 FROM memory_changes WHERE guild_id = %s AND campaign_id = %s"
        " AND table_name = 'memory_entities' AND row_id = %s AND source <> 'scan'"
        " AND op = 'update' AND (before ->> 'name') IS DISTINCT FROM (after ->> 'name') LIMIT 1",
        (*w.ids, person_id),
    )
    if await cur.fetchone() is not None:
        return 0  # the DM renamed it: their word
    placeholder = _placeholder_name(user_id)
    own = await w.select(
        ALIASES, " AND entity_id = %s AND key = %s", [person_id, lookup_key(row["name"])]
    )
    await w.update(ENTITIES, person_id, {"name": placeholder})
    if own:
        await w.update(
            ALIASES,
            own[0]["id"],
            {
                "text": placeholder,
                "key": lookup_key(placeholder),
                "sound_codes": list(sound_codes(placeholder)),
            },
        )
    for table_name, row_id in [("memory_entities", person_id)] + [
        ("memory_aliases", str(a["id"])) for a in own
    ]:  # (the log holds the name: gone, and with it the Undo of the rename)
        await w.conn.execute(
            "DELETE FROM memory_changes WHERE guild_id = %s AND campaign_id = %s"
            " AND table_name = %s AND row_id = %s AND source = 'scan' AND op = 'update'"
            " AND ((before ->> 'name') IS DISTINCT FROM (after ->> 'name')"
            "  OR (before ->> 'text') IS DISTINCT FROM (after ->> 'text'))",
            (*w.ids, table_name, row_id),
        )
    return 1


async def _unused_placeholder(w: Changes, person_id: str, user_id: int) -> bool:
    """A person entry that is only the `Player 1234` placeholder: still that name, no other
    names, nothing written on it (description, role), nothing logged for it by anyone but the
    scan, and nothing linking to it: the same list a delete is refused on (so the delete below
    can't fail halfway), plus the rows that would cascade without a log (a character sheet,
    heard counts), which keep it. An entry the DM touched stays."""
    row = await w.get(ENTITIES, person_id)
    # (The name is not compared: DMbot gives a placeholder the member's Discord name itself, #4225,
    # logged as the scan's own work; a name the DM wrote is logged as theirs, which the log check
    # below refuses, and any other name of the entry blocks it too.)
    if row is None or row["type"] != PERSON:
        return False
    if row["description"] or row["role"] is not None:
        return False  # the DM wrote on it (needs_look is DMbot's own mark, not the DM's)
    names = await w.select(ALIASES, " AND entity_id = %s", [person_id])
    if any(a["text"] != row["name"] for a in names):
        return False
    # Anything logged for it by someone other than DMbot's own scan: the DM touched it.
    cur = await w.conn.execute(
        "SELECT 1 FROM memory_changes WHERE guild_id = %s AND campaign_id = %s"
        " AND table_name = 'memory_entities' AND row_id = %s AND source <> 'scan' LIMIT 1",
        (*w.ids, person_id),
    )
    if await cur.fetchone() is not None:
        return False
    # Rows that would go with it without a log: kept, never silently deleted.
    for table_name in ("character_sheets", "memory_heard"):
        cur = await w.conn.execute(
            sql.SQL(
                "SELECT 1 FROM {} WHERE guild_id = %s AND campaign_id = %s"
                " AND entity_id = %s LIMIT 1"
            ).format(sql.Identifier(table_name)),
            (*w.ids, person_id),
        )
        if await cur.fetchone() is not None:
            return False
    for dep_table, column, is_list in DEPENDENTS["memory_entities"]:
        if (dep_table, column) == ("memory_aliases", "entity_id"):
            continue  # its own placeholder name, removed with it
        test = "%s = ANY({})" if is_list else "{} = %s"
        query = sql.SQL(
            "SELECT 1 FROM {} WHERE guild_id = %s AND campaign_id = %s AND " + test + " LIMIT 1"
        ).format(sql.Identifier(dep_table), sql.Identifier(column))
        cur = await w.conn.execute(query, (*w.ids, person_id))
        if await cur.fetchone() is not None:
            return False
    return True


async def _drop_person(w: Changes, person_id: str) -> None:
    """Remove a person entry and its placeholder name for good, also from the change log so
    an Undo can't bring it back."""
    alias_ids = [str(a["id"]) for a in await w.select(ALIASES, " AND entity_id = %s", [person_id])]
    if alias_ids:
        await w.conn.execute(
            "DELETE FROM memory_aliases WHERE guild_id = %s AND campaign_id = %s AND id = ANY(%s)",
            (*w.ids, alias_ids),
        )
    # Also moves the campaign's version on. (Any raw DELETE of something table_people shows
    # must bump memory_version too, or its cache would go stale.)
    await w.delete(ENTITIES, person_id)
    for table_name, ids in (("memory_aliases", alias_ids), ("memory_entities", [person_id])):
        if ids:
            await w.conn.execute(
                "DELETE FROM memory_changes WHERE guild_id = %s AND campaign_id = %s"
                " AND table_name = %s AND row_id = ANY(%s)",
                (*w.ids, table_name, ids),
            )


async def _sync_plays(w: Changes, character_id: str) -> None:
    """Make the `plays` link match the character's `played_by` (the mirror kept so the
    sheets, fights and the live session read it as before): exactly one confirmed link,
    from the person who plays it, or none when nobody does. Written in the caller's
    change, so one Undo takes it back with the rest."""
    row = await w.get(ENTITIES, character_id)
    edges = await w.select(
        RELATIONS, " AND predicate = %s AND object_id = %s", [PLAYS, character_id]
    )
    person: str | None = None
    if (
        row is not None
        and row["status"] in LIVE
        and row["role"] == PLAYER_CHARACTER
        and row["played_by"] is not None
    ):
        person = await _ensure_person(w, int(row["played_by"]))
    kept = False
    for edge in edges:
        if person is not None and edge["subject_id"] == person and not kept:
            kept = True
            if edge["status"] != CONFIRMED or edge["to_session_at"] is not None:
                await w.update(RELATIONS, edge["id"], {"status": CONFIRMED, "to_session_at": None})
        else:
            await w.delete(RELATIONS, edge["id"])
    if person is not None and not kept:
        link = Relation(
            new_id(), person, PLAYS, character_id, "", 1.0, CONFIRMED, w.source,
            (), None, None, None, None, False, w.now, PLAYS_VERSION,
        )  # fmt: skip
        await w.insert(RELATIONS, _relation_row(link))


# Why `add_names` would refuse one name, by a fixed label (#5056): the lore read checks each name
# with `name_refusal` first and leaves out only the one that fails, counted, where one refused
# name used to make the whole call raise and lose every name of the upload.
REFUSED_SPELLING, REFUSED_NAME, REFUSED_KIND, REFUSED_ROLE = "spelling", "name", "kind", "role"


def name_refusal(onto: Ontology, n: NewName) -> str:
    """ "" when `add_names` takes this name, else the fixed label of the rule it breaks: the same
    checks, in the same order, as `_add_names` makes for each name (its spellings cleaned, the
    name rule, its kind active in the campaign, its role, a player character still waiting).
    Pure: no database. A name `add_names` would only leave out (its key in use) passes here; one
    whose key is in use *and* has a bad other spelling is counted here as "spelling" though
    `add_names` would have skipped it quietly (nothing is stored either way). Not covered, as the
    lore read never sends them: the batch's own checks (source, status, `more`'s spellings)."""
    try:
        for t in (n.name, *n.others, *n.secrets):
            lookup_key(clean_text(t))
    except MemoryRuleError:
        return REFUSED_SPELLING
    try:
        check_named(n.type, n.name)
    except MemoryRuleError:
        return REFUSED_NAME
    try:
        kind, role = resolve_kind(n.type, n.role)
        onto.active_type(kind)
    except MemoryRuleError:
        return REFUSED_KIND
    try:
        _check_role(onto, kind, role, None)
    except MemoryRuleError:
        return REFUSED_ROLE
    if role == PLAYER_CHARACTER and n.status != PROPOSED:
        return REFUSED_ROLE
    return ""


def _check_role(onto: Ontology, type_key: str, role: str | None, played_by: int | None) -> None:
    """A role belongs to a character, one at a time; only a player character is played by
    someone (#1034)."""
    if role is not None:
        if role not in ROLES:
            raise MemoryRuleError("A character is a player character, an NPC or a god.")
        if not onto.is_a(type_key, "character"):
            raise MemoryRuleError("Only a character has a role.")
    if played_by is not None and role != PLAYER_CHARACTER and type_key != PERSON:
        raise MemoryRuleError("Only a player character is played by someone.")


class _Prepared:
    """Each typed name's clean spelling, lookup key and sound codes, worked out ahead
    (pure CPU work). A name that can't be used raises only where it's used, as before."""

    def __init__(self, raw: Sequence[str]) -> None:
        self._done: dict[str, tuple[str, str, tuple[str, ...]] | MemoryRuleError] = {}
        for t in raw:
            if t not in self._done:
                try:
                    text = clean_text(t)
                    self._done[t] = (text, lookup_key(text), tuple(sound_codes(text)))
                except MemoryRuleError as exc:
                    self._done[t] = exc

    def __getitem__(self, t: str) -> tuple[str, str, list[str]]:
        found = self._done[t]
        if isinstance(found, MemoryRuleError):
            raise found
        text, key, codes = found
        return text, key, list(codes)


def _new_alias(
    w: Changes,
    entity_id: str,
    text: str,
    kind: str,
    status: str,
    secret: bool,
    used_by: str | None,
    codes: list[str] | None = None,  # worked out already (_Prepared)
    source: str | None = None,  # an AI read's suggestion records BACKGROUND_SOURCE (#3034)
) -> dict[str, Any]:
    return {
        "id": new_id(),
        "entity_id": entity_id,
        "text": text,
        "key": lookup_key(text),
        "kind": kind,
        "used_by": used_by,
        "secret": secret,
        "status": status,
        "sound_codes": list(sound_codes(text)) if codes is None else codes,
        "source": source or w.source,
        "created_at": w.now,
    }


def _note_cleared(row: dict[str, Any]) -> dict[str, Any]:
    """A suggestion read from the DM's story carries a quote of it until the DM decides; any way
    out of "waiting" (confirm, reject, merge) takes it away, so the DM's text is not kept
    (#2167)."""
    waiting = row.get("source") == BACKGROUND_SOURCE and row.get("status") == PROPOSED
    return {"description": ""} if waiting else {}  # (a decided entry's later note is the DM's)


# (the quote blanked with its mark, #5333: no words have no source, as the row itself now holds,
# so an Undo across the blanking finds the row as the log says)
_BLANK_NOTE: LiteralString = (
    "jsonb_build_object('description', ''::text, 'description_from', NULL,"
    " 'description_upload_kind', NULL, 'description_speakers', NULL)"
)


async def _forget_quotes(w: Changes, entity_ids: Sequence[str]) -> None:
    """Blank the quote in the change log too (`before` and `after` of those entries), so an
    entry decided on keeps nothing of the DM's text there either. An Undo of the decision then
    brings the suggestion back without its quote. Called after the update that cleared it."""
    if not entity_ids:
        return
    await w.conn.execute(
        "UPDATE memory_changes SET"
        " before = CASE WHEN before ->> 'source' = %s AND before ->> 'status' = 'proposed'"
        f" THEN before || {_BLANK_NOTE} ELSE before END,"
        " after = CASE WHEN after ->> 'source' = %s AND after ->> 'status' = 'proposed'"
        f" THEN after || {_BLANK_NOTE} ELSE after END"
        " WHERE guild_id = %s AND campaign_id = %s AND table_name = 'memory_entities'"
        " AND row_id = ANY(%s)",
        (BACKGROUND_SOURCE, BACKGROUND_SOURCE, *w.ids, list(entity_ids)),
    )


def _upgrade(
    old: dict[str, Any], status: str, secret: bool, source: str, said_by: str | None = None
) -> dict[str, Any]:
    """What saying something already known again changes: a stronger status (only the
    DM confirms or un-rejects) and secret=True. Never weakens anything."""
    changes: dict[str, Any] = {}
    # A guess connection's secret flag only keeps it from the players; it is not a secret the DM
    # keeps, so one restated or merged into a known fact (`said_by`: whose connection it was, when
    # that is not `source`) never hides that fact. Any other proposal escalates as before.
    guess = status == PROPOSED and "predicate" in old and (said_by or source) == "extractor"
    if secret and not old["secret"] and not guess:
        changes["secret"] = True
        if "said_as" in old:  # a name (relations are upgraded here too)
            changes["said_as"] = None  # a secret name is never sent to the narrator (#1419)
    if old["status"] == REJECTED:
        if source == DM and status != REJECTED:
            changes["status"] = status
    elif _stronger(old["status"], status) != old["status"]:
        changes["status"] = status
        if (
            source == DM
            and old.get("source") == "extractor"
            and "predicate" in old
            and old["status"] == PROPOSED
            and old["secret"]
            and not secret
        ):
            # A theory waits as a secret proposal (#2412); the DM keeping it says what they
            # say, so their "not secret" is not lost to the flag the proposal was made with.
            changes["secret"] = False
    return changes


def _is_a_reveal(rows: list[dict[str, Any]]) -> bool:
    """One connection changed in place, and only in who may see it (secret or unrevealed): the
    DM showing a held-back connection to the players."""
    if len(rows) != 1 or rows[0]["op"] != "update":
        return False
    before, after = rows[0]["before"] or {}, rows[0]["after"] or {}
    changed_keys = {k for k in {*before, *after} if before.get(k) != after.get(k)}
    # (a reveal of DMbot's assumed place also clears its mark: still the DM's reveal, #4173)
    return bool(changed_keys) and changed_keys <= {"secret", "unrevealed", "assumed"}


def _is_a_length_change(rows: list[dict[str, Any]]) -> bool:
    """One route changed in place, and only in its stated length (#4255): the DM's 🛣️ Length or ✅
    Length is right, which the card's Undo takes back."""
    if len(rows) != 1 or rows[0]["op"] != "update":
        return False
    before, after = rows[0]["before"] or {}, rows[0]["after"] or {}
    changed_keys = {k for k in {*before, *after} if before.get(k) != after.get(k)}
    return bool(changed_keys) and all(k.startswith("length_") for k in changed_keys)


_WHEN_KEYS = (
    "when_",
    "from_game_time",
    "detail",
    "to_session_at",
    "end_reason",
)  # (Change when also writes the known day, #5429)


def _visit_when_change(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The visit the DM's 📅 Change when (#5407) changed, when `rows` are exactly that: updates
    only, and only to the `when_*` columns of the visit and to the words and end of the mover's
    other visits that the replay then put right. None otherwise. The card's Undo takes it all back
    (`undo_connection`), the replay with it."""
    if not rows or any(r["op"] != "update" for r in rows):
        return None
    visit = None
    for r in rows:
        before, after = r["before"] or {}, r["after"] or {}
        keys = {k for k in {*before, *after} if before.get(k) != after.get(k)}
        if not keys or not all(k.startswith(_WHEN_KEYS) for k in keys):
            return None
        if visit is None and any(k.startswith("when_") for k in keys):
            visit = r
    return visit


async def _let_go_of_anchored(w: Changes, anchor_id: str) -> None:
    """The people who hang off an entry that was rejected (#2790). One whose only connections are
    to that entry is rejected with it: nothing else says they exist. One with other connections is
    kept, with no anchor, and its label built from its word alone ("unnamed - a sister"). All
    in the rejection's own change, so one Undo brings every one of them back."""
    hanging = await w.select(
        ENTITIES, " AND unnamed_anchor = %s AND status IN ('proposed', 'confirmed')", [anchor_id]
    )
    if not hanging:
        return
    ids = [str(r["id"]) for r in hanging]
    others: set[str] = set()
    for rel in await w.select(
        RELATIONS,
        " AND status IN ('proposed', 'confirmed')"
        " AND (subject_id = ANY(%s) OR object_id = ANY(%s))",
        [ids, ids],
    ):
        for mine, other in (
            (rel["subject_id"], rel["object_id"]),
            (rel["object_id"], rel["subject_id"]),
        ):
            if mine in ids and other != anchor_id:
                others.add(str(mine))
    # (kept unique in the campaign, #3743: two "Ken's sister"s become "unnamed - sister" here)
    labels = await _unique_labels(w, [(r, None) for r in hanging if str(r["id"]) in others])
    await w.update_rows(
        ENTITIES,
        {
            str(r["id"]): (
                {"unnamed_anchor": None, **labels[str(r["id"])]}
                if str(r["id"]) in others
                else {"status": REJECTED}
            )
            for r in hanging
        },
    )


async def _dm_feeling_in(w: Changes, viewer_id: str, subject_id: str, word: str) -> None:
    """The DM's Reputation for how `viewer_id` feels about `subject_id`, from the feeling they
    picked on the `knows` line (#3642), in the caller's write: the step the word stands for, saved
    as the DM's dated impression (the one before it closed, so the history stays), or, for
    "neutral", the DM's standing for the pair closed (a standing worked out from the story stays,
    as it does when the DM sets none). Nothing for ends that hold no standing (a
    place judged, a person at the table): the line's own word is all there is."""
    a, b = await _entity_row(w, viewer_id), await _entity_row(w, subject_id)
    if (
        a["type"] not in STANDING_VIEWERS
        or b["type"] not in STANDING_SUBJECTS
        or "person" in (a["type"], b["type"])
    ):
        return
    # (a picked "neutral" is stored as no word at all, `link_words.predicate_for`)
    picked = reputation_words.word_of(word) if word else reputation_words.NEUTRAL
    if picked is None:
        return  # (not one of the nine: nothing to say about their standing)
    old = await w.select(
        IMPRESSIONS, " AND viewer_id = %s AND subject_id = %s AND closed_at IS NULL",
        [viewer_id, subject_id],
    )  # fmt: skip
    score = reputation_words.score_of(picked)
    if score is None:  # (neutral: no opinion; only the DM's own standing is closed)
        for row in old:
            if row["source"] == DM:
                await w.update(IMPRESSIONS, row["id"], {"closed_at": w.now})
        return
    if any(r["score"] == score and r["weight"] == standing.DM_WEIGHT for r in old):
        return  # (already so)
    for row in old:
        await w.update(IMPRESSIONS, row["id"], {"closed_at": w.now})
    await w.insert(
        IMPRESSIONS,
        {
            "id": new_id(), "viewer_id": viewer_id, "subject_id": subject_id, "score": score,
            "weight": standing.DM_WEIGHT, "source": DM, "from_session_at": None,
            "created_at": w.now, "closed_at": None,
        },
    )  # fmt: skip


async def _unique_labels(
    w: Changes, items: Sequence[tuple[dict[str, Any], str | None]]
) -> dict[str, dict[str, Any]]:
    """New stored names for people the story never named whose label is changing (#3743): each
    `(row, its anchor's name after the change)` gets `name` and `unnamed_what` unique among the
    campaign's live unnamed names, as a person is when made (`_add_unnamed_in`). A row keeps its
    own words, an earlier "(first seen …)" included, whenever they are free, so a name never
    churns and its tag keeps the session's date it was given; only when they are taken does it get
    the next thing that tells it apart. A rejected or merged row takes no name from anyone: it
    keeps its plain copy. Each new name is taken before the next is chosen, so two people
    relabelled in one change never share one. In the caller's write, under the campaign's lock."""
    if not items:
        return {}
    moving = {str(r["id"]) for r, _ in items}
    live = await w.select(ENTITIES, " AND unnamed AND status IN ('proposed', 'confirmed')")
    taken = {name_key(str(r["name"])) for r in live if str(r["id"]) not in moving}
    out: dict[str, dict[str, Any]] = {}
    for r, anchor_name in sorted(
        items, key=lambda item: (int(item[0]["created_at"]), item[0]["id"])
    ):
        own = str(r["unnamed_what"] or "")
        if r["status"] not in (PROPOSED, CONFIRMED):
            out[str(r["id"])] = {"name": unnamed_mod.stored(own, anchor_name), "unnamed_what": own}
            continue
        word = own
        if name_key(unnamed_mod.stored(word, anchor_name)) in taken:
            word = unnamed_mod.unique_what(
                unnamed_mod.without_tag(own), anchor_name, taken, int(r["created_at"])
            )
        name = unnamed_mod.stored(word, anchor_name)
        taken.add(name_key(name))
        out[str(r["id"])] = {"name": name, "unnamed_what": word}
    return out


async def _relabel_unnamed(w: Changes, anchor_name: str, rows: Sequence[dict[str, Any]]) -> None:
    """The stored label of people who hang off an entry whose name just changed or that others
    were merged into (#2790), in the same change: lists that show the stored name stay right, and
    one Undo takes it back. (The label shown is always built from the parts; this is the copy.)
    Kept unique in the campaign (#3743): a renamed anchor can make two people read the same."""
    by_id = {str(r["id"]): r for r in rows if r["unnamed"]}
    labels = await _unique_labels(w, [(r, anchor_name) for r in by_id.values()])
    changed = {
        i: new
        for i, new in labels.items()
        if (by_id[i]["name"], by_id[i]["unnamed_what"]) != (new["name"], new["unnamed_what"])
    }
    if changed:
        await w.update_rows(ENTITIES, changed)


async def live_between(w: Changes, a: str, b: str) -> dict[str, bool]:
    """The live, confirmed connections between these two entries, either way round, each with
    whether the story holds it back (#2404). For #3975: a session claim the reader could only file
    under the catch-all, beside a held-back one, may be that same connection in other words, so it
    is written held back too; a second, shown row would show it whatever its ends. DMbot never
    guesses which held-back one it means (a "brother" claim is not the "father" row); the DM shows
    it when the players should see it."""
    rows = await w.select(
        RELATIONS,
        " AND status = %s AND to_session_at IS NULL"
        " AND ((subject_id = %s AND object_id = %s) OR (subject_id = %s AND object_id = %s))",
        [CONFIRMED, a, b, b, a],
    )
    return {str(r["id"]): bool(r["unrevealed"]) for r in rows}


async def split_scene(
    w: Changes,
    session_started_at: int | None,
    lines: Sequence[str],
    speaker_ids: Sequence[int] = (),
) -> tuple[str, ...] | None:
    """Who was in the scene of these lines, when the game clock had the party split (#2996 rule 1,
    slice 2a): None when the party was together at every cited line (the whole party was there);
    otherwise the player characters of the one group the lines' speakers were in, the same group
    at every line (`timebot.stamp.group_of_speakers`, and `group_at` for its members); an empty
    tuple when that can't be told (two groups, nobody placed, only the DM spoke, a line together
    and another split). DMbot never guesses whose scene it was.

    `lines` are the claim's line numbers, 1-based as `extractor.readable` numbers the session's
    lines (by `started_ms`, then id). A moment is split when the clock's newest log row at or before
    it belongs to a group (the rule of `timebot.stamp`). When no cited line is found (a person's
    lines were taken back since), it fails closed: split, group unknown, when the clock was split
    at the session's start or at any time during it. An imported session's lines carry the dates
    the DM chose; the clock is read at those dates all the same (Supervisor, #4034: a wrong hold
    costs one 👁️ press, a wrong show leaks). No clock: together."""
    if session_started_at is None:
        return None
    if not await _ever_split(w):
        return None  # (the party was never split: the common case, one read)
    rows = await _cited_lines(w, session_started_at, lines)
    if not rows:
        return () if await _split_during_session(w, session_started_at) else None
    return await _scene_at(w, sorted({int(r["at"]) for r in rows}), speaker_ids)


async def _cited_lines(
    w: Scope, session_started_at: int, lines: Sequence[str]
) -> list[dict[str, Any]]:
    """The claim's cited lines that are still there, in the order said: each one's moment (`at`,
    Unix seconds) and speaker (`user_id`). `lines` are 1-based, as `extractor.readable` numbers the
    session's lines (by `started_ms`, then id); one rule for `split_scene` and `learned_at`."""
    numbers = sorted({int(n) for n in lines if str(n).isascii() and str(n).isdecimal()})
    if not numbers:
        return []
    cur = await w.conn.execute(
        "SELECT x.started_ms / 1000 AS at, x.user_id FROM ("
        "  SELECT l.started_ms, l.user_id,"
        "   row_number() OVER (ORDER BY l.started_ms, l.id) AS n"
        "  FROM transcript_lines l JOIN transcript_sessions s"
        "   ON s.id = l.session_id AND s.guild_id = l.guild_id"
        "  WHERE s.guild_id = %s AND s.campaign_id = %s AND s.started_at = %s) x"
        " WHERE x.n = ANY(%s) ORDER BY x.n",
        (w.guild_id, w.campaign_id, session_started_at, numbers),
    )
    return list(await cur.fetchall())


async def _imported(w: Scope, session_started_at: int) -> bool:
    """Whether this campaign's session that began then was imported (`session_imports`)."""
    cur = await w.conn.execute(
        "SELECT 1 FROM session_imports i JOIN transcript_sessions s"
        " ON s.id = i.session_id AND s.guild_id = i.guild_id"
        " WHERE s.guild_id = %s AND s.campaign_id = %s AND s.started_at = %s LIMIT 1",
        (w.guild_id, w.campaign_id, session_started_at),
    )
    return await cur.fetchone() is not None


async def learned_at(w: Scope, session_started_at: int | None, lines: Sequence[str]) -> int | None:
    """The game minute the table learned a claim (#5362, fact_times.md 2.1): the clock at its first
    cited line that is still there (`_cited_lines`). When the party was split, the clock of the
    group that line's own speaker was in (`group_of_speakers`): never another line's speaker, whose
    group may not have heard it. None when that can't be told (the DM spoke it, nobody placed), and
    for no session, no line, or no clock row at or before the line: "not known", never a guess (rule
    1). An imported session is always not known: its lines carry the dates the DM chose, and a live
    clock that happened to run then would order and bound its facts on a coincidence (the Expert,
    on #5362; unlike `split_scene`, which reads the clock there on purpose, #4034)."""
    if session_started_at is None or await _imported(w, session_started_at):
        return None
    rows = await _cited_lines(w, session_started_at, lines)
    if not rows:
        return None
    at, speaker = int(rows[0]["at"]), rows[0]["user_id"]
    group = (
        await group_of_speakers(w.conn, w.guild_id, w.campaign_id, [int(speaker)], at)
        if speaker is not None
        else None
    )
    return await game_time_at(w.conn, w.guild_id, w.campaign_id, at, group)


async def split_scene_at_ms(
    w: Changes,
    session_started_at: int | None,
    line_ms: Sequence[int],
    speaker_ids: Sequence[int] = (),
) -> tuple[str, ...] | None:
    """Where the party was when it met a being (`memory_met.line_ms`, #4086), by #4037's rule for
    a new name: None (shown) when any of its lines was said while the party was together (the
    whole party met them then); the one group's player characters when every line was in that
    group's scene; an empty tuple (hidden, nobody knows) when it can't be told. `line_ms` are the
    lines' starts in Unix ms, as `transcript_lines.started_ms`. No line kept: fails closed, hidden
    when the clock was split during the session, or at all when the session's start is unknown."""
    if not await _ever_split(w):
        return None  # (the party was never split: the common case, one read)
    moments = sorted({int(ms) // 1000 for ms in line_ms})
    if not moments:
        if session_started_at is None:
            return ()  # (no line and no session start: can't tell, so nobody knows)
        return () if await _split_during_session(w, session_started_at) else None
    for at in moments:
        if not await _split_at(w, at):
            return None  # (met once while together: the whole party met them)
    return await _scene_at(w, moments, speaker_ids)


async def _ever_split(w: Changes) -> bool:
    """Whether the campaign's clock was ever split (one read; the common answer is no)."""
    cur = await w.conn.execute(
        "SELECT 1 FROM game_clock_log WHERE guild_id = %s AND campaign_id = %s"
        " AND position IS NOT NULL LIMIT 1",
        (w.guild_id, w.campaign_id),
    )
    return await cur.fetchone() is not None


async def _scene_at(
    w: Changes, moments: Sequence[int], speaker_ids: Sequence[int]
) -> tuple[str, ...] | None:
    """`split_scene`'s answer for these moments (Unix seconds), the clock read at each."""
    split = [await _split_at(w, at) for at in moments]
    if not any(split):
        return None
    if not all(split):
        return ()  # (part together, part split: not one scene)
    groups = {
        await group_of_speakers(w.conn, w.guild_id, w.campaign_id, speaker_ids, at)
        for at in moments
    }
    if len(groups) != 1 or None in groups:
        return ()
    (group,) = groups
    pcs = [
        str(row["id"])
        for row in await w.select(
            ENTITIES,
            " AND type = 'character' AND role = %s AND status = %s AND merged_into IS NULL",
            [PLAYER_CHARACTER, CONFIRMED],
        )
    ]
    members: set[str] | None = None
    for at in moments:
        here = {
            pc for pc in pcs if await group_at(w.conn, w.guild_id, w.campaign_id, pc, at) == group
        }
        members = here if members is None else members & here
    # (an empty answer, nobody of that group there at every line, reads as "can't be told": safe)
    return tuple(sorted(members or ()))


async def _split_at(w: Changes, at: int) -> bool:
    cur = await w.conn.execute(
        "SELECT position FROM game_clock_log WHERE guild_id = %s AND campaign_id = %s"
        " AND at <= %s ORDER BY at DESC, seq DESC LIMIT 1",
        (w.guild_id, w.campaign_id, at),
    )
    row = await cur.fetchone()
    return row is not None and row["position"] is not None


async def _split_during_session(w: Changes, started_at: int) -> bool:
    """Split at the session's start, or a group's clock row during it (to its end, or now)."""
    if await _split_at(w, started_at):
        return True
    cur = await w.conn.execute(
        "SELECT 1 FROM game_clock_log g WHERE g.guild_id = %s AND g.campaign_id = %s"
        " AND g.position IS NOT NULL AND g.at >= %s AND g.at <= COALESCE(("
        "  SELECT s.ended_at FROM transcript_sessions s WHERE s.guild_id = %s"
        "  AND s.campaign_id = %s AND s.started_at = %s), %s) LIMIT 1",
        (w.guild_id, w.campaign_id, started_at, w.guild_id, w.campaign_id, started_at, w.now),
    )
    return await cur.fetchone() is not None


# Who makes an entry from a session's words: the story reader and the after-session name scan.
_SESSION_SOURCES = ("extractor", "scan")


async def record_name_session(w: Changes, entity_id: str, session_started_at: int) -> None:
    """Which session the story reader made this waiting name in (#4043), for `name_scene`. A time
    and an id only; written in the same write as the name, so it is never left without one."""
    await w.conn.execute(
        "INSERT INTO memory_name_sessions (guild_id, campaign_id, entity_id, session_started_at)"
        " VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
        (w.guild_id, w.campaign_id, entity_id, session_started_at),
    )


async def name_scene(w: Changes, row: dict[str, Any]) -> tuple[str, ...] | None:
    """Who heard a session's new name, when the game clock had the party split (#4037, the
    names half of #2996 slice 2a; Supervisor's ruling on the issue). Read before the entry is
    confirmed for the first time, for a name a session made (`_SESSION_SOURCES`). None: unchanged,
    the party heard it (said at least once while together, no split clock, a name not from a
    session). Otherwise the name is hidden from the players, and the answer is who knows it: the
    player characters of the one group every line was said in, or nobody (an empty tuple) when
    that can't be told (lines in two groups, a line whose group can't be told, or no line found
    while the session was split). DMbot never guesses.

    A name has no line record (`memory_mentions` is never written, #1740), so its lines are found
    as the name scan finds them: the lines of the session it was first heard in (`memory_heard`)
    where its name or one of its confirmed other names is written, as whole words. A player
    character is never hidden."""
    if (
        row.get("status") == CONFIRMED
        or row.get("source") not in _SESSION_SOURCES
        or row.get("role") == PLAYER_CHARACTER
    ):
        return None
    if not await _ever_split(w):
        return None  # (the party was never split: the common case, one read)
    # The session it came from: the one the story reader recorded when it made the name (#4043),
    # else, for a name made before that record existed, the newest session that began at or before
    # the entry was made (the reader runs after a session; an import dated before a live session
    # is what the record fixes). The names-heard count is no help: it is kept only for names known
    # before the session ended.
    cur = await w.conn.execute(
        "SELECT session_started_at AS at FROM memory_name_sessions"
        " WHERE guild_id = %s AND campaign_id = %s AND entity_id = %s",
        (w.guild_id, w.campaign_id, row["id"]),
    )
    first = await cur.fetchone()
    if first is None:
        cur = await w.conn.execute(
            "SELECT max(started_at) AS at FROM transcript_sessions"
            " WHERE guild_id = %s AND campaign_id = %s AND started_at <= %s",
            (w.guild_id, w.campaign_id, int(row["created_at"])),
        )
        first = await cur.fetchone()
    if first is None or first["at"] is None:
        return None  # (made outside any session: no scene to place it in)
    session_at = int(first["at"])
    if not await _split_during_session(w, session_at):
        return None  # (that session was together throughout: one read, the common case)
    # Its spellings, folded as names are (case, accents, apostrophes and hyphens aside): the main
    # name and its confirmed, open other names. A secret spelling never counts: it would make the
    # entry public by a name the players may only have heard in the split.
    spellings = {spelling_key(str(row["name"]))} | {
        spelling_key(str(a["text"]))
        for a in await w.select(
            ALIASES,
            " AND entity_id = %s AND status = %s AND NOT secret",
            [row["id"], CONFIRMED],
        )
    }
    spellings.discard("")
    cur = await w.conn.execute(
        "SELECT l.started_ms / 1000 AS at, l.user_id, l.text, l.heard"
        " FROM transcript_lines l JOIN transcript_sessions s"
        "  ON s.id = l.session_id AND s.guild_id = l.guild_id"
        " WHERE s.guild_id = %s AND s.campaign_id = %s AND s.started_at = %s"
        " AND l.sidebar IS NULL",  # (the DM's private questions to DMbot were said to nobody)
        (w.guild_id, w.campaign_id, session_at),
    )

    def names_it(words: str) -> bool:
        padded = f" {spelling_key(words)} "  # ("Grimsby's" is Grimsby too)
        return any(f" {spelling} " in padded for spelling in spellings)

    said = [
        (int(r["at"]), int(r["user_id"]))
        for r in await cur.fetchall()
        if names_it(str(r["text"] or "")) or names_it(str(r["heard"] or ""))
    ]
    if not said:
        # (no line: can't tell, so nobody knows it, but only if the session was ever split)
        return () if await _split_during_session(w, session_at) else None
    groups: set[int | None] = set()
    for at, user_id in said:
        if not await _split_at(w, at):
            return None  # (said once while together: the whole party heard it)
        groups.add(await group_of_speakers(w.conn, w.guild_id, w.campaign_id, [user_id], at))
    if len(groups) != 1 or None in groups:
        return ()  # (two groups, or a line whose group can't be told)
    (group,) = groups
    members: set[str] | None = None
    pcs = [
        str(r["id"])
        for r in await w.select(
            ENTITIES,
            " AND type = 'character' AND role = %s AND status = %s AND merged_into IS NULL",
            [PLAYER_CHARACTER, CONFIRMED],
        )
    ]
    for at in sorted({at for at, _ in said}):
        here = {
            pc for pc in pcs if await group_at(w.conn, w.guild_id, w.campaign_id, pc, at) == group
        }
        members = here if members is None else members & here
    return tuple(sorted(members or ()))


async def learn_names_in_scene(w: Changes, entity_id: str, characters: Sequence[str]) -> int:
    """Each character who heard a split scene's new name learns that it exists (#4037), in the
    confirm's own change. A refused one (gone meanwhile) is skipped. How many now know it."""
    learned = 0
    for character_id in characters:
        try:
            learned += int(await knowers.learn(w, "entry", entity_id, character_id))
        except MemoryRuleError:
            continue
    return learned


async def learnable_in_scene(w: Changes, relation_id: str) -> bool:
    """Whether the group that was in a split scene may learn this connection (#2996 slice 2a):
    the same checks as the together rule's `reveal_stated_in`, the held-back flag aside. Confirmed,
    live and not secret, with both ends already shown to the players: learning a connection makes
    its names known, so a secret or a hidden name is never given away by it (the reviewer)."""
    row = await w.get(RELATIONS, relation_id)
    if (
        row is None
        or row["secret"]
        or row["status"] != CONFIRMED
        or row["to_session_at"] is not None
    ):
        return False
    ends = await w.select(
        ENTITIES,
        " AND id = ANY(%s) AND NOT hidden_from_players AND NOT audience_limited AND NOT unnamed",
        [[row["subject_id"], row["object_id"]]],
    )
    return len(ends) == 2


async def reveal_stated_in(w: Changes, relation_id: str) -> bool:
    """A held-back connection the table has now stated is shown to the players (#3963 c, the
    owner's rule: what is said at the table is known to the party). Called when a session's claim
    that the session reader extracted becomes this connection: the stricter of the two rules
    Supervisor weighed, never two names said close together. Only a confirmed, live connection
    that is not secret, and only when both its ends are shown already (the DM's own 👁️ Reveal has
    the same check), in the caller's change, so one Undo takes both back. Returns whether it was
    shown."""
    row = await w.get(RELATIONS, relation_id)
    if (
        row is None
        or not row["unrevealed"]
        or row.get("assumed")  # (only the DM confirms DMbot's assumption: Supervisor, #4173)
        or row["secret"]
        or row["status"] != CONFIRMED
        or row["to_session_at"] is not None
    ):
        return False
    ends = await w.select(
        ENTITIES,
        " AND id = ANY(%s) AND NOT hidden_from_players AND NOT audience_limited AND NOT unnamed",
        [[row["subject_id"], row["object_id"]]],
    )
    if len(ends) < 2:
        return False
    await w.update(RELATIONS, relation_id, {"unrevealed": False})
    return True


def _companion_problem(subject: dict[str, Any], target: dict[str, Any], source: str) -> str | None:
    """Why this companion link is not allowed, or None (#3176, Supervisor's ruling). The companion
    is a character who is not a player character (a player character is who it travels *with*);
    it travels with a player character or with the party entry and nothing else. The party is a
    point of view, so a document (the lore and backstory readers, or anything but the DM and the
    session reader) can never point at it: it can only name the player character. The party is
    the entry with the `party` flag, the one marker (#3954)."""
    if subject["type"] != "character" or subject["role"] == PLAYER_CHARACTER:
        return COMPANION_NOT_NPC
    if target["type"] == "character" and target["role"] == PLAYER_CHARACTER:
        return None
    if target["type"] == "faction" and target["party"]:
        if source in (DM, "extractor"):
            return None
        return COMPANION_PARTY_SOURCE
    return COMPANION_TARGET


def companion_refusal(message: str) -> str | None:
    """A companion refusal, which the card shows with what to press, or None for any other
    refusal (#5164: "couldn't keep that one" alone left the DM guessing; the ux-critic kept it to
    the rule's one sentence, since the card above already says what "travels with" means)."""
    return (
        message
        if message in (COMPANION_NOT_NPC, COMPANION_PARTY_SOURCE, COMPANION_TARGET)
        else None
    )


# The three companion refusals as short codes (#5165 part 3): the website's queue records the code
# in the answer row and the answer read turns it back into the store's own sentence, so the page
# never shows a raw exception and never has its own copy of the words.
COMPANION_CODES = {
    "not_npc": COMPANION_NOT_NPC,
    "party_source": COMPANION_PARTY_SOURCE,
    "target": COMPANION_TARGET,
}


def companion_code(message: str) -> str | None:
    """Which companion refusal this is (`not_npc`, `party_source` or `target`), or None for any
    other refusal."""
    return next((code for code, words in COMPANION_CODES.items() if words == message), None)


def companion_end(entity: Entity) -> dict[str, Any]:
    """An entry as the companion check reads it (#5164)."""
    return {"type": entity.type, "role": entity.role, "party": entity.party}


def companion_order(
    first: Mapping[str, Any], second: Mapping[str, Any], source: str
) -> bool | None:
    """Which way round a companion link (`travels_with`) between these two may be kept, the one
    check every path that offers one runs before asking the DM (#5164), so nothing the store would
    refuse is ever asked: False as given, True turned round (the player character was named first),
    None neither way (two player characters are both in the party: no companion link at all).
    Each end is a row's `type`, `role` and `party`; `source` is who would write it."""
    if _companion_problem(dict(first), dict(second), source) is None:
        return False
    if _companion_problem(dict(second), dict(first), source) is None:
        return True
    return None


async def _check_travels_with(w: Changes, source: str, subject_id: str, object_id: str) -> None:
    problem = _companion_problem(
        await _entity_row(w, subject_id), await _entity_row(w, object_id), source
    )
    if problem is not None:
        raise MemoryRuleError(problem)


async def _recheck_companions(w: Changes, entity_ids: Collection[str]) -> None:
    """After a merge or a change of kind: no live companion link may be left with an end that
    would not be allowed today (a player character turned into an NPC, the party merged into an
    ordinary group). The change is refused, nothing is written, and the DM ends the link first."""
    ids = sorted(set(entity_ids))
    for r in await w.select(
        RELATIONS,
        " AND predicate = %s AND status <> %s AND to_session_at IS NULL"
        " AND (subject_id = ANY(%s) OR object_id = ANY(%s))",
        [TRAVELS_WITH, REJECTED, ids, ids],
    ):
        problem = _companion_problem(
            await _entity_row(w, str(r["subject_id"])),
            await _entity_row(w, str(r["object_id"])),
            str(r["source"]),
        )
        if problem is not None:
            raise MemoryRuleError(f"A companion still travels with that. {problem}")


async def _leave_in(w: Changes, entity_id: str, ended: str) -> party_record.Span:
    """The card's "Left the party" inside an open write: the stretch closes (the only call that
    closes one, §11), and a goodbye or death question still waiting is answered by it."""
    try:
        span = await party_record.close_span(w, entity_id, ended)
    except party_record.PartyError as exc:
        raise MemoryRuleError(str(exc)) from exc
    await _answer_staying(w, entity_id, join_questions_mod.LEFT)
    return span


async def _answer_staying(w: Changes, entity_id: str, status: str) -> None:
    """A goodbye or death question still waiting for this character is answered by this change
    (the card's "Left the party" answers it too, #4537 slice 6a): its Undo asks again."""
    await w.conn.execute(
        "UPDATE memory_join_questions SET status = %s, answered_at = %s, answered_batch = %s"
        " WHERE guild_id = %s AND campaign_id = %s AND entity_id = %s AND status = 'waiting'"
        " AND kind IN ('leave', 'died')",
        (status, w.now, w.batch, *w.ids, entity_id),
    )


async def _entity_row(w: Scope, entity_id: str, *, allow_rejected: bool = False) -> dict[str, Any]:
    row = await w.get(ENTITIES, entity_id)
    allowed = (*LIVE, REJECTED) if allow_rejected else LIVE
    if row is None or row["status"] not in allowed:
        raise MemoryRuleError(NOT_FOUND)
    return row


async def _threads(scope: Scope, stalled_after: int) -> list[threads_mod.ThreadInfo]:
    """The read model of every confirmed thread, from a handful of reads (not one per thread)."""
    onto = await _load_ontology(scope)
    kinds = sorted(k for k in onto.types if onto.is_a(k, "thread"))
    rows = await scope.select(ENTITIES, " AND type = ANY(%s) AND status = 'confirmed'", [kinds])
    if not rows:
        return []
    ids = [r["id"] for r in rows]
    by_id: dict[str, list[State]] = {i: [] for i in ids}
    for r in await scope.select(
        STATES,
        " AND entity_id = ANY(%s)"
        " ORDER BY created_at, COALESCE(closed_at, 9223372036854775807), id",
        [ids],
    ):
        by_id[r["entity_id"]].append(states.state_of(r))
    facts = await scope.select(
        RELATIONS,
        " AND ((object_id = ANY(%s) AND predicate = ANY(%s))"
        "   OR (predicate = 'led_to' AND (object_id = ANY(%s) OR subject_id = ANY(%s))))"
        " AND status = 'confirmed' AND to_session_at IS NULL ORDER BY created_at, id",
        [ids, ["in_thread", "advances", "resolves", "promised_by", "promised_to"], ids, ids],
    )
    others = {
        r["id"]: _entity(r)
        for r in await scope.select(
            ENTITIES,
            " AND id = ANY(%s) AND status = 'confirmed'",
            [sorted({f["subject_id"] for f in facts} | {f["object_id"] for f in facts})],
        )
    }
    # When each was last touched and how many known sessions started since: one SQL function
    # (0575) that the website's Threads panel calls too, so the two can't disagree (#3696, ruling
    # (a)); the rule itself stays `threads.is_stalled`.
    cur = await scope.conn.execute(
        "SELECT entity_id, touched_at, quiet FROM dmbot_thread_quiet(%s, %s, %s)",
        (*scope.ids, ids),
    )
    counted = {
        str(q["entity_id"]): (int(q["touched_at"]), int(q["quiet"])) for q in await cur.fetchall()
    }
    out: list[threads_mod.ThreadInfo] = []
    for r in sorted(rows, key=lambda e: (name_key(e["name"]), e["id"])):
        history = tuple(by_id[r["id"]])
        mine = [
            f
            for f in facts
            if f["object_id"] == r["id"]
            and f["subject_id"] in others
            and f["predicate"] != "led_to"  # a link in a chain is not the thread moving
        ]
        came = tuple(
            others[f["subject_id"]]
            for f in facts
            if f["predicate"] == "led_to"
            and f["object_id"] == r["id"]
            and f["subject_id"] in others
        )
        went = tuple(
            others[f["object_id"]]
            for f in facts
            if f["predicate"] == "led_to"
            and f["subject_id"] == r["id"]
            and f["object_id"] in others
        )
        involved = tuple(
            threads_mod.Involved(others[f["subject_id"]], f["detail"])
            for f in mine
            if f["predicate"] == "in_thread"
        )
        movers = tuple(
            threads_mod.Mover(
                others[f["subject_id"]], f["predicate"] == "resolves", f["from_session_at"]
            )
            for f in mine
            if f["predicate"] in ("advances", "resolves")
        )
        by = tuple(others[f["subject_id"]] for f in mine if f["predicate"] == "promised_by")
        to = tuple(others[f["subject_id"]] for f in mine if f["predicate"] == "promised_to")
        touch, quiet = counted[r["id"]]
        state = next((s for s in reversed(history) if s.closed_at is None), None)
        now = state.condition if state is not None else None
        out.append(
            threads_mod.ThreadInfo(
                _entity(r), state, history, involved, movers, touch, quiet,
                threads_mod.is_stalled(now, quiet, stalled_after),
                by, to, r["description"] if r["type"] == threads_mod.PROMISE else "",
                came, went,
            )
        )  # fmt: skip
    out.sort(key=lambda t: (not t.stalled, name_key(t.thread.name), t.thread.id))
    return out


async def _move_standing(w: Changes, keep_id: str, gone_id: str) -> None:
    """A merged entry's standing goes with it (#1655): its current impressions and attitudes
    move onto the kept entry unless the kept one already has its own for that pair (then the
    kept one wins and the other is closed), and the party flag moves if the kept entry is a
    group. Closed rows are history and stay as they are."""
    gone = await w.get(ENTITIES, gone_id)
    kept = await w.get(ENTITIES, keep_id)
    if gone is not None and kept is not None and gone["party"]:
        await w.update(ENTITIES, gone_id, {"party": False})
        if kept["type"] == "faction" and not kept["party"]:
            await w.update(ENTITIES, keep_id, {"party": True})
    for table, held, aimed in (
        (IMPRESSIONS, "viewer_id", "subject_id"),
        (ATTITUDES, "holder_id", "toward_id"),
    ):
        rows = await w.select(
            table, f" AND closed_at IS NULL AND ({held} = %s OR {aimed} = %s)", [gone_id, gone_id]
        )
        for r in rows:
            a = keep_id if r[held] == gone_id else r[held]
            if table is ATTITUDES and r[aimed] is None:
                await _move_bias(w, r, a)
                continue
            b = keep_id if r[aimed] == gone_id else r[aimed]
            taken = await w.select(
                table, f" AND closed_at IS NULL AND {held} = %s AND {aimed} = %s", [a, b]
            )
            if a == b or taken:
                await w.update(table, r["id"], {"closed_at": w.now})
            else:
                await w.update(table, r["id"], {held: a, aimed: b})


async def _move_bias(w: Changes, row: dict[str, Any], keep_id: str) -> None:
    """A bias toward a lineage or a culture (#4229 slice 4) moves with its holder's merge. The
    kept holder's own row for that target wins, open or closed (a feeling the DM turned down there
    never comes back through a merge), except that the DM's own beats DMbot's open read. A kept
    entry that can't hold a bias (a person) closes it."""
    kept = await w.get(ENTITIES, keep_id)
    onto = await _load_ontology(w)
    if kept is None or not biases.may_hold(onto, str(kept["type"])):
        await w.update(ATTITUDES, row["id"], {"closed_at": w.now})
        return
    target = "toward_lineage" if row["toward_lineage"] else "toward_culture_id"
    theirs = await w.select(
        ATTITUDES, f" AND holder_id = %s AND {target} = %s", [keep_id, row[target]]
    )
    open_read = [t for t in theirs if t["closed_at"] is None and t["status"] == biases.READ]
    if (
        row["status"] == biases.CONFIRMED
        and open_read
        and len(open_read) == len([t for t in theirs if t["closed_at"] is None])
    ):
        for t in open_read:
            await w.update(ATTITUDES, t["id"], {"closed_at": w.now})
        await w.update(ATTITUDES, row["id"], {"holder_id": keep_id})
    elif theirs:
        await w.update(ATTITUDES, row["id"], {"closed_at": w.now})
    else:
        await w.update(ATTITUDES, row["id"], {"holder_id": keep_id})


ONLY_PLAYERS_DO = "Only a player character or the party does a deed."
ONLY_THESE_MATTER = "A deed can matter to an NPC, a group or a place, not to the doer."


async def _standing_index(
    scope: Scope, session_numbers: Mapping[int, int] | None = None
) -> standing.Index:
    """The confirmed entries, the three connections the ladders climb and the current impressions
    and attitudes, as `standing.Index` wants them."""
    entities = await scope.select(ENTITIES, " AND status = 'confirmed' AND type <> 'person'")
    links = await scope.select(
        RELATIONS,
        " AND status = 'confirmed' AND to_session_at IS NULL AND predicate = ANY(%s)",
        [[standing.MEMBER_OF, standing.LOCATED_IN, standing.OF_PEOPLE]],
    )
    impressions = await scope.select(IMPRESSIONS, " AND closed_at IS NULL")
    # (toward an entry and the DM's: a bias toward a lineage or a culture, and DMbot's read of one,
    # are not on the ladders, #4229 slice 4)
    attitudes = await scope.select(
        ATTITUDES, " AND closed_at IS NULL AND toward_id IS NOT NULL AND status = 'confirmed'"
    )
    deeds = await _deed_rows(scope, {e["id"]: e for e in entities})
    return standing.Index(
        (
            standing.Node(
                e["id"], e["name"], e["type"], bool(e["party"]), e["role"] == PLAYER_CHARACTER
            )
            for e in entities
        ),
        (standing.Link(r["subject_id"], r["predicate"], r["object_id"]) for r in links),
        (
            *(
                standing.Row(r["viewer_id"], r["subject_id"], r["score"], r["weight"], r["source"])
                for r in impressions
            ),
            *(
                standing.Row(
                    r["holder_id"], r["toward_id"], r["score"], r["weight"], r["source"], True
                )
                for r in attitudes
            ),
            *deeds,
        ),
        session_numbers,
    )


async def _deed_rows(scope: Scope, entities: dict[str, dict[str, Any]]) -> list[standing.Row]:
    """The deeds the DM recorded (#1732) as evidence: for each person, group or place a deed
    mattered to, one row toward the one who did it. A deed older than `DEED_FADES_AFTER` sessions
    counts at half weight; the sessions counted are the ones names were heard in and the ones
    deeds were recorded for."""
    rows = await scope.select(
        RELATIONS,
        " AND status = 'confirmed' AND to_session_at IS NULL AND predicate = ANY(%s)",
        [[DID, AFFECTED]],
    )
    doer = {
        r["object_id"]: r["subject_id"]
        for r in rows
        if r["predicate"] == DID
        and (
            entities.get(r["subject_id"], {}).get("party")
            or entities.get(r["subject_id"], {}).get("role") == PLAYER_CHARACTER
        )
    }  # (only a player character or the party does a deed, whatever else was written)
    affected = [r for r in rows if r["predicate"] == AFFECTED and r["subject_id"] in doer]
    if not affected:
        return []
    cur = await scope.conn.execute(
        "SELECT DISTINCT session_started_at FROM memory_heard WHERE guild_id = %s"
        " AND campaign_id = %s AND session_started_at IS NOT NULL"
        " ORDER BY session_started_at DESC LIMIT %s",
        (*scope.ids, standing.DEED_FADES_AFTER),
    )
    sessions = {int(r["session_started_at"]) for r in await cur.fetchall()}
    sessions |= {int(r["from_session_at"]) for r in affected if r["from_session_at"] is not None}
    newest = sorted(sessions, reverse=True)
    cutoff = (
        newest[standing.DEED_FADES_AFTER - 1] if len(newest) >= standing.DEED_FADES_AFTER else 0
    )
    out = []
    for r in affected:
        deed = entities.get(r["subject_id"])
        score = standing.DEED_SCORE.get(r["detail"])
        if deed is None or score is None or r["object_id"] not in entities:
            continue
        old = r["from_session_at"] is not None and int(r["from_session_at"]) < cutoff
        out.append(
            standing.Row(
                r["object_id"], doer[r["subject_id"]], score,
                standing.DEED_WEIGHT // 2 if old else standing.DEED_WEIGHT,
                standing.STORY_SOURCE, False, deed["description"] or deed["name"], r["detail"],
                None if r["from_session_at"] is None else int(r["from_session_at"]),
            )
        )  # fmt: skip
    return out


def _opinion(r: dict[str, Any], attitude: bool) -> Opinion:
    holder, target = ("holder_id", "toward_id") if attitude else ("viewer_id", "subject_id")
    return Opinion(
        r["id"], r[holder], r[target], r["score"], r["weight"], r["source"],
        r["from_session_at"], r["created_at"], r["closed_at"],
    )  # fmt: skip


async def _audience(scope: Scope, clue_id: str) -> list[Entity]:
    """The live characters with a confirmed, still-true `knows` fact to the clue, by name."""
    rows = await scope.select(
        RELATIONS,
        " AND object_id = %s AND predicate = %s AND status = 'confirmed' AND to_session_at IS NULL",
        [clue_id, KNOWS],
    )
    ids = sorted({r["subject_id"] for r in rows})
    if not ids:
        return []
    entities = await scope.select(
        ENTITIES, " AND id = ANY(%s) AND status IN ('proposed', 'confirmed')", [ids]
    )
    return sorted((_entity(e) for e in entities), key=lambda e: (name_key(e.name), e.id))


async def _load_ontology(scope: Scope) -> Ontology:
    types = [_type_term(r) for r in await scope.select(TYPES)]
    predicates = [_predicate_term(r) for r in await scope.select(PREDICATES)]
    return Ontology.build(types, predicates)


def _people(types: Iterable[str]) -> bool:
    """Both ends are characters: only two people can have met (#3881)."""
    return all(t == "character" for t in types)


async def _met_back(
    w: Changes,
    subject_id: str,
    object_id: str,
    existing: Collection[Relation],
    *,
    hidden: bool,
) -> None:
    """Two people who met have both met (#3881, Supervisor's ruling): the other's existing `knows`
    toward the first moves up to "met". One is never made: the story may say nothing of how the
    other feels, and a feeling is never invented. `hidden`: the fact saying they met is secret or
    held back from the players, so a row the players can read is left alone (DM authority: a
    secret meeting never shows on their card). A rejected or ended row is history and stays."""
    for r in existing:
        if (
            r.predicate == KNOWS
            and r.subject_id == object_id
            and r.object_id == subject_id
            and r.status != REJECTED
            and r.to_session_at is None
            and not (hidden and not r.secret and not r.unrevealed)
            and knows_rank(r.knows_how) < knows_rank(KNOWS_MET)
        ):
            await w.update(RELATIONS, r.id, {"knows_how": KNOWS_MET})


async def _relations_touching(w: Scope, *entity_ids: str) -> list[Relation]:
    # In id order: the facts a check finds become flags in this order, so the same memory
    # always gets the same flags, whatever order the rows sit in on disk (#476).
    rows = await w.select(
        RELATIONS,
        # Byte order (ids are lowercase hex): the same everywhere, and cheaper than the
        # database's locale-aware sort.
        ' AND (subject_id = ANY(%s) OR object_id = ANY(%s)) ORDER BY id COLLATE "C"',
        [list(entity_ids), list(entity_ids)],
    )
    return [_relation(r) for r in rows]


async def _settle_whereabouts(
    w: Changes, rel: Relation, types: Mapping[str, str] | None = None, *, by_hand: bool = False
) -> tuple[Relation, set[str]]:
    """An item has one current whereabouts (#3363, owner 2026-11-04): a fact that has just become
    live ends or yields to the item's other live whereabouts by `whereabouts.settle`. Returns the
    fact as it now stands and the ids of the facts it ended."""
    if rel.predicate not in (whereabouts.CARRIES, whereabouts.LOCATED):
        return rel, set()
    kinds = dict(types or {})
    for end in (rel.subject_id, rel.object_id):
        if end not in kinds:
            kinds[end] = (await _entity_row(w, end))["type"]
    others = await _relations_touching(w, rel.subject_id, rel.object_id)
    relation = None
    if (
        rel.predicate == whereabouts.LOCATED
        and kinds[rel.subject_id] != "item"
        and whereabouts._moves(kinds[rel.subject_id])
    ):
        # a place inside another is one place (the inn and its town), a bigger place elsewhere is
        # a move (#4173 slice 5): the mover rule asks
        relation = (await states.place_nesting(w, await _load_ontology(w))).relation
    lines: dict[str, int] = {}
    visit = place_words.slot(rel.detail, kinds[rel.subject_id])[0] == place_words.LAST_SEEN
    if relation is not None and visit:
        # (only the mover's own sightings: the lines that order two visits in one session)
        seen = [rel, *(r for r in others if r.predicate == whereabouts.LOCATED
                       and r.subject_id == rel.subject_id)]  # fmt: skip
        lines = await _first_lines(w, seen)
        if w.said_line is not None and w.said_line[0] == rel.from_session_at:
            lines.setdefault(rel.id, w.said_line[1])  # (the claim being kept: its own fact)
    settled = whereabouts.settle(
        rel, kinds[rel.subject_id], kinds[rel.object_id], others, by_hand=by_hand, now=w.now,
        relation=relation, line_of=lines.get,
    )  # fmt: skip
    if settled.new_changes:
        rel = _relation(await w.update(RELATIONS, rel.id, dict(settled.new_changes)))
    for ended_id, changes in settled.ends.items():
        await w.update(RELATIONS, ended_id, dict(changes))
    ended = set(settled.ends)
    # (never for the DM's own by-hand place: it is the newest when made, #4571, and a replay would
    # rank it as an upload's)
    if relation is not None and visit and rel.status == CONFIRMED and not by_hand:
        # the mover's visits in the order they happened, replayed once in this same change
        # (fact_times.md 2.5 and 7, slice 4): a late visit with an earlier time moves nobody
        # back, and one whose time puts it later is where they were last seen
        replayed = await _resettle(w, rel, kinds[rel.subject_id], relation)
        ended |= {i for i, changes in replayed.items() if changes.get("to_session_at")}
        if rel.id in replayed:
            rel = _relation(await w.get(RELATIONS, rel.id) or {})
    return rel, ended


async def _resettle(
    w: Changes, current: Relation, kind: str, relation: Callable[[str, str], str]
) -> dict[str, dict[str, Any]]:
    """`resettle(mover)` (fact_times.md 7, slice 4): the mover's confirmed visits reopened and
    settled again by `whereabouts.visit_order` (`whereabouts.replay_visits`), in the caller's change
    so one Undo takes it back. Returns the changes written (none when the order stands)."""
    rows = await w.select(
        RELATIONS, " AND subject_id = %s AND predicate = %s AND status = %s",
        [current.subject_id, whereabouts.LOCATED, CONFIRMED],
    )  # fmt: skip
    visits = [
        r for r in map(_relation, rows)
        if place_words.slot(r.detail, kind)[0] == place_words.LAST_SEEN
    ]  # fmt: skip
    # (no visit with a time: #4571's order already stands, and the replay leaves it untouched)
    if len(visits) < 2 or not any(whereabouts.has_time(v) for v in visits):
        return {}
    lines = await _first_lines(w, visits)
    if w.said_line is not None and w.said_line[0] == current.from_session_at:
        lines.setdefault(current.id, w.said_line[1])  # (the claim being kept: no claim row yet)
    changes = whereabouts.replay_visits(visits, kind, relation=relation, line_of=lines.get)
    for visit_id, change in changes.items():
        await w.update(RELATIONS, visit_id, change)
    return changes


async def _first_lines(w: Scope, facts: Sequence[Relation]) -> dict[str, int]:
    """The first transcript line of the claim that made each of these facts, in the fact's own
    session, to order two visits said in one session (#4530). Numbers only, never words; a claim
    whose lines went with a speaker's consent has none, and nothing orders it."""
    session = {f.id: f.from_session_at for f in facts if f.from_session_at is not None}
    if not session:
        return {}
    rows = await w.select(CLAIMS, " AND fact_id = ANY(%s)", [sorted(session)])
    first: dict[str, int] = {}
    for r in rows:
        fact = str(r["fact_id"])
        if r["session_started_at"] != session.get(fact):
            continue  # (the same fact said in another session: its lines count there)
        numbers = [int(n) for n in r["lines"] or () if str(n).isdigit()]
        if numbers:
            first[fact] = min([*numbers, first.get(fact, min(numbers))])
    return first


async def _not_assumed(w: Changes, kind: str, statement_id: str) -> None:
    """A place's assumed parent (#4173 slice 3) is never learned by a character on the way: the
    players see it only once the DM has said it's right (Supervisor's ruling). The DM's own "Who
    knows" list on it is their word, and clears the mark (`set_statement_knowers`)."""
    if kind != gate.CONNECTION:
        return
    row = await w.get(RELATIONS, statement_id)
    if row is not None and row["assumed"]:
        raise MemoryRuleError(ASSUMED_FIRST)


async def _reopen_moved(w: Changes) -> int:
    """A link that puts one place inside another (said, kept or confirmed: never DMbot's guess)
    reopens each mover's place tie that ended as `whereabouts.MOVED` once the two places are one
    (#4173 slice 5, Supervisor's condition: "in the bakery", then "in Waterdeep" read as a move,
    then "the bakery is in Waterdeep": they never left). Either way round (the town's tie ended by
    the bakery's too), and for a place inside the smaller one (the bakery's back room). Only when
    the mover's every live tie of the same kind ("lives in", "was last seen in") is now one place
    with it: a rival or a move since keeps it ended. In the caller's change, so one Undo takes both
    back; never a flag. Returns how many were reopened."""
    moved = await w.select(
        RELATIONS,
        " AND predicate = %s AND end_reason = %s AND status = %s",
        [NESTS, whereabouts.MOVED, CONFIRMED],
    )
    if not moved:
        return 0
    nest = await states.place_nesting(w, await _load_ontology(w))
    reopened = 0
    for row in moved:
        mover, place = str(row["subject_id"]), str(row["object_id"])
        kind = str((await _entity_row(w, mover))["type"])
        word, _ = place_words.slot(str(row["detail"]), kind)
        live = [
            str(r["object_id"])
            for r in await w.select(
                RELATIONS,
                " AND subject_id = %s AND predicate = %s AND to_session_at IS NULL"
                " AND status = %s AND NOT assumed",
                [mover, NESTS, CONFIRMED],
            )
            if place_words.slot(str(r["detail"]), kind) == (word, False)
        ]
        if live and all(
            nest.stated_inside(place, other) or nest.stated_inside(other, place) for other in live
        ):
            await w.update(RELATIONS, str(row["id"]), whereabouts.reopened(str(row["detail"])))
            reopened += 1
    return reopened


async def _reopen_if_nested(w: Changes, rel: Relation) -> None:
    """`_reopen_moved` after a place-in-place link has just become the DM's live fact."""
    if (
        rel.predicate == NESTS
        and rel.status == CONFIRMED
        and rel.to_session_at is None
        and not rel.assumed
        and (await _entity_row(w, rel.subject_id))["type"] == "place"
        and (await _entity_row(w, rel.object_id))["type"] == "place"
    ):
        await _reopen_moved(w)


async def _has_parent(w: Changes, place_id: str, parent_id: str) -> bool:
    """Is there a reason not to assume this parent (#4173 slice 3)? The place has a live parent
    place already, said or assumed (one guess per place), or the DM turned this very one down: a
    guess never brings back what the DM removed (the reviewer on slice 3)."""
    rows = await w.select(
        RELATIONS,
        " AND subject_id = %s AND predicate = %s"
        " AND ((status <> %s AND to_session_at IS NULL"
        "       AND object_id IN (SELECT id FROM memory_entities WHERE type = 'place'))"
        "      OR (status = %s AND object_id = %s))",
        [place_id, NESTS, REJECTED, REJECTED, parent_id],
    )
    return bool(rows)


async def _replace_assumed(w: Changes, subject_id: str, types: Mapping[str, str]) -> set[str]:
    """A stated parent replaces a place's assumed one (#4173 slice 3, Supervisor's ruling): the
    assumed row ends as rejected, a correction and not a "used to be in" line, in the caller's
    change so one Undo takes both back, and it is never flagged. Returns the ids it ended."""
    if types.get(subject_id) != "place":
        return set()
    rows = await w.select(
        RELATIONS,
        " AND subject_id = %s AND predicate = %s AND assumed AND status <> %s"
        " AND to_session_at IS NULL",
        [subject_id, NESTS, REJECTED],
    )
    for row in rows:
        await w.update(RELATIONS, row["id"], {"status": REJECTED})
    return {str(r["id"]) for r in rows}


async def _flag_problems(
    w: Changes,
    onto: Ontology,
    rel: Relation,
    subject_type: str,
    object_type: str,
    existing: Sequence[Relation],
    extra: states.Extras | None = None,
) -> list[Flag]:
    """Flag what `check_relation` finds. `extra` is what the checks need besides the facts;
    a caller checking many facts in one write reads it once for all of them (#1267)."""
    flags = []
    if extra is None:
        extra = await states.load_extras(w, onto, [rel])
    for problem in check_relation(
        onto, rel, subject_type, object_type, existing,
        object_unique=rel.object_id in extra.unique, nesting=extra.nesting, ended=extra.ended,
    ):  # fmt: skip
        row = await w.insert(
            FLAGS,
            {
                "id": new_id(),
                "kind": problem.kind,
                "relation_id": rel.id,
                "other_id": problem.other_id,
                "status": "open",
                "created_at": w.now,
            },
        )
        flags.append(_flag(row))
    return flags


async def flag_kept(w: Changes, relation_id: str) -> list[Flag]:
    """A proposal the DM keeps is judged now, as a fact is when it is written (#2412): while it
    waits it is judged against nothing, so a theory kept later is checked against the facts at
    the moment it becomes one."""
    row = await w.get(RELATIONS, relation_id)
    if row is None or row["status"] != CONFIRMED:
        return []
    onto = await _load_ontology(w)
    ends = {r["id"]: r for r in await w.select(
        ENTITIES, " AND id = ANY(%s)", [[row["subject_id"], row["object_id"]]]
    )}  # fmt: skip
    subject, obj = ends.get(row["subject_id"]), ends.get(row["object_id"])
    if subject is None or obj is None or row["predicate"] not in onto.predicates:
        return []
    fact = _relation(row)
    existing = await _relations_touching(w, fact.subject_id, fact.object_id)
    return await _flag_problems(w, onto, fact, subject["type"], obj["type"], existing)


async def _followed(w: Changes, entity_id: str) -> str | None:
    """The kept entry an id stands for now: itself, or the one it was merged into (a short chain is
    followed); None when it is gone, turned down, or a name the DM hasn't kept yet. A kept thread
    never confirms a connection to a waiting name (a connection to one waits on it elsewhere,
    `auto_accept.ON_A_NAME`; the reviewer's point on #4453): the card says it is left out."""
    seen: set[str] = set()
    while entity_id not in seen:
        seen.add(entity_id)
        row = await w.get(ENTITIES, entity_id, lock=False)
        if row is None:
            return None
        if not row.get("merged_into"):
            return entity_id if row["status"] == CONFIRMED else None
        entity_id = str(row["merged_into"])
    return None


async def _rematch_pins(w: Changes, entity_id: str) -> None:
    """A place kept now: a map's unmatched pin with its name is tied to it (#4670, Supervisor's
    ruling 2: a waiting name is never a pin's target, so it is tied when kept)."""
    from dmbot.maps import positions as map_positions  # (maps builds on this module)

    cur = await w.conn.execute(  # (no unmatched pin in the campaign: nothing more is read)
        "SELECT 1 FROM map_features WHERE guild_id = %s AND campaign_id = %s AND place_id IS NULL"
        " AND relation_id IS NULL AND fact_id IS NULL LIMIT 1",
        w.ids,
    )
    if await cur.fetchone() is None:
        return
    onto = await _load_ontology(w)
    await map_positions.rematch_in(w, entity_id, lambda kind: onto.is_a(kind, "place"))


async def _delete_relation(w: Changes, relation_id: str) -> None:
    for flag in await w.select(
        FLAGS, " AND (relation_id = %s OR other_id = %s)", [relation_id, relation_id]
    ):
        await w.delete(FLAGS, flag["id"])
    await w.delete(RELATIONS, relation_id)


AI_JOIN_REFUSED = "DMbot doesn't join those two by itself; the DM decides."


async def _moved_by_join(
    conn: Any, ids: tuple[int, str], batch: int | None = None
) -> list[dict[str, Any]]:
    """The names DMbot's own joins moved that are still waiting: one row for each name that a
    `who` merge moved from the joined entry onto the kept one, where the batch is not undone, the
    kept entry is still confirmed and the name is still proposed and not secret. The one place both
    the DM's list and ✅ read, so they can never differ. Other alias rows in a merge's batch (a
    `used_by` pointer, a twin's upgrade) are not moves and never match."""
    cur = await conn.execute(
        "SELECT c.batch, c.row_id AS gone_id, c.after->>'merged_into' AS keep_id, c.made_at,"
        " m.row_id AS alias_id"
        " FROM memory_changes c"
        " JOIN memory_changes m ON m.guild_id = c.guild_id AND m.campaign_id = c.campaign_id"
        " AND m.batch = c.batch AND m.table_name = 'memory_aliases' AND m.op = 'update'"
        " AND m.before->>'entity_id' = c.row_id AND m.after->>'entity_id' = c.after->>'merged_into'"
        " JOIN memory_aliases a ON a.guild_id = m.guild_id AND a.campaign_id = m.campaign_id"
        " AND a.id = m.row_id AND a.entity_id = c.after->>'merged_into'"
        " AND a.status = 'proposed' AND NOT a.secret"
        " JOIN memory_entities k ON k.guild_id = c.guild_id AND k.campaign_id = c.campaign_id"
        " AND k.id = c.after->>'merged_into' AND k.status = 'confirmed'"
        " WHERE c.guild_id = %s AND c.campaign_id = %s AND c.source = %s"
        " AND c.table_name = 'memory_entities' AND c.op = 'update' AND c.undoes IS NULL"
        " AND c.after->>'status' = 'merged' AND (%s::bigint IS NULL OR c.batch = %s::bigint)"
        " AND NOT EXISTS (SELECT 1 FROM memory_changes u WHERE u.guild_id = c.guild_id"
        " AND u.campaign_id = c.campaign_id AND u.undoes = c.batch)"
        " ORDER BY c.batch, m.row_id",
        (*ids, WHO_SOURCE, batch, batch),
    )
    return list(await cur.fetchall())


def _one_split(split: Sequence[str]) -> str:
    """One word for a write's split names (#4043): "unknown" if any couldn't be placed (the DM
    has something to do), else "group" if any was, else "". Pure."""
    return "unknown" if "unknown" in split else ("group" if split else "")


def _split_counts(split: Sequence[str]) -> tuple[int, int]:
    """(heard by a group, heard but not told) for a write's split names. Pure."""
    return (split.count("group"), split.count("unknown"))


async def _ai_join_refusal(
    w: Changes, keep: dict[str, Any], gone: dict[str, Any], *, any_kind: bool = False
) -> str:
    """ "" when DMbot may join `gone` (a waiting name) onto `keep` (a confirmed entry) by itself,
    else the refusal (one fixed sentence: it names no entry, so no secret can leak through it).
    A waiting name read from a session is normally still hidden from the players, so that flag is
    refused on the confirmed entry only; the join leaves the confirmed entry's flags alone."""
    if keep["status"] != CONFIRMED or gone["status"] != PROPOSED or keep["id"] == gone["id"]:
        return AI_JOIN_REFUSED
    for row in (keep, gone):
        if (
            row["type"] == PERSON
            or row["played_by"] is not None
            or row["role"] == PLAYER_CHARACTER
            or row["party"]  # the party is a point of view with its own rules
            or row["unique_item"] is not None  # one of a kind: whose it is, is the DM's word
            or row["manipulated_by"] is not None
            or row["unnamed"]
            or row["audience_limited"]
        ):
            return AI_JOIN_REFUSED
    if keep["hidden_from_players"]:
        return AI_JOIN_REFUSED
    if (keep["type"] != gone["type"] and not any_kind) or keep["role"] != gone["role"]:
        return AI_JOIN_REFUSED  # (any_kind: the waiting kind is the reader's guess, #5215)
    if any_kind:
        # (only a name that is the kept one but for a final "s", read again now: a rename since
        # the caller looked never crosses kinds on a stale decision)
        from dmbot.memory.s_join import join_target  # (late: s_join imports scan)

        names = await w.select(
            ALIASES, " AND entity_id = %s AND status = 'confirmed' AND NOT secret", [keep["id"]]
        )
        fits = [(keep["id"], str(a["text"]), str(keep["name"])) for a in names]
        if join_target(str(gone["name"]), fits) != keep["id"]:
            return AI_JOIN_REFUSED
    # The DM took a join onto this entry back (↩️ Undo, "Not the same"): DMbot never makes it again
    # by itself, for that name or any spelling of it that differs by a final "s" (the same fold
    # key, #5215 slice 3: "Explorers League" after "Explorer League" was undone). The DM can still
    # say "same" on its card.
    from dmbot.memory.s_join import fold_key  # (late: s_join imports scan)

    undone = await w.conn.execute(
        "SELECT c.row_id, COALESCE(e.name, c.after->>'name', '') AS name FROM memory_changes c"
        " LEFT JOIN memory_entities e ON e.guild_id = c.guild_id AND e.campaign_id = c.campaign_id"
        " AND e.id = c.row_id"
        " WHERE c.guild_id = %s AND c.campaign_id = %s"
        " AND c.source = %s AND c.table_name = 'memory_entities' AND c.op = 'update'"
        " AND c.after->>'merged_into' = %s AND EXISTS (SELECT 1 FROM"
        " memory_changes u WHERE u.guild_id = c.guild_id AND u.campaign_id = c.campaign_id"
        " AND u.undoes = c.batch)",
        (*w.ids, WHO_SOURCE, keep["id"]),
    )
    turned_down = await undone.fetchall()
    group = fold_key(str(gone["name"]))
    if any(
        str(r["row_id"]) == str(gone["id"]) or fold_key(str(r["name"])) == group
        for r in turned_down
    ):
        return AI_JOIN_REFUSED
    if await name_scene(w, gone) is not None:
        return AI_JOIN_REFUSED  # said only in a split scene: who knows it is the DM's (#4043)
    ids = [keep["id"], gone["id"]]
    if await w.select(ALIASES, " AND entity_id = ANY(%s) AND secret", [ids]):
        return AI_JOIN_REFUSED
    # a name the DM turned down on the confirmed entry must not come back through a join
    rejected = {
        a["key"]
        for a in await w.select(
            ALIASES, " AND entity_id = %s AND status = 'rejected'", [keep["id"]]
        )
    }
    if rejected and any(
        a["key"] in rejected for a in await w.select(ALIASES, " AND entity_id = %s", [gone["id"]])
    ):
        return AI_JOIN_REFUSED
    if await w.select(ENTITIES, " AND unnamed_anchor = ANY(%s)", [ids]):
        return AI_JOIN_REFUSED  # others hang off one of them
    if await w.select(
        RELATIONS,
        " AND status <> 'rejected' AND (secret OR unrevealed OR predicate = %s)"
        " AND (subject_id = ANY(%s) OR object_id = ANY(%s))",
        [DISGUISED_AS, ids, ids],
    ):
        return AI_JOIN_REFUSED  # a disguise, or a link held back from the players
    return ""


async def _move_aliases(
    w: Changes,
    keep_id: str,
    gone_id: str,
    confirm: frozenset[str] = frozenset(),
    *,
    join: bool = False,
    secret: bool = False,
) -> None:
    """The other entry's names move over in one statement (#164); a name both have is
    kept once, with the stronger status and any secret mark. Names whose key is in
    `confirm` (the DM just said they mean `keep_id`) are confirmed as they move, in the
    same row change, so one undo puts them back exactly. `secret`: the names that arrive are
    made secret in that same change (a name said only in a split scene, #4043)."""
    keep_aliases = {a["key"]: a for a in await w.select(ALIASES, " AND entity_id = %s", [keep_id])}
    moving: list[str] = []
    confirming: list[str] = []
    both = {
        str(r["id"]): r for r in await w.select(ENTITIES, " AND id = ANY(%s)", [[keep_id, gone_id]])
    }
    # (the kept entry's main name, which everyone sees: a secret copy of it is refused below)
    main_key = lookup_key(both[keep_id]["name"]) if keep_id in both else None
    # (a name the players saw on the entry that goes, and the twin it meets is the DM's secret:
    # kept secret, and asked, #4524; not for a join, which keeps who the stranger was)
    asks = not (join or secret or w.dm_chose_secret or w.joining or w.undoes is not None)
    gone_shown = gone_id in both and knowers.entry_shown(both[gone_id])
    for alias in await w.select(ALIASES, " AND entity_id = %s", [gone_id]):
        said = alias["key"] in confirm
        twin = keep_aliases.get(alias["key"])
        if twin is None:
            (confirming if said and alias["status"] != CONFIRMED else moving).append(alias["id"])
            continue
        status = CONFIRMED if said else alias["status"]
        if alias["secret"] and not join and twin["key"] == main_key:
            # The other entry's name was a secret one: the main name everyone sees must never be.
            # Refused here, before the #4524 guard could keep it public and let the merge tell the
            # players who the secret name was (`_merge_in` checks the same after the move).
            raise MemoryRuleError("A secret name can't be the main name.")
        # (a join: the name Ken already had keeps its own flag, and whoever knew the copy that
        # goes knows his)
        upgrade = _upgrade(twin, status, alias["secret"] and not join, DM)
        # (a secret copy that would make a public twin secret is held by the guard in
        # `Changes.update` and asked, #4524)
        if asks and gone_shown and knowers.alias_shown(alias) and twin["secret"]:
            # The players knew this name on the entry that goes, and it is the DM's own secret
            # name of the kept one (a disguise): it stays secret, the DM's earlier choice, and is
            # asked "Keep it secret / Let them know" (Supervisor's review of #4545). Whoever knew
            # the copy that goes is carried over asleep under the question, so nobody sees it on
            # the kept entry before the answer; the older per-name list has no sleep mark, so its
            # rows go with the copy (a Let them know shows the name to everyone anyway).
            question = await secret_questions_mod.ask_reveal(w, twin["id"])
            await knowers.move_rows(w, "alias_id", alias["id"], twin["id"], asleep=question)
            await w.delete(ALIASES, alias["id"])
            if upgrade:
                await w.update(ALIASES, twin["id"], upgrade)
            continue
        # (whoever knew the copy that goes knows the twin, in both lists: a join's rule, and
        # #4524's for a merge)
        await knowers.move_rows(w, "alias_id", alias["id"], twin["id"])
        await knowers.move_alias_list(w, alias["id"], twin["id"])
        await w.delete(ALIASES, alias["id"])
        if upgrade:
            await w.update(ALIASES, twin["id"], upgrade)
    # (a join makes the moved names secret in this same update: a second one would make Undo
    # refuse)
    secret_mark = {"secret": True} if join or secret else {}
    if moving:
        await w.update_where(
            ALIASES, {"entity_id": keep_id, **secret_mark}, " AND id = ANY(%s)", [moving]
        )
    if confirming:
        await w.update_where(
            ALIASES,
            {"entity_id": keep_id, "status": CONFIRMED, **secret_mark},
            " AND id = ANY(%s)",
            [confirming],
        )
    await w.update_where(ALIASES, {"used_by": keep_id}, " AND used_by = %s", [gone_id])


async def _keep_read_part(
    w: Changes, onto: Ontology, thread_id: str, part: thread_read.ReadPart
) -> None:
    """One of a kept suggestion's parts (#4500), written as the DM's keep with its source 'lore'.
    Its giver is followed through a merge, and dropped when gone, not kept yet, or no longer a
    person or group; a part the thread already has, or one that no longer fits a part's rules, is
    left out (counted in the log), so one stale line never fails the DM's keep. Catching here is
    safe inside the write: `thread_parts.add` checks everything before its one insert, so a refusal
    leaves nothing half written (keep it that way)."""
    who = await _followed(w, part.who_id) if part.who_id else None
    for attempt in (who, None) if who else (None,):
        try:
            await thread_parts.add(
                w, onto, thread_id, part.kind, part.words, state=part.state, who_id=attempt,
                due=part.due, terms=part.terms, limit_kind=part.limit_kind,
                source=thread_parts.LORE,
            )  # fmt: skip
            return
        except (MemoryRuleError, ValueError) as exc:
            if str(exc) == thread_parts.SAME_PART:
                return  # (the thread has it already)
            if attempt is None:
                log.info(
                    "A read story-thread part was left out on keeping (%s)", type(exc).__name__
                )
                return


async def _guess_place_goes(w: Changes, row: Mapping[str, Any]) -> dict[str, Any]:
    """A place DMbot made only for its guess at the setting goes with the guess (Supervisor's
    review of #4299, and the ruling on #4291 for the DM's own pick): the bot never keeps a place
    the DM didn't ask for. Rejected, so it leaves every list, with its declined mark kept, so the
    "never again" check still finds it; Undo brings it back as a guess. Only while it is still
    hidden and nothing points at it: no connection, and no land, climate, ruler or culture (a map
    fact, #4495), open or closed, the DM's or one of DMbot's World notes, as a connection of
    either counts. The
    change to add, or nothing."""
    if row.get("source") != SETTING_GUESS_SOURCE or not row.get("hidden_from_players"):
        return {}
    tied = await w.select(
        RELATIONS,
        " AND status <> 'rejected' AND (subject_id = %s OR object_id = %s)",
        [row["id"], row["id"]],
    )
    if tied or await map_fact_store.ties_place(w, row["id"]):
        return {}
    return {"status": REJECTED}


async def _live_led_to(
    w: Changes, *, skip: str | None = None, predicate: str = threads_mod.LED_TO
) -> list[tuple[str, str]]:
    """The (from, to) pairs of the campaign's live "led to" links (confirmed, not ended), or of
    another chain kind's (`branch_of`, #4471)."""
    live = await w.select(
        RELATIONS,
        " AND predicate = %s AND status = 'confirmed' AND to_session_at IS NULL",
        [predicate],
    )
    return [(r["subject_id"], r["object_id"]) for r in live if r["id"] != skip]


async def _kin_ties(w: Changes, row: Mapping[str, Any]) -> int:
    """How many stated ties an unnamed relative has to its character (#4636 part 1): waiting
    ones the text states (not worked out, assumed or a hand-over) and connections in the graph,
    not turned down. With none, its relation comes from its label alone, so it stays a question
    (Supervisor's ruling: a reading is never kept)."""
    anchor_id = row.get("unnamed_anchor")
    if not anchor_id:
        return 0
    pair = (*w.ids, row["id"], anchor_id, anchor_id, row["id"])
    between = (
        " WHERE guild_id = %s AND campaign_id = %s"
        " AND ((subject_id = %s AND object_id = %s) OR (subject_id = %s AND object_id = %s))"
    )
    cur = await w.conn.execute(
        "SELECT (SELECT count(*) FROM backstory_links" + between + " AND inferred_reason = ''"
        " AND NOT assumed AND hand_over = '') + (SELECT count(*) FROM memory_relations"
        + between
        + " AND status <> 'rejected') AS n",
        (*pair, *pair),
    )
    found = await cur.fetchone()
    return int(found["n"]) if found is not None else 0


async def _kin_hidden(w: Changes, row: Mapping[str, Any]) -> bool:
    """An unnamed relative kept with its character (#4636 part 1) is hidden from players unless
    every tie between the two is one the players are shown, or would be once kept: it is never
    more visible than the tie that makes it (Supervisor's condition), so naming it later shows
    nothing the tie hides. Shown means, for a kept connection, confirmed and neither secret nor
    unrevealed (`knowers.relation_shown`); for one still waiting, what keeping it leaves shown
    (`backstory_keep.kept_unrevealed`): not secret, said to be known by everyone (`world`) and not
    one character's own backstory (`known_by`). A plain backstory ("Brewner has a daughter") is
    known by its character only, so the relative stays hidden. Hidden too when its character is,
    or when no tie or no character is found: nothing says the players may know of it."""
    anchor_id = row.get("unnamed_anchor")
    if not anchor_id:
        return True
    anchor = await w.get(ENTITIES, str(anchor_id))
    if anchor is None or anchor["hidden_from_players"] or anchor["audience_limited"]:
        return True
    pair = (*w.ids, row["id"], anchor_id, anchor_id, row["id"])
    between = (
        " WHERE guild_id = %s AND campaign_id = %s"
        " AND ((subject_id = %s AND object_id = %s) OR (subject_id = %s AND object_id = %s))"
    )
    ties, shown = 0, True
    for query in (
        "SELECT count(*) AS n, bool_and(status = 'confirmed' AND NOT secret AND NOT unrevealed)"
        " AS shown FROM memory_relations" + between + " AND status <> 'rejected'",
        "SELECT count(*) AS n, bool_and(NOT secret AND world <> 0 AND known_by = '')"
        " AS shown FROM backstory_links" + between,
    ):
        cur = await w.conn.execute(query, pair)
        found = await cur.fetchone()
        if found is not None and found["n"]:
            ties += int(found["n"])
            shown = shown and bool(found["shown"])
    return not (ties and shown)


async def _reopen_claims_after_undo(w: Changes, batch: int) -> None:
    """A kept claim whose fact this Undo took away waits again (#4636 part 2). Claims are not in
    the change log, so the Undo cannot put them back itself: keeping a name keeps the DM's own
    words about it in the same change, and the name's Undo, from any screen, takes those facts
    too, so their questions come back with it. A fact is taken away when the batch made it (its
    row is gone now) or when it turned a connection already there into a kept one (a waiting one
    from an upload, a turned-down twin), which the Undo has put back to what it was. A connection
    the batch only changed, and that is still kept after the Undo, stands, and so does its claim.
    A claim's own Undo already does this (`ClaimStore.reopen_in`, which only touches a kept
    claim, so twice is the same as once). A redo (Undo of this Undo) brings the fact back but
    leaves its question waiting: saying yes to it again is harmless."""
    from dmbot.memory.claims import ClaimStore  # (claims builds on this module)

    cur = await w.conn.execute(
        "SELECT c.id FROM memory_claims c WHERE c.guild_id = %s AND c.campaign_id = %s"
        " AND c.status = %s AND EXISTS (SELECT 1 FROM memory_changes m"
        " WHERE m.guild_id = c.guild_id AND m.campaign_id = c.campaign_id AND m.batch = %s"
        " AND m.row_id = c.fact_id AND (m.op = 'insert' OR (m.table_name = 'memory_relations'"
        " AND NOT EXISTS (SELECT 1 FROM memory_relations r WHERE r.guild_id = c.guild_id"
        " AND r.campaign_id = c.campaign_id AND r.id = c.fact_id AND r.status = 'confirmed'))))",
        (*w.ids, CLAIM_CONFIRMED, batch),
    )
    for row in await cur.fetchall():
        await ClaimStore.reopen_in(w, str(row["id"]))


async def _settle_kinds_after_undo(w: Changes, batch: int) -> None:
    """An Undo that gives an entry back an older kind skips the rule every other kind change keeps
    (`states.settle_kind`): something added since for the newer kind would stay on the older one
    (a species link on what is a place again), and a backup would be refused (#4244). So the
    entries whose kind this undo changed are settled here, in the undo's own change, so a redo
    brings everything back. One statement when no kind changed."""
    cur = await w.conn.execute(
        "SELECT DISTINCT row_id FROM memory_changes WHERE guild_id = %s AND campaign_id = %s"
        " AND batch = %s AND table_name = %s AND op = 'update'"
        " AND (before->>'type') IS DISTINCT FROM (after->>'type')",
        (*w.ids, batch, ENTITIES.name),
    )
    ids = [str(r["row_id"]) for r in await cur.fetchall()]
    if not ids:
        return
    onto = await _load_ontology(w)
    by_type: dict[str, list[str]] = {}
    for row in await w.select(ENTITIES, " AND id = ANY(%s)", [ids]):
        by_type.setdefault(str(row["type"]), []).append(str(row["id"]))
    for type_key, group in by_type.items():
        await states.settle_kind(w, onto, group, type_key)


async def _reopen_after_hand_over_undo(w: Changes, batch: int) -> None:
    """An Undo that takes back a kept hand-over (#4170; Supervisor's condition) opens again the
    seller's ties kept AFTER it and stored already ended because of it: those ends were written in
    their own keeps, so the batch alone would leave them ended. The ties it ended when it was kept
    come back with the batch itself. Read from the hand-over as the batch wrote it: an insert, or a
    twin that gained the hand-over. Each reopening is logged in this Undo, so a redo ends them
    again."""
    cur = await w.conn.execute(
        "SELECT made_at, before, after FROM memory_changes WHERE guild_id = %s AND campaign_id = %s"
        " AND batch = %s AND table_name = %s AND COALESCE(after->>'hand_over', '') <> ''"
        " AND COALESCE(before->>'hand_over', '') = ''",
        (*w.ids, batch, RELATIONS.name),
    )
    for change in await cur.fetchall():
        sale = change["after"]
        kinds = list(
            hand_over_mod.HELD
            if sale["hand_over"] in hand_over_mod.SALES
            else [whereabouts.CARRIES]
        )
        for row in await w.select(
            RELATIONS,
            " AND subject_id = %s AND object_id = %s AND predicate = ANY(%s) AND end_reason = %s"
            " AND to_session_at IS NOT NULL AND created_at >= %s AND status <> 'rejected'",
            [sale["hand_over_from"], sale["object_id"], kinds, sale["hand_over"],
             change["made_at"]],
        ):  # fmt: skip
            await w.update(RELATIONS, row["id"], {"to_session_at": None, "end_reason": None})


async def _recheck_led_to_after_undo(w: Changes, batch: int) -> None:
    """An Undo puts rows back as they were, without the checks a new change meets. If it made a
    "led to" link live again (a rejected link the DM brought back), that link gets the loop check
    now: the other direction may have been added while it was off (#2673). A loop refuses the
    whole undo (nothing is written, as for any other change since)."""
    cur = await w.conn.execute(
        "SELECT DISTINCT row_id FROM memory_changes WHERE guild_id = %s AND campaign_id = %s"
        " AND batch = %s AND table_name = %s"
        " AND (after->>'predicate' IN ('led_to', 'branch_of')"
        " OR before->>'predicate' IN ('led_to', 'branch_of'))",
        (*w.ids, batch, RELATIONS.name),
    )
    ids = [r["row_id"] for r in await cur.fetchall()]
    if not ids:
        return
    for row in await w.select(RELATIONS, " AND id = ANY(%s)", [ids]):
        link = _relation(row)
        if _live_branch_link(link):  # (#4471: a branch link brought back gets its checks too)
            try:
                await _check_branch_live(w, link.id, link.subject_id, link.object_id)
            except MemoryRuleError as refused:
                raise MemoryRuleError(
                    UNDO_BRANCH if str(refused) in (BRANCH_LOOP, BRANCH_ONE) else CHANGED_SINCE
                ) from None
        if _live_led_to_link(link):
            try:
                await _check_led_to_live(w, link.id, link.subject_id, link.object_id)
            except MemoryRuleError as refused:
                # The loop gets its own words so the DM knows what to do; any other refusal
                # (an end no longer confirmed) is the usual "changed since".
                raise MemoryRuleError(
                    UNDO_LED_TO_LOOP if str(refused) == LED_TO_LOOP else CHANGED_SINCE
                ) from None


async def _check_led_to_live(w: Changes, relation_id: str | None, start: str, end: str) -> None:
    """A "led to" link about to become live (`relation_id`: itself, left out of the graph; None for
    one not made yet): both ends confirmed and no loop. The one place these rules live, for a new
    link, a confirmed one (#2673) and a Keep on a waiting guess."""
    for name in (start, end):
        if (await _entity_row(w, name))["status"] != CONFIRMED:
            raise MemoryRuleError(LED_TO_CONFIRM)
    if threads_mod.would_loop(await _live_led_to(w, skip=relation_id), start, end):
        raise MemoryRuleError(LED_TO_LOOP)


async def _live_clue_tie(w: Changes, clue_id: str, thread_id: str) -> dict[str, Any] | None:
    """The live `clue_to` from a clue to a thread, if any (#4624)."""
    rows = await w.select(
        RELATIONS,
        " AND predicate = 'clue_to' AND status = 'confirmed' AND to_session_at IS NULL"
        " AND subject_id = %s AND object_id = %s",
        [clue_id, thread_id],
    )
    return rows[0] if rows else None


async def _take_off_branch(w: Changes, thread_id: str) -> bool:
    """A thread's live "branch of" link is taken off (rejected, logged), for a move or "not a
    branch of anything" (#4471). True when there was one."""
    rows = await w.select(
        RELATIONS,
        " AND predicate = 'branch_of' AND status = 'confirmed' AND to_session_at IS NULL"
        " AND subject_id = %s",
        [thread_id],
    )
    for r in rows:
        await w.update(RELATIONS, str(r["id"]), {"status": "rejected"})
    return bool(rows)


async def _check_branch_live(w: Changes, relation_id: str | None, branch: str, bigger: str) -> None:
    """A "branch of" link about to become live (#4471, quests design §6a; `relation_id`: itself,
    left out; None for one not made yet): both ends kept threads, the branch a branch of nothing
    else, and no loop. The one place these rules live, as `_check_led_to_live` is for "led to"."""
    onto = await _load_ontology(w)
    for name in (branch, bigger):
        row = await _entity_row(w, name)
        if row["status"] != CONFIRMED:
            raise MemoryRuleError(LED_TO_CONFIRM)
        if not onto.is_a(row["type"], "thread"):
            raise MemoryRuleError(BRANCH_KINDS)
    live = await _live_led_to(w, skip=relation_id, predicate=threads_mod.BRANCH_OF)
    if (branch, bigger) in live:
        return  # (the same link again: nothing new, as for "led to"; the reviewer on #4471)
    if any(a == branch for a, _ in live):
        raise MemoryRuleError(BRANCH_ONE)
    if threads_mod.would_loop(live, branch, bigger):
        raise MemoryRuleError(BRANCH_LOOP)


def _live_branch_link(link: Relation) -> bool:
    return (
        link.predicate == threads_mod.BRANCH_OF
        and link.status == CONFIRMED
        and link.to_session_at is None
    )


def _live_led_to_link(link: Relation) -> bool:
    return (
        link.predicate == threads_mod.LED_TO
        and link.status == CONFIRMED
        and link.to_session_at is None
    )


async def _refuse_branch_merge(
    w: Changes,
    keep_id: str,
    gone_id: str,
    gone_rows: Sequence[Mapping[str, Any]],
    state: Mapping[str, Relation],
) -> None:
    """(#4471, quests design §6a) Moving the other thread's "branch of" links onto the kept one
    must not give it two bigger threads or make a loop of branches. Refused before anything is
    written, and the DM decides which link goes; what was so before this merge doesn't block it.
    Reads nothing more when neither has a branch link."""
    if not any(r["predicate"] == threads_mod.BRANCH_OF for r in gone_rows) and not any(
        _live_branch_link(f) and keep_id in (f.subject_id, f.object_id) for f in state.values()
    ):
        return
    pairs = await _live_led_to(w, predicate=threads_mod.BRANCH_OF)
    moved = [(keep_id if a == gone_id else a, keep_id if b == gone_id else b) for a, b in pairs]
    moved = [(a, b) for a, b in moved if a != b]
    bigger = {b for a, b in moved if a == keep_id}
    already = any(len({b for a, b in pairs if a == n}) > 1 for n in (keep_id, gone_id))
    looped = threads_mod.loops_through(moved, keep_id) and not (
        threads_mod.loops_through(pairs, keep_id) or threads_mod.loops_through(pairs, gone_id)
    )
    if (len(bigger) > 1 and not already) or looped:
        raise MemoryRuleError(MERGE_BRANCH)


async def _refuse_led_to_loop(
    w: Changes,
    keep_id: str,
    gone_id: str,
    gone_rows: Sequence[Mapping[str, Any]],
    state: Mapping[str, Relation],
) -> None:
    """Moving the other entry's links onto the kept one can join two ends of a chain (A led to X,
    X led to B, and A is B). Such a merge is refused before anything is written, and the DM decides
    which link goes (#2673). A loop that was there before is not this merge's doing and does not
    block it. Only when both entries have a live "led to" link can a merge make a loop, so
    a merge of anything else reads nothing more (it stays within its statement budget, #164)."""
    gone_has = any(
        r["predicate"] == threads_mod.LED_TO
        and r["status"] == CONFIRMED
        and r["to_session_at"] is None
        for r in gone_rows
    )
    keep_has = any(
        _live_led_to_link(f) and keep_id in (f.subject_id, f.object_id) for f in state.values()
    )
    if not (gone_has and keep_has):
        return
    pairs = await _live_led_to(w)
    moved = [(keep_id if a == gone_id else a, keep_id if b == gone_id else b) for a, b in pairs]
    moved = [(a, b) for a, b in moved if a != b]  # (a link to itself says nothing any more)
    if threads_mod.loops_through(moved, keep_id) and not (
        threads_mod.loops_through(pairs, keep_id) or threads_mod.loops_through(pairs, gone_id)
    ):
        raise MemoryRuleError(MERGE_LED_TO_LOOP)


async def _move_relations(
    w: Changes, keep_id: str, gone_id: str, *, join: bool = False, via: str | None = None
) -> bool:
    """The other entry's facts move over. Returns whether a companion link (`travels_with`) was
    among them, so the caller re-checks its ends only then (#3176). They're checked one by one,
    in the same order as before, against an in-memory copy of every fact they could clash with
    (so the same duplicates are folded and the same problems flagged); the moves themselves are
    then written in one statement (#164)."""
    onto = await _load_ontology(w)
    rows = await w.select(  # oldest first, so the same merge always folds the same way
        RELATIONS,
        " AND (subject_id = %s OR object_id = %s) ORDER BY created_at, id",
        [gone_id, gone_id],
    )
    if not rows:
        return False
    companions = any(r["predicate"] == TRAVELS_WITH for r in rows)
    ends = {keep_id, gone_id} | {r["subject_id"] for r in rows} | {r["object_id"] for r in rows}
    state = {r.id: r for r in await _relations_touching(w, *ends)}  # as the walk sees them
    await _refuse_led_to_loop(w, keep_id, gone_id, rows, state)
    await _refuse_branch_merge(w, keep_id, gone_id, rows, state)  # (#4471)
    # Which facts touch each entry, kept up to date as facts move or go, so each fact
    # is checked against its neighbours only (not every fact in `state`), in `state`'s
    # order so the same twin is found as before (#342 review).
    order = {fact_id: n for n, fact_id in enumerate(state)}
    touching: dict[str, set[str]] = {}
    for fact in state.values():
        for end in (fact.subject_id, fact.object_id):
            touching.setdefault(end, set()).add(fact.id)

    def forget(fact: Relation) -> None:
        for end in (fact.subject_id, fact.object_id):
            touching.get(end, set()).discard(fact.id)

    entities = {e["id"]: e for e in await w.select(ENTITIES, " AND id = ANY(%s)", [sorted(ends)])}
    moves: dict[str, dict[str, Any]] = {}
    gone_rows: list[str] = []  # removed: said nothing, or the same as another fact
    folded: dict[str, str] = {}  # a removed fact's id → the twin that stands for it
    upgrades: list[tuple[str, dict[str, Any]]] = []
    to_check: list[tuple[Relation, list[Relation]]] = []
    for row in rows:
        subject = keep_id if row["subject_id"] == gone_id else row["subject_id"]
        obj = keep_id if row["object_id"] == gone_id else row["object_id"]
        if subject == obj:  # "Bell is an ally of Belleros" says nothing any more
            gone_rows.append(row["id"])
            dropped = state.pop(row["id"], None)
            if dropped is not None:
                forget(dropped)
            continue
        pred = onto.predicates.get(row["predicate"])
        if pred is not None:
            subject, obj = ordered(
                pred, subject, obj, str(row["detail"]), bool(row["directional"]),
                row.get("both_ways"),  # (the DM's direction stays as it was, #4154)
                str(row.get("route_state") or ""),  # (and a journey's, #4173 slice 6d)
            )  # fmt: skip
        # (a join moves a connection AND makes it secret in this one update: a second update of
        # the same row would make the Undo refuse, and the unnamed end still keeps the flag sync
        # from treating it as shown)
        # (and the secret other name it came through, so the players' views can keep the fact on
        # that name: #3037)
        moves[row["id"]] = {
            "subject_id": subject, "object_id": obj,
            **({"secret": True, "via_alias_id": via} if join else {}),
        }  # fmt: skip
        forget(state[row["id"]])
        moved = dataclasses.replace(
            state[row["id"]],
            subject_id=subject,
            object_id=obj,
            secret=True if join else state[row["id"]].secret,
        )
        state[row["id"]] = moved
        for end in (subject, obj):
            touching.setdefault(end, set()).add(moved.id)
        near = (touching.get(subject, set()) | touching.get(obj, set())) - {moved.id}
        others = [state[fact_id] for fact_id in sorted(near, key=order.__getitem__)]
        twin = duplicate_of(moved, others)
        if twin is not None:  # both said the same: keep one, with the stronger status
            # (a join's moved fact is secret, but its twin keeps its own flag)
            upgrade = _upgrade(
                _relation_row(twin),
                moved.status,
                moved.secret and not join,
                DM,
                moved.source,
            )
            if moved.directional and not twin.directional:  # the one with a direction wins (#2457)
                upgrade = {
                    **upgrade, "directional": True, "subject_id": moved.subject_id,
                    "object_id": moved.object_id,
                }  # fmt: skip
            if knows_rank(moved.knows_how) > knows_rank(twin.knows_how):  # (#3881: only up)
                upgrade = {**upgrade, "knows_how": moved.knows_how}
            if twin.assumed and not moved.assumed and moved.status == CONFIRMED:
                # (the DM's stated fact folded into DMbot's guess of it: the fact wins, and what
                # the players were shown stays shown, #4173 slice 3)
                upgrade = {**upgrade, "assumed": False}
                if twin.unrevealed and not moved.unrevealed:
                    upgrade["unrevealed"] = False
            if twin.predicate == route_words.ROUTE_TO:  # the DM's length over DMbot's read (#4255)
                length = _merged_length(_relation_row(twin), _relation_row(moved))
                if length != _length_of(_relation_row(twin)):
                    upgrade = {**upgrade, **length}
            gone_rows.append(moved.id)
            folded[moved.id] = twin.id
            forget(moved)
            del state[moved.id]
            if upgrade:
                upgrades.append((twin.id, upgrade))
                state[twin.id] = _relation({**_relation_row(twin), **upgrade})
            continue
        if pred is not None and moved.status != REJECTED and not moved.assumed:
            to_check.append((moved, others))  # (an assumed one is never flagged: #4173)
    await w.update_rows(RELATIONS, moves)
    # (the bulk write skips the flag hooks, and the players' points of view must not carry a
    # connection over to ends it was not known about: #3073)
    if not join:  # (a join keeps whoever knew it: the gate shows it under the other name, #3037)
        by_row = {r["id"]: r for r in rows}
        await knowers.forget_moved(
            w,
            [
                (by_row[i], {**by_row[i], **change})
                for i, change in moves.items()
                if i not in gone_rows
            ],
            entities,
        )
    if join:  # the bulk write does not revoke what The party believed: do it for the secret ones
        for moved_id in moves:
            if moved_id not in gone_rows:
                moved_row = await w.get(RELATIONS, moved_id)
                if moved_row is not None:
                    await beliefs.follow(w, moved_row)
    # Flags before removals, as the old walk did: a flag can point at a fact removed
    # later in the walk, and removing that fact removes its flags too.
    extra = await states.load_extras(w, onto, [moved for moved, _ in to_check])
    for moved, others in to_check:
        subject, obj = (entities.get(e) for e in (moved.subject_id, moved.object_id))
        if subject is None or obj is None or {subject["status"], obj["status"]} - set(LIVE):
            raise MemoryRuleError(NOT_FOUND)  # the far end was rejected or merged away
        await _flag_problems(w, onto, moved, subject["type"], obj["type"], others, extra)
    for twin_id, upgrade in upgrades:
        await w.update(RELATIONS, twin_id, upgrade)
    by_id = {r["id"]: r for r in rows}
    for relation_id in gone_rows:
        if relation_id in folded:  # what was believed of the folded fact is believed of its twin
            twin_row = await w.get(RELATIONS, folded[relation_id])
            # Whether the players were shown each fact is decided by its ENDS alone (a secret
            # fact between two shown entries is still one the DM can hand to a character).
            was_shown = knowers.ends_shown(entities, by_id[relation_id])
            twin_shown = twin_row is not None and knowers.ends_shown(entities, twin_row)
            # A plain merge never hands a player character a belief in a twin the players were not
            # shown (the folded fact was shown, its twin is not); every other point of view's
            # belief and the DM's pin are still carried. A join copies nothing (the twin keeps its
            # own flag and what is believed of it). Logged, so Undo is the batch.
            hide_from_players = not join and was_shown and not twin_shown
            await beliefs.carry(
                w,
                by_id[relation_id],
                folded[relation_id],
                copy_beliefs=not join,
                skip_players=hide_from_players,
            )
            if not hide_from_players:
                # whoever knew the folded fact knows its twin: nothing is lost (a join keeps
                # whoever knew; two facts that say the same to the same people, or that were both
                # kept from the players, keep the DM's own list). Only a fact the players were
                # shown, folding into one they were not, hands over nothing.
                await knowers.move_rows(w, "relation_id", relation_id, folded[relation_id])
            # a road's condition goes to its twin too (#4258), as its length does
            await map_fact_store.move_road(w, relation_id, folded[relation_id])
        await _delete_relation(w, relation_id)
    # A place that now has a stated parent keeps no assumed one (#4173 slice 3: a merge of a place
    # with a guess and one with a stated parent)
    if any(r["predicate"] == NESTS and r["subject_id"] == gone_id for r in rows):
        keep_type = (await _entity_row(w, keep_id))["type"]
        stated = await w.select(
            RELATIONS,
            " AND subject_id = %s AND predicate = %s AND NOT assumed AND status = %s"
            " AND to_session_at IS NULL",
            [keep_id, NESTS, CONFIRMED],
        )
        if stated:
            await _replace_assumed(w, keep_id, {keep_id: keep_type})

    return companions


def _kind_term(offer: kind_offers.Offer) -> PredicateTerm:
    """The campaign kind the offered words would become: the words forward, and
    "is linked (“…”) to" back (no reverse words are invented)."""
    from dmbot.memory.claims import _phrase

    return PredicateTerm(
        key=_phrase(offer.words)[:40].strip("_"),
        label=offer.words,
        description=f"The table's own words for a tie: {offer.words}.",
        subject_types=offer.subject_types,
        object_types=offer.object_types,
        core=False,
        inverse_label=f"is linked (“{offer.words}”) to",
    )


def _kind_problem(onto: Ontology, offer: kind_offers.Offer) -> str | None:
    """Why these words cannot become a kind (the same checks a new kind passes), or None. An offer
    the DM's Yes would only be refused is never made."""
    if len(offer.words) > LABEL_MAX:
        return "Those words are too long to be a kind of connection."
    term = _kind_term(offer)
    if term.key.replace("_", " ") != kind_offers.fold(offer.words):
        # (a kind reads by its key, which keeps letters and digits only: words with a mark in
        # them, "Veil's oath", would read differently on the cards than the DM saw)
        return "Those words have marks in them that a kind of connection can't keep."
    try:
        onto.check_new_term(
            term.key, term.label, term.description, [offer.words], "The same words were kept."
        )
        onto.check_new_predicate(term)
    except MemoryRuleError as exc:
        return str(exc)
    return None


async def _covered_words(scope: Scope, onto: Ontology) -> set[str]:
    """The folded catch-all words a kind already means ("is a member of"): never offered."""
    from dmbot.memory.claims import resolve_relationship

    rows = await scope.select(
        RELATIONS,
        " AND predicate = %s AND status = %s AND to_session_at IS NULL AND detail <> ''",
        [FALLBACK_PREDICATE, CONFIRMED],
    )
    return {
        kind_offers.fold(str(r["detail"]))
        for r in rows
        if resolve_relationship(onto, str(r["detail"])) is not None
    }


async def _insert_predicate(
    w: Changes,
    term: PredicateTerm,
    examples: Sequence[str],
    reason: str,
    session_started_at: int | None,
) -> Written[PredicateTerm]:
    """Make a campaign's own kind of connection, checked by the rules on new terms."""
    onto = await _load_ontology(w)
    onto.check_new_term(term.key, term.label, term.description, examples, reason)
    onto.check_new_predicate(term)
    await _check_growth(w, session_started_at)
    row = await w.insert(
        PREDICATES,
        {
            "key": term.key,
            "parent": term.parent,
            "label": term.label.strip(),
            "description": term.description.strip(),
            "examples": [e.strip() for e in examples],
            "reason": reason.strip(),
            "subject_types": list(term.subject_types),
            "object_types": list(term.object_types),
            "is_symmetric": term.symmetric,
            "max_per_subject": term.max_per_subject,
            "conflicts_with": list(term.conflicts_with),
            "status": ACTIVE,
            "replaced_by": None,
            "created_at": w.now,
            "covers": list(term.covers),
            "not_this": encode_not_this(term.not_this),
            "inverse_label": term.inverse_label,
            "synonyms": list(term.synonyms),
            "version": 1,
        },
    )
    return Written(_predicate_term(row), w.batch)


async def _check_growth(w: Changes, session_started_at: int | None) -> None:
    if session_started_at is None:
        return
    cur = await w.conn.execute(
        "SELECT (SELECT count(*) FROM memory_types WHERE guild_id = %s AND campaign_id = %s"
        " AND created_at >= %s) + (SELECT count(*) FROM memory_predicates"
        " WHERE guild_id = %s AND campaign_id = %s AND created_at >= %s) AS n",
        (*w.ids, session_started_at, *w.ids, session_started_at),
    )
    row = await cur.fetchone()
    if row is not None and row["n"] >= MAX_NEW_TERMS_PER_SESSION:
        raise MemoryRuleError("Enough new kinds of things for one session; review them first.")


async def isolated_rows_in(
    scope: Scope,
) -> tuple[list[isolated_mod.Entry], list[isolated_mod.Link]]:
    """Every live character and group, and every link between two of them that is kept or
    waiting (never a guess connection, #2412), as the graph clean-up's rule takes them (#3740).
    Only the columns the rule reads: a lore campaign can hold thousands of entries, and the scene
    sweep calls this on each card open.
    Inside the caller's scope, so the sweep decides and deletes in one transaction."""
    cur = await scope.conn.execute(
        "SELECT id, type, status, unnamed, role, party FROM memory_entities"
        " WHERE guild_id = %s AND campaign_id = %s AND type IN ('character', 'faction')"
        " AND status IN ('proposed', 'confirmed') AND merged_into IS NULL",
        scope.ids,
    )
    rows = await cur.fetchall()
    ids = [str(r["id"]) for r in rows]
    cur = await scope.conn.execute(
        "SELECT id, subject_id, object_id, predicate, status FROM memory_relations"
        " WHERE guild_id = %s AND campaign_id = %s AND status IN ('proposed', 'confirmed')"
        " AND NOT (status = 'proposed' AND secret AND source = 'extractor')"  # (a guess, #2412)
        " AND subject_id = ANY(%s::text[]) AND object_id = ANY(%s::text[])",
        (*scope.ids, ids, ids),
    )
    links = await cur.fetchall()
    entries = [
        isolated_mod.Entry(
            str(r["id"]), str(r["type"]), str(r["status"]), bool(r["unnamed"]),
            r["role"] == PLAYER_CHARACTER, bool(r["party"]),
        )
        for r in rows
    ]  # fmt: skip
    return entries, [
        isolated_mod.Link(
            str(r["id"]), str(r["subject_id"]), str(r["object_id"]), str(r["predicate"]),
            str(r["status"]),
        )
        for r in links
    ]  # fmt: skip


MET_NAME_TAKEN = "That name is already in your campaign. If they're the same, use Same as…."
MET_NAME_WAITING = (
    "That name is waiting in 📝 Check new names. Check it there first, then use Same as…."
)
MET_BAD_NAME = "Type the name as it's spelled."
MET_GONE = "That one isn't on the list any more."
MET_NO_ENTRY = "That name isn't one DMbot can match them to. Pick a person or group in your names."
MET_JOIN_TYPES = frozenset({"character", "faction"})  # (importance is about people and groups)


@dataclasses.dataclass(frozen=True, slots=True)
class MetOwner:
    """An entry that already goes by a name the DM typed for a met being (#4045)."""

    id: str
    name: str
    confirmed: bool
    joinable: bool  # a confirmed person or group: "Same as…" can match them to it


def met_joinable(row: Mapping[str, Any]) -> bool:
    """Whether a met being can be joined to this entry (#4045): a live, confirmed person or group
    with a name. One rule for Discord's Same as…, the website and the store. Pure."""
    return (
        row["status"] == CONFIRMED
        and row["merged_into"] is None
        and row["type"] in MET_JOIN_TYPES
        and not row.get("unnamed")
    )


async def met_name_owners(w: Scope, name: str) -> list[dict[str, Any]]:
    """The live entries (waiting or confirmed, never a player or the DM) that already go by this
    name, as their main name or another name that is not turned down (#4045): what "taken" means
    for a met being, the one rule for the store and the list. Empty when the name is free."""
    key = name_key(name)
    found: dict[str, dict[str, Any]] = {}
    for entity in await w.select(
        ENTITIES, " AND status IN ('proposed', 'confirmed') AND type <> %s", [PERSON]
    ):
        if name_key(str(entity["name"])) == key:
            found[str(entity["id"])] = dict(entity)
    for alias in await w.select(ALIASES, " AND key = %s AND status <> 'rejected'", [key]):
        owner = await w.get(ENTITIES, str(alias["entity_id"]), lock=False)
        if owner is not None and owner["status"] in LIVE and owner["type"] != PERSON:
            found.setdefault(str(owner["id"]), dict(owner))
    return list(found.values())


async def met_name_owner(w: Scope, name: str) -> dict[str, Any] | None:
    """The first of `met_name_owners`, a waiting one before a confirmed one (a waiting one is what
    the DM must deal with first), or None."""
    owners = await met_name_owners(w, name)
    owners.sort(key=lambda r: r["status"] == CONFIRMED)
    return owners[0] if owners else None


async def _met_row(w: Changes, met_id: str, opted_in: Collection[int]) -> dict[str, Any]:
    """The list's row, locked for this write (#4045); `MET_GONE` when it was named, joined or
    removed meanwhile (a second press, or the website), or when it cites someone who is not
    recorded now (the consent re-check at the moment of use; `_purge_met` deleted such rows just
    before, so this only guards the moment between the two)."""
    cur = await w.conn.execute(
        "SELECT id, what, count, session_started_at, line_ms, speaker_ids FROM memory_met"
        " WHERE guild_id = %s AND campaign_id = %s AND id = %s FOR UPDATE",
        (*w.ids, met_id),
    )
    row = await cur.fetchone()
    if row is None:
        raise MemoryRuleError(MET_GONE)
    if not set(int(u) for u in row["speaker_ids"]) <= set(opted_in):
        raise MemoryRuleError(MET_GONE)
    return dict(row)


def _met_description(what: str, count: int) -> str:
    """The new entry's note: what the DM called them when met, and how many. Pure."""
    many = "" if count == 1 else (" (several)" if count == 0 else f" ({count})")
    return f"Met in play: {what}{many}"[:DESCRIPTION_MAX]


async def _met_done(
    w: Changes, row: Mapping[str, Any], entity_id: str, *, rank_always: bool
) -> None:
    """The rank-0 row (`met_in_play`) and the list row's delete, in the caller's write (#4045):
    one transaction with the entry, so a failure leaves the list as it was. With `rank_always`
    False (a join), an entry that already has an assessment keeps it, read over every name merged
    into it (ranks are read by merged group, so a twin's rank is the entry's)."""
    has_rank = False
    if not rank_always:
        cur = await w.conn.execute(
            "WITH RECURSIVE grp(id) AS ("
            " SELECT %s::text"
            " UNION SELECT e.id FROM memory_entities e JOIN grp ON e.merged_into = grp.id"
            " WHERE e.guild_id = %s AND e.campaign_id = %s)"
            " SELECT 1 FROM memory_importance WHERE guild_id = %s AND campaign_id = %s"
            " AND entity_id IN (SELECT id FROM grp) LIMIT 1",
            (entity_id, *w.ids, *w.ids),
        )
        has_rank = await cur.fetchone() is not None
    if not has_rank:
        await w.conn.execute(
            "INSERT INTO memory_importance (guild_id, campaign_id, entity_id, rank, reason, source,"
            " session_started_at, lines, recorded_at) VALUES (%s, %s, %s, 0, %s, 'rule', %s,"
            " '{}', %s)",
            (*w.ids, entity_id, MET_IN_PLAY, row["session_started_at"], w.now),
        )
    await w.conn.execute(
        "DELETE FROM memory_met WHERE guild_id = %s AND campaign_id = %s AND id = %s",
        (*w.ids, row["id"]),
    )


async def _make_entity(
    w: Any,
    *,
    type: str,
    name: str,
    source: str,
    status: str,
    description: str,
    played_by: int | None,
    role: str | None,
    hidden_from_players: bool,
    session_started_at: int | None,
    described: str | None = None,
) -> Any:
    """The writes that make a new entry (and its first alias), inside the caller's write: shared by
    `add_entity` and `link_new_event` so an entry and what hangs on it can be one change."""
    await _check_player(w, played_by)
    onto = await _load_ontology(w)
    onto.active_type(type)
    _check_role(onto, type, role, played_by)
    row = await w.insert(
        ENTITIES,
        {
            "id": new_id(),
            "type": type,
            "name": name,
            "description": description.strip(),
            # (#5333: the DM's own words; any other maker's are DMbot's fixed words, unknown)
            **dfrom.columns(dfrom.BY_DM if source == DM else None),
            "status": status,
            "merged_into": None,
            "source": source,
            "created_at": w.now,
            "played_by": played_by,
            "role": role,
            "needs_look": False,
            "unique_item": None,
            "hidden_from_players": hidden_from_players,
            "described": described,
        },
    )
    await w.insert(ALIASES, _new_alias(w, row["id"], name, "full", status, False, None))
    if session_started_at is not None:
        await record_name_session(w, str(row["id"]), session_started_at)
    if role == PLAYER_CHARACTER and played_by is not None:
        await _sync_plays(w, row["id"])
    if status == CONFIRMED:  # (added already kept: a map's pin with its name, #4670)
        await _rematch_pins(w, str(row["id"]))
    return row
