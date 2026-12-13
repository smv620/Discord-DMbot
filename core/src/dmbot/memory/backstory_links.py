"""The connections a backstory reading found, waiting for the DM (#2380; docs/PLAN.md, "Names at
scale"). Per campaign, with the backstory's name suggestions as their lifetime: a connection waits
here until the DM keeps it, refuses it, or leaves the rest out; it goes when the campaign does, and
when either of its names is refused. It holds two entries' IDs, the relationship's key, one short
quote of the DM's own text and whether the text wrote it with a secret spelling. The text itself is
never kept. Nothing here is a fact: a kept connection is written by `MemoryStore.add_relation`
as the DM's word.

Every read cleans the queue, so a stale connection is never offered: one to a refused or missing
name is dropped, one to a merged name follows the merge, and one the campaign already has is
dropped.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from psycopg.types.json import Jsonb

from dmbot.db import Database
from dmbot.memory import reputation_words, route_words
from dmbot.memory.models import BACKGROUND_SOURCE, UPLOAD_UNKNOWN, WHEN_WORDS_MAX, is_id
from dmbot.memory.models import END_REASONS as HAND_OVERS
from dmbot.memory.pronouns import is_pronoun
from dmbot.memory.store import TRAVELS_WITH, companion_order

MAX_WAITING = 300  # per campaign: a hostile text cannot grow the table
MAX_WHICH = 50  # "Which Mara?" questions waiting per campaign
MAX_CANDIDATES = 10
# What `pick_which` says: the answer was taken, the question is gone (or the pick was not one of
# its candidates), or too many connections wait already, so the question stays.
DONE, GONE, FULL = "done", "gone", "full"
QUOTE_MAX = 400
INFERRED_MAX = (
    80  # why DMbot inferred a connection (#2959 item 5): a short reason, the column's limit
)
DECIDED_MAX = 60  # how a pronoun was settled (#2790), in fixed words (the column's limit)
DECIDED_BY_DM = "who-is-it: picked by the DM"  # the DM chose one of the names offered
DECIDED_ELSE = "who-is-it: kept as someone else"  # the DM chose "someone else"
UPLOAD_MAX = 120  # the upload's name and date (the column's limit)
ID_MAX = 40  # an entry id (the column's limit)
MERGE_HOPS = 6  # a merge chain is followed this far; a longer one is dropped


def _kind_key(predicate: str, detail: str) -> str:
    """A connection's kind as the queue tells two apart (#4173 slice 6d): a route with a means is
    its own ("route_to:road"), so a known road never hides a waiting river; a plain route is any
    route between the pair (`checks.duplicate_of` says the same)."""
    means = _means(predicate, detail)
    return f"{predicate}:{means}" if means else predicate


def _already_known(
    known: dict[tuple[str, str, str], str], a: str, predicate: str, b: str, detail: str
) -> bool:
    """Whether the campaign holds this connection already. A "knows" is known only when it says the
    same about the feeling (#3175): hostile held and friendly waiting is a change, not a repeat."""
    held = known.get((a, _kind_key(predicate, detail), b))
    if held is None:
        return False
    if predicate == "knows":
        return reputation_words.sign_of(held) == reputation_words.sign_of(detail)
    return True


@dataclass(frozen=True, slots=True)
class NewLink:
    subject_id: str
    predicate: str
    object_id: str
    quote: str
    secret: bool = False
    detail: str = ""  # the catch-all's own words ("pays"), else "" (#2454)
    truth: bool = False  # the DM said this upload is 100% truth (#2447): pinned when kept
    upload: str = ""  # the upload's name and date, as the DM saw them (#2650)
    decided: str = ""  # how a pronoun was settled (#2790): "who-is-it: accepted 95%", else ""
    # The player character whose backstory it is (#2935): kept, it starts as known by them only.
    known_by: str = ""
    # Every player character knows it once kept (#2959): the upload's choice, or the AI's call.
    world: int = 0  # lore_knowledge.NOT_KNOWN/SURE/GUESS
    # DMbot inferred it, with why (#2959 item 5): "" for a connection the text states. Never kept
    # without the DM's press (the sure step and Keep all leave it out).
    inferred: str = ""
    # The reader is sure of it (#4636 part 3): only ever on a worked-out `in` from a list naming
    # the place as one of a region's; the sure step may keep such a one (`auto_accept`).
    inferred_sure: bool = False
    # DMbot's guess of which NPCs and groups know it (#2959 slice 3): entry id to certainty, below
    # 1.0, written as knowers only once it is kept. Empty when DMBOT_STORY_NPC_GUESS is off.
    npc_guesses: Mapping[str, float] = field(default_factory=dict)
    # A hand-over (#4115): who had the item before (an entry id) and how it moved, or "" for none.
    hand_over_from: str = ""
    hand_over: str = ""
    # A place's parent DMbot assumed from where the story was (#4173 slice 3): never a question,
    # kept by itself once both places are kept (`backstory_keep.keep_assumed`).
    assumed: bool = False
    # When a visit happened, in the text's own words, checked against the quote (#5398), else ""
    when_said: str = ""
    # The upload's kind (#5519, `models.UPLOAD_KINDS`): decided when it was read (own writing only
    # for a DM's upload) and copied to the kept connection's source, never assumed at the keep
    upload_kind: str = UPLOAD_UNKNOWN


@dataclass(frozen=True, slots=True)
class NewWhich:
    """A connection whose one end fits several names (#2650): `other_id` is the end that is a
    name (the connection's subject when `other_is_subject`), `word` the other end as written."""

    other_id: str
    other_is_subject: bool
    predicate: str
    word: str
    candidates: tuple[str, ...]  # entry ids, at least two
    quote: str
    secret: bool = False
    detail: str = ""
    truth: bool = False
    upload: str = ""
    decided: str = ""
    known_by: str = ""  # as on `NewLink`
    world: int = 0  # as on `NewLink`
    when_said: str = ""  # as on `NewLink`: a visit's time words, kept through the pick (#5402)
    upload_kind: str = UPLOAD_UNKNOWN  # as on `NewLink` (#5519), kept through the pick


@dataclass(frozen=True, slots=True)
class WhichWaiting:
    id: str
    other_id: str
    other: str  # the name, as it is now
    other_is_subject: bool
    predicate: str
    word: str
    candidates: tuple[tuple[str, str], ...]  # (entry id, name), still live
    quote: str
    detail: str
    upload: str
    decided: str = ""


@dataclass(frozen=True, slots=True)
class Taken:
    """What `take_ready_notices` marked told: a count for each upload, and the rows' ids (to
    un-mark them if the notice could not be posted)."""

    counts: dict[str, int]
    ids: list[str]


@dataclass(frozen=True, slots=True)
class Waiting:
    subject_id: str
    predicate: str
    object_id: str
    quote: str
    secret: bool
    subject: str  # the names as they are now
    object: str
    ready: bool  # both are confirmed names: the DM may keep it now
    detail: str = ""  # the catch-all's own words ("pays"), else "" (#2454)
    truth: bool = False  # pin it as 100% truth when kept (#2447)
    id: str = ""  # the waiting row's own id, for the website's queue (#2635)
    upload: str = ""  # the upload it came from ("" for one queued before #2650)
    told: bool = False  # the DM screen has said it is ready (#2650)
    decided: str = ""  # how a pronoun was settled (#2790), else ""
    known_by: str = ""  # the character who knows it once kept (#2935), else ""
    world: int = 0  # how the players know it once kept: lore_knowledge.NOT_KNOWN/SURE/GUESS (#2959)
    inferred: str = ""  # why DMbot inferred it (#2959 item 5), else "": only ever kept by a press
    # DMbot's guess of which NPCs and groups know it, entry id to certainty (#2959 slice 3)
    npc_guesses: Mapping[str, float] = field(default_factory=dict)
    # A hand-over (#4115): who had the item before (entry id, then their name as it is now) and
    # how it moved (`background.HAND_OVERS`). "" for none. Keeping it ends what they held.
    hand_over_from: str = ""
    hand_over_name: str = ""
    hand_over: str = ""
    assumed: bool = False  # DMbot assumed it (#4173 slice 3): never one of the DM's questions
    inferred_sure: bool = False  # as on `NewLink` (#4636 part 3)
    # `secret` only because an end is a clue only some people know: the DM's own "only some know
    # this" carried to the card (its 👥 Some know, hand-over and secret-name rules), never into the
    # kept row, whose view is the gate's (Supervisor's ruling (a) on #4823)
    clue_end: bool = False
    when_said: str = ""  # a visit's time words from the text (#5398), else ""
    upload_kind: str = UPLOAD_UNKNOWN  # as on `NewLink` (#5519): what the kept source records

    @property
    def own_secret(self) -> bool:
        """The connection's own secret, as the upload or the DM made it: what a kept row stores."""
        return self.secret and not self.clue_end


def _hand_over(link: NewLink) -> tuple[str, str]:
    """A queued link's hand-over as stored: both or neither (the table's CHECK), and only on an
    `owns` or `carries` from an entry id."""
    if (
        link.hand_over in HAND_OVERS
        and is_id(link.hand_over_from)
        and link.predicate in ("owns", "carries")
        and link.hand_over_from not in (link.subject_id, link.object_id)
    ):
        return link.hand_over_from, link.hand_over
    return "", ""


MAX_GUESSES = 3  # NPCs and groups guessed to know one connection (#2959 slice 3)


def _guesses(raw: object) -> dict[str, float]:
    """A connection's NPC guesses as stored (entry id to certainty, below 1.0), whatever came in:
    a few ids of 32 hex characters and a number each; anything else is left out."""
    if not isinstance(raw, Mapping):
        return {}
    out: dict[str, float] = {}
    for key, value in raw.items():
        if (
            isinstance(key, str)
            and len(key) == 32
            and isinstance(value, int | float)
            and not isinstance(value, bool)
            and 0.0 < value < 1.0
        ):
            out[key] = round(float(value), 2)
        if len(out) >= MAX_GUESSES:
            break
    return out


def _means(predicate: str, detail: str) -> str:
    """The key part a waiting connection adds for its kind (migration 0468, #4173 slice 6d): a
    route's means (its detail), so a road and a river between one pair are two; '' for every other
    kind, which keys as before. The database computes the same for the row it stores."""
    return detail if predicate == route_words.ROUTE_TO else ""


class BackstoryLinks:
    def __init__(self, db: Database, clock: Callable[[], float] = time.time) -> None:
        self._db = db
        self._clock = clock

    @staticmethod
    async def _lock(conn: Any, campaign_id: str) -> None:
        """One writer at a time for a campaign's queue (two presses, a press and a new reading)."""
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (campaign_id,))

    async def add(self, guild_id: int, campaign_id: str, links: Sequence[NewLink]) -> int:
        """Queue connections (a pair already waiting is kept as it is). Returns how many are new.
        At most MAX_WAITING wait for one campaign."""
        added = 0
        now = int(self._clock())
        async with self._db.guild(guild_id) as conn:
            await self._lock(conn, campaign_id)
            cur = await conn.execute(
                "SELECT count(*) AS n FROM backstory_links"
                # (DMbot's assumed places never crowd out a question: #4173 slice 3)
                " WHERE guild_id = %s AND campaign_id = %s AND NOT assumed",
                (guild_id, campaign_id),
            )
            row = await cur.fetchone()
            room = max(0, MAX_WAITING - int(row["n"] if row else 0))
            for link in links:
                if added >= room or link.subject_id == link.object_id:
                    continue
                cur = await conn.execute(
                    "INSERT INTO backstory_links (guild_id, campaign_id, subject_id, predicate,"
                    " object_id, quote, secret, detail, truth, created_at, upload, decided,"
                    " known_by, world, inferred_reason, npc_guesses, hand_over_from, hand_over,"
                    " assumed, inferred_sure, when_said, upload_kind)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
                    " %s, %s, %s, %s, %s)"
                    " ON CONFLICT DO NOTHING",  # (a pair already waiting keeps its first check)
                    (guild_id, campaign_id, link.subject_id, link.predicate, link.object_id,
                     link.quote[:QUOTE_MAX], link.secret, link.detail, link.truth, now,
                     link.upload[:UPLOAD_MAX], link.decided[:DECIDED_MAX], link.known_by[:ID_MAX],
                     int(link.world), link.inferred[:INFERRED_MAX],
                     Jsonb(_guesses(link.npc_guesses)), *_hand_over(link), link.assumed,
                     bool(link.inferred and link.inferred_sure), link.when_said[:WHEN_WORDS_MAX],
                     link.upload_kind),
                )  # fmt: skip
                added += cur.rowcount
                if cur.rowcount == 0 and link.truth and not link.inferred:
                    # already waiting: the new word is 100% truth (never for DMbot's inference)
                    await conn.execute(
                        "UPDATE backstory_links SET truth = true WHERE guild_id = %s"
                        " AND campaign_id = %s AND subject_id = %s AND predicate = %s"
                        " AND object_id = %s AND means = %s AND inferred_reason = ''",
                        (
                            guild_id,
                            campaign_id,
                            link.subject_id,
                            link.predicate,
                            link.object_id,
                            _means(link.predicate, link.detail),
                        ),
                    )
                if cur.rowcount == 0 and _hand_over(link)[1]:
                    # already waiting without one: the text says who had it before (#4115)
                    await conn.execute(
                        "UPDATE backstory_links SET hand_over_from = %s, hand_over = %s"
                        " WHERE guild_id = %s AND campaign_id = %s AND subject_id = %s"
                        " AND predicate = %s AND object_id = %s AND means = %s AND hand_over = ''",
                        (*_hand_over(link), guild_id, campaign_id, link.subject_id,
                         link.predicate, link.object_id, _means(link.predicate, link.detail)),
                    )  # fmt: skip
                if cur.rowcount == 0 and not link.assumed:
                    # already waiting as DMbot's assumption: a text that states it makes it a
                    # question, with this text's own quote, secrecy and who knows it
                    await conn.execute(
                        "UPDATE backstory_links SET assumed = false, quote = %s, secret = %s,"
                        " detail = %s, truth = %s, upload = %s, decided = %s, known_by = %s,"
                        " world = %s, created_at = %s, upload_kind = %s"
                        " WHERE guild_id = %s AND campaign_id = %s"
                        " AND subject_id = %s AND predicate = %s AND object_id = %s AND means = %s"
                        " AND assumed",
                        (link.quote[:QUOTE_MAX], link.secret, link.detail, link.truth,
                         link.upload[:UPLOAD_MAX], link.decided[:DECIDED_MAX],
                         link.known_by[:ID_MAX], int(link.world), now, link.upload_kind,
                         guild_id, campaign_id, link.subject_id, link.predicate, link.object_id,
                         _means(link.predicate, link.detail)),
                    )  # fmt: skip
                if cur.rowcount == 0 and not link.inferred:
                    # already waiting as DMbot's inference: a text that states it makes it stated
                    await conn.execute(
                        "UPDATE backstory_links SET inferred_reason = '', inferred_sure = false"
                        " WHERE guild_id = %s"
                        " AND campaign_id = %s AND subject_id = %s AND predicate = %s"
                        " AND object_id = %s AND means = %s AND inferred_reason <> ''",
                        (
                            guild_id,
                            campaign_id,
                            link.subject_id,
                            link.predicate,
                            link.object_id,
                            _means(link.predicate, link.detail),
                        ),
                    )
        return added

    async def count(self, guild_id: int, campaign_id: str) -> int:
        """How many connections wait for this campaign, with the "Which Mara?" questions, without
        cleaning the queue (the 📇 Names card shows it; the clean-up happens when they are
        asked)."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT (SELECT count(*) FROM backstory_links WHERE guild_id = %s"
                " AND campaign_id = %s AND NOT assumed)"
                " + (SELECT count(*) FROM backstory_which WHERE guild_id = %s"
                " AND campaign_id = %s) AS n",
                (guild_id, campaign_id, guild_id, campaign_id),
            )
            row = await cur.fetchone()
        return int(row["n"]) if row else 0

    async def count_which(self, guild_id: int, campaign_id: str) -> int:
        """How many "Which one?" questions wait (read-only)."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT count(*) AS n FROM backstory_which"
                " WHERE guild_id = %s AND campaign_id = %s",
                (guild_id, campaign_id),
            )
            row = await cur.fetchone()
        return int(row["n"]) if row else 0

    async def add_which(self, guild_id: int, campaign_id: str, rows: Sequence[NewWhich]) -> int:
        """Queue "Which one?" questions (one already waiting for the same end and word is kept as
        it is). Returns how many are new; at most MAX_WHICH wait for a campaign."""
        added = 0
        now = int(self._clock())
        async with self._db.guild(guild_id) as conn:
            await self._lock(conn, campaign_id)
            cur = await conn.execute(
                "SELECT count(*) AS n FROM backstory_which"
                " WHERE guild_id = %s AND campaign_id = %s",
                (guild_id, campaign_id),
            )
            row = await cur.fetchone()
            room = max(0, MAX_WHICH - int(row["n"] if row else 0))
            for w in rows:
                if added >= room or len(set(w.candidates)) < (1 if is_pronoun(w.word) else 2):
                    continue
                candidates = list(dict.fromkeys(w.candidates))[:MAX_CANDIDATES]
                if len(candidates) < 2:
                    # A pronoun's question with one name ("Mara, or someone else", #2790): the table
                    # wants two, so the question's own named end fills the second place. It is never
                    # offered (a candidate that is the other end is skipped when the question is
                    # read), so the DM sees one name and "Someone else".
                    candidates.append(w.other_id)
                cur = await conn.execute(
                    "INSERT INTO backstory_which (guild_id, campaign_id, other_id,"
                    " other_is_subject, predicate, word, candidates, quote, secret, detail, truth,"
                    " upload, created_at, decided, known_by, world, when_said, upload_kind)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
                    " %s)"
                    " ON CONFLICT DO NOTHING",
                    (guild_id, campaign_id, w.other_id, w.other_is_subject, w.predicate,
                     w.word[:80], candidates,
                     w.quote[:QUOTE_MAX], w.secret, w.detail, w.truth, w.upload[:UPLOAD_MAX], now,
                     w.decided[:DECIDED_MAX], w.known_by[:ID_MAX], int(w.world),
                     w.when_said[:WHEN_WORDS_MAX], w.upload_kind),
                )  # fmt: skip
                added += cur.rowcount
        return added

    # (A question's candidates are cleaned lazily: a refused or merged name is dropped or followed
    # when the question is next read, not when the name changes.)
    async def which_waiting(self, guild_id: int, campaign_id: str) -> list[WhichWaiting]:
        """The questions still worth asking, oldest first. A candidate that was refused or merged
        away is dropped (or follows the merge); a question left with fewer than two candidates,
        or about a name that is gone or refused, is not asked and is deleted. A question about a
        pronoun ("she", #2790) is the exception for its candidates: it is kept with one name or
        none, because "Someone else" keeps its connection; only its own end going away deletes it.
        (Its stored second candidate, the question's own end, is never in the list returned.)"""
        async with self._db.guild(guild_id) as conn:
            await self._lock(conn, campaign_id)
            cur = await conn.execute(
                "SELECT id, other_id, other_is_subject, predicate, word, candidates, quote, detail,"
                " upload, decided FROM backstory_which WHERE guild_id = %s AND campaign_id = %s"
                " ORDER BY created_at, id",
                (guild_id, campaign_id),
            )
            rows = list(await cur.fetchall())
            if not rows:
                return []
            wanted = {r["other_id"] for r in rows} | {c for r in rows for c in r["candidates"]}
            entities = await self._entities(conn, guild_id, campaign_id, wanted)
            out: list[WhichWaiting] = []
            drop: list[str] = []
            for r in rows:
                other = self._end(entities, r["other_id"])
                live: dict[str, str] = {}
                for candidate in r["candidates"]:
                    end = self._end(entities, candidate)
                    if end is not None and entities[end]["status"] != "rejected" and end != other:
                        live[end] = str(entities[end]["name"])
                # A pronoun's question is never dropped for want of names: "Someone else" keeps its
                # connection (#2790), so it waits even when every name it offered is gone.
                needs = 0 if is_pronoun(str(r["word"])) else 2
                if other is None or entities[other]["status"] == "rejected" or len(live) < needs:
                    drop.append(str(r["id"]))
                    continue
                out.append(
                    WhichWaiting(
                        str(r["id"]), other, str(entities[other]["name"]),
                        bool(r["other_is_subject"]), str(r["predicate"]), str(r["word"]),
                        tuple(live.items()), str(r["quote"]), str(r["detail"]), str(r["upload"]),
                        str(r["decided"]),
                    )
                )  # fmt: skip
            if drop:
                await conn.execute(
                    "DELETE FROM backstory_which WHERE guild_id = %s AND campaign_id = %s"
                    " AND id = ANY(%s)",
                    (guild_id, campaign_id, drop),
                )
        return out

    async def pick_which(
        self,
        guild_id: int,
        campaign_id: str,
        which_id: str,
        entity_id: str | None,
        *,
        outside: bool = False,
    ) -> str:
        """The DM's answer: one of the candidates (the connection joins the waiting ones, ready
        as soon as both its names are answered) or None for "Neither" (it is dropped). `GONE` when
        the question is gone or the pick is not one of its candidates, `FULL` when the queue is.
        `outside`: the entry is not one of the candidates (an unnamed person made for "none of
        these", #2790): the connection still joins the waiting ones. Under the campaign lock, so
        two presses answer once."""
        async with self._db.guild(guild_id) as conn:
            await self._lock(conn, campaign_id)
            cur = await conn.execute(
                "SELECT other_id, other_is_subject, predicate, candidates, quote, secret, detail,"
                " truth, upload, created_at, decided, known_by, world, when_said, upload_kind"
                " FROM backstory_which"
                " WHERE guild_id = %s AND campaign_id = %s AND id = %s",
                (guild_id, campaign_id, which_id),
            )
            row = await cur.fetchone()
            if row is None:
                return GONE
            if entity_id is not None:
                entities = await self._entities(
                    conn, guild_id, campaign_id, {entity_id, row["other_id"], *row["candidates"]}
                )
                ends = {self._end(entities, c) for c in row["candidates"]}
                end = self._end(entities, entity_id)
                if (
                    end is None
                    or (end not in ends and not outside)
                    or entities[end]["status"] == "rejected"
                ):
                    return GONE
                if end == row["other_id"] and not outside:
                    return GONE  # (the question's own end is no answer: the question stays)
                cur = await conn.execute(
                    "SELECT count(*) AS n FROM backstory_links WHERE guild_id = %s"
                    " AND campaign_id = %s AND NOT assumed",
                    (guild_id, campaign_id),
                )
                counted = await cur.fetchone()
                full = counted is not None and int(counted["n"]) >= MAX_WAITING
                if full and end != row["other_id"]:
                    return (
                        FULL  # the cap holds for picks too: nothing was inserted, nothing deleted
                    )
                if end != row["other_id"]:
                    a, b = (
                        (row["other_id"], end)
                        if row["other_is_subject"]
                        else (end, row["other_id"])
                    )
                    if row["predicate"] == TRAVELS_WITH:
                        # The DM picked one end; the link is still DMbot's offer, so it goes
                        # through the store's one check (#5164): turned when named the wrong way
                        # round, dropped (the question answered) when it can never be kept.
                        x, y = self._end(entities, a), self._end(entities, b)
                        order = (
                            companion_order(entities[x], entities[y], BACKGROUND_SOURCE)
                            if x is not None and y is not None
                            else None
                        )
                        if order is None:
                            a = b = ""
                        elif order:
                            a, b = b, a
                if end != row["other_id"] and a:
                    # The note says who decided now: after the DM's pick, "DMbot wasn't sure" would
                    # read as if it were still open (only a connection DMbot checked has a note).
                    decided = (DECIDED_ELSE if outside else DECIDED_BY_DM) if row["decided"] else ""
                    await conn.execute(
                        "INSERT INTO backstory_links (guild_id, campaign_id, subject_id, predicate,"
                        " object_id, quote, secret, detail, truth, created_at, upload, decided,"
                        " known_by, world, when_said, upload_kind) VALUES (%s, %s, %s, %s, %s, %s,"
                        " %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                        (guild_id, campaign_id, a, row["predicate"], b, row["quote"],
                         row["secret"], row["detail"], row["truth"], row["created_at"],
                         row["upload"], decided, row["known_by"], int(row["world"]),
                         row["when_said"], row["upload_kind"]),  # (and its time words, #5402)
                    )  # fmt: skip
            await conn.execute(
                "DELETE FROM backstory_which WHERE guild_id = %s AND campaign_id = %s AND id = %s",
                (guild_id, campaign_id, which_id),
            )
        return DONE

    async def waiting(
        self,
        guild_id: int,
        campaign_id: str,
        *,
        symmetric: Collection[str] = (),
        assumed: bool = False,
    ) -> list[Waiting]:
        """The connections still worth asking about, oldest first, after the clean-up above.
        `symmetric`: the relationships that read the same both ways (family, friend, enemy), so
        a pair the campaign has either way round is already known. `assumed` (#4173 slice 3):
        False (the default, every list and count of questions) leaves out the places' parents
        DMbot assumed; True gives only those, for `backstory_keep.keep_assumed`."""
        async with self._db.guild(guild_id) as conn:
            await self._lock(conn, campaign_id)
            cur = await conn.execute(
                "SELECT id, subject_id, predicate, object_id, quote, secret, detail, truth,"
                " created_at, upload, told, decided, known_by, world, inferred_reason, npc_guesses,"
                " hand_over_from, hand_over, assumed, inferred_sure, when_said, upload_kind"
                " FROM backstory_links"
                " WHERE guild_id = %s AND campaign_id = %s AND assumed = %s"
                " ORDER BY created_at, subject_id, predicate, object_id",
                (guild_id, campaign_id, assumed),
            )
            rows = list(await cur.fetchall())
            if not rows:
                return []
            entities = await self._entities(
                conn,
                guild_id,
                campaign_id,
                {r[k] for r in rows for k in ("subject_id", "object_id", "hand_over_from") if r[k]},
            )
            known = await self._known(conn, guild_id, campaign_id, set(entities))
            out: list[Waiting] = []
            seen: set[tuple[str, str, str]] = set()  # (a, kind with its means, b)
            drop: list[Any] = []  # rows to delete: the dead ones and the ones a merge moved
            move: list[tuple[str, str, str, Any]] = []  # where a moved row goes
            for r in rows:
                a, b = self._end(entities, r["subject_id"]), self._end(entities, r["object_id"])
                predicate = str(r["predicate"])
                kind = _kind_key(predicate, str(r["detail"]))
                key = (a or "", kind, b or "")
                dead = (
                    a is None
                    or b is None
                    or a == b
                    or entities[a]["status"] == "rejected"
                    or entities[b]["status"] == "rejected"
                    or _already_known(known, a, predicate, b, str(r["detail"]))
                    or (predicate in symmetric and (b, kind, a) in known)
                    or key in seen
                )
                moved = (a, b) != (r["subject_id"], r["object_id"])
                if dead or moved:
                    drop.append(r)
                if dead:
                    continue
                assert a is not None and b is not None
                seen.add(key)
                if moved:  # it follows the merge: the same connection, on the name that stayed
                    move.append((a, predicate, b, r))
                ready = entities[a]["status"] == "confirmed" == entities[b]["status"]
                # who had it before, followed through a merge as the ends are; one that is gone,
                # turned down or became an end leaves the plain connection (#4115)
                prev = self._end(entities, str(r["hand_over_from"])) if r["hand_over"] else None
                if prev is not None and (
                    prev in (a, b)
                    or entities[prev]["status"] == "rejected"
                    or predicate not in ("owns", "carries")
                ):
                    prev = None
                if prev is not None:  # (asked once that one is a confirmed name too)
                    ready = ready and entities[prev]["status"] == "confirmed"
                # A clue only some people know makes it secret on the DM's card: the DM's own
                # "only some know this" switch (Supervisor's ruling (a) on #4823). The kept row's
                # view is the gate's (`own_secret`, `backstory_keep.shown_entry_ids`). A name merely
                # not shown to the players yet (#2321, #2404) does not: kept unrevealed instead.
                hidden = any(entities[x]["audience_limited"] for x in (a, b))
                out.append(
                    Waiting(
                        a, predicate, b, str(r["quote"]), bool(r["secret"]) or hidden,
                        str(entities[a]["name"]), str(entities[b]["name"]),
                        ready, str(r["detail"]), bool(r["truth"]), str(r["id"]),
                        str(r["upload"]), bool(r["told"]), str(r["decided"]),
                        str(r["known_by"]), int(r["world"]), str(r["inferred_reason"]),
                        _guesses(r["npc_guesses"]), prev or "",
                        str(entities[prev]["name"]) if prev else "",
                        str(r["hand_over"]) if prev else "", bool(r["assumed"]),
                        bool(r["inferred_sure"]), hidden and not r["secret"],
                        str(r["when_said"] or ""), str(r["upload_kind"]),
                    )
                )  # fmt: skip
            # Deletes first, then inserts: a moved row may land on a key a dropped row had.
            for r in drop:
                await self._drop(conn, guild_id, campaign_id, r)
            for a, predicate, b, r in move:
                await conn.execute(
                    "INSERT INTO backstory_links (guild_id, campaign_id, subject_id,"
                    " predicate, object_id, quote, secret, detail, truth, created_at, id, upload,"
                    " told, decided, known_by, world, inferred_reason, npc_guesses,"
                    " hand_over_from, hand_over, assumed, inferred_sure, when_said, upload_kind)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
                    " %s, %s, %s, %s, %s, %s, %s)"
                    # (a stated one moved by a merge onto a key DMbot's assumption holds takes it
                    # over: the DM's question is never lost to a guess, #4173 slice 3)
                    " ON CONFLICT (guild_id, campaign_id, subject_id, predicate, object_id, means)"
                    " DO UPDATE SET assumed = false, quote = EXCLUDED.quote,"
                    " secret = EXCLUDED.secret, detail = EXCLUDED.detail, upload = EXCLUDED.upload,"
                    " upload_kind = EXCLUDED.upload_kind"
                    " WHERE backstory_links.assumed AND NOT EXCLUDED.assumed",
                    (guild_id, campaign_id, a, predicate, b, r["quote"], r["secret"],
                     r["detail"], r["truth"], r["created_at"], r["id"], r["upload"], r["told"],
                     r["decided"], r["known_by"], int(r["world"]), r["inferred_reason"],
                     Jsonb(_guesses(r["npc_guesses"])), r["hand_over_from"], r["hand_over"],
                     r["assumed"], r["inferred_sure"], r["when_said"], r["upload_kind"]),
                )  # fmt: skip
        return out

    async def counts(self, guild_id: int, campaign_id: str) -> list[tuple[str, str, bool, int]]:
        """(relationship, upload, ready, how many) for what waits, read-only (nothing is cleaned
        or moved), for the no-AI check `devtools.backstory_links` (#2650). A connection to a
        name that was merged away counts as not ready here: the real queue follows the merge when
        it is next read."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT l.predicate, l.upload,"
                " COALESCE(s.status = 'confirmed' AND o.status = 'confirmed', false) AS ready,"
                " count(*) AS n FROM backstory_links l"
                " LEFT JOIN memory_entities s ON s.guild_id = l.guild_id AND s.campaign_id ="
                " l.campaign_id AND s.id = l.subject_id"
                " LEFT JOIN memory_entities o ON o.guild_id = l.guild_id AND o.campaign_id ="
                " l.campaign_id AND o.id = l.object_id"
                " WHERE l.guild_id = %s AND l.campaign_id = %s AND NOT l.assumed"
                " GROUP BY l.predicate, l.upload, ready ORDER BY l.upload, l.predicate, ready",
                (guild_id, campaign_id),
            )
            return [
                (str(r["predicate"]), str(r["upload"]), bool(r["ready"]), int(r["n"]))
                for r in await cur.fetchall()
            ]

    async def take_ready_notices(
        self, guild_id: int, campaign_id: str, *, symmetric: Collection[str] = ()
    ) -> Taken:
        """The connections that became ready since they were last announced (#2650), as a count
        for each upload ("" for an old one), marked told as they are taken: said once, even if two
        rounds overlap. Counts only: the announcement never shows the connections themselves."""
        waiting = await self.waiting(guild_id, campaign_id, symmetric=symmetric)
        fresh = [w for w in waiting if w.ready and not w.told and w.id]
        if not fresh:
            return Taken({}, [])
        counts: dict[str, int] = {}
        ids: list[str] = []
        async with self._db.guild(guild_id) as conn:
            await self._lock(conn, campaign_id)
            cur = await conn.execute(
                "UPDATE backstory_links SET told = true WHERE guild_id = %s AND campaign_id = %s"
                " AND id = ANY(%s) AND NOT told RETURNING id, upload",
                (guild_id, campaign_id, [w.id for w in fresh]),
            )
            for row in await cur.fetchall():
                ids.append(str(row["id"]))
                counts[str(row["upload"])] = counts.get(str(row["upload"]), 0) + 1
        return Taken(counts, ids)

    async def ready_counts(
        self, guild_id: int, campaign_id: str, *, symmetric: Collection[str] = ()
    ) -> dict[str, int]:
        """How many connections are ready to check now, for each upload ("" for an old one), told
        or not: the live message in the DM Bot channel shows the whole count (#3874). Read-only;
        counts only."""
        counts: dict[str, int] = {}
        for link in await self.waiting(guild_id, campaign_id, symmetric=symmetric):
            if link.ready:
                counts[link.upload] = counts.get(link.upload, 0) + 1
        return counts

    async def mark_told(self, guild_id: int, campaign_id: str, ids: Sequence[str]) -> None:
        """These connections were just announced some other way (an upload's own summary)."""
        if not ids:
            return
        async with self._db.guild(guild_id) as conn:
            await conn.execute(
                "UPDATE backstory_links SET told = true WHERE guild_id = %s AND campaign_id = %s"
                " AND id = ANY(%s)",
                (guild_id, campaign_id, list(ids)),
            )

    async def untell(self, guild_id: int, campaign_id: str, ids: Sequence[str]) -> None:
        """Say again later: the notice for these could not be posted."""
        if not ids:
            return
        async with self._db.guild(guild_id) as conn:
            await conn.execute(
                "UPDATE backstory_links SET told = false WHERE guild_id = %s AND campaign_id = %s"
                " AND id = ANY(%s)",
                (guild_id, campaign_id, list(ids)),
            )

    async def campaigns_waiting(self, guild_id: int) -> list[str]:
        """The campaigns of this server that have a connection waiting (for the refresh of what
        each would replace, #4441): ids only."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "SELECT DISTINCT campaign_id FROM backstory_links WHERE guild_id = %s"
                " AND NOT assumed ORDER BY campaign_id",
                (guild_id,),
            )
            return [str(r["campaign_id"]) for r in await cur.fetchall()]

    async def set_replaces(
        self, guild_id: int, campaign_id: str, wanted: Mapping[str, Sequence[Mapping[str, Any]]]
    ) -> int:
        """Store, on each waiting row, what a keep would replace (`[{predicate, detail, hidden}]`,
        empty for none), and when it last changed. Rows already as wanted are left alone. How many
        rows changed. The website's card reads it through the waiting door as `now`; words and
        flags only, never a name or a quote."""
        changed = 0
        now = int(self._clock())
        async with self._db.guild(guild_id) as conn:
            await self._lock(conn, campaign_id)
            for row_id, items in wanted.items():
                body = Jsonb(
                    [
                        {
                            "predicate": str(i["predicate"]),
                            "detail": str(i["detail"]),
                            "hidden": bool(i["hidden"]),
                        }
                        for i in items[:20]
                    ]
                )
                cur = await conn.execute(
                    "UPDATE backstory_links SET replaces = %s::jsonb, replaces_at = %s"
                    " WHERE guild_id = %s AND campaign_id = %s AND id = %s"
                    " AND replaces IS DISTINCT FROM %s::jsonb",
                    (body, now, guild_id, campaign_id, row_id, body),
                )
                changed += cur.rowcount
        return changed

    async def remove(self, guild_id: int, campaign_id: str, link: Waiting) -> None:
        async with self._db.guild(guild_id) as conn:
            await self._lock(conn, campaign_id)
            await self._drop(
                conn,
                guild_id,
                campaign_id,
                {"subject_id": link.subject_id, "predicate": link.predicate,
                 "object_id": link.object_id, "detail": link.detail},
            )  # fmt: skip

    async def remove_all(self, guild_id: int, campaign_id: str, links: Sequence[Waiting]) -> None:
        for link in links:
            await self.remove(guild_id, campaign_id, link)

    @staticmethod
    async def _drop(conn: Any, guild_id: int, campaign_id: str, row: Any) -> None:
        await conn.execute(
            "DELETE FROM backstory_links WHERE guild_id = %s AND campaign_id = %s"
            " AND subject_id = %s AND predicate = %s AND object_id = %s AND means = %s",
            (
                guild_id,
                campaign_id,
                row["subject_id"],
                row["predicate"],
                row["object_id"],
                _means(str(row["predicate"]), str(row.get("detail") or "")),
            ),
        )

    @staticmethod
    async def _entities(
        conn: Any, guild_id: int, campaign_id: str, ids: set[str]
    ) -> dict[str, dict[str, Any]]:
        """The entries these IDs stand for, and the ones merges point to (a few hops)."""
        found: dict[str, dict[str, Any]] = {}
        want = set(ids)
        for _ in range(MERGE_HOPS):
            want -= set(found)
            if not want:
                break
            cur = await conn.execute(
                "SELECT id, name, status, merged_into, hidden_from_players, audience_limited,"
                " type, role, party FROM memory_entities"
                " WHERE guild_id = %s AND campaign_id = %s AND id = ANY(%s)",
                (guild_id, campaign_id, list(want)),
            )
            for r in await cur.fetchall():
                found[str(r["id"])] = r
                if r["merged_into"]:
                    want.add(str(r["merged_into"]))
        return found

    @staticmethod
    def _end(entities: dict[str, dict[str, Any]], entity_id: str) -> str | None:
        """The entry that stands for this one now: itself, or where its merge led."""
        for _ in range(MERGE_HOPS):
            row = entities.get(entity_id)
            if row is None:
                return None
            if row["status"] != "merged":
                return entity_id
            entity_id = str(row["merged_into"])
        return None

    @staticmethod
    async def _known(
        conn: Any, guild_id: int, campaign_id: str, ids: set[str]
    ) -> dict[tuple[str, str, str], str]:
        """The live confirmed connections among these entries, each with its detail (a `knows`
        carries a feeling, #3175, so one that says something else is not already known)."""
        cur = await conn.execute(
            "SELECT subject_id, predicate, object_id, detail FROM memory_relations"
            " WHERE guild_id = %s AND campaign_id = %s AND status = 'confirmed'"
            # (a connection that was ended is history: the same kind may be offered again, #3021)
            " AND to_session_at IS NULL"
            # (DMbot's assumed place is not known yet: a text that states it asks, and keeping it
            # clears the mark, #4173 slice 3)
            " AND NOT assumed"
            " AND subject_id = ANY(%s) AND object_id = ANY(%s)",
            (guild_id, campaign_id, list(ids), list(ids)),
        )
        out: dict[tuple[str, str, str], str] = {}
        for r in await cur.fetchall():
            a, predicate, b = str(r["subject_id"]), str(r["predicate"]), str(r["object_id"])
            out[(a, predicate, b)] = str(r["detail"])
            if _means(predicate, str(r["detail"])):  # (and by its means: #4173 slice 6d)
                out[(a, _kind_key(predicate, str(r["detail"])), b)] = str(r["detail"])
        return out
