"""Re-date the told visits after the DM's marks change (#5428, the callers' half of #5423).

A mark ("today is the 10th day of summer") can place a time that was only told in words ("the 2nd
day of summer"), so each path that changes a mark asks the memory to work its told named times out
again against the marks as they stand now (`MemoryStore.redate_named`, idempotent: a cleared or
undone mark takes them back to words). It runs after the mark is written and only when the mark
changed, and it never stops the mark: the mark is already saved, a failure is logged without a word
of the story, and the next mark change (or the next keep that reads with the marks) puts it right.
The call is made here, not inside `ClockStore`, because the clock's package does not import memory.
"""

from __future__ import annotations

import logging
from typing import Protocol

log = logging.getLogger(__name__)


class Redates(Protocol):
    async def redate_named(self, guild_id: int, campaign_id: str) -> object: ...


async def after_mark(memory: Redates | None, guild_id: int, campaign_id: str) -> None:
    """Re-date the campaign's told visits against its marks; a failure is logged, never raised."""
    if memory is None:
        return
    try:
        await memory.redate_named(guild_id, campaign_id)
    except Exception:
        log.warning("Couldn't re-date the visits after a mark", exc_info=True)
