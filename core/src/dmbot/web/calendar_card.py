"""The website's 📅 Calendar card (#5464): the campaign's calendar listed (its months, festival
days, leap rule, weekdays and where today falls), worded by core so the page never counts a date.

Any DM or player of the campaign may read it (the players' clock line in the table's chat already
shows the date). It goes through `dmbot_web_calendar_card`, which leaves the minute out while the
party is split, so the lines say the date is hidden instead of showing one group's. Read only: no
AI, nothing is looked up, nothing is stored or logged.
"""

from __future__ import annotations

from typing import Any

from dmbot.db import Database
from dmbot.timebot import calendar as cal
from dmbot.timebot import calendar_setting as setting
from dmbot.web.names import _parse
from dmbot.web.recaps import RecapError, _guild_of, _scoped
from dmbot.web.sessions import Session


def lines_of(found: dict[str, Any]) -> list[str]:
    """The card's lines for what the door gave (`{}` for a campaign with no game clock yet, which
    reads as Day N): the same words as Discord's card (`calendar_setting.reference_lines`)."""
    minute = found.get("minute")
    return setting.reference_lines(
        cal.from_door(found),
        minute if type(minute) is int else None,
        hidden=found.get("split") is True,
    )


async def read(db: Database, session: Session, ref: str) -> dict[str, Any]:
    """`{"lines": [words]}`, or `not_found` for anyone who is not a DM or player of the campaign."""
    guild_id, campaign_id = _parse(ref)
    _guild_of(session, guild_id)
    async with db.user(session.user_id, session=session.id_hash) as conn:
        await _scoped(conn, guild_id)
        cur = await conn.execute(
            "SELECT dmbot_web_calendar_card(%s, %s) AS r", (guild_id, campaign_id)
        )
        found = (await cur.fetchone() or {}).get("r")
    if not isinstance(found, dict):
        raise RecapError("not_found")  # (not in the campaign, or not in the server)
    return {"lines": lines_of(found)}
