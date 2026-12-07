"""0663_clock_marks

The DM's marks on the game clock: "today is the 10th day of summer" (#5416, docs/design/
fact_times.md 2.4a and 6, slice 7b).
"""

from __future__ import annotations

import importlib

# A mark pins one game day to a place in a season or a moon (`timebot.marks`). The campaign's marks
# are a short list (at most one per cycle and "which one"), kept as the JSON `marks_to_json` writes
# in one new column beside the calendar columns, and read whole with `marks_from_json` (a value that
# no longer reads counts as no marks). `marks_undo` is the list as it was before the last change
# (empty text for "no marks", NULL for nothing to undo), for the ↩ Undo under it. Nothing fills
# either yet and `marks` has a default, so no row changes and no row-level security is opened. They
# sit on a row that is already isolated, backed up and moved with its campaign: nothing new for
# `campaigns/tables.py` or the move cascade.
SQL = r"""
    ALTER TABLE game_clocks
        ADD COLUMN marks TEXT NOT NULL DEFAULT ''
            CHECK (char_length(marks) <= 2000),
        ADD COLUMN marks_undo TEXT CHECK (char_length(marks_undo) <= 2000);
    """


# The DM-only clock door gives the marks too, so the website can show them; the page reads them
# from there and never holds them. Rebuilt from 0653's own text (which already carries the
# calendar definition), so the DM-only check cannot drift and nothing 0653 added is lost, with the
# replacement asserted. The search path is set again by that text, as every replaced door does.
_OLD = importlib.import_module("dmbot.migrations.0653_clock_custom_calendar")
_KEYS = "'def', clock.calendar_def);"
assert _OLD.CLOCK_DOOR.count(_KEYS) == 1
CLOCK_DOOR = _OLD.CLOCK_DOOR.replace(
    _KEYS, "'def', clock.calendar_def,\n            'marks', clock.marks);"
)

SQL = SQL + CLOCK_DOOR

ISOLATED_TABLES: tuple[str, ...] = ()
# (the door keeps its place in the web role's list: 0516 registered it)
