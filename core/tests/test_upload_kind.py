"""Only a DM's own upload is labelled own writing (#5519, #3742 point 2): the kind is decided once,
when the upload is read, from whether the uploader is one of the campaign's DMs at that moment,
and travels with each waiting connection (and a "which one?" question on the way) to the kept
connection's source, never assumed at the keep. Invented names and ids; the store tests need
Postgres."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from typing import Any

from dmbot.memory.backstory_links import DONE, BackstoryLinks, NewLink, NewWhich
from dmbot.memory.models import UPLOAD_OWN_WRITING, UPLOAD_UNKNOWN
from dmbot.ui import name_background as ui_bg
from tests.test_memory_store import GUILD_A, ConfirmedMemoryTest

DM, PLAYER, LEFT = 4_100_001, 4_100_002, 4_100_003  # (invented ids)


def campaign(*dms: int) -> Any:
    return SimpleNamespace(is_dm=lambda user: user in dms)


class TheRule(unittest.TestCase):
    def test_a_dms_upload_is_own_writing(self) -> None:
        self.assertEqual(ui_bg.upload_kind(campaign(DM), DM), UPLOAD_OWN_WRITING)

    def test_a_players_upload_is_unknown(self) -> None:
        self.assertEqual(ui_bg.upload_kind(campaign(DM), PLAYER), UPLOAD_UNKNOWN)

    def test_someone_who_has_left_the_dms_reads_unknown_from_then_on(self) -> None:
        """Their status at the read, not at the upload: once they are no longer a DM, a read of
        what they uploaded is unknown (the campaign as it is at the read)."""
        self.assertEqual(ui_bg.upload_kind(campaign(DM, LEFT), LEFT), UPLOAD_OWN_WRITING)
        self.assertEqual(ui_bg.upload_kind(campaign(DM), LEFT), UPLOAD_UNKNOWN)

    def test_no_uploader_is_unknown(self) -> None:
        self.assertEqual(ui_bg.upload_kind(campaign(DM), None), UPLOAD_UNKNOWN)


class TheWait(ConfirmedMemoryTest):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.links = BackstoryLinks(self.db)
        self.mara = await self.add("Mara Vell", type="character")
        self.stone = await self.add("Mara Stone", type="character")
        self.tavin = await self.add("Tavin", type="character")

    async def test_a_waiting_link_keeps_the_kind_it_was_read_as(self) -> None:
        for kind in (UPLOAD_OWN_WRITING, UPLOAD_UNKNOWN):
            with self.subTest(kind=kind):
                other = await self.add(f"Rook {kind}", type="character")
                await self.links.add(
                    GUILD_A, self.c,
                    [NewLink(self.mara, "knows", other, "q", upload="Notes", upload_kind=kind)],
                )  # fmt: skip
                (got,) = [
                    w for w in await self.links.waiting(GUILD_A, self.c) if w.object_id == other
                ]
                self.assertEqual(got.upload_kind, kind)

    async def test_a_link_queued_with_no_kind_is_unknown(self) -> None:
        await self.links.add(GUILD_A, self.c, [NewLink(self.mara, "knows", self.tavin, "q")])
        (got,) = await self.links.waiting(GUILD_A, self.c)
        self.assertEqual(got.upload_kind, UPLOAD_UNKNOWN)

    async def test_a_which_one_question_keeps_it_through_the_pick(self) -> None:
        await self.links.add_which(
            GUILD_A, self.c,
            [NewWhich(self.tavin, False, "knows", "Mara", (self.mara, self.stone),
                      "Mara knows Tavin", upload_kind=UPLOAD_OWN_WRITING)],
        )  # fmt: skip
        (question,) = await self.links.which_waiting(GUILD_A, self.c)
        self.assertEqual(await self.links.pick_which(GUILD_A, self.c, question.id, self.mara), DONE)
        (got,) = await self.links.waiting(GUILD_A, self.c)
        self.assertEqual(got.upload_kind, UPLOAD_OWN_WRITING)
