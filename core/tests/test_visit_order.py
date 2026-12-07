"""Fact times slice 4, the order (#5404; fact_times.md 2.4a, 2.5 and 7): visits ordered by when
they happened, then by where they sit in the same named time, then by when they were learned, and
`resettle` replaying a mover's visits. Invented names. The pure order needs nothing; the store test
needs Postgres."""

from __future__ import annotations

import dataclasses
import unittest
from typing import Any

from dmbot.memory import whereabouts as wb
from dmbot.memory.models import CONFIRMED, Relation
from dmbot.timebot import named_times
from dmbot.timebot.calendar import minute_of
from tests.test_memory_store import GUILD_A, ConfirmedMemoryTest

MARA, BRYN, TARGOS, CAIRN = "a" * 32, "b" * 32, "c" * 32, "d" * 32
S1, S2, S3 = 1_000, 2_000, 3_000  # (sessions, in the order they were played)
NO_LINES: Any = {}.get


def day(n: int) -> tuple[int, int]:
    return minute_of(n), minute_of(n) + 24 * 60 - 1


def visit(rid: str, place: str, session: int | None, **when: Any) -> Relation:
    base = Relation(
        rid * 32, MARA, "located_in", place, "was last seen in", 1.0, CONFIRMED, "dm", (),
        session, None, None, None, False, session or 1,
    )  # fmt: skip
    return dataclasses.replace(base, **when)


def said(n: int, words: str) -> dict[str, Any]:
    first, last = day(n)
    return {"when_words": words, "when_from": "said", "when_earliest": first, "when_latest": last}


def seen(minute: int) -> dict[str, Any]:
    return {
        "when_from": "seen", "when_earliest": minute, "when_latest": minute,
        "learned_game_time": minute,
    }  # fmt: skip


def named(words: str) -> dict[str, Any]:
    got = named_times.read(words)
    assert got is not None, words
    return {"when_words": words, "when_from": "said", "when_in": got.to_json()}


class TheOrder(unittest.TestCase):
    def test_an_old_visit_learned_late_is_never_the_newest(self) -> None:
        """Seen in Targos on Day 5; then, on Day 10, "she was in Bryn Shander on Day 2"."""
        targos = visit("1", TARGOS, S1, **seen(minute_of(5, 12)))
        bryn = visit("2", BRYN, S2, learned_game_time=minute_of(10, 12), **said(2, "on Day 2"))
        self.assertEqual(wb.visit_order(bryn, targos, NO_LINES), -1)
        self.assertEqual(wb.visit_order(targos, bryn, NO_LINES), 1)

    def test_seen_against_two_days_ago(self) -> None:
        here = visit("1", TARGOS, S1, **seen(minute_of(10, 12)))
        first, last = day(8)
        told = visit(
            "2", BRYN, S1, when_words="two days ago", when_from="worked_out",
            when_earliest=first, when_latest=last, learned_game_time=minute_of(10, 12),
        )  # fmt: skip
        self.assertEqual(wb.visit_order(here, told, NO_LINES), 1)

    def test_spans_that_overlap_fall_through_to_the_learned_order(self) -> None:
        a = visit("1", TARGOS, S1, **said(8, "on Day 8"))
        b = visit("2", BRYN, S2, **said(8, "on Day 8"))
        self.assertEqual(wb.visit_order(b, a, NO_LINES), 1)  # (S2 after S1)

    def test_two_days_of_one_summer_learned_in_one_session(self) -> None:
        second = visit("1", TARGOS, S1, **named("the 2nd day of summer"))
        third = visit("2", BRYN, S1, **named("the 3rd day of summer"))
        self.assertEqual(wb.visit_order(third, second, NO_LINES), 1)

    def test_two_days_of_summer_learned_40_game_days_apart_are_not_ordered(self) -> None:
        second = visit("1", TARGOS, S1, learned_game_time=minute_of(1),
                       **named("the 2nd day of summer"))  # fmt: skip
        third = visit("2", BRYN, S2, learned_game_time=minute_of(41),
                      **named("the 3rd day of summer"))  # fmt: skip
        self.assertIsNone(wb.visit_order(third, second, NO_LINES))  # (rule 4: told, not placed)

    def test_the_full_moon_against_the_new_moon_with_nothing_tying_them(self) -> None:
        full = visit("1", TARGOS, S1, **named("during the full moon"))
        new = visit("2", BRYN, S1, **named("at the new moon"))
        self.assertIsNone(wb.visit_order(full, new, NO_LINES))

    def test_no_time_words_is_exactly_the_learned_order(self) -> None:
        lines = {"1" * 32: 3, "2" * 32: 7}.get
        for a, b in (
            (visit("1", TARGOS, S1), visit("2", BRYN, S2)),
            (visit("1", TARGOS, S1), visit("2", BRYN, S1)),
            (visit("1", TARGOS, None), visit("2", BRYN, S1)),
        ):
            with self.subTest(a=a.from_session_at, b=b.from_session_at):
                self.assertEqual(wb.visit_order(a, b, lines), wb._visit_cmp(a, b, lines))

    def test_a_told_visit_nothing_places_never_ends_the_last_seen_one(self) -> None:
        """Rule 4: "she was in Targos last week", with no clock, moves nobody."""
        here = visit("1", TARGOS, S1)
        told = visit("2", BRYN, S2, when_words="last week")
        settled = wb._settle_visit(
            told, "character", [here], by_hand=False, now=S2, relation=None, line_of=NO_LINES
        )
        self.assertEqual(settled.ends, {})  # (Targos stays where she was last seen)
        self.assertEqual(settled.new_changes["detail"], "was in")  # (the told one is history)


