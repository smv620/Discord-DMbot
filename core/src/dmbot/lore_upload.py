"""Reading a lore upload from the website (#3022): the bot's half of Add to the story > Upload lore.

A DM's paste, file text or link was queued in `lore_uploads` (see `memory.lore_queue`). This reads
it the way Discord's 🤖 Find names does, through the same `read_background`, with no Discord
interaction: names go to Check new names as proposals, connections are queued for the DM's answers,
and what the page shows is counts and stage words only. The text is the DM's own writing and is
never kept or logged: the queue blanks it in the statement that ends the row, whichever way it
ends.

Checked again at the moment of use, because the queue-time check can be stale: the sender and the
person who confirmed the right to use it must still be DMs of the campaign.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import hashlib
import importlib
import logging
import time
from typing import Any

from dmbot import ai_feed
from dmbot.ai import AIError
from dmbot.campaigns.models import OWN_WRITING, CampaignError, fingerprint
from dmbot.memory import lore_queue as q
from dmbot.memory import lore_read
from dmbot.memory.background import NAMES_OVER_CAP
from dmbot.memory.lore_pdfs import Staged
from dmbot.memory.lore_queue import Claim, LoreQueue
from dmbot.memory.name_documents import DocumentError
from dmbot.pictures.bucket import BucketError
from dmbot.ui.name_background import BackgroundRead, characters, read_background
from dmbot.ui.name_background import _reading_pictures as reading_pictures
from dmbot.ui.name_lists import (
    AI_READS_PER_DAY,
    BUSY,
    LIMIT,
    LINK_BUSY,
    Upload,
    end_ai_read,
    link_is_busy,
    open_pdf,
    read_link_once,
    start_ai_read,
)
from dmbot.ui.who_knows import player_characters

log = logging.getLogger(__name__)

# The one limit for a paste, a file's text and a page's text is the table's own (migration 0288's
# `TEXT_MAX`), so the column, the door and this worker cannot disagree.
TEXT_MAX: int = importlib.import_module("dmbot.migrations.0288_lore_uploads").TEXT_MAX
_RELEASED = "released"  # not an outcome: the claim went back to waiting, nothing to end
_LOST = "lost"  # not an outcome: the claim is another worker's now, so this one writes nothing
# The whole read (link, both passes, who-is-it, storing) stops at the read's own limit plus this, so
# a hung call can never hold a claim, or the server's queue, for good.
READ_MARGIN_S = 300.0
PROGRESS_EVERY_S = 2.0  # the page's counts move this often at most; a stage change is written now
LABELS = {"paste": "your lore", "file": "your file", "link": "the linked page", "pdf": "your PDF"}

# The stage the page shows for each stage the read reports.
_STAGES = {
    "reading": q.READING,
    "looking": q.READING,
    "shaping": q.FINDING_NAMES,
    "seeing": q.READING_PICTURES,  # (its pictures read first, #4003 slice b; a PDF's page says so)
    "keeping": q.READING,  # (its pictures kept for the DMs, #4003 slice c)
    "pictures": q.FINDING_NAMES,  # (the words in its pictures, #4003: names too)
    "who": q.FINDING_LINKS,
    "sorting": q.FINDING_LINKS,
    "threads": q.FINDING_LINKS,  # (the story threads, #4453)
}


class _Reporter:
    """Writes the read's stage and counts for the page, without waiting on the read: the read tells
    it where it is (a plain call), and one task writes the latest at most every few seconds. Every
    write also keeps the claim alive."""

    def __init__(self, queue: LoreQueue, guild_id: int, claim: Claim) -> None:
        self._queue, self._guild, self._claim = queue, guild_id, claim
        self._latest: tuple[str, int, int] = (q.READING, 0, 0)
        self._counts: tuple[int, int] = (0, 0)  # words and AI calls so far (#3534)
        self._task: asyncio.Task[None] | None = None
        self._reader: asyncio.Task[Any] | None = None  # the read this reports on
        self.lost = False  # the sweep gave the claim to another worker: this read must stop

    def __call__(self, stage: str, done: int, total: int) -> None:
        if stage == "counts":  # not a stage: the words and calls so far (#3534)
            self._counts = (done, total)
            return
        self._latest = (_STAGES.get(stage, q.READING), done, total)
        # The next AI calls the read makes in its own task belong to this step (the part being
        # worked on, so one after the last finished). Its shaping and second-look tasks name their
        # own step (`lore_read._in_step`): a step set here does not reach a task already made, and a
        # call from a task's done-callback changes nothing. Outside a feed job this does nothing.
        ai_feed.step(lore_read.step_words(stage, min(done + 1, total), total))

    async def __aenter__(self) -> _Reporter:
        self._reader = asyncio.current_task()
        self._task = asyncio.ensure_future(self._run())
        return self

    async def __aexit__(self, exc_type: object, *_: object) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        if exc_type is None:
            # One last write, so a quick read still leaves its counts for the page (#3534); the
            # row is ended by `finish` right after, which keeps them.
            stage, done, total = self._latest
            words, calls = self._counts
            try:
                await self._queue.progress(
                    self._guild, self._claim, stage, done, total, words, calls
                )
            except Exception as exc:  # the type only: the counts are a nicety
                log.warning(
                    "A lore upload's last counts could not be written: %s", type(exc).__name__
                )

    async def _run(self) -> None:
        while True:
            # (also written when nothing moved: the time is what keeps a quiet claim from being
            # taken for a dead one)
            stage, done, total = self._latest
            try:
                words, calls = self._counts
                if not await self._queue.progress(
                    self._guild, self._claim, stage, done, total, words, calls
                ):
                    # Not its row any more (a quiet claim was taken back): reading on would
                    # propose every name twice.
                    self.lost = True
                    if self._reader is not None:
                        self._reader.cancel()
                    return
            except Exception as exc:  # the type only: the read goes on without the page's counts
                log.warning("A lore upload's progress could not be written: %s", type(exc).__name__)
            await asyncio.sleep(PROGRESS_EVERY_S)


async def run_upload(bot: Any, queue: LoreQueue, claim: Claim, guild_id: int) -> None:
    """Read one claimed upload and end it. Never raises: the row must never stay "working" for a
    bug. Counts only in the log."""
    error, names, links = q.FAILED, 0, 0
    staged_out: list[Staged] = []  # the staged file this read opened (a website PDF), if it did
    found: dict[str, list[str]] = {}  # the names this read proposed, kind by kind (#3207)
    cut: list[int] = []  # names past the one-document limit (#5055 A): a count
    try:
        # The whole read has a limit: a hung call must not hold the claim (the reporter keeps it
        # alive) or the server's queue for good.
        async with asyncio.timeout(lore_read.LORE_TIME_LIMIT_S + READ_MARGIN_S):
            error, names, links = await _read(bot, queue, claim, guild_id, found, staged_out, cut)
    except TimeoutError:
        error = q.OUT_OF_TIME
    except asyncio.CancelledError:
        # Shutting down (or the claim was lost, below): put the claim back so the next start
        # reads it, shielded so the write is not cancelled too. The text stays only until then.
        await asyncio.shield(_put_back(queue, claim, guild_id))
        raise
    except (AIError, CampaignError) as exc:  # CampaignError: the campaign is gone
        log.warning("A lore upload failed: %s", type(exc).__name__)
    except Exception as exc:
        log.warning("A lore upload failed: %s", type(exc).__name__)
    if error in (_RELEASED, _LOST):
        return
    if claim.source == "pdf":
        # However the read ended (done, failed, refused, out of time), the file is no longer
        # needed: it is not kept past its read (#4762).
        await _drop_pdf(bot, guild_id, claim, staged_out[0].id if staged_out else None)
    for attempt in (1, 2):  # once more: a row left working is read again, and proposed twice
        try:
            if not await queue.finish(
                guild_id,
                claim,
                error=error,
                names=names,
                links=links,
                found=found,
                names_cut=sum(cut),
            ):
                log.warning("A lore upload was ended by another worker")
                return
            break
        except Exception as exc:  # the sweep takes it back if both fail
            log.warning("A lore upload could not be ended: %s", type(exc).__name__)
            if attempt == 2:
                return
    log.info(
        "Lore upload %s: %s (%d names, %d connections)", claim.source, error or "done", names, links
    )


async def _drop_pdf(bot: Any, guild_id: int, claim: Claim, read_id: str | None) -> None:
    """Delete the staged file's object and row: the file this read opened (`read_id`), or, when it
    ended before opening one, the campaign's file still marked `reading`. A file the DM sent or
    dropped meanwhile is another one (`staged` again, or none) and is never touched. Never raises:
    a miss is left to the bucket's own 1-day rule and the daily sweep."""
    try:
        pdfs = bot._lore_pdfs()
        if pdfs.staged is None:
            return
        staged = await pdfs.staged.get(guild_id, claim.campaign_id)
        if staged is None or staged.state != "reading" or read_id not in (None, staged.id):
            return
        if pdfs.staging is not None:
            with contextlib.suppress(BucketError):
                await pdfs.staging.delete(staged.object_key)
        await pdfs.staged.drop(guild_id, claim.campaign_id, staged.id)
    except Exception as exc:  # the type only
        log.warning("A lore PDF could not be cleared: %s", type(exc).__name__)


