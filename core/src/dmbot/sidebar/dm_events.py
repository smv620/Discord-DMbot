"""The DM's events for the sidebar's date tools (#5469, slices 4 and 4b): the last long rest, each
dated time limit of a live thread and each confirmed visit, as `game_time.Event`s. For the DM's
audience only (the visits include secret ones): `bot.py` hands this to the sidebar as its events
reader, which only calls it when a tool call names an event and never for a table question.

Each part is optional and kept apart: one that is slow or fails leaves out only itself, so the
rest are still found. Logs hold counts only, never a name or a word of the story."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from dmbot.memory.lookup import CampaignLookup
from dmbot.sidebar import time_tools
from dmbot.timebot.clock import day_of
from dmbot.timebot.game_time import Event

log = logging.getLogger(__name__)

PART_WAIT_S = 0.8  # (a round's tools have 1 s in all; the parts run together, each inside it)
SOURCE_REST, SOURCE_LIMIT = "the game clock", "a time limit you set"


class Memory(Protocol):
    async def dated_time_limits(self, guild_id: int, campaign_id: str) -> list[tuple[str, int]]: ...

    async def dm_visit_times(
        self, guild_id: int, campaign_id: str, lookup: CampaignLookup
    ) -> list[Any]: ...


async def dm_events(
    guild_id: int,
    campaign_id: str,
    *,
    last_long_rest: Callable[[], Awaitable[int | None]],
    memory: Memory | None,
    names: Callable[[float], Awaitable[CampaignLookup | None]] | None,
) -> list[Event]:
    """`last_long_rest` gives the clock's last long rest minute (None: no clock). `names` gives
    the campaign's DM lookup within the seconds it is told, or None (it keeps loading in the
    background, so a cold campaign gets its visits on a later question)."""

    async def rest_part() -> list[Event]:
        try:
            async with asyncio.timeout(PART_WAIT_S):
                rest = await last_long_rest()
            if rest is not None and rest > 0:
                return [Event("The party's last long rest", "rest", day_of(rest), SOURCE_REST)]
        except Exception:
            log.warning("The date tools couldn't read the clock's last rest", exc_info=True)
        return []

    async def limits_part(mem: Memory) -> list[Event]:
        try:
            async with asyncio.timeout(PART_WAIT_S):
                limits = await mem.dated_time_limits(guild_id, campaign_id)
            return [
                Event(f"{name} time limit", "limit", day_of(due), SOURCE_LIMIT)
                for name, due in limits
            ]
        except Exception:  # (a timeout too: the limits are left out, nothing else)
            log.warning("The date tools skipped the time limits", exc_info=True)
        return []

    async def visits_part(mem: Memory, get_names: Callable[[float], Awaitable[Any]]) -> list[Event]:
        try:
            # One wait for the names and the visits together, so the part ends inside the round.
            async with asyncio.timeout(PART_WAIT_S):
                lookup = await get_names(PART_WAIT_S)
                if lookup is None:
                    return []
                seen = await mem.dm_visit_times(guild_id, campaign_id, lookup)
            return [time_tools.visit_event(v) for v in seen]
        except Exception:
            log.warning("The date tools skipped the visits", exc_info=True)
        return []

    # The parts run together, each within its own wait, so a slow one costs only itself.
    parts = [rest_part()]
    if memory is not None:
        parts.append(limits_part(memory))
        if names is not None:
            parts.append(visits_part(memory, names))
    return [event for part in await asyncio.gather(*parts) for event in part]
