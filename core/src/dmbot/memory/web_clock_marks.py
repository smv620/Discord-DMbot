"""The bot's side of the website's marks (#5419, migration 0664, the web half of #5416): a queued
`clock-mark` (the DM's words) or `clock-mark-clear` (`season` or `moon`) is run with the very store
calls Discord's 📌 Mark today makes (`ClockStore.set_mark` / `clear_mark`), which check again that
the sender is a DM of the campaign and that the campaign has a game clock. The words are read by
`mark_phrases.read_words`, the same strict reading as Discord's form, so a mark means the same
wherever it is set. Outcome words only: nothing here logs the DM's words.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from dmbot.campaigns.models import CampaignError
from dmbot.timebot import mark_phrases
from dmbot.timebot.store import NO_MARK_CLOCK, NOT_A_DM, ClockStore

SET = "clock-mark"
CLEAR = "clock-mark-clear"
ACTIONS = (SET, CLEAR)

ERROR = "clock_mark_"  # the answer's error words: `clock_mark_<code>`
CANT_READ = ERROR + "cant_read"
NO_CLOCK = ERROR + "no_clock"
NOT_ALLOWED = "not_allowed"
FAILED = "failed"
GONE = "gone"
WORDS = {CANT_READ: mark_phrases.NOT_READ_WORDS, NO_CLOCK: NO_MARK_CLOCK}


def words_of(error: str) -> str:
    """The sentence for a `clock_mark_<code>` error, else "" (not one of these)."""
    return WORDS.get(error, "")


async def apply(
    clocks: ClockStore,
    guild_id: int,
    campaign_id: str,
    user_id: int,
    action: str,
    text: str,
    redate: Callable[[], Awaitable[None]] | None = None,
) -> str:
    """Do one queued mark action and say how it ended: '' for done (also when nothing needed
    changing), else an error word. `redate` (#5428) runs once after a mark that changed, never
    otherwise; it logs its own failure, so it never changes the answer."""
    try:
        if action == SET:
            said = mark_phrases.read_words(text)
            if said is None:
                return CANT_READ
            change = await clocks.set_mark(guild_id, campaign_id, user_id, said)
        elif action == CLEAR and text in ("season", "moon"):
            change = await clocks.clear_mark(guild_id, campaign_id, user_id, (text, ""))
        else:
            return GONE
    except CampaignError as exc:
        message = str(exc)
        if message == NOT_A_DM:
            return NOT_ALLOWED
        return NO_CLOCK if message == NO_MARK_CLOCK else FAILED
    if change.changed and redate is not None:
        await redate()
    return ""
