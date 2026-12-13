"""Visit times for the DM's date tools (#5469 slice 4b): each confirmed visit's label, the names it
may be asked by, its game day by the card's own rule (one known day, else the story's words, never
a guess), and the one visit order. Invented names; the store test needs Postgres."""

from __future__ import annotations

import dataclasses
import unittest
from types import SimpleNamespace
from typing import Any

from dmbot.memory import visit_times as vt
from dmbot.memory.lookup import LookupCache
from dmbot.memory.models import CONFIRMED
from dmbot.timebot.calendar import minute_of
from tests.test_memory_store import DM, GUILD_A, ConfirmedMemoryTest
from tests.test_visit_order import BRYN, MARA, S1, S2, TARGOS, day, named, said, seen, visit


def entry(name: str, kind: str, status: str = CONFIRMED) -> SimpleNamespace:
    return SimpleNamespace(name=name, type=kind, status=status)


def lookup(guarded: frozenset[str] = frozenset(), **others: tuple[str, ...]) -> Any:
    """A stand-in for the campaign's DM lookup: the three entries, and any other names by entry (a
    name starting with "?" is still proposed)."""
    entities = {
        MARA: entry("Mara Vell", "character"),
        BRYN: entry("Bryn Shander", "place"),
        TARGOS: entry("Targos", "place"),
    }
    names = [
        SimpleNamespace(entity_id=eid, text=text.lstrip("?"), confirmed=not text.startswith("?"))
        for eid, texts in others.items()
        for text in texts
    ]
    return SimpleNamespace(entities=entities, names=names, guarded=guarded)


def one(r: Any, **others: tuple[str, ...]) -> vt.VisitTime:
    (got,) = vt.build([r], {}, lookup(frozenset(), **others))
    return got


class TheDay(unittest.TestCase):
    def test_one_known_day_is_that_day(self) -> None:
        got = one(visit("1", BRYN, S1, **said(12, "on Day 12")))
        self.assertEqual(
            (got.label, got.day, got.about, got.words),
            ("Mara Vell was in Bryn Shander", 12, False, ""),
        )

    def test_worked_out_from_words_is_about(self) -> None:
        got = one(visit("1", BRYN, S1, **{**said(10, "two days ago"), "when_from": "worked_out"}))
        self.assertEqual((got.day, got.about), (10, True))

    def test_seen_is_the_minute_the_table_saw_it(self) -> None:
        got = one(visit("1", BRYN, S1, **seen(minute_of(7, 15))))
        self.assertEqual((got.day, got.about), (7, False))

    def test_a_span_of_days_has_no_day_only_its_words(self) -> None:
        first, _ = day(3)
        _, last = day(5)
        r = visit("1", BRYN, S1, when_words="early this tenday", when_from="said",
                  when_earliest=first, when_latest=last)  # fmt: skip
        self.assertEqual(
            (one(r).day, one(r).words, one(r).about), (None, "early this tenday", False)
        )

    def test_a_named_time_keeps_the_story_words(self) -> None:
        got = one(visit("1", BRYN, S1, **named("on the 2nd day of summer")))
        self.assertEqual((got.day, got.words), (None, "on the 2nd day of summer"))

    def test_no_time_at_all_is_none_and_no_words(self) -> None:
        got = one(visit("1", BRYN, S1))
        self.assertEqual((got.day, got.words, got.about), (None, "", False))


class TheNames(unittest.TestCase):
    def test_every_confirmed_name_of_mover_and_place(self) -> None:
        got = one(visit("1", BRYN, S1), **{MARA: ("Bel", "?Mar"), BRYN: ("Bryn",)})
        self.assertEqual(got.names, {"mara vell", "bel", "bryn shander", "bryn"})

    def test_not_a_visit_a_gone_or_a_proposed_entry_is_left_out(self) -> None:
        home = dataclasses.replace(visit("1", BRYN, S1), detail="lives in")
        gone = dataclasses.replace(visit("2", BRYN, S1), object_id="e" * 32)
        names = lookup()
        names.entities[TARGOS] = entry("Targos", "place", "proposed")
        self.assertEqual(vt.build([home, gone, visit("3", TARGOS, S1)], {}, names), [])

    def test_a_hidden_visit_is_marked_and_two_alike_stay_two(self) -> None:
        a = vt.build([visit("1", BRYN, S1, secret=True), visit("2", BRYN, S1)], {}, lookup())
        self.assertEqual([v.hidden for v in a], [True, False])
        self.assertEqual(
            len(set(vt.build([visit("1", BRYN, S1), visit("2", BRYN, S2)], {}, lookup()))), 2
        )

    def test_a_players_lookup_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            vt.build([visit("1", BRYN, S1)], {}, lookup(guarded=frozenset({"Targos"})))


