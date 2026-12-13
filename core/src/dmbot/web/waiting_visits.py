"""The waiting-visit question says when, on the website (#5400, the web half of #5398,
fact_times.md 2.6): "Was Mira in Far Hall on Day 3? The party learned it on Day 5 (session of 15
Nov)", the words of Discord's card. One database door (`dmbot_web_waiting_when`, migrations 0666
and 0667) gives, for the waiting claim ids a DM's page draws, the reader's time words, whether the
table watched it, the game minute the table learned it (stored at filing, 0665), the campaign's
calendar and the DM's marks (#5431). This module words them with the same pure code Discord uses
(`place_words.happened_of`, `place_words.visit_card`) and attaches `question` to each waiting
visit. A claim from before 0665 has no stored minute: it is worded without the day parts, never a
guess (Supervisor's ruling on #5400, option 2 narrowed: Discord may still work an old claim's day
out from its lines). The page never sees a game minute."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from typing import Any

from dmbot.db import Database
from dmbot.memory import place_words
from dmbot.timebot.calendar import Calendar, from_door
from dmbot.timebot.marks import Mark, marks_from_json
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


def question(
    claim: dict[str, Any],
    said: dict[str, Any] | None,
    calendar: Calendar,
    marks: Sequence[Mark] = (),
) -> str:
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
    # (the one rule Discord's card uses too, with the DM's marks, #5431)
    # (the minute itself, as Discord's card passes it: one rule, whether or not its day words)
    minute = (
        learned_minute
        if isinstance(learned_minute, int) and not isinstance(learned_minute, bool)
        else None
    )
    happened = place_words.happened_of(words, seen, minute, calendar, marks)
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


def backstory_question(row: dict[str, Any]) -> str:
    """The question for one backstory connection that is a visit (#4585, the web half of #4569):
    whether it happened, naming the file it came from ("in Bram's backstory"), as Discord's card
    asks it; "" when it is no visit (the page then keeps its usual line). It needs no door of its
    own: the waiting list's rows already carry the names, the detail and the upload's label. A
    visit is never asked as where someone is now (#4530)."""
    subject, place = str(row.get("subject") or ""), str(row.get("object") or "")
    if not subject or not place:
        return ""
    if row.get("predicate") != "located_in" or not place_words.is_visit(
        str(row.get("detail") or "")
    ):
        return ""
    upload = str(row.get("upload") or "")
    # (the page shows plain words, so the names go in as they are and the marks come off)
    when = f"in {upload}" if upload else ""
    # (the text's own words for when, checked against its quote when the row was queued, #5517)
    said = str(row.get("whenSaid") or "")
    if said:
        return _plain(place_words.said_visit_question(subject, place, said, when))
    return _plain(place_words.visit_question(subject, place, "", when))


def attach(page: dict[str, Any], found: dict[str, Any]) -> None:
    """Adds `question` to each waiting visit claim of the page, in place. A calendar that no
    longer reads falls back to Day N, never an error."""
    door = found.get("calendar")
    calendar = from_door(door) if isinstance(door, dict) else Calendar()
    # (the DM's marks beside the setting, 0667, #5431: a value that no longer reads is no marks)
    stored = door.get("marks") if isinstance(door, dict) else None
    marks = marks_from_json(stored if isinstance(stored, str) else "") or []
    rows = {str(r["id"]): r for r in found.get("claims") or []}
    for claim in page.get("claims", []):
        asked = question(claim, rows.get(str(claim["id"])), calendar, marks)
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
