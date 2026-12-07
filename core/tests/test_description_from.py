"""Where an entry's description words came from (#5333): each writer stores its mark with the words,
a join takes the less safe of two marks, the graph review's verdict carries the mark of the
description it found a quote in, and a backup keeps the marks (an older one restores them unknown).
Invented names and numbers; the store tests need Postgres."""

from __future__ import annotations

import unittest
from typing import Any

from dmbot.campaigns import CampaignError
from dmbot.campaigns.store import decode_backup, encode_backup
from dmbot.memory import description_from as dfrom
from dmbot.memory import graph_review as gr
from dmbot.memory._changes import ENTITIES, _description_marked
from dmbot.memory.models import PROPOSED, UPLOAD_OWN_WRITING, UPLOAD_UNKNOWN, NewName
from tests.test_memory_store import DM, GUILD_A, GUILD_B, MemoryTest

ADA, BRAM = 111_111_111_111_111_111, 222_222_222_222_222_222  # (invented speakers)


class TheJoin(unittest.TestCase):
    def test_the_less_safe_of_two_wins_in_the_ruled_order(self) -> None:
        upload, session = dfrom.uploaded(UPLOAD_OWN_WRITING), dfrom.heard([ADA])
        for a, b, joined in (
            (dfrom.BY_DM, upload, upload),
            (upload, dfrom.PICTURED, dfrom.PICTURED),
            (dfrom.PICTURED, session, session),
            (session, dfrom.BY_DM, session),
        ):
            with self.subTest(a=a, b=b):
                self.assertEqual(dfrom.least(a, b), joined)
                self.assertEqual(dfrom.least(b, a), joined)

    def test_unknown_on_either_side_is_unknown(self) -> None:
        self.assertIsNone(dfrom.least(dfrom.BY_DM, None))
        self.assertIsNone(dfrom.least(None, dfrom.heard([ADA])))

    def test_two_sessions_keep_everyone_who_spoke(self) -> None:
        self.assertEqual(
            dfrom.least(dfrom.heard([BRAM]), dfrom.heard([ADA, BRAM])), dfrom.heard([ADA, BRAM])
        )

    def test_two_uploads_of_different_kinds_are_of_unknown_kind(self) -> None:
        own, unknown = dfrom.uploaded(UPLOAD_OWN_WRITING), dfrom.uploaded(UPLOAD_UNKNOWN)
        self.assertEqual(dfrom.least(own, unknown), unknown)
        self.assertEqual(dfrom.least(own, own), own)

    def test_a_mark_holds_only_what_goes_with_its_source(self) -> None:
        with self.assertRaises(ValueError):
            dfrom.From("dmbot")  # (Supervisor's ruling on #5333: no such mark)
        with self.assertRaises(ValueError):
            dfrom.From(dfrom.DM, upload_kind=UPLOAD_OWN_WRITING)
        with self.assertRaises(ValueError):
            dfrom.From(dfrom.UPLOAD)  # (an upload says its kind)
        with self.assertRaises(ValueError):
            dfrom.From(dfrom.PICTURE, speakers=(ADA,))

    def test_the_columns(self) -> None:
        self.assertEqual(
            dfrom.columns(dfrom.heard([BRAM, ADA])),
            {
                "description_from": "session",
                "description_upload_kind": None,
                "description_speakers": [ADA, BRAM],
            },
        )
        self.assertEqual(dfrom.columns(None), dict.fromkeys(dfrom.COLUMNS))
        for mark in (dfrom.BY_DM, dfrom.uploaded(UPLOAD_UNKNOWN), dfrom.heard([ADA]), None):
            with self.subTest(mark=mark):
                self.assertEqual(dfrom.of_row(dfrom.columns(mark)), mark)


