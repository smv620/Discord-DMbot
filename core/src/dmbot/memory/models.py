"""Campaign memory data: what EntityBot stores about a campaign (docs/PLAN.md, #126).

Internal words only (entity, alias, relation). Anything shown to people uses plain
words instead ("DMbot remembers Belleros is Cerric's mentor").
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # (description_from reads the upload kinds from here)
    from dmbot.memory.description_from import From as DescriptionFrom

# Entity status: new names start as proposed and are used for matching only. The NPC
# tracker and PlotBot read confirmed data only.
PROPOSED, CONFIRMED, REJECTED, MERGED = "proposed", "confirmed", "rejected", "merged"
ENTITY_STATUSES = (PROPOSED, CONFIRMED, REJECTED, MERGED)
FACT_STATUSES = (PROPOSED, CONFIRMED, REJECTED)  # aliases and relations
LIVE = (PROPOSED, CONFIRMED)

# "old": the spelling a name had before the DM fixed it (#2170): matched, never listened for.
ALIAS_KINDS = ("full", "short", "nickname", "title", "misheard", "old")
MENTION_METHODS = ("exact", "sound", "spelling", "context", "dm")
FIX, KEEP = "fix", "keep"  # correction actions

# Where a fact came from. "dm" is the DM's own word; everything else needs confirming.
BACKGROUND_SOURCE = "background"  # a suggestion read from the DM's own story (#2167)
# What kind of upload a kept connection came from (#3742, `memory_link_sources.upload_kind`): the
# DM's own writing (an upload by one of the campaign's DMs at the moment it was read, #5519), or
# unknown (anyone else's, a row from before, or a reader that never said). The graph-improvement
# poster posts a lore quote only from the DM's own writing, so anything else stays generic.
UPLOAD_OWN_WRITING = "own_writing"
UPLOAD_UNKNOWN = "unknown"
UPLOAD_KINDS = frozenset({UPLOAD_OWN_WRITING, UPLOAD_UNKNOWN})
PARTY_SOURCE = "party"  # the faction "The party", made by the rule that links the players (#3036)
# A family link worked out from two stated ones (#2959, #2960): proposed for the DM, never stated
WORKED_OUT_SOURCE = "worked_out"
# DMbot's own answer to "Who is this?" (#3602, slice 4): the one join it may make without the DM,
# through `MemoryStore.join_by_ai` only; the DM confirms or undoes it, and `merge` stays DM-only.
WHO_SOURCE = "who"
# A person's first name added as their short name by rule (#3880, `short_names.py`): proposed only.
SHORT_NAME_SOURCE = "short_name"
# The place DMbot made for its guess at the campaign's setting (#4173 slice 2b): hidden until the
# DM keeps it, and the only place ✅ Keep shows to the players (never one someone else hid).
SETTING_GUESS_SOURCE = "setting_guess"
SOURCES = (
    *("dm", "character", "scan", "cleaner", "undo", "entitybot", "backup", "extractor"),
    BACKGROUND_SOURCE,
    PARTY_SOURCE,
    WORKED_OUT_SOURCE,
    WHO_SOURCE,
    SHORT_NAME_SOURCE,
    SETTING_GUESS_SOURCE,
)

# What the story extractor's claims are (docs/STORY_MEMORY.md, section 1; #1297): proposals
# only, in their own table. A claim is dropped (with a reason) when the rules or consent say no,
# rejected when the DM says no, and confirmed when the DM says yes and the fact is written.
CLAIM_PROPOSED, CLAIM_CONFIRMED, CLAIM_REJECTED, CLAIM_DROPPED = (
    "proposed", "confirmed", "rejected", "dropped",
)  # fmt: skip
CLAIM_STATUSES = (CLAIM_PROPOSED, CLAIM_CONFIRMED, CLAIM_REJECTED, CLAIM_DROPPED)
# How a claim was said: what the DM told the table, what a player said or believes, or what
# someone means to do (never a fact).
# A suggestion read from the DM's own story starts its note with this and keeps a short quote
# until the DM decides; confirming, rejecting or merging it clears the note (#2167).
BACKGROUND_NOTE = "From your background"
HOW_DM, HOW_PLAYER, HOW_PLAN = "dm_said", "player_said", "plan"
HOWS = (HOW_DM, HOW_PLAYER, HOW_PLAN)

# What a character is in the story, one at a time (#1034, owner decision 2026-10-10). A role
# is never a kind of entry: the kind says what a thing fundamentally is ("character"), and
# whether it is a player's character or the DM's NPC is said here. Every character is one or the
# other (owner, 2026-10-23, #2562): a god or a named creature is an NPC, "god" going in its words.
PLAYER_CHARACTER, NPC = "player_character", "npc"
ROLES = (PLAYER_CHARACTER, NPC)
ROLE_LABELS = {PLAYER_CHARACTER: "PC", NPC: "NPC"}
# The kinds a yes-to-all never covers: an idea needs a look, a player character its player (#3553).
# Discord's Add all (`ui.name_background`) and the website's (`web_actions`) share this set.
NEEDS_A_LOOK = frozenset({"concept", PLAYER_CHARACTER})

# What a character links to in the rules (by source and name), never kinds of their own:
# "race" is shown only as the 2014 name, `[Legacy 2014]`. One species and one creature type
# for each character; any number of classes.
SPECIES, CREATURE_TYPE, STAT_BLOCK, CLASS, BACKGROUND = (
    "species", "creature_type", "stat_block", "class", "background",
)  # fmt: skip
LINK_KINDS = (SPECIES, CREATURE_TYPE, STAT_BLOCK, CLASS, BACKGROUND)
# "Lineage" is the word users see (owner, #2959 item 3); the rules data and the code keep "species".
LINK_LABELS = {
    SPECIES: "lineage",
    CREATURE_TYPE: "type",
    STAT_BLOCK: "stat block",
    CLASS: "class",
    BACKGROUND: "background",
}
LINK_SOURCE_MAX = 40
LINK_NAME_MAX = 100
# A language a character knows from the story (#4229): as written, at most this long, given by
# DMbot's read or by the DM. A character with a sheet keeps its languages there instead.
STORY_LANGUAGE_MAX = 60
LANGUAGE = "language"  # a lore language waiting as a question, like a lineage (#4229 slice 1c)
# Who gave a story language (#4229): DMbot's read, the DM, or the DM's no (#4362: the row stays so
# no later read gives it again; every reader skips it).
LANGUAGE_NOT = "not"
GIVEN_BY = ("read", "dm", LANGUAGE_NOT)
LINK_EDITIONS = ("2014", "2024")

NAME_MAX = 100
DESCRIPTION_MAX = 300
PLAYERS_TEXT_MAX = 120  # the players' line for an entry (#2967): the column's limit
DETAIL_MAX = 100
LINE_REF_MAX = 100
LIST_MAX = 50  # examples, mention IDs: the same cap on write and in backups
DM = "dm"
# When a fact happened (#5362, docs/design/fact_times.md): its words and the reader's, and the
# `when_in` value, each at most this long (the columns' own checks), and who said it ("" none).
WHEN_WORDS_MAX = 200
SEEN = "seen"  # it happened as the table watched: happened = learned (fact_times.md 2.3)
WHEN_FROMS = ("", "said", "worked_out", SEEN, DM)


def when_fits(earliest: int | None, latest: int | None, learned: int | None) -> bool:
    """Whether a fact's times hold together (#5362, fact_times.md rule 3), as the database's own
    checks say: a span that doesn't end before it starts, and no part of it after it was learned.
    The store checks it before a write (a twin gains a learned time only when it fits), so the
    database's own error is never what a DM meets; slice 5's Change when refuses in plain words."""
    if earliest is not None and latest is not None and earliest > latest:
        return False
    return learned is None or all(t is None or t <= learned for t in (earliest, latest))


# What state facts say (docs/STORY_MEMORY.md, "State facts"): beings have a condition among
# the first group, items and places among the second. The rules for changing one live in
# `ontology.STATE_CHANGES`.
ALIVE, DEAD, MISSING, CAPTURED, TRANSFORMED, UNKNOWN = (
    "alive", "dead", "missing", "captured", "transformed", "unknown",
)  # fmt: skip
INTACT, DESTROYED, LOST = "intact", "destroyed", "lost"
# A story thread's state (#1662): where it is in the story, in the DM's words. Kept in the same
# table as a condition (one open at a time, a new one closes the old). Not in CONDITIONS: a
# claim's words are never read as one of these, since "the door is open" is not a thread.
HINTED, OPEN, GOING, RESOLVED, ABANDONED = "hinted", "open", "active", "resolved", "abandoned"
THREAD_STATES = (HINTED, OPEN, GOING, RESOLVED, ABANDONED)
# The core kinds of story thread. Threads are the DM's plot notes (CLAUDE.md: DM-screen content),
# so lookup and recall keep them from anyone who may not see secrets.
THREAD_TYPES = ("thread", "quest", "mystery", "hook", "goal", "promise")
# A deed the DM recorded (#1732): something a player character or the party did that mattered to
# someone. A kind under `event`. Like a thread it is the DM's own note, so lookup and recall keep it
# from anyone who may not see secrets.
DEED = "deed"
DID, AFFECTED = "did", "affected"  # who did it (doer → deed); who it mattered to (deed → them)
DM_ONLY_TYPES = (*THREAD_TYPES, DEED)
DEED_TEXT_MAX = 200  # what the DM types for a deed
DEED_NAME_MAX = 100  # an entry's name is at most this; the full words are its description
DEED_VIEWERS_MAX = 5  # whom one deed can matter to
# What kind of deed it was, for the story graph's summary (#3236): kept in the `did` connection's
# detail. Empty is allowed and reads as "other deeds". Fixed words only; code never takes a kind
# from a model's free text.
DEED_KINDS = ("attack", "kill", "rescue", "save", "steal", "help")
BEING_CONDITIONS = (ALIVE, DEAD, MISSING, CAPTURED, TRANSFORMED, UNKNOWN)
THING_CONDITIONS = (INTACT, DESTROYED, LOST, UNKNOWN)
CONDITIONS = (*BEING_CONDITIONS, INTACT, DESTROYED, LOST)
# Only these stop something from acting; the rest are soft (a missing NPC turning up is news).
ENDED = (DEAD, DESTROYED)

_ID = re.compile(r"^[0-9a-f]{32}$")


class MemoryRuleError(ValueError):
    """A write the memory rules refuse. The message is plain enough to show a DM."""


class FoldJoinFailed(RuntimeError):
    """`add_entity(fold=True)`'s join failed, so its one write made nothing (#5215 slice 3): the
    caller makes the name again without the join, as an ordinary waiting name. Any other failure
    is the write's own and is raised as it is."""


