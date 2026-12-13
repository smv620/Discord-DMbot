"""📜 From a story or background (#2167): a DM gives DMbot their campaign's background or backstory
and DMbot suggests the names in it for 📝 Check new names. Nothing is confirmed without the DM.

The text is the DM's own, read once and never kept; only the names the DM says yes to, and each
name's short quote until it is decided, are stored. A PDF's maps, tables and handouts are the one
exception, when kept pictures are set up: kept for the campaign's DMs alone, and the offer says so
before the DM's yes (#4003 slice c). A published book or adventure is a different
path (the Shared story switch, with its rights confirmation). Only the campaign's DMs; counted
against the campaign's AI allowance like the other name features; the log has counts only.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from functools import partial
from typing import TYPE_CHECKING, Any, cast

import discord

from dmbot import credits
from dmbot.ai import FEATURE_TIERS, AIError, Feature
from dmbot.campaigns import Campaign
from dmbot.campaigns.models import OWN_WRITING, CampaignError, fingerprint
from dmbot.memory import background as bg
from dmbot.memory import backstory_keep as keep
from dmbot.memory import (
    bias_read,
    descriptions,
    kin,
    lore_context,
    lore_knowledge,
    lore_pc_names,
    lore_read,
    map_fact_store,
    map_facts,
    name_reader,
    name_trace,
    party_icons,
    pdf_pictures,
    picture_read,
    picture_vision,
    place_levels,
    place_words,
    pronouns,
    route_condition,
    route_words,
    secret_questions,
    story_chain,
    trace_note,
    traits_read,
    who_ask,
    who_resolve,
    who_step,
    world_reveal,
)
from dmbot.memory import description_from as dfrom
from dmbot.memory import reputation_words as feeling_words
from dmbot.memory import spellings as place_spellings_mod
from dmbot.memory import trait_offers as trait_offers_mod
from dmbot.memory import unnamed as unnamed_mod
from dmbot.memory.backstory_links import (
    DONE,
    FULL,
    QUOTE_MAX,
    UPLOAD_MAX,
    BackstoryLinks,
    NewLink,
    NewWhich,
    Waiting,
    WhichWaiting,
)
from dmbot.memory.end_match import bare, usable_alias
from dmbot.memory.link_words import TRAVELS_WITH_MEANS, link_words
from dmbot.memory.lookup import CampaignLookup, NameEntry
from dmbot.memory.models import BACKGROUND_NOTE as BACKGROUND
from dmbot.memory.models import (
    BACKGROUND_SOURCE,
    CLASS,
    CONFIRMED,
    DESCRIPTION_MAX,
    DM,
    LANGUAGE,
    NEEDS_A_LOOK,
    PLAYER_CHARACTER,
    PROPOSED,
    REJECTED,
    SPECIES,
    UPLOAD_OWN_WRITING,
    UPLOAD_UNKNOWN,
    Alias,
    Entity,
    MemoryRuleError,
    MoreNames,
    NewName,
    Relation,
    Trait,
    name_key,
)
from dmbot.memory.ontology import ACTIVE, DISGUISED_AS, FALLBACK_PREDICATE, Ontology, check_named
from dmbot.memory.pronouns import is_pronoun
from dmbot.memory.store import (
    TRAVELS_WITH,
    MemoryStore,
    companion_end,
    companion_order,
    companion_refusal,
    name_refusal,
    refusal_for_log,
)
from dmbot.memory.which_else import COULD_NOT_KEEP, none_of_these
from dmbot.mentions import NO_PINGS
from dmbot.pictures.keeper import Context as PictureContext
from dmbot.ui import logic, split_words
from dmbot.ui import secret_questions as secret_questions_ui
from dmbot.ui.check_everything import add_stop, next_part, progress
from dmbot.ui.claims_review import knower_icon
from dmbot.ui.dmbot_commands import VIEW_TIMEOUT_S, _bot, _Button, _Menu, _send, _tell
from dmbot.ui.name_lists import (
    AI_AT_ONCE,
    BUSY,
    LIMIT,
    LINK_MAX,
    NO_AI_FOR_DOCUMENTS,
    PASTE_MAX,
    Upload,
    end_ai_read,
    read_attachment,
    read_link_once,
    start_ai_read,
)
from dmbot.ui.names import (
    REVIEW_LABEL_MAX,
    RecapNamesButton,
    _campaign_for,
    _md,
    _memory,
    changed,
    start_review,
)
from dmbot.ui.who_knows import player_characters
from dmbot.waiting import WaitingMessage, message_is_gone
from dmbot.walk import Walk
from dmbot.word_end import in_the_middle

if TYPE_CHECKING:
    from dmbot.memory import session_progress

log = logging.getLogger(__name__)

# No change for this long is named as a stall in the waiting message (#2564): a pass-1 call may
# take minutes (the careful model), so it is longer than the 10 s between edits by a good margin.
STALL_AFTER_S = 240.0
# The who-is-it lookups stop this long before the read's own time limit, so the summary can still
# be shown inside Discord's 15 minutes (#2790).
WHO_SUMMARY_MARGIN_S = 60.0
# The pictures' read (#4003) shares the upload's one time limit: it must end by this long after
# the wait began, leaving the steps after it (the knowledge sorting, who is who: 4 minutes) their
# time, and is skipped with less than `PICTURES_MIN_S` left.
PICTURES_UNTIL_S = lore_read.LORE_TIME_LIMIT_S - 240.0
PICTURES_MIN_S = 60.0
# Reading a PDF's pictures (#4003 slice b) runs beside the text read, from the same start, so it
# never adds to the upload's one time limit; no call runs past this, and the names read from them
# (`PICTURES_UNTIL_S`) come after.
PICTURE_READ_UNTIL_S = 240.0


NOT_A_BOOK = "your own notes or background, not a published book"
ONLY_DMS = "Only a DM of this campaign can do that."
QUOTE_SHOWN = 200  # a long quote must not push the buttons off a phone
MAX_BULK_BUTTONS = 4
CUT_NOTE = (
    "\nPart of this text couldn't be read in time, so some names or connections may be missing. "
    "Run the same background again to get the rest: names already found are skipped."
)
CUT_NOTHING = (
    "🤖 DMbot ran out of time reading {label}, so it has nothing to show yet. "
    "Nothing was added. Run it again in a minute."
)
CONNECTIONS_NOTE = (
    '\n📜 {count} connection{s} found too (like "A is the boss of B"). You\'ll be asked about '
    "each one after both its names are answered, or press 📜 Check the connections."
)


def rights_text(pictures: bool = False) -> str:
    """What pressing 🤖 Find names agrees to. `pictures`: the file's maps, tables and handouts
    will be kept for the DMs (#4003 slice c), so it must say so: the press is their yes."""
    return (
        f"Use this for {NOT_A_BOOK}. (For a book or adventure, use the **Shared story** "
        "switch.)\n**Pressing 🤖 Find names says this is your own writing, and you may use "
        "it.** The text is sent once to Anthropic (an AI company) to be read. DMbot does not "
        "keep it. It keeps a short line beside each name until you answer it, and, for you alone, "
        "the document's name and the heading each name was found under."
        + (PICTURES_KEPT_NOTE if pictures else "")
    )


PICTURES_KEPT_NOTE = (
    " It does keep the file's maps, tables and handouts as pictures, for the DMs only (under"
    " Pictures on the website)."
)


async def open_background(interaction: discord.Interaction, campaign_id: str) -> None:
    """📜 Upload campaign lore (the Main Menu's button, and 📝 Names > Add many): the menu to
    paste, upload or link it. For the campaign's DMs, checked here on every press."""
    campaign = await _campaign_for(interaction, campaign_id)
    if campaign is None:
        return
    if interaction.user.id not in campaign.dm_user_ids:
        await _tell(interaction, ONLY_DMS)
        return
    await _send(
        interaction,
        "📜 **Upload campaign lore.** Paste it, upload a file, or paste a link. DMbot suggests the "
        "names in it and how they connect; you keep what's right.\n"
        f"{rights_text()}",
        BackgroundMenu(campaign_id),
    )


class BackgroundMenu(_Menu):
    """How to give DMbot the background: paste it, upload it, or paste a link."""

    def __init__(self, campaign_id: str) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        grey = discord.ButtonStyle.secondary
        self.add_item(
            _Button(self._paste, label="✍️ Paste it here", style=discord.ButtonStyle.primary)
        )
        self.add_item(_Button(self._upload, label="📎 Upload a file", style=grey))
        self.add_item(_Button(self._link, label="🔗 Paste a link", style=grey))

    async def _open(self, interaction: discord.Interaction, modal: discord.ui.Modal) -> None:
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return
        if interaction.user.id not in campaign.dm_user_ids:
            await _tell(interaction, ONLY_DMS)
            return
        self.origin = None
        await interaction.response.send_modal(modal)

    async def _paste(self, interaction: discord.Interaction) -> None:
        await self._open(interaction, PasteBackground(self.campaign_id))

    async def _upload(self, interaction: discord.Interaction) -> None:
        await self._open(interaction, UploadBackground(self.campaign_id))

    async def _link(self, interaction: discord.Interaction) -> None:
        await self._open(interaction, LinkBackground(self.campaign_id))


class PasteBackground(discord.ui.Modal, title="Your story or background"):
    story: discord.ui.TextInput[PasteBackground] = discord.ui.TextInput(
        label="Paste your background (long? upload a file)",
        style=discord.TextStyle.paragraph,
        placeholder="Lord Brannoch rules Vale Keep from his tower…",
        max_length=PASTE_MAX,
    )

    def __init__(self, campaign_id: str) -> None:
        super().__init__(timeout=30 * 60)
        self.campaign_id = campaign_id

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await offer(interaction, self.campaign_id, Upload(self.story.value, "your background"))


class LinkBackground(discord.ui.Modal, title="Your background, from a link"):
    link: discord.ui.TextInput[LinkBackground] = discord.ui.TextInput(
        label="Link to a document or web page",
        placeholder="https://docs.google.com/document/d/…",
        max_length=LINK_MAX,
    )

    def __init__(self, campaign_id: str) -> None:
        super().__init__(timeout=30 * 60)
        self.campaign_id = campaign_id

    async def on_submit(self, interaction: discord.Interaction) -> None:
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return
        if interaction.user.id not in campaign.dm_user_ids:
            await _tell(interaction, ONLY_DMS)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        got, problem = await read_link_once(campaign.guild_id, self.link.value)
        if got is None:
            await _tell(interaction, problem or "DMbot couldn't read that link.")
            return
        await offer(interaction, self.campaign_id, got)


class UploadBackground(discord.ui.Modal, title="Your background, from a file"):
    file: discord.ui.Label[UploadBackground] = discord.ui.Label(
        text="A PDF, Word, text or web page file",
        component=discord.ui.FileUpload(max_values=1),
    )

    def __init__(self, campaign_id: str) -> None:
        super().__init__(timeout=30 * 60)
        self.campaign_id = campaign_id

    async def on_submit(self, interaction: discord.Interaction) -> None:
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return  # checked before downloading anything
        if interaction.user.id not in campaign.dm_user_ids:
            await _tell(interaction, ONLY_DMS)
            return
        upload = cast(discord.ui.FileUpload[UploadBackground], self.file.component)
        if not upload.values:
            await _tell(interaction, "No file was added. Press 📎 Upload a file and pick one.")
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        reading = _reading_pictures(_bot(interaction))  # (both switches: never paid for and unused)
        got, problem = await read_attachment(upload.values[0], pictures=reading)
        if got is None:
            await _tell(interaction, problem or "DMbot couldn't read that.")
            return
        # (its kept pictures' poster, and whether the offer says they are kept)
        bot = _bot(interaction)
        keeps = reading and getattr(bot, "picture_keeper", None) is not None
        got = replace(got, uploader_id=interaction.user.id, keeps_pictures=keeps)
        offered = False
        try:
            offered = await offer(interaction, self.campaign_id, got)
        finally:
            if not offered:
                got.close()  # (no offer carries its pictures: their folder goes now)


async def offer(interaction: discord.Interaction, campaign_id: str, upload: Upload) -> bool:
    """Say what reading it will do and cost, and wait for the DM's press. True when the offer was
    sent, so its view now owns the upload (and closes its pictures' folder, #4003)."""
    campaign = await _campaign_for(interaction, campaign_id)
    if campaign is None:
        return False
    if interaction.user.id not in campaign.dm_user_ids:  # on every path in
        await _tell(interaction, ONLY_DMS)
        return False
    if _bot(interaction).background_ai is None:
        await _tell(interaction, NO_AI_FOR_DOCUMENTS)
        return False
    memory = _memory(interaction)
    choices = (
        await characters(memory, campaign)
        if memory is not None and pronouns.says_i(upload.text)
        else []
    )
    lone = memory is not None and not choices and pronouns.says_i(upload.text)
    await _send(
        interaction,
        offer_text(upload, False, ask=bool(choices)) + (NO_CHARACTERS if lone else ""),
        BackgroundOffer(campaign.id, upload, choices),
    )
    return True


KNOWS_LABELS = {
    lore_knowledge.SPOILERS: "Players: don't know",
    lore_knowledge.WORLD: "🌍 Common knowledge",  # (the owner's words everywhere, #4537)
    lore_knowledge.SMART: "Players: DMbot sorts",
}
KNOWS_TEXT = {
    lore_knowledge.SPOILERS: "**Players don't know it yet.** They find it out in play.",
    lore_knowledge.WORLD: "**🌍 Common knowledge.** Everyone in the world knows this. (Default)",
    lore_knowledge.SMART: "**DMbot sorts it.** It guesses what everyone would know. If unsure, "
    "players don't know it yet.",
}
KNOWS_UNSORTED = (
    "\nDMbot couldn't sort what the players know, so they don't know any of it yet. Change it "
    "from a card with Who knows this?."
)
KNOWS_NO_PLAYERS = (
    "\nNo player character is confirmed yet, so nobody knows any of it yet. Confirm them, then "
    "use Who knows this? on a card."
)
TRUTH_OFF = "Lore: may change"
TRUTH_ON = "Lore: 📌 100% truth"


def offer_text(
    upload: Upload,
    truth: bool,
    *,
    ask: bool = False,
    speaker: str | None = None,
    knows: str = lore_knowledge.PICKED_FIRST,
) -> str:
    """The question before the AI reads a lore upload. Asked once per upload (#2447): lore that
    may change in play (the default), or 📌 100% truth, the DM's word, so DMbot tells the DM when
    a session goes against it."""
    cost = (
        credits.estimate_words(
            "lore",
            credits.lore_and_pictures(len(upload.text), upload.pictures_found),
            what=credits.pictures_words(upload.pictures_found, more=upload.pictures_over > 0),
        )
        if upload.pictures_found
        else credits.estimate_words("lore", credits.lore_estimate(len(upload.text)))
    )
    how = (
        "📌 **100% truth.** Connections you keep are pinned, and DMbot tells you privately if a "
        "session goes against one."
        if truth
        else "**May change in play.** (Default)"
    )
    return (
        f"📜 **Find the names in {_md(upload.label)}?** {cost} Nothing is added until you say "
        "yes.\n"
        "DMbot's AI suggests names and the connections your text states, each with its line. "
        "You check each one.\n\n"
        f"**Treat this lore as:** {how} Tap the lore button to switch.\n\n"
        + (
            ""
            if speaker  # a character's backstory: the players' knowledge is not asked
            else f"**Who knows it:** {KNOWS_TEXT[lore_knowledge.normalize(knows)]} "
            "Tap the Players button to switch.\n\n"
        )
        + (whose_text(speaker) if ask else "")
        + f"{rights_text(upload.keeps_pictures and upload.pictures_found > 0)}"
        + (f"\n\n{upload.note}" if upload.note else "")
        + (f"\n\n{pictures_over_note(upload.pictures_over)}" if upload.pictures_over else "")
    )


def pictures_over_note(over: int) -> str:
    """What the offer says about pictures past the limits (#4003: at most 30 an upload, 4 a page),
    in counts only (the ux-critic's words: "skipped" is a limit, never a fault)."""
    more = "1 more picture is" if over == 1 else f"{over:,} more pictures are"
    return (
        f"{more} skipped: DMbot reads up to {pdf_pictures.PER_UPLOAD} a file, and up to "
        f"{pdf_pictures.PER_PAGE} a page."
    )


NO_CHARACTERS = (
    '\n\nIt says "I" or "my", but no character is confirmed yet. Confirm the character first, '
    'or connections that say "I" are left out.'
)
NOT_ONE = "Not one character's"
NOT_ONE_VALUE = "-"


def whose_text(speaker: str | None) -> str:
    """The question for a text that says "I" or "my" (#2650). Never guessed: until the DM picks,
    a connection that needs "I" is left out and counted."""
    if speaker:
        return (
            f'**Whose backstory is this?** {_md(speaker)}\'s. "I" and "my" mean them. '
            "(Change it in the menu.)\n\n"
        )
    return (
        '**Whose backstory is this?** It says "I" or "my". Pick the character in the menu below. '
        'If you don\'t, connections that say "I" are left out.\n\n'
    )


async def characters(memory: MemoryStore, campaign: Campaign) -> list[tuple[str, str]]:
    """The campaign's confirmed characters (id, name) the DM may pick from, by name, at most as
    many as one menu holds. Players' own names (people) and every other kind are not offered."""
    lookup = CampaignLookup.build(await memory.lookup_data(campaign.guild_id, campaign.id))
    found = {
        e.id: e.name
        for e in lookup.entities.values()
        if e.type in pronouns.CHARACTER_TYPES and e.status == CONFIRMED and not e.merged_into
    }
    ordered = sorted(found.items(), key=lambda item: item[1].casefold())
    return ordered[: pronouns.MAX_CHOICES]


class BackgroundOffer(_Menu):
    def __init__(
        self, campaign_id: str, upload: Upload, choices: Sequence[tuple[str, str]] = ()
    ) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.upload = upload
        self.choices = dict(choices)  # entity id -> name
        self.speaker: str | None = None  # whose backstory it is, once the DM says (#2650)
        # The choice to go back to when the DM picks no backstory after one (#3103).
        self.knows_before_speaker = lore_knowledge.PICKED_FIRST
        # ...and, when that is a player character, their entry id: what the kept connections start
        # as known by (#2935). Empty for an NPC's backstory or none picked.
        self.known_by = ""
        if self.choices:
            self.add_item(self._select())
        self.truth = False  # asked once per upload (#2447): "may change in play" by default
        self.add_item(
            _Button(self._read, label="🤖 Find names", style=discord.ButtonStyle.primary, row=1)
        )
        self.switch = _Button(
            self._flip, label=TRUTH_OFF, style=discord.ButtonStyle.secondary, row=1
        )
        self.add_item(self.switch)
        self.add_item(
            _Button(self._cancel, label="Cancel", style=discord.ButtonStyle.secondary, row=1)
        )
        self.knows = lore_knowledge.PICKED_FIRST  # what the players know of it (#2959, #3098)
        self.knows_button = _Button(
            self._cycle,
            label=KNOWS_LABELS[self.knows],
            style=discord.ButtonStyle.secondary,
            row=2,
        )
        self.add_item(self.knows_button)

    def _select(self) -> discord.ui.Select[Any]:
        options = [discord.SelectOption(label=NOT_ONE, value=NOT_ONE_VALUE, default=True)] + [
            discord.SelectOption(label=logic.shorten(name, 25), value=entity_id)
            for entity_id, name in self.choices.items()
        ]
        select: discord.ui.Select[Any] = discord.ui.Select(
            placeholder="Whose backstory is this?", options=options, row=0
        )
        select.callback = self._whose  # type: ignore[method-assign]
        self.whose = select
        return select

    async def _whose(self, interaction: discord.Interaction) -> None:
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return
        if interaction.user.id not in campaign.dm_user_ids:  # on every press
            await _tell(interaction, ONLY_DMS)
            return
        picked = self.whose.values[0]
        was_speaker = self.speaker is not None
        self.speaker = self.choices.get(picked)
        memory = _memory(interaction)
        pcs = {c for c, _ in await player_characters(memory, campaign)} if memory else set()
        self.known_by = picked if picked in pcs else ""
        # The three choices are for campaign lore: a character's backstory stays as it was (#2959)
        # A character's backstory is that character's own knowledge, never campaign lore, so it
        # is always spoilers here, whatever the form would otherwise start on (#3098).
        if self.speaker:
            if not was_speaker:  # remember the DM's choice before the backstory took it
                self.knows_before_speaker = self.knows
            self.knows = lore_knowledge.SPOILERS
        elif was_speaker:  # "not one": the form is back on what it was before the backstory
            self.knows = self.knows_before_speaker
        self.knows_button.label = KNOWS_LABELS[self.knows]
        self.knows_button.disabled = bool(self.speaker)
        for option in self.whose.options:
            option.default = option.value == picked
        await interaction.response.edit_message(
            content=offer_text(
                self.upload, self.truth, ask=True, speaker=self.speaker, knows=self.knows
            ),
            view=self,
            allowed_mentions=NO_PINGS,
        )

    async def _flip(self, interaction: discord.Interaction) -> None:
        """Asserted (a claim the story can still change) or 📌 100% truth (the DM's word that it
        is true: the connections found are pinned when kept). Shown again with the new choice."""
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return
        if interaction.user.id not in campaign.dm_user_ids:  # on every press
            await _tell(interaction, ONLY_DMS)
            return
        self.truth = not self.truth
        self.switch.label = TRUTH_ON if self.truth else TRUTH_OFF
        await interaction.response.edit_message(
            content=offer_text(
                self.upload,
                self.truth,
                ask=bool(self.choices),
                speaker=self.speaker,
                knows=self.knows,
            ),
            view=self,
            allowed_mentions=NO_PINGS,
        )

    async def _cycle(self, interaction: discord.Interaction) -> None:
        """Not yet, then everyone, then a smart guess, then round again (#2959). Shown again."""
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return
        if interaction.user.id not in campaign.dm_user_ids:  # on every press
            await _tell(interaction, ONLY_DMS)
            return
        order = (lore_knowledge.SPOILERS, lore_knowledge.WORLD, lore_knowledge.SMART)
        self.knows = order[(order.index(self.knows) + 1) % len(order)]
        self.knows_button.label = KNOWS_LABELS[self.knows]
        await interaction.response.edit_message(
            content=offer_text(
                self.upload,
                self.truth,
                ask=bool(self.choices),
                speaker=self.speaker,
                knows=self.knows,
            ),
            view=self,
            allowed_mentions=NO_PINGS,
        )

    async def _read(self, interaction: discord.Interaction) -> None:
        clicked = time.monotonic()  # the elapsed time the DM sees starts here
        await interaction.response.defer()  # the checks below are database reads (#88, #351)
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return
        if interaction.user.id not in campaign.dm_user_ids:  # on every press
            await _tell(interaction, ONLY_DMS)
            return
        truth = self.truth  # as it was when Find names was pressed, not when the AI is done
        knows = self.knows  # likewise
        speaker = self.speaker
        known_by = self.known_by
        bot = _bot(interaction)
        ai = bot.background_ai
        memory = _memory(interaction)
        if ai is None or memory is None:
            await _tell(
                interaction,
                "DMbot's AI was switched off. Nothing was added. Ask your server owner to "
                "turn it on.",
            )
            return
        refused = await bot.plan_gate("ai", campaign.guild_id, campaign, interaction.user.id)
        if refused is not None:
            await _tell(interaction, refused)
            return
        guild = campaign.guild_id
        reading_text = (
            f"🤖 Reading {_md(self.upload.label)}… this can take a few minutes for a long "
            "background."
        )
        # (the campaign is named so a website read of the same campaign sees this one running;
        # `at_once` stays 1, so Discord's button still takes the whole server)
        why_not = start_ai_read(
            guild,
            time.time(),
            campaign.id,
            per_day=int(getattr(_bot(interaction).settings, "lore_reads_per_day", 20)),
        )
        if why_not == BUSY:
            await _tell(interaction, "DMbot is already reading a document for this server. "
                        "Try again when it's done.")  # fmt: skip
            return
        if why_not == LIMIT:
            await _tell(interaction, "This server has used today's document reads. Try again "
                        "tomorrow.")  # fmt: skip
            return
        self.stop()
        try:
            await interaction.edit_original_response(
                content=reading_text,
                view=None,
                allowed_mentions=NO_PINGS,
            )
            document = fingerprint(self.upload.text)
            # The DM said it is their own writing; a lasting record, before anything is read.
            await bot.campaigns.record_confirmation(
                guild, campaign.id, interaction.user.id, OWN_WRITING, document
            )
            log.info(
                "Background confirmed for AI reading: campaign=%s doc=%s",
                campaign.id,
                document[:12],
            )
            who_ai = getattr(bot, "who_ai", None)  # only with DMBOT_WHO_IS_IT on (#2790)
            steps = 3 if who_ai is not None else 2

            async def show(text: str) -> None:
                await interaction.edit_original_response(content=text, allowed_mentions=NO_PINGS)

            # The same message is kept current (#2559): the step, part n of m, then how long.
            async with WaitingMessage(
                show,
                reading_text,
                stall_after_s=STALL_AFTER_S,
                stops_at_s=lore_read.LORE_TIME_LIMIT_S,
                gone=message_is_gone,
                started=clicked,
            ) as waiting:

                def on_step(stage: str, done: int, total: int) -> None:
                    if stage == "counts":
                        return  # the website's live counts (#3534), not a step on this screen
                    if stage == "reading":
                        # Same words for every pass-1 call: each call is movement, not a new step.
                        waiting.step(f"Step 1 of {steps}: reading it through", keeps=False)
                        waiting.moved()
                    elif stage == "looking":
                        waiting.step(
                            f"Step 1 of {steps}: looking again at passages it may have skipped",
                            done,
                            total,
                        )
                    elif stage == "seeing":  # (#4003 slice b: only once the text is read, counts)
                        waiting.step("Finishing reading its pictures", done, total)
                    elif stage == "keeping":  # (#4003 slice c)
                        waiting.step("Keeping its pictures for the DMs", done, total)
                    elif stage == "pictures":  # (#4003)
                        waiting.step(
                            f"Step 2 of {steps}: reading the words in its pictures", done, total
                        )
                    elif stage == "sorting":
                        waiting.step("Sorting what the players know", done, total)
                    elif stage == "threads":  # (#4453)
                        waiting.step("Last step: looking for quests and leads", done, total)
                    elif stage == "who":
                        # (counts only; each lookup moves the count, so a long run never looks
                        # stalled)
                        waiting.step(f"Step 3 of {steps}: working out who they mean", done, total)
                    else:
                        waiting.step(f"Step 2 of {steps}: picking out names and links", done, total)

                done = await read_background(
                    bot,
                    campaign,
                    self.upload,
                    truth=truth,
                    speaker=speaker,
                    known_by=known_by,
                    started=clicked,
                    progress=on_step,
                    choice=knows,
                    # (who pressed: the offer goes only to the DM who uploaded, checked as a DM)
                    uploader_id=interaction.user.id,
                )
            stored, queued, cut = done.stored, done.queued, done.cut
            if done.notice is not None:  # it added what it was sure of (#3878)
                posted = await announce(interaction, bot, campaign, done)
            else:
                posted = await summary(
                    interaction,
                    campaign,
                    self.upload.label,
                    stored,
                    queued,
                    cut=cut,
                    links_found=done.links_found,
                    ready=done.ready,
                    dropped=done.dropped,
                    questions=done.questions,
                    changes=done.changes,
                    suggested=done.suggested,
                    # (the lineage questions' count rides on the note: count only, as the
                    # question itself opens privately from ❓ Questions for you, #3926)
                    knowledge_note=done.knowledge_note
                    + trait_questions_line(done.trait_questions)
                    + thread_suggestions_line(done.thread_suggestions, done.threads_short)
                    + secret_questions_ui.count_line(done.secret_questions)
                    + picture_held_line(len(done.picture_held))
                    + pictures_unread_line(done.pictures_unread, done.unread_pages)
                    + names_over_cap_line(done.dropped)
                    + pictures_kept_line(
                        done.pictures_kept, done.pictures_not_kept, done.pictures_undo
                    )
                    + maps_asked_line(done.maps_asked, done.maps_over, done.maps_unsent),
                    held=done.picture_held,
                )
            # What waits for the DM also comes once to their private chat, like a live session's
            # (#3314). When the summary above was posted in the DM Bot channel, its names and
            # connections buttons open it (#3873).
            key = f"lore:{time.time_ns()}"
            if posted is not None and stored:
                bot.note_upload_summary(
                    guild, campaign.id, key, posted, sum(map(len, stored.values()))
                )
            await bot.tell_dm_waiting(guild, campaign.id, key, where="your upload")
            if done.sheet_languages:  # (#4229 1c) to this DM alone: never the DM Bot channel,
                # which the campaign's people read and which only ever gets counts; sent after
                # either kind of note, so neither path loses it
                with contextlib.suppress(discord.HTTPException):
                    await interaction.followup.send(
                        sheet_languages_line(done.sheet_languages).strip(), ephemeral=True
                    )
        except (AIError, CampaignError) as exc:  # CampaignError: the campaign is gone
            with contextlib.suppress(discord.HTTPException):
                await interaction.edit_original_response(content=str(exc))
        except Exception:
            log.exception("Reading a background with the AI failed")
            with contextlib.suppress(discord.HTTPException):
                await interaction.edit_original_response(
                    content="Something went wrong. Nothing was added. Try again later, and if it "
                    "keeps happening, tell your server owner."
                )
        finally:
            end_ai_read(guild, campaign.id)
            # (the view's timeout ended with `stop()` above, so its pictures' folder goes here,
            # whether the read finished, failed or was cancelled, #4003)
            self.upload.close()

    async def _cancel(self, interaction: discord.Interaction) -> None:
        self.stop()
        self.upload.close()  # (its pictures' folder, if it has one: never read now)
        await interaction.response.edit_message(
            content="Cancelled. Nothing was sent or added.", view=None
        )

    async def on_timeout(self) -> None:
        self.upload.close()  # (the offer was dropped: its pictures are never read)
        await super().on_timeout()


@dataclass(slots=True)
class BackgroundRead:
    """What one read of a lore text made, as counts and the DM's own question words (never the
    text): the names stored for checking, the connections queued, and what became of the lines."""

    stored: dict[str, list[str]]
    queued: int
    cut: bool
    links_found: int
    ready: int | None
    changes: int
    dropped: Mapping[str, int]
    questions: list[str]
    suggested: int = 0  # other names suggested for names the DM has, waiting for a yes (#3034)
    # What the DM should know about "who knows it" (#2959), else "": it could not be sorted, or no
    # player character is confirmed yet. Words only, nothing from the text.
    knowledge_note: str = ""
    # What was added by itself when the campaign does not ask first (#3878): the upload's notice and
    # the number of questions left. None while "Ask me before adding" is on, or if it could not be
    # kept; the DM then has today's Add all summary.
    notice: Any = None
    questions_left: int = 0
    # A lineage or class the lore gives a character the campaign has already (#3926): how many new
    # questions it left, asked only in the DM's private chat ("🧬 Character details").
    trait_questions: int = 0
    # A lore language a player character's sheet lacks (#4229 slice 1c, Supervisor's ruling): one
    # plain line on the note naming each, never a row or a question (the sheet is the truth).
    sheet_languages: tuple[tuple[str, str], ...] = ()
    # The ids of the names read from its pictures that its text did not plainly resolve (#4003):
    # waiting in the DM's Names to check with a note saying so, never added by themselves and
    # never in an "Add all".
    picture_held: frozenset[str] = frozenset()
    # Pictures that weren't read in full (#4003 slice b: an answer cut short, a failed call, out
    # of time or credits), counted on the DM's note, never dropped silently (Supervisor's ruling)
    pictures_unread: int = 0
    unread_pages: tuple[int, ...] = ()  # their pages, for the DM to look at (never their words)
    # Its maps, tables and handouts newly kept for the campaign's DMs (#4003 slice c), those that
    # couldn't be (no room, a storing problem), and whether its notice's Undo takes them back
    pictures_kept: int = 0
    pictures_not_kept: int = 0
    pictures_undo: bool = False
    # Its map pictures the DM was asked about, privately, and those over the limit (#4259)
    maps_asked: int = 0
    maps_over: int = 0
    maps_unsent: bool = False  # (stopped: the DM's private messages are closed)
    # Story threads the lore holds (#4453): how many new suggestions wait in ❓ Questions for you
    thread_suggestions: int = 0
    threads_short: str = ""  # why the story threads weren't read in full, a `THREADS_SHORT` key
    # What the players know that the read would have made secret (#4524): how many 🤫 questions
    # it asked instead, answered on the 🤫 Known or secret? card, privately
    secret_questions: int = 0
    # What a World read revealed by itself, in words, for the DMs privately (#4590 B)
    revealed_lines: tuple[str, ...] = field(default=(), repr=False)  # (never in a log line)


def upload_kind(campaign: Campaign, uploader_id: int | None) -> str:
    """The kind an upload's reads record (#5519, #3742 point 2): the DM's own writing only when
    whoever uploaded it is one of the campaign's DMs at the moment of the read, else unknown. Both
    ways to upload are a DM's today; this keeps the label right if that ever changes, and for an
    uploader who has since stopped being a DM."""
    if uploader_id is not None and campaign.is_dm(uploader_id):
        return UPLOAD_OWN_WRITING
    return UPLOAD_UNKNOWN


async def read_background(
    bot: Any,
    campaign: Campaign,
    upload: Upload,
    *,
    truth: bool,
    speaker: str | None,
    known_by: str,
    started: float,
    progress: Callable[[str, int, int], None] | None = None,
    choice: str = lore_knowledge.DEFAULT,
    uploader_id: int | None = None,
) -> BackgroundRead:
    """`_read_background`, its AI calls charged to the campaign's owner as AI credits (#4005): a
    lore read is made because the DM added material, so it is the owner's to meter. Every way in
    (the 🤖 button, the website, the queue) comes through here, so none can forget the scope. A 🤫
    question the read asks (#4524) cites the upload as the DM sees it ("Tavin's backstory, 24
    Oct").

    A PDF's pictures, when taken out (#4003, DMBOT_PICTURE_READING), are read first, each call
    charged as the "picture" job the DM was shown the cost of; their words then reach the lore read
    (`_read_pictures`, with DMBOT_PICTURE_NAMES on)."""
    seeing: _Seeing | None = None
    if upload.picture_files is not None and _reading_pictures(bot):
        # (a task of its own, made inside the "picture" scope, so its calls are charged as the
        # pictures the DM was shown the cost of while the text is read beside it as "lore")
        seeing = _Seeing()
        with credits.preparing(campaign.guild_id, campaign.id, "picture"):
            seeing.task = asyncio.create_task(_see_pictures(bot, upload, seeing.tick, started))
    # The per-name trace (#5106, dev tools): only on the test server named for it and for a sample
    # campaign, as the session's (`name_trace.write` checks both again).
    tracing = _tracing(bot, campaign)
    with (
        credits.preparing(campaign.guild_id, campaign.id, "lore"),
        secret_questions.evidence(upload_label(upload.label, time.time())) as asked,
        trace_note.collecting() if tracing else contextlib.nullcontext() as noted,
    ):
        ended = False
        try:
            done = await _read_background(
                bot,
                campaign,
                upload,
                truth=truth,
                speaker=speaker,
                known_by=known_by,
                started=started,
                progress=progress,
                choice=choice,
                seeing=seeing,
                uploader_id=uploader_id,
            )
            ended = True
        finally:
            if seeing is not None and seeing.task is not None:
                seeing.task.cancel()  # (a no-op once it is done; else no call is left running)
            if noted is not None:  # (also when the read failed: how far it got is the point)
                await _write_lore_trace(bot, campaign, noted, stopped=not ended)
    # (its 🤫 questions are counted on its note and open from its button: slice 2)
    memory = bot.memory
    if asked and memory is not None:
        try:
            n = await memory.secret_questions_still_waiting(campaign.guild_id, campaign.id, asked)
        except Exception as exc:  # (the read is done: a count it can't make is left off its note)
            log.warning("Secret questions: couldn't count an upload's (%s)", type(exc).__name__)
            n = 0
        done.secret_questions = n
        done.questions_left += n
    return done


def _reading_pictures(bot: Any) -> bool:
    """A PDF's pictures are read only when what they give is used: their names
    (DMBOT_PICTURE_NAMES) as well as the reading itself (DMBOT_PICTURE_READING). Never paid for and
    thrown away."""
    settings = getattr(bot, "settings", None)
    return bool(
        getattr(settings, "picture_reading_on", False)
        and getattr(settings, "picture_names_on", False)
    )


class _Seeing:
    """The pictures' read, running beside the text read: its task, and its latest counts for the
    wait's step once the text read is done and it is still going."""

    def __init__(self) -> None:
        self.task: asyncio.Task[picture_vision.Seen | None] | None = None
        self.done = 0
        self.total = 0
        self.forward: Callable[[str, int, int], None] | None = None

    def tick(self, done: int, total: int) -> None:
        self.done, self.total = done, total
        if self.forward is not None:
            self.forward("seeing", done, total)

    async def result(
        self, progress: Callable[[str, int, int], None] | None
    ) -> picture_vision.Seen | None:
        """Its result, showing its step while it is still going (the wait rule: what it is at,
        how far along)."""
        if self.task is None:
            return None
        if not self.task.done() and progress is not None:
            self.forward = progress
            progress("seeing", self.done, self.total)
        return await self.task


async def _see_pictures(
    bot: Any,
    upload: Upload,
    tick: Callable[[int, int], None] | None,
    started: float,
) -> picture_vision.Seen | None:
    """The upload's pictures read with the fast model (`picture_vision.read_pictures`), or None
    without an AI client or a picture. Never raises: the text is the upload's reason, and is read
    either way. `tick(done, total)`: counts only."""
    files = upload.picture_files.files() if upload.picture_files is not None else []
    client = getattr(bot, "ai_client", None)
    if not files or client is None:
        return None
    try:
        vision = client.tier(FEATURE_TIERS[Feature.IMAGE], Feature.IMAGE)
        if tick is not None:
            tick(0, len(files))
        return await picture_vision.read_pictures(
            vision, files, until=started + PICTURE_READ_UNTIL_S, progress=tick
        )
    except Exception as exc:  # (a bug or a store failure: the pictures go, the text stays)
        log.warning("An upload's pictures couldn't be read (%s)", type(exc).__name__)
        return picture_vision.Seen(late=len(files))


def _tracing(bot: Any, campaign: Campaign) -> bool:
    settings = getattr(bot, "settings", None)
    folder = getattr(settings, "name_trace_dir", "")
    guild = getattr(settings, "name_trace_guild", 0)
    return bool(folder) and guild == campaign.guild_id and name_trace.is_sample(campaign.name)


async def _write_lore_trace(
    bot: Any, campaign: Campaign, noted: Sequence[trace_note.Note], *, stopped: bool = False
) -> None:
    """The lore read's rows of the per-name trace (#5106): where each name the read listed ended,
    in order, so `why_missed` takes the last one. A name the campaign has is told apart from one
    the DM said isn't a name. `stopped`: the read raised or was cancelled, so a name whose last
    row is still `listed` ends as `read_stopped`, never as "pass 2 gave no line". Never raises:
    the read is done without it."""
    try:
        rejected: Collection[str] = set()
        if bot.memory is not None and any(r == trace_note.KNOWN for _s, _n, r, _w in noted):
            rejected = await bot.memory.rejected_keys(campaign.guild_id, campaign.id)
        rows = [
            name_trace.Row(
                source,
                name,
                name_reader.NOT_A_NAME
                if reason == trace_note.KNOWN and name_key(name) in rejected
                else reason,
                why,
            )
            for source, name, reason, why in noted
        ]
        if stopped:
            last: dict[str, name_trace.Row] = {}
            for row in rows:
                last[row.key] = row
            rows += [
                name_trace.Row(row.source, row.name, trace_note.READ_STOPPED)
                for row in last.values()
                if row.reason == trace_note.LISTED
            ]
        name_trace.write(
            bot.settings.name_trace_dir, campaign.name, campaign.id, "lore", rows,
            guild_id=campaign.guild_id, test_guild=bot.settings.name_trace_guild,
        )  # fmt: skip
    except Exception as exc:  # (a dev tool)
        log.warning("Lore name trace failed: %s", type(exc).__name__)


async def _read_background(
    bot: Any,
    campaign: Campaign,
    upload: Upload,
    *,
    truth: bool,
    speaker: str | None,
    known_by: str,
    started: float,
    progress: Callable[[str, int, int], None] | None = None,
    choice: str = lore_knowledge.DEFAULT,
    seeing: _Seeing | None = None,
    uploader_id: int | None = None,
) -> BackgroundRead:
    """The read itself, with no Discord interaction: both passes over the text, the names stored
    as proposals and the connections queued for the DM's answers. Discord's 🤖 Find names and the
    website's Upload lore (#3022) both come through here, so they cannot drift apart. The caller
    has checked who may ask, the plan and the allowance, and shows the result. `progress(stage,
    done, total)` is told where it is with counts only: "reading", "looking", "shaping" and "who"
    (working out who a pronoun means), and "counts" (#3534), which is not a step: its two numbers
    are the words read and the AI calls made so far, for the website, so a screen that words the
    steps ignores it. `started` is the monotonic time the wait began. `choice`
    (#2959) is what the upload says the player characters know: world general knowledge, spoilers
    (today's behaviour, the default) or the AI's call, statement by statement. `uploader_id`: who
    uploaded it, for the kind its reads record (`upload_kind`, #5519)."""
    memory = bot.memory
    ai = bot.background_ai
    kind = upload_kind(campaign, uploader_id)  # (decided once, now: the read's own moment)
    guild = campaign.guild_id
    label = upload_label(upload.label, time.time())  # (the same words on the connections queued)
    # A waiting suggestion that is an SRD language ("Elvish") is turned down first (#4227). (A
    # stand-in bot in tests may not have it.)
    drop = getattr(bot, "drop_language_suggestions", None)
    if drop is not None:
        await drop(guild, campaign.id)
    # A player character's first name the lore uses alone ("Cerric" for the wizard's Cerric
    # Vanya'elen) is their short name before the read looks (#3880): run only after the read, the
    # read had already made "Cerric" a name of its own, the rule could no longer give the word to
    # the character, and the lore's ties hung on the copy (#4224). Before the read it is only the
    # DM's confirmed player characters, and a word the upload also writes before another name
    # ("Cerric Dorn") waits for the run after the read, which sees both owners. (A stand-in bot in
    # tests may not have it.)
    short = getattr(bot, "add_short_names", None)
    if short is not None:  # (player characters only, and never a namesake's word)
        await short(guild, campaign.id, [upload.text], before_read=True)
    known = await memory.known_keys(guild, campaign.id)
    own = await own_kinds(memory, campaign)
    aliases = await confirmed_aliases(memory, campaign)
    # Two passes (#2454): the careful model reads the whole text into a plain list, the
    # fast model shapes it, and the code checks every name and quote against the text.
    read_ai = getattr(bot, "background_read_ai", None)
    if read_ai is None:  # never for a real bot: said once so a misconfiguration shows
        log.warning("No careful-model reader for lore: pass 1 uses the fast model")
        read_ai = ai
    # (The read keeps its own deadline and returns what it shaped, marked cut.)
    # (No line is left out for its pair being connected already: a different kind between
    # them may be a change the DM wants to see. Only the same kind the same way round is
    # "already known", once the line is shaped: #3021.)
    who_ai = getattr(bot, "who_ai", None)  # only with DMBOT_WHO_IS_IT on (#2790)
    player_keys = await keep.player_character_keys(memory, campaign.guild_id, campaign.id)

    def on_who(done: int, total: int) -> None:
        if progress is not None:
            progress("who", done, total)

    counted = [0, 0]  # the read's words and AI calls so far: a later step only adds to them

    def on_read(stage: str, done: int, total: int) -> None:
        if stage == "counts":
            counted[:] = [done, total]
        if progress is not None:
            progress(stage, done, total)

    read = await lore_read.read_lore(
        read_ai,
        ai,
        upload.text,
        own,
        AI_AT_ONCE,
        # (the players' line is asked for only where it can be stored, #2967 slice a)
        players_line=not speaker and lore_knowledge.normalize(choice) == lore_knowledge.WORLD,
        skip_name=lambda name: name_key(name) in known,
        progress=on_read if progress is not None else None,
        aliases=aliases,
        hold_open=who_ai is not None,
        known_keys=known,
        players=player_keys,
    )
    # (the pictures' read, beside the text's until now: its words for the names step, #4003)
    unread = 0
    unread_pages: tuple[int, ...] = ()
    to_keep: picture_vision.Seen | None = None  # (kept for the DMs once the read is done, below)
    if seeing is not None:
        seen = await seeing.result(progress)
        if seen is not None:
            to_keep = seen
            upload = replace(upload, pictures=seen.pictures)
            unread, unread_pages = seen.unread, seen.unread_pages
    pictures = await _read_pictures(
        bot, upload, read, (read_ai, ai), own, known, aliases, player_keys,
        _picture_progress(progress, counted), until=started + PICTURES_UNTIL_S,
    )  # fmt: skip
    found = bg.merge(
        [read.names],
        known,
        rules=(campaign.target_ruleset, campaign.fallback_ruleset),
        dropped=read.stats.dropped,
    )
    # A name tied to a player character that pass 1 never listed becomes a name to check, ahead of
    # the read's own limit (#3238): the family of the table's characters is kept, not dropped.
    pc_counts: Counter[str] = Counter()
    spelled = {sp for main, sps in read.known_spellings.items() for sp in (main, *sps)} | set(
        read.secret_spellings
    )
    made = lore_pc_names.pc_new_names(
        read.links, found, known, player_keys, pc_counts, spellings=spelled
    )
    # (the same checks as any new name: ordinary words, game terms, the rules and one-off items)
    made = bg.merge(
        [made], {*known, *spelled}, rules=(campaign.target_ruleset, campaign.fallback_ruleset)
    )
    found = [*found, *made]
    # One place written two ways (#3037): in this read ("Northhaven", "North Haven") it is one
    # waiting place; against a place the campaign has, the new spelling is offered as its other
    # name (below) and not made a second place. Counts only in the log.
    before = {name_key(f.name): f.name for f in found}
    found, folded = place_spellings_mod.fold_in_read(found)
    in_read = {name_key(f.name) for f in found}
    into = {name_key(a): f.name for f in found for a in f.also}  # (where a folded place went)
    place_spellings, place_names, found = await _near_places(memory, campaign, found)
    # (the trace, #5106: a place written two ways in the read folds; one the campaign has written
    # another way becomes that place's other name, a suggestion)
    left = {name_key(f.name) for f in found}
    for key, name in before.items():
        if key not in in_read:
            trace_note.note(name, trace_note.FOLDED, into.get(key, ""))
        elif key not in left:
            trace_note.note(name, trace_note.PLACE_SPELLING)
    if folded or place_spellings:
        log.info(
            "Place spellings: %d folded in the read, %d offered as another name",
            folded, sum(len(v) for v in place_spellings.values()),
        )  # fmt: skip
    if pc_counts:
        log.info("Names added next to a player character: %s", dict(pc_counts))  # counts only
    choice = lore_knowledge.normalize(choice)
    if speaker:  # a character's backstory stays as it was: the choices are for campaign lore
        choice = lore_knowledge.SPOILERS
    world_names, world_links, sorted_ok = await _world(
        choice,
        found,
        read.links,
        ai,
        progress,
        until=started + lore_read.LORE_TIME_LIMIT_S - WHO_SUMMARY_MARGIN_S,
        text=upload.text,
        party_keys=(
            await _party_keys(memory, campaign) if choice == lore_knowledge.SMART else set()
        ),
        player_keys=player_keys,
    )
    pcs = await keep.player_character_ids(memory, campaign.guild_id, campaign.id)
    # "Everyone in the story" (#3034, Supervisor's ruling on PLAN item 1): a disguise or an earlier
    # name is just another name, and so are the connections written through it. Under "Only the DM"
    # and a smart guess it stays secret (DM authority).
    everyone = choice == lore_knowledge.WORLD
    secret_keys = frozenset() if everyone else read.secret_spellings
    if everyone:
        found = [
            replace(f, also=tuple(dict.fromkeys((*f.also, *f.secret))), secret=()) for f in found
        ]
    # A new character's lineage and classes the text states (#2959 item 3), stored with its name.
    # The campaign's homebrew lineages come before the rules (#3926): one read, only with traits.
    homebrew = await _homebrew_lineages(bot, campaign) if read.trait_lines else {}
    trait_offers: list[traits_read.Found] = []  # (for names the campaign has: questions, #3926)
    traits = _traits_of(
        read.trait_lines, upload.text, found, known, campaign, read.stats.dropped, homebrew,
        offers=trait_offers,
    )  # fmt: skip
    # The languages the text says a character speaks (#4229 slice 1b): checked like the traits,
    # stored after the names, as DMbot's read until the DM checks them.
    spoken = traits_read.read_languages(
        read.trait_lines,
        upload.text,
        [n for f in found for n in (f.name, *f.also)],
        read.stats.dropped,
        existing=known,
    )
    # A player character's backstory written into campaign lore is known to that character
    # (#3963 b, Supervisor's ruling): the section a quote is in names whose it is. With the smart
    # guess only (see `_backstory_owners`).
    owner_of = await _backstory_owners(memory, campaign, upload.text, speaker, choice)
    made_ids: dict[str, str] = {}
    stored = await store(
        memory,
        campaign,
        found,
        getattr(bot, "lore_context", None),
        upload.text,
        known_by,
        world=world_names,
        # a disguise becomes a plain other name only when the DM said everything is known;
        # under the smart guess it stays secret whatever the AI says (DM authority)
        fold_secret=choice == lore_knowledge.WORLD,
        source=upload.label,
        traits=traits,
        made=made_ids,
        upload_kind=kind,
    )
    # The names the upload calls world knowledge (a World read, or a smart guess's "world" ones)
    # are common knowledge (#4537): known to every character, now or later. Written as the names
    # are stored; the gate counts them once the DM confirms each (a suggestion is shown to nobody).
    if choice in (lore_knowledge.WORLD, lore_knowledge.SMART) and world_names:
        common = sorted({made_ids[k] for k in world_names if k in made_ids})
        try:
            await memory.add_common_knowledge(
                campaign.guild_id, campaign.id, "entry", common, source=DM
            )
        except Exception as exc:  # the read is kept whatever happens to this
            log.warning("World names were not made common knowledge (%s)", type(exc).__name__)
    # A name read from a picture that the text didn't plainly resolve (#4003): stored on its own,
    # after the text's names, with its note; never added by itself, and never in an "Add all".
    held_ids = await _store_held(
        memory, campaign, pictures, known, found, stored, upload.label, read.stats.dropped
    )
    if owner_of is not None:
        await _owners_learn(memory, campaign, found, made_ids, world_names, owner_of)
    # (the heading each new name was read under, while the text is still here: kept with the
    # upload's label for the character card, #5050; the text itself is never kept, #2167)
    # (off the event loop: a long upload with many names is many passes over its text)
    headings = await asyncio.to_thread(
        lore_knowledge.first_headings,
        upload.text,
        {
            made_ids[name_key(f.name)]: (f.name, *f.also)
            for f in found
            if name_key(f.name) in made_ids
        },
    )
    await _record_sources(memory, campaign, stored, upload, label, headings)
    # ... and again for the people this read made ("Tran" for a new Tran Vosk), whatever the AI
    # listed (#3880).
    if short is not None:
        await short(guild, campaign.id, [upload.text])
    await save_place_spellings(
        memory,
        campaign,
        place_spellings,
        getattr(bot, "lore_context", None),
        upload.text,
        upload.label,
    )
    await save_earlier_names(
        memory,
        campaign,
        read.known_spellings,
        secret_keys,
        getattr(bot, "lore_context", None),
        upload.text,
        known_by,
        upload.label,
    )
    questions: list[str] = []
    keys: set[tuple[str, str, str]] = set()
    made_unnamed: list[str] = []
    # What this text states that the campaign keeps from the players (#4524 slice 1b): filled by a
    # World read only, and revealed below as one of the upload's own changes.
    revealable: list[Relation] | None = [] if everyone and not speaker else None
    # Which NPCs and groups know each name and connection, DMbot's guess (#2959 slice 3): the
    # names' wait for their yes, the connections' ride on their waiting rows. Off by default.
    link_guesses: dict[tuple[str, str, str], dict[str, float]] = {}
    if getattr(getattr(bot, "settings", None), "story_npc_guess_on", False):
        link_guesses = await _npc_guesses(
            memory, campaign, found, read.links, upload.text, player_keys, ai,
            until=started + lore_read.LORE_TIME_LIMIT_S - WHO_SUMMARY_MARGIN_S,
        )  # fmt: skip
    queued = await queue_links(
        bot,
        memory,
        campaign,
        found,
        [read.links],
        set(own),
        truth=truth,
        dropped=read.stats.dropped,
        questions=questions,
        keys=keys,
        upload=label,
        speaker=speaker,
        known_by=known_by,
        unsettled=read.stats.unsettled or (),
        players=player_keys,
        unnamed=read.unnamed,
        who_ai=who_ai,
        on_who=on_who,
        until=started + lore_read.LORE_TIME_LIMIT_S - WHO_SUMMARY_MARGIN_S,
        # (a connection the text wrote through a place's new spelling meets that place: #3037)
        known_spellings=_with_place_spellings(read.known_spellings, place_spellings, place_names),
        text=upload.text,  # (the chain of where the story is, in this one upload: #4173 slice 3)
        secret_spellings=secret_keys,
        world_links=world_links,
        world_all=choice == lore_knowledge.WORLD,
        world_level=lore_knowledge.level_of(choice),
        made_unnamed=made_unnamed,
        npc_guesses=link_guesses,
        owner_of=owner_of,
        revealable=revealable,
        upload_kind=kind,
    )
    # (the people the read could not name, made while queueing: the same upload, #3675)
    await _record_sources(memory, campaign, {"unnamed": made_unnamed}, upload, label)
    ready = await count_ready(bot, campaign, keys)
    changes = await count_changes(bot, memory, campaign, keys)
    log.info(
        "Background read: %d names and %d connections suggested%s; %d connection lines "
        "found, dropped for: %s",
        sum(map(len, stored.values())),
        queued,
        ", an answer cut off" if read.cut else "",
        read.stats.links_listed,
        ", ".join(
            f"{k}={n}"
            for k, n in sorted(read.stats.dropped.items())
            # (kept lines, corrected or widened: logged as drops they are not, #3780)
            if k
            not in (
                "quote_widened",
                "quote_reach",
                "quote_heading",
                "feeling_demoted",
                "hand_over_dropped",
                "hand_over_added",
            )
            and not k.startswith("kind_")
        )
        or "nothing",
    )  # (counts only: the questions are the DM's own words, shown only to them)
    try:
        suggested = len(await memory.suggested_names(campaign.guild_id, campaign.id))
    except Exception:  # only the count for the summary: the read itself is done
        log.exception("The suggested names could not be counted")
        suggested = 0
    note = ""
    if choice != lore_knowledge.SPOILERS:
        if not sorted_ok:
            note = KNOWS_UNSORTED
        elif not pcs:
            note = KNOWS_NO_PLAYERS
    done = BackgroundRead(
        stored, queued, read.cut, read.stats.links_listed, ready, changes,
        read.stats.dropped, questions, suggested, note,
        picture_held=frozenset(held_ids),
        # (pictures not read in full, and those read whose names step was skipped for time)
        pictures_unread=unread + (len(upload.pictures) if pictures is None else 0),
        unread_pages=(*unread_pages, *(p.page for p in upload.pictures if pictures is None)),
    )  # fmt: skip
    items: _WorldItems | None = None
    if revealable is not None:  # (a World read: what it states plainly, #4524 slice 1b)
        try:
            items = await _world_items(memory, campaign, read, revealable)
        except Exception as exc:  # the read is kept whatever happens to this
            log.warning("A World read's hidden things weren't matched (%s)", type(exc).__name__)
    # (reveals by itself only where the upload's notice can be kept: its ↩️ Undo is what takes a
    # reveal back; otherwise, and for a lone secret name always, it asks: #4590)
    by_itself = (
        items is not None
        and not campaign.ask_before_adding
        and not read.cut
        and getattr(bot, "upload_notices", None) is not None
    )
    if items is not None:
        await _ask_world(memory, campaign, items, everything=not by_itself)
    if not campaign.ask_before_adding and not read.cut:
        # (a read that was cut off is not finished: nothing is added until the DM has seen it)
        from dmbot.ui.upload_notice import add_sure

        shown = (
            await _reveal_world(memory, campaign, items)
            if by_itself and items is not None
            else world_reveal.Revealed()
        )
        added = await add_sure(
            bot,
            campaign,
            not_held(stored, held_ids),
            label,
            source=("lore", upload.source_id) if upload.source_id else None,
            earlier=shown.batches,
            revealed=shown.total,
            revealed_ids={
                "entries": shown.entry_ids,
                "links": shown.link_ids,
                "aliases": shown.alias_ids,
            },
        )
        if added is None and shown.batches and items is not None:
            # no notice, so no Undo for the reveals: they are taken back now (ruling C on #4524),
            # and asked instead (#4590 C)
            await world_reveal.take_back(memory, campaign.guild_id, campaign.id, shown.batches)
            await _ask_world(memory, campaign, items, everything=True)
        if added is not None:
            done.notice, done.questions_left = added
            if shown.total:  # (which ones: to the DMs privately, #4590 B)
                try:
                    done.revealed_lines = tuple(
                        await secret_questions_ui.revealed_names(
                            memory, campaign.guild_id, campaign.id, shown
                        )
                    )
                except Exception as exc:  # (the count on the notice stands)
                    log.warning("Revealed names weren't read (%s)", type(exc).__name__)
    if to_keep is not None and upload.keeps_pictures:
        # Kept only now that the read is done, so a stop or a failure before here keeps none; then
        # tied to its notice, whose Undo takes them back too (#4003 slice c).
        kept_ids, done.pictures_not_kept, map_ids = await _keep_pictures(
            bot, campaign, upload, to_keep, progress
        )
        done.pictures_kept = len(kept_ids)
        if kept_ids and done.notice is not None:
            done.pictures_undo = await _tie_pictures(bot, campaign, kept_ids, done.notice.id)
        # (asked once tied, so a yes makes a map its upload's Undo takes back too, #4259; with
        # no notice, or a tie that failed, a yes makes a map no Undo removes, as any other)
        done.maps_asked, done.maps_over, done.maps_unsent = await _ask_about_maps(
            bot, campaign, map_ids, upload.label
        )
    if trait_offers:
        notice_id = done.notice.id if done.notice is not None else None
        done.trait_questions = await ask_traits(memory, campaign, trait_offers, label, notice_id)
        done.questions_left += done.trait_questions
    if spoken:
        await store_languages(memory, campaign, spoken, known)
        notice_id = done.notice.id if done.notice is not None else None
        asked, on_sheets = await ask_languages(
            memory, campaign, [s for s in spoken if name_key(s.name) in known], label, notice_id
        )
        done.sheet_languages = tuple(on_sheets)
        done.trait_questions += asked
        done.questions_left += asked
    await store_place_facts(memory, campaign, upload.text)  # land, climate, ruler (#4256)
    await store_biases(memory, campaign, upload.text)  # "Mithral Hall distrusts orcs" (#4229)
    # the story threads it holds (#4453, quests slice 1): suggestions for the DM, never added
    done.thread_suggestions, done.threads_short = await store_thread_suggestions(
        bot, campaign, upload.text, label, read_ai, progress, until=started + THREADS_UNTIL_S
    )
    return done


@dataclass
class _WorldItems:
    """What a World read states plainly about hidden things (#4524 slice 1b, #4590): the entries
    it names word for word, the connections it states, the secret other names it gives with
    their person, and the secret other names it gives on their own (`lone`, #4590 A)."""

    entries: list[str] = field(default_factory=list)
    links: list[Relation] = field(default_factory=list)
    aliases: list[Alias] = field(default_factory=list)
    lone: list[str] = field(default_factory=list)


async def _world_items(
    memory: MemoryStore,
    campaign: Campaign,
    read: lore_read.LoreRead,
    links: Sequence[Relation],
) -> _WorldItems:
    """`_WorldItems` for a World read (`links` from `queue_links`). A name line whose name is only
    one person's secret other name, with nothing on it giving that person's own name, is `lone`:
    it may be someone else, so it is only ever asked about."""
    lookup = CampaignLookup.build(await memory.lookup_data(campaign.guild_id, campaign.id))

    def public(name: str) -> str | None:
        ids = {
            e.entity_id
            for e in lookup.by_key.get(name_key(name), ())
            if not e.secret and not e.person
        }
        return next(iter(ids)) if len(ids) == 1 else None

    out = _WorldItems(links=list(links))
    out.entries = [i for i in map(public, read.known_named) if i is not None]
    wanted: dict[str, set[str]] = {}  # entry -> its secret names the text gives with it
    for main, spellings in read.known_spellings.items():
        owner = public(main)
        if owner is None:
            continue
        for sp in spellings:
            for e in lookup.by_key.get(name_key(sp), ()):
                if e.secret and e.entity_id == owner:
                    wanted.setdefault(owner, set()).add(e.alias_id)
    given = {a for ids in wanted.values() for a in ids}
    for name in read.known_named:
        hits = list(lookup.by_key.get(name_key(name), ()))
        secret = {e.alias_id for e in hits if e.secret and e.alias_id}
        if hits and len(secret) == 1 and all(e.secret for e in hits) and not secret & given:
            out.lone.extend(secret - set(out.lone))
    out.aliases = [
        a
        for owner, ids in wanted.items()
        for a in await memory.aliases(
            campaign.guild_id, campaign.id, entity_id=owner, include_secret=True
        )
        if a.id in ids
    ]
    return out


async def _reveal_world(
    memory: MemoryStore, campaign: Campaign, items: _WorldItems
) -> world_reveal.Revealed:
    """What a World read reveals by itself (#4524 slice 1b, `world_reveal`). Never stops the
    read: a failure is logged and nothing is revealed."""
    try:
        return await world_reveal.reveal(
            memory, campaign.guild_id, campaign.id,
            entries=items.entries, links=items.links, aliases=items.aliases,
        )  # fmt: skip
    except Exception as exc:  # the read is kept whatever happens to this
        log.warning("A World read's reveals were not made (%s)", type(exc).__name__)
        return world_reveal.Revealed()


async def _ask_world(
    memory: MemoryStore, campaign: Campaign, items: _WorldItems, *, everything: bool
) -> None:
    """Ask instead of revealing (#4590): `everything` when this read may not reveal by itself
    (C), else only the lone secret names (A). Each is a 🤫 question in the upload's own evidence,
    counted on its note. Never stops the read."""
    try:
        await memory.ask_world_reveals(
            campaign.guild_id, campaign.id,
            entries=items.entries if everything else (),
            links=[r.id for r in items.links] if everything else (),
            aliases=[a.id for a in items.aliases] if everything else (),
            lone=items.lone,
        )  # fmt: skip
    except Exception as exc:
        log.warning("A World read's questions were not asked (%s)", type(exc).__name__)


def not_held(stored: Mapping[str, Sequence[str]], held: Collection[str]) -> dict[str, list[str]]:
    """The stored names that may be added without the DM looking at each one (by DMbot itself, or
    by an "Add all"): never one read from a picture that the text did not resolve (`held`: their
    entry ids). Pure."""
    return {kind: [i for i in ids if i not in held] for kind, ids in stored.items()}


async def _store_held(
    memory: MemoryStore,
    campaign: Campaign,
    pictures: picture_read.Sorted | None,
    known: Collection[str],
    found: Sequence[bg.Found],
    stored: dict[str, list[str]],
    label: str,
    dropped: Counter[str] | None = None,
) -> set[str]:
    """Store the held picture names (#4003) as names to check, each with its own note, and add their
    ids to `stored` (the summary counts them). One the campaign or this reading already has is left
    alone. They go in exactly as read, one name each: never split as a list, folded into a text
    place or matched as a connection's end. They pass the same filters as the text's names
    (`bg.passes`, `merge`'s: ordinary words and game terms, what the rules hold, the item judge),
    so a held item stored `unique` was judged like any other (#5056 point 4); what a filter left
    out is counted in `dropped`. Returns their entry ids."""
    if pictures is None or not pictures.held:
        return set()
    taken = set(known) | {name_key(n) for f in found for n in (f.name, *f.also, *f.secret)}
    # (for the trace: which of this read's names already holds a key)
    held_by = {name_key(n): f.name for f in found for n in (f.name, *f.also, *f.secret)}
    held: list[bg.Found] = []
    notes: dict[str, str] = {}
    for h in pictures.held:
        key = name_key(h.found.name)
        if not key or key in taken or key in notes:
            if key in held_by:  # (this read has it: the trace says which name, #5106)
                trace_note.note(h.found.name, trace_note.FOLDED, held_by[key])
            elif key in taken:  # (the campaign has it)
                trace_note.note(h.found.name, trace_note.KNOWN)
            continue
        held.append(bg.Found(h.found.name, h.found.kind, (), (), "", ""))
        notes[key] = picture_read.held_note(h)
    rules = (campaign.target_ruleset, campaign.fallback_ruleset)
    held = [f for f in held if bg.passes(f, taken, rules=rules, dropped=dropped)]
    if not held:
        return set()
    made: dict[str, str] = {}
    # (no upload kind: a picture's name has no quote, so its note is the picture's, never upload)
    more = await store(memory, campaign, held, source=label, notes=notes, made=made)
    for kind, ids in more.items():
        stored.setdefault(kind, []).extend(ids)
    return set(made.values())


def _picture_progress(
    progress: Callable[[str, int, int], None] | None, counted: list[int]
) -> Callable[[str, int, int], None] | None:
    """The pictures' read told as one more step, "pictures", never as the text's steps again, so
    the wait never goes back (CLAUDE.md, "Every wait"): its shaping parts are the step's parts, and
    its words and calls are added to the text read's, so the page's counts only go up."""
    if progress is None:
        return None
    base = tuple(counted)

    def told(stage: str, done: int, total: int) -> None:
        if stage == "counts":
            progress("counts", base[0] + done, base[1] + total)
        elif stage == "shaping":
            progress("pictures", done, total)
        else:
            progress("pictures", 0, 0)  # (reading or looking: movement, with no parts yet)

    return told


async def _keep_pictures(
    bot: Any,
    campaign: Campaign,
    upload: Upload,
    seen: picture_vision.Seen,
    progress: Callable[[str, int, int], None] | None = None,
) -> tuple[tuple[int, ...], int, tuple[tuple[int, int], ...]]:
    """Keep the upload's maps, tables and handouts for the campaign's DMs alone (#4003 slice c;
    Supervisor's ruling on #4003), as the offer the DM said yes to told them: each read picture
    through the picture keeper, as a DM-only picture whose poster is the DM who uploaded it, never
    at the cost of the table's own pictures (one that doesn't fit is not kept). Returns the ids of
    those newly kept, for the notice's Undo, how many couldn't be kept, and the new ones the read
    called a map, each with its page (#4259, for its question); a file the campaign keeps already
    is left as it is, never taken over. Without kept pictures set up, or no uploader, nothing is
    kept. `progress("keeping", done, total)`: counts only. Never raises: the
    read stands either way. Counts only in the log."""
    keeper = getattr(bot, "picture_keeper", None)
    pairs = list(zip(seen.pictures, seen.files, strict=False))
    if keeper is None or not upload.uploader_id or not pairs:
        return (), 0, ()
    new: list[Any] = []  # (the kept pictures themselves, to take back on a stop)
    maps: list[tuple[int, int]] = []  # (new ones the read called a map, and their pages)
    missed = 0
    try:
        for n, (text, file) in enumerate(pairs, start=1):
            if progress is not None:
                progress("keeping", n - 1, len(pairs))
            try:
                data = await asyncio.to_thread(file.path.read_bytes)
                result = await keeper.keep(
                    PictureContext(
                        guild_id=campaign.guild_id, campaign_id=campaign.id,
                        poster_id=upload.uploader_id, session_id="", line_id=None, message_id=0,
                        description=text.shows, dm_only=True,
                    ),
                    data,
                )  # fmt: skip
            except Exception as exc:  # (one picture not kept: the rest are tried)
                log.warning("A file's picture wasn't kept (%s)", type(exc).__name__)
                result = None
            if result is None or result.picture is None:
                missed += 1
            elif result.new:
                new.append(result.picture)
                if text.where == "map":
                    maps.append((result.picture.id, text.page))
    except asyncio.CancelledError:  # (stopped midway: none is left kept with no note or Undo)
        for picture in new:
            with contextlib.suppress(Exception):
                await keeper.discard(campaign.guild_id, campaign.id, picture)
        raise
    if progress is not None:
        progress("keeping", len(pairs), len(pairs))
    log.info(
        "File pictures: %d kept for the DMs, %d already kept, %d not kept",
        len(new), len(pairs) - missed - len(new), missed,
    )  # fmt: skip
    return tuple(p.id for p in new), missed, tuple(maps)


MAPS_ASKED_AT_MOST = 10  # map questions from one file (Supervisor's ruling on #4259)


async def _ask_about_maps(
    bot: Any, campaign: Campaign, maps: Sequence[tuple[int, int]], label: str
) -> tuple[int, int, bool]:
    """The map question (#4259; `ui/map_question.py`, §3 of the design) for each of the file's new
    map pictures (`maps`: id and page), to the DM who uploaded it, privately, at most
    `MAPS_ASKED_AT_MOST`: a DM's own writing carries no right-to-use yes for a map, so each map asks
    once, as one found in chat does, naming its file and page, and nothing is read from it as a map
    before the yes. Only with the map layers on and maps kept. Returns (asked, over the limit, and
    whether it stopped at one that couldn't be sent: closed private messages, the DMs told once).
    Never raises."""
    settings = getattr(bot, "settings", None)
    store = getattr(bot, "picture_store", None)
    if not maps or store is None or getattr(bot, "map_store", None) is None:
        return 0, 0, False
    if not getattr(settings, "map_layers_on", False):
        return 0, 0, False
    from dmbot.ui import map_question

    asked = 0
    for picture_id, page in maps[:MAPS_ASKED_AT_MOST]:
        try:
            picture = await store.get(campaign.guild_id, campaign.id, picture_id)
            if picture is None or picture.gone:
                continue
            about = f"🗺️ From **{_md(label)}**, page {page}."
            if not await map_question.ask(bot, campaign.guild_id, campaign, picture, about):
                return asked, max(0, len(maps) - MAPS_ASKED_AT_MOST), True
            asked += 1
        except Exception as exc:  # (one question not sent: the picture stays a DM-only picture)
            log.warning("A file's map question wasn't sent (%s)", type(exc).__name__)
    return asked, max(0, len(maps) - MAPS_ASKED_AT_MOST), False


async def _tie_pictures(
    bot: Any, campaign: Campaign, picture_ids: Sequence[int], notice_id: str
) -> bool:
    """The upload's kept pictures tied to its notice, so its Undo takes them back; whether they
    were. Never raises: untied, they stay with the DMs, who can delete them on the Pictures page."""
    store = getattr(bot, "picture_store", None)
    if store is None:
        return False
    try:
        await store.tag_notice(campaign.guild_id, campaign.id, picture_ids, notice_id)
    except Exception as exc:
        log.warning("A file's pictures weren't tied to its notice (%s)", type(exc).__name__)
        return False
    return True


async def _read_pictures(
    bot: Any,
    upload: Upload,
    read: lore_read.LoreRead,
    models: tuple[Any, Any],
    own: Mapping[str, str],
    known: Collection[str],
    aliases: Mapping[str, Sequence[str]],
    player_keys: Collection[str],
    progress: Callable[[str, int, int], None] | None,
    *,
    until: float,
) -> picture_read.Sorted | None:
    """The words of the upload's pictures (#4003), only with DMBOT_PICTURE_NAMES on and pictures
    given: read through the same lore reader (`models`: the reader's and the shaper's) as an extra
    page, and each name checked against the document's own names (`picture_read.sort`). A matched
    name joins `read.names` under the document's spelling; a corrected one is the document's name
    already; one the document does not plainly resolve joins as a name only, which the caller stores
    as a name to check with its own note and never adds by itself. Names only: a connection read
    from a picture is not kept yet.

    One time limit for the whole upload: this read gets only what is left before `until` (a
    monotonic time that leaves the steps after it their share), is skipped when too little is left,
    and when it runs out the text's read stands as it is. Counts only in the log, never a word of a
    picture."""
    if not upload.pictures or not getattr(bot.settings, "picture_names_on", False):
        return None
    words = picture_read.as_pages(upload.pictures)
    left = until - time.monotonic()
    if not words or left < PICTURES_MIN_S:
        if words:
            log.info("Picture names: not read, %d s left of the upload's time", int(left))
        return None
    read_ai, ai = models
    try:
        # (its rows are the pictures' read's: its pass 1 lists names the text read already ended)
        with trace_note.from_source(trace_note.LORE_PICTURE):
            async with asyncio.timeout(left):
                seen = await lore_read.read_lore(
                    read_ai,
                    ai,
                    words,
                    own,
                    AI_AT_ONCE,
                    skip_name=lambda name: name_key(name) in known,
                    progress=progress,
                    aliases=aliases,
                    known_keys=known,
                    players=player_keys,
                )
    except TimeoutError:
        log.info("Picture names: out of time, %d pictures not read", len(upload.pictures))
        return None
    with trace_note.from_source(trace_note.LORE_PICTURE):
        sorted_names = picture_read.sort(seen.names, read.names, upload.text, upload.pictures)
    read.names.extend(sorted_names.kept)
    # (a picture slice that failed loses its names too: counted with the text's, #5056 point 3)
    if lost := seen.stats.dropped.get(bg.NAMES_UNREAD, 0):
        read.stats.dropped[bg.NAMES_UNREAD] += lost
    # (a held one never joins the text's names: the caller stores it on its own, see
    # `_store_held`, so no list split, place fold or connection end can carry it off)
    log.info(
        "Picture names: %d pictures, %d names kept, %d corrected, %d held for the DM%s",
        len(upload.pictures), len(sorted_names.kept), sum(sorted_names.corrected.values()),
        len(sorted_names.held), " (cut short)" if seen.cut else "",
    )  # fmt: skip
    return sorted_names


async def _backstory_owners(
    memory: MemoryStore, campaign: Campaign, text: str, speaker: str | None, choice: str
) -> Callable[[str], str] | None:
    """Whose backstory a quote is in, by its section's heading (`lore_knowledge.section_owner`),
    for campaign lore with the smart guess only; None when it doesn't apply: a backstory upload
    (its uploader's character is `known_by`), World (everyone knows all of it already), Spoilers
    (the DM's word that none of it is known), no text, no player character. Never raises."""
    if speaker or choice != lore_knowledge.SMART or not text:
        return None
    try:
        lookup = CampaignLookup.build(await memory.lookup_data(campaign.guild_id, campaign.id))
    except Exception as exc:  # the type only: a database error can quote a row
        log.warning("The player characters couldn't be read (%s)", type(exc).__name__)
        return None
    pcs = {
        e.id
        for e in lookup.entities.values()
        if e.role == PLAYER_CHARACTER and e.status == CONFIRMED and not e.merged_into
    }
    by_key: dict[str, set[str]] = {}
    for e_id in pcs:
        by_key.setdefault(name_key(lookup.entities[e_id].name), set()).add(e_id)
    for n in lookup.names:  # (its confirmed public names too: "Okthandom" for Okthandom Korran)
        if n.entity_id in pcs and n.confirmed and not n.secret and not n.person:
            by_key.setdefault(n.key, set()).add(n.entity_id)
    # (a name two player characters share is neither one's: a wrong owner is a spoiler)
    owners = {k: next(iter(ids)) for k, ids in by_key.items() if len(ids) == 1 and k}
    if not owners:
        return None
    sections = lore_knowledge.Sections(text)
    return lambda quote: lore_knowledge.section_owner(sections.of(quote), owners)


async def _owners_learn(
    memory: MemoryStore,
    campaign: Campaign,
    found: Sequence[bg.Found],
    made: Mapping[str, str],
    world: Collection[str],
    owner_of: Callable[[str], str],
) -> int:
    """Each new name in a player character's backstory section is known to that character, as the
    DM's write, all in one change (one Undo): never the character itself, never a secret spelling,
    and never one the upload already makes known to everyone. Returns how many. Never raises: the
    names are stored already, so a failure here must not lose the read's connections; the log gets
    the error type and counts only."""
    pairs: list[tuple[str, str]] = []
    for f in found:
        key = name_key(f.name)
        owner, entity_id = owner_of(f.quote), made.get(key)
        if owner and entity_id is not None and entity_id != owner and key not in world:
            pairs.append((entity_id, owner))
    if not pairs:
        return 0
    try:
        written = await memory.learn_statements(
            campaign.guild_id, campaign.id, "entry", pairs, source=DM, backstory=True
        )  # (each name from its own character's backstory: never copied to another, #4795)
    except Exception as exc:  # the type only: a database error can quote a row
        log.warning("Backstory names couldn't be given to their character (%s)", type(exc).__name__)
        return 0
    if written.value:
        log.info("Backstory names known to their own character: %d", written.value)
    return written.value


async def _party_keys(memory: MemoryStore, campaign: Campaign) -> set[str]:
    """The keys of the party's names (the DM may have renamed it), for the code rule (#3963).
    Never raises: none, and the rule's own words still count."""
    try:
        party = await memory.party(campaign.guild_id, campaign.id)
        if party is None:
            return set()
        aliases = await memory.aliases(campaign.guild_id, campaign.id, entity_id=party.id)
        return {name_key(party.name), *(name_key(a.text) for a in aliases)} - {""}
    except Exception as exc:  # the type only: a database error can quote a row
        log.warning("The party's names couldn't be read (%s)", type(exc).__name__)
        return set()


PAGES_SHOWN = 5  # pages named in the note; more are counted ("and 3 more")


def maps_asked_line(asked: int, over: int = 0, unsent: bool = False) -> str:
    """The note's line for the file's maps (#4259; the ux-critic's words): the DM was asked about
    each, privately, how many weren't (the limit a file), and when the questions couldn't be sent.
    Counts only. Pure."""
    if not asked and not over and not unsent:
        return ""
    parts = []
    if asked == 1:
        parts.append("DMbot asked you about 1 map in it, in your private chat with DMbot.")
    elif asked:
        parts.append(
            f"DMbot asked you about {asked} maps in it, one question each, in your private chat"
            " with DMbot."
        )
    if unsent:
        parts.append(
            "DMbot couldn't send you its map questions. Open your private messages to DMbot and"
            " upload it again."
        )
    if over:
        more = "more " if asked else ""
        what = f"1 {more}map wasn't" if over == 1 else f"{over} {more}maps weren't"
        stay = "It stays" if over == 1 else "They stay"
        parts.append(
            f"{what} asked about (DMbot asks about {MAPS_ASKED_AT_MOST} a file). {stay} under"
            " Pictures, for the DMs only."
        )
    return "\n🗺️ " + " ".join(parts)


def pictures_kept_line(n: int, missed: int = 0, undo: bool = False) -> str:
    """The note's line for the file's maps, tables and handouts kept for the DMs (#4003 slice c):
    where to find them, how they go, and how many couldn't be kept. Counts only. Pure."""
    if not n and not missed:
        return ""
    line = "\n🖼️ "
    if n:
        what = "1 picture" if n == 1 else f"{n} pictures"
        line += f"Kept {what} from this file for the DMs only. See Pictures on the website."
        gone = "it" if n == 1 else "them"
        line += (
            f" ↩️ Undo this upload removes {gone} too."
            if undo
            else (" Delete any you don't want there.")
        )
    if missed:
        more = "more " if n else ""
        what = f"1 {more}picture" if missed == 1 else f"{missed} {more}pictures"
        line += (" " if n else "") + (
            f"{what} couldn't be kept: no room left for pictures, or a storage problem. Delete "
            "some under Pictures on the website to make room."
        )
    return line


def names_over_cap_line(dropped: Mapping[str, int]) -> str:
    """The note's lines for names past the one-document limit (#5055 A, #5056 point 2; Supervisor's
    ruling) and for names in a part of the list that couldn't be read (#5056 point 3), so a shorter
    list is never a silent one. Counts only, never a name. Pure."""
    out = ""
    if n := dropped.get(bg.NAMES_OVER_CAP, 0):
        more = "1 more name was" if n == 1 else f"{n} more names were"
        out += (
            f"\n📄 {more} left out. DMbot lists up to {bg.MAX_NAMES} names from one document. To "
            f"get {'it' if n == 1 else 'them'}, split the document and upload each part."
        )
    if n := dropped.get(bg.NAMES_UNREAD, 0):  # (#5056 point 3: a part of the list not read)
        what = "1 name" if n == 1 else f"{n} names"
        out += (
            f"\n📄 {what} couldn't be read in full, so {'it was' if n == 1 else 'they were'} left "
            "out. Upload the document again to read the rest: names you already have are skipped."
        )
    return out


def pictures_unread_line(n: int, pages: Sequence[int] = ()) -> str:
    """The note's line for pictures that weren't read in full (#4003 slice b): how many, and on
    which pages, so the DM can look at them (the ux-critic's words). Counts and page numbers
    only. Pure."""
    if not n:
        return ""
    shown = sorted(set(pages))
    if not shown:  # (the whole read failed: every picture was missed)
        what = "1 picture" if n == 1 else f"{n} pictures"
        verb = "its" if n == 1 else "their"
        return (
            f"\n🖼️ {what} couldn't be read in full, so {verb} words may be missing. Check the "
            "file's maps and handouts yourself."
        )
    named = [str(p) for p in shown[:PAGES_SHOWN]]
    more = len(shown) - len(named)
    if more:
        where = f"pages {', '.join(named)} and {more} more"
    elif len(named) == 1:
        where = f"page {named[0]}"
    else:
        where = f"pages {', '.join(named[:-1])} and {named[-1]}"
    if n == 1:
        return (
            f"\n🖼️ 1 picture ({where}) couldn't be read in full, so its words may be missing. "
            "Check it yourself."
        )
    ending = "Check that page yourself." if len(shown) == 1 else "Check those pages yourself."
    return (
        f"\n🖼️ {n} pictures ({where}) couldn't be read in full, so their words may be missing. "
        + ending
    )


def picture_held_line(n: int) -> str:
    """The summary's line for names read from pictures that wait to be checked one by one (#4003).
    Pure."""
    if not n:
        return ""
    if n == 1:
        return "\n🖼️ 1 name was read from a picture: check it in 📝 Check new names."
    return f"\n🖼️ {n} names were read from pictures: check each in 📝 Check new names."


def thread_suggestions_line(n: int, short: str = "") -> str:
    """The count line for the story threads an upload found (#4453), and a line when the step
    didn't read the whole text (never "none found" for a read that stopped); "" for neither.
    Counts only: the card opens privately, for a DM, from ❓ Questions for you."""
    line = (
        f"\n📜 **{n} story thread{'' if n == 1 else 's'} to check** in ❓ Questions for you."
        if n
        else ""
    )
    return line + (f"\n{THREADS_SHORT[short]}" if short in THREADS_SHORT else "")


def trait_questions_line(n: int) -> str:
    """The count line for an upload whose questions about characters wait: lineage, class
    (#3926) or language (#4229); "" for none."""
    if not n:
        return ""
    return (
        f"\n🧬 **{n} question{'' if n == 1 else 's'} about your characters** "
        f"wait{'s' if n == 1 else ''} for you in ❓ Questions for you."
    )


SHEET_LANGUAGES_SHOWN = 5  # the note names a few; the rest are counted


def heard_sheet_languages(campaign: str, session: str, found: Sequence[tuple[str, str]]) -> str:
    """The DM's private message for languages a session heard a player character speak that their
    sheet lacks (#4229 1d; the ux-critic's words): the campaign and the session first, what was
    heard in the past tense (it can be misheard), and what to do. "" for none."""
    if not found:
        return ""
    shown = found[:SHEET_LANGUAGES_SHOWN]
    lines = [
        f"• **{_md(who)}** spoke **{_md(lang)}**, which isn't on their sheet."
        for who, lang in shown
    ]
    more = len(found) - len(shown)
    if more > 0:
        lines.append(f"…and {more} more.")
    return "\n".join(
        [
            f"🗣️ **{_md(campaign)}**, {session}: DMbot heard",
            *lines,
            "If that's right, the player can add it to their sheet. Nothing was changed.",
        ]
    )


def sheet_languages_line(found: Sequence[tuple[str, str]]) -> str:
    """One plain line for the lore languages that player characters' sheets lack (#4229 slice 1c):
    named, never stored, since the sheet is the truth: "🗣️ Your lore says Testa speaks Elvish,
    which isn't on their sheet." "" for none."""
    if not found:
        return ""
    shown = found[:SHEET_LANGUAGES_SHOWN]
    said = "; ".join(f"**{_md(who)}** speaks **{_md(lang)}**" for who, lang in shown)
    more = len(found) - len(shown)
    rest = f" (and {more} more)" if more > 0 else ""
    return (
        f"\n🗣️ Your lore says {said}{rest}, but the sheet doesn't list it. Add it on the sheet "
        "if it's right."
    )


async def store_languages(
    memory: MemoryStore,
    campaign: Campaign,
    spoken: Sequence[traits_read.Spoken],
    known: Collection[str] = (),
) -> int:
    """The languages the lore says a character speaks (#4229 slice 1b), kept beside the sheets as
    DMbot's read ("not checked yet" on the DM's card) until the DM checks them. Only for a character
    this read is making: a name the campaign had before it (`known`, keys) is never written to
    silently, as #3926 rules for lineage and class; asking about those is its own step. A character
    with a sheet keeps its languages there, so the store skips it; a name two entries share is
    skipped (DMbot can't tell whose). One language that can't be kept never stops the rest.
    Returns how many were added. Never raises: the log gets counts and the error type only."""
    try:
        lookup = CampaignLookup.build(await memory.lookup_data(campaign.guild_id, campaign.id))
        onto = await memory.ontology(campaign.guild_id, campaign.id)
    except Exception as exc:  # the type only: a database error can quote a row
        log.warning("Lore languages couldn't be kept (%s)", type(exc).__name__)
        return 0
    whose: dict[str, set[str]] = {}
    for entry in lookup.names:
        who = lookup.entities.get(entry.entity_id)
        # (a campaign's own kind under character counts: is_a, never the word itself)
        if who is not None and onto.is_a(who.type, "character"):
            whose.setdefault(name_key(entry.text), set()).add(who.id)
    added = skipped = 0
    for one in spoken:
        ids = whose.get(name_key(one.name), set())
        if name_key(one.name) in known or len(ids) != 1:
            skipped += 1
            continue
        entity_id = next(iter(ids))
        try:
            had = {
                name_key(r.name)
                for r in await memory.story_languages(campaign.guild_id, campaign.id, entity_id)
            }
            written = await memory.add_story_language(
                campaign.guild_id, campaign.id, entity_id, one.language, source="background"
            )
        except Exception as exc:  # the type only; the next language still gets its turn
            log.warning("A lore language couldn't be kept (%s)", type(exc).__name__)
            continue
        added += written.value is not None and name_key(one.language) not in had
    if added or skipped:
        log.info("Lore languages: %d added as DMbot's read, %d left for later", added, skipped)
    return added


async def store_place_facts(
    memory: MemoryStore, campaign: Campaign, text: str, session_at: int | None = None
) -> int:
    """A place's land, climate or ruler, from the set phrases right beside its name
    (`map_facts.read_facts`, #4256), written as DMbot's read for the DM to check: they wait on the
    place's card, DM-only, marked "(DMbot read this)". Any place of the campaign named in the text,
    the ones this read just made included; a name two places share is skipped (DMbot can't tell
    which). `session_at`: the session the text was said in, so the table knows it. Never raises;
    the log gets counts per layer only (`unknown` is a place named with nothing found)."""
    try:
        lookup = CampaignLookup.build(await memory.lookup_data(campaign.guild_id, campaign.id))
        onto = await memory.ontology(campaign.guild_id, campaign.id)
    except Exception as exc:  # the type only: a database error can quote a row
        log.warning("Place facts couldn't be read (%s)", type(exc).__name__)
        return 0
    places: dict[str, set[str]] = {}
    groups: dict[str, set[str]] = {}
    for entry in lookup.names:
        who = lookup.entities.get(entry.entity_id)
        if who is None or who.status == REJECTED:
            continue
        if onto.is_a(who.type, "place"):
            places.setdefault(entry.text, set()).add(who.id)
        elif onto.is_a(who.type, "faction"):
            groups.setdefault(entry.text, set()).add(who.id)
    group_ids = {name: next(iter(ids)) for name, ids in groups.items() if len(ids) == 1}
    known = {entry.text for entry in lookup.names}  # (never read as a named culture, #4257 3b)
    found: list[map_fact_store.Read] = []
    counts: Counter[str] = Counter()
    changed: dict[str, bool] = {}  # (a condition said with words of change, by place)
    for name, ids in places.items():
        if len(ids) != 1 or not re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.I):
            continue
        read = map_facts.read_facts(name, text, group_ids, known)
        place = lookup.entities[next(iter(ids))]
        # a road's, pass's or bridge's condition (#4258): lore only in 4a (Supervisor), and only
        # right after a route's own name
        said = route_condition.read(
            name, text, is_route=session_at is None and place.form == place_levels.ROUTE
        )
        if said is not None:
            read.append(map_facts.Found(map_facts.CONDITION, said.value))
            changed[next(iter(ids))] = said.changed
        if not read:
            counts["unknown"] += 1
        for f in read:
            counts[f.layer] += 1
            value = group_ids[f.value] if f.layer == map_facts.CONTROL else f.value
            found.append(
                map_fact_store.Read(
                    next(iter(ids)),
                    f.layer,
                    value,
                    f.how,
                    session_at,
                    f.part,
                    f.culture,
                    changed=f.layer == map_facts.CONDITION and changed.get(next(iter(ids)), False),
                )
            )
    if session_at is None:
        found += await _road_conditions(memory, campaign, text, places, counts)
    if not found:
        return 0
    try:
        written = await memory.add_read_map_facts(
            campaign.guild_id, campaign.id, found, source=BACKGROUND_SOURCE
        )
    except Exception as exc:  # the type only
        log.warning("Place facts couldn't be kept (%s)", type(exc).__name__)
        return 0
    log.info(
        "Place facts read: terrain=%d climate=%d control=%d culture=%d population=%d"
        " condition=%d unknown=%d; %s",
        counts[map_facts.TERRAIN], counts[map_facts.CLIMATE], counts[map_facts.CONTROL],
        counts[map_facts.CULTURE], counts[map_facts.POPULATION], counts[map_facts.CONDITION],
        counts["unknown"],
        dict(sorted(written.value.items())),
    )  # fmt: skip
    return written.value["written"]


