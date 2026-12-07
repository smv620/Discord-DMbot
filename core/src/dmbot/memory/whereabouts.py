"""An item has one current whereabouts: someone carries it, or a place keeps it (#3363, owner
2026-11-04: the graph shows the most recent relationship). A new "carries" ends the present
"is kept in" (it becomes "was kept in", history); a new present "is kept in" ends the present
"carries"; and when there is no order between them (one read that gives both, or an undated fact),
carrying wins, since the item was taken from where it was found. That is for a reader's facts
only: a fact the DM adds by hand is the newest thing the table knows, so it ends the other and
is never made history itself (the DM decides). An older fact read late never
ends a newer one: it becomes history itself. Ownership is a different tie and is never ended.
A hidden fact (secret, or not yet shown) never ends or rewrites a fact the players can see, so
the history cannot give it away. A mover's visits are events (#4530): the newest is where they
were last seen, every older one is "was in", worked out and never asked (`_settle_visit`). Pure:
no database, so the rules are tested alone."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from dmbot.memory import place_words
from dmbot.memory.models import CONFIRMED, DM, SEEN, Relation
from dmbot.memory.place_levels import MOVE, ONE, RIVALS
from dmbot.timebot import named_times

CARRIES, LOCATED = "carries", "located_in"
WAS_KEPT = "was kept in"


@dataclass(frozen=True, slots=True)
class Settled:
    """What a new fact does to the item's other whereabouts: `ends` maps a fact's id to the
    changes to write on it; `new_changes` are changes to write on the new fact itself (it is
    history already, or must read as it)."""

    ends: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    new_changes: Mapping[str, Any] = field(default_factory=dict)


def _present_keeping(r: Relation, item_id: str) -> bool:
    return (
        r.predicate == LOCATED
        and r.subject_id == item_id
        and place_words.slot(r.detail, "item") == (place_words.KEPT, False)
    )


def _live(r: Relation) -> bool:
    return r.status == CONFIRMED and r.to_session_at is None


def _hidden(r: Relation) -> bool:
    return r.secret or r.unrevealed


def _can_touch(new: Relation, old: Relation) -> bool:
    """A hidden fact must not change what the players can see."""
    return not _hidden(new) or _hidden(old)


def _newer(a: Relation, b: Relation) -> bool:
    """Is `a` known to be later than `b`? No date on either side is no order."""
    return a.from_session_at is not None and (
        b.from_session_at is None or a.from_session_at > b.from_session_at
    )


def _span_end(old: Relation, new: Relation) -> int | None:
    """When the old fact ended: the new one's session, when known and not before it began."""
    if new.from_session_at is None:
        return None
    if old.from_session_at is not None and new.from_session_at < old.from_session_at:
        return None
    return new.from_session_at


def _ends_at(old: Relation, new: Relation, now: int) -> int:
    """When a carrying the DM ended by hand stops: the new fact's session, else now, and never
    before the carrying began (a span must not run backwards)."""
    return max(new.from_session_at or now, old.from_session_at or 0)


# Something that moves (a character, a creature, a god, a group such as the party) is somewhere, and
# the graph shows the most recent place of each kind (owner, 2026-11-04, extended by Supervisor,
# 2026-11-05, after the party showed as "last seen in" two towns). An item has its own rule above.
_MOVERS = frozenset(
    {"character", "person", "npc", "player_character", "deity", "creature", "faction"}
)
_NEVER_ENDS = (place_words.FROM,)  # where someone began is not a place they left


def _moves(kind: str) -> bool:
    return kind in _MOVERS


def is_visit(predicate: str, detail: str, subject_kind: str, object_kind: str) -> bool:
    """Whether a connection is a visit (#4530): something that moves, in a place, as a sighting.
    The same test `settle` routes a visit by, so a place's own "is in" (its parent), an event's
    place or an item's keeping is never one. A learned time is kept on a visit only (#5362)."""
    return (
        predicate == LOCATED
        and _moves(subject_kind)
        and not _moves(object_kind)
        and object_kind != "item"
        and place_words.slot(detail, subject_kind)[0] == place_words.LAST_SEEN
    )