class TooLateToUndo(MemoryRuleError):
    """Undo of a change the change log no longer holds: older than the days Undo works
    for (#164), so it was pruned after a session."""


def days(n: int) -> str:
    return f"{n} day" if n == 1 else f"{n} days"


@dataclass(frozen=True, slots=True)
class Heard:
    """How many lines of one speaker named an entry in a session, kept at its end
    (memory_heard) for ranking hints."""

    entity_id: str
    speaker_id: int
    times: int


@dataclass(frozen=True, slots=True)
class HeardCount:
    entity_id: str
    times: int
    last_session_at: int | None  # when the last session it was said in started


def new_id() -> str:
    return uuid.uuid4().hex


def is_id(value: object) -> bool:
    return isinstance(value, str) and bool(_ID.match(value))


def clean_text(text: str, limit: int = NAME_MAX) -> str:
    """Collapse spaces and check length. Raises MemoryRuleError when empty or too long."""
    cleaned = " ".join(unicodedata.normalize("NFC", text).split())
    if not cleaned:
        raise MemoryRuleError("A name can't be empty.")
    if len(cleaned) > limit:
        raise MemoryRuleError(f"That's too long (at most {limit} characters).")
    return cleaned


def name_key(text: str) -> str:
    """How names are compared: case, accents, apostrophes and hyphens ignored.

    "Ka'zeth", "kazeth" and "Ka-Zeth" are the same key; "Ka Zeth" is not (a split name
    is a different thing heard, which the Transcript Cleaner handles).
    """
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    letters = "".join(c for c in decomposed if not unicodedata.combining(c))
    letters = re.sub(r"['’ʼ`\-]", "", letters)
    return " ".join(re.sub(r"[^\w\s]", " ", letters).split())


