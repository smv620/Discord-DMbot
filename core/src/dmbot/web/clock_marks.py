"""The DM's marks of the day on the website (#5419, the web half of #5416, fact_times.md 2.4a):
what is marked, worded by core so the page never reads or words a date, and the two actions that
set and clear a mark, level with Discord's 📌 Mark today.

The marks are read through the DM-only clock door (`dmbot_web_game_clock`, migration 0663): a
player, another server's person or a campaign with no clock gets none. Setting and clearing go on
the queue door (migration 0664); the bot runs the store's own `set_mark` / `clear_mark`, which
check again that the sender is a DM, and its refusals come back as sentences. Words and ids only."""

from __future__ import annotations

from typing import Any

from dmbot.db import Database
from dmbot.timebot import mark_phrases, marks
from dmbot.web import relationships
from dmbot.web.names import _parse
from dmbot.web.recaps import RecapError, _guild_of, _scoped
from dmbot.web.sessions import Session

WORDS_MAX = 60  # the form's limit (the queue door's shape check says the same)
CYCLES = ("season", "moon")


async def read(db: Database, session: Session, ref: str) -> dict[str, Any]:
    """`{"marks": [{"cycle": "season" | "moon", "words": "the 10th day of summer"}]}`: the
    campaign's marks, worded. Empty for anyone who is not a DM of the campaign, with no clock, or
    when the stored list no longer reads (never an error: the page just shows none)."""
    guild_id, campaign_id = _parse(ref)
    _guild_of(session, guild_id)
    async with db.user(session.user_id, session=session.id_hash) as conn:
        await _scoped(conn, guild_id)
        cur = await conn.execute(
            "SELECT dmbot_web_game_clock(%s, %s) AS r", (guild_id, campaign_id)
        )
        found = (await cur.fetchone() or {}).get("r")
    text = found.get("marks") if isinstance(found, dict) else None
    return {"marks": worded(text if isinstance(text, str) else "")}


def worded(text: str) -> list[dict[str, str]]:
    """The stored list as the page shows it, one line for each cycle (a season first)."""
    read_back = marks.marks_from_json(text) or []
    out = [{"cycle": m.time.cycle, "words": mark_phrases.words(m.time)} for m in read_back]
    return sorted(out, key=lambda m: CYCLES.index(m["cycle"]))


async def queue_set(db: Database, session: Session, ref: str, body: object) -> str:
    """Mark today: `{"words": <the DM's words, 1 to 60 characters>}`. The id of the answer the
    page polls at `.../web/answers/{id}`. Words DMbot cannot read as a mark come back in the
    answer, in core's own sentence."""
    if not isinstance(body, dict) or not isinstance(body.get("words"), str):
        raise RecapError("bad_action")
    clean = " ".join(str(body["words"]).split())
    if not clean:
        raise RecapError("bad_action")
    if len(clean) > WORDS_MAX:
        raise RecapError("too_long")
    return await relationships._queue(
        db, session, ref, entity=None, action="clock-mark", target="", text=clean, flag=False
    )


async def queue_clear(db: Database, session: Session, ref: str, body: object) -> str:
    """Take a mark away: `{"cycle": "season" | "moon"}`."""
    if not isinstance(body, dict) or body.get("cycle") not in CYCLES:
        raise RecapError("bad_action")
    return await relationships._queue(
        db, session, ref, entity=None, action="clock-mark-clear", target="",
        text=str(body["cycle"]), flag=False,
    )  # fmt: skip