_PAST_WORD = {
    place_words.LIVES: "lived in", place_words.WORKS: "worked in", place_words.LAST_SEEN: "was in"
}  # fmt: skip
_PRESENT_WORD = {"lived in": "lives in", "worked in": "works in", "was in": "was last seen in"}
# (`reopened`: back again)
# Why a mover's place ended when they moved to a bigger place elsewhere (#4173 slice 5): kept, so a
# later link that puts the smaller place inside the bigger one reopens it (Supervisor's condition)
MOVED = "moved"


MINUTES_PER_DAY = 24 * 60


def _told(r: Relation) -> bool:
    """A visit someone told of in words (#5398), as opposed to one the table saw or said no time
    for: rule 4 of fact_times.md 2.5 holds it back when nothing places it. A time the DM set
    (2.7, `when_from` "dm") is never told: they chose it, so a "not known" keeps rule 3's "no later
    than learned" and a day or a different summer falls to the learned order, not to rule 4."""
    return bool(r.when_words) and r.when_from not in (SEEN, DM)


NO_START = -(2**62)  # (an untold visit's span has no start: it happened no later than learned)


def _span(r: Relation) -> tuple[int, int] | None:
    """When it happened, as game minutes: its own span; or, for a visit with no time words that
    was learned at a game time, (no start, learned): nothing happens after it is learned (2.2,
    rule 3), so its own time can still put a told visit after it (the reviewer, slice 4)."""
    if r.when_earliest is not None and r.when_latest is not None:
        return r.when_earliest, r.when_latest
    if not _told(r) and r.learned_game_time is not None:
        return NO_START, r.learned_game_time
    return None


def _upload(r: Relation) -> bool:
    """An upload's visit (rule 6): no session and not the DM's own by-hand row, which is always
    the newest when made (#4571)."""
    return r.from_session_at is None and r.source != "dm"


def has_time(r: Relation) -> bool:
    """Whether a visit carries anything slice 4 orders by: words, a span, a named time or seen."""
    return bool(r.when_words or r.when_in or r.when_from) or r.when_earliest is not None


def visit_order(a: Relation, b: Relation, line_of: Callable[[str], int | None]) -> int | None:
    """Which of two visits happened later (fact_times.md 2.5, slice 4): 1 if `a`, -1 if `b`, 0
    when nothing orders them (rule 5: both history), None when a told visit nothing places is one
    of them (rule 4: it never ends or replaces the other). In order:
    1. by when it happened, where the two spans do not overlap;
    2. by where they sit in the same named time (`named_times.compare`, 2.4a: the same season or
       moon, the same "which one" words, learned close together);
    3. by when it was learned (#4571's order, `_visit_cmp`), between visits the table saw or said
       no time for, and between two placed visits whose spans overlap; an upload's visit, with no
       learned game time, ranks below one that has it (rule 6)."""
    span_a, span_b = _span(a), _span(b)
    if span_a is not None and span_b is not None:
        if span_a[0] > span_b[1]:
            return 1
        if span_b[0] > span_a[1]:
            return -1
    named = _named_order(a, b)
    if named is not None:
        return named
    if _told(a) or _told(b):
        return None  # (rule 3 is only between seen or untold visits; rule 4 holds the rest)
    if (a.learned_game_time is None) != (b.learned_game_time is None):
        if _upload(a) and b.learned_game_time is not None:
            return -1  # (rule 6: an upload's visit ranks below one learned at a game time)
        if _upload(b) and a.learned_game_time is not None:
            return 1
    return _visit_cmp(a, b, line_of)


