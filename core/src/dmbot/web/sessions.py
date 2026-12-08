"""Website sign-in sessions and the OAuth sign-in check (#435).

- The session cookie holds a random token; the database keeps only its SHA-256, so a
  database copy can't be used to sign in.
- The sign-in check (`state`) is signed with WEB_SECRET_KEY, expires in 10 minutes, and
  must match a cookie set on the same browser, so nobody can sign someone else in to
  their own account (login CSRF).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from collections.abc import Iterable
from dataclasses import dataclass

import psycopg

from dmbot.db import Database
from dmbot.web.discord import DiscordGuild, DiscordUser

STATE_SECONDS = 600


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_state(secret: bytes, now: int) -> str:
    nonce = secrets.token_urlsafe(24)
    expires = now + STATE_SECONDS
    mac = hmac.new(secret, f"{nonce}.{expires}".encode(), hashlib.sha256).digest()
    return f"{nonce}.{expires}.{base64.urlsafe_b64encode(mac).decode().rstrip('=')}"


def state_ok(secret: bytes, state: str, cookie: str | None, now: int) -> bool:
    """The state Discord sent back is ours, unexpired, and from this same browser.
    Anything malformed is simply not ok (never an error)."""
    try:
        if not cookie or not hmac.compare_digest(state.encode(), cookie.encode()):
            return False
        nonce, expires_raw, mac = state.split(".")
        expires = int(expires_raw)
        good = hmac.new(secret, f"{nonce}.{expires}".encode(), hashlib.sha256).digest()
        given = base64.urlsafe_b64decode(mac + "=" * (-len(mac) % 4))
    except (ValueError, TypeError, UnicodeError):
        return False
    return hmac.compare_digest(good, given) and now < expires


@dataclass(frozen=True)
class Session:
    id_hash: str  # the cookie's hash: the database holds the website's role to this one
    user_id: int
    display_name: str
    guilds: tuple[DiscordGuild, ...]
    expires_at: int
    created_at: int
    # Started by an email sign-in (#5354): with no remembered servers the page says to sign in
    # with Discord, since an email sign-in has no Discord token to ask for a list.
    by_email: bool = False

    def managed(self, guild_id: int) -> DiscordGuild | None:
        """This server, if the person could add bots to it when they signed in."""
        return next((g for g in self.guilds if g.id == guild_id and g.manage), None)


class AccountMoved(Exception):
    """This Discord account's DMbot account moved to a new Discord account (#1230)."""


class AccountRemoved(Exception):
    """This Discord account was removed from a DMbot account, or belongs to one as an added
    Discord account (#2533). It cannot make a DMbot account of its own."""


async def sign_in(
    db: Database,
    user: DiscordUser,
    guilds: list[DiscordGuild],
    *,
    now: int,
    days: int,
) -> str:
    """Record the person and start a session. Returns the cookie's token."""
    token = secrets.token_urlsafe(32)
    guilds_json = json.dumps(
        [{"id": str(g.id), "name": g.name, "manage": g.manage} for g in guilds]
    )
    async with db.user(user.id) as conn:
        # Two Discord accounts can share one mailbox. Discord's address comes in only when no other
        # account already uses it (email sign-in needs one address per account, #2366); the check
        # takes the per-address lock, held to the end of this transaction, so two sign-ins at once
        # cannot both take it. Otherwise the account keeps the address it has, or none.
        email, keep = user.email, False
        if email:
            taken = await conn.execute("SELECT dmbot_email_taken(%s) AS taken", (email,))
            keep = bool((await taken.fetchone() or {}).get("taken"))
            email = None if keep else email
        try:
            await conn.execute(
                "INSERT INTO web_users (user_id, email, created_at, last_sign_in_at, display_name,"
                " last_guilds, last_guilds_at, last_guilds_user)"
                " VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s)"
                " ON CONFLICT (user_id) DO UPDATE"
                # An address the person chose on the account page outlives Discord sign-ins (#2349).
                " SET email = CASE WHEN web_users.email_chosen_at IS NULL AND NOT %s"
                " THEN EXCLUDED.email ELSE web_users.email END,"
                " last_sign_in_at = EXCLUDED.last_sign_in_at,"
                " display_name = EXCLUDED.display_name,"
                # What an email sign-in will see (#5351): this Discord sign-in's own server list.
                " last_guilds = EXCLUDED.last_guilds, last_guilds_at = EXCLUDED.last_guilds_at,"
                " last_guilds_user = EXCLUDED.last_guilds_user",
                (user.id, email, now, now, user.name, guilds_json, now, user.id, keep),
            )
        except psycopg.errors.RaiseException as exc:
            # The database refuses a new account for an ID that moved away.
            if exc.diag.message_hint == "account_moved":
                raise AccountMoved from exc
            if exc.diag.message_hint in ("account_removed", "account_linked"):
                raise AccountRemoved from exc
            raise
        await conn.execute(
            "INSERT INTO web_sessions (id_hash, user_id, created_at, expires_at, guilds,"
            " display_name) VALUES (%s, %s, %s, %s, %s::jsonb, %s)",
            (hash_token(token), user.id, now, now + days * 86400, guilds_json, user.name),
        )
    return token


def unmanaged(remembered: object) -> list[dict[str, object]]:
    """The remembered server list as an email session keeps it: ids and names, none manageable
    (#5351). Pure; anything that is not a list of servers gives an empty list."""
    if not isinstance(remembered, list):
        return []
    return [
        {"id": str(g["id"]), "name": str(g["name"]), "manage": False}
        for g in remembered
        if isinstance(g, dict) and "name" in g and str(g.get("id", "")).isdigit()
    ]


