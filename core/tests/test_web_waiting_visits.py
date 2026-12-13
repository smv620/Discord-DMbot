"""The waiting-visit question says when, on the website (#5400, migration 0666, web half of
#5398): the DM's waiting page words a visit as Discord's card does (the same pure `visit_card`),
from the door's time words and stored learned minute; a player gets no waiting page at all; a
claim that is no visit, or has no time known, keeps its usual line; the game minute never reaches
the page. Invented names. The wording tests need no database; the door tests need Postgres."""

from __future__ import annotations

import unittest
from typing import Any, ClassVar

from dmbot.memory.backstory_links import NewLink
from dmbot.timebot.calendar import Calendar, minute_of
from dmbot.web import relationships, waiting_visits
from dmbot.web.recaps import RecapError
from tests.test_memory_claims import said
from tests.test_web_api import ALICE
from tests.test_web_link_actions import Editing

VISIT = {"subject": "Mira Voss", "relationship": "went to", "object": "Far Hall", "details": ""}
LEARNED = minute_of(5, 10)


def asked(
    said: str = "", *, seen: bool = False, learned: int | None = LEARNED, **claim: Any
) -> str:
    row = {"id": "k1", "said": said, "seen": seen, "learned": learned}
    return waiting_visits.question({**VISIT, "at": 1_700_000_000, **claim}, row, Calendar())


class TheWords(unittest.TestCase):
    def test_a_day_said_is_asked_with_when_the_party_learned_it(self) -> None:
        self.assertEqual(
            asked("Day 3"),
            "Mira Voss was in Far Hall on Day 3?"
            " The party learned it on Day 5 (session of 14 Nov).",
        )

    def test_a_visit_the_table_watched_says_the_day_it_went(self) -> None:
        self.assertEqual(
            asked(seen=True), "Mira Voss went to Far Hall on Day 5 (session of 14 Nov)?"
        )

    def test_a_count_back_is_worked_out_from_when_it_was_learned(self) -> None:
        self.assertIn("about Day 3", asked("two days ago"))

    def test_no_words_and_no_learned_day_leaves_the_day_parts_out(self) -> None:
        text = asked(learned=None)
        self.assertIn("Mira Voss", text)
        self.assertNotIn("Day", text)
        self.assertNotIn("**", text)  # (words, never Discord's markdown or its icon)
        self.assertNotIn("🗺", text)

    def test_the_words_alone_without_a_learned_day_are_asked_as_said(self) -> None:
        self.assertIn("a while back", asked("a while back", learned=None))

    def test_a_claim_that_is_no_visit_has_no_question(self) -> None:
        for relationship, obj in (("knows", "Far Hall"), ("went to", "")):
            self.assertEqual(asked("Day 3", relationship=relationship, object=obj), "")

    def test_a_calendar_that_will_not_word_the_minute_never_stops_the_question(self) -> None:
        self.assertIn("Mira Voss", asked("Day 3", learned=-1))

    def test_nothing_known_of_its_time_is_still_a_question(self) -> None:
        text = waiting_visits.question(VISIT, None, Calendar())
        self.assertIn("Far Hall", text)


class AnUploadsVisit(unittest.TestCase):
    """A backstory's visit is asked whether it happened, naming the file (#4585, the web half of
    #4569): the words of Discord's card, with the marks off, no door of its own."""

    ROW: ClassVar[dict[str, str]] = {
        "subject": "Bram", "object": "Veldmoor", "predicate": "located_in", "detail": "went to",
        "upload": "Bram's backstory",
    }  # fmt: skip

    def test_a_visit_asks_whether_it_happened_naming_its_file(self) -> None:
        self.assertEqual(
            waiting_visits.backstory_question(self.ROW),
            "Bram went to Veldmoor: in Bram's backstory?",
        )

    def test_with_no_file_it_asks_whether_it_happened_at_some_point(self) -> None:
        got = waiting_visits.backstory_question({**self.ROW, "upload": ""})
        self.assertEqual(got, "Bram was in Veldmoor at some point?")

    def test_the_texts_own_words_for_when_are_in_discords_sentence(self) -> None:
        from dmbot.memory import place_words

        got = waiting_visits.backstory_question({**self.ROW, "whenSaid": "two days ago"})
        self.assertEqual(got, "Bram was in Veldmoor two days ago? Said in Bram's backstory.")
        # (Discord's card and the page word it with one function, so the page's is that minus marks)
        card = place_words.said_visit_question("Bram", "Veldmoor", "two days ago", "in X")
        self.assertEqual(card, "🗺️ **Bram** was in **Veldmoor** **two days ago**? Said in X.")
        self.assertEqual(
            place_words.said_visit_question("Bram", "Veldmoor", "on Day 3", ""),
            "🗺️ **Bram** was in **Veldmoor** **on Day 3**?",
        )
        got = waiting_visits.backstory_question({**self.ROW, "upload": "", "whenSaid": "on Day 3"})
        self.assertEqual(got, "Bram was in Veldmoor on Day 3?")

    def test_a_connection_that_is_no_visit_has_no_question(self) -> None:
        for row in (
            {**self.ROW, "predicate": "knows"},
            {**self.ROW, "detail": "lives in"},  # (where someone is now is never asked)
            {**self.ROW, "object": ""},
        ):
            self.assertEqual(waiting_visits.backstory_question(row), "")