def _named_order(a: Relation, b: Relation) -> int | None:
    """Rule 2: two times in the same named time, ordered by 2.4a's table; None when nothing
    orders them (two seasons, two phases nothing ties, too far apart, or no named time)."""
    first, second = (
        named_times.NamedTime.from_json(a.when_in),
        named_times.NamedTime.from_json(b.when_in),
    )
    if first is None or second is None:
        return None
    same_session = a.from_session_at is not None and a.from_session_at == b.from_session_at
    apart = (
        (a.learned_game_time - b.learned_game_time) / MINUTES_PER_DAY
        if a.learned_game_time is not None and b.learned_game_time is not None
        else None
    )
    order = named_times.compare(first, second, same_session=same_session, days_apart=apart)
    if order is None or order.direction == "same":
        return None
    return 1 if order.direction == "after" else -1


def _visit_cmp(a: Relation, b: Relation, line_of: Callable[[str], int | None]) -> int:
    """Which of two visits happened later (#4530): 1 if `a`, -1 if `b`, 0 when nothing orders
    them. By session; in one session by the first line said (unknown: no order); an upload's visit
    (no session) by when it was kept (the row's `created_at`), against a session's start."""
    when_a = a.from_session_at if a.from_session_at is not None else a.created_at
    when_b = b.from_session_at if b.from_session_at is not None else b.created_at
    if not when_a or not when_b:
        return 0
    if when_a != when_b:
        return 1 if when_a > when_b else -1
    if a.from_session_at is None or b.from_session_at is None:
        return 0  # (one upload's visits: no order, the ruling's A)
    line_a, line_b = line_of(a.id), line_of(b.id)
    if line_a is None or line_b is None or line_a == line_b:
        return 0
    return 1 if line_a > line_b else -1


def _settle_visit(
    new: Relation,
    kind: str,
    others: Sequence[Relation],
    *,
    by_hand: bool,
    now: int,
    relation: Callable[[str, str], str] | None,
    line_of: Callable[[str], int | None],
) -> Settled:
    """A visit is an event, and stays true (#4530, Supervisor's ruling): the newest confirmed visit
    is where they were last seen, and every older one is history ("was in"). Never asked: by the
    session, then the later line in it; an upload's visits by when it was kept. Two visits nothing
    orders (one upload's, or one session's with no lines) are both history and neither is the
    newest (the ruling's A); the next ordered visit is. A visit confirmed late that is older than
    one kept goes straight to history and never moves the mover back. A hidden visit never turns
    a visible one into history, and a place inside the other is one place (as `_settle_mover`)."""
    ends: dict[str, dict[str, Any]] = {}
    history: list[tuple[int, bool]] = []  # (when this visit ends, whether it is a move)
    for r in others:
        if r.id == new.id or r.predicate != LOCATED or r.subject_id != new.subject_id:
            continue
        if r.status != CONFIRMED or r.object_id == new.object_id:
            continue
        word, past = place_words.slot(r.detail, kind)
        if word != place_words.LAST_SEEN:
            continue
        how = relation(r.object_id, new.object_id) if relation is not None else RIVALS
        if how == ONE:
            continue  # the inn and the town it is in: one place
        found = 1 if by_hand else visit_order(new, r, line_of)
        live = _live(r) and not past
        if found is None:
            # rule 4 (fact_times.md 2.5): a told visit nothing places never ends or replaces
            # another. It goes to history itself; a told one that was the mover's only visit is no
            # longer the only one, so it goes too (rule 5: neither is the newest)
            if _told(new) and (not _hidden(r) or _hidden(new)):
                at = max(r.from_session_at or now, new.from_session_at or 0, 1)
                history.append((at, how == MOVE))
            if _told(r) and live and _can_touch(new, r):
                at = max(new.from_session_at or now, r.from_session_at or 0, 1)
                ends[r.id] = _ended(r, at, place_words.LAST_SEEN, MOVED if how == MOVE else None)
            continue
        order = found
        later = by_hand or order > 0
        earlier = not by_hand and order < 0
        # newer, or nothing orders the two: the other live visit is history ("was in")
        if live and not earlier and _can_touch(new, r):
            at = max(new.from_session_at or now, r.from_session_at or 0, 1)
            ends[r.id] = _ended(r, at, place_words.LAST_SEEN, MOVED if how == MOVE else None)
        # older than any visit, live or already history, or no order with a live one: this visit
        # is history too, so a late, older visit never moves the mover back. (A hidden newer one
        # never makes a visible one history: that would say they moved.)
        if (earlier or (live and not later)) and (not _hidden(r) or _hidden(new)):
            at = max(r.from_session_at or now, new.from_session_at or 0, 1)
            history.append((at, how == MOVE))
    if not history:
        return Settled(ends, {})
    # (the earliest end, as `_settle_mover` keeps it; moved when any newer visit was a move)
    new_changes: dict[str, Any] = {
        "to_session_at": min(at for at, _ in history),
        "detail": _PAST_WORD[place_words.LAST_SEEN],
    }
    if any(moved for _, moved in history):
        new_changes["end_reason"] = MOVED
    return Settled(ends, new_changes)


