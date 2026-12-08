"""The bot's side of the website's Settings page (#2463): what a DM chose there, applied here.

The website has no right on the campaign tables, so a choice (who can see the DM screen, how much
DMbot says, how long transcripts are kept) is queued as a row (`setting_actions`). This module
claims the rows one at a time in the order made and applies each exactly as Discord's ⚙️ Manage DMbot
buttons do: the same store calls, so channel permissions, the notice in the DM screen and a running
session all follow, and the DM is told in the same words. Not here: hand over and delete (the
page sends the DM to Discord for those). A game master added or removed (#2776) goes through the
same store calls and the same follow-up as Discord's 👑 Game masters. Pause and unpause (#3062) go
through the bot's own `set_paused`, as Discord's ⏸️ button does.

Checked again at the moment of use, because the queue-time check can be stale: the sender must still
be a DM of that campaign (Discord lets a server manager change visibility too; the website asks
for a DM only, which is the narrower rule). A shorter transcript limit deletes old sessions every
night, so it needs the DM's yes with the choice (`flag`), as Discord asks before saving it. The
choice itself is never logged, only the outcome word.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from dmbot.campaigns import Campaign, CampaignError
from dmbot.campaigns.invite import parse_invite
from dmbot.campaigns.models import DM_SCREEN_LEVELS_OFFERED, STORY_MODES
from dmbot.campaigns.store import OWNER_STAYS
from dmbot.db import Database
from dmbot.dm_screen import game_masters, messages
from dmbot.dm_screen.channel import DMScreenError
from dmbot.dm_screen.channel_sync_ui import ROLE_EXPOSES_LINE
from dmbot.dm_screen.transcript_keep import CHOICES, _shorter, days_of, saved_text
from dmbot.memory.models import MemoryRuleError
from dmbot.memory.setting_worlds import BY_KEY
from dmbot.rules import optional
from dmbot.rules.optional import NO_SCREEN_NOTE, OptionalRule

log = logging.getLogger(__name__)

SETTINGS_PER_ROUND = 10  # choices applied for one server in one round
RETAKE_AFTER_S = 120  # a claim this old belongs to a bot that stopped
KEEP_FOR_S = 3600  # nothing waits on a row longer than this

VISIBILITY, LEVEL, RETENTION, OPTIONAL_RULE = "visibility", "level", "retention", "optional_rule"
CO_DM = "co_dm"  # a game master added or removed (#2776)
STORY_MODE = "story_mode"  # the Shared story switch (#3078)
DNDBEYOND_INVITE = "dndbeyond_invite"  # the DM's D&D Beyond invite link (#3095)
PAUSE = "pause"  # pause or unpause the campaign, owner only (#3062)
RULESETS = "rulesets"  # the main rules and what to use if they miss, "2024/2014" (#3112)
MAP_CHECKS = "map_checks"  # "Map checks", on/off (#4687)
RULES_CARDS = "rules_cards"  # "Rules cards", on/off (#5155)
ASK_BEFORE_ADDING = "ask_before_adding"  # "Ask me before adding", on/off (#5155)
CHANNELS_VISIBILITY = "channels_visibility"  # "Who can see this campaign's channels" (#3894)
CHANNEL_PERSON = "channel_person"  # one person added to or taken off that list (#3894)
MAX_BY_HAND = 25  # the list's limit, Discord's (`dm_screen/channel_sync_ui.MAX_BY_HAND`)
WORLD = "world"  # where the story is set: keep DMbot's guess, or pick a world (#4292)
SHARE_IMPROVE = "share_improve"  # "Share this campaign's story to improve DMbot", on/off (#3741)
PERSON_ID_MAX = 19  # digits in a Discord id
VISIBILITIES = ("private", "peek", "open")
RETENTION_CHOICES = tuple(choice for choice, _days in CHOICES)

# What a failed choice says, in words the page can turn into plain ones.
NOT_ALLOWED = "not_allowed"  # the sender is not a DM of the campaign any more
NOT_FOUND = "not_found"  # the campaign is gone
BAD_VALUE = "bad_value"  # a choice Discord does not offer
NEEDS_CONFIRM = "needs_confirm"  # a shorter transcript limit without the DM's yes
REFUSED = "refused"  # the rules refused it; `note` has the words Discord would show
FAILED = "failed"  # anything unexpected; the choice can be sent again


@dataclass(frozen=True, slots=True)
class Setting:
    id: str
    campaign_id: str
    user_id: int
    setting: str
    value: str
    flag: bool = False
    claimed_at: int = 0  # this worker's claim: only it may finish the row
    turn_on: bool | None = None  # an optional rule: on or off; None for every other setting


@dataclass(frozen=True, slots=True)
class Member:
    """A person of the server, as far as a game master change needs to know."""

    name: str
    bot: bool


@dataclass(frozen=True, slots=True)
class CoDmDone:
    """What the bot did after saving a game master change: whether the one private message
    reached a new game master (always True for a removal), and Discord's `ACCESS_LATE` words when
    the DM screen's permissions could not be updated yet ("" when they were)."""

    told: bool = True
    late: str = ""


