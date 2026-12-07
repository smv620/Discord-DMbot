"""📅 Change when: the DM says when a kept visit happened (#5407, fact_times.md 2.7). One screen,
opened from a visit's connection page ("was last seen in" / "was in"): one small menu with a day
(a form: "Day 12", or a date of the campaign's own calendar), "When it came up" (the day the table
first heard of it), "Not known" and, only when the visit has a season or a moon in it, "A different
summer" (or moon). The answer is the DM's own word: DMbot never moves someone on a guess, and the
mover's visits are put in order again at once. For the campaign's DMs only, checked on every press
and again by the store; players never see the button."""

from __future__ import annotations

import logging

import discord

from dmbot.memory import place_words, whereabouts
from dmbot.memory import visit_when as vw
from dmbot.memory.models import CONFIRMED, DM, MemoryRuleError, Relation
from dmbot.timebot import named_times
from dmbot.timebot import when_words as when_words_mod
from dmbot.timebot.calendar import Calendar
from dmbot.timebot.clock import day_of
from dmbot.ui.dmbot_commands import (
    VIEW_TIMEOUT_S,
    _answer_first,
    _bot,
    _Button,
    _failed,
    _Menu,
    _replace,
    _Select,
    _tell,
)
from dmbot.ui.names import _campaign_for, _md, _memory, changed, sees_secrets

log = logging.getLogger(__name__)

BUTTON = "📅 Change when"
BACK_BUTTON = "↩ Back"
HOLDER = "When was it?"
ONLY_DM = "Only the DM can change when something happened."
GONE_VISIT = "That visit isn't there any more. Open the name card again to see the list."
DAY_LABEL = "A day…"
LEARNED_LABEL = "When it came up"
UNKNOWN_LABEL = "Not known"
CANT_READ = "I couldn't read that. Try “Day 12” or a date from your calendar."


def is_visit(relation: Relation, kind: str) -> bool:
    """A kept visit: a confirmed "was last seen in" / "was in" of something that moves. Past
    visits count too: an old one set to Day 2 is how the DM puts the order right."""
    return (
        relation.predicate == whereabouts.LOCATED
        and relation.status == CONFIRMED
        and kind != "item"
        and whereabouts._moves(kind)
        and place_words.slot(relation.detail, kind)[0] == place_words.LAST_SEEN
    )


def named_choice(relation: Relation) -> str:
    """The words of the "different" choice ("A different summer", "A different moon"), or "" when
    the visit has no season or moon time in it (or the DM has already split it off)."""
    named = named_times.NamedTime.from_json(relation.when_in)
    if named is None or named.apart:
        return ""
    label = f"A different {named.time if named.cycle == 'season' else 'moon'}"
    return label if len(label) <= 25 else "A different season"  # (a menu label's limit)


def when_now(relation: Relation, calendar: Calendar | None) -> str:
    """What the visit says now, in words: the DM's day, the words it was told in, or "not known"."""
    if relation.when_from == DM:
        if relation.when_earliest is None:
            return "not known (you set it)"
        try:
            return (calendar or Calendar()).words(relation.when_earliest) + " (you set it)"
        except ValueError:
            return "a day you set"
    if relation.when_words:
        return f"“{_md(relation.when_words)}”"
    return "not known"


def ask_text(mover: str, place: str, relation: Relation, calendar: Calendar | None) -> str:
    return (
        f"📅 **When was {_md(mover)} in {_md(place)}?** Now: {when_now(relation, calendar)}. "
        "Pick the day it happened. “When it came up” is the day the table first heard of it. "
        "You can Undo."
    )


def day_from_text(text: str, calendar: Calendar, learned: int | None) -> int | None:
    """The game day the DM's box says: a bare number is "Day N", otherwise "Day 12", a date of the
    campaign's calendar, or a count back ("two days ago"), read by code (`when_words`), never the
    AI. None when it can't be read. A date after the table learned it is still returned: the
    store refuses it in plain words (rule 3), so the DM learns why."""
    words = " ".join(text.split())
    if not words or not words.isprintable():
        return None
    if words.isdigit() and len(words) <= 5:
        words = f"Day {words}"
    for at in (learned, None):  # (a count back needs the learned time; a date said never does)
        got = when_words_mod.read_when(words, at, calendar)
        if got.earliest is not None:
            return day_of(got.earliest)
    return None


def live_visit(relations: list[Relation], mover_id: str, kind: str) -> Relation | None:
    """The mover's one visit that is "last seen" now, or None when there is none or the order
    leaves more than one (the line then says nothing rather than choosing)."""
    live = [
        r
        for r in relations
        if r.subject_id == mover_id
        and r.predicate == whereabouts.LOCATED
        and r.status == CONFIRMED
        and r.to_session_at is None
        and place_words.slot(r.detail, kind) == (place_words.LAST_SEEN, False)
    ]
    return live[0] if len(live) == 1 else None


async def _calendar(interaction: discord.Interaction, guild_id: int, campaign_id: str) -> Calendar:
    """The campaign's calendar; Day N when it can't be read, so the screen still works."""
    clocks = getattr(_bot(interaction), "clocks", None)
    if clocks is not None:
        try:
            found: Calendar = await clocks.calendar(guild_id, campaign_id)
            return found
        except Exception:
            log.warning("Couldn't read the campaign's calendar for Change when", exc_info=True)
    return Calendar()


