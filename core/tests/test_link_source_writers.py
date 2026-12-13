"""Who writes a kept connection's source (#3742): every writer keeps a connection the lore read
queued, and passes the kind that read decided (`c.upload_kind`: own writing only for a DM's
upload, #5519), never one of its own, so the graph-improvement poster can trust `own_writing`. A
new caller (a shared adventure's reader) must be added here on purpose, with the kind it really
is. Pure: reads the source files only."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "dmbot"
# Each file that may record a link source, and the kind it must say (a new reader of other
# material is added here with `UPLOAD_UNKNOWN`, on purpose).
ALLOWED = {
    "ui/name_background.py": "c.upload_kind",  # the 📜 card's keep: the waiting link's own kind
    "memory/backstory_keep.py": "c.upload_kind",  # keeps a link with the kind its read decided
}
STORE = "memory/store.py"


class TheWriters(unittest.TestCase):
    def test_only_the_lore_reads_keeps_record_a_link_source_with_the_reads_kind(self) -> None:
        callers: dict[str, list[str]] = {}
        for path in SRC.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            calls = re.findall(r"record_link_source\((.*?)\)\s*(?:#|\n)", text, re.S)
            name = path.relative_to(SRC).as_posix()
            if calls and name != STORE:
                callers[name] = calls
        self.assertEqual(set(callers), set(ALLOWED))
        for name, calls in callers.items():
            for call in calls:
                self.assertIn(f"kind={ALLOWED[name]}", call.replace(" ", ""), name)

    def test_only_the_store_inserts_link_sources(self) -> None:
        writers = {
            path.relative_to(SRC).as_posix()
            for path in SRC.rglob("*.py")
            if "INSERT INTO memory_link_sources" in path.read_text(encoding="utf-8")
            and "migrations" not in path.parts
        }
        self.assertEqual(writers, {STORE})


if __name__ == "__main__":
    unittest.main()
