"""📅 Change when on Discord (#5407, fact_times.md 2.7): the button on a kept visit's page (the DM's
only), the small menu, the day form, and what each answer does. Invented names. The menu tests
need Postgres (they skip without it); the reading of the box is pure."""

from __future__ import annotations

import dataclasses
import unittest
from typing import Any

from dmbot.memory import visit_when as vw
from dmbot.memory.lookup import LookupCache
from dmbot.memory.models import CONFIRMED, Relation
from dmbot.timebot import named_times
from dmbot.timebot.calendar import Calendar, minute_of
from dmbot.ui import connection_edit, visit_when
from dmbot.ui import names as ui
from tests import test_memory_names as base

GUILD, DM, MANAGER, PLAYER = base.GUILD, base.DM, base.MANAGER, base.PLAYER
S1, S2 = 1_000, 2_000
LEARNED = minute_of(10, 12)


def visit(**kw: Any) -> Relation:
    base = Relation(
        "a" * 32, "m" * 32, "located_in", "p" * 32, "was last seen in", 1.0, CONFIRMED, "dm", (),
        500, None, None, None, False, 500,
    )  # fmt: skip
    return dataclasses.replace(base, **kw)


class Reading(unittest.TestCase):
    def test_a_bare_number_is_a_day(self) -> None:
        self.assertEqual(visit_when.day_from_text("12", Calendar(), LEARNED), 12)

    def test_day_n_and_spaces(self) -> None:
        self.assertEqual(visit_when.day_from_text("  Day   3 ", Calendar(), LEARNED), 3)

    def test_a_count_back_needs_the_learned_time(self) -> None:
        self.assertEqual(visit_when.day_from_text("two days ago", Calendar(), LEARNED), 8)
        self.assertIsNone(visit_when.day_from_text("two days ago", Calendar(), None))

    def test_a_day_after_learning_is_still_read_so_the_store_can_say_why(self) -> None:
        self.assertEqual(visit_when.day_from_text("Day 40", Calendar(), LEARNED), 40)

    def test_what_is_not_a_day_is_none(self) -> None:
        for text in ("", "   ", "long ago", "sometime in spring", "Day 3 or Day 4", "0"):
            with self.subTest(text):
                self.assertIsNone(visit_when.day_from_text(text, Calendar(), LEARNED))

    def test_not_known_says_so_not_the_old_words(self) -> None:
        got = visit_when.when_now(visit(when_from="dm", when_words="a while back"), Calendar())
        self.assertEqual(got, "not known (you set it)")

    def test_the_different_choice_is_named_for_the_season_or_the_moon(self) -> None:
        summer = named_times.read("the 2nd day of summer")
        moon = named_times.read("under the full moon")
        assert summer is not None and moon is not None
        self.assertEqual(
            visit_when.named_choice(visit(when_in=summer.to_json())), "A different summer"
        )
        self.assertEqual(visit_when.named_choice(visit(when_in=moon.to_json())), "A different moon")
        self.assertEqual(visit_when.named_choice(visit()), "")

    def test_a_split_off_time_is_not_offered_again(self) -> None:
        summer = named_times.read("the 2nd day of summer")
        assert summer is not None
        apart = dataclasses.replace(summer, apart=True)
        self.assertEqual(visit_when.named_choice(visit(when_in=apart.to_json())), "")

    def test_only_a_kept_visit_of_something_that_moves(self) -> None:
        self.assertTrue(visit_when.is_visit(visit(), "character"))
        self.assertTrue(visit_when.is_visit(visit(detail="was in"), "character"))
        self.assertFalse(visit_when.is_visit(visit(detail="lives in"), "character"))
        self.assertFalse(visit_when.is_visit(visit(), "item"))
        self.assertFalse(visit_when.is_visit(visit(status="proposed"), "character"))
        self.assertFalse(visit_when.is_visit(visit(predicate="knows"), "character"))