async def store_biases(memory: MemoryStore, campaign: Campaign, text: str) -> int:
    """A place's, group's or people's feeling toward a lineage or a named culture, from set phrases
    in the lore (`bias_read`, #4229 slice 4), written as DMbot's read for the DM to check in World
    notes. Lore only (Supervisor's ruling: sessions come after the sample scores). A name two
    entries share is skipped (DMbot can't tell which). Never raises; the log gets counts only."""
    try:
        lookup = CampaignLookup.build(await memory.lookup_data(campaign.guild_id, campaign.id))
        onto = await memory.ontology(campaign.guild_id, campaign.id)
        cultures = {
            name: culture_id
            for culture_id, name, _status in await memory.map_cultures(
                campaign.guild_id, campaign.id
            )
        }
    except Exception as exc:  # the type only: a database error can quote a row
        log.warning("Biases couldn't be read (%s)", type(exc).__name__)
        return 0
    holders: dict[str, set[str]] = {}
    for entry in lookup.names:
        who = lookup.entities.get(entry.entity_id)
        if who is None or who.status == REJECTED or entry.secret:
            continue
        # (a place, a group or a people: a person's own dislike is no bias, the owner's rule)
        if any(onto.is_a(who.type, kind) for kind in ("place", "faction", "people")):
            holders.setdefault(entry.text, set()).add(who.id)
    unique = {name: next(iter(ids)) for name, ids in holders.items() if len(ids) == 1}
    # (off the event loop: a long upload with many names takes a moment, and voice must not wait)
    found = await asyncio.to_thread(bias_read.read, text, unique, cultures)
    if not found:
        return 0
    try:
        written = await memory.add_read_biases(
            campaign.guild_id, campaign.id, found, source=BACKGROUND_SOURCE
        )
    except Exception as exc:  # the type only
        log.warning("Biases couldn't be kept (%s)", type(exc).__name__)
        return 0
    log.info("Biases read: %d found, %d new", len(found), written.value)
    return written.value


