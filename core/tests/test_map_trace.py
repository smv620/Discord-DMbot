"""A road the DM traces on a map (#5530, MapBot layers slice 5b): the line is the DM's own
(`source = dm`), one per road per map, taken back by one Undo, never touched by a later read, and
measuring follows it ("along the road") for the DM and, on a shown map and a known road, for a
player. Invented names. The first class needs nothing; the rest need Postgres."""

from __future__ import annotations

import unittest
from typing import Any

import psycopg

from dmbot.maps import measure, measure_phrase
from dmbot.maps import measure_words as words
from dmbot.maps import store as map_store
from tests.test_map_measure import a_map
from tests.test_map_pins import PinsBase
from tests.test_map_store import GUILD_A

BENT = [0.2, 0.5, 0.5, 0.1, 0.8, 0.5]  # (Targos up to a pass and down to Bryn Shander)


class TheSums(unittest.TestCase):
    def test_the_whole_line_is_measured_as_drawn(self) -> None:
        m = a_map(width=1000, height=800, per_px=0.1)
        self.assertAlmostEqual(measure.trace_length(m, BENT) or 0, 87.7, places=1)
        self.assertAlmostEqual(measure.trace_length(m, [0.0, 0.0, 1.0, 0.0]) or 0, 100.0)

    def test_no_scale_or_no_size_gives_no_number(self) -> None:
        self.assertIsNone(measure.trace_length(a_map(per_px=None), BENT))
        self.assertIsNone(measure.trace_length(a_map(width=None), BENT))
        self.assertIsNone(measure.trace_length(a_map(), [0.1, 0.1]))

    def test_the_most_detailed_map_with_a_scale_answers(self) -> None:
        region = a_map(id="r", kind="region")
        battle = a_map(id="b", kind="battle", per_px=0.01)
        traces = [
            measure.Trace("r", "road", "a", "b", tuple(BENT)),
            measure.Trace("b", "road", "b", "a", tuple(BENT)),  # (the road runs both ways)
        ]
        got = measure.along_a_road([region, battle], traces, "a", "b")
        assert got is not None
        self.assertEqual(got[0].id, "b")
        self.assertIsNone(measure.along_a_road([region], traces[1:], "a", "b"))
        self.assertIsNone(measure.along_a_road([a_map(per_px=None)], traces, "a", "c"))

    def test_the_answer_says_along_the_road_and_still_says_about(self) -> None:
        m = a_map(width=1000, height=800)
        said = measure.answer(
            "far", [m], [], ("a", "Targos"), ("b", "Bryn Shander"), dm=True,
            traces=[measure.Trace("m1", "road", "a", "b", tuple(BENT))],
        )  # fmt: skip
        self.assertEqual(
            said,
            "About 88 miles from Targos to Bryn Shander along the road, on the Icewind Dale map.",
        )
        self.assertNotIn("straight", said)
        short = measure.answer(
            "far", [m], [], ("a", "Targos"), ("b", "Bryn Shander"), dm=True,
            traces=[measure.Trace("m1", "road", "a", "b", (0.5, 0.5, 0.5001, 0.5))],
        )  # fmt: skip
        self.assertEqual(
            short, words.at_most_along("a mile", "Targos", "Bryn Shander", "Icewind Dale")
        )


