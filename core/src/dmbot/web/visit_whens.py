"""📅 Change when on a kept visit, on the website (#5408, the web half of #5407, fact_times.md 2.7):
the DM sets the day a visit happened, "as it was learned", "not known" or, for a season or moon
time, "a different one", as Discord's screen does (`ui/visit_when.py`). One database door
(`dmbot_web_visit_whens`, migration 0660) tells a DM, for the connections on a page, which are kept
visits and what their panel offers; a player is given nothing. This module attaches `when` to those
connections and queues the one action through the queue door; the bot runs the store's own
`set_visit_when`, and its refusals come back as the store's words. Ids and words only."""

from __future__ import annotations

import re
from typing import Any

from dmbot.db import Database
from dmbot.memory import place_words, whereabouts
from dmbot.memory import visit_when as vw
from dmbot.web import relationships
from dmbot.web.names import _parse
from dmbot.web.recaps import RecapError, _guild_of, _scoped
from dmbot.web.sessions import Session

WORDS_MAX = 60  # the day box's limit (the door's shape check says the same)
_ID = re.compile(r"^[0-9a-f]{32}$")
CHOICES = (vw.DAY, vw.LEARNED, vw.UNKNOWN, vw.APART)


def attach(page: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    """Adds `when` to each connection of the DM's own page that is a kept visit:
    `{"learned": <the table's learned time is known>, "different": <"A different summer" or "">}`.
    The same test the store makes (`set_visit_when`): a "was last seen in" line of a mover."""
    by_id = {str(r["id"]): r for r in rows}
    for edge in page.get("edges", []):
        for link in edge["links"]:
            row = by_id.get(str(link["id"]))
            if row is None:
                continue
            kind = str(row["kind"])
            if (
                kind == "item"
                or not whereabouts._moves(kind)
                or place_words.slot(str(row["detail"] or ""), kind)[0] != place_words.LAST_SEEN
            ):
                continue
            link["when"] = {
                "learned": bool(row["learned"]),
                "different": vw.different_label(str(row["when_in"] or "")),
            }


async def with_visit_whens(
    db: Database, session: Session, ref: str, page: dict[str, Any], *, full: bool
) -> None:
    """Reads the door for this page's connection ids and marks each kept visit. Only the DM's own
    view (`full`) asks; the door answers a DM only."""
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
            "SELECT dmbot_web_visit_whens(%s, %s, %s) AS r", (guild_id, campaign_id, ids)
        )
        found = await cur.fetchone()
    rows = found["r"] if found is not None and found["r"] is not None else []
    attach(page, rows)


async def queue_set(db: Database, session: Session, ref: str, body: object) -> str:
    """📅 Change when: `{"id": <32 hex>, "choice": "day" | "learned" | "unknown" | "apart",
    "day": <the DM's words, 1 to 60 characters, for "day" only>}`. The id of the answer the page
    polls at `.../web/answers/{id}`."""
    if not isinstance(body, dict):
        raise RecapError("bad_action")
    target, choice, words = body.get("id"), body.get("choice"), body.get("day", "")
    if not isinstance(target, str) or not _ID.fullmatch(target) or choice not in CHOICES:
        raise RecapError("bad_action")
    if not isinstance(words, str):
        raise RecapError("bad_action")
    clean = " ".join(words.split())
    if choice == vw.DAY:
        if not clean:
            raise RecapError("bad_action")
        if len(clean) > WORDS_MAX:
            raise RecapError("too_long")
    elif clean:
        raise RecapError("bad_action")
    return await relationships._queue(
        db, session, ref, entity=None, action="visit-when", target="",
        text=f"{target} {choice} {clean}".strip(), flag=False,
    )  # fmt: skip