async def _road_conditions(
    memory: MemoryStore,
    campaign: Campaign,
    text: str,
    places: Mapping[str, set[str]],
    counts: Counter[str],
) -> list[map_fact_store.Read]:
    """The condition of a road between two places (#4258): "the road between A and B is …" or
    "the road from A to B is …", written only when A and B are each one place of the campaign and
    exactly one known road joins them (never a trip the party made or plans). A road with two
    candidates says nothing: DMbot can't tell which."""
    said = route_condition.read_between(text)
    if not said:
        return []
    by_key = {name.casefold(): ids for name, ids in places.items()}
    roads = [
        r
        for r in await memory.relations(campaign.guild_id, campaign.id, include_secret=True)
        if r.predicate == route_words.ROUTE_TO and r.route_state == route_words.KNOWN
    ]
    out: list[map_fact_store.Read] = []
    for one in said:
        a = by_key.get(one.a) or by_key.get("the " + one.a, set())  # ("the Spine", "Spine")
        b = by_key.get(one.b) or by_key.get("the " + one.b, set())
        if len(a) != 1 or len(b) != 1:
            continue
        pair = a | b
        joins = [r for r in roads if {r.subject_id, r.object_id} == pair]
        if len(joins) != 1:
            counts["road_unclear"] += 1
            continue
        counts[map_facts.CONDITION] += 1
        out.append(
            map_fact_store.Read(
                "", map_facts.CONDITION, one.said.value, relation_id=joins[0].id,
                changed=one.said.changed,
            )
        )  # fmt: skip
    return out