class TheMenu(base.NamesTest):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.bot.lookup = LookupCache(self.memory)
        self.mara = await ui.save_name(self.memory, self.campaign, "Mara", "character", [], [])
        self.targos = await ui.save_name(self.memory, self.campaign, "Targos", "place", [], [])
        self.bryn = await ui.save_name(self.memory, self.campaign, "Bryn Shander", "place", [], [])

    async def keep(self, place: str, session: int, learned: int, **when: Any) -> Any:
        async with self.memory._write(GUILD, self.campaign.id, "dm") as w:
            got, _ = await self.memory.add_relation_in(
                w, self.mara.id, "located_in", place, confidence=1.0, status="confirmed",
                from_session_at=session, learned_game_time=learned, **when,
            )  # fmt: skip
        self.bot.lookup.mark_all_stale()  # type: ignore[union-attr]
        return got

    async def page(self, relation_id: str, who: int = DM) -> Any:
        found = await connection_edit._find(
            self.it(who), self.campaign.id, self.mara.id, relation_id
        )
        return (
            connection_edit.OneConnection(self.campaign.id, self.mara.id, found) if found else None
        )

    async def menu(self, relation_id: str) -> Any:
        it = self.it()
        await visit_when.show(it, self.campaign.id, self.mara.id, relation_id)
        return it.response.edited[0]

    async def live(self) -> set[str]:
        return {
            r.object_id
            for r in await self.memory.relations(GUILD, self.campaign.id, include_secret=True)
            if r.predicate == "located_in" and r.to_session_at is None
        }

    async def test_the_button_is_on_a_visits_page_for_the_dm_only(self) -> None:
        told = await self.keep(self.bryn.id, S1, LEARNED, when_words="a while back")
        dm_page = await self.page(told.id)
        self.assertIn(visit_when.BUTTON, [getattr(c, "label", "") for c in dm_page.children])
        for who in (MANAGER, PLAYER):
            other = await self.page(told.id, who)
            if other is not None:  # (a page only some may open: never with the button)
                self.assertNotIn(
                    visit_when.BUTTON, [getattr(c, "label", "") for c in other.children]
                )

    async def test_no_button_on_a_connection_that_is_not_a_visit(self) -> None:
        async with self.memory._write(GUILD, self.campaign.id, "dm") as w:
            lives, _ = await self.memory.add_relation_in(
                w, self.mara.id, "located_in", self.targos.id, detail="lives in", confidence=1.0,
                status="confirmed",
            )  # fmt: skip
        page = await self.page(lives.id)
        self.assertNotIn(visit_when.BUTTON, [getattr(c, "label", "") for c in page.children])

    async def test_the_menu_offers_a_day_learned_and_not_known(self) -> None:
        told = await self.keep(self.bryn.id, S1, LEARNED, when_words="a while back")
        text, view = await self.menu(told.id)
        self.assertIn("When was Mara in Bryn Shander?", text)
        self.assertIn("“a while back”", text)
        self.assertEqual(
            [o.label for o in view.pick.options], ["A day…", "When it came up", "Not known"]
        )

    async def test_with_no_learned_time_as_learned_is_not_offered(self) -> None:
        async with self.memory._write(GUILD, self.campaign.id, "dm") as w:
            got, _ = await self.memory.add_relation_in(
                w, self.mara.id, "located_in", self.bryn.id, confidence=1.0, status="confirmed",
                from_session_at=S1, when_words="a while back",
            )  # fmt: skip
        _, view = await self.menu(got.id)
        self.assertNotIn("When it came up", [o.label for o in view.pick.options])

    async def test_a_summer_offers_a_different_summer(self) -> None:
        summer = named_times.read("the 2nd day of summer")
        assert summer is not None
        told = await self.keep(
            self.bryn.id, S1, LEARNED, when_words="the 2nd day of summer", when_in=summer.to_json()
        )
        _, view = await self.menu(told.id)
        self.assertIn("A different summer", [o.label for o in view.pick.options])

    async def test_not_known_changes_the_order_and_says_where_they_were_last_known(self) -> None:
        await self.keep(self.targos.id, S1, minute_of(5, 12), when_from="seen")
        told = await self.keep(self.bryn.id, S2, LEARNED, when_words="a while back")
        self.assertEqual(await self.live(), {self.targos.id})
        _, view = await self.menu(told.id)
        view.pick._values = [vw.UNKNOWN]
        it = self.it()
        await view._picked(it)
        self.assertEqual(await self.live(), {self.bryn.id})
        text, _ = it.response.edited[-1]
        self.assertIn("Changed.", text)
        self.assertIn("Last known in **Bryn Shander**.", text)

    async def test_the_day_form_sets_the_day(self) -> None:
        await self.keep(self.targos.id, S1, minute_of(5, 12), when_from="seen")
        told = await self.keep(self.bryn.id, S2, LEARNED, when_words="a while back")
        _, view = await self.menu(told.id)
        form = visit_when.DayForm(view)
        form.text._value = "Day 8"
        await form.on_submit(self.it())
        self.assertEqual(await self.live(), {self.bryn.id})
        row = await self.memory.relation(GUILD, self.campaign.id, told.id)
        assert row is not None
        self.assertEqual((row.when_from, row.when_earliest), ("dm", minute_of(8)))

    async def test_a_day_after_learning_says_why_and_changes_nothing(self) -> None:
        told = await self.keep(self.bryn.id, S1, LEARNED, when_words="a while back")
        _, view = await self.menu(told.id)
        form = visit_when.DayForm(view)
        form.text._value = "Day 11"
        it = self.it()
        await form.on_submit(it)
        text, _ = it.response.edited[-1]
        self.assertIn("That day is after the table heard about it. Pick Day 10 or earlier.", text)
        self.assertEqual(await self.memory.relation(GUILD, self.campaign.id, told.id), told)

    async def test_words_it_cannot_read_are_told_and_change_nothing(self) -> None:
        told = await self.keep(self.bryn.id, S1, LEARNED, when_words="a while back")
        _, view = await self.menu(told.id)
        form = visit_when.DayForm(view)
        form.text._value = "sometime in spring"
        it = self.it()
        await form.on_submit(it)
        self.assertIn("I couldn't read that", it.response.sent[0][0])
        self.assertEqual(await self.memory.relation(GUILD, self.campaign.id, told.id), told)

    async def test_a_player_pressing_it_changes_nothing(self) -> None:
        told = await self.keep(self.bryn.id, S1, LEARNED, when_words="a while back")
        _, view = await self.menu(told.id)
        it = self.it(PLAYER)
        await view.save(it, vw.VisitWhen(vw.UNKNOWN))
        it.followup.send.assert_awaited()  # (told no, by the campaign check or ours)
        self.assertEqual(await self.memory.relation(GUILD, self.campaign.id, told.id), told)