def replay_visits(
    visits: Sequence[Relation],
    kind: str,
    *,
    relation: Callable[[str, str], str] | None,
    line_of: Callable[[str], int | None],
) -> dict[str, dict[str, Any]]:
    """`resettle` (fact_times.md 7, slice 4): one mover's confirmed visits, each reopened and
    settled again in the order they were kept, by the order above. Returns the change for each
    visit whose state differs from what it is now: ended as history, or reopened. A visit never
    ends except by this order (a visit stays true), so every history end is replayed. Pure."""
    moving = [v for v in visits if _replayable(v)]
    reopened_all = {
        v.id: dataclasses.replace(v, to_session_at=None, end_reason=None, **_present(v))
        for v in moving
    }
    # (what the order did not make stays as it is, an "other" only: a "was in" said as the past,
    # an end the DM set)
    placed: dict[str, Relation] = {v.id: v for v in visits if not _replayable(v)}
    for v in sorted(moving, key=lambda r: (r.created_at, r.id)):
        fresh = reopened_all[v.id]
        settled = _settle_visit(
            fresh, kind, list(placed.values()), by_hand=False, now=v.created_at,
            relation=relation, line_of=line_of,
        )  # fmt: skip
        for ended_id, changes in settled.ends.items():
            placed[ended_id] = dataclasses.replace(placed[ended_id], **changes)
        placed[v.id] = dataclasses.replace(fresh, **settled.new_changes)
    out: dict[str, dict[str, Any]] = {}
    for v in moving:
        now_live, then_live = v.to_session_at is None, placed[v.id].to_session_at is None
        if now_live and not then_live:
            got = placed[v.id]
            out[v.id] = {
                "to_session_at": got.to_session_at, "detail": got.detail,
                "end_reason": got.end_reason,
            }  # fmt: skip
        elif then_live and not now_live:
            out[v.id] = reopened(v.detail)
    return out


def kept_newer(
    visits: Sequence[Relation], kind: str, line_of: Callable[[str], int | None]
) -> tuple[Relation, Relation] | None:
    """The DM's "Kept from the players" visit (fact_times.md 8, answer 2; #5417): the
    mover's visit the players may not see that 2.5's order puts after the one they see as last
    known. A hidden visit never ends a shown one (rule 7), so both stay "last seen"; the players'
    last known is their one live visit, unchanged. None when the players have no one live visit
    (a mover whose visits are all hidden: the DM's card shows it as today), when no hidden visit is
    ordered after it (older, or nothing orders the two: never a guess), or when several are and
    none is after all the others. Returns (the visit the players see, the newer one kept from
    them), so the card puts its line under exactly the visit worked out here. Only for a mover
    (`_moves`): an item's or a place's "located in" is no visit.

    Its sighting is matched by its stored word alone, so a home ("lives in") is never the visit
    the players see (the reviewer)."""
    if not _moves(kind):
        return None
    present = [
        v
        for v in visits
        if v.predicate == LOCATED
        and v.status == CONFIRMED
        and v.to_session_at is None
        and place_words.slot(v.detail, kind) == (place_words.LAST_SEEN, False)
    ]
    shown = [v for v in present if not _hidden(v)]
    if len(shown) != 1:
        return None
    newer = [v for v in present if _hidden(v) and visit_order(v, shown[0], line_of) == 1]
    for v in newer:
        if all(o is v or visit_order(v, o, line_of) == 1 for o in newer):
            return shown[0], v
    return None