async def show(
    interaction: discord.Interaction,
    campaign_id: str,
    entity_id: str,
    relation_id: str,
    *,
    note: str = "",
) -> None:
    """Replace the connection page with the Change when screen. `entity_id` is the card to go back
    to; `relation_id` the visit."""
    await _answer_first(interaction, in_place=True)
    campaign = await _campaign_for(interaction, campaign_id)
    memory = _memory(interaction)
    if campaign is None or memory is None:
        return
    if not sees_secrets(campaign, interaction.user.id):
        await _tell(interaction, ONLY_DM)
        return
    relation = await memory.relation(campaign.guild_id, campaign.id, relation_id)
    mover = (
        await memory.entity(campaign.guild_id, campaign.id, relation.subject_id)
        if relation
        else None
    )
    place = (
        await memory.entity(campaign.guild_id, campaign.id, relation.object_id)
        if relation
        else None
    )
    if relation is None or mover is None or place is None or not is_visit(relation, mover.type):
        await _replace(interaction, GONE_VISIT, None)
        return
    calendar = await _calendar(interaction, campaign.guild_id, campaign.id)
    text = ask_text(mover.name, place.name, relation, calendar)
    await _replace(
        interaction,
        f"{note}\n\n{text}" if note else text,
        WhenMenu(campaign_id, entity_id, relation, calendar),
    )


class WhenMenu(_Menu):
    def __init__(
        self, campaign_id: str, entity_id: str, relation: Relation, calendar: Calendar
    ) -> None:
        super().__init__()
        self.campaign_id, self.entity_id = campaign_id, entity_id
        self.relation_id, self.learned = relation.id, relation.learned_game_time
        self.calendar = calendar
        options = [discord.SelectOption(label=DAY_LABEL, value=vw.DAY)]
        if relation.learned_game_time is not None:
            options.append(discord.SelectOption(label=LEARNED_LABEL, value=vw.LEARNED))
        options.append(discord.SelectOption(label=UNKNOWN_LABEL, value=vw.UNKNOWN))
        if different := named_choice(relation):
            options.append(discord.SelectOption(label=different, value=vw.APART))
        self.pick = _Select(self._picked, placeholder=HOLDER, options=options)
        self.add_item(self.pick)
        self.add_item(_Button(self._back, label=BACK_BUTTON, row=1))

    async def _back(self, interaction: discord.Interaction) -> None:
        self.stop()
        from dmbot.ui.connection_edit import show_one

        await show_one(interaction, self.campaign_id, self.entity_id, self.relation_id)

    async def _picked(self, interaction: discord.Interaction) -> None:
        value = self.pick.values[0]
        if value == vw.DAY:  # (a form must be the first answer: nothing is read before it)
            await interaction.response.send_modal(DayForm(self))
            return
        if value not in (vw.LEARNED, vw.UNKNOWN, vw.APART):
            await _tell(interaction, "That choice isn't there. Press 📅 Change when to try again.")
            return
        await self.save(interaction, vw.VisitWhen(value))

    async def save(self, interaction: discord.Interaction, choice: vw.VisitWhen) -> None:
        await _answer_first(interaction, in_place=True)
        campaign = await _campaign_for(interaction, self.campaign_id)
        memory = _memory(interaction)
        if campaign is None or memory is None:
            return
        if not sees_secrets(campaign, interaction.user.id):  # asked again on every press
            await _tell(interaction, ONLY_DM)
            return
        try:  # (one change with the mover's visits put in order again, so one Undo)
            written = await memory.set_visit_when(
                campaign.guild_id, campaign.id, self.relation_id, choice, source=DM
            )
        except MemoryRuleError as exc:
            self.stop()
            await show(
                interaction, self.campaign_id, self.entity_id, self.relation_id,
                note=f"📅 Couldn't change it. {exc}",
            )  # fmt: skip
            return
        changed(interaction, campaign)
        visit = written.value
        line = ""
        mover = await memory.entity(campaign.guild_id, campaign.id, visit.subject_id)
        if mover is not None:
            rels = await memory.relations(
                campaign.guild_id, campaign.id, entity_id=mover.id,
                confirmed_only=True, include_secret=True,
            )  # fmt: skip
            now = live_visit(rels, mover.id, mover.type)
            place = (
                await memory.entity(campaign.guild_id, campaign.id, now.object_id) if now else None
            )
            line = f" Last known in **{_md(place.name)}**." if place is not None else ""
        self.stop()
        from dmbot.ui.name_card import show_card

        await show_card(
            interaction, self.campaign_id, self.entity_id, replace=True,
            note=f"📅 Changed.{line} Wrong? Press **Undo** within 10 minutes.",
            undo_connection=written.batch,
        )  # fmt: skip


class DayForm(discord.ui.Modal, title="When did it happen?"):
    """The one box: "Day 12", or a date of the campaign's calendar."""

    text: discord.ui.TextInput[DayForm] = discord.ui.TextInput(
        label="Which day? (Day 12, or a date)", placeholder="Day 12", max_length=60
    )

    def __init__(self, menu: WhenMenu) -> None:
        super().__init__(timeout=VIEW_TIMEOUT_S)
        self.menu = menu

    async def on_error(  # type: ignore[override]  # a form's has no item (discord.py)
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        await _failed(interaction, error)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        day = day_from_text(str(self.text.value or ""), self.menu.calendar, self.menu.learned)
        if day is None:
            await _tell(interaction, CANT_READ)
            return
        try:
            choice = vw.VisitWhen(vw.DAY, day)
        except ValueError:
            await _tell(interaction, vw.NO_SUCH_DAY)
            return
        await self.menu.save(interaction, choice)


__all__ = ["BUTTON", "is_visit", "show"]
