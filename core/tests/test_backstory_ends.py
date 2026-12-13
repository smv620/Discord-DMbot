"""A backstory's connections are matched to names the way a reader would (#2642): "my brother
Ulric", "Sister Mara" and "old Brannoc, my mentor" are the listed Ulric Stonehand, Mara Ashgrove
and Brannoc, a word that fits two names is a question and never a guess, a failed slice is tried in
halves, the summary adds up, and Keep all keeps every ready one and Undo takes them back. Invented
names and text throughout."""

from __future__ import annotations

import dataclasses
import json
import re
import time
import unittest
from collections import Counter
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import discord

from dmbot.ai import AIError, Reply
from dmbot.bot import DMBot
from dmbot.dm_screen import links_ready
from dmbot.memory import background as bg
from dmbot.memory import backstory_keep as keep
from dmbot.memory import lore_read as lr
from dmbot.memory import pronouns
from dmbot.memory.backstory_links import BackstoryLinks, NewLink
from dmbot.memory.end_match import Ends, head, stripped
from dmbot.memory.models import CONFIRMED, NewName
from dmbot.ui import name_background as ui_bg
from dmbot.ui.name_lists import Upload, _ai_busy, _ai_reads
from tests import lore_fake
from tests.test_background_connections import link, name, reply, shown
from tests.test_memory_names import DM, GUILD, MANAGER, NamesTest

TEXT2 = (
    "Mirelle the Pale serves the Order of the Grey Hand. Brannoch Vale was born in the hills; "
    "my brother Brannoch is the brother of Mirelle."
)
FULL = {
    "Ulric Stonehand": "Ulric Stonehand",
    "Mara Ashgrove": "Mara Ashgrove",
    "Brannoc": "Brannoc",
    "Tavin Ashgrove": "Tavin Ashgrove",
    "Mara Vell": "Mara Vell",
    "Greywater Keep": "Greywater Keep",
}


def reader() -> Ends:
    return Ends({k.casefold(): v for k, v in FULL.items()}, FULL.values())


class Matching(unittest.TestCase):
    def test_a_first_name_a_last_name_and_a_title_each_find_the_one_name(self) -> None:
        r = reader()
        for end, want in (
            ("Ulric", "Ulric Stonehand"),
            ("Stonehand", "Ulric Stonehand"),
            ("my brother Ulric", "Ulric Stonehand"),
            ("Old Brannoc", "Brannoc"),
            ("my mentor Brannoc", "Brannoc"),
            ("Sister Tavin", "Tavin Ashgrove"),
            ("Ulric Stonehand", "Ulric Stonehand"),
            ("ULRIC STONEHAND", "Ulric Stonehand"),
        ):
            got = r.match(end)
            self.assertEqual((got.name, got.ambiguous), (want, ()), end)

    def test_a_trailing_description_resolves_like_a_leading_one(self) -> None:
        """#2650: "Brannoc, my mentor" is "my mentor Brannoc"; a comma that is not followed by a
        description is not cut, and a description alone never finds a name."""
        r = reader()
        for end, want in (
            ("Brannoc, my mentor", "Brannoc"),
            ("Brannoc (my mentor)", "Brannoc"),
            ("Ulric, his brother", "Ulric Stonehand"),
            ("old Brannoc, the smith", "Brannoc"),
        ):
            got = r.match(end)
            self.assertEqual((got.name, got.ambiguous), (want, ()), end)
        self.assertEqual(r.match("Mara, my sister").ambiguous, ("Mara Ashgrove", "Mara Vell"))
        self.assertIsNone(r.match(", my mentor").name)
        self.assertEqual(head("Ulfgar, Lord of Frost"), "Ulfgar")
        self.assertEqual(head("Frost, Ulfgar"), "Frost, Ulfgar")  # not a description

    def test_a_word_that_fits_two_names_is_a_question_not_a_guess(self) -> None:
        got = reader().match("Sister Mara")
        self.assertIsNone(got.name)
        self.assertEqual(got.ambiguous, ("Mara Ashgrove", "Mara Vell"))
        self.assertEqual(reader().match("Ashgrove").ambiguous, ("Mara Ashgrove", "Tavin Ashgrove"))

    def test_what_fits_nothing_or_only_a_title_matches_nothing(self) -> None:
        for end in ("Zorgul", "my brother", "the old", "of", "Keep Greywa"):
            got = reader().match(end)
            self.assertEqual((got.name, got.ambiguous), (None, ()), end)

    def test_titles_come_off_the_front_only_and_never_empty_a_name(self) -> None:
        self.assertEqual(stripped("my brother Ulric"), ["ulric"])
        self.assertEqual(stripped("Old Man Brannoc"), ["man", "brannoc"])
        self.assertEqual(stripped("Sister"), ["sister"])

    def test_a_secret_spelling_is_matched_only_exactly_never_by_a_word_of_it(self) -> None:
        # the secret spelling is in `exact` (as keep_connections builds it) but not in the names
        r = Ends({"the black hand": "Brannoc", "brannoc": "Brannoc"}, ["Brannoc"])
        self.assertEqual(r.match("The Black Hand").name, "Brannoc")
        self.assertEqual(r.match("Hand").name, None)  # a word of it finds nothing


BACKSTORY = (
    "I grew up in Greywater Keep. My brother Ulric taught me to fight, and Sister Mara healed "
    "me. Old Brannoc, my mentor, trained me. I met Tavin when we were young."
)
LISTED = [
    bg.Found("Ulric Stonehand", "npc", (), (), ""),
    bg.Found("Mara Ashgrove", "npc", (), (), ""),
    bg.Found("Mara Vell", "npc", (), (), ""),
    bg.Found("Brannoc", "npc", (), (), ""),
    bg.Found("Tavin Ashgrove", "npc", (), (), ""),
    bg.Found("Greywater Keep", "place", (), (), ""),
    bg.Found("Aldric", "npc", (), (), ""),
]


def c(a: str, how: str, b: str) -> bg.Connection:
    return bg.Connection(a, how, b, "q")


