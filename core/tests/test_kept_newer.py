"""The DM's "Kept from the players" line (#5417; docs/design/fact_times.md 8, answer 2): when
a mover's newest visit is kept from the players, the DM's card says so under the visit the players
see as last known, in the card's time words, and the players' card is byte-for-byte as before.
Invented names; the store test needs Postgres."""

from __future__ import annotations

import dataclasses
import unittest
from types import SimpleNamespace
from typing import Any
from unittest import mock

from dmbot.memory import whereabouts as wb
from dmbot.memory.lookup import LookupCache
from dmbot.timebot.calendar import Calendar, minute_of
from dmbot.ui import name_card
from dmbot.ui.name_card import Row, card_text, connection_line, kept_newer_words
from tests.test_memory_store import GUILD_A, ConfirmedMemoryTest
from tests.test_visit_order import BRYN, CAIRN, NO_LINES, S1, S2, S3, TARGOS, said, visit

KIND = "character"


def hidden(r: Any) -> Any:
    return dataclasses.replace(r, secret=True)


class WhichVisit(unittest.TestCase):
    def test_a_hidden_newer_visit_is_the_dms_second_line(self) -> None:
        targos, bryn = visit("1", TARGOS, S1), hidden(visit("2", BRYN, S2))
        self.assertEqual(wb.kept_newer([targos, bryn], KIND, NO_LINES), (targos, bryn))

    def test_a_hidden_older_visit_gives_none(self) -> None:
        bryn, targos = hidden(visit("1", BRYN, S1)), visit("2", TARGOS, S2)
        self.assertIsNone(wb.kept_newer([bryn, targos], KIND, NO_LINES))

    def test_a_hidden_visit_nothing_orders_gives_none(self) -> None:
        """Two visits of one session with no lines: nothing orders them (never a guess)."""
        targos, bryn = visit("1", TARGOS, S1), hidden(visit("2", BRYN, S1))
        self.assertIsNone(wb.kept_newer([targos, bryn], KIND, NO_LINES))

    def test_a_mover_whose_visits_are_all_hidden_has_no_second_line(self) -> None:
        only = hidden(visit("1", BRYN, S1))
        self.assertIsNone(wb.kept_newer([only], KIND, NO_LINES))

    def test_of_two_hidden_newer_visits_the_newest(self) -> None:
        targos = visit("1", TARGOS, S1)
        bryn, cairn = hidden(visit("2", BRYN, S2)), hidden(visit("3", CAIRN, S3))
        self.assertEqual(wb.kept_newer([targos, cairn, bryn], KIND, NO_LINES), (targos, cairn))

    def test_a_home_is_never_the_visit_the_players_see(self) -> None:
        """Lives in Cairn, last seen in Targos, and a newer sighting kept from the players."""
        home = dataclasses.replace(visit("0", CAIRN, S1), detail="lives in")
        targos, bryn = visit("1", TARGOS, S1), hidden(visit("2", BRYN, S2))
        self.assertEqual(wb.kept_newer([home, targos, bryn], KIND, NO_LINES), (targos, bryn))

    def test_not_yet_shown_counts_as_kept_from_the_players(self) -> None:
        targos = visit("1", TARGOS, S1)
        bryn = dataclasses.replace(visit("2", BRYN, S2), unrevealed=True)
        self.assertEqual(wb.kept_newer([targos, bryn], KIND, NO_LINES), (targos, bryn))

    def test_only_a_mover(self) -> None:
        targos, bryn = visit("1", TARGOS, S1), hidden(visit("2", BRYN, S2))
        self.assertIsNone(wb.kept_newer([targos, bryn], "place", NO_LINES))

    def test_a_hidden_visit_already_history_gives_none(self) -> None:
        targos = visit("1", TARGOS, S1)
        gone = dataclasses.replace(hidden(visit("2", BRYN, S2)), to_session_at=S3)
        self.assertIsNone(wb.kept_newer([targos, gone], KIND, NO_LINES))


class TheWords(unittest.TestCase):
    def test_a_day_it_happened(self) -> None:
        kept = hidden(visit("2", BRYN, S2, **said(12, "on Day 12")))
        self.assertEqual(
            kept_newer_words("Bryn Shander", kept, Calendar()),
            "\n  ↳ 🤫 Kept from the players: last known in **Bryn Shander** (Day 12)",
        )

    def test_the_words_it_was_said_with_when_no_one_day(self) -> None:
        kept = hidden(visit("2", BRYN, S2, when_words="last winter", when_from="said"))
        self.assertTrue(kept_newer_words("Bryn", kept, Calendar()).endswith("(last winter)"))

    def test_the_day_it_was_noted_when_nothing_else(self) -> None:
        kept = hidden(visit("2", BRYN, S2, learned_game_time=minute_of(9, 8)))
        self.assertTrue(kept_newer_words("Bryn", kept, Calendar()).endswith("(noted Day 9)"))

    def test_a_calendar_that_no_longer_reads_says_no_day(self) -> None:
        kept = hidden(visit("2", BRYN, S2, **said(12, "on Day 12")))
        broken: Any = SimpleNamespace(words=mock.Mock(side_effect=ValueError("gone")))
        self.assertTrue(kept_newer_words("Bryn", kept, broken).endswith("**Bryn**"))

    def test_no_time_says_none(self) -> None:
        kept = hidden(visit("2", BRYN, S2))
        self.assertTrue(kept_newer_words("Bryn", kept, None).endswith("**Bryn**"))

    def test_the_line_follows_the_visit_it_belongs_under(self) -> None:
        r = visit("1", TARGOS, S1)
        row = Row(r.id, "was last seen in", "Targos", False, r, "", "", "\n  ↳ 🤫 …")
        self.assertEqual(connection_line(row), "was last seen in **Targos**\n  ↳ 🤫 …")


