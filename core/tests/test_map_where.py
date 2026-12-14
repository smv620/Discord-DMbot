""" "Where is Targos?" from the DM's area outlines on a map (#5536 6b, MapBot layers slice 6): the
most detailed map whose outlines give one holder answers, a stated "is in" beats the picture, and a
player hears only of a shown map, a shown place and a shown area. Invented names. The first two
classes need nothing; the rest need Postgres."""

from __future__ import annotations

import unittest
from typing import Any

from dmbot.maps import measure, measure_phrase
from dmbot.maps import measure_words as words
from dmbot.sidebar.map_answers import MapMeasuring
from tests.test_map_measure import Inner, a_map
from tests.test_map_pins import PinsBase
from tests.test_map_store import GUILD_A

BOX = (0.1, 0.4, 0.4, 0.4, 0.4, 0.6, 0.1, 0.6)  # (around Targos, pinned at 0.2, 0.5)
WIDE = (0.05, 0.05, 0.95, 0.05, 0.95, 0.95, 0.05, 0.95)


class TheSums(unittest.TestCase):
    def test_the_most_detailed_map_answers_and_the_next_one_when_it_cannot(self) -> None:
        region = a_map(id="r", kind="region", title="Icewind Dale")
        town = a_map(id="t", kind="settlement", title="Ten-Towns")
        pins = [measure.Pin("r", "a", 0.2, 0.5), measure.Pin("t", "a", 0.2, 0.5)]
        areas = [
            measure.Area("r", "dale", WIDE),
            measure.Area("t", "shore", BOX),
        ]
        names = {"dale": "the Dale", "shore": "Maer Dualdon's shore"}
        self.assertEqual(
            measure.where([region, town], pins, areas, ("a", "Targos"), names),
            "On the Ten-Towns map, Targos is inside Maer Dualdon's shore.",
        )
        self.assertEqual(
            measure.where([region, town], pins, areas[:1], ("a", "Targos"), names),
            "On the Icewind Dale map, Targos is inside the Dale.",
        )

    def test_an_outline_the_asker_may_not_know_is_as_no_outline(self) -> None:
        pins = [measure.Pin("m1", "a", 0.2, 0.5)]
        areas = [measure.Area("m1", "secret", BOX)]
        self.assertIsNone(measure.where([a_map()], pins, areas, ("a", "Targos"), {}))

    def test_no_pin_or_no_holder_gives_none(self) -> None:
        areas = [measure.Area("m1", "dale", BOX)]
        names = {"dale": "the Dale"}
        self.assertIsNone(measure.where([a_map()], [], areas, ("a", "Targos"), names))
        outside = [measure.Pin("m1", "a", 0.9, 0.9)]
        self.assertIsNone(measure.where([a_map()], outside, areas, ("a", "Targos"), names))

    def test_the_words_count_as_measured(self) -> None:
        said = words.inside("Targos", "Ten-Towns", "Icewind Dale")
        self.assertEqual(said, "On the Icewind Dale map, Targos is inside Ten-Towns.")
        self.assertTrue(words.measured(said))

    def test_the_phrase_is_read_only_behind_the_switch(self) -> None:
        self.assertIsNone(measure_phrase.read("where is Targos?"))
        self.assertEqual(
            measure_phrase.read("Where is Targos?", where=True),
            measure_phrase.Asked(measure_phrase.WHERE, "Targos", ""),
        )
        got = measure_phrase.read("hey DMbot, where's the Cairn", where=True)
        assert got is not None
        self.assertEqual((got.kind, got.a), (measure_phrase.WHERE, "the Cairn"))
        far = measure_phrase.read("how far is Targos from Bryn Shander?", where=True)
        assert far is not None
        self.assertEqual(far.kind, measure_phrase.FAR)  # (the two-place shapes are as before)


