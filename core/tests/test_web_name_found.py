"""What made a waiting name a name, on the website's name card (#5144, migration 0616): how it was
heard, its other spellings, DMbot's guess and the one line that made it a name (never for a speaker
who no longer agrees), in Discord's words and order. Invented names throughout."""

from __future__ import annotations

import unittest
from typing import Any, cast

from dmbot.consent import TERMS_VERSION
from dmbot.memory import name_reader, name_words
from dmbot.memory.models import CONFIRMED
from dmbot.memory.name_found import NameFound
from dmbot.recaps import name_answers as na
from dmbot.transcript.models import Line, line_ref
from dmbot.transcript.store import TranscriptStore
from dmbot.ui import names as ui_names
from dmbot.web import name_checks as web_checks
from dmbot.web import sessions
from dmbot.web.discord import DiscordUser
from dmbot.web.recaps import RecapError, _scoped
from tests.test_recap_web import BOB, NOW
from tests.test_web_api import ALICE, THURSDAY
from tests.test_web_name_checks import AT, GUILD, WithChecks


class TheFoundCard(WithChecks):
    async def line_for(self, speaker: int, text: str) -> str:
        sid = await TranscriptStore(self.db).open_session(GUILD, self.one.id, AT)
        line = Line(4000, speaker, text, text)
        await TranscriptStore(self.db).add_lines(GUILD, sid, [line])
        return line_ref(sid, line.started_ms, speaker)

    async def agree(
        self,
        *users: int,
        leave: tuple[int, ...] = (),
        terms: int = TERMS_VERSION,
        outside: str | None = None,
    ) -> None:
        async with self.db.guild(GUILD) as conn:
            for user in users:
                await conn.execute(
                    "INSERT INTO consent (guild_id, user_id, granted_at, terms_version, outside_to)"
                    " VALUES (%s, %s, 0, %s, %s) ON CONFLICT DO NOTHING",
                    (GUILD, user, terms, outside),
                )
            for user in leave:
                await conn.execute(
                    "DELETE FROM consent WHERE guild_id = %s AND user_id = %s", (GUILD, user)
                )

    async def card(self, *, outside: str | None = None) -> dict[str, Any]:
        got = await web_checks.read_checks(self.web, self.session, self.ref, outside_engine=outside)
        (card,) = got["names"]
        return dict(card)

    async def one_line(self) -> str:
        harrow = await self.suggest("Harrow")
        ref = await self.line_for(ALICE.id, "We rode to Harrow at dawn")
        await self.keep(harrow, "introduced", ref, times=2)
        return harrow

    async def keep(
        self, entity: str, how: str, ref: str | None, *, times: int, typed: int = 0
    ) -> None:
        await NameFound(self.db).keep(
            GUILD, self.one.id, entity, how, ref, times=times, typed=typed
        )

    async def described(
        self, name: str, said: str, *, source: str = "background", **kw: Any
    ) -> str:
        written = await self.memory.add_entity(
            GUILD, self.one.id, type="place", name=name, source=source,
            description="Used in a recap", described=said, **kw,
        )  # fmt: skip
        return written.value.id

    async def test_a_singled_out_card_says_so_in_discords_line_and_asks_no_new_name(self) -> None:
        """#5175: the card's heard line is Discord's 🔖 line, the quote the story's own words."""
        mine = await self.described("Gemstone mine", "gemstone mine")
        await self.answers.link(GUILD, self.one.id, AT, [mine])
        await self.keep(mine, name_reader.SINGLED_OUT, None, times=4)
        (card,) = (await self.listed())["names"]
        heard = card["found"]["heard"]
        self.assertEqual(card["found"]["how"], "singled_out")
        self.assertEqual(heard, name_words.singled_line("gemstone mine", 4))
        self.assertEqual(heard, ui_names.singled_line("gemstone mine", 4))  # (nothing to escape)
        self.assertTrue(heard.startswith("🔖 Not a name, but the story keeps coming back to it:"))
        self.assertIn("(heard 4 times)", heard)
        self.assertEqual(
            name_words.singled_line("a *bold* word", 1, mark=lambda t: t.replace("*", "")),
            "🔖 Not a name, but the story keeps coming back to it: \u201ca bold word\u201d "
            "(heard once).",
        )

    async def test_a_name_that_is_not_singled_out_keeps_the_heard_line(self) -> None:
        await self.one_line()
        (card,) = (await self.listed())["names"]
        self.assertTrue(card["found"]["heard"].startswith("Heard "))

    async def described_ids(self, who: Any, *ids: str) -> Any:
        async with self.web.user(who.user_id, session=who.id_hash) as conn:
            await _scoped(conn, GUILD)
            cur = await conn.execute(
                "SELECT dmbot_web_described(%s, %s, %s) AS r", (GUILD, self.one.id, list(ids))
            )
            found = await cur.fetchone()
        return found["r"] if found else None

    async def test_the_door_marks_only_described_entries_and_hides_held_back_ones_from_players(
        self,
    ) -> None:
        mine = await self.described("Gemstone mine", "gemstone mine", source="dm", status=CONFIRMED)
        held = await self.described(
            "Old cellar", "old cellar", source="dm", status=CONFIRMED, hidden_from_players=True
        )
        plain = await self.known("Bryn Shander")
        ids = (mine, held, plain, "0" * 32)
        self.assertEqual(await self.described_ids(self.session, *ids), sorted([mine, held]))
        player = await sessions.find(
            self.web,
            await sessions.sign_in(self.web, cast(DiscordUser, BOB), [THURSDAY], now=NOW, days=30),
            now=NOW,
        )
        assert player is not None
        self.assertEqual(await self.described_ids(player, *ids), [mine])

    async def test_a_found_name_carries_how_it_was_heard_and_the_line_that_made_it(self) -> None:
        harrow = await self.suggest("Harrow")
        await self.memory.add_alias(
            GUILD, self.one.id, harrow, "Haro", kind="misheard", source="scan"
        )
        ref = await self.line_for(ALICE.id, "We rode to Harrow at dawn")
        await self.keep(harrow, "introduced", ref, times=5)
        await self.agree(ALICE.id)
        (card,) = (await self.listed())["names"]
        found = card["found"]
        self.assertEqual((found["how"], found["times"], found["typed"]), ("introduced", 5, 0))
        self.assertEqual(found["also"], ["Haro"])
        self.assertEqual(found["heard"], "Heard 5 times, sometimes as Haro.")
        self.assertEqual(found["heard"], name_words.heard_line(5, 0, ["Haro"]))
        self.assertIsNone(found["guess"])  # (a concept has no kind to guess)
        self.assertEqual(found["line"]["text"], "We rode to Harrow at dawn")
        self.assertIn("speaker", found["line"])

    async def test_a_speaker_who_no_longer_agrees_leaves_the_line_out_and_nothing_in_its_place(
        self,
    ) -> None:
        harrow = await self.suggest("Harrow")
        ref = await self.line_for(ALICE.id, "We rode to Harrow at dawn")
        await self.keep(harrow, "typed", ref, times=2, typed=1)
        await self.agree(ALICE.id, leave=(ALICE.id,))
        (card,) = (await self.listed())["names"]
        self.assertIsNone(card["found"]["line"])
        self.assertEqual(card["found"]["heard"], "Typed once in chat, and heard once.")
        self.assertNotIn("We rode", repr(card))

    async def test_a_name_with_no_found_row_is_todays_card_and_the_sure_ones_come_first(
        self,
    ) -> None:
        plain = await self.suggest("Aaron")
        scanned = await self.suggest("Bree")
        sure = await self.suggest("Cael")
        await self.keep(scanned, "scan", None, times=9)
        await self.keep(sure, "introduced", None, times=1)
        names = (await self.listed())["names"]
        self.assertEqual([n["name"] for n in names], ["Cael", "Bree", "Aaron"])
        self.assertNotIn("found", names[2])
        self.assertEqual(names[2]["id"], plain)

    async def test_the_guess_is_the_kind_it_was_given_when_it_was_read(self) -> None:
        place = await self.memory.add_entity(
            GUILD, self.one.id, type="place", name="Thornwick", source="scan", description="x"
        )
        await self.answers.link(GUILD, self.one.id, AT, [place.value.id])
        await self.keep(place.value.id, "place", None, times=3)
        (card,) = (await self.listed())["names"]
        self.assertEqual(card["found"]["guess"], "place")

    async def test_the_line_follows_the_bots_consent_rule_not_any_consent_row(self) -> None:
        """Current wording, and for the outside company while one hears the voices
        (`consent._select`, as the card's `first_places` reads it)."""
        await self.one_line()
        await self.agree(ALICE.id, terms=TERMS_VERSION - 1)  # (agreed to older wording only)
        self.assertIsNone((await self.card())["found"]["line"])

    async def test_an_outside_company_that_is_not_the_one_agreed_to_shows_no_words(self) -> None:
        await self.one_line()
        await self.agree(ALICE.id, outside="company-a")
        self.assertIsNone((await self.card(outside="company-b"))["found"]["line"])
        shown = (await self.card(outside="company-a"))["found"]["line"]
        self.assertEqual(shown["text"], "We rode to Harrow at dawn")

    async def test_a_speaker_who_only_confirmed_an_import_or_who_refused_shows_no_words(
        self,
    ) -> None:
        """The card reads `consent.consenting` for this line, so an import confirmation alone does
        not show it, and a refusal on record never does: the two places agree."""
        await self.one_line()
        async with self.db.guild(GUILD) as conn:
            await conn.execute(
                "INSERT INTO import_consents (guild_id, campaign_id, id, import_id, user_id, basis,"
                " confirmed_by, confirmed_at, terms_version) VALUES (%s, %s, %s, 'i1', %s,"
                " 'uploader_confirmed', %s, 0, %s)",
                (GUILD, self.one.id, "a" * 32, ALICE.id, ALICE.id, TERMS_VERSION),
            )
        self.assertIsNone((await self.card())["found"]["line"])
        async with self.db.guild(GUILD) as conn:
            await conn.execute(
                "INSERT INTO consent_refusals (guild_id, user_id, kind, refused_at)"
                " VALUES (%s, %s, 'declined', 0)",
                (GUILD, ALICE.id),
            )
        self.assertIsNone((await self.card())["found"]["line"])


