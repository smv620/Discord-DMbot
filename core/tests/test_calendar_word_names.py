"""A word of the campaign's own calendar used as a name (#5378, the ruling on it; #5364 slice 4b
leaves the calendar's words out of the name finders): an NPC called Autumn or a town called Hammer
is asked, on the reader's stated sense, as #5221 asks for a rules word; the same word used as a date
is still left out; and another campaign's calendar changes nothing here. Pure, on invented lines:
the reader's answers are written here, no AI is called."""

from __future__ import annotations

import json
import unittest
from typing import Any

from dmbot.memory import name_reader as nr
from dmbot.memory.models import PROPOSED, Entity

LINES = {
    "1": "Autumn said she would meet us at dawn.",
    "2": "We thank Autumn for the bread.",
    "3": "We rode into Hammer before the storm.",
    "4": "On Hammer 3rd we reached the coast.",
    "5": "The 3rd of Hammer was cold.",
    "6": "In autumn the river freezes.",
    "7": "The gates of Hammer were shut against us.",
}
# (this campaign's calendar words, as the session step gives them: `MemoryStore.calendar_keys`)
CALENDAR = {"autumn": nr.CALENDAR_WORD, "hammer": nr.CALENDAR_WORD}


def item(name: str, kind: str, why: str, at: list[int], sense: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"name": name, "kind": kind, "why": why, "lines": at}
    if sense is not None:
        out["sense"] = sense
    return out


def read(*items: dict[str, Any], skip: dict[str, str] | None = None) -> tuple[Any, dict[str, str]]:
    """The reader's answer, checked and tallied as the session step does."""
    parsed = nr.parse(json.dumps({"names": list(items)}), LINES, CALENDAR if skip is None else skip)
    kept, _dropped = nr.tally(parsed.heard, LINES)
    return kept, {o.name: o.reason for o in parsed.outcomes}


class AsAName(unittest.TestCase):
    def test_an_npc_called_autumn_is_asked(self) -> None:
        kept, _ = read(item("Autumn", "person", "spoken_of", [1, 2], "name"))
        self.assertEqual([(f.name, f.times, f.sense) for f in kept], [("Autumn", 2, "name")])

    def test_unsure_is_asked_too_and_marked_unsure(self) -> None:
        kept, _ = read(item("Autumn", "person", "spoken_of", [1, 2], "unsure"))
        self.assertEqual([f.sense for f in kept], [nr.UNSURE])

    def test_with_no_sense_it_stays_left_out(self) -> None:
        kept, why = read(item("Autumn", "person", "spoken_of", [1, 2]))
        self.assertEqual(kept, [])
        self.assertEqual(why, {"Autumn": nr.CALENDAR_WORD})

    def test_a_name_dmbot_has_stays_known_whatever_the_sense(self) -> None:
        kept, why = read(
            item("Autumn", "person", "spoken_of", [1, 2], "name"),
            skip={"autumn": nr.KNOWN_NAME},
        )
        self.assertEqual((kept, why), ([], {"Autumn": nr.KNOWN_NAME}))


class AsADate(unittest.TestCase):
    def test_a_month_said_only_as_dates_is_left_out_even_with_a_sense(self) -> None:
        kept, why = read(item("Hammer", "place", "place", [4, 5], "name"))
        self.assertEqual(kept, [])
        self.assertEqual(why, {"Hammer": nr.CALENDAR_WORD})

    def test_only_the_lines_that_are_no_date_are_hearings(self) -> None:
        kept, _ = read(item("Hammer", "place", "place", [3, 4, 7], "name"))
        self.assertEqual([(f.name, f.lines) for f in kept], [("Hammer", ("3", "7"))])

    def test_what_counts_as_a_date(self) -> None:
        for line in (
            LINES["4"],  # (Hammer 3rd)
            LINES["5"],  # (the 3rd of Hammer)
            "We left on 3rd Hammer.",
            "On the third of Hammer",  # (speech-to-text spells the ordinals out)
            "Hammer the third",
            "Twenty-third of Hammer",
            "the 3rd day of Hammer",
            "Hammer 1492 DR",
            "Hammer 3, we left",
        ):
            with self.subTest(line):
                self.assertTrue(nr.said_as_date(line, "Hammer"))

    def test_what_is_no_date_of_it(self) -> None:
        for line, name in (
            (LINES["3"], "Hammer"),
            ("Hammer 3rd, then Hammer itself burned.", "Hammer"),  # (once plainly: a hearing)
            ("On Hammer 3rd, Autumn said hi", "Autumn"),  # (the date is Hammer's)
            ("on the 1st, Hammer said", "Hammer"),  # (a mark between)
            ("I told Autumn 3 times", "Autumn"),  # (a count, not a day)
            ("Hammer, 3 of us left", "Hammer"),
            ("the 3 Hammer guards", "Hammer"),
            (LINES["6"], "autumn"),  # ("in autumn": a season alone, left to the reader's sense)
        ):
            with self.subTest(line):
                self.assertFalse(nr.said_as_date(line, name))

    def test_a_weekday_called_strength_is_no_hearing_in_a_roll(self) -> None:
        said = {"1": "Make a Strength check.", "2": "We thank Strength.", "3": "Strength nods."}
        parsed = nr.parse(
            json.dumps({"names": [item("Strength", "person", "spoken_of", [1, 2, 3], "name")]}),
            said, {"strength": nr.CALENDAR_WORD},
        )  # fmt: skip
        self.assertEqual([h.lines for h in parsed.heard], [("2", "3")])


