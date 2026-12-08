"""One rule for when a waiting visit happened (#5431): `place_words.happened_of` is what Discord's
card (`ClaimStore.visit_times`) and the website's (`web/waiting_visits`) both use, with the DM's
marks, so the two never say different things; and a hidden visit a mark re-dates changes nothing
the players see (rule 7). Invented names; the store tests need Postgres."""

from __future__ import annotations

import unittest
from typing import Any

from dmbot.memory import place_words as pw
from dmbot.memory.claims import ClaimStore
from dmbot.memory.models import CONFIRMED, Relation
from dmbot.timebot import mark_phrases
from dmbot.timebot.calendar import Calendar, minute_of
from dmbot.timebot.clock import MINUTES_PER_DAY, Clock
from dmbot.timebot.marks import Mark, marks_to_json
from dmbot.timebot.named_times import NamedTime
from dmbot.timebot.store import ClockStore
from dmbot.web import waiting_visits
from tests.test_memory_claims import EVERYONE, said
from tests.test_memory_store import DM, GUILD_A, ConfirmedMemoryTest


def place(text: str) -> NamedTime:
    found = mark_phrases.find_mark(text)
    assert found is not None, text
    return found


SUMMER_10 = place("today is the 10th day of summer")
MARKS = [Mark(12, SUMMER_10)]  # (Day 12 is the 10th day of summer)
DAY_12 = minute_of(12, 12)
SECOND = "on the 2nd day of summer"
VISIT = {"subject": "Mira Voss", "relationship": "went to", "object": "Far Hall", "details": ""}


class TheRule(unittest.TestCase):
    def test_a_day_said(self) -> None:
        self.assertEqual(
            pw.happened_of("on Day 3", False, DAY_12, Calendar()), pw.Happened(pw.SAID, "Day 3")
        )

    def test_a_marked_summer_works_the_day_out(self) -> None:
        self.assertEqual(
            pw.happened_of(SECOND, False, DAY_12, Calendar(), MARKS),
            pw.Happened(pw.WORKED_OUT, "Day 4"),
        )

    def test_without_a_mark_the_story_words(self) -> None:
        self.assertEqual(
            pw.happened_of(SECOND, False, DAY_12, Calendar()), pw.Happened(pw.NAMED, SECOND)
        )

    def test_a_day_the_calendar_cannot_word_is_none_never_an_empty_day(self) -> None:
        """Discord's card used to say "on ****" here; now both cards keep the day parts out."""

        class Broken(Calendar):
            def words(self, minute: int, **_: Any) -> str:
                raise ValueError("gone")

        self.assertIsNone(pw.happened_of("on Day 3", False, DAY_12, Broken()))

    def test_seen_or_no_words_has_none(self) -> None:
        self.assertIsNone(pw.happened_of(SECOND, True, DAY_12, Calendar(), MARKS))
        self.assertIsNone(pw.happened_of("", False, DAY_12, Calendar(), MARKS))
        self.assertIsNone(pw.happened_of("long ago", False, DAY_12, Calendar(), MARKS))


class TheWebsite(unittest.TestCase):
    def ask(self, marks: str) -> str:
        page: dict[str, Any] = {"claims": [{"id": "k1", **VISIT, "at": 1_700_000_000}]}
        found = {
            "calendar": {"marks": marks},
            "claims": [{"id": "k1", "said": SECOND, "seen": False, "learned": DAY_12}],
        }
        waiting_visits.attach(page, found)
        return str(page["claims"][0].get("question", ""))

    def test_the_website_words_it_as_the_rule_says(self) -> None:
        for marks, happened in (
            ("", pw.happened_of(SECOND, False, DAY_12, Calendar())),
            (marks_to_json(MARKS), pw.happened_of(SECOND, False, DAY_12, Calendar(), MARKS)),
        ):
            with self.subTest(marked=bool(marks)):
                card = pw.visit_card(
                    "Mira Voss", "Far Hall", "", "session of 14 Nov", words=SECOND,
                    learned="Day 12", happened=happened,
                )  # fmt: skip
                self.assertEqual(self.ask(marks), card.removeprefix("🗺️ ").replace("**", ""))

    def test_a_learned_minute_is_used_as_discord_uses_it(self) -> None:
        page: dict[str, Any] = {"claims": [{"id": "k1", **VISIT, "at": 1_700_000_000}]}
        found = {"claims": [{"id": "k1", "said": "two days ago", "seen": False, "learned": DAY_12}]}
        waiting_visits.attach(page, found)
        self.assertIn("about Day 10", page["claims"][0]["question"])

    def test_a_marks_value_that_no_longer_reads_is_no_marks(self) -> None:
        self.assertIn(SECOND, self.ask("not json"))