class TheWords(unittest.TestCase):
    """`name_words` is what both cards share: the same words and order."""

    def test_the_heard_line_is_discords(self) -> None:
        also = ["Rothgar", "hroth gar", "Rothgard", "Rotgar"]
        self.assertEqual(
            name_words.heard_line(5, 0, also),
            "Heard 5 times, sometimes as Rothgar, hroth gar or Rothgard and 1 more.",
        )
        self.assertEqual(name_words.heard_line(1, 0, []), "Heard once.")
        self.assertEqual(
            name_words.heard_line(3, 1, ["Rothgar"], mark=lambda a: f"*{a}*"),
            "Typed once in chat, and heard 2 times, sometimes as *Rothgar*.",
        )
        self.assertEqual(
            name_words.heard_line(2, 0, [], written=True), "Found 2 times in your text."
        )


class FakeConsent:
    """Who counts as recorded: only the people given (the bot's `Consent.recorded_in`)."""

    def __init__(self, *people: int) -> None:
        self.people = frozenset(people)

    async def recorded_in(self, guild_id: int, campaign_id: str) -> frozenset[int]:
        return self.people


class TheYes(TheFoundCard):
    """The yes on a name with a found row (#5144 slice B): the other spellings heard become rules,
    this session's transcript follows, one Undo takes it all back, and the poll says so."""

    async def start(self) -> tuple[str, str]:
        # (a table with a player character: the gate holds a new entry for a party that exists, and
        # an empty party sees only common knowledge, so the lines would be "later")
        await self.memory.add_entity(
            GUILD, self.one.id, type="character", name="Mira", source="dm",
            role="player_character", status="confirmed",
        )  # fmt: skip
        harrow = await self.suggest("Hrothgar Hall")
        await self.memory.add_alias(
            GUILD, self.one.id, harrow, "Rothgar Hall", kind="misheard", source="scan"
        )
        sid = await TranscriptStore(self.db).open_session(GUILD, self.one.id, AT)
        line = Line(4000, ALICE.id, "We rode to Rothgar Hall at dawn", "We rode to Rothgar Hall")
        await TranscriptStore(self.db).add_lines(GUILD, sid, [line])
        await self.keep(harrow, "introduced", line_ref(sid, line.started_ms, ALICE.id), times=3)
        return harrow, sid

    async def yes(self, harrow: str) -> tuple[str, na.Kept]:
        await self.ask(harrow, action="confirm", kind="place")
        answer = await self.answers.claim_next(GUILD)
        assert answer is not None
        kept = na.Kept()
        tools = na.HeardTools(TranscriptStore(self.db), FakeConsent(ALICE.id))
        why = await na.apply(self.memory, GUILD, {ALICE.id}, answer, kept, self.answers, tools)
        await self.answers.finish(GUILD, answer, error=why, kept=kept if kept.batch else None)
        return why, kept

    async def test_a_yes_makes_rules_fixes_the_session_and_says_so(self) -> None:
        harrow, sid = await self.start()
        why, kept = await self.yes(harrow)
        self.assertEqual(why, "")
        assert kept.batch is not None
        parsed = na.read_yes_note(kept.note)
        assert parsed is not None
        self.assertEqual(parsed[0:3], ("fixed", "place", "Hrothgar Hall"))
        self.assertEqual(parsed[3], ["Rothgar Hall"])
        read = await web_checks.read_answer(self.web, self.session, self.ref, harrow)
        self.assertEqual(read["state"], "done")
        self.assertEqual(read["batch"], kept.batch)
        self.assertEqual(read["fixed"], "fixed")
        self.assertEqual(read["rules"], ["Rothgar Hall"])
        self.assertIn("now reads as Hrothgar Hall, in this session's transcript", read["note"])
        lines = await TranscriptStore(self.db).lines(GUILD, sid)
        self.assertIn("Hrothgar Hall", lines[0].text)

    async def test_the_undo_puts_the_name_the_lines_and_what_made_it_a_name_back(self) -> None:
        harrow, sid = await self.start()
        _why, kept = await self.yes(harrow)
        await self.ask(harrow, action="undo", batch=kept.batch)
        answer = await self.answers.claim_next(GUILD)
        assert answer is not None
        tools = na.HeardTools(TranscriptStore(self.db), FakeConsent(ALICE.id))
        why = await na.apply(self.memory, GUILD, {ALICE.id}, answer, None, self.answers, tools)
        await self.answers.finish(GUILD, answer, error=why)
        self.assertEqual(why, "")
        entity = await self.memory.entity(GUILD, self.one.id, harrow)
        assert entity is not None
        self.assertEqual(entity.status, "proposed")
        lines = await TranscriptStore(self.db).lines(GUILD, sid)
        self.assertIn("Rothgar Hall", lines[0].text)
        found = (await self.memory.name_found(GUILD, self.one.id, [harrow])).get(harrow)
        assert found is not None
        self.assertEqual((found.how, found.times), ("introduced", 3))
        (card,) = (await self.listed())["names"]
        self.assertEqual(card["found"]["how"], "introduced")

    async def test_a_name_with_no_found_row_keeps_todays_yes(self) -> None:
        plain = await self.suggest("Aaron")
        await self.ask(plain, action="confirm", kind="place")
        answer = await self.answers.claim_next(GUILD)
        assert answer is not None
        kept = na.Kept()
        tools = na.HeardTools(TranscriptStore(self.db), FakeConsent(ALICE.id))
        why = await na.apply(self.memory, GUILD, {ALICE.id}, answer, kept, self.answers, tools)
        self.assertEqual((why, kept.batch), ("", None))


