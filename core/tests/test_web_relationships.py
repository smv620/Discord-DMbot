"""The relationship web's API (#2323), run as the website's own database role: the names within N
steps of one name and the confirmed connections among them. A DM gets everything (secret flagged);
any other member of the server gets the players' view; anyone else, another campaign or a name the
caller may not see is "not found". Invented names throughout."""

from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import patch

import httpx

from dmbot.memory.gate import ALIAS, CONNECTION, ENTRY
from dmbot.memory.models import DM as DM_SOURCE
from dmbot.memory.who_resolve import checked_line
from dmbot.web import relationships, sessions
from dmbot.web.app import create_app
from dmbot.web.discord import DiscordUser
from dmbot.web.payments import FakeProvider
from dmbot.web.recaps import RecapError
from tests.test_recap_web import BOB, NOW, callers
from tests.test_web_all_names import MEMBER, Listing
from tests.test_web_api import ALICE, THURSDAY, FakeDiscord, settings

BOB_USER = DiscordUser(id=BOB.id, name=BOB.name, email=BOB.email)


class Web(Listing):
    bob_has_a_hero = True  # (the tests that build Bob's characters themselves turn it off)

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        # Mira (npc) knows the Keep and is an ally of Rook; Rook is in the Keep; the Keep is in the
        # Far Hall, two steps from Mira.
        self.rook = await self.add("Rook", "character", role="player_character")
        self.hall = await self.add("Far Hall", "place")
        self.links: dict[str, str] = {}
        await self.link("knows", self.mira, self.keep, "mira-keep")
        await self.link("ally_of", self.mira, self.rook, "mira-rook")
        await self.link("located_in", self.rook, self.keep, "rook-keep")
        await self.link("located_in", self.keep, self.hall, "keep-hall")
        self.player = await self.signed(BOB_USER, MEMBER)
        # Bob plays a character, which (like every new player character) starts out knowing what
        # the table already knows: a player's page is what their own characters know (#3143)
        self.hero = (
            await self.add(
                "Bob's hero", "character", role="player_character", played_by=BOB_USER.id
            )
            if self.bob_has_a_hero
            else None
        )
        if self.hero is not None:
            await self.tell_the_table(self.hero)

    async def tell_the_table(self, hero: str) -> None:
        """Let `hero` know every name the players are not kept from and every connection that is
        not held back: what the old flags used to show a player. Secret and hidden things are left
        out, so a test of what a player must not see still means something."""
        async with self.db.guild(self.g) as conn:
            cur = await conn.execute(
                "SELECT e.id FROM memory_entities e WHERE e.campaign_id = %s"
                " AND e.status = 'confirmed' AND e.merged_into IS NULL"
                " AND NOT e.hidden_from_players AND NOT e.audience_limited AND NOT e.unnamed"
                " AND e.id <> %s",
                (self.one.id, hero),
            )
            entries = [r["id"] for r in await cur.fetchall()]
            cur = await conn.execute(
                "SELECT r.id FROM memory_relations r WHERE r.campaign_id = %s"
                " AND r.status = 'confirmed' AND NOT r.secret AND NOT r.unrevealed",
                (self.one.id,),
            )
            links = [r["id"] for r in await cur.fetchall()]
        for kind, ids in ((ENTRY, entries), (CONNECTION, links)):
            known = await self.memory.statement_knowers(self.g, self.one.id, kind, ids)
            for i in ids:
                await self.memory.set_statement_knowers(
                    self.g, self.one.id, kind, i, sorted({*known.get(i, []), hero}),
                    source=DM_SOURCE, dm_chose_secret=True,
                )  # fmt: skip

    async def keep_from_bob(self, entry: str) -> None:
        """The DM keeps this name (and every connection to it) from Bob's hero: the hero stops
        knowing it. (The players' page is what their characters know, not a flag.)"""
        assert self.hero is not None
        async with self.db.guild(self.g) as conn:
            cur = await conn.execute(
                "SELECT r.id FROM memory_relations r WHERE r.campaign_id = %s"
                " AND (r.subject_id = %s OR r.object_id = %s)",
                (self.one.id, entry, entry),
            )
            links = [r["id"] for r in await cur.fetchall()]
            cur = await conn.execute(
                "SELECT a.id FROM memory_aliases a WHERE a.campaign_id = %s AND a.entity_id = %s",
                (self.one.id, entry),
            )
            names = [r["id"] for r in await cur.fetchall()]  # (knowing a name is knowing it exists)
        for kind, ids in ((ENTRY, [entry]), (CONNECTION, links), (ALIAS, names)):
            known = await self.memory.statement_knowers(self.g, self.one.id, kind, ids)
            for i in ids:
                await self.memory.set_statement_knowers(
                    self.g, self.one.id, kind, i,
                    sorted(set(known.get(i, [])) - {self.hero}), source=DM_SOURCE,
                    dm_chose_secret=True,
                )  # fmt: skip

    async def keep_link_from_bob(self, link: str) -> None:
        """The DM has not told this connection to Bob's hero (a held-back one)."""
        assert self.hero is not None
        known = await self.memory.statement_knowers(self.g, self.one.id, CONNECTION, [link])
        await self.memory.set_statement_knowers(
            self.g, self.one.id, CONNECTION, link,
            sorted(set(known.get(link, [])) - {self.hero}), source=DM_SOURCE, dm_chose_secret=True,
        )  # fmt: skip

    async def link(self, predicate: str, a: str, b: str, tag: str, *, secret: bool = False) -> str:
        made = await self.memory.add_relation(
            self.g, self.one.id, a, predicate, b, source=DM_SOURCE, confidence=1.0,
            status="confirmed", secret=secret,
        )  # fmt: skip
        self.links[tag] = made.value[0].id
        return made.value[0].id

    async def graph(self, who: Any = None, **kw: Any) -> dict[str, Any]:
        return await relationships.read_web(self.web, who or self.session, self.cref, **kw)

    async def refused_web(self, who: Any, ref: str | None = None, **kw: Any) -> str:
        with self.assertRaises(RecapError) as caught:
            await relationships.read_web(self.web, who, ref or self.cref, **kw)
        return caught.exception.code