_POSSESSIVE = re.compile(r"['’]s\b")


def spelling_key(text: str) -> str:
    """A name or a stretch of speech as the secret-said-aloud question compares it (#1407):
    "Auril's frost" is Auril too, so a possessive goes before the usual `name_key` (on both sides,
    or "Dragon's Rest" never meets itself). Entries with one key are one name to the question."""
    return name_key(_POSSESSIVE.sub("", text))


# A spelling box holding "Name pronounced …" is the sound, not the spelling (#2332). It needs
# words after the cue, so a name like "Pronouncer Vex" or a bare "Sounds Like" still saves. Shared
# by Discord's name card and the website's All names page, so both refuse it.
PRONOUNCED = re.compile(r"\b(?:pronounced|sounds? like)\s+\S", re.IGNORECASE)


def lookup_key(text: str) -> str:
    """`name_key`, falling back to plain lower case for names that are all punctuation,
    so every name has a key. Raises MemoryRuleError when the key is too long."""
    key = name_key(text) or " ".join(text.casefold().split())
    if not 0 < len(key) <= NAME_MAX:
        raise MemoryRuleError(f"That's too long (at most {NAME_MAX} characters).")
    return key


def check_status_change(old: str | None, new: str, source: str) -> None:
    """Only the DM confirms, un-rejects, or changes something confirmed. Anything else
    may only propose, or drop a proposal ("Only DM-confirmed facts count")."""
    if source == DM or old == new:
        return
    if new == CONFIRMED or old in (CONFIRMED, REJECTED):
        raise MemoryRuleError("Only the DM can confirm or change that.")