def email_session_servers(
    remembered: object, taken_at: object, *, now: int, days: int
) -> tuple[list[dict[str, object]], int]:
    """The servers an email session gets and when it ends (#5351; pure). The remembered list is used
    only while it is younger than one session length; the session then ends no later than that
    Discord session would have. An older list, or none, gives no servers and a normal expiry."""
    length = days * 86400
    if not isinstance(taken_at, int) or isinstance(taken_at, bool) or now - taken_at >= length:
        return [], now + length
    return unmanaged(remembered), min(now + length, taken_at + length)


async def sign_in_by_email(db: Database, user_id: int, *, now: int, days: int) -> str:
    """Start a session for a person who proved they own their account's email (#1231). Same
    cookie, same length as a Discord sign-in. There is no Discord token here, so the session
    has no server list of its own, so it takes the one from their last Discord sign-in, with
    `manage` turned off (#5351): they can open their campaigns, but adding DMbot to a server and
    anything a server manager does needs a Discord sign-in. The list never outlives a Discord
    session: it is copied only while it is younger than one session length, and the email session
    ends when that Discord session would have, so someone removed from a server cannot keep it
    through repeated email sign-ins. With no recent Discord sign-in the list is empty. The name is
    the one they last signed in with."""
    token = secrets.token_urlsafe(32)
    async with db.user(user_id) as conn:
        cur = await conn.execute(
            "UPDATE web_users SET last_sign_in_at = %s WHERE user_id = %s"
            " RETURNING display_name, last_guilds, last_guilds_at, last_guilds_user",
            (now, user_id),
        )
        row = await cur.fetchone()
        if row is None:
            raise LookupError("no such account")
        # (a list taken by another Discord account, as after an account move, is not this person's)
        taken_at = row["last_guilds_at"] if row["last_guilds_user"] == user_id else None
        servers, expires_at = email_session_servers(
            row["last_guilds"], taken_at, now=now, days=days
        )
        await conn.execute(
            "INSERT INTO web_sessions (id_hash, user_id, created_at, expires_at, guilds,"
            " display_name, by_email) VALUES (%s, %s, %s, %s, %s::jsonb, %s, true)",
            (
                hash_token(token),
                user_id,
                now,
                expires_at,
                json.dumps(servers),
                row["display_name"] or "",
            ),
        )
    return token


async def find(db: Database, token: str, *, now: int) -> Session | None:
    """The unexpired session for this cookie, or None. (The database also hides expired
    sessions by its own clock; this checks the API's clock too.)"""
    id_hash = hash_token(token)
    async with db.session(id_hash) as conn:
        cur = await conn.execute(
            "SELECT user_id, display_name, guilds, expires_at, created_at, by_email"
            " FROM web_sessions WHERE id_hash = %s",
            (id_hash,),
        )
        row = await cur.fetchone()
    if row is None or row["expires_at"] <= now:
        return None
    guilds = tuple(
        DiscordGuild(id=int(g["id"]), name=str(g["name"]), manage=bool(g["manage"]))
        for g in row["guilds"]
    )
    return Session(
        id_hash=id_hash,
        user_id=row["user_id"],
        display_name=row["display_name"],
        guilds=guilds,
        expires_at=row["expires_at"],
        created_at=row["created_at"],
        by_email=bool(row["by_email"]),
    )


async def display_names(db: Database, user_ids: Iterable[int], *, now: int) -> dict[int, str]:
    """The name each of these people signed in with, for the admin page's list. Each is
    read through that person's own scope (never a wider one), only the newest unexpired
    session's name, and only for the ids asked for. Sessions are all that keep a name, so
    someone who hasn't signed in for the session's length has none: callers show the id.

    One transaction per id, so it's for a list that stays small (the admin page's)."""
    names: dict[int, str] = {}
    for user_id in dict.fromkeys(user_ids):
        async with db.user(user_id) as conn:
            cur = await conn.execute(
                "SELECT display_name FROM web_sessions"
                " WHERE user_id = %s AND expires_at > %s AND display_name <> ''"
                " ORDER BY created_at DESC LIMIT 1",
                # user_id twice over: row-level security already limits this to the
                # person, but a missing policy mustn't put someone else's name by an id.
                (user_id, now),
            )
            row = await cur.fetchone()
        if row is not None:
            names[user_id] = row["display_name"]
    return names


async def sign_out(db: Database, user_id: int, token: str) -> None:
    async with db.user(user_id) as conn:
        await conn.execute("DELETE FROM web_sessions WHERE id_hash = %s", (hash_token(token),))


async def sign_out_everywhere(db: Database, user_id: int) -> int:
    """End every sign-in this person has, on every computer and phone (#1163). Returns how many
    there were. Held to the person's own rows by the website role's row-level security, as
    sign_out is: nobody else's session can be touched."""
    async with db.user(user_id) as conn:
        cur = await conn.execute("DELETE FROM web_sessions WHERE user_id = %s", (user_id,))
        return cur.rowcount


async def delete_expired(db: Database, *, now: int) -> int:
    """Remove expired sessions. Returns how many. Expired by the API's clock here, and the
    database's row-level security only lets the sweep see rows expired by its own clock."""
    async with db.cleanup() as conn:
        cur = await conn.execute("DELETE FROM web_sessions WHERE expires_at <= %s", (now,))
        return cur.rowcount
