"""The names a recap asks the DM to check, answered on its page (#2113).

The list comes from a database door (`dmbot_recap_names_read`): the recap's waiting suggestions,
the known names one can be said to be, and never a secret name. An answer is queued by another
door (`dmbot_name_answer_add`) for the bot, which applies it through the same MemoryStore paths as
Discord's 📝 Check new names (`recaps.name_answers`), so an answer on either answers both. The
website has no right on the memory tables; both doors check the caller is a DM of the campaign.
The DM's words (a spelling, a note) are held in the answer row for an hour at most and never
logged.
"""

from __future__ import annotations

from typing import Any

from dmbot.consent import TERMS_VERSION
from dmbot.db import Database
from dmbot.memory import name_reader, name_words
from dmbot.memory.models import NAME_MAX, MemoryRuleError, lookup_key
from dmbot.memory.name_longer import MAX_OFFERED, longer_names
from dmbot.memory.name_words import SPELLED_OUT
from dmbot.memory.places import LINE_CHARS, cut, find_in, trimmed
from dmbot.memory.scan import card_sound_keys, near_match_in
from dmbot.names import not_names
from dmbot.recaps import name_answers
from dmbot.recaps.notify import job_ref, parse_ref
from dmbot.web import name_found, name_groups, players_lines, recaps, relationships, scenes
from dmbot.web.names import _parse
from dmbot.web.recaps import RecapError
from dmbot.web.sessions import Session

ACTIONS = (
    "confirm", "same", "respell", "not_a_name", "explain", "change_words",
    "split", "join_group", "make_group", "undo",
)  # fmt: skip
SPELLING_MAX = 80  # as the database's door and MemoryStore.rename_entity
NOTE_MAX = name_answers.NOTE_MAX
ID_LENGTH = 32
GROUP_NAME_MAX = 120  # as the database's door: the same limits as any name


def _entity_id(value: object) -> str:
    if (
        not isinstance(value, str)
        or len(value) != ID_LENGTH
        or not set(value) <= set("0123456789abcdef")
    ):
        raise RecapError("not_found")
    return value


async def _recap_or_other(conn: Any, ref: str, session: Session) -> tuple[int, str, int]:
    """(server, campaign, session time) of a recap's names list, or of the campaign's "other new
    names" (#5186): the names no recap linked, kept at session 0, which has no recap row to find.
    The doors that follow check the DM and the link; anyone outside the server gets "not found"."""
    parsed = parse_ref(ref)
    if parsed is not None and parsed[2] == 0:
        gid, cid, _zero = parsed
        recaps._guild_of(session, gid)
        await recaps._scoped(conn, gid)
        return gid, cid, 0
    gid, cid, at, _row = await recaps._one(conn, ref, session, marks=False)
    return gid, cid, at


async def read_campaign_checks(db: Database, session: Session, ref: str) -> dict[str, Any]:
    """The recaps of one campaign with names waiting to be checked (#3438), oldest session first:
    `{recaps: [{ref, at, count}]}`, ids, session times and counts only (the count is an upper bound:
    `read_checks` also hides old pronouns, which the database cannot). The Questions page opens
    each recap's own list (`read_checks`), so the card and its answers are the recap page's. Only a
    DM of the campaign; anyone else gets "not found"."""
    guild_id, campaign_id = _parse(ref)
    recaps._guild_of(session, guild_id)
    async with db.user(session.user_id, session=session.id_hash) as conn:
        await recaps._scoped(conn, guild_id)
        cur = await conn.execute(
            "SELECT dmbot_campaign_name_checks(%s, %s) AS r", (guild_id, campaign_id)
        )
        found = (await cur.fetchone() or {}).get("r")
    if found is None:
        raise RecapError("not_found")
    listed = [
        {
            "ref": job_ref(guild_id, campaign_id, int(r["at"])),
            "at": int(r["at"]),
            "count": int(r["count"]),
            "other": int(r["at"]) == 0,  # the names no recap linked (#5186)
        }
        for r in found
    ]
    listed.sort(key=lambda r: (r["other"], r["at"]))  # (the recaps in order, "other" last)
    return {"recaps": listed}


