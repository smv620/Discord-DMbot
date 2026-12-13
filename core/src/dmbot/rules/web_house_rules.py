"""The bot's side of the website's house rule editor (#3775): a DM's add, change or remove,
applied here.

The website has no right on the house rule tables, so a choice is queued as a row in
`web_house_rule_actions` (migration 0677). This module claims the rows one at a time for a server,
in the order made, and applies each with the same `HouseRuleStore` calls as Discord's buttons
(`AddForm`, `EditForm`, `ConfirmRemove` in `ui/house_rules.py`): the DM check, the 200-rule cap, the
length limits and "someone changed it meanwhile" (`unchanged_since`) are the store's, so the website
cannot do what Discord cannot.

After an add or a change the bot runs the very clash check Discord runs (`Host.look`, which is
`ui.house_conflicts.look`: one function, no second path) and writes which of the campaign's other
rules the new words may clash with, as numbers (a rule's number is its own for good, see
`rules/house.py`) and a followed set's name. Unlike Discord, which asks before it saves, the website
saves first and asks after (Supervisor's ruling on #3775); a check that fails or finds nothing
never fails the save (`unchecked`, or no clashes).

The words are the DM's own and may name secrets: the queue blanks them in the statement that ends
the row, whichever way it ends, and sweeps what nobody took. Only the action name and the outcome
word are ever logged, never the words or who asked.

A retake after a slow try must not save twice: the moment the store call returns, its rule number
and version are written to the row (`result`), and a retake that finds them goes straight to the
check. (A worker that dies in the instant between the store call and that write could still add a
rule twice. An edit retaken in that instant is refused as `changed`, because its version is stale,
although it was saved; the DM's list shows the new words, so the page's "changed meanwhile" line is
a harmless extra check. A removal retaken then finds the rule gone, which counts as done.)
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import Any, Protocol

from dmbot.campaigns import Campaign
from dmbot.db import Database
from dmbot.rules import house
from dmbot.rules.conflicts import Checked
from dmbot.rules.house import HouseRuleError

log = logging.getLogger(__name__)

RETAKE_AFTER_S = 600  # a claim quiet this long belongs to a bot that stopped (as in 0677's doors)
NOT_TAKEN_AFTER_S = 1800  # nobody took it in half an hour: it ends as `not_taken`
KEEP_FOR_S = 86400  # nothing stays longer than a day
MAX_CLASHES = 20  # the result is a small summary; the page asks about the first ones
SET_NAME_CHARS = (
    40  # a followed set's name, cut so 20 of them stay far under the column's 4,000 bytes
)

ADD, EDIT, REMOVE = "add", "edit", "remove"
SAVING, CHECKING = "saving_rule", "checking_rule"

# Why a choice failed: one word each, which the page keys its plain sentence by. Discord's own
# sentence is the store's message; the page words are its own.
FULL = "full"  # 200 rules already
GONE = "gone"  # the rule is not there (or is not one of the campaign's own)
CHANGED = "changed"  # another DM changed it while the DM was looking
EMPTY = "empty"
TOO_LONG = "too_long"
NOT_A_DM = "not_a_dm"
FAILED = "failed"  # anything else, a bug included: the row must never stay "working" for it


@dataclass(frozen=True, slots=True)
class Claim:
    """A choice the bot holds. `claimed_at` (milliseconds) is the claim: only the worker that holds
    the current one may write. `rule` and `instead` are the DM's own words."""

    id: str
    campaign_id: str
    user_id: int
    action: str
    number: int
    version: int
    rule: str
    instead: str
    result: dict[str, Any]  # what an earlier try already saved (a retake)
    claimed_at: int


class Host(Protocol):
    """What applying a choice needs from the running bot, so tests can stand in for it."""

    house_rules: Any  # the HouseRuleStore

    async def get_campaign(self, guild_id: int, campaign_id: str) -> Campaign | None: ...

    async def house_rule_look(
        self, campaign: Campaign, words: str, skip: Collection[int]
    ) -> Checked:
        """Discord's clash check (`ui.house_conflicts.look`) on one new rule's words; `skip` is
        the own rule being changed, which is not compared with itself."""
        ...


