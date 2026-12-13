"""A stage line while the DM's date tools work (#5478, the waiting rule in CLAUDE.md).

A tool answer can take up to 12 seconds, so the DM is told once, in their own chat, that DMbot is
still working and on what: "Checking the calendar…". A wait of any kind is told "still working"
after a few seconds, with the time (the waiting rule in CLAUDE.md). The service that owns the chat
sets who speaks (`speaking`) while it asks the engine; the engine says the stage the moment the
first tool is called. A context variable carries it so the engine's signature, and every
stand-in for it, stays as it was. Counts and stages only, never a word of the question or the
tools' input.
Nothing here can stop an answer: a failed or slow line is dropped."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

CALENDAR = "📅 Checking the calendar…"
STILL_AFTER_S = 6.0  # (the wait has gone on this long: say so, once, with the time)
SAY_TIMEOUT_S = 3.0  # (a line that has not gone out by then is not worth waiting for)

Speaker = Callable[[str], Awaitable[object]]


@dataclass(slots=True)
class _Line:
    """One question's speaker and the lines it has in flight (never shared with another question,
    so one question never waits on, or cancels, another's line)."""

    speaker: Speaker
    tasks: set[asyncio.Task[None]] = field(default_factory=set)
    ticker: asyncio.Task[None] | None = None


_current: ContextVar[_Line | None] = ContextVar("sidebar_stage_line", default=None)


@contextlib.asynccontextmanager
async def speaking(speaker: Speaker | None) -> AsyncIterator[None]:
    """For the question being answered inside this block: who says its stage lines (None: nobody,
    as for a table question). On the way out the lines already on their way are waited for, so the
    answer follows its stage line and never goes out before it. The line does not re-check consent
    (it carries no word of the question); a line that takes over `SAY_TIMEOUT_S` is given up on."""
    line = None if speaker is None else _Line(speaker)
    if line is not None:
        # The clock starts with the wait, so a plain answer with no tool stage is told "still
        # working" too (#5486 item 3), not only one that reached a stage line.
        line.ticker = asyncio.get_running_loop().create_task(_still(line))
    token = _current.set(line)
    try:
        yield
    finally:
        _current.reset(token)
        if line is not None and line.ticker is not None:
            line.ticker.cancel()  # (the answer is here: no "still checking" after it)
        if line is not None and line.tasks:
            # (`wait`, not `gather`: if this is cancelled, the lines are left alone)
            await asyncio.wait(set(line.tasks))


def say(text: str) -> None:
    """Say a stage line now without making the answer wait for it. Nothing to say it to: nothing
    happens (a table question, a test, an engine run from the website). Called from async code
    only (it needs the running loop)."""
    line = _current.get()
    if line is None:
        return

    _send(line, text)


def _send(line: _Line, text: str) -> None:
    async def send() -> None:
        try:
            await asyncio.wait_for(line.speaker(text), SAY_TIMEOUT_S)
        except Exception:  # (a stage line is a courtesy: never an error for the answer)
            log.warning("The sidebar's stage line wasn't sent", exc_info=True)

    task = asyncio.get_running_loop().create_task(send())
    line.tasks.add(task)
    task.add_done_callback(line.tasks.discard)


async def _still(line: _Line) -> None:
    """After `STILL_AFTER_S` of the same stage, once: how long it has run (the waiting rule:
    it shows DMbot is still working, with the time). Stage and seconds only."""
    await asyncio.sleep(STILL_AFTER_S)
    _send(line, f"⏳ Still working on it… ({STILL_AFTER_S:.0f} seconds so far)")