def _replayable(v: Relation) -> bool:
    """A visit the order placed: live with its present word, or made history by the order (ended,
    "was in", no other reason than a move). Never a "was in" said as the past with no end, nor an
    end the DM set (it keeps its present word)."""
    if v.to_session_at is None:
        return v.detail not in _PRESENT_WORD
    return v.detail in _PRESENT_WORD and v.end_reason in (None, MOVED)


def _present(v: Relation) -> dict[str, Any]:
    word = _PRESENT_WORD.get(v.detail)
    return {"detail": word} if word is not None else {}


def _settle_mover(
    new: Relation,
    kind: str,
    others: Sequence[Relation],
    *,
    by_hand: bool,
    now: int,
    related: Callable[[str, str], bool] | None = None,
    relation: Callable[[str, str], str] | None = None,
    line_of: Callable[[str], int | None] | None = None,
) -> Settled:
    """A new present place of one kind ("lives in", "works in") ends the older present place of the
    SAME kind (never another kind), by when it happened, not when it was read: a later session
    ends an earlier one; an earlier one read late becomes history itself; with no order (a date
    missing on either side, or the same session) both stay and the one-at-a-time flag asks the
    DM, as before. A sighting is a visit and goes to `_settle_visit` (#4530). A place the DM
    added by hand is the newest. Only a confirmed fact does this: a newer place that is still
    only proposed ends nothing until the DM confirms it (`settle` is run again then). A hidden
    fact never changes what players see: it ends nothing they can see, and a visible fact never
    turns into history because of it. A place inside the other (the inn and its town) is one
    place and ends nothing. For a group only the sighting is replaced (a guild based in two
    towns is the DM's to settle). The ended fact stays, as history, with its end; the DM's Undo
    brings it back."""
    word, past = place_words.slot(new.detail, kind)
    if past or word in _NEVER_ENDS or (kind == "faction" and word != place_words.LAST_SEEN):
        return Settled()
    if word == place_words.LAST_SEEN:
        if relation is None and related is not None:
            relation = lambda a, b: ONE if related(a, b) else RIVALS  # noqa: E731
        return _settle_visit(
            new, kind, others, by_hand=by_hand, now=now, relation=relation,
            line_of=line_of or (lambda _id: None),
        )  # fmt: skip
    ends: dict[str, dict[str, Any]] = {}
    new_changes: dict[str, Any] | None = None
    for r in others:
        if r.id == new.id or r.predicate != LOCATED or r.subject_id != new.subject_id:
            continue
        if not _live(r) or r.object_id == new.object_id:
            continue
        if place_words.slot(r.detail, kind) != (word, False):
            continue  # another kind of place tie, or one that is past already
        if relation is not None:
            how = relation(r.object_id, new.object_id)
        elif related is not None:
            how = ONE if related(r.object_id, new.object_id) else RIVALS
        else:
            how = RIVALS
        if how == ONE:
            continue  # the inn and the town it is in: one place, not two
        reason = MOVED if how == MOVE else None
        if by_hand:
            if _can_touch(new, r):
                ends[r.id] = _ended(
                    r, max(new.from_session_at or now, r.from_session_at or 0), word, reason
                )
        elif _dated_after(new, r):
            if _can_touch(new, r):
                ends[r.id] = _ended(r, new.from_session_at or now, word, reason)
        elif how == MOVE and not _dated_after(r, new):
            continue  # (a move with no order is no conflict: both stay, nothing is flagged)
        elif _dated_after(r, new) and (not _hidden(r) or _hidden(new)):
            # The older fact was read late: it is history, and the newer place stands. (A hidden
            # newer place never turns a visible one into history: that would say the party moved.)
            # (Keep looping: an even older place still ends, whatever order the rows come in.)
            changes: dict[str, Any] = {"to_session_at": r.from_session_at}
            if word in _PAST_WORD:
                changes["detail"] = _PAST_WORD[word]
            if reason is not None:
                changes["end_reason"] = reason
            if new_changes is None or changes["to_session_at"] < new_changes["to_session_at"]:
                new_changes = changes
    return Settled(ends, new_changes or {})