class ActionQueue:
    def __init__(self, db: Database, clock: Callable[[], float] = time.time) -> None:
        self._db = db
        self._now = clock

    async def sweep(self, guild_id: int) -> None:
        """What the website's doors also do, so a DM's words never wait on a DM who did not come
        back and a queued rule is never applied hours late."""
        now = int(self._now())
        async with self._db.guild(guild_id) as conn:
            await conn.execute(
                "DELETE FROM web_house_rule_actions WHERE guild_id = %s AND created_at < %s",
                (guild_id, now - KEEP_FOR_S),
            )
            await conn.execute(
                "UPDATE web_house_rule_actions SET rule = '', instead = ''"
                " WHERE guild_id = %s AND state IN ('done', 'failed')"
                " AND (rule <> '' OR instead <> '')",
                (guild_id,),
            )
            await conn.execute(
                "UPDATE web_house_rule_actions SET state = 'waiting', stage = 'waiting',"
                " claimed_at = 0, updated_at = %s"
                " WHERE guild_id = %s AND state = 'working' AND updated_at < %s",
                (now, guild_id, now - RETAKE_AFTER_S),
            )
            await conn.execute(
                "UPDATE web_house_rule_actions SET state = 'failed', stage = 'failed',"
                " error = 'not_taken', rule = '', instead = '', updated_at = %s"
                " WHERE guild_id = %s AND state = 'waiting' AND updated_at < %s",
                (now, guild_id, now - NOT_TAKEN_AFTER_S),
            )

    async def claim_next(self, guild_id: int) -> Claim | None:
        """The oldest waiting choice of this server, marked as being worked on."""
        now = self._now()
        claimed = int(now * 1000)  # milliseconds, so two claims of one row never match
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "UPDATE web_house_rule_actions SET state = 'working',"
                " stage = CASE WHEN result->'number' IS NULL THEN 'saving_rule'"
                " ELSE 'checking_rule' END, claimed_at = %s, updated_at = %s"
                " WHERE (guild_id, id) = (SELECT guild_id, id"
                " FROM web_house_rule_actions WHERE guild_id = %s AND state = 'waiting'"
                " ORDER BY seq LIMIT 1 FOR UPDATE SKIP LOCKED)"
                " RETURNING id, campaign_id, user_id, action, number, version, rule, instead,"
                " result",
                (claimed, int(now), guild_id),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        got = row["result"]
        if isinstance(got, str):  # (a driver that hands JSONB back as text)
            got = json.loads(got)
        return Claim(
            row["id"],
            row["campaign_id"],
            int(row["user_id"]),
            row["action"],
            int(row["number"]),
            int(row["version"]),
            row["rule"],
            row["instead"],
            dict(got or {}),
            claimed,
        )

    async def hold(self, guild_id: int, claim: Claim) -> bool:
        """Still the holder of the claim? Asked just before anything is changed, so a row that was
        put back and taken by another worker is never applied twice."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "UPDATE web_house_rule_actions SET updated_at = %s"
                " WHERE guild_id = %s AND id = %s AND state = 'working' AND claimed_at = %s",
                (int(self._now()), guild_id, claim.id, claim.claimed_at),
            )
            return bool(cur.rowcount)

    async def saved(self, guild_id: int, claim: Claim, result: dict[str, Any]) -> bool:
        """The rule is stored: remember its number and version and move on to the check, so the
        page can say "Saved" while the check runs and a retake never saves it again."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "UPDATE web_house_rule_actions SET stage = 'checking_rule', result = %s::jsonb,"
                " updated_at = %s WHERE guild_id = %s AND id = %s AND state = 'working'"
                " AND claimed_at = %s",
                (json.dumps(result), int(self._now()), guild_id, claim.id, claim.claimed_at),
            )
            return bool(cur.rowcount)

    async def finish(
        self, guild_id: int, claim: Claim, error: str = "", result: dict[str, Any] | None = None
    ) -> bool:
        """Done, or failed with a word. The words are blanked in this same statement, whichever
        way it ends. Only the worker that holds the claim can write. False: not its row any
        more."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "UPDATE web_house_rule_actions SET state = %s, stage = %s, error = %s,"
                " rule = '', instead = '', result = COALESCE(%s::jsonb, result), updated_at = %s"
                " WHERE guild_id = %s AND id = %s AND state = 'working' AND claimed_at = %s",
                (
                    "failed" if error else "done",
                    "failed" if error else "done",
                    error,
                    None if result is None else json.dumps(result),
                    int(self._now()),
                    guild_id,
                    claim.id,
                    claim.claimed_at,
                ),
            )
            return bool(cur.rowcount)


def error_of(exc: Exception) -> str:
    """The word for a store's refusal. The store's messages are sentences for the DM, so they are
    told apart by the constants they come from."""
    words = str(exc)
    if words == house.NOT_DM:
        return NOT_A_DM
    if words == house.GONE:
        return GONE
    if words == house.CHANGED:
        return CHANGED
    if words == house.EMPTY:
        return EMPTY
    if words == house.FULL:
        return FULL
    if words.startswith("That's too long"):
        return TOO_LONG
    return FAILED


def clashes_of(found: Checked) -> list[dict[str, Any]]:
    """The rules the new words may clash with: `{"other": number, "set": name or ""}`, each once,
    the first few. Numbers and a set's name only; the page has the words from its own read."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()
    for d in found.disagreements:
        key = (d.other.number, (d.other.from_set or "")[:SET_NAME_CHARS])
        if key in seen:
            continue
        seen.add(key)
        out.append({"other": key[0], "set": key[1]})
        if len(out) >= MAX_CLASHES:
            break
    return out