THREADS_UNTIL_S = lore_read.LORE_TIME_LIMIT_S - 60.0  # the story threads' call ends by then
THREADS_MIN_S = 45.0  # with less time left than this, the threads aren't read at all
# What the upload's summary says when the story threads weren't read in full (#4453; counts only)
THREADS_SHORT = {
    "time": "📜 DMbot ran out of time to look for story threads. Upload it again to look.",
    "funds": "📜 DMbot couldn't look for story threads: the AI allowance is used up.",
    "stopped": "📜 DMbot stopped early looking for story threads, so it may have missed some.",
    "failed": "📜 DMbot couldn't look for story threads this time. Upload it again to look.",
}


async def thread_inputs(
    memory: Any, guild_id: int, campaign_id: str
) -> tuple[list[tuple[str, frozenset[str]]], dict[str, set[str]], dict[str, str], list[str]]:
    """What both thread readers check against (#4453, #4522): `have`, every suggestion made before
    and every thread the campaign has, by name key and people (never suggested again); `entries`,
    a name's key to the campaign's people, groups and places it may point at (never the party's own
    group, a rejected entry or a thread: design §6); `names`, entry id to name; and the open
    threads' names, for the session reader's prompt."""
    from dmbot.memory import thread_read
    from dmbot.memory.thread_suggestions import ThreadSuggestionStore
    from dmbot.memory.threads import LIVE_STATES

    lookup = CampaignLookup.build(await memory.lookup_data(guild_id, campaign_id))
    onto = await memory.ontology(guild_id, campaign_id)
    have = list(await ThreadSuggestionStore(memory._db).known(guild_id, campaign_id))
    known: list[str] = []
    for t in await memory.threads(guild_id, campaign_id):
        have.append((name_key(t.thread.name), frozenset(i.who.id for i in t.involved)))
        # (by its condition: comparing the state row itself never matched, so the session reader
        # was told no thread at all; found in #4522 5b)
        if t.state is not None and t.state.condition in LIVE_STATES:
            known.append(t.thread.name)
    rows = []
    for entry in lookup.names:
        who = lookup.entities.get(entry.entity_id)
        if (
            who is None
            or who.status == REJECTED
            or who.party  # (the party is never one of a thread's people: design §6)
            or onto.is_a(who.type, "thread")
        ):
            continue
        rows.append((who.id, who.type, entry.text))
    entries = thread_read.entries_by_name(rows)
    names = {i: e.name for i, e in lookup.entities.items()}
    return have, entries, names, known


async def open_mysteries(memory: Any, guild_id: int, campaign_id: str) -> list[tuple[str, str]]:
    """The open mysteries a session's theories may answer (#4655, quests slice 7b), as (thread id,
    name): kept mysteries that are live (a hint, not started or happening now), the ones touched
    most recently first, at most `readings.MYSTERIES_SHOWN`. The DM's view, as the reading is."""
    from dmbot.memory.models import CONFIRMED
    from dmbot.memory.readings import MYSTERIES_SHOWN
    from dmbot.memory.threads import LIVE_STATES

    live = [
        t
        for t in await memory.threads(guild_id, campaign_id)
        if t.thread.type == "mystery"
        and t.thread.status == CONFIRMED
        and t.state is not None
        and t.state.condition in LIVE_STATES
    ]
    live.sort(key=lambda t: -t.last_touch)
    return [(t.thread.id, t.thread.name) for t in live[:MYSTERIES_SHOWN]]


async def progress_inputs(memory: Any, guild_id: int, campaign_id: str) -> list[Any]:
    """The open threads and their standing parts, for the session reader's progress lines (#4522
    5b; `session_progress.KnownThread`): the DM's view, as the reading is the DM's. Live threads
    only (a hint, not started or happening now), the ones touched most recently first, so the
    model's list keeps the busiest when it is cut."""
    from dmbot.memory import session_progress
    from dmbot.memory.gate import Viewer
    from dmbot.memory.threads import LIVE_STATES

    live = [
        t
        for t in await memory.threads(guild_id, campaign_id)
        if t.state is not None and t.state.condition in LIVE_STATES
    ]
    live.sort(key=lambda t: -t.last_touch)
    live = live[: session_progress.KNOWN_MAX]
    if not live:
        return []
    parts = await memory.parts_of_threads(
        guild_id, campaign_id, [t.thread.id for t in live], Viewer.the_dm()
    )
    standing: dict[str, list[session_progress.KnownPart]] = {}
    for p in parts:
        if p.closed is None and p.status == CONFIRMED:
            standing.setdefault(p.thread_id, []).append(
                session_progress.KnownPart(p.id, p.kind, p.words, p.state)
            )
    # (each thread's tied clues, the DM's view, so a "clue found" can name one: #4624 6c; a thread
    # with none costs one short read)
    clues = {
        t.thread.id: tuple(
            session_progress.KnownClue(c.clue_id, c.name)
            for c in await memory.thread_clues(guild_id, campaign_id, t.thread.id, Viewer.the_dm())
        )
        for t in live
    }
    return [
        session_progress.KnownThread(
            t.thread.id,
            t.thread.name,
            tuple(standing.get(t.thread.id, ())),
            t.state.condition if t.state is not None else "",
            clues.get(t.thread.id, ()),
        )
        for t in live
    ]


async def clue_finders(memory: Any, guild_id: int, campaign_id: str) -> session_progress.Finders:
    """Who may have found a clue in a session (#4624 6c; `session_progress.Finders`): the
    campaign's player characters, by each of their kept names (a name two share is left out), and
    by the player who plays each. Only player characters: an NPC holding a clue has not found it
    (Supervisor's ruling 2 on #4624)."""
    from dmbot.memory import session_progress
    from dmbot.memory.models import PLAYER_CHARACTER, name_key

    pcs = [
        e
        for e in await memory.entities(guild_id, campaign_id, statuses=(CONFIRMED,))
        if e.role == PLAYER_CHARACTER and not e.party
    ]
    ids = {e.id for e in pcs}
    by_name: dict[str, set[str]] = {}
    for e in pcs:
        by_name.setdefault(name_key(e.name), set()).add(e.id)
    for alias in await memory.aliases(guild_id, campaign_id):
        if alias.entity_id in ids and alias.status == CONFIRMED:
            by_name.setdefault(name_key(alias.text), set()).add(alias.entity_id)
    by_player: dict[int, set[str]] = {}
    for e in pcs:
        if e.played_by is not None:
            by_player.setdefault(int(e.played_by), set()).add(e.id)
    return session_progress.Finders(
        {k: next(iter(v)) for k, v in by_name.items() if len(v) == 1},
        {k: next(iter(v)) for k, v in by_player.items() if len(v) == 1},
    )


async def store_thread_suggestions(
    bot: Any,
    campaign: Campaign,
    text: str,
    label: str,
    ai: Any,
    progress: Callable[[str, int, int], None] | None = None,
    *,
    until: float | None = None,
) -> tuple[int, str]:
    """The quests, pursuits and hooks the lore holds (#4453, quests slice 1; `thread_read`): one AI
    call, then the code's checks, then waiting suggestions for the DM (`thread_suggestions`),
    never entries: nothing is added by itself (§9.6). The names they point at are the campaign's
    people, groups and places (never the party's own group, nor a thread); a name two entries
    share is left out. A thread the campaign has, or one suggested before (kept or turned down),
    is never suggested again.

    It is the upload's last step and extra to it: it never fails the upload, and never pushes it
    past its time (`until`, a monotonic time: the call is cut off there, and skipped when too
    little is left). Out of AI funds here ends only this step. Returns how many new suggestions,
    and a key of `THREADS_SHORT` when the step didn't read the whole text ("" when it did)."""
    from dmbot.ai import OUTPUT_FLOOR, AIOutOfFunds
    from dmbot.memory import thread_read
    from dmbot.memory.thread_suggestions import ThreadSuggestionStore

    memory = bot.memory
    left = None if until is None else until - time.monotonic()
    if left is not None and left < THREADS_MIN_S:
        return 0, "time"
    if progress is not None:
        progress("threads", 0, 1)
    said: list[thread_read.Said] = []
    found: list[thread_read.Suggestion] = []
    dropped: dict[str, int] = {}
    short, made = "", 0
    try:
        store = ThreadSuggestionStore(memory._db)
        have, entries, names, _known = await thread_inputs(memory, campaign.guild_id, campaign.id)
        reading = thread_read.read_threads(ai, text, max_tokens=OUTPUT_FLOOR)
        said, short = await (reading if left is None else asyncio.wait_for(reading, left))
        found, dropped = thread_read.check(said, text, entries, names, have=have)
        made = await store.offer(campaign.guild_id, campaign.id, found, label, int(time.time()))
    except TimeoutError:
        short = "time"
    except AIOutOfFunds:
        short = "funds"  # (the names are stored and shown: only this step ends)
    except Exception as exc:  # the type only: a database error can quote a row
        log.warning("Story threads couldn't be suggested (%s)", type(exc).__name__)
        short = "failed"
    finally:
        if progress is not None:
            progress("threads", 1, 1)
    log.info(
        "Story threads: %d listed, %d suggested, %d new%s; dropped %s",
        len(said), len(found), made, f" ({short})" if short else "", dict(sorted(dropped.items())),
    )  # fmt: skip
    return made, short


async def ask_languages(
    memory: MemoryStore,
    campaign: Campaign,
    spoken: Sequence[traits_read.Spoken],
    upload: str,
    notice_id: str | None,
    session_id: str | None = None,
) -> tuple[int, list[tuple[str, str]]]:
    """The languages the lore gives characters the campaign already had (#4229 slice 1c,
    Supervisor's ruling): one with no sheet that doesn't know it yet gets a question, as #3926 does
    for a lineage ("Does Brewner speak Giant?"); a player character whose sheet lacks it is named
    to the DM alone instead (a private line after the upload's note), with nothing stored. Only a
    confirmed character, and never a name two entries share. Returns the new questions and the
    sheet lines. Never raises. `session_id`: heard in that session (#4229 1d), so the question goes
    with its transcript and its speakers' "delete my data" (#4745)."""
    offers: list[trait_offers_mod.Offer] = []
    on_sheets: list[tuple[str, str]] = []
    try:
        lookup = CampaignLookup.build(await memory.lookup_data(campaign.guild_id, campaign.id))
        onto = await memory.ontology(campaign.guild_id, campaign.id)
        whose: dict[str, set[str]] = {}
        for entry in lookup.names:
            who = lookup.entities.get(entry.entity_id)
            if (
                who is not None
                and who.status == CONFIRMED
                and onto.is_a(who.type, "character")  # (a campaign's own kinds too)
            ):
                whose.setdefault(name_key(entry.text), set()).add(who.id)
        ids = {s.name: next(iter(whose[name_key(s.name)])) for s in spoken
               if len(whose.get(name_key(s.name), ())) == 1}  # fmt: skip
        if not ids:
            return 0, []
        everyone = sorted(set(ids.values()))
        known = await memory.languages_known(campaign.guild_id, campaign.id, everyone)
        # (one the DM said no to is never asked again, and `known` leaves it out: #4362)
        said_no = await memory.languages_said_no(campaign.guild_id, campaign.id, everyone)
        for s in spoken:
            entity_id = ids.get(s.name)
            if entity_id is None or name_key(s.language) in said_no.get(entity_id, set()):
                continue
            has = known.get(entity_id, [])
            if any(name_key(k.name) == name_key(s.language) for k in has):
                continue  # already known: nothing to ask or say
            if await memory.has_sheet(campaign.guild_id, campaign.id, entity_id):
                on_sheets.append((lookup.entities[entity_id].name, s.language))
                continue
            offers.append(
                trait_offers_mod.Offer(
                    entity_id,
                    Trait(LANGUAGE, s.language, "", None, False),
                    s.quote,
                    upload,
                    speaker_ids=s.speakers,
                    session_id=session_id,
                )
            )
    except Exception as exc:  # the type only: a database error can quote a row
        log.warning("Language questions couldn't be read (%s)", type(exc).__name__)
        return 0, []
    if not offers:
        return 0, on_sheets
    try:
        store = trait_offers_mod.TraitOfferStore(memory._db)
        return await store.offer(campaign.guild_id, campaign.id, offers, notice_id), on_sheets
    except Exception as exc:  # (the sheet lines are kept: they need no write)
        log.warning("Language questions couldn't be kept (%s)", type(exc).__name__)
        return 0, on_sheets


async def ask_traits(
    memory: MemoryStore,
    campaign: Campaign,
    offers: Sequence[traits_read.Found],
    upload: str,
    notice_id: str | None,
) -> int:
    """The lineages and classes the lore gives characters the campaign has already (#3926,
    Supervisor's ruling): one that would change something (another lineage, or their first; a class
    they don't have) waits as a question for the DM, never written silently. Only a confirmed
    character is asked about, and a name two entries share is not (DMbot can't tell whose). Returns
    how many new questions wait. Never raises: the read is done; the log gets the error type."""
    try:
        lookup = CampaignLookup.build(await memory.lookup_data(campaign.guild_id, campaign.id))
        whose: dict[str, set[str]] = {}
        for entry in lookup.names:
            who = lookup.entities.get(entry.entity_id)
            if who is not None and who.status == CONFIRMED and who.role is not None:
                whose.setdefault(name_key(entry.text), set()).add(who.id)
        ids = {o.name: next(iter(whose[name_key(o.name)])) for o in offers
               if len(whose.get(name_key(o.name), ())) == 1}  # fmt: skip
        if not ids:
            return 0
        links = await memory.rule_links(campaign.guild_id, campaign.id, set(ids.values()))
        lineage = {link.entity_id: link.name for link in links if link.kind == SPECIES}
        classes: dict[str, list[str]] = {}
        for link in links:
            if link.kind == CLASS:
                classes.setdefault(link.entity_id, []).append(link.name)
        wanted = [
            trait_offers_mod.Offer(ids[o.name], o.trait, o.quote, upload)
            for o in offers
            if o.name in ids
            and trait_offers_mod.changes_something(
                o.trait, lineage.get(ids[o.name]), classes.get(ids[o.name], ())
            )
        ]
        if not wanted:
            return 0
        store = trait_offers_mod.TraitOfferStore(memory._db)
        return await store.offer(campaign.guild_id, campaign.id, wanted, notice_id)
    except Exception as exc:  # the type only: a database error can quote a row
        log.warning("Lineage questions couldn't be kept (%s)", type(exc).__name__)
        return 0


def _link_key(a: str, how: str, b: str) -> tuple[str, str, str]:
    return (name_key(a), how, name_key(b))


async def _world(
    choice: str,
    found: Sequence[bg.Found],
    links: Sequence[bg.Connection],
    ai: Any,
    progress: Callable[[str, int, int], None] | None = None,
    until: float | None = None,
    *,
    text: str = "",
    party_keys: Collection[str] = (),
    player_keys: Collection[str] = (),
) -> tuple[set[str], set[tuple[str, str, str]], bool]:
    """What the upload's choice says every player character knows (#2959): the names (by key) and
    the connections (by their two names' keys and the kind), and whether it could all be sorted.
    Spoilers: nothing. World: all of it. Smart guess: the AI's call on one short line each (the
    document's section it is in, the kind, the name with its other names and disguises, and the
    quote the read kept), a spoiler wherever it does not say otherwise. Each line says which section
    of the document it is in, and whether its words name the party (#3963), as hints the AI weighs:
    never the answer by themselves."""
    if choice == lore_knowledge.SPOILERS:
        return set(), set(), True
    smart = choice == lore_knowledge.SMART
    # The sections and the party hint matter only to the AI's sort (#3963): worked out once.
    sections = lore_knowledge.Sections(text) if smart and text else None

    def where(quote: str) -> str:
        return sections.of(quote) if sections is not None else ""

    def hint(quote: str) -> bool:
        return smart and lore_knowledge.party_by_code(quote, party_keys, player_keys)

    lines = [
        lore_knowledge.name_line(
            f.name, f.also, f.secret, f.quote, where(f.quote), names_party=hint(f.quote)
        )
        for f in found
    ] + [
        lore_knowledge.connection_line(
            c.a, c.how, c.b, c.quote, where(c.quote), names_party=hint(c.quote)
        )
        for c in links
    ]

    def sorting(done: int, total: int) -> None:
        if progress is not None:
            progress("sorting", done, total)

    known, ok = await lore_knowledge.decide(choice, lines, ai, sorting, until)
    names = {name_key(f.name) for i, f in enumerate(found) if i in known}
    keys = {_link_key(c.a, c.how, c.b) for i, c in enumerate(links, len(found)) if i in known}
    return names, keys, ok


# The few helpers the suggested-names view shares with this module (public, so a sibling module
# can use them without reaching into private names).
campaign_for = _campaign_for
memory_of = _memory
markdown_safe = _md


def _with_place_spellings(
    known: Mapping[str, Sequence[str]],
    joined: Mapping[str, Sequence[str]],
    names: Mapping[str, str],
) -> dict[str, Sequence[str]]:
    """`known`, with each place's new spellings added under the place's name, so a connection
    written with "North Haven" is kept for "Northhaven" (#3037, #2841)."""
    out: dict[str, Sequence[str]] = {k: list(v) for k, v in known.items()}
    for entity_id, spellings in joined.items():
        if entity_id in names:
            out[names[entity_id]] = [*out.get(names[entity_id], ()), *spellings]
    return out


async def _near_places(
    memory: MemoryStore, campaign: Campaign, found: list[bg.Found]
) -> tuple[dict[str, tuple[str, ...]], dict[str, str], list[bg.Found]]:
    """The new places of a read that are a place the campaign has, written another way (#3037):
    (the existing place's id → the spellings, the places' names by id, the rest). Asked only when
    the read found a place."""
    if not any(f.kind == place_spellings_mod.PLACE for f in found):
        return {}, {}, found
    lookup = CampaignLookup.build(await memory.lookup_data(campaign.guild_id, campaign.id))
    places: dict[str, list[str]] = {}
    for entry in lookup.names:
        owner = lookup.entities.get(entry.entity_id)
        if owner is not None and owner.type == place_spellings_mod.PLACE:
            places.setdefault(entry.entity_id, []).append(entry.text)
    refused = await memory.refused_spellings(campaign.guild_id, campaign.id)
    joined, rest = place_spellings_mod.near_places(found, places, refused)
    return joined, {i: lookup.entities[i].name for i in joined}, rest


async def save_place_spellings(
    memory: MemoryStore,
    campaign: Campaign,
    joined: Mapping[str, Sequence[str]],
    held: lore_context.Held | None,
    text: str,
    source: str,
) -> None:
    """The other spellings of places the campaign has, saved as suggestions on those places, the
    same way as a lore text's earlier names (#3034): waiting for the DM's yes, seen by no player,
    never a second place. A refusal is logged and the read goes on."""
    if not joined:
        return
    try:
        waiting = {a.id for a, _ in await memory.suggested_names(campaign.guild_id, campaign.id)}
        more = [MoreNames(i, tuple(names), (), proposed=True) for i, names in joined.items()]
        await memory.add_names(campaign.guild_id, campaign.id, [], source=DM, more=more)
        added = [
            a for a, _ in await memory.suggested_names(campaign.guild_id, campaign.id)
            if a.id not in waiting
        ]  # fmt: skip
    except MemoryRuleError as exc:
        log.info("Skipped the place spellings of a lore text: %s", exc)
        return
    except Exception:  # the names of the read are stored already: this must not undo the read
        log.exception("The place spellings of a lore text could not be saved")
        return
    if held is None or not text:
        return
    for alias in added:  # the sentence around each, for its question (memory only)
        held.put(campaign.guild_id, alias.id, lore_context.around(text, "", alias.text), source)