async def read_checks(
    db: Database, session: Session, ref: str, *, outside_engine: str | None = None
) -> dict[str, Any]:
    """The recap's names to check, the known names to pick from, and the kinds. Only a DM of the
    campaign; anyone else gets "not found"."""
    async with db.user(session.user_id, session=session.id_hash) as conn:
        gid, cid, at = await _recap_or_other(conn, ref, session)
        cur = await conn.execute("SELECT dmbot_recap_names_read(%s, %s, %s) AS r", (gid, cid, at))
        got = (await cur.fetchone() or {}).get("r")
        if got is not None:
            cur = await conn.execute(
                "SELECT dmbot_recap_name_places(%s, %s, %s) AS r", (gid, cid, at)
            )
            found = (await cur.fetchone() or {}).get("r") or {}
        if got is None:
            raise RecapError("not_found")
        # Suggestions made before pronouns were kept out ("We", "I'll") are still stored: they are
        # not shown (#2358), by the same rule as Discord's lists (`hidden_old_pronoun`): only a
        # pronoun the database marks as made before the gate. The marker is not passed on.
        waiting = [
            _with_places(
                _with_longer_names({k: v for k, v in n.items() if k != "old"}),
                found.get(n["id"]),
            )
            for n in got["names"]
            if not (n.get("old") and not_names.is_not_name(str(n.get("name", ""))))
        ]
        for card in waiting:  # (in this same read, so every door answers from one moment)
            await _with_groups(conn, gid, cid, card)
            await _with_sounds_like(conn, gid, cid, card)
        # What made each name a name (#5144): how it was heard, DMbot's guess, the line.
        cur = await conn.execute(
            "SELECT dmbot_recap_name_found(%s, %s, %s, %s, %s) AS r",
            (gid, cid, at, TERMS_VERSION, outside_engine),
        )
        found_rows = (await cur.fetchone() or {}).get("r") or {}
        name_found.attach(waiting, found_rows)
        # The scene kept for each waiting name (#3644): the DM's alone, through the DM-only door.
        await scenes.attach(conn, gid, cid, waiting)
        # The players' line a shared lore upload filled in (#3833): the DM's alone, as above.
        await players_lines.attach(conn, gid, cid, waiting)
        # Last, so a failed read can only cost this one key (the transaction is not used again).
        await _with_rules_words(conn, gid, cid, waiting, found_rows)
    return {"names": waiting, "known": got["known"], "kinds": name_answers.kinds()}


async def _with_rules_words(
    conn: Any, gid: int, cid: str, waiting: list[dict[str, Any]], found: dict[str, Any]
) -> None:
    """`rulesWord: true` on a waiting name that is a rules word the session used like a name
    (#5220, #5240), so the card can say why DMbot asks about a word it otherwise leaves out, as
    Discord's card does (`ui.names`, #5214 part 2a). All three must hold: the reader found it
    (introduced, addressed, a place or spoken of: never a scan's guess), it is not singled out, and
    `name_reader.rules_word` says so for the campaign's rulesets. The key is absent otherwise, and
    when the lookup fails: a card without it is today's card."""
    reader_ones = [
        (card, raw)
        for card in waiting
        if isinstance(raw := found.get(str(card.get("id"))), dict)
        and raw.get("how") in name_reader.WHYS
        and raw.get("how") != name_reader.SINGLED_OUT
    ]
    if not reader_ones:
        return
    try:
        cur = await conn.execute(
            "SELECT target_ruleset, fallback_ruleset FROM campaigns"
            " WHERE guild_id = %s AND id = %s",
            (gid, cid),
        )
        mine = await cur.fetchone()
        if mine is None:
            return
        rules = (str(mine["target_ruleset"]), str(mine["fallback_ruleset"]))
        for card, raw in reader_ones:
            if name_reader.rules_word(str(card.get("name", "")), str(raw.get("type", "")), rules):
                card["rulesWord"] = True
    except Exception:
        for card, _raw in reader_ones:
            card.pop("rulesWord", None)  # (all or none: never half a read)


async def _with_sounds_like(conn: Any, gid: int, cid: str, card: dict[str, Any]) -> None:
    """The known name this waiting one sounds like, as Discord's card says it ("Sounds like X. The
    same, or new?", #5215): worked out now, with the card's own code (`card_sound_keys`, then the
    door's rows, then `near_match_in`), never stored, so a known name renamed, made secret or merged
    since is read as it is. `spelled`: someone spelled it out at the table, which Discord words as
    "Same name, spelled …". `soundsLike` is null when there is no one clear match. The DM only (the
    door answers nobody else); a name that cannot be read just has none."""
    name = str(card.get("name", ""))
    card["soundsLike"] = None
    codes = list(card_sound_keys(name))
    if not codes:
        return
    try:
        cur = await conn.execute(
            "SELECT dmbot_web_sound_alikes(%s, %s, %s) AS r", (gid, cid, codes)
        )
        rows = (await cur.fetchone() or {}).get("r")
    except Exception:
        return  # (a card without it is today's card)
    if not isinstance(rows, list):
        return
    own = str(card.get("id"))
    found = near_match_in(
        name,
        ((r["id"], r["text"], r["name"]) for r in rows if isinstance(r, dict) and r["id"] != own),
    )
    if found is not None:
        card["soundsLike"] = {
            "id": found.entity_id,
            "name": found.name,
            "spelled": str(card.get("note", "")).startswith(SPELLED_OUT),
        }


