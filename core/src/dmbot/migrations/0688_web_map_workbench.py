"""0688_web_map_workbench

The website's map workbench, first part (#5523, MapBot layers slice 5a; docs/design/mapbot_layers.md
§4.2): the DM sets a map's scale by clicking two points and typing the distance between them, and
drags a pin to where the place really is.

Two actions go on the queue door, in the `maps-*` family (0487), filed under no name, no target and
no flag; the door checks only each text's shape and the bot checks the rest again (the DM, the map,
the pin, the picture's size):
- `maps-scale`: `<map id> x1 y1 x2 y2 <distance> <feet|miles>`: two points as fractions of the
  picture (0 to 1, up to 4 decimals) and the distance between them (up to 6 digits, up to 2
  decimals). The page never sends a pixel scale: the bot works it out from the picture's own size.
- `maps-pin`: `<map id> <pin id> x y`: the pin's new place as fractions of the picture.
The change is one batch, so the page's ↩ Undo (`maps-undo`) takes it back. The queue door's lists,
shape check and the table's action list are read back as they are and each anchor must be found
exactly the number of times given. No row changes.
"""

from __future__ import annotations

ACTIONS = ("maps-scale", "maps-pin")
_MAP = "[0-9a-f]{32}"
_FRAC = r"(0|1|0\.[0-9]{1,4}|1\.0{1,4})"  # 0 to 1, at most 4 decimals
_QUEUE_SWAPS = (
    # the allowed actions, the actions without a flag, and the ones filed under no name
    (
        "'clock-mark-clear', 'maps-use'",
        "'clock-mark-clear', 'maps-scale', 'maps-pin', 'maps-use'",
        3,
    ),
    # the texts' shapes
    (
        "           OR (act = 'visit-when'\n",
        f"           OR (act = 'maps-scale' AND clean !~ '^{_MAP} ({_FRAC} ){{4}}"
        f"[0-9]{{1,6}}(\\.[0-9]{{1,2}})? (feet|miles)$')\n"
        f"           OR (act = 'maps-pin' AND clean !~ '^{_MAP} {_MAP} {_FRAC} {_FRAC}$')\n"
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