class TheGuess(Web):
    """A connection made only to hold what someone believes (#2412) is secret and proposed: no one
    is drawn it, the DM included, and a count of names or pairs does not include it."""

    async def test_no_door_draws_a_guess_connection_for_anyone(self) -> None:
        before = {
            who: await self.graph(who_session, center=self.mira, hops=2)
            for who, who_session in (("dm", self.session), ("player", self.player))
        }
        guess = await self.memory.add_relation(
            self.g, self.one.id, self.mira, "knows", self.hall,
            source="extractor", status="proposed", secret=True, confidence=0.5,
        )  # fmt: skip
        self.assertTrue(guess.value[0].id)
        for who, who_session in (("dm", self.session), ("player", self.player)):
            with self.subTest(who):
                after = await self.graph(who_session, center=self.mira, hops=2)
                self.assertEqual(after["edges"], before[who]["edges"])
                self.assertEqual(after["nodes"], before[who]["nodes"])
                overview = await relationships.read_overview(self.web, who_session, self.cref)
                self.assertNotIn(guess.value[0].id, str(overview))


class TheShape(Web):
    async def test_the_names_within_the_steps_and_the_connections_among_them(self) -> None:
        got = await self.graph(center=self.mira, hops=1)
        self.assertEqual(got["center"], self.mira)
        self.assertEqual({n["name"] for n in got["nodes"]}, {"Mira Voss", "Greywater Keep", "Rook"})
        self.assertEqual(got["maxHops"], relationships.MAX_HOPS)
        self.assertTrue(got["canEdit"])
        self.assertFalse(got["truncated"])
        pairs = {(e["a"], e["b"]) for e in got["edges"]}
        self.assertEqual(len(pairs), 3)  # Mira-Keep, Mira-Rook, Rook-Keep; not the Far Hall
        two = await self.graph(center=self.mira, hops=2)
        self.assertEqual(len(two["nodes"]), 4)
        self.assertEqual(len(two["edges"]), 4)

    async def test_the_nearest_names_come_first_and_a_node_says_its_kind(self) -> None:
        got = await self.graph(center=self.mira, hops=2)
        self.assertEqual(got["nodes"][0]["id"], self.mira)  # the centre first
        by_name = {n["name"]: n for n in got["nodes"]}
        self.assertEqual(by_name["Rook"]["kind"], "player_character")
        self.assertEqual(by_name["Mira Voss"]["kind"], "npc")
        self.assertEqual(by_name["Far Hall"]["kind"], "place")

    async def test_no_centre_is_the_most_connected_name(self) -> None:
        got = await self.graph(hops=1)
        self.assertEqual(got["center"], self.keep)  # three connections

    async def test_an_edge_is_labelled_by_the_latest_known_connection(self) -> None:
        await self.link("enemy_of", self.mira, self.keep, "old-feud")  # a second, later one
        await self.link("owns", self.mira, self.keep, "secret-owner", secret=True)  # newest, secret
        for n, tag in enumerate(("mira-keep", "old-feud", "secret-owner")):  # (apart in time)
            await self.sql(
                "UPDATE memory_relations SET created_at = %s WHERE id = %s",
                1_700_000_000 + n,
                self.links[tag],
            )
        got = await self.graph(center=self.mira, hops=1)
        edge = next(e for e in got["edges"] if {e["a"], e["b"]} == {self.mira, self.keep})
        self.assertEqual(edge["label"], "is an enemy of")  # latest known; never the secret one
        self.assertEqual(edge["more"], 2)
        by_id = {x["id"]: x for x in edge["links"]}
        self.assertEqual(len(by_id), 3)
        self.assertTrue(by_id[self.links["secret-owner"]]["secret"])  # a DM is told which
        self.assertFalse(by_id[self.links["mira-keep"]]["secret"])
        self.assertEqual(by_id[self.links["old-feud"]]["direction"], "both")  # reads either way
        self.assertEqual(by_id[self.links["mira-keep"]]["words"], "knows")

    async def test_a_member_sees_the_connections_the_party_believes_as_the_flag_flips(self) -> None:
        """#2409: the door reads The party's beliefs; it must show what the flag showed."""
        secret = await self.link("owns", self.mira, self.keep, "hidden", secret=True)

        async def seen() -> set[str]:
            got = await self.graph(self.player, center=self.mira, hops=1)
            return {x["id"] for e in got["edges"] for x in e["links"]}

        before = await seen()
        self.assertNotIn(secret, before)
        self.assertIn(self.links["mira-keep"], before)
        await self.memory.update_relation(
            self.g, self.one.id, secret, source="dm", secret=False, dm_chose_secret=True
        )
        self.assertIn(secret, await seen())
        await self.memory.update_relation(
            self.g, self.one.id, secret, source="dm", secret=True, dm_chose_secret=True
        )
        self.assertEqual(await seen(), before)
        # reworded: a shown one stays shown (as the new connection), a hidden one stays hidden
        shown = await self.memory.change_relation_words(
            self.g, self.one.id, self.links["mira-keep"], "ally_of", "", source="dm"
        )
        hidden = await self.memory.change_relation_words(
            self.g, self.one.id, secret, "enemy_of", "", source="dm"
        )
        now = await seen()
        self.assertIn(shown.value.id, now)
        self.assertNotIn(hidden.value.id, now)
        dm_sees = {
            x["id"]
            for e in (await self.graph(center=self.mira, hops=1))["edges"]
            for x in e["links"]
        }
        self.assertIn(hidden.value.id, dm_sees)

    async def test_direction_says_which_way_the_words_read(self) -> None:
        got = await self.graph(center=self.keep, hops=1)
        edge = next(e for e in got["edges"] if {e["a"], e["b"]} == {self.rook, self.keep})
        link = edge["links"][0]
        # Rook is an NPC: something that moves is no longer "in" a place (#3363)
        self.assertEqual(link["words"], "was last seen in")
        # the words read from the subject (Rook) to the object (Keep)
        expected = "a-b" if edge["a"] == self.rook else "b-a"
        self.assertEqual(link["direction"], expected)

    async def test_an_old_sighting_a_dm_sees_reads_was_in_from_both_sides(self) -> None:
        """#4585 (migration 0680): the door says the sighting has ended, so a DM reads where Rook
        was, and the place reads "is where Rook was once"; a link that goes on is unchanged."""
        got = await self.graph(center=self.keep, hops=1)
        edge = next(e for e in got["edges"] if {e["a"], e["b"]} == {self.rook, self.keep})
        link = edge["links"][0]
        self.assertEqual(link["words"], "was last seen in")  # (it goes on)
        await self.sql(
            "UPDATE memory_relations SET to_session_at = 5 WHERE id = %s", link["id"]
        )  # a later sighting took its place
        got = await self.graph(center=self.keep, hops=1)
        edge = next(e for e in got["edges"] if {e["a"], e["b"]} == {self.rook, self.keep})
        (ended,) = [x for x in edge["links"] if x["id"] == link["id"]]
        self.assertEqual(ended["words"], "was in")
        self.assertNotIn("last seen", ended["words"] + ended["backAfter"])

    async def test_only_confirmed_connections_between_confirmed_names_are_drawn(self) -> None:
        stranger = await self.add("Stranger", "npc")
        await self.link("knows", self.mira, stranger, "kept")
        await self.memory.add_relation(
            self.g, self.one.id, self.mira, "knows", self.sword, source=DM_SOURCE,
            confidence=0.5, status="proposed",
        )  # fmt: skip
        got = await self.graph(center=self.mira, hops=1)
        names = {n["name"] for n in got["nodes"]}
        self.assertIn("Stranger", names)
        self.assertNotIn("Dawnbreaker", names)  # only a proposed connection

    async def test_the_size_counts_the_names_before_drawing(self) -> None:
        self.assertEqual(
            await relationships.read_size(
                self.web, self.session, self.cref, center=self.mira, hops=1
            ),
            {"names": 3},
        )
        self.assertEqual(
            (
                await relationships.read_size(
                    self.web, self.session, self.cref, center=self.mira, hops=2
                )
            )["names"],
            4,
        )

    async def test_past_the_cap_the_nearest_are_kept_and_it_says_so(self) -> None:
        with patch.object(relationships, "MAX_NODES", 2):
            got = await self.graph(center=self.mira, hops=2)
        self.assertTrue(got["truncated"])
        self.assertEqual(len(got["nodes"]), 2)
        self.assertEqual(got["nodes"][0]["id"], self.mira)
        ids = {n["id"] for n in got["nodes"]}
        self.assertTrue(all({e["a"], e["b"]} <= ids for e in got["edges"]))
        with patch.object(relationships, "MAX_NODES", 2):
            size = await relationships.read_size(
                self.web, self.session, self.cref, center=self.mira, hops=2
            )
        self.assertEqual(size["names"], 4)  # the size is the whole, not the cap


