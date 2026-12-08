"""When the table learned a visit, on the website (#5393, the web half of #5362): "learned on Summer
5th, 1201 AR" after a visit's line, in the campaign's calendar words, as Discord's name card says
it (`memory.visit_when.LEARNED_AFTER`). One database door (`dmbot_web_visit_learned`, migration
0662) gives the learned game minute for the connection ids a page draws and the campaign's calendar
setting; this module words the minute and attaches `learned` to each visit link. Nothing is said for
a visit with no learned time (no clock ran, an imported session): never a guess. Words only; the
page never sees a game minute."""

from __future__ import annotations

import logging
from typing import Any

from dmbot.db import Database
from dmbot.memory import visit_when as vw
from dmbot.timebot.calendar import Calendar, from_door
from dmbot.web.names import _parse
from dmbot.web.recaps import _guild_of, _scoped
from dmbot.web.sessions import Session

log = logging.getLogger(__name__)


def attach(page: dict[str, Any], found: dict[str, Any], *, own: bool = False) -> None:
    """Adds `learned` ("learned on Day 5") to each connection of the page the door gave a learned
    time for, in place. A calendar that no longer reads falls back to Day N, never an error.
    `own` (a character's own times, #5413): a connection whose own moment had no clock loses the
    table's day it carried, as Discord's card shows no day then, never a guess."""
    calendar = (
        from_door(found["calendar"]) if isinstance(found.get("calendar"), dict) else Calendar()
    )
    words: dict[str, str | None] = {}
    for visit in found.get("visits") or []:
        if visit.get("learned") is None:
            if own:
                words[str(visit["id"])] = None
            continue
        try:
            said = vw.LEARNED_AFTER.format(day=calendar.words(int(visit["learned"])))
        except ValueError:  # (a calendar that no longer reads must never stop a page)
            continue
        words[str(visit["id"])] = said.removeprefix(" · ")
    for edge in page.get("edges", []):
        for link in edge["links"]:
            if str(link["id"]) not in words:
                continue
            said_of = words[str(link["id"])]
            if said_of is None:
                link.pop("learned", None)
            else:
                link["learned"] = said_of


async def with_visit_learned(
    db: Database, session: Session, ref: str, page: dict[str, Any]
) -> None:
    """Reads the door for this page's connection ids and words each learned time. The ids are the
    ones the API already shaped for this reader, so a held-back connection is never asked about."""
    ids = sorted({str(link["id"]) for edge in page.get("edges", []) for link in edge["links"]})
    if not ids:
        return
    guild_id, campaign_id = _parse(ref)
    _guild_of(session, guild_id)
    async with db.user(session.user_id, session=session.id_hash) as conn:
        await _scoped(conn, guild_id)
        cur = await conn.execute(
            "SELECT dmbot_web_visit_learned(%s, %s, %s) AS r", (guild_id, campaign_id, ids)
        )
        found = (await cur.fetchone() or {}).get("r")
    if isinstance(found, dict):
        attach(page, found)


async def with_own_learned(
    db: Database, session: Session, ref: str, page: dict[str, Any], *, character: str | None = None
) -> None:
    """Replaces the table's day with the day a character's own moment gave (#5413, the web half of
    #5412): the reader's own characters when `character` is None (a player's page), or the one
    character a DM looks as ("See as..."). A visit the character learned with the table keeps the
    table's day; one whose own moment had no clock loses it. The DM's own view never asks. A failure
    to read leaves the table's day, never an error."""
    ids = sorted({str(link["id"]) for edge in page.get("edges", []) for link in edge["links"]})
    if not ids:
        return
    guild_id, campaign_id = _parse(ref)
    _guild_of(session, guild_id)
    try:
        async with db.user(session.user_id, session=session.id_hash) as conn:
            await _scoped(conn, guild_id)
            cur = await conn.execute(
                "SELECT dmbot_web_own_learned(%s, %s, %s, %s) AS r",
                (guild_id, campaign_id, ids, character),
            )
            found = (await cur.fetchone() or {}).get("r")
    except Exception:
        log.warning("Couldn't read when a character learned a visit", exc_info=True)
        return
    if isinstance(found, dict):
        attach(page, found, own=True)