class TheRulesWord(TheFoundCard):
    """`rulesWord` on a waiting name the reader found that is a rules word (#5240): the three
    conditions each alone, the one-name page, and a failed lookup."""

    async def kept(self, name: str, how: str = "introduced") -> str:
        entity = await self.suggest(name)
        await self.keep(entity, how, None, times=2)
        return entity

    async def test_a_reader_found_rules_word_carries_it(self) -> None:
        await self.kept("Insight")
        self.assertIs((await self.card())["rulesWord"], True)

    async def test_a_name_that_is_not_a_rules_word_gives_none(self) -> None:
        await self.kept("Harrow")  # (not a rules word)
        self.assertNotIn("rulesWord", await self.card())

    async def test_only_the_readers_four_reasons_carry_it(self) -> None:
        for how in ("introduced", "addressed", "place", "spoken_of"):
            with self.subTest(how=how):
                entity = await self.kept("Insight", how)
                got = {n["id"]: n for n in (await self.listed())["names"]}
                self.assertIs(got[entity]["rulesWord"], True)
                await self.memory.set_entity_status(
                    GUILD, self.one.id, entity, "rejected", source="dm"
                )
        entity = await self.kept("Insight", "typed")
        got = {n["id"]: n for n in (await self.listed())["names"]}
        self.assertNotIn("rulesWord", got[entity])

    async def test_a_failure_on_the_second_card_leaves_no_card_with_it(self) -> None:
        from unittest import mock

        await self.kept("Insight")
        await self.kept("Stealth")
        real = name_reader.rules_word
        calls = []

        def second_fails(*args: Any) -> bool:
            calls.append(args)
            if len(calls) == 2:
                raise RuntimeError("boom")
            return real(*args)

        with mock.patch.object(name_reader, "rules_word", side_effect=second_fails):
            names = (await self.listed())["names"]
        self.assertEqual(len(names), 2)
        self.assertTrue(all("rulesWord" not in n for n in names))

    async def test_a_name_the_scan_found_gives_none(self) -> None:
        await self.kept("Insight", "scan")
        self.assertNotIn("rulesWord", await self.card())

    async def test_a_singled_out_name_gives_none(self) -> None:
        await self.kept("Insight", "singled_out")
        self.assertNotIn("rulesWord", await self.card())

    async def test_a_name_with_no_found_row_gives_none(self) -> None:
        await self.suggest("Insight")
        self.assertNotIn("rulesWord", await self.card())

    async def test_the_one_name_page_sends_it_too(self) -> None:
        from dmbot.web import who_names

        entity = await self.kept("Insight")
        got = await who_names.read_one(self.web, self.session, self.ref, entity)
        self.assertIs(got["rulesWord"], True)

    async def test_a_failed_lookup_sends_the_card_without_it(self) -> None:
        from unittest import mock

        await self.kept("Insight")
        with mock.patch.object(name_reader, "rules_word", side_effect=RuntimeError("boom")):
            card = await self.card()
        self.assertNotIn("rulesWord", card)
        self.assertEqual(card["name"], "Insight")


