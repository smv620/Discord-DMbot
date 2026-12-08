"""📅 Change when on a kept visit (#5407, fact_times.md 2.7): `MemoryStore.set_visit_when` writes
the DM's word and puts the mover's visits in order again in the same change. Invented names. These
need Postgres (they skip without it); the pure rules are in test_visit_when.py."""

from __future__ import annotations

from typing import Any

from dmbot.memory import visit_when as vw
from dmbot.memory.models import MemoryRuleError
from dmbot.timebot import named_times
from dmbot.timebot.calendar import minute_of
from tests.test_memory_store import GUILD_A, ConfirmedMemoryTest

S1, S2 = 1_000, 2_000  # (sessions, in the order they were played)


class TheStore(ConfirmedMemoryTest):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.mara = await self.add("Mara", type="character")
        self.targos = await self.add("Targos", type="place")
        self.bryn = await self.add("Bryn Shander", type="place")

    async def keep(
        self, place: str, session: int, learned: int, *, campaign: str | None = None, **when: Any
    ) -> Any:
        async with self.memory._write(GUILD_A, campaign or self.c, "dm") as w:
            got, _ = await self.memory.add_relation_in(
                w, self.mara, "located_in", place, confidence=1.0, status="confirmed",
                from_session_at=session, learned_game_time=learned, **when,
            )  # fmt: skip
        return got

    async def live(self) -> set[str]:
        return {
            r.object_id
            for r in await self.memory.relations(GUILD_A, self.c, include_secret=True)
            if r.predicate == "located_in" and r.to_session_at is None
        }

    async def row(self, relation_id: str) -> Any:
        return await self.memory.relation(GUILD_A, self.c, relation_id)

    async def test_a_day_writes_dm_and_the_days_minutes(self) -> None:
        told = await self.keep(self.targos, S1, minute_of(10, 12), when_words="a while back")
        got = await self.memory.set_visit_when(
            GUILD_A, self.c, told.id, vw.VisitWhen(vw.DAY, 3), source="dm"
        )
        self.assertEqual(
            (got.value.when_from, got.value.when_earliest, got.value.when_latest),
            ("dm", minute_of(3), minute_of(4) - 1),
        )

    async def test_as_learned_and_not_known(self) -> None:
        learned = minute_of(10, 12)
        told = await self.keep(self.targos, S1, learned, when_words="in the spring")
        got = await self.memory.set_visit_when(
            GUILD_A, self.c, told.id, vw.VisitWhen(vw.LEARNED), source="dm"
        )
        self.assertEqual((got.value.when_earliest, got.value.when_latest), (learned, learned))
        got = await self.memory.set_visit_when(
            GUILD_A, self.c, told.id, vw.VisitWhen(vw.UNKNOWN), source="dm"
        )
        self.assertEqual(
            (
                got.value.when_from,
                got.value.when_earliest,
                got.value.when_latest,
                got.value.when_in,
            ),
            ("dm", None, None, ""),
        )
        self.assertEqual(got.value.when_words, "in the spring")  # (the card still says it)

    async def test_each_choice_sets_the_known_day_too(self) -> None:
        """`from_game_time` is the known day (2.2), so an as-of reading sees it (#5429)."""
        learned = minute_of(10, 12)
        told = await self.keep(self.targos, S1, learned, when_words="a while back")
        for choice, want in (
            (vw.VisitWhen(vw.DAY, 3), minute_of(3)),
            (vw.VisitWhen(vw.LEARNED), learned),
            (vw.VisitWhen(vw.UNKNOWN), None),
        ):
            got = await self.memory.set_visit_when(GUILD_A, self.c, told.id, choice, source="dm")
            self.assertEqual(got.value.from_game_time, want, choice)

    async def test_a_different_summer_keeps_the_day_just_set(self) -> None:
        """📅 Change when, "a different summer", keeps the known day that DAY wrote (#5429)."""
        named = named_times.read("the 2nd day of summer")
        assert named is not None
        told = await self.keep(
            self.targos, S1, minute_of(10, 12), when_words="the 2nd day of summer",
            when_from="said", when_in=named.to_json(),
        )  # fmt: skip
        got = await self.memory.set_visit_when(
            GUILD_A, self.c, told.id, vw.VisitWhen(vw.DAY, 3), source="dm"
        )
        self.assertEqual(got.value.from_game_time, minute_of(3))
        got = await self.memory.set_visit_when(
            GUILD_A, self.c, told.id, vw.VisitWhen(vw.APART), source="dm"
        )
        self.assertEqual(got.value.from_game_time, minute_of(3))
        self.assertTrue(named_times.NamedTime.from_json(got.value.when_in).apart)  # type: ignore[union-attr]

    async def test_a_day_after_learning_is_refused(self) -> None:
        told = await self.keep(self.targos, S1, minute_of(10, 12), when_words="on Day 2")
        with self.assertRaises(MemoryRuleError) as err:
            await self.memory.set_visit_when(
                GUILD_A, self.c, told.id, vw.VisitWhen(vw.DAY, 11), source="dm"
            )
        self.assertEqual(
            str(err.exception),
            "That day is after the table heard about it. Pick Day 10 or earlier.",
        )
        self.assertEqual(await self.row(told.id), told)  # (nothing written)

    async def test_only_the_dm(self) -> None:
        told = await self.keep(self.targos, S1, minute_of(10, 12), when_words="on Day 2")
        with self.assertRaises(MemoryRuleError):
            await self.memory.set_visit_when(
                GUILD_A, self.c, told.id, vw.VisitWhen(vw.DAY, 2), source="extractor"
            )

    async def test_another_campaigns_relation_is_refused(self) -> None:
        other = (await self.campaigns.create(GUILD_A, "Elsewhere", 7)).id
        o_mara = await self.add("Mara", type="character", campaign=other)
        o_town = await self.add("Targos", type="place", campaign=other)
        async with self.memory._write(GUILD_A, other, "dm") as w:
            theirs, _ = await self.memory.add_relation_in(
                w, o_mara, "located_in", o_town, confidence=1.0, status="confirmed",
                from_session_at=S1, learned_game_time=minute_of(5, 12), when_words="on Day 2",
            )  # fmt: skip
        with self.assertRaises(MemoryRuleError):
            await self.memory.set_visit_when(
                GUILD_A, self.c, theirs.id, vw.VisitWhen(vw.DAY, 2), source="dm"
            )

    async def test_what_is_not_a_visit_is_refused(self) -> None:
        async with self.memory._write(GUILD_A, self.c, "dm") as w:
            lives, _ = await self.memory.add_relation_in(
                w, self.mara, "located_in", self.targos, detail="lives in", confidence=1.0,
                status="confirmed", from_session_at=S1,
            )  # fmt: skip
        with self.assertRaises(MemoryRuleError):
            await self.memory.set_visit_when(
                GUILD_A, self.c, lives.id, vw.VisitWhen(vw.DAY, 2), source="dm"
            )

    async def test_the_dms_day_reorders_the_mover(self) -> None:
        """Seen in Targos on Day 5; told on Day 10 of Bryn Shander "a while back": nothing places
        the told one, so Targos stays. The DM says Bryn Shander was Day 8: it is the newest."""
        await self.keep(self.targos, S1, minute_of(5, 12), when_from="seen")
        told = await self.keep(self.bryn, S2, minute_of(10, 12), when_words="a while back")
        self.assertEqual(await self.live(), {self.targos})
        await self.memory.set_visit_when(
            GUILD_A, self.c, told.id, vw.VisitWhen(vw.DAY, 8), source="dm"
        )
        self.assertEqual(await self.live(), {self.bryn})
        await self.memory.set_visit_when(
            GUILD_A, self.c, told.id, vw.VisitWhen(vw.DAY, 2), source="dm"
        )
        self.assertEqual(await self.live(), {self.targos})  # (an old visit is history again)

    async def test_not_known_makes_a_told_visit_the_last_known_when_learned_last(self) -> None:
        await self.keep(self.targos, S1, minute_of(5, 12), when_from="seen")
        told = await self.keep(self.bryn, S2, minute_of(10, 12), when_words="a while back")
        self.assertEqual(await self.live(), {self.targos})  # (rule 4: nothing places it)
        await self.memory.set_visit_when(
            GUILD_A, self.c, told.id, vw.VisitWhen(vw.UNKNOWN), source="dm"
        )
        self.assertEqual(await self.live(), {self.bryn})

    async def test_a_different_summer_stops_two_summers_being_ordered(self) -> None:
        early = named_times.read("the 5th day of summer")
        late = named_times.read("the 2nd day of summer")
        assert early is not None and late is not None
        await self.keep(
            self.targos, S1, minute_of(5, 12), when_words="the 5th day of summer",
            when_from="said", when_in=early.to_json(),
        )  # fmt: skip
        second = await self.keep(
            self.bryn, S1, minute_of(6, 12), when_words="the 2nd day of summer",
            when_from="said", when_in=late.to_json(),
        )  # fmt: skip
        # (the same summer: the 2nd day is before the 5th, so Targos is the newest)
        self.assertEqual(await self.live(), {self.targos})
        got = await self.memory.set_visit_when(
            GUILD_A, self.c, second.id, vw.VisitWhen(vw.APART), source="dm"
        )
        self.assertTrue(named_times.NamedTime.from_json(got.value.when_in).apart)  # type: ignore[union-attr]
        # (another summer: nothing orders them by the season, so the later learned is the newest)
        self.assertEqual(await self.live(), {self.bryn})

    async def test_undo_takes_back_the_change_and_the_replay_together(self) -> None:
        await self.keep(self.targos, S1, minute_of(5, 12), when_from="seen")
        told = await self.keep(self.bryn, S2, minute_of(10, 12), when_words="a while back")
        written = await self.memory.set_visit_when(
            GUILD_A, self.c, told.id, vw.VisitWhen(vw.DAY, 8), source="dm"
        )
        self.assertEqual(await self.live(), {self.bryn})
        assert written.batch is not None
        await self.memory.undo(GUILD_A, self.c, written.batch)
        self.assertEqual(await self.live(), {self.targos})
        row = await self.row(told.id)
        self.assertEqual((row.when_from, row.when_earliest), ("", None))

    async def test_the_cards_undo_takes_back_the_change_and_the_replay(self) -> None:
        """The button on the card is `undo_connection`, not the generic undo: it must accept a
        Change when batch, put the moved visits back, and not make the visit the newest."""
        await self.keep(self.targos, S1, minute_of(5, 12), when_from="seen")
        told = await self.keep(self.bryn, S2, minute_of(10, 12), when_words="a while back")
        written = await self.memory.set_visit_when(
            GUILD_A, self.c, told.id, vw.VisitWhen(vw.DAY, 8), source="dm"
        )
        self.assertEqual(await self.live(), {self.bryn})
        assert written.batch is not None
        await self.memory.undo_connection(GUILD_A, self.c, written.batch, within=600, secrets=True)
        self.assertEqual(await self.live(), {self.targos})
        self.assertEqual(await self.row(told.id), told)

    async def test_the_cards_undo_is_refused_for_a_player_on_a_secret_visit(self) -> None:
        told = await self.keep(self.bryn, S2, minute_of(10, 12), when_words="a while back")
        written = await self.memory.set_visit_when(
            GUILD_A, self.c, told.id, vw.VisitWhen(vw.UNKNOWN), source="dm"
        )
        assert written.batch is not None
        # (a visit that is secret is not even mentioned to someone who may not see secrets)
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute(
                "UPDATE memory_changes SET after = after || '{\"secret\": true}'::jsonb"
                " WHERE guild_id = %s AND batch = %s",
                (GUILD_A, written.batch),
            )
        with self.assertRaises(MemoryRuleError):
            await self.memory.undo_connection(
                GUILD_A, self.c, written.batch, within=600, secrets=False
            )

    async def test_a_secret_visit_never_ends_a_visible_one(self) -> None:
        await self.keep(self.targos, S1, minute_of(5, 12), when_from="seen")
        secret = await self.keep(
            self.bryn, S2, minute_of(10, 12), when_words="a while back", secret=True
        )
        await self.memory.set_visit_when(
            GUILD_A, self.c, secret.id, vw.VisitWhen(vw.DAY, 8), source="dm"
        )
        self.assertIn(self.targos, await self.live())  # (the visible visit is still true)