@dataclass(frozen=True, slots=True)
class NewName:
    """One name from a list the DM gave (📥 Add many): saved with its other names and
    secret names, all in one change."""

    name: str
    type: str
    status: str
    others: tuple[str, ...] = ()
    secrets: tuple[str, ...] = ()
    role: str | None = None  # for a character: player character, NPC or god
    note: str = ""  # shown with a suggestion until the DM decides (a quote, how it was found)
    # Where the note's words came from (#5333, `description_from`): None is unknown, never quoted.
    note_from: DescriptionFrom | None = None
    place_level: str | None = None  # how big a place is, as the reader found it (#4173)
    form: str | None = None  # a place's form, water or route, as the reader found it (#4173 6a)
    # Not held back from the players: the DM said the world knows this name (an upload's "World
    # general knowledge", #2959). The list of who knows it follows once the DM confirms the name.
    shown: bool = False
    # An item the unique-item judge kept (#3373) is stored as one particular thing (#3618), so a
    # second owner is flagged; None leaves it to the name guess and the DM's switch.
    unique: bool | None = None
    # The players' line (#2967 slice a): only from an upload the DM said the players know all of;
    # "" for none. A line longer than `PLAYERS_TEXT_MAX` is not stored (the DM writes one).
    players_text: str = ""
    # A character's lineage and classes the text states (#2959 item 3): written as its rules links
    # in the same change, so the one Undo takes them back with the name. Ignored for anything else.
    traits: tuple[Trait, ...] = ()


@dataclass(frozen=True, slots=True)
class Trait:
    """A lineage or a class a lore read found for a new character (#2959 item 3), as a rules link
    to write: `kind` is `SPECIES` (shown as "lineage") or `CLASS`; `known` with its `rules_source`
    and `edition` when the rules data has it, else the text's own words."""

    kind: str
    name: str
    rules_source: str = ""
    edition: str | None = None
    known: bool = False


@dataclass(frozen=True, slots=True)
class StoryLanguage:
    """A language a character knows from the story (#4229), kept beside the sheets: "Elvish" (one
    of the SRD's, `srd`) or the campaign's own tongue. `given_by` is "read" until the DM checks it
    ("dm"); a row the DM said no to ("not", #4362) is never handed out by the store's readers."""

    id: str
    entity_id: str
    name: str
    srd: bool
    given_by: str  # GIVEN_BY


@dataclass(frozen=True, slots=True)
class Known:
    """One language someone at the table knows, and where DMbot has it from (#4229): "sheet" (the
    character's sheet, the source of truth), or the story ("read" by DMbot, or the "dm"'s word)."""

    name: str
    source: str  # "sheet", "read" or "dm" (never the DM's no: the readers skip it, #4362)


@dataclass(frozen=True, slots=True)
class RuleLink:
    """A character's link to a rules entry: its species, creature type, stat block, class
    or background, by source and name. A name the rules data doesn't have keeps its plain
    words and is marked not known ("not in DMbot's rules")."""

    id: str
    entity_id: str
    kind: str  # LINK_KINDS
    rules_source: str  # "srd52", "srd51", "homebrew", ...; "" when not known
    name: str
    edition: str | None  # "2014" is shown as [Legacy 2014]
    known: bool
    created_at: int


@dataclass(frozen=True, slots=True)
class MoreNames:
    """New other names and secret names for a name DMbot already knows, from a list the
    DM gave (📥 Add many, #369): saved in the same change as the list's new names."""

    entity_id: str
    others: tuple[str, ...] = ()
    secrets: tuple[str, ...] = ()
    # Saved as suggestions, not as the DM's word: names an AI read found for a character the DM
    # confirmed already (#3034). The entry stays as it is.
    proposed: bool = False