class Shaping(unittest.TestCase):
    """The pure part: grouping the door's rows into edges (no database)."""

    def row(self, tag: str, a: str, b: str, predicate: str, at: int, **kw: Any) -> dict[str, Any]:
        return {"id": tag, "a": a, "b": b, "predicate": predicate, "detail": "", "secret": False,
                "at": at, **kw}  # fmt: skip

    def test_an_ended_sighting_reads_was_in_from_both_sides(self) -> None:
        # (#4585: the door says `ended`; only the words change, on both sides)
        kinds = {"a": "npc", "c": "place"}
        live = self.row("1", "a", "c", "located_in", 1)
        old = self.row("2", "a", "c", "located_in", 2, ended=True)
        by_id = {
            x["id"]: x
            for e in relationships.edges_from([live, old], can_edit=True, is_dm=True, kinds=kinds)
            for x in e["links"]
        }
        self.assertEqual(
            (by_id["1"]["words"], by_id["1"]["backAfter"]), ("was last seen in", "was last seen")
        )
        self.assertEqual(by_id["2"]["words"], "was in")
        self.assertNotIn("last seen", by_id["2"]["backAfter"] + str(by_id["2"]["back"]))
        self.assertEqual(by_id["2"]["kind"], by_id["1"]["kind"])  # (nothing else changes)

    def test_a_knows_line_leads_with_whether_they_met(self) -> None:
        # (#3882: the door sends knows_how; the words lead with it, the DM's feeling kept)
        rows = [self.row("1", "a", "b", "knows", 1, detail="wary", knows_how="met")]
        (edge,) = relationships.edges_from(rows, can_edit=True, is_dm=True)
        (link,) = edge["links"]
        self.assertEqual((link["words"], link["back"], link["knowsHow"]),
                         ("has met (wary)", "has met", "met"))  # fmt: skip
        heard = [self.row("2", "a", "b", "knows", 1, knows_how="aware")]
        (edge,) = relationships.edges_from(heard, can_edit=False)
        self.assertEqual(edge["links"][0]["words"], "has heard of")
        plain = [self.row("3", "a", "b", "knows", 1)]  # (an older door, or not said)
        (edge,) = relationships.edges_from(plain, can_edit=False)
        self.assertEqual((edge["links"][0]["words"], edge["links"][0]["knowsHow"]), ("knows", ""))

    def test_a_player_never_reads_the_dm_s_feeling_beside_it(self) -> None:
        rows = [self.row("1", "a", "b", "knows", 1, detail="hostile", knows_how="met")]
        (edge,) = relationships.edges_from(rows, can_edit=False, is_dm=False)
        self.assertEqual(edge["links"][0]["words"], "has met")

    def test_a_pair_is_one_edge_with_the_latest_known_label_and_the_others_counted(self) -> None:
        rows = [
            self.row("1", "b", "a", "knows", 1),
            self.row("2", "a", "b", "enemy_of", 2),
            self.row("3", "a", "b", "owns", 3, secret=True),
        ]
        (edge,) = relationships.edges_from(rows, can_edit=True, is_dm=True)
        self.assertEqual((edge["a"], edge["b"]), ("a", "b"))  # the smaller id first
        self.assertEqual((edge["label"], edge["more"]), ("is an enemy of", 2))
        links = {x["id"]: x for x in edge["links"]}
        self.assertEqual(links["1"]["direction"], "b-a")  # b knows a: the words read b to a
        self.assertEqual(links["2"]["direction"], "both")
        self.assertEqual(links["3"]["direction"], "a-b")
        self.assertEqual([x["secret"] for x in edge["links"]], [False, False, True])

    def test_every_connection_with_a_reading_back_sends_it_not_only_family(self) -> None:
        """#2666: the page writes each line from the name in the middle, so a one-way link that
        reads into the middle ("has as a member") needs its `back` whatever the predicate."""
        rows = [
            self.row("1", "a", "b", "member_of", 1),
            self.row("2", "a", "b", "serves", 2),
            self.row("3", "a", "b", "ally_of", 3),  # reads the same either way: no back
        ]
        (edge,) = relationships.edges_from(rows, can_edit=True, is_dm=True)
        links = {x["id"]: x for x in edge["links"]}
        self.assertEqual(links["1"]["back"], "has as a member")
        self.assertEqual(links["2"]["back"], "is the boss of")
        self.assertIsNone(links["3"]["back"])
        self.assertEqual(links["1"]["words"], "is a member of")

    def test_a_place_tie_reads_by_the_subjects_kind(self) -> None:
        """#3363: a character is never "in" a place; a place or event still is. The kind comes
        from the answer's own nodes, and a subject missing from them keeps the old words."""
        rows = [
            self.row("1", "a", "b", "located_in", 1),
            self.row("2", "c", "d", "located_in", 2),
            self.row("3", "e", "f", "located_in", 3, detail="lives in"),
            self.row("4", "g", "h", "located_in", 4),
        ]
        kinds = {"a": "npc", "c": "place", "e": "player_character"}  # (g is not in the nodes)
        by_id = {
            x["id"]: x
            for e in relationships.edges_from(rows, can_edit=True, is_dm=True, kinds=kinds)
            for x in e["links"]
        }
        self.assertEqual(by_id["1"]["words"], "was last seen in")
        self.assertEqual(by_id["1"]["back"], "is where")
        self.assertEqual(by_id["1"]["backAfter"], "was last seen")  # (the name goes between)
        self.assertEqual(by_id["2"]["words"], "is in")  # a town in a region
        self.assertEqual(
            (by_id["2"]["back"], by_id["2"]["backAfter"]), ("has", "inside it")
        )  # (a town in a region: the region "has the town inside it")
        self.assertEqual(by_id["3"]["words"], "lives in")
        self.assertEqual(by_id["3"]["back"], "is home to")
        self.assertEqual(by_id["3"]["backAfter"], "")
        self.assertEqual(by_id["4"]["words"], "is in")  # no kind known: the safe old words

    def test_the_page_reads_each_edge_by_its_subjects_kind_from_the_nodes(self) -> None:
        """#3363: `page_of` builds the kinds from the answer's own nodes, so the door and the
        player's gate both send them. A subject the gate left out keeps the old, safe "is in"."""

        def node(i: str, kind: str) -> dict[str, Any]:
            return {"id": i, "name": i, "kind": kind}

        def got(nodes: list[dict[str, Any]]) -> dict[str, Any]:
            return {
                "pageIds": set(), "center": "t", "nodes": nodes, "seesAll": True, "canEdit": True,
                "truncated": False, "view": "full", "visibility": "open", "canPeek": False,
                "edges": [
                    {"id": f"e-{who}", "a": who, "b": "t", "predicate": "located_in", "detail": "",
                     "secret": False, "at": 1}
                    for who in ("n", "p", "c", "d", "x", "ghost")
                ],
            }  # fmt: skip

        nodes = [node("t", "place"), node("n", "npc"), node("p", "player_character"),
                 node("c", "character"), node("d", "deity"), node("x", "item")]  # fmt: skip
        words = {
            e["links"][0]["id"]: e["links"][0]["words"]
            for e in relationships.page_of(got(nodes))["edges"]
        }
        for who in ("n", "p", "c", "d"):
            self.assertEqual(words[f"e-{who}"], "was last seen in", who)
        # an item is only ever kept in a place (owner, 2026-11-04)
        self.assertEqual(words["e-x"], "is kept in")
        self.assertEqual(words["e-ghost"], "is in")  # not among the nodes: the safe old words

    def test_the_old_words_stay_when_no_kinds_are_given(self) -> None:
        rows = [self.row("1", "a", "b", "located_in", 1)]
        (edge,) = relationships.edges_from(rows, can_edit=True, is_dm=True)
        self.assertEqual(edge["links"][0]["words"], "is in")

    def test_the_secret_flag_is_a_dms_only_and_never_picks_the_label(self) -> None:
        rows = [
            self.row("1", "a", "b", "knows", 1),
            self.row("2", "a", "b", "owns", 2, secret=True),
        ]
        (for_dm,) = relationships.edges_from(rows, can_edit=True, is_dm=True)
        (for_member,) = relationships.edges_from(rows, can_edit=False)
        self.assertEqual(for_dm["label"], for_member["label"])
        self.assertEqual(for_dm["label"], "knows")  # the secret one is newest, and not the label
        self.assertEqual([x["secret"] for x in for_member["links"]], [False, False])

    def test_only_secret_connections_still_give_a_label(self) -> None:
        rows = [self.row("1", "a", "b", "owns", 1, secret=True)]
        (edge,) = relationships.edges_from(rows, can_edit=True, is_dm=True)
        self.assertEqual(edge["label"], "owns")

    def test_the_words_of_a_said_connection_are_its_label(self) -> None:
        rows = [self.row("1", "a", "b", "associated_with", 1, detail="sworn on the ashes of")]
        (edge,) = relationships.edges_from(rows, can_edit=True, is_dm=True)
        # shown in curly quotes so they are not taken for DMbot's wording; the raw words stay
        # beside them for the edit form, and the label and the back side follow (#3574)
        link = edge["links"][0]
        self.assertEqual(link["words"], "\u201csworn on the ashes of\u201d")
        self.assertEqual(link["rawWords"], "sworn on the ashes of")
        self.assertEqual(link["back"], "is linked (\u201csworn on the ashes of\u201d) to")
        self.assertEqual(edge["label"], "\u201csworn on the ashes of\u201d")

    def test_the_quotes_the_page_shows_are_not_stored_if_sent_back(self) -> None:
        self.assertEqual(
            relationships._words("\u201csworn on the ashes of\u201d"), "sworn on the ashes of"
        )
        self.assertEqual(relationships._words("  plain words  "), "plain words")

    def test_a_fixed_kind_and_a_catch_all_with_no_words_are_not_quoted(self) -> None:
        rows = [
            self.row("1", "a", "b", "owns", 1),
            self.row("2", "c", "d", "associated_with", 2, detail=""),
        ]
        first, second = relationships.edges_from(rows, can_edit=True, is_dm=True)
        self.assertEqual(first["links"][0]["words"], "owns")
        self.assertNotIn("rawWords", first["links"][0])
        self.assertNotIn("\u201c", second["links"][0]["words"])
        self.assertNotIn("rawWords", second["links"][0])

    def test_label_of_prefers_the_latest_known_one(self) -> None:
        links = [
            {"secret": False, "words": "old"},
            {"secret": False, "words": "new"},
            {"secret": True, "words": "newest secret"},
        ]
        self.assertEqual(relationships.label_of(links)["words"], "new")
        self.assertEqual(relationships.label_of(links[2:])["words"], "newest secret")