async def save_earlier_names(
    memory: MemoryStore,
    campaign: Campaign,
    spellings: Mapping[str, Sequence[str]],
    secret: Collection[str],
    held: lore_context.Held | None = None,
    text: str = "",
    known_by: str = "",
    source: str = "",
) -> None:
    """The other names a lore text gives a name the campaign already has (#3034): a pseudonym, an
    earlier or birth name, a nickname. They are saved as suggestions on that entry (never a new
    character, never confirmed for the DM), secret when the text called the name a disguise.
    A spelling the entry has, or another entry uses, is left out by the store, so reading the
    same text twice adds nothing. A refusal is logged: the read goes on without them."""
    if not spellings:
        return
    lookup = CampaignLookup.build(await memory.lookup_data(campaign.guild_id, campaign.id))
    more: list[MoreNames] = []
    claims: dict[str, set[str]] = {}
    for main, found in spellings.items():
        for sp in found:
            claims.setdefault(name_key(sp), set()).add(name_key(main))
    for main, found in spellings.items():
        found = tuple(sp for sp in found if len(claims[name_key(sp)]) == 1)  # (not two names')
        ids = {e.entity_id for e in lookup.by_key.get(name_key(main), ()) if not e.person}
        if len(ids) != 1:
            continue  # (no such entry, or two: DMbot will not guess which one is meant)
        hidden = tuple(sp for sp in found if name_key(sp) in secret)
        shown = tuple(sp for sp in found if name_key(sp) not in secret)
        more.append(MoreNames(next(iter(ids)), shown, hidden, proposed=True))
    if not more:
        return
    try:
        waiting = {a.id for a, _ in await memory.suggested_names(campaign.guild_id, campaign.id)}
        await memory.add_names(campaign.guild_id, campaign.id, [], source=DM, more=more)
    except MemoryRuleError as exc:
        log.info("Skipped the earlier names of a background: %s", exc)
        return
    except Exception:  # the names of the read are stored already: this must not undo the read
        log.exception("The earlier names of a background could not be saved")
        return
    try:
        # only the names this call added: one an earlier upload suggested keeps its own knowers
        added = [
            a for a, _ in await memory.suggested_names(campaign.guild_id, campaign.id)
            if a.id not in waiting
        ]  # fmt: skip
    except Exception:
        log.exception("The suggested names could not be read")
        return
    if known_by:  # the uploader's character knows the secret names it gave (#2935), as store() does
        for alias in added:
            if alias.secret:
                await _secret_names_known_by(
                    memory, campaign, alias.entity_id, [alias.text], known_by
                )
    if held is None or not text:
        return
    for alias in added:  # the sentence around each, for its question (memory only)
        held.put(campaign.guild_id, alias.id, lore_context.around(text, "", alias.text), source)


async def store(
    memory: MemoryStore,
    campaign: Campaign,
    found: list[bg.Found],
    held: lore_context.Held | None = None,
    text: str = "",
    known_by: str = "",
    world: Collection[str] = (),
    fold_secret: bool = False,
    source: str = "",
    traits: Mapping[str, Sequence[Trait]] | None = None,
    made: dict[str, str] | None = None,
    notes: Mapping[str, str] | None = None,
    refused: Counter[str] | None = None,
    upload_kind: str = UPLOAD_UNKNOWN,
) -> dict[str, list[str]]:
    """Each name as a suggestion with its quote (never confirmed), its other spellings with it and
    a disguise kept as a secret name. One change for the whole list: one reload of the live names,
    one Undo. Returns the new suggestions' IDs for each kind. What is stored stays the short quote
    (the text is never kept, #2167); `held` gets the sentence around each name, cut from `text`
    while it is still in memory, for the review card to show (#2561): memory only, never stored.
    `world` (#2959): the keys of the names the players know (the upload's choice); each is stored
    not held back from them, with its other names, so the old flags show it once the DM confirms
    it and the who-knows list follows the flags (nothing is written to that list here).
    `fold_secret`: only when the DM chose "everyone knows it", a disguise the text gives is just
    another public name. `traits` (#2959 item 3): a new character's lineage and classes, by its
    name's key, written in the same change as the name.
    `refused` (#5056): counted by the rule's fixed label, each name a rule refuses; it is left out
    alone while the others are stored.
    `known_by` (the uploader's player character, #2935): a secret name the upload gives starts as
    known by that character, as a kept connection does; with none, it is the DM's alone. That is
    set after the names, in changes of its own: Undo of the names removes the name and, with it,
    who knew it."""
    names: list[NewName] = []
    items: list[bg.Found] = []
    for item in found:
        try:
            # one refused name must not stop the others; kept although `name_refusal` below checks
            # this too: it runs before each name's note and place level are worked out
            check_named(item.kind, item.name)
        except MemoryRuleError as exc:
            log.info("Skipped a name from a background: %s", exc)
            trace_note.note(item.name, trace_note.STORE_REFUSED)
            continue
        note = f'{BACKGROUND}: "{item.quote}"' if item.quote else BACKGROUND
        # (where the note's words came from, #5333: the upload, of the kind its read decided
        # (`upload_kind`, #5519), as its kept connections say; the bare word is DMbot's, unknown)
        note_from = dfrom.uploaded(upload_kind) if item.quote else None
        if notes and name_key(item.name) in notes:  # (its own note: read from a picture, #4003)
            note, note_from = notes[name_key(item.name)], dfrom.PICTURED
        if len(note) > DESCRIPTION_MAX:
            note, note_from = BACKGROUND, None  # a long quote goes, the name stays
        known = name_key(item.name) in world
        if known and fold_secret:  # the DM said all of it is known: a disguise is just a name
            item = replace(item, also=tuple(dict.fromkeys((*item.also, *item.secret))), secret=())
        names.append(
            NewName(
                item.name,
                item.kind,
                PROPOSED,
                others=item.also,
                secrets=item.secret,
                note=note,
                note_from=note_from,
                # (a name the choice calls known is stored not held back; the list follows when the
                # DM confirms it, at the hook's 1.0: only a connection's certainty is lowered for
                # a smart guess, #2959)
                shown=known,
                # only an item the unique-item judge kept reaches this point (#3618)
                unique=True if item.kind == "item" else None,
                # the players' line (#2967 slice a): only when the DM said the players know all of
                # it; a spoilers upload, a smart guess and a backstory never fill it
                players_text=item.about if known and fold_secret else "",
                traits=tuple((traits or {}).get(name_key(item.name), ())),
                # how big a place is, from its name or the words beside it (#4173 slice 1): the
                # store keeps it only for a place, and no word means no level, never a guess
                place_level=place_levels.read_level(item.name, item.quote, item.about, text),
                # its form, water or route, from its own name only (#4173 slice 6a)
                form=place_levels.read_form(item.name) if item.kind == "place" else None,
            )
        )
        items.append(item)
    stored: dict[str, list[str]] = {}
    # Each name checked as `add_names` will check it (#5056): one that a rule refuses is left out
    # alone and counted by its rule, where it used to make the whole call raise and lose every
    # name of the upload. (A stand-in store without the campaign's kinds skips this: `add_names`
    # still checks, as before. The kinds are read before the write: one the DM switches off in
    # between still makes `add_names` refuse the whole call, as before, and is logged below.)
    ontology = getattr(memory, "ontology", None)
    if names and ontology is not None:
        onto = await ontology(campaign.guild_id, campaign.id)
        refusals = [name_refusal(onto, n) for n in names]
        left_out = Counter(r for r in refusals if r)
        if left_out:
            # (fixed labels and counts only: never a name from the DM's text)
            log.info(
                "Left out %d name(s) a rule refused: %s",
                sum(left_out.values()),
                ", ".join(f"{k}={v}" for k, v in sorted(left_out.items())),
            )
            if refused is not None:
                refused.update(left_out)
            for item, why in zip(items, refusals, strict=True):
                if why:  # (the rule's fixed label)
                    trace_note.note(item.name, trace_note.STORE_REFUSED, why)
            keep = [i for i, r in enumerate(refusals) if not r]
            names, items = [names[i] for i in keep], [items[i] for i in keep]
    if not names:
        return stored
    try:
        written = await memory.add_names(
            campaign.guild_id, campaign.id, names, source=DM, entity_source=BACKGROUND_SOURCE
        )
    except MemoryRuleError as exc:
        log.info("Skipped the names from a background: %s", exc)
        for item in items:
            trace_note.note(item.name, trace_note.STORE_REFUSED)
        return stored
    for name, item, entity_id in zip(names, items, written.value, strict=False):
        # (None: its key was taken meanwhile, or the entry is gone)
        trace_note.note(
            item.name, trace_note.STORE_REFUSED if entity_id is None else trace_note.STORED
        )
        if entity_id is not None:
            stored.setdefault(name.type, []).append(entity_id)
            if made is not None:  # (each new name's key to its entry, for the NPC guesses)
                made[name_key(item.name)] = entity_id
            if held is not None and text:
                held.put(
                    campaign.guild_id,
                    entity_id,
                    lore_context.around(text, item.quote, item.name),
                    source,
                )
            if known_by and item.secret:
                await _secret_names_known_by(memory, campaign, entity_id, item.secret, known_by)
    places = [n for n, e in zip(names, written.value, strict=False) if e and n.type == "place"]
    if places:  # (counts only; level_unknown shows the words the fixed list misses, #4173)
        log.info(
            "Places read: %d with a size, level_unknown=%d",
            sum(1 for n in places if n.place_level),
            sum(1 for n in places if not n.place_level),
        )
    return stored


async def _record_sources(
    memory: MemoryStore,
    campaign: Campaign,
    stored: Mapping[str, Sequence[str]],
    upload: Upload,
    label: str,
    headings: Mapping[str, str] | None = None,
) -> None:
    """Which upload made the names just stored (#3675 Part B), for the Names page's filter: the
    website's upload id when there is one, else the dated label the DM sees. Only names this read
    made (a name another entry already had is not this upload's). Never a reason to lose a name:
    a failed write is logged by its type and the names stay. `headings`: by entry id, the section
    each was read under (#5050), kept beside the label."""
    made = [i for ids in stored.values() for i in ids]
    record = getattr(memory, "record_name_sources", None)  # (a stand-in store may not have it)
    if not made or record is None:
        return
    try:
        await record(
            campaign.guild_id,
            campaign.id,
            made,
            upload_key=upload.source_id or label,
            label=label,
            **({"headings": dict(headings)} if headings else {}),
        )
    except Exception as exc:  # the type only: a database error can quote a row
        log.warning("Couldn't record which upload the names came from (%s)", type(exc).__name__)


def inferred_line(reason: str) -> str:
    """The card's line for a connection DMbot inferred (#2959 item 5), or "": the text implies it
    but doesn't say it, so it is DMbot's suggestion, never the DM's own words."""
    if not reason:
        return ""
    return f"🤔 **DMbot's guess:** {_md(reason)} (your lore doesn't say so)\n"


async def _npc_guesses(
    memory: MemoryStore,
    campaign: Campaign,
    found: Sequence[bg.Found],
    links: Sequence[bg.Connection],
    text: str,
    players: Collection[str],
    ai: Any,
    *,
    until: float | None = None,
) -> dict[tuple[str, str, str], dict[str, float]]:
    """DMbot's guess of which of the read's own NPCs and groups know each name and connection
    (`lore_knowledge.guess_npcs`, #2959 slice 3), after the names are stored. A name's guesses wait
    for the DM's yes (`MemoryStore.add_npc_guesses`); the connections' are returned, by their ends'
    keys and kind, to ride on their waiting rows. Never a player character, never someone outside
    the read, and never a reason to stop the read: a failure is logged by its type."""
    people = [f for f in found if f.kind in ("npc", "faction") and name_key(f.name) not in players]
    if not people or ai is None:
        return {}
    lines = [lore_knowledge.name_line(f.name, f.also, f.secret, f.quote) for f in found] + [
        lore_knowledge.connection_line(c.a, c.how, c.b, c.quote) for c in links
    ]
    try:
        got = await lore_knowledge.guess_npcs(ai, text, lines, [p.name for p in people], until)
        if not got:
            return {}
        ids = {
            name_key(e.name): e.id
            for e in await memory.entities(
                campaign.guild_id, campaign.id, statuses=("proposed", "confirmed")
            )
        }
        knower = [ids.get(name_key(p.name)) for p in people]
        waiting: list[tuple[str, str, float]] = []
        out: dict[tuple[str, str, str], dict[str, float]] = {}
        for i, who in got.items():
            mine: dict[str, float] = {}
            for j, sure in who.items():
                k = knower[j] if j < len(knower) else None
                if k is not None:
                    mine[k] = sure
            if not mine:
                continue
            if i < len(found):
                entry = ids.get(name_key(found[i].name))
                if entry is not None:
                    waiting.extend((entry, k, c) for k, c in mine.items() if k != entry)
            elif i - len(found) < len(links):
                c = links[i - len(found)]
                out[(name_key(c.a), c.how, name_key(c.b))] = mine
        if waiting:
            await memory.add_npc_guesses(campaign.guild_id, campaign.id, waiting)
        log.info("NPC guesses: %d for names, %d for connections", len(waiting), len(out))
        return out
    except Exception as exc:  # the type only: a database error can quote a row
        log.warning("NPC guesses stopped (%s)", type(exc).__name__)
        return {}


def _traits_of(
    lines: Sequence[str],
    text: str,
    found: Sequence[bg.Found],
    known: Collection[str],
    campaign: Campaign,
    dropped: Counter[str],
    homebrew: Mapping[str, str] | None = None,
    *,
    offers: list[traits_read.Found] | None = None,
) -> dict[str, list[Trait]]:
    """The checked traits of this read's new names, by name key (`traits_read`). A lineage is found
    in the campaign's homebrew first (`homebrew`, #3926), then in the rules newest first, in the
    campaign's target then fallback ruleset; a 2014-only entry keeps its edition, so it shows
    `[Legacy 2014]`. A trait for a name the campaign has already goes into `offers` (#3926), to
    be asked about. Counts only, in the read's dropped counts."""
    if not lines:
        return {}
    resolve = traits_read.rules_resolver(
        campaign.target_ruleset, campaign.fallback_ruleset, homebrew
    )
    names = [n for f in found for n in (f.name, *f.also)]
    out: dict[str, list[Trait]] = {}
    for got in traits_read.read_traits(
        lines, text, names, resolve, dropped, existing=known, offers=offers
    ):
        out.setdefault(name_key(got.name), []).append(got.trait)
    # (a trait given under another name of the same entry belongs to that entry's main name)
    for f in found:
        for other in f.also:
            if name_key(other) in out and name_key(other) != name_key(f.name):
                out.setdefault(name_key(f.name), []).extend(out.pop(name_key(other)))
    return out


async def _homebrew_lineages(bot: Any, campaign: Campaign) -> dict[str, str]:
    """The lineages this campaign's homebrew names (#3926), for the trait lookup: its own usable
    entries, then the packs and shared sets it follows (`HomebrewReader`, one read per upload).
    Never another campaign's. A failed read gives none, so the rules are looked in as before."""
    reader = getattr(bot, "homebrew_reader", None)
    if reader is None:
        return {}
    try:
        return traits_read.homebrew_lineages(await reader.list(campaign.guild_id, campaign.id))
    except Exception as exc:  # the type only: a database error can quote a row
        log.warning("Homebrew lineages couldn't be read (%s)", type(exc).__name__)
        return {}


async def _secret_names_known_by(
    memory: MemoryStore, campaign: Campaign, entity_id: str, secrets: Sequence[str], known_by: str
) -> None:
    """The secret spellings this upload gave one entry start as known by the uploader's character
    (#2935). A refusal (a character since demoted) leaves the name with the DM alone, as before."""
    wanted = {name_key(s) for s in secrets}
    found = await memory.aliases(
        campaign.guild_id, campaign.id, entity_id=entity_id, include_secret=True
    )
    for alias in found:
        if not alias.secret or name_key(alias.text) not in wanted:
            continue
        try:
            await memory.set_alias_knowers(
                campaign.guild_id,
                campaign.id,
                alias.id,
                [known_by],
                source=DM,
                dm_chose_secret=False,
                backstory_of=known_by,  # (from that character's backstory, #4795)
                adding=True,  # (everyone the DM told already keeps knowing it, #4977)
            )
        except MemoryRuleError:
            log.info("A secret name's first knowers were refused")
        except Exception:  # the names are stored: this only leaves the name with the DM alone
            log.exception("A secret name's first knowers could not be set")


def _plural(kind: str, count: int) -> str:
    one, many = bg.LABELS.get(kind, (kind, kind + "s"))
    return f"{count} {one if count == 1 else many}"


async def confirmed_aliases(memory: MemoryStore, campaign: Campaign) -> dict[str, tuple[str, ...]]:
    """Each confirmed public name of the campaign (its key) to the other confirmed public spellings
    that mean only it (#2762), so a document that says "the Ashen King" can back a link the AI
    wrote with the name. Every owner of a spelling is counted first (secret ones, ones not yet
    confirmed, kinds the players don't know and the table's own people included) and a spelling
    with more than one owner, or a secret one, is refused: nothing here may ever match the wrong
    name or touch a secret. A spelling too plain to name anyone (a bare title) is left out too."""
    lookup = CampaignLookup.build(await memory.lookup_data(campaign.guild_id, campaign.id))
    owners: dict[str, set[str]] = {}
    for key, entries in lookup.by_key.items():
        owners.setdefault(key, set()).update(e.entity_id for e in entries)
    for key, people in lookup.people_by_key.items():  # (a person at the table owns it too)
        owners.setdefault(key, set()).update(f"person:{e.entity_id}" for e in people)
    out: dict[str, list[str]] = {}
    for key, entries in lookup.by_key.items():
        if len(owners[key]) != 1 or not usable_alias(key):
            continue
        if not all(e.confirmed and not e.secret and not e.person for e in entries):
            continue
        if not all(descriptions.matches_alone(e.text, e.kind, "") for e in entries):
            continue  # (a description is not a name: #3431)
        (entity,) = owners[key]
        canonical = name_key(lookup.entities[entity].name)
        if key != canonical:
            out.setdefault(canonical, []).append(key)
    return {k: tuple(v) for k, v in out.items()}


def _waiting_note(queued: int) -> str:
    if not queued:
        return ""
    return CONNECTIONS_NOTE.format(count=queued, s="" if queued == 1 else "s")


# What became of each connection line, for the summary (#2642). Every reason `keep_connections`,
# `read_connections` and the lore read count falls in one of these three, and what is left over
# (a slice cut at the time limit, a line the model did not shape) is "not read", so the parts
# always add up to what was found.
KNOWN_ALREADY = ("same_pair", "already_have", "already_waiting")
LEFT_OUT = (
    "name_not_found", "which_one", "unreadable", "word_not_allowed", "bad_names", "not_in_text",
    "spelling_clash", "which_way", "bad_kind",
)  # fmt: skip
NOT_READ = ("cut_before_check", "over_cap")


def _found_note(
    found: int,
    kept: int,
    *,
    ready: int | None = None,
    dropped: Mapping[str, int] | None = None,
    questions: Sequence[str] = (),
    changes: int = 0,
    always: bool = False,
) -> str:
    """What became of the connection lines DMbot saw in the text (#2563, #2642), so a shorter
    list is never a silent one: "Found 34 connections: 30 ready to check, 3 wait for names you
    haven't confirmed, 2 already known, 1 left out (Which Mara?)". The parts add up to `found`.
    A connection is kept only when its two ends are names and the words are really in your text;
    DMbot never guesses one. Counts, and the DM's own words for a question, shown to them only."""
    lost = dropped or {}
    if found <= kept and not lost.get("which_waiting", 0) and not changes and not always:
        return ""
    known = sum(lost.get(k, 0) for k in KNOWN_ALREADY)
    left = sum(lost.get(k, 0) for k in LEFT_OUT)
    whose = lost.get("whose", 0)
    picking = lost.get("which_waiting", 0)
    unread = sum(lost.get(k, 0) for k in NOT_READ)
    # whatever else is missing (cut at the time limit, not shaped) is "not read"
    unread += max(0, found - kept - known - left - whose - picking - unread)
    ready_n = kept if ready is None else min(ready, kept)
    waits = kept - ready_n
    changing = min(changes, ready_n)  # (a change ends a live connection, so its ends are real)
    ready_text = (
        f"{ready_n} ready to check ({ready_n - changing} new, {changing} "
        f"change{'' if changing == 1 else 's'})"
        if changing and ready_n > changing
        else f"{changing} change{'' if changing == 1 else 's'} ready to check"
        if changing
        else f"{ready_n} ready to check"
    )
    asked = ", ".join(f"Which {_md(q)}?" for q in questions[:3])
    parts = [
        ready_text if ready_n else "",
        f"{waits} wait for names you haven't confirmed" if waits else "",
        f"{known} already known" if known else "",
        f"{left} left out" + (f" ({asked})" if asked else "") if left else "",
        f'{whose} about "I" left out: upload again and say whose backstory it is' if whose else "",
        f"{picking} need your pick: press 📜 Check the connections" if picking else "",
        f"{unread} not read in time" if unread else "",
    ]
    return (
        f"\n🔎 Found {found} connection{'' if found == 1 else 's'}: "
        + ", ".join(x for x in parts if x)
        + ". DMbot keeps one only when both ends are names and the words are really in your "
        "text, so a few may be missing. You can add any you know from a name's card."
    )


async def summary(
    interaction: discord.Interaction,
    campaign: Campaign,
    label: str,
    stored: dict[str, list[str]],
    queued: int = 0,
    *,
    cut: bool = False,
    links_found: int = 0,
    ready: int | None = None,
    dropped: Mapping[str, int] | None = None,
    questions: Sequence[str] = (),
    changes: int = 0,
    suggested: int = 0,
    knowledge_note: str = "",
    held: Collection[str] = (),
) -> discord.Message | None:
    """Say what the reading found. The summary with the Add all buttons is a real message in the
    campaign's DM Bot channel when it can be posted there (#3873): the private questions after
    an upload open it, and it is edited as the names are answered. The DM's own card then only
    points to it. Without a channel, or without permission, it stays on the DM's own card as it
    always was. Returns the posted message, or None."""
    total = sum(map(len, stored.values()))
    links_waiting = queued + (dropped or {}).get("which_waiting", 0)
    waiting = links_waiting + suggested  # (the 📜 button shows for names too)
    names_note = (
        f"\n🔎 {suggested} other name{'' if suggested == 1 else 's'} to check: press 📜 Check "
        "the connections. Nothing uses a name until you say yes."
        if suggested
        else ""
    )
    note = (knowledge_note if total or waiting else "") + _found_note(
        links_found,
        queued,
        ready=ready,
        dropped=dropped,
        questions=questions,
        changes=changes,
        always=not total and bool(links_waiting),  # (names alone are no 'Found 0 connections')
    )
    if not total:
        # Never "no names" after a cut-off: the reading did not finish, so nothing is known (#2454)
        # and never "Nothing was added" while connections wait for a yes (#3021)
        posted = await _deliver(
            interaction,
            campaign,
            (
                CUT_NOTHING.format(label=_md(label))
                if cut
                else f"🤖 DMbot found no new names in {_md(label)}."
                + (
                    note
                    + names_note
                    + (
                        "\nPress 📜 Check the connections to look at them one by one."
                        if ready is None
                        or ready
                        or suggested
                        or (dropped and dropped.get("which_waiting"))
                        else ""
                    )
                    if waiting
                    else " Nothing was added." + note
                )
            ),
            BulkConfirm(campaign.id, not_held(stored, held), waiting)
            if waiting and not cut
            else None,
        )
        if queued:  # the names were all known already: the connections may be ready
            await offer_ready(interaction, campaign.id)
        return posted
    parts = ", ".join(
        _plural(k, len(ids)) for k, ids in sorted(stored.items(), key=lambda x: -len(x[1]))
    )
    # (a name read from a picture is left out of every "Add all": the DM checks each one, #4003)
    text = (
        f"📜 **{total} name{'' if total == 1 else 's'} to check** from {_md(label)}: "
        f"{parts}.\nThey wait in 📝 Check new names, each with its line from your text. "
        "Nothing is added until you say yes, and **Add all** adds every name of that "
        "group. DMbot can miss names or put one in the wrong group, so look them over."
        + (CONNECTIONS_NOTE.format(count=queued, s="" if queued == 1 else "s") if queued else "")
        + note
        + names_note
        + (CUT_NOTE if cut else "")
    )
    offered = not_held(stored, held)
    view = BulkConfirm(
        campaign.id,
        offered,
        waiting,
        first_words=text,  # (#4427: the card says what was added and what is left after a press)
        total=total,
        extra_left=max(0, total - sum(len(v) for v in offered.values())),
    )
    return await _deliver(interaction, campaign, text, view)


async def announce(
    interaction: discord.Interaction, bot: Any, campaign: Campaign, done: BackgroundRead
) -> discord.Message | None:
    """The upload added what DMbot was sure of by itself (#3878): its notice goes live in the DM
    Bot channel (and privately), the DM's own card says the same and points to it. What is left
    to answer keeps its button on the notice. Returns the channel message, or None."""
    from dmbot.ui.upload_notice import notice_text, notice_view

    notice = done.notice
    asks: list[Callable[[], discord.ui.Item[Any]]] = []
    if done.questions_left:
        waiting = await bot.count_waiting(campaign.guild_id, campaign.id)
        if waiting.names:
            asks.append(partial(RecapNamesButton, campaign.guild_id, campaign.id))
        if waiting.connections:
            from dmbot.dm_screen import links_ready  # (it imports this module's neighbours)

            asks.append(partial(links_ready.ReadyButton, campaign.id))
    if done.trait_questions:  # (the question itself opens privately, for a DM: #3926)
        from dmbot.ui.trait_questions import TraitQuestionsButton

        asks.append(partial(TraitQuestionsButton, campaign.id))
    if done.thread_suggestions:  # (the card opens privately, for a DM: #4453)
        from dmbot.ui.thread_questions import ThreadQuestionsButton

        asks.append(partial(ThreadQuestionsButton, campaign.id))
    if done.secret_questions:  # (the card opens privately, for a DM: #4524)
        from dmbot.ui.secret_questions import SecretQuestionsButton

        asks.append(partial(SecretQuestionsButton, campaign.id))
    private = secret_questions_ui.revealed_text(list(done.revealed_lines))
    posted: discord.Message | None = await bot.post_upload_notice(
        campaign, notice, done.questions_left, asks, private=private
    )
    text = notice_text(notice.label, notice.counts, done.questions_left)
    if posted is not None:
        card = f"{text}\n{NOTICE_IN_THE_CHANNEL.format(link=posted.jump_url)}"
        view = None
    else:  # (no DM Bot channel, or it could not be posted there: the notice stays on this card)
        card = text
        view = notice_view(notice, site_url=bot.settings.site_url, asks=[m() for m in asks])
    if done.knowledge_note:
        card += done.knowledge_note
    # (#4003 slice b: on the DM's own card)
    card += pictures_unread_line(done.pictures_unread, done.unread_pages)
    card += names_over_cap_line(done.dropped)
    card += pictures_kept_line(done.pictures_kept, done.pictures_not_kept, done.pictures_undo)
    card += maps_asked_line(done.maps_asked, done.maps_over, done.maps_unsent)
    if interaction.user.id in campaign.dm_user_ids:  # (a manager who isn't a DM: counts only)
        card += private
    with contextlib.suppress(discord.HTTPException):
        await interaction.edit_original_response(content=card, view=view, allowed_mentions=NO_PINGS)
    return posted


SHARED_TIMEOUT_S = 24 * 3600  # a summary in the channel stays usable for a day
ALL_ANSWERED = "✅ All answered."
NOTICE_IN_THE_CHANNEL = "📜 The notice, with Undo this upload, is in {link}."
IN_THE_CHANNEL = (
    "📜 The list is in {link}: the names to check, with **Add all**. Only game masters can use "
    "its buttons."
)


async def _deliver(
    interaction: discord.Interaction,
    campaign: Campaign,
    content: str,
    view: BulkConfirm | None,
) -> discord.Message | None:
    """Show a names summary. With buttons and a DM Bot channel (the campaign's `dmb-dm-bot-…`
    channel, where upkeep belongs, not the DM screen, which is for live play) it is posted there as
    a real message, so the private questions can open it (#3873); the DM's own card then points to
    it.
    Counts only in either place. When the channel is unknown, gone, or DMbot may not post there, it
    stays on the DM's own card, as before. Returns the posted message, or None."""
    posted: discord.Message | None = None
    if view is not None and campaign.dm_bot_channel_id:
        view.shared = True
        view.timeout = SHARED_TIMEOUT_S
        with contextlib.suppress(Exception):  # (never fatal: the card below is the fallback)
            posted = await _bot(interaction).post_message(campaign.dm_bot_channel_id, content, view)
    if posted is not None and view is not None:
        view.message = posted
        view.words = content
        with contextlib.suppress(discord.HTTPException):
            await interaction.edit_original_response(
                content=IN_THE_CHANNEL.format(link=posted.jump_url),
                view=None,
                allowed_mentions=NO_PINGS,
            )
        return posted
    if view is not None:
        view.shared = False
        view.timeout = VIEW_TIMEOUT_S
    await interaction.edit_original_response(content=content, view=view, allowed_mentions=NO_PINGS)
    if view is not None:
        view.origin = interaction
    return None