@dataclass(frozen=True, slots=True)
class Entity:
    id: str
    type: str
    name: str
    description: str
    status: str
    merged_into: str | None
    source: str
    created_at: int
    played_by: int | None = None  # the Discord user playing this player character
    role: str | None = None  # player character, NPC or god: for a character only (ROLES)
    needs_look: bool = False  # moved here from an older kind: the DM keeps, links or deletes it
    # An item of which only one exists (Heartseeker, not a longbow). None: nobody said, so a
    # proper name means yes (`looks_named`); the DM's switch on the name card sets it.
    unique_item: bool | None = None
    # A clue only some people know (#1649): the DM's switch. Who knows it is its confirmed
    # `knows` facts. Meaningful for a clue only; off for everything else.
    audience_limited: bool = False
    # The campaign's party (#1655): one group per campaign whose members are its confirmed player
    # characters, worked out in code and not stored fact by fact.
    party: bool = False
    # The DM's "Players don't know this one yet" (#2321): the entry is the DM's alone for now, like
    # a clue only some people know, but with no audience to track. Any kind of entry.
    hidden_from_players: bool = False

    # Written before pronouns were kept out of the suggestions (#2358): such a suggestion that is a
    # pronoun ("We", "I'll") is not offered again. Set by the database for the rows that existed.
    made_before_name_gate: bool = False
    # For an event, clue or item entry: the evidence it faked (the planted ledger), by id (#2409).
    manipulated_by: str | None = None
    # A person the story describes but never names (#2790): "Ken's sister", "a hooded figure". It
    # has no alias, so no name match finds it; `unnamed_what` is what the story calls them,
    # `unnamed_anchor` the entry they hang off (none for a hooded figure) and `unnamed_role` the
    # relationship. The label is built from these when shown (`unnamed.label`), never stored.
    unnamed: bool = False
    unnamed_anchor: str | None = None
    unnamed_role: str | None = None
    unnamed_what: str | None = None
    # What the players know this entry is or does, one short line (#2967): separate from the DM's
    # `description`, which never feeds it. None: no line.
    players_text: str | None = None
    # Whether the players are shown this entry, worked out by the lookup from the gate (the party's
    # view of the lists of who knows what, #2995). None: not asked (a hand-made entry in a test, or
    # a campaign with no player character yet, or an entry still only suggested): the flags answer.
    seen_by_party: bool | None = None
    # How big a place is (#4173): one of `place_levels.LEVELS`, or None when nobody knows. A place
    # only. `place_level_from` says who said it ("read": DMbot, from the lore's words; "dm": the
    # DM), so a size the DM never checked is shown as DMbot's read, never as a fact.
    place_level: str | None = None
    place_level_from: str | None = None
    # The campaign's setting (#4173 slice 2a): the one place the whole story is in (Faerûn). A new,
    # smaller place sits inside it unless something says otherwise.
    setting: bool = False
    # Who made it the setting (#4173 slice 2b): "read" (DMbot's guess from the adventure, until the
    # DM keeps it), "dm", or "declined" (the DM said it isn't, so DMbot never guesses again).
    setting_from: str | None = None
    # A place's form (#4173 slice 6a): None for an area (the default), "water" (a lake, bay, sea or
    # river) or "route" (a named road, trade route or pass). Water and route places stand outside
    # the size order. `form_from` says who said it, as for the size.
    form: str | None = None
    form_from: str | None = None
    # A route's stated length (#4255): the source's words, with an amount and a unit (hours, days or
    # miles) when the words give one, "about" (`length_approx`), and who gave it (`length_from`:
    # "read" or "dm"). Only on a route; `memory/route_length.py`.
    length_words: str | None = None
    length_amount: float | None = None
    length_unit: str | None = None
    length_approx: bool = False
    length_from: str | None = None
    # A description, not a name (#5173): a thing or a place the story singles out and keeps coming
    # back to. None for a name; otherwise the words exactly as the story said them, without an
    # article ("gemstone mine", "Easthaven ferry"), written into a sentence as "the gemstone mine"
    # (`entity_words.in_sentence`). Back to None when the DM gives it a name.
    described: str | None = None

    @property
    def setting_guessed(self) -> bool:
        """Is this the setting only as DMbot's guess from the adventure, not yet kept?"""
        return self.setting and self.setting_from == "read"

    @property
    def form_read(self) -> bool:
        """Is the form DMbot's own read, not yet the DM's word?"""
        return self.form is not None and self.form_from != "dm"

    @property
    def place_level_read(self) -> bool:
        """Is the size DMbot's own read, not yet the DM's word?"""
        return self.place_level is not None and self.place_level_from != "dm"

    @property
    def unseen_by_players(self) -> bool:
        """The DM alone sees this entry: a clue only some know, one the players don't know yet, or
        a person the story never named (#2790). What lists, cards, answers and recaps hide from
        everyone but a DM."""
        if self.seen_by_party is not None:
            return not self.seen_by_party
        # (an unnamed person is also kept out of the names a spelling fix may complete: safe, and
        # at worst it fixes one line fewer)
        return self.audience_limited or self.hidden_from_players or self.unnamed

    @property
    def is_unique(self) -> bool:
        """Only one of this item exists (the DM's word, else whether its name is a proper
        name). Meaningless for anything but an item."""
        return looks_named(self.name) if self.unique_item is None else self.unique_item

    @property
    def is_player_character(self) -> bool:
        return self.role == PLAYER_CHARACTER

    @property
    def kind_key(self) -> str:
        """The key the lists and the kind menus use: `npc` or `player_character` for a character
        with that role, else the kind itself."""
        if self.type == "character":
            return {PLAYER_CHARACTER: "player_character", NPC: "npc"}.get(
                self.role or "", "character"
            )
        return self.type


