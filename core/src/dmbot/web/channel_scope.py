"""Who can see a campaign's channels, for the website's Settings tab (#3894; the rule is #3891).

Read only here: the campaign's choice ("people" or "everyone"), and for a DM the people added by
hand and who can be offered as one more. The website's role cannot read the campaign tables, so
three small doors give them (`dmbot_web_channel_scope`, `dmbot_web_channel_person_candidates`;
migration 0671). The choice and each add or remove go through the settings queue and are applied by
the bot with the same store calls as Discord's 🔒 Who can see the channels, so the rules cannot
drift. A campaign's transcripts are already limited to its people by `web/transcripts.py`
(`reads_campaign`); this page only shows and changes the choice.

Names and ids only: never a line of a transcript. A campaign is named by `<server>.<campaign>`.
"""

from __future__ import annotations

from typing import Any

from dmbot.db import Database
from dmbot.web.names import _parse
from dmbot.web.recaps import RecapError, _guild_of, _scoped
from dmbot.web.sessions import Session

# What a person shows as when nothing knows their name (Discord's own word is "Someone").
NAMELESS = "Someone"
MAX_BY_HAND = 25  # the list's limit, Discord's (`dm_screen/channel_sync_ui.MAX_BY_HAND`)
SEARCH_MAX = 60  # characters of a search; longer is cut, never refused


def shape(got: dict[str, Any]) -> dict[str, Any]:
    """The door's answer as the page's. Only a DM's has `byHand`; a player gets the choice alone."""
    out: dict[str, Any] = {"visibility": str(got["visibility"])}
    if "byHand" in got:
        out["max"] = MAX_BY_HAND
        out["byHand"] = [
            {"userId": str(p["userId"]), "name": str(p["name"]) or NAMELESS} for p in got["byHand"]
        ]
    return out


async def read_scope(db: Database, session: Session, ref: str) -> dict[str, Any]:
    """The campaign's choice (and, for a DM, the by-hand list). Anyone who may not read the
    campaign's transcripts, and a server the person is not in, is "not found"."""
    guild_id, campaign_id = _parse(ref)
    _guild_of(session, guild_id)
    async with db.user(session.user_id, session=session.id_hash) as conn:
        await _scoped(conn, guild_id)
        cur = await conn.execute(
            "SELECT dmbot_web_channel_scope(%s, %s) AS r", (guild_id, campaign_id)
        )
        found = await cur.fetchone()
    got = found["r"] if found else None
    if got is None:
        raise RecapError("not_found")
    return shape(got)


async def read_candidates(db: Database, session: Session, ref: str, q: str) -> dict[str, Any]:
    """Who a DM can add, searched by name: server members DMbot has seen, not on the list yet, at
    most 25. DM only: anyone else is "not allowed"."""
    guild_id, campaign_id = _parse(ref)
    _guild_of(session, guild_id)
    async with db.user(session.user_id, session=session.id_hash) as conn:
        await _scoped(conn, guild_id)
        cur = await conn.execute(
            "SELECT dmbot_web_channel_person_candidates(%s, %s, %s) AS r",
            (guild_id, campaign_id, q.strip()[:SEARCH_MAX]),
        )
        found = await cur.fetchone()
    got = found["r"] if found else None
    if got is None:
        raise RecapError("not_allowed")
    return {"people": [{"userId": str(p["userId"]), "name": str(p["name"])} for p in got]}