async def own_kinds(memory: MemoryStore, campaign: Campaign) -> dict[str, str]:
    """The campaign's own relationships (key → how it reads), offered to the AI beside the
    built-in kinds, at most MAX_OWN_KINDS."""
    onto = await memory.ontology(campaign.guild_id, campaign.id)
    taken = {*bg.CONNECTIONS.values(), bg.OTHER}
    own = {
        p.key: p.label
        for p in onto.predicates.values()
        if not p.core and p.status == ACTIVE and p.key not in taken
    }
    return dict(sorted(own.items())[: bg.MAX_OWN_KINDS])


def upload_label(label: str, now: float) -> str:
    """The upload as the DM will see it on a card and in the DM-screen notice: its name and the
    day, "Tavin's backstory, 24 Oct" (#2650). Cut to what the queue keeps."""
    day = time.gmtime(now)
    when = f", {day.tm_mday} {time.strftime('%b', day)}"
    return logic.shorten(label, UPLOAD_MAX - len(when)) + when  # (the date is never cut off)


def _kept_thing(lookup: CampaignLookup, onto: Ontology, e: NameEntry) -> bool:
    """A kept item's or place's own main name in small letters ("wolf figurine") is an end too
    (#4923; Supervisor's ruling): only its main name, never another spelling; only an item or a
    place (people and groups keep #3431's rule: "the guard"); the only entry with that name key
    (any spelling of any entry, secret or waiting too), so two are never a guess; and never one
    starting "the", "a" or "an". The caller checks it is confirmed, not secret and no person at the
    table, and matches it only whole (`background.keep_connections`'s `whole_only`). `by_key` holds
    story names only (the table's people are `people_by_key`), so a person never counts here."""
    entity = lookup.entities[e.entity_id]
    return (
        e.text == entity.name
        and (onto.is_a(entity.type, "item") or onto.is_a(entity.type, "place"))
        and descriptions.kept_thing_alone(e.text)
        and len({x.entity_id for x in lookup.by_key.get(e.key, ())}) == 1
    )


def _pronoun_ends(ends: Mapping[str, str], whole_only: Collection[str]) -> list[str]:
    """The names an open pronoun may be settled to: the ends, without the small-letter things
    #4923 let in, which reach only connections that name them whole."""
    return [n for n in ends.values() if n not in whole_only]


async def queue_links(
    bot: Any,
    memory: MemoryStore,
    campaign: Campaign,
    found: list[bg.Found],
    answers: list[list[bg.Connection]],
    own: set[str],
    *,
    truth: bool = False,
    dropped: bg.Dropped | None = None,
    questions: list[str] | None = None,
    keys: set[tuple[str, str, str]] | None = None,
    upload: str = "",
    speaker: str | None = None,
    known_by: str = "",
    unsettled: Sequence[bg.Unsettled] = (),
    players: Collection[str] = (),
    unnamed: Sequence[who_resolve.UnnamedLink] = (),
    who_ai: who_ask.Client | None = None,
    on_who: Callable[[int, int], None] | None = None,
    until: float | None = None,
    known_spellings: Mapping[str, Sequence[str]] | None = None,
    secret_spellings: Collection[str] = (),
    world_links: Collection[tuple[str, str, str]] = (),
    world_all: bool = False,
    world_level: int = lore_knowledge.SURE,
    owner_of: Callable[[str], str] | None = None,
    made_unnamed: list[str] | None = None,
    npc_guesses: Mapping[tuple[str, str, str], Mapping[str, float]] | None = None,
    text: str = "",
    revealable: list[Relation] | None = None,
    upload_kind: str = UPLOAD_UNKNOWN,
) -> int:
    """Keep the reading's connections for later (`BackstoryLinks`), as entry IDs. An end is a
    name of this reading or a confirmed public name of the campaign; a pair the campaign has
    already is left out before the cap. Returns how many wait. `questions` collects the ends that
    fit two names ("Which Mara?", #2642); `keys` collects the (subject, how, object) of each one
    queued, so the summary can say how many are ready.

    `unsettled` (#2790): the open pronouns of a lore read, settled here with `who_ai` once the
    campaign's names are known: a settled one joins the connections, a doubt becomes a "Which
    one?" question, and one nobody can name becomes a relationship with an unnamed person. Every
    one is counted in `dropped` or kept; none is lost without a count.

    `known_spellings` (#2841): new public spellings the text gives names the campaign already has
    (name -> spellings); an end written with one finds that name. A spelling two names both claim
    is no end. `secret_spellings`: every disguise this read listed (new names' and known names'):
    a connection found through one is kept as secret like any other that touches a disguise.

    `world_links` (#2959): the connections (their two names' keys and the kind) the players know
    once kept, by the upload's choice; `world_all`: all of them (the DM said everything is known),
    which also covers the ones made from a settled pronoun, a "Which one?" question and an unnamed
    person. `world_level`: how they are known (`lore_knowledge.SURE`, or `GUESS` for the AI's).
    `revealable` (#4524 slice 1b): with `world_all`, filled with the connections the campaign keeps
    from the players that this text states itself, for the read to reveal."""
    store = getattr(bot, "backstory_links", None)
    # (an upload with places and no connections still has a chain of where the story is: #4173)
    if store is None or not (any(answers) or unsettled or unnamed or text):
        return 0
    lookup = CampaignLookup.build(await memory.lookup_data(campaign.guild_id, campaign.id))
    onto = await memory.ontology(campaign.guild_id, campaign.id)
    ends: dict[str, str] = {}
    whole_only: set[str] = set()  # (the names `_kept_thing` let in: matched whole only, #4923)
    for key, entries in lookup.by_key.items():
        for e in entries:
            # (a description such as "the woman" is no end of a connection: #3431; the lookup does
            # not carry who typed a name, so only a name with a capital counts here, and the
            # Cleaner, which only fixes spelling, still reads every spelling)
            if e.confirmed and not e.secret and not e.person:
                if descriptions.matches_alone(e.text, e.kind, ""):
                    ends.setdefault(key, lookup.entities[e.entity_id].name)
                elif _kept_thing(lookup, onto, e):
                    ends.setdefault(key, lookup.entities[e.entity_id].name)
                    whole_only.add(lookup.entities[e.entity_id].name)
    owners: dict[str, set[str]] = {}
    for main, spellings in (known_spellings or {}).items():
        for sp in spellings:
            owners.setdefault(name_key(sp), set()).add(name_key(main))
    for main, spellings in (known_spellings or {}).items():
        have_name = ends.get(name_key(main))
        for sp in spellings:
            if (
                have_name is not None
                and len(owners[name_key(sp)]) == 1
                and usable_alias(name_key(sp))
                and not descriptions.is_description(sp)
            ):
                ends.setdefault(name_key(sp), have_name)

    def entry(name: str) -> str | None:
        ids = {e.entity_id for e in lookup.by_key.get(name_key(name), ()) if not e.person}
        return next(iter(ids)) if len(ids) == 1 else None

    live = [
        r
        for r in await memory.relations(campaign.guild_id, campaign.id, include_secret=True)
        if r.to_session_at is None  # (an ended one can be offered again: the DM may change back)
    ]
    # (DMbot's assumed place is not known yet: a text that states it asks, #4173 slice 3)
    have = {(r.subject_id, r.predicate, r.object_id) for r in live if not r.assumed}
    # a route by its means too (#4173 slice 6d): a known road never hides a river; a plain route
    # is any route between the pair
    have |= {
        (r.subject_id, f"{r.predicate}:{r.detail}", r.object_id)
        for r in live
        if r.predicate == route_words.ROUTE_TO and r.detail and not r.assumed
    }
    assumed_have = {(r.subject_id, r.predicate, r.object_id) for r in live if r.assumed}
    symmetric = await symmetric_kinds(memory, campaign)
    # the feeling each held "knows" carries, by direction (#3175)
    knows_feeling = {
        (r.subject_id, r.object_id): r.detail
        for r in await memory.relations(campaign.guild_id, campaign.id, include_secret=True)
        if r.predicate == "knows" and r.to_session_at is None
    }

    by_triple = {(r.subject_id, r.predicate, r.object_id): r for r in live if not r.assumed}
    to_reveal: set[str] = set()

    def note_reveal(c: bg.Connection, triple: tuple[str, str, str]) -> None:
        """A World read that states a connection the campaign keeps from the players reveals it
        (#4524 slice 1b): only one it states itself (never DMbot's inference), never one it writes
        through a secret name (`c.secret`: that would tie the disguise to the person in public),
        and only when its kept words are the text's own or there are none: the reveal shows no
        more than the text says (a "knows" the text says with no word keeps a stored feeling)."""
        if revealable is None or not world_all or c.inferred or c.secret:
            return
        r = by_triple.get(triple)
        if r is None or not (r.secret or r.unrevealed) or r.id in to_reveal:
            return
        if r.detail and name_key(r.detail) != name_key(c.words):
            return
        to_reveal.add(r.id)
        revealable.append(r)

    def known(c: bg.Connection) -> bool:
        a, b = entry(c.a), entry(c.b)
        if a is None or b is None:
            return True  # an end that is no entry of the campaign (a name that was refused)
        if c.how == "knows" and (a, "knows", b) in have:
            # the same way round: known only when it says the same about the feeling (#3175)
            same = feeling_words.sign_of(knows_feeling.get((a, b), "")) == feeling_words.sign_of(
                c.words
            )
            if same:
                note_reveal(c, (a, "knows", b))
            return same
        how = (
            f"{c.how}:{route_words.canonical(c.words)}"
            if c.how == route_words.ROUTE_TO and route_words.canonical(c.words)
            else c.how
        )
        # (a companion link named the wrong way round is asked turned, #5164: the kept one, either
        # way round, is the same fact)
        both = c.how in symmetric or c.how == TRAVELS_WITH
        if (a, how, b) in have or (both and (b, how, a) in have):
            note_reveal(c, (a, how, b) if (a, how, b) in have else (b, how, a))
            return True
        # A friendship or enmity stored the old way (ally_of, enemy_of) is the same fact as
        # "knows" with the feeling that matches it (#3175): not offered a second time.
        old = feeling_words.old_kind_of(c.words) if c.how == "knows" else None
        return old is not None and ((a, old, b) in have or (b, old, a) in have)

    settled = who_resolve.Settled()
    if unsettled:
        if who_ai is not None:
            names = [*dict.fromkeys([*_pronoun_ends(ends, whole_only), *(f.name for f in found)])]
            # The AI is offered the best five by the "Who is this?" ranking (#2790 slice 2): one
            # ranker. Entries the players don't know yet are candidates too (nearly every entry a
            # lore read meets); only the read's own `names`, which hold no secret name, may be
            # offered, and what is kept goes through the same secrecy as before.
            pool = who_resolve.pool_for(
                who_step.candidates_from(lookup, include_hidden=True),
                [(f.name, f.kind) for f in found],
                lookup.confirmed_neighbours,
            )
            settled = await who_resolve.settle(
                unsettled, who_ai, names, until=until, progress=on_who, players=players, pool=pool
            )
        else:
            # (the check was switched off: left out and counted, as before it existed, except an
            # open pronoun that names a player character, which waits for the DM: #3238)
            names = [*dict.fromkeys([*_pronoun_ends(ends, whole_only), *(f.name for f in found)])]
            settled = who_resolve.pc_picks(unsettled, names, players)
        if dropped is not None:
            dropped["not_in_text"] += settled.unresolved
        answers = [*answers, settled.connections]
    # People the text describes but never names (#2959) go the way the who-is-it check's do: the
    # same store call, the same secrecy (below) and the same cap.
    settled.unnamed = [*settled.unnamed, *unnamed]
    picks: list[bg.Pick] = []
    # (the campaign's own secret names stay secret whatever the upload's choice: the choice only
    # frees the earlier names this read found)
    campaign_secrets = {
        key for key, entries in lookup.by_key.items() if any(e.secret for e in entries)
    }
    kept = bg.keep_connections(
        answers, found, ends, cap=bg.MAX_CONNECTIONS, skip=known, dropped=dropped,
        questions=questions, speaker=speaker, picks=picks,
        secret_keys={*secret_spellings, *campaign_secrets}, whole_only=whole_only,
    )  # fmt: skip
    # A pronoun-resolved question or unnamed person is secret as a connection would be: when its
    # named end is a secret spelling, of this reading or of the campaign (`keep_connections` does
    # the same for the lines it keeps), so a disguise is never tied to its real name in public.
    hidden = {name_key(x) for f in found for x in f.secret} | {
        key for key, entries in lookup.by_key.items() if any(e.secret for e in entries)
    }
    asked_before = {(name_key(p.fixed), p.how, p.word.casefold(), p.fixed_is_a) for p in picks}
    for p in settled.picks:
        again = (name_key(p.fixed), p.how, p.word.casefold(), p.fixed_is_a)
        if again in asked_before or len(picks) >= bg.MAX_PICKS:
            if dropped is not None:
                dropped["same_pair" if again in asked_before else "over_cap"] += 1
            continue
        asked_before.add(again)
        picks.append(replace(p, secret=name_key(p.fixed) in hidden))
        if dropped is not None:
            dropped["which_waiting"] += 1  # (`_queue_picks` takes back any lost)
    settled.unnamed = [replace(u, secret=name_key(u.fixed) in hidden) for u in settled.unnamed]
    await _queue_picks(
        store,
        campaign,
        picks,
        entry,
        truth,
        upload,
        dropped,
        known_by,
        world_links,
        world_level if world_all else 0,
        upload_kind,
    )
    onto = await memory.ontology(campaign.guild_id, campaign.id)

    def fitted(c: bg.Connection, a_id: str, b_id: str) -> str | None:
        """The kind this connection may have between these two entries (#3035): its own when the
        ends fit it, "is in" for a place in a place that the AI called a membership, else None.
        A campaign's own kind and the catch-all take any ends."""
        term = onto.predicates.get(c.how)
        if term is None or not term.core or c.how == FALLBACK_PREDICATE:
            return c.how
        a_type, b_type = lookup.entities[a_id].type, lookup.entities[b_id].type
        if onto.is_any(a_type, term.subject_types) and onto.is_any(b_type, term.object_types):
            return c.how
        if c.how == "member_of" and a_type == "place" and b_type == "place":
            return "located_in"
        owns = onto.predicates.get("owns")
        if (
            c.how == "carries"
            and owns is not None
            and onto.is_any(a_type, owns.subject_types)
            and onto.is_any(b_type, owns.object_types)
        ):
            return "owns"  # (only a character carries an item: a group's or a pet is owned, #3619)
        return None

    # (a kept connection may name an end by another spelling than the one the read listed: both
    # are compared by the entry they point to, either way round)
    world_ids = {
        (x, how, y)
        for ka, how, kb in world_links
        if (x := entry(ka)) is not None and (y := entry(kb)) is not None
    }
    rows: list[NewLink] = []
    for c in kept:
        if (a := entry(c.a)) is None or (b := entry(c.b)) is None:
            continue
        said = (a, b)  # (the read's own order: the world-link check below goes by it)
        if c.how == TRAVELS_WITH:
            # The store's one check, before the DM is asked (#5164): a pair named the wrong way
            # round is asked the right way round, and two player characters are never asked.
            turned = companion_order(
                companion_end(lookup.entities[a]),
                companion_end(lookup.entities[b]),
                BACKGROUND_SOURCE,
            )
            if turned is None:
                if dropped is not None:
                    dropped["bad_kind"] += 1
                continue
            if turned:
                a, b = b, a
            if any((r.subject_id, r.predicate, r.object_id) == (a, TRAVELS_WITH, b) for r in rows):
                continue  # (said both ways round in one read: one question, #5164)
        how = fitted(c, a, b)
        if how is None:  # the ends do not fit the kind: counted, never stored
            if dropped is not None:
                dropped["bad_kind"] += 1
            continue
        world = (
            world_level
            if world_all
            or (said[0], c.how, said[1]) in world_ids
            or (c.how in symmetric and (said[1], c.how, said[0]) in world_ids)
            else 0
        )
        if how == DISGUISED_AS:  # a disguise is a plot secret by nature, under every choice (#3091)
            world = 0
        rows.append(
            NewLink(
                a,
                how,
                b,
                c.quote,
                c.secret or how == DISGUISED_AS,
                c.words,
                truth and not c.inferred,  # (DMbot's inference is never pinned as 100% truth)
                upload,
                c.decided,
                # (in a player character's backstory section, that character knows it, #3963 b;
                # never a secret or a disguise, which in the DM's lore is a plot secret, #3091)
                (
                    owner_of(c.quote)
                    if owner_of is not None and not world and not c.secret and how != DISGUISED_AS
                    else ""
                )
                or known_by,
                world,
                inferred=c.inferred,  # (DMbot's inference waits for the DM's own press, #2959)
                inferred_sure=c.inferred_sure,  # (a region's listed town, #4636 part 3)
                # (who DMbot guesses knows it, written once it is kept: #2959 slice 3)
                npc_guesses=dict(
                    (npc_guesses or {}).get((name_key(c.a), c.how, name_key(c.b)), {})
                ),
                # who had the item before and how it moved (#4115): a name DMbot has, or none
                # (one fitted to `owns` for a group or a pet that took it is no theft any more: a
                # thief only has it, so that hand-over is dropped and the line kept plain)
                hand_over_from=(
                    prev := (
                        entry(c.from_holder)
                        if c.change and not (how != c.how and c.change in bg.TAKEN)
                        else None
                    )
                    or ""
                ),
                hand_over=c.change if prev else "",
                # a visit's time words, only when its quote holds them (#5398; a document is never
                # watched, so never "seen"); none on any other kind of tie
                when_said=c.when_said
                if how == "located_in" and bg.when_in_quote(c.when_said, c.quote[:QUOTE_MAX])
                else "",
            )
        )
    if settled.unnamed:  # (nothing here runs when the check is off: the rows are as they were)
        settled.unnamed = _companions_fit(settled.unnamed, entry, lookup.entities, dropped)
        room = max(0, bg.MAX_CONNECTIONS - len(rows))
        if len(settled.unnamed) > room and dropped is not None:
            dropped["over_cap"] += len(settled.unnamed) - room  # (counted; no entry is made)
        made_rows = await _unnamed_rows(
            memory,
            campaign,
            settled.unnamed[:room],
            entry,
            truth,
            upload,
            dropped,
            known_by,
            world_level if world_all else 0,
            made_unnamed,
        )
        held = {(r.subject_id, r.predicate, r.object_id) for r in rows}
        for r in made_rows:  # (two lines about one unnamed person are one row)
            row_key = (r.subject_id, r.predicate, r.object_id)
            if row_key in held:
                if dropped is not None:
                    dropped["same_pair"] += 1
                continue
            held.add(row_key)
            rows.append(r)
    if text and store is not None:  # (one document's own words: the chain never spans two files)
        rows.extend(
            await _assumed_rows(
                memory, store, campaign, found, entry, rows, have | assumed_have, text, upload
            )
        )
    if not rows:
        return 0
    # A connection already waiting from an earlier reading is not new: it is counted as such (and
    # not as ready or waiting again), so the summary's parts add up (#2642 review).
    waiting_now = {
        (w.subject_id, w.predicate, w.object_id)
        for w in await store.waiting(campaign.guild_id, campaign.id, symmetric=symmetric)
    }
    fresh = [r for r in rows if (r.subject_id, r.predicate, r.object_id) not in waiting_now]
    if dropped is not None:
        dropped["already_waiting"] += len([r for r in rows if not r.assumed]) - len(
            [r for r in fresh if not r.assumed]
        )
    if keys is not None:
        keys.update((r.subject_id, r.predicate, r.object_id) for r in fresh if not r.assumed)
    # (DMbot's assumed places are queued too, but never counted as connections to ask about:
    # nobody is asked about them, #4173 slice 3)
    # (each waits with its upload's kind, decided at the read, so a later keep never assumes, #5519)
    fresh = [replace(r, upload_kind=upload_kind) for r in fresh]
    asked = [r for r in fresh if not r.assumed]
    guessed = [r for r in fresh if r.assumed]
    added = int(await store.add(campaign.guild_id, campaign.id, asked)) if asked else 0
    if guessed:  # (after the stated ones, so a stated one always has its key first)
        await store.add(campaign.guild_id, campaign.id, guessed)
    return added


async def _assumed_rows(
    memory: MemoryStore,
    store: BackstoryLinks,
    campaign: Campaign,
    found: Sequence[bg.Found],
    entry: Callable[[str], str | None],
    rows: Sequence[NewLink],
    have: Collection[tuple[str, str, str]],
    text: str,
    upload: str,
) -> list[NewLink]:
    """Each place's parent DMbot assumes from where the story was in this upload (#4173 slice 3,
    `story_chain`), as waiting links with the mark: never a question, kept by themselves once both
    places are (`backstory_keep.keep_assumed`). A place with a parent already, said in this read,
    kept in the campaign (an assumed one included) or waiting, gets none. Only a place whose size
    is known and that is an area (not water or a route) takes part."""
    guild, cid = campaign.guild_id, campaign.id
    entries = {e.id: e for e in await memory.entities(guild, cid)}

    def is_place(entity_id: str) -> bool:
        e = entries.get(entity_id)
        return e is not None and e.type == "place"

    stated = {
        s for s, how, o in [*have, *((r.subject_id, r.predicate, r.object_id) for r in rows)]
        if how == "located_in" and is_place(s) and is_place(o)
    }  # fmt: skip
    stated |= {  # (one guess per place: one waiting from another upload counts too)
        w.subject_id
        for waiting in (False, True)
        for w in await store.waiting(guild, cid, assumed=waiting)
        if w.predicate == "located_in" and is_place(w.subject_id) and is_place(w.object_id)
    }
    chained: dict[str, story_chain.Place] = {}
    for f in found:
        entity_id = entry(f.name) if f.kind == "place" else None
        e = entries.get(entity_id) if entity_id else None
        if e is None or e.type != "place" or e.place_level is None:
            continue
        if e.form is not None:
            continue  # (water and routes are outside the size order, slice 6a)
        spellings = (f.name, *f.also)
        if entity_id in chained:  # (two listed spellings of one place: one place)
            spellings = (*chained[entity_id].spellings, *spellings)
        chained[e.id] = story_chain.Place(e.id, e.place_level, spellings)
    return [
        NewLink(place, "located_in", parent, "", upload=upload, assumed=True)
        for place, parent in story_chain.assumed_parents(text, list(chained.values()), stated)
    ]


def _companions_fit(
    links: Sequence[who_resolve.UnnamedLink],
    entry: Callable[[str], str | None],
    entities: Mapping[str, Entity],
    dropped: bg.Dropped | None,
) -> list[who_resolve.UnnamedLink]:
    """A companion link with a person the read could not name, put through the store's one check
    before any unnamed entry is made for it (#5164): the unnamed end is a new character or group,
    never a player character, so it may only be the companion. One the store would refuse (the
    named end is no player character, or the unnamed one is a group) is counted, never asked."""
    out: list[who_resolve.UnnamedLink] = []
    for u in links:
        named = entry(u.fixed)
        if u.how == TRAVELS_WITH and named is not None and named in entities:
            kind = "faction" if descriptions.is_described_group(u.what) else "character"
            unnamed = {"type": kind, "role": None, "party": False}
            named_end = companion_end(entities[named])
            first, second = (named_end, unnamed) if u.fixed_is_a else (unnamed, named_end)
            order = companion_order(first, second, BACKGROUND_SOURCE)
            if order is None:
                if dropped is not None:
                    dropped["bad_kind"] += 1
                continue
            if order:
                u = replace(u, fixed_is_a=not u.fixed_is_a)
        out.append(u)
    return out


async def _unnamed_rows(
    memory: MemoryStore,
    campaign: Campaign,
    links: Sequence[who_resolve.UnnamedLink],
    entry: Callable[[str], str | None],
    truth: bool,
    upload: str,
    dropped: bg.Dropped | None,
    known_by: str = "",
    world: int = 0,
    made: list[str] | None = None,
) -> list[NewLink]:
    """The relationships kept with a person the read could not name (#2790): each makes (or finds)
    the unnamed entry, hung off the named end when the story gave a relationship word. A named end
    that is not an entry of the campaign after all is counted as not found. `made` collects the
    unnamed entries this read made (not one it found), for which upload they came from (#3675)."""
    rows: list[NewLink] = []
    read: dict[str, str] = {}  # this read's own record: two "a hooded figure" are one person
    for u in links:
        fixed = entry(u.fixed)
        if fixed is None:
            if dropped is not None:
                dropped["name_not_found"] += 1
            continue
        try:
            added = await memory.add_unnamed(
                campaign.guild_id,
                campaign.id,
                what=u.what,
                anchor_id=fixed if u.anchored else None,
                # (a role is what a person is to their anchor: a group gets none, #3736)
                role=None
                if descriptions.is_described_group(u.what)
                else u.role[: unnamed_mod.MAX_ROLE],
                # ("someone" is never joined to another "someone": two pronouns for nobody
                # are two people unless the story gives a real shared descriptor)
                read=None if u.what == who_resolve.SOMEONE else read,
                # a particular group the story never names is a group (#3736)
                kind="faction" if descriptions.is_described_group(u.what) else "character",
            )
        except MemoryRuleError:  # an anchor that went away meanwhile, or no word: counted
            if dropped is not None:
                dropped["name_not_found"] += 1
            continue
        other = added.entity.id
        if added.created and made is not None:
            made.append(other)
        a, b = (fixed, other) if u.fixed_is_a else (other, fixed)
        rows.append(
            NewLink(
                a,
                u.how,
                b,
                u.quote,
                u.secret,
                u.words,
                truth,
                upload,
                u.decided,
                known_by,
                world,
                # a visit's time words, only when its stored quote holds them (#5402)
                when_said=u.when_said
                if u.how == "located_in" and bg.when_in_quote(u.when_said, u.quote[:QUOTE_MAX])
                else "",
            )
        )
    return rows


async def _queue_picks(
    store: Any,
    campaign: Campaign,
    picks: list[bg.Pick],
    entry: Callable[[str], str | None],
    truth: bool,
    upload: str,
    dropped: bg.Dropped | None,
    known_by: str = "",
    world_links: Collection[tuple[str, str, str]] = (),
    world_all: int = 0,
    upload_kind: str = UPLOAD_UNKNOWN,
) -> int:
    """Queue the "Which Mara?" questions (#2650). `world_all`: how every one is known when the
    upload says all of it is (0: by `world_links`, one by one). One whose names are not entries
    of the campaign after all is counted as not found, so the summary's parts still add up."""
    rows: list[NewWhich] = []
    for p in picks:
        fixed = entry(p.fixed)
        ids = tuple(dict.fromkeys(i for n in p.candidates if (i := entry(n)) is not None))
        if fixed is None or len(ids) < (1 if is_pronoun(p.word) else 2):
            if dropped is not None:
                dropped["which_waiting"] -= 1
                dropped["name_not_found"] += 1
            continue
        rows.append(
            NewWhich(
                fixed,
                p.fixed_is_a,
                p.how,
                p.word,
                ids,
                p.quote,
                p.secret,
                p.words,
                truth,
                upload,
                p.decided,
                known_by,
                world_all
                or (
                    lore_knowledge.GUESS
                    if (
                        _link_key(p.fixed, p.how, p.word)
                        if p.fixed_is_a
                        else _link_key(p.word, p.how, p.fixed)
                    )
                    in world_links
                    else 0
                ),
                # a visit's time words, only when its stored quote holds them (#5402, as a plain
                # lore visit's, #5398)
                when_said=p.when_said
                if p.how == "located_in" and bg.when_in_quote(p.when_said, p.quote[:QUOTE_MAX])
                else "",
            )
        )
    rows = [replace(r, upload_kind=upload_kind) for r in rows]  # (as `queue_links`, #5519)
    added = int(await store.add_which(campaign.guild_id, campaign.id, rows)) if rows else 0
    if dropped is not None and added < len(rows):  # already waiting, or past the most
        dropped["which_waiting"] -= len(rows) - added
        dropped["over_cap"] += len(rows) - added  # (or already waiting: either way not new)
    return added