async def _with_groups(conn: Any, gid: int, cid: str, card: dict[str, Any]) -> None:
    """Whether the waiting name is a list the DM could split (#3406), and the known groups it may
    be (Discord's "Yes, that group"). The parts are worked out with the store's own `split_list`,
    the groups from the few facts the door gives for those parts, by the store's own rule
    (`name_groups`), so the page offers what Discord offers. A name that is not a list gets
    neither key and the page shows neither button."""
    parts = name_groups.parts_of(str(card.get("name", "")))
    if not parts:
        return
    try:
        keys = [lookup_key(p) for p in parts]
    except MemoryRuleError:
        return  # a part too long to be a name: the card is shown as it was
    cur = await conn.execute("SELECT dmbot_name_group_info(%s, %s, %s) AS r", (gid, cid, keys))
    info = (await cur.fetchone() or {}).get("r") or {}
    card["isList"] = True
    card["groups"] = [
        {
            "id": h.group_id,
            "name": h.group_name,
            "members": list(h.members),
            "others": list(h.others),
        }
        for h in name_groups.hints_for(parts, info)
    ]


def _with_longer_names(card: dict[str, Any]) -> dict[str, Any]:
    """The likely longer names for one waiting name (#2593), worked out now from the lines that say
    it, which the door gives only for people who agree at this moment (so a speaker who stops being
    recorded drops out at once, and nothing of their words is kept). The lines are not passed on."""
    lines = [str(x) for x in card.pop("lines", [])]
    name = str(card.get("name", ""))
    quotes = []
    for said in lines:
        said = " ".join(said.split())
        found = find_in(said, [name])
        if found:
            before, heard, after = cut(said, found[0], found[1], 120)
            quotes.append(f"{before}**{heard}**{after}")
    card["longerNames"] = longer_names(quotes, name)[:MAX_OFFERED]
    return card


SOMEONE = "Someone"  # as Discord's card: a speaker whose name was not kept