class TheDoor(Editing):
    async def claim(self, subject: str, obj: str, *, speaker: int = 7) -> str:
        """A claim PlotBot found at the table, waiting for the DM (session of 14 Nov 2023)."""
        await self.agree(speaker)
        await self.claims.propose(
            self.g, self.one.id, [said(subject, "knows", obj)], {"1": speaker},
            opted_in={speaker}, prompt_version="p1", model="m1",
            session_started_at=1_700_000_000,
        )  # fmt: skip
        found = await self.claims.waiting(self.g, self.one.id, opted_in={speaker})
        return found[-1].id

    async def visit(self, **columns: Any) -> str:
        found = await self.claim("Mira Voss", "Far Hall")
        await self.put(found, relationship="went to", **columns)
        return found

    async def waiting(self, who: Any = None) -> dict[str, Any]:
        return await relationships.read_waiting(
            self.web, who or self.session, self.cref, outside_engine=None
        )

    async def put(self, claim: str, **columns: Any) -> None:
        async with self.db.guild(self.g) as conn:
            for column, value in columns.items():
                await conn.execute(
                    f"UPDATE memory_claims SET {column} = %s WHERE guild_id = %s AND id = %s",
                    (value, self.g, claim),
                )

    async def test_an_uploads_visit_is_asked_and_another_connection_is_not(self) -> None:
        """The wiring of #4585: the waiting list's own backstory rows get the question."""
        await self.backstory.add(
            self.g,
            self.one.id,
            [
                NewLink(
                    self.mira, "located_in", self.hall, "quote", detail="went to",
                    upload="Mira's backstory",
                ),
                NewLink(self.rook, "knows", self.hall, "quote"),
            ],
        )  # fmt: skip
        page = await self.waiting()
        asked = {b["subject"]: b.get("question") for b in page["backstory"]}
        self.assertEqual(
            asked, {"Mira Voss": "Mira Voss went to Far Hall: in Mira's backstory?", "Rook": None}
        )

    async def test_a_lore_visits_when_words_reach_the_page_and_nothing_longer(self) -> None:
        """0685 (#5517): the row's own short words, never its quote."""
        await self.backstory.add(
            self.g,
            self.one.id,
            [
                NewLink(
                    self.mira, "located_in", self.hall, "She came back to Far Hall two days ago.",
                    detail="went to", upload="Mira's backstory", when_said="two days ago",
                ),
            ],
        )  # fmt: skip
        page = await self.waiting()
        (row,) = page["backstory"]
        self.assertEqual(
            row["question"], "Mira Voss was in Far Hall two days ago? Said in Mira's backstory."
        )
        self.assertEqual(row["whenSaid"], "two days ago")
        self.assertNotIn("came back", repr(row["question"]))

    async def test_the_dm_sees_the_question_with_when(self) -> None:
        found = await self.visit(when_said="Day 3")
        await self.put(found, learned_game_time=LEARNED)
        (row,) = [c for c in (await self.waiting())["claims"] if c["id"] == found]
        self.assertEqual(
            row["question"].split("? ")[1], "The party learned it on Day 5 (session of 14 Nov)."
        )
        self.assertTrue(row["question"].startswith("Mira Voss was in Far Hall on Day 3?"))
        self.assertNotIn(str(LEARNED), str(row))  # (the minute never reaches the page)

    async def test_the_dms_mark_reaches_the_question_through_the_door(self) -> None:
        """0667 (#5431): the door gives the marks: a marked summer is a day here as on Discord."""
        from dmbot.timebot import mark_phrases
        from dmbot.timebot.clock import MINUTES_PER_DAY, Clock
        from dmbot.timebot.store import ClockStore

        clocks = ClockStore(self.db)
        await clocks.change(
            self.g, self.one.id, ALICE.id, lambda _c: Clock(11 * MINUTES_PER_DAY, 0)
        )
        mark = mark_phrases.find_mark("today is the 10th day of summer")
        assert mark is not None
        await clocks.set_mark(self.g, self.one.id, ALICE.id, mark)
        found = await self.visit(when_said="on the 2nd day of summer")
        await self.put(found, learned_game_time=minute_of(12, 10))
        (row,) = [c for c in (await self.waiting())["claims"] if c["id"] == found]
        self.assertTrue(row["question"].startswith("Mira Voss was in Far Hall about Day 4"))

    async def test_a_claim_from_before_has_no_learned_day_and_no_guess(self) -> None:
        found = await self.visit(when_said="Day 3")
        (row,) = [c for c in (await self.waiting())["claims"] if c["id"] == found]
        self.assertNotIn("learned it on", row["question"])

    async def test_a_claim_that_is_no_visit_keeps_its_usual_line(self) -> None:
        found = await self.claim("Mira Voss", "Far Hall")
        (row,) = [c for c in (await self.waiting())["claims"] if c["id"] == found]
        self.assertNotIn("question", row)
        self.assertEqual(row["statement"], "Mira Voss knows Far Hall")

    async def test_a_player_is_given_no_waiting_page(self) -> None:
        await self.visit(when_said="Day 3")
        with self.assertRaises(RecapError):
            await self.waiting(self.player)