class TheWriteCheck(unittest.TestCase):
    """`Changes` refuses words with no mark, so a new writer can't forget to say."""

    def test_words_without_a_mark_are_refused(self) -> None:
        with self.assertRaises(ValueError):
            _description_marked(ENTITIES, {"description": "Carries a lantern."})

    def test_words_with_a_mark_even_unknown_pass(self) -> None:
        row = {"description": "Used in a recap", **dfrom.columns(None)}
        self.assertEqual(_description_marked(ENTITIES, row), row)

    def test_no_words_clear_the_mark(self) -> None:
        cleared = _description_marked(ENTITIES, {"description": " "})
        self.assertEqual({c: cleared[c] for c in dfrom.COLUMNS}, dict.fromkeys(dfrom.COLUMNS))

    def test_the_mark_is_written_whole(self) -> None:
        """A kind or speakers left from the words before are not these words' (the reviewer)."""
        row = _description_marked(ENTITIES, {"description": "x", "description_from": "dm"})
        self.assertEqual(
            {c: row[c] for c in dfrom.COLUMNS},
            {**dict.fromkeys(dfrom.COLUMNS), "description_from": "dm"},
        )

    def test_a_row_with_half_a_mark_reads_safely(self) -> None:
        self.assertEqual(
            dfrom.of_row({"description_from": "upload"}), dfrom.uploaded(UPLOAD_UNKNOWN)
        )
        self.assertIsNone(dfrom.of_row({"description_from": "session", "description_speakers": []}))
        self.assertIsNone(dfrom.heard_or_unknown(()))

    def test_a_write_without_a_description_is_untouched(self) -> None:
        self.assertEqual(_description_marked(ENTITIES, {"name": "Vell"}), {"name": "Vell"})


def fix(*descriptions: tuple[str, dfrom.From | None]) -> gr.Fix:
    sides = tuple(
        gr.Side(f"e{i}", f"Entry {i}", "character", words, description_from=mark)
        for i, (words, mark) in enumerate(descriptions)
    )
    return gr.Fix(1, gr.LINK, "linked Entry 0 to Entry 1: knows", sides)


def verdict(quote: str, *descriptions: tuple[str, dfrom.From | None]) -> gr.Verdict:
    raw = f'{{"fixes": [{{"fix": 1, "in_story": true, "quote": "{quote}"}}]}}'
    parsed = gr.parse(raw, [fix(*descriptions)])
    assert parsed is not None
    (got,) = parsed
    return got


class TheVerdict(unittest.TestCase):
    def test_a_quote_in_the_dms_note_says_so(self) -> None:
        got = verdict("an old friend", ("An old friend of the smith.", dfrom.BY_DM))
        self.assertEqual((got.sources, got.description_from), ((gr.DESCRIPTION,), dfrom.DM))

    def test_a_quote_in_a_note_of_unknown_source_is_unknown(self) -> None:
        got = verdict("an old friend", ("An old friend of the smith.", None))
        self.assertEqual(got.description_from, gr.UNKNOWN_FROM)

    def test_found_in_two_notes_it_is_the_less_safe_with_its_speakers(self) -> None:
        got = verdict(
            "an old friend",
            ("An old friend of the smith.", dfrom.BY_DM),
            ("Met in play: an old friend", dfrom.heard([ADA])),
        )
        self.assertEqual((got.description_from, got.description_speakers), (dfrom.SESSION, (ADA,)))

    def test_an_upload_note_carries_its_kind(self) -> None:
        got = verdict("an old friend", ("An old friend.", dfrom.uploaded(UPLOAD_OWN_WRITING)))
        self.assertEqual(
            (got.description_from, got.description_upload_kind), (dfrom.UPLOAD, UPLOAD_OWN_WRITING)
        )

    def test_the_stored_verdicts_carry_the_mark_for_the_poster(self) -> None:
        described = ("Met in play: an old friend", dfrom.heard([ADA]))
        got = verdict("an old friend", described)
        _, stored = gr.report_and_verdicts(
            "c" * 32, [fix(described)], [got], now=1_700_000_000, review_commit=None
        )
        (item,) = stored["items"]
        self.assertEqual(
            (
                item["description_from"],
                item["description_upload_kind"],
                item["description_speakers"],
            ),
            ("session", None, [ADA]),
        )

    def test_no_note_holding_it_leaves_it_empty(self) -> None:
        got = verdict("an old friend", ("A smith of Bryn Shander.", dfrom.BY_DM))
        self.assertFalse(got.in_story)
        self.assertIsNone(got.description_from)