class TheSoundsLike(TheFoundCard):
    """ "Sounds like X" on the website's card, worked out at read time with Discord's own code and a
    DM-only door (#5215)."""

    async def card_of(self, name: str) -> dict[str, Any]:
        names = (await self.listed())["names"]
        return next(n for n in names if n["name"] == name)

    async def test_a_one_letter_difference_from_a_known_name_is_offered(self) -> None:
        known = await self.known("Explorer's League", "faction")
        await self.suggest("Explorer League")
        card = await self.card_of("Explorer League")
        self.assertEqual(
            card["soundsLike"], {"id": known, "name": "Explorer's League", "spelled": False}
        )

    async def test_a_name_nothing_sounds_like_has_none(self) -> None:
        await self.known("Oakmere", "place")
        await self.suggest("Brannoch")
        self.assertIsNone((await self.card_of("Brannoch"))["soundsLike"])

    async def test_a_secret_known_name_is_never_sent(self) -> None:
        await self.known("Explorer's League", "faction", secret=True)
        await self.suggest("Explorer League")
        self.assertIsNone((await self.card_of("Explorer League"))["soundsLike"])

    async def test_a_known_name_renamed_since_shows_its_new_name(self) -> None:
        known = await self.known("Explorer's League", "faction")
        await self.suggest("Explorer League")
        await self.memory.rename_entity(GUILD, self.one.id, known, "Explorers League", source="dm")
        card = await self.card_of("Explorer League")
        self.assertEqual(card["soundsLike"]["id"], known)
        self.assertEqual(card["soundsLike"]["name"], "Explorers League")

    async def test_a_name_spelled_out_at_the_table_says_so(self) -> None:
        await self.known("Explorer's League", "faction")
        written = await self.memory.add_entity(
            GUILD, self.one.id, type="concept", name="Explorer League", source="scan",
            description="Spelled out at the table: Explorer League",
        )  # fmt: skip
        await self.answers.link(GUILD, self.one.id, AT, [written.value.id])
        self.assertTrue((await self.card_of("Explorer League"))["soundsLike"]["spelled"])

    async def test_a_player_gets_no_list_at_all_so_no_match(self) -> None:
        await self.known("Explorer's League", "faction")
        await self.suggest("Explorer League")
        bob = await self.session_of_bob()
        with self.assertRaises(RecapError):
            await web_checks.read_checks(self.web, bob, self.ref)

    async def session_of_bob(self) -> Any:
        from dmbot.web import sessions
        from tests.test_recap_web import BOB, NOW
        from tests.test_web_api import THURSDAY

        token = await sessions.sign_in(self.web, cast(Any, BOB), [THURSDAY], now=NOW, days=30)
        found = await sessions.find(self.web, token, now=NOW)
        assert found is not None
        return found