class Keeping(unittest.TestCase):
    def test_ten_relationships_by_first_name_title_and_possessive_give_ten_links_and_a_question(
        self,
    ) -> None:
        ends = [
            c("Ulric", "kin_of", "Brannoc"),  # first name
            c("my brother Ulric", "ally_of", "Tavin"),  # possessive and a first name
            c("Old Brannoc", "knows", "Greywater Keep"),  # a title
            c("Stonehand", "knows", "Tavin Ashgrove"),  # a last name
            c("my mentor Brannoc", "knows", "Aldric"),
            c("Sister Tavin", "ally_of", "Aldric"),
            c("Ulric Stonehand", "enemy_of", "Aldric"),  # whole
            c("Brannoc", "ally_of", "Aldric"),
            c("Greywater Keep", "located_in", "Aldric"),
            c("Tavin", "kin_of", "Aldric"),
            c("Sister Mara", "knows", "Ulric"),  # which Mara?
        ]
        lost: Counter[str] = Counter()
        questions: list[str] = []
        kept = bg.keep_connections([ends], LISTED, {}, dropped=lost, questions=questions)
        self.assertEqual(len(kept), 10)
        self.assertEqual(lost["which_one"], 1)
        self.assertEqual(questions, ["Sister Mara"])
        self.assertEqual(lost["name_not_found"], 0)
        names_ = {(x.a, x.b) for x in kept}
        self.assertIn(("Ulric Stonehand", "Brannoc"), names_)
        self.assertIn(("Ulric Stonehand", "Tavin Ashgrove"), names_)  # "Tavin" is one name

    def test_a_secret_spelling_with_a_title_in_front_stays_secret(self) -> None:
        """#2591: "Lady Nightshade" is the secret spelling "Nightshade" of Vell Ashgrove."""
        listed = [
            bg.Found("Vell Ashgrove", "npc", (), ("Nightshade",), ""),
            bg.Found("Thieves Guild", "faction", (), (), ""),
        ]
        for end in ("Lady Nightshade", "the Nightshade", "Nightshade"):
            kept = bg.keep_connections([[c(end, "member_of", "Thieves Guild")]], listed, {})
            self.assertEqual([(x.a, x.secret) for x in kept], [("Vell Ashgrove", True)], end)
        plain = bg.keep_connections(
            [[c("Lady Vell", "member_of", "Thieves Guild")]], listed, {}
        )  # the public name by a word: not secret
        self.assertEqual([(x.a, x.secret) for x in plain], [("Vell Ashgrove", False)])

    def test_the_connections_past_the_cap_are_all_counted(self) -> None:
        lost: Counter[str] = Counter()
        many = [c("Ulric", "knows", f"Place {i}") for i in range(5)]
        listed = [*LISTED, *(bg.Found(f"Place {i}", "place", (), (), "") for i in range(5))]
        kept = bg.keep_connections([many], listed, {}, cap=2, dropped=lost)
        self.assertEqual((len(kept), lost["over_cap"]), (2, 3))

    def test_the_same_pair_said_two_ways_is_one_link(self) -> None:
        lost: Counter[str] = Counter()
        kept = bg.keep_connections(
            [[c("Ulric", "kin_of", "Brannoc"), c("my brother Ulric", "kin_of", "Old Brannoc")]],
            LISTED, {}, dropped=lost,
        )  # fmt: skip
        self.assertEqual(len(kept), 1)
        self.assertEqual(lost["same_pair"], 1)

    def test_an_end_that_is_no_name_is_still_not_found(self) -> None:
        lost: Counter[str] = Counter()
        kept = bg.keep_connections([[c("Zorgul", "knows", "Brannoc")]], LISTED, {}, dropped=lost)
        self.assertEqual((kept, lost["name_not_found"]), ([], 1))

    def test_the_campaigns_own_names_match_by_a_word_too(self) -> None:
        kept = bg.keep_connections(
            [[c("Ulric", "kin_of", "Pellan")]], LISTED, {"pellan voss": "Pellan Voss"}
        )
        self.assertEqual([(x.a, x.b) for x in kept], [("Ulric Stonehand", "Pellan Voss")])

    def test_a_listed_full_name_is_accepted_when_the_quote_says_my_brother_ulric(self) -> None:
        answer = json.dumps({"connections": [{
            "a": "Ulric Stonehand", "how": "family", "b": "Brannoc",
            "quote": "My brother Ulric taught me; Old Brannoc, my mentor",
        }]})  # fmt: skip
        text = "Ulric Stonehand and Brannoc. My brother Ulric taught me; Old Brannoc, my mentor"
        got = bg.read_connections(answer, text)
        self.assertEqual([(x.a, x.b) for x in got], [("Ulric Stonehand", "Brannoc")])
        # but a name that is nowhere in the text, or a quote with neither end, is still dropped
        bad = json.dumps({"connections": [{
            "a": "Ulric Stonehand", "how": "family", "b": "Brannoc", "quote": "It rained.",
        }]})  # fmt: skip
        lost: Counter[str] = Counter()
        self.assertEqual(bg.read_connections(bad, text + " It rained.", dropped=lost), [])
        self.assertEqual(lost["not_in_text"], 1)


class Asking(unittest.TestCase):
    def test_the_reading_is_told_to_write_the_listed_full_names(self) -> None:
        text = lr.read_instructions()
        self.assertIn("full names you listed", text)
        self.assertIn("never as 'my brother'", text)


class Retrying(unittest.IsolatedAsyncioTestCase):
    async def test_a_slice_that_fails_is_tried_in_halves_before_a_link_is_lost(self) -> None:
        names = [f"- {n} | person" for n in ("Ulric Stonehand", "Brannoc")]
        links = ['- Ulric Stonehand — is related to — Brannoc | quote: "Ulric and Brannoc"']
        text = "Ulric Stonehand is here. Ulric and Brannoc"
        seen: list[tuple[int, int]] = []

        async def complete(system: str, body: str, *, max_tokens: int, schema: Any = None) -> Reply:
            n = len(re.findall(r"^- ", body.split("RELATIONSHIPS")[0], flags=re.M))
            k = (
                len(re.findall(r"^- ", body.split("RELATIONSHIPS")[1], flags=re.M))
                if "RELATIONSHIPS" in body
                else 0
            )
            seen.append((n, k))
            if n + k > 2:  # the whole slice fails once; halves are small enough
                raise AIError("busy")
            rows = [
                {
                    "name": x[2:].split(" |")[0],
                    "kind": "person",
                    "also": [],
                    "secret": [],
                    "quote": "",
                }
                for x in names
                if x in body
            ]
            conns = (
                [{"a": "Ulric Stonehand", "b": "Brannoc", "how": "family", "words": "",
                  "quote": "Ulric and Brannoc"}]
                if "RELATIONSHIPS" in body else []
            )  # fmt: skip
            return Reply(json.dumps({"names": rows, "connections": conns}), False)

        ai = SimpleNamespace(complete=AsyncMock(side_effect=complete), model="claude-sonnet-5-5")
        stats = lr.Stats()
        import contextlib

        found, joined, cut = await lr._shape(
            ai, text, names, links, {}, contextlib.nullcontext(), stats
        )
        self.assertEqual(len(joined), 1)  # the link was not lost to the failure
        self.assertEqual(stats.dropped["cut_before_check"], 0)
        self.assertFalse(cut)
        self.assertTrue(found)


class Counting(unittest.TestCase):
    def test_the_note_adds_up_and_names_the_question(self) -> None:
        note = ui_bg._found_note(
            34, 33, ready=30, dropped={"which_one": 1}, questions=["Sister Mara"]
        )
        self.assertIn("Found 34 connections: 30 ready to check, 3 wait for names", note)
        self.assertIn("1 left out (Which Sister Mara?)", note)

    def test_every_reason_is_counted_and_the_parts_add_up_to_what_was_found(self) -> None:
        dropped = {
            "same_pair": 2, "already_have": 1, "already_waiting": 1,  # already known: 4
            "name_not_found": 3, "which_one": 1, "not_in_text": 2,  # left out: 6
            "cut_before_check": 2, "over_cap": 3,  # not read: 5, and 2 more the model skipped
        }  # fmt: skip
        found, ready, waits = 30, 7, 4  # 7 + 4 + 4 + 6 + 5 + 2 = 28, 2 missing: not read too
        note = ui_bg._found_note(found, ready + waits, ready=ready, dropped=dropped)
        self.assertIn("Found 30 connections: 7 ready to check, 4 wait for names", note)
        self.assertIn("4 already known", note)
        self.assertIn("6 left out", note)
        self.assertIn("9 not read in time", note)  # 2 cut + 3 over the cap + 4 never shaped
        numbers = [int(n) for n in re.findall(r"(\d+) (?:ready|wait|already|left|not read)", note)]
        self.assertEqual(sum(numbers), found)

    def test_nothing_is_said_when_nothing_was_lost(self) -> None:
        self.assertEqual(ui_bg._found_note(3, 3), "")