class TheStore(MemoryTest):
    async def marks(self, entity_id: str, guild: int = GUILD_A) -> tuple[Any, ...]:
        async with self.db.guild(guild) as conn:
            cur = await conn.execute(
                "SELECT description, description_from, description_upload_kind,"
                " description_speakers FROM memory_entities WHERE id = %s",
                (entity_id,),
            )
            row = await cur.fetchone()
        assert row is not None
        return tuple(row.values())

    async def test_the_dms_note_is_the_dms_and_a_scans_is_unknown(self) -> None:
        mara = await self.add("Mara Vell", status=PROPOSED)
        await self.memory.set_note(GUILD_A, self.c, mara, "Carries a lantern.", source="dm")
        self.assertEqual(await self.marks(mara), ("Carries a lantern.", "dm", None, None))
        await self.memory.set_note(GUILD_A, self.c, mara, "Spelled out: Mara", source="scan")
        self.assertEqual(await self.marks(mara), ("Spelled out: Mara", None, None, None))

    async def test_undo_puts_the_old_mark_back_with_the_old_words(self) -> None:
        mara = await self.add("Mara Vell", status=PROPOSED)
        await self.memory.set_note(GUILD_A, self.c, mara, "Carries a lantern.", source="dm")
        later = await self.memory.set_note(GUILD_A, self.c, mara, "Spelled out", source="scan")
        assert later.batch is not None
        await self.memory.undo(GUILD_A, self.c, later.batch)
        self.assertEqual(await self.marks(mara), ("Carries a lantern.", "dm", None, None))

    async def test_a_scans_fixed_words_are_unknown(self) -> None:
        made = await self.add(
            "Brannoc", source="scan", status=PROPOSED, description="Heard 3 times"
        )
        self.assertEqual(await self.marks(made), ("Heard 3 times", None, None, None))

    async def test_a_name_from_an_upload_keeps_its_notes_mark(self) -> None:
        written = await self.memory.add_names(
            GUILD_A, self.c,
            [NewName("Mara Vell", "npc", PROPOSED, note='Background: "an old friend"',
                     note_from=dfrom.uploaded(UPLOAD_OWN_WRITING)),
             NewName("Brannoc", "npc", PROPOSED, note="Seen in a picture",
                     note_from=dfrom.PICTURED)],
            source="dm", entity_source="background",
        )  # fmt: skip
        mara, brannoc = written.value
        assert mara is not None and brannoc is not None
        self.assertEqual((await self.marks(mara))[1:3], ("upload", UPLOAD_OWN_WRITING))
        self.assertEqual((await self.marks(brannoc))[1:3], ("picture", None))

    async def test_naming_someone_unnamed_joins_the_label_and_the_note_as_unknown(self) -> None:
        added = await self.memory.add_unnamed(GUILD_A, self.c, what="a hooded figure")
        person = added.entity.id
        await self.memory.set_note(GUILD_A, self.c, person, "Carries a lantern.", source="dm")
        await self.memory.rename_entity(GUILD_A, self.c, person, "Vell", source="dm")
        description, mark, *_ = await self.marks(person)
        self.assertIn("Carries a lantern.", description)
        self.assertIsNone(mark)  # (the label's words have no recorded source)

    async def test_a_backup_keeps_the_marks_and_the_speakers_big_ids(self) -> None:
        mara = await self.add("Mara Vell", status=PROPOSED)
        await self.memory.set_note(GUILD_A, self.c, mara, "Carries a lantern.", source="dm")
        await self.memory.add_names(
            GUILD_A, self.c,
            [NewName("Brannoc", "npc", PROPOSED, note="Met in play: a guard",
                     note_from=dfrom.heard([ADA, BRAM]))],
            source="dm",
        )  # fmt: skip
        raw = encode_backup(await self.campaigns.export(GUILD_A, self.c))
        restored = await self.campaigns.import_backup(GUILD_B, decode_backup(raw), DM)
        copy = await self.snapshot(GUILD_B, restored.id)
        marks = {r["name"]: dfrom.of_row(r) for r in copy["memory_entities"]}
        self.assertEqual(
            (marks["Mara Vell"], marks["Brannoc"]), (dfrom.BY_DM, dfrom.heard([ADA, BRAM]))
        )

    async def test_undo_across_a_cleared_quote_still_takes_the_names_back(self) -> None:
        """The quote is blanked in the change log with its mark (the reviewer): Undo of the
        confirm, then of the names, finds the row as the log says."""
        written = await self.memory.add_names(
            GUILD_A, self.c,
            [NewName("Mara Vell", "npc", PROPOSED, note='Background: "an old friend"',
                     note_from=dfrom.uploaded(UPLOAD_OWN_WRITING))],
            source="dm", entity_source="background",
        )  # fmt: skip
        (mara,) = written.value
        assert mara is not None and written.batch is not None
        kept = await self.memory.confirm_kinds(GUILD_A, self.c, [mara], "npc", source="dm")
        self.assertEqual(await self.marks(mara), ("", None, None, None))
        assert kept.batch is not None
        await self.memory.undo(GUILD_A, self.c, kept.batch)
        await self.memory.undo(GUILD_A, self.c, written.batch)
        self.assertIsNone(await self.memory.entity(GUILD_A, self.c, mara))

    async def test_an_older_backup_with_no_marks_restores_them_unknown(self) -> None:
        mara = await self.add("Mara Vell", status=PROPOSED)
        await self.memory.set_note(GUILD_A, self.c, mara, "Carries a lantern.", source="dm")
        data = await self.campaigns.export(GUILD_A, self.c)
        older = [
            {k: v for k, v in r.items() if k not in dfrom.COLUMNS} if r["table"] == "entity" else r
            for r in data["sections"]["memory"]
        ]
        data = {**data, "sections": {**data["sections"], "memory": older}}
        restored = await self.campaigns.import_backup(GUILD_B, data, DM)
        copy = await self.snapshot(GUILD_B, restored.id)
        (row,) = [r for r in copy["memory_entities"] if r["name"] == "Mara Vell"]
        self.assertEqual(
            (row["description"], *(row[c] for c in dfrom.COLUMNS)),
            ("Carries a lantern.", None, None, None),
        )

    async def test_a_damaged_mark_refuses_the_backup(self) -> None:
        mara = await self.add("Mara Vell", status=PROPOSED)
        await self.memory.set_note(GUILD_A, self.c, mara, "Carries a lantern.", source="dm")
        for damage in (
            {"description_from": "dmbot"},  # (off the list)
            {"description_upload_kind": UPLOAD_OWN_WRITING},  # (a kind on the DM's note)
            {"description_speakers": [ADA]},  # (speakers on the DM's note)
            {"description_from": "upload"},  # (an upload with no kind)
            {"description_from": "session"},  # (a session with nobody recorded)
        ):
            with self.subTest(damage=damage):
                data = await self.campaigns.export(GUILD_A, self.c)
                damaged = [
                    {**r, **damage} if r["table"] == "entity" and r["name"] == "Mara Vell" else r
                    for r in data["sections"]["memory"]
                ]
                data = {**data, "sections": {**data["sections"], "memory": damaged}}
                with self.assertRaises(CampaignError):
                    await self.campaigns.import_backup(GUILD_B, data, DM)