@dataclass(frozen=True, slots=True)
class Opinion:
    """An impression (a viewer's feeling about a subject) or an attitude (a group's or place's
    feeling toward a whole people) the DM set (#1655). A newer one for the same pair closes the
    older, so the history stays: `closed_at` is None while it is the current one."""

    id: str
    holder_id: str  # the viewer (an impression) or the group or place (an attitude)
    target_id: str  # the subject (an impression) or the people (an attitude)
    score: int
    weight: int
    source: str
    from_session_at: int | None
    created_at: int
    closed_at: int | None


_ARTICLES = frozenset({"a", "an", "the"})


def looks_named(name: str) -> bool:
    """Is this a proper name (Heartseeker, The Sun Blade) rather than a kind of thing (a
    longbow)? A guess to start from: any capitalised word counts, once a leading article is
    set aside. The DM can switch it on the item's name card, so it never has to be right."""
    words = name.split()
    if words and words[0].casefold() in _ARTICLES and len(words) > 1:
        words = words[1:]
    return any(w[:1].isupper() for w in words)


@dataclass(frozen=True, slots=True)
class State:
    """One thing's condition for a time: alive, dead, intact, destroyed… The one with no
    `closed_at` is the current one; a new condition closes it and the history is kept, with
    when it changed (`from_session_at`, else `created_at`) and who said so (`source`)."""

    id: str
    entity_id: str
    condition: str
    from_session_at: int | None
    source: str
    created_at: int
    closed_at: int | None = None

    @property
    def since(self) -> int:
        return self.created_at if self.from_session_at is None else self.from_session_at


@dataclass(frozen=True, slots=True)
class Alias:
    id: str
    entity_id: str
    text: str
    key: str
    kind: str
    used_by: str | None
    secret: bool  # DM-only: a secret identity ("the hooded stranger" is Belleros)
    status: str
    sound_codes: tuple[str, ...]
    source: str
    created_at: int
    said_as: str | None = None  # how the recap's narrator says it (#1419); never on a secret name


# How two people know each other (#3881, Supervisor's ruling): one `knows` relationship with this
# in its own column, lowest first. It only moves up (aware → met), except by the DM.
KNOWS_AWARE, KNOWS_MET = "aware", "met"
KNOWS_HOWS = ("", KNOWS_AWARE, KNOWS_MET)
# How an item changed hands (#4115): why a holder's `owns` or `carries` ended. Fixed words, shown
# as history ("sold it to Belleros"); None is "used to have it".
END_REASONS = ("sold", "gave", "traded", "stolen", "lost")


def knows_rank(how: str | None) -> int:
    """Where a `knows_how` stands: "" lowest, then "aware", then "met"."""
    return KNOWS_HOWS.index(how) if how in KNOWS_HOWS else 0


