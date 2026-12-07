"""Find a name and its card (docs/PLAN.md, "Names at scale", step 2; #126).

🔍 Find a name (a one-field form, or `/dmbot names find:` with Discord's type-ahead)
opens a **name card**: what it is, when it was last heard, its other names, its secret
names (the campaign's DMs only) and its connections, with ✏️ Fix spelling, Change what it
is and 🗑 Remove this name (asks first; Undo) first, then Also called…, Edit other
names (⭐ main name, 🤫 secret, ✖ not this name), 🔗 Same as…, 🧭 Connect to… and Show
all. Everything answers from the in-memory copy of the names, refreshed right after
DMbot's own changes. Only the campaign's DMs and server managers, privately; every press
checks again.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import re
import time
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import discord
from discord import app_commands

from dmbot.campaigns import Campaign
from dmbot.discord_limits import MESSAGE_MAX
from dmbot.memory import (
    hand_over,
    kin,
    link_edits,
    name_edits,
    next_words,
    place_levels,
    route_words,
    tags,
    whereabouts,
)
from dmbot.memory.backstory_keep import undo_batches
from dmbot.memory.entity_words import in_sentence
from dmbot.memory.gate import NameGuard, safe_label
from dmbot.memory.kinds import kind_phrase
from dmbot.memory.link_words import (
    CARD_BACK,
    CONNECTION_BACK,
    CONNECTION_WORDS,
    KIN,
    KNOWS_HOW_BACK,
    OLD_FEELINGS,
    ONE_WAY_BACK,
    back_after,
    back_words,
    campaign_back,
    connection_words,
    for_reader,
    link_words,
    pair_words,
    reads_both_ways,
)
from dmbot.memory.lookup import CampaignLookup
from dmbot.memory.models import (
    CLASS,
    CONFIRMED,
    DM,
    DM_ONLY_TYPES,
    LINK_LABELS,
    MERGED,
    PLAYERS_TEXT_MAX,
    PRONOUNCED,
    PROPOSED,
    REJECTED,
    SPECIES,
    Alias,
    Entity,
    MemoryRuleError,
    Relation,
    RuleLink,
    TooLateToUndo,
    Written,
    days,
    is_id,
    name_key,
)
from dmbot.memory.ontology import CORE_TYPES, DISGUISED_AS, FALLBACK_PREDICATE
from dmbot.memory.search import MAX_RESULTS, Match, find, said_lately
from dmbot.memory.standing import dm_line_word
from dmbot.memory.store import NO_LENGTH, SAID_AS_MAX, SETTING_LEVELS, MemoryStore
from dmbot.mentions import NO_PINGS
from dmbot.said_as import suggest as said_as_suggest
from dmbot.timebot.calendar import Calendar
from dmbot.transcript.respell import contains, done_note, left_note, recaps_note, undone_note
from dmbot.ui import (
    all_names,
    languages_card,
    logic,
    party_card,
    party_tell,
    place_links,
    place_size,
    place_world,
    player_id,
    split_words,
    told_name,
)
from dmbot.ui import companion as companion_ui
from dmbot.ui import route_condition as route_condition_ui
from dmbot.ui import thread_parts as thread_parts_ui
from dmbot.ui.dmbot_commands import (
    VIEW_TIMEOUT_S,
    _answer_first,
    _bot,
    _Button,
    _failed,
    _is_manager,
    _Menu,
    _replace,
    _Select,
    _send,
    _tell,
)
from dmbot.ui.names import (
    GIVE_IT_A_NAME,
    GONE,
    KIND_SHORT,
    KINDS,
    NOT_AVAILABLE,
    PC,
    SAME_AS_DESCRIBED,
    _campaign_for,
    _md,
    _memory,
    _UserSelect,
    already_known,
    changed,
    known_as,
    scene_line,
    scene_of,
    seen_for,
    sees_secrets,
    split_names,
)
from dmbot.ui.remembered_players import add_remembered
from dmbot.ui.who_knows import (
    ALREADY,
    NO_LONGER_COMMON,
    NOTHING_TO_UNDO,
    UNDONE,
    UNDONE_PARTLY,
    WhoKnowsMenu,
    called,
    common_done,
    knows_line,
    pick_choices,
    taken_back,
    who_text,
)

log = logging.getLogger(__name__)
WHO_BUTTON = "👁️ Who knows this?"
THREAD_KINDS = ("thread", "quest", "mystery", "hook", "goal", "promise")  # story threads (#1662)
ITEM = "item"  # only an item, or a kind under item, can be one of a kind
CORE_KINDS = frozenset(t.key for t in CORE_TYPES)
# Why DMbot will ask, for the checks that say so in plain words; any other is "an odd pair".
FLAG_WHY = {
    "place_loop": "That would put a place inside itself",
    "held_twice": "Someone else already has that, and there is only one",
    "acts_after_end": "They were dead or destroyed before this",
    "too_many": "That's more than one place at once",
}
ONLY_ONE = "☝️ Only one of these exists (you said so)."
SPELLING_ONLY = "That looks like how to say the name. Type only how it's spelled here."
SPELLING_AND_SOUND = SPELLING_ONLY + " Put how it sounds in the How to say it box below."
ONLY_ONE_GUESS = "☝️ Taken as the only one (it has a proper name)."
# A state the DM flips (#2321): the label says what pressing does, not what is now.
HIDE_BUTTON = "🙈 Hide from players"
SHOW_BUTTON = "👁️ Show to players"
HIDDEN_LINE = "🙈 Hidden from players. Only you see it."
ONLY_ONE_BUTTON = "☝️ Only one exists"
MORE_THAN_ONE_BUTTON = "Allow more than one"
THREAD_STATE_BUTTON = "🧵 Change state"  # a story thread's buttons (#1662)
THREAD_INVOLVE_BUTTON = "👥 Who's involved"
THREAD_LINK_BUTTON = "📌 Link an event"
CARD_PARTS = 12  # a thread's steps and rewards on its card at most; the rest on 📋 (#4471)
LED_TO_BUTTON = "➡ Led to…"  # a clue, event or thread led to another (#1679)
PROMISE_BY_BUTTON = "🤝 Who promised"  # a promise's buttons (#1674)
PROMISE_TO_BUTTON = "🤝 Promised to"
PROMISE_DUE_BUTTON = "📅 Due"
BOOK_BUTTON = "📖 In my adventure…"  # the DM says who in the adventure this is (#1715)
DEED_BUTTON = "⚔️ Record a deed"  # a player character or the party did something (#1732)
STANDING_BUTTON = "🤝 Reputation"  # how an NPC, group or place feels about the party (#1655)
CLUE_BUTTON = "🔒 Only some know this"  # a clue's list of who knows it (#1649)
ALSO_CALLED = "🏷️ Also called…"  # adds another name; its own icon, not Add a name's (#393)
NOTHING_CHANGED = (
    "Something went wrong and nothing was changed. Press 🔍 Find a name to open it and try again."
)

CARD_MAX = MESSAGE_MAX - 100  # margin kept from before: room for the words a sender adds around it
SHOWN = 3  # per section, then "… and N more"
# A state, not an action: it is a setting that stays until pressed again.
SECRET_OFF = "🤫 Next one is public"
SECRET_ON = "🤫 Next one is secret"
SECRET_FORCED = "You found it by a secret name, so this one is secret too."
SECRET_DENIED_PRESS = "Only the campaign's DM can keep a connection secret."
SECRET_DENIED_SAVE = (
    "Players can see this one, because only the campaign's DM can keep a connection secret."
)
SECRET_ALREADY = "It was already secret, so it stays secret. Remove it and add it again to show it."
DISGUISE_SECRET = "A disguise starts secret. Show it to the players with the 🤫 switch on its card."
SHOW_ALL = "Show all ▾"
NOTHING_MORE = "That list has changed. Open the name card again to see it."
NOTE_MAX = 600  # what just changed, above the card
NAME_LIMIT = 100  # what a form field may hold

BACK = ":back"  # a "how" picked from the other name's side ("has as members…")


def fact_words(r: Relation, subject_kind: str = "", *, feeling: bool = False) -> str:
    """How one fact reads between its two names. On the catch-all, the words it was said in
    ("sworn on the ashes of") are the fact's own label (#1303); otherwise the relationship's.
    `subject_kind` is the first name's kind, so a character's place reads "was last seen in",
    never "is in" (#3363). `feeling`: the reader is the DM, who alone is told how a name feels about
    another (#3610)."""
    if r.predicate == FALLBACK_PREDICATE and r.detail:
        # transcript words: never let them format or ping. In quotes, so the table's own words are
        # not taken for DMbot's wording (#3033); the back side reads "is linked (“…”) to".
        return f"“{_md(r.detail)}”"
    return link_words(
        r.predicate,
        r.detail,
        r.directional,
        subject_kind,
        feeling=feeling,
        knows_how=r.knows_how if r.predicate == "knows" else None,
        route_state=r.route_state,  # (a journey or a plan, #4173 slice 6d)
        # (an old sighting reads "was in", #4569; only a place tie can be one)
        ended=r.predicate == "located_in" and r.to_session_at is not None,
    )  # (family reads with its role: "is the niece of"; a knows says whether they met, #3881)


def _guard(lookup: CampaignLookup) -> NameGuard:
    """The names this card's reader must not be told (#3153), ready to check a label against. Empty
    for a DM, who is given the whole lookup."""
    return NameGuard(lookup.guarded, allowed=(e.name for e in lookup.entities.values()))


def _safe(r: Relation, guard: NameGuard) -> Relation:
    """The connection, its own catch-all words blanked when they name an entry or a spelling the
    reader may not be told ("swore on Veil's grave" with Veil hidden)."""
    if r.predicate != FALLBACK_PREDICATE or not r.detail or not guard:
        return r
    safe = safe_label(r.detail, guard)
    return r if safe == r.detail else dataclasses.replace(r, detail=safe)


def sentence(lookup: CampaignLookup, r: Relation, *, feeling: bool = False) -> str | None:
    """ "Ulfgar is a member of Frostwolf tribe", or None if either end is gone. One that reads both
    ways says it of the two together, "Cerric and Wit are rivals" (#4154: `pair_words`, the same
    words as the website's)."""
    subject, obj = lookup.entities.get(r.subject_id), lookup.entities.get(r.object_id)
    if subject is None or obj is None:
        return None
    shown = _safe(r, _guard(lookup))
    # (as this reader is shown it, as on the website: a player's old friend line is a one-way
    # "knows", #3611)
    predicate, detail = for_reader(shown.predicate, shown.detail, feeling=feeling)
    if reads_both_ways(predicate, detail, r.directional, r.both_ways, r.route_state):
        words = pair_words(predicate, _md(detail), r.knows_how if predicate == "knows" else None)
        return f"{subject.name} and {obj.name} {words}"
    words = fact_words(shown, subject.type, feeling=feeling)
    return f"{subject.name} {words} {obj.name}"


# Kinds whose "other way round" reading is not offered in the menu: Discord allows 25 options, and
# these are the rarest ways to say it ("is owed an oath by"). They still read both ways on a
# card and in the edit menus; the other way round is one tap on the same name's card.
NO_BACK_OPTION = frozenset({"located_in", "sworn_to", "captive_of", "founded", "disguised_as"})


# Kinds with words but not in the "How is it connected?" menu: Discord's menu holds 25 options and
# is full. A companion travels with a player character or the party (#3176): the session readers
# and the DM's own button propose it, not this menu.
# Not in the generic menu: a companion's is proposed by the readers, and so are two places beside
# each other (#4173 slice 6a), which the DM confirms like any suggestion; a place card's own control
# for them follows (Discord's menu holds 25, and this one is full).
NOT_IN_MENU = frozenset({"travels_with", "next_to", "route_to"})  # (route_to: 6d part 3)


def connect_choices(name: str) -> list[tuple[str, str, str | None]]:
    """(value, label, description) for "How is it connected?": each connection from this
    name's side, each followed by the same one the other way round."""
    out: list[tuple[str, str, str | None]] = []
    for p, w in CONNECTION_WORDS.items():
        if p in NOT_IN_MENU:
            continue
        out.append((p, logic.shorten(f"{name} {w}…", logic.OPTION_LABEL_MAX), None))
        if p in CONNECTION_BACK and p not in NO_BACK_OPTION:
            label = logic.shorten(f"{name} {CONNECTION_BACK[p]}…", logic.OPTION_LABEL_MAX)
            out.append((p + BACK, label, "The other way round"))
    return out


def cut(text: str, limit: int) -> str:
    """`text` within `limit` characters, cut after a whole entry (never inside **bold**)."""
    if len(text) <= limit:
        return text
    head = text[: limit - 1]
    at = max(head.rfind("\n"), head.rfind(", "), head.rfind("; "))
    return (head[:at] if at > 0 else head).rstrip(",; ") + "…"


def _who(names: CampaignLookup, entity_id: str) -> str:
    """A name with its kind, so two buttons never read the same: "Bell (NPC)"."""
    entity = names.entities.get(entity_id)
    return f"{entity.name} ({_kind(entity.kind_key)})" if entity is not None else "?"


def _kind(type_key: str) -> str:
    return KIND_SHORT.get(type_key, type_key)


def _more(items: list[str], sep: str = ", ") -> str:
    shown = sep.join(items[:SHOWN])
    return shown + (f" … and {len(items) - SHOWN} more" if len(items) > SHOWN else "")


# A kept entry that is the story's description of a thing or a place, not a name (#5173)
DESCRIBED_LINE = "\n🔖 Described in the story, no name of its own."


@dataclass(frozen=True)
class Row:
    """One connection as the card reads it from this name's side."""

    id: str
    words: str  # "is a member of"
    other: str  # the other name, as typed
    secret: bool
    relation: Relation
    after: str = (
        ""  # words after the name, for the few that read "is where **Tavin** was last seen"
    )
    learned: str = ""  # " · learned on Day 5" on a visit with a learned time (#5362)
    # The DM's own line under the visit the players see as last known, naming a newer one kept from
    # them (#5417, fact_times.md 8, answer 2); "" everywhere else, and always on a player's card.
    also: str = ""


# A place's parent DMbot assumed from where the story was (#4173 slice 3): the DM's card only
# (players never get the row), with ✅ That's right on the place's own card.
ASSUMED_MARK = " (assumed)"
LENGTH_READ_MARK = " (DMbot read this)"  # (the same words as a place's land or climate, #4255)


def length_after(r: Relation) -> str:
    """A route's stated length after its line (#4255): " · two days by cart", marked when it is
    DMbot's read (only the DM's card ever has one: `_rows` takes it off a player's)."""
    if r.length_words is None:
        return ""
    mark = LENGTH_READ_MARK if r.length_from == place_levels.READ else ""
    return f" · {_md(r.length_words)}{mark}"


LEARNED = " · learned on {day}"  # (when the table learned a visit, #5362; nothing when not known)


def learned_after(r: Relation, calendar: Calendar | None) -> str:
    """When the table learned it, after its line (#5362, fact_times.md 2.1): " · learned on Summer
    5th, 1201 AR", in the campaign's calendar words ("on", the Expert's: it reads as when the table
    learned it, not when the visit happened). Nothing when it isn't known (no clock ran, an
    imported session) or no calendar was read for this card, never a guess. Only a visit has one."""
    if r.learned_game_time is None or calendar is None:
        return ""
    try:
        return LEARNED.format(day=calendar.words(r.learned_game_time))
    except ValueError:  # (a calendar that no longer reads must never stop the card)
        return ""


RIGHT_BUTTON = "✅ That's right"
RIGHT_NOTE = "📍 Noted: **{place}** is in **{parent}**."
ONLY_DM_RIGHT = "Only the DM can say where a place is."
USED_TO_HAVE = "used to have"  # an ended owns or carries, in the DM's edit menus (#4115)
USED_TO_HAVE_BACK = "used to be with"


def _rows(
    lookup: CampaignLookup,
    entity_id: str,
    connections: list[Relation],
    secrets: bool,
    standing: Mapping[tuple[str, str], int] | None = None,
    *,
    history: bool = False,
    calendar: Calendar | None = None,
    also: Mapping[str, str] | None = None,
) -> list[Row]:
    """The connections the card shows, in its order: those that read the same together, in the
    order each reading first appears. A secret one is left out unless `secrets`. This is the one
    list the card, Show all and the Edit a connection menu all read, so they never disagree.
    `standing`: the DM's own Reputation for pairs (`MemoryStore.dm_line_scores`), whose word wins
    on a `knows` line (#3642); read only when `secrets`, so a player's card never shows it."""
    found: dict[str, list[Row]] = {}
    guard = _guard(lookup)
    for r in connections:
        if r.status != CONFIRMED or (r.secret and not secrets):
            continue
        if r.assumed and not secrets:
            continue  # (DMbot's assumption is the DM's until they say it's right: #4173 slice 3)
        ended_holding = r.predicate in hand_over.HELD and r.to_session_at is not None
        if ended_holding and not history:
            # (an item sold or stolen is no longer had (#4115): the item's own card tells it in
            # its "How it changed hands" line, never as a holding now, on any card or Show all.
            # The DM's edit menus pass `history`: a wrong step must stay fixable)
            continue
        if not secrets and r.predicate in OLD_FEELINGS:
            r = dataclasses.replace(r, predicate="knows", detail="")  # (the DM's Reputation, #3611)
        if r.predicate == "led_to":
            continue  # shown as the "Came from" / "Led to" lines instead (#1679)
        ahead = r.subject_id == entity_id or reads_both_ways(
            r.predicate, r.detail, r.directional, r.both_ways, r.route_state
        )
        other = lookup.entities.get(r.object_id if r.subject_id == entity_id else r.subject_id)
        if other is None or other.status != CONFIRMED or other.id == entity_id:
            continue
        first = lookup.entities.get(r.subject_id)  # the connection's own first name
        subject_kind = first.type if first is not None else ""
        shown = _safe(r, guard)  # (the words as this reader may read them; the row keeps `r`)
        # (only the line's own side words a feeling: from the other end it reads "is known to")
        if secrets and standing and ahead and shown.predicate == "knows":
            word = dm_line_word(standing, r.subject_id, r.object_id, r.detail)
            if word is not None:  # the DM's word always wins over a reader's (#3642)
                shown = dataclasses.replace(shown, detail=word)
        words = (
            fact_words(shown, subject_kind, feeling=secrets)
            if ahead
            else (
                f"is linked (“{_md(shown.detail)}”) to"
                if shown.predicate == FALLBACK_PREDICATE and shown.detail
                else (
                    (
                        back_words(
                            r.predicate,
                            r.detail,
                            r.directional,
                            subject_kind,
                            both_ways=r.both_ways,
                            route_state=r.route_state,
                            # (an old sighting: "is where Bram was once", #4569)
                            ended=r.predicate == "located_in" and r.to_session_at is not None,
                        )
                        or "is connected to"
                    )
                    # (and a route: "is where the party arrived by road from", #4173 slice 6d)
                    if r.predicate in ("kin_of", "located_in", "route_to")
                    # a two-way kind the DM made one-way: "is seen as a rival by" (#4154)
                    else (ONE_WAY_BACK.get(r.predicate) if r.both_ways is False else None)
                    or (KNOWS_HOW_BACK.get(r.knows_how) if r.predicate == "knows" else None)
                    or CARD_BACK.get(r.predicate)  # (whether they met reads back too, #3881)
                    or campaign_back(r.predicate)
                    or "is connected to"
                )
            )
        )
        if ended_holding:  # (in the DM's edit menu, as what it was: never a holding now)
            words = USED_TO_HAVE if ahead else USED_TO_HAVE_BACK
        after = (
            ""
            if ahead or r.predicate != "located_in"
            else back_after(
                r.predicate,
                r.detail,
                r.directional,
                subject_kind,
                ended=r.to_session_at is not None,  # (an old sighting, #4569)
            )
        )
        if not secrets and r.length_from != "dm":
            # (a route's length DMbot only read is the DM's until kept: a player never sees it,
            # #4255)
            r = dataclasses.replace(r, **NO_LENGTH)
        # (a description reads as the story said it, "the gemstone mine", #5173)
        said = in_sentence(other.name, other.described)
        found.setdefault(words, []).append(
            Row(
                r.id,
                words,
                said,
                r.secret,
                r,
                after,
                learned_after(r, calendar),
                # (the DM's line only: a player's card never carries it, whatever is passed)
                (also or {}).get(r.id, "") if secrets else "",
            )
        )
    return [row for group in found.values() for row in group]


def _groups(
    lookup: CampaignLookup,
    entity_id: str,
    connections: list[Relation],
    secrets: bool,
    standing: Mapping[tuple[str, str], int] | None = None,
    calendar: Calendar | None = None,
    also: Mapping[str, str] | None = None,
) -> dict[str, list[str]]:
    """Connections grouped by how they're connected, read from this name's side: "is a member of
    **Frostwolf tribe**; knows **Bell**, **Kesh**". A secret one is left out unless `secrets`."""
    groups: dict[str, list[str]] = {}
    for row in _rows(
        lookup, entity_id, connections, secrets, standing, calendar=calendar, also=also
    ):
        groups.setdefault(row.words, []).append(
            f"**{_md(row.other)}**"
            + (f" {row.after}" if row.after else "")
            + (ASSUMED_MARK if row.relation.assumed else "")
            + length_after(row.relation)
            + row.learned
            + (" 🤫" if row.secret else "")
            + row.also
        )
    return groups


def connection_line(row: Row) -> str:
    """ "is a member of **Frostwolf tribe**", with " 🤫" only when it is secret (a known one has no
    icon: the quiet case stays quiet)."""
    return (
        f"{row.words} **{_md(row.other)}**"
        + (f" {row.after}" if row.after else "")
        + (ASSUMED_MARK if row.relation.assumed else "")
        + length_after(row.relation)
        + row.learned
        + (" 🤫" if row.secret else "")
        + row.also
    )


# What Show all can open, in the card's order: key -> how the select names it.
NAMES, SECRETS, LINKS = "names", "secret", "links"
SECTION_WORDS = {NAMES: "Other names", SECRETS: "Secret names", LINKS: "Connections"}
PAGE_LINES = 25  # most lines in one Show all message, then Earlier / Later


def sections(
    lookup: CampaignLookup,
    entity_id: str,
    connections: list[Relation],
    *,
    secrets: bool,
    standing: Mapping[tuple[str, str], int] | None = None,
    calendar: Calendar | None = None,
    also: Mapping[str, str] | None = None,
) -> dict[str, list[str]]:
    """Every entry of each section the card cuts, in the card's words and order. A section with
    nothing in it is left out, and the secret names and secret connections only when `secrets`
    (the campaign's DMs), the same check the card makes. `calendar` words a visit's learned day
    (#5362); without one, the line says nothing of it."""
    entity = lookup.entities.get(entity_id)
    if entity is None:
        return {}
    own = name_key(entity.name)
    mine = [e for e in lookup.names if e.entity_id == entity_id and e.confirmed]
    found = {
        NAMES: [_md(e.text) for e in mine if not e.secret and e.key != own],
        SECRETS: [_md(e.text) for e in mine if e.secret] if secrets else [],
        LINKS: [
            f"{words} {who}"
            for words, group in _groups(
                lookup, entity_id, connections, secrets, standing, calendar, also
            ).items()
            for who in group
        ],
    }
    return {key: lines for key, lines in found.items() if lines}


def cut_sections(
    lookup: CampaignLookup,
    entity_id: str,
    connections: list[Relation],
    *,
    secrets: bool,
    standing: Mapping[tuple[str, str], int] | None = None,
) -> list[tuple[str, str]]:
    """(key, "Other names (12)") for each section the card shows only the start of."""
    full = sections(lookup, entity_id, connections, secrets=secrets, standing=standing)
    # (the connections are one line each and the card cuts them only at Discord's limit, where
    # show_card offers every section)
    cut_keys = [key for key, lines in full.items() if key != LINKS and len(lines) > SHOWN]
    return [(key, f"{SECTION_WORDS[key]} ({len(full[key])})") for key in cut_keys]


def _more_connections(left: int, url: str) -> str:
    return f"• …and {left} more" + (f". All of them: <{url}>" if url else "")


def _with_connections(head: str, rows: list[Row], limit: int, url: str) -> str:
    """`head`, then "Connections:" and one line each, as many as fit one message; the rest are
    "and N more" with the website's page for them. Never cuts inside a line (#2323)."""
    lines = [f"• {connection_line(row)}" for row in rows]
    # A head that leaves no room for the "and N more" line is cut instead: that line is the only
    # way to the rest, so it is never the part that gets cut off.
    room = limit - len("\n**Connections:**\n") - len(_more_connections(len(lines), url))
    top = f"{cut(head, max(room, 0))}\n**Connections:**"
    used = len(top)
    take = 0
    for n, line in enumerate(lines, 1):  # the most lines whose message, with its tail, fits
        used += 1 + len(line)
        if used > limit:
            break
        tail = 1 + len(_more_connections(len(lines) - n, url)) if n < len(lines) else 0
        if used + tail <= limit:
            take = n
    shown = lines[:take]
    if take < len(lines):
        shown.append(_more_connections(len(lines) - take, url))
    return "\n".join([top, *shown])


def traits_line(links: Sequence[RuleLink]) -> str:
    """ "🧬 Lineage: Dwarf · Class: Cleric" from a character's rules links (#2959 item 3), or "".
    "Lineage" is the owner's word; a 2014-only entry is tagged `[Legacy 2014]`, and words the rules
    don't have say so."""

    def one(link: RuleLink) -> str:
        tag = " [Legacy 2014]" if link.edition == "2014" else ""
        return _md(link.name) + tag + ("" if link.known else " (not in DMbot's rules)")

    parts = []
    for kind in (SPECIES, CLASS):
        mine = [one(r) for r in links if r.kind == kind]
        if mine:
            parts.append(f"**{LINK_LABELS[kind].capitalize()}:** {', '.join(mine)}")
    return "\n🧬 " + " · ".join(parts) if parts else ""


def history_line(
    lookup: CampaignLookup, entity_id: str, connections: Sequence[Relation], *, secrets: bool
) -> str:
    """How an item changed hands (#4115): "🔁 **How it changed hands:** Claude sold it to
    Belleros · Belleros has it now", or "" when no holder's tie to it has ended. A secret tie is
    left out unless `secrets`, and a holder the reader may not see is never named."""

    def name(holder: str) -> str | None:
        e = lookup.entities.get(holder)
        return _md(e.name) if e is not None and e.status == CONFIRMED else None

    ties = [r for r in connections if r.object_id == entity_id and (secrets or not r.secret)]
    steps = hand_over.history(ties, name)
    if not steps:
        return ""
    steps[0] = steps[0][:1].upper() + steps[0][1:]  # ("It was stolen from Claude" leads)
    return f"{HISTORY_HEAD} {' · '.join(steps)}"


HISTORY_HEAD = "🔁 **How it changed hands:**"  # (the question card's icon, so the two link up)


def card_text(
    lookup: CampaignLookup,
    entity_id: str,
    connections: list[Relation],
    *,
    secrets: bool,
    player: str | None = None,
    sheet: str | None = None,
    limit: int = CARD_MAX,
    item: bool | None = None,
    thread_lines: list[str] | None = None,
    book_line: str | None = None,
    more_url: str = "",
    title: str = "",
    standing: Mapping[tuple[str, str], int] | None = None,
    seen: Collection[str] | None = None,
    table: Collection[str] | None = None,
    summary_lines: list[str] | None = None,
    calendar: Calendar | None = None,
    also: Mapping[str, str] | None = None,
) -> str | None:
    """The card for one name, or None if it's gone. `player`: who plays it (a player's
    character); `sheet`: its D&D Beyond sheet line (#723). `item`: it is an item, of the core
    kind or one a campaign added under it (None: only the core kind counts). `title`: the name with
    its tag for the DM's card, when it is only a description (#3431). `more_url`: the
    website page that lists every connection, for the ones that don't fit (#2323). `standing`: the
    DM's own Reputation for pairs, whose word wins on a `knows` line (#3642; DMs only).
    `seen`: the entries this reader holds, from the gate (a player's own characters; party
    knowledge slice 5, §9 rule 2): a player's card is only for what the player holds, and with
    none given it is nothing (fail closed). `table`: the entries the whole table holds, which says
    which entries only some people know: the flags are the DM's switch for "shown now", never the
    answer to "may this player see it". `summary_lines`: who they are, where they were first met and
    when they were last mentioned (#5050; the DM's card only, from what the background job kept)."""
    entity = lookup.entities.get(entity_id)
    if entity is None or entity.status != CONFIRMED:
        return None
    if not secrets and entity_id not in (seen or ()):
        return None  # a clue only some people know (#1649), or a name they don't know yet (#2321)
    # Only some people hold it (not the whole table): the card says so, and its own name is the
    # card's title though "secret" for the Cleaner. The DM's switch (hidden from the players) has
    # its own line below.
    limited = (
        table is not None
        and entity_id not in table
        and not (secrets and entity.hidden_from_players)
    )
    own = name_key(entity.name)
    mine = [e for e in lookup.names if e.entity_id == entity_id and e.confirmed]
    others = [
        _md(e.text) + (" (old spelling)" if e.kind == "old" else "")
        for e in mine
        if not e.secret and e.key != own
    ]
    # (a limited clue's own name is "secret" for the Cleaner, but it is the card's title)
    hidden = [_md(e.text) for e in mine if e.secret and not (limited and e.key == own)]
    heard = lookup.heard.get(entity_id)
    when = (
        f"Last heard <t:{heard.last_session_at}:D>"
        if heard is not None and heard.last_session_at
        else "Not heard in a session yet"
    )
    phrase = kind_phrase(entity, lookup.links.get(entity_id, ()))
    what = f"{phrase} · played by **{_md(player)}**" if player else phrase
    lines = [f"🪪 **{_md(title or entity.name)}** · {what} · {when}"]
    if entity.described:  # (right under the title, so a busy card never drops it: #5173)
        lines.append(DESCRIBED_LINE.strip())
    if summary_lines and secrets:
        lines.extend(summary_lines)
    is_item = entity.type == ITEM if item is None else item
    if is_item and entity.is_unique:
        lines.append(ONLY_ONE if entity.unique_item else ONLY_ONE_GUESS)
    steps = history_line(lookup, entity_id, connections, secrets=secrets) if is_item else ""
    if steps:  # (the ended ties it tells are not listed again as connections below)
        lines.append(steps)
        connections = [
            r
            for r in connections
            if not (
                r.predicate in hand_over.HELD
                and r.object_id == entity_id
                and r.to_session_at is not None
            )
        ]
    if thread_lines:  # a story thread (#1662): its state, who is involved, what moved it
        lines.extend(thread_lines)
    if book_line and secrets:  # who this is in the DM's adventure: the DM's alone (#1715)
        lines.append(book_line)
    if entity.hidden_from_players and secrets:
        lines.append(HIDDEN_LINE)
    if limited:
        knowers = sorted(
            (
                lookup.entities[r.subject_id].name
                for r in connections
                if r.predicate == "knows"
                and r.object_id == entity_id
                and r.status == CONFIRMED
                and r.to_session_at is None
                and r.subject_id in lookup.entities
            ),
            key=name_key,
        )
        if knowers:  # (said only with a real audience to name, never an empty "—")
            lines.append(f"🔒 **Only some people know this:** {_more([_md(n) for n in knowers])}")
    if sheet:
        lines.append(sheet)
    if others:
        lines.append(f"**Also called:** {_more(others)}")
    if secrets and hidden:
        lines.append(f"**🤫 Secret:** {_more(hidden)} (hidden from players)")
    text = "\n".join(lines)
    rows = _rows(lookup, entity_id, connections, secrets, standing, calendar=calendar, also=also)
    if rows:
        text = _with_connections(text, rows, limit, more_url)
    return cut(text, limit)


async def _gate_sets(
    interaction: discord.Interaction,
    memory: MemoryStore,
    campaign: Campaign,
    secrets: bool,
) -> tuple[frozenset[str] | None, frozenset[str]]:
    """(the entries this reader holds, the entries the whole table holds), both from the gate and
    read only (party knowledge slice 5, §9 rules 2 and 6): a player holds what their own
    characters know, and with no character of theirs, common knowledge only (fail closed). The DM
    needs no filter, so no first set. The flags only say what the DM switched on for the table."""
    table = await memory.entries_held(campaign.guild_id, campaign.id)
    if secrets:
        return None, table
    # (who plays a character is read from the database there, never from the request, #4537 5b)
    seen = await memory.entries_seen_by(campaign.guild_id, campaign.id, interaction.user.id)
    return seen, table


async def _dm_standing(
    memory: MemoryStore, campaign: Campaign, entity_id: str, secrets: bool
) -> dict[tuple[str, str], int]:
    """The DM's own Reputation for the pairs this card's `knows` lines join (#3642): read only for
    a reader who sees secrets, so a player's card is never handed it."""
    if not secrets:
        return {}
    return await memory.dm_line_scores(campaign.guild_id, campaign.id, entity_id)


async def _names(interaction: discord.Interaction, campaign: Campaign) -> CampaignLookup | None:
    """The campaign's names from the in-memory copy, or None after saying why."""
    cache = _bot(interaction).lookup
    if cache is None:
        await _tell(interaction, NOT_AVAILABLE)
        return None
    try:  # (without the clues only some people know, unless this person is a DM, #1649)
        dm = sees_secrets(campaign, interaction.user.id)
        whole = await cache.get(campaign.guild_id, campaign.id)
        # (anyone else: the names of what their own characters know, from the gate, #4802)
        return whole.for_viewer(dm, await seen_for(interaction, campaign, dm))
    except Exception:
        log.exception("Couldn't load the campaign's names")
        await _tell(interaction, "DMbot couldn't load the names just now. Try again in a moment.")
        return None


def _a_person_or_place(onto: Any, type_key: str) -> bool:
    return any(onto.is_a(type_key, kind) for kind in ("character", "faction", "place"))


async def confirm_assumed(
    interaction: discord.Interaction, campaign_id: str, entity_id: str, relation_id: str
) -> None:
    """The DM's ✅ That's right on a place's assumed parent (#4173 slice 3): the "(assumed)" mark
    goes, and from then on the usual rule for what players see applies. One change, one Undo; the
    card is drawn again with a note."""
    await _answer_first(interaction, in_place=True)
    campaign = await _campaign_for(interaction, campaign_id)
    memory = _memory(interaction)
    if campaign is None or memory is None:
        return
    if not sees_secrets(campaign, interaction.user.id):  # asked again on every press
        await _tell(interaction, ONLY_DM_RIGHT)
        return
    try:
        written = await memory.confirm_assumed(
            campaign.guild_id, campaign.id, relation_id, source=DM
        )
    except MemoryRuleError:  # (gone meanwhile: the card is drawn as it is now)
        await show_card(interaction, campaign_id, entity_id, replace=True)
        return
    changed(interaction, campaign)
    place = await memory.entity(campaign.guild_id, campaign.id, written.value.subject_id)
    parent = await memory.entity(campaign.guild_id, campaign.id, written.value.object_id)
    note = (
        RIGHT_NOTE.format(place=_md(place.name), parent=_md(parent.name))
        if place is not None and parent is not None
        else None
    )
    await show_card(interaction, campaign_id, entity_id, replace=True, note=note)


async def _own_times(
    interaction: discord.Interaction,
    memory: Any,
    campaign: Campaign,
    connections: Sequence[Relation],
    secrets: bool,
) -> list[Relation]:
    """A player's card says when their own character learned a visit, where that was not with the
    table (#5412, fact_times slice 6: "Tell Mira", a catch-up, a join): their own day replaces the
    table's, and no line shows when their moment had no clock. The DM's card keeps the table's.
    A failure to read leaves the table's day, never an error."""
    visits = [r.id for r in connections if r.predicate == "located_in"]
    if secrets or not visits:
        return list(connections)
    try:
        own = await memory.own_learned_times(
            campaign.guild_id, campaign.id, interaction.user.id, visits
        )
    except Exception:
        log.warning("Couldn't read when a player's character learned a visit", exc_info=True)
        return list(connections)
    return [
        dataclasses.replace(r, learned_game_time=own[r.id]) if r.id in own else r
        for r in connections
    ]


KEPT_NEWER = "\n  ↳ Also, kept from the players: last known in **{place}**{when}"


def kept_newer_words(place: str, kept: Relation, calendar: Calendar | None) -> str:
    """The DM's line about a newer visit kept from the players (#5417, fact_times.md 8, answer 2),
    in the card's time words (2.6, 2.8): its day when it happened on one known day, else the words
    it was said with, else the day the table learned it, else no time (never a guess)."""
    when = ""
    try:
        if (
            kept.when_earliest is not None
            and kept.when_latest is not None
            and kept.when_earliest // whereabouts.MINUTES_PER_DAY
            == kept.when_latest // whereabouts.MINUTES_PER_DAY
            and calendar is not None
        ):
            when = f" ({calendar.words(kept.when_earliest)})"
        elif kept.when_words:
            when = f" ({_md(kept.when_words)})"
        elif kept.learned_game_time is not None and calendar is not None:
            when = f" (learned {calendar.words(kept.learned_game_time)})"
    except ValueError:  # (a calendar that no longer reads must never stop the card)
        when = ""
    return KEPT_NEWER.format(place=_md(place), when=when)


async def _kept_newer(
    interaction: discord.Interaction,
    memory: Any,
    campaign: Campaign,
    names: CampaignLookup,
    entity_id: str,
    connections: Sequence[Relation],
    secrets: bool,
) -> dict[str, str]:
    """The DM's line under the visit the players see as last known, when a newer visit is kept
    from them (#5417): the visit's id → the line. Empty for a player (never read for them), for
    anyone who isn't a mover with such a visit, and on any failure to read (the card stays as it
    was, never an error)."""
    if not secrets:
        return {}
    if not any(
        r.subject_id == entity_id
        and r.predicate == whereabouts.LOCATED
        and (r.secret or r.unrevealed)
        for r in connections
    ):
        return {}  # (nothing of theirs kept from the players: the common case, no extra read)
    try:
        kept = await memory.kept_newer_visit(campaign.guild_id, campaign.id, entity_id)
    except Exception:
        log.warning("Couldn't read a newer visit kept from the players", exc_info=True)
        return {}
    place = names.entities.get(kept.object_id) if kept is not None else None
    if kept is None or place is None:
        return {}
    shown = [
        r
        for r in connections
        if r.subject_id == entity_id
        and r.predicate == whereabouts.LOCATED
        and r.status == CONFIRMED
        and r.to_session_at is None
        and not (r.secret or r.unrevealed)
        and r.id != kept.id
    ]
    if len(shown) != 1:
        return {}
    calendar = await _any_calendar(interaction, campaign, kept)
    return {shown[0].id: kept_newer_words(place.name, kept, calendar)}


async def _any_calendar(
    interaction: discord.Interaction, campaign: Campaign, kept: Relation
) -> Calendar | None:
    """The campaign's calendar for the kept visit's day, read only when there is a day to say."""
    if kept.when_earliest is None and kept.learned_game_time is None:
        return None
    return await _calendar(interaction, campaign, [replace_learned(kept)])


def replace_learned(r: Relation) -> Relation:
    """`r` with a learned time set, so `_calendar` reads the calendar for it (it reads one only when
    a connection has a learned day)."""
    if r.learned_game_time is not None:
        return r
    return dataclasses.replace(r, learned_game_time=r.when_earliest)


async def _calendar(
    interaction: discord.Interaction, campaign: Campaign, connections: Sequence[Relation]
) -> Calendar | None:
    """The campaign's calendar, which words a visit's learned day (#5362), as a recap reads it;
    None when it can't be read, so the line says nothing of it rather than stopping the card. Read
    only when a connection on the card has a learned day, so most cards cost no extra read."""
    if all(r.learned_game_time is None for r in connections):
        return None
    clocks = getattr(_bot(interaction), "clocks", None)
    if clocks is None:
        return None
    try:
        found: Calendar = await clocks.calendar(campaign.guild_id, campaign.id)
    except Exception:
        log.warning("Couldn't read the campaign's calendar for a name card", exc_info=True)
        return None
    return found


async def _summary_lines(
    interaction: discord.Interaction,
    memory: Any,
    campaign: Campaign,
    entity: Any,
    secrets: bool,
) -> list[str] | None:
    """The three lines at the top of a character's card (#5050), for the DM only and only with
    `DMBOT_CARD_SUMMARY` on. Read from what the background job kept: a card never waits for it. A
    failure to read them leaves the card as it was, never an error."""
    bot = _bot(interaction)
    store = getattr(bot, "card_summaries", None)
    if (
        not secrets
        or entity is None
        or store is None
        or not getattr(getattr(bot, "settings", None), "card_summary_on", False)
    ):
        return None
    try:
        onto = await memory.ontology(campaign.guild_id, campaign.id)
        if not onto.is_a(entity.type, "character"):
            return None
        from dmbot.memory import card_view
        from dmbot.ui.continuity import _session_numbers

        found = await store.get(campaign.guild_id, campaign.id, entity.id)
        numbers = await _session_numbers(interaction, campaign.id)
        lore = await memory.lore_origin_at(campaign.guild_id, campaign.id, entity.id)
        return card_view.view(found, entity.name, numbers, lore).lines()
    except Exception as exc:  # the type only
        log.warning("Card lines could not be read (%s)", type(exc).__name__)
        return None


async def show_card(
    interaction: discord.Interaction,
    campaign_id: str,
    entity_id: str,
    *,
    replace: bool = False,
    note: str | None = None,
    undo_connection: int | None = None,
    undo_spelling: int | None = None,
    finish_past: int | None = None,
) -> None:
    """The card, as a new private message or in place of the one pressed; `note` goes
    on top (what just changed). `undo_connection`: the batch of a connection just removed,
    which puts an Undo on the card (#1566). `undo_spelling`: the batch of a spelling just fixed
    (#2170), which puts an Undo on the card that takes the name and the past transcripts back."""
    await _answer_first(interaction, in_place=replace)  # names may load slowly (#537)
    campaign = await _campaign_for(interaction, campaign_id)
    memory = _memory(interaction)
    if campaign is None:
        return
    if memory is None:  # never leave Discord's "thinking…" up
        await _tell(interaction, NOT_AVAILABLE)
        return
    names = await _names(interaction, campaign)
    if names is None:
        return
    secrets = sees_secrets(campaign, interaction.user.id)
    connections = await memory.relations(
        campaign.guild_id, campaign.id, entity_id=entity_id, include_secret=secrets
    )
    dm_standing = await _dm_standing(memory, campaign, entity_id, secrets)
    entity = names.entities.get(entity_id)
    seen, table = await _gate_sets(interaction, memory, campaign, secrets)
    player = sheet = None
    has_sheet = False
    if entity is not None and entity.played_by is not None:
        player = _bot(interaction).name_of(campaign.guild_id, entity.played_by)
        store = _bot(interaction).sheets
        if store is not None:
            from dmbot.ui.sheets import card_line

            found = await store.sheet(campaign.guild_id, campaign.id, entity_id)
            has_sheet = found is not None
            sheet = card_line(found, link=secrets)  # the address: the campaign's DMs only
    note = cut(note, NOTE_MAX) if note else None
    limit = CARD_MAX - (len(note) + 2 if note else 0)
    is_item = entity is not None and await _is_item(memory, campaign, entity.type)
    is_thread = entity is not None and entity.type in THREAD_KINDS
    lines_of_thread: list[str] | None = None
    if is_thread and secrets:  # a story thread is the DM's: its state, who is in it, what moved it
        from dmbot.ui.continuity import _session_numbers
        from dmbot.ui.threads import thread_lines

        here = [
            t
            for t in await memory.threads(
                campaign.guild_id,
                campaign.id,
                stalled_after=int(
                    getattr(_bot(interaction).settings, "thread_stalled_sessions", 3)
                ),
            )
            if t.thread.id == entity_id
        ]
        if here:
            lines_of_thread = thread_lines(
                here[0], await _session_numbers(interaction, campaign.id)
            )
            # its steps, rewards and more, and its branches (#4471)
            from dmbot.ui.thread_parts import card_lines, clock_now, dated

            parts, part_names, bigger, branches = await memory.thread_card(
                campaign.guild_id, campaign.id, entity_id
            )
            clock = (
                await clock_now(interaction.client, campaign.guild_id, campaign.id)
                if dated(parts)
                else None
            )
            from dmbot.memory import gate
            from dmbot.memory.thread_clues import found_text

            # (#4624: the count of its clues, the DM's alone like the rest of this block)
            clues = await memory.thread_clues(
                campaign.guild_id, campaign.id, entity_id, gate.Viewer.the_dm()
            )
            # (#4655: the table's guesses at it, every one, as the card is the DM's)
            from dmbot.memory.thread_guesses import summary_lines as guess_lines

            guesses = await memory.thread_guesses(
                campaign.guild_id, campaign.id, entity_id, gate.Viewer.the_dm()
            )
            lines_of_thread += card_lines(
                parts, part_names, bigger, branches, most=CARD_PARTS, clock=clock,
                clues=found_text(clues), guesses=guess_lines(guesses),
            )  # fmt: skip
    elif entity is not None and secrets and entity.type in ("clue", "event"):
        # A clue's or an event's "Led to" / "Came from" (#1679): the DM's word, so the DM's card.
        from dmbot.memory.threads import names_line

        came, went = await memory.chain(campaign.guild_id, campaign.id, entity_id)
        lines_of_thread = [
            line
            for line in (
                names_line("Came from", [_md(e.name) for e in came]),
                names_line("Led to", [_md(e.name) for e in went]),
            )
            if line
        ] or None
    book_line, book_ok = None, False
    if (
        entity is not None
        and secrets
        and campaign.story_mode != "off"
        and not entity.is_player_character
        and not entity.party
        and _a_person_or_place(await memory.ontology(campaign.guild_id, campaign.id), entity.type)
    ):
        from dmbot.memory import book_links

        if await book_links.has_plan(memory, campaign.guild_id, campaign.id):
            book_ok = True
            mine = await book_links.linked(memory, campaign.guild_id, campaign.id, entity_id)
            if mine:
                book_line = "📖 **In your adventure:** " + "; ".join(
                    _md(m.name[:60]) + (f" ({_md(m.chapter[:60])})" if m.chapter else "")
                    for m in mine[:3]
                )
    site = str(getattr(getattr(_bot(interaction), "settings", None), "site_url", "") or "")
    title = ""
    if entity is not None and secrets and tags.needs_tag(entity):
        # The DM's card tells two look-alike entries apart (#3431); a player's keeps the plain name.
        ties = await memory.tag_ties(campaign.guild_id, campaign.id, [entity_id])
        tagged = tags.tag_for(entity, ties.get(entity_id, ()), dm=True)
        title = "" if tagged == entity.name else tagged
    summary_lines = await _summary_lines(interaction, memory, campaign, entity, secrets)
    connections = await _own_times(interaction, memory, campaign, connections, secrets)
    calendar = await _calendar(interaction, campaign, connections)
    also = await _kept_newer(interaction, memory, campaign, names, entity_id, connections, secrets)
    text = card_text(
        names,
        entity_id,
        connections,
        secrets=secrets,
        summary_lines=summary_lines,
        player=player,
        sheet=sheet,
        limit=limit,
        item=is_item,
        thread_lines=lines_of_thread,
        book_line=book_line,
        more_url=all_names.page_url(site, campaign.guild_id, campaign.id),
        title=title,
        standing=dm_standing,
        seen=seen,
        table=table,
        calendar=calendar,
        also=also,
    )
    if text is None or entity is None:
        if replace:  # never leave the message pressed on a step that's over
            await _replace(interaction, GONE, None)
        else:
            await _tell(interaction, GONE)
        return
    cuts = cut_sections(names, entity_id, connections, secrets=secrets, standing=dm_standing)
    if not cuts and text != card_text(
        names, entity_id, connections, secrets=secrets, player=player, sheet=sheet,
        limit=10**6, item=is_item, thread_lines=lines_of_thread, book_line=book_line, title=title,
        standing=dm_standing, seen=seen, table=table, summary_lines=summary_lines,
        calendar=calendar, also=also,
    ):  # fmt: skip
        # Every section is short, but the whole card still didn't fit one message (a long note,
        # a sheet line, many groups): offer every section that has anything in it.
        everything = sections(
            names, entity_id, connections, secrets=secrets, standing=dm_standing,
            calendar=calendar, also=also,
        )  # fmt: skip
        cuts = [(k, f"{SECTION_WORDS[k]} ({len(v)})") for k, v in everything.items()]
    own = name_key(entity.name)
    others = any(
        e.entity_id == entity_id and e.confirmed and e.key != own and (secrets or not e.secret)
        for e in names.names
    )
    if note:
        text = f"{note}\n\n{text}"
    # How big a place is (#4173) and whether it is water or a road (slice 6a): not secrets once the
    # DM has said them. One DMbot only read is the DM's to check, so a player never sees it, nor the
    # hint to a button only the DM has (#4286, as #4256 does for land, climate and ruler).
    size = (
        place_size.size_line(entity.place_level, entity.place_level_read)
        if entity.type == "place" and (secrets or not entity.place_level_read)
        else ""
    )
    if size and len(text) + len(size) <= CARD_MAX:
        text += size
    form = (
        place_size.form_line(entity.form, entity.form_read)
        if entity.type == "place" and (secrets or not entity.form_read)
        else ""
    )
    if form and len(text) + len(form) <= CARD_MAX:
        text += form
    # a route's stated length (#4255): players see only the DM's, or one the DM kept
    route = entity.type == "place" and entity.form == place_levels.ROUTE
    read_length = entity.length_from == place_levels.READ
    shown = route and (secrets or not read_length)
    length = place_size.length_line(entity.length_words, read_length) if shown else ""
    if length and len(text) + len(length) <= CARD_MAX:
        text += length
    if route:  # a road's, pass's or bridge's condition (#4258): players see only a kept one
        from dmbot.ui import route_condition
        from dmbot.ui.continuity import _session_numbers

        conditions = await memory.route_conditions(
            campaign.guild_id, campaign.id, place_world.viewer_for(secrets), place_ids=[entity_id],
            shown=None if secrets else {e.id for e in names.entities.values()},
        )  # fmt: skip
        cond = conditions.get(entity_id)
        line = route_condition.condition_line(
            cond,
            await _session_numbers(interaction, campaign.id) if cond and cond.before else {},
            dm=secrets,
        )
        if line and len(text) + len(line) <= CARD_MAX:
            text += line
    if entity is not None and entity.type == "place":  # land, climate, ruler (#4256)
        seen_names = {e.id: e.name for e in names.entities.values()}  # (this viewer's names)
        held = await memory.map_facts_up(
            campaign.guild_id, campaign.id, entity_id, place_world.viewer_for(secrets),
            shown=None if secrets else set(seen_names),
        )  # fmt: skip
        world = place_world.card_lines(held, seen_names, dm=secrets)
        if world and len(text) + len(world) <= CARD_MAX:
            text += world
    # the campaign's setting (#4173 slice 2): a mark left on a removed place says nothing
    whole = place_size.setting_line(
        entity.setting and entity.status == CONFIRMED, entity.setting_guessed, dm=secrets
    )
    if whole and len(text) + len(whole) <= CARD_MAX:
        text += whole
    if secrets and entity.players_text:  # the DM sees what the players are told (#2967)
        line = (
            f"\n💬 **Line for the players:** {_md(entity.players_text)} "
            "(they read this in recaps and answers)"
        )
        if len(text) + len(line) <= CARD_MAX:
            text += line
    if secrets:  # lineage and class (#2959 item 3): the DM's alone (a spoiler upload gives them)
        try:
            links = await memory.rule_links(campaign.guild_id, campaign.id, [entity_id])
        except Exception as exc:  # the type only; the card shows without the line
            log.warning("Name card: lineage and class not read (%s)", type(exc).__name__)
            links = []
        line = traits_line(links)
        if line and len(text) + len(line) <= CARD_MAX:
            text += line
    if secrets and entity.type == "character":  # what it speaks (#4229): sheet, else story
        try:
            known = await memory.languages_known(campaign.guild_id, campaign.id, [entity_id])
        except Exception as exc:  # the type only; the card shows without the line
            log.warning("Name card: languages not read (%s)", type(exc).__name__)
            known = {}
        line = languages_card.languages_line(known.get(entity_id, []))
        if line and len(text) + len(line) <= CARD_MAX:
            text += line
    leave = come_back = False
    if secrets and entity.type == "character" and entity.is_player_character:
        # the party record (#4537 2a): since when, or when they left; the DM's alone
        try:
            stretches = await memory.party_spans(campaign.guild_id, campaign.id, entity_id)
            from dmbot.ui.recap_share import session_numbers

            numbers = await session_numbers(interaction.client, campaign)
        except Exception as exc:  # the type only; the card shows without the line
            log.warning("Name card: the party record not read (%s)", type(exc).__name__)
            stretches, numbers = [], {}
        line = party_card.party_line(stretches, numbers)
        if line and len(text) + len(line) <= CARD_MAX:
            text += line
        leave = not stretches or stretches[-1].open  # (in the party now; `secrets`: a DM)
        come_back = not leave  # (left: 🤝 Back in the party, #4537 4a)
    catch_up: list[tuple[str, str, int]] = []
    if secrets and entity.status == CONFIRMED:
        # 📖 Catch up (#4537 4b): a member missing what the rest of the party knows on this card
        try:
            catch_up = await memory.tell_choices(campaign.guild_id, campaign.id, entity_id)
        except Exception as exc:  # the type only; the card shows without it
            log.warning("Name card: catching up not read (%s)", type(exc).__name__)
            catch_up = []
        line = party_tell.card_line([(_md(n), k) for _, n, k in catch_up])
        if line and len(text) + len(line) <= CARD_MAX:
            text += line
    if secrets and (entity.status == PROPOSED or entity.unnamed):
        # The scene (#3596): DMbot's summary of who, where and what, for a question still open;
        # read after the sweep and the consent check, DM-only, "Where was it said?" is the source.
        line = scene_line(await scene_of(interaction, campaign, entity))
        if line and len(text) + len(line) <= CARD_MAX:
            text += line
    # The narrator's spelling: DMs only, spoken recaps on, and not for a secret main name (the
    # narrator's dictionary goes to the voice company; the store refuses it too).
    say = (
        sees_secrets(campaign, interaction.user.id)
        and not any(e.entity_id == entity_id and e.key == own and e.secret for e in names.names)
        and await _spoken_recaps(interaction, campaign)
    )
    # A place's own parent DMbot assumed (#4173 slice 3): ✅ That's right, for a DM only
    assumed_parent = (
        next(
            (
                r.id
                for r in connections
                if r.assumed and r.subject_id == entity_id and r.status == CONFIRMED
                and r.to_session_at is None
            ),
            None,
        )
        if secrets and entity.type == "place"
        else None
    )  # fmt: skip
    view = NameCard(
        campaign.id,
        entity_id,
        others=others,
        cut=cuts,
        sheet=has_sheet,
        item=is_item,
        unique=entity.is_unique,
        assumed=assumed_parent,
        clue=entity.type == "clue",
        thread=is_thread and secrets,
        promise=entity.type == "promise" and secrets,
        led=secrets and (is_thread or entity.type in ("clue", "event")),
        book=book_ok,
        say=say,
        suggest=say and getattr(interaction.client, "said_as_ai", None) is not None,
        players_line=(sees_secrets(campaign, interaction.user.id) and entity.type != "person"),
        words=secrets and entity.type != "person",  # (a person at the table has no story links)
        say_it_url=(
            all_names.say_it_url(site, campaign.guild_id, campaign.id, entity.name)
            if secrets
            else ""
        ),
        hide=(  # (drawn whenever it is on, so a DM can always turn it off)
            entity.hidden_from_players
            if secrets
            and (entity.hidden_from_players or not (entity.is_player_character or entity.party))
            else None
        ),
        standing=(
            entity.type in ("character", "faction", "place")
            and not entity.is_player_character
            and not entity.party
            and sees_secrets(campaign, interaction.user.id)
        ),
        companion=(
            entity.type == "character"
            and not entity.is_player_character
            and sees_secrets(campaign, interaction.user.id)
        ),
        deed=(
            (entity.is_player_character or entity.party)
            and sees_secrets(campaign, interaction.user.id)
        ),
        # (the card's own kinds: a place is the core kind "place", as `standing` reads it above)
        size=entity.type == "place" and sees_secrets(campaign, interaction.user.id),
        # the campaign's setting (#4173 slice 2): a confirmed place, a region or bigger, or the
        # setting itself (so the DM can always undo it); None draws no button
        setting=(
            entity.setting
            if entity.type == "place"
            and sees_secrets(campaign, interaction.user.id)
            and entity.status == CONFIRMED
            and (entity.setting or entity.place_level in SETTING_LEVELS)
            else None
        ),
        setting_guessed=entity.setting_guessed,
        route_length=(
            (entity.length_words or "", read_length)
            if route and sees_secrets(campaign, interaction.user.id)
            else None
        ),
        languages=(
            entity.type == "character"
            and not has_sheet
            and sees_secrets(campaign, interaction.user.id)
        ),
        undo_connection=undo_connection,
        undo_spelling=undo_spelling,
        finish_past=finish_past,
        leave=leave,
        come_back=come_back,
        catch_up=catch_up,
        described=entity.described,
    )
    if replace:
        await _replace(interaction, text, view)
    else:
        await _send(interaction, text, view)


def section_pages(lines: list[str], head: str, limit: int = CARD_MAX) -> list[str]:
    """The section's lines in the card's order, a page at a time: at most PAGE_LINES lines and
    inside one Discord message, so no line is ever cut."""
    pages: list[list[str]] = [[]]
    size = len(head)
    for line in lines:
        line = cut(line, limit - len(head) - 2)
        if pages[-1] and (len(pages[-1]) >= PAGE_LINES or size + len(line) + 1 > limit):
            pages.append([])
            size = len(head)
        pages[-1].append(line)
        size += len(line) + 1
    return [f"{head}\n" + "\n".join(page) for page in pages]


async def show_section(
    interaction: discord.Interaction,
    campaign_id: str,
    entity_id: str,
    key: str,
    *,
    page: int = 0,
    replace: bool = False,
) -> None:
    """Show all on a cut section: every entry of it, as a private message of its own (or the next
    page in place). Read-only, and worked out again on every press, secrets check included."""
    await _answer_first(interaction, in_place=replace)
    campaign = await _campaign_for(interaction, campaign_id)
    memory = _memory(interaction)
    if campaign is None:
        return
    if memory is None:
        await _tell(interaction, NOT_AVAILABLE)
        return
    names = await _names(interaction, campaign)
    if names is None:
        return
    secrets = sees_secrets(campaign, interaction.user.id)
    connections = await memory.relations(
        campaign.guild_id, campaign.id, entity_id=entity_id, include_secret=secrets
    )
    dm_standing = await _dm_standing(memory, campaign, entity_id, secrets)
    entity = names.entities.get(entity_id)
    if entity is None or entity.status != CONFIRMED:
        await _tell(interaction, GONE)
        return
    connections = await _own_times(interaction, memory, campaign, connections, secrets)
    calendar = await _calendar(interaction, campaign, connections)
    also = await _kept_newer(interaction, memory, campaign, names, entity_id, connections, secrets)
    lines = sections(
        names, entity_id, connections, secrets=secrets, standing=dm_standing, calendar=calendar,
        also=also,
    ).get(key)  # fmt: skip
    if not lines:  # changed since the card was drawn, or a secret section for someone who can't
        await _tell(interaction, NOTHING_MORE)
        return
    head = f"**{_md(entity.name)} · {SECTION_WORDS[key].lower()} ({len(lines)})**"
    pages = section_pages(lines, head)
    page = min(max(page, 0), len(pages) - 1)
    view = AllPages(campaign_id, entity_id, key, page, len(pages)) if len(pages) > 1 else None
    footer = f"\n_Page {page + 1} of {len(pages)}._" if view is not None else ""
    if replace:
        await _replace(interaction, pages[page] + footer, view)
    else:
        await _send(interaction, pages[page] + footer, view)


class AllPages(_Menu):
    """Earlier / Later under a long Show all list. Each press works the list out again."""

    def __init__(self, campaign_id: str, entity_id: str, key: str, page: int, pages: int) -> None:
        super().__init__()
        self.campaign_id, self.entity_id, self.key, self.page = campaign_id, entity_id, key, page
        if page > 0:
            self.add_item(_Button(self._earlier, label="◀ Earlier"))
        if page < pages - 1:
            self.add_item(_Button(self._later, label="Later ▶"))

    async def _earlier(self, interaction: discord.Interaction) -> None:
        await self._go(interaction, self.page - 1)

    async def _later(self, interaction: discord.Interaction) -> None:
        await self._go(interaction, self.page + 1)

    async def _go(self, interaction: discord.Interaction, page: int) -> None:
        # Not stopped first: if the list changed meanwhile the message keeps working buttons.
        await show_section(
            interaction, self.campaign_id, self.entity_id, self.key, page=page, replace=True
        )


async def _is_item(memory: Any, campaign: Campaign, type_key: str) -> bool:
    """Is this kind an item, or a kind the campaign added under item (a potion, a weapon)?
    The core kinds are known without asking."""
    if type_key == ITEM:
        return True
    if type_key in CORE_KINDS:
        return False
    onto = await memory.ontology(campaign.guild_id, campaign.id)
    return bool(onto.is_a(type_key, ITEM))


async def _current(
    interaction: discord.Interaction, campaign_id: str, entity_id: str
) -> tuple[Campaign, str] | None:
    """The campaign and the entry's name, if both are still there (tells them if not)."""
    campaign = await _campaign_for(interaction, campaign_id)
    memory = _memory(interaction)
    if campaign is None or memory is None:
        return None
    entity = await memory.entity(campaign.guild_id, campaign.id, entity_id)
    if entity is None or entity.status != CONFIRMED:
        await _tell(interaction, GONE)
        return None
    return campaign, entity.name


class NameCard(_Menu):
    def __init__(
        self,
        campaign_id: str,
        entity_id: str,
        *,
        others: bool = False,
        cut: list[tuple[str, str]] | None = None,
        sheet: bool = False,
        item: bool = False,
        unique: bool = False,
        clue: bool = False,
        standing: bool = False,
        deed: bool = False,
        companion: bool = False,
        size: bool = False,
        assumed: str | None = None,
        setting: bool | None = None,
        setting_guessed: bool = False,
        route_length: tuple[str, bool] | None = None,
        languages: bool = False,
        thread: bool = False,
        promise: bool = False,
        led: bool = False,
        book: bool = False,
        say: bool = False,
        suggest: bool = False,
        say_it_url: str = "",
        players_line: bool = False,
        words: bool = False,
        hide: bool | None = None,
        undo_connection: int | None = None,
        undo_spelling: int | None = None,
        finish_past: int | None = None,
        leave: bool = False,
        come_back: bool = False,
        catch_up: Sequence[tuple[str, str, int]] = (),
        described: str | None = None,
    ) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.described = described  # a description, not a name: ✏️ names it (#5173)
        self.entity_id = entity_id
        self.unique = unique
        grey = discord.ButtonStyle.secondary
        if undo_connection is not None:  # rows 0 and 1, because row 4 is Show all's (#2339)
            self.add_item(UndoConnectionButton(campaign_id, entity_id, undo_connection))
        if undo_spelling is not None:
            self.add_item(UndoSpellingButton(campaign_id, entity_id, undo_spelling))
        if finish_past is not None:
            self.add_item(FinishPastButton(campaign_id, entity_id, finish_past))
        # First row: the three edits the names panel names, in its words (#353). Remove
        # says what it does and still asks first.
        # (a description has no spelling to fix: the button names it, Supervisor on #5183)
        fix = GIVE_IT_A_NAME if described else "✏️ Fix spelling"
        self.add_item(_Button(self._fix, label=fix, style=discord.ButtonStyle.primary))
        self.add_item(_Button(self._change_kind, label="Change what it is", style=grey))
        self.add_item(_Button(self._remove, label="🗑 Remove this name", style=grey))
        # "Also called", as the card says: right after Add a name, "Add another name"
        # read like "add the next name" (#353 review).
        self.add_item(_Button(self._add, label=ALSO_CALLED, style=grey, row=1))
        if others:
            self.add_item(_Button(self._edit_others, label="Edit other names", style=grey, row=1))
        self.add_item(_Button(self._same, label="🔗 Same as…", style=grey, row=1))
        self.hidden = bool(hide)
        if hide is not None:  # the DM's switch (#2321); None: not for this person or entry
            self.add_item(
                _Button(
                    self._flip_hidden, label=SHOW_BUTTON if hide else HIDE_BUTTON, style=grey, row=1
                )
            )
        # Row 2, so row 1's buttons don't clip on a phone (#393).
        self.add_item(_Button(self._connect, label="🧭 Connect to…", style=grey, row=2))
        if say:  # how the recap narrator says this name (#2171), the same as the website's field
            self.add_item(_Button(self._say, label=SAY_BUTTON, style=grey, row=2))
        if led:  # the DM's word that this led to a thread or an event (#1679)
            self.add_item(_Button(self._led_to, label=LED_TO_BUTTON, style=grey, row=2))
        if book:  # the DM's word that this is an entry in their adventure (#1715)
            self.add_item(_Button(self._book, label=BOOK_BUTTON, style=grey, row=2))
        if sheet:
            self.add_item(_Button(self._unlink_sheet, label="📜 Forget sheet", style=grey, row=2))
        if item:
            # The DM's word on an item: a named one (Heartseeker) is taken as one of a kind
            # until they say otherwise (#1267). Says what it will do: it flips.
            label = MORE_THAN_ONE_BUTTON if unique else ONLY_ONE_BUTTON
            self.add_item(_Button(self._one_of_a_kind, label=label, style=grey, row=3))
        if thread:  # a story thread (#1662): move it, say who is in it, link what moved it
            self.add_item(_Button(self._thread_state, label=THREAD_STATE_BUTTON, style=grey, row=3))
            if promise:  # who made it, to whom, when: instead of "who's involved"
                self.add_item(_Button(self._promise_by, label=PROMISE_BY_BUTTON, style=grey, row=3))
                self.add_item(_Button(self._promise_to, label=PROMISE_TO_BUTTON, style=grey, row=3))
                self.add_item(
                    _Button(self._promise_due, label=PROMISE_DUE_BUTTON, style=grey, row=3)
                )
            else:
                self.add_item(
                    _Button(self._thread_involve, label=THREAD_INVOLVE_BUTTON, style=grey, row=3)
                )
            self.add_item(_Button(self._thread_link, label=THREAD_LINK_BUTTON, style=grey, row=3))
        if standing:  # an NPC, group or place: how it feels about the party (#1655)
            self.add_item(_Button(self._standing, label=STANDING_BUTTON, style=grey, row=3))
        if deed:  # a player character or the party: a deed the DM records (#1732)
            self.add_item(_Button(self._deed, label=DEED_BUTTON, style=grey, row=3))
        if companion:  # a character who is not a player character: who it travels with (#3505)
            self.add_item(_Button(self._travels, label=companion_ui.BUTTON, style=grey, row=3))
        if size:  # a place: how big it is (#4173), beside its standing button
            self.add_item(_Button(self._place_size, label=place_size.BUTTON, style=grey, row=3))
            for row in (3, 2, 1):  # its land, climate and ruler (#4256), first row with room
                if sum(1 for c in self.children if getattr(c, "row", None) == row) < 5:
                    self.add_item(
                        _Button(self._place_world, label=place_world.BUTTON, style=grey, row=row)
                    )
                    break
            for row in (3, 2, 1):  # its culture and who lives there (#4257), the same way
                if sum(1 for c in self.children if getattr(c, "row", None) == row) < 5:
                    self.add_item(
                        _Button(
                            self._place_peoples, label=place_world.PEOPLES_BUTTON, style=grey,
                            row=row,
                        )
                    )  # fmt: skip
                    break
        if leave or come_back:  # the party record (#4537 2a, 4a): left it, or back in it
            press, label = (
                (self._leave, party_card.LEAVE_BUTTON)
                if leave
                else (self._come_back, party_card.RETURN_BUTTON)
            )
            for row in (3, 2, 1, 4):  # (first row with room)
                if sum(1 for c in self.children if getattr(c, "row", None) == row) < 5:
                    self.add_item(_Button(press, label=label, style=grey, row=row))
                    break
        self.catch_up = list(catch_up)  # (#4537 4b: id, name, how many, for the press)
        if catch_up:
            label = (
                party_tell.one_label(catch_up[0][1])
                if len(catch_up) == 1
                else party_tell.CATCH_UP_MANY
            )
            for row in (3, 2, 1, 4):  # (first row with room)
                if sum(1 for c in self.children if getattr(c, "row", None) == row) < 5:
                    self.add_item(_Button(self._catch_up, label=label, style=grey, row=row))
                    break
        # a route place's stated length (#4255): its words, and ✅ for DMbot's read
        self.length_words = route_length[0] if route_length is not None else ""
        if route_length is not None:
            presses = [(self._route_length, place_size.LENGTH_BUTTON)]
            presses.append((self._route_condition, route_condition_ui.BUTTON))  # (#4258)
            if route_length[0] and route_length[1]:
                presses.append((self._keep_route_length, place_size.KEEP_LENGTH_BUTTON))
            for press, label in presses:
                for row in (3, 2, 1):
                    if sum(1 for c in self.children if getattr(c, "row", None) == row) < 5:
                        self.add_item(_Button(press, label=label, style=grey, row=row))
                        break
        self.assumed = assumed  # the place's assumed parent, its connection's id (#4173 slice 3)
        if assumed is not None:  # (DMbot's guess of where it is: the DM says it's right)
            for row in (3, 2, 1, 0):  # (row 0 too, so a full card still lets the DM clear it)
                if sum(1 for c in self.children if getattr(c, "row", None) == row) < 5:
                    self.add_item(_Button(self._assumed_right, label=RIGHT_BUTTON, row=row))
                    break
        self.is_setting = bool(setting)
        if setting is not None:  # the campaign's setting (#4173 slice 2), first row with room
            # (DMbot's guess from the adventure gets ✅ / ✖ in its place: #4173 slice 2b)
            presses = (
                [
                    (self._keep_setting, place_size.KEEP_SETTING_BUTTON),
                    (self._not_setting, place_size.NOT_SETTING_BUTTON),
                ]
                if setting and setting_guessed
                else [
                    (
                        self._flip_setting,
                        place_size.SETTING_OFF_BUTTON if setting else place_size.SETTING_ON_BUTTON,
                    )
                ]
            )
            for press, label in presses:
                for row in (3, 2, 1):
                    if sum(1 for c in self.children if getattr(c, "row", None) == row) < 5:
                        self.add_item(_Button(press, label=label, style=grey, row=row))
                        break
        if languages:  # a character with no sheet: the languages the story gives it (#4229)
            for row in (3, 2):  # (the first row with room, as the players' line below)
                if sum(1 for c in self.children if getattr(c, "row", None) == row) < 5:
                    self.add_item(
                        _Button(
                            self._languages,
                            label=languages_card.LANGUAGES_BUTTON,
                            style=grey,
                            row=row,
                        )
                    )
                    break
        if clue:  # a clue or secret: who knows it (#1649); an item has the row-3 button instead
            self.add_item(_Button(self._who_knows, label=CLUE_BUTTON, style=grey, row=3))
        if players_line:  # the DM's line for the players (#2967), on the first row with room
            for row in (2, 3):
                if sum(1 for c in self.children if getattr(c, "row", None) == row) < 5:
                    self.add_item(
                        _Button(self._players_line, label=PLAYERS_LINE_BUTTON, style=grey, row=row)
                    )
                    break
        if cut:
            # One select for every cut section, not a button each: Discord allows five rows.
            self.show_all = _Select(
                self._show_all,
                placeholder=SHOW_ALL,
                options=[discord.SelectOption(label=label, value=key) for key, label in cut],
                row=4,
            )
            # Row 4 is the menu's alone (a select takes a whole row): the Undo and Finish buttons
            # sit on rows 0 and 1, which have room, because one on row 4, or on row 3 beside a
            # thread's five buttons, made the card fail to build (#2339: "item would not fit at
            # row 4 (6 > 5 width)").
            self.add_item(self.show_all)
        if suggest:  # on the first row with room, as the players' line is: row 2 can be full
            for row in (2, 3, 1):
                if sum(1 for c in self.children if getattr(c, "row", None) == row) < 5:
                    self.add_item(_Button(self._suggest, label=SUGGEST_BUTTON, style=grey, row=row))
                    break
        if thread:
            # a story thread's steps, rewards and more, and its bigger thread (#4471): one button,
            # placed after every other so it never takes a row another needs; never row 4, the
            # "Show all" select's (the reviewer's finding on #4471)
            for row in (3, 2, 1, 0):
                try:  # (Discord's own check: buttons placed without a row count too)
                    self.add_item(
                        _Button(
                            self._thread_parts, label=thread_parts_ui.PARTS_BUTTON, style=grey,
                            row=row,
                        )
                    )  # fmt: skip
                    break
                except ValueError:
                    continue
            else:
                log.info("No room on a thread's card for its steps button")
        if words:  # the DM's: connect this name to another by saying how in words (#2940)
            # Placed wherever there is room, row 3 last: it holds a kind's own buttons (one of a
            # kind, a thread's steps), which their tests and the DM look for there.
            for row in (2, 1, 0, 3):
                try:
                    self.add_item(
                        _Button(
                            self._connect_words, label=CONNECT_WORDS_BUTTON, style=grey, row=row
                        )
                    )
                    break
                except ValueError:
                    continue
            else:
                log.info("No room on a name card for the connect-in-words button")
        if say_it_url:  # the DM's private card only: opens the name on the website (#2580)
            try:  # placed wherever there is room; a card that is full simply goes without it
                self.add_item(discord.ui.Button(label=all_names.SAY_IT, url=say_it_url))
            except ValueError:
                log.info("No room on a name card for the Say it link")

    async def _connect_words(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.name_dropdown import show_dropdown  # (it builds on this module)

        # The other name from a list, then the form for the words (`choose_other`).
        await show_dropdown(interaction, self.campaign_id, self.entity_id, IN_WORDS, replacing=self)

    async def _book(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.book_link import show_picker

        await _answer_first(interaction, in_place=True)
        self.stop()
        await show_picker(interaction, self.campaign_id, self.entity_id)

    async def _thread_state(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.threads import open_change_state

        await _answer_first(interaction, in_place=True)
        self.stop()
        await open_change_state(interaction, self.campaign_id, self.entity_id)

    async def _thread_involve(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.threads import InvolveForm

        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return
        if not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, "Only the DM can change a story thread.")
            return
        await interaction.response.send_modal(InvolveForm(self.campaign_id, self.entity_id))

    async def _led_to(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.threads import LedToForm

        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return
        if not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, "Only the DM can do that.")
            return
        await interaction.response.send_modal(LedToForm(self.campaign_id, self.entity_id))

    async def _promise_form(self, interaction: discord.Interaction, which: str) -> None:
        from dmbot.ui.threads import DueForm, PartyForm

        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return
        if not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, "Only the DM can change a story thread.")
            return
        form: Any = (
            DueForm(self.campaign_id, self.entity_id)
            if which == "due"
            else PartyForm(self.campaign_id, self.entity_id, to=which == "to")
        )
        await interaction.response.send_modal(form)

    async def _promise_by(self, interaction: discord.Interaction) -> None:
        await self._promise_form(interaction, "by")

    async def _promise_to(self, interaction: discord.Interaction) -> None:
        await self._promise_form(interaction, "to")

    async def _promise_due(self, interaction: discord.Interaction) -> None:
        await self._promise_form(interaction, "due")

    async def _thread_parts(self, interaction: discord.Interaction) -> None:
        await _answer_first(interaction, in_place=True)
        self.stop()
        await thread_parts_ui.open_parts(interaction, self.campaign_id, self.entity_id)

    async def _thread_link(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.threads import LinkForm

        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return
        if not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, "Only the DM can change a story thread.")
            return
        await interaction.response.send_modal(LinkForm(self.campaign_id, self.entity_id))

    async def _keep_setting(self, interaction: discord.Interaction) -> None:
        self.stop()
        await place_size.answer_guess(interaction, self.campaign_id, self.entity_id, keep=True)

    async def _not_setting(self, interaction: discord.Interaction) -> None:
        self.stop()
        await place_size.answer_guess(interaction, self.campaign_id, self.entity_id, keep=False)

    async def _flip_setting(self, interaction: discord.Interaction) -> None:
        self.stop()
        await place_size.flip_setting(
            interaction, self.campaign_id, self.entity_id, not self.is_setting
        )

    async def _assumed_right(self, interaction: discord.Interaction) -> None:
        self.stop()
        if self.assumed is not None:
            await confirm_assumed(interaction, self.campaign_id, self.entity_id, self.assumed)

    async def _place_size(self, interaction: discord.Interaction) -> None:
        self.stop()
        await place_size.show_sizes(interaction, self.campaign_id, self.entity_id)

    async def _route_length(self, interaction: discord.Interaction) -> None:
        self.stop()
        await place_size.ask_length(
            interaction, self.campaign_id, self.entity_id, self.length_words
        )

    async def _route_condition(self, interaction: discord.Interaction) -> None:
        self.stop()
        await route_condition_ui.show(interaction, self.campaign_id, entity_id=self.entity_id)

    async def _keep_route_length(self, interaction: discord.Interaction) -> None:
        self.stop()
        await place_size.set_length(interaction, self.campaign_id, self.entity_id, "", keep=True)

    async def _place_world(self, interaction: discord.Interaction) -> None:
        self.stop()
        await place_world.show_world(interaction, self.campaign_id, self.entity_id)

    async def _place_peoples(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.place_peoples import show_peoples

        self.stop()
        await show_peoples(interaction, self.campaign_id, self.entity_id)

    async def _languages(self, interaction: discord.Interaction) -> None:
        self.stop()
        await languages_card.show_languages(interaction, self.campaign_id, self.entity_id)

    async def _travels(self, interaction: discord.Interaction) -> None:
        if await companion_ui.start(interaction, self.campaign_id, self.entity_id):
            self.stop()  # (only when the menu replaced the card; a refusal leaves it working)

    async def _leave(self, interaction: discord.Interaction) -> None:
        self.stop()
        await party_card.ask_why(interaction, self.campaign_id, self.entity_id)

    async def _come_back(self, interaction: discord.Interaction) -> None:
        self.stop()
        await party_card.come_back(interaction, self.campaign_id, self.entity_id)

    async def _catch_up(self, interaction: discord.Interaction) -> None:
        self.stop()
        if len(self.catch_up) == 1:
            member = self.catch_up[0][0]
            await party_tell.catch_up(interaction, self.campaign_id, member, self.entity_id)
        else:
            await party_tell.choose(interaction, self.campaign_id, self.entity_id, self.catch_up)

    async def _deed(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.deeds import start

        await start(interaction, self.campaign_id, self.entity_id)

    async def _standing(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.standing import show_standing

        await _answer_first(interaction, in_place=True)
        self.stop()
        await show_standing(interaction, self.campaign_id, self.entity_id)

    async def _who_knows(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.clue_audience import show_audience

        await _answer_first(interaction, in_place=True)
        self.stop()
        await show_audience(interaction, self.campaign_id, self.entity_id)

    async def _flip_hidden(self, interaction: discord.Interaction) -> None:
        await _answer_first(interaction, in_place=True)
        found = await _current(interaction, self.campaign_id, self.entity_id)
        memory = _memory(interaction)
        if found is None or memory is None:
            return
        campaign, name = found
        if not sees_secrets(campaign, interaction.user.id):  # checked on every press
            await _tell(interaction, "Only the DM can change that.")
            return
        now = await memory.entity(campaign.guild_id, campaign.id, self.entity_id)
        hide = not (
            now.hidden_from_players if now is not None else self.hidden
        )  # (not a stale card)
        try:
            await memory.set_hidden_from_players(
                campaign.guild_id,
                campaign.id,
                self.entity_id,
                hide,
                source=DM,
                dm_chose_secret=True,
            )
        except MemoryRuleError as exc:
            await _tell(interaction, f"Couldn't change it. {exc}")
            return
        changed(interaction, campaign)
        note = (
            f"🙈 **{_md(name)}** is hidden. Only you can see it."
            if hide
            else f"👀 Players can see **{_md(name)}** now."
        )
        await show_card(interaction, campaign.id, self.entity_id, replace=True, note=note)

    async def _one_of_a_kind(self, interaction: discord.Interaction) -> None:
        await _answer_first(interaction, in_place=True)
        found = await _current(interaction, self.campaign_id, self.entity_id)
        memory = _memory(interaction)
        if found is None or memory is None:
            return
        campaign, name = found
        if not sees_secrets(campaign, interaction.user.id):  # only the campaign's DMs
            await _tell(interaction, "Only the DM can change that.")
            return
        now_unique = not self.unique
        try:
            await memory.set_unique(
                campaign.guild_id, campaign.id, self.entity_id, now_unique, source=DM
            )
        except MemoryRuleError as exc:
            await _tell(interaction, f"Couldn't change it. {exc}")
            return
        changed(interaction, campaign)
        note = (
            f"☝️ Noted: there is only one **{_md(name)}**. It goes in your after-session "
            "report if two characters carry it. You can change this any time."
            if now_unique
            else f"Noted: there can be more than one **{_md(name)}**."
        )
        await show_card(interaction, campaign.id, self.entity_id, replace=True, note=note)

    async def _unlink_sheet(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.sheets import dm_unlink

        await _answer_first(interaction, in_place=True)
        found = await _current(interaction, self.campaign_id, self.entity_id)
        if found is None:
            return
        campaign, name = found
        self.stop()
        gone = await dm_unlink(interaction, campaign.guild_id, campaign.id, self.entity_id)
        note = (
            f"DMbot forgot **{_md(name)}**'s sheet. The player can link it again with 📜 My "
            "character sheet."
            if gone
            else None
        )
        await show_card(interaction, self.campaign_id, self.entity_id, replace=True, note=note)

    async def _show_all(self, interaction: discord.Interaction) -> None:
        # A new private message; the card stays as it is.
        await show_section(interaction, self.campaign_id, self.entity_id, self.show_all.values[0])

    async def _edit_others(self, interaction: discord.Interaction) -> None:
        await _answer_first(interaction, in_place=True)
        found = await _current(interaction, self.campaign_id, self.entity_id)
        if found is None:
            return
        campaign, name = found
        listed = await _other_names(interaction, campaign, self.entity_id, name)
        if not listed:
            await _tell(
                interaction,
                f"**{_md(name)}** has no other names yet. Press {ALSO_CALLED} to add one.",
            )
            return
        self.stop()
        more = (
            f" Showing the first {logic.SELECT_OPTIONS_MAX}."
            if len(listed) > logic.SELECT_OPTIONS_MAX
            else ""
        )
        await _replace(
            interaction,
            f"**Other names for {_md(name)}:** pick one to change.{more}",
            OtherNames(self.campaign_id, self.entity_id, listed),
        )

    async def _same(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.name_dropdown import show_dropdown  # (it builds on this module)

        # A list to pick from; "Type a name" there keeps the old search (#2321).
        await show_dropdown(interaction, self.campaign_id, self.entity_id, SAME, replacing=self)

    async def _connect(self, interaction: discord.Interaction) -> None:
        await _answer_first(interaction, in_place=True)
        found = await _current(interaction, self.campaign_id, self.entity_id)
        if found is None:
            return
        campaign, name = found
        names = await _names(interaction, campaign)
        memory = _memory(interaction)
        if names is None or memory is None:
            return
        secrets = sees_secrets(campaign, interaction.user.id)
        rows = _rows(
            names,
            self.entity_id,
            await memory.relations(
                campaign.guild_id,
                campaign.id,
                entity_id=self.entity_id,
                confirmed_only=True,
                include_secret=secrets,
            ),
            secrets,
            # (the menu reads the card's words, the DM's Reputation included, #3642)
            await _dm_standing(memory, campaign, self.entity_id, secrets),
            history=secrets,  # (the DM can still fix an ended holding, #4115)
        )
        self.stop()
        back = " Or use ✏️ Edit a connection… to change one that's there." if rows else ""
        await _replace(
            interaction,
            f"**How is {_md(name)} connected?** Pick how, then the other name.{back}"
            + (" 🤫 hides it from players." if secrets else ""),
            Connect(self.campaign_id, self.entity_id, name, rows, secrets=secrets),
        )

    async def _fix(self, interaction: discord.Interaction) -> None:
        found = await _current(interaction, self.campaign_id, self.entity_id)
        if found:
            self.origin = None  # the form's answer replaces this message; cancel keeps it
            # The narrator's spelling is asked for only where spoken recaps are on for the
            # campaign (#1419); a form must open within 3 seconds, so a slow check means no field.
            spoken = await _spoken_recaps(interaction, found[0])
            said = None
            memory = _memory(interaction)
            if spoken and memory is not None:
                said = await memory.said_as(found[0].guild_id, found[0].id, self.entity_id)
            await interaction.response.send_modal(
                FixSpellingForm(
                    self.campaign_id,
                    self.entity_id,
                    found[1],
                    spoken=spoken,
                    said_as=said,
                    described=self.described,
                )
            )

    async def _players_line(self, interaction: discord.Interaction) -> None:
        found = await _current(interaction, self.campaign_id, self.entity_id)
        memory = _memory(interaction)
        if found is None or memory is None:
            return
        campaign, name = found
        if not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, "Only a DM of this campaign can do that.")
            return
        entity = await memory.entity(campaign.guild_id, campaign.id, self.entity_id)
        self.origin = None  # the form's answer replaces this message; cancel keeps it
        await interaction.response.send_modal(
            PlayersLineForm(
                self.campaign_id, self.entity_id, name, entity.players_text if entity else None
            )
        )

    async def _say(self, interaction: discord.Interaction) -> None:
        found = await _current(interaction, self.campaign_id, self.entity_id)
        memory = _memory(interaction)
        if found is None or memory is None:
            return
        campaign, name = found
        if not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, "Only a DM of this campaign can do that.")
            return
        # No plan check here: a slow one would pass Discord's 3 seconds for opening a form. The
        # card shows this button only while spoken recaps are on, and the submit checks again.
        said = await memory.said_as(campaign.guild_id, campaign.id, self.entity_id)
        self.origin = None  # the form's answer replaces this message; cancel keeps it
        await interaction.response.send_modal(SayForm(self.campaign_id, self.entity_id, name, said))

    async def _suggest(self, interaction: discord.Interaction) -> None:
        """💡 Suggest (#2316): DMbot offers how to say this name, from the name and its kind
        alone. Nothing is saved until the DM presses Use this."""
        await _answer_first(interaction, in_place=False)
        found = await _current(interaction, self.campaign_id, self.entity_id)
        memory = _memory(interaction)
        ai = getattr(interaction.client, "said_as_ai", None)
        if found is None or memory is None:
            return
        campaign, name = found
        if not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, "Only a DM of this campaign can do that.")
            return
        if ai is None or not await _spoken_recaps(interaction, campaign):
            await _tell(interaction, SAY_NOT_ON)
            return
        entity = await memory.entity(campaign.guild_id, campaign.id, self.entity_id)
        if entity is None:
            await _tell(interaction, GONE)
            return
        try:
            # (A spoken-recaps plan always includes a working one, so no separate AI-plan check.)
            async with asyncio.timeout(SUGGEST_WAIT_S):
                spelling = await said_as_suggest.suggest(ai, name, entity.type)
        except (said_as_suggest.SuggestFailed, TimeoutError):
            await _tell(interaction, SUGGEST_FAILED)
            return
        if not spelling:
            await _tell(interaction, SUGGEST_NONE)
            return
        view = SuggestOffer(self.campaign_id, self.entity_id, spelling)
        await _send(
            interaction,
            f"💡 DMbot suggests the narrator say **{_md(name)}** as **{_md(spelling)}**. Use it?",
            view,
        )

    async def _add(self, interaction: discord.Interaction) -> None:
        found = await _current(interaction, self.campaign_id, self.entity_id)
        if found:
            self.origin = None  # the form's answer replaces this message; cancel keeps it
            secrets = sees_secrets(found[0], interaction.user.id)
            await interaction.response.send_modal(
                AnotherNameForm(self.campaign_id, self.entity_id, found[1], secrets=secrets)
            )

    async def _change_kind(self, interaction: discord.Interaction) -> None:
        found = await _current(interaction, self.campaign_id, self.entity_id)
        if found is None:
            return
        self.stop()
        view = KindChange(self.campaign_id, self.entity_id, found[1])
        await _replace(interaction, f"**What is {_md(found[1])}?**", view)

    async def _remove(self, interaction: discord.Interaction) -> None:
        found = await _current(interaction, self.campaign_id, self.entity_id)
        if found is None:
            return
        campaign, name = found
        memory = _memory(interaction)
        assert memory is not None
        own = name_key(name)
        others = [
            _md(a.text)
            for a in await memory.aliases(
                campaign.guild_id,
                campaign.id,
                entity_id=self.entity_id,
                include_secret=sees_secrets(campaign, interaction.user.id),
            )
            if a.key != own
        ]
        also = f" and its other names ({_more(others)})" if others else ""
        self.stop()
        await _replace(
            interaction,
            f"Forget **{_md(name)}**? DMbot stops listening for it{also}. Past transcripts "
            "don't change.",
            ConfirmRemove(self.campaign_id, self.entity_id),
        )


async def _spoken_recaps(interaction: discord.Interaction, campaign: Campaign) -> bool:
    """Whether the narrator's spelling is offered: spoken recaps are switched on and the
    campaign's plan includes them. False when it can't be told (the field is only a help)."""
    bot = interaction.client
    settings = getattr(bot, "settings", None)
    if settings is None or not getattr(settings, "recap_audio_on", False):
        return False
    try:
        async with asyncio.timeout(2):
            return bool(
                await bot.plan_allows("recap_audio", campaign.guild_id, campaign, fail_open=False)  # type: ignore[attr-defined]
            )
    except Exception:
        return False


SAID_AS_LABEL = "How to say it in the narration (optional)"
SAID_AS_HELP = "Spell it how it sounds, like Kah-zeth. Empty: as written."


def renamed_key(old: str, new: str) -> bool:
    return name_key(old) != name_key(new)


@dataclass(frozen=True, slots=True)
class PastNote:
    text: str = ""
    remaining: int = 0  # lines more than one run does: the Finish button carries on


async def _names_around(
    memory: MemoryStore, campaign: Campaign, entity_id: str, old: str
) -> tuple[bool, list[str], list[str]]:
    """(kept, longer, hidden) for a respelling of `old` (#2170). `kept`: the entry still has the
    old spelling as an old spelling (a clash drops it, and then nothing is rewritten). `longer`:
    the names that hold the old spelling as whole words ("Branok Hall"), never rewritten inside.
    `hidden`: names players must not read, which a respelling must not complete: every secret
    name, and the names of entries that are the DM's alone or known to only some people. They only
    stop a change; nothing is ever written from them. The names are read once."""
    old_key = name_key(old)
    everyone = await memory.aliases(campaign.guild_id, campaign.id, include_secret=True)
    kept = any(a.entity_id == entity_id and a.key == old_key and a.kind == "old" for a in everyone)
    longer = [a.text for a in everyone if a.key != old_key and contains(a.text, old)]
    entities = await memory.entities(campaign.guild_id, campaign.id)
    held = await memory.entries_held(campaign.guild_id, campaign.id)  # (the table, from the gate)
    private = {e.id: e.name for e in entities if e.id not in held or e.type in DM_ONLY_TYPES}
    hidden = [a.text for a in everyone if a.secret or a.entity_id in private]
    hidden += private.values()
    return kept, longer, hidden


async def _respell_past(
    interaction: discord.Interaction,
    memory: MemoryStore,
    campaign: Campaign,
    entity_id: str,
    old: str,
    written: Written[Entity],
) -> PastNote:
    """After a spelling fix: the cleaned transcripts of this campaign's past sessions and its
    recaps follow (#2170); the transcripts in the same Undo. Only when the old spelling was kept as
    an old spelling (a clash with another name or a secret one drops it, and nothing is
    rewritten), and never for an entry only the DM sees or only some people know: what it says
    would reach the whole server. The DM is told the counts. A failure here never undoes the fix;
    the DM is told what to do."""
    new = written.value.name
    bot = _bot(interaction)
    entity = written.value
    if (
        written.batch is None
        or not renamed_key(old, new)
        or entity.type in DM_ONLY_TYPES
        # (fail closed: an entry the table doesn't hold, a newcomer not yet told included, never has
        # its old spelling rewritten in what the whole server reads)
        or entity.id not in await memory.entries_held(campaign.guild_id, campaign.id)
    ):
        return PastNote()
    notes: list[str] = []
    try:
        kept, longer, hidden = await _names_around(memory, campaign, entity_id, old)
        if not kept:
            return PastNote()
    except Exception:
        log.exception("Fix spelling: couldn't read the names")
        return PastNote("The past transcripts were not changed. Press Undo, then fix it again.")
    remaining = 0
    if bot.transcripts is not None:
        try:
            now = int(time.time())
            done = await bot.transcripts.respell_names(
                campaign.guild_id,
                campaign.id,
                written.batch,
                old,
                new,
                longer,
                hidden,
                now=now,
                forget_before=now - int(memory.keep_days * 86400),
            )
            log.info("Fix spelling: %d lines of %d past sessions", done.lines, done.sessions)
            remaining = done.remaining
            if done.lines:
                notes.append(done_note(_md(old), _md(new), done.lines, done.sessions))
            if remaining:
                notes.append(left_note(remaining))
        except Exception:
            log.exception("Fix spelling: couldn't carry it into the past transcripts")
            notes.append(
                "The past transcripts were not changed. Press Undo, then fix the spelling again."
            )
    if bot.recaps is not None:
        try:
            done_recaps = await bot.recaps.respell(
                campaign.guild_id, campaign.id, old, new, longer, hidden
            )
            log.info(
                "Fix spelling: %d waiting and %d posted recaps",
                done_recaps.waiting,
                done_recaps.posted,
            )  # counts only
            if done_recaps.waiting or done_recaps.posted or done_recaps.skipped:
                notes.append(
                    recaps_note(_md(old), _md(new), done_recaps, after_transcripts=bool(notes))
                )
        except Exception:
            log.exception("Fix spelling: couldn't carry it into the recaps")
            notes.append("The recaps were not changed. Press Undo, then fix the spelling again.")
    return PastNote(" ".join(notes), remaining)


class FixSpellingForm(discord.ui.Modal, title="Fix spelling"):
    name: discord.ui.TextInput[FixSpellingForm] = discord.ui.TextInput(
        label="Name", max_length=NAME_LIMIT
    )
    said_as: discord.ui.TextInput[FixSpellingForm] = discord.ui.TextInput(
        label=SAID_AS_LABEL, placeholder=SAID_AS_HELP, max_length=SAID_AS_MAX, required=False
    )

    def __init__(
        self,
        campaign_id: str,
        entity_id: str,
        current: str,
        *,
        spoken: bool = False,
        said_as: str | None = None,
        described: str | None = None,
    ) -> None:
        super().__init__(timeout=VIEW_TIMEOUT_S)
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.described = described
        if described:
            # A description gets a name, not a spelling: the same form as the question's ✏️ Give
            # it a name… (`names.GiveNameForm`), empty and required (Supervisor on #5183)
            self.title = "Give it a name"
            self.name.label = "Its name in your game"
            self.name.placeholder = "For example: the Glittering Deep"
            self.name.required = True
        else:
            self.name.default = current[:NAME_LIMIT]
        self.spoken = spoken
        self.before = said_as
        if spoken:
            self.said_as.default = (said_as or "")[:SAID_AS_MAX]
        else:
            self.remove_item(self.said_as)  # not part of this campaign's plan: no field

    async def on_error(  # type: ignore[override]  # a form's has no item (discord.py)
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        await _failed(interaction, error)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await _answer_first(interaction, in_place=True)  # saves, then reloads names
        found = await _current(interaction, self.campaign_id, self.entity_id)
        memory = _memory(interaction)
        if found is None or memory is None:
            return
        campaign, old = found
        new = " ".join(self.name.value.split())
        if self.described and name_key(new) in (name_key(old), name_key(self.described)):
            await _tell(interaction, SAME_AS_DESCRIBED)  # (nothing renamed: it stays a description)
            return
        if PRONOUNCED.search(new):  # how to say it is not how to spell it (#2332)
            await _tell(interaction, SPELLING_AND_SOUND if self.spoken else SPELLING_ONLY)
            return
        if name_key(new) != name_key(old):
            clash = await known_as(memory, campaign, new)
            if clash is not None and name_key(clash) != name_key(old):
                await _tell(interaction, already_known(new, clash))
                return
        try:
            written = await memory.rename_entity(
                campaign.guild_id, campaign.id, self.entity_id, new, source=DM
            )
        except MemoryRuleError as exc:
            await _tell(interaction, f"Couldn't change it. {exc}")
            return
        note = f"✏️ Now spelled **{_md(written.value.name)}**."
        past = await _respell_past(interaction, memory, campaign, self.entity_id, old, written)
        if past.text:
            note += " " + past.text
        if self.spoken:
            spelling = " ".join(self.said_as.value.split()) or None
            renamed = name_key(new) != name_key(old)
            if renamed and spelling is None and self.before:
                note += (
                    " The narration now says it as written; the old spelling was for the old name."
                )
            if spelling != (None if renamed else self.before):
                try:
                    await memory.set_said_as(
                        campaign.guild_id, campaign.id, self.entity_id, spelling, source=DM
                    )
                    note += (
                        f" The narration will say it as **{_md(spelling)}**."
                        if spelling
                        else " The narration will say it as written."
                    )
                except MemoryRuleError as exc:
                    note += (
                        f" The name is saved, but how recaps say it wasn't. {exc}"
                        " Open Fix spelling to try again."
                    )
        changed(interaction, campaign)
        await show_card(
            interaction,
            campaign.id,
            self.entity_id,
            replace=True,
            note=note,
            undo_spelling=written.batch if renamed_key(old, written.value.name) else None,
            finish_past=written.batch if past.remaining else None,
        )


SAY_BUTTON = "🔊 How to say it"
SUGGEST_BUTTON = "💡 Suggest saying"  # DMbot offers a spelling for the DM to take or not (#2316)
PLAYERS_LINE_BUTTON = "💬 Line for the players"  # the players' line for an entry (#2967)
SAY_NOT_ON = "Spoken recaps aren't on for this campaign, so there's nothing to set."


class PlayersLineForm(discord.ui.Modal, title="Line for the players"):
    """Sets or clears the one short line the players are told about an entry (#2967): what they
    know it is or does. It is not the DM's note, which players never see; it is shown to a player
    only where the card of that name is, and never when it names something they may not know."""

    line: discord.ui.TextInput[PlayersLineForm] = discord.ui.TextInput(
        label="Players will be told this. No secrets.",
        placeholder="One short line. Example: The lantern glows green when a monster is near.",
        max_length=PLAYERS_TEXT_MAX,
        required=False,
    )

    def __init__(self, campaign_id: str, entity_id: str, name: str, line: str | None) -> None:
        super().__init__(title=logic.shorten(f"Line for the players: {name}", 45))
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.line.default = (line or "")[:PLAYERS_TEXT_MAX]

    async def on_error(  # type: ignore[override]  # a form's has no item (discord.py)
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        await _failed(interaction, error)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await _answer_first(interaction, in_place=True)
        found = await _current(interaction, self.campaign_id, self.entity_id)
        memory = _memory(interaction)
        if found is None or memory is None:
            return
        campaign, _ = found
        if not sees_secrets(campaign, interaction.user.id):  # after the wait, as on a press
            await _tell(interaction, "Only a DM of this campaign can do that.")
            return
        text = " ".join(self.line.value.split())
        try:
            await memory.set_players_text(
                campaign.guild_id, campaign.id, self.entity_id, text, source=DM
            )
        except MemoryRuleError as exc:
            await _tell(interaction, f"Couldn't save it. {exc} Try again.")
            return
        note = (
            f"💬 Saved. Players will read this in recaps and answers, only where they can see "
            f"this entry: “{_md(text)}”. Left out if it names something they don't know yet."
            if text
            else "💬 Line for the players removed. Your own note is unchanged."
        )
        changed(interaction, campaign)
        await show_card(interaction, campaign.id, self.entity_id, replace=True, note=note)


SUGGEST_WAIT_S = 30  # a hung AI call ends with the failure words, not an endless "thinking"
SUGGEST_NONE = "No suggestion for this name. Press 🔊 How to say it to type your own."
SUGGEST_FAILED = (
    "Couldn't get a suggestion. Try 💡 again in a minute, or press 🔊 How to say it to type "
    "your own."
)


class SuggestOffer(_Menu):
    """DMbot's suggested spelling, for the DM to take or leave (#2316). The DM decides: Use this
    saves it exactly as ✏️ would (a DM only, spoken recaps still on, checked again now)."""

    def __init__(self, campaign_id: str, entity_id: str, spelling: str) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.spelling = spelling
        self.add_item(_Button(self._use, label="✅ Use this", style=discord.ButtonStyle.success))
        self.add_item(_Button(self._no, label="Skip", style=discord.ButtonStyle.secondary))

    async def _no(self, interaction: discord.Interaction) -> None:
        self.stop()
        await _replace(interaction, "👍 Left as it was.", None)

    async def _use(self, interaction: discord.Interaction) -> None:
        await _answer_first(interaction, in_place=True)
        found = await _current(interaction, self.campaign_id, self.entity_id)
        memory = _memory(interaction)
        if found is None or memory is None:
            return
        campaign, _name = found
        if not sees_secrets(campaign, interaction.user.id):  # after the wait, as on any press
            await _tell(interaction, "Only a DM of this campaign can do that.")
            return
        if not await _spoken_recaps(interaction, campaign):  # the plan may have lapsed meanwhile
            await _tell(interaction, SAY_NOT_ON)
            return
        try:
            await memory.set_said_as(
                campaign.guild_id, campaign.id, self.entity_id, self.spelling, source=DM
            )
        except MemoryRuleError as exc:
            await _tell(interaction, f"Couldn't change it. {exc}")
            return
        changed(interaction, campaign)
        self.stop()
        await show_card(
            interaction,
            campaign.id,
            self.entity_id,
            replace=True,
            note=f"🔊 Saved. The narrator will say it like **{_md(self.spelling)}**.",
        )


class SayForm(discord.ui.Modal, title="How to say it"):
    """Sets or clears how the recap narrator says one name (#2171): the same field as the
    website's Names page and the one in ✏️ Fix spelling, without touching the name."""

    said_as: discord.ui.TextInput[SayForm] = discord.ui.TextInput(
        label=SAID_AS_LABEL, placeholder=SAID_AS_HELP, max_length=SAID_AS_MAX, required=False
    )

    def __init__(self, campaign_id: str, entity_id: str, name: str, said_as: str | None) -> None:
        super().__init__(title=logic.shorten(f"How to say {name}", 45), timeout=VIEW_TIMEOUT_S)
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.said_as.default = (said_as or "")[:SAID_AS_MAX]

    async def on_error(  # type: ignore[override]  # a form's has no item (discord.py)
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        await _failed(interaction, error)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await _answer_first(interaction, in_place=True)
        found = await _current(interaction, self.campaign_id, self.entity_id)
        memory = _memory(interaction)
        if found is None or memory is None:
            return
        campaign, _ = found
        if not sees_secrets(campaign, interaction.user.id):  # after the wait, as on a press
            await _tell(interaction, "Only a DM of this campaign can do that.")
            return
        if not await _spoken_recaps(interaction, campaign):  # the plan may have lapsed meanwhile
            await _tell(interaction, SAY_NOT_ON)
            return
        spelling = " ".join(self.said_as.value.split()) or None
        try:
            await memory.set_said_as(
                campaign.guild_id, campaign.id, self.entity_id, spelling, source=DM
            )
        except MemoryRuleError as exc:
            await _tell(interaction, f"Couldn't change it. {exc}")
            return
        note = (
            f"🔊 The narrator will say it as **{_md(spelling)}**."
            if spelling
            else "🔊 The narrator will say it as written."
        )
        changed(interaction, campaign)
        await show_card(interaction, campaign.id, self.entity_id, replace=True, note=note)


class AnotherNameForm(discord.ui.Modal, title="Add another name"):
    other: discord.ui.TextInput[AnotherNameForm] = discord.ui.TextInput(
        label="Other names or nicknames",
        placeholder="Separate with commas. For example: Bell, the old knight",
        required=False,
        max_length=400,
    )
    secret: discord.ui.TextInput[AnotherNameForm] = discord.ui.TextInput(
        label="Disguises or secret identities (optional)",
        placeholder="Example: the hooded stranger. Players never learn who it really is.",
        required=False,
        max_length=400,
    )

    def __init__(self, campaign_id: str, entity_id: str, name: str, *, secrets: bool) -> None:
        super().__init__(title=logic.shorten(f"Other names for {name}", 45), timeout=VIEW_TIMEOUT_S)
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        if not secrets:  # only the campaign's DMs deal in secret names
            self.remove_item(self.secret)
            self.other.required = True

    async def on_error(  # type: ignore[override]  # a form's has no item (discord.py)
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        await _failed(interaction, error)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await _answer_first(interaction, in_place=True)  # saves, then reloads names
        found = await _current(interaction, self.campaign_id, self.entity_id)
        memory = _memory(interaction)
        if found is None or memory is None:
            return
        campaign, name = found
        secret_ok = sees_secrets(campaign, interaction.user.id)
        plain = split_names(self.other.value)
        hidden = split_names(self.secret.value) if secret_ok else []
        if not plain and not hidden:
            await _tell(interaction, "Nothing added. Type at least one name.")
            return
        gid, cid = campaign.guild_id, campaign.id
        added: list[str] = []
        kept: list[str] = []
        problems: list[str] = []
        for text, secret in [*((t, False) for t in plain), *((t, True) for t in hidden)]:
            clash = None if secret else await known_as(memory, campaign, text)
            if clash is not None and name_key(clash) != name_key(name):
                problems.append(f"**{_md(text)}** is already {_md(clash)}'s")
                continue
            try:
                await memory.add_alias(
                    gid,
                    cid,
                    self.entity_id,
                    text,
                    kind="title" if secret else "nickname",
                    source=DM,
                    status=CONFIRMED,
                    secret=secret,
                    dm_chose_secret=True,
                )
            except MemoryRuleError as exc:
                problems.append(f"**{_md(text)}**: {exc}")
                continue
            (kept if secret else added).append(f"**{_md(text)}**")
        changed(interaction, campaign)
        lines = []
        if added:
            lines.append(f"✅ DMbot now also listens for {', '.join(added)} as **{_md(name)}**.")
        if kept:
            lines.append(
                f"🤫 Kept secret: {', '.join(kept)}. Hidden from players. DMbot never puts it "
                "in the transcript."
            )
        if problems:
            lines.append(f"Couldn't add {'; '.join(problems)}.")
        await show_card(interaction, cid, self.entity_id, replace=True, note="\n".join(lines))


class KindChange(_Menu):
    def __init__(self, campaign_id: str, entity_id: str, name: str) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.name = name
        self.pick = _Select(
            self._picked,
            placeholder="Pick one…",
            options=[discord.SelectOption(label=label, value=k) for k, label in KINDS.items()],
        )
        self.add_item(self.pick)
        self.add_item(_Button(self._back, label="Back", style=discord.ButtonStyle.secondary))

    async def _picked(self, interaction: discord.Interaction) -> None:
        await _answer_first(interaction, in_place=True)
        campaign = await _campaign_for(interaction, self.campaign_id)
        memory = _memory(interaction)
        if campaign is None or memory is None:
            return
        kind = self.pick.values[0]
        if kind == PC:
            self.clear_items()
            self.add_item(_UserSelect(self._player_picked))

            async def allowed(press: discord.Interaction) -> bool:
                return await _campaign_for(press, self.campaign_id) is not None

            self.add_item(  # (#3004) a player who has not joined the server yet
                player_id.type_id_button(campaign.guild_id, allowed, self._player_typed, self._back)
            )
            self.add_item(_Button(self._back, label="Back", style=discord.ButtonStyle.secondary))
            await add_remembered(interaction, self, self._player_picked, campaign.guild_id)
            await _replace(interaction, f"**Who plays {_md(self.name)}?**", self)
            return
        try:
            await memory.set_entity_type(
                campaign.guild_id, campaign.id, self.entity_id, kind, source=DM
            )
        except MemoryRuleError:
            await _tell(interaction, GONE)
            return
        changed(interaction, campaign)
        self.stop()
        await show_card(interaction, self.campaign_id, self.entity_id, replace=True)

    async def _player_typed(
        self, interaction: discord.Interaction, user_id: int, name: str
    ) -> None:
        await self._link_player(interaction, user_id)

    async def _player_picked(
        self, interaction: discord.Interaction, player: discord.User | discord.Member
    ) -> None:
        if player.bot:
            await _tell(interaction, "Pick a person, not a bot.")
            return
        await self._link_player(interaction, player.id)

    async def _link_player(self, interaction: discord.Interaction, user_id: int) -> None:
        await _answer_first(interaction, in_place=True)
        campaign = await _campaign_for(interaction, self.campaign_id)
        memory = _memory(interaction)
        if campaign is None or memory is None:
            return
        try:
            await memory.confirm_entity(
                campaign.guild_id, campaign.id, self.entity_id, PC, source=DM, played_by=user_id
            )
        except MemoryRuleError:
            await _tell(interaction, GONE)
            return
        await memory.party_on_assignment(campaign.guild_id, campaign.id)  # (a lore-only start)
        changed(interaction, campaign)
        self.stop()
        await show_card(interaction, self.campaign_id, self.entity_id, replace=True)
        from dmbot.ui import party_join  # ("Since when…?", #4537 slice 2b; lazy: it imports this)

        await party_join.ask_since_when(interaction, campaign, self.entity_id)

    async def _back(self, interaction: discord.Interaction) -> None:
        self.stop()
        await show_card(interaction, self.campaign_id, self.entity_id, replace=True)


class ConfirmRemove(_Menu):
    def __init__(self, campaign_id: str, entity_id: str) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.add_item(_Button(self._forget, label="Forget it", style=discord.ButtonStyle.danger))
        self.add_item(_Button(self._keep, label="Keep it", style=discord.ButtonStyle.secondary))

    async def _forget(self, interaction: discord.Interaction) -> None:
        found = await _current(interaction, self.campaign_id, self.entity_id)  # still there?
        memory = _memory(interaction)
        if found is None or memory is None:
            return
        campaign, _ = found
        try:
            written = await memory.set_entity_status(
                campaign.guild_id, campaign.id, self.entity_id, REJECTED, source=DM
            )
        except MemoryRuleError:
            await _tell(interaction, GONE)
            return
        changed(interaction, campaign)
        self.stop()
        view = discord.ui.View(timeout=None)
        if written.batch is not None:
            view.add_item(UndoButton(campaign.id, self.entity_id, written.batch))
        await interaction.response.edit_message(
            content=f"Forgot **{_md(written.value.name)}**. Wrong? Press **Undo** within "
            f"{days(memory.keep_days)} to bring it back.",
            view=view,
        )

    async def _keep(self, interaction: discord.Interaction) -> None:
        self.stop()
        await show_card(interaction, self.campaign_id, self.entity_id, replace=True)


class UndoButton(
    discord.ui.DynamicItem[discord.ui.Button[discord.ui.View]],
    template=r"dmbot:undo:(?P<campaign>[0-9a-f]{32}):(?P<entity>[0-9a-f]{32}):(?P<batch>[0-9]{1,18})",
):
    """Undo forgetting a name, or a 🔗 Same as… (`entity` is the name that went); keeps
    working after a restart (all it needs is in its ID, under Discord's 100 characters).
    Only acts while that name is still forgotten or joined to another."""

    PREFIX = "dmbot:undo"

    def __init__(self, campaign_id: str, entity_id: str, batch: int) -> None:
        super().__init__(
            discord.ui.Button(
                label="Undo",
                style=discord.ButtonStyle.secondary,
                custom_id=f"{self.PREFIX}:{campaign_id}:{entity_id}:{batch}",
            )
        )
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.batch = batch

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: discord.ui.Item[Any], match: re.Match[str]
    ) -> UndoButton:
        return cls(match["campaign"], match["entity"], int(match["batch"]))

    def busy(self, name: str) -> str:
        return f"↩️ Undoing… bringing back **{_md(name)}**."

    def done(self, name: str) -> str:
        return f"↩️ **{_md(name)}** is back, with its other names and connections."

    async def callback(self, interaction: discord.Interaction) -> Any:
        await _answer_first(interaction, in_place=True)  # (#1803) two reads come before "Undoing…"
        campaign = await _campaign_for(interaction, self.campaign_id)
        memory = _memory(interaction)
        if campaign is None or memory is None:
            return
        entity = await memory.entity(campaign.guild_id, campaign.id, self.entity_id)
        if entity is None or entity.status not in (REJECTED, MERGED):
            await _tell(interaction, "Nothing to undo: that was already undone or changed.")
            return
        # Answer Discord at once (#351): a big undo can take longer than its 3 seconds.
        # Saying so in place also takes the button away, so it isn't pressed twice.
        await _replace(interaction, self.busy(entity.name), None)
        try:
            await memory.undo(campaign.guild_id, campaign.id, self.batch)
        except MemoryRuleError as exc:
            now = await memory.entity(campaign.guild_id, campaign.id, self.entity_id)
            if now is not None and now.status not in (REJECTED, MERGED):  # a second press
                await _replace(interaction, f"↩️ **{_md(entity.name)}** is already back.", None)
                return
            reason = (
                str(exc)  # too old (#164)
                if isinstance(exc, TooLateToUndo)
                else f"Couldn't undo: **{_md(entity.name)}** was changed again since."
            )
            await _replace(
                interaction,
                f"{reason} "
                + (
                    "Add it again with ➕ Add a name on the names panel (its other names and "
                    "connections need adding again too)."
                    if entity.status == REJECTED
                    else "To split them, open the card's Edit other names, press ✖ Not this "
                    "name, add it again with ➕ Add a name, then fix any connections."
                ),
                None,
            )
            return
        except Exception:
            log.exception("Undo of batch %s failed", self.batch)
            await _replace(interaction, NOTHING_CHANGED, None)
            return
        changed(interaction, campaign)
        note = self.done(entity.name)
        await show_card(interaction, campaign.id, self.entity_id, replace=True, note=note)


class UndoManyButton(
    UndoButton,
    template=r"dmbot:undomany:(?P<campaign>[0-9a-f]{32}):(?P<entity>[0-9a-f]{32}):(?P<batch>[0-9]{1,18})",
):
    """Undo a 🔗 Merge of several names (#2426): one press splits every name that went in that
    one merge. `entity` is the first name that went; the texts say it is all of them."""

    PREFIX = "dmbot:undomany"

    def busy(self, name: str) -> str:
        return "↩️ Undoing… splitting the merged names apart."

    def done(self, name: str) -> str:
        return (
            f"↩️ Done: the merged names are separate again. **{_md(name)}** is one of them, "
            "with its other names and connections."
        )


UNDO_CONNECTION_SECONDS = 600  # a wrong pick is noticed at once; later, add it again


class UndoConnectionButton(
    discord.ui.DynamicItem[discord.ui.Button[discord.ui.View]],
    template=r"dmbot:unconn:(?P<campaign>[0-9a-f]{32}):(?P<entity>[0-9a-f]{32}):(?P<batch>[0-9]{1,18})",
):
    """Undo 🧭 Remove a connection… for ten minutes (#1566). Keeps working after a restart:
    the batch of the removal is in its ID, and the connection comes back exactly as it was."""

    def __init__(self, campaign_id: str, entity_id: str, batch: int) -> None:
        super().__init__(
            discord.ui.Button(
                label="Undo",
                style=discord.ButtonStyle.secondary,
                custom_id=f"dmbot:unconn:{campaign_id}:{entity_id}:{batch}",
                row=0,
            )
        )
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.batch = batch

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: discord.ui.Item[Any], match: re.Match[str]
    ) -> UndoConnectionButton:
        return cls(match["campaign"], match["entity"], int(match["batch"]))

    async def callback(self, interaction: discord.Interaction) -> Any:
        # Checked on every press, like the removal itself; a secret connection also needs a DM.
        await _answer_first(interaction, in_place=True)
        found = await _current(interaction, self.campaign_id, self.entity_id)
        memory = _memory(interaction)
        if found is None or memory is None:
            return
        campaign = found[0]
        try:
            written = await memory.undo_connection(
                campaign.guild_id,
                campaign.id,
                self.batch,
                within=UNDO_CONNECTION_SECONDS,
                secrets=sees_secrets(campaign, interaction.user.id),
            )
        except TooLateToUndo:
            await _tell(
                interaction, "Too late to undo (10 minutes). Press 🧭 Connect to… to add it again."
            )
            return
        except MemoryRuleError:
            await _tell(interaction, f"Not undone. {NOTHING_MORE}")  # changed, or already undone
            return
        changed(interaction, campaign)
        names = await _names(interaction, campaign)
        said = sentence(names, written.value, feeling=True) if names is not None else None
        note = f"Put back: {_md(said or 'that connection')}."
        await show_card(interaction, campaign.id, self.entity_id, replace=True, note=note)


class UndoSpellingButton(
    discord.ui.DynamicItem[discord.ui.Button[discord.ui.View]],
    template=r"dmbot:unspell:(?P<campaign>[0-9a-f]{32}):(?P<entity>[0-9a-f]{32}):(?P<batch>[0-9]{1,18})",
):
    """Undo ✏️ Fix spelling (#2170): the name goes back to how it was spelled and the past
    transcripts get the old spelling back where they were changed. Keeps working after a
    restart: the batch of the fix is in its ID. Only a DM of the campaign, checked on every
    press."""

    def __init__(self, campaign_id: str, entity_id: str, batch: int) -> None:
        super().__init__(
            discord.ui.Button(
                label="Undo",
                style=discord.ButtonStyle.secondary,
                custom_id=f"dmbot:unspell:{campaign_id}:{entity_id}:{batch}",
                row=0,
            )
        )
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.batch = batch

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: discord.ui.Item[Any], match: re.Match[str]
    ) -> UndoSpellingButton:
        return cls(match["campaign"], match["entity"], int(match["batch"]))

    async def callback(self, interaction: discord.Interaction) -> Any:
        await _answer_first(interaction, in_place=True)
        found = await _current(interaction, self.campaign_id, self.entity_id)
        memory = _memory(interaction)
        if found is None or memory is None:
            return
        campaign = found[0]
        if interaction.user.id not in campaign.dm_user_ids:  # on every press
            await _tell(interaction, "Only the DM can undo that.")
            return
        store = _bot(interaction).transcripts
        spellings = (
            await store.respell_spellings(campaign.guild_id, campaign.id, self.batch)
            if store is not None
            else None
        )
        refused = False
        try:
            await memory.undo(campaign.guild_id, campaign.id, self.batch)
        except TooLateToUndo as exc:
            await _tell(interaction, str(exc))
            return
        except MemoryRuleError:
            refused = True  # undone already, or changed since: the lines may still be waiting
        note = "↩️ Spelling put back."
        lines = sessions = 0
        if store is not None:
            try:
                lines, sessions = await store.undo_respell(
                    campaign.guild_id, campaign.id, self.batch
                )
            except Exception:
                log.exception("Undo of a fixed spelling: couldn't reach the past transcripts")
                note += " The past transcripts could not be put back; press Undo again."
        if refused and not lines:
            await _tell(interaction, f"Not undone. {NOTHING_MORE}")  # changed, or already undone
            return
        if refused:
            back = await _current(interaction, self.campaign_id, self.entity_id)
            if (
                spellings is not None
                and back is not None
                and name_key(back[1]) == name_key(spellings[0])
            ):
                pass  # the name was already put back (an earlier press): only the lines were left
            else:  # the name was changed again since: it stays; the lines still go back
                note = "The name was changed again since, so it stays as it is."
        if lines and spellings is not None:
            note += " " + undone_note(_md(spellings[0]), lines, sessions)
        changed(interaction, campaign)
        await show_card(interaction, campaign.id, self.entity_id, replace=True, note=note)


class FinishPastButton(
    discord.ui.DynamicItem[discord.ui.Button[discord.ui.View]],
    template=r"dmbot:finish:(?P<campaign>[0-9a-f]{32}):(?P<entity>[0-9a-f]{32}):(?P<batch>[0-9]{1,9})",
):
    """[Finish the past transcripts] (#2170): a fix that reached more lines than one run does
    carries on with the rest, in session order. Each run has its own Undo. Keeps working after a
    restart: the fix is in its ID, and its two spellings are read from what it already wrote.
    Only a DM of the campaign, checked on every press."""

    def __init__(self, campaign_id: str, entity_id: str, batch: int) -> None:
        super().__init__(
            discord.ui.Button(
                label="Finish the past transcripts",
                style=discord.ButtonStyle.primary,
                custom_id=f"dmbot:finish:{campaign_id}:{entity_id}:{batch}",
                row=1,
            )
        )
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.batch = batch

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: discord.ui.Item[Any], match: re.Match[str]
    ) -> FinishPastButton:
        return cls(match["campaign"], match["entity"], int(match["batch"]))

    async def callback(self, interaction: discord.Interaction) -> Any:
        await _answer_first(interaction, in_place=True)
        found = await _current(interaction, self.campaign_id, self.entity_id)
        memory = _memory(interaction)
        store = _bot(interaction).transcripts
        if found is None or memory is None or store is None:
            return
        campaign = found[0]
        if interaction.user.id not in campaign.dm_user_ids:  # on every press
            await _tell(interaction, "Only the DM can do that.")
            return
        spellings = await store.respell_spellings(campaign.guild_id, campaign.id, self.batch)
        if spellings is None:
            await _tell(interaction, "Nothing more to do: it was undone, or it is all done.")
            return
        old, new = spellings
        try:
            entity = await memory.entity(campaign.guild_id, campaign.id, self.entity_id)
            kept, longer, hidden = await _names_around(memory, campaign, self.entity_id, old)
        except Exception:
            log.exception("Finish the past transcripts: couldn't read the names")
            await _tell(interaction, "That didn't work. Press the button again in a moment.")
            return
        if (
            entity is None
            or name_key(entity.name) != name_key(new)  # the name was changed again since
            or not kept
            or entity.type in DM_ONLY_TYPES
            or entity.id not in await memory.entries_held(campaign.guild_id, campaign.id)
        ):
            await _tell(interaction, "That fix is out of date, so nothing was changed.")
            return
        try:
            now = int(time.time())
            done = await store.respell_names(
                campaign.guild_id,
                campaign.id,
                self.batch,
                old,
                new,
                longer,
                hidden,
                now=now,
                forget_before=now - int(memory.keep_days * 86400),
            )
        except Exception:
            log.exception("Finish the past transcripts failed")
            await _tell(interaction, "That didn't work. Press the button again in a moment.")
            return
        note = done_note(_md(old), _md(new), done.lines, done.sessions) if done.lines else ""
        if not done.lines:
            note = "Nothing more to change."
        elif done.remaining:
            note += " " + left_note(done.remaining)
        view = discord.ui.View(timeout=None)
        if done.lines:
            view.add_item(UndoRunButton(self.campaign_id, self.entity_id, self.batch, done.run))
        if done.remaining:
            view.add_item(FinishPastButton(self.campaign_id, self.entity_id, self.batch))
        await interaction.edit_original_response(
            content=f"✏️ {note}", view=view, allowed_mentions=NO_PINGS
        )


class UndoRunButton(
    discord.ui.DynamicItem[discord.ui.Button[discord.ui.View]],
    template=r"dmbot:unrun:(?P<campaign>[0-9a-f]{32}):(?P<entity>[0-9a-f]{32}):(?P<batch>[0-9]{1,9}):(?P<run>[0-9]{1,3})",
):
    """Undo one run of [Finish the past transcripts]: only the lines that run wrote. The name stays
    (its own Undo is on the card). Only a DM of the campaign, checked on every press."""

    def __init__(self, campaign_id: str, entity_id: str, batch: int, run: int) -> None:
        super().__init__(
            discord.ui.Button(
                label="Undo this part",
                style=discord.ButtonStyle.secondary,
                custom_id=f"dmbot:unrun:{campaign_id}:{entity_id}:{batch}:{run}",
            )
        )
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.batch = batch
        self.run = run

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: discord.ui.Item[Any], match: re.Match[str]
    ) -> UndoRunButton:
        return cls(match["campaign"], match["entity"], int(match["batch"]), int(match["run"]))

    async def callback(self, interaction: discord.Interaction) -> Any:
        await _answer_first(interaction, in_place=True)
        found = await _current(interaction, self.campaign_id, self.entity_id)
        store = _bot(interaction).transcripts
        if found is None or store is None:
            return
        campaign = found[0]
        if interaction.user.id not in campaign.dm_user_ids:  # on every press
            await _tell(interaction, "Only the DM can undo that.")
            return
        spellings = await store.respell_spellings(campaign.guild_id, campaign.id, self.batch)
        try:
            lines, sessions = await store.undo_respell(
                campaign.guild_id, campaign.id, self.batch, self.run
            )
        except Exception:
            log.exception("Undo of one run of a fixed spelling failed")
            await _tell(interaction, "That didn't work. Press the button again in a moment.")
            return
        old = spellings[0] if spellings is not None else "the old spelling"
        text = undone_note(_md(old), lines, sessions) if lines else "Nothing was put back."
        view = discord.ui.View(timeout=None)
        if lines:  # the part is open again: it can be done again
            view.add_item(FinishPastButton(self.campaign_id, self.entity_id, self.batch))
        await interaction.edit_original_response(
            content=f"↩️ {text}", view=view, allowed_mentions=NO_PINGS
        )


# ---- other names: ⭐ main name, 🤫 secret, ✖ not this name -------------------------------


async def _other_names(
    interaction: discord.Interaction, campaign: Campaign, entity_id: str, name: str
) -> list[Alias]:
    """The entry's confirmed other names this person may see (secret ones only for the
    campaign's DMs), not its main name."""
    memory = _memory(interaction)
    assert memory is not None
    own = name_key(name)
    return [
        a
        for a in await memory.aliases(
            campaign.guild_id,
            campaign.id,
            entity_id=entity_id,
            include_secret=sees_secrets(campaign, interaction.user.id),
        )
        if a.status == CONFIRMED and a.key != own
    ]


class OtherNames(_Menu):
    def __init__(self, campaign_id: str, entity_id: str, listed: list[Alias]) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.pick = _Select(
            self._picked,
            placeholder="Pick a name to change…",
            options=[
                discord.SelectOption(
                    label=logic.shorten(a.text, logic.OPTION_LABEL_MAX),
                    value=a.id,
                    description="🤫 Secret: hidden from players" if a.secret else "Another name",
                )
                for a in listed[: logic.SELECT_OPTIONS_MAX]
            ],
        )
        self.add_item(self.pick)
        self.add_item(_Button(self._back, label="Back", style=discord.ButtonStyle.secondary))

    async def _picked(self, interaction: discord.Interaction) -> None:
        found = await _one_name(interaction, self.campaign_id, self.entity_id, self.pick.values[0])
        if found is None:
            return
        campaign, alias, name = found
        self.stop()
        secrets = sees_secrets(campaign, interaction.user.id)
        hidden = (
            " 🤫 Secret: hidden from players, so it can't be the main name." if alias.secret else ""
        )
        await _replace(
            interaction,
            f"**{_md(alias.text)}** is another name for **{_md(name)}**.{hidden}",
            OneName(self.campaign_id, self.entity_id, alias, secrets=secrets),
        )

    async def _back(self, interaction: discord.Interaction) -> None:
        self.stop()
        await show_card(interaction, self.campaign_id, self.entity_id, replace=True)


async def _one_name(
    interaction: discord.Interaction, campaign_id: str, entity_id: str, alias_id: str
) -> tuple[Campaign, Alias, str] | None:
    """The campaign, the other name and the entry's name, checked again (tells them if
    it's gone). A secret name is never found for someone who may not see it."""
    found = await _current(interaction, campaign_id, entity_id)
    if found is None:
        return None
    campaign, name = found
    for alias in await _other_names(interaction, campaign, entity_id, name):
        if alias.id == alias_id:
            return campaign, alias, name
    await _tell(interaction, "That name isn't there any more.")
    return None


class OneName(_Menu):
    def __init__(self, campaign_id: str, entity_id: str, alias: Alias, *, secrets: bool) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.alias_id = alias.id
        grey = discord.ButtonStyle.secondary
        self.add_item(
            _Button(
                self._main,
                label="⭐ Make it the main name",
                style=discord.ButtonStyle.primary,
                disabled=alias.secret,  # the main name is the one everyone sees
            )
        )
        if secrets:  # only the campaign's DMs deal in secret names
            self.add_item(_Button(self._who, label=WHO_BUTTON, style=grey))
        self.add_item(_Button(self._not_this, label="✖ Not this name", style=grey))
        self.add_item(_Button(self._back, label="Back", style=grey))

    async def _main(self, interaction: discord.Interaction) -> None:
        await _answer_first(interaction, in_place=True)
        found = await _one_name(interaction, self.campaign_id, self.entity_id, self.alias_id)
        memory = _memory(interaction)
        if found is None or memory is None:
            return
        campaign, alias, old = found
        try:
            await memory.set_main_name(
                campaign.guild_id, campaign.id, self.entity_id, alias.id, source=DM
            )
        except MemoryRuleError as exc:
            await _tell(interaction, f"Couldn't change it. {exc}")
            return
        changed(interaction, campaign)
        self.stop()
        note = (
            f"⭐ **{_md(alias.text)}** is the main name now. **{_md(old)}** is still one of "
            "its other names."
        )
        await show_card(interaction, campaign.id, self.entity_id, replace=True, note=note)

    async def _who(self, interaction: discord.Interaction) -> None:
        """Open the three-way answer for this other name (#2935): the old keep-it-secret and stop
        keeping it secret, and the middle one between them, some player characters."""
        await show_who_page(interaction, self.campaign_id, self.entity_id, self.alias_id)

    async def _not_this(self, interaction: discord.Interaction) -> None:
        await _answer_first(interaction, in_place=True)
        found = await _one_name(interaction, self.campaign_id, self.entity_id, self.alias_id)
        memory = _memory(interaction)
        if found is None or memory is None:
            return
        campaign, alias, name = found
        try:
            await memory.update_alias(
                campaign.guild_id, campaign.id, alias.id, status=REJECTED, source=DM
            )
        except MemoryRuleError:
            await _tell(interaction, "That name isn't there any more.")
            return
        changed(interaction, campaign)
        self.stop()
        note = (
            f"✖ DMbot stops listening for **{_md(alias.text)}** as **{_md(name)}**. Wrong? "
            f"Press {ALSO_CALLED} to add it back."
        )
        await show_card(interaction, campaign.id, self.entity_id, replace=True, note=note)

    async def _back(self, interaction: discord.Interaction) -> None:
        self.stop()
        await show_card(interaction, self.campaign_id, self.entity_id, replace=True)


async def show_who_page(
    interaction: discord.Interaction,
    campaign_id: str,
    entity_id: str,
    alias_id: str,
    *,
    note: str = "",
    undo: Sequence[int] = (),
) -> None:
    """The "Who knows this?" page of a secret other name (#2935), with, for the DM, who was told
    the name is its entry and who still can be (#3542). `note`: what was just done, on top;
    `undo`: the batches a 🌍 Common knowledge answer made, for its ↩ Undo (#4537)."""
    await _answer_first(interaction, in_place=True)
    found = await _one_name(interaction, campaign_id, entity_id, alias_id)
    memory = _memory(interaction)
    if found is None or memory is None:
        return
    campaign, alias, entry = found
    if not sees_secrets(campaign, interaction.user.id):
        await _tell(interaction, "Only the campaign's DMs can change secret names.")
        return
    party = await memory.party_and_others(campaign.guild_id, campaign.id)
    pcs, notes = pick_choices(party)  # (the party first, then who left, then NPCs: #4537 §10)
    knowing = (await memory.alias_knowers(campaign.guild_id, campaign.id, [alias.id])).get(
        alias.id, []
    )
    told = await memory.told_characters(campaign.guild_id, campaign.id, alias.id)
    who = name_edits.who_knows_now(alias, knowing)
    if who == link_edits.EVERYONE and alias.id in await memory.common_knowledge(
        campaign.guild_id, campaign.id, "alias", [alias.id]
    ):
        who = link_edits.COMMON
    names = dict(pcs)
    view = WhoKnowsName(
        campaign_id, entity_id, alias.id, pcs,
        chosen=[c for c in knowing if c in names], now=who, undo=undo, notes=notes,
        holders=[c for c in knowing if c in names and c not in told],
        told=[c for c in told if c in names], alias_text=alias.text, entry_name=entry,
    )  # fmt: skip
    text = (
        knows_line(party, knowing, who=who, common=who == link_edits.COMMON)
        + "\n"
        + who_text(
            f"**{_md(alias.text)}**",
            who,
            knowing,
            names,
            has_characters=bool(party.party or party.left),
            thing="name",
        )
    )
    lines = told_name.told_lines(told, names, alias.text, entry)
    if lines:
        text = f"{text}\n{lines}"
    await _replace(interaction, f"{note}\n\n{text}" if note else text, view)


class WhoKnowsName(WhoKnowsMenu):
    """The other name's page (#2935): 🤫 Only the DM, 👥 Only some characters, 👁️ Everyone at the
    table, 🌍 Common knowledge (#4537). Every press checks the campaign, the DM and the name again,
    and reads where it stands now, so a double press or a stale page writes nothing."""

    def __init__(
        self,
        campaign_id: str,
        entity_id: str,
        alias_id: str,
        pcs: Sequence[tuple[str, str]],
        *,
        chosen: Sequence[str] = (),
        now: str = "",
        holders: Sequence[str] = (),
        told: Sequence[str] = (),
        alias_text: str = "",
        entry_name: str = "",
        undo: Sequence[int] = (),
        notes: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(pcs, chosen=chosen, now=now, undo=undo, notes=notes)
        self.campaign_id, self.entity_id, self.alias_id = campaign_id, entity_id, alias_id
        # Telling one character the name is the entry, and taking it back (#3542): a menu each,
        # on the two rows under the buttons, only when there is someone to offer.
        names = dict(pcs)
        tell_choices = told_name.tell_options(holders, names, alias_text, entry_name)
        if tell_choices:
            self.add_item(
                _Select(self._tell, placeholder=told_name.TELL_PLACEHOLDER, options=tell_choices,
                        row=3)
            )  # fmt: skip
        back_choices = told_name.take_back_options(told, names, alias_text, entry_name)
        if back_choices:
            self.add_item(
                _Select(self._take_back, placeholder=told_name.TAKE_BACK_PLACEHOLDER,
                        options=back_choices, row=4)
            )  # fmt: skip

    async def _tell(self, interaction: discord.Interaction) -> None:
        data: Any = interaction.data or {}
        chosen = str((data.get("values") or [""])[0])
        await told_name.tell(interaction, self.campaign_id, self.entity_id, self.alias_id, chosen)

    async def _take_back(self, interaction: discord.Interaction) -> None:
        data: Any = interaction.data or {}
        chosen = str((data.get("values") or [""])[0])
        await told_name.ask_take_back(
            interaction, self.campaign_id, self.entity_id, self.alias_id, chosen
        )

    async def _back(self, interaction: discord.Interaction) -> None:
        self.stop()
        await show_card(interaction, self.campaign_id, self.entity_id, replace=True)

    async def _undo(self, interaction: discord.Interaction) -> None:
        """↩ Undo of a 🌍 answer (#4537): every change it made, newest first."""
        await _answer_first(interaction, in_place=True)
        found = await _one_name(interaction, self.campaign_id, self.entity_id, self.alias_id)
        memory = _memory(interaction)
        if found is None or memory is None:
            return
        campaign = found[0]
        if not sees_secrets(campaign, interaction.user.id):  # checked on every press
            await _tell(interaction, "Only the campaign's DMs can change secret names.")
            return
        batches, self.undo = self.undo, []  # (a second press on this page undoes nothing more)
        if not batches:
            await _tell(interaction, NOTHING_TO_UNDO)
            return
        every = await undo_batches(memory, campaign.guild_id, campaign.id, batches)
        changed(interaction, campaign)
        self.stop()
        await show_who_page(
            interaction, campaign.id, self.entity_id, self.alias_id,
            note=UNDONE if every else UNDONE_PARTLY,
        )  # fmt: skip

    async def _set(self, interaction: discord.Interaction, who: str) -> None:
        await _answer_first(interaction, in_place=True)
        found = await _one_name(interaction, self.campaign_id, self.entity_id, self.alias_id)
        memory = _memory(interaction)
        if found is None or memory is None:
            return
        campaign, alias, _ = found
        if not sees_secrets(campaign, interaction.user.id):  # checked on every press
            await _tell(interaction, "Only the campaign's DMs can change secret names.")
            return
        live = (await memory.alias_knowers(campaign.guild_id, campaign.id, [alias.id])).get(
            alias.id, []
        )
        now = name_edits.who_knows_now(alias, live)
        was_common = alias.id in await memory.common_knowledge(
            campaign.guild_id, campaign.id, "alias", [alias.id]
        )
        if now == link_edits.EVERYONE and was_common:
            now = link_edits.COMMON
        if who == now and (
            who != link_edits.SOME_CHARACTERS or sorted(self.picked) == sorted(live)
        ):
            await _tell(interaction, ALREADY)
            return
        made: list[int] = []
        try:
            await name_edits.set_who_knows(
                memory,
                campaign.guild_id,
                campaign.id,
                alias,
                who,
                self.picked,
                players_only=True,  # (this menu lists player characters only: NPC knowers stay)
                made=made,
            )
        except MemoryRuleError as exc:
            if str(exc) == name_edits.PICK_ONE:
                await _tell(
                    interaction,
                    "Nothing changed. Choose at least one character in the list, "
                    "then press 👥 Only some characters.",
                )
            else:
                await _tell(interaction, f"Couldn't change that. {exc}")
            return
        if not made:  # (another press got there first: nothing was written)
            await _tell(interaction, ALREADY)
            return
        if who == link_edits.COMMON or was_common:
            # (the page again, with what changed and one ↩ Undo for all of it, #4537)
            if who == link_edits.COMMON:
                note = common_done(alias.secret)
            else:
                mine = [self.names[x] for x in self.picked if x in self.names]
                note = taken_back(who, mine, was_shown=now == link_edits.COMMON)
                if now == link_edits.COMMON:  # (only when the page showed it as common)
                    note = f"{NO_LONGER_COMMON} {note}"
            changed(interaction, campaign)
            self.stop()
            await show_who_page(
                interaction, campaign.id, self.entity_id, self.alias_id, note=note, undo=made
            )
            return
        text = f"**{_md(alias.text)}**"
        if who == link_edits.EVERYONE:
            note = f"👁️ {text} isn't secret any more. Players can see it."
        elif who == link_edits.SOME_CHARACTERS:
            mine = [self.names[x] for x in self.picked if x in self.names]
            verb = "knows" if len(mine) == 1 else "know"
            note = (
                f"👥 {text}: only {called(mine)} {verb} it now (and the DM). Hidden from the "
                "party, and DMbot leaves it out of new transcripts. Not right? Change it again."
            )
        else:
            note = (
                f"🤫 {text} is secret now: only the DM knows it. Hidden from players from now on, "
                "and DMbot leaves it out of new transcripts. Past transcripts don't change."
            )
        changed(interaction, campaign)
        self.stop()
        await show_card(interaction, campaign.id, self.entity_id, replace=True, note=note)


# ---- 🔗 Same as… and 🧭 Connect to…: pick the other name --------------------------------

SAME = "same"
IN_WORDS = "inwords"  # ✍️ Connect in words…: the other name is picked, then the words are written
CONNECT_WORDS_BUTTON = "✍️ Connect in words…"


class PickForm(discord.ui.Modal, title="Find the other name"):
    """Type the other name, for Same as… (`how` is SAME) or Connect to… (`how` is the
    connection, maybe ending in BACK)."""

    typed: discord.ui.TextInput[PickForm] = discord.ui.TextInput(
        label="The other name",
        placeholder="Type part of a name, a nickname, or how it sounds",
        max_length=NAME_LIMIT,
    )

    def __init__(
        self, campaign_id: str, entity_id: str, how: str, title: str, *, secret: bool = False
    ) -> None:
        super().__init__(title=logic.shorten(title, 45), timeout=VIEW_TIMEOUT_S)
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.how = how
        self.secret = secret  # 🤫 Keep it secret was on (the DM's toggle on Connect to…)

    async def on_error(  # type: ignore[override]  # a form's has no item (discord.py)
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        await _failed(interaction, error)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await show_picks(
            interaction, self.campaign_id, self.entity_id, self.how, self.typed.value,
            secret=self.secret,
        )  # fmt: skip


def _asked(name: str, how: str) -> str:
    """The question being answered: "Belleros is the same as…", "Ulfgar is a member of…"."""
    if how == SAME:
        return f"{name} is the same as…"
    if how == IN_WORDS:
        return f"{name} and… (you'll say how in your own words)"
    if how in (place_links.NEXT_TO, place_links.TRAVEL_TO):  # (#4173 slice 6d)
        return place_links.asked(name, how)
    predicate = how.removesuffix(BACK)
    words = CONNECTION_BACK.get(predicate) if how.endswith(BACK) else None
    return f"{name} {words or connection_words(predicate)}…"


async def show_picks(
    interaction: discord.Interaction,
    campaign_id: str,
    entity_id: str,
    how: str,
    typed: str,
    *,
    secret: bool = False,
) -> None:
    await _answer_first(interaction, in_place=True)
    found = await _current(interaction, campaign_id, entity_id)
    if found is None:
        return
    campaign, name = found
    names = await _names(interaction, campaign)
    if names is None:
        return
    matches = [
        m
        for m in find(names, typed, secrets=sees_secrets(campaign, interaction.user.id))
        if m.entity_id != entity_id
    ]
    options = [discord.SelectOption(label=_label(names, m), value=m.entity_id) for m in matches]
    asked = f"**{_md(_asked(name, how))}**" + (" 🤫 Secret." if secret else "")
    if not matches:
        text = (
            f"{asked}\nNo other name like **{_md(typed)}** yet. Search again, or add it "
            "with ➕ Add a name on the names panel and come back."
        )
    else:
        text = f"{asked} Pick one."
    # A name found through a secret name makes the connection secret by itself: saying it out
    # loud on the other name's card would give the secret name away.
    hidden = frozenset(m.entity_id for m in matches if m.secret)
    await _replace(
        interaction,
        text,
        PickOther(campaign_id, entity_id, how, name, options, secret=secret, hidden=hidden),
    )


# The family roles the Connect menu offers after "is family of" (#3102): the DM picks which one, or
# "Just family" for no role. Twenty-three roles and "Just family" make 24 options, under Discord's
# limit of 25.
FAMILY_ROLES = (
    "mother", "father", "parent", "son", "daughter", "child", "sister", "brother", "sibling",
    "wife", "husband", "spouse", "grandparent", "grandmother", "grandfather", "grandson",
    "granddaughter", "grandchild", "aunt", "uncle", "niece", "nephew", "cousin",
)  # fmt: skip
JUST_FAMILY = "just_family"  # a value no role has: the family link with no role


class FamilyRole(_Menu):
    """Which family role the DM means, after "is family of" (#3102). Saves nothing until a role
    (or "Just family") is picked; Cancel saves nothing and goes back to the card."""

    def __init__(
        self,
        campaign_id: str,
        entity_id: str,
        other_id: str,
        how: str,
        names: tuple[str, str],
        *,
        secret: bool,
        forced: bool,
    ) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.other_id = other_id
        self.how = how
        self.secret = secret
        self.forced = forced
        # The card's name first when it is the subject; the other way round swaps them.
        first, second = (names[1], names[0]) if how.endswith(BACK) else names
        options = [
            discord.SelectOption(
                label=role.capitalize(),
                value=role,
                description=logic.shorten(f"{first} is the {role} of {second}", 100),
            )
            for role in FAMILY_ROLES
        ]
        options.append(
            discord.SelectOption(
                label="Just family",
                value=JUST_FAMILY,
                description=logic.shorten(f"{first} and {second} are family. No role.", 100),
            )
        )
        self.role = _Select(self._picked, placeholder="Which family role?", options=options)
        self.add_item(self.role)
        self.add_item(
            _Button(self._cancel, label="Cancel", style=discord.ButtonStyle.secondary, row=1)
        )

    async def _picked(self, interaction: discord.Interaction) -> None:
        # The menu is done once a role is picked: stop it first so a second press does nothing.
        # secret and forced come from the card and are checked again in connect.
        value = self.role.values[0]
        detail = "" if value == JUST_FAMILY else value
        self.stop()
        await connect(
            interaction, self.campaign_id, self.entity_id, self.how, self.other_id,
            secret=self.secret, forced=self.forced, detail=detail,
        )  # fmt: skip

    async def _cancel(self, interaction: discord.Interaction) -> None:
        self.stop()
        await show_card(interaction, self.campaign_id, self.entity_id, replace=True)


async def choose_other(
    interaction: discord.Interaction,
    view: _Menu,
    other_id: str,
    campaign_id: str,
    entity_id: str,
    how: str,
    *,
    secret: bool,
    hidden: frozenset[str] = frozenset(),
) -> None:
    """The other name was picked (from the search results or the name dropdown): Same as…
    asks which name to keep, Connect to… saves the connection. `view` is stopped when it is
    taken over."""
    if how == IN_WORDS:
        # the words go in a form, which must be the answer to this press (#2940): so nothing is
        # answered first, and the DM's right is checked by the form's own opener
        from dmbot.ui import connection_say  # (it builds on this module)

        view.origin = None  # the form's answer replaces this list; cancelling the form keeps it
        await connection_say.open_form(interaction, campaign_id, entity_id, other_id, entity_id)
        return
    await _answer_first(interaction, in_place=True)
    if how == SAME:
        found = await _current(interaction, campaign_id, entity_id)
        other = await _current(interaction, campaign_id, other_id) if found else None
        if found is None or other is None:
            return
        found_names = await _names(interaction, found[0])
        if found_names is None:
            return
        view.stop()
        name, other_name = found[1], other[1]
        await _replace(
            interaction,
            f"Make **{_md(name)}** and **{_md(other_name)}** one? Their other names and "
            "connections go together. Which name should it keep?\n"
            "Is one of them a disguise? Press **No**, then press "
            f"{ALSO_CALLED} on the real one to add it as a secret name.",
            SameConfirm(
                campaign_id,
                entity_id,
                other_id,
                _who(found_names, entity_id),
                _who(found_names, other_id),
            ),
        )
        return
    if how in (place_links.NEXT_TO, place_links.TRAVEL_TO):
        # two places only, then how they sit or the way between them (#4173 slice 6d); the DM's
        # alone, asked again here. The list is stopped only once the place is right, so after
        # "isn't a place" it still works.
        found = await _current(interaction, campaign_id, entity_id)
        other = await _current(interaction, campaign_id, other_id) if found else None
        memory = _memory(interaction)
        if found is None or other is None or memory is None:
            return
        if not sees_secrets(found[0], interaction.user.id):
            await _tell(interaction, place_size.ONLY_DM)
            return
        gid, cid = found[0].guild_id, found[0].id
        onto = await memory.ontology(gid, cid)
        ends = [await memory.entity(gid, cid, e) for e in (entity_id, other_id)]
        if any(e is None or not onto.is_a(e.type, "place") for e in ends):
            await _tell(interaction, place_links.NOT_A_PLACE.format(name=_md(other[1])))
            return
        view.stop()
        await _replace(
            interaction,
            place_links.ask_words(found[1], other[1], how),
            place_links.PlaceWords(
                campaign_id, entity_id, other_id, how, (found[1], other[1]),
                # (found through a secret name: saying it on the other's card would give it away)
                secret=secret or other_id in hidden, forced=other_id in hidden,
            ),
        )  # fmt: skip
        return
    view.stop()
    if how.removesuffix(BACK) == KIN:  # "is family of": ask the role first, save after (#3102)
        found = await _current(interaction, campaign_id, entity_id)
        other = await _current(interaction, campaign_id, other_id) if found else None
        if found is None or other is None:
            return
        await _replace(
            interaction,
            "Which family role is it? Pick one, or **Just family** for no role.",
            FamilyRole(
                campaign_id,
                entity_id,
                other_id,
                how,
                (found[1], other[1]),
                secret=secret or other_id in hidden,
                forced=other_id in hidden,
            ),
        )
        return
    await connect(
        interaction, campaign_id, entity_id, how, other_id,
        secret=secret or other_id in hidden, forced=other_id in hidden,
    )  # fmt: skip


class PickOther(_Menu):
    def __init__(
        self,
        campaign_id: str,
        entity_id: str,
        how: str,
        name: str,
        options: list[discord.SelectOption],
        *,
        secret: bool = False,
        hidden: frozenset[str] = frozenset(),
    ) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.how = how
        self.name = name
        self.secret = secret
        self.hidden = hidden  # entries that were found through a secret name
        if options:
            self.pick = _Select(self._picked, placeholder="Pick the other name…", options=options)
            self.add_item(self.pick)
        self.add_item(
            _Button(self._again, label="🔍 Search again", style=discord.ButtonStyle.secondary)
        )
        self.add_item(_Button(self._back, label="Back", style=discord.ButtonStyle.secondary))

    async def _picked(self, interaction: discord.Interaction) -> None:
        await choose_other(
            interaction, self, self.pick.values[0], self.campaign_id, self.entity_id, self.how,
            secret=self.secret, hidden=self.hidden,
        )  # fmt: skip

    async def _again(self, interaction: discord.Interaction) -> None:
        if await _current(interaction, self.campaign_id, self.entity_id):
            self.origin = None  # the form's answer replaces this message; cancel keeps it
            await interaction.response.send_modal(
                PickForm(
                    self.campaign_id,
                    self.entity_id,
                    self.how,
                    _asked(self.name, self.how),
                    secret=self.secret,
                )
            )

    async def _back(self, interaction: discord.Interaction) -> None:
        self.stop()
        await show_card(interaction, self.campaign_id, self.entity_id, replace=True)


class SameConfirm(_Menu):
    def __init__(
        self, campaign_id: str, entity_id: str, other_id: str, name: str, other_name: str
    ) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.other_id = other_id
        blue = discord.ButtonStyle.primary
        for handler, label in ((self._keep_this, name), (self._keep_other, other_name)):
            self.add_item(
                _Button(handler, label=logic.shorten(f"Keep the name {label}", 80), style=blue)
            )
        self.add_item(
            _Button(self._back, label="No, they're different", style=discord.ButtonStyle.secondary)
        )

    async def _keep_this(self, interaction: discord.Interaction) -> None:
        await self._join(interaction, self.entity_id, self.other_id)

    async def _keep_other(self, interaction: discord.Interaction) -> None:
        await self._join(interaction, self.other_id, self.entity_id)

    async def _join(self, interaction: discord.Interaction, keep_id: str, gone_id: str) -> None:
        kept = await _current(interaction, self.campaign_id, keep_id)
        gone = await _current(interaction, self.campaign_id, gone_id) if kept else None
        memory = _memory(interaction)
        if kept is None or gone is None or memory is None:
            return
        campaign = kept[0]
        # Answer Discord at once (#351): a big merge can take longer than its 3 seconds.
        # Saying so in place also takes the buttons away, so nothing is pressed twice.
        self.stop()
        await _replace(interaction, f"🔗 Joining **{_md(gone[1])}** into **{_md(kept[1])}**…", None)
        try:
            written = await memory.merge(
                campaign.guild_id, campaign.id, keep_id, gone_id, source=DM, dm_said_same=True
            )
        except MemoryRuleError as exc:
            await _replace(interaction, f"Couldn't join them. {exc} Nothing was changed.", None)
            return
        except Exception:
            log.exception("Joining %s into %s failed", gone_id, keep_id)
            await _replace(interaction, NOTHING_CHANGED, None)
            return
        changed(interaction, campaign)
        note = f"🔗 Done: **{_md(gone[1])}** is now another name for **{_md(kept[1])}**."
        if secret := split_words.for_join(written.split):  # (#4043)
            note = f"{note}\n{secret}"
        await show_card(interaction, campaign.id, keep_id, replace=True, note=note)
        if written.batch is not None:
            # Its own message, so Undo outlives the card's menu (and a restart).
            view = discord.ui.View(timeout=None)
            view.add_item(UndoButton(campaign.id, gone_id, written.batch))
            await interaction.followup.send(
                f"Wrong? Press **Undo** within {days(memory.keep_days)} to split "
                f"**{_md(gone[1])}** and **{_md(kept[1])}** again.",
                view=view,
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )

    async def _back(self, interaction: discord.Interaction) -> None:
        self.stop()
        await show_card(interaction, self.campaign_id, self.entity_id, replace=True)


class Connect(_Menu):
    def __init__(
        self,
        campaign_id: str,
        entity_id: str,
        name: str,
        rows: list[Row],
        *,
        secrets: bool = False,
    ) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.entity_id = entity_id
        self.name = name
        self.secret = False
        self.how = _Select(
            self._how_picked,
            placeholder=logic.shorten(f"How is {name} connected?", 150),
            options=[
                discord.SelectOption(label=label, value=v, description=d)
                for v, label, d in connect_choices(name)
            ],
        )
        self.add_item(self.how)
        if rows:  # one menu for what is already there, in the card's order and words (#2323)
            from dmbot.ui.connection_edit import EDIT_BUTTON, choices  # (it builds on this module)

            self.edit = _Select(
                self._edit_picked,
                placeholder=EDIT_BUTTON,
                options=choices(rows),
                row=1,
            )
            self.add_item(self.edit)
        self.add_item(_Button(self._back, label="Back", style=discord.ButtonStyle.secondary, row=3))
        if secrets:  # only the campaign's DMs deal in secrets, as with secret names
            # After Back, so a thumb on the left edge doesn't flip a privacy setting.
            self.toggle = _Button(
                self._toggle_secret, label=SECRET_OFF, style=discord.ButtonStyle.secondary, row=3
            )
            self.add_item(self.toggle)

    async def _toggle_secret(self, interaction: discord.Interaction) -> None:
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return
        if not sees_secrets(campaign, interaction.user.id):  # checked on every press
            await _tell(interaction, SECRET_DENIED_PRESS)
            return
        self.secret = not self.secret
        self.toggle.label = SECRET_ON if self.secret else SECRET_OFF
        self.toggle.style = (
            discord.ButtonStyle.success if self.secret else discord.ButtonStyle.secondary
        )
        await interaction.response.edit_message(view=self)

    async def _how_picked(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.name_dropdown import show_dropdown  # (it builds on this module)

        await show_dropdown(
            interaction, self.campaign_id, self.entity_id, self.how.values[0],
            secret=self.secret, replacing=self,
        )  # fmt: skip

    async def _edit_picked(self, interaction: discord.Interaction) -> None:
        from dmbot.ui import connection_edit  # (it builds on this module)

        if connection_edit.want_website(self.edit.values):  # more than the menu can hold
            await connection_edit.website(interaction, self.campaign_id)
            return
        self.stop()
        await connection_edit.show_one(
            interaction, self.campaign_id, self.entity_id, self.edit.values[0]
        )

    async def _back(self, interaction: discord.Interaction) -> None:
        self.stop()
        await show_card(interaction, self.campaign_id, self.entity_id, replace=True)


async def connect(
    interaction: discord.Interaction,
    campaign_id: str,
    entity_id: str,
    how: str,
    other_id: str,
    *,
    secret: bool = False,
    forced: bool = False,
    detail: str = "",
) -> None:
    """Save the connection the DM picked (confirmed: the DM said it), then the card. `secret`:
    hidden from players (🤫); `forced`: it is secret because one end was found through a secret
    name. Only a campaign's DM can keep one secret, checked again here."""
    await _answer_first(interaction, in_place=True)
    found = await _current(interaction, campaign_id, entity_id)
    other = await _current(interaction, campaign_id, other_id) if found else None
    memory = _memory(interaction)
    if found is None or other is None or memory is None:
        return
    campaign = found[0]
    predicate = how.removesuffix(BACK)
    if predicate not in CONNECTION_WORDS:
        await _tell(interaction, "Pick how they're connected again.")
        return
    if predicate in (place_links.NEXT_TO, place_links.TRAVEL_TO) and not sees_secrets(
        campaign, interaction.user.id
    ):  # (the DM's own place links, #4173 slice 6d: asked again as it is saved)
        await _tell(interaction, place_size.ONLY_DM)
        return
    denied = secret and not sees_secrets(campaign, interaction.user.id)
    if denied and forced:
        # Found through a secret name, and no longer a DM: saving it in the open would point at
        # the secret name, so nothing is saved.
        await _tell(interaction, SECRET_DENIED_PRESS)
        return
    if denied:
        secret = False
    subject, obj = (other, found) if how.endswith(BACK) else (found, other)
    subject_id, object_id = (other_id, entity_id) if how.endswith(BACK) else (entity_id, other_id)
    # A family role (#3102) is stored with its words' direction, the way the edit menu stores it.
    # Two places' word or way (#4173 slice 6d, `place_links`) keeps its own words, as stored.
    if predicate == KIN:
        detail = kin.role_of(detail) or ""
    elif predicate == place_links.NEXT_TO:
        detail = next_words.word_of(detail)
    elif predicate == place_links.TRAVEL_TO:
        detail = route_words.means_of(detail)
    else:
        detail = ""
    if predicate == place_links.NEXT_TO and await _next_to_changed(
        interaction, memory, campaign, entity_id, (subject_id, subject[1]), (object_id, obj[1]),
        detail, secret=secret,
    ):  # fmt: skip
        return
    try:
        written = await memory.add_relation(
            campaign.guild_id,
            campaign.id,
            subject_id,
            predicate,
            object_id,
            source=DM,
            confidence=1.0,
            status=CONFIRMED,
            secret=secret,
            detail=detail,
            directional=kin.directional(detail),
            by_hand=True,  # the DM's own, so the newest thing the table knows (#3363)
        )
    except MemoryRuleError as exc:
        await _tell(interaction, f"Couldn't connect them. {exc}")
        return
    changed(interaction, campaign)
    relation, flags = written.value
    words = (
        link_words(predicate, detail, kin.directional(detail))
        if predicate in (KIN, place_links.NEXT_TO, place_links.TRAVEL_TO)
        else (connection_words(predicate))
    )
    said = f"**{_md(subject[1])}** {words} **{_md(obj[1])}**"
    if relation.secret:  # what is stored: a connection already secret is never made public
        note = f"🧭 Saved: {said} 🤫 Secret: players can't see it."
        if forced:
            note += f" {SECRET_FORCED}"
        elif not secret:
            # A disguise is secret by nature, however it is asked for (#3091): the store makes it
            # so, which is not "already secret". (Rewording a revealed one makes it secret again.)
            note += f" {DISGUISE_SECRET if predicate == DISGUISED_AS else SECRET_ALREADY}"
    else:
        note = f"🧭 Saved: {said}."
        if denied:
            note += f" {SECRET_DENIED_SAVE}"
    if flags:
        why = FLAG_WHY.get(flags[0].kind) or (
            f'It\'s an odd pair for "{connection_words(predicate)}"'
        )
        note += f" {why}, so DMbot will ask you about it after the session."
    await show_card(interaction, campaign.id, entity_id, replace=True, note=note)


async def _next_to_changed(
    interaction: discord.Interaction,
    memory: MemoryStore,
    campaign: Campaign,
    entity_id: str,
    first: tuple[str, str],
    second: tuple[str, str],
    detail: str,
    *,
    secret: bool = False,
) -> bool:
    """Two places already next to each other with other words, or one-way words the other way
    round (#4284): the DM's new pick changes the words in one change, so one Undo puts the old words
    back, rather than adding a second "next to" beside it. `first` is the DM's own subject (the
    card's place), so the new words read from it. A link the story ended is history and is left;
    a proposal is the DM's to answer, so it is left too (the pick is saved beside it, as before).
    Only the oldest open link between the pair is changed, the usual one: two is a rare leftover.
    The link keeps who may see it. True when it handled the press (changed, or refused)."""
    pair = {first[0], second[0]}
    current = [
        r
        for r in await memory.relations(
            campaign.guild_id, campaign.id, entity_id=first[0], confirmed_only=True,
            include_secret=True,
        )
        if r.predicate == place_links.NEXT_TO
        and {r.subject_id, r.object_id} == pair
        and r.to_session_at is None
    ]  # fmt: skip
    if not current or any(
        r.detail.casefold() == detail.casefold()
        and (not next_words.one_way(detail) or r.subject_id == first[0])
        for r in current
    ):
        return False  # (nothing beside them yet, or these words already: the usual save)
    old = current[0]
    try:
        written = await memory.change_relation_words(
            campaign.guild_id, campaign.id, old.id, place_links.NEXT_TO, detail, source=DM,
            swap=old.subject_id != first[0],
        )  # fmt: skip
    except MemoryRuleError as exc:
        await _tell(interaction, f"Couldn't change it. {exc}")
        return True
    changed(interaction, campaign)
    said = f"**{_md(first[1])}** {link_words(place_links.NEXT_TO, detail)} **{_md(second[1])}**"
    if written.value.secret:
        note = f"🧭 Changed: {said} 🤫 Secret: players can't see it."
    else:
        note = f"🧭 Changed: {said}."
        if secret:  # (it keeps who may see it: the change never hides a shown link by the way)
            note += " Players can still see it."
    await show_card(interaction, campaign.id, entity_id, replace=True, note=note)
    return True


# ---- finding a name --------------------------------------------------------------------


class FindForm(discord.ui.Modal, title="Find a name"):
    typed: discord.ui.TextInput[FindForm] = discord.ui.TextInput(
        label="Name",
        placeholder="Type part of a name, a nickname, or how it sounds",
        max_length=NAME_LIMIT,
    )

    def __init__(self, campaign_id: str) -> None:
        super().__init__(timeout=VIEW_TIMEOUT_S)
        self.campaign_id = campaign_id

    async def on_error(  # type: ignore[override]  # a form's has no item (discord.py)
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        await _failed(interaction, error)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await show_matches(interaction, self.campaign_id, self.typed.value)


def _label(names: CampaignLookup, m: Match) -> str:
    entity = names.entities[m.entity_id]
    matched = "" if name_key(m.matched) == name_key(entity.name) else f' (matched "{m.matched}")'
    secret = " 🤫" if m.secret else ""
    return logic.shorten(f"{entity.name} · {_kind(entity.kind_key)}{matched}{secret}", 100)


async def show_matches(interaction: discord.Interaction, campaign_id: str, typed: str) -> None:
    await _answer_first(interaction)  # names may load slowly (#537)
    campaign = await _campaign_for(interaction, campaign_id)
    if campaign is None:
        return
    names = await _names(interaction, campaign)
    if names is None:
        return
    matches = find(names, typed, secrets=sees_secrets(campaign, interaction.user.id))
    if len(matches) == 1:
        await show_card(interaction, campaign.id, matches[0].entity_id)
        return
    options = all_names.with_choice(
        [discord.SelectOption(label=_label(names, m), value=m.entity_id) for m in matches],
        left_out=len(matches) >= MAX_RESULTS,  # only the closest ones are listed
    )
    view = Matches(campaign.id, typed, options)
    if not matches:
        text = f"No name like **{_md(typed)}**."
    elif len(matches) >= MAX_RESULTS:
        text = (
            f"**Names like {_md(typed)}:** the closest {all_names.NAMES_MAX}. "
            "Type more of the name to narrow it."
        )
    else:
        text = f"**Names like {_md(typed)}:** pick one."
    await _send(interaction, text, view)


class Matches(_Menu):
    def __init__(self, campaign_id: str, typed: str, options: list[discord.SelectOption]) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.typed = typed
        if options:
            self.pick = _Select(
                self._picked, placeholder="✏️ Fix, change or remove a name…", options=options
            )
            self.add_item(self.pick)
        primary, secondary = discord.ButtonStyle.primary, discord.ButtonStyle.secondary
        self.add_item(
            _Button(self._again, label="🔍 Search again", style=primary if options else secondary)
        )
        self.add_item(
            _Button(
                self._add,
                label="➕ Add it as a new name",
                style=secondary if options else primary,
            )
        )

    async def _picked(self, interaction: discord.Interaction) -> None:
        if all_names.chosen(self.pick.values):
            await all_names.reply(interaction, self.campaign_id)  # the menu stays for more
            return
        self.stop()
        await show_card(interaction, self.campaign_id, self.pick.values[0], replace=True)

    async def _again(self, interaction: discord.Interaction) -> None:
        if await _campaign_for(interaction, self.campaign_id):
            await interaction.response.send_modal(FindForm(self.campaign_id))

    async def _add(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.names import AddNameForm

        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign:
            form = AddNameForm(
                self.campaign_id, secrets=sees_secrets(campaign, interaction.user.id)
            )
            form.name.default = self.typed[:NAME_LIMIT]
            await interaction.response.send_modal(form)


# ---- the type-ahead for /dmbot names find: ---------------------------------------------


async def typeahead_campaign(interaction: discord.Interaction) -> Campaign | None:
    """The campaign the type-ahead searches, or None (it suggests nothing): the one
    being played, else the person's only campaign. Same check as the panel."""
    guild = interaction.guild
    if guild is None:
        return None
    bot = _bot(interaction)
    mine = logic.runnable(
        await bot.campaigns.list_campaigns(guild.id), interaction.user.id, _is_manager(interaction)
    )
    playing = bot.active_campaign_id(guild.id)
    for campaign in mine:
        if campaign.id == playing:
            return campaign
    return mine[0] if len(mine) == 1 else None


# How long type-ahead waits for a campaign's names copy that isn't ready: Discord drops an
# answer after 3 seconds, and the campaign look-up comes first (#581).
TYPEAHEAD_WAIT_S = 1.5


async def find_typeahead(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    """Discord asks this as someone types; it runs for anyone who can see the command,
    so it suggests nothing to anyone who isn't the campaign's DM or a server manager."""
    try:
        campaign = await typeahead_campaign(interaction)
        cache = _bot(interaction).lookup
        if campaign is None or cache is None:
            return []
        names = await cache.get_within(campaign.guild_id, campaign.id, TYPEAHEAD_WAIT_S)
    except Exception:
        log.exception("Name type-ahead failed")
        return []
    if names is None:  # still loading: nothing this time, ready for the next keystroke
        return []
    secrets = sees_secrets(campaign, interaction.user.id)
    # Anyone else here is a server manager who isn't a DM (`typeahead_campaign`): one read of what
    # they hold per keystroke, within the time Discord leaves; a slow one suggests nothing this
    # time, as a cold copy does (#4802)
    try:  # (a DM reads everything: nothing to wait for)
        seen = (
            None
            if secrets
            else await asyncio.wait_for(seen_for(interaction, campaign, secrets), TYPEAHEAD_WAIT_S)
        )
    except Exception:
        log.exception("Name type-ahead couldn't read what this person holds")
        return []
    names = names.for_viewer(secrets, seen)
    if current.strip():
        matches = find(names, current, secrets=secrets)
    else:
        matches = [
            Match(e, names.entities[e].name, False, 0) for e in said_lately(names, MAX_RESULTS)
        ]
    return [
        app_commands.Choice(name=_label(names, m), value=m.entity_id) for m in matches[:MAX_RESULTS]
    ]


async def open_found(interaction: discord.Interaction, campaign_id: str, value: str) -> None:
    """What `/dmbot names find:` does with what was picked (an ID) or typed (search)."""
    if is_id(value):
        await show_card(interaction, campaign_id, value)
    else:
        await show_matches(interaction, campaign_id, value)