async def _staged_pdf(
    bot: Any, queue: LoreQueue, claim: Claim, guild_id: int, staged_out: list[Staged]
) -> Upload | str:
    """The campaign's staged PDF opened for reading, or the error word: still the file the DM
    counted and said yes to (its row is `reading`), its object still there and the same bytes."""
    pdfs = bot._lore_pdfs()
    if pdfs.staged is None or pdfs.staging is None:
        return q.NO_AI
    staged = await pdfs.staged.get(guild_id, claim.campaign_id)
    if staged is None or staged.state != "reading":
        return q.FILE_GONE
    staged_out.append(staged)  # (this file's id and hash are what the read records and drops)
    try:
        raw = await pdfs.staging.get(staged.object_key)
    except BucketError:
        return q.FILE_GONE
    if len(raw) > pdfs.max_bytes or hashlib.sha256(raw).hexdigest() != staged.sha256:
        return q.FILE_GONE
    await queue.progress(guild_id, claim, q.FINDING_PICTURES, 0, 0, 0, 0)
    try:
        upload = await open_pdf(raw, LABELS["pdf"], pictures=reading_pictures(bot))
    except DocumentError:
        return q.FILE_UNREADABLE
    return dataclasses.replace(upload, source_id=claim.id, uploader_id=claim.user_id)


