"""The waiting-visit question says when, on the website (#5400, the web half of #5398,
fact_times.md 2.6): "Was Mira in Far Hall on Day 3? The party learned it on Day 5 (session of 15
Nov)", the words of Discord's card. One database door (`dmbot_web_waiting_when`, migration 0666)
gives, for the waiting claim ids a DM's page draws, the reader's time words, whether the table
watched it, the game minute the table learned it (stored at filing, 0665) and the campaign's
calendar. This module words them with the same pure code Discord uses (`read_when`,
`place_words.visit_card`) and attaches `question` to each waiting visit. A claim from before 0665
has no stored minute: it is worded without the day parts, never a guess (Supervisor's ruling on
#5400, option 2 narrowed: Discord may still work an old claim's day out from its lines).
The page never sees a game minute."""

from __future__ import annotations

import datetime as dt
from typing import Any

from dmbot.db import Database
from dmbot.memory import place_words
from dmbot.timebot import when_words
from dmbot.timebot.calendar import Calendar, from_door
from dmbot.web.names import _parse
from dmbot.web.recaps import _guild_of, _scoped
from dmbot.web.sessions import Session


def _day(calendar: Calendar, minute: int) -> str:
    """A game minute's day in the campaign's calendar words; "" when it can't be worded (a
    question must never stop for a calendar)."""
    try:
        return calendar.words(minute)
    except ValueError:
        return ""


def _plain(card: str) -> str:
    """Discord's card without its markdown: the page shows words, not asterisks or the map icon."""
    return card.removeprefix("🗺️ ").replace("**", "")


def _session_words(started_at: Any) -> str:
    """ "session of 15 Nov" (the session's start, UTC), as Discord's card says it; "" for none."""
    if not isinstance(started_at, int) or isinstance(started_at, bool) or started_at <= 0:
        return ""
    day = dt.datetime.fromtimestamp(started_at, dt.timezone.utc)  # noqa: UP017
    return f"session of {day.day} {day:%b}"


def question(claim: dict[str, Any], said: dict[str, Any] | None, calendar: Calendar) -> str:
    """The question for one waiting visit claim, or "" when the claim is no visit (the page then
    keeps its usual line). `said` is the door's row for it (None: nothing known of its time)."""
    obj = str(claim.get("object") or "")
    if not obj or not place_words.is_visit(str(claim.get("relationship") or "")):
        return ""
    said = said or {}
    words = str(said.get("said") or "")
    seen = bool(said.get("seen"))
    learned_minute = said.get("learned")
    learned = (
        _day(calendar, learned_minute)
        if isinstance(learned_minute, int) and not isinstance(learned_minute, bool)
        else ""
    )
    happened: place_words.Happened | None = None
    if words and not seen:
        got = when_words.read_when(words, learned_minute if learned else None, calendar)
        if got.when_from in (when_words.SAID, when_words.WORKED_OUT) and got.earliest is not None:
            day = _day(calendar, got.earliest)
            if day:
                happened = place_words.Happened(got.when_from, day)
        elif got.when_in:
            happened = place_words.Happened(place_words.NAMED, words)
    card = place_words.visit_card(
        str(claim.get("subject") or ""),
        obj,
        str(claim.get("details") or ""),
        _session_words(claim.get("at")),
        seen=seen,
        words=words,
        learned=learned,
        happened=happened,
    )
    return _plain(card)


def attach(page: dict[str, Any], found: dict[str, Any]) -> None:
    """Adds `question` to each waiting visit claim of the page, in place. A calendar that no
    longer reads falls back to Day N, never an error."""
    calendar = (
        from_door(found["calendar"]) if isinstance(found.get("calendar"), dict) else Calendar()
    )
    rows = {str(r["id"]): r for r in found.get("claims") or []}
    for claim in page.get("claims", []):
        asked = question(claim, rows.get(str(claim["id"])), calendar)
        if asked:
            claim["question"] = asked


async def with_waiting_visits(
    db: Database, session: Session, ref: str, page: dict[str, Any]
) -> None:
    """Reads the door for the waiting claims of this page (DM only: the door answers no one else)
    and words each visit's question."""
    # (the list is capped upstream at 200 claims, so the ids stay small)
    ids = sorted(str(c["id"]) for c in page.get("claims", []))
    if not ids:
        return
    guild_id, campaign_id = _parse(ref)
    _guild_of(session, guild_id)
    async with db.user(session.user_id, session=session.id_hash) as conn:
        await _scoped(conn, guild_id)
        cur = await conn.execute(
            "SELECT dmbot_web_waiting_when(%s, %s, %s) AS r", (guild_id, campaign_id, ids)
        )
        found = (await cur.fetchone() or {}).get("r")
    if isinstance(found, dict):
        attach(page, found)