class TheLayer(unittest.IsolatedAsyncioTestCase):
    async def ask(self, *, where_on: bool) -> tuple[Inner, list[Any]]:
        inner, asked = Inner(), list[Any]()

        async def measured(_c: Any, got: Any, _dm: bool) -> str | None:
            asked.append(got)
            return "On the Icewind Dale map, Targos is inside Ten-Towns."

        layer = MapMeasuring(inner, measured, on=lambda: True, where_on=lambda: where_on)
        await layer.answer(None, "where is Targos?", asker_id=1, scene="")
        return inner, asked

    async def test_off_means_the_engine_as_before(self) -> None:
        inner, asked = await self.ask(where_on=False)
        self.assertEqual((inner.asked, asked), (["where is Targos?"], []))

    async def test_on_means_the_map_is_asked(self) -> None:
        inner, asked = await self.ask(where_on=True)
        self.assertEqual(inner.asked, [])
        self.assertEqual([(a.kind, a.a) for a in asked], [(measure_phrase.WHERE, "Targos")])


class Where(PinsBase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await self.record()  # (Targos pinned at 0.2, 0.5 on a DM-only map)
        self.towns = await self.place("Ten-Towns")
        pairs = list(zip(BOX[0::2], BOX[1::2], strict=True))
        await self.maps.set_area(GUILD_A, self.one.id, self.map_id, self.towns, pairs)

    async def ask(self, question: str = "where is Targos?", *, dm: bool) -> Any:
        asked = measure_phrase.read(question, where=True)
        assert asked is not None
        return await self.maps.measure(GUILD_A, self.one.id, asked, dm=dm)

    async def a_player(self) -> None:
        await self.memory.add_entity(
            GUILD_A, self.one.id, name="Pcwyn Testhand", type="character",
            role="player_character", played_by=4243, status="confirmed", source="dm",
        )  # fmt: skip

    async def test_the_dm_hears_what_the_outline_shows(self) -> None:
        said = await self.ask(dm=True)
        self.assertRegex(said, r"^On .*map, Targos is inside Ten-Towns\.$")
        self.assertTrue(words.measured(said))
        self.assertIsNone(await self.ask("where is Bryn Shander?", dm=True))  # (not kept)
        self.assertIsNone(await self.ask("where is he going?", dm=True))  # (not a place)

    async def test_a_stated_is_in_beats_the_picture(self) -> None:
        # (ruling (a): the story or the DM wins, and the usual answer gives it)
        await self.memory.add_relation(
            GUILD_A, self.one.id, self.targos, "located_in", self.towns, source="dm",
            confidence=1.0, status="confirmed",
        )  # fmt: skip
        self.assertIsNone(await self.ask(dm=True))

    async def test_a_proposed_is_in_does_not(self) -> None:
        # (ruling (b): a waiting "is in" is no statement)
        await self.memory.add_relation(
            GUILD_A, self.one.id, self.targos, "located_in", self.towns, source="extractor",
            confidence=0.5, status="proposed",
        )  # fmt: skip
        self.assertRegex(await self.ask(dm=True), r"Targos is inside Ten-Towns\.$")

    async def test_a_player_hears_it_only_from_a_shown_map(self) -> None:
        await self.a_player()
        self.assertIsNone(await self.ask(dm=False))  # (a DM-only map: no hint of it)
        await self.maps.set_audience(GUILD_A, self.one.id, self.map_id, "table")
        self.assertRegex(await self.ask(dm=False), r"Targos is inside Ten-Towns\.$")
        self.assertIsNone(await self.ask("where's the party now?", dm=False))  # (not a place)

    async def test_a_stated_is_in_the_players_know_beats_the_picture_for_them_too(self) -> None:
        await self.a_player()
        await self.maps.set_audience(GUILD_A, self.one.id, self.map_id, "table")
        await self.memory.add_relation(
            GUILD_A, self.one.id, self.targos, "located_in", self.towns, source="dm",
            confidence=1.0, status="confirmed",
        )  # fmt: skip
        self.assertIsNone(await self.ask(dm=False))

    async def test_a_hidden_area_is_as_no_outline_and_a_hidden_place_is_not_shown(self) -> None:
        await self.a_player()
        await self.maps.set_audience(GUILD_A, self.one.id, self.map_id, "table")
        await self.memory.set_hidden_from_players(
            GUILD_A, self.one.id, self.towns, True, source="dm", dm_chose_secret=True
        )
        self.assertIsNone(await self.ask(dm=False))
        self.assertRegex(await self.ask(dm=True), r"Targos is inside Ten-Towns\.$")
        await self.memory.set_hidden_from_players(
            GUILD_A, self.one.id, self.targos, True, source="dm", dm_chose_secret=True
        )
        self.assertIs(await self.ask(dm=False), words.NOT_SHOWN)
