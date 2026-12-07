"""The reader uses the DM's marks (#5423, fact_times slice 7b; docs/design/fact_times.md 2.4a and
2.5 rule 1): a told season time in a marked summer is a real game day when a visit is kept, and a
change of the marks re-dates the kept visits it places (`redate_named`), never the DM's own times.
Invented names; the store tests need Postgres."""

from __future__ import annotations

import unittest

from dmbot.memory.models import CONFIRMED, Relation
from dmbot.timebot import mark_phrases
from dmbot.timebot.calendar import Calendar, minute_of
from dmbot.timebot.clock import MINUTES_PER_DAY, Clock
from dmbot.timebot.marks import Mark
from dmbot.timebot.named_times import NamedTime
from dmbot.timebot.store import ClockStore
from dmbot.timebot.when_words import SAID, WORKED_OUT, read_when
from tests.test_memory_store import DM, GUILD_A, ConfirmedMemoryTest


def place(text: str) -> NamedTime:
    found = mark_phrases.find_mark(text)
    assert found is not None, text
    return found


SUMMER_10 = place("today is the 10th day of summer")
DAY_12 = minute_of(12, 12)  # (the table learned it at noon on Day 12, the day of the mark)


class TheWords(unittest.TestCase):
    """7a's pure rule, as the store now calls it: the marks are passed."""

    def test_a_mark_in_summer_makes_the_2nd_day_a_day_8_days_before(self) -> None:
        got = read_when("on the 2nd day of summer", DAY_12, Calendar(), [Mark(12, SUMMER_10)])
        self.assertEqual((got.when_from, got.earliest), (WORKED_OUT, minute_of(4)))

    def test_no_marks_leaves_it_words(self) -> None:
        got = read_when("on the 2nd day of summer", DAY_12, Calendar(), [])
        self.assertIsNone(got.earliest)
        self.assertTrue(got.when_in)

    def test_another_season_is_never_placed(self) -> None:
        got = read_when("on the 2nd day of winter", DAY_12, Calendar(), [Mark(12, SUMMER_10)])
        self.assertIsNone(got.earliest)


class Redating(ConfirmedMemoryTest):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.clocks = ClockStore(self.db, clock=lambda: self.now)
        await self.clocks.change(
            GUILD_A, self.c, DM, lambda _c: Clock((12 - 1) * MINUTES_PER_DAY, 0)
        )
        self.mara = await self.add("Mara Vell", type="character", role="npc")
        self.bryn = await self.add("Bryn Shander", type="place")
        self.targos = await self.add("Targos", type="place")

    async def told(self, place_id: str, words: str) -> Relation:
        async with self.memory._write(GUILD_A, self.c, "dm") as w:
            relation, _ = await self.memory.add_relation_in(
                w, self.mara, "located_in", place_id, confidence=1.0, status=CONFIRMED,
                detail="was last seen in", learned_game_time=DAY_12, when_words=words,
            )  # fmt: skip
        return relation

    async def current(self, relation_id: str) -> Relation:
        found = await self.memory.relation(GUILD_A, self.c, relation_id)
        assert found is not None
        return found

    async def test_a_visit_kept_after_the_mark_is_a_day(self) -> None:
        await self.clocks.set_mark(GUILD_A, self.c, DM, SUMMER_10)
        kept = await self.told(self.bryn, "on the 2nd day of summer")
        self.assertEqual((kept.when_from, kept.when_earliest), (WORKED_OUT, minute_of(4)))

    async def test_a_mark_set_later_redates_it_and_clearing_takes_it_back(self) -> None:
        kept = await self.told(self.bryn, "on the 2nd day of summer")
        self.assertEqual((kept.when_from, kept.when_earliest), (SAID, None))
        await self.clocks.set_mark(GUILD_A, self.c, DM, SUMMER_10)
        self.assertEqual(await self.memory.redate_named(GUILD_A, self.c), 1)
        now = await self.current(kept.id)
        self.assertEqual(
            (now.when_from, now.when_earliest, now.from_game_time),
            (WORKED_OUT, minute_of(4), minute_of(4)),  # (the as-of reading sees it, 2.2)
        )
        self.assertEqual(await self.memory.redate_named(GUILD_A, self.c), 0)  # (again: no change)
        await self.clocks.clear_mark(GUILD_A, self.c, DM, Mark(12, SUMMER_10).key)
        self.assertEqual(await self.memory.redate_named(GUILD_A, self.c), 1)
        back = await self.current(kept.id)
        self.assertEqual(
            (back.when_from, back.when_earliest, back.from_game_time), (SAID, None, None)
        )
        self.assertTrue(back.when_in)  # (still the 2nd day of summer, in words)

    async def test_the_dms_own_time_and_a_seen_one_are_never_moved(self) -> None:
        for who in ("dm", "seen"):  # (as 📅 Change when leaves it, #5407, and as the table saw)
            with self.subTest(when_from=who):
                kept = await self.told(self.bryn, "on the 2nd day of summer")
                async with self.db.guild(GUILD_A) as conn:
                    await conn.execute(
                        "UPDATE memory_relations SET when_from = %s WHERE id = %s",
                        (who, kept.id),
                    )
                await self.clocks.set_mark(GUILD_A, self.c, DM, SUMMER_10)
                self.assertEqual(await self.memory.redate_named(GUILD_A, self.c), 0)
                now = await self.current(kept.id)
                self.assertEqual((now.when_from, now.when_earliest), (who, None))

    async def test_a_redated_visit_is_put_in_order(self) -> None:
        """Targos was told for the 5th day of summer, Bryn for the 2nd: once a mark places both,
        Targos is the newer (2.5 rule 1), whatever order they were kept in."""
        targos = await self.told(self.targos, "on the 5th day of summer")
        bryn = await self.told(self.bryn, "on the 2nd day of summer")
        await self.clocks.set_mark(GUILD_A, self.c, DM, SUMMER_10)
        await self.memory.redate_named(GUILD_A, self.c)
        visits = [await self.current(targos.id), await self.current(bryn.id)]
        live = [v.object_id for v in visits if v.to_session_at is None]
        self.assertEqual(live, [self.targos])
        self.assertEqual(
            [v.when_earliest for v in visits], [minute_of(7), minute_of(4)]
        )  # (the 5th and the 2nd day of summer, by the mark on the 10th, Day 12)
