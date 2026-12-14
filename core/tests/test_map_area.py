"""An area the DM draws on a map (#5535, MapBot layers slice 5c): the outline is the DM's own
(`source = dm`), one per area place per map, tied to the place and never to a layer fact, taken
back by one Undo, and never touched by a later read. Invented names. Needs Postgres."""

from __future__ import annotations

from typing import Any

import psycopg

from dmbot.maps import store as map_store
from tests.test_map_pins import PinsBase
from tests.test_map_store import GUILD_A

SQUARE = [0.2, 0.2, 0.6, 0.2, 0.6, 0.6, 0.2, 0.6]


class Outlined(PinsBase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.wood = await self.place("Kelvin's Wood")

    def points(self, flat: list[float]) -> list[tuple[float, float]]:
        return list(zip(flat[0::2], flat[1::2], strict=True))

    async def area_rows(self) -> list[dict[str, Any]]:
        return [f for f in await self.features() if f["shape"] == "area"]

    async def outline(self, flat: list[float] = SQUARE, place: str | None = None) -> Any:
        return await self.maps.set_area(
            GUILD_A, self.one.id, self.map_id, place or self.wood, self.points(flat)
        )


class TheDMsOutline(Outlined):
    async def test_an_outline_is_the_dms_and_undo_takes_it_off(self) -> None:
        made = await self.outline()
        (row,) = await self.area_rows()
        self.assertEqual(
            (row["source"], row["status"], row["place_id"], row["points"], row["fact_id"]),
            ("dm", "confirmed", self.wood, SQUARE, None),
        )
        self.assertEqual(row["label"], "Kelvin's Wood")
        assert made.batch is not None
        await self.memory.undo(GUILD_A, self.one.id, made.batch, source="dm")
        self.assertEqual(await self.area_rows(), [])

    async def test_a_second_outline_replaces_the_first_and_undo_puts_the_first_back(self) -> None:
        await self.outline()
        again = await self.outline([0.1, 0.1, 0.9, 0.1, 0.5, 0.9])
        (row,) = await self.area_rows()  # (one row for the place on this map)
        self.assertEqual(row["points"], [0.1, 0.1, 0.9, 0.1, 0.5, 0.9])
        assert again.batch is not None
        await self.memory.undo(GUILD_A, self.one.id, again.batch, source="dm")
        (back,) = await self.area_rows()
        self.assertEqual(back["points"], SQUARE)

    async def test_the_database_keeps_one_dm_outline_per_place_per_map(self) -> None:
        await self.outline()
        async with self.db.guild(GUILD_A) as conn:
            with self.assertRaises(psycopg.errors.UniqueViolation):
                await conn.execute(
                    "INSERT INTO map_features (guild_id, campaign_id, id, map_id, shape, points,"
                    " place_id, label, status, source, created_at) SELECT guild_id,"
                    " campaign_id, md5(random()::text), map_id, 'area', points, place_id, '',"
                    " 'confirmed', 'dm', created_at FROM map_features WHERE shape = 'area'"
                )

    async def test_an_area_that_carries_a_layer_fact_is_refused(self) -> None:
        # (5c never ties an outline to a fact; the table's own rule also forbids a place and a fact
        # at once, so no outline can carry one while it marks its place, Supervisor's ruling)
        await self.outline()
        async with self.db.guild(GUILD_A) as conn:
            with self.assertRaises(psycopg.errors.CheckViolation):
                await conn.execute(
                    "UPDATE map_features SET fact_id = 'f' || repeat('0', 31) WHERE shape = 'area'"
                )
        (row,) = await self.area_rows()
        self.assertIsNone(row["fact_id"])

    async def test_a_read_after_the_outline_leaves_it_alone(self) -> None:
        await self.outline()
        await self.record()
        (row,) = await self.area_rows()
        self.assertEqual((row["points"], row["source"]), (SQUARE, "dm"))

    async def test_clearing_takes_it_off_and_undo_puts_it_back(self) -> None:
        await self.outline()
        cleared = await self.maps.clear_area(GUILD_A, self.one.id, self.map_id, self.wood)
        self.assertEqual(await self.area_rows(), [])
        assert cleared.batch is not None
        await self.memory.undo(GUILD_A, self.one.id, cleared.batch, source="dm")
        (row,) = await self.area_rows()
        self.assertEqual(row["points"], SQUARE)

    async def test_clearing_where_there_is_no_outline_is_refused(self) -> None:
        with self.assertRaises(map_store.MapError) as caught:
            await self.maps.clear_area(GUILD_A, self.one.id, self.map_id, self.wood)
        self.assertEqual(str(caught.exception), map_store.NO_AREA)

    async def test_it_is_refused_for_each_wrong_place_map_or_outline(self) -> None:
        lake = await self.place("Lac Dinneshere")
        road = await self.place("The Eastway")
        waiting = await self.place("Easthaven", status="proposed")
        npc = (
            await self.memory.add_entity(
                GUILD_A, self.one.id, name="Pcwyn Testhand", type="character", source="dm"
            )
        ).value.id
        await self.memory.set_place_form(GUILD_A, self.one.id, lake, "water", source="dm")
        await self.memory.set_place_form(GUILD_A, self.one.id, road, "route", source="dm")
        for place, why in (
            ("0" * 32, map_store.NO_AREA),  # (no such place)
            (lake, map_store.NO_AREA),  # (water has no outline)
            (road, map_store.NO_AREA),  # (a road is a trace, not an area)
            (waiting, map_store.NO_AREA),  # (not a kept place)
            (npc, map_store.NO_AREA),  # (not a place at all)
        ):
            with self.assertRaises(map_store.MapError, msg=place) as caught:
                await self.outline(place=place)
            self.assertEqual(str(caught.exception), why)
        for flat, why in (
            ([0.2, 0.2, 0.6, 0.2], map_store.AREA_TOO_FEW),
            ([0.2, 0.2, 0.6, 0.2, 1.5, 0.6], map_store.BAD),
            ([0.0, 0.0] * (map_store.AREA_MAX_POINTS + 1), map_store.BAD),
        ):
            with self.assertRaises(map_store.MapError) as caught:
                await self.outline(flat)
            self.assertEqual(str(caught.exception), why)
        self.assertEqual(await self.area_rows(), [])

    async def test_a_map_still_waiting_for_the_dms_yes_takes_no_outline(self) -> None:
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute(
                "UPDATE campaign_maps SET use_ok = NULL, use_by = NULL, use_at = NULL"
                " WHERE id = %s",
                (self.map_id,),
            )
        with self.assertRaises(map_store.MapError) as caught:
            await self.outline()
        self.assertEqual(str(caught.exception), map_store.NOT_YET)

    async def test_the_cap_is_the_doors_cap(self) -> None:
        from dmbot.web import maps as web_maps

        self.assertEqual(web_maps.AREA_MAX, map_store.AREA_MAX_POINTS)


class IsolationAndPins(Outlined):
    async def test_a_place_of_another_campaign_is_refused(self) -> None:
        theirs = (
            await self.memory.add_entity(
                GUILD_A, self.two.id, name="Dougan's Wood", type="place", source="dm"
            )
        ).value.id
        with self.assertRaises(map_store.MapError) as caught:
            await self.outline(place=theirs)
        self.assertEqual(str(caught.exception), map_store.NO_AREA)
        self.assertEqual(await self.area_rows(), [])