async def count_ready(bot: Any, campaign: Campaign, keys: set[tuple[str, str, str]]) -> int | None:
    """Of the connections this reading queued (`keys`), how many are ready to check now: both
    names are confirmed. None when the queue can't be read (the summary then says less). Those
    are marked told here (#2651): the summary of this very upload says they are ready, so the DM
    screen does not say it again a few seconds later."""
    store = getattr(bot, "backstory_links", None)
    if store is None or not keys:
        return None
    try:
        waiting = await store.waiting(campaign.guild_id, campaign.id)
        ready = [w for w in waiting if w.ready and (w.subject_id, w.predicate, w.object_id) in keys]
        await store.mark_told(campaign.guild_id, campaign.id, [w.id for w in ready if w.id])
    except Exception:
        log.exception("Couldn't count the ready connections")
        return None
    return len(ready)


async def count_changes(
    bot: Any, memory: MemoryStore, campaign: Campaign, keys: set[tuple[str, str, str]]
) -> int:
    """Of the connections this reading queued (`keys`), how many are changes: they would end a
    connection the campaign has (#3021). 0 when the queue can't be read."""
    store = getattr(bot, "backstory_links", None)
    if store is None or not keys:
        return 0
    try:
        waiting = await store.waiting(campaign.guild_id, campaign.id)
        mine = [w for w in waiting if (w.subject_id, w.predicate, w.object_id) in keys]
        found = await keep.changes_among(memory, campaign.guild_id, campaign.id, mine)
        # (a hand-over's ties are someone else's: its card is a Keep, not a Change, #4115)
        return sum(
            1
            for (a, _, b), old in found.items()
            if any({r.subject_id, r.object_id} == {a, b} for r in old)
        )
    except Exception:
        log.exception("Couldn't count the changed connections")
        return 0


async def symmetric_kinds(memory: MemoryStore, campaign: Campaign) -> set[str]:
    onto = await memory.ontology(campaign.guild_id, campaign.id)
    return {p.key for p in onto.predicates.values() if p.symmetric}


async def ask_connections(
    interaction: discord.Interaction, campaign_id: str, *, walk: Walk | None = None
) -> None:
    """The 📜 button (on the names summary, the 📇 Names card and the DM-screen notice): the "Which
    one?" questions, then the connections that are ready, or why none is. Inside "Check
    everything" (#4192) the walk is handed on to the connection cards."""
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True)
    asked = await offer_which(interaction, campaign_id)
    if not await offer_ready(interaction, campaign_id, walk=walk) and not asked:
        if walk is not None:  # (nothing is ready: the walk is at its end)
            await next_part(interaction, walk)
            return
        await _tell(
            interaction,
            "None to check yet. Each connection waits until both its names are answered. "
            "Answer more names (✅ Add all, or 📝 Check new names), then press 📜 Check the "
            "connections again.",
        )


async def offer_which(interaction: discord.Interaction, campaign_id: str) -> bool:
    """The "Which Mara?" questions, one at a time in a private message (#2650). Returns whether
    there was anything to ask."""
    try:
        view = WhichOffer(campaign_id)
        if not await view.load(interaction):
            return False
        with contextlib.suppress(discord.HTTPException):
            await interaction.followup.send(
                view.text(), view=view, ephemeral=True, allowed_mentions=NO_PINGS
            )
        return True
    except Exception:
        log.exception("Couldn't offer the which-one questions from a background")
        return False


