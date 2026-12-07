"""`/dmbot names`: the names DMbot knows for a campaign (#126, step 3).

The DM adds names, nicknames, secret identities and players' characters, and checks
the names DMbot suggests after a session. Plain words only ("names DMbot knows"),
never "entity", "graph" or "ontology". Only the campaign's DMs (or a server manager)
can see or change them: every button re-checks, since a menu can be pressed minutes
later, and everything here is private to the DM. What the DM says counts as confirmed.
"""

from __future__ import annotations

import difflib
import logging
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING, Any, cast

import discord
from discord import app_commands

from dmbot.campaigns import Campaign
from dmbot.discord_limits import MESSAGE_MAX, fit_message
from dmbot.memory import heard_rules, name_reader, name_words, tags, who_top
from dmbot.memory.card_match import card_match
from dmbot.memory.entity_words import in_sentence
from dmbot.memory.list_names import split_list
from dmbot.memory.lookup import CampaignLookup
from dmbot.memory.models import (
    BACKGROUND_SOURCE,
    CONFIRMED,
    DM,
    DM_ONLY_TYPES,
    NAME_MAX,
    PLAYER_CHARACTER,
    PROPOSED,
    REJECTED,
    Entity,
    GroupHint,
    GroupJoined,
    MemoryRuleError,
    TooLateToUndo,
    Written,
    lookup_key,
    name_key,
)
from dmbot.memory.name_longer import longer_names, widens
from dmbot.memory.scan import MAX_SUGGESTIONS, Match
from dmbot.memory.scenes import ENTITY, Scenes
from dmbot.memory.sounds import sound_codes
from dmbot.recaps import heard_fix
from dmbot.ui import all_names, logic, name_origin, name_places, player_id, split_words
from dmbot.ui.check_everything import add_stop, next_part, progress
from dmbot.ui.dm_links import clarify_link
from dmbot.ui.dmbot_commands import (
    NOT_IN_SERVER,
    VIEW_TIMEOUT_S,
    _answer_first,
    _bot,
    _Button,
    _failed,
    _is_manager,
    _Menu,
    _replace,
    _Select,
    _send,
    _tell,
    dmbot_group,
)
from dmbot.ui.private_server import guild_id_for
from dmbot.ui.remembered_players import add_remembered
from dmbot.walk import Walk

if TYPE_CHECKING:
    from dmbot.memory.name_found import Found
    from dmbot.memory.store import MemoryStore
    from dmbot.ui.more_lists import Counts as MoreCounts
    from dmbot.ui.name_lists import Upload

log = logging.getLogger(__name__)

FINISHED = "✅ Names: checked."  # (the line a "Check everything" walk leaves behind, #4192)

SHOWN_PER_SECTION = 10
PANEL_MAX = MESSAGE_MAX - 100  # margin kept from before: room for the words a sender adds around it
SAME_AS_CHOICES = 25  # Discord's limit for a menu
PC = "player_character"

# What the DM can say a name is, in plain words. Keys are the memory rules' kinds.
KINDS: dict[str, str] = {
    "npc": "NPC (the DM plays them)",
    PC: "PC (a player's character)",
    "place": "A place",
    "faction": "A group (guild, cult)",
    "item": "An item",
    "event": "An event",
    "clue": "A clue or secret",
    "people": "A people (elves…)",
    "quest": "A quest",
    "mystery": "A mystery",
    "hook": "A hook (a lead)",
    "goal": "A goal",
    "promise": "A promise",
    "concept": "An idea or other thing",
}
KIND_SHORT = name_words.KIND_SHORT
# A non-DM with no character in this campaign sees only what everyone knows (Supervisor's ruling O
# on #4537, slice 5b): one plain line says why the list is nearly empty. #4804/#4805 reuse it.
NO_CHARACTER = (
    "You see what your character knows. Ask your DM to link your character if you have one."
)
NOT_AVAILABLE = (
    "Remembering names isn't switched on for this DMbot yet. Ask whoever runs DMbot to turn it on."
)
GONE = "That name was just changed or removed. Run `/dmbot names` to try again."
# In the review, where the next suggestion is already on screen (#372 review).
NOT_JOINED = "That name was just changed or removed, so they weren't joined. Here's the next one."
# Editing and removing live on each name's card; say how to get there (#353).
EDIT_HINT = "Fix, change or remove a name: pick it below, or press 🔍 Find a name."
MISTAKE_HINT = "Wrong? Fix or remove it with the buttons below."


def _memory(interaction: discord.Interaction) -> MemoryStore | None:
    return _bot(interaction).memory


async def seen_for(
    interaction: discord.Interaction, campaign: Campaign, dm: bool
) -> frozenset[str] | None:
    """What this person may read the names of, for `CampaignLookup.for_viewer` (#4537 5b,
    #4802): None for a DM (everything); anyone else holds what their own characters know, from
    the gate (`entries_seen_by`). With no story store to ask, nothing is held (failing closed: the
    people at the table still show)."""
    if dm:
        return None
    memory = _memory(interaction)
    if memory is None:
        return frozenset()
    return await memory.entries_seen_by(campaign.guild_id, campaign.id, interaction.user.id)


def _md(text: str) -> str:
    """A name as typed or heard, shown as-is (no stray bold or italics)."""
    return discord.utils.escape_markdown(text)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def split_names(raw: str) -> list[str]:
    """'Bell, Bel ; the knight' → ['Bell', 'Bel', 'the knight'] (no repeats, no blanks)."""
    seen: set[str] = set()
    out = []
    for part in re.split(r"[,;\n]", raw):
        text = " ".join(part.split())
        if text and name_key(text) not in seen:
            seen.add(name_key(text))
            out.append(text)
    return out


def sees_secrets(campaign: Campaign, user_id: int) -> bool:
    """Secret names are for the campaign's DMs only: a server manager who isn't one of
    them may be at the table. They never see, search, add or even hear of one."""
    return user_id in campaign.dm_user_ids


def changed(interaction: discord.Interaction, campaign: Campaign) -> None:
    """After DMbot's own change to the names: the next card or search reads fresh."""
    cache = _bot(interaction).lookup
    if cache is not None:
        cache.mark_stale(campaign.guild_id, campaign.id)


# The server of a campaign whose cards were opened from a private message (#2977): a private message
# has no server, so the card's buttons would all answer "Use this in a server". Only the campaign's
# own DM (checked by `can_run` when the card is opened) puts a campaign here, and every press is
# checked again below. Lost on a restart; `_campaign_for` then asks the database (`guild_of`,
# #3210), so a card from before the restart still works.
_PRIVATE_SERVERS: dict[str, int] = {}


async def _campaign_for(interaction: discord.Interaction, campaign_id: str) -> Campaign | None:
    """The campaign, if this person may manage its names; tells them otherwise."""
    guild_id = interaction.guild.id if interaction.guild is not None else None
    if guild_id is None:
        guild_id = _PRIVATE_SERVERS.get(campaign_id)
    if guild_id is None:
        # Not remembered (a restart, or a question sent to the DM's private chat, #3210): the
        # database says which server the campaign is in, so old buttons keep working.
        guild_id = await _bot(interaction).campaigns.guild_of(campaign_id)
    if guild_id is None:
        await _tell(interaction, NOT_IN_SERVER)
        return None
    campaign = await _bot(interaction).campaigns.get(guild_id, campaign_id)
    if campaign is None and interaction.guild is None:
        # A remembered server can be out of date (a campaign moved to another server, #2550):
        # ask the database before saying no.
        fresh = await _bot(interaction).campaigns.guild_of(campaign_id)
        if fresh is not None and fresh != guild_id:
            _PRIVATE_SERVERS[campaign_id] = fresh
            campaign = await _bot(interaction).campaigns.get(fresh, campaign_id)
    if campaign is None or not logic.can_run(
        campaign, interaction.user.id, _is_manager(interaction)
    ):
        await _tell(interaction, logic.NO_CAMPAIGN_ACCESS)
        return None
    return campaign


def ranked_same_as(heard: str, entities: list[Entity]) -> list[Entity]:
    """Known names most likely to be the same as `heard`: sound first, then spelling."""
    codes = set(sound_codes(heard))
    key = name_key(heard)

    def score(e: Entity) -> tuple[int, float]:
        sounds = bool(codes & set(sound_codes(e.name)))
        return (0 if sounds else 1, -difflib.SequenceMatcher(None, key, name_key(e.name)).ratio())

    return sorted(entities, key=score)[:SAME_AS_CHOICES]


# ---- home ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Reviews:
    """How many answers of each kind wait for the DM, besides the new names (#1986). The same
    reviews the after-session posts open, counted again so a DM who missed the post can still
    answer. Counts only: nothing here says what was said or by whom."""

    heard: int = 0  # ❓ "Did they mean…?"
    people: int = 0  # 🧑 who is who
    claims: int = 0  # 🗣️ what was said (only when the story extractor is on)
    said: int = 0  # 🔊 how the narrator should say a name (#2171)
    joined: int = 0  # 🤖 names DMbot joined by itself that wait for the DM's word (#3602)


def review_line(reviews: Reviews) -> str | None:
    """One plain line for the waiting reviews, or None when nothing waits."""
    parts = [
        f"{_plural(reviews.heard, 'name')} to double-check" if reviews.heard else "",
        f"{_plural(reviews.people, 'question')} about who is who" if reviews.people else "",
        f"{_plural(reviews.claims, 'thing')} said to check" if reviews.claims else "",
        f"{_plural(reviews.said, 'name')} to say out loud" if reviews.said else "",
        f"{_plural(reviews.joined, 'name')} DMbot matched on its own" if reviews.joined else "",
    ]
    parts = [p for p in parts if p]
    return f"⏳ **Waiting for you:** {', '.join(parts)}." if parts else None


def home_text(
    names: CampaignLookup,
    campaign: Campaign,
    waiting: int,
    reviews: Reviews | None = None,
    *,
    no_character: bool = False,
) -> tuple[str, list[tuple[str, str, str]]]:
    """The overview (about 15 lines, under Discord's limit): how many names of each
    kind, the waiting check, names heard last session and names added lately. Returns
    the text and the names shown, for the "Open a name…" menu. No secret names: those
    are on each name's card, for the campaign's DMs."""
    confirmed = [e for e in names.entities.values() if e.status == CONFIRMED]
    lines = [f"🧠 **Names DMbot knows for {_md(campaign.name)}**"]
    if no_character:  # (why the list is nearly empty for someone with no character, ruling O)
        lines.append(NO_CHARACTER)
    if not confirmed and no_character:
        pass  # (the line above says why the list is empty: no count, no "add some names")
    elif not confirmed:
        lines.append(
            "None yet. Add the names your table says out loud (characters, NPCs, places). "
            "DMbot listens for them so the transcript spells them right: **Belleros**, not "
            '"Bell Eros". It never makes up story.'
        )
    else:
        kinds: dict[str, int] = {}
        other = 0
        for e in confirmed:
            kind = KIND_SHORT.get(e.kind_key, e.kind_key)
            if kind == "other":
                other += 1
            else:
                kinds[kind] = kinds.get(kind, 0) + 1
        top = sorted(kinds.items(), key=lambda kv: (-kv[1], kv[0]))
        parts = [
            f"{n} {kind}{'s' if n != 1 and not kind.endswith('s') else ''}" for kind, n in top[:3]
        ]
        rest = sum(n for _, n in top[3:]) + other
        if rest:
            parts.append(f"{rest} other")
        lines.append(f"**{_plural(len(confirmed), 'name')}:** {', '.join(parts)}")
        lines.append(
            "DMbot listens for these names and spells them right. It never makes up story."
        )
    if waiting:
        lines.append(f"📝 **{_plural(waiting, 'new name')} from your sessions to check.**")
    review = review_line(reviews) if reviews else None
    if review:
        lines.append(review)
    shown: list[tuple[str, str, str]] = []

    def section(title: str, ids: list[str]) -> None:
        taken = {item[0] for item in shown}
        fresh = [e for e in ids if e not in taken]
        if not fresh:
            return
        listed = fresh[:SHOWN_PER_SECTION]
        text = ", ".join(f"**{_md(names.entities[e].name)}**" for e in listed)
        more = f" … and {len(fresh) - len(listed)} more" if len(fresh) > len(listed) else ""
        lines.append(f"{title} {text}{more}")
        shown.extend(
            (e, names.entities[e].name, KIND_SHORT.get(names.entities[e].kind_key, "other"))
            for e in listed
        )

    last = names.recent_sessions[0] if names.recent_sessions else None
    heard = sorted(
        (h for h in names.heard.values() if last is not None and h.last_session_at == last),
        key=lambda h: -h.times,
    )
    ids = {e.id for e in confirmed}
    section("👂 **Heard last session:**", [h.entity_id for h in heard if h.entity_id in ids])
    section("🆕 **Added lately:**", [e.id for e in sorted(confirmed, key=lambda e: -e.created_at)])
    if shown:  # the menu below lists them
        lines.append(EDIT_HINT)
    text = "\n".join(lines)
    return fit_message(text, limit=PANEL_MAX), shown


