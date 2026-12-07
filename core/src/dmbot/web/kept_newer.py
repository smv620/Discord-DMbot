"""The DM's line about a newer visit kept from the players, on the website (#5418, the web half of
#5417, fact_times.md 8, answer 2): under the visit the players see as last known, "Kept from the
players: last known in Bryn Shander (Day 12)", the words of Discord's name card. One DM-only
database door (`dmbot_web_kept_newer`, migration 0668) gives each mover's visit rows and the
first transcript line numbers; this module builds the same `Relation` the store does and runs the
one pure rule (`whereabouts.kept_newer`) and the one set of words (`ui.name_card.kept_newer_words`),
so the website and Discord never disagree. Only the DM's own view asks (a player's response, and
"See as…", never carry it: rule 7), and the page never gets a row, a line number or a minute: only
the finished words on the shown visit's connection."""

from __future__ import annotations

import logging
import re
from typing import Any

from dmbot.db import Database
from dmbot.memory import whereabouts
from dmbot.memory.models import Relation
from dmbot.memory.store import _relation
from dmbot.timebot.calendar import Calendar, from_door
from dmbot.ui.name_card import kept_newer_words
from dmbot.web.names import _parse
from dmbot.web.recaps import _guild_of, _scoped
from dmbot.web.sessions import Session

log = logging.getLogger(__name__)
_PREFIX = "\n  ↳ 🤫 "
_ESCAPED = re.compile(r"\\(.)")


def _plain(card_line: str) -> str:
    """Discord's line without its arrow, icon and markdown (the page shows words)."""
    text = card_line.removeprefix(_PREFIX).replace("**", "")
    return _ESCAPED.sub(r"\1", text)  # (names come escaped for Discord)


def first_lines(claims: list[dict[str, Any]], visits: list[Relation]) -> dict[str, int]:
    """The first transcript line of the claim that made each visit, in the visit's own session, as
    the store reads it (`store._first_lines`): numbers only; a visit with none is ordered by
    nothing."""
    session = {v.id: v.from_session_at for v in visits if v.from_session_at is not None}
    first: dict[str, int] = {}
    for c in claims:
        fact = str(c.get("fact_id"))
        if fact not in session or c.get("session") != session[fact]:
            continue  # (the same fact said in another session: its lines count there)
        numbers = [int(n) for n in c.get("lines") or () if str(n).isdigit()]
        if numbers:
            first[fact] = min([*numbers, first.get(fact, min(numbers))])
    return first


def lines_for(mover: dict[str, Any], calendar: Calendar | None) -> dict[str, str]:
    """The shown visit's id → the line, for one mover the door gave; empty when nothing is kept
    that is newer, or when the rows do not read."""
    try:
        visits = [_relation(r) for r in mover.get("visits") or []]
        found = whereabouts.kept_newer(
            visits, str(mover.get("kind") or ""), first_lines(mover.get("claims") or [], visits).get
        )
        if found is None:
            return {}
        shown, kept = found
        place = str((mover.get("places") or {}).get(kept.object_id) or "")
        if not place:
            return {}
        return {shown.id: _plain(kept_newer_words(place, kept, calendar))}
    except (
        KeyError,
        TypeError,
        ValueError,
    ):  # (a row that no longer reads: the page stays as it was)
        return {}


def attach(page: dict[str, Any], found: dict[str, Any]) -> None:
    """Adds `keptNewer` to the shown visit of each mover, in place."""
    door = found.get("calendar")
    calendar = from_door(door) if isinstance(door, dict) and door else None
    words: dict[str, str] = {}
    for mover in found.get("movers") or []:
        words.update(lines_for(mover, calendar))
    for edge in page.get("edges", []):
        for link in edge["links"]:
            if str(link["id"]) in words:
                link["keptNewer"] = words[str(link["id"])]


async def with_kept_newer(
    db: Database, session: Session, ref: str, page: dict[str, Any], *, full: bool
) -> None:
    """Reads the door for this page's connection ids and words each line. Only the DM's own view
    (`full`) asks; the door answers a DM only."""
    if not full:
        return
    ids = sorted({str(link["id"]) for edge in page.get("edges", []) for link in edge["links"]})
    if not ids:
        return
    guild_id, campaign_id = _parse(ref)
    _guild_of(session, guild_id)
    async with db.user(session.user_id, session=session.id_hash) as conn:
        await _scoped(conn, guild_id)
        cur = await conn.execute(
            "SELECT dmbot_web_kept_newer(%s, %s, %s) AS r", (guild_id, campaign_id, ids)
        )
        found = (await cur.fetchone() or {}).get("r")
    if isinstance(found, dict):
        attach(page, found)