class WhichOffer(_Menu):
    """A backstory connection with one end that fits two or more names ("Brannoc's sister Mara":
    Mara Ashgrove or Mara Voss) waits for the DM to say which, never guessed (#2650). One card at
    a time with a button for each name, ❌ Neither, and ⏭️ Not now (the rest wait). A pick makes
    the connection an ordinary waiting one: ready to check when both its names are answered."""

    def __init__(self, campaign_id: str) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.current: WhichWaiting | None = None
        self.picked = 0
        self.dropped = 0
        self.left = 0
        self.total = 0
        self.busy = asyncio.Lock()
        self.words: dict[str, str] = {}

    async def _waiting(
        self, interaction: discord.Interaction, campaign: Campaign
    ) -> list[WhichWaiting]:
        memory = _memory(interaction)
        store = getattr(_bot(interaction), "backstory_links", None)
        if memory is None or store is None:
            return []
        onto = await memory.ontology(campaign.guild_id, campaign.id)
        self.words = {k: p.label for k, p in onto.predicates.items() if not p.core}
        return list(await store.which_waiting(campaign.guild_id, campaign.id))

    def _set(self, waiting: list[WhichWaiting]) -> None:
        self.left = len(waiting)
        self.total = max(self.total, self.picked + self.dropped + self.left)
        self.current = waiting[0] if waiting else None
        self.clear_items()
        if self.current is None:
            return
        grey = discord.ButtonStyle.secondary
        for index, (_, name) in enumerate(self.current.candidates[:3]):
            self.add_item(
                _Button(
                    partial(self._pick, index),
                    label=logic.shorten(name, 25),
                    style=discord.ButtonStyle.primary,
                )
            )
        # (A pronoun's question never loses the connection: "none of these" keeps it with a person
        # who is not named yet, #2790.)
        label = "🙋 Someone else" if self._is_pronoun(self.current) else "❌ Neither"
        self.add_item(_Button(self._neither, label=label, style=grey, row=1))
        self.add_item(_Button(self._not_now, label="⏭️ Not now", style=grey, row=1))

    @staticmethod
    def _is_pronoun(w: WhichWaiting) -> bool:
        return is_pronoun(bare(w.word))

    async def load(self, interaction: discord.Interaction) -> bool:
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None or interaction.user.id not in campaign.dm_user_ids:
            return False
        self._set(await self._waiting(interaction, campaign))
        return self.current is not None

    def text(self) -> str:
        c = self.current
        if c is None:
            if not self.picked:
                return "🔎 Done. Nothing to check."
            return (
                f"🔎 Done. You picked {self.picked}, left out {self.dropped}. Picks are ready to "
                "check once their names are confirmed (press 📜 Check the connections)."
            )
        how = link_words(c.predicate, c.detail, kin.directional(c.detail), feeling=True)
        if how == c.predicate.replace("_", " "):
            how = self.words.get(c.predicate, how)
        asked = _md(bare(c.word))  # (the end as written stays in the quote line)
        pair = (
            f"**{_md(c.other)}** {how} **{asked}**"
            if c.other_is_subject
            else f"**{asked}** {how} **{_md(c.other)}**"
        )
        names = ", ".join(_md(name) for _, name in c.candidates[:3])
        place = f" ({self.picked + self.dropped + 1} of {self.total})" if self.total > 1 else ""
        return (
            f"🔎 **Which {asked} is this?**{place}\n"
            f"{pair}\n"
            f"From your text: \u201c{_md(in_the_middle(c.quote, QUOTE_SHOWN))}\u201d\n"
            + who_resolve.checked_line(c.decided)
            + (
                f"It could be {names}. Tap the right one. "
                if names
                else "No name it could be is left. "
            )
            + (
                "Someone else keeps the connection with a person who isn't named yet."
                if self._is_pronoun(c)
                else "Neither leaves this connection out."
            )
        )

    async def _show(self, interaction: discord.Interaction, waiting: list[WhichWaiting]) -> None:
        self._set(waiting)
        if self.current is None:
            self.stop()
        with contextlib.suppress(discord.HTTPException):
            await interaction.edit_original_response(
                content=self.text(),
                view=self if self.current else None,
                allowed_mentions=NO_PINGS,
            )

    async def _answer(self, interaction: discord.Interaction, index: int | None) -> None:
        """Pick candidate `index`, or None for Neither. The card is read again first: a question
        that went away or changed meanwhile moves on to the next one."""
        await interaction.response.defer()
        async with self.busy:
            campaign = await _campaign_for(interaction, self.campaign_id)
            if campaign is None:
                return
            if interaction.user.id not in campaign.dm_user_ids:  # on every press
                await _tell(interaction, ONLY_DMS)
                return
            store = getattr(_bot(interaction), "backstory_links", None)
            shown = self.current
            if store is None or shown is None:
                return
            now = await self._waiting(interaction, campaign)
            same = next((w for w in now if w.id == shown.id), None)
            if same is None or (
                index is not None
                and (index >= len(same.candidates) or same.candidates != shown.candidates)
            ):
                await self._show(interaction, now)  # it changed: carry on with what is there
                return
            memory = _memory(interaction)
            if index is None:
                if memory is None:
                    return
                result = await none_of_these(memory, store, campaign.guild_id, campaign.id, same)
                chosen = None
                if result == COULD_NOT_KEEP:  # the question stays, nothing is lost
                    await _tell(interaction, "DMbot couldn't keep that one. It stays waiting.")
                    return
                kept_unnamed = is_pronoun(bare(same.word)) and result == DONE
            else:
                chosen = same.candidates[index][0]
                kept_unnamed = False
                result = await store.pick_which(campaign.guild_id, campaign.id, same.id, chosen)
            if result == FULL:
                await _tell(
                    interaction,
                    "Too many connections are waiting. Keep or skip some with 📜 Check the "
                    "connections first, then answer this one.",
                )
                return
            if result == DONE:
                if chosen is None and not kept_unnamed:
                    self.dropped += 1
                else:
                    self.picked += 1
            changed(interaction, campaign)
            await self._show(interaction, await self._waiting(interaction, campaign))
        if self.current is None and self.picked:  # their connections may be ready now
            await offer_ready(interaction, self.campaign_id)

    async def _pick(self, index: int, interaction: discord.Interaction) -> None:
        await self._answer(interaction, index)

    async def _neither(self, interaction: discord.Interaction) -> None:
        await self._answer(interaction, None)

    async def _not_now(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        self.stop()
        with contextlib.suppress(discord.HTTPException):
            await interaction.edit_original_response(
                content=(
                    f"⏭️ Saved for later. {self.left} still waiting: press 📜 Check the "
                    "connections when you are ready."
                ),
                view=None,
                allowed_mentions=NO_PINGS,
            )


async def offer_ready(
    interaction: discord.Interaction, campaign_id: str, *, walk: Walk | None = None
) -> bool:
    """The connections whose two names are answered, one at a time in a private message. Called
    when the DM has answered names (Add all, the end of 📝 Check new names) and by the 📜 button.
    Returns whether there was anything to ask."""
    try:
        from dmbot.ui.hand_over_questions import offer_hand_over
        from dmbot.ui.name_questions import offer_names  # (it imports this module)
        from dmbot.ui.same_person_questions import offer_same_person
        from dmbot.ui.worked_out_questions import offer_worked_out

        asked_names = await offer_names(interaction, campaign_id)  # suggested other names first
        asked_names = await offer_worked_out(interaction, campaign_id) or asked_names
        asked_names = await offer_same_person(interaction, campaign_id) or asked_names
        asked_names = await offer_hand_over(interaction, campaign_id) or asked_names
        view = ConnectionOffer(campaign_id, walk=walk)
        if not await view.load(interaction):
            return asked_names
        with contextlib.suppress(discord.HTTPException):
            await interaction.followup.send(
                view.text(), view=view, ephemeral=True, allowed_mentions=NO_PINGS
            )
        return True
    except Exception:
        log.exception("Couldn't offer the connections from a background")
        return False


# A lore connection that says an item changed hands (#4115, through the ux-critic): the one it came
# from in brackets after the claim, then what ✅ Keep does to them. "{a}" is who had it before.
HAND_OVER_SAID = {
    "sold": " ({a} sold it)",
    "gave": " ({a} gave it)",
    "traded": " ({a} traded it)",
    "stolen": " (taken from {a})",
    "lost": " ({a} lost it)",
}
HAND_OVER_KEEP = {
    "sale": "Keeping it also means **{a}** no longer has it.\n",
    # (a theft or a loss never changes who owns it, whoever that is)
    "taken": "Keeping it also means **{a}** no longer has it with them. Who owns it doesn't "
    "change.\n",
    # (kept unseen, it never changes what the players see of the one before)
    "waits": "Players don't know this yet, so to them **{a}** still has it. Once they do, you can "
    "change that on the item's name card.\n",
}
# (a hidden keep leaves what the players see of the one before as it is, #4115)
HAND_OVER_SECRET = "**{a}** stays as they know them."
SHOW_PLAYERS = "👁️ Let players see it"
HIDE_PLAYERS = "🤫 Hide from players"
SOME_KNOW = "👥 Some know"
SOME_KNOW_REFUSED = (
    "That one can't be limited to some characters: it uses a secret name, or it changes what "
    "someone else holds. Keep it as secret, or keep it for everyone."
)
SECRET_NAME_LINE = "🤫 Hidden from players: it uses a secret name."


@dataclass(frozen=True, slots=True)
class PlayersView:
    """What a connection card says about the players, and what pressing the main button does
    about it (#4429): one place, so the line, the toggle's label and the saved flags agree."""

    line: str
    label: str  # the toggle button's words ("" = no toggle: a secret name stays hidden)
    secret: bool  # saved as the DM's own hidden connection
    unrevealed: bool | None  # saved as waiting to be said at the table (None = the upload's say)
    reveal: bool  # players are to see it even if the old one was hidden
    hidden_after: bool


def players_view(
    *,
    change: bool,
    now_hidden: bool,
    now_secret: bool,
    waits: bool,
    name_secret: bool,
    choice: bool | None,
) -> PlayersView:
    """The Players line of a connection card. `change` = it replaces one the campaign has;
    `now_hidden`/`now_secret` describe that old one; `waits` = a new one would wait to be said at
    the table; `choice` = the DM's toggle (True hides, False shows, None = the default). Pure."""
    if name_secret:  # the text used a secret name: never a public connection naming it
        return PlayersView(SECRET_NAME_LINE, "", True, None, False, True)
    if change:
        after = now_hidden if choice is None else choice
        if not now_hidden and not after:
            line = "👁️ Players see it now and after."
            return PlayersView(line, HIDE_PLAYERS, False, False, False, False)
        if now_hidden and after:
            line = "🤫 Hidden from players now and after."
            return PlayersView(line, SHOW_PLAYERS, now_secret, not now_secret, False, True)
        if after:
            line = "🤫 Players see it now. After: hidden."
            return PlayersView(line, SHOW_PLAYERS, True, None, False, True)
        line = "👁️ Hidden now. After: players see it."
        return PlayersView(line, HIDE_PLAYERS, False, False, True, False)
    if choice is True:
        return PlayersView("🤫 Hidden from players.", SHOW_PLAYERS, True, None, False, True)
    if choice is None and waits:
        line = "👁️ Players will see it once it comes up at the table."
        return PlayersView(line, HIDE_PLAYERS, False, None, False, True)
    return PlayersView(
        "👁️ Players will see it.", HIDE_PLAYERS, False, False if choice is False else None,
        choice is False, False,
    )  # fmt: skip


def bold_what_changed(now: str, proposed: str) -> str:
    """`proposed` with only the words that differ from `now` in bold, so the DM sees at a glance
    what the update changes (#4429). A whole new connection word is bold whole. Pure."""
    a, b = now.split(), proposed.split()
    out: list[str] = []
    for op, _i1, _i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        words = b[j1:j2]
        if not words:
            continue
        out.append(f"**{' '.join(words)}**" if op != "equal" else " ".join(words))
    return " ".join(out)


def hand_over_lines(c: Waiting, waits: bool = False, ends: bool = True) -> tuple[str, str]:
    """The bracket after a hand-over's claim and the line saying what keeping it ends ("" when
    the one before holds nothing of it now: keeping it ends nothing). Pure."""
    a = _md(c.hand_over_name[:40])
    said = HAND_OVER_SAID.get(c.hand_over, "").format(a=a)
    if not ends:
        return said, ""
    kind = "waits" if waits else "taken" if c.hand_over in ("stolen", "lost") else "sale"
    return said, HAND_OVER_KEEP[kind].format(a=a)


class ConnectionOffer(_Menu):
    """Keep each connection the DM's text states, one by one: ✅ Keep, 🤫 Keep as secret, ❌ No,
    or leave out the rest. They wait in the campaign's `backstory_links` until then, so a restart
    or a closed message loses nothing; only ones whose two names are answered are asked. Every
    card and every press reads them again: a connection to a refused name goes quietly, one to a
    merged name follows the merge, one the campaign has already is not asked. A kept connection is
    the DM's word (never proposed). One that the text wrote with a secret spelling can only be kept
    as secret."""

    def __init__(self, campaign_id: str, *, walk: Walk | None = None) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.walk = walk  # inside "Check everything" (#4192): a part line and Stop for now
        self.kept = 0
        self.left_out = 0
        self.current: Waiting | None = None
        self.left = 0
        self.shown: list[Waiting] = []
        self.total = 0
        self.words: dict[str, str] = {}
        self.characters: dict[str, str] = {}  # player characters (id -> name), for the default
        # the waiting connections that change one the campaign has (key -> what they would end)
        self.changes: dict[tuple[str, str, str], list[Relation]] = {}
        self.shown_ids: set[str] = set()  # entries the players see, read for a hand-over (#4115)
        self.busy = asyncio.Lock()  # a second press waits for the first, so none is counted twice
        grey = discord.ButtonStyle.secondary
        self.choice: bool | None = None  # the DM's Players toggle on this card (True = hidden)
        self._card_key: tuple[str, str, str] | None = None
        self.keep = _Button(self._answer, label="✅ Add it", style=discord.ButtonStyle.success)
        self.add_item(self.keep)
        self.no_button = _Button(self._no, label="❌ Leave it out", style=grey)
        self.add_item(self.no_button)
        self.toggle = _Button(self._toggle, label=HIDE_PLAYERS, style=grey, row=1)
        self.add_item(self.toggle)
        # 👥 Some know (#4534): only the ticked player characters learn it; the rest of the table
        # hears it when it is said. The picker's Save hands its ticks straight to `_answer`.
        self.some = _Button(self._some, label=SOME_KNOW, style=grey, row=1)
        self.add_item(self.some)
        self.add_item(_Button(self._skip, label="⏭️ Skip the rest", style=grey, row=2))
        self.all_button = _Button(self._keep_all, label="✅ Keep all", style=grey, row=2)
        self.add_item(self.all_button)
        self.all_done: keep.KeptAll | None = None  # what Keep all kept, for Undo
        self.undo_button = _Button(self._undo_all, label="↩️ Undo", style=grey, row=2)
        add_stop(self, walk, row=2)

    async def _ready(self, interaction: discord.Interaction, campaign: Campaign) -> list[Waiting]:
        """The connections to ask now, oldest first (the queue read and cleaned again)."""
        memory = _memory(interaction)
        store = getattr(_bot(interaction), "backstory_links", None)
        if memory is None or store is None:
            return []
        onto = await memory.ontology(campaign.guild_id, campaign.id)
        self.words = {k: p.label for k, p in onto.predicates.items() if not p.core}
        self.characters = dict(await player_characters(memory, campaign))
        symmetric = {k for k, p in onto.predicates.items() if p.symmetric}
        waiting = await store.waiting(campaign.guild_id, campaign.id, symmetric=symmetric)
        ready = [w for w in waiting if w.ready]
        self.changes = await keep.changes_among(memory, campaign.guild_id, campaign.id, ready)
        # What the players see decides a hand-over's line and whether a world connection "waits to
        # be said" (#4827: it was read only for a hand-over, so every world connection said "waits"
        # while ✅ saved it as the players' own)
        if any(w.hand_over or w.world for w in ready):
            self.shown_ids = await keep.shown_entry_ids(memory, campaign.guild_id, campaign.id)
        return ready

    @staticmethod
    def _this_upload(ready: list[Waiting]) -> list[Waiting]:
        """What Keep all keeps (#2650): the ready connections from the same upload as the first
        card, an old one (queued before uploads had names, upload "") counting as an upload of
        its own, so a labelled backstory is never kept unseen and neither is an old one. One DMbot
        inferred is never among them (#2959 item 5), nor a hand-over (#4115: it ends what someone
        else holds): each waits for its own ✅ Keep."""
        if not ready:
            return []
        return [
            w for w in ready if w.upload == ready[0].upload and not w.inferred and not w.hand_over
        ]

    def _set(self, ready: list[Waiting]) -> None:
        # The card on screen stays first while it is still waiting: a re-read must not swap it
        # for another one under the DM's hand (the Players toggle belongs to this card, #4429).
        shown = self.current
        if shown is not None:
            at = (shown.subject_id, shown.predicate, shown.object_id)
            for i, w in enumerate(ready):
                if (w.subject_id, w.predicate, w.object_id) == at:
                    ready = [w, *ready[:i], *ready[i + 1 :]]
                    break
        mine = self._this_upload(ready)
        self.all_button.label = f"✅ Keep all {len(mine)}" if len(mine) > 1 else "✅ Keep all"
        self.all_button.disabled = len(mine) < 2
        self.shown = list(ready)
        self.left = len(ready)
        self.total = max(self.total, self.kept + self.left_out + self.left)
        self.current = ready[0] if ready else None
        c = self.current
        key = (c.subject_id, c.predicate, c.object_id) if c else None
        if key != self._card_key:  # a new card starts from its own default, never the last one's
            self._card_key = key
            self.choice = None
        changes = bool(c and self._pair_old(c))
        self.keep.label = "✅ Update it" if changes else "✅ Add it"
        self.no_button.label = "❌ Leave it as it is" if changes else "❌ Leave it out"
        if c is not None:
            view = self._players(c)
            self.toggle.label = view.label or HIDE_PLAYERS
            self.toggle.disabled = not view.label
            # (a secret spelling can only be kept as secret; a hand-over ends what another holds)
            self.some.disabled = not self.characters or view.secret or c.secret or bool(c.hand_over)

    async def load(self, interaction: discord.Interaction) -> bool:
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None or interaction.user.id not in campaign.dm_user_ids:
            return False
        self._set(await self._ready(interaction, campaign))
        return self.current is not None

    def _old(self, c: Waiting) -> list[Relation]:
        return self.changes.get((c.subject_id, c.predicate, c.object_id), [])

    def _players(self, c: Waiting) -> PlayersView:
        """What the card says about the players for `c`, and what ✅ saves (#4429)."""
        old = self._pair_old(c)
        return players_view(
            change=bool(old),
            now_hidden=bool(old) and all(r.secret or r.unrevealed for r in old),
            now_secret=any(r.secret for r in old),
            waits=keep.kept_unrevealed(c, False, self.shown_ids),
            name_secret=c.secret,
            choice=self.choice,
        )

    def _hand_over_waits(self, c: Waiting) -> bool:
        """Whether keeping this hand-over leaves the one before's part as it is for now: what is
        kept is hidden from the players and their part is one they see, which a hidden tie never
        ends (#4115, `keep.end_replaced`)."""
        return self._players(c).hidden_after and self._hand_over_seen(c)

    def _hand_over_seen(self, c: Waiting) -> bool:
        """Whether a tie the hand-over would end is one the players can see."""
        return any(not (r.secret or r.unrevealed) for r in keep.hand_over_ties(c, self._old(c)))

    def _pair_old(self, c: Waiting) -> list[Relation]:
        """What this card changes between its own two names ("Now: … / Your text: …"); a
        hand-over's ties are the other holder's, told on their own line (#4115)."""
        return [
            r for r in self._old(c) if {r.subject_id, r.object_id} == {c.subject_id, c.object_id}
        ]

    def _reads(self, r: Relation) -> str:
        """How a held connection reads here ("ally of", "knows (hostile)")."""
        plain = self.words.get(r.predicate, r.predicate.replace("_", " "))
        if r.predicate != "knows":
            return plain
        return link_words(r.predicate, r.detail, r.directional, feeling=True, knows_how=r.knows_how)

    def text(self, note: str = "") -> str:
        """The card, with the walk's part line above it when this is inside "Check everything",
        and `note` (who the last 👥 Some know saved it for, #4682) above both."""
        if self.walk is None or self.current is None:
            return note + self._card()
        done = self.kept + self.left_out + 1
        return note + progress(self.walk, done, max(self.total, done)) + self._card()

    def _card(self) -> str:
        c = self.current
        if c is None:
            left = f" Left out {self.left_out}." if self.left_out else ""
            return f"📜 Done. Kept {self.kept} connection{'' if self.kept == 1 else 's'}.{left}"
        how = link_words(
            c.predicate, c.detail, kin.directional(c.detail), feeling=True,
            # (as it will read once kept, so "Now" and "Proposed" compare like with like, #3881)
            knows_how=keep.kept_how(c, self._old(c)) if c.predicate == "knows" else None,
        )  # fmt: skip
        if how == c.predicate.replace("_", " "):
            how = self.words.get(c.predicate, how)
        # (what a companion link means, said on the card itself, #5164)
        means = f": {TRAVELS_WITH_MEANS}." if c.predicate == TRAVELS_WITH else ""
        view = self._players(c)
        who = self.characters.get(c.known_by)
        mine = ""
        if who is not None:
            name = _md(who[:40])
            # (DMbot's guess shown before the answer: the icon says how many, #4682; it writes
            # nothing, 👥 Some know opens the picker with it ticked)
            mine = (
                f"{knower_icon(1)} DMbot thinks only {name} knows this.\n"
                if not (view.secret or c.secret)
                else f"👥 **{name}**'s character won't know it: it is hidden.\n"
            )
        waits = self._hand_over_waits(c)
        ends = bool(keep.hand_over_ties(c, self._old(c))) if c.hand_over else False
        handed = hand_over_lines(c, waits, ends) if c.hand_over else ("", "")
        extra = handed[1]
        if c.hand_over and view.hidden_after and self._hand_over_seen(c):
            extra += HAND_OVER_SECRET.format(a=_md(c.hand_over_name[:40])) + "\n"
        source = (
            f"\U0001f914 DMbot's guess. Your text doesn't say this directly: "
            f"{_md(c.inferred.rstrip('.'))}.\n"
            if c.inferred
            else f"From your text: \u201c{_md(in_the_middle(c.quote, QUOTE_SHOWN))}\u201d\n"
        )
        checked = who_resolve.checked_line(c.decided)
        n = self.kept + self.left_out + 1
        # The Keep all line goes last, as small text, so the proposal reads first (#4529).
        scope = self._scope(c).rstrip("\n")
        scope_line = f"\n{scope}" if scope else ""
        visit = ""
        if c.predicate == "located_in" and place_words.is_visit(c.detail):
            # a visit asks whether it happened, with when: never where someone is now (#4530,
            # #4569); an upload's "when" is the file it came from
            when = f"in {_md(c.upload)}" if c.upload else ""
            visit = place_words.visit_question(_md(c.subject), _md(c.object), "", when)
            if c.when_said:  # the text's own words for when (#5398, 2.6's "words only")
                said = f" Said {when}." if when else ""
                visit = (
                    f"🗺️ **{_md(c.subject)}** was in **{_md(c.object)}** "
                    f"**{_md(c.when_said)}**?{said}"
                )
        proposal = visit or f"**{_md(c.subject)}** {how} **{_md(c.object)}**"
        if self._pair_old(c):
            old = ", ".join(self._reads(r) for r in self._pair_old(c))
            now = f"{_md(c.subject)} {_md(old)} {_md(c.object)}"
            # (a visit adds a tie and replaces none: it is asked as the visit, not marked up)
            proposed = visit or bold_what_changed(now, f"{_md(c.subject)} {how} {_md(c.object)}")
            return (
                f"📜 **Connection {n} of {self.total}**\n"
                + f"🙋❓ **PROPOSED:** {proposed}{handed[0]}{means}\n"
                + f"Now: {now}\n"
                + mine
                + source
                + checked
                + extra
                + f"{view.line}"
                + scope_line
            )
        return (
            f"📜 **Connection {n} of {self.total}**\n"
            + f"🙋❓ **PROPOSED:** {proposal}{handed[0]}{means}\n"
            + mine
            + source
            + checked
            + extra
            + f"{view.line}"
            + scope_line
        )

    def _scope(self, c: Waiting) -> str:
        """Which connections ✅ Keep all keeps, when the card is from a named upload (#2650)."""
        mine = (
            [w for w in self.shown if w.upload == c.upload and not w.inferred and not w.hand_over]
            if c.upload
            else []
        )
        if len(mine) < 2:
            return ""
        # "Connection 1 of 9" counts everything waiting; Keep all is only this upload's, so say what
        # becomes of the rest and why (the owner's test, 2026-11-10: "1 of 9" beside "Keep all 3"):
        # another file's are never kept unseen, and one DMbot guessed waits for its own Keep.
        guessed = sum(1 for w in self.shown if w.inferred)
        moved = sum(1 for w in self.shown if w.hand_over and not w.inferred)
        elsewhere = sum(
            1 for w in self.shown if not w.inferred and not w.hand_over and w.upload != c.upload
        )
        left = []
        if elsewhere:
            left.append(f"{elsewhere} from {'another file' if elsewhere == 1 else 'other files'}")
        if guessed:
            left.append(f"{guessed} DMbot guessed")
        if moved:  # (#4115: keeping one changes who has an item, so each is seen first)
            left.append(f"{moved} where an item changes hands")
        if not left:
            return f"-# ✅ Keep all keeps these {len(mine)} from {_md(c.upload)}.\n"
        decide = ", ".join(left)
        # (the counter above counts every one waiting; this says which the button covers and
        # which the DM checks, so the two numbers are never read as one, #4320)
        rest = len(self.shown) - len(mine)
        others = (
            "The other one you check on its own"
            if rest == 1
            else (f"The other {rest} you check one at a time")
        )
        return (
            f"-# ✅ Keep all {len(mine)} keeps the {len(mine)} from {_md(c.upload)}. "
            f"{others}: {decide}.\n"
        )

    async def _show(
        self, interaction: discord.Interaction, ready: list[Waiting], note: str = ""
    ) -> None:
        self._set(ready)
        if self.current is None:
            self.stop()
        text = self.text(note)  # (the note is said once, with the card that follows the save)
        with contextlib.suppress(discord.HTTPException):
            await interaction.edit_original_response(
                content=text,
                view=self if self.current else None,
                allowed_mentions=NO_PINGS,
            )
        if self.current is None and self.walk is not None:  # the last card: the walk goes on
            await next_part(interaction, self.walk)

    async def _dm(self, interaction: discord.Interaction) -> Campaign | None:
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return None
        if interaction.user.id not in campaign.dm_user_ids:  # on every press
            await _tell(interaction, ONLY_DMS)
            return None
        return campaign

    async def _same(self, interaction: discord.Interaction, campaign: Campaign) -> Waiting | None:
        """The card the DM saw, read again; None (and the next card shown) if it changed."""
        ready = await self._ready(interaction, campaign)
        shown = self.current
        now = next(
            (
                w
                for w in ready
                if shown is not None
                and (w.subject_id, w.predicate, w.object_id)
                == (shown.subject_id, shown.predicate, shown.object_id)
            ),
            None,
        )
        if now is None:  # refused, merged, or kept elsewhere meanwhile: carry on with the next
            await self._show(interaction, ready)
            return None
        self._set(ready)
        return now

    async def _toggle(self, interaction: discord.Interaction) -> None:
        """Flip the Players line of this card only; nothing is saved until ✅ (#4429)."""
        await interaction.response.defer()
        async with self.busy:
            campaign = await self._dm(interaction)
            if campaign is None or self.current is None:
                return
            c = await self._same(interaction, campaign)
            if c is None:
                return
            # (the button says what it does: Hide sets True, Let players see it sets False)
            self.choice = self._players(c).label == HIDE_PLAYERS
            self._set(await self._ready(interaction, campaign))
            with contextlib.suppress(discord.HTTPException):
                await interaction.edit_original_response(
                    content=self.text(), view=self, allowed_mentions=NO_PINGS
                )

    async def _some(self, interaction: discord.Interaction) -> None:
        """👥 Some know: swap the card for the picker of the party's characters (nothing is
        written until the picker's Save)."""
        await interaction.response.defer()
        async with self.busy:
            campaign = await self._dm(interaction)
            if campaign is None or self.current is None:
                return
            c = await self._same(interaction, campaign)
            if c is None:
                return
            if self._players(c).secret or c.secret or c.hand_over or not self.characters:
                await _tell(interaction, SOME_KNOW_REFUSED)
                return
            picker = SomeKnowPicker(self, c)
            with contextlib.suppress(discord.HTTPException):
                await interaction.edit_original_response(
                    content=picker.text(), view=picker, allowed_mentions=NO_PINGS
                )

    async def _answer(
        self, interaction: discord.Interaction, knowers: list[str] | None = None
    ) -> None:
        """✅ Add it / Update it; with `knowers` (the picker's Save) held back with exactly
        those characters knowing it. A press that finds the card changed writes nothing."""
        await interaction.response.defer()
        async with self.busy:
            campaign = await self._dm(interaction)
            memory = _memory(interaction)
            store = getattr(_bot(interaction), "backstory_links", None)
            if campaign is None or memory is None or store is None or self.current is None:
                return
            c = await self._same(interaction, campaign)
            if c is None:
                return
            # A card that turned secret since it was drawn (an end became a name the players
            # don't know) is kept as secret whichever button was pressed: never a public
            # connection naming a hidden end.
            old = self._old(c)
            view = self._players(c)
            secret = view.secret
            if knowers is not None and (secret or c.secret or c.hand_over):
                await _tell(interaction, SOME_KNOW_REFUSED)
                return
            if knowers is not None:
                known_by: Sequence[str] = knowers
            elif c.known_by and not (secret or c.secret):
                known_by = [c.known_by]
            else:
                known_by = ()
            now = int(time.time())
            start = keep.change_start(old, now)
            ended: list[int | None] = []
            held: list[str] = []
            try:
                shown = await keep.shown_entry_ids(memory, campaign.guild_id, campaign.id)
                hidden = (
                    secret or c.secret or knowers is not None
                    or ((
                        view.unrevealed
                        if view.unrevealed is not None
                        else keep.kept_unrevealed(c, secret or c.secret, shown)
                    )
                    and not view.reveal)
                )  # fmt: skip
                # (the same upload's sale kept first took the item already, #4170)
                late_at, late_why, late_ask = keep.late_end(
                    c,
                    await memory.relations(campaign.guild_id, campaign.id, include_secret=True),
                    hidden=hidden,
                    start=start if old else None,
                )
                await keep.end_replaced(
                    memory, campaign.guild_id, campaign.id, old, start, ended, held=held, link=c,
                    hidden=hidden,
                    # (only the DM's own Players toggle on this card is their choice to hide, #4524:
                    # a secret name in the text or the card's default is DMbot's, and asks)
                    dm_chose_secret=self.choice is True or knowers is not None,
                )  # fmt: skip
                kept = await memory.add_relation(
                    campaign.guild_id, campaign.id, c.subject_id, c.predicate, c.object_id,
                    source=DM, confidence=1.0, status=CONFIRMED, secret=secret or c.secret,
                    detail=c.detail,
                    directional=kin.directional(c.detail),  # "a is the parent of b" keeps its order
                    # a backstory connection waits to be said at the table (#2404), unless the
                    # upload said the players know it and both its ends are shown (#2959)
                    unrevealed=(
                        True
                        if knowers is not None  # (held back: only the ticked ones know it)
                        else view.unrevealed
                        if view.unrevealed is not None
                        else keep.kept_unrevealed(c, secret or c.secret, shown)
                    ),
                    # ✅ Keep: the uploader's character knows it from the start; 🤫 Keep as secret
                    # is the DM's alone (#2935); 👥 Some know: exactly the ticked characters
                    known_by=known_by,
                    # (from the uploader's character's own backstory, never a 👥 pick, #4795)
                    backstory_of=c.known_by if knowers is None and c.known_by else None,
                    from_session_at=start if old else None,  # (starts as the old one ends)
                    to_session_at=late_at if late_why else None, end_reason=late_why,
                    hand_over=c.hand_over, hand_over_from=c.hand_over_from,
                    when_words=c.when_said,  # (a visit's time words from the text, #5398)
                    # a secret SPELLING in the text never hides what the players were shown (#3025);
                    # the DM's own 🤫 button is their word and does
                    keep_flags=not secret and not view.reveal and knowers is None,
                    # (the DM's own toggle, #4524; and their own 👥 pick)
                    dm_chose_secret=self.choice is True or knowers is not None,
                    # whether they've met, from the quote's own words (#3881)
                    knows_how=keep.kept_how(c, old),
                )  # fmt: skip
            except Exception as exc:
                # a change is whole or not at all, whatever went wrong
                await keep.undo_batches(memory, campaign.guild_id, campaign.id, ended)
                if not isinstance(exc, MemoryRuleError):
                    raise
                # The rule's reason goes in the log when it is one of the fixed sentences, never a
                # campaign's words: a refusal nobody can explain cannot be fixed (#4161).
                log.info(
                    "A connection from a background was refused: %s (%s)",
                    refusal_for_log(exc),
                    c.predicate,
                )
                # (the card says what to do, not the rule's own words: those are for the log; a
                # companion refusal says why, in words the DM can act on, #5164)
                why = companion_refusal(str(exc))
                await _tell(
                    interaction,
                    f"DMbot can't keep that one. {why} Press {self.no_button.label} to move on."
                    if why
                    else "DMbot couldn't keep that one. Press the ❌ button to move on, or try"
                    " again.",
                )
                return
            made = kept.value[0]
            await keep.ask_held(
                memory, campaign.guild_id, campaign.id, held, by=made.id, start=start,
                label=c.upload or "", batch=kept.batch,
            )  # fmt: skip
            if late_ask is not None and late_at is not None:
                await keep.ask_held(
                    memory, campaign.guild_id, campaign.id, [made.id], by=late_ask.id,
                    start=late_at, label=c.upload or "", batch=kept.batch,
                )  # fmt: skip
            # Where it came from, for the DM's "Why?" (#2946, and #2959 item 5's "DMbot inferred
            # this"): only a connection made just now, and never a reason to lose it.
            if c.upload and made.created_at >= now:
                try:
                    # (the kind its upload was read as: own writing only for a DM's, #5519)
                    await memory.record_link_source(
                        campaign.guild_id, campaign.id, made.id, c.upload, c.quote,
                        inferred=c.inferred, kind=c.upload_kind,
                    )  # fmt: skip
                except Exception as exc:
                    log.warning(
                        "A kept connection's source could not be stored (%s)", type(exc).__name__
                    )
            await keep.keep_guesses(memory, campaign.guild_id, campaign.id, c, made, now)
            # (only a connection made just now: an older twin's rows are the DM's, not a guess's)
            if c.world == lore_knowledge.GUESS and not made.unrevealed and made.created_at >= now:
                await keep.mark_guess(
                    memory, campaign.guild_id, campaign.id, "connection", [made.id], made_since=now
                )
            await keep.common_connection(memory, campaign.guild_id, campaign.id, c, made, now)
            if c.truth and not c.inferred:  # the DM called this upload 100% truth (#2447)
                try:
                    await memory.pin(
                        campaign.guild_id, campaign.id, kept.value[0].id, True, source=DM
                    )
                except MemoryRuleError:  # kept all the same: pinning is one tap on its card
                    log.info("A kept connection could not be pinned")
            changed(interaction, campaign)
            await store.remove(campaign.guild_id, campaign.id, c)
            saved = ""
            if knowers is not None and any(k in self.characters for k in knowers):
                # (who knows it, by §7's rule against the current party, #4537 slice 3a)
                party = list(self.characters.items())
                saved = party_icons.line(knowers, party, escape=_md) + "\n"
            self.kept += 1
            await self._show(interaction, await self._ready(interaction, campaign), saved)

    async def _no(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        async with self.busy:
            campaign = await self._dm(interaction)
            store = getattr(_bot(interaction), "backstory_links", None)
            if campaign is None or store is None or self.current is None:
                return
            c = await self._same(interaction, campaign)
            if c is None:
                return
            await store.remove(campaign.guild_id, campaign.id, c)
            self.left_out += 1
            await self._show(interaction, await self._ready(interaction, campaign))

    async def _keep_all(self, interaction: discord.Interaction) -> None:
        """Keep every connection that is ready, in one press (#2642): the text is the DM's own.
        Secret ones are kept as secret, never made public. Undo takes them all back."""
        await interaction.response.defer()
        async with self.busy:
            campaign = await self._dm(interaction)
            memory = _memory(interaction)
            store = getattr(_bot(interaction), "backstory_links", None)
            if campaign is None or memory is None or store is None:
                return
            ready = await self._ready(interaction, campaign)
            seen = {(w.subject_id, w.predicate, w.object_id) for w in self.shown}
            # only what this message has listed: one that turned ready meanwhile is still unseen
            todo = [w for w in ready if (w.subject_id, w.predicate, w.object_id) in seen]
            if self.current is None:
                return
            todo = [w for w in todo if w.upload == self.current.upload]  # (this backstory only)
            guessed = sum(1 for w in todo if w.inferred)  # (left waiting: Keep all never keeps one)
            self.all_done = await keep.keep_all(memory, store, campaign.guild_id, campaign.id, todo)
            changed(interaction, campaign)
            self.kept += len(self.all_done.kept)
            self.left_out += self.all_done.refused
            self.current = None
            self.clear_items()
            self.add_item(self.undo_button)
            refused = (
                f" {self.all_done.refused} could not be kept: check them one by one."
                if self.all_done.refused
                else ""
            )
            if guessed:
                refused += (
                    f" {guessed} of DMbot's guess{'' if guessed == 1 else 'es'} still "
                    f"{'needs' if guessed == 1 else 'need'} your yes: press 📜 Check the "
                    "connections."
                )
            waiting = self.all_done.worked_out  # (every one waiting now, not only the new ones)
            worked_out = (
                f" {waiting} worked-out family link{'' if waiting == 1 else 's'} now "
                f"{'waits' if waiting == 1 else 'wait'} for your yes: "
                "press 📜 Check the connections."
                if waiting
                else ""
            )
            with contextlib.suppress(discord.HTTPException):
                await interaction.edit_original_response(
                    content=(
                        f"📜 Kept {len(self.all_done.kept)} connection"
                        f"{'' if len(self.all_done.kept) == 1 else 's'}.{refused}{worked_out} "
                        "Press ↩️ Undo to take them all back."
                    ),
                    view=self,
                    allowed_mentions=NO_PINGS,
                )
            if self.walk is not None:  # (this card keeps its Undo; the walk goes on below it)
                await next_part(interaction, self.walk)

    async def _undo_all(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        async with self.busy:
            campaign = await self._dm(interaction)
            memory = _memory(interaction)
            store = getattr(_bot(interaction), "backstory_links", None)
            done = self.all_done
            if campaign is None or memory is None or store is None or done is None:
                return
            back = await keep.undo_all(memory, store, campaign.guild_id, campaign.id, done)
            changed(interaction, campaign)
            self.all_done = None
            self.kept -= back
            self.stop()
            with contextlib.suppress(discord.HTTPException):
                await interaction.edit_original_response(
                    content=(
                        f"↩️ Took back {back} connection{'' if back == 1 else 's'}. They wait "
                        "again: press 📜 Check the connections to go through them."
                    ),
                    view=None,
                    allowed_mentions=NO_PINGS,
                )

    async def _skip(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        async with self.busy:
            campaign = await self._dm(interaction)
            store = getattr(_bot(interaction), "backstory_links", None)
            if campaign is None or store is None:
                return
            ready = await self._ready(interaction, campaign)
            seen = {(w.subject_id, w.predicate, w.object_id) for w in self.shown}
            # only what this message has listed: one that turned ready meanwhile is still unseen
            gone = [w for w in ready if (w.subject_id, w.predicate, w.object_id) in seen]
            await store.remove_all(campaign.guild_id, campaign.id, gone)
            self.left_out += len(gone)
            await self._show(interaction, [])


class SomeKnowPicker(_Menu):
    """👥 Some know, on a backstory connection's card (#4534): the party's characters to tick (the
    uploader's character ticked already, DMbot's guess), Save and Back. Save keeps the connection
    held back from the players with exactly these characters knowing it: one change, one Undo, the
    DM's own choice. Back returns to the card; nothing is written until Save."""

    MAX_OPTIONS = 25  # what a menu holds; a party is a handful

    def __init__(self, card: ConnectionOffer, waiting: Waiting) -> None:
        super().__init__()
        self.card, self.waiting = card, waiting
        self.party = list(card.characters.items())[: self.MAX_OPTIONS]  # (id, name)
        ids = {i for i, _ in self.party}
        self.chosen: list[str] = [waiting.known_by] if waiting.known_by in ids else []
        self.select: discord.ui.Select[Any] = discord.ui.Select(
            placeholder="Who knows it?",
            min_values=1,
            max_values=len(self.party),
            options=self._options(),
            row=0,
        )
        # (a Select's callback is set after it is made: discord.py has no argument for it)
        self.select.callback = self._ticked  # type: ignore[method-assign]
        self.add_item(self.select)
        self.add_item(_Button(self._save, label="Save", style=discord.ButtonStyle.success, row=1))
        self.add_item(_Button(self._back, label="Back", style=discord.ButtonStyle.secondary, row=1))

    def _options(self) -> list[discord.SelectOption]:
        return [
            discord.SelectOption(label=name[:100], value=i, default=i in self.chosen)
            for i, name in self.party
        ]

    def text(self) -> str:
        return (
            f"{SOME_KNOW} **Who knows this?**\n{self.card.text()}\n"
            "Tick the characters who know it, then Save. Players won't see this until it is said; "
            "the others find out then."
        )

    async def _ticked(self, interaction: discord.Interaction) -> None:
        if await self.card._dm(interaction) is None:  # a DM, on every press
            return
        self.chosen = [str(v) for v in self.select.values]
        self.select.options = self._options()
        await interaction.response.edit_message(content=self.text(), view=self)

    async def _save(self, interaction: discord.Interaction) -> None:
        if await self.card._dm(interaction) is None:  # (`_answer` asks again, after its defer)
            return
        if not self.chosen:
            await _tell(interaction, "Tick at least one character, or press Back.")
            return
        await self.card._answer(interaction, knowers=list(self.chosen))
        self.stop()  # (after: a refused Save leaves the picker usable, with Back)

    async def _back(self, interaction: discord.Interaction) -> None:
        if await self.card._dm(interaction) is None:
            return
        self.stop()
        await interaction.response.edit_message(
            content=self.card.text(), view=self.card, allowed_mentions=NO_PINGS
        )


class BulkConfirm(_Menu):
    """Say yes to every name of a kind from this reading at once ("All 14 places"), undo it, or
    open the checking. Only the names this reading found: never an earlier reading's."""

    def __init__(
        self,
        campaign_id: str,
        stored: dict[str, list[str]],
        queued: int = 0,
        *,
        walk: Walk | None = None,
        first_words: str = "",
        total: int = 0,
        extra_left: int = 0,
        look_alike: int = 0,
    ) -> None:
        super().__init__()
        self.campaign_id = campaign_id
        self.walk = walk  # inside "Check everything" (#4192): its own Stop, and the walk goes on
        # What the card says, so it can say what happened after a press (#4427): its first words,
        # how many names it first counted (`total`), how many of those are not in "Add all" and
        # wait for the one-by-one check (`extra_left`; `look_alike` of them sound like a known
        # name), and how many a press has added so far. A card with no `total` keeps its words.
        self.first_words = first_words
        self.total = total
        self.extra_left = extra_left
        self.look_alike = look_alike
        self.added = 0
        self.queued = queued  # connections waiting for these names to be answered
        self.ids = {k: list(v) for k, v in stored.items()}
        # A summary posted in the DM Bot channel is everyone's to see and only the game masters'
        # to use (#3873): `shared` makes every press check that, and keeps one DM's "one by one"
        # from taking the buttons off for the rest. `message` is that message, to edit at the end.
        self.shared = False
        self.message: discord.Message | None = None
        self.words = ""  # what the summary said, to put back if "All answered" is undone
        # What the last press added, to undo: (kind, batch, ids) for each kind it covered (one for
        # a kind's own button, one per kind for the overall Add all).
        self.last: list[tuple[str, int, list[str]]] = []
        self._build()

    def _build(self) -> None:
        self.clear_items()
        by_size = sorted(self.ids.items(), key=lambda x: -len(x[1]))
        addable = self._addable()
        if len(addable) > 1:
            # One press for everything below, first: with several kinds the per-kind buttons
            # alone mean pressing each one. A single kind needs no second button for the same
            # names. Ideas (concepts) are left out, as in their own case below.
            total = sum(len(v) for v in addable.values())
            self.add_item(
                _Button(
                    self._all_kinds,
                    label=logic.shorten(f"✅ Add all {total}", REVIEW_LABEL_MAX),
                    style=discord.ButtonStyle.success,
                )
            )
        for kind, ids in by_size[:MAX_BULK_BUTTONS]:
            if kind in NEEDS_A_LOOK:
                continue  # an idea needs a look, a player character its player: no yes-to-all
            self.add_item(
                _Button(
                    partial(self._all, kind),
                    label=logic.shorten(f"✅ Add all {_plural(kind, len(ids))}", REVIEW_LABEL_MAX),
                    style=discord.ButtonStyle.success,
                )
            )
        if self.ids:
            self.add_item(
                _Button(
                    self._open,
                    label="📝 Check them one by one",
                    style=discord.ButtonStyle.primary,
                    row=1,
                )
            )
        if self.queued and self.walk is None:  # (a walk reaches the connections itself)
            self.add_item(
                _Button(
                    self._connections,
                    label="📜 Check the connections",
                    style=discord.ButtonStyle.secondary,
                    row=1,
                )
            )
        if self.last:
            names = (
                _plural(self.last[0][0], len(self.last[0][2]))
                if len(self.last) == 1
                else f"all {sum(len(ids) for _, _, ids in self.last)}"
            )
            self.add_item(
                _Button(
                    self._undo,
                    label=logic.shorten(f"↩️ Undo {names}", 25),
                    style=discord.ButtonStyle.secondary,
                    row=1,
                )
            )
        add_stop(self, self.walk, row=2)

    def _addable(self) -> dict[str, list[str]]:
        """The names a yes-to-all may cover: every kind but ideas, which need a look, and player
        characters, which are confirmed one at a time with the player who plays them (#3553)."""
        return {k: v for k, v in self.ids.items() if k not in NEEDS_A_LOOK and v}

    def _ending(self) -> Any:
        """On the summary in the channel, once every name is answered the message ends as
        "✅ All answered" (only an Undo may stay); a card of the DM's own says what happened."""
        if self.shared or not self.total:
            return ALL_ANSWERED if self.shared and not self.ids else discord.utils.MISSING
        return self._card_words()

    def left_to_check(self) -> int:
        """The names this card counted that are still waiting, to be checked one by one."""
        return sum(len(ids) for ids in self.ids.values()) + self.extra_left

    def _card_words(self) -> str:
        """A card of the DM's own after a press or an Undo: its first words while nothing is
        added, else what was added and what is left, so the counts add up (#4427)."""
        if not self.added:
            return self.first_words
        left = self.left_to_check()
        if not left:
            return f"✅ Added {self.added}. Nothing else to check."
        if self._addable():  # another "Add all" button is still on the card: nothing is "left"
            return f"✅ Added {self.added} of {self.total}. {left} still waiting."
        text = (
            f"✅ Added {self.added} of {self.total}. {left} "
            f"{'is' if left == 1 else 'are'} left for you to check one by one."
        )
        if self.look_alike:
            n = self.look_alike
            text += f" {n} of them sound{'s' if n == 1 else ''} like one you know."
        return text

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        """On the summary in the channel (shared), anyone who can see the channel can press, so
        every press checks it is a game master of the campaign first; the refusal is private."""
        await super().interaction_check(interaction)
        if not self.shared:
            return True
        campaign = await _campaign_for(interaction, self.campaign_id)
        if campaign is None:
            return False
        if interaction.user.id not in campaign.dm_user_ids:
            await _tell(interaction, ONLY_DMS)
            return False
        return True

    async def on_timeout(self) -> None:
        if self.shared and self.message is not None:
            # The buttons go; the words stay, and 📝 Check new names still has every name.
            with contextlib.suppress(discord.HTTPException):
                await self.message.edit(view=None)
            return
        await super().on_timeout()

    async def _open(self, interaction: discord.Interaction) -> None:
        if self.shared:
            # (the summary stays for the other game masters; the cards are this DM's, privately)
            await start_review(interaction, self.campaign_id, bulk=False, walk=self.walk)
            return
        self.stop()
        await interaction.response.edit_message(view=None)
        await start_review(interaction, self.campaign_id, bulk=False, walk=self.walk)

    async def _connections(self, interaction: discord.Interaction) -> None:
        await ask_connections(interaction, self.campaign_id)

    async def _all(self, kind: str, interaction: discord.Interaction) -> None:
        await self._add(interaction, [kind])

    async def _all_kinds(self, interaction: discord.Interaction) -> None:
        await self._add(interaction, list(self._addable()))

    async def _add(self, interaction: discord.Interaction, kinds: list[str]) -> None:
        """Say yes to every name of these kinds from this reading: one change (one Undo batch) for
        each kind, so Undo takes back exactly what this press added."""
        await interaction.response.defer()  # many writes follow (#351)
        campaign = await _campaign_for(interaction, self.campaign_id)
        memory = _memory(interaction)
        if campaign is None or memory is None:
            return
        if interaction.user.id not in campaign.dm_user_ids:  # on every press
            await _tell(interaction, ONLY_DMS)
            return
        done: list[tuple[str, int, list[str]]] = []
        added: dict[str, int] = {}
        split_group = split_unknown = 0  # (said only while the party was split, #4037)
        try:
            for kind in kinds:
                ids = self.ids.get(kind, [])
                written = await memory.confirm_kinds(
                    campaign.guild_id, campaign.id, ids, kind, source=DM
                )  # this reading's names only; one already answered is left alone
                self.ids.pop(kind, None)  # (answered, or already answered: not offered again)
                added[kind] = written.value
                split_group += written.split_counts[0]
                split_unknown += written.split_counts[1]
                if written.value and written.batch is not None:
                    done.append((kind, written.batch, ids))
        except MemoryRuleError:
            self.last = done  # (what was added before the refusal can still be taken back)
            self._build()
            with contextlib.suppress(discord.HTTPException):
                await interaction.edit_original_response(view=self, allowed_mentions=NO_PINGS)
            await _tell(interaction, "DMbot couldn't add those. Open 📝 Check new names instead.")
            return
        changed(interaction, campaign)
        self.last = done
        total = sum(added.values())
        self.added += total
        self._build()
        with contextlib.suppress(discord.HTTPException):
            await interaction.edit_original_response(
                content=self._ending(), view=self, allowed_mentions=NO_PINGS
            )
        if not total:
            text = "Nothing was added: those names were already answered."
        elif len(kinds) == 1:
            text = f"✅ Added {_plural(kinds[0], total)}."
        else:
            parts = ", ".join(_plural(k, n) for k, n in added.items() if n)
            text = f"✅ Added {total} names: {parts}."
        if split := split_words.for_many(split_group, split_unknown):
            text += f"\n{split}"
        with contextlib.suppress(discord.HTTPException):
            await interaction.followup.send(text, ephemeral=True, allowed_mentions=NO_PINGS)
        if self.walk is not None:  # the names left to look at one by one, then the next part
            await start_review(interaction, self.campaign_id, bulk=False, walk=self.walk)
        elif self.total and not self.shared and self.left_to_check() and not self._addable():
            # (#4427) the names left are offered at once, the same cards the walk uses, once no
            # "Add all" button remains (a press of one kind must not hide the others)
            await start_review(interaction, self.campaign_id, bulk=False, walk=None)
        elif total and self.queued:  # their names may be answered now
            await offer_ready(interaction, self.campaign_id)

    async def _undo(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        campaign = await _campaign_for(interaction, self.campaign_id)
        memory = _memory(interaction)
        if campaign is None or memory is None or not self.last:
            return
        if interaction.user.id not in campaign.dm_user_ids:
            await _tell(interaction, ONLY_DMS)
            return
        undone: list[tuple[str, int, list[str]]] = []
        try:
            for item in self.last:
                await memory.undo(campaign.guild_id, campaign.id, item[1])
                undone.append(item)
        except MemoryRuleError:
            for kind, _, ids in undone:  # what was taken back is offered again
                self.ids[kind] = ids
            self.last = [x for x in self.last if x not in undone]
            self._build()
            with contextlib.suppress(discord.HTTPException):
                await interaction.edit_original_response(view=self, allowed_mentions=NO_PINGS)
            await _tell(interaction, "That can't be undone now: something changed since.")
            return
        changed(interaction, campaign)
        for kind, _, ids in undone:
            self.ids[kind] = ids
        count = sum(len(ids) for _, _, ids in undone)
        what = _plural(undone[0][0], count) if len(undone) == 1 else f"{count} names"
        self.last = []
        self.added = max(0, self.added - count)
        self._build()
        with contextlib.suppress(discord.HTTPException):
            await interaction.edit_original_response(
                content=(
                    self.words
                    if self.shared and self.words
                    else self._card_words() or discord.utils.MISSING
                    if self.total
                    else discord.utils.MISSING
                ),
                view=self,
                allowed_mentions=NO_PINGS,
            )
        with contextlib.suppress(discord.HTTPException):
            await interaction.followup.send(
                f"↩️ Took back {what}. They're back in 📝 Check new names.",
                ephemeral=True,
                allowed_mentions=NO_PINGS,
            )
