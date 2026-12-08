"""0657_lore_when_said

The lore read's time words for a visit, waiting with its connection (#5398; Supervisor's ruling on
it, fact_times.md 2.10).
"""

from __future__ import annotations

# A lore connection waits in `backstory_links` until the DM keeps it, and is no claim, so slice 2's
# `memory_claims.when_said` never reaches it. The reader's words for when a visit happened ("two
# days ago", "on Day 3") wait here, checked against the row's quote, and go to the kept relation's
# `when_words`. A document is never watched, so there is no `seen` beside it. The default is ''
# and no row is filled, so nothing changes and no row-level security is opened. The table is kept
# out of backups as a wait (`campaigns/tables.py`) and moves with its campaign by its foreign key.
SQL = r"""
    ALTER TABLE backstory_links
        ADD COLUMN when_said TEXT NOT NULL DEFAULT ''
            CHECK (char_length(when_said) <= 200);
"""
