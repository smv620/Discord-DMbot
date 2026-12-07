"""Row access for campaign memory, and the change log that makes every write undoable.

`Scope` reads one campaign's rows; `Changes` also writes them, logging every row with
its before and after values under one batch number. `undo_batch` reverses a batch.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, LiteralString

from psycopg import errors, sql
from psycopg.types.json import Jsonb

from dmbot.db import Conn
from dmbot.memory import description_from as dfrom
from dmbot.memory import merge_restore
from dmbot.memory.models import THREAD_TYPES, MemoryRuleError, TooLateToUndo, new_id
from dmbot.memory.ontology import MIGRATED_KINDS, god_is_an_npc
from dmbot.pictures.store import _lock as pictures_lock

NOT_FOUND = "DMbot doesn't remember that any more."
# The columns whose change could let a player know a DM-only connection (#4624: a clue's tie to
# a thread): `Changes._dm_only_check` reads only when one of them changes
_DM_ONLY_COLUMNS: dict[str, frozenset[str]] = {
    "memory_relations": frozenset({"predicate", "secret"}),
    "memory_knowers": frozenset({"relation_id", "perspective_id", "confidence"}),
    "memory_beliefs": frozenset({"relation_id", "perspective_id", "confidence"}),
}
ALREADY_UNDONE = "That was already undone."
CHANGED_SINCE = "That was changed again since, so it can't be undone on its own."
MAP_PICTURE_GONE = "Not undone: that map's picture was deleted since."


@dataclass(frozen=True, slots=True)
class Table:
    name: str
    key: str  # the column identifying a row within a campaign
    columns: tuple[str, ...]  # excluding guild_id and campaign_id
    # False: kept out of the change log, so Undo can't reach it (the extractor's claims are
    # answered once; a fact written from one is undone as a fact, not by flipping the claim).
    logged: bool = True
    # A column added later: a row built without it gets this (code that predates the column
    # keeps working, and no other column is ever filled in silently).
    defaults: Mapping[str, Any] = field(default_factory=dict, hash=False, compare=False)


def _cell(table: Table, row: Mapping[str, Any], column: str) -> Any:
    """A row's value for a column, or the column's default when it was added after the code that
    built the row."""
    if column in row or column not in table.defaults:
        return row[column]
    return table.defaults[column]


TYPES = Table(
    "memory_types",
    "key",
    ("key", "parent", "label", "description", "examples", "reason", "status", "replaced_by",
     "created_at"),
)  # fmt: skip
PREDICATES = Table(
    "memory_predicates",
    "key",
    ("key", "parent", "label", "description", "examples", "reason", "subject_types",
     "object_types", "is_symmetric", "max_per_subject", "conflicts_with", "status",
     "replaced_by", "created_at", "covers", "not_this", "inverse_label", "synonyms",
     "version", "from_set"),
    defaults={"from_set": None},  # the set a relationship was borrowed from (#1456), if any
)  # fmt: skip
ENTITIES = Table(
    "memory_entities",
    "id",
    (
        "id",
        "type",
        "name",
        "description",
        "status",
        "merged_into",
        "source",
        "created_at",
        "played_by",
        "role",
        "needs_look",
        "unique_item",
        "audience_limited",
        "party",
        "hidden_from_players",
        "made_before_name_gate",
        "manipulated_by",
        "unnamed",
        "unnamed_anchor",
        "unnamed_role",
        "unnamed_what",
        "players_text",
        "place_level",
        "place_level_from",
        "setting",
        "setting_from",
        "form",
        "form_from",
        "length_words",
        "length_amount",
        "length_unit",
        "length_approx",
        "length_from",
        "described",
        "description_from",  # where the description's words came from (#5333)
        "description_upload_kind",
        "description_speakers",
    ),
    # a clue's switch (#1649), the party, "players don't know this one yet" (#2321); a row written
    # now is after the pronoun gate (#2358)
    defaults={
        "audience_limited": False,
        "party": False,
        "hidden_from_players": False,
        "made_before_name_gate": False,
        "manipulated_by": None,  # the evidence this one faked (#2409)
        # a person the story describes but never names (#2790); a row written now is a named one
        "unnamed": False,
        "described": None,  # a description, not a name (#5173): set only where it is made
        "unnamed_anchor": None,
        "unnamed_role": None,
        "unnamed_what": None,
        "players_text": None,  # the players' line (#2967): none until the DM writes one
        "place_level": None,  # how big a place is: nobody knows until said (#4173)
        "place_level_from": None,  # ... and who said it: DMbot read it, or the DM
        "setting": False,  # the campaign's setting (#4173): one place at most
        "setting_from": None,  # ... and who said it (#4173 slice 2b)
        "form": None,  # an area, until said to be water or a route (#4173 slice 6a)
        "form_from": None,  # ... and who said it
        # a route's stated length (#4255): none until a source or the DM gives one
        "length_words": None,
        "length_amount": None,
        "length_unit": None,
        "length_approx": False,
        "length_from": None,
        # where the description's words came from (#5333): unknown until a writer says
        "description_from": None,
        "description_upload_kind": None,
        "description_speakers": None,
    },
)
# What a being or thing is now, with the history of what it was (#1267): one current row for
# each entry, a new condition closes it.
STATES = Table(
    "memory_states",
    "id",
    ("id", "entity_id", "condition", "from_session_at", "source", "created_at", "closed_at"),
)
# What the story extractor read out of a session, waiting for the DM (#1297): text only, no
# links to entries, because a claim names things the memory may not know yet. `fact_id` is not a
# database link: the fact it became lives in one of two tables (relationships or states) and can
# be undone or deleted later, so it is a pointer to follow while the fact is still there.
CLAIMS = Table(
    "memory_claims",
    "id",
    ("id", "subject", "relationship", "object", "details", "how", "lines", "speaker_ids",
     "source", "prompt_version", "model", "status", "reason", "session_started_at",
     "created_at", "decided_at", "fact_id", "reading", "subject_picked", "object_picked",
     "when_said", "when_seen", "learned_game_time"),
    logged=False,
    # a claim that is a belief for the DM to place (#2412); the entries the DM picked for a name
    # that could mean two (#3238); the reader's words for when it happened, and whether the table
    # saw it (#5362, written from slice 3 of docs/design/fact_times.md); for a visit, the game
    # minute the table learned it, stored at filing for the website (#5424; None: not known)
    defaults={
        "reading": None, "subject_picked": None, "object_picked": None, "when_said": "",
        "when_seen": False, "learned_game_time": None,
    },
)  # fmt: skip
# A character's links to the rules (#1034): species, creature type, stat block, class,
# background.
RULE_LINKS = Table(
    "memory_rule_links",
    "id",
    ("id", "entity_id", "kind", "rules_source", "name", "edition", "known", "created_at"),
)
# The languages a character knows from the story (#4229), beside the sheets: never in the graph.
STORY_LANGUAGES = Table(
    "memory_story_languages",
    "id",
    ("id", "entity_id", "name", "name_key", "srd", "given_by", "created_at"),
)
# The campaign's named cultures (#4257 slice 3b, #4229's catalogue), beside the graph: never an
# entry. A place's culture row may point at one (`MAP_FACTS.culture_id`).
CULTURES = Table(
    "memory_cultures",
    "id",
    ("id", "name", "name_key", "lineage", "status", "source", "created_at"),
)
# A place's land, climate and who rules it (#4256, MapBot layers slice 2), beside the graph: a
# layer row never says one place is in, next to or reachable from another (design §13.2).
MAP_FACTS = Table(
    "memory_map_facts",
    "id",
    ("id", "entity_id", "layer", "value", "words", "faction_id", "how", "part",
     "from_session_at", "to_session_at", "from_game_time", "to_game_time", "status", "source",
     "also_text", "table_knows", "created_at", "culture_id", "relation_id", "map_id"),
    # (a named culture, #4257 slice 3b; a road's condition on a known `route_to`, #4258; the map
    # a row rests on, #4259 slice 8b, so a map's removal and its Undo carry it)
    defaults={"culture_id": None, "relation_id": None, "map_id": None},
)  # fmt: skip
# One map: a kept picture DMbot knows is a map (#4344, MapBot layers slice 3a). It is in the log so
# that each DM action on a map (keep, yes or no to using it, show to the table, remove) is one Undo
# (#4346, design rule 8). Only the store in `maps/store.py` writes it, through `Changes`; the one
# exception is the close-read sweep's own marks (`close_read_at`, `close_read_tries`, #4349),
# housekeeping that is no DM action and so not among the columns below.
MAPS = Table(
    "campaign_maps",
    "id",
    ("id", "picture_id", "title", "covers", "kind", "width", "height", "scale_value",
     "scale_unit", "scale_from", "grid_kind", "grid_cell_px", "grid_cell_distance", "north_angle",
     "north_from", "audience", "came_from", "import_tool", "right_by", "right_at", "use_ok",
     "use_by", "use_at", "as_of", "replaces", "created_at", "grid_from"),
    defaults={"grid_from": None},  # (0530: a change logged before it had none)
)  # fmt: skip
# One thing marked on one map (#4670, MapBot slice 4a; 0530): a pin, path or area, at most one
# target. Logged, so a DM's pin and a map's removal undo; housekeeping (`pins_read_at`) is not here.
MAP_FEATURES = Table(
    "map_features",
    "id",
    ("id", "map_id", "shape", "points", "place_id", "relation_id", "fact_id", "label", "status",
     "source", "created_at"),
)  # fmt: skip
# The parts of a story thread (#4471, quests slice 2; design `docs/design/quests.md` §4):
# objectives, complications, rewards promised and given, help and time limits, beside the thread.
THREAD_PARTS = Table(
    "memory_thread_parts",
    "id",
    ("id", "thread_id", "first_id", "kind", "words", "state", "under_id", "who_id", "about_id",
     "amount", "unit", "position", "due", "terms", "limit_kind", "due_minute", "due_from",
     "from_session_at", "to_session_at", "from_game_time", "to_game_time", "status", "source",
     "table_knows", "created_at"),
)  # fmt: skip
# A player character's sheet (#723): not in the undo log, but read and backed up like
# the rest of the campaign's memory.
SHEETS = Table(
    "character_sheets",
    "entity_id",
    ("entity_id", "url", "sheet", "source", "fetched_at", "player_id"),
)
ALIASES = Table(
    "memory_aliases",
    "id",
    ("id", "entity_id", "text", "key", "kind", "used_by", "secret", "status", "sound_codes",
     "source", "created_at", "said_as"),
    defaults={"said_as": None},
)  # fmt: skip
MENTIONS = Table(
    "memory_mentions",
    "id",
    ("id", "entity_id", "session_started_at", "line_ref", "span_start", "span_end",
     "confidence", "method", "created_at"),
)  # fmt: skip
RELATIONS = Table(
    "memory_relations",
    "id",
    ("id", "subject_id", "predicate", "object_id", "detail", "confidence", "status", "source",
     "mention_ids", "from_session_at", "to_session_at", "from_game_time", "to_game_time",
     "secret", "created_at", "definition_version", "unrevealed", "directional", "decided",
     "via_alias_id", "knows_how", "end_reason", "both_ways", "assumed", "route_state",
     "length_words", "length_amount", "length_unit", "length_approx", "length_from",
     "hand_over", "hand_over_from", "when_words", "when_earliest", "when_latest", "when_from",
     "when_in", "learned_game_time"),
    # unrevealed: held back from the players until said at the table (#2404). directional: an
    # older row's role has no direction (#2457). knows_how: the story didn't say (#3881).
    # end_reason: an end from before #4115 has none. both_ways: its kind's default (#4154).
    # assumed: stated, the only kind before #4173 slice 3. route_state: known (#4173 slice 6d)
    defaults={
        "unrevealed": False, "directional": False, "decided": None, "via_alias_id": None,
        "knows_how": "", "end_reason": None, "both_ways": None, "assumed": False,
        "route_state": "", "length_words": None, "length_amount": None, "length_unit": None,
        "length_approx": False, "length_from": None,  # (no length before #4255)
        "hand_over": "", "hand_over_from": "",  # (no kept hand-over said how before #4170)
        # (no fact kept when it happened or was learned before #5362)
        "when_words": "", "when_earliest": None, "when_latest": None, "when_from": "",
        "when_in": "", "learned_game_time": None,
    },
)  # fmt: skip
CORRECTIONS = Table(
    "memory_corrections",
    "id",
    ("id", "heard", "heard_key", "entity_id", "action", "source", "created_at"),
)
FLAGS = Table(
    "memory_flags",
    "id",
    ("id", "kind", "relation_id", "other_id", "status", "created_at"),
)
# How a viewer feels about a subject, and how a group or place feels about a whole people (#1655):
# a new one for a pair closes the old, so the history stays.
IMPRESSIONS = Table(
    "memory_impressions",
    "id",
    ("id", "viewer_id", "subject_id", "score", "weight", "source", "from_session_at",
     "created_at", "closed_at"),
)  # fmt: skip
ATTITUDES = Table(
    "memory_attitudes",
    "id",
    ("id", "holder_id", "toward_id", "score", "weight", "source", "from_session_at",
     "created_at", "closed_at", "toward_lineage", "toward_culture_id", "status"),
    # (#4229 slice 4: toward a lineage or a named culture instead of an entry; DMbot's reads wait)
    defaults={"toward_lineage": None, "toward_culture_id": None, "status": "confirmed"},
)  # fmt: skip
# Who holds beliefs (The truth, The party, a character) and what each believes of a connection
# (#2409). A belief is never edited: a new row is the new belief, the highest `seq` wins.
# Perspectives are unlogged: The truth and The party are made with the campaign, not by a DM's
# change, so an Undo can never take them away from the beliefs resting on them.
PERSPECTIVES = Table(
    "memory_perspectives", "id", ("id", "kind", "entity_id", "created_at"), logged=False
)
# Which characters know an other name the DM keeps from the table (#2935): one row for each (name,
# character). Logged, so Undo takes a change of who knows back, and an Undo of removing a name
# brings who knew it back with it. Gone with its name or its character by the database.
ALIAS_KNOWERS = Table(
    "memory_alias_knowers", "id", ("id", "alias_id", "perspective_id", "created_at")
)
# Which character was told that a secret other name is an entry (#3089): one row for each (name,
# character). Logged, so Undo takes a telling back, and carried in backups. Gone with its name or
# its character by the database.
TOLD = Table("memory_told", "id", ("id", "alias_id", "character_id", "added_entry", "created_at"))
# Who knows each statement (#2995; STORY_MEMORY §9b): one row for each (statement, character), the
# statement being an entry, a state, a connection or an other name (one column set). Logged, so Undo
# takes a change of who knows back, and an Undo of removing a statement brings who knew it back.
KNOWERS = Table(
    "memory_knowers",
    "id",
    (
        "id",
        "perspective_id",
        "about_entity_id",
        "state_id",
        "relation_id",
        "alias_id",
        "created_at",
        "confidence",
        "hidden_by",
        "backstory_of",
        "learned_session_at",
        "learned_game_time",
    ),
    # learned_session_at, learned_game_time (0661, #5412): when this character learned it, if
    # not with the table (a catch-up, a join, a kept "who learned what"); None: as the fact says.
    # backstory_of (0556, #4795): the character whose backstory the row came from, else None;
    # the party's copies never pass it to another character.
    # confidence: how sure that character is, 0.0 to 1.0 (0286). hidden_by (0298): the entries
    # whose being hidden from the players put this row to sleep; a row with any is DORMANT, and
    # every reader ignores it (`Scope.select` leaves it out unless asked) until each of them is
    # shown again and it wakes, so the lists a hide closed come back exactly as they were.
    defaults={
        "confidence": 1.0,
        "hidden_by": [],
        "backstory_of": None,
        "learned_session_at": None,
        "learned_game_time": None,
    },
)
BELIEFS = Table(
    "memory_beliefs",
    "id",
    ("id", "perspective_id", "relation_id", "confidence", "status", "session_at",
     "evidence_ids", "seq", "recorded_at", "pinned", "hidden_by", "derived_from", "change_kind",
     "game_time"),
    # pinned: the DM's 📌 100% truth (#2447). hidden_by (0298): on the 0.0 belief that hiding an
    # entry wrote, the entries whose hiding wrote it (the belief before it comes back when each is
    # shown again and the 0.0 is still the newest); empty on every other belief. derived_from and
    # change_kind (0297): the belief this one revises or came from, and how (#3091).
    # game_time (0304): the game minute it was made at, live in a session; None when not known.
    defaults={
        "pinned": False, "hidden_by": [], "derived_from": None, "change_kind": None,
        "game_time": None,
    },
)  # fmt: skip
# What a connection or a belief stands on, one typed link each (#2662): unlogged, because an
# Undo must not bring back a line's reference once the line's words were removed (the link is
# then a placeholder). Deleted with its connection or belief by the database.
EVIDENCE = Table(
    "memory_evidence",
    "id",
    ("id", "relation_id", "belief_id", "kind", "target_id", "session_started_at", "added_at"),
    logged=False,
)
# The DM's word that a book entry and a table entry are one, or are not (#1715).
PLAN_SAME_AS = Table(
    "plan_same_as",
    "id",
    ("id", "plan_id", "document_id", "entity_id", "status", "decided_by", "created_at"),
)
# The chapter the DM says the table is in, for each adventure file (#1731).
PLAN_POSITION = Table(
    "plan_position", "id", ("id", "document_id", "chapter_id", "set_by", "created_at")
)
# The 🤫 questions asked instead of taking knowledge away from the players (#4524, 0510): unlogged
# (an upload's Undo would otherwise fail once the DM answered one), tied to the asking write's
# batch instead, which `MemoryStore.undo` reads.
SECRET_QUESTIONS = Table(
    "secret_questions",
    "id",
    ("id", "kind", "item_table", "item_id", "change", "change_key", "label", "session_id",
     "line_starts", "speaker_ids", "status", "created_at", "batch", "answered_batch"),
    logged=False,
)  # fmt: skip
# Which story thread a table's guess is about (#4655, quests slice 7b; 0529): one row per belief.
# Unlogged, like the evidence links: it is written in the same change as its belief, and an Undo
# that takes the belief back takes the link with it by the database (as it does when the belief or
# the thread goes for any other reason).
GUESS_LINK = "thread_guess"  # its kind among a belief's links carried in the log (#4655)
THREAD_GUESSES = Table(
    "memory_thread_guesses", "id", ("id", "thread_id", "belief_id", "created_at"), logged=False
)
# Which weather the after-session check has already noted for a place (#4748, 0542): ids, a fixed
# word and a time. Unlogged: it is no story fact, so an Undo never touches it; it goes with its
# place or its climate row by the database.
WEATHER_NOTES = Table(
    "memory_weather_notes", "id", ("id", "place_id", "kind", "climate_id", "climate", "created_at"),
    logged=False,
)  # fmt: skip
# One stretch of one player character in the party (#4537, party knowledge slice 2a; 0549): the
# party record. Logged: each is the DM's action (a character made a player character, "Has left the
# party"), so it is one ↩ Undo; it goes with its character by the database.
PARTY_SPANS = Table(
    "memory_party_spans", "id",
    ("id", "entity_id", "from_at", "to_at", "from_minute", "to_minute", "ended", "source",
     "created_at"),
)  # fmt: skip
ALL = (TYPES, PREDICATES, ENTITIES, PARTY_SPANS, ALIASES, MENTIONS, RELATIONS, CORRECTIONS, FLAGS,
       RULE_LINKS,
       STORY_LANGUAGES, CULTURES, MAP_FACTS, MAPS, MAP_FEATURES, THREAD_PARTS,
       STATES, CLAIMS, IMPRESSIONS, ATTITUDES, PLAN_SAME_AS, PLAN_POSITION, PERSPECTIVES,
       BELIEFS, EVIDENCE, THREAD_GUESSES, ALIAS_KNOWERS, KNOWERS, TOLD,
       SECRET_QUESTIONS, WEATHER_NOTES)  # fmt: skip
BY_NAME = {t.name: t for t in ALL}

# The columns whose change can change whether the players are shown a statement (#2995).
_FLAGS = frozenset(
    {"status", "secret", "unrevealed", "hidden_from_players", "audience_limited", "unnamed",
     "entity_id", "subject_id", "object_id", "role", "played_by"}
)  # fmt: skip

# The tables whose flags can make a statement secret or hidden (`public_guard`, #4524).
_GUARDED = frozenset({"memory_entities", "memory_aliases", "memory_relations"})

# The column of `memory_knowers` that names each kind of statement.
_KNOWN_COLUMN: dict[str, str] = {
    "memory_entities": "about_entity_id",
    "memory_states": "state_id",
    "memory_relations": "relation_id",
    "memory_aliases": "alias_id",
}

# What links to a row (table, column, is the column a list), checked before deleting it,
# because the database would otherwise delete those rows too, without logging them.
DEPENDENTS: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "memory_types": (
        ("memory_types", "parent", False),
        ("memory_types", "replaced_by", False),
        ("memory_entities", "type", False),
        ("memory_predicates", "subject_types", True),
        ("memory_predicates", "object_types", True),
    ),
    "memory_predicates": (
        ("memory_predicates", "parent", False),
        ("memory_predicates", "replaced_by", False),
        ("memory_predicates", "conflicts_with", True),
        ("memory_relations", "predicate", False),
    ),
    "memory_entities": (
        ("memory_entities", "merged_into", False),
        ("memory_aliases", "entity_id", False),
        ("memory_aliases", "used_by", False),
        ("memory_mentions", "entity_id", False),
        ("memory_relations", "subject_id", False),
        ("memory_relations", "object_id", False),
        ("memory_corrections", "entity_id", False),
        ("memory_rule_links", "entity_id", False),
        ("memory_story_languages", "entity_id", False),  # (#4229)
        ("memory_map_facts", "entity_id", False),  # a place's facts (#4256)
        ("memory_map_facts", "faction_id", False),  # the group that rules it (#4256)
        ("memory_thread_parts", "thread_id", False),  # a thread's parts (#4471)
        ("memory_thread_parts", "who_id", False),  # who promised, gave or lent it (#4471)
        ("memory_thread_parts", "about_id", False),  # the item or event it names (#4471)
        ("map_features", "place_id", False),  # a map's pin on the place (#4670)
        ("campaign_maps", "covers", False),  # the place a map covers (#4346)
        ("memory_states", "entity_id", False),
        ("memory_impressions", "viewer_id", False),
        ("memory_impressions", "subject_id", False),
        ("memory_attitudes", "holder_id", False),
        ("memory_attitudes", "toward_id", False),
        ("plan_same_as", "entity_id", False),
        ("memory_perspectives", "entity_id", False),
        ("memory_entities", "manipulated_by", False),
        ("memory_entities", "unnamed_anchor", False),
        # (`plan_divergences` is not listed on purpose: it is derived from the plan and the table
        # and unlogged, so it simply goes with the entry and is worked out again when needed.)
    ),
    # (a logged delete of a culture is refused while a row points at it: the database's cascade
    # would delete those rows outside the log)
    "memory_cultures": (
        ("memory_map_facts", "culture_id", False),
        ("memory_attitudes", "toward_culture_id", False),  # (a bias toward it, #4229)
    ),
    "memory_map_facts": (("map_features", "fact_id", False),),  # an area on a map (#4670)
    # (the database would set these to NULL outside the log: #4346)
    "campaign_maps": (
        ("memory_map_facts", "map_id", False),
        ("map_features", "map_id", False),  # its pins (#4670: `_remove` deletes them first)
        ("campaign_maps", "replaces", False),
    ),
    "memory_mentions": (("memory_relations", "mention_ids", True),),
    # a sub-step under its objective, a reward given under its promise (#4471)
    "memory_thread_parts": (("memory_thread_parts", "under_id", False),),
    "memory_relations": (
        ("memory_flags", "relation_id", False),
        ("memory_flags", "other_id", False),
        ("memory_beliefs", "relation_id", False),
        # (a road's condition, #4258: outside an Undo the store deletes it first, logged; an Undo
        # that would delete the road is refused while it has one, so nothing goes unlogged)
        ("memory_map_facts", "relation_id", False),
        ("map_features", "relation_id", False),  # a road traced on a map (#4670)
    ),
    "memory_perspectives": (
        ("memory_beliefs", "perspective_id", False),
        ("memory_alias_knowers", "perspective_id", False),
        ("memory_knowers", "perspective_id", False),
    ),
}


def scoped_select(
    table: Table,
    where: sql.Composable | None = None,
    *,
    awake_only: bool = False,
    stamp: bool = False,
) -> sql.Composed:
    """SELECT a table's columns for one server and campaign, plus `where`. `awake_only`: leave out
    the rows put to sleep (`hidden_by` set, see KNOWERS). `stamp`: also read the build that made the
    row (`made_by_commit`, #3739), for a backup; the row readers never need it."""
    asleep = (
        sql.SQL(" AND cardinality(hidden_by) = 0")
        if awake_only and table.name == "memory_knowers"
        else sql.SQL("")
    )
    return sql.SQL("SELECT {} FROM {} WHERE guild_id = %s AND campaign_id = %s{}{}").format(
        sql.SQL(", ").join(
            sql.Identifier(c) for c in (*table.columns, *(("made_by_commit",) if stamp else ()))
        ),
        sql.Identifier(table.name),
        asleep,
        where if where is not None else sql.SQL(""),
    )


def row_of(raw: dict[str, Any], table: Table) -> dict[str, Any]:
    return {c: raw[c] for c in table.columns}


class Scope:
    """Reads one campaign's memory inside an open per-server transaction."""

    def __init__(self, conn: Conn, guild_id: int, campaign_id: str, version: int) -> None:
        self.conn = conn
        self.guild_id = guild_id
        self.campaign_id = campaign_id
        self.version = version

    @property
    def ids(self) -> tuple[int, str]:
        return self.guild_id, self.campaign_id

    async def get(self, table: Table, row_id: str, *, lock: bool = True) -> dict[str, Any] | None:
        where = sql.SQL(" AND {} = %s{}").format(
            sql.Identifier(table.key), sql.SQL(" FOR UPDATE" if lock else "")
        )
        cur = await self.conn.execute(scoped_select(table, where), (*self.ids, row_id))
        raw = await cur.fetchone()
        return None if raw is None else row_of(raw, table)

    async def select(
        self,
        table: Table,
        where: LiteralString = "",
        params: Sequence[Any] = (),
        *,
        dormant: bool = False,
    ) -> list[dict[str, Any]]:
        """The rows matching `where`. A who-knows row put to sleep by a hide (`hidden_by`) is
        not known to anyone, so it is left out unless `dormant` asks for it (the merge, which has
        to move it, and the writes that wake or replace it)."""
        cur = await self.conn.execute(
            scoped_select(table, sql.SQL(where), awake_only=not dormant), (*self.ids, *params)
        )
        return [row_of(r, table) for r in await cur.fetchall()]


class Changes(Scope):
    """Writes one campaign's memory. Every row it touches is logged in memory_changes
    with its before and after values, under one batch number."""

    def __init__(
        self,
        conn: Conn,
        guild_id: int,
        campaign_id: str,
        version: int,
        *,
        source: str,
        now: int,
        undoes: int | None = None,
        dm_chose_secret: bool = False,
    ) -> None:
        super().__init__(conn, guild_id, campaign_id, version)
        self.source = source
        # Public never becomes secret by itself (#4524): only a write the DM chose to make secret
        # (their 👁️ / 🤫 / Who knows buttons, Make it secret) may hide what the players know, make
        # it secret or take a player character off who knows it. Any other write keeps it public and
        # asks instead (`public_guard`), counting what it held back here for its caller's notice.
        self.dm_chose_secret = dm_chose_secret
        self.held_back = 0
        self.asked: list[str] = []  # the 🤫 questions this write asked, for their batch
        # (#4537 slice 2b) with `DMBOT_PARTY_JOIN` on, a character joining a party that has
        # members is asked about (`join_questions.ask`) instead of copied what the party knows;
        # `join_asked` holds the questions this write asked, for their batch
        self.party_join = False
        self.join_asked: list[str] = []
        # Rows this write brought back from turned down (#4524): the players saw none of them
        # before, so holding one back in the same write takes nothing from them (`public_guard`).
        self.revived: set[tuple[str, str]] = set()
        # The session and first transcript line of the claim this write keeps (#4530): its fact
        # has no claim pointing at it yet when its visit is settled, so the line comes this way.
        self.said_line: tuple[int, int] | None = None
        # (#4624) each connection's predicate, read once per write by `_dm_only_check`
        self._predicates: dict[str, str | None] = {}
        # True while a "same person" join moves an unnamed person's statements onto the named one
        # (`MemoryStore` join): what it makes secret keeps the players from learning who the
        # stranger was, which takes nothing from them, so the guard lets it through
        self.joining = False
        # The evidence a held-back question carries (an upload's or a session's label; from a
        # session its line starts and speakers, never words: 5a's consent rule)
        self.evidence: dict[str, Any] = {}
        self.now = now
        self.undoes = undoes
        self.batch: int | None = None
        self.tables: set[str] = set()  # tables this write changed
        # The DM's own writes to connections, (op, before, after): what the after-session report
        # reads to mark an item "fixed" (#2661). Not an Undo's, not another source's.
        self.relation_changes: list[tuple[str, dict[str, Any] | None, dict[str, Any] | None]] = []
        # Beliefs the DM's write added, (point of view, connection): The truth taking up a
        # connection is how the DM fixes a "denied" difference (#2661).
        self.belief_additions: list[tuple[str, str]] = []
        # The DM's own writes to entries, (before, after): a merge ("Same as…") or a name given to
        # someone the story never named, which the graph clean-up's careful check reads (#3741).
        self.entity_changes: list[tuple[dict[str, Any] | None, dict[str, Any] | None]] = []
        # Items that name a connection the DM deleted, found before the delete takes them with it
        # (the database cascades them away), and connections an Undo brought back (#2661).
        self.deleted_items: set[tuple[str, str]] = set()
        self.restored: set[str] = set()  # connections an Undo gave back their old meaning
        # (point of view, connection) beliefs an Undo took away
        self.unbelieved: set[tuple[str, str]] = set()
        # The player characters' points of view, once a write needs them (`knowers._player_views`)
        self.player_views: list[str] | None = None
        self.perspectives: dict[str, str] | None = (
            None  # The truth's and The party's ids, once known
        )

    def new_batch(self) -> None:
        """Start a batch of its own for this write's later changes, in the same transaction: their
        Undo takes back only them (a map read's layer rows apart from its pins, Supervisor's
        ruling on #4699). Not for a write that asks 🤫 questions: those join `batch` at the end, so
        one asked before would move to the later batch's Undo."""
        if self.asked:
            raise RuntimeError("new_batch after a 🤫 question: it would join the later batch")
        self.batch = None

    async def _dm_only_check(
        self, table: Table, row: Mapping[str, Any], before: Mapping[str, Any] | None = None
    ) -> None:
        """A story thread's clues are the DM's alone (#4624, Supervisor's condition): a `clue_to`
        connection is always stored secret, and nobody but The truth may ever know it, so no
        player's view, list, door or graph can hold it or its "false lead" word. Checked on every
        single-row insert and update, which every knower and belief writer of a connection uses;
        the bulk writers (`insert_many`, `update_rows`, a restore) only ever copy rows that passed
        here, and the gate leaves such a connection out on read too (`gate.load`)."""
        from dmbot.memory.thread_clues import DM_ONLY_PREDICATES, DM_ONLY_TIE

        if table is RELATIONS:
            merged = {**(before or {}), **row}
            self._predicates[str(merged.get("id"))] = merged.get("predicate")
            if merged.get("predicate") in DM_ONLY_PREDICATES and not merged.get("secret"):
                raise MemoryRuleError(DM_ONLY_TIE)
            return
        if table not in (KNOWERS, BELIEFS) or not row.get("relation_id"):
            return
        if table is BELIEFS and float(row.get("confidence") or 0.0) <= 0.0:
            return  # (a 0.0 belief knows nothing: The party's "it's secret" row)
        relation_id = str(row["relation_id"])
        if relation_id not in self._predicates:
            relation = await self.get(RELATIONS, relation_id, lock=False)
            self._predicates[relation_id] = None if relation is None else relation["predicate"]
        if self._predicates[relation_id] not in DM_ONLY_PREDICATES:
            return
        if table is BELIEFS:
            view = await self.get(PERSPECTIVES, str(row["perspective_id"]), lock=False)
            if view is not None and view["kind"] == "truth":
                return  # (The truth holds every connection: the DM's own view)
        raise MemoryRuleError(DM_ONLY_TIE)

    async def insert(self, table: Table, row: dict[str, Any]) -> dict[str, Any]:
        row = _description_marked(table, row)
        await self._dm_only_check(table, row)
        cols = ("guild_id", "campaign_id", *table.columns)
        query = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING {}").format(
            sql.Identifier(table.name),
            sql.SQL(", ").join(sql.Identifier(c) for c in cols),
            sql.SQL(", ").join(sql.Placeholder() * len(cols)),
            sql.SQL(", ").join(sql.Identifier(c) for c in table.columns),
        )
        cur = await self.conn.execute(
            query, (*self.ids, *(_cell(table, row, c) for c in table.columns))
        )
        raw = await cur.fetchone()
        assert raw is not None
        after = row_of(raw, table)
        await self._log(table, after[table.key], "insert", None, after)
        if table is RELATIONS and self.undoes is None:
            await self._beliefs_follow(after)
        await self._knowers_follow(table, [(None, after)])
        return after

    async def update(self, table: Table, row_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        unknown = set(changes) - set(table.columns)
        if unknown:
            raise ValueError(f"Not a column of {table.name}: {sorted(unknown)}")
        changes = _description_marked(table, changes)
        before = await self.get(table, row_id)
        if before is None:
            raise MemoryRuleError(NOT_FOUND)
        if (
            table is RELATIONS
            and "to_session_at" in changes
            and changes["to_session_at"] is None
            and before.get("end_reason") is not None
        ):  # (a tie reopened is current again: why it once ended no longer holds, #4115)
            changes = {"end_reason": None, **changes}
        changes = {k: v for k, v in changes.items() if before[k] != v}
        if changes.keys() & _DM_ONLY_COLUMNS.get(table.name, frozenset()):
            await self._dm_only_check(table, {**before, **changes}, before)
        if changes and table.name in _GUARDED:  # (public never becomes secret by itself, #4524)
            from dmbot.memory import public_guard

            changes = await public_guard.hold(self, table, before, changes)
        if not changes:
            return before
        if before.get("status") == "rejected" and changes.get("status", "rejected") != "rejected":
            self.revived.add((table.name, row_id))
        if table.key in changes:
            raise ValueError(f"{table.name}.{table.key} can't change")
        query = sql.SQL(
            "UPDATE {} SET {} WHERE guild_id = %s AND campaign_id = %s AND {} = %s RETURNING {}"
        ).format(
            sql.Identifier(table.name),
            sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(c)) for c in changes),
            sql.Identifier(table.key),
            sql.SQL(", ").join(sql.Identifier(c) for c in table.columns),
        )
        cur = await self.conn.execute(query, (*changes.values(), *self.ids, row_id))
        raw = await cur.fetchone()
        assert raw is not None
        after = row_of(raw, table)
        await self._log(table, row_id, "update", before, after)
        if "status" in changes:
            await self._forget_later(table, [after])
        if (
            table is RELATIONS
            and self.undoes is None
            and ("status" in changes or "secret" in changes or "unrevealed" in changes)
        ):
            await self._beliefs_follow(after)
        if table.name not in _KNOWN_COLUMN or _FLAGS & set(changes):
            await self._knowers_follow(table, [(before, after)])
        return after

    async def _knowers_follow(
        self, table: Table, rows: Sequence[tuple[dict[str, Any] | None, dict[str, Any]]]
    ) -> None:
        """A statement was written: keep who knows it in step with its old flags (#2995, slice
        2b). Until the readers go through the gate (slice 3) the flags still say what the players
        see, so a statement that becomes shown to the players is known to every player character
        and one that stops being shown is known to nobody. Not an Undo's own writes: its log has
        them. Imported here: the module needs the tables above."""
        if self.undoes is not None or table.name not in _KNOWN_COLUMN:
            return
        if table.name == "memory_entities":
            self.player_views = None  # a character may have just become a player's
        from dmbot.memory import knowers

        await knowers.follow_flags(self, table.name, rows)

    async def _beliefs_follow(self, relation: dict[str, Any]) -> None:
        """A connection was written: keep The truth's and The party's belief in step with it, in the
        same change (#2409). Imported here: the module needs the tables above."""
        from dmbot.memory import beliefs

        await beliefs.follow(self, relation)

    async def delete(self, table: Table, row_id: str) -> None:
        """Delete one row. Refused while anything still links to it (see DEPENDENTS)."""
        before = await self.get(table, row_id)
        if before is None:
            return
        if table is RELATIONS and self.source == "dm" and self.undoes is None:
            from dmbot.memory import report_fixed

            self.deleted_items |= await report_fixed.names(self.conn, *self.ids, [row_id])
        if table is RELATIONS and self.undoes is None:
            # its beliefs go with it, each logged, so an Undo brings the connection back whole
            for belief in await self.select(BELIEFS, " AND relation_id = %s", [row_id]):
                await self.delete(BELIEFS, belief["id"])
            # and so does a road's condition (#4258), which the database would delete unlogged
            for fact in await self.select(MAP_FACTS, " AND relation_id = %s", [row_id]):
                await self.delete(MAP_FACTS, fact["id"])
        if table is ALIASES:  # who knows an other name goes with it (#2935)
            for knower in await self.select(ALIAS_KNOWERS, " AND alias_id = %s", [row_id]):
                await self.delete(ALIAS_KNOWERS, knower["id"])
        if table is ALIASES:  # who was told it is an entry goes with it (#3089)
            for told in await self.select(TOLD, " AND alias_id = %s", [row_id]):
                await self.delete(TOLD, told["id"])
        if table is ENTITIES:  # and so does what a character was told, each logged (#3089)
            for told in await self.select(TOLD, " AND character_id = %s", [row_id]):
                await self.delete(TOLD, told["id"])
            # and its stretches in the party, each logged (#4537): the database would take them
            # unlogged, and an Undo would bring back one who had left as in the party
            for span in await self.select(PARTY_SPANS, " AND entity_id = %s", [row_id]):
                await self.delete(PARTY_SPANS, span["id"])
        if table.name in _KNOWN_COLUMN:  # who knows a statement goes with it, each logged (#2995)
            column = _KNOWN_COLUMN[table.name]
            for knower in await self.select(KNOWERS, f" AND {column} = %s", [row_id], dormant=True):
                await self.delete(KNOWERS, knower["id"])
        for dep_table, column, is_list in DEPENDENTS.get(table.name, ()):
            test = "%s = ANY({})" if is_list else "{} = %s"
            query = sql.SQL(
                "SELECT 1 FROM {} WHERE guild_id = %s AND campaign_id = %s AND " + test + " LIMIT 1"
            ).format(sql.Identifier(dep_table), sql.Identifier(column))
            cur = await self.conn.execute(query, (*self.ids, row_id))
            if await cur.fetchone() is not None:
                raise MemoryRuleError(CHANGED_SINCE)
        logged = before
        if table is BELIEFS:  # who said it travels with the belief, for an Undo or a redo
            links = (await _entry_links(self.conn, self.ids, [row_id])).get(row_id)
            if links:
                logged = {**before, "entry_links": links}
        await self.conn.execute(
            sql.SQL("DELETE FROM {} WHERE guild_id = %s AND campaign_id = %s AND {} = %s").format(
                sql.Identifier(table.name), sql.Identifier(table.key)
            ),
            (*self.ids, row_id),
        )
        await self._log(table, row_id, "delete", logged, None)

    # ---- many rows in one statement (#164, #253) -------------------------------------
    # Each row is still logged on its own, with its before and after values, exactly as
    # update/insert/delete log it, so undo and its tests see the same change log.

    async def insert_many(
        self, table: Table, rows: Sequence[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Insert many rows in one statement, logged in their order as insert logs each
        (#253). Every row needs its own key. Returns the rows as written, in order."""
        if not rows:
            return []
        rows = [_description_marked(table, row) for row in rows]
        cols = sql.SQL(", ").join(sql.Identifier(c) for c in table.columns)
        cur = await self.conn.execute(
            sql.SQL(
                "INSERT INTO {} (guild_id, campaign_id, {}) SELECT %s, %s, {}"
                " FROM jsonb_populate_recordset(NULL::{}, %s) RETURNING {}"
            ).format(sql.Identifier(table.name), cols, cols, sql.Identifier(table.name), cols),
            (*self.ids, Jsonb([{c: _cell(table, row, c) for c in table.columns} for row in rows])),
        )
        written = {r[table.key]: row_of(r, table) for r in await cur.fetchall()}
        after = [written[row[table.key]] for row in rows]
        await self._log_many(table, "insert", [(r[table.key], None, r) for r in after])
        await self._knowers_follow(table, [(None, r) for r in after])
        return after

    async def insert_unlogged(self, table: Table, rows: Sequence[dict[str, Any]]) -> None:
        """Insert many rows that no change log needs: rows made with a new statement, which the
        database removes with it (an Undo of the statement takes them away, and its delete logs
        them first, so an Undo of that brings them back). One statement however many."""
        if not rows:
            return
        cols = sql.SQL(", ").join(sql.Identifier(c) for c in table.columns)
        await self.conn.execute(
            sql.SQL(
                "INSERT INTO {} (guild_id, campaign_id, {}) SELECT %s, %s, {}"
                " FROM jsonb_populate_recordset(NULL::{}, %s)"
            ).format(sql.Identifier(table.name), cols, cols, sql.Identifier(table.name)),
            (*self.ids, Jsonb([{c: _cell(table, row, c) for c in table.columns} for row in rows])),
        )

    async def delete_where_in(
        self,
        table: Table,
        column: str,
        values: Sequence[str],
        perspectives: Sequence[str] | None = None,
    ) -> None:
        """Delete every row whose `column` is one of `values` (and, when `perspectives` is given,
        whose point of view is one of those), logging each first, in two statements however many
        (a row nothing links to: the knowers lists)."""
        where = " AND perspective_id = ANY(%s)" if perspectives is not None else ""
        found = await self.select(
            table,
            f" AND {column} = ANY(%s)" + where,
            [list(values)] + ([list(perspectives)] if perspectives is not None else []),
            dormant=True,  # (a row asleep goes with the rest: the statement is gone from them)
        )
        if not found:
            return
        await self.conn.execute(
            sql.SQL(
                "DELETE FROM {} WHERE guild_id = %s AND campaign_id = %s AND {} = ANY(%s)"
            ).format(sql.Identifier(table.name), sql.Identifier(table.key)),
            (*self.ids, [r[table.key] for r in found]),
        )
        await self._log_many(table, "delete", [(r[table.key], r, None) for r in found])

    async def update_where(
        self, table: Table, changes: dict[str, Any], where: LiteralString, params: Sequence[Any]
    ) -> list[dict[str, Any]]:
        """Set the same values on every matching row that differs, in two statements.
        `where` reads like Scope.select's (" AND entity_id = %s"). Returns the rows
        after, in key order.

        First the keys, with the filter's own index; then update_rows by key. One
        UPDATE … FROM a filtered subquery picked a quadratic plan whenever the table's
        statistics were missing or stale (a campaign added since the last ANALYZE):
        seconds for a few thousand rows (#342 review)."""
        if not changes:
            return []
        self._check_columns(table, changes)
        differs = sql.SQL(" OR ").join(
            sql.SQL("{} IS DISTINCT FROM %s").format(sql.Identifier(c)) for c in changes
        )
        query = sql.SQL(
            "SELECT {} FROM {} WHERE guild_id = %s AND campaign_id = %s{} AND ({}) FOR UPDATE"
        ).format(sql.Identifier(table.key), sql.Identifier(table.name), sql.SQL(where), differs)
        cur = await self.conn.execute(query, (*self.ids, *params, *changes.values()))
        keys = [r[table.key] for r in await cur.fetchall()]
        return await self.update_rows(table, {key: dict(changes) for key in keys})

    async def update_rows(
        self, table: Table, rows: dict[str, dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Give each row its own new values, in one statement. `rows`: row id → the
        columns to set (the same columns for every row). Rows already holding those
        values are left alone and not logged. Returns the rows after, in key order."""
        if not rows:
            return []
        rows = {key: _description_marked(table, row) for key, row in rows.items()}
        if table.name in _GUARDED:  # (public never becomes secret by itself, #4524)
            rows = await self._held_rows(table, rows)
        columns = sorted({c for changes in rows.values() for c in changes})
        if not columns:
            return []
        for changes in rows.values():
            self._check_columns(table, changes)
            if sorted(changes) != columns:
                raise ValueError("update_rows needs the same columns for every row")
        new = [{table.key: row_id, **changes} for row_id, changes in rows.items()]
        sets = sql.SQL(", ").join(sql.SQL("{0} = n.{0}").format(sql.Identifier(c)) for c in columns)
        joined = sql.SQL("{} o JOIN jsonb_populate_recordset(NULL::{}, %s) n USING ({})").format(
            sql.Identifier(table.name), sql.Identifier(table.name), sql.Identifier(table.key)
        )
        where = sql.SQL("o.guild_id = %s AND o.campaign_id = %s AND ({})").format(
            sql.SQL(" OR ").join(
                sql.SQL("o.{0} IS DISTINCT FROM n.{0}").format(sql.Identifier(c)) for c in columns
            )
        )
        # One UPDATE, the table joined to itself on its key so the plan always uses the
        # key's index, even before Postgres has statistics for the table (#164 review).
        # It returns each row before (o, read at the statement's start) and after (t);
        # the campaign row is locked for the whole write, so nothing else changes them.
        query = sql.SQL(
            "UPDATE {} t SET {} FROM {} WHERE {} AND t.guild_id = o.guild_id"
            " AND t.campaign_id = o.campaign_id AND t.{} = o.{} RETURNING {}"
        ).format(
            sql.Identifier(table.name),
            sets,
            joined,
            where,
            sql.Identifier(table.key),
            sql.Identifier(table.key),
            sql.SQL(", ").join(
                [
                    sql.SQL("o.{0} AS {1}").format(sql.Identifier(c), sql.Identifier("b_" + c))
                    for c in table.columns
                ]
                + [
                    sql.SQL("t.{0} AS {1}").format(sql.Identifier(c), sql.Identifier("a_" + c))
                    for c in table.columns
                ]
            ),
        )
        cur = await self.conn.execute(query, (Jsonb(new), *self.ids))
        found = sorted(await cur.fetchall(), key=lambda r: str(r["b_" + table.key]))
        logged = [
            (
                {c: r["b_" + c] for c in table.columns},
                {c: r["a_" + c] for c in table.columns},
            )
            for r in found
        ]
        await self._log_many(
            table, "update", [(after[table.key], before, after) for before, after in logged]
        )
        if "status" in columns:
            await self._forget_later(table, [after for _, after in logged])
        await self._knowers_follow(table, logged)
        return [after for _, after in logged]

    async def _held_rows(
        self, table: Table, rows: dict[str, dict[str, Any]]
    ) -> dict[str, dict[str, Any]]:
        """`update_rows`' rows after the guard (#4524): a row whose narrowing the guard held back
        is written with its old value there, so every row still sets the same columns."""
        from dmbot.memory import public_guard

        if self.dm_chose_secret or self.undoes is not None:
            return rows
        if not any(public_guard.narrows(table.name, c) for ch in rows.values() for c in ch.items()):
            return rows
        befores = {
            r[table.key]: r for r in await self.select(table, " AND id = ANY(%s)", [list(rows)])
        }
        out: dict[str, dict[str, Any]] = {}
        for row_id, changes in rows.items():
            before = befores.get(row_id)
            if before is None:
                out[row_id] = changes
                continue
            kept = await public_guard.hold(self, table, before, changes)
            out[row_id] = {c: kept.get(c, before[c]) for c in changes}
        return out

    async def _forget_later(self, table: Table, rows: list[dict[str, Any]]) -> None:
        """A name decided on is no longer left "for later" (#2174): if it is ever undone back to
        a suggestion it asks again, rather than staying quiet for an answer nobody gave. Every
        path that changes a status comes through here (one change, many, and undo)."""
        ids = [
            r[table.key]
            for r in rows
            if table.name == "memory_entities" and r["status"] != "proposed"
        ]
        if ids:
            await self.conn.execute(
                "DELETE FROM name_later"
                " WHERE guild_id = %s AND campaign_id = %s AND entity_id = ANY(%s)",
                (*self.ids, ids),
            )

    def _check_columns(self, table: Table, changes: dict[str, Any]) -> None:
        unknown = set(changes) - set(table.columns)
        if unknown:
            raise ValueError(f"Not a column of {table.name}: {sorted(unknown)}")
        if table.key in changes:
            raise ValueError(f"{table.name}.{table.key} can't change")

    async def _log_many(
        self,
        table: Table,
        op: str,
        rows: Sequence[tuple[str, dict[str, Any] | None, dict[str, Any] | None]],
    ) -> None:
        """Log many row changes, each with its own version, in one statement. The rows go
        as one JSON value, so the statement is the same however many there are (no limit
        on values, one prepared statement)."""
        if not rows or not table.logged:
            return
        entries = []
        for row_id, before, after in rows:
            self.version += 1
            if self.batch is None:
                self.batch = self.version
            entries.append(
                {
                    "version": self.version,
                    "batch": self.batch,
                    "table_name": table.name,
                    "row_id": row_id,
                    "op": op,
                    "before": before,
                    "after": after,
                    "source": self.source,
                    "undoes": self.undoes,
                    "made_at": self.now,
                }
            )
        self.tables.add(table.name)
        if table.name == "memory_relations" and self.source == "dm" and self.undoes is None:
            self.relation_changes += [(op, b, a) for _, b, a in rows]
        if table.name == "memory_entities" and self.source == "dm" and self.undoes is None:
            self.entity_changes += [(b, a) for _, b, a in rows]
        if self.undoes is not None:
            for _, before, after in rows:
                self._note_undone(table, op, before, after)
        await self.conn.execute(
            "INSERT INTO memory_changes (guild_id, campaign_id, version, batch, table_name,"
            " row_id, op, before, after, source, undoes, made_at)"
            " SELECT %s, %s, version, batch, table_name, row_id, op, before, after, source,"
            " undoes, made_at FROM jsonb_populate_recordset(NULL::memory_changes, %s)",
            (*self.ids, Jsonb(entries)),
        )

    def _note_undone(
        self, table: Table, op: str, before: dict[str, Any] | None, after: dict[str, Any] | None
    ) -> None:
        """An Undo wrote this row. What matters to the after-session report (#2661) is a
        connection given back its old meaning (the undo of a reject, an end, a reword or a delete:
        not of a pin, a secret flag or a reveal) and a belief taken away. The check reads the undo's
        own row backwards: the change it undid went from `after` to `before`."""
        from dmbot.memory import report_fixed

        if table.name == "memory_relations":
            if op == "insert" and after is not None:  # a deleted connection is back
                self.restored.add(str(after["id"]))
            elif report_fixed.changed_meaning("update", after, before) and before is not None:
                self.restored.add(str(before["id"]))
        elif table.name == "memory_beliefs" and op == "delete" and before is not None:
            self.unbelieved.add((str(before["perspective_id"]), str(before["relation_id"])))

    async def _log(
        self,
        table: Table,
        row_id: str,
        op: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
    ) -> None:
        if not table.logged:
            return
        self.version += 1
        self.tables.add(table.name)
        if self.source == "dm" and self.undoes is None:
            if table.name == "memory_relations":
                self.relation_changes.append((op, before, after))
            elif table.name == "memory_entities":
                self.entity_changes.append((before, after))
            elif table.name == "memory_beliefs" and op == "insert" and after is not None:
                self.belief_additions.append(
                    (str(after["perspective_id"]), str(after["relation_id"]))
                )
        if self.undoes is not None:
            self._note_undone(table, op, before, after)
        if self.batch is None:
            self.batch = self.version
        await self.conn.execute(
            "INSERT INTO memory_changes (guild_id, campaign_id, version, batch, table_name,"
            " row_id, op, before, after, source, undoes, made_at)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                *self.ids,
                self.version,
                self.batch,
                table.name,
                row_id,
                op,
                None if before is None else Jsonb(before),
                None if after is None else Jsonb(after),
                self.source,
                self.undoes,
                self.now,
            ),
        )


# Columns added after change-log rows were written, with the value an older snapshot reads as
# (#1189): a fact written before definitions were versioned was written under version 1.
_ADDED_LATER: dict[str, dict[str, Any]] = {
    "campaign_maps": {"grid_from": None},  # (0530: nobody had set a grid before)
    # (a row logged before #4259 rested on no map: nothing wrote `map_id` before slice 8)
    "memory_map_facts": {"map_id": None},
    # (before #4229 slice 4 every attitude was the DM's, toward an entry)
    "memory_attitudes": {"toward_lineage": None, "toward_culture_id": None, "status": "confirmed"},
    "memory_relations": {
        "definition_version": 1,
        "unrevealed": False,
        "directional": False,
        "decided": None,
        "via_alias_id": None,  # no connection came through a name before a join said so (#3037)
        "knows_how": "",  # how two people know each other was not kept before #3881
        "end_reason": None,  # why a tie ended was not kept before #4115
        "both_ways": None,  # no DM set a direction before #4154: the kind's default
        "assumed": False,  # nothing was assumed before #4173 slice 3
        "route_state": "",  # no route had a state before #4173 slice 6d
        "length_words": None,  # no route had a stated length before #4255
        "length_amount": None,
        "length_unit": None,
        "length_approx": False,
        "length_from": None,
        "hand_over": "",  # no kept hand-over said how before #4170
        "hand_over_from": "",
        "when_words": "",  # no fact kept when it happened or was learned before #5362
        "when_earliest": None,
        "when_latest": None,
        "when_from": "",
        "when_in": "",
        "learned_game_time": None,
    },
    # unique_item: nobody said, the name decides (#1267). audience_limited: off (#1649).
    # made_before_name_gate: a snapshot from before the column is a row from before it (#2358)
    "memory_entities": {
        "unique_item": None,
        "audience_limited": False,
        "party": False,
        "hidden_from_players": False,
        "made_before_name_gate": True,
        "manipulated_by": None,  # nothing was faked before beliefs (#2409)
        "unnamed": False,  # everyone was named before #2790
        "unnamed_anchor": None,
        "unnamed_role": None,
        "unnamed_what": None,
        "players_text": None,  # no line before #2967
        "place_level": None,  # no place had a size before #4173
        "place_level_from": None,
        "setting": False,
        "form": None,  # every place was an area before #4173 slice 6a
        "form_from": None,
        "length_words": None,  # no route had a stated length before #4255
        "length_amount": None,
        "length_unit": None,
        "length_approx": False,
        "length_from": None,
        "description_from": None,  # nobody recorded where a description came from before #5333
        "description_upload_kind": None,
        "description_speakers": None,
    },
    # nothing was pinned before the pin (#2447); nothing slept before a hide could put it to sleep
    # (#3082), so an Undo across the migration still finds the row as the batch left it
    # (and no belief came from another before lineage, #3091)
    "memory_beliefs": {
        "pinned": False, "hidden_by": [], "derived_from": None, "change_kind": None,
        "game_time": None,
    },
    # (0286 added the certainty; nobody had a time of their own before 0661, #5412)
    "memory_knowers": {
        "confidence": 1.0, "hidden_by": [], "learned_session_at": None, "learned_game_time": None,
    },
    "memory_predicates": {
        "covers": [], "not_this": [], "inverse_label": "", "synonyms": [], "version": 1,
        "from_set": None,
    },
}  # fmt: skip


def _description_marked(table: Table, row: dict[str, Any]) -> dict[str, Any]:
    """An entry's description is written with where its words came from (#5333): a write that
    sets words must name the mark (`description_from.columns`, None for unknown), so a new writer
    can't forget it; a write that empties it clears the mark, since no words have no source."""
    if table is not ENTITIES or "description" not in row:
        return row
    if not str(row["description"] or "").strip():
        return {**row, **dict.fromkeys(dfrom.COLUMNS)}
    if "description_from" not in row:
        raise ValueError("a description is written with where its words came from (#5333)")
    # (the mark is written whole: a kind or speakers left from the words before would not be these
    # words', and the database refuses speakers on any mark but a session's)
    return {**dict.fromkeys(dfrom.COLUMNS), **row}


def _filled(table: Table, snapshot: Any) -> Any:
    """A change-log snapshot as it would read today: an entry written before roles existed is
    read the way the migration moved it (npc becomes a character with the role npc, and so
    on, #1034), and a row written before a column existed gets that column's starting value
    (#1189), so Undo across a migration puts back what the row is now."""
    if not isinstance(snapshot, dict):
        return snapshot
    if "made_by_commit" in snapshot:
        # The build's stamp (#3739) is never part of a change: the web's SQL doors log the whole
        # row (`to_jsonb`), which now carries it, but the row readers and Undo name their columns.
        # With it in, "changed again since" would always be true for such a row.
        snapshot = {k: v for k, v in snapshot.items() if k != "made_by_commit"}
    if table.name in _ADDED_LATER:
        snapshot = {**_ADDED_LATER[table.name], **snapshot}
    if table.name == "memory_entities" and "setting_from" not in snapshot:
        # (#4173 slice 2b: a setting from before `setting_from` was the DM's own, as 0459 set it)
        snapshot = {**snapshot, "setting_from": "dm" if snapshot.get("setting") else None}
    if table.name == "memory_entities" and snapshot.get("role") == "god":
        # a god is an NPC now (#2562), with the word kept in its description
        return {
            **snapshot,
            "role": "npc",
            "description": god_is_an_npc(str(snapshot.get("description") or "")),
        }
    if table.name != "memory_entities" or "role" in snapshot:
        return snapshot
    kind, role, look = MIGRATED_KINDS.get(
        str(snapshot.get("type")), (snapshot.get("type"), None, False)
    )
    return {**snapshot, "type": kind, "role": role, "needs_look": look}


def _only(snapshot: dict[str, Any], columns: Sequence[str]) -> dict[str, Any]:
    return {c: snapshot[c] for c in columns}


def _unchanged_since(table: Table, current: dict[str, Any] | None, after: Any) -> bool:
    """The row is as the batch left it. A flag the after-session cleanup closed since
    (#348) counts as unchanged: undoing an insert deletes it, undoing an update restores
    it as it was (the next cleanup closes it again if the clash is still gone)."""
    after = _filled(table, after)
    if current == after:
        return True
    if (
        table is BELIEFS
        and current is not None
        and isinstance(after, dict)
        and after.get("derived_from") is not None
        and current["derived_from"] is None
        and {**current, "derived_from": after["derived_from"]} == after
    ):
        # (the belief it came from was deleted since, which clears the link outside the log: the
        # later belief is otherwise as the batch left it, and its kind is still there)
        return True
    return (
        table is FLAGS
        and current is not None
        and after is not None
        and (after["status"], current["status"]) == ("open", "resolved")
        and {**current, "status": after["status"]} == after
    )


async def undo_batch(changes: Changes, batch: int) -> None:
    """Reverse every row change of one batch, newest first.

    Refused if the batch was already undone, or if any of its rows changed again since
    (undo the later change first). Undoing an undo redoes it; an undo that was itself
    undone stays undone (the original batch can't be undone a second time).

    Runs of changes to the same table and of the same kind are reversed in a few
    statements each (#164); a run that can't be done that way safely falls back to one
    row at a time, which gives the same result.
    """
    conn, ids = changes.conn, changes.ids
    cur = await conn.execute(
        "SELECT 1 FROM memory_changes WHERE guild_id = %s AND campaign_id = %s AND undoes = %s"
        " LIMIT 1",
        (*ids, batch),
    )
    if await cur.fetchone() is not None:
        raise MemoryRuleError(ALREADY_UNDONE)
    cur = await conn.execute(
        "SELECT table_name, row_id, op, before, after FROM memory_changes"
        " WHERE guild_id = %s AND campaign_id = %s AND batch = %s ORDER BY version DESC",
        (*ids, batch),
    )
    rows = await cur.fetchall()
    if not rows:
        raise TooLateToUndo(NOT_FOUND)  # pruned (#164); the store says how long Undo works
    rows = await _without_lost_parents(conn, ids, rows)
    pictures = await _map_pictures_kept(conn, ids, rows)
    start = 0
    while start < len(rows):
        end = start + 1
        kind = (rows[start]["table_name"], rows[start]["op"])
        while end < len(rows) and (rows[end]["table_name"], rows[end]["op"]) == kind:
            end += 1
        run = rows[start:end]
        if len(run) == 1 or not await _undo_run_or_not(changes, run):
            await _undo_rows(changes, run)
        start = end
    # A map's picture is kept permanent exactly while it is a map (#4346). Undoing an add clears a
    # pin the DM set before it was a map, as removing a map does (Supervisor's ruling on #4344).
    # An Undo that pins again does not re-check the 80% share: the picture was permanent until the
    # change it undoes, and the share's size is a setting the log doesn't see (put to Supervisor).
    if pictures:
        await conn.execute(
            "UPDATE campaign_pictures p SET permanent = EXISTS (SELECT 1 FROM campaign_maps m"
            " WHERE m.guild_id = p.guild_id AND m.campaign_id = p.campaign_id"
            " AND m.picture_id = p.id)"
            " WHERE p.guild_id = %s AND p.campaign_id = %s AND p.id = ANY(%s)",
            (*ids, pictures),
        )
    # a merge's notes and sheet live outside the log: they come back with the name (#2438)
    await merge_restore.restore(conn, ids, batch, changes.batch)
    await merge_restore.redo(conn, ids, batch, changes.batch)


ENTRY_LINK_KINDS = ("source", "clue", "event")  # links to entries: ids, never words


async def _entry_links(
    conn: Conn, ids: tuple[int, str], belief_ids: Sequence[str]
) -> dict[str, list[dict[str, Any]]]:
    """The links of these beliefs to entries (who said it, a clue, an event). They hold entry ids
    and never words, so unlike a line's or a claim's link (which stays out of the log so an erased
    person's words never come back) they travel in the log with the belief, and an Undo of its
    removal, or a redo, gives them back (#3091)."""
    cur = await conn.execute(
        "SELECT belief_id, kind, target_id, session_started_at, added_at FROM memory_evidence"
        " WHERE guild_id = %s AND campaign_id = %s AND belief_id = ANY(%s) AND kind = ANY(%s)"
        " AND target_id IS NOT NULL ORDER BY added_at, id",
        (*ids, list(belief_ids), list(ENTRY_LINK_KINDS)),
    )
    out: dict[str, list[dict[str, Any]]] = {}
    for r in await cur.fetchall():
        out.setdefault(str(r["belief_id"]), []).append(
            {
                "kind": r["kind"],
                "target_id": r["target_id"],
                "session_started_at": r["session_started_at"],
                "added_at": r["added_at"],
            }
        )
    # The mystery a guess is about (#4655) is an id-only link too, so it travels the same way: an
    # Undo of the belief's removal, or a redo of its place, puts the guess back on its card.
    cur = await conn.execute(
        "SELECT belief_id, thread_id, created_at FROM memory_thread_guesses"
        " WHERE guild_id = %s AND campaign_id = %s AND belief_id = ANY(%s)",
        (*ids, list(belief_ids)),
    )
    for r in await cur.fetchall():
        out.setdefault(str(r["belief_id"]), []).append(
            {"kind": GUESS_LINK, "target_id": r["thread_id"], "added_at": r["created_at"]}
        )
    return out


async def _kept_entry(conn: Conn, ids: tuple[int, str], entry_id: str) -> str:
    """The entry a link should name now: one merged into another is given back as the one it was
    merged into, so a Redo after a merge names the kept character, not one that no longer exists
    (#3116). Follows the chain, with a guard against a loop."""
    seen: set[str] = set()
    current = entry_id
    while current not in seen:
        seen.add(current)
        cur = await conn.execute(
            "SELECT merged_into FROM memory_entities WHERE guild_id = %s AND campaign_id = %s"
            " AND id = %s",
            (*ids, current),
        )
        row = await cur.fetchone()
        if row is None or row["merged_into"] is None:
            break
        current = str(row["merged_into"])
    return current


async def _give_back_links(conn: Conn, ids: tuple[int, str], belief_id: str, links: Any) -> None:
    for link in links or ():
        target = await _kept_entry(conn, ids, str(link["target_id"]))
        if link["kind"] == GUESS_LINK:
            # (onto the thread it was about, or the one that was merged into, while it is still a
            # kept thread; otherwise the belief comes back a plain one, as placing would make it)
            await conn.execute(
                "INSERT INTO memory_thread_guesses (guild_id, campaign_id, id, thread_id,"
                " belief_id, created_at) SELECT %s, %s, %s, e.id, %s, %s FROM memory_entities e"
                " WHERE e.guild_id = %s AND e.campaign_id = %s AND e.id = %s"
                " AND e.status = 'confirmed' AND e.type = ANY(%s) ON CONFLICT DO NOTHING",
                (*ids, new_id(), belief_id, link["added_at"], *ids, target, list(THREAD_TYPES)),
            )
            continue
        await conn.execute(
            "INSERT INTO memory_evidence (guild_id, campaign_id, belief_id, kind, target_id,"
            " session_started_at, added_at) VALUES (%s, %s, %s, %s, %s, %s, %s)"
            " ON CONFLICT DO NOTHING",
            (
                *ids,
                belief_id,
                link["kind"],
                target,
                link["session_started_at"],
                link["added_at"],
            ),
        )


async def _without_lost_parents(
    conn: Conn, ids: tuple[int, str], rows: Sequence[dict[str, Any]]
) -> list[dict[str, Any]]:
    """A belief that comes back (an Undo of its removal or of a change to it) may name the belief
    it came from, and that one can be gone since (deleted, or forgotten with its connection): the
    link is then a placeholder, `derived_from` cleared with its kind kept, as the database does
    when the parent is deleted. One that comes back in this same batch is not lost (#3091)."""
    wanted = {
        str(r["before"]["derived_from"])
        for r in rows
        if r["table_name"] == BELIEFS.name
        and isinstance(r["before"], dict)
        and r["before"].get("derived_from")
    }
    if not wanted:
        return list(rows)
    back = {
        str(r["row_id"]) for r in rows if r["table_name"] == BELIEFS.name and r["op"] == "delete"
    }
    cur = await conn.execute(
        "SELECT id FROM memory_beliefs WHERE guild_id = %s AND campaign_id = %s AND id = ANY(%s)",
        (*ids, sorted(wanted - back)),
    )
    alive = back | {str(r["id"]) for r in await cur.fetchall()}
    return [
        {**r, "before": {**r["before"], "derived_from": None}}
        if r["table_name"] == BELIEFS.name
        and isinstance(r["before"], dict)
        and r["before"].get("derived_from")
        and str(r["before"]["derived_from"]) not in alive
        else dict(r)
        for r in rows
    ]


async def _map_pictures_kept(
    conn: Conn, ids: tuple[int, str], rows: Sequence[dict[str, Any]]
) -> list[int]:
    """The pictures of the maps a batch changed, each still kept: a map's Undo needs its picture
    (#4346), and a batch whose map went with its picture is refused (MAP_PICTURE_GONE, #4697).
    Deleting a picture takes its map with it outside the log (`PictureStore.delete`), and a
    deleted picture's row stays behind with `deleted_at` set, so without this check an Undo could
    bring back a map of a picture that is gone, or report a plain "changed since" for a map the
    picture took with it."""
    pictures = {
        int(side["picture_id"])
        for r in rows
        if r["table_name"] == MAPS.name
        for side in (r["before"], r["after"])
        if isinstance(side, dict) and side.get("picture_id") is not None
    }
    # (#4697) A deleted picture takes its map and the map's own change-log rows with it, outside
    # the log, but the same batch's pins and layer rows stay. A batch naming a map that is gone
    # and has no logged row left at all was the picture's: nothing can come back, so it says so
    # plainly. A map gone by a logged Remove has its rows: that is "changed since", as before.
    named = {
        str(side["map_id"])
        for r in rows
        if r["table_name"] in (MAP_FEATURES.name, MAP_FACTS.name)
        for side in (r["before"], r["after"])
        if isinstance(side, dict) and side.get("map_id")
    }
    if named:
        # (the picture store's lock first, as below: a picture deleted meanwhile waits for this)
        await pictures_lock(conn, *ids)
        cur = await conn.execute(
            "SELECT m FROM unnest(%s::text[]) AS m WHERE NOT EXISTS (SELECT 1 FROM campaign_maps"
            " WHERE guild_id = %s AND campaign_id = %s AND id = m) AND NOT EXISTS (SELECT 1"
            " FROM memory_changes WHERE guild_id = %s AND campaign_id = %s"
            " AND table_name = 'campaign_maps' AND row_id = m)",
            (sorted(named), *ids, *ids),
        )
        if await cur.fetchone() is not None:
            raise MemoryRuleError(MAP_PICTURE_GONE)
    if not pictures:
        return []
    # (the picture store's lock first, as `MapStore` and `PictureStore.delete` take it before any
    # picture or map row: one order, so an Undo racing a delete waits instead of deadlocking, and a
    # picture store making room never soft-deletes a picture this Undo is pinning again)
    await pictures_lock(conn, *ids)
    cur = await conn.execute(
        "SELECT id FROM campaign_pictures WHERE guild_id = %s AND campaign_id = %s"
        " AND id = ANY(%s) AND deleted_at IS NULL FOR UPDATE",
        (*ids, sorted(pictures)),
    )
    if len(await cur.fetchall()) < len(pictures):
        raise MemoryRuleError(MAP_PICTURE_GONE)
    return sorted(pictures)


async def _undo_rows(changes: Changes, run: Sequence[dict[str, Any]]) -> None:
    """One row at a time: the general way.

    A run several rows long may hold a chain of unique values (a name leaving E as
    another takes its words to E). Rows written in one statement are logged in key
    order, not in the order such a chain needs, so a row that trips a unique rule waits
    for the others and is tried again (#342 review). A row with nothing left to wait
    for has really been blocked since: CHANGED_SINCE.

    The same row may be changed twice in one batch (a kind change, then the size or form only a
    place has cleared from it, #4173): the newest change is checked against the row as it is now,
    and each older one against the "before" of the change after it, which is what the row will
    hold once that one is undone."""
    expected: dict[tuple[str, str], dict[str, Any] | None] = {}
    for change in run:  # (newest first)
        table = BY_NAME[change["table_name"]]
        key = (table.name, str(change["row_id"]))
        current = expected[key] if key in expected else await changes.get(table, change["row_id"])
        if not _unchanged_since(table, current, change["after"]):
            raise MemoryRuleError(CHANGED_SINCE)
        expected[key] = _filled(table, change["before"])
    if len(run) == 1:
        await _undo_row(changes, run[0])
        return
    pending = list(run)
    while pending:
        waiting = []
        held: set[tuple[str, str]] = set()  # rows whose newer change waits: their older ones too
        for change in pending:
            key = (change["table_name"], str(change["row_id"]))
            if key in held:  # (a row's changes are undone newest first, never out of order)
                waiting.append(change)
                continue
            try:
                async with changes.conn.transaction():  # a savepoint
                    await _undo_row(changes, change)
            except errors.UniqueViolation:
                waiting.append(change)
                held.add(key)
        if len(waiting) == len(pending):
            raise MemoryRuleError(CHANGED_SINCE)
        pending = waiting


async def _undo_row(changes: Changes, change: dict[str, Any]) -> None:
    table = BY_NAME[change["table_name"]]
    if change["op"] == "insert":
        await changes.delete(table, change["row_id"])
    elif change["op"] == "update":
        await changes.update(table, change["row_id"], _filled(table, change["before"]))
    else:
        await changes.insert(table, _filled(table, change["before"]))
        if table is BELIEFS:  # who said it comes back with the belief (#3091)
            await _give_back_links(
                changes.conn, changes.ids, change["row_id"], change["before"].get("entry_links")
            )


async def _undo_run_or_not(changes: Changes, run: Sequence[dict[str, Any]]) -> bool:
    """_undo_run, but False (nothing written) if one statement trips over a unique
    rule that one row at a time wouldn't: a chain like A takes B's name as B gives it
    up. Nothing is logged before the statement that fails, so going row by row after
    is safe."""
    try:
        async with changes.conn.transaction():  # a savepoint
            return await _undo_run(changes, run)
    except errors.UniqueViolation:
        return False


async def _undo_run(changes: Changes, run: Sequence[dict[str, Any]]) -> bool:
    """Reverse a run of one table's changes of one kind in a few statements. False (and
    nothing written) when it must go one row at a time instead."""
    table = BY_NAME[run[0]["table_name"]]
    op = run[0]["op"]
    keys = [change["row_id"] for change in run]
    if len(set(keys)) != len(keys):  # the same row twice: order matters, go row by row
        return False
    conn, ids = changes.conn, changes.ids
    where = sql.SQL(" AND {} = ANY(%s) FOR UPDATE").format(sql.Identifier(table.key))
    cur = await conn.execute(scoped_select(table, where), (*ids, keys))
    current = {r[table.key]: row_of(r, table) for r in await cur.fetchall()}
    for change in run:
        if not _unchanged_since(table, current.get(change["row_id"]), change["after"]):
            raise MemoryRuleError(CHANGED_SINCE)
    if op == "insert":  # undo: delete them, unless something else links to them
        for dep_table, column, is_list in DEPENDENTS.get(table.name, ()):
            test = "{} && %s" if is_list else "{} = ANY(%s)"
            query = sql.SQL(
                "SELECT 1 FROM {} WHERE guild_id = %s AND campaign_id = %s AND " + test
            ).format(sql.Identifier(dep_table), sql.Identifier(column))
            params: list[Any] = [*ids, keys]
            if dep_table == table.name:  # rows of this run linking to each other
                query += sql.SQL(" AND NOT {} = ANY(%s)").format(sql.Identifier(table.key))
                params.append(keys)
            cur = await conn.execute(query + sql.SQL(" LIMIT 1"), params)
            if await cur.fetchone() is not None:
                return False
        # (their links to entries are read first: the delete cascades them away)
        carried = await _entry_links(conn, ids, keys) if table is BELIEFS else {}
        await conn.execute(
            sql.SQL(
                "DELETE FROM {} WHERE guild_id = %s AND campaign_id = %s AND {} = ANY(%s)"
            ).format(sql.Identifier(table.name), sql.Identifier(table.key)),
            (*ids, keys),
        )
        await changes._log_many(
            table,
            "delete",
            [
                (k, {**current[k], "entry_links": carried[k]} if k in carried else current[k], None)
                for k in keys
            ],
        )
    elif op == "update":  # undo: put every row back as it was
        others = [c for c in table.columns if c != table.key]
        await changes.update_rows(
            table,
            {change["row_id"]: _only(_filled(table, change["before"]), others) for change in run},
        )
    else:  # undo a delete: put the rows back
        cols = sql.SQL(", ").join(sql.Identifier(c) for c in table.columns)
        cur = await conn.execute(
            sql.SQL(
                "INSERT INTO {} (guild_id, campaign_id, {}) SELECT %s, %s, {}"
                " FROM jsonb_populate_recordset(NULL::{}, %s) RETURNING {}"
            ).format(sql.Identifier(table.name), cols, cols, sql.Identifier(table.name), cols),
            (*ids, Jsonb([_filled(table, change["before"]) for change in run])),
        )
        back = {r[table.key]: row_of(r, table) for r in await cur.fetchall()}
        await changes._log_many(table, "insert", [(k, None, back[k]) for k in keys])
        if table is BELIEFS:  # who said it comes back with the belief (#3091)
            for change in run:
                await _give_back_links(
                    conn, ids, change["row_id"], (change["before"] or {}).get("entry_links")
                )
    return True
