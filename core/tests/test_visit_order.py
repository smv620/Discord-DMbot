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

    def test_a_time_the_dm_set_is_never_held_back_as_told(self) -> None:
        """Rule 4 holds a told visit back when nothing places it. A visit the DM gave "not known"
        keeps its words but `when_from` is "dm": it is not told, so the learned order decides
        (fact_times.md 2.7)."""
        seen_here = visit("1", TARGOS, S1, **seen(minute_of(5, 12)))
        told = visit(
            "2", BRYN, S2, when_words="a while back", learned_game_time=minute_of(10, 12),
            when_from="said",
        )  # fmt: skip
        self.assertIsNone(wb.visit_order(told, seen_here, NO_LINES))  # (rule 4)
        by_dm = dataclasses.replace(told, when_from="dm")
        self.assertEqual(wb.visit_order(by_dm, seen_here, NO_LINES), 1)  # (the learned order)

    def test_a_dm_day_that_overlaps_falls_to_the_learned_order_not_rule_4(self) -> None:
        here = visit("1", TARGOS, S1, **seen(minute_of(10, 12)))
        first = day(10)[0]
        by_dm = visit(
            "2", BRYN, S2, when_words="a while back", when_from="dm", when_earliest=first,
            when_latest=minute_of(10, 14), learned_game_time=minute_of(10, 14),
        )  # fmt: skip
        self.assertEqual(wb.visit_order(by_dm, here, NO_LINES), 1)

    def test_seen_against_two_days_ago(self) -> None:
        here = visit("1", TARGOS, S1, **seen(minute_of(10, 12)))
        first, last = day(8)
        told = visit(
            "2", BRYN, S1, when_words="two days ago", when_from="worked_out",
            when_earliest=first, when_latest=last, learned_game_time=minute_of(10, 12),
        )  # fmt: skip
        self.assertEqual(wb.visit_order(here, told, NO_LINES), 1)

    def test_spans_that_overlap_fall_through_to_the_learned_order(self) -> None:
        """Two visits with no time words, learned on Days 8 and 9: each happened no later than it
        was learned, so the spans overlap and the learned order decides (rule 3)."""
        a = visit("1", TARGOS, S1, learned_game_time=minute_of(8, 12))
        b = visit("2", BRYN, S2, learned_game_time=minute_of(9, 12))
        self.assertEqual(wb.visit_order(b, a, NO_LINES), 1)  # (S2 after S1)

    def test_a_told_visit_overlapping_a_seen_one_is_not_put_by_when_learned(self) -> None:
        """Rule 3 is only between seen or untold visits: "two or three days ago" told later never
        moves her back past what the table saw on Day 10 (rule 4)."""
        here = visit("1", TARGOS, S1, **seen(minute_of(10, 12)))
        told = visit(
            "2", BRYN, S2, when_words="two or three days ago", when_from="worked_out",
            when_earliest=minute_of(8), when_latest=minute_of(11, 23),
        )  # fmt: skip
        self.assertIsNone(wb.visit_order(told, here, NO_LINES))

    def test_its_own_time_puts_a_told_visit_after_one_learned_earlier(self) -> None:
        untold = visit("1", TARGOS, S1, learned_game_time=minute_of(10, 12))
        later = visit("2", BRYN, S2, learned_game_time=minute_of(12, 18), **said(12, "on Day 12"))
        earlier = visit("3", CAIRN, S2, learned_game_time=minute_of(12, 18), **said(2, "on Day 2"))
        self.assertEqual(wb.visit_order(later, untold, NO_LINES), 1)
        self.assertIsNone(wb.visit_order(earlier, untold, NO_LINES))

    def test_the_dms_own_place_is_never_ranked_as_an_upload(self) -> None:
        """Rule 6 is for an upload's visit; the DM's by-hand row (no session, source dm) is not."""
        session = visit("1", TARGOS, S1, learned_game_time=minute_of(5))
        by_hand = dataclasses.replace(visit("2", BRYN, None), created_at=S3)
        upload = dataclasses.replace(by_hand, source="background")
        self.assertEqual(wb.visit_order(by_hand, session, NO_LINES), 1)  # (#4571: kept later)
        self.assertEqual(wb.visit_order(upload, session, NO_LINES), -1)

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

    def test_two_told_visits_nothing_orders_are_both_history(self) -> None:
        first = visit("1", TARGOS, S1, when_words="last week")
        second = visit("2", BRYN, S2, when_words="once, long ago")
        settled = wb._settle_visit(
            second, "character", [first], by_hand=False, now=S2, relation=None, line_of=NO_LINES
        )
        self.assertIn(first.id, settled.ends)
        self.assertEqual(settled.new_changes["detail"], "was in")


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

    def test_what_the_order_did_not_make_stays(self) -> None:
        """A "was in" said as the past (no end) and an end the DM set (present word kept) are
        never replayed: only the order's own ends are."""
        said_past = visit("1", TARGOS, S3, detail="was in", **said(9, "on Day 9"))
        dm_ended = visit("2", CAIRN, S2, to_session_at=S3, **said(8, "on Day 8"))
        live = visit("3", BRYN, S1, **said(5, "on Day 5"))
        changes = wb.replay_visits(
            [said_past, dm_ended, live], "character", relation=None, line_of=NO_LINES
        )
        self.assertNotIn(said_past.id, changes)
        self.assertNotIn(dm_ended.id, changes)

    def test_a_secret_later_visit_never_ends_a_visible_one(self) -> None:
        shown = visit("1", TARGOS, S1, **seen(minute_of(5, 12)))
        secret = visit("2", BRYN, S2, secret=True, **seen(minute_of(9, 12)))
        changes = wb.replay_visits([shown, secret], "character", relation=None, line_of=NO_LINES)
        self.assertNotIn(shown.id, changes)  # (rule 7: the players' view never changes)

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
        self.cairn = await self.add("Kelvin's Cairn", type="place")

    async def keep(
        self, campaign: str, mara: str, place: str, session: int, learned: int, **when: Any
    ) -> Any:
        async with self.memory._write(GUILD_A, campaign, "dm") as w:
            got, _ = await self.memory.add_relation_in(
                w, mara, "located_in", place, confidence=1.0, status="confirmed",
                from_session_at=session, learned_game_time=learned, **when,
            )  # fmt: skip
        return got

    async def places(self, campaign: str) -> dict[str, bool]:
        return {
            r.object_id: r.to_session_at is None
            for r in await self.memory.relations(GUILD_A, campaign, include_secret=True)
            if r.predicate == "located_in"
        }

    async def old_state(self, campaign: str, mara: str, seen_at: str, told_at: str) -> None:
        """As #4571 left it: the table saw Mara in one place on Day 5; a later session told "on
        Day 2" of another and, ordered only by when it was learned, made the first history."""
        first = await self.keep(campaign, mara, seen_at, S1, minute_of(5, 12), when_from="seen")
        told = await self.keep(
            campaign, mara, told_at, S2, minute_of(10, 12), when_words="on Day 2"
        )
        async with self.db.guild(GUILD_A) as conn:  # (the old order, written as it was stored)
            await conn.execute(
                "UPDATE memory_relations SET to_session_at = %s, detail = 'was in'"
                " WHERE guild_id = %s AND id = %s",
                (S2, GUILD_A, first.id),
            )
            await conn.execute(
                "UPDATE memory_relations SET to_session_at = NULL, detail = 'was last seen in'"
                " WHERE guild_id = %s AND id = %s",
                (GUILD_A, told.id),
            )

    async def test_a_late_day_2_visit_never_becomes_the_newest(self) -> None:
        await self.keep(self.c, self.mara, self.targos, S1, minute_of(5, 12), when_from="seen")
        await self.keep(self.c, self.mara, self.bryn, S2, minute_of(10, 12), when_words="on Day 2")
        self.assertEqual(await self.places(self.c), {self.targos: True, self.bryn: False})

    async def test_resettle_puts_an_old_order_right_on_the_next_keep(self) -> None:
        await self.old_state(self.c, self.mara, self.targos, self.bryn)
        self.assertEqual(await self.places(self.c), {self.targos: False, self.bryn: True})
        await self.keep(self.c, self.mara, self.cairn, S1, minute_of(3, 12), when_words="on Day 3")
        got = await self.places(self.c)
        self.assertEqual((got[self.targos], got[self.bryn]), (True, False))

    async def test_another_campaigns_rows_are_left_alone(self) -> None:
        other = (await self.campaigns.create(GUILD_A, "Elsewhere", 7)).id
        o_mara = await self.add("Mara", type="character", campaign=other)
        o_targos = await self.add("Targos", type="place", campaign=other)
        o_bryn = await self.add("Bryn Shander", type="place", campaign=other)
        await self.old_state(other, o_mara, o_targos, o_bryn)
        before = await self.places(other)
        await self.old_state(self.c, self.mara, self.targos, self.bryn)
        await self.keep(self.c, self.mara, self.cairn, S1, minute_of(3, 12), when_words="on Day 3")
        self.assertEqual(await self.places(other), before)
