"""A "Which one?" lore visit keeps its time words through the DM's pick (#5402, before fact_times
slice 4): the words wait on the question (migration 0658), go on with the pick to the waiting
link, and are read on keep as a plain lore visit's are (#5398). Invented names. Needs Postgres."""

from __future__ import annotations

import unittest
from typing import Any

from dmbot.memory import background as bg
from dmbot.memory import who_resolve
from dmbot.memory.backstory_links import DONE, BackstoryLinks, NewWhich
from dmbot.timebot.calendar import minute_of
from tests.test_memory_store import GUILD_A, ConfirmedMemoryTest


def unsettled() -> bg.Unsettled:
    """'She reached Bryn Shander on Day 3': the visit's person is a pronoun the check settles."""
    made = bg.Connection(
        "she", "located_in", "Bryn Shander", "She reached Bryn Shander on Day 3",
        when_said="on Day 3",
    )  # fmt: skip
    return bg.Unsettled(made, True, "she", "Mara left. She reached Bryn Shander on Day 3")


class TheWordsGoOn(unittest.TestCase):
    """The first half of the path, with no database: what the check makes carries the words."""

    def test_a_which_question_from_the_check_carries_them(self) -> None:
        pick = who_resolve._pick(unsettled(), "She reached Bryn Shander on Day 3", ["Mara"], "")
        assert pick is not None
        self.assertEqual(pick.when_said, "on Day 3")

    def test_a_visit_to_someone_unnamed_carries_them(self) -> None:
        link = who_resolve._unnamed(unsettled(), "She reached Bryn Shander on Day 3", "")
        self.assertEqual(link.when_said, "on Day 3")


class ThePick(ConfirmedMemoryTest):
    """From the question (`add_which`) through the DM's pick to the keep. The keep here is the
    store's own call with the waiting row's words, as the card's keep makes it (#5398)."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.links = BackstoryLinks(self.db)
        self.mara = await self.add("Mara Vell", type="character")
        self.other_mara = await self.add("Mara Stone", type="character")
        self.town = await self.add("Bryn Shander", type="place")

    async def picked(self, when_said: str) -> Any:
        """'Mara was in Bryn Shander <when_said>', with Mara two names; the DM picks Mara Vell."""
        await self.links.add_which(
            GUILD_A, self.c,
            [NewWhich(self.town, False, "located_in", "Mara", (self.mara, self.other_mara),
                      f"Mara reached Bryn Shander {when_said}".strip(), when_said=when_said)],
        )  # fmt: skip
        (question,) = await self.links.which_waiting(GUILD_A, self.c)
        self.assertEqual(await self.links.pick_which(GUILD_A, self.c, question.id, self.mara), DONE)
        (waiting,) = await self.links.waiting(GUILD_A, self.c)
        return waiting

    async def keep(self, waiting: Any) -> Any:
        made = await self.memory.add_relation(
            GUILD_A, self.c, waiting.subject_id, waiting.predicate, waiting.object_id,
            source="dm", confidence=1.0, status="confirmed", when_words=waiting.when_said,
        )  # fmt: skip
        return made.value[0]

    async def test_a_picked_visit_keeps_its_words_and_day_3_is_a_said_day(self) -> None:
        waiting = await self.picked("on Day 3")
        self.assertEqual((waiting.subject_id, waiting.when_said), (self.mara, "on Day 3"))
        kept = await self.keep(waiting)
        self.assertEqual(
            (kept.when_words, kept.when_from, kept.when_earliest),
            ("on Day 3", "said", minute_of(3)),
        )

    async def test_a_pick_with_no_words_stays_no_time_said(self) -> None:
        kept = await self.keep(await self.picked(""))
        self.assertEqual((kept.when_words, kept.when_from, kept.when_earliest), ("", "", None))