def _with_places(card: dict[str, Any], found: dict[str, Any] | None) -> dict[str, Any]:
    """Where the name was said (#2403): the door's windows made ready for the page. The door only
    marks which lines' speakers agree now; a line of someone who does not is `{"removed": true}`
    with no speaker, time or words, and a window with nothing left to show says so with no lines.
    The words are drawn from this answer only: nothing is kept, cached or logged."""
    if not found or not (found.get("windows") or found.get("more")):
        return card  # nothing said anywhere: the card is as before, and the page shows no places
    name = str(card.get("name", ""))
    places: list[dict[str, Any]] = []
    for window in found.get("windows", []):
        lines: list[dict[str, Any]] = []
        started = int(window.get("startedAt") or 0) * 1000
        for line in window.get("lines", []):
            if not line.get("agreed"):
                lines.append({"removed": True})
                continue
            said = " ".join(str(line.get("text", "")).split())
            spot = find_in(said, [name]) if line.get("hit") else None
            if spot:
                before, heard, after = cut(said, spot[0], spot[1], LINE_CHARS)
                said = f"{before}{heard}{after}"
            else:
                said = trimmed(said, LINE_CHARS)
            lines.append(
                {
                    "speaker": str(line.get("name") or SOMEONE),
                    "at": max(0, (int(line.get("ms") or 0) - started) // 1000),
                    "text": said,
                }
            )
        shown = any(not x.get("removed") for x in lines)
        places.append(
            {"session": int(window["session"]), "available": shown, "lines": lines if shown else []}
        )
    card["places"] = places
    card["morePlaces"] = int(found.get("more", 0))
    return card


async def answer(
    db: Database, session: Session, ref: str, entity_id: object, body: object
) -> dict[str, Any]:
    """Queue one answer for the bot. The words are checked here for the page's sake and again by
    the door and the bot; nothing about the recap changes."""
    ent = _entity_id(entity_id)
    if not isinstance(body, dict):
        raise RecapError("bad_action")
    action = body.get("action")
    if action not in ACTIONS:
        raise RecapError("bad_action")
    kind = _text(body.get("kind")) if action == "confirm" else ""
    if kind and kind not in {k["key"] for k in name_answers.kinds()}:
        raise RecapError("bad_text")  # not one of the kinds the page offers
    target = _known_id(body.get("known")) if action == "same" else ""
    text = ""
    if action in ("respell", "explain"):
        text = _text(body.get("text"))
        if not text or len(text) > (SPELLING_MAX if action == "respell" else NOTE_MAX):
            raise RecapError("bad_text")
    if action == "confirm" and not kind:
        raise RecapError("bad_text")
    if action == "change_words":
        # ✏️ Change the words (#2593): the whole name, and how it was heard when one of the longer
        # names was picked (carried in the door's target). The page's words for each refusal.
        text = _text(body.get("words"))
        target = _text(body.get("heard"))
        if not text:
            raise RecapError("empty")
        if len(text) > NAME_MAX or len(target) > NAME_MAX:
            raise RecapError("too_long")
    if action == "join_group":
        target = _known_id(body.get("group"))  # a group's id, 32 hex; the door checks it is one
    if action == "make_group":
        text = _text(body.get("name"))
        if not text or len(text) > GROUP_NAME_MAX:
            raise RecapError("bad_text")
    if action == "undo":
        batch = body.get("batch")  # the batch the earlier answer returned (digits for the door)
        if not isinstance(batch, int) or isinstance(batch, bool) or not 1 <= batch < 10**18:
            raise RecapError("bad_text")
        target = str(batch)
    async with db.user(session.user_id, session=session.id_hash) as conn:
        gid, cid, at = await _recap_or_other(conn, ref, session)
        cur = await conn.execute(
            "SELECT dmbot_name_answer_add(%s, %s, %s, %s, %s, %s, %s, %s) AS r",
            (gid, cid, at, ent, action, kind, target, text),
        )
        got = (await cur.fetchone() or {}).get("r")
    if got is None:
        raise RecapError("not_found")  # not a DM: nothing is said about the recap
    if got["status"] != "ok":
        raise RecapError(got["status"])
    return {"answerId": got["id"]}


def _known_id(value: object) -> str:
    try:
        return _entity_id(value)
    except RecapError:
        raise RecapError("bad_target") from None


def _text(value: object) -> str:
    if value is None:
        return ""
    if not isinstance(value, str) or any(
        ord(c) < 32 or ord(c) == 127 for c in value if c not in " \t\n"
    ):
        raise RecapError("bad_text")
    return " ".join(value.split())


async def read_answer(
    db: Database, session: Session, ref: str, entity_id: object
) -> dict[str, Any]:
    """The bot's word on the last answer to one of the recap's names (#3406): `state`, `note` (the
    bot's plain words and counts), `error` (its fixed refusal word, or null) and `batch` (to take
    it back by). "Not found" when the name has no answer on record, which the page reads as done:
    an answer that finished is deleted, and so is one that was undone."""
    ent = _entity_id(entity_id)
    async with db.user(session.user_id, session=session.id_hash) as conn:
        gid, cid, at = await _recap_or_other(conn, ref, session)
        cur = await conn.execute(
            "SELECT dmbot_name_answer_read(%s, %s, %s, %s) AS r", (gid, cid, at, ent)
        )
        got = (await cur.fetchone() or {}).get("r")
    if got is None:
        raise RecapError("not_found")
    out = {
        "state": str(got["state"]),
        "note": str(got["note"]),
        "error": str(got["error"]) or None,
        "batch": got["batch"],
    }
    kept = name_answers.read_yes_note(out["note"])
    if kept is not None:
        # A yes that made rules (#5144): Discord's reply as plain text, which heard spellings now
        # read as the name, and whether this session's transcript was fixed ("fixed", "later" or
        # "failed"); the batch is what the page's Undo sends.
        fixed, kind, name, rules = kept
        out.update(
            note=name_words.rules_note(name, kind, rules, fixed),
            rules=rules,
            fixed=fixed,
        )
    return out


async def queue_more_names(db: Database, session: Session, ref: str) -> str:
    """📝 More names (#5081): the id of the answer the page polls at `.../web/answers/{id}`. The
    queue door checks the caller is a DM of the campaign; the bot checks again and makes the names
    to check as Discord's button does."""
    return await relationships._queue(
        db, session, ref, entity=None, action="names-more", target="", text="", flag=False
    )