async def apply(
    host: Host, queue: ActionQueue, guild_id: int, claim: Claim
) -> tuple[str, dict[str, Any] | None]:
    """Apply one claimed choice: (the error word or "", the result to keep). Never raises for a
    refusal; a bug is caught by the caller and ends the row as `failed`."""
    campaign = await host.get_campaign(guild_id, claim.campaign_id)
    if campaign is None or claim.user_id not in campaign.dm_user_ids:
        return NOT_A_DM, None
    store = host.house_rules
    if store is None:
        return FAILED, None
    cid, uid = campaign.id, claim.user_id
    result: dict[str, Any] = dict(claim.result)
    words = " ".join(claim.rule.split())
    try:
        if claim.action == REMOVE:
            if "number" not in result:
                if not await queue.hold(guild_id, claim):
                    return "", None  # (not its row any more: the other worker ends it)
                try:
                    gone = await store.remove(
                        guild_id, cid, uid, claim.number, unchanged_since=claim.version
                    )
                    result = {"number": gone.number}
                except HouseRuleError as exc:
                    # Already gone is what was asked for (and what a retake finds after a first
                    # try that removed it): done, not a failure.
                    if str(exc) != house.GONE:
                        raise
                    result = {"number": claim.number}
            return "", result
        if "number" not in result:  # (a retake that already saved goes straight to the check)
            if not await queue.hold(guild_id, claim):
                return "", None
            if claim.action == ADD:
                rule = await store.add(
                    guild_id, cid, uid, claim.rule, claim.instead, source="typed"
                )
            elif claim.action == EDIT:
                rule = await store.edit(
                    guild_id,
                    cid,
                    uid,
                    claim.number,
                    claim.rule,
                    claim.instead,
                    unchanged_since=claim.version,
                )
            else:
                return FAILED, None
            result = {"number": rule.number, "version": rule.version}
            words = " ".join(rule.rule.split())
            if not await queue.saved(guild_id, claim, result):
                return "", None
    except HouseRuleError as exc:
        return error_of(exc), None
    # The check never fails the save: no AI or nothing to compare with is "no clashes", a failed
    # call is `unchecked` (Discord says the same in its own words).
    try:
        found = await host.house_rule_look(campaign, words, (int(result["number"]),))
        result["clashes"] = clashes_of(found)
        result["unchecked"] = bool(found.unchecked)
    except Exception as exc:
        log.warning("A website house rule check failed: %s", type(exc).__name__)
        result["clashes"], result["unchecked"] = [], True
    return "", result


async def run_one(host: Host, queue: ActionQueue, guild_id: int, claim: Claim) -> bool:
    """Apply one claimed choice and mark it. A bug never leaves the row "working": it ends as
    `failed`. False when the row could not be marked (the row is taken again later and `apply`
    is safe to run twice). Only the outcome word is logged, never a rule or who asked."""
    result: dict[str, Any] | None = None
    try:
        error, result = await apply(host, queue, guild_id, claim)
    except Exception as exc:
        log.warning("A website house rule choice failed: %s", type(exc).__name__)
        error = FAILED
    try:
        try:
            marked = await queue.finish(guild_id, claim, error, result)
        except Exception as exc:
            if result is None or "clashes" not in result:
                raise
            # A result the column refuses must not wedge the row for good: end it as saved but
            # unchecked, which is true and small.
            log.warning("A website house rule result was refused: %s", type(exc).__name__)
            small = {k: v for k, v in result.items() if k in ("number", "version")}
            marked = await queue.finish(
                guild_id, claim, error, {**small, "clashes": [], "unchecked": True}
            )
        if not marked:
            log.info("A website house rule choice was taken over by another worker")
    except Exception as exc:
        log.warning("A website house rule choice could not be marked: %s", type(exc).__name__)
        return False
    log.info("Website house rule %s: %s", claim.action, error or "done")
    return True