class TheOrder(unittest.TestCase):
    def test_later_is_the_one_visit_order(self) -> None:
        a = one(visit("1", TARGOS, S1))
        b = one(visit("2", BRYN, S2))
        self.assertEqual((vt.later(a, b), vt.later(b, a)), (-1, 1))

    def test_lines_order_two_visits_of_one_session(self) -> None:
        a, b = visit("1", TARGOS, S1), visit("2", BRYN, S1)
        x, y = vt.build([a, b], {a.id: 4, b.id: 9}, lookup())
        self.assertEqual(vt.later(x, y), -1)
        x, y = vt.build([a, b], {}, lookup())
        self.assertEqual(vt.later(x, y), 0)  # (nothing orders them: never a guess)


class FromTheStore(ConfirmedMemoryTest):
    async def test_the_dms_visits_secret_ones_too_with_other_names(self) -> None:
        mara = await self.add("Mara Vell", type="character", role="npc")
        bryn = await self.add("Bryn Shander", type="place")
        targos = await self.add("Targos", type="place")
        await self.memory.add_alias(
            GUILD_A, self.c, bryn, "Bryn", kind="nickname", source="dm", status="confirmed"
        )
        await self.relate(mara, "located_in", bryn, status="confirmed", detail="was last seen in",
                          from_session_at=S1)  # fmt: skip
        await self.relate(mara, "located_in", targos, status="confirmed",
                          detail="was last seen in", from_session_at=S2, secret=True)  # fmt: skip
        await self.relate(targos, "located_in", bryn, status="confirmed", detail="is in")
        names = await LookupCache(self.memory).get(GUILD_A, self.c)
        got = await self.memory.dm_visit_times(GUILD_A, self.c, names)
        self.assertEqual(
            sorted(v.label for v in got),
            ["Mara Vell was in Bryn Shander", "Mara Vell was in Targos"],
        )
        (at_bryn,) = [v for v in got if v.place_id == bryn]
        self.assertIn("bryn", at_bryn.names)
        self.assertFalse(at_bryn.hidden)
        (at_targos,) = [v for v in got if v.place_id == targos]
        self.assertTrue(at_targos.hidden)
        self.assertEqual(vt.later(at_targos, at_bryn), 1)  # (by session: neither has a time)

    async def test_a_told_day_is_read_from_what_was_kept(self) -> None:
        mara = await self.add("Mara Vell", type="character", role="npc")
        cairn = await self.add("Caer-Konig", type="place")
        async with self.memory._write(GUILD_A, self.c, "dm") as w:  # (the learned time's writer)
            await self.memory.add_relation_in(
                w, mara, "located_in", cairn, confidence=1.0, status="confirmed",
                detail="was last seen in", from_session_at=S1,
                learned_game_time=minute_of(10, 12), when_words="on Day 2",
            )  # fmt: skip
        names = await LookupCache(self.memory).get(GUILD_A, self.c)
        (got,) = await self.memory.dm_visit_times(GUILD_A, self.c, names)
        self.assertEqual((got.day, got.about, got.words), (2, False, ""))

    async def test_another_campaigns_visits_are_never_read(self) -> None:
        other = (await self.campaigns.create(GUILD_A, "Other Table", DM)).id
        mara = await self.add("Mara Vell", type="character", role="npc", campaign=other)
        bryn = await self.add("Bryn Shander", type="place", campaign=other)
        await self.memory.add_relation(
            GUILD_A, other, mara, "located_in", bryn, source="dm", confidence=1.0,
            status="confirmed", detail="was last seen in", from_session_at=S1,
        )  # fmt: skip
        mine = await LookupCache(self.memory).get(GUILD_A, self.c)
        self.assertEqual(await self.memory.dm_visit_times(GUILD_A, self.c, mine), [])
        theirs = await LookupCache(self.memory).get(GUILD_A, other)
        self.assertEqual(len(await self.memory.dm_visit_times(GUILD_A, other, theirs)), 1)

    async def test_nothing_kept_is_an_empty_list(self) -> None:
        names = await LookupCache(self.memory).get(GUILD_A, self.c)
        self.assertEqual(await self.memory.dm_visit_times(GUILD_A, self.c, names), [])