class WhenKept(NamesTest):
    """The whole path with Postgres: matched by a word, then Keep all and Undo."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        _ai_busy.clear()
        _ai_reads.clear()
        self.ai = lore_fake.lore_ai(reply())
        self.bot.background_ai = self.ai  # type: ignore[assignment]
        self.bot.background_read_ai = self.ai  # type: ignore[assignment]
        self.bot.plan_gate = AsyncMock(return_value=None)  # type: ignore[method-assign]
        self.bot.campaigns.record_confirmation = AsyncMock()  # type: ignore[method-assign]
        self.store = BackstoryLinks(self.db)
        self.bot.backstory_links = self.store
        names = [
            name("Mirelle", "person", "Mirelle the Pale serves", ("Mirelle the Pale",)),
            name("Order of the Grey Hand", "group", "the Order of the Grey Hand"),
            name("Brannoch Vale", "person", "Brannoch Vale was born"),
        ]
        # the list has the full name "Brannoch Vale"; the AI wrote the end as the text does
        links = [
            link("Brannoch", "family", "Mirelle", "my brother Brannoch is the brother of Mirelle"),
            link("Mirelle the Pale", "works for", "Order of the Grey Hand",
                 "Mirelle the Pale serves the Order of the Grey Hand"),
        ]  # fmt: skip
        lore_fake.set_answer(self.ai, {"names": names, "connections": links})

    async def asyncTearDown(self) -> None:
        _ai_busy.clear()
        _ai_reads.clear()
        await super().asyncTearDown()

    async def read(self) -> Any:
        it = self.it()
        await ui_bg.offer(it, self.campaign.id, Upload(TEXT2, "your background"))
        press = self.it()
        await it.response.sent[0][1]["view"]._read(press)
        return press

    async def offer(self, user: int = DM) -> tuple[Any, Any]:
        it = self.it(user)
        asked = await ui_bg.offer_ready(it, self.campaign.id)
        sent = it.followup.send.await_args
        return it, (sent.kwargs["view"] if asked and sent is not None else None)

    async def relations(self) -> list[Any]:
        return await self.memory.relations(GUILD, self.campaign.id, include_secret=True)

    async def waiting(self) -> list[Any]:
        return await self.store.waiting(GUILD, self.campaign.id)

    async def confirm_all(self) -> None:
        waiting = await self.memory.entities(GUILD, self.campaign.id, statuses=["proposed"])
        for kind in {e.type for e in waiting}:
            ids = [e.id for e in waiting if e.type == kind]
            await self.memory.confirm_kinds(GUILD, self.campaign.id, ids, kind, source="dm")

    def button(self, view: Any, label: str) -> Any:
        return next(b for b in view.children if b.label == label)

    async def test_a_link_to_a_name_the_text_shortens_is_queued_and_the_summary_adds_up(
        self,
    ) -> None:
        press = await self.read()
        self.assertEqual(len(await self.waiting()), 2)
        text = shown(press)
        self.assertIn("2 connections found too", text)

    async def test_keep_all_keeps_every_ready_connection_and_undo_puts_them_back(self) -> None:
        await self.read()
        await self.confirm_all()
        _, view = await self.offer()
        self.assertEqual(self.button(view, "✅ Keep all 2").disabled, False)
        press = self.it()
        await self.button(view, "✅ Keep all 2").callback(press)
        kept = await self.relations()
        self.assertEqual(len(kept), 2)
        self.assertTrue(all(r.status == CONFIRMED and r.source == "dm" for r in kept))
        self.assertEqual(await self.store.count(GUILD, self.campaign.id), 0)
        self.assertIn("Kept 2 connections", shown(press))
        undo = self.it()
        await self.button(view, "↩️ Undo").callback(undo)
        self.assertEqual(await self.relations(), [])
        self.assertEqual(len(await self.waiting()), 2)  # they wait again
        self.assertIn("Took back 2", shown(undo))

    async def test_a_title_in_front_of_a_secret_spelling_is_kept_secret_end_to_end(self) -> None:
        from dmbot.memory.models import NewName

        await self.memory.add_names(
            GUILD, self.campaign.id,
            [NewName("Vell Ashgrove", "npc", CONFIRMED, secrets=("Nightshade",)),
             NewName("Thieves Guild", "faction", CONFIRMED)],
            source="dm",
        )  # fmt: skip
        found = [
            bg.Found("Vell Ashgrove", "npc", (), ("Nightshade",), ""),
            bg.Found("Thieves Guild", "faction", (), (), ""),
        ]
        links = [[bg.Connection("Lady Nightshade", "member_of", "Thieves Guild", "q")]]
        queued = await ui_bg.queue_links(
            self.bot, self.memory, self.campaign, found, links, set(), keys=set()
        )
        self.assertEqual(queued, 1)
        (waiting,) = await self.waiting()
        self.assertTrue(waiting.secret)
        done = await keep.keep_all(self.memory, self.store, GUILD, self.campaign.id, [waiting])
        self.assertEqual(len(done.kept), 1)
        (rel,) = [r for r in await self.relations() if r.predicate == "member_of"]
        self.assertTrue(rel.secret)  # never a public fact about the public name

    async def test_only_a_dm_can_keep_all(self) -> None:
        await self.read()
        await self.confirm_all()
        _, view = await self.offer()
        stranger = self.it(999)
        await self.button(view, "✅ Keep all 2").callback(stranger)
        self.assertEqual(await self.relations(), [])
        self.assertEqual(len(await self.waiting()), 2)

    async def test_a_secret_one_is_kept_as_secret_never_public(self) -> None:
        await self.read()
        await self.confirm_all()
        waiting = await self.waiting()
        await self.store.remove(GUILD, self.campaign.id, waiting[0])
        from dmbot.memory.backstory_links import NewLink

        first = waiting[0]
        await self.store.add(
            GUILD, self.campaign.id,
            [NewLink(first.subject_id, first.predicate, first.object_id, "q", secret=True)],
        )  # fmt: skip
        done = await keep.keep_all(
            self.memory, self.store, GUILD, self.campaign.id, await self.waiting()
        )
        self.assertEqual(len(done.kept), 2)
        secrets = [r.secret for r in await self.relations()]
        self.assertEqual(sorted(secrets), [False, True])

    async def test_the_reading_labels_what_it_queues_with_the_upload(self) -> None:
        await self.read()
        labels = {w.upload for w in await self.waiting()}
        self.assertEqual(len(labels), 1)
        (label,) = labels
        self.assertTrue(label.startswith("your background, "), label)

    async def test_a_kept_connection_remembers_the_upload_it_came_from(self) -> None:
        # #2946: nothing recorded it once kept, so the graph's line panel could not say
        await self.read()
        (label,) = {w.upload for w in await self.waiting()}
        done = await keep.keep_all(
            self.memory, self.store, GUILD, self.campaign.id, await self.waiting()
        )
        self.assertGreaterEqual(len(done.kept), 1)
        async with self.db.guild(GUILD) as conn:
            cur = await conn.execute(
                "SELECT label FROM memory_link_sources WHERE campaign_id = %s",
                (self.campaign.id,),
            )
            labels = {str(r["label"]) for r in await cur.fetchall()}
        self.assertEqual(labels, {label})

    async def kept_kinds(self) -> set[str]:
        done = await keep.keep_all(
            self.memory, self.store, GUILD, self.campaign.id, await self.waiting()
        )
        self.assertGreaterEqual(len(done.kept), 1)
        async with self.db.guild(GUILD) as conn:
            cur = await conn.execute(
                "SELECT upload_kind FROM memory_link_sources WHERE campaign_id = %s",
                (self.campaign.id,),
            )
            return {str(r["upload_kind"]) for r in await cur.fetchall()}

    async def test_a_dms_read_is_kept_as_own_writing(self) -> None:
        # #5519: decided at the read (the DM pressed it), carried by the waiting row
        await self.read()
        self.assertEqual({w.upload_kind for w in await self.waiting()}, {"own_writing"})
        async with self.db.guild(GUILD) as conn:  # (and the names' notes, the same read's kind)
            cur = await conn.execute(
                "SELECT DISTINCT description_upload_kind FROM memory_entities"
                " WHERE campaign_id = %s AND description_from = 'upload'",
                (self.campaign.id,),
            )
            notes = {str(r["description_upload_kind"]) for r in await cur.fetchall()}
        self.assertEqual(notes, {"own_writing"})
        self.assertEqual(await self.kept_kinds(), {"own_writing"})

    async def test_a_read_of_unknown_kind_is_kept_as_unknown(self) -> None:
        # #5519: the keep copies the waiting row's kind, never assumes own writing
        await self.read()
        for w in await self.waiting():
            await self.store.remove(GUILD, self.campaign.id, w)
        from dmbot.memory.models import NewName

        await self.memory.add_names(
            GUILD, self.campaign.id,
            [NewName("Wren", "npc", CONFIRMED), NewName("Oskar", "npc", CONFIRMED)], source="dm",
        )  # fmt: skip
        await ui_bg.queue_links(
            self.bot, self.memory, self.campaign,
            [bg.Found("Wren", "npc", (), (), ""), bg.Found("Oskar", "npc", (), (), "")],
            [[bg.Connection("Wren", "knows", "Oskar", "q")]], set(), upload="Notes, 1 Dec",
            upload_kind="unknown",
        )  # fmt: skip
        self.assertEqual({w.upload_kind for w in await self.waiting()}, {"unknown"})
        self.assertEqual(await self.kept_kinds(), {"unknown"})

    async def test_ready_connections_are_said_once(self) -> None:
        await self.read()
        first = await self.store.take_ready_notices(GUILD, self.campaign.id)
        self.assertEqual(first.counts, {})  # the names are not answered yet
        await self.confirm_all()
        said = await self.store.take_ready_notices(GUILD, self.campaign.id)
        self.assertEqual(sum(said.counts.values()), 2)
        again = await self.store.take_ready_notices(GUILD, self.campaign.id)
        self.assertEqual(again.counts, {})
        await self.store.untell(GUILD, self.campaign.id, said.ids)  # a failed post: said again
        back = await self.store.take_ready_notices(GUILD, self.campaign.id)
        self.assertEqual(sum(back.counts.values()), 2)

    async def test_the_bot_posts_the_notice_once_with_the_button(self) -> None:
        await self.read()
        await self.confirm_all()
        campaign = dataclasses.replace(self.campaign, dm_screen_channel_id=555)
        self.bot.campaigns.get = AsyncMock(return_value=campaign)  # type: ignore[method-assign]
        self.bot.post_message = AsyncMock(return_value=SimpleNamespace(id=9001))  # type: ignore[method-assign]
        guilds = PropertyMock(return_value=[SimpleNamespace(id=GUILD)])
        with (
            patch.object(DMBot, "guilds", guilds),
            patch("dmbot.bot.LINKS_READY_SETTLE_S", 0),
        ):
            await self.bot._links_ready_look(self.campaign.id)
            await self.bot._links_ready_look(self.campaign.id)
        self.bot.post_message.assert_awaited_once()
        call = self.bot.post_message.await_args
        assert call is not None
        channel, text, view = call.args
        self.assertEqual(channel, 555)
        self.assertIn("2 connections are ready to check", text)
        self.assertEqual(view.children[0].item.label, links_ready.LABEL)

    async def test_the_notice_goes_to_the_dm_bot_channel_not_the_dm_screen(self) -> None:
        await self.read()
        await self.confirm_all()
        campaign = dataclasses.replace(
            self.campaign, dm_screen_channel_id=555, dm_bot_channel_id=777
        )
        self.bot.campaigns.get = AsyncMock(return_value=campaign)  # type: ignore[method-assign]
        self.bot.post_message = AsyncMock(return_value=SimpleNamespace(id=9001))  # type: ignore[method-assign]
        with (
            patch.object(DMBot, "guilds", PropertyMock(return_value=[SimpleNamespace(id=GUILD)])),
            patch("dmbot.bot.LINKS_READY_SETTLE_S", 0),
        ):
            await self.bot._links_ready_look(self.campaign.id)
        self.assertEqual(self.bot.post_message.await_args.args[0], 777)  # type: ignore[union-attr]

    async def test_more_ready_later_edits_the_one_message_and_never_posts_another(self) -> None:
        await self.read()
        await self.confirm_all()
        campaign = dataclasses.replace(self.campaign, dm_bot_channel_id=777)
        self.bot.campaigns.get = AsyncMock(return_value=campaign)  # type: ignore[method-assign]
        self.bot.post_message = AsyncMock(return_value=SimpleNamespace(id=9001))  # type: ignore[method-assign]
        edit = AsyncMock()
        channel = MagicMock(spec=discord.TextChannel)
        channel.get_partial_message.return_value = SimpleNamespace(edit=edit)
        with (
            patch.object(DMBot, "guilds", PropertyMock(return_value=[SimpleNamespace(id=GUILD)])),
            patch("dmbot.bot.LINKS_READY_SETTLE_S", 0),
            patch.object(DMBot, "get_channel", return_value=channel),
        ):
            await self.bot._links_ready_look(self.campaign.id)  # the first post
            await self.memory.add_names(
                GUILD,
                self.campaign.id,
                [NewName("Edda", "npc", "confirmed"), NewName("Holt", "npc", "confirmed")],
                source="dm",
            )
            ids = {e.name: e.id for e in await self.memory.entities(GUILD, self.campaign.id)}
            await self.store.add(
                GUILD,
                self.campaign.id,
                [
                    NewLink(
                        ids["Edda"], "kin_of", ids["Holt"], "Edda and Holt", upload="Other, 2 Jan"
                    )
                ],
            )
            await self.bot._links_ready_look(self.campaign.id)  # one more became ready
        self.bot.post_message.assert_awaited_once()
        edit.assert_awaited_once()
        assert edit.await_args is not None
        self.assertIn("3 connections are ready to check", edit.await_args.kwargs["content"])

    async def look_with(self, campaign: Any, *, post: Any = None, channel: Any = None) -> None:
        self.bot.campaigns.get = AsyncMock(return_value=campaign)  # type: ignore[method-assign]
        self.bot.post_message = post or AsyncMock(return_value=SimpleNamespace(id=9001))  # type: ignore[method-assign]
        with (
            patch.object(DMBot, "guilds", PropertyMock(return_value=[SimpleNamespace(id=GUILD)])),
            patch("dmbot.bot.LINKS_READY_SETTLE_S", 0),
            patch.object(DMBot, "get_channel", return_value=channel),
        ):
            await self.bot._links_ready_look(self.campaign.id)

    async def test_the_dm_bot_channel_gets_a_count_and_no_upload_name(self) -> None:
        await self.read()
        await self.confirm_all()
        (label,) = {w.upload for w in await self.waiting()}
        await self.look_with(dataclasses.replace(self.campaign, dm_bot_channel_id=777))
        text = self.bot.post_message.await_args.args[1]  # type: ignore[attr-defined]
        self.assertNotIn(label.split(",")[0], text)
        self.assertIn("2 connections are ready to check", text)

    async def test_the_dm_screen_fallback_may_name_the_upload(self) -> None:
        await self.read()
        await self.confirm_all()
        (label,) = {w.upload for w in await self.waiting()}
        await self.look_with(dataclasses.replace(self.campaign, dm_screen_channel_id=555))
        self.assertIn(label.split(",")[0], self.bot.post_message.await_args.args[1])  # type: ignore[attr-defined]

    async def test_with_no_channel_at_all_nothing_is_posted_or_marked_told(self) -> None:
        await self.read()
        await self.confirm_all()
        await self.look_with(self.campaign)
        self.bot.post_message.assert_not_awaited()  # type: ignore[attr-defined]
        self.assertTrue(all(not w.told for w in await self.waiting()))

    async def test_a_deleted_message_is_replaced_but_a_passing_error_is_not(self) -> None:
        await self.read()
        await self.confirm_all()
        campaign = dataclasses.replace(self.campaign, dm_bot_channel_id=777)
        await self.look_with(campaign)  # the first post, remembered
        self.assertEqual(self.bot._links_ready_msgs[self.campaign.id][:2], (777, 9001))

        async def another(error: Exception) -> AsyncMock:
            channel = MagicMock(spec=discord.TextChannel)
            channel.get_partial_message.return_value = SimpleNamespace(
                edit=AsyncMock(side_effect=error)
            )
            await self.untell_all()
            cid = self.campaign.id
            self.bot._links_ready_msgs[cid] = (*self.bot._links_ready_msgs[cid][:2], "older")
            post = AsyncMock(return_value=SimpleNamespace(id=9002))
            await self.look_with(campaign, post=post, channel=channel)
            return post

        gone = discord.NotFound(MagicMock(status=404, reason="x"), "gone")
        post = await another(gone)
        post.assert_awaited_once()  # (replaced)
        self.assertEqual(self.bot._links_ready_msgs[self.campaign.id][:2], (777, 9002))
        blip = discord.HTTPException(MagicMock(status=503, reason="x"), "busy")
        post = await another(blip)
        post.assert_not_awaited()  # (no second message; said again next time)
        self.assertTrue(all(not w.told for w in await self.waiting()))

    async def test_when_everything_is_answered_the_message_ends_all_answered(self) -> None:
        await self.read()
        await self.confirm_all()
        campaign = dataclasses.replace(self.campaign, dm_bot_channel_id=777)
        await self.look_with(campaign)  # the post, remembered
        edit = AsyncMock()
        channel = MagicMock(spec=discord.TextChannel)
        channel.get_partial_message.return_value = SimpleNamespace(edit=edit)
        async with self.db.guild(GUILD) as conn:  # (the DM answered them all)
            await conn.execute("DELETE FROM backstory_links")
        await self.look_with(campaign, channel=channel)
        edit.assert_awaited_once()
        assert edit.await_args is not None
        self.assertEqual(edit.await_args.kwargs["content"], links_ready.ALL_ANSWERED)
        self.assertIsNone(edit.await_args.kwargs["view"])  # (no button left)
        self.assertNotIn(self.campaign.id, self.bot._links_ready_msgs)  # (the next one is new)

    async def on_screen(self, campaign: Any) -> None:
        """Put the live message on screen (posted once, remembered)."""
        await self.look_with(campaign)
        self.assertIn(self.campaign.id, self.bot._links_ready_msgs)

    def channel_with(self, edit: AsyncMock) -> Any:
        channel = MagicMock(spec=discord.TextChannel)
        channel.get_partial_message.return_value = SimpleNamespace(edit=edit)
        return channel

    async def test_an_unchanged_message_is_not_edited_again(self) -> None:
        await self.read()
        await self.confirm_all()
        campaign = dataclasses.replace(self.campaign, dm_bot_channel_id=777)
        await self.on_screen(campaign)
        channel = self.channel_with(AsyncMock())
        await self.look_with(campaign, channel=channel)  # nothing new, same words
        channel.get_partial_message.assert_not_called()

    async def test_connections_left_but_none_ready_never_say_all_answered(self) -> None:
        await self.read()
        await self.confirm_all()
        campaign = dataclasses.replace(self.campaign, dm_bot_channel_id=777)
        await self.on_screen(campaign)
        edit = AsyncMock()
        with patch.object(type(self.store), "ready_counts", AsyncMock(return_value={})):
            await self.look_with(campaign, channel=self.channel_with(edit))
        assert edit.await_args is not None
        self.assertEqual(edit.await_args.kwargs["content"], links_ready.NONE_READY)
        self.assertIsNone(edit.await_args.kwargs["view"])

    async def test_ending_keeps_the_message_on_a_passing_error_and_drops_it_when_gone(self) -> None:
        await self.read()
        await self.confirm_all()
        campaign = dataclasses.replace(self.campaign, dm_bot_channel_id=777)
        await self.on_screen(campaign)
        async with self.db.guild(GUILD) as conn:
            await conn.execute("DELETE FROM backstory_links")
        blip = AsyncMock(side_effect=discord.HTTPException(MagicMock(status=503, reason="x"), "b"))
        await self.look_with(campaign, channel=self.channel_with(blip))
        self.assertIn(self.campaign.id, self.bot._links_ready_msgs)  # (a later look tries again)
        gone = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404, reason="x"), "g"))
        await self.look_with(campaign, channel=self.channel_with(gone))
        self.assertNotIn(self.campaign.id, self.bot._links_ready_msgs)

    async def test_with_no_message_on_screen_nothing_is_edited_when_none_wait(self) -> None:
        campaign = dataclasses.replace(self.campaign, dm_bot_channel_id=777)
        channel = MagicMock(spec=discord.TextChannel)
        await self.look_with(campaign, channel=channel)
        channel.get_partial_message.assert_not_called()

    async def untell_all(self) -> None:
        async with self.db.guild(GUILD) as conn:
            await conn.execute("UPDATE backstory_links SET told = false")

    async def test_the_ready_counts_are_by_upload_and_include_told_ones(self) -> None:
        await self.read()
        self.assertEqual(await self.store.ready_counts(GUILD, self.campaign.id), {})
        await self.confirm_all()
        await self.store.take_ready_notices(GUILD, self.campaign.id)  # (now told)
        counts = await self.store.ready_counts(GUILD, self.campaign.id)
        self.assertEqual(sum(counts.values()), 2)

    async def test_nothing_waiting_posts_nothing(self) -> None:
        campaign = dataclasses.replace(self.campaign, dm_screen_channel_id=555)
        self.bot.campaigns.get = AsyncMock(return_value=campaign)  # type: ignore[method-assign]
        self.bot.post_message = AsyncMock(return_value=SimpleNamespace(id=9001))  # type: ignore[method-assign]
        with (
            patch.object(DMBot, "guilds", PropertyMock(return_value=[SimpleNamespace(id=GUILD)])),
            patch("dmbot.bot.LINKS_READY_SETTLE_S", 0),
        ):
            await self.bot._links_ready_look(self.campaign.id)
        self.bot.post_message.assert_not_awaited()

    async def test_keep_all_keeps_only_the_upload_on_screen(self) -> None:
        await self.read()
        await self.confirm_all()
        await self.memory.add_names(
            GUILD,
            self.campaign.id,
            [NewName("Edda", "npc", "confirmed"), NewName("Holt", "npc", "confirmed")],
            source="dm",
        )
        ids = {e.name: e.id for e in await self.memory.entities(GUILD, self.campaign.id)}
        self.store._clock = lambda: time.time() + 100  # later than the reading: shown second
        await self.store.add(
            GUILD,
            self.campaign.id,
            [
                NewLink(
                    ids["Edda"], "kin_of", ids["Holt"], "Edda and Holt", upload="Other file, 2 Jan"
                )
            ],
        )
        _, view = await self.offer()
        mine = next(b for b in view.children if b.label.startswith("✅ Keep all"))
        self.assertEqual(mine.label, "✅ Keep all 2")
        await mine.callback(self.it())
        left = await self.waiting()
        self.assertEqual([w.upload for w in left], ["Other file, 2 Jan"])  # never kept unseen
        self.assertEqual(len(await self.relations()), 2)

    async def test_card_scope_is_last_small_line(self) -> None:
        # #4529: the Keep all line goes last, as small text, after the Players line.
        await self.read()
        await self.confirm_all()
        await self.memory.add_names(
            GUILD,
            self.campaign.id,
            [NewName("Edda", "npc", "confirmed"), NewName("Holt", "npc", "confirmed")],
            source="dm",
        )
        ids = {e.name: e.id for e in await self.memory.entities(GUILD, self.campaign.id)}
        self.store._clock = lambda: time.time() + 100
        await self.store.add(
            GUILD,
            self.campaign.id,
            [NewLink(ids["Edda"], "kin_of", ids["Holt"], "Edda and Holt", upload="Other file")],
        )
        it, _ = await self.offer()
        sent = it.followup.send.await_args
        text = sent.args[0] if sent.args else sent.kwargs.get("content", "")
        lines = text.splitlines()
        self.assertTrue(lines[-1].startswith("-# ✅ Keep all 2 keeps the 2 from"), lines[-1])
        self.assertTrue(lines[1].startswith("🙋❓ **PROPOSED:**"), lines[1])
        self.assertEqual(sum(1 for line in lines if "Keep all" in line), 1)

    async def test_the_card_says_what_keep_all_leaves_for_you(self) -> None:
        """The owner's test (2026-11-10): "Connection 1 of 9" beside "Keep all 3" must say what
        happens to the rest."""
        await self.read()
        await self.confirm_all()
        await self.memory.add_names(
            GUILD,
            self.campaign.id,
            [NewName("Edda", "npc", "confirmed"), NewName("Holt", "npc", "confirmed")],
            source="dm",
        )
        ids = {e.name: e.id for e in await self.memory.entities(GUILD, self.campaign.id)}
        self.store._clock = lambda: time.time() + 100
        await self.store.add(
            GUILD,
            self.campaign.id,
            [NewLink(ids["Edda"], "kin_of", ids["Holt"], "Edda and Holt", upload="Other file")],
        )
        it, _ = await self.offer()
        sent = it.followup.send.await_args
        text = sent.args[0] if sent.args else sent.kwargs.get("content", "")
        self.assertIn("Connection 1 of 3", text)
        self.assertIn("-# ✅ Keep all 2 keeps the 2 from", text)
        self.assertIn("The other one you check on its own: 1 from another file.", text)
        # (the last line, as small text, so the proposal reads first, #4529)
        self.assertLess(text.index("Connection 1 of 3"), text.index("Keep all 2 keeps"))
        self.assertTrue(text.splitlines()[-1].startswith("-# ✅ Keep all 2 keeps the 2 from"))

    async def test_the_card_says_how_many_are_from_other_files_and_how_many_dmbot_guessed(
        self,
    ) -> None:
        await self.read()
        await self.confirm_all()
        await self.memory.add_names(
            GUILD,
            self.campaign.id,
            [NewName("Edda", "npc", "confirmed"), NewName("Holt", "npc", "confirmed")],
            source="dm",
        )
        ids = {e.name: e.id for e in await self.memory.entities(GUILD, self.campaign.id)}
        self.store._clock = lambda: time.time() + 100
        await self.store.add(
            GUILD,
            self.campaign.id,
            [
                NewLink(ids["Edda"], "kin_of", ids["Holt"], "Edda and Holt", upload="Other file"),
                NewLink(ids["Holt"], "ally_of", ids["Edda"], "Holt and Edda", upload="Other file"),
                NewLink(
                    ids["Holt"], "friend_of", ids["Edda"], "Holt knew Edda", inferred="they travel"
                ),
            ],
        )
        it, _ = await self.offer()
        sent = it.followup.send.await_args
        text = sent.args[0] if sent.args else sent.kwargs.get("content", "")
        self.assertIn(
            "The other 3 you check one at a time: 2 from other files, 1 DMbot guessed.",
            text,
        )

    async def test_the_counts_for_the_check_are_read_only(self) -> None:
        await self.read()
        before = await self.store.counts(GUILD, self.campaign.id)
        self.assertEqual(sum(n for *_, n in before), 2)
        self.assertTrue(all(not ready for _, _, ready, _ in before))
        await self.confirm_all()
        after = await self.store.counts(GUILD, self.campaign.id)
        self.assertTrue(all(ready for _, _, ready, _ in after))
        self.assertEqual(len(await self.waiting()), 2)  # nothing was cleaned or moved

    async def test_a_post_that_fails_is_said_next_time_and_no_channel_marks_nothing(self) -> None:
        await self.read()
        await self.confirm_all()
        guilds = PropertyMock(return_value=[SimpleNamespace(id=GUILD)])
        with patch.object(DMBot, "guilds", guilds), patch("dmbot.bot.LINKS_READY_SETTLE_S", 0):
            self.bot.campaigns.get = AsyncMock(return_value=self.campaign)  # type: ignore[method-assign]
            await self.bot._links_ready_look(self.campaign.id)  # no DM screen: nothing is told
            self.assertTrue(all(not w.told for w in await self.waiting()))
            campaign = dataclasses.replace(self.campaign, dm_screen_channel_id=555)
            self.bot.campaigns.get = AsyncMock(return_value=campaign)  # type: ignore[method-assign]
            self.bot.post_message = AsyncMock(return_value=None)  # type: ignore[method-assign]
            await self.bot._links_ready_look(self.campaign.id)
            self.assertTrue(all(not w.told for w in await self.waiting()))  # (said next time)
            self.bot.post_message = AsyncMock(return_value=SimpleNamespace(id=9001))  # type: ignore[method-assign]
            await self.bot._links_ready_look(self.campaign.id)
        self.bot.post_message.assert_awaited_once()
        self.assertTrue(all(w.told for w in await self.waiting()))

    async def test_keep_all_never_mixes_an_old_connection_with_a_labelled_one(self) -> None:
        await self.read()
        await self.confirm_all()
        ids = {e.name: e.id for e in await self.memory.entities(GUILD, self.campaign.id)}
        self.store._clock = lambda: time.time() - 100  # older than the reading: shown first
        await self.store.add(
            GUILD,
            self.campaign.id,
            [NewLink(ids["Mirelle"], "ally_of", ids["Brannoch Vale"], "an old one")],
        )
        _, view = await self.offer()
        self.assertEqual(view.all_button.disabled, True)  # one old card: nothing else is its kind
        await view.all_button.callback(self.it())  # (even if pressed: only its own kind is kept)
        self.assertEqual([r.predicate for r in await self.relations()], ["ally_of"])
        self.assertEqual(len(await self.waiting()), 2)  # both labelled ones are still waiting

    async def test_a_comma_epithet_still_needs_one_name(self) -> None:
        r = reader()
        self.assertEqual(r.match("Brannoc, the Pale").name, "Brannoc")
        self.assertEqual(r.match("Mara, the Pale").ambiguous, ("Mara Ashgrove", "Mara Vell"))

    async def test_an_upload_of_confirmed_names_is_not_announced_again_by_the_notice(self) -> None:
        """#2651: the upload's own summary says they are ready; the DM screen must not say it
        again a few seconds later."""
        await self.memory.add_names(
            GUILD,
            self.campaign.id,
            [NewName("Mirelle", "character", CONFIRMED, role="npc"),
             NewName("Brannoch Vale", "character", CONFIRMED, role="npc"),
             NewName("Order of the Grey Hand", "faction", CONFIRMED)],
            source="dm",
        )  # fmt: skip
        await self.read()
        waiting = await self.waiting()
        self.assertTrue(waiting and all(w.ready and w.told for w in waiting))
        self.assertEqual((await self.store.take_ready_notices(GUILD, self.campaign.id)).counts, {})

    async def test_a_campaign_that_moved_server_is_found_again_and_the_cache_follows(self) -> None:
        """#2651 review: the remembered server is dropped on a miss, then every server is tried."""
        other = SimpleNamespace(id=GUILD + 1)
        here = SimpleNamespace(id=GUILD)
        looked: list[int] = []

        async def get(guild_id: int, campaign_id: str) -> Any:
            looked.append(guild_id)
            return self.campaign if guild_id == GUILD else None

        self.bot.campaigns.get = get  # type: ignore[method-assign]
        self.bot._links_guilds[self.campaign.id] = GUILD + 1  # remembered in the old server
        with (
            patch.object(DMBot, "guilds", PropertyMock(return_value=[other, here])),
            patch("dmbot.bot.LINKS_READY_SETTLE_S", 0),
        ):
            await self.bot._links_ready_look(self.campaign.id)
        self.assertEqual(looked, [GUILD + 1, GUILD + 1, GUILD])  # the miss, then the rescan
        self.assertEqual(self.bot._links_guilds[self.campaign.id], GUILD)


