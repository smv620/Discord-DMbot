"""The DM's marks in Discord (#5416, docs/design/fact_times.md 2.4a, slice 7b): the 📌 Mark today
button in the clock's Rests & time… panel, and the ↩ Undo under a mark however it was set (the
button, or the DM's own clear words at the table, `bot._note_mark_phrase`).

What a mark is and who may set one is not decided here: `timebot.mark_phrases` reads the words (the
same strict reading for the form and for speech), `ClockStore.set_mark` checks the person is a DM,
takes the clock's day under its lock, replaces the old mark for the same season or moon, and gives
back the token Undo carries. Short, plain words; the DM's words are never logged. DM-only: the form
and its answers are private to the DM who pressed, and the line a spoken mark leaves goes to the DM
screen and nowhere else.
"""

from __future__ import annotations

import contextlib
import logging
import re
from typing import Any

import discord

from dmbot.campaigns.models import CampaignError
from dmbot.dm_screen.clock import FAILED, GONE, _reply
from dmbot.memory import mark_redate
from dmbot.timebot import mark_phrases
from dmbot.timebot.named_times import NamedTime
from dmbot.timebot.store import MarksChange

log = logging.getLogger(__name__)

NOT_READ = (
    "That isn't a day DMbot can mark. Try **the 10th day of summer**, **the first day of winter** "
    'or **two nights after the full moon**. Say just one place, with no "and" or "if".'
)
STALE = "Another mark was set since, so this can't be undone. Mark today again to fix it."
UNDONE = "↩️ Undone. The mark is back to what it was."
NO_CHANGE = "📌 Already marked: today is {place}."


def done_line(place: str, replaced: str | None) -> str:
    """What DMbot says back, so the DM can see it understood: short, and says what it will do."""
    line = f"📌 Marked: today is {place}. DMbot will remember this."
    return line if replaced is None else f"{line} It replaces {replaced}. Undo brings it back."


def heard_line(place: str, replaced: str | None) -> str:
    """The DM-screen line for a mark taken from the DM's own words: it says what was heard, so a
    mark never happens without the DM being able to see why (and take it back)."""
    line = f'📌 Heard "today is {place}" and marked it. DMbot will remember this.'
    line = line if replaced is None else f"{line} It replaces {replaced}."
    return f"{line} Not what you meant? Undo."


def replaced_place(change: MarksChange, said: NamedTime) -> str | None:
    """The words of the mark this one replaced (same season or moon), or None if it is new."""
    for old in change.before:
        if old.key == (said.cycle, said.which) and old not in change.after:
            return mark_phrases.words(old.time)
    return None


class MarkTodayForm(discord.ui.Modal):
    today_box: discord.ui.TextInput[MarkTodayForm] = discord.ui.TextInput(
        label="Today is…",
        placeholder="the 10th day of summer, or the full moon",
        max_length=60,
    )

    def __init__(self, campaign_id: str) -> None:
        super().__init__(title="Mark today")
        self.campaign_id = campaign_id

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        try:
            await mark_today(interaction, self.campaign_id, self.today_box.value)
        except Exception:
            log.exception("Marking today failed")  # (never the words)
            await _reply(interaction, FAILED)


async def open_form(interaction: discord.Interaction, campaign_id: str) -> None:
    """The form, for a DM only (checked first, inside the 3 seconds a form allows)."""
    client: Any = interaction.client
    guild = interaction.guild
    campaign = await client.campaigns.get(guild.id, campaign_id) if guild else None
    if campaign is None:
        await _reply(interaction, GONE)
    elif interaction.user.id not in campaign.dm_user_ids:
        await _reply(interaction, "Only this campaign's DMs can use the clock.")
    else:
        await interaction.response.send_modal(MarkTodayForm(campaign_id))


async def mark_today(interaction: discord.Interaction, campaign_id: str, words: str) -> None:
    """Set the mark the form's words say (the form was answered already) and say so, with Undo."""
    client: Any = interaction.client
    guild = interaction.guild
    if guild is None:
        return
    said = mark_phrases.read_words(words)
    if said is None:
        await _reply(interaction, NOT_READ)
        return
    try:
        change = await client.clocks.set_mark(guild.id, campaign_id, interaction.user.id, said)
    except CampaignError as exc:
        await _reply(interaction, str(exc))
        return
    place = mark_phrases.words(said)
    if not change.changed:
        await _reply(interaction, NO_CHANGE.format(place=place))
        return
    view = discord.ui.View(timeout=None)
    view.add_item(ClockMarkUndoButton(campaign_id, change.token))
    try:
        with contextlib.suppress(discord.HTTPException):
            await interaction.followup.send(
                done_line(place, replaced_place(change, said)), view=view, ephemeral=True
            )
    finally:
        # (the mark is saved: the re-date runs after the answer, whatever the answer did, #5428)
        await mark_redate.after_mark(getattr(client, "memory", None), guild.id, campaign_id)


class ClockMarkUndoButton(
    discord.ui.DynamicItem[discord.ui.Button[discord.ui.View]],
    template=r"dmbot:markundo:(?P<campaign>[0-9a-f]{32}):(?P<token>[0-9a-f]{8})",
):
    """↩️ Undo under a mark: the marks as they were, if nothing has changed them since."""

    def __init__(self, campaign_id: str, token: str) -> None:
        super().__init__(
            discord.ui.Button(
                label="Undo mark",
                emoji="↩️",
                style=discord.ButtonStyle.secondary,
                custom_id=f"dmbot:markundo:{campaign_id}:{token}",
            )
        )
        self.campaign_id, self.token = campaign_id, token

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: discord.ui.Item[Any], match: re.Match[str]
    ) -> ClockMarkUndoButton:
        return cls(match["campaign"], match["token"])

    async def callback(self, interaction: discord.Interaction) -> Any:
        guild = interaction.guild
        if guild is None:
            return
        await interaction.response.defer()
        client: Any = interaction.client
        try:
            undone = await client.clocks.undo_marks(
                guild.id, self.campaign_id, interaction.user.id, self.token
            )
        except CampaignError as exc:
            await _reply(interaction, str(exc))
            return
        except Exception:
            log.exception("Undoing a mark failed")
            await _reply(interaction, FAILED)
            return
        if not undone:
            await _reply(interaction, STALE)
            return
        try:
            with contextlib.suppress(discord.HTTPException):
                await interaction.edit_original_response(content=UNDONE, view=None)
        finally:
            await mark_redate.after_mark(
                getattr(client, "memory", None), guild.id, self.campaign_id
            )