async def _put_back(queue: LoreQueue, claim: Claim, guild_id: int) -> None:
    try:
        await queue.release(guild_id, claim)
    except Exception as exc:
        log.warning("A lore upload could not be put back: %s", type(exc).__name__)


async def _read(
    bot: Any,
    queue: LoreQueue,
    claim: Claim,
    guild_id: int,
    found: dict[str, list[str]],
    staged_out: list[Staged],
    cut: list[int] | None = None,
) -> tuple[str, int, int]:
    """(error word or "", names, connections). An error word is an upload that read nothing.
    `found` is filled with the names the read proposed, by kind, for the website's Add all."""
    campaign = await bot.campaigns.get(guild_id, claim.campaign_id)
    if campaign is None:
        return q.NOT_ALLOWED, 0, 0
    # Both must still be DMs: the sender, and the one who confirmed the right to use the text.
    if claim.user_id not in campaign.dm_user_ids or claim.rights_by not in campaign.dm_user_ids:
        return q.NOT_ALLOWED, 0, 0
    memory = bot.memory
    if bot.background_ai is None or memory is None:
        return q.NO_AI, 0, 0
    if await bot.plan_gate("ai", guild_id, campaign, claim.user_id) is not None:
        return q.NO_AI, 0, 0
    if len(claim.text) > TEXT_MAX or len(claim.link) > TEXT_MAX:
        return q.TOO_LONG, 0, 0
    # (a link still being opened for the server waits before it takes a read of the day's allowance)
    if claim.source == "link" and link_is_busy(guild_id, claim.campaign_id):
        await queue.release(guild_id, claim)
        return _RELEASED, 0, 0
    # One reader at a time per server and the day's allowance, shared with Discord's button.
    why_not = start_ai_read(
        guild_id,
        time.time(),
        claim.campaign_id,
        int(getattr(bot.settings, "server_jobs_at_once", 2)),
        int(getattr(bot.settings, "lore_reads_per_day", AI_READS_PER_DAY)),
    )
    if why_not == BUSY:
        await queue.release(guild_id, claim)  # not an answer: the next pass takes it again
        return _RELEASED, 0, 0
    if why_not == LIMIT:
        return q.NO_AI, 0, 0
    pdf: Upload | None = None  # a website PDF's upload: its pictures' folder is closed below
    try:
        text = claim.text
        if claim.source == "pdf":
            got_pdf = await _staged_pdf(bot, queue, claim, guild_id, staged_out)
            if isinstance(got_pdf, str):
                return got_pdf, 0, 0
            pdf, text = got_pdf, str(got_pdf.text)
            if len(text) > TEXT_MAX:
                return q.TOO_LONG, 0, 0
        elif claim.source == "link":
            # The same reader as Discord's link upload: https only, public addresses only (checked
            # after DNS and on every redirect), no credentials in the address, at most three
            # redirects, one page fetched once.
            got, problem = await read_link_once(guild_id, claim.link, claim.campaign_id)
            if got is None:
                if problem == LINK_BUSY:
                    await queue.release(guild_id, claim)
                    return _RELEASED, 0, 0
                return q.LINK_FAILED, 0, 0
            text = got.text
            if len(text) > TEXT_MAX:
                return q.TOO_LONG, 0, 0
        if not text.strip() and not (pdf is not None and pdf.pictures_found):
            return q.NOTHING_FOUND, 0, 0
        # Whose backstory it is: the DM's answer on the page, checked against the campaign's own
        # characters (never taken on trust), and a player character is who knows the connections.
        speaker, known_by = await _speaker(memory, campaign, claim.speaker)
        # The DM said it is their own writing; a lasting record, before anything is read.
        # (a PDF: the file's own hash, which the staging door recorded and the bot just checked)
        document = fingerprint(text) if pdf is None else staged_out[0].sha256
        await bot.campaigns.record_confirmation(
            guild_id, campaign.id, claim.rights_by, OWN_WRITING, document
        )
        upload = pdf or Upload(
            text, LABELS.get(claim.source, "your lore"), document=True, source_id=claim.id
        )
        # (`claim.choice` is what the players know of it: world, spoilers or smart, #2959)
        report = _Reporter(queue, guild_id, claim)
        try:
            # Every AI call of this read belongs to this upload, for the DM's live window (#3710):
            # the upload's id is the one the lore page polls. With the feed off, nothing is kept.
            with ai_feed.job(
                guild_id, campaign.id, "lore", claim.id, step=lore_read.step_words("reading", 0, 0)
            ):
                async with report:
                    done = await read_background(
                        bot,
                        campaign,
                        upload,
                        truth=False,
                        speaker=speaker,
                        known_by=known_by,
                        started=time.monotonic(),
                        progress=report,
                        choice=claim.choice,
                        uploader_id=claim.user_id,  # (the sender, checked as a DM above)
                    )
        except asyncio.CancelledError:
            if (
                report.lost
            ):  # the claim is another worker's: it ends the row, this one writes nothing
                return _LOST, 0, 0
            raise
        found.update({kind: list(ids) for kind, ids in done.stored.items()})
        if cut is not None:
            cut.append(done.dropped.get(NAMES_OVER_CAP, 0))
        return _outcome(done)
    finally:
        if pdf is not None:
            pdf.close()  # (however the read ended: done, failed, cancelled or out of time)
        end_ai_read(guild_id, claim.campaign_id)


async def _speaker(memory: Any, campaign: Any, entry_id: str) -> tuple[str | None, str]:
    """(the character's name, their id when they are a player character) for the speaker the DM
    picked; (None, "") for none, or one that is not a confirmed character any more."""
    if not entry_id:
        return None, ""
    names = dict(await characters(memory, campaign))
    name = names.get(entry_id)
    if name is None:
        return None, ""
    pcs = {c for c, _ in await player_characters(memory, campaign)}
    return name, entry_id if entry_id in pcs else ""


def _outcome(done: BackgroundRead) -> tuple[str, int, int]:
    """What to tell the page: the counts, or why nothing was made. A read cut off at the time limit
    that still found something is done (the page says part of it was missed through the cut note
    on Discord's side; here the counts are what is shown)."""
    names = sum(len(ids) for ids in done.stored.values())
    waiting = done.queued + done.dropped.get("which_waiting", 0)
    if names or waiting:
        return "", names, done.links_found
    if done.cut:
        return q.OUT_OF_TIME, 0, 0
    return q.NOTHING_FOUND, 0, done.links_found
