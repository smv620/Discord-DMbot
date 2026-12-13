"""When each confirmed visit of one campaign happened, for the DM's date tools (#5469 slice 4b,
the Expert's design note): a label from confirmed names, the game day when there is one known day,
else the story's own words, and the names it may be asked by. The day is the DM's card's own rule
(`kept_newer_words.when_words`), so the sidebar never gives a visit a day the card doesn't; the
card's last fallback, "noted Day N" (when the table learned it), is left out on purpose: that is
not when the visit happened. Reads only, and only for the DM's audience: a table question needs
its own reader (no secret visit, no secret name, the asker's own learned day, #5412)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from dmbot.memory import whereabouts
from dmbot.memory.lookup import CampaignLookup
from dmbot.memory.models import CONFIRMED, Relation
from dmbot.timebot.when_words import WORKED_OUT

MINUTES_PER_DAY = whereabouts.MINUTES_PER_DAY


@dataclass(frozen=True)
class VisitTime:
    """One confirmed visit, as the date tools see it.

    `label`: "Mara was in Bryn Shander", the entries' own names. `names`: every confirmed name and
    other name of the mover and the place, lowercased (secret ones too: the DM's audience only), so
    a question can name either by any of them. `day`: the 1-based game day, only when the visit
    happened on one known day; never a guess. `about`: that day was worked out ("two days ago", or a
    season time placed by the DM's marks, #5423), not said, seen or set by the DM. `words`: the
    story's own words when there is no day ("last winter"), else "". `hidden`: kept from the players
    (secret, or not yet shown), for a caller that marks it."""

    relation_id: str
    subject_id: str
    place_id: str
    label: str
    names: frozenset[str]
    day: int | None
    about: bool
    words: str
    hidden: bool
    # (for `later` only; `relation_id` already tells two visits apart)
    relation: Relation = field(compare=False, repr=False)
    line: int | None = field(default=None, compare=False, repr=False)


def known_day(r: Relation) -> int | None:
    """The visit's 1-based game day when it happened on one known day (its span starts and ends on
    the same day), else None: the condition of `kept_newer_words.when_words`."""
    if r.when_earliest is None or r.when_latest is None:
        return None
    first, last = r.when_earliest // MINUTES_PER_DAY, r.when_latest // MINUTES_PER_DAY
    return first + 1 if first == last else None


def build(
    visits: Sequence[Relation], lines: Mapping[str, int], lookup: CampaignLookup
) -> list[VisitTime]:
    """The visits among `visits` (confirmed connections of one campaign), ready for the tools. A
    connection that is not a visit, or whose mover or place isn't a confirmed entry in the lookup,
    is left out. `lookup` must be the DM's: a player's (narrowed by `for_viewer`) is refused, since
    the result still holds secret visits."""
    if lookup.guarded:
        raise ValueError("visit times are for the DM's lookup only")
    names: dict[str, set[str]] = {}
    for entry in lookup.names:
        if entry.confirmed:  # (a proposed name never decides which visit a question means)
            names.setdefault(entry.entity_id, set()).add(entry.text.lower())
    out: list[VisitTime] = []
    for r in visits:
        mover, place = lookup.entities.get(r.subject_id), lookup.entities.get(r.object_id)
        if mover is None or place is None:
            continue
        if mover.status != CONFIRMED or place.status != CONFIRMED:
            continue
        if not whereabouts.is_visit(r.predicate, r.detail, mover.type, place.type):
            continue
        day = known_day(r)
        out.append(
            VisitTime(
                relation_id=r.id,
                subject_id=r.subject_id,
                place_id=r.object_id,
                label=f"{mover.name} was in {place.name}",
                names=frozenset(
                    names.get(r.subject_id, set())
                    | names.get(r.object_id, set())
                    | {mover.name.lower(), place.name.lower()}
                ),
                day=day,
                about=day is not None and r.when_from == WORKED_OUT,
                words="" if day is not None else r.when_words,
                hidden=r.secret or r.unrevealed,
                relation=r,
                line=lines.get(r.id),
            )
        )
    return out


def later(a: VisitTime, b: VisitTime) -> int | None:
    """Which of two visits happened later, by the one visit order (`whereabouts.visit_order`,
    fact_times.md 2.5): 1 if `a`, -1 if `b`, 0 when nothing orders them, None when one is a told
    visit nothing places. For `between`'s "after, how long isn't known"."""
    lines = {a.relation_id: a.line, b.relation_id: b.line}
    return whereabouts.visit_order(a.relation, b.relation, lines.get)
