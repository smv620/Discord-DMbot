"""0664_web_clock_mark

The website sets and clears the DM's marks on the game clock (#5419, the web half of #5416,
fact_times.md 2.4a): "today is the 10th day of summer", as Discord's 📌 Mark today does
(`dm_screen/clock_marks.py`).

Two actions go on the queue door. `clock-mark`: the DM's words ("the 10th day of summer", 1 to 60
characters; the bot reads them with `mark_phrases.read_words`, the same strict reading Discord's
form uses) and `clock-mark-clear`: `season` or `moon` (the cycle whose mark is taken away). The bot
runs `ClockStore.set_mark` / `clear_mark`, which check that the caller is a DM of the campaign and
that it has a game clock. Filed under no name, no target and no flag; the door checks only the
shape and the bot checks the rest again. The marks themselves are read from the DM-only clock door
(`dmbot_web_game_clock`, 0663), so no read door is added. The queue door's lists, shape check and
the table's action list are read back as they are and each anchor must be found exactly the number
of times given. No row changes.
"""

from __future__ import annotations

ACTIONS = ("clock-mark", "clock-mark-clear")
_QUEUE_SWAPS = (
    # the allowed actions, the actions without a flag, and the ones filed under no name
    (
        "'route-undo', 'visit-when', 'maps-use'",
        "'route-undo', 'visit-when', 'clock-mark', 'clock-mark-clear', 'maps-use'",
        3,
    ),
    # the text's shape
    (
        "           OR (act = 'visit-when'\n",
        "           OR (act = 'clock-mark' AND clean !~ '^.{1,60}$')\n"
        "           OR (act = 'clock-mark-clear' AND clean !~ '^(season|moon)$')\n"
        "           OR (act = 'visit-when'\n",
        1,
    ),
)

# Quotes doubled: spliced into the single-quoted EXECUTE string below.
_ADDED = ", ".join(f"''{a}''::text" for a in ACTIONS)


def _dollar(text: str) -> str:
    return "$q$" + text + "$q$"


_STEPS = "".join(
    f"\n        def := pg_temp.swap_n(def, {_dollar(old)}, {_dollar(new)}, {n});"
    for old, new, n in _QUEUE_SWAPS
)

SQL = (
    r"""
    -- The allowed actions, read back from the table as it is and one more added at the end.
    DO $do$
    DECLARE
        d text;
    BEGIN
        SELECT pg_get_constraintdef(oid) INTO d FROM pg_constraint
            WHERE conname = 'name_actions_action_check' AND conrelid = 'name_actions'::regclass;
        IF (length(d) - length(replace(d, '])', ''))) <> 2 THEN
            RAISE EXCEPTION 'the action list did not have the expected shape';
        END IF;
        ALTER TABLE name_actions DROP CONSTRAINT name_actions_action_check;
        EXECUTE 'ALTER TABLE name_actions ADD CONSTRAINT name_actions_action_check '
            || replace(d, '])', ', """
    + _ADDED
    + r"""])');
    END
    $do$;

    CREATE OR REPLACE FUNCTION pg_temp.swap_n(def text, old text, new text, n integer) RETURNS text
    LANGUAGE plpgsql AS $f$
    BEGIN
        IF (length(def) - length(replace(def, old, ''))) <> length(old) * n THEN
            RAISE EXCEPTION 'not found % times: %', n, left(old, 80);
        END IF;
        RETURN replace(def, old, new);
    END
    $f$;

    DO $do$
    DECLARE
        def text;
    BEGIN
        SELECT pg_get_functiondef(p.oid) INTO def FROM pg_proc p
            WHERE p.pronamespace = current_schema()::regnamespace
              AND p.proname = 'dmbot_web_name_action_add';"""
    + _STEPS
    + r"""
        EXECUTE def;
    END
    $do$;
    """
)

ISOLATED_TABLES: tuple[str, ...] = ()

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = ()