class NamesHome(_Menu):
    def __init__(
        self,
        campaign_id: str,
        waiting: int,
        shown: list[tuple[str, str, str]] | None = None,
        reviews: Reviews | None = None,
        left_out: bool = False,
        connections: int = 0,
        look_alikes: int | None = None,
        more: MoreCounts | None = None,
    ) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.add_item(
            _Button(self._find, label="🔍 Find a name", style=discord.ButtonStyle.primary)
        )
        self.add_item(_Button(self._add, label="➕ Add a name", style=discord.ButtonStyle.success))
        self.add_item(
            _Button(
                self._check,
                label=f"📝 Check new names ({waiting})",
                style=discord.ButtonStyle.primary if waiting else discord.ButtonStyle.secondary,
                disabled=waiting == 0,
            )
        )
        self.add_item(
            _Button(
                self._character,
                label="🧑 Add a player's character",
                style=discord.ButtonStyle.secondary,
                row=1,
            )
        )
        grey = discord.ButtonStyle.secondary
        self.add_item(_Button(self._browse, label="📚 Browse by kind", style=grey, row=1))
        self.add_item(_Button(self._add_many, label="📥 Add many", style=grey, row=1))
        self.add_item(_Button(self._download, label="📤 Download all", style=grey, row=1))
        if look_alikes is not None:  # the DM's: names that may be one name (#2426)
            from dmbot.ui.look_alikes import label as look_alikes_label

            self.add_item(
                _Button(self._look_alikes, label=look_alikes_label(look_alikes), style=grey, row=1)
            )
        self.add_item(_Button(self._new_thread, label="🧵 New thread", style=grey, row=3))
        self.add_item(_Button(self._new_promise, label="🤝 Add a promise", style=grey, row=3))
        # Players' D&D Beyond sheets (#723): read again now, not only at /dmbot start.
        self.add_item(_Button(self._sheets, label="📜 Refresh sheets", style=grey, row=3))
        # The DM's after-session lists with no room here (#4103): 👣 Met but not named and
        # 🤫 Private scenes, behind one button, hidden while both their switches are off.
        if more is not None and more.shown:
            from dmbot.ui.more_lists import button_label

            self.add_item(_Button(self._more, label=button_label(more), style=grey, row=3))
        # The reviews the after-session posts open, one button each, only while something waits
        # (#1986). Row 4 is free: the other rows hold the menu's buttons and the name picker.
        if reviews:
            # (the joins' button sits on row 3: row 4 already holds five with the connections;
            # with 👣 Met but not named, row 3 is full at five too: a new button needs another row)
            for count, label, handler, row in (
                (reviews.heard, "❓ Check names", self._check_heard, 4),
                (reviews.people, "🧑 Check who is who", self._check_people, 4),
                (reviews.claims, "🗣️ Check what was said", self._check_claims, 4),
                (reviews.said, "🔊 Check how to say", self._check_said, 4),
                (reviews.joined, "🤖 Check guesses", self._check_joined, 3),
            ):
                if count:
                    shown_count = str(count) if count < 100 else "99+"  # keeps the label short
                    self.add_item(
                        _Button(handler, label=f"{label} ({shown_count})", style=grey, row=row)
                    )
        if connections:  # a backstory's connections still wait for the DM (#2380)
            shown_links = str(connections) if connections < 100 else "99+"
            self.add_item(
                _Button(
                    self._connections,
                    label=f"📜 Check the connections ({shown_links})",
                    style=grey,
                    row=4,
                )
            )
        if shown:
            self.open = _Select(
                self._open,
                placeholder="✏️ Fix, change or remove a name…",
                options=all_names.with_choice(
                    [
                        discord.SelectOption(
                            label=logic.shorten(name, logic.OPTION_LABEL_MAX),
                            value=e,
                            description=kind,
                        )
                        for e, name, kind in shown
                    ],
                    left_out=left_out,
                ),
                row=2,
            )
            self.add_item(self.open)

    async def _new_thread(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.threads import NewThreadForm

        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return
        if not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, "Only the DM can start a story thread.")
            return
        await interaction.response.send_modal(NewThreadForm(self.campaign_id))

    async def _new_promise(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.threads import NewPromiseForm

        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return
        if not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, "Only the DM can add a promise.")
            return
        await interaction.response.send_modal(NewPromiseForm(self.campaign_id))

    async def _find(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.name_card import FindForm

        if await _campaign_for(interaction, self.campaign_id):
            await interaction.response.send_modal(FindForm(self.campaign_id))

    async def _open(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.name_card import show_card

        if all_names.chosen(self.open.values):
            await all_names.reply(interaction, self.campaign_id)
            return
        await show_card(interaction, self.campaign_id, self.open.values[0])

    async def _look_alikes(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.look_alikes import show_look_alikes

        await show_look_alikes(interaction, self.campaign_id)

    async def _connections(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.name_background import ask_connections

        await ask_connections(interaction, self.campaign_id)

    async def _browse(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.name_lists import show_browse

        await show_browse(interaction, self.campaign_id)

    async def _add_many(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.name_lists import AddMany, format_help

        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign:
            secrets = sees_secrets(campaign, interaction.user.id)
            await _send(interaction, format_help(secrets=secrets), AddMany(self.campaign_id))

    async def _download(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.name_lists import send_download

        await send_download(interaction, self.campaign_id)

    async def _add(self, interaction: discord.Interaction) -> None:
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign:
            secrets = sees_secrets(campaign, interaction.user.id)
            await interaction.response.send_modal(AddNameForm(self.campaign_id, secrets=secrets))

    async def _character(self, interaction: discord.Interaction) -> None:
        if _bot(interaction).settings.remembered_players_on:
            await _answer_first(interaction)  # (the remembered players' lookup may take a moment)
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign:
            view = PlayerPicker(self.campaign_id, campaign.guild_id)
            await add_remembered(interaction, view, view.picked, campaign.guild_id)
            await _send(interaction, "**Who plays this character?**", view)

    async def _check(self, interaction: discord.Interaction) -> None:
        await start_review(interaction, self.campaign_id)

    async def _check_heard(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.heard_review import start_heard_review

        await start_heard_review(interaction, self.campaign_id)

    async def _check_people(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.people_review import start_people_review

        await start_people_review(interaction, self.campaign_id)

    async def _check_said(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.said_as_review import start_said_as_review

        await start_said_as_review(interaction, self.campaign_id)

    async def _check_joined(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.joined_review import start_joined_review

        await start_joined_review(interaction, self.campaign_id)

    async def _check_claims(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.claims_review import start_claims_review

        await start_claims_review(interaction, self.campaign_id)

    async def _more(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.more_lists import show as show_more

        self.stop()
        await show_more(interaction, self.campaign_id)

    async def _sheets(self, interaction: discord.Interaction) -> None:
        from dmbot.ui.sheets import refresh_all

        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign:
            await refresh_all(interaction, campaign.id, campaign.guild_id)


async def waiting_reviews(interaction: discord.Interaction, campaign: Campaign) -> Reviews:
    """The reviews waiting for the DM, counted as the posts after a session count them. A count
    that can't be read is left out (zero), never an error on the home card."""
    bot: Any = _bot(interaction)
    guild_id = campaign.guild_id
    heard = people = claims = said = joined = 0
    try:
        if bot.heard_questions is not None:
            heard = await bot.heard_questions.count(guild_id, campaign.id)
    except Exception:
        log.exception("Couldn't count the names waiting to be checked")
    memory = _memory(interaction)
    try:
        if memory is not None:
            people = len(await memory.people_suggestions(guild_id, campaign.id))
    except Exception:
        log.exception("Couldn't count the who-is-who questions")
    try:
        if memory is not None and bot.extractor_ai is not None:  # the switch is on
            from dmbot.memory.claims import ClaimStore

            agreed = await bot.consent.consenting(guild_id)
            claims = await ClaimStore(memory).waiting_for_check(
                guild_id, campaign.id, opted_in=agreed
            )
    except Exception:
        log.exception("Couldn't count the things said at the table")
    try:
        if memory is not None and sees_secrets(campaign, interaction.user.id):  # DMs only
            said = len(await memory.said_as_suggestions(guild_id, campaign.id))
    except Exception:
        log.exception("Couldn't count the ways to say names")
    try:
        if memory is not None and sees_secrets(campaign, interaction.user.id):  # DMs only
            joined = len(await memory.waiting_joins(guild_id, campaign.id))
    except Exception:
        log.exception("Couldn't count the names DMbot joined itself")
    return Reviews(heard=heard, people=people, claims=claims, said=said, joined=joined)


async def show_home(interaction: discord.Interaction, campaign_id: str) -> None:
    await _answer_first(interaction)  # a big campaign's names take a while to load (#537)
    memory = _memory(interaction)
    cache = _bot(interaction).lookup
    if memory is None or cache is None:
        await _tell(interaction, NOT_AVAILABLE)
        return
    campaign = await _campaign_for(interaction, campaign_id)
    if campaign is None:
        return
    dm = sees_secrets(campaign, interaction.user.id)
    try:
        whole = await cache.get(campaign.guild_id, campaign.id)
        # (anyone else sees the names of what their own characters know, from the gate, #4537 5b)
        seen = (
            None
            if dm
            else await memory.entries_seen_by(campaign.guild_id, campaign.id, interaction.user.id)
        )
        names = whole.for_viewer(dm, seen)
    except Exception:
        log.exception("Couldn't load the campaign's names")
        await _tell(interaction, "DMbot couldn't load the names just now. Try again in a moment.")
        return
    # (from the database, as `seen` is: a character linked a moment ago counts at once)
    no_character = not dm and not await memory.characters_of(
        campaign.guild_id, campaign.id, interaction.user.id
    )
    waiting = len(await memory.entities(campaign.guild_id, campaign.id, statuses=[PROPOSED]))
    reviews = (
        await waiting_reviews(interaction, campaign)
        if sees_secrets(campaign, interaction.user.id)
        else None
    )
    links = getattr(_bot(interaction), "backstory_links", None)
    connections = 0
    if links is not None and sees_secrets(campaign, interaction.user.id):
        try:
            connections = await links.count(campaign.guild_id, campaign.id)
        except Exception:
            log.exception("Couldn't count the waiting connections")
        try:  # other names an AI read suggested wait behind the same button (#3034)
            connections += len(await memory.suggested_names(campaign.guild_id, campaign.id))
        except Exception:
            log.exception("Couldn't count the suggested names")
        try:  # and unnamed people who may be a named one (#3037)
            connections += len(await memory.same_person_offers(campaign.guild_id, campaign.id))
        except Exception:
            log.exception("Couldn't count the possible matches")
        try:  # so do family links worked out from the DM's own (#2960)
            await memory.rework_family(campaign.guild_id, campaign.id)
            connections += len(await memory.worked_out_waiting(campaign.guild_id, campaign.id))
        except Exception:
            log.exception("Couldn't count the worked-out family links")
    more = None
    if memory is not None and sees_secrets(campaign, interaction.user.id):  # DMs only (#4103)
        from dmbot.ui.more_lists import count as count_more

        more = await count_more(interaction, campaign)
    look_alikes = None
    if memory is not None and sees_secrets(campaign, interaction.user.id):  # DMs only (#2426)
        from dmbot.ui.look_alikes import count_groups

        look_alikes = await count_groups(interaction, campaign.id)
    # (the new names to check are the DM's work: not counted under "You see what your character
    # knows", where it would read as theirs; the button stays as before)
    text, shown = home_text(
        names, campaign, 0 if no_character else waiting, reviews, no_character=no_character
    )
    known = sum(1 for e in names.entities.values() if e.status == CONFIRMED)
    await _send(
        interaction,
        text,
        NamesHome(
            campaign.id,
            waiting,
            shown,
            reviews,
            left_out=known > len(shown),
            connections=connections,
            look_alikes=look_alikes,
            more=more,
        ),
    )


class CampaignChoice(_Menu):
    def __init__(
        self, campaigns: list[Campaign], find: str | None = None, upload: Upload | None = None
    ) -> None:
        super().__init__()
        self.find = find
        self.upload = upload  # a list of names added with /dmbot names file:
        now = int(time.time())
        self.pick = _Select(
            self._picked,
            placeholder="Which campaign?",
            options=[
                discord.SelectOption(
                    label=logic.name_label(c.name),
                    value=c.id,
                    description=logic.option_description(c, now),
                )
                for c in campaigns[: logic.SELECT_OPTIONS_MAX]
            ],
        )
        self.add_item(self.pick)

    async def _picked(self, interaction: discord.Interaction) -> None:
        self.stop()
        if self.upload is not None:
            from dmbot.ui.name_lists import take_list

            await take_list(interaction, self.pick.values[0], self.upload)
        elif self.find:  # the name typed with /dmbot names find:, now the campaign is known
            from dmbot.ui.name_card import open_found

            await open_found(interaction, self.pick.values[0], self.find)
        else:
            await show_home(interaction, self.pick.values[0])


async def _find_typeahead(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    from dmbot.ui.name_card import find_typeahead

    return await find_typeahead(interaction, current)


@dmbot_group.command(
    name="names", description="Teach DMbot your campaign's names so it spells them right"
)
@app_commands.describe(
    find="Open one name: type part of it, a nickname, or how it sounds",
    file="Add names from a file: a names list, or a PDF, Word, text or web page file",
    link="Add names from a link: a document or web page anyone with the link can open",
)
@app_commands.autocomplete(find=_find_typeahead)
async def dmbot_names(
    interaction: discord.Interaction,
    find: str | None = None,
    file: discord.Attachment | None = None,
    link: str | None = None,
) -> None:
    guild = interaction.guild
    if guild is None:
        await _tell(interaction, NOT_IN_SERVER)
        return
    bot = _bot(interaction)
    mine = logic.runnable(
        await bot.campaigns.list_campaigns(guild.id), interaction.user.id, _is_manager(interaction)
    )
    upload = None
    if (file is not None or link) and mine:  # only read for someone who may use it
        from dmbot.ui.name_lists import NO_AI_FOR_DOCUMENTS, read_attachment, read_link_once

        if file is None and bot.background_ai is None:  # a link is always for the AI: no fetch
            await _tell(interaction, NO_AI_FOR_DOCUMENTS)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        if file is not None:
            upload, problem = await read_attachment(file)
        else:
            upload, problem = await read_link_once(guild.id, link or "")
        if upload is None:
            await _tell(interaction, problem or "DMbot couldn't read that.")
            return
        if find:
            await _tell(interaction, "Adding the list first. Search for a name afterwards.")
    if find and upload is None:
        from dmbot.ui.name_card import open_found, typeahead_campaign

        campaign = await typeahead_campaign(interaction)
        if campaign is not None:
            await open_found(interaction, campaign.id, find)
            return
    playing = bot.active_campaign_id(guild.id)
    only = playing if any(c.id == playing for c in mine) else None
    if only is None and len(mine) == 1:
        only = mine[0].id
    if upload is not None and only is not None:
        from dmbot.ui.name_lists import take_list

        await take_list(interaction, only, upload)
    elif playing is not None and any(c.id == playing for c in mine):
        await show_home(interaction, playing)
    elif not mine:
        await _tell(
            interaction, "You're not the DM of any campaign here. Use `/dmbot start` to set one up."
        )
    elif len(mine) == 1:
        await show_home(interaction, mine[0].id)
    else:
        await _send(interaction, "**Which campaign's names?**", CampaignChoice(mine, find, upload))


# ---- adding a name ---------------------------------------------------------------------


class AddNameForm(discord.ui.Modal, title="Add a name"):
    name: discord.ui.TextInput[AddNameForm] = discord.ui.TextInput(
        label="Name", placeholder="For example: Belleros", max_length=100
    )
    others: discord.ui.TextInput[AddNameForm] = discord.ui.TextInput(
        label="Other names or nicknames (optional)",
        placeholder="Separate with commas. For example: Bell, the old knight",
        required=False,
        max_length=400,
    )
    secret: discord.ui.TextInput[AddNameForm] = discord.ui.TextInput(
        label="Disguises or secret identities (optional)",
        placeholder="Example: the hooded stranger. Players never learn who it really is.",
        required=False,
        max_length=400,
    )

    def __init__(self, campaign_id: str, *, secrets: bool) -> None:
        super().__init__(timeout=VIEW_TIMEOUT_S)
        self.campaign_id = campaign_id
        if not secrets:  # only the campaign's DMs deal in secret names
            self.remove_item(self.secret)

    async def on_error(  # type: ignore[override]  # a form's has no item (discord.py)
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        await _failed(interaction, error)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await _answer_first(interaction)  # (#1803) the campaign and name reads come after
        campaign = await _campaign_for(interaction, self.campaign_id)
        memory = _memory(interaction)
        if campaign is None or memory is None:
            return
        name = " ".join(self.name.value.split())
        # Only names everyone may know about: a secret one is never confirmed here.
        clash = await known_as(memory, campaign, name)
        if clash is not None:
            await _tell(interaction, already_known(name, clash))
            return
        secret = (
            split_names(self.secret.value) if sees_secrets(campaign, interaction.user.id) else []
        )
        view = KindPicker(
            self.campaign_id,
            name,
            split_names(self.others.value),
            secret,
            can_hide=sees_secrets(campaign, interaction.user.id),
        )
        await _send(interaction, view.prompt(), view)


async def known_as(memory: MemoryStore, campaign: Campaign, name: str) -> str | None:
    """The confirmed entry already called `name` (by a name everyone may know), if any."""
    return await memory.confirmed_name_for(campaign.guild_id, campaign.id, name_key(name))


def already_a_name(name: str, entry: str) -> str:
    """What ✏️ Spelled another way… says when the spelling typed is a name the campaign already
    has (#5133 slice 3c, as ruled), naming the entry too when the spelling is one of its others."""
    join = "Press 🔗 Same as a known name… to join them."
    if name_key(name) == name_key(entry):
        return f"**{_md(entry)}** is already a name in this campaign. {join}"
    return f"**{_md(name)}** is already a name for **{_md(entry)}**. {join}"


def already_known(name: str, entry: str) -> str:
    if name_key(name) == name_key(entry):
        return f"DMbot already knows **{_md(entry)}**. Open it with 🔍 Find a name."
    return (
        f"DMbot already knows **{_md(name)}** (another name for **{_md(entry)}**). Open it "
        "with 🔍 Find a name."
    )


# A state the DM flips on the kind step (#2321), so the form needs no switch (not every client
# draws one). Each label says what pressing does, as on the name card; no colon, the site's
# button check refuses one.
PLAYERS_KNOW = "🙈 Hide from players"
PLAYERS_DONT_KNOW = "👁️ Show to players"


class KindPicker(_Menu):
    def __init__(
        self,
        campaign_id: str,
        name: str,
        others: list[str],
        secret: list[str],
        *,
        can_hide: bool = False,
    ) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.name = name
        self.others = others
        self.secret = secret
        # A name the DM adds by hand starts unrevealed (#2404): the players meet it when it is
        # said at the table, or when the DM shows it.
        self.hidden = can_hide
        if can_hide:  # only a DM keeps an entry back from the players
            self.hide = _Button(
                self._flip_hidden,
                label=PLAYERS_DONT_KNOW,
                style=discord.ButtonStyle.success,
                row=1,
            )
            self.add_item(self.hide)
        self.pick = _Select(
            self._picked,
            placeholder="Pick one…",
            options=[
                discord.SelectOption(label=label, value=kind)
                for kind, label in KINDS.items()
                if kind != PC  # those are added with their player
            ],
        )
        self.add_item(self.pick)

    def prompt(self) -> str:
        """The question, and (to a DM) whether the name will be kept from the players."""
        text = f"**What is {_md(self.name)}?** Pick one to save it."
        if self.hidden:
            text += (
                "\n🙈 Hidden from players for now. Press Show to players when they should know it."
            )
        return text

    async def _flip_hidden(self, interaction: discord.Interaction) -> None:
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return
        if not sees_secrets(campaign, interaction.user.id):  # checked on every press
            await _tell(interaction, "Only the DM can change that.")
            return
        self.hidden = not self.hidden
        self.hide.label = PLAYERS_DONT_KNOW if self.hidden else PLAYERS_KNOW
        self.hide.style = (
            discord.ButtonStyle.success if self.hidden else discord.ButtonStyle.secondary
        )
        await interaction.response.edit_message(content=self.prompt(), view=self)

    async def _picked(self, interaction: discord.Interaction) -> None:
        await _answer_first(interaction, in_place=True)  # saves, then reloads names
        campaign = await _campaign_for(interaction, self.campaign_id)
        memory = _memory(interaction)
        if campaign is None or memory is None:
            return
        self.stop()
        try:
            entity = await save_name(
                memory, campaign, self.name, self.pick.values[0], self.others, self.secret,
                hidden=self.hidden and sees_secrets(campaign, interaction.user.id),
            )  # fmt: skip
        except MemoryRuleError as exc:
            await _replace(interaction, f"Couldn't save that: {exc}", None)
            return
        changed(interaction, campaign)
        # Its card, so fixing or removing it is one press away (#353).
        from dmbot.ui.name_card import show_card

        # What was saved, then the hint, then the rest: the card's note is cut to fit,
        # from the end (#353, #393).
        saved, *rest = saved_text(
            entity,
            self.others,
            self.secret,
            hidden=self.hidden and sees_secrets(campaign, interaction.user.id),
        ).split("\n")
        note = "\n".join([saved, MISTAKE_HINT, *rest])
        await show_card(interaction, campaign.id, entity.id, replace=True, note=note)


async def save_name(
    memory: MemoryStore,
    campaign: Campaign,
    name: str,
    kind: str,
    others: list[str],
    secret: list[str],
    *,
    played_by: int | None = None,
    hidden: bool = False,
) -> Entity:
    """Save a name the DM gave, with its other and secret names, as the DM's word. `hidden`:
    the players don't know it yet (#2321)."""
    gid, cid = campaign.guild_id, campaign.id
    written = await memory.add_entity(
        gid, cid, type=kind, name=name, source=DM, status=CONFIRMED, played_by=played_by,
        hidden_from_players=hidden,
    )  # fmt: skip
    entity = written.value
    # a player character joins the party, its player "pending" too (#3036, #3995)
    if played_by is not None or kind == PLAYER_CHARACTER:
        await memory.party_on_assignment(gid, cid)
    for other in others:
        await memory.add_alias(
            gid, cid, entity.id, other, kind="nickname", source=DM, status=CONFIRMED
        )
    for disguise in secret:
        await memory.add_alias(
            gid,
            cid,
            entity.id,
            disguise,
            kind="title",
            source=DM,
            status=CONFIRMED,
            secret=True,
            dm_chose_secret=True,
        )
    return entity


def saved_text(
    entity: Entity, others: list[str], secret: list[str], *, hidden: bool = False
) -> str:
    """What was saved. `hidden`: the DM asked for it hidden from the players (#2321). It is the DM's
    choice just made, not read back from the entry: who may see an entry is the lists' business
    (#2995), so this text never looks at a flag."""
    kind = KIND_SHORT.get(entity.kind_key, entity.kind_key)
    lines = [f"✅ DMbot will remember **{_md(entity.name)}** ({kind})."]
    if hidden:
        lines.append("🙈 Hidden from players. Only you see it.")
    if others:
        lines.append(f"DMbot also listens for: {', '.join(map(_md, others))}.")
    if secret:
        lines.append(
            f"🤫 Kept secret: **{', '.join(map(_md, secret))}** is really "
            f"**{_md(entity.name)}**. Only you see this. DMbot never puts it in the transcript."
        )
    return "\n".join(lines)


# ---- a player's character --------------------------------------------------------------


class _UserSelect(discord.ui.UserSelect[Any]):
    def __init__(self, on_pick: Any) -> None:
        super().__init__(placeholder="Pick the player…")
        self.on_pick = on_pick

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.on_pick(interaction, self.values[0])


class PlayerPicker(_Menu):
    def __init__(self, campaign_id: str, guild_id: int | None = None) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.add_item(_UserSelect(self.picked))
        if guild_id is not None:  # (#3004) a player who has not joined the server yet
            self.add_item(player_id.type_id_button(guild_id, self._allowed, self._typed))

    async def _allowed(self, interaction: discord.Interaction) -> bool:
        return await _campaign_for(interaction, self.campaign_id) is not None

    async def _typed(self, interaction: discord.Interaction, user_id: int, name: str) -> None:
        if await _campaign_for(interaction, self.campaign_id):
            self.stop()
            await interaction.response.send_modal(CharacterForm(self.campaign_id, user_id, name))

    async def picked(
        self, interaction: discord.Interaction, player: discord.User | discord.Member
    ) -> None:
        if player.bot:
            await _tell(interaction, "Pick a person, not a bot.")
            return
        if await _campaign_for(interaction, self.campaign_id):
            self.stop()
            await interaction.response.send_modal(
                CharacterForm(self.campaign_id, player.id, player.display_name)
            )


class CharacterForm(discord.ui.Modal, title="Add a player's character"):
    name: discord.ui.TextInput[CharacterForm] = discord.ui.TextInput(
        label="Character's name", placeholder="For example: Cerric", max_length=100
    )
    others: discord.ui.TextInput[CharacterForm] = discord.ui.TextInput(
        label="Nicknames (optional)",
        placeholder="Separate with commas. For example: Cer",
        required=False,
        max_length=400,
    )
    sheet: discord.ui.TextInput[CharacterForm] = discord.ui.TextInput(
        label="D&D Beyond link (optional)",
        placeholder="https://www.dndbeyond.com/characters/12345678",
        required=False,
        max_length=200,
    )

    def __init__(self, campaign_id: str, player_discord_id: int, player_name: str) -> None:
        super().__init__(
            title=logic.shorten(f"{player_name}'s character", 45), timeout=VIEW_TIMEOUT_S
        )
        self.campaign_id = campaign_id
        self.player_id = player_discord_id
        self.player_name = player_name

    async def on_error(  # type: ignore[override]  # a form's has no item (discord.py)
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        await _failed(interaction, error)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await _answer_first(interaction)  # (#1803) the save, and reading a sheet, come after
        campaign = await _campaign_for(interaction, self.campaign_id)
        memory = _memory(interaction)
        if campaign is None or memory is None:
            return
        others = split_names(self.others.value)
        try:
            entity = await save_name(
                memory, campaign, self.name.value, PC, others, [], played_by=self.player_id
            )
        except MemoryRuleError as exc:
            await _tell(interaction, f"Couldn't save that: {exc}")
            return
        changed(interaction, campaign)
        sheet_note = ""
        if self.sheet.value.strip():
            from dmbot.ui.sheets import dm_link

            sheet_note = "\n" + await dm_link(
                interaction, campaign.guild_id, campaign.id, entity.id, self.sheet.value
            )
        await _tell(
            interaction,
            f"✅ DMbot will remember **{_md(entity.name)}**, played by "
            f"**{_md(self.player_name)}**."
            + (f" It also listens for: {', '.join(map(_md, others))}." if others else "")
            + sheet_note,
        )


# ---- checking the names DMbot suggests --------------------------------------------------


SPELLED_OUT = name_words.SPELLED_OUT
REVIEW_LABEL_MAX = 25  # review buttons fit a phone (#394)


def _heard(entity: Entity) -> str:
    """ " · heard 3 times", from what the scan saved (only a count, never a name)."""
    text = " ".join(entity.description.split())
    return f" · {_md(text[:1].lower() + text[1:])}" if text else ""


HEARD_AS_SHOWN = name_words.HEARD_AS_SHOWN


def heard_line(times: int, typed: int, also: Sequence[str], *, written: bool = False) -> str:
    """How a waiting name was found (#5133 slice 3c): `name_words.heard_line`, with each other
    spelling in italics for Discord."""
    return name_words.heard_line(times, typed, also, written=written, mark=lambda a: f"*{_md(a)}*")


def singled_line(said: str, times: int) -> str:
    """The card's line for a thing or a place the story singles out with no name (#5173, as
    ruled; 🔖, since 📌 means "pinned as 100% truth"): "🔖 Not a name, but the story keeps coming
    back to it: “gemstone mine” (heard 4 times)." The quote is the story's own words as heard
    (`Entity.described`); counts only otherwise."""
    words = " ".join(said.split())
    times = max(times, 1)
    heard = "once" if times == 1 else f"{times} times"  # (as `name_words.heard_line` counts)
    return (
        f"🔖 Not a name, but the story keeps coming back to it: \u201c{_md(words)}\u201d "
        f"(heard {heard})."
    )


def heard_times(entity: Entity, found: Found | None = None) -> int:
    """How many times a waiting name was heard (`name_words.heard_times`)."""
    return name_words.heard_times(entity.description, None if found is None else found.times)


def background_kind(entity: Entity) -> str:
    """The kind a suggestion was given when it was read (npc, place…), or "" when it has none to
    confirm as (an idea, or nothing guessed): `name_words.guess_kind`."""
    return name_words.guess_kind(entity.source, entity.type, entity.role)


a_kind = name_words.a_kind
kind_label = name_words.kind_label


def _bold_kind(kind: str) -> str:
    article, _, word = a_kind(kind).partition(" ")
    return f"{article} **{word}**"


def spelled_fix(entity: Entity) -> str:
    """How someone spelled a pending suggestion at the table, when that differs from how it was
    heard (the note reads "Spelled out at the table: Brannoch"), else ""."""
    lead = f"{SPELLED_OUT}: "
    if not entity.description.startswith(lead):
        return ""
    spelling = entity.description[len(lead) :].strip()
    return spelling if name_key(spelling) != name_key(entity.name) else ""


def suggestion_text(
    entity: Entity,
    left: int,
    *,
    also: list[str] | None = None,
    match: Match | None = None,
    kind: str = "",
    spelled: bool = False,
    fix_to: str = "",
    places: str = "",
    context: str = "",
    tagged: str = "",
    scene: str = "",
    players: str = "",  # the DM's card only: the caller checks the DM (SuggestionReview.prepare)
    counts: tuple[int, int] | None = None,  # (times heard, typed) when kept (#5133 3b): 3c's line
    singled: bool = False,  # a thing or a place the story singled out, with no name (#5173)
    rules_word: bool = False,  # a rules word the session used like a name (#5214 part 2a)
    calendar_word: bool = False,  # a word of the campaign's calendar used like a name (#5378)
) -> str:
    # A name read from the DM's writing was read, not heard.
    verb = "written" if entity.source == BACKGROUND_SOURCE else "heard"
    others = (
        f"\nAlso {verb} as {', '.join(f'**{_md(a)}**' for a in also)}: saved with it."
        if also
        else ""
    )
    more = f"\n_{_plural(left - 1, 'more name')} after this one._" if left > 1 else ""
    # Someone spelled it out (#2168): the question says what the extra button does.
    if fix_to:
        question = (
            f"Someone spelled it out: **{_md(fix_to)}**. Fix the spelling, or keep it as heard?"
        )
    elif match is not None and spelled:
        question = (
            f"Sounds like **{_md(match.name)}**. Same name, spelled **{_md(entity.name)}**? "
            "Or a new name?"
        )
    elif match is not None:
        question = f"Sounds like **{_md(match.name)}**. The same, or new?"
    elif counts is not None:
        # (#5133 slice 3c: the question is on the title line, with how it was heard; with no
        # guess, the kind menu's own words say what to do: "Spelled Hrothgar? Pick what it is")
        question = ""
    else:
        question = (
            "Is this a name in your game?"
            if kind
            else "Is this a name in your game? Pick what it is to add it, or press 🚫 Not a name."
        )
    heard = (
        "" if fix_to else _heard(entity)
    )  # the note is the spelling: shown once, in the question
    if counts is not None:
        # (#5133 slice 3c: one name heard several ways is one line, its other spellings in it; a
        # card with its own question, "Sounds like" or spelled out, keeps it, under this line)
        line = heard_line(*counts, also or [], written=verb == "written")
        heard = f": a new name? {line}" if match is None and not fix_to else f"\n{line}"
        if singled:  # (it is no name: the card says so instead of asking "a new name?")
            heard = f"\n{singled_line(entity.described or entity.name, counts[0])}"
        others = ""
    read = f"\nDMbot's guess: {_bold_kind(kind)}." if kind else ""
    where = f"\n{places}" if places else ""  # where it was said (#2329), under the count
    # The sentence around a name read from the DM's text, held in memory since the reading (#2561).
    # (links kept as plain text too: a masked link in the DM's text must not become clickable)
    shown = discord.utils.escape_markdown(context, ignore_links=False)
    around = f"\nAround it in your text: \u201c{shown}\u201d" if context else ""
    seen = scene_line(scene)  # (DMbot's summary of the scene, #3596, above the places)
    # (`tagged`: the name with its tag, for a description such as "beggar woman", #3431)
    # (a description is titled as the story says it, "the gemstone mine", #5173)
    words = entity.described or entity.name  # (the mark; the name only if it was never written)
    title = _md(in_sentence(entity.name, words) if singled else tagged or entity.name)
    # What the players will be told of it (#2967, #3833): shown as written, never cut (the column
    # holds at most 120 characters), so confirming the name is confirming this line too. Nothing
    # extra for a name with no line: DMbot never makes one up.
    told = f"\nPlayers know: {_md(players)}" if players else ""
    if counts is not None and heard.startswith(":"):  # (the title line asks, then what's known)
        # (DMbot's guess right under it: a yes keeps it as that, so it is never a screen below)
        head, read = f"📝 **{title}**{heard}{told}{read}", ""
    else:
        head = f"📝 **{title}**{told}{heard}"
    ask = f"\n{question}" if question else ""
    if rules_word:  # (why DMbot asks about a word it otherwise leaves out, the Expert's words)
        ask = f"\n{RULES_WORD_LINE}{ask}"
    elif calendar_word:  # (#5221's words, only the noun changed: the ruling on #5378)
        ask = f"\n{CALENDAR_WORD_LINE}{ask}"
    text = f"{head}{seen}{where}{around}{others}{read}{ask}{more}"
    if seen and len(text) > SUGGESTION_MAX:  # the scene is the part left out of a long card
        text = f"{head}{where}{around}{others}{read}{ask}{more}"
    if around and len(text) > SUGGESTION_MAX:  # then the sentence around it, never the line itself
        text = f"{head}{where}{others}{read}{ask}{more}"
    return text


RULES_WORD_LINE = (
    "This is also a rules word. DMbot is asking because the session used it like a name."
)
CALENDAR_WORD_LINE = (
    "This is also a calendar word. DMbot is asking because the session used it like a name."
)
# a question's text stays under this (Discord's limit, with the group line after)
SUGGESTION_MAX = MESSAGE_MAX - 300
SCENE_TITLE = "📍 *DMbot's summary of the scene:*"


def scene_line(scene: str) -> str:
    """The scene as a card line ("" for none), as DMbot's own telling: escaped so the table's words
    in it cannot format or ping."""
    if not scene:
        return ""
    return f"\n{SCENE_TITLE} {_md(discord.utils.escape_mentions(scene))}"


async def scene_of(interaction: discord.Interaction, campaign: Campaign, entity: Entity) -> str:
    """The stored scene of this open question, or "" (none yet, answered, or a speaker stopped).
    Never raises: a card without its scene is still a card. DM-only, checked here: a review can be
    opened by a server manager who is not a DM."""
    memory = _memory(interaction)
    if memory is None or not sees_secrets(campaign, interaction.user.id):
        return ""  # (a server manager who is not a DM can open a review: they are not shown it)
    try:
        agreed = await _bot(interaction).consent.consenting(campaign.guild_id)
        found = await Scenes(memory).of(
            campaign.guild_id, campaign.id, ENTITY, [entity.id], opted_in=agreed
        )
    except Exception:
        log.exception("Couldn't read the scene of a question")
        return ""
    return found.get(entity.id, "")


async def tagged_name(memory: MemoryStore, campaign: Campaign, entity: Entity) -> str:
    """The name with a short tag when it is only a description ("beggar woman (on the dock in
    Termalaine)", #3431 ruling 2), else "". The tag comes from the entry's confirmed ties only: a
    waiting name's own note is the "heard 3 times" count shown beside it, not a context."""
    if not tags.needs_tag(entity):
        return ""
    bare = replace(entity, description="")
    ties = await memory.tag_ties(campaign.guild_id, campaign.id, [entity.id])
    shown = tags.tag_for(bare, ties.get(entity.id, ()), dm=True)
    return "" if shown == entity.name else shown


def _and(items: list[str]) -> str:
    """ "A", "A and B", "A, B and C"."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


# The singled-out card's answers (#5173, as ruled; this card only)
KEEP_IT = "✅ Keep it"
KEEP_PICK = "Keep it? Pick what it is"
GIVE_IT_A_NAME = "✏️ Give it a name…"
NOT_WORTH_KEEPING = "🚫 Not worth keeping"


def yes_spelled(name: str) -> str:
    """The new card's yes (#5133 slice 3c): "✅ Yes, spelled Hrothgar", or "✅ Yes, this spelling"
    when the name won't fit a phone's button."""
    label = f"✅ Yes, spelled {name}"
    return label if len(label) <= REVIEW_LABEL_MAX else "✅ Yes, this spelling"


def spelled_pick(name: str) -> str:
    """The new card's kind menu, when DMbot has no guess: one pick says yes to the spelling too."""
    fits = len(f"✅ Yes, spelled {name}") <= REVIEW_LABEL_MAX
    return f"Spelled {name}? Pick what it is" if fits else "This spelling? Pick what it is"


NOT_ASKED_SHOWN = 3  # spellings named in "won't ask about …"; then "or N more spellings"


def not_kept_note(name: str, described: str) -> str:
    """🚫 Not worth keeping, on a singled-out thing or place (#5173): "🚫 Not kept. DMbot won't
    ask about **the gemstone mine** again." `described`: the words as the story said them."""
    return f"🚫 Not kept. DMbot won't ask about **{_md(in_sentence(name, described))}** again."


def not_a_name_note(spellings: Sequence[str]) -> str:
    """ "🚫 Not a name. DMbot won't ask about Hrothgar, Rothgar or hroth gar again." (#5133 3c)"""
    named = [_md(s) for s in spellings]
    if len(named) > NOT_ASKED_SHOWN:
        shown = ", ".join(named[: NOT_ASKED_SHOWN - 1])
        rest = len(named) - (NOT_ASKED_SHOWN - 1)
        return f"🚫 Not a name. DMbot won't ask about {shown} or {rest} more spellings again."
    listed = named[0] if len(named) == 1 else ", ".join(named[:-1]) + f" or {named[-1]}"
    return f"🚫 Not a name. DMbot won't ask about {listed} again."


def kept_note(name: str, kind: str, also: Sequence[str]) -> str:
    """The new card's yes (#5133 slice 3c-2a): what was kept, and as what. Its other spellings are
    still kept as its other names here; 3c-2b turns them into "change to" rules and says so."""
    others = f" (also {_and([f'**{_md(a)}**' for a in also])})" if also else ""
    return f"✅ Kept **{_md(name)}**{others} as {a_kind(kind)}."


def _italic_and(spellings: Sequence[str]) -> str:
    return _and([f"*{_md(s)}*" for s in spellings])


def rules_note(name: str, kind: str, rules: Sequence[str], fixed: str) -> str:
    """The reply to the new card's yes (#5133 slice 3c-2b): `name_words.rules_note`, in Discord's
    markdown."""
    return name_words.rules_note(
        name,
        kind,
        rules,
        fixed,
        bold=lambda n: f"**{_md(n)}**",
        italic=lambda r: f"*{_md(r)}*",
        plain=_md,
    )


def not_kind_label(kind: str) -> str:
    """ "✏️ Not a place": change the kind just kept (#5133 slice 3c-2b, as ruled)."""
    return logic.shorten(f"✏️ Not {a_kind(kind)}", REVIEW_LABEL_MAX)


@dataclass(slots=True)
class _Kept:
    """The new card's last yes (#5133 slice 3c-2b), for ↩️ Undo, ✏️ Not a … and 🔁 Try again on
    the next card, until the next answer."""

    batch: int
    entity_id: str
    name: str
    kind: str
    rules: tuple[str, ...]
    session_id: str | None
    found: Found | None
    failed: bool = False
    undone: bool = False  # Undo ran; only this session's lines were left to put back
    joined: bool = False  # a "same as" from DMbot's top answers (#3603): Undo, no "Not a …"


MORE_OPTIONS = "more"  # the last choice of DMbot's best answers (#3603)
MORE_OPTIONS_TEXT = (
    "Search every name, see the scene and where it was said, or mark it as not worth tracking."
)
MORE_OPTIONS_TEXT_NO_SITE = MORE_OPTIONS_TEXT + " (This DMbot has no website address set.)"


def its_label(name: str) -> str:
    """ "✅ It's Hrothgar", shortened to fit a phone (the full name is in the question)."""
    return logic.shorten(f"✅ It's {name}", REVIEW_LABEL_MAX)


async def _review_match(memory: MemoryStore, campaign: Campaign, entity: Entity) -> Match | None:
    """The known name this suggestion sounds like (`card_match`, shared with the website's card,
    #5215)."""
    return await card_match(memory, campaign.guild_id, campaign.id, entity.id, entity.name)


async def start_review(
    interaction: discord.Interaction,
    campaign_id: str,
    *,
    bulk: bool = True,
    walk: Walk | None = None,
) -> None:
    memory = _memory(interaction)
    if memory is None:
        await _tell(interaction, NOT_AVAILABLE)
        return
    campaign = await _campaign_for(interaction, campaign_id)
    if campaign is None:
        return
    await _review(interaction, memory, campaign, bulk=bulk, walk=walk)


def _surest(entity: Entity, found: Found | None) -> tuple[int, int, int, str]:
    """The waiting list's order (#5133 slice 3c; design section 6): `name_words.surest`."""
    return name_words.surest(
        None if found is None else found.how,
        0 if found is None else heard_times(entity, found),
        entity.created_at,
        entity.name,
    )


async def _found(memory: MemoryStore, campaign: Campaign, entity: Entity) -> Found | None:
    """What made this waiting name a name (#5133 3b), or None. Never raises: a card without it is
    today's card."""
    try:
        return (await memory.name_found(campaign.guild_id, campaign.id, [entity.id])).get(entity.id)
    except Exception:
        log.exception("Couldn't read what made a name a name")
        return None


async def _review(
    interaction: discord.Interaction,
    memory: MemoryStore,
    campaign: Campaign,
    *,
    bulk: bool = True,
    walk: Walk | None = None,
) -> None:
    waiting = await memory.entities(campaign.guild_id, campaign.id, statuses=[PROPOSED])
    if not waiting and walk is not None:  # (answered meanwhile: on to the next part)
        await next_part(interaction, walk)
        return
    if not waiting:
        await _tell(interaction, "✅ No new names to check. DMbot suggests some after a session.")
        from dmbot.ui.name_background import offer_ready  # (it imports this module)

        await offer_ready(interaction, campaign.id)  # a backstory's connections, if ready
        return
    # Surest first (#5133 slice 3c): introduced or typed, then the most heard; a name with nothing
    # kept of what made it a name (the switch off, or from before) after them, as made
    try:
        found = await memory.name_found(campaign.guild_id, campaign.id, [e.id for e in waiting])
    except Exception:
        log.exception("Couldn't read what made the waiting names names")
        found = {}
    waiting.sort(key=lambda e: _surest(e, found.get(e.id)))
    if bulk and await _offer_add_all(interaction, memory, campaign, waiting, walk=walk):
        return
    view = SuggestionReview(campaign.id, [e.id for e in waiting], walk=walk)
    text = await view.prepare(interaction, campaign, memory, waiting[0])
    await _send(interaction, text, view)


async def add_all_groups(
    memory: MemoryStore, campaign: Campaign, waiting: Sequence[Entity]
) -> tuple[dict[str, list[str]], int]:
    """The waiting names an "Add all" may add, by kind (ids), and how many were left out because
    they sound like a known name (#3683): the rule of Discord's button, shared with the website's
    (#5276), so both add the same names. Only names with a kind guessed and nothing to look at
    first: not a player's character, not from the DM's own text, not spelled out."""
    by_kind: dict[str, list[str]] = {}
    looks_alike = 0
    for entity in waiting:
        kind = background_kind(entity)
        if (
            not kind
            or kind == PLAYER_CHARACTER  # its player is asked on its own card (#3553)
            or entity.source != "scan"
            or entity.description.startswith(SPELLED_OUT)
            or spelled_fix(entity)
        ):
            continue
        if await _review_match(memory, campaign, entity) is not None:
            looks_alike += 1  # (#3683: it stays out of "Add all", the rest still go)
            continue
        by_kind.setdefault(kind, []).append(entity.id)
    return by_kind, looks_alike


async def _offer_add_all(
    interaction: discord.Interaction,
    memory: MemoryStore,
    campaign: Campaign,
    waiting: Sequence[Entity],
    *,
    walk: Walk | None = None,
) -> bool:
    """The lore review's "✅ Add all 4 places" for the name scan's suggestions that were given a
    kind (#2937), opened by the same persistent "Check new names" button, so it works after a
    restart. Only names with nothing to look at first: one that sounds like a known name, or that
    someone spelled out, is checked on its own card. True when it was offered (its "Check them one
    by one" opens the cards); False when there is nothing to add in bulk."""
    from dmbot.ui.name_background import BulkConfirm  # (it imports this module)

    by_kind, looks_alike = await add_all_groups(memory, campaign, waiting)
    count = sum(len(ids) for ids in by_kind.values())
    # Two or more names that qualify, of any kinds, make the button (one name is one press on its
    # card). It used to need two of the SAME kind, which a mixed list of places and people never
    # has.
    if count < 2:
        return False
    left = (
        f" {_plural(looks_alike, 'name')} that sound{'s' if looks_alike == 1 else ''} like one "
        f"you know stay{'s' if looks_alike == 1 else ''} for you to check one by one."
        if looks_alike
        else ""
    )
    first = (
        progress(walk, 0, 0)  # (inside "Check everything": which part this is, #4192)
        + f"📝 **{_plural(len(waiting), 'new name')} to check.** DMbot guessed what {count} of "
        f"them are. Nothing is added until you press a button.{left}"
    )
    await _send(
        interaction,
        first,
        BulkConfirm(
            campaign.id,
            by_kind,
            walk=walk,
            first_words=first,
            total=len(waiting),
            extra_left=len(waiting) - count,  # (not guessed, or sounding like a known name)
            look_alike=looks_alike,
        ),
    )
    return True


class ChangeWordsForm(discord.ui.Modal, title="What is the whole name?"):
    """The name card's ✏️ Change the words (#2570): the name filled in, to extend or fix."""

    # (a modal has no body text, and the placeholder hides once the name is filled in)
    name: discord.ui.TextInput[ChangeWordsForm] = discord.ui.TextInput(
        label="Whole name, as it should read",
        placeholder="Add the words around it, or fix the spelling.",
        max_length=NAME_MAX,
    )

    def __init__(self, review: SuggestionReview, entity_id: str, start: str, heard: str) -> None:
        super().__init__(timeout=VIEW_TIMEOUT_S)
        self.review = review
        self.entity_id = entity_id
        self.heard = heard  # the longer form as heard, when one was picked
        self.name.default = start

    async def on_error(  # type: ignore[override]  # a form's has no item (discord.py)
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        await _failed(interaction, error)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.review.apply_words(interaction, self.entity_id, self.heard, self.name.value)


class SpelledForm(discord.ui.Modal, title="How is it spelled?"):
    """The new card's ✏️ Spelled another way… (#5133 slice 3c): the name filled in, to fix its
    spelling or add the words it is missing (it folds in ✏️ Change the words, #2570). Submitting
    keeps it under that spelling."""

    name: discord.ui.TextInput[SpelledForm] = discord.ui.TextInput(
        label="The name, spelled right",
        placeholder="Fix the spelling, or add words it's missing",
        max_length=NAME_MAX,
    )

    def __init__(self, review: SuggestionReview, entity_id: str, start: str) -> None:
        super().__init__(timeout=VIEW_TIMEOUT_S)
        self.review = review
        self.entity_id = entity_id
        self.name.default = start

    async def on_error(  # type: ignore[override]  # a form's has no item (discord.py)
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        await _failed(interaction, error)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.review.apply_words(interaction, self.entity_id, "", self.name.value, keep=True)


class GiveNameForm(discord.ui.Modal, title="Give it a name"):
    """✏️ Give it a name… on a singled-out thing or place (#5173, the ux-critic's words): empty and
    required, since it has no name to correct. What is typed becomes a real name (the description
    mark goes); typing the description itself changes nothing."""

    name: discord.ui.TextInput[GiveNameForm] = discord.ui.TextInput(
        label="Its name in your game",
        placeholder="For example: the Glittering Deep",
        max_length=NAME_MAX,
        required=True,
    )

    def __init__(self, review: SuggestionReview, entity_id: str, described: str) -> None:
        super().__init__(timeout=VIEW_TIMEOUT_S)
        self.review = review
        self.entity_id = entity_id
        self.described = described

    async def on_error(  # type: ignore[override]  # a form's has no item (discord.py)
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        await _failed(interaction, error)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if name_key(self.name.value) == name_key(self.described):
            await _tell(interaction, SAME_AS_DESCRIBED)
            return
        await self.review.apply_words(interaction, self.entity_id, "", self.name.value, keep=True)


SAME_AS_DESCRIBED = (
    "That's how the story already describes it. Type its name, or press ✅ Keep it to keep it as "
    "it is."
)


class GroupNameForm(discord.ui.Modal, title="What is the group called?"):
    """ "They're a group" (#3383, part 2): the DM names the group the listed names belong to."""

    name: discord.ui.TextInput[GroupNameForm] = discord.ui.TextInput(
        label="Group's name",
        placeholder="For example: The Heroes of Waterdeep",
        max_length=NAME_MAX,
    )

    def __init__(self, review: SuggestionReview, entity_id: str) -> None:
        super().__init__(timeout=VIEW_TIMEOUT_S)
        self.review = review
        self.entity_id = entity_id

    async def on_error(  # type: ignore[override]  # a form's has no item (discord.py)
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        await _failed(interaction, error)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.review.apply_group(interaction, self.entity_id, self.name.value)


class WordsPicker(_Menu):
    """Up to three likely longer names for the DM to pick from (#2570), or to type their own."""

    def __init__(self, review: SuggestionReview, entity: Entity, candidates: list[str]) -> None:
        super().__init__()
        self.review = review
        self.entity = entity
        self.candidates = candidates
        for i, words in enumerate(candidates):
            self.add_item(
                _Button(
                    partial(self._picked, words),
                    label=logic.shorten(f"{i + 1}. {words}", REVIEW_LABEL_MAX),
                    style=discord.ButtonStyle.primary,
                    row=i,
                )
            )
        self.add_item(
            _Button(self._own, label="✏️ Type it myself", style=discord.ButtonStyle.secondary, row=3)
        )
        self.add_item(
            _Button(self._back, label="↩ Back", style=discord.ButtonStyle.secondary, row=3)
        )

    async def _picked(self, words: str, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(
            ChangeWordsForm(self.review, self.entity.id, words, words)
        )

    async def _own(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(
            ChangeWordsForm(self.review, self.entity.id, self.entity.name, "")
        )

    async def _back(self, interaction: discord.Interaction) -> None:
        current = await self.review._current(interaction)
        if current is None:
            return
        campaign, memory, entity = current
        text = await self.review.prepare(interaction, campaign, memory, entity)
        await _replace(interaction, text, self.review)


class SuggestionReview(_Menu):
    """One suggested name at a time: Yes (then what it is), Same as…, Not a name, Later."""

    def __init__(
        self,
        campaign_id: str,
        entity_ids: list[str],
        *,
        walk: Walk | None = None,
        avoid: dict[str, str] | None = None,
    ) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.queue = entity_ids
        # DMbot's top answers for the current name (#3603), and the entries the DM just said were
        # wrong for a name (its id → the entry), so they are not offered again
        self.top: list[who_top.Top] = []
        self.avoid = avoid or {}
        self.walk = walk  # inside "Check everything" (#4192): a progress line and Stop for now
        self.total = len(entity_ids)
        self.later = 0  # left for another time this round
        self.match: Match | None = None  # the known name the current one sounds like
        self.known_kind = ""  # the kind a name from the DM's background already has (#2167)
        self.entity_id = ""  # the current suggestion, for "Where was it said?" (#3384)
        # After "These are separate names" (#3383): (batch, the list as it was, its id, the new
        # names' ids), for ↩ Undo until the next answer.
        self.split_undo: tuple[int, str, str, list[str]] | None = None
        self.is_list = False  # the current one reads as a list of names
        self.group: GroupHint | None = None  # a known group this list may be (#3383, part 2)
        self.undo_kind = "split"  # what ↩ Undo takes back: "split" or "group"
        self.name = ""  # the current suggestion's name, for the picker on its card (#2937)
        self.spelled = ""  # the spelling, when the current one was spelled out at the table (#2168)
        self.fix_to = ""  # how someone spelled this pending suggestion, when it differs (#2168)
        self.also: list[str] = []  # names heard with the current one
        self.places = name_places.Places()  # where the current one was said (#2329)
        self.refs: list[tuple[str, int | None]] = []  # its pointers, for "Where was it said?"
        self.lore_kept = False  # the sentence from the DM's upload is held for it (#4227)
        self.spellings: list[str] = []
        self.found: Found | None = None  # what made the current one a name (#5133 3b), or None
        self.singled = False  # a thing or place singled out, no name (#5173): its own answers
        self.kept: _Kept | None = None  # the last yes on a new card, until the next answer (3c-2b)
        self.ended = False  # the end's own steps (the walk's next part, an offer) ran once
        self._buttons()

    @property
    def new_card(self) -> bool:
        """The card of #5133 slice 3c: a name the after-session step kept what made it a name for,
        with no question of its own ("Sounds like…" and spelled-out cards keep theirs)."""
        if self.found is not None and self.singled:
            return True  # (a description has no "Sounds like" or spelled-out question, #5173)
        return self.found is not None and not self.fix_to and self.match is None

    def _added(self, entity: Entity) -> str:
        """ "**Oskar Vane** (also **Vane**)": every name confirmed with it."""
        also = f" (also {_and([f'**{_md(a)}**' for a in self.also])})" if self.also else ""
        return f"**{_md(entity.name)}**{also}"

    async def prepare(
        self,
        interaction: discord.Interaction,
        campaign: Campaign,
        memory: MemoryStore,
        entity: Entity,
    ) -> str:
        """The current suggestion's text, with its buttons set for it."""
        self.match = await _review_match(memory, campaign, entity)
        # A name read from the DM's background already has its kind; "Yes" confirms it as that.
        self.known_kind = name_words.card_guess(entity.source, entity.type, entity.role)
        self.name = entity.name
        self.spelled = entity.name if entity.description.startswith(SPELLED_OUT) else ""
        self.fix_to = spelled_fix(entity)
        own = name_key(entity.name)
        self.also = [
            a.text
            for a in await memory.aliases(campaign.guild_id, campaign.id, entity_id=entity.id)
            if a.key != own
        ]
        self.spellings = [entity.name, *self.also]
        self.found = await _found(memory, campaign, entity)
        self.top = []  # (set below, once the card's kind of question is known)
        self.singled = self.found is not None and self.found.how == name_reader.SINGLED_OUT
        self.refs = []
        self.places = await self._places(interaction, campaign, memory, entity)
        self.entity_id = entity.id
        self.is_list = len(split_list(entity.name, dm=True)) > 1  # (the store checks it again)
        self.group = await self._group_hint(campaign, memory, entity) if self.is_list else None
        context = self._context(interaction, campaign, entity)
        self.lore_kept = bool(context)
        self.top = await self._top_answers(interaction, campaign, memory, entity)
        self._buttons()
        text = suggestion_text(
            entity,
            len(self.queue),
            also=self.also,
            match=None if self.singled else self.match,
            spelled=bool(self.spelled),
            fix_to="" if self.singled else self.fix_to,
            kind=self.known_kind,
            places=self.places.text(),
            context=context,
            tagged=await tagged_name(memory, campaign, entity),
            scene=await scene_of(interaction, campaign, entity),
            players=(
                (entity.players_text or "") if sees_secrets(campaign, interaction.user.id) else ""
            ),
            counts=(
                (heard_times(entity, self.found), self.found.typed)
                if self.found is not None
                else None
            ),
            singled=self.singled,
            # (a name the reader found that is a rules word: it was offered on the reader's word
            # that the session used it like a name, #5214 part 2a)
            # (`entity.type` is the lore kind word, "npc" for a character, as `in_the_rules` needs;
            # the reader's own reasons only: the scan never hands on a rules word, so a name the
            # reader found that is a rules word was offered on its stated sense)
            rules_word=self.found is not None
            and self.found.how in name_reader.WHYS
            and not self.singled
            and name_reader.rules_word(
                entity.name, entity.type, (campaign.target_ruleset, campaign.fallback_ruleset)
            ),
            # (a name the reader found that is one of the campaign's calendar words: offered on the
            # reader's word that the session used it like a name, #5378)
            calendar_word=self.found is not None
            and self.found.how in name_reader.WHYS
            and not self.singled
            and name_key(entity.name) in await memory.calendar_keys(campaign.guild_id, campaign.id),
        )
        if self.group is not None:  # say which group, so "Yes, that group" has a "that"
            inside = _and([f"**{_md(logic.shorten(m, 40))}**" for m in self.group.members[:5]])
            text += (
                f"\n👥 Is this your group **{_md(logic.shorten(self.group.group_name, 60))}**? "
                f"Already in it: {inside}. Yes adds this to it."
            )
        done = self.total - len(self.queue) + 1
        return progress(self.walk, min(done, self.total), self.total) + text

    @staticmethod
    def _summaries(interaction: discord.Interaction) -> Any:
        """The card's one-sentence store, only while `DMBOT_CARD_SUMMARY` is on."""
        client = interaction.client
        if not getattr(getattr(client, "settings", None), "card_summary_on", False):
            return None
        return getattr(client, "card_summaries", None)

    async def _top_answers(
        self,
        interaction: discord.Interaction,
        campaign: Campaign,
        memory: MemoryStore,
        entity: Entity,
    ) -> list[who_top.Top]:
        """DMbot's best answers for this name (#3603), for a DM only: not for a list of names (it
        has its own answers), a thing singled out with no name, or a player's character. Never
        raises: no answers is today's card."""
        if self.is_list or self.singled or entity.role == PLAYER_CHARACTER:
            return []
        if not sees_secrets(campaign, interaction.user.id):
            return []
        try:
            return await who_top.top_for(
                memory,
                campaign.guild_id,
                campaign.id,
                entity,
                opted_in=await cast(Any, interaction.client).consent.consenting(campaign.guild_id),
                include_hidden=True,
                avoid=[self.avoid[entity.id]] if entity.id in self.avoid else (),
                summaries=self._summaries(interaction),
            )
        except Exception:
            log.exception("Couldn't work out DMbot's answers for a waiting name")
            return []

    @staticmethod
    def _context(interaction: discord.Interaction, campaign: Campaign, entity: Entity) -> str:
        """The sentence around this name in the DM's text, while it is still held (#2561). Only for
        the campaign's DMs: the text can hold secrets, and a server manager who is not a DM may
        be at the table (`sees_secrets`)."""
        held = getattr(interaction.client, "lore_context", None)
        if held is None or not sees_secrets(campaign, interaction.user.id):
            return ""
        return str(held.get(campaign.guild_id, entity.id))

    async def _places(
        self,
        interaction: discord.Interaction,
        campaign: Campaign,
        memory: MemoryStore,
        entity: Entity,
    ) -> name_places.Places:
        """Where the current suggestion was said, from the pointers kept with it; none for a
        name that has none (read from a background, or suggested before places were kept)."""
        transcripts = getattr(interaction.client, "transcripts", None)
        if transcripts is None:
            return name_places.Places()
        try:
            refs = await memory.mentions(campaign.guild_id, campaign.id, entity.id)
        except Exception:
            log.exception("Couldn't read where a suggested name was said")
            return name_places.Places()
        self.refs = list(refs)
        site = getattr(getattr(interaction.client, "settings", None), "site_url", "") or ""
        return await name_places.first_places(
            interaction.guild,
            transcripts,
            campaign.guild_id,
            campaign.id,
            refs,
            self.spellings,
            await cast(Any, interaction.client).consent.consenting(
                campaign.guild_id
            ),  # who agrees now
            site if isinstance(site, str) else "",
            first=self.found.line_ref if self.found is not None else None,
        )

    async def _where(self, interaction: discord.Interaction) -> None:
        """ "Where was it said?" (#3384): up to three places, newest first, in a private message.
        The DM only, checked on every press; counts only in the log."""
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return
        if not sees_secrets(campaign, interaction.user.id):  # DM only, not a server manager
            await _tell(interaction, logic.NO_CAMPAIGN_ACCESS)
            return
        await _answer_first(interaction)
        held = getattr(interaction.client, "lore_context", None)
        lore = source = ""
        if held is not None and sees_secrets(campaign, interaction.user.id):
            lore = str(held.get(campaign.guild_id, self.entity_id))
            source = str(held.source(campaign.guild_id, self.entity_id))
        memory = _memory(interaction)
        if memory is None:
            text = name_places.NOTHING_KEPT
        else:
            text = await name_origin.where_entry(
                interaction,
                campaign,
                memory,
                self.entity_id,
                self.spellings,
                refs=self.refs,
                lore=lore,
                lore_source=source,
                lore_card=True,
            )
        await interaction.followup.send(text, ephemeral=True)

    @property
    def shift(self) -> int:
        """Rows the top answers' menu takes above the card's own buttons (#3603)."""
        return 1 if self.top else 0

    def _top_menu(self) -> None:
        """DMbot's best answers as the first row: another name for an entry, or a new entry of a
        kind, most likely first; the last choice leads to the website's page for this name."""
        if not self.top:
            return
        options = [
            discord.SelectOption(
                label=logic.shorten(t.label, logic.OPTION_LABEL_MAX),
                value=str(n),
                description=who_top.CONFIDENCE_WORDS.get(t.confidence) or None,
            )
            for n, t in enumerate(self.top)
        ]
        options.append(discord.SelectOption(label="More options…", value=MORE_OPTIONS, emoji="🔎"))
        self.best = _Select(
            self._top_picked, placeholder="DMbot's best guesses…", options=options, row=0
        )
        self.add_item(self.best)

    def _buttons(self) -> None:
        self.clear_items()
        self._top_menu()
        if self.new_card:
            self._new_buttons()
        else:
            self._old_buttons()
        self._more_buttons()

    def _new_buttons(self) -> None:
        """Yes to this spelling, another spelling, or not a name (#5133 slice 3c, as ruled): with
        DMbot's guess, one press keeps it as that; without one, the kind menu is the yes."""
        name = self.name or "it"
        row = self.shift
        # A thing or a place singled out with no name (#5173, as ruled): nothing is being
        # spelled, so the three answers say so; "Give it a name…" makes it a real name
        singled = self.singled
        if self.known_kind:
            self.add_item(
                _Button(
                    self._yes,
                    label=KEEP_IT if singled else yes_spelled(name),
                    style=discord.ButtonStyle.success,
                    row=self.shift,
                )
            )
        else:
            self.kind = _Select(
                self._kind_picked,
                placeholder=logic.shorten(KEEP_PICK if singled else spelled_pick(name), 150),
                options=[
                    discord.SelectOption(label=label, value=kind) for kind, label in KINDS.items()
                ],
                row=self.shift,
            )
            self.add_item(self.kind)
            row = self.shift + 1
        self.add_item(
            _Button(
                self._spelled_another,
                label=GIVE_IT_A_NAME if singled else "✏️ Spelled another way…",
                style=discord.ButtonStyle.primary,
                row=row,
            )
        )
        self.add_item(
            _Button(
                self._no,
                label=NOT_WORTH_KEEPING if singled else "🚫 Not a name",
                style=discord.ButtonStyle.secondary,
                row=row,
            )
        )
        # Another kind than DMbot's guess (its own mark, so it never reads as another spelling),
        # and the answers for another time, on the next row; with no guess, "Later" goes up beside
        # the answers, so no row holds four buttons with the 📜 ones (#112)
        if self.known_kind:
            self.add_item(
                _Button(
                    self._pick_kind,
                    label="🏷️ Something else",
                    style=discord.ButtonStyle.secondary,
                    row=row + 1,
                )
            )
        self.add_item(
            _Button(
                self._same,
                label="🔗 Same as a known name…",
                style=discord.ButtonStyle.secondary,
                row=row + 1,
            )
        )
        later = row + 1 if self.known_kind else row
        self.add_item(
            _Button(self._later, label="⏳ Later", style=discord.ButtonStyle.secondary, row=later)
        )

    def _kept_buttons(self, *, row: int) -> None:
        """The last yes's answers, until the next answer (#5133 slice 3c-2b, as ruled)."""
        if self.kept is None:
            return
        if self.kept.failed:
            self.add_item(
                _Button(
                    self._try_again,
                    label="🔁 Try again",
                    style=discord.ButtonStyle.primary,
                    row=row,
                )
            )
        if not self.kept.joined:
            self.add_item(
                _Button(
                    self._not_kind,
                    label=not_kind_label(self.kept.kind),
                    style=discord.ButtonStyle.secondary,
                    row=row,
                )
            )
        self.add_item(
            _Button(self._undo_kept, label="↩️ Undo", style=discord.ButtonStyle.secondary, row=row)
        )

    def _old_buttons(self) -> None:
        if self.fix_to:  # someone spelled this suggestion out: fix its spelling first (#2168)
            buttons = [
                (self._fix_pending, "✏️ Fix spelling", discord.ButtonStyle.success),
                (self._yes, "✅ Yes, as heard", discord.ButtonStyle.primary),
                (self._same, "🔗 Same as a known name…", discord.ButtonStyle.secondary),
            ]
        elif self.match is not None:  # sounds like a known name: offer that first (#394)
            buttons = [
                (self._another, its_label(self.match.name), discord.ButtonStyle.success),
                (self._yes, "➕ New name", discord.ButtonStyle.primary),
                (self._same, "🔗 Another known name…", discord.ButtonStyle.secondary),
            ]
            if self.spelled:  # someone spelled it out: offer to fix the known name's spelling
                buttons.insert(
                    1,
                    (
                        self._fix_spelling,
                        "✏️ Fix spelling",
                        discord.ButtonStyle.primary,
                    ),
                )
        elif self.known_kind:  # read with a kind: say it, and let the DM change it (#2167)
            buttons = [
                (
                    self._yes,
                    logic.shorten(f"✅ Yes, {a_kind(self.known_kind)}", REVIEW_LABEL_MAX),
                    discord.ButtonStyle.success,
                ),
                (self._pick_kind, "✏️ Something else", discord.ButtonStyle.primary),
                (self._same, "🔗 Same as a known name…", discord.ButtonStyle.secondary),
            ]
        else:
            # No kind was guessed: the picker is on the card itself, so one press still adds it
            # (#2937). "Same as a known name" waits beside the "not now" answers below.
            buttons = []
            self.kind = _Select(
                self._kind_picked,
                placeholder=logic.shorten(f"What is {self.name or 'it'}? Pick to add it", 150),
                options=[
                    discord.SelectOption(label=label, value=kind) for kind, label in KINDS.items()
                ],
                row=self.shift,
            )
            self.add_item(self.kind)
            self.add_item(
                _Button(
                    self._same,
                    label="🔗 Same as a known name…",
                    style=discord.ButtonStyle.primary,
                    row=self.shift + 1,
                )
            )
        for handler, label, style in buttons:
            self.add_item(_Button(handler, label=label, style=style, row=self.shift))
        # The two "not now" answers on their own row, so a phone never cuts the labels.
        self.add_item(
            _Button(
                self._no,
                label="🚫 Not a name",
                style=discord.ButtonStyle.secondary,
                row=self.shift + 1,
            )
        )
        self.add_item(
            _Button(
                self._later,
                label="⏳ Later",
                style=discord.ButtonStyle.secondary,
                row=self.shift + 1,
            )
        )
        # The name may be longer or spelled differently than the scan found it (#2570).
        self.add_item(
            _Button(
                self._change_words,
                label="✏️ Change the words",
                style=discord.ButtonStyle.secondary,
                row=self.shift + 1,
            )
        )

    def _more_buttons(self) -> None:
        """What every card has below its answers: a list's own, Undo, and where it was said."""
        if self.is_list:  # a list the readers offered as one name (#3383)
            self.add_item(
                _Button(
                    self._split,
                    label="✂️ These are separate names",
                    style=discord.ButtonStyle.primary,
                    row=3,
                )
            )
        if self.is_list:  # the list may be one group (#3383, part 2)
            if self.group is not None:
                self.add_item(
                    _Button(
                        self._yes_group,
                        label="👥 Yes, that group",
                        style=discord.ButtonStyle.success,
                        row=4,
                    )
                )
            self.add_item(
                _Button(
                    self._make_group,
                    label="👥 They're a group",
                    style=discord.ButtonStyle.secondary,
                    row=4,
                )
            )
        self._kept_buttons(row=3 + self.shift)
        if self.split_undo is not None:  # until the next answer: the split can still be taken back
            self.add_item(
                _Button(
                    self._undo_split,
                    label="↩ Undo the split" if self.undo_kind == "split" else "↩ Undo the group",
                    style=discord.ButtonStyle.secondary,
                    row=3 + self.shift,
                )
            )
        if self.refs or self.lore_kept:  # only with something behind it (#4227)
            self.add_item(  # up to three places, newest first (#3384; was "More places", #2329)
                _Button(
                    self._where,
                    label="📜 Where was it said?",
                    style=discord.ButtonStyle.secondary,
                    row=2 + self.shift,
                )
            )
        if self.places.link:  # the session's page on the website
            self.add_item(
                discord.ui.Button(
                    label="📜 Open in transcript", url=self.places.link, row=2 + self.shift
                )
            )
        add_stop(self, self.walk)

    async def _current(
        self, interaction: discord.Interaction
    ) -> tuple[Campaign, MemoryStore, Entity] | None:
        campaign = await _campaign_for(interaction, self.campaign_id)
        memory = _memory(interaction)
        if campaign is None or memory is None:
            return None
        if not self.queue:
            await self._finish(interaction, None)
            return None
        self.kept = None  # (any answer to the card ends the last yes's Undo and "Not a …")
        entity = await memory.entity(campaign.guild_id, campaign.id, self.queue[0])
        if entity is None or entity.status != PROPOSED:
            self.queue.pop(0)
            self.split_undo = None  # a part is gone: the split can't be taken back as it was
            await self._next(interaction, campaign, memory, note=None)
            return None
        return campaign, memory, entity

    async def _next(
        self,
        interaction: discord.Interaction,
        campaign: Campaign,
        memory: MemoryStore,
        *,
        note: str | None,
    ) -> None:
        """Show the next suggestion still waiting, or say we're done."""
        while self.queue:
            entity = await memory.entity(campaign.guild_id, campaign.id, self.queue[0])
            if entity is not None and entity.status == PROPOSED:
                text = await self.prepare(interaction, campaign, memory, entity)
                await _replace(interaction, f"{note}\n\n{text}" if note else text, self)
                return
            self.queue.pop(0)
        await self._finish(interaction, note)

    async def _finish(self, interaction: discord.Interaction, note: str | None) -> None:
        # The last name's yes keeps its Undo and "Not a …" under the end (#5133 slice 3c-2b); a
        # press there comes back here, so the end's own steps (the walk's next part, an offer)
        # run once
        last: SuggestionReview | None = None
        if self.kept is not None:
            self.clear_items()
            self._kept_buttons(row=0)
            last = self
        else:
            self.stop()
        again, self.ended = self.ended, True
        if self.walk is not None:  # the walk says what is next; no "done" of its own
            await _replace(interaction, f"{note}\n\n{FINISHED}" if note else FINISHED, last)
            if again:
                return

            await next_part(interaction, self.walk)
            return
        if self.later:
            done = (
                f"Done for now. {_plural(self.later, 'name')} still waiting: run "
                "`/dmbot names` to check them later."
            )
        else:
            done = "✅ All checked. DMbot will listen for the names you said yes to."
        await _replace(interaction, f"{note}\n\n{done}" if note else done, last)
        if again:
            return
        from dmbot.ui.name_background import offer_ready  # (it imports this module)

        await offer_ready(interaction, self.campaign_id)  # a backstory's connections, if ready

    async def _saved(
        self,
        interaction: discord.Interaction,
        campaign: Campaign,
        memory: MemoryStore,
        note: str,
        kept: _Kept | None = None,
    ) -> None:
        self.split_undo = None  # an answer ends the chance to undo the split
        self.kept = kept  # (and the last yes's Undo, unless this answer is a new card's yes)
        decided = self.queue.pop(0)
        held = getattr(interaction.client, "lore_context", None)
        if held is not None:
            held.forget(campaign.guild_id, decided)  # decided: its sentence is not needed (#2561)
        await self._next(interaction, campaign, memory, note=note)

    async def _yes(self, interaction: discord.Interaction) -> None:
        # Saving and finding the next card can take over 3 seconds; Discord gives up then (#537).
        await _answer_first(interaction, in_place=True)
        current = await self._current(interaction)
        if current is None:
            return
        campaign, memory, entity = current
        if entity.role == PLAYER_CHARACTER:  # the text says it is a player's character (#3553)
            await self._ask_player(interaction, campaign, entity)
            return
        if self.known_kind:  # it was read with its kind: one press (#2167)
            await self._confirm_as(interaction, campaign, memory, entity, self.known_kind)
            return
        await self._ask_kind(interaction, entity)

    async def _pick_kind(self, interaction: discord.Interaction) -> None:
        """ "✏️ Something else": the kind picker, for a name that was read with another kind."""
        # Reading the campaign can take over 3 seconds; Discord gives up then (#537).
        await _answer_first(interaction, in_place=True)
        current = await self._current(interaction)
        if current is not None:
            await self._ask_kind(interaction, current[2])

    async def _ask_kind(
        self, interaction: discord.Interaction, entity: Entity, *, lead: str = ""
    ) -> None:
        self.clear_items()
        self.kind = _Select(
            self._kind_picked,
            placeholder=logic.shorten(f"What is {entity.name}?", 150),
            options=[
                discord.SelectOption(label=label, value=kind) for kind, label in KINDS.items()
            ],
        )
        self.add_item(self.kind)
        self.add_item(_Button(self._back, label="Back", style=discord.ButtonStyle.secondary))
        ask = f"**What is {_md(entity.name)}?**"
        await _replace(interaction, f"{lead}\n{ask}" if lead else ask, self)

    async def _ask_player(
        self, interaction: discord.Interaction, campaign: Campaign, entity: Entity
    ) -> None:
        """ "Who plays them?": a player character is confirmed with its player, never guessed."""
        self.clear_items()
        self.add_item(_UserSelect(self._player_picked))
        self.add_item(self._type_id(campaign, entity))
        self.add_item(_Button(self._back, label="Back", style=discord.ButtonStyle.secondary))
        await add_remembered(interaction, self, self._player_picked, campaign.guild_id)
        await _replace(interaction, f"**Who plays {_md(entity.name)}?**", self)

    async def _kind_picked(self, interaction: discord.Interaction) -> None:
        # Saving and finding the next card can take over 3 seconds; Discord gives up then (#537).
        await _answer_first(interaction, in_place=True)
        current = await self._current(interaction)
        if current is None:
            return
        campaign, memory, entity = current
        kind = self.kind.values[0]
        if kind == PC:  # who plays them?
            await self._ask_player(interaction, campaign, entity)
            return
        await self._confirm_as(interaction, campaign, memory, entity, kind)

    def _session_id(self) -> str | None:
        """The session the line that made it a name is in (#5133 3b), or None."""
        line = self.found.line_ref if self.found is not None else None
        pointer = name_places.parse_ref(line) if line else None
        return pointer.session_id if pointer is not None else None

    async def _session_lines(
        self, interaction: discord.Interaction, campaign: Campaign, session: str | None
    ) -> list[str] | None:
        """That session's lines, of the people who agree now, for the rule guard's word test only
        (`heard_fix.session_lines`). None when they can't be read: then no rule is made."""
        client = cast(Any, interaction.client)
        return await heard_fix.session_lines(
            getattr(client, "transcripts", None),
            client.consent,
            campaign.guild_id,
            campaign.id,
            session,
        )

    async def _fix_transcript(
        self,
        interaction: discord.Interaction,
        campaign: Campaign,
        memory: MemoryStore,
        kept: _Kept,
    ) -> str:
        """This session's cleaned transcript follows the rules just made (#5133 slice 3c-2b), in
        the yes's Undo (`heard_fix.fix_transcript`, which the website's yes calls too). Says what
        happened; never raises."""
        kept.failed = False

        async def waiting() -> None:
            await _replace(
                interaction, rules_note(kept.name, kept.kind, kept.rules, "fixing"), None
            )

        how = await heard_fix.fix_transcript(
            getattr(interaction.client, "transcripts", None),
            memory,
            campaign.guild_id,
            campaign.id,
            entity_id=kept.entity_id,
            session_id=kept.session_id,
            batch=kept.batch,
            rules=kept.rules,
            on_start=waiting,
        )
        kept.failed = how == heard_fix.FAILED
        return rules_note(kept.name, kept.kind, kept.rules, how)

    async def _kept_now(
        self, interaction: discord.Interaction
    ) -> tuple[Campaign, MemoryStore, _Kept] | None:
        """The last yes, for its buttons: the DM's, on this campaign."""
        await _answer_first(interaction, in_place=True)
        campaign = await _campaign_for(interaction, self.campaign_id)
        memory = _memory(interaction)
        kept = self.kept
        if campaign is None or memory is None:
            return None
        if kept is None:
            await _tell(interaction, GONE)
            return None
        if not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, logic.NO_CAMPAIGN_ACCESS)
            return None
        return campaign, memory, kept

    async def _try_again(self, interaction: discord.Interaction) -> None:
        """🔁 Try again: this session's transcript, again (what was fixed already is not changed
        twice: the old spelling is no longer there)."""
        now = await self._kept_now(interaction)
        if now is None:
            return
        campaign, memory, kept = now
        note = await self._fix_transcript(interaction, campaign, memory, kept)
        await self._next(interaction, campaign, memory, note=note)

    async def _undo_kept(self, interaction: discord.Interaction) -> None:
        """↩️ Undo: the name waits again, with its spellings, and the session's lines go back as
        they were. It is asked next."""
        now = await self._kept_now(interaction)
        if now is None:
            return
        campaign, memory, kept = now
        gid, cid = campaign.guild_id, campaign.id
        self.kept = None  # (taken at once: a second press finds nothing to undo)
        if not kept.undone:
            try:
                await memory.undo(gid, cid, kept.batch)
            except TooLateToUndo as exc:
                await _tell(interaction, str(exc))
                return
            except MemoryRuleError:
                await _tell(interaction, f"Not undone: **{_md(kept.name)}** was changed since.")
                return
            kept.undone = True
            self.queue.insert(0, kept.entity_id)
        note = f"↩️ Undone. **{_md(kept.name)}** is waiting again."
        transcripts = getattr(interaction.client, "transcripts", None)
        if transcripts is not None and kept.rules:
            try:
                await transcripts.undo_respell(gid, cid, kept.batch)
            except Exception:
                log.exception("Undo of a new name: couldn't put the session's lines back")
                # (the name is back; only the lines are left: ↩️ Undo again puts them back)
                note += " This session's transcript could not be put back: press ↩️ Undo again."
                self.kept = kept
        if (
            kept.found is not None and self.kept is None
        ):  # (what made it a name, gone with the yes: kept again)
            try:
                await memory.keep_name_found(gid, cid, kept.entity_id, kept.found)
            except Exception:
                log.exception("Undo of a new name: couldn't keep what made it a name again")
        self.ended = False  # (the name waits again: answering it ends the list again)
        changed(interaction, campaign)
        await self._next(interaction, campaign, memory, note=note)

    async def _not_kind(self, interaction: discord.Interaction) -> None:
        """✏️ Not a …: what the name just kept is, instead."""
        now = await self._kept_now(interaction)
        if now is None:
            return
        _campaign, _memory_unused, kept = now
        self.clear_items()
        self.kind = _Select(
            self._kind_changed,
            placeholder=logic.shorten(f"What is {kept.name}?", 150),
            options=[
                discord.SelectOption(label=label, value=kind)
                for kind, label in KINDS.items()
                # (a player's character is linked on its card; a DM-only kind never, once this
                # session's transcript, open to the whole server, says the name)
                if kind not in (PC, kept.kind) and kind not in DM_ONLY_TYPES
            ],
        )
        self.add_item(self.kind)
        self.add_item(_Button(self._back, label="Back", style=discord.ButtonStyle.secondary))
        await _replace(interaction, f"**What is {_md(kept.name)}?**", self)

    async def _kind_changed(self, interaction: discord.Interaction) -> None:
        now = await self._kept_now(interaction)
        if now is None:
            return
        campaign, memory, kept = now
        kind = self.kind.values[0]
        try:
            await memory.set_entity_type(
                campaign.guild_id, campaign.id, kept.entity_id, kind, source=DM
            )
        except MemoryRuleError as exc:
            await _tell(interaction, f"Couldn't change it. {exc}")
            return
        changed(interaction, campaign)
        self.kept = None  # (changed since: the yes's Undo would be refused)
        note = f"✏️ **{_md(kept.name)}** is now {a_kind(kind)}."
        await self._next(interaction, campaign, memory, note=note)

    def _type_id(self, campaign: Campaign, entity: Entity) -> _Button:
        """⌨️ Type a Discord ID, for a player who is not in the server yet (#3004). It is for this
        suggestion only: a confirmation that comes after the queue moved on links nothing."""

        async def allowed(interaction: discord.Interaction) -> bool:
            return await _campaign_for(interaction, self.campaign_id) is not None

        async def linked(interaction: discord.Interaction, user_id: int, name: str) -> None:
            await self._link_player(interaction, user_id, name, expected=entity.id)

        return player_id.type_id_button(campaign.guild_id, allowed, linked, self._back)

    async def _player_picked(
        self, interaction: discord.Interaction, player: discord.User | discord.Member
    ) -> None:
        if player.bot:
            await _tell(interaction, "Pick a person, not a bot.")
            return
        await self._link_player(interaction, player.id, player.display_name)

    async def _link_player(
        self, interaction: discord.Interaction, user_id: int, name: str, expected: str | None = None
    ) -> None:
        await _answer_first(interaction, in_place=True)  # (the save and the next card follow)
        current = await self._current(interaction)
        if current is None:
            return
        campaign, memory, entity = current
        if expected is not None and entity.id != expected:
            await _tell(interaction, "That one's already done.")
            return
        try:
            await memory.confirm_entity(
                campaign.guild_id, campaign.id, entity.id, PC, source=DM, played_by=user_id
            )
        except MemoryRuleError:
            await _tell(interaction, GONE)
            return
        await memory.party_on_assignment(campaign.guild_id, campaign.id)  # (a lore-only start)
        changed(interaction, campaign)
        note = f"✅ Added {self._added(entity)}, played by **{_md(name)}**."
        await self._saved(interaction, campaign, memory, note)
        from dmbot.ui import party_join  # ("Since when…?", #4537 slice 2b; lazy: it imports this)

        await party_join.ask_since_when(interaction, campaign, entity.id)

    async def _same(self, interaction: discord.Interaction) -> None:
        # Reading the campaign can take over 3 seconds; Discord gives up then (#537).
        await _answer_first(interaction, in_place=True)
        current = await self._current(interaction)
        if current is None:
            return
        campaign, memory, entity = current
        known = await memory.entities(campaign.guild_id, campaign.id, statuses=[CONFIRMED])
        if not known:
            await _tell(
                interaction,
                "DMbot doesn't know any names yet, so there's nothing to match. "
                "Add this one as a new name instead.",
            )
            return
        self.clear_items()
        self.same = _Select(
            self._same_picked,
            placeholder=logic.shorten(f"{entity.name} is the same as…", 150),
            options=[
                discord.SelectOption(
                    label=logic.shorten(e.name, logic.OPTION_LABEL_MAX),
                    value=e.id,
                    description=KIND_SHORT.get(e.kind_key, e.kind_key),
                )
                for e in ranked_same_as(entity.name, known)
            ],
        )
        self.add_item(self.same)
        self.add_item(_Button(self._back, label="Back", style=discord.ButtonStyle.secondary))
        await _replace(
            interaction,
            f"Which name is **{_md(entity.name)}** the same as? Not in the list? Press Back.",
            self,
        )

    async def _top_picked(self, interaction: discord.Interaction) -> None:
        """One of DMbot's best answers (#3603): another name for an entry, or a new entry of a
        kind, each one change with an Undo; or "More options…". DM only, checked on every press."""
        value = self.best.values[0]
        if value == MORE_OPTIONS:
            await self._more_options(interaction)
            return
        # Saving and finding the next card can take over 3 seconds; Discord gives up then (#537).
        await _answer_first(interaction, in_place=True)
        current = await self._current(interaction)
        if current is None:
            return
        campaign, memory, entity = current
        if not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, logic.NO_CAMPAIGN_ACCESS)
            return
        top = self.top[int(value)] if value.isdigit() and int(value) < len(self.top) else None
        if top is None:
            await _tell(interaction, GONE)
            return
        if top.target_id is not None:
            await self._same_as(interaction, top.target_id, undo=True)
            return
        await self._confirm_as(
            interaction, campaign, memory, entity, who_top.CARD_KIND[top.new_kind or ""]
        )

    async def _more_options(self, interaction: discord.Interaction) -> None:
        """The last choice (#3603): a private message with a link to the website's page for this
        name, where every name can be searched, the scene and where it was said are shown, and a
        name can be marked as not worth tracking. DM only."""
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return
        if not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, logic.NO_CAMPAIGN_ACCESS)
            return
        site = getattr(getattr(interaction.client, "settings", None), "site_url", "") or ""
        url = clarify_link(site if isinstance(site, str) else "", campaign.guild_id, campaign.id,
                           self.entity_id)  # fmt: skip
        await _answer_first(interaction)
        if not url:
            await interaction.followup.send(MORE_OPTIONS_TEXT_NO_SITE, ephemeral=True)
            return
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="🔎 Open on the website", url=url))
        await interaction.followup.send(MORE_OPTIONS_TEXT, view=view, ephemeral=True)

    async def _same_picked(self, interaction: discord.Interaction) -> None:
        await self._same_as(interaction, self.same.values[0])

    async def _another(self, interaction: discord.Interaction) -> None:
        """One press: the suggestion is another name for the known name it sounds like."""
        if self.match is None:
            await _tell(interaction, GONE)
            return
        await self._same_as(interaction, self.match.entity_id)

    async def _fix_pending(self, interaction: discord.Interaction) -> None:
        """Someone spelled out a pending suggestion (#2168): it takes that spelling, and the card
        comes back with the new name for the DM to answer. The DM decided; nothing is added."""
        current = await self._current(interaction)
        if current is None:
            return
        campaign, memory, entity = current
        spelling = spelled_fix(entity)
        if not spelling:
            await _tell(interaction, GONE)
            return
        try:
            await memory.rename_entity(
                campaign.guild_id, campaign.id, entity.id, spelling, source=DM
            )
        except MemoryRuleError as exc:
            await _tell(interaction, f"Couldn't change it. {exc}")
            return
        changed(interaction, campaign)
        await self._next(interaction, campaign, memory, note=f"✏️ Now spelled **{_md(spelling)}**.")

    async def _fix_spelling(self, interaction: discord.Interaction) -> None:
        """Someone spelled the name out at the table (#2168) and it sounds like a known name with
        another spelling: the known name takes this spelling as its main name and keeps the old
        spelling as another name, as ⭐ does. Merging keeps its guards."""
        if self.match is None:
            await _tell(interaction, GONE)
            return
        await self._same_as(interaction, self.match.entity_id, main=True)

    async def _same_as(
        self,
        interaction: discord.Interaction,
        keep_id: str,
        *,
        main: bool = False,
        undo: bool = False,
    ) -> None:
        """The DM said the suggestion is the same as a known entry: its names (and any
        heard with it) become that entry's other names. Merging keeps its guards
        (secret names, player characters) and can be undone."""
        current = await self._current(interaction)
        if current is None:
            return
        campaign, memory, entity = current
        gid, cid = campaign.guild_id, campaign.id
        keep = await memory.entity(gid, cid, keep_id)
        if keep is None or keep.status != CONFIRMED:
            await _tell(interaction, GONE)
            return
        names = [entity.name, *self.also]
        # Answer Discord at once (#351): a big merge can take longer than its 3 seconds.
        # Saying so in place also takes the menu away, so nothing is picked twice.
        await _replace(
            interaction, f"🔗 Joining **{_md(entity.name)}** into **{_md(keep.name)}**…", None
        )
        try:
            # One change: the merge and the names confirmed with it, so one undo.
            written = await memory.merge(
                gid,
                cid,
                keep.id,
                entity.id,
                source=DM,
                dm_said_same=True,
                confirm_keys=[name_key(n) for n in names],
            )
        except MemoryRuleError:
            await self._next(interaction, campaign, memory, note=NOT_JOINED)  # back in place
            return
        shown = _and([f"**{_md(n)}**" for n in names])
        verb = "are now names" if len(names) > 1 else "is now a name"
        note = f"✅ Got it: {shown} {verb} for **{_md(keep.name)}**."
        if secret := split_words.for_join(written.split):  # (#4043)
            note = f"{note}\n{secret}"
        if main:  # the spelled-out one becomes the main name; the old spelling stays (#2168)
            note = await self._respelled(memory, campaign, keep, entity.name, note)
        changed(interaction, campaign)
        kept = None
        if undo and written.batch is not None:  # (DMbot's top answers keep an Undo, #3603)
            kept = _Kept(
                written.batch, entity.id, entity.name, "", (), None, self.found, joined=True
            )
        await self._saved(interaction, campaign, memory, note, kept)

    async def _respelled(
        self, memory: MemoryStore, campaign: Campaign, keep: Entity, spelling: str, note: str
    ) -> str:
        """Make the merged-in spelling the main name, before the DM is answered. A failure leaves
        the merge as it is and says so."""
        try:
            for alias in await memory.aliases(campaign.guild_id, campaign.id, entity_id=keep.id):
                if alias.key == name_key(spelling) and alias.status == CONFIRMED:
                    await memory.set_main_name(
                        campaign.guild_id, campaign.id, keep.id, alias.id, source=DM
                    )
                    return (
                        f"✅ Got it: **{_md(keep.name)}** is now spelled **{_md(spelling)}**. "
                        f"The old spelling is still one of its names."
                    )
        except MemoryRuleError as exc:
            log.info("A spelled-out name could not be made the main name: %s", exc)
        except Exception:
            log.exception("Couldn't make a spelled-out name the main name")
        return f"{note} (Its spelling is unchanged: use ⭐ on its card to change it.)"

    def _quotes(self, entity: Entity) -> list[str]:
        """The words around this name that the card already shows, for the likely longer names:
        the transcript windows (their bold marks are dropped by `longer_names`)."""
        return list(self.places.windows)

    async def _spelled_another(self, interaction: discord.Interaction) -> None:
        """✏️ Spelled another way… (#5133 slice 3c): the form, with the name filled in."""
        current = await self._current(interaction)
        if current is None:
            return
        campaign, _memory_unused, entity = current
        if not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, "Only the DM can change a name.")
            return
        if self.singled:  # (no spelling to fix: a name to give, #5173)
            await interaction.response.send_modal(
                GiveNameForm(self, entity.id, entity.described or entity.name)
            )
            return
        await interaction.response.send_modal(SpelledForm(self, entity.id, entity.name))

    async def _change_words(self, interaction: discord.Interaction) -> None:
        """The name is longer or different (#2570): offer the likely longer names from the card's
        quotes, or go straight to the form when there are none."""
        current = await self._current(interaction)
        if current is None:
            return
        campaign, _memory_unused, entity = current
        if not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, "Only the DM can change a name.")
            return
        candidates = longer_names(self._quotes(entity), entity.name)
        if not candidates:
            await interaction.response.send_modal(ChangeWordsForm(self, entity.id, entity.name, ""))
            return
        await _replace(
            interaction,
            f"**What is the whole name?** DMbot heard **{_md(entity.name)}**. Tap the full name, "
            "or type it yourself. You can still change it before it is saved. Back changes "
            "nothing.\n" + "\n".join(f"{n}. {_md(c)}" for n, c in enumerate(candidates, 1)),
            WordsPicker(self, entity, candidates),
        )

    async def apply_words(
        self,
        interaction: discord.Interaction,
        entity_id: str,
        heard: str,
        words: str,
        *,
        keep: bool = False,
    ) -> None:
        """The DM saved the whole name (#2570): the card goes on with it, as with a fixed
        spelling. What was heard becomes a way it is said, so the Cleaner fixes it in later
        transcripts, and the old single word stops being offered where it is part of the new name
        (it is not marked "not a name": said alone elsewhere it can still be offered).

        `keep` (the new card's ✏️ Spelled another way…, #5133 slice 3c): the spelling is the DM's
        yes, so the name is kept under it at once, as DMbot's guess, or the kind is asked."""
        await _answer_first(interaction, in_place=True)
        current = await self._current(interaction)
        if current is None:
            return
        campaign, memory, entity = current
        if entity.id != entity_id or not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, GONE)
            return
        new = " ".join(words.split())
        if not new:
            await _tell(
                interaction,
                "Type the name, then press Submit."
                if keep
                else "The name was empty. Press ✏️ Change the words and type it.",
            )
            return
        if len(new) > NAME_MAX:
            await _tell(
                interaction,
                f"**{_md(logic.shorten(new, 60))}** is too long (the limit is {NAME_MAX} letters). "
                "Shorten it and try again.",
            )
            return
        if name_key(new) != name_key(entity.name):
            clash = await known_as(memory, campaign, new)
            if clash is not None:
                await _tell(
                    interaction, already_a_name(new, clash) if keep else already_known(new, clash)
                )
                return
        # The old word is part of the new name: keeping it as an old spelling would turn every
        # "Harrow" said alone into "Harrow's Keep".
        part = widens(entity.name, new)
        try:  # one change, so one Undo: the new name and how it was heard
            await memory.rename_entity(
                campaign.guild_id,
                campaign.id,
                entity.id,
                new,
                source=DM,
                keep_old=not part,
                also_known_as=" ".join(heard.split()),
            )
        except MemoryRuleError as exc:
            await _tell(interaction, f"Couldn't change it. {exc} Nothing was changed.")
            return
        changed(interaction, campaign)
        if keep:
            await self._keep_as_spelled(interaction, campaign, memory, entity.id)
            return
        await self._next(interaction, campaign, memory, note=f"✏️ Saved as **{_md(new)}**.")

    async def _keep_as_spelled(
        self, interaction: discord.Interaction, campaign: Campaign, memory: MemoryStore, eid: str
    ) -> None:
        """After ✏️ Spelled another way…: kept as DMbot's guess, or the kind is asked (one pick
        keeps it). A player's character is asked who plays them, as a yes would."""
        entity = await memory.entity(campaign.guild_id, campaign.id, eid)
        if entity is None or entity.status != PROPOSED:
            await _tell(interaction, GONE)
            return
        self.name = entity.name
        # (its other spellings as they are now: the one typed may have been one of them, and the
        # old spelling may be kept as another, so the reply names what was really kept)
        own = name_key(entity.name)
        self.also = [
            a.text
            for a in await memory.aliases(campaign.guild_id, campaign.id, entity_id=entity.id)
            if a.key != own
        ]
        if entity.role == PLAYER_CHARACTER:
            await self._ask_player(interaction, campaign, entity)
        elif self.known_kind:
            await self._confirm_as(interaction, campaign, memory, entity, self.known_kind)
        else:  # (the spelling is saved already: Back leaves it saved and the name waiting)
            await self._ask_kind(interaction, entity, lead=f"✏️ Saved as **{_md(entity.name)}**.")

    async def _confirm_as(
        self,
        interaction: discord.Interaction,
        campaign: Campaign,
        memory: MemoryStore,
        entity: Entity,
        kind: str,
    ) -> None:
        """Kept as `kind`, and the next card, with what was kept said above it. On a new card
        (#5133 slice 3c-2b) the other spellings heard become "change to" rules in the same change,
        and this session's transcript follows."""
        heard: list[str] | None = None
        may: list[str] = []
        session = self._session_id()
        if self.new_card and not self.also:
            heard = []  # (nothing else heard: no rule, but the yes still gets its Undo)
        elif self.new_card:
            lines = await self._session_lines(interaction, campaign, session)
            if lines is not None:  # (lines unread: today's yes, every spelling kept as a name)
                heard = list(self.also)
                may = heard_rules.may_be_rules(entity.name, heard, lines)
        try:
            written = await memory.confirm_entity(
                campaign.guild_id,
                campaign.id,
                entity.id,
                kind,
                source=DM,
                heard=heard,
                may_rule=may,
            )
        except MemoryRuleError:
            await _tell(interaction, GONE)
            return
        changed(interaction, campaign)  # the next card sees it at once
        if heard is not None and written.batch is not None:
            shown = in_sentence(entity.name, entity.described)  # ("the gemstone mine", #5173)
            kept = _Kept(written.batch, entity.id, shown, kind, written.rules, session, self.found)
            note = await self._fix_transcript(interaction, campaign, memory, kept)
            split = split_words.for_one(written.split)
            await self._saved(
                interaction, campaign, memory, "\n".join(filter(None, (note, split))), kept
            )
            return
        added = (
            kept_note(in_sentence(entity.name, entity.described), kind, self.also)
            if self.new_card
            else f"✅ Added {self._added(entity)}."
        )
        note = "\n".join(filter(None, (added, split_words.for_one(written.split))))
        await self._saved(interaction, campaign, memory, note)

    async def _split(self, interaction: discord.Interaction) -> None:
        """ "These are separate names" (#3383): a list offered as one name becomes a waiting name
        for each part, in one change that can be undone until a part is answered."""
        # Saving and finding the next card can take over 3 seconds; Discord gives up then (#537).
        await _answer_first(interaction, in_place=True)
        current = await self._current(interaction)
        if current is None:
            return
        campaign, memory, entity = current
        if not sees_secrets(campaign, interaction.user.id):  # the DM's call, as the store holds
            await _tell(interaction, logic.NO_CAMPAIGN_ACCESS)
            return
        try:
            written = await memory.split_waiting_name(
                campaign.guild_id, campaign.id, entity.id, source=DM
            )
        except MemoryRuleError:
            await _tell(interaction, GONE)
            return
        changed(interaction, campaign)
        done = written.value
        by_key = {lookup_key(e.name): e.id for e in await memory.entities(
            campaign.guild_id, campaign.id, statuses=[PROPOSED]
        )}  # fmt: skip
        made = [by_key[k] for p in done.made if (k := lookup_key(p)) in by_key]
        self.queue.pop(0)
        self.queue[:0] = made  # the new names are asked next
        if written.batch is not None:
            self.split_undo = (written.batch, entity.name, entity.id, made)
            self.undo_kind = "split"
        names = _and([f"**{_md(p)}**" for p in done.parts])
        held = _and([f"**{_md(p)}**" for p in done.joined]) if done.joined else ""
        extra = (
            f" {held} {'was' if len(done.joined) == 1 else 'were'} already known." if held else ""
        )
        await self._next(
            interaction, campaign, memory, note=f"✂️ OK, these are separate names: {names}.{extra}"
        )

    async def _group_hint(
        self, campaign: Campaign, memory: MemoryStore, entity: Entity
    ) -> GroupHint | None:
        """The known group this list is most likely to be, if any (read only; none on a failure)."""
        try:
            found = await memory.group_hints(campaign.guild_id, campaign.id, entity.id)
        except Exception:
            log.exception("Couldn't look for a group a list of names may be")
            return None
        return found[0] if found else None

    async def _yes_group(self, interaction: discord.Interaction) -> None:
        """ "Yes, that group" (#3383, part 2): the list is another name of the group."""
        # Saving and finding the next card can take over 3 seconds; Discord gives up then (#537).
        await _answer_first(interaction, in_place=True)
        current = await self._current(interaction)
        if current is None or self.group is None:
            return
        campaign, memory, entity = current
        if not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, logic.NO_CAMPAIGN_ACCESS)
            return
        try:
            written = await memory.join_group(
                campaign.guild_id, campaign.id, entity.id, self.group.group_id, source=DM
            )
        except MemoryRuleError as exc:
            await _tell(interaction, f"Couldn't add it to the group. {exc} Nothing was changed.")
            return
        await self._grouped(interaction, campaign, memory, entity, written)

    async def _make_group(self, interaction: discord.Interaction) -> None:
        """ "They're a group": no known group fits, so the DM names it."""
        current = await self._current(interaction)
        if current is None:
            return
        campaign, _, entity = current
        if not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, logic.NO_CAMPAIGN_ACCESS)
            return
        await interaction.response.send_modal(GroupNameForm(self, entity.id))

    async def apply_group(
        self, interaction: discord.Interaction, entity_id: str, group_name: str
    ) -> None:
        """The DM named the group (from `GroupNameForm`)."""
        await _answer_first(interaction, in_place=True)
        current = await self._current(interaction)
        if current is None:
            return
        campaign, memory, entity = current
        if entity.id != entity_id or not sees_secrets(campaign, interaction.user.id):
            await _tell(interaction, GONE)
            return
        name = " ".join(group_name.split())
        if not name:
            await _tell(
                interaction, "The group needs a name. Press 👥 They're a group and type it."
            )
            return
        try:
            written = await memory.make_group(
                campaign.guild_id, campaign.id, entity.id, name, source=DM
            )
        except MemoryRuleError as exc:
            await _tell(interaction, f"Couldn't make the group. {exc} Nothing was changed.")
            return
        await self._grouped(interaction, campaign, memory, entity, written)

    async def _grouped(
        self,
        interaction: discord.Interaction,
        campaign: Campaign,
        memory: MemoryStore,
        entity: Entity,
        written: Written[GroupJoined],
    ) -> None:
        """After the list became a group: the parts that are new are asked next, and ↩ Undo."""
        changed(interaction, campaign)
        done = written.value
        by_key = {lookup_key(e.name): e.id for e in await memory.entities(
            campaign.guild_id, campaign.id, statuses=[PROPOSED]
        )}  # fmt: skip
        made = [by_key[k] for p in done.made if (k := lookup_key(p)) in by_key]
        self.queue.pop(0)
        self.queue[:0] = made
        self.split_undo = None
        if written.batch is not None:
            self.split_undo = (written.batch, entity.name, entity.id, made)
            self.undo_kind = "group"
        shown = [logic.shorten(p, 40) for p in done.parts[:8]]
        more = f" and {len(done.parts) - 8} more" if len(done.parts) > 8 else ""
        names = (_and([f"**{_md(p)}**" for p in shown]) + more) if shown else ""
        group = logic.shorten(done.group_name, 60)
        extra = (
            f" Not added: {_and([f'**{_md(p)}**' for p in done.skipped])}." if done.skipped else ""
        )
        await self._next(
            interaction,
            campaign,
            memory,
            note=f"👥 Saved: **{_md(group)}** is a group of {names}.{extra}",
        )

    async def _undo_split(self, interaction: discord.Interaction) -> None:
        """Take the split back while none of its parts has been answered."""
        # Saving and finding the next card can take over 3 seconds; Discord gives up then (#537).
        await _answer_first(interaction, in_place=True)
        campaign = await _campaign_for(interaction, self.campaign_id)
        memory = _memory(interaction)
        if campaign is None or memory is None:
            return
        if not sees_secrets(campaign, interaction.user.id):  # the DM's change, the DM's undo
            await _tell(interaction, logic.NO_CAMPAIGN_ACCESS)
            return
        # Read and clear the undo in one step with no await between, so two quick presses that
        # both answered Discord first cannot both undo the same split.
        pending, self.split_undo = self.split_undo, None
        if pending is None:  # a second press, or an old card
            await _tell(interaction, GONE)
            return
        batch, name, original, made = pending
        try:
            if self.undo_kind == "group":
                await memory.undo(campaign.guild_id, campaign.id, batch)
            else:
                await memory.undo_split(campaign.guild_id, campaign.id, batch, name)
        except MemoryRuleError:
            await _tell(
                interaction,
                "Can't undo: a part was answered, or it was changed since. "
                "Change the names by hand if you need to.",
            )
            return
        changed(interaction, campaign)
        self.queue = [original, *(q for q in self.queue if q not in made)]
        undone = "Group undone" if self.undo_kind == "group" else "Split undone"
        await self._next(
            interaction, campaign, memory, note=f"↩ {undone}. Back to **{_md(name)}**."
        )

    async def _no(self, interaction: discord.Interaction) -> None:
        # Saving and finding the next card can take over 3 seconds; Discord gives up then (#537).
        await _answer_first(interaction, in_place=True)
        current = await self._current(interaction)
        if current is None:
            return
        campaign, memory, entity = current
        try:
            await memory.set_entity_status(
                campaign.guild_id, campaign.id, entity.id, REJECTED, source=DM
            )
        except MemoryRuleError:
            await _tell(interaction, GONE)
            return
        changed(interaction, campaign)
        if entity.described:  # (#5173: a description is not kept, not "not a name")
            note = not_kept_note(entity.name, entity.described)
        elif self.new_card:  # (#5133 slice 3c: every spelling heard, as ruled)
            note = not_a_name_note([entity.name, *self.also])
        else:
            names = _and([f"**{_md(n)}**" for n in [entity.name, *self.also]])
            verb = "aren't names" if self.also else "isn't a name"
            note = (
                f"🚫 OK, {names} {verb}. DMbot won't suggest {'them' if self.also else 'it'} again."
            )
        await self._saved(interaction, campaign, memory, note)

    async def _later(self, interaction: discord.Interaction) -> None:
        # Saving and finding the next card can take over 3 seconds; Discord gives up then (#537).
        await _answer_first(interaction, in_place=True)
        current = await self._current(interaction)
        if current is None:
            return
        campaign, memory, entity = current
        self.split_undo = None
        self.later += 1
        self.kept = None
        self.queue.pop(0)  # this round only; it's still waiting next time
        try:  # and remembered, so it no longer holds a recap back (#2174)
            await memory.defer_name(campaign.guild_id, campaign.id, entity.id)
        except Exception:
            log.exception("Couldn't remember a name left for later")
        await self._next(interaction, campaign, memory, note=None)

    async def _back(self, interaction: discord.Interaction) -> None:
        # Reading the campaign can take over 3 seconds; Discord gives up then (#537).
        await _answer_first(interaction, in_place=True)
        kept = self.kept  # (Back is no answer: the last yes keeps its Undo and "Not a …")
        current = await self._current(interaction)
        if current is None:
            return
        self.kept = kept
        campaign, memory, _ = current
        await self._next(interaction, campaign, memory, note=None)


class ReviewButton(
    discord.ui.DynamicItem[discord.ui.Button[discord.ui.View]],
    template=r"dmbot:names:review:(?P<campaign>[0-9a-f]{32})",
):
    """In the DM Bot channel after a session: opens the check privately for a DM of the
    campaign. Works after a restart (the campaign is in the button's ID)."""

    def __init__(self, campaign_id: str) -> None:
        super().__init__(
            discord.ui.Button(
                label="📝 Check new names",
                style=discord.ButtonStyle.primary,
                custom_id=f"dmbot:names:review:{campaign_id}",
            )
        )
        self.campaign_id = campaign_id

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: discord.ui.Item[Any], match: re.Match[str]
    ) -> ReviewButton:
        return cls(match["campaign"])

    async def callback(self, interaction: discord.Interaction) -> Any:
        # Only a DM of the campaign, on every press: this button now sits in the DM Bot channel,
        # which the campaign's people can read, and a server manager who is not a DM must not be
        # able to open the names to check (#3874).
        guild_id = await guild_id_for(interaction, self.campaign_id)  # (a private chat has none)
        campaign = (
            await _bot(interaction).campaigns.get(guild_id, self.campaign_id)
            if guild_id is not None
            else None
        )
        if campaign is None or not logic.can_run(campaign, interaction.user.id, False):
            await _tell(interaction, "Only the DM can answer this.")
            return
        await start_review(interaction, self.campaign_id)


class RecapNamesButton(
    discord.ui.DynamicItem[discord.ui.Button[discord.ui.View]],
    template=r"dmbot:names:recap:(?P<guild>[0-9]{1,20}):(?P<campaign>[0-9a-f]{32})",
):
    """The same check, in the private message the DM gets when a recap used names DMbot didn't
    know (#2027). A private message has no server, so the server is in the button's ID. Only a DM
    of the campaign may use it; it works after a restart."""

    def __init__(self, guild_id: int, campaign_id: str) -> None:
        super().__init__(
            discord.ui.Button(
                label="📝 Check new names",
                style=discord.ButtonStyle.primary,
                custom_id=f"dmbot:names:recap:{guild_id}:{campaign_id}",
            )
        )
        self.guild_id, self.campaign_id = guild_id, campaign_id

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: discord.ui.Item[Any], match: re.Match[str]
    ) -> RecapNamesButton:
        return cls(int(match["guild"]), match["campaign"])

    async def callback(self, interaction: discord.Interaction) -> Any:
        memory = _memory(interaction)
        if memory is None:
            await _tell(interaction, NOT_AVAILABLE)
            return
        campaign = await _bot(interaction).campaigns.get(self.guild_id, self.campaign_id)
        if campaign is None or not logic.can_run(campaign, interaction.user.id, False):
            await _tell(interaction, logic.NO_CAMPAIGN_ACCESS)
            return
        if interaction.guild is None:
            _PRIVATE_SERVERS[campaign.id] = campaign.guild_id  # so the cards' buttons work here
        await _review(interaction, memory, campaign)


def recap_names_dm_view(guild_id: int, campaign_id: str) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(RecapNamesButton(guild_id, campaign_id))
    return view


def review_view(campaign_id: str) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(ReviewButton(campaign_id))
    return view


def held_back_text(names: list[str]) -> str:
    """For the DM screen, when names came from what was said (#1364): the same check as the name
    scan's, but it says why some of what was said is not asked yet. Names only, no claims."""
    shown = ", ".join(f"**{_md(n)}**" for n in names[:5])
    more = f" and {len(names) - 5} more" if len(names) > 5 else ""
    return (
        f"📝 **{_plural(len(names), 'new name')} to check** from this session: {shown}{more}.\n"
        "What was said about them is held back until you check them. Say which are in your "
        "game: the check opens privately for the DM."
    )


def held_back_count_text(count: int) -> str:
    """`held_back_text` with no names, for the worker's outbox row (#4904 3b-4b): a row carries no
    word of the story, so the private message says how many and the check, which lists them,
    opens from its button. Private to the DMs, like the one with names."""
    return (
        f"📝 **{_plural(count, 'new name')} to check** from this session. What was said about "
        "them is held back until you check them. Say which are in your game: the check opens "
        "privately for the DM."
    )


def held_back_pointer(count: int) -> str:
    """The line in the DM Bot channel, which the campaign's people read: how many, never which
    (#3874 E1). The names and the check are in the DMs' private message."""
    what = "new name" if count == 1 else "new names"
    return f"📝 {count} {what} to check from this session. DMs: it is in your private message."


def recap_names_text(count: int) -> str:
    """For the DM Bot channel when a recap used names DMbot didn't know yet (#2027): the names are
    listed on the DM's recap page, not here, so nothing is spoiled for players who peek."""
    return (
        f"📝 **{_plural(count, 'new name')} in the recap.** Said at your table, and DMbot "
        "doesn't know them yet. Tap **Check new names** to say which are in your game. "
        "Only you will see them."
    )


def recap_names_reminder(count: int) -> str:
    return (
        f"📝 **{_plural(count, 'new name')}** from the last recap "
        f"{'is' if count == 1 else 'are'} still unchecked. Tap **Check new names** when you "
        "have a moment."
    )


def private_after_session_text(names: list[str], where: str = "your last session") -> str:
    """The same question, in the DM's private chat (#3210): nobody else reads it, so nothing here
    is held back. Names only, as on the DM screen. It says "your last session", not "this
    session", because the DM may read it later."""
    shown = ", ".join(f"**{_md(n)}**" for n in names[:5])
    more = f" and {len(names) - 5} more" if len(names) > 5 else ""
    ask = "say if it is in your game" if len(names) == 1 else "say which are in your game"
    return (
        f"📝 **{_plural(len(names), 'new name')} to check** from {where}: {shown}{more}.\n"
        f"Press the button to {ask}. DMbot will spell {'it' if len(names) == 1 else 'them'} right."
    )


def counts_after_session_text(count: int, where: str = "your last session") -> str:
    """The same question where the campaign's people can read it (the DM Bot channel, when no DM
    can be reached privately, or after an import, #3874): a count and nothing else, never a name.
    `where` finishes "from ...": "your last session" or "your imported sessions"."""
    return (
        f"📝 **{_plural(count, 'new name')} to check** from {where}.\n"
        "Press the button to say which are in your game. The check opens privately for the DM."
    )


def after_session_text(names: list[str], where: str = "this session") -> str:
    """For the DM screen (players may see it under peek; the names come from the
    transcript anyone can read, so nothing is spoiled)."""
    shown = ", ".join(f"**{_md(n)}**" for n in names[:5])
    more = f" and {len(names) - 5} more" if len(names) > 5 else ""
    return (
        f"📝 **{_plural(len(names), 'new name')} to check** from {where}: {shown}{more}.\n"
        "Say which are in your game, so DMbot spells them right. The check opens privately "
        "for the DM."
    )


def names_cut_note(count: int) -> str:
    """The import notice's line for names the name scan heard past its limit (#5055 A and B;
    Supervisor's rulings): they wait behind 📝 More names in ❓ Questions for you, never dropped
    silently. The count is summed over the import's sessions, so a name said in several of them can
    count more than once: hence "as many as". A count, never a name: the notice may be in the DM Bot
    channel."""
    more = "1 more name is" if count == 1 else f"{count} more names are"
    return (
        f"As many as {more} waiting. DMbot lists up to {MAX_SUGGESTIONS} new names from each "
        "session: press 📝 More names in ❓ Questions for you to check the rest."
    )