class WhoSeesWhat(Web):
    async def test_a_member_never_gets_a_secret_connection_or_name(self) -> None:
        await self.link("owns", self.mira, self.hall, "secret-link", secret=True)
        lady = await self.add("Lady Grey", "npc")
        await self.alias(lady, "Lady Grey", secret=True)  # its own name is a secret
        await self.link("knows", self.mira, lady, "to-secret-name")
        dm = await self.graph(center=self.mira, hops=1)
        self.assertIn("Lady Grey", {n["name"] for n in dm["nodes"]})
        flagged = {n["name"]: n.get("secret") for n in dm["nodes"]}
        self.assertTrue(flagged["Lady Grey"])  # a DM is told
        player = await self.graph(self.player, center=self.mira, hops=2)
        self.assertNotIn("Lady Grey", {n["name"] for n in player["nodes"]})
        self.assertFalse(player["canEdit"])
        every_link = [x["id"] for e in player["edges"] for x in e["links"]]
        self.assertNotIn(self.links["secret-link"], every_link)
        self.assertNotIn(self.links["to-secret-name"], every_link)
        self.assertTrue(all("secret" not in n for n in player["nodes"]))  # the flag is a DM's
        self.assertTrue(all(x["secret"] is False for e in player["edges"] for x in e["links"]))

    async def test_a_member_does_not_get_what_the_players_do_not_know_yet(self) -> None:
        await self.sql(
            "UPDATE memory_entities SET hidden_from_players = true WHERE id = %s", self.hall
        )
        await self.keep_from_bob(self.hall)
        player = await self.graph(self.player, center=self.mira, hops=2)
        self.assertNotIn("Far Hall", {n["name"] for n in player["nodes"]})
        dm = await self.graph(center=self.mira, hops=2)
        self.assertIn("Far Hall", {n["name"] for n in dm["nodes"]})
        self.assertEqual(await self.refused_web(self.player, center=self.hall, hops=1), "not_found")

    async def test_thread_like_kinds_are_not_for_members(self) -> None:
        quest = await self.add("Find the Lost Bell", "quest")
        await self.link("knows", self.mira, quest, "quest-link")
        player = await self.graph(self.player, center=self.mira, hops=1)
        self.assertNotIn("Find the Lost Bell", {n["name"] for n in player["nodes"]})

    async def test_a_member_does_not_get_what_has_ended_or_came_from_the_story_plan(self) -> None:
        await self.link("enemy_of", self.mira, self.keep, "old-feud")
        await self.sql(
            "UPDATE memory_relations SET to_session_at = 5 WHERE id = %s", self.links["old-feud"]
        )  # the feud is over
        planned = await self.link("knows", self.rook, self.hall, "planned")
        await self.sql("UPDATE memory_relations SET source = 'story_plan' WHERE id = %s", planned)
        player = await self.graph(self.player, center=self.mira, hops=2)
        seen = [x["id"] for e in player["edges"] for x in e["links"]]
        self.assertNotIn(self.links["old-feud"], seen)
        self.assertNotIn(planned, seen)
        edge = next(e for e in player["edges"] if {e["a"], e["b"]} == {self.mira, self.keep})
        self.assertEqual((edge["label"], edge["more"]), ("knows", 0))
        dm = await self.graph(center=self.mira, hops=2)  # the DM has them (the card does too)
        every = [x["id"] for e in dm["edges"] for x in e["links"]]
        self.assertIn(self.links["old-feud"], every)
        self.assertIn(planned, every)

    async def test_the_size_and_the_cap_leave_out_what_a_member_may_not_see(self) -> None:
        lady = await self.add("Lady Grey", "npc")
        await self.alias(lady, "Lady Grey", secret=True)
        await self.link("knows", self.mira, lady, "to-secret-name")
        await self.link("knows", self.mira, self.sword, "to-sword")
        member = await relationships.read_size(
            self.web, self.player, self.cref, center=self.mira, hops=1
        )
        dm = await relationships.read_size(
            self.web, self.session, self.cref, center=self.mira, hops=1
        )
        self.assertEqual(dm["names"], member["names"] + 1)  # the secret name is a DM's alone
        with patch.object(relationships, "MAX_NODES", 4):
            player = await self.graph(self.player, center=self.mira, hops=1)
            dm_graph = await self.graph(center=self.mira, hops=1)
        self.assertFalse(player["truncated"])  # four names a member may see fit
        self.assertTrue(dm_graph["truncated"])  # five for a DM do not

    async def test_a_label_for_a_member_is_never_the_secret_one(self) -> None:
        await self.link("owns", self.mira, self.keep, "newest-secret", secret=True)
        player = await self.graph(self.player, center=self.mira, hops=1)
        edge = next(e for e in player["edges"] if {e["a"], e["b"]} == {self.mira, self.keep})
        self.assertEqual(edge["label"], "knows")
        self.assertEqual(edge["more"], 0)  # the secret one is not even counted