class Traced(PinsBase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.bryn = await self.place("Bryn Shander")
        await self.record()  # (Targos and Bryn Shander pinned, a scale of 0.1 a pixel read)
        made = await self.memory.add_relation(
            GUILD_A, self.one.id, self.targos, "route_to", self.bryn, source="dm",
            confidence=1.0, status="confirmed",
        )  # fmt: skip
        self.road: str = made.value[0].id

    def points(self, flat: list[float]) -> list[tuple[float, float]]:
        return list(zip(flat[0::2], flat[1::2], strict=True))

    async def trace_rows(self) -> list[dict[str, Any]]:
        return [f for f in await self.features() if f["shape"] == "path"]

    async def trace(self, flat: list[float] = BENT) -> Any:
        return await self.maps.set_trace(
            GUILD_A, self.one.id, self.map_id, self.road, self.points(flat)
        )

    async def ask(self, question: str, *, dm: bool) -> Any:
        asked = measure_phrase.read(question)
        assert asked is not None
        return await self.maps.measure(GUILD_A, self.one.id, asked, dm=dm)


class TheDMsTrace(Traced):
    async def test_a_trace_is_the_dms_and_undo_takes_it_off(self) -> None:
        made = await self.trace()
        (row,) = await self.trace_rows()
        self.assertEqual(
            (row["source"], row["status"], row["relation_id"], row["points"]),
            ("dm", "confirmed", self.road, BENT),
        )
        self.assertEqual(row["label"], "Bryn Shander to Targos")
        assert made.batch is not None
        await self.memory.undo(GUILD_A, self.one.id, made.batch, source="dm")
        self.assertEqual(await self.trace_rows(), [])

    async def test_a_second_trace_replaces_the_line_and_undo_puts_the_first_back(self) -> None:
        await self.trace()
        again = await self.trace([0.2, 0.5, 0.8, 0.5])
        (row,) = await self.trace_rows()  # (one row for the road on this map)
        self.assertEqual(row["points"], [0.2, 0.5, 0.8, 0.5])
        assert again.batch is not None
        await self.memory.undo(GUILD_A, self.one.id, again.batch, source="dm")
        (back,) = await self.trace_rows()
        self.assertEqual(back["points"], BENT)

    async def test_the_database_keeps_one_dm_trace_per_road_per_map(self) -> None:
        await self.trace()
        async with self.db.guild(GUILD_A) as conn:
            with self.assertRaises(psycopg.errors.UniqueViolation):
                await conn.execute(
                    "INSERT INTO map_features (guild_id, campaign_id, id, map_id, shape, points,"
                    " relation_id, label, status, source, created_at) SELECT guild_id,"
                    " campaign_id, md5(random()::text), map_id, 'path', points, relation_id, '',"
                    " 'confirmed', 'dm', created_at FROM map_features WHERE shape = 'path'"
                )

    async def test_a_read_after_the_trace_leaves_it_alone(self) -> None:
        await self.trace()
        await self.record()
        (row,) = await self.trace_rows()
        self.assertEqual((row["points"], row["source"]), (BENT, "dm"))

    async def test_clearing_takes_it_off_and_undo_puts_it_back(self) -> None:
        await self.trace()
        cleared = await self.maps.clear_trace(GUILD_A, self.one.id, self.map_id, self.road)
        self.assertEqual(await self.trace_rows(), [])
        assert cleared.batch is not None
        await self.memory.undo(GUILD_A, self.one.id, cleared.batch, source="dm")
        (row,) = await self.trace_rows()
        self.assertEqual(row["points"], BENT)

    async def test_it_is_refused_for_each_wrong_road_map_or_line(self) -> None:
        far = await self.place("Luskan")
        unpinned = (
            (
                await self.memory.add_relation(
                    GUILD_A,
                    self.one.id,
                    far,
                    "route_to",
                    await self.place("Dougan's Hole"),
                    source="dm",
                    confidence=1.0,
                    status="confirmed",
                )
            )
            .value[0]
            .id
        )
        waiting = (
            (
                await self.memory.add_relation(
                    GUILD_A,
                    self.one.id,
                    self.targos,
                    "route_to",
                    far,
                    source="dm",
                    confidence=0.5,
                    status="proposed",
                )
            )
            .value[0]
            .id
        )
        for road, why in (
            ("0" * 32, map_store.NO_ROAD),  # (no such road)
            (unpinned, map_store.NO_ROAD),  # (neither end has a pin on this map)
            (waiting, map_store.NO_ROAD),  # (not a kept road)
        ):
            with self.assertRaises(map_store.MapError, msg=road) as caught:
                await self.maps.set_trace(
                    GUILD_A, self.one.id, self.map_id, road, self.points(BENT)
                )
            self.assertEqual(str(caught.exception), why)
        for flat, why in (
            ([0.2, 0.5], map_store.TOO_FEW),
            ([0.2, 0.5, 1.5, 0.5], map_store.BAD),
            ([0.0, 0.0] * (map_store.TRACE_MAX_POINTS + 1), map_store.BAD),
        ):
            with self.assertRaises(map_store.MapError) as caught:
                await self.maps.set_trace(
                    GUILD_A, self.one.id, self.map_id, self.road, self.points(flat)
                )
            self.assertEqual(str(caught.exception), why)
        self.assertEqual(await self.trace_rows(), [])

    async def test_a_map_still_waiting_for_the_dms_yes_takes_no_trace(self) -> None:
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute(
                "UPDATE campaign_maps SET use_ok = NULL, use_by = NULL, use_at = NULL"
                " WHERE id = %s",
                (self.map_id,),
            )
        with self.assertRaises(map_store.MapError) as caught:
            await self.trace()
        self.assertEqual(str(caught.exception), map_store.NOT_YET)


class MeasuringAlongIt(Traced):
    async def test_the_dm_gets_a_length_along_the_road_instead_of_a_straight_line(self) -> None:
        before = await self.ask("how far is Targos from Bryn Shander?", dm=True)
        self.assertIn("in a straight line", before)
        await self.trace()
        said = await self.ask("how far is Targos from Bryn Shander?", dm=True)
        self.assertRegex(said, r"^About \d+ miles from .* along the road, on ")
        self.assertNotIn("straight", said)
        self.assertEqual(
            await self.ask("how far is Bryn Shander from Targos?", dm=True),
            said.replace("from Targos to Bryn Shander", "from Bryn Shander to Targos"),
        )

    async def test_a_stated_length_still_beats_a_traced_road(self) -> None:
        await self.trace()
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute(
                "UPDATE memory_relations SET length_words = 'two days by cart',"
                " length_from = 'dm' WHERE id = %s",
                (self.road,),
            )
        self.assertIsNone(await self.ask("how far is Targos from Bryn Shander?", dm=True))

    async def test_a_road_that_has_ended_is_inert_but_its_trace_stays(self) -> None:
        await self.trace()
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute(
                "UPDATE memory_relations SET to_session_at = 1 WHERE id = %s", (self.road,)
            )
        said = await self.ask("how far is Targos from Bryn Shander?", dm=True)
        self.assertIn("in a straight line", said)
        self.assertEqual(len(await self.trace_rows()), 1)  # (never silently deleted)

    async def test_no_scale_gives_no_number(self) -> None:
        await self.trace()
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute(
                "UPDATE campaign_maps SET scale_value = NULL, scale_unit = NULL,"
                " scale_from = NULL WHERE id = %s",
                (self.map_id,),
            )
        said = await self.ask("how far is Targos from Bryn Shander?", dm=True)
        self.assertNotIn("miles", said)
        self.assertNotIn("along the road", said)

    async def test_a_player_gets_it_only_on_a_shown_map_and_not_for_a_hidden_place(self) -> None:
        await self.trace()
        await self.memory.add_entity(
            GUILD_A, self.one.id, name="Pcwyn Testhand", type="character",
            role="player_character", played_by=4243, status="confirmed", source="dm",
        )  # fmt: skip
        hidden = await self.ask("how far is Targos from Bryn Shander?", dm=False)
        self.assertNotIn("along the road", hidden)  # (a DM-only map: no hint of it)
        await self.maps.set_audience(GUILD_A, self.one.id, self.map_id, "table")
        shown = await self.ask("how far is Targos from Bryn Shander?", dm=False)
        self.assertRegex(shown, r"^About \d+ miles from .* along the road, on ")
        await self.memory.set_hidden_from_players(
            GUILD_A, self.one.id, self.bryn, True, source="dm", dm_chose_secret=True
        )
        self.assertIs(
            await self.ask("how far is Targos from Bryn Shander?", dm=False), words.NOT_SHOWN
        )
