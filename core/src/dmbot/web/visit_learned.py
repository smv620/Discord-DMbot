"""When the table learned a visit, on the website (#5393, the web half of #5362): "learned on Summer
5th, 1201 AR" after a visit's line, in the campaign's calendar words, as Discord's name card says
it (`memory.visit_when.LEARNED_AFTER`). One database door (`dmbot_web_visit_learned`, migration
0662) gives the learned game minute for the connection ids a page draws and the campaign's calendar
setting; this module words the minute and attaches `learned` to each visit link. Nothing is said for
a visit with no learned time (no clock ran, an imported session): never a guess. Words only; the
page never sees a game minute."""

from __future__ import annotations

from typing import Any

from dmbot.db import Database
from dmbot.memory import visit_when as vw
from dmbot.timebot.calendar import Calendar, from_door
from dmbot.web.names import _parse
from dmbot.web.recaps import _guild_of, _scoped
from dmbot.web.sessions import Session


def attach(page: dict[str, Any], found: dict[str, Any]) -> None:
    """Adds `learned` ("learned on Day 5") to each connection of the page the door gave a learned
    time for, in place. A calendar that no longer reads falls back to Day N, never an error."""
    calendar = (
        from_door(found["calendar"]) if isinstance(found.get("calendar"), dict) else Calendar()
    )
    words: dict[str, str] = {}
    for visit in found.get("visits") or []:
        try:
            said = vw.LEARNED_AFTER.format(day=calendar.words(int(visit["learned"])))
        except ValueError:  # (a calendar that no longer reads must never stop a page)
            continue
        words[str(visit["id"])] = said.removeprefix(" · ")
    for edge in page.get("edges", []):
        for link in edge["links"]:
            if str(link["id"]) in words:
                link["learned"] = words[str(link["id"])]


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