class Refusals(Web):
    async def test_someone_outside_the_server_another_campaign_or_a_missing_name(self) -> None:
        elsewhere = await self.signed(
            BOB_USER, MEMBER.__class__(id=999, name="Elsewhere", manage=True)
        )
        self.assertEqual(await self.refused_web(elsewhere, center=self.mira), "not_found")
        self.assertEqual(
            await self.refused_web(self.session, f"{self.g}.nosuchcampaign", center=self.mira),
            "not_found",
        )
        self.assertEqual(await self.refused_web(self.session, "nonsense"), "not_found")
        other_campaign_name = await self.add("Elsewhere Name", "npc")
        await self.sql("DELETE FROM memory_entities WHERE id = %s", other_campaign_name)
        self.assertEqual(await self.refused_web(self.session, center="f" * 32), "not_found")
        self.assertEqual(await self.refused_web(self.session, center="not-an-id"), "not_found")

    async def test_another_campaign_is_not_reachable_through_this_ones_ref(self) -> None:
        other = await self.campaigns.create(self.g, "Other", ALICE.id)
        stranger = await self.memory.add_entity(
            self.g, other.id, type="npc", name="Stranger", source=DM_SOURCE, status="confirmed"
        )
        # the other campaign's name as the centre of this campaign's web
        self.assertEqual(
            await self.refused_web(self.session, center=stranger.value.id), "not_found"
        )
        got = await relationships.read_web(self.web, self.session, f"{self.g}.{other.id}")
        self.assertEqual({n["name"] for n in got["nodes"]}, {"Stranger"})  # and only its own

    async def test_a_dm_of_one_campaign_is_a_member_of_the_other(self) -> None:
        # Bob DMs "Two": reading "One" he is a member, with no secrets and no edit
        await self.link("owns", self.mira, self.hall, "secret-link", secret=True)
        as_bob = await self.signed(BOB_USER, THURSDAY)
        got = await self.graph(as_bob, center=self.mira, hops=2)
        self.assertFalse(got["canEdit"])
        self.assertNotIn(
            self.links["secret-link"], [x["id"] for e in got["edges"] for x in e["links"]]
        )
        self.assertTrue(all("secret" not in n for n in got["nodes"]))

    async def test_a_dm_who_is_removed_is_a_member_on_the_next_call(self) -> None:
        await self.link("owns", self.mira, self.hall, "secret-link", secret=True)
        self.assertTrue((await self.graph(center=self.mira, hops=2))["canEdit"])
        await self.sql(
            "DELETE FROM campaign_dms WHERE campaign_id = %s AND user_id = %s",
            self.one.id,
            ALICE.id,
        )
        # the same session, the next call: now a member with no character, who sees nothing
        self.assertEqual(
            await self.refused_web(self.session, center=self.mira, hops=2), "not_found"
        )
        got = await self.graph()
        self.assertEqual((got["canEdit"], got["nodes"], got["edges"]), (False, [], []))

    async def test_the_steps_are_one_to_the_most(self) -> None:
        for hops in (0, relationships.MAX_HOPS + 1, -1):
            self.assertEqual(
                await self.refused_web(self.session, center=self.mira, hops=hops), "bad_hops"
            )

    async def test_a_campaign_with_no_connections_draws_nothing_or_its_one_name(self) -> None:
        empty = await self.campaigns.create(self.g, "Empty", 1001)
        got = await relationships.read_web(self.web, self.session, f"{self.g}.{empty.id}")
        self.assertEqual((got["center"], got["nodes"], got["edges"]), (None, [], []))

    def test_only_the_relationship_code_calls_the_door(self) -> None:
        self.assertEqual(callers("dmbot_web_relationships("), {"schema.py", "web/relationships.py"})