class Pronouns(unittest.TestCase):
    """#2650 item 1: "I", "my" and "me" are the character the DM chose; never a guess."""

    def test_first_person_text_is_asked_about_and_third_person_text_is_not(self) -> None:
        self.assertTrue(pronouns.says_i(BACKSTORY))
        self.assertTrue(pronouns.says_i("I'm the one who stayed."))
        self.assertFalse(
            pronouns.says_i("Tavin grew up in Greywater Keep. His brother Ulric left.")
        )
        self.assertFalse(pronouns.says_i("Mirelle is in the hills."))  # "Mi" is not "me"

    def test_i_my_and_me_are_the_chosen_character_but_his_and_her_never_are(self) -> None:
        ends = [
            c("I", "ally_of", "Brannoc"),
            c("my", "knows", "Greywater Keep"),
            c("me", "kin_of", "Ulric"),
            c("her", "knows", "Aldric"),  # someone else in a first-person text: never a guess
            c("his", "knows", "Brannoc"),
        ]
        lost: Counter[str] = Counter()
        kept = bg.keep_connections([ends], LISTED, {}, dropped=lost, speaker="Tavin Ashgrove")
        pairs = {(x.a, x.b) for x in kept}
        self.assertIn(("Tavin Ashgrove", "Brannoc"), pairs)
        self.assertIn(("Tavin Ashgrove", "Greywater Keep"), pairs)
        self.assertIn(("Tavin Ashgrove", "Ulric Stonehand"), pairs)
        self.assertEqual(len(kept), 3)  # her and his are not kept as the picked character
        self.assertEqual(lost["name_not_found"], 2)

    def test_with_nobody_chosen_they_are_left_out_and_counted_never_guessed(self) -> None:
        ends = [c("I", "ally_of", "Brannoc"), c("my", "knows", "Greywater Keep"),
                c("Ulric", "kin_of", "Brannoc")]  # fmt: skip
        lost: Counter[str] = Counter()
        kept = bg.keep_connections([ends], LISTED, {}, dropped=lost)
        self.assertEqual([(x.a, x.b) for x in kept], [("Ulric Stonehand", "Brannoc")])
        self.assertEqual(lost["whose"], 2)
        note = ui_bg._found_note(3, 1, ready=1, dropped=lost)
        self.assertIn('2 about "I" left out: upload again and say whose backstory it is', note)
        self.assertNotIn("not read in time", note)  # the parts still add up to what was found

    def test_the_reading_is_told_who_is_speaking_or_not_to_guess(self) -> None:
        for _ in range(1):
            text = lr.read_instructions(None)
            self.assertIn("write that word as the end", text)
            self.assertNotIn(
                "Tavin Ashgrove", text
            )  # the code maps the word; a name would fail the check
            self.assertIn("never guess who is speaking", text)