@dataclass(frozen=True, slots=True)
class Relation:
    id: str
    subject_id: str
    predicate: str
    object_id: str
    detail: str
    confidence: float
    status: str
    source: str
    mention_ids: tuple[str, ...]
    from_session_at: int | None
    to_session_at: int | None
    from_game_time: int | None
    to_game_time: int | None
    secret: bool
    created_at: int
    # The version of its relationship's definition it was written under (#1189).
    definition_version: int = 1
    # Kept from the players until the table has said it (#2404); a backstory connection starts so.
    unrevealed: bool = False
    # A family connection whose detail is a role that reads one way, written by a DM (#2457).
    directional: bool = False
    # How a pronoun was settled (#2790), in fixed words: the DM's card only, never a player's.
    decided: str | None = None
    # The secret other name a join moved it through (#3037): a character that holds that name
    # sees this connection on that name's own node, whatever else it knows. None for the rest.
    via_alias_id: str | None = None
    # How two people know each other, on a `knows` only (#3881): "met", "aware" (heard of them, a
    # tale, a vision) or "" (the story doesn't say, shown as plain "knows"). Between two people
    # only. It only moves up, except by the DM.
    knows_how: str = ""
    # Why an `owns` or `carries` ended (#4115): one of END_REASONS, or None when the story didn't
    # say. Only on an ended tie.
    end_reason: str | None = None
    # The DM's direction for it (#4154): None reads as its kind's default (`link_words.BOTH_WAYS`),
    # True both ways (A ↔ B), False one way, from the first name. A row the DM set on a campaign's
    # own two-way kind is never None (#4354).
    both_ways: bool | None = None
    # DMbot assumed it from where the story was (#4173 slice 3: a place's parent, never stated):
    # "(assumed)" on the DM's card, held back from the players, until the DM says ✅ That's right
    # or a stated parent replaces it.
    assumed: bool = False
    # A route's state, on a `route_to` only (#4173 slice 6d): "" (known: the way exists),
    # "travelled" (a journey from the first place to the second, in the session `from_session_at`
    # gives) or "planned" (the table means to go that way: never where anyone is). `route_words`.
    route_state: str = ""
    # A route's stated length (#4255): the source's words, with an amount and a unit (hours, days or
    # miles) when the words give one, "about" (`length_approx`), and who gave it (`length_from`:
    # "read" or "dm"). Only on a route; `memory/route_length.py`.
    length_words: str | None = None
    length_amount: float | None = None
    length_unit: str | None = None
    length_approx: bool = False
    length_from: str | None = None
    # A kept hand-over (#4170): how the item came to this holder (one of END_REASONS, "" for any
    # other connection) and from whom (an entry id, ""): a tie of theirs kept after it is kept
    # already ended (`backstory_keep.handed_away`). Only on an `owns` or `carries`.
    hand_over: str = ""
    hand_over_from: str = ""
    # When it happened and when it was learned (#5362, docs/design/fact_times.md). Happened: the
    # story's words, a span of game minutes only when code worked one out from the clock (never
    # the AI's sum), who said it ("said", "worked_out", "seen", "dm", "" for none), and where it
    # sits in a season or a moon (`timebot.named_times.NamedTime.to_json`, "" for none). Learned:
    # the game minute when the table first heard it, None when not known (no clock running, no
    # line, a split party with no group). Nothing happened after it was learned (rule 3).
    when_words: str = ""
    when_earliest: int | None = None
    when_latest: int | None = None
    when_from: str = ""
    when_in: str = ""
    learned_game_time: int | None = None


@dataclass(frozen=True, slots=True)
class Correction:
    id: str
    heard: str
    heard_key: str
    entity_id: str | None
    action: str
    source: str
    created_at: int


@dataclass(frozen=True, slots=True)
class Flag:
    id: str
    kind: str
    relation_id: str
    other_id: str | None
    status: str
    created_at: int


@dataclass(frozen=True, slots=True)
class SaidAsSuggestion:
    """A spelling to offer for how the recap narrator says a name (#2171): the name's entry, its
    name as the DM knows it, the other spelling it keeps being heard as, and how often."""

    entity_id: str
    name: str
    heard: str
    times: int


@dataclass(frozen=True, slots=True)
class PeopleSuggestion:
    """One question for the DM from "a name, then an answer" (#1188): `name`, a new name
    for the person `user_id` (kind "name", `row_id` the waiting name), or `name`, a
    character that person may play (kind "plays", `row_id` the waiting link). `times` is
    how often they answered to it; `shown` the person's name as the DM knows it."""

    kind: str
    user_id: int
    name: str
    row_id: str
    character_id: str | None = None
    times: int = 0
    shown: str = ""


@dataclass(frozen=True, slots=True)
class SplitName:
    """What "These are separate names" did (#3383): the parts of the list, which of them are new
    waiting names and which were already held and joined quietly."""

    parts: tuple[str, ...]
    made: tuple[str, ...]
    joined: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GroupHint:
    """A known group a waiting list of names may be ("Batman and Robin" = the Dynamic Duo, #3383):
    which of the listed names already belong to it and which do not. Names only."""

    group_id: str
    group_name: str
    members: tuple[str, ...]
    others: tuple[str, ...]  # listed names that are not (yet) members of it