@dataclass(frozen=True, slots=True)
class Outcome:
    error: str = ""
    note: str = ""  # what the DM sees on the page afterwards


class Host(Protocol):
    """What applying a choice needs from the running bot, so tests can stand in for Discord."""

    async def get_campaign(self, guild_id: int, campaign_id: str) -> Campaign | None: ...

    async def apply_visibility(self, campaign: Campaign, visibility: str) -> str:
        """Save and apply who can see the DM screen, as the Discord button does. The notice
        for the DM. Raises `DMScreenError` with words the DM can read."""
        ...

    async def apply_level(self, campaign: Campaign, level: str) -> Campaign: ...

    async def apply_retention(self, campaign: Campaign, days: int | None) -> Campaign: ...

    async def apply_optional_rule(
        self, campaign: Campaign, rule: OptionalRule, turn_on: bool, sender_id: int
    ) -> bool:
        """Save an optional rule on or off and note it in the DM screen, as `/dmbot optionalrules`
        does. True when the DM screen has its line (or the campaign has none); False when the line
        could not be posted: the rule is saved either way. Raises `CampaignError` when the
        campaign is gone."""
        ...

    async def apply_story_mode(
        self, campaign: Campaign, mode: str, confirmed_by: int | None
    ) -> Campaign:
        """Save the Shared story switch with the store's own rules (#3078): turning it on needs
        the DM's confirmation on record or `confirmed_by` now. Raises `CampaignError` with the
        words Discord shows."""
        ...

    async def apply_invite(self, campaign: Campaign, invite: str | None) -> Campaign:
        """Save (or with None remove) the D&D Beyond invite with the store's own check, then do
        what Discord's form does: a running session and the transcript channel's pinned card
        follow at once. Raises `CampaignError` with the store's words."""

    async def apply_pause(self, campaign: Campaign, paused: bool, user_id: int) -> Campaign:
        """Pause or unpause with the bot's own `set_paused`, never the store's: it refuses while
        DMbot is listening to the campaign (the session is not stopped for it), checks the
        plan's room for an unpause, and the store checks the sender is the owner. Raises
        `CampaignError` with the words Discord shows."""
        ...

    async def apply_rulesets(self, campaign: Campaign, main: str, fallback: str) -> bool:
        """Save the main rules and the fallback with the store's own check (`check_rulesets`),
        then get the new pair ready for lookups (a failure there costs only speed). Raises
        `CampaignError` with the store's words. True when a session of this campaign is live: it
        keeps the pair it started with, so the change applies from the next one."""
        ...

    async def apply_share_improve(self, campaign: Campaign, on: bool) -> None:
        """ "Share this campaign's story to improve DMbot" on or off (#3741). Off deletes every
        waiting graph check and every report not yet posted. Raises `CampaignError` when the
        campaign is gone."""
        ...

    async def apply_rules_cards(self, campaign: Campaign, on: bool) -> None:
        """ "Rules cards" on or off (#5155): the bot's own `set_rules_cards`, the one Discord's
        button calls, so a running session follows from now on. Raises `CampaignError` when the
        campaign is gone."""
        ...

    async def apply_ask_before_adding(self, campaign: Campaign, on: bool) -> None:
        """ "Ask me before adding" on or off (#5155): the store's own call, the one Discord's
        button makes. Raises `CampaignError` when the campaign is gone."""
        ...

    async def apply_channels_visibility(self, campaign: Campaign, choice: str) -> str:
        """Who can see the campaign's channels (#3894): the store's own call, then the channels put
        in step as Discord's card does. Returns the plain cause when the channels could not be
        changed yet ("" when they are right); the choice stays saved. Raises `CampaignError` when
        the campaign is gone."""
        ...

    async def apply_channel_person(
        self, campaign: Campaign, user_id: int, add: bool, asker_id: int
    ) -> str:
        """One person added to or taken off the list of those who see the campaign's channels
        (#3894), as Discord's 👥 list does it, then the channels put in step. Returns the plain
        cause when they could not be changed yet (""). The caller has checked an added person is in
        the server and not a bot and the list has room."""
        ...

    async def channel_people_by_hand(self, campaign: Campaign) -> list[int]:
        """The members a DM added by hand to those who see the campaign's channels."""
        ...

    async def keep_campaign_setting(self, campaign: Campaign, entity_id: str) -> None:
        """✅ Keep it, on DMbot's guess at the setting (#4292): Discord's own call. Raises
        `MemoryRuleError` with Discord's words when the guess is no longer that place."""
        ...

    async def choose_campaign_setting(self, campaign: Campaign, name: str) -> None:
        """The DM's pick of the setting by name (#4292): Discord's own call. Raises
        `MemoryRuleError` with the store's words when it refuses, `CampaignError` when the
        campaign is gone."""
        ...

    async def channels_exposed(self, campaign: Campaign) -> bool:
        """Whether a server role can still see the campaign's channels although only its people
        should (#5447): Discord's own check (`channel_sync.exposed_roles`)."""
        ...

    async def apply_map_checks(self, campaign: Campaign, on: bool) -> None:
        """ "Map checks" on or off (#4687): the store's own call, the one Discord's button makes.
        Raises `CampaignError` when the campaign is gone."""
        ...

    async def optional_overrides(self, campaign: Campaign) -> dict[str, bool]:
        """The optional rules the DM switched away from the campaign default."""
        ...

    async def find_member(self, guild_id: int, user_id: int) -> Member | None:
        """The person in the server, or None when Discord says they are not in it. Raises when
        Discord cannot be asked: that is a failed try, never "they left"."""
        ...

    async def apply_co_dm(
        self, campaign: Campaign, user_id: int, add: bool, asker_id: int
    ) -> CoDmDone:
        """Save the change with the store's own rules (raises `CampaignError` with Discord's
        words), then do what Discord's menu does: the running session takes the new set, the
        DM screen's permissions are applied again, and a new game master
        gets the one private message. The caller has checked an added person is in the server and
        not a bot. Nothing here touches anyone's consent."""
        ...