# (stand-ins for what a card passes: these tests stop before anything else is read)
NOWHERE: Any = SimpleNamespace()
NO_NAMES: Any = SimpleNamespace(entities={})


class TheCardReads(unittest.IsolatedAsyncioTestCase):
    async def test_a_player_card_never_reads_it(self) -> None:
        memory = SimpleNamespace(kept_newer_visit=mock.AsyncMock())
        got = await name_card._kept_newer(
            NOWHERE, memory, NOWHERE, NO_NAMES, "m",
            [hidden(visit("2", BRYN, S2))], False, None,
        )  # fmt: skip
        self.assertEqual(got, {})
        memory.kept_newer_visit.assert_not_called()

    async def test_nothing_kept_from_the_players_reads_nothing(self) -> None:
        memory = SimpleNamespace(kept_newer_visit=mock.AsyncMock())
        targos = visit("1", TARGOS, S1)
        got = await name_card._kept_newer(
            NOWHERE, memory, NOWHERE, NO_NAMES,
            targos.subject_id, [targos], True, None,
        )  # fmt: skip
        self.assertEqual(got, {})
        memory.kept_newer_visit.assert_not_called()

    async def kept_line(self, read: Any) -> dict[str, str]:
        targos, bryn = visit("1", TARGOS, S1), hidden(visit("2", BRYN, S2))
        memory = SimpleNamespace(kept_newer_visit=read)
        names: Any = SimpleNamespace(entities={BRYN: SimpleNamespace(name="Bryn Shander")})
        campaign: Any = SimpleNamespace(guild_id=1, id="c")
        return await name_card._kept_newer(
            NOWHERE, memory, campaign, names, targos.subject_id, [targos, bryn], True, None
        )

    async def test_the_line_goes_under_the_visit_the_store_names(self) -> None:
        targos, bryn = visit("1", TARGOS, S1), hidden(visit("2", BRYN, S2))
        got = await self.kept_line(mock.AsyncMock(return_value=(targos, bryn)))
        self.assertEqual(list(got), [targos.id])
        self.assertIn("**Bryn Shander**", got[targos.id])

    async def test_a_failed_read_or_a_gone_place_gives_no_line(self) -> None:
        with self.assertLogs("dmbot.ui.name_card", "WARNING"):
            self.assertEqual(await self.kept_line(mock.AsyncMock(side_effect=RuntimeError())), {})
        gone = hidden(visit("2", CAIRN, S2))
        found = (visit("1", TARGOS, S1), gone)
        self.assertEqual(await self.kept_line(mock.AsyncMock(return_value=found)), {})


class OnTheCard(ConfirmedMemoryTest):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.mara = await self.add("Mara Vell", type="character", role="npc")
        self.targos = await self.add("Targos", type="place")
        self.bryn = await self.add("Bryn Shander", type="place")

    async def seen_in(self, place: str, session: int, secret: bool) -> str:
        made = await self.relate(
            self.mara, "located_in", place, status="confirmed", detail="was last seen in",
            from_session_at=session, secret=secret,
        )  # fmt: skip
        return str(made.value[0].id)

    async def card(self, secrets: bool, also: dict[str, str]) -> str | None:
        lookup = await LookupCache(self.memory).get(GUILD_A, self.c)
        connections = await self.memory.relations(
            GUILD_A, self.c, entity_id=self.mara, include_secret=secrets
        )
        return card_text(
            lookup, self.mara, connections, secrets=secrets,
            seen={self.mara, self.targos, self.bryn}, also=also,
        )  # fmt: skip

    async def test_the_dms_card_says_it_and_the_players_is_unchanged(self) -> None:
        shown = await self.seen_in(self.targos, S1, False)
        kept = await self.seen_in(self.bryn, S2, True)
        found = await self.memory.kept_newer_visit(GUILD_A, self.c, self.mara)
        assert found is not None
        self.assertEqual((found[0].id, found[1].id), (shown, kept))
        also = {shown: kept_newer_words("Bryn Shander", found[1], None)}
        dm = await self.card(True, also)
        assert dm is not None
        self.assertIn("Targos**\n  ↳ 🤫 Kept from the players: last known in **Bryn Shander**", dm)
        self.assertEqual(await self.card(False, also), await self.card(False, {}))
        self.assertNotIn("Kept from the players", await self.card(False, also) or "")

    async def test_an_older_hidden_visit_gives_none(self) -> None:
        await self.seen_in(self.bryn, S1, True)
        await self.seen_in(self.targos, S2, False)
        self.assertIsNone(await self.memory.kept_newer_visit(GUILD_A, self.c, self.mara))