@dataclass(frozen=True, slots=True)
class GroupJoined:
    """What "Yes, that group" or "They're a group" did: the group, the listed names, those that
    were already entries (joined as members) and those made as waiting names."""

    group_id: str
    group_name: str
    parts: tuple[str, ...]
    joined: tuple[str, ...]
    made: tuple[str, ...]
    # Listed names left out: a known entry that is not a character, or a name DMbot can't keep.
    skipped: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class WaitingJoin:
    """One of DMbot's own joins (#3602, slice 4) the DM has not confirmed or undone: the batch (its
    Undo), the entry it joined to and the name that was joined (the waiting entry it came from)."""

    batch: int
    keep_id: str
    gone_id: str
    spelling: str
    keep_name: str
    made_at: int


@dataclass(frozen=True, slots=True)
class Written[T]:
    """A write's result, with the change-log batch to pass to `undo` (None: nothing
    changed, for example the fact was already known)."""

    value: T
    batch: int | None
    # A session's new name said only while the party was split (#4037): "group" (the group that
    # heard it knows it) or "unknown" (which group can't be told: nobody does), for the caller to
    # tell the DM; "" otherwise. (`confirm_kinds` counts both in `split_counts`.)
    split: str = ""
    split_counts: tuple[int, int] = (0, 0)
    # The heard spellings a yes turned into "change to" rules (#5133 slice 3c-2b), for the reply.
    rules: tuple[str, ...] = ()


# Names one merge takes: the bot, the website and the database door agree (#2426).
MERGE_MANY_MAX = 50

# ---- beliefs: who believes a connection, and how strongly (#2409; STORY_MEMORY section 9) ----

TRUTH, PARTY, PC_VIEW, NPC_VIEW = "truth", "party", "pc", "npc"
# Common knowledge (#4537, docs/design/party_knowledge.md §4): what any inhabitant would know. One
# per campaign, with no entry of its own; a row it holds is known to every character, now or later.
EVERYONE = "everyone"
PERSPECTIVE_KINDS = (TRUTH, PARTY, PC_VIEW, NPC_VIEW, EVERYONE)
THEORY, ACCUSATION, REVEALED_FACT = "theory", "accusation", "revealed_fact"
FALSE_EVIDENCE, SECRET_PLOT = "false_evidence", "secret_plot"
MAGICALLY_VERIFIED, EVASION_UNDER_MAGIC = "magically_verified", "evasion_under_magic"
# A point of view believes a speaker deliberately lied (#3091): not the same as being mistaken, the
# lie is about the speaker as well as the statement. Both say the connection is false for that
# point of view (so the confidence, how sure it is TRUE, is below 1.0), and both name who lied.
SUSPECTED_LIE, KNOWN_LIE = "suspected_lie", "known_lie"
LIE_STATUSES = (SUSPECTED_LIE, KNOWN_LIE)
BELIEF_STATUSES = (
    THEORY, ACCUSATION, REVEALED_FACT, FALSE_EVIDENCE, SECRET_PLOT, MAGICALLY_VERIFIED,
    EVASION_UNDER_MAGIC, SUSPECTED_LIE, KNOWN_LIE,
)  # fmt: skip
# Why a belief changed (#3091): it revises an earlier belief of the same point of view (`update`,
# `retraction`), is a competing theory beside it on another connection (`branch`), or was passed on
# from another point of view (`told`).
UPDATE, BRANCH, RETRACTION, TOLD = "update", "branch", "retraction", "told"
CHANGE_KINDS = (UPDATE, BRANCH, RETRACTION, TOLD)
KNOWN = 1.0  # a belief at this confidence is something the perspective holds as fact
EVIDENCE_MAX = 20  # pointers a belief may cite
EVIDENCE_ID_MAX = 100


@dataclass(frozen=True, slots=True)
class Perspective:
    """Who holds beliefs: The truth, The party, or one character (a player character or an NPC)."""

    id: str
    kind: str
    entity_id: str | None
    created_at: int


@dataclass(frozen=True, slots=True)
class Belief:
    """One perspective's belief in one connection (the assertion), with the evidence it points at
    by id. History is kept; the row with the highest `seq` for a pair is the current one."""

    id: str
    perspective_id: str
    relation_id: str
    confidence: float
    status: str
    session_at: int | None
    evidence_ids: tuple[str, ...]
    seq: int
    recorded_at: int
    pinned: bool = False  # the DM's 📌 100% truth (#2447): only on The truth's belief
    derived_from: str | None = None  # the earlier belief this one revises or came from (#3091)
    change_kind: str | None = None  # how: one of CHANGE_KINDS; kept when the earlier one is gone
    game_time: int | None = None  # game minutes it was made at, live in a session; None: not known

    @property
    def known(self) -> bool:
        return self.confidence >= KNOWN