def _dated_after(a: Relation, b: Relation) -> bool:
    """Is `a` known to be later than `b`? Both must be dated: with a date missing on either side
    there is no order, and neither ends the other."""
    return (
        a.from_session_at is not None
        and b.from_session_at is not None
        and a.from_session_at > b.from_session_at
    )


def _ended(old: Relation, at: int, word: str, reason: str | None = None) -> dict[str, Any]:
    """The change that makes an old place history: its end (never before it began), where the way
    has a past wording, that ("lived in"), and why, when they moved (`MOVED`)."""
    changes: dict[str, Any] = {"to_session_at": max(at, old.from_session_at or 0)}
    if word in _PAST_WORD:
        changes["detail"] = _PAST_WORD[word]
    if reason is not None:
        changes["end_reason"] = reason
    return changes


def reopened(detail: str) -> dict[str, Any]:
    """The change that reopens a place a mover left by `MOVED` (#4173 slice 5): no end, no reason,
    and the present wording back ("lives in")."""
    changes: dict[str, Any] = {"to_session_at": None, "end_reason": None}
    if detail in _PRESENT_WORD:
        changes["detail"] = _PRESENT_WORD[detail]
    return changes


def settle(
    new: Relation,
    subject_kind: str,
    object_kind: str,
    others: Sequence[Relation],
    *,
    by_hand: bool = False,
    now: int = 0,
    related: Callable[[str, str], bool] | None = None,
    relation: Callable[[str, str], str] | None = None,
    line_of: Callable[[str], int | None] | None = None,
) -> Settled:
    """What a new, confirmed fact does to the live facts already known about its item.
    `by_hand`: the DM added it themselves, so it counts as the newest of all (`now` dates it).
    `related(a, b)`: whether one place is inside the other (a mover in the inn and in the town it is
    in is in one place, not two: it ends nothing). `line_of(id)`: the first transcript line of the
    claim that made a fact, to order two visits in one session (#4530)."""
    if new.status != CONFIRMED or new.to_session_at is not None:
        return Settled()
    if (
        new.predicate == LOCATED
        and _moves(subject_kind)
        and not _moves(object_kind)
        and (object_kind != "item")
    ):
        return _settle_mover(
            new, subject_kind, others, by_hand=by_hand, now=now, related=related,
            relation=relation, line_of=line_of,
        )  # fmt: skip
    if new.predicate == CARRIES and object_kind == "item":
        ends: dict[str, dict[str, Any]] = {}
        for r in others:
            if r.id == new.id or not _live(r) or not _present_keeping(r, new.object_id):
                continue
            if not by_hand and _newer(r, new):
                # The keeping is later than this carrying (a carrying read late): the carrying
                # is history, and the keeping stands.
                return Settled(new_changes={"to_session_at": r.from_session_at})
            if not _can_touch(new, r):
                continue
            changes: dict[str, Any] = {"detail": WAS_KEPT}  # (history, kept as it was)
            if (at := _span_end(r, new)) is not None:
                changes["to_session_at"] = at
            ends[r.id] = changes
        return Settled(ends)
    if subject_kind == "item" and _present_keeping(new, new.subject_id):
        ends = {}
        for r in others:
            if r.id == new.id or not _live(r):
                continue
            if r.predicate != CARRIES or r.object_id != new.subject_id:
                continue
            if by_hand or _newer(new, r):
                if _can_touch(new, r):
                    ends[r.id] = {"to_session_at": _ends_at(r, new, now)}
            elif not _hidden(r) or _hidden(new):
                # No order, or the carrying is later: carrying wins and the place is history.
                # (A hidden carrying never turns a visible keeping into history: that would say
                # the item moved.)
                return Settled(new_changes={"detail": WAS_KEPT})
        return Settled(ends)
    return Settled()