class TheRoute(Web):
    async def client(self, who: Any) -> httpx.AsyncClient:
        app = create_app(
            settings(), self.web, FakeDiscord(), payments=FakeProvider(b"h" * 32, "https://x"),
            clock=lambda: NOW,
        )  # fmt: skip
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://web-api.internal.test",
            headers={"X-DMbot-Request": "1"},
        )  # fmt: skip
        token = await self.token_of(who)
        client.cookies.set("__Host-dmbot_session", token, domain="web-api.internal.test")
        return client

    async def token_of(self, who: Any) -> str:
        if who is self.player:
            return await sessions.sign_in(self.web, BOB_USER, [MEMBER], now=NOW, days=30)
        return await sessions.sign_in(self.web, ALICE, [THURSDAY], now=NOW, days=30)

    async def test_find_a_name_answers_for_the_view_asked_and_refuses_a_bad_one(self) -> None:
        await self.sql(
            "UPDATE memory_entities SET hidden_from_players = true WHERE id = %s", self.hall
        )
        await self.keep_from_bob(self.hall)
        async with await self.client(self.session) as client:
            base = f"/me/campaigns/{self.cref}/web/find"
            full = await client.get(base, params={"q": "far"})
            self.assertEqual([n["name"] for n in full.json()["names"]], ["Far Hall"])
            players = await client.get(base, params={"q": "far", "view": "players"})
            self.assertEqual((players.status_code, players.json()), (200, {"names": []}))
            bad = await client.get(base, params={"q": "far", "view": "everything"})
            self.assertEqual((bad.status_code, bad.json()["error"]), (400, "bad_view"))

    async def test_the_routes_answer_and_a_bad_step_count_is_a_plain_400(self) -> None:
        async with await self.client(self.session) as client:
            got = await client.get(
                f"/me/campaigns/{self.cref}/web", params={"center": self.mira, "hops": "1"}
            )
            self.assertEqual(got.status_code, 200)
            self.assertEqual(got.json()["center"], self.mira)
            size = await client.get(
                f"/me/campaigns/{self.cref}/web/size", params={"center": self.mira, "hops": "2"}
            )
            self.assertEqual(size.json(), {"names": 4})
            for hops in ("x", "99", "-1", "0"):
                bad = await client.get(f"/me/campaigns/{self.cref}/web", params={"hops": hops})
                self.assertEqual((bad.status_code, bad.json()["error"]), (400, "bad_hops"), hops)
            gone = await client.get(f"/me/campaigns/{self.g}.nope/web")
            self.assertEqual(gone.status_code, 404)

    async def test_the_view_switch_and_the_peek_over_http(self) -> None:
        from dmbot.campaigns import CampaignStore

        async with await self.client(self.player) as client:
            base = f"/me/campaigns/{self.cref}/web"
            got = await client.get(base, params={"view": "full", "hops": "1"})
            self.assertEqual((got.status_code, got.json()["view"]), (200, "full"))  # peek is on
            bad = await client.get(base, params={"view": "everything"})
            self.assertEqual((bad.status_code, bad.json()["error"]), (400, "bad_view"))
            noted = await client.post(f"{base}/peek")
            # (the full view above already told the DM for this visit)
            self.assertEqual((noted.status_code, noted.json()), (200, {"noted": False}))
            again = await client.post(f"{base}/peek")
            self.assertEqual(again.json(), {"noted": False})
            await CampaignStore(self.db).set_dm_screen_visibility(self.g, self.one.id, "private")
            off = await client.get(base, params={"view": "full"})
            self.assertEqual((off.status_code, off.json()["error"]), (403, "peek_off"))
            off_peek = await client.post(f"{base}/peek")
            self.assertEqual((off_peek.status_code, off_peek.json()["error"]), (403, "peek_off"))
            normal = await client.get(base, params={"hops": "1"})
            self.assertEqual((normal.status_code, normal.json()["canPeek"]), (200, False))
            cross = await client.post(f"/me/campaigns/{self.g}.nope/web/peek")
            self.assertEqual(cross.status_code, 404)


