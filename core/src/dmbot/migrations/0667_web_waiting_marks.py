"""0667_web_waiting_marks

The website's waiting-visit question reads the DM's marks too (#5431, after #5423): "the 2nd day
of summer" in a marked summer is a day there as on Discord.
"""

from __future__ import annotations

import importlib

# `dmbot_web_waiting_when` (0666) gives the calendar setting with the waiting rows; it now gives the
# campaign's marks beside it (`game_clocks.marks`, 0663, the JSON `marks_to_json` writes), so the
# API runs the one pure function Discord's card runs (`place_words.happened_of`). Rebuilt from
# 0666's own text, so its DM-only check cannot drift, with each replacement asserted. Read only;
# the door keeps its place in the web role's list (0666 registered it).
_OLD = importlib.import_module("dmbot.migrations.0666_web_waiting_when")
_KEYS = "'def', clock.calendar_def);"
_CREATE = "CREATE FUNCTION dmbot_web_waiting_when("
assert _OLD.SQL.count(_KEYS) == 1
assert _OLD.SQL.count(_CREATE) == 1
SQL = _OLD.SQL.replace(
    _KEYS, "'def', clock.calendar_def,\n                'marks', clock.marks);"
).replace(_CREATE, "CREATE OR REPLACE FUNCTION dmbot_web_waiting_when(")

ISOLATED_TABLES: tuple[str, ...] = ()
