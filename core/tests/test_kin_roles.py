"""Family roles on a family connection (#2457): which words, how each reads from each side, the
typed words that give a role, and that an old family connection with no role still reads "is family
of" both ways. The pure parts first, then the card, the relationship web and recall. Invented
names only."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from typing import Any

from dmbot.memory import kin
from dmbot.memory.link_words import (
    back_words,
    link_words,
    predicate_for,
    predicate_for_either,
    reads_both_ways,
)
from dmbot.memory.models import CONFIRMED
from dmbot.ui import name_card
from dmbot.web import relationships
from tests.test_memory_store import GUILD_A, MemoryTest


class TheWords(unittest.TestCase):
    def test_every_word_has_a_role_and_reads_both_sides_with_the_same_word(self) -> None:
        for word in kin.ROLES:
            with self.subTest(word):
                self.assertEqual(kin.role_of(word), word)
                self.assertEqual(kin.forward(word), f"is the {word} of")
                self.assertTrue(kin.backward(word).startswith("has a"))
                self.assertTrue(kin.backward(word).endswith(word))

    def test_the_article_fits_the_word(self) -> None:
        self.assertEqual(kin.backward("niece"), "has a niece")
        self.assertEqual(kin.backward("aunt"), "has an aunt")
        self.assertEqual(kin.backward("uncle"), "has an uncle")

    def test_no_gender_is_guessed_for_the_other_side(self) -> None:
        # "Mira is the niece of Aldric" says nothing of whether Aldric is an uncle or an aunt
        text = kin.backward("niece")
        for word in ("uncle", "aunt", "he", "she", "his", "her"):
            self.assertNotIn(word, text.split())

    def test_other_words_are_no_role(self) -> None:
        for detail in ("", "family", "my kin", "nieces", "sworn"):
            self.assertIsNone(kin.role_of(detail))
        self.assertEqual(kin.role_of("  Niece "), "niece")  # case and spaces do not matter

    def test_typed_words_give_the_role_and_which_side_they_read_from(self) -> None:
        for text in ("is the niece of", "niece of", "is a niece of", "Is The Niece Of", "niece to"):
            self.assertEqual(kin.parse(text), ("niece", False), text)
        self.assertEqual(kin.parse("is the grandmother of"), ("grandmother", False))  # not mother
        self.assertEqual(kin.parse("has a niece"), ("niece", True))
        self.assertEqual(kin.parse("has an uncle"), ("uncle", True))
        for text in ("is family of", "is the niece", "knows", "is the boss of", "has a friend"):
            self.assertIsNone(kin.parse(text), text)


class TheMutualRoles(unittest.TestCase):
    def test_a_cousin_a_sibling_and_a_spouse_read_the_same_from_either_card(self) -> None:
        for word in ("cousin", "sibling", "spouse"):
            self.assertTrue(reads_both_ways("kin_of", word, True))
            self.assertIsNone(back_words("kin_of", word, True))
            self.assertFalse(kin.directional(word))
            self.assertEqual(link_words("kin_of", word, True), f"is the {word} of")
            self.assertEqual(kin.parse(f"has a {word}"), (word, False))  # nothing to swap
        self.assertTrue(kin.directional("niece"))
        self.assertTrue(kin.directional("mother"))
        self.assertFalse(kin.directional(""))
        self.assertEqual(kin.parse("is the mother of"), ("mother", False))
        self.assertEqual(kin.parse("is the grandmother of"), ("grandmother", False))


class TheMutualRolesWhateverTheDirection(unittest.TestCase):
    """#3102: a sibling, cousin or spouse reads in full from both cards even when it was stored
    without a direction; a one-way role and a role-less family link keep their old words."""

    def test_a_mutual_role_reads_in_full_whichever_way_it_is_stored(self) -> None:
        for word in sorted(kin.MUTUAL):
            for directional in (False, True):
                with self.subTest(word, directional=directional):
                    self.assertEqual(link_words("kin_of", word, directional), f"is the {word} of")
                    self.assertIsNone(back_words("kin_of", word, directional))
                    self.assertTrue(reads_both_ways("kin_of", word, directional))

    def test_a_one_way_role_is_unchanged_when_stored_undirected(self) -> None:
        for word in kin.ROLES:
            if word in kin.MUTUAL:
                continue
            with self.subTest(word):
                self.assertEqual(link_words("kin_of", word, False), "is family of")
                self.assertIsNone(back_words("kin_of", word, False))

    def test_a_sibling_edge_on_the_website_reads_in_full_both_ways(self) -> None:
        (edge,) = relationships.edges_from(
            [TheWebEdges().row("1", "b", "a", "sibling", False)], can_edit=True
        )
        (link,) = edge["links"]
        self.assertEqual((link["words"], link["back"], link["direction"]),
                         ("is the sibling of", None, "both"))  # fmt: skip

    def test_a_sibling_row_on_each_card_reads_in_full(self) -> None:
        sibling = relation("mira", "aldric", "sibling", directional=False)
        for card_of, other in (("mira", "Aldric"), ("aldric", "Mira")):
            with self.subTest(card_of):
                rows = name_card._rows(TheCard.lookup, card_of, [sibling], True)  # type: ignore[arg-type]
                self.assertEqual(f"{rows[0].words} {rows[0].other}", f"is the sibling of {other}")

    def test_no_role_or_an_unknown_one_is_family_of(self) -> None:
        for detail in ("", "friend"):
            with self.subTest(detail=detail):
                self.assertEqual(link_words("kin_of", detail, False), "is family of")
                self.assertEqual(link_words("kin_of", detail, True), "is family of")
                self.assertIsNone(back_words("kin_of", detail, True))


class TheConnectionWords(unittest.TestCase):
    def test_a_role_reads_with_the_role_and_an_empty_one_as_before(self) -> None:
        self.assertEqual(link_words("kin_of", "niece", True), "is the niece of")
        self.assertEqual(link_words("kin_of", "", True), "is family of")
        self.assertEqual(link_words("kin_of", "my favourite relative", True), "is family of")
        self.assertEqual(back_words("kin_of", "niece", True), "has a niece")
        self.assertEqual(back_words("kin_of", "", True), None)
        # an older row (no direction given to its detail) reads as plain family, both ways
        self.assertEqual(link_words("kin_of", "niece"), "is family of")
        self.assertIsNone(back_words("kin_of", "niece"))
        self.assertEqual(back_words("member_of", ""), "has as a member")

    def test_a_role_is_true_from_one_side_only(self) -> None:
        self.assertFalse(reads_both_ways("kin_of", "niece", True))
        self.assertTrue(reads_both_ways("kin_of", "niece"))  # an older row: no direction
        self.assertTrue(reads_both_ways("kin_of", "", True))
        self.assertTrue(reads_both_ways("ally_of", "niece", True))
        self.assertFalse(reads_both_ways("knows", ""))

    def test_typed_words_become_family_with_a_role(self) -> None:
        self.assertEqual(predicate_for("is the niece of"), ("kin_of", "niece"))
        self.assertEqual(predicate_for("is family of"), ("kin_of", ""))
        self.assertEqual(predicate_for("sworn on the ashes of")[0], "associated_with")

    def test_words_read_from_the_other_side_are_taken_only_where_the_names_can_swap(self) -> None:
        self.assertEqual(predicate_for("has a niece")[0], "associated_with")  # as before
        self.assertEqual(predicate_for_either("has a niece"), ("kin_of", "niece", True))
        self.assertEqual(predicate_for_either("is the niece of"), ("kin_of", "niece", False))
        self.assertEqual(predicate_for_either("knows"), ("knows", "", False))


class TheWebEdges(unittest.TestCase):
    def row(
        self, tag: str, a: str, b: str, detail: str, directional: bool = True
    ) -> dict[str, Any]:
        return {"id": tag, "a": a, "b": b, "predicate": "kin_of", "detail": detail,
                "directional": directional, "secret": False, "at": 1}  # fmt: skip

    def test_a_role_edge_has_a_direction_and_both_readings(self) -> None:
        (edge,) = relationships.edges_from([self.row("1", "b", "a", "niece")], can_edit=True)
        (link,) = edge["links"]
        self.assertEqual((link["words"], link["back"]), ("is the niece of", "has a niece"))
        self.assertEqual(link["direction"], "b-a")  # b is the niece: the words read b to a

    def test_an_old_family_edge_reads_both_ways_as_before(self) -> None:
        (edge,) = relationships.edges_from([self.row("1", "b", "a", "")], can_edit=True)
        (old,) = relationships.edges_from([self.row("1", "b", "a", "niece", False)], can_edit=True)
        self.assertEqual(
            (old["links"][0]["words"], old["links"][0]["direction"]), ("is family of", "both")
        )
        (link,) = edge["links"]
        self.assertEqual((link["words"], link["direction"]), ("is family of", "both"))
        self.assertIsNone(link["back"])


def relation(subject: str, object_: str, detail: str, directional: bool = True) -> Any:
    return SimpleNamespace(
        id="r1", subject_id=subject, object_id=object_, predicate="kin_of", detail=detail,
        status="confirmed", secret=False, directional=directional, both_ways=None,
        knows_how="", assumed=False, route_state="", learned_game_time=None,
    )  # fmt: skip


def entity(entity_id: str, name: str) -> Any:
    return SimpleNamespace(
        id=entity_id,
        name=name,
        status="confirmed",
        kind_key="npc",
        type="character",
        described=None,
    )


class TheCard(unittest.TestCase):
    lookup = SimpleNamespace(
        entities={"mira": entity("mira", "Mira"), "aldric": entity("aldric", "Aldric")},
        guarded=frozenset(),
    )

    def words(self, card_of: str, detail: str) -> str:
        rows = name_card._rows(self.lookup, card_of, [relation("mira", "aldric", detail)], True)  # type: ignore[arg-type]
        (row,) = rows
        return f"{row.words} {row.other}"

    def test_each_card_reads_the_role_its_own_way(self) -> None:
        self.assertEqual(self.words("mira", "niece"), "is the niece of Aldric")
        self.assertEqual(self.words("aldric", "niece"), "has a niece Mira")

    def test_the_grandson_granddaughter_grandchild_and_grandparent_roles_read_on_both_cards(
        self,
    ) -> None:
        for role in ("grandson", "granddaughter", "grandchild", "grandparent"):
            with self.subTest(role=role):
                self.assertEqual(self.words("mira", role), f"is the {role} of Aldric")
                self.assertEqual(self.words("aldric", role), f"has a {role} Mira")

    def test_an_older_row_with_a_role_word_reads_as_plain_family_on_both_cards(self) -> None:
        old = relation("mira", "aldric", "niece", directional=False)
        rows = name_card._rows(self.lookup, "aldric", [old], True)  # type: ignore[arg-type]
        self.assertEqual(f"{rows[0].words} {rows[0].other}", "is family of Mira")

    def test_a_family_connection_with_no_role_reads_the_same_on_both_cards(self) -> None:
        self.assertEqual(self.words("mira", ""), "is family of Aldric")
        self.assertEqual(self.words("aldric", ""), "is family of Mira")

    def test_the_sentence_says_the_role(self) -> None:
        got = name_card.sentence(self.lookup, relation("mira", "aldric", "niece"))  # type: ignore[arg-type]
        self.assertEqual(got, "Mira is the niece of Aldric")


class TheStoredDirection(MemoryTest):
    """The order of the two names is the meaning for a role, so a write must never sort it."""

    pairs_made = 0

    async def pair(self) -> tuple[str, str]:
        """Two new names each time, so a row rejected earlier in a test is never met again."""
        TheStoredDirection.pairs_made += 1
        n = TheStoredDirection.pairs_made
        return (
            await self.add(f"Mira{n}", status=CONFIRMED),
            await self.add(f"Aldric{n}", status=CONFIRMED),
        )

    async def test_the_niece_is_the_subject_whichever_id_sorts_first(self) -> None:
        a, b = await self.pair()
        for niece, uncle in ((a, b), (b, a)):
            made = await self.relate(
                niece, "kin_of", uncle, status=CONFIRMED, detail="niece", directional=True
            )
            row = made.value[0]
            self.assertEqual((row.subject_id, row.object_id), (niece, uncle))
            await self.memory.update_relation(
                GUILD_A, self.c, row.id, source="dm", status="rejected"
            )

    async def test_a_cousin_with_no_direction_is_still_stored_once_smaller_id_first(self) -> None:
        a, b = await self.pair()
        row = (
            await self.relate(max(a, b), "kin_of", min(a, b), status=CONFIRMED, detail="cousin")
        ).value[0]
        self.assertEqual((row.subject_id, row.object_id), (min(a, b), max(a, b)))

    async def test_changing_the_words_to_a_role_keeps_who_is_the_first_name(self) -> None:
        a, b = await self.pair()
        low, high = sorted((a, b))
        plain = (await self.relate(high, "kin_of", low, status=CONFIRMED)).value[0]
        self.assertEqual(plain.subject_id, low)  # (stored sorted, as a two-way connection is)
        moved = await self.memory.change_relation_words(
            GUILD_A, self.c, plain.id, "kin_of", "niece", source="dm", directional=True
        )
        self.assertEqual((moved.value.subject_id, moved.value.detail), (low, "niece"))

    async def test_a_merge_keeps_the_roles_direction(self) -> None:
        a, b = await self.pair()
        twin = await self.add("Aldrick", status=CONFIRMED)
        row = (
            await self.relate(a, "kin_of", twin, status=CONFIRMED, detail="niece", directional=True)
        ).value[0]
        await self.memory.merge(GUILD_A, self.c, b, twin, source="dm", dm_said_same=True)
        moved = await self.memory.relation(GUILD_A, self.c, row.id)
        assert moved is not None
        self.assertEqual((moved.subject_id, moved.object_id), (a, b))

    async def test_a_plain_family_row_and_a_directional_one_are_twins_in_either_order(self) -> None:
        """Supervisor's ruling (#2509): the directional one wins, whichever way the ids sort."""
        for niece_is_low in (True, False):
            for plain_first in (True, False):
                a, b = await self.pair()
                low, high = sorted((a, b))
                niece, uncle = (low, high) if niece_is_low else (high, low)
                plain = self.relate(low, "kin_of", high, status=CONFIRMED, detail="niece")
                sure = self.relate(
                    niece, "kin_of", uncle, status=CONFIRMED, detail="niece", directional=True
                )
                for step in (plain, sure) if plain_first else (sure, plain):
                    await step
                live = [
                    r
                    for r in await self.memory.relations(GUILD_A, self.c)
                    if r.predicate == "kin_of" and r.status == CONFIRMED
                ]
                self.assertEqual(len(live), 1, (niece_is_low, plain_first))
                self.assertTrue(live[0].directional)
                self.assertEqual((live[0].subject_id, live[0].object_id), (niece, uncle))
                await self.memory.update_relation(
                    GUILD_A, self.c, live[0].id, source="dm", status="rejected"
                )

    async def test_two_directional_rows_in_opposite_orders_are_not_twins(self) -> None:
        a, b = await self.pair()
        for niece, uncle in ((a, b), (b, a)):
            await self.relate(
                niece, "kin_of", uncle, status=CONFIRMED, detail="niece", directional=True
            )
        live = [r for r in await self.memory.relations(GUILD_A, self.c) if r.predicate == "kin_of"]
        self.assertEqual(len(live), 2)  # each is true of a different name

    async def test_retyping_a_two_way_role_from_the_second_name_writes_nothing(self) -> None:
        from dmbot.memory import link_edits

        a, b = await self.pair()
        low, high = sorted((a, b))
        old = (await self.relate(low, "kin_of", high, status=CONFIRMED, detail="cousin")).value[0]
        again = await link_edits.change_words(
            self.memory, GUILD_A, self.c, old, "kin_of", "cousin", first=high
        )
        self.assertIsNone(again)

    async def test_typing_the_role_over_an_old_row_that_says_the_word_gives_it_a_direction(
        self,
    ) -> None:
        """The Discord card's door and the website's (#2509): over an older "niece" row, whose
        direction was arbitrary, "is the niece of" must set the direction and the DM's order."""
        from dmbot.memory import link_edits

        for first_is_low in (True, False):
            a, b = await self.pair()
            low, high = sorted((a, b))
            first = low if first_is_low else high
            old = (await self.relate(low, "kin_of", high, status=CONFIRMED, detail="niece")).value[
                0
            ]
            self.assertFalse(old.directional)
            moved = await link_edits.change_words(
                self.memory, GUILD_A, self.c, old, "kin_of", "niece", first=first
            )
            assert moved is not None  # not "It already says that"
            row = moved.value
            other = high if first == low else low
            self.assertTrue(row.directional)
            self.assertEqual((row.subject_id, row.object_id), (first, other))
            again = await link_edits.change_words(
                self.memory, GUILD_A, self.c, row, "kin_of", "niece", first=first
            )
            self.assertIsNone(again)  # now it really says that
            await self.memory.update_relation(
                GUILD_A, self.c, row.id, source="dm", status="rejected"
            )
