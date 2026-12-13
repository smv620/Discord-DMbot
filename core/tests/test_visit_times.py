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
from dmbot.timebot.calendar import minute_of
from tests.test_memory_store import GUILD_A, ConfirmedMemoryTest
from tests.test_visit_order import BRYN, MARA, S1, S2, TARGOS, day, named, said, seen, visit

KINDS = {MARA: "character", BRYN: "place", TARGOS: "place"}


def lookup(**others: tuple[str, ...]) -> Any:
    """A stand-in for the campaign's lookup: the three entries, and any other names by entry."""
    entities = {
        MARA: SimpleNamespace(name="Mara Vell"),
        BRYN: SimpleNamespace(name="Bryn Shander"),
        TARGOS: SimpleNamespace(name="Targos"),
    }
    names = [
        SimpleNamespace(entity_id=eid, text=text, person=False)
        for eid, texts in others.items()
        for text in texts
    ]
    names.append(SimpleNamespace(entity_id=MARA, text="Mara's player", person=True))
    return SimpleNamespace(entities=entities, names=names)


def one(r: Any, **others: tuple[str, ...]) -> vt.VisitTime:
    (got,) = vt.build([r], KINDS, {}, lookup(**others))
    return got


class TheDay(unittest.TestCase):
    def test_one_known_day_is_that_day(self) -> None:
        got = one(visit("1", BRYN, S1, **said(12, "on Day 12")))
        self.assertEqual(
            (got.label, got.day, got.about, got.words),
            ("Mara Vell was in Bryn Shander", 12, False, ""),
        )

    def test_worked_out_from_words_is_about(self) -> None:
        r = visit("1", BRYN, S1, **{**said(10, "two days ago"), "when_from": "worked_out"})
        self.assertEqual((one(r).day, one(r).about), (10, True))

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
    def test_every_name_of_mover_and_place_but_never_a_players(self) -> None:
        got = one(visit("1", BRYN, S1), **{MARA: ("Bel",), BRYN: ("Bryn",)})
        self.assertEqual(got.names, {"mara vell", "bel", "bryn shander", "bryn"})

    def test_not_a_visit_or_a_gone_entry_is_left_out(self) -> None:
        home = dataclasses.replace(visit("1", BRYN, S1), detail="lives in")
        gone = dataclasses.replace(visit("2", BRYN, S1), object_id="e" * 32)
        self.assertEqual(vt.build([home, gone], KINDS, {}, lookup()), [])


class TheOrder(unittest.TestCase):
    def test_later_is_the_one_visit_order(self) -> None:
        a = one(visit("1", TARGOS, S1))
        b = one(visit("2", BRYN, S2))
        self.assertEqual((vt.later(a, b), vt.later(b, a)), (-1, 1))

    def test_lines_order_two_visits_of_one_session(self) -> None:
        a, b = visit("1", TARGOS, S1), visit("2", BRYN, S1)
        x, y = vt.build([a, b], KINDS, {a.id: 4, b.id: 9}, lookup())
        self.assertEqual(vt.later(x, y), -1)
        x, y = vt.build([a, b], KINDS, {}, lookup())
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
        (at_targos,) = [v for v in got if v.place_id == targos]
        self.assertEqual(vt.later(at_targos, at_bryn), 1)

    async def test_nothing_kept_is_an_empty_list(self) -> None:
        names = await LookupCache(self.memory).get(GUILD_A, self.c)
        self.assertEqual(await self.memory.dm_visit_times(GUILD_A, self.c, names), [])
