"""A stage line while the DM's date tools work (#5478, the waiting rule in CLAUDE.md).

A tool answer can take up to 12 seconds, so the DM is told once, in their own chat, that DMbot is
still working and on what: "Checking the calendar…". The service that owns the chat sets who
speaks (`speak_to`) before it asks the engine; the engine says the stage the moment the first tool
is called. A context variable carries it so the engine's signature, and every stand-in for it,
stays as it was. Counts and stages only, never a word of the question or the tools' input.
Nothing here can stop an answer: a failed or slow line is dropped."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from contextvars import ContextVar, Token

log = logging.getLogger(__name__)

CALENDAR = "📅 Checking the calendar…"
SAY_TIMEOUT_S = 3.0  # (a line that has not gone out by then is not worth waiting for)

Speaker = Callable[[str], Awaitable[object]]
_speaker: ContextVar[Speaker | None] = ContextVar("sidebar_stage_speaker", default=None)
_sending: set[asyncio.Task[None]] = set()  # (so a line in flight is not collected early)


def speak_to(speaker: Speaker | None) -> Token[Speaker | None]:
    """Who says the stage lines for the question being answered in this context."""
    return _speaker.set(speaker)


def done(token: Token[Speaker | None]) -> None:
    _speaker.reset(token)


def say(text: str) -> None:
    """Say a stage line now without making the answer wait for it. Nothing to say it to: nothing
    happens (a table question, a test, an engine run from the website)."""
    speaker = _speaker.get()
    if speaker is None:
        return

    async def send() -> None:
        try:
            await asyncio.wait_for(speaker(text), SAY_TIMEOUT_S)
        except Exception:  # (a stage line is a courtesy: never an error for the answer)
            log.warning("The sidebar's stage line wasn't sent", exc_info=True)

    task = asyncio.get_running_loop().create_task(send())
    _sending.add(task)
    task.add_done_callback(_sending.discard)


async def settle() -> None:
    """Wait for lines already on their way (the answer must come after its stage line)."""
    if _sending:
        with contextlib.suppress(Exception):
            await asyncio.gather(*_sending, return_exceptions=True)