class TheReplay(unittest.TestCase):
    def test_a_late_day_2_visit_is_put_back_in_its_place(self) -> None:
        """As #4571 stored it, Bryn Shander (told on Day 10, "on Day 2") made Targos (seen on Day 5)
        history. The replay puts Targos back as the last seen, and Bryn Shander in history."""
        targos = visit("1", TARGOS, S1, to_session_at=S2, detail="was in", **seen(minute_of(5, 12)))
        bryn = visit("2", BRYN, S2, learned_game_time=minute_of(10, 12), **said(2, "on Day 2"))
        changes = wb.replay_visits([targos, bryn], "character", relation=None, line_of=NO_LINES)
        self.assertEqual(changes[targos.id], wb.reopened("was in"))
        self.assertEqual(changes[bryn.id]["detail"], "was in")
        self.assertIsNotNone(changes[bryn.id]["to_session_at"])

    def test_the_order_that_stands_changes_nothing(self) -> None:
        old = visit("1", TARGOS, S1, to_session_at=S2, detail="was in")
        new = visit("2", BRYN, S2)
        self.assertEqual(
            wb.replay_visits([old, new], "character", relation=None, line_of=NO_LINES), {}
        )


class TheStore(ConfirmedMemoryTest):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.mara = await self.add("Mara", type="character")
        self.targos = await self.add("Targos", type="place")
        self.bryn = await self.add("Bryn Shander", type="place")

    async def keep(self, campaign: str, mara: str, place: str, session: int, learned: int,
                   words: str = "") -> Any:  # fmt: skip
        async with self.memory._write(GUILD_A, campaign, "dm") as w:
            got, _ = await self.memory.add_relation_in(
                w, mara, "located_in", place, confidence=1.0, status="confirmed",
                from_session_at=session, learned_game_time=learned, when_words=words,
            )  # fmt: skip
        return got

    async def places(self, campaign: str) -> dict[str, bool]:
        return {
            r.object_id: r.to_session_at is None
            for r in await self.memory.relations(GUILD_A, campaign, include_secret=True)
            if r.predicate == "located_in"
        }

    async def test_a_late_day_2_visit_keeps_the_last_seen_place(self) -> None:
        await self.keep(self.c, self.mara, self.targos, S1, minute_of(5, 12))
        await self.keep(self.c, self.mara, self.bryn, S2, minute_of(10, 12), "on Day 2")
        self.assertEqual(await self.places(self.c), {self.targos: True, self.bryn: False})

    async def test_another_campaigns_rows_are_left_alone(self) -> None:
        other = (await self.campaigns.create(GUILD_A, "Elsewhere", 7)).id
        o_mara = await self.add("Mara", type="character", campaign=other)
        o_targos = await self.add("Targos", type="place", campaign=other)
        await self.keep(other, o_mara, o_targos, S1, minute_of(5, 12))
        before = await self.places(other)
        await self.keep(self.c, self.mara, self.targos, S1, minute_of(5, 12))
        await self.keep(self.c, self.mara, self.bryn, S2, minute_of(10, 12), "on Day 2")
        self.assertEqual(await self.places(other), before)