class TheCheck(Web):
    """DMbot's check of a pronoun (#2859): a DM's connection says it in words, a member's never."""

    async def test_a_dm_sees_the_check_of_a_connection_and_a_member_does_not(self) -> None:
        decided = "who-is-it: kept as someone else"
        made = await self.memory.add_relation(
            self.g, self.one.id, self.rook, "knows", self.hall, source=DM_SOURCE, confidence=1.0,
            status="confirmed", decided=decided,
        )  # fmt: skip
        mine = made.value[0].id

        def checks(got: dict[str, Any]) -> dict[str, str]:
            return {x["id"]: x["check"] for e in got["edges"] for x in e["links"]}

        dm = checks(await self.graph())
        self.assertEqual(dm[mine], checked_line(decided).strip())
        self.assertEqual(dm[mine], "You chose someone else for this one.")
        self.assertEqual(dm[self.links["mira-keep"]], "")  # nothing decided: nothing shown
        member = checks(await self.graph(self.player))
        self.assertEqual(set(member.values()) - {""}, set())  # a member never gets one
        as_players = checks(await self.graph(view="players"))  # a DM looking as the players do
        self.assertEqual(set(as_players.values()) - {""}, set())


class TheCheckWords(unittest.TestCase):
    def test_each_stored_note_is_the_words_discord_shows(self) -> None:
        for decided in (
            "who-is-it: picked by the DM",
            "who-is-it: kept as someone else",
            "who-is-it: accepted 95%",
            "who-is-it: asked 60%",
            "who-is-it: nobody listed",
            "who-is-it: unsure",
            "who-is-it: not checked",
        ):
            words = relationships.check_words(decided)
            self.assertEqual(words, checked_line(decided).strip(), decided)
            self.assertNotEqual(words, "", decided)
            self.assertNotIn("%", words)  # (a number is never shown)

    def test_an_edge_row_without_a_note_has_no_words(self) -> None:
        rows = [
            {"id": "x" * 32, "a": "a" * 32, "b": "b" * 32, "predicate": "knows", "detail": "",
             "secret": False, "at": 1},
        ]  # fmt: skip
        (edge,) = relationships.edges_from(rows, can_edit=True, is_dm=True)
        self.assertEqual(edge["links"][0]["check"], "")

    def test_nothing_or_something_else_is_no_words(self) -> None:
        for odd in ("", "other", "who-is-it: ", None, 5):
            self.assertEqual(relationships.check_words(odd), "", repr(odd))


if __name__ == "__main__":
    unittest.main()