class TheGuessOnEveryName(TheFoundCard):
    """DMbot's best guess rides on every waiting name, found row or not (#5218)."""

    async def propose(self, name: str, **kw: object) -> str:
        written = await self.memory.add_entity(
            GUILD,
            self.one.id,
            name=name,
            description="Read from the story",
            **kw,  # type: ignore[arg-type]
        )
        await self.answers.link(GUILD, self.one.id, AT, [written.value.id])
        return written.value.id

    async def guesses(self) -> dict[str, object]:
        names = (await self.listed())["names"]
        assert all("guess" in n for n in names)
        return {n["name"]: n["guess"] for n in names}

    async def test_an_npc_from_the_story_reader_guesses_npc_with_no_found_row(self) -> None:
        await self.propose("Cerric", type="character", role="npc", source="extractor")
        await self.propose("Thornwick", type="place", source="extractor")
        got = await self.guesses()
        self.assertEqual((got["Cerric"], got["Thornwick"]), ("npc", "place"))
        names = (await self.listed())["names"]
        self.assertTrue(all("found" not in n for n in names))

    async def test_the_scans_concept_fallback_and_a_player_character_have_no_guess(self) -> None:
        await self.propose("Ferrin", type="concept", source="scan")
        await self.propose("Mira", type="character", role="player_character", source="extractor")
        await self.propose("Odd", type="character", role="npc", source="dm")  # (not a reader's)
        got = await self.guesses()
        self.assertEqual((got["Ferrin"], got["Mira"], got["Odd"]), (None, None, None))

    async def test_a_name_with_a_found_row_carries_the_same_guess_inside_found_too(self) -> None:
        place = await self.propose("Thornwick", type="place", source="scan")
        await self.keep(place, "place", None, times=3)
        (card,) = (await self.listed())["names"]
        self.assertEqual((card["guess"], card["found"]["guess"]), ("place", "place"))


class TheCardGuess(unittest.TestCase):
    def test_the_story_reader_counts_for_the_card_but_not_for_auto_accept(self) -> None:
        self.assertEqual(name_words.card_guess("extractor", "character", "npc"), "npc")
        self.assertEqual(name_words.guess_kind("extractor", "character", "npc"), "")
        self.assertEqual(name_words.card_guess("dm", "place", None), "")
        self.assertEqual(name_words.card_guess("scan", "concept", None), "")