class AnotherCampaign(unittest.TestCase):
    def test_a_word_of_no_calendar_here_is_an_ordinary_name(self) -> None:
        kept, why = read(item("Hammer", "place", "place", [3, 7]), skip={})
        self.assertEqual([(f.name, f.sense) for f in kept], [("Hammer", "")])
        self.assertNotIn("Hammer", why)  # (nothing refused it)


class TheReadersMessage(unittest.TestCase):
    def sent(self, skip: dict[str, str], calendar: list[str]) -> str:
        """What one read sends, through `name_reader.read` as the session step calls it."""
        import asyncio

        from tests.test_name_reader import FakeClient, FakeReply

        client = FakeClient(lambda _t: FakeReply('{"names": []}'))

        async def consenting() -> set[int]:
            return {7}

        rows = [nr.Row("1", 7, False, LINES["3"])]
        asyncio.run(
            nr.read(client, rows, skip, known=[], consenting=consenting, max_tokens=100,
                    calendar=calendar)
        )  # fmt: skip
        (text,) = client.sent
        return text

    def test_the_read_sends_the_calendars_own_spelling_of_the_open_words_only(self) -> None:
        skip = {"hammer": nr.CALENDAR_WORD, "autumn": nr.KNOWN_NAME, "chestal": nr.CALENDAR_WORD}
        text = self.sent(skip, ["Autumn", "Ches'tal", "Hammer"])
        self.assertIn("<calendar>\nChes'tal\nHammer\n</calendar>", text)  # (Autumn is known)

    def test_a_campaign_with_no_calendar_sends_none(self) -> None:
        self.assertNotIn("<calendar>", self.sent({}, []))

    def test_no_calendar_reads_exactly_as_before(self) -> None:
        rows = [nr.Row("1", 7, False, LINES["3"])]
        self.assertEqual(nr.calendar_block(()), "")
        self.assertEqual(nr._ask(rows, [], ["Bram"]), nr._ask(rows, [], ["Bram"], ()))
        self.assertNotIn("<calendar>", nr._ask(rows, [], ["Bram"]))

    def test_the_campaigns_words_go_with_what_to_do(self) -> None:
        asked = nr._ask([nr.Row("1", 7, False, LINES["3"])], [], [], ["hammer", "autumn"])
        self.assertIn("<calendar>\nautumn\nhammer\n</calendar>", asked)
        self.assertIn('"sense": "name"', asked)
        self.assertLess(asked.index("</calendar>"), asked.index("<transcript>"))


class TheCard(unittest.TestCase):
    def test_the_card_says_why_it_asks_in_5221s_words_with_the_noun_changed(self) -> None:
        from dmbot.ui.names import CALENDAR_WORD_LINE, RULES_WORD_LINE, suggestion_text

        self.assertEqual(
            CALENDAR_WORD_LINE,
            "This is also a calendar word. DMbot is asking because the session used it like a"
            " name.",
        )
        self.assertEqual(CALENDAR_WORD_LINE, RULES_WORD_LINE.replace("rules", "calendar"))
        entity = Entity("w" * 32, "character", "Autumn", "", PROPOSED, None, "scan", 0)
        self.assertIn(CALENDAR_WORD_LINE, suggestion_text(entity, 1, calendar_word=True))
        self.assertNotIn(CALENDAR_WORD_LINE, suggestion_text(entity, 1))
