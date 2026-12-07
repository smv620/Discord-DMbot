"""0658_which_when_said

A "Which one?" lore visit keeps its time words through the DM's pick (#5402, before fact_times
slice 4).
"""

from __future__ import annotations

# A lore connection whose one end fits several names ("Which Mara?") waits in `backstory_which`
# until the DM picks, then joins `backstory_links` (0657 gave that table `when_said`). Without the
# words here a picked visit was kept as "no time said", so once visits are ordered by time it could
# become the newest though its words said it was old (rule 4). The words wait here, as checked
# against the quote when the question was made, and go on with the pick. The default is '' and no
# row is filled, so nothing changes and no row-level security is opened. The table is kept out of
# backups as a wait (`campaigns/tables.py`) and moves with its campaign by its foreign key.
SQL = r"""
    ALTER TABLE backstory_which
        ADD COLUMN when_said TEXT NOT NULL DEFAULT ''
            CHECK (char_length(when_said) <= 200);
"""