class SettingStore:
    def __init__(self, db: Database, clock: Callable[[], float] = time.time) -> None:
        self._db = db
        self._now = clock

    async def claim_next(self, guild_id: int) -> Setting | None:
        """The oldest waiting choice (or a stalled one) of this server, marked as being worked
        on, never past an earlier open one of the same campaign: the order made is the order
        done, so Private then Open never run backwards."""
        now = int(self._now() * 1000)  # milliseconds, so two claims of one row never match
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "UPDATE setting_actions SET state = 'working', claimed_at = %s"
                " WHERE (guild_id, id) = (SELECT guild_id, id FROM setting_actions"
                " WHERE guild_id = %s AND (state = 'waiting' OR (state = 'working'"
                " AND claimed_at < %s))"
                " AND NOT EXISTS (SELECT 1 FROM setting_actions p WHERE p.guild_id = %s"
                " AND p.campaign_id = setting_actions.campaign_id AND p.seq < setting_actions.seq"
                " AND (p.state = 'waiting' OR (p.state = 'working' AND p.claimed_at >= %s)))"
                " ORDER BY seq LIMIT 1 FOR UPDATE SKIP LOCKED)"
                " RETURNING id, campaign_id, user_id, setting, value, flag, turn_on",
                (now, guild_id, now - RETAKE_AFTER_S * 1000, guild_id, now - RETAKE_AFTER_S * 1000),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        return Setting(
            row["id"],
            row["campaign_id"],
            int(row["user_id"]),
            row["setting"],
            row["value"],
            bool(row["flag"]),
            now,
            None if row["turn_on"] is None else bool(row["turn_on"]),
        )

    async def finish(self, guild_id: int, item: Setting, outcome: Outcome) -> bool:
        """Done, or failed with why, for the page to read. Only the worker that holds the current
        claim can write. False: not its row any more."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "UPDATE setting_actions SET state = %s, error = %s, note = %s"
                " WHERE guild_id = %s AND id = %s AND state = 'working' AND claimed_at = %s",
                (
                    "failed" if outcome.error else "done",
                    outcome.error,
                    outcome.note[:1000],
                    guild_id,
                    item.id,
                    item.claimed_at,
                ),
            )
            return bool(cur.rowcount)

    async def sweep(self, guild_id: int) -> int:
        """Delete choices older than `KEEP_FOR_S`, whatever their state."""
        async with self._db.guild(guild_id) as conn:
            cur = await conn.execute(
                "DELETE FROM setting_actions WHERE guild_id = %s AND created_at < %s",
                (guild_id, int(self._now()) - KEEP_FOR_S),
            )
            return int(cur.rowcount)


async def apply(host: Host, guild_id: int, item: Setting) -> Outcome:
    """Apply one queued choice the way Discord's button would. Never raises for a refusal: the
    outcome carries the word (and, for a rule the DM can fix, Discord's own words)."""
    campaign = await host.get_campaign(guild_id, item.campaign_id)
    if campaign is None:
        return Outcome(NOT_FOUND)
    if item.user_id not in campaign.dm_user_ids:  # checked again: they may have handed over since
        return Outcome(NOT_ALLOWED)
    if item.setting == OPTIONAL_RULE:
        return await _optional_rule(host, campaign, item)
    if item.setting == CO_DM:
        return await _co_dm(host, campaign, item)
    if item.setting == STORY_MODE:
        return await _story_mode(host, campaign, item)
    if item.setting == RULESETS:
        return await _rulesets(host, campaign, item)
    if item.setting == DNDBEYOND_INVITE:
        return await _invite(host, campaign, item)
    if item.setting == PAUSE:
        return await _pause(host, campaign, item)
    if item.setting == MAP_CHECKS:
        if item.value not in ("on", "off"):
            return Outcome(BAD_VALUE)
        try:
            await host.apply_map_checks(campaign, item.value == "on")
        except CampaignError:
            return Outcome(NOT_FOUND)  # the campaign went while the choice was being saved
        return Outcome()
    if item.setting in (RULES_CARDS, ASK_BEFORE_ADDING):
        if item.value not in ("on", "off"):
            return Outcome(BAD_VALUE)
        apply = (
            host.apply_rules_cards if item.setting == RULES_CARDS else host.apply_ask_before_adding
        )
        try:
            await apply(campaign, item.value == "on")
        except CampaignError:
            return Outcome(NOT_FOUND)  # the campaign went while the choice was being saved
        return Outcome()
    if item.setting == WORLD:
        return await _world(host, campaign, item)
    if item.setting == CHANNELS_VISIBILITY:
        if item.value not in ("people", "everyone"):
            return Outcome(BAD_VALUE)
        try:
            problem = await host.apply_channels_visibility(campaign, item.value)
        except CampaignError:
            return Outcome(NOT_FOUND)  # the campaign went while the choice was being saved
        # Saved either way; a cause the bot could not change the channels yet is said as a note
        return Outcome(note=_not_yet(problem) or await _role_note(host, campaign))
    if item.setting == CHANNEL_PERSON:
        return await _channel_person(host, campaign, item)
    if item.setting == SHARE_IMPROVE:
        if item.value not in ("on", "off"):
            return Outcome(BAD_VALUE)
        try:
            await host.apply_share_improve(campaign, item.value == "on")
        except CampaignError:
            return Outcome(NOT_FOUND)  # the campaign went while the choice was being saved
        return Outcome()  # (the page shows the switch as it now is; WebDev words any note)
    try:
        if item.setting == VISIBILITY:
            if item.value not in VISIBILITIES:
                return Outcome(BAD_VALUE)
            # Always applied, even when it is the saved value: Discord's button does too, which
            # repairs a channel whose permissions drifted, and a retry after a half-done try
            # still catches the live session up.
            return Outcome(note=await host.apply_visibility(campaign, item.value))
        if item.setting == LEVEL:
            if item.value not in DM_SCREEN_LEVELS_OFFERED:
                return Outcome(BAD_VALUE)
            if item.value != campaign.dm_screen_level:
                await host.apply_level(campaign, item.value)
            return Outcome(note=messages.level_changed(item.value))  # (the line the note gets)
        if item.setting == RETENTION:
            if item.value not in RETENTION_CHOICES:
                return Outcome(BAD_VALUE)
            days = days_of(item.value)
            if days != campaign.transcript_keep_days:
                if _shorter(days, campaign.transcript_keep_days) and not item.flag:
                    return Outcome(NEEDS_CONFIRM)  # deleted transcripts can't come back
                await host.apply_retention(campaign, days)
            return Outcome(note=saved_text(days))
    except (CampaignError, DMScreenError) as exc:
        return Outcome(REFUSED, str(exc))  # words written for the DM, as Discord shows them
    return Outcome(BAD_VALUE)


async def _optional_rule(host: Host, campaign: Campaign, item: Setting) -> Outcome:
    """An optional rule on or off (#2755), as Discord's menu does it. The website checked the id is
    in the catalog; whether it applies to THIS campaign's main rules is checked here, because the
    list can change under a page that stayed open (the page says to reload). What a campaign
    follows in a shared ruleset is not looked at, as in Discord."""
    chosen = optional.rule(item.value)
    if (
        item.turn_on is None
        or chosen is None
        or chosen not in optional.applying(campaign.target_ruleset)
    ):
        return Outcome(BAD_VALUE)
    try:
        noted = await host.apply_optional_rule(campaign, chosen, item.turn_on, item.user_id)
    except CampaignError:
        return Outcome(NOT_FOUND)  # the campaign went while the choice was being saved
    note = f"{chosen.name} is now {'on' if item.turn_on else 'off'}."
    return Outcome(note=note if noted else f"{note} {NO_SCREEN_NOTE}")


async def _story_mode(host: Host, campaign: Campaign, item: Setting) -> Outcome:
    """The Shared story switch (#3078), by the rules of Discord's. Turning it on needs the DM's
    confirmation of the right to use the material (CLAUDE.md, IP rule): the website sends `flag`
    when the DM ticked it, and the store records who and when. Without one on record or given
    now the store refuses and its words go to the page. Off never asks."""
    if item.value not in STORY_MODES:
        return Outcome(BAD_VALUE)
    try:
        await host.apply_story_mode(campaign, item.value, item.user_id if item.flag else None)
    except CampaignError as exc:
        return Outcome(REFUSED, str(exc))
    return Outcome()


async def _invite(host: Host, campaign: Campaign, item: Setting) -> Outcome:
    """The D&D Beyond invite link (#3095): the standard form, or empty to remove it. The store
    reads it again with Discord's own check (`parse_invite`), and its words go to the page. The
    follow-up (running session, pinned card) runs on every apply, even for the saved value, so a
    retry after a half-done try still catches up and a removed link never lingers. The link is
    never logged."""
    try:
        await host.apply_invite(campaign, parse_invite(item.value))
    except CampaignError as exc:
        return Outcome(REFUSED, str(exc))
    return Outcome()


PAUSED = "Paused. The campaign can't start until you unpause it."
UNPAUSED = "Unpaused. The campaign can start again."
ALREADY_PAUSED = "It's already paused."
NOT_PAUSED = "It's not paused."


async def _pause(host: Host, campaign: Campaign, item: Setting) -> Outcome:
    """Pause (`turn_on`) or unpause (#3062), as Discord's ⏸️ / ▶️ button does. Only the owner may:
    the store says so in its own words, which go to the page. A campaign DMbot is listening to is
    not paused (stop it first) and an unpause needs a free place on the plan: both refuse in the
    words Discord shows. Already in that state is done, with a note; that is only said to the
    owner, so a game master who is not one still gets the owner words."""
    if item.turn_on is None or item.value != "":
        return Outcome(BAD_VALUE)
    if item.user_id == campaign.owner_user_id and campaign.paused == item.turn_on:
        return Outcome(note=ALREADY_PAUSED if item.turn_on else NOT_PAUSED)
    try:
        await host.apply_pause(campaign, item.turn_on, item.user_id)
    except CampaignError as exc:
        return Outcome(REFUSED, str(exc))
    return Outcome(note=PAUSED if item.turn_on else UNPAUSED)


RULESETS_NEXT_SESSION = "Saved. It takes effect from your next session."


def unused_optional_rules(
    old_main: str, new_main: str, overrides: dict[str, bool], default: bool
) -> list[str]:
    """Names of the optional rules that were on for the old main rules and do not add to the new
    ones. They stay saved (switching back brings them back) but do nothing meanwhile, so the DM
    is told: turning a chosen rule off silently is not OK."""
    now = {r.id for r in optional.applying(new_main)}
    return [
        r.name
        for r in optional.applying(old_main)
        if r.id not in now and optional.is_on(r.id, overrides, default)
    ]


async def _rulesets(host: Host, campaign: Campaign, item: Setting) -> Outcome:
    """The main rules and the fallback (#3112), as "<main>/<fallback>". The store checks the pair
    again (both words offered, the fallback not the main rules) and its words go to the page.
    A live session captured its pair when it started (spotter, lookups, clashes, legacy tags), so
    it keeps it and the note says the change applies from the next session. Optional rules that
    do not add to the new main rules are named. Applying the same row twice is the same save."""
    if item.value.count("/") != 1:
        return Outcome(BAD_VALUE)
    main, fallback = item.value.split("/")
    try:
        live = await host.apply_rulesets(campaign, main, fallback)
        overrides = (
            await host.optional_overrides(campaign) if main != campaign.target_ruleset else {}
        )
    except CampaignError as exc:
        return Outcome(REFUSED, str(exc))
    notes = [RULESETS_NEXT_SESSION] if live else []
    unused = unused_optional_rules(
        campaign.target_ruleset, main, overrides, campaign.optional_rules_default
    )
    if unused:
        notes.append(
            f"These optional rules do not add to the {optional.main_rules(main)} and do nothing "
            f"until you switch back: {', '.join(unused)}."
        )
    return Outcome(note=" ".join(notes))


async def _co_dm(host: Host, campaign: Campaign, item: Setting) -> Outcome:
    """A game master added or removed (#2776), by the rules of Discord's 👑 Game masters. Their
    words are reused, not copied: the store's constants and `game_masters`'. Checked again now:
    the asker is a DM (by `apply`), an added person is in the server and not a bot. Only ids are
    logged, never in a channel."""
    if (
        item.turn_on is None
        or not item.value.isascii()
        or not item.value.isdigit()
        or len(item.value) > PERSON_ID_MAX
    ):
        return Outcome(BAD_VALUE)
    person, add = int(item.value), item.turn_on
    if person < 1 or person >= 2**63:  # (the database's id range)
        return Outcome(BAD_VALUE)
    guild_id = campaign.guild_id
    try:
        member = await host.find_member(guild_id, person)
    except Exception as exc:
        if add:
            raise  # Discord could not be asked: the choice can be sent again
        log.info("A game master's name could not be looked up: %s", type(exc).__name__)
        member = None
    # The page shows these words as plain text, so names go in raw, not escaped for Discord.
    if add:
        if member is None:
            return Outcome(REFUSED, game_masters.NOT_IN_SERVER)
        if member.bot:
            return Outcome(REFUSED, game_masters.NOT_A_PERSON)
        if person in campaign.dm_user_ids:
            return Outcome(REFUSED, game_masters.ALREADY.format(name=member.name))
    else:
        if person not in campaign.dm_user_ids:
            return Outcome(REFUSED, game_masters.GONE_FROM_LIST)
    name = member.name if member is not None else game_masters.LEFT  # (a removal; an add has one)
    try:
        done = await host.apply_co_dm(campaign, person, add, item.user_id)
    except CampaignError as exc:
        if str(exc) == OWNER_STAYS:
            words = (
                game_masters.PLAN_HOLDER_SELF
                if person == item.user_id
                else game_masters.PLAN_HOLDER_OTHER.format(name=name)
            )
            return Outcome(REFUSED, words)
        return Outcome(REFUSED, str(exc))  # (the limit, the last game master, a campaign gone)
    if member is None:  # a removal and no name to give: the page uses its own
        return Outcome()
    first = (
        f"**{name}** is now a game master." if add else f"**{name}** is no longer a game master."
    )
    extra = ("" if done.told else game_masters.NOT_TOLD) + done.late
    return Outcome(note=(first + extra.replace("\n", " ")).strip())


async def _world(host: Host, campaign: Campaign, item: Setting) -> Outcome:
    """Where the story is set (#4292), by the rules of Discord's 🌍 line: `keep` keeps DMbot's
    guess, `world:<key>` picks a world from the list by its key (the place DMbot makes the setting),
    `own:<name>` a typed one. The store's own words are said when it refuses. Names never logged."""
    kind, _, rest = item.value.partition(":")
    try:
        if kind == "keep" and len(rest) == 32:
            await host.keep_campaign_setting(campaign, rest)
        elif kind == "world" and rest in BY_KEY:
            await host.choose_campaign_setting(campaign, BY_KEY[rest].place)
        elif kind == "own" and 1 <= len(rest) <= 80:
            await host.choose_campaign_setting(campaign, rest)
        else:
            return Outcome(BAD_VALUE)
    except MemoryRuleError as exc:  # (its words say what to do)
        return Outcome(REFUSED, str(exc))
    except CampaignError:
        return Outcome(NOT_FOUND)  # the campaign went while the choice was being saved
    return Outcome()


def _not_yet(problem: str) -> str:
    """The note for a saved choice whose channels could not be changed yet: Discord's own words
    (`channel_sync_ui._problem_line`), without its bold or its "tap again" (the page has no tap)."""
    if not problem:
        return ""
    return f"Saved, but the channels haven't changed yet. {problem}".replace("**", "")


async def _role_note(host: Host, campaign: Campaign) -> str:
    """Discord's own warning (`channel_sync_ui.ROLE_EXPOSES_LINE`), as one plain line, when a
    server role can still see the channels after a change that went through (#5447). Only
    counted: the server's role permissions are never changed from here. A failed look says
    nothing."""
    try:
        exposed = await host.channels_exposed(campaign)
    except Exception as exc:  # the choice is saved; a warning that can't be worked out is skipped
        log.warning("Looking for roles that see the channels failed (%s)", type(exc).__name__)
        return ""
    return ROLE_EXPOSES_LINE if exposed else ""


async def _channel_person(host: Host, campaign: Campaign, item: Setting) -> Outcome:
    """One person added to or taken off the list of those who see the campaign's channels (#3894),
    by the rules of Discord's 👥 list: a person in the server, never a bot, at most `MAX_BY_HAND`
    people. Only ids are logged. Words are Discord's own (`channel_sync_ui`), reused by the page as
    plain text."""
    if (
        item.turn_on is None
        or not item.value.isascii()
        or not item.value.isdigit()
        or len(item.value) > PERSON_ID_MAX
    ):
        return Outcome(BAD_VALUE)
    person, add = int(item.value), item.turn_on
    if person < 1 or person >= 2**63:  # (the database's id range)
        return Outcome(BAD_VALUE)
    if add:
        # (Discord could not be asked: the error escapes and the choice can be sent again)
        member = await host.find_member(campaign.guild_id, person)
        if member is None:
            return Outcome(REFUSED, "That person isn't in this server.")
        if member.bot:
            return Outcome(REFUSED, "Bots can't be added. Pick a person.")
        by_hand = await host.channel_people_by_hand(campaign)
        if len(by_hand) >= MAX_BY_HAND and person not in by_hand:
            return Outcome(
                REFUSED, f"The list is full ({MAX_BY_HAND} people). Remove someone first."
            )
    try:
        problem = await host.apply_channel_person(campaign, person, add, item.user_id)
    except CampaignError:
        return Outcome(NOT_FOUND)  # the campaign went while the choice was being saved
    return Outcome(note=_not_yet(problem) or await _role_note(host, campaign))


async def run_one(host: Host, store: SettingStore, guild_id: int, item: Setting) -> bool:
    """Apply one claimed choice and mark it. A bug never leaves the row "working": it ends as
    `failed` for the page to offer a retry. False when the row could not be marked (the loop
    stops; the row is taken again later and `apply` sees it already done: for a game master
    change that reads as a refusal, and the change itself stays saved). Only the outcome word is
    logged, never the choice."""
    try:
        done = await apply(host, guild_id, item)
    except Exception as exc:
        log.warning("A website setting failed: %s", type(exc).__name__)
        done = Outcome(FAILED)
    try:
        if not await store.finish(guild_id, item, done):
            log.info("A website setting was taken over by another worker")
    except Exception as exc:
        log.warning("A website setting could not be marked: %s", type(exc).__name__)
        return False
    log.info("Website setting %s: %s", item.setting, done.error or "done")
    return True