class BothCards(ConfirmedMemoryTest):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.clocks = ClockStore(self.db, clock=lambda: self.now)
        await self.clocks.change(GUILD_A, self.c, DM, lambda _c: Clock(11 * MINUTES_PER_DAY, 0))
        self.claims = ClaimStore(self.memory)
        self.mara = await self.add("Mira Voss", type="character", role="npc")
        self.hall = await self.add("Far Hall", type="place")
        self.inn = await self.add("Red Inn", type="place")

    async def test_discords_card_says_what_the_rule_says_with_and_without_a_mark(self) -> None:
        await self.claims.propose(
            GUILD_A, self.c, [said("Mira Voss", "went to", "Far Hall", "dm_said", "1")],
            {"1": 7}, opted_in={7}, prompt_version="p", model="m", session_started_at=500,
        )  # fmt: skip
        (waiting,) = await self.claims.waiting(GUILD_A, self.c, opted_in=EVERYONE)
        async with self.db.guild(GUILD_A) as conn:
            await conn.execute(
                "UPDATE memory_claims SET when_said = %s, learned_game_time = %s WHERE id = %s",
                (SECOND, DAY_12, waiting.id),
            )
        (waiting,) = await self.claims.waiting(GUILD_A, self.c, opted_in=EVERYONE)
        before = await self.claims.visit_times(GUILD_A, self.c, [waiting])
        self.assertEqual(before[waiting.id][1], pw.happened_of(SECOND, False, DAY_12, Calendar()))
        await self.clocks.set_mark(GUILD_A, self.c, DM, SUMMER_10)
        after = await self.claims.visit_times(GUILD_A, self.c, [waiting])
        self.assertEqual(after[waiting.id][1], pw.Happened(pw.WORKED_OUT, "Day 4"))

    async def visit(self, place_id: str, words: str, *, secret: bool) -> Relation:
        async with self.memory._write(GUILD_A, self.c, "dm") as w:
            relation, _ = await self.memory.add_relation_in(
                w, self.mara, "located_in", place_id, confidence=1.0, status=CONFIRMED,
                detail="was last seen in", learned_game_time=DAY_12, when_words=words,
                secret=secret,
            )  # fmt: skip
        return relation

    async def test_a_hidden_visit_redated_newer_never_changes_what_players_see(self) -> None:
        shown = await self.visit(self.hall, SECOND, secret=False)
        await self.visit(self.inn, "on the 5th day of summer", secret=True)

        async def players() -> list[tuple[str, Any]]:
            seen = await self.memory.relations(GUILD_A, self.c, include_secret=False)
            return sorted((r.object_id, r.to_session_at) for r in seen if r.subject_id == self.mara)

        before = await players()
        await self.clocks.set_mark(GUILD_A, self.c, DM, SUMMER_10)
        await self.memory.redate_named(GUILD_A, self.c)
        self.assertEqual(await players(), before)
        self.assertEqual(before, [(self.hall, None)])
        self.assertIsNone(
            (await self.memory.relation(GUILD_A, self.c, shown.id) or shown).to_session_at
        )