class WhoseBackstory(NamesTest):
    """With Postgres: the question, the choice, and a kept connection."""

    I_TEXT = "I serve the Order of the Grey Hand. My brother Brannoch Vale taught me."

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        _ai_busy.clear()
        _ai_reads.clear()
        self.ai = lore_fake.lore_ai(reply())
        self.bot.background_ai = self.ai  # type: ignore[assignment]
        self.bot.background_read_ai = self.ai  # type: ignore[assignment]
        self.bot.plan_gate = AsyncMock(return_value=None)  # type: ignore[method-assign]
        self.bot.campaigns.record_confirmation = AsyncMock()  # type: ignore[method-assign]
        self.store = BackstoryLinks(self.db)
        self.bot.backstory_links = self.store
        await self.memory.add_names(
            GUILD,
            self.campaign.id,
            [NewName("Tavin Ashgrove", "character", CONFIRMED, role="npc"),
             NewName("Greywater Keep", "place", CONFIRMED)],
            source="dm",
        )  # fmt: skip
        names = [
            name("Order of the Grey Hand", "group", "the Order of the Grey Hand"),
            name("Brannoch Vale", "person", "Brannoch Vale taught me"),
        ]
        links = [
            link("I", "works for", "Order of the Grey Hand", "I serve the Order of the Grey Hand"),
            link("my", "family", "Brannoch Vale", "My brother Brannoch Vale taught me"),
        ]
        lore_fake.set_answer(self.ai, {"names": names, "connections": links})

    async def asyncTearDown(self) -> None:
        _ai_busy.clear()
        _ai_reads.clear()
        await super().asyncTearDown()

    async def relations(self) -> list[Any]:
        return await self.memory.relations(GUILD, self.campaign.id, include_secret=True)

    async def waiting(self) -> list[Any]:
        return await self.store.waiting(GUILD, self.campaign.id)

    async def confirm_all(self) -> None:
        waiting = await self.memory.entities(GUILD, self.campaign.id, statuses=["proposed"])
        for kind in {e.type for e in waiting}:
            ids = [e.id for e in waiting if e.type == kind]
            await self.memory.confirm_kinds(GUILD, self.campaign.id, ids, kind, source="dm")

    async def offered(self) -> Any:
        it = self.it()
        await ui_bg.offer(it, self.campaign.id, Upload(self.I_TEXT, "Tavin's backstory"))
        return it.response.sent[0][1]["view"], it.response.sent[0][0]

    async def test_a_text_that_says_i_asks_whose_it_is_and_a_third_person_one_does_not(
        self,
    ) -> None:
        view, text = await self.offered()
        self.assertIn("Whose backstory is this?", text)
        select = next(i for i in view.children if isinstance(i, discord.ui.Select))
        labels = [o.label for o in select.options]
        self.assertEqual(labels[0], ui_bg.NOT_ONE)
        self.assertIn("Tavin Ashgrove", labels)
        self.assertNotIn("Greywater Keep", labels)  # a place is no one's backstory
        it = self.it()
        await ui_bg.offer(it, self.campaign.id, Upload("Mirelle serves the Order.", "notes"))
        self.assertNotIn("Whose backstory", it.response.sent[0][0])

    async def test_a_pick_makes_i_and_my_that_character_through_to_a_kept_connection(self) -> None:
        view, _ = await self.offered()
        select = next(i for i in view.children if isinstance(i, discord.ui.Select))
        tavin = next(o.value for o in select.options if o.label == "Tavin Ashgrove")
        pick = self.it()
        with patch.object(type(select), "values", new_callable=PropertyMock, return_value=[tavin]):
            await select.callback(pick)
        self.assertEqual(view.speaker, "Tavin Ashgrove")
        press = self.it()
        await view._read(press)
        self.assertEqual(len(await self.waiting()), 2)
        await self.confirm_all()
        done = await keep.keep_all(
            self.memory, self.store, GUILD, self.campaign.id, await self.waiting()
        )
        self.assertEqual(len(done.kept), 2)
        ents = {e.id: e.name for e in await self.memory.entities(GUILD, self.campaign.id)}
        rels = await self.relations()
        # (a family link reads the same both ways, so its two ends may be either way round)
        self.assertTrue(
            all("Tavin Ashgrove" in (ents[r.subject_id], ents[r.object_id]) for r in rels)
        )

    async def test_no_pick_leaves_the_i_connections_out_and_says_so(self) -> None:
        view, _ = await self.offered()
        press = self.it()
        await view._read(press)
        self.assertEqual(await self.waiting(), [])
        self.assertIn(
            'about "I" left out: upload again and say whose backstory it is', shown(press)
        )


