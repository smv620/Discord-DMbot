"""The house rule editor on the website (#3775): add, change and remove one of the campaign's own
house rules, and read back how the change went.

The website's role cannot write the house rule tables, so a change is queued
(`dmbot_web_house_rule_action_add`, migration 0677) and the bot applies it with the same store
calls as Discord's buttons, then runs the same clash check. The page polls `action`. The rules'
words are the DM's own and the queue holds them only until the bot has applied them; the answer
never carries them. Every call here is DM only: anyone else (a player, another campaign's DM) gets
`not_allowed`.
"""

from __future__ import annotations

import re
import time
from typing import Any

from dmbot import progress
from dmbot.db import Database
from dmbot.web.names import _parse
from dmbot.web.recaps import RecapError, _guild_of, _scoped
from dmbot.web.sessions import Session

ACTIONS = ("add", "edit", "remove")
# The limit of rules/house.py (RULE_MAX); web code cannot import it (it pulls in the bot's side),
# so a test keeps this and migration 0677's in step.
RULE_CHARS = 500
NUMBER_MAX = 2**31 - 2  # house.NUMBER_MAX: a rule's number is an INTEGER


def _text(body: dict[str, Any], key: str) -> str:
    value = body.get(key, "")
    if not isinstance(value, str):
        raise RecapError("bad_arg")
    # Postgres text cannot hold a NUL and psycopg cannot send a lone surrogate: refuse, not a 500.
    if "\x00" in value or any(0xD800 <= ord(ch) <= 0xDFFF for ch in value):
        raise RecapError("bad_arg")
    # One line, as the store keeps it, so the length checked is the length kept.
    return " ".join(value.split())


def _number(body: dict[str, Any], key: str) -> int:
    value = body.get(key, 0)
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= NUMBER_MAX:
        raise RecapError("bad_arg")
    return value


def _check(body: object) -> tuple[str, int, int, str, str]:
    """The action, rule number and version, the rule and "instead of" words; or a refusal."""
    if not isinstance(body, dict):
        raise RecapError("bad_arg")
    action = body.get("action")
    if action not in ACTIONS:
        raise RecapError("bad_action")
    rule, instead = _text(body, "rule"), _text(body, "instead")
    number, version = _number(body, "number"), _number(body, "version")
    if action == "remove":
        if rule or instead:
            raise RecapError("bad_arg")
    elif not rule:
        raise RecapError("empty")
    elif len(rule) > RULE_CHARS or len(instead) > RULE_CHARS:
        raise RecapError("too_long")
    if action == "add":
        if number or version:
            raise RecapError("bad_arg")
    elif number < 1 or version < 1:
        raise RecapError("bad_arg")
    return str(action), number, version, rule, instead


async def add(db: Database, session: Session, ref: str, body: object) -> dict[str, Any]:
    """Queue one change; answers `{"id": ...}` to poll. `bad_action`, `bad_arg`, `empty` and
    `too_long` for a shape the door refuses, `too_soon` with ten open at once, `not_allowed` for
    anyone who is not a DM of the campaign."""
    guild_id, campaign_id = _parse(ref)
    _guild_of(session, guild_id)
    action, number, version, rule, instead = _check(body)
    async with db.user(session.user_id, session=session.id_hash) as conn:
        await _scoped(conn, guild_id)
        cur = await conn.execute(
            "SELECT dmbot_web_house_rule_action_add(%s, %s, %s, %s, %s, %s, %s) AS r",
            (guild_id, campaign_id, action, number, version, rule, instead),
        )
        got = (await cur.fetchone() or {}).get("r")
    if got is None:
        raise RecapError("not_allowed")
    if got["status"] != "ok":
        raise RecapError(str(got["status"]))
    return {"id": str(got["id"])}


async def action(
    db: Database, session: Session, ref: str, action_id: str, *, moment: int | None = None
) -> dict[str, Any]:
    """Where one queued change stands: the shared progress shape (stage, how long, when it last
    moved, stalled), the `action`, an `error` word when it failed, and `result`: the rule's
    `number` and `version` as soon as it is saved (so the page can say "Saved" while the check
    runs), then `clashes` (`[{"other": number, "set": name or ""}]`) and `unchecked`. Never the
    words. DM only."""
    guild_id, campaign_id = _parse(ref)
    _guild_of(session, guild_id)
    if not re.fullmatch(r"[0-9a-f]{32}", action_id):
        raise RecapError("not_found")
    async with db.user(session.user_id, session=session.id_hash) as conn:
        await _scoped(conn, guild_id)
        cur = await conn.execute(
            "SELECT dmbot_web_house_rule_action(%s, %s, %s) AS r",
            (guild_id, campaign_id, action_id),
        )
        got = (await cur.fetchone() or {}).get("r")
        if got is None:
            cur = await conn.execute(
                "SELECT 1 FROM campaign_dms WHERE guild_id = %s AND campaign_id = %s"
                " AND user_id = %s",
                (guild_id, campaign_id, session.user_id),
            )
            if await cur.fetchone() is None:
                raise RecapError("not_allowed")
            raise RecapError("not_found")
    when = int(time.time()) if moment is None else moment
    error = str(got["error"])
    shaped = progress.shape(
        str(got["stage"]),
        started_at=int(got["createdAt"]),
        updated_at=int(got["updatedAt"]),
        now=when,
        reason=error or None,
    )
    out: dict[str, Any] = {**shaped, "action": got["action"], "result": dict(got["result"])}
    if error:
        out["error"] = error
    return out


async def can_edit(db: Database, session: Session, ref: str) -> dict[str, Any]:
    """`{"canEdit": true}` for a DM of the campaign; `not_allowed` for anyone else. The page asks
    before it draws any editor, so a player never sees buttons that would be refused. The same
    DM check `action` makes when its door answers nothing."""
    guild_id, campaign_id = _parse(ref)
    _guild_of(session, guild_id)
    async with db.user(session.user_id, session=session.id_hash) as conn:
        await _scoped(conn, guild_id)
        cur = await conn.execute(
            "SELECT 1 FROM campaign_dms WHERE guild_id = %s AND campaign_id = %s AND user_id = %s",
            (guild_id, campaign_id, session.user_id),
        )
        if await cur.fetchone() is None:
            raise RecapError("not_allowed")
    return {"canEdit": True}