class WhichPicks(unittest.TestCase):
    def test_a_connection_with_one_unclear_end_waits_for_a_pick(self) -> None:
        ends = [
            c("Sister Mara", "knows", "Ulric"),  # which Mara?
            c("Ulric", "knows", "Sister Mara"),  # the same question the other way round
            c("Ashgrove", "knows", "Mara"),  # both ends unclear: left out as before
            c("Brannoc", "kin_of", "Aldric"),
        ]
        lost: Counter[str] = Counter()
        picks: list[bg.Pick] = []
        questions: list[str] = []
        kept = bg.keep_connections(
            [ends], LISTED, {}, dropped=lost, questions=questions, picks=picks
        )
        self.assertEqual([(x.a, x.b) for x in kept], [("Brannoc", "Aldric")])
        self.assertEqual(len(picks), 2)
        first, second = picks
        self.assertEqual(
            (first.fixed, first.fixed_is_a, first.word), ("Ulric Stonehand", False, "Sister Mara")
        )
        self.assertEqual(first.candidates, ("Mara Ashgrove", "Mara Vell"))
        self.assertEqual((second.fixed, second.fixed_is_a), ("Ulric Stonehand", True))
        self.assertEqual((lost["which_waiting"], lost["which_one"]), (2, 1))
        self.assertEqual(questions, ["Ashgrove", "Mara"])  # (both ends asked about)

    def test_without_a_place_to_wait_it_is_left_out_as_before(self) -> None:
        lost: Counter[str] = Counter()
        kept = bg.keep_connections([[c("Sister Mara", "knows", "Ulric")]], LISTED, {}, dropped=lost)
        self.assertEqual((kept, lost["which_one"], lost["which_waiting"]), ([], 1, 0))

    def test_the_summary_counts_the_ones_waiting_for_a_pick(self) -> None:
        lost = Counter({"which_waiting": 2})
        note = ui_bg._found_note(5, 3, ready=3, dropped=lost)
        self.assertIn("2 need your pick: press 📜 Check the connections", note)
        self.assertNotIn("not read in time", note)


class WhichMara(NamesTest):
    """With Postgres: the question, the pick, and a kept connection (#2650 item 2)."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.store = BackstoryLinks(self.db)
        self.bot.backstory_links = self.store
        await self.memory.add_names(
            GUILD,
            self.campaign.id,
            [NewName("Mara Ashgrove", "character", CONFIRMED, role="npc"),
             NewName("Mara Vell", "character", CONFIRMED, role="npc"),
             NewName("Ulric Stonehand", "character", CONFIRMED, role="npc")],
            source="dm",
        )  # fmt: skip
        self.ids = {e.name: e.id for e in await self.memory.entities(GUILD, self.campaign.id)}

    async def queue(self) -> Counter[str]:
        found = [bg.Found(n, "npc", (), (), "") for n in self.ids]
        lost: Counter[str] = Counter()
        await ui_bg.queue_links(
            self.bot,
            self.memory,
            self.campaign,
            found,
            [
                [
                    bg.Connection(
                        "Sister Mara",
                        "knows",
                        "Ulric Stonehand",
                        "Sister Mara knows Ulric Stonehand",
                    )
                ]
            ],
            set(),
            dropped=lost,
            upload="Lore, 1 Jan",
        )
        return lost

    async def ask(self) -> tuple[Any, Any, str]:
        it = self.it()
        asked = await ui_bg.offer_which(it, self.campaign.id)
        self.assertTrue(asked)
        sent = it.followup.send.await_args
        assert sent is not None
        return it, sent.kwargs["view"], str(sent.args[0])

    async def test_it_waits_and_the_card_names_both_maras_and_uses_the_bare_name(self) -> None:
        lost = await self.queue()
        self.assertEqual((lost["which_waiting"], lost["which_one"]), (1, 0))
        self.assertEqual(await self.store.count(GUILD, self.campaign.id), 1)
        _, view, text = await self.ask()
        self.assertIn("Which Mara is this?", text)
        self.assertEqual(
            [b.label for b in view.children][:3], ["Mara Ashgrove", "Mara Vell", "❌ Neither"]
        )

    async def test_a_pick_makes_it_a_ready_connection_that_can_be_kept(self) -> None:
        await self.queue()
        _, view, _ = await self.ask()
        press = self.it()
        with patch("dmbot.ui.name_background.offer_ready", new=AsyncMock()):
            await view.children[1].callback(press)  # Mara Vell
        (w,) = await self.store.waiting(GUILD, self.campaign.id)
        self.assertEqual(
            (w.subject, w.object, w.ready, w.upload),
            ("Mara Vell", "Ulric Stonehand", True, "Lore, 1 Jan"),
        )
        # the pair was written with Mara first or second as the text said it
        self.assertEqual(await self.store.which_waiting(GUILD, self.campaign.id), [])
        done = await keep.keep_all(self.memory, self.store, GUILD, self.campaign.id, [w])
        self.assertEqual(len(done.kept), 1)

    async def test_neither_drops_it_and_two_presses_answer_once(self) -> None:
        await self.queue()
        await self.ask()
        (question,) = await self.store.which_waiting(GUILD, self.campaign.id)
        a = await self.store.pick_which(GUILD, self.campaign.id, question.id, None)
        b = await self.store.pick_which(GUILD, self.campaign.id, question.id, None)
        self.assertEqual((a, b), ("done", "gone"))
        self.assertEqual(await self.store.count(GUILD, self.campaign.id), 0)
        self.assertEqual(await self.store.waiting(GUILD, self.campaign.id), [])

    async def test_a_pick_that_is_not_a_candidate_is_refused(self) -> None:
        await self.queue()
        (question,) = await self.store.which_waiting(GUILD, self.campaign.id)
        refused = await self.store.pick_which(
            GUILD, self.campaign.id, question.id, self.ids["Ulric Stonehand"]
        )
        self.assertEqual(refused, "gone")
        self.assertEqual(len(await self.store.which_waiting(GUILD, self.campaign.id)), 1)

    async def test_a_candidate_that_is_refused_leaves_nothing_to_ask(self) -> None:
        await self.queue()
        async with self.db.guild(GUILD) as conn:  # (the DM answered "not a name" to one Mara)
            await conn.execute(
                "UPDATE memory_entities SET status = 'rejected' WHERE guild_id = %s AND id = %s",
                (GUILD, self.ids["Mara Vell"]),
            )
        self.assertEqual(await self.store.which_waiting(GUILD, self.campaign.id), [])
        self.assertEqual(await self.store.count(GUILD, self.campaign.id), 0)

    async def test_a_full_queue_keeps_the_question_and_says_full(self) -> None:
        from unittest.mock import patch as _patch

        await self.queue()
        (question,) = await self.store.which_waiting(GUILD, self.campaign.id)
        with _patch("dmbot.memory.backstory_links.MAX_WAITING", 0):
            result = await self.store.pick_which(
                GUILD, self.campaign.id, question.id, question.candidates[0][0]
            )
        self.assertEqual(result, "full")
        self.assertEqual(len(await self.store.which_waiting(GUILD, self.campaign.id)), 1)

    async def test_a_server_manager_who_is_not_a_dm_gets_only_dms_from_the_ready_button(
        self,
    ) -> None:
        """#2651 review: `_campaign_for` lets a server manager through; the button's own check
        must still refuse them, with the DM-only line, and show nothing from the queue."""
        button = links_ready.ReadyButton(self.campaign.id)
        manager = self.it(MANAGER)
        await button.callback(manager)
        self.assertIn(ui_bg.ONLY_DMS, str(manager.response.sent))
        manager.followup.send.assert_not_awaited()

    async def test_the_ready_button_is_for_the_dm_only(self) -> None:
        button = links_ready.ReadyButton(self.campaign.id)
        stranger = self.it(999)
        await button.callback(stranger)
        self.assertIn("campaign's DM", str(stranger.response.sent))
        stranger.followup.send.assert_not_awaited()  # nothing from the queue was shown


class PickEdges(unittest.TestCase):
    def test_a_name_that_fits_more_than_three_people_is_left_out_not_asked(self) -> None:
        listed = [bg.Found(f"Mara {w}", "npc", (), (), "") for w in ("A", "B", "C", "D")] + [
            bg.Found("Ulric Stonehand", "npc", (), (), "")
        ]
        lost: Counter[str] = Counter()
        picks: list[bg.Pick] = []
        bg.keep_connections([[c("Mara", "knows", "Ulric")]], listed, {}, dropped=lost, picks=picks)
        self.assertEqual((picks, lost["which_one"]), ([], 1))
