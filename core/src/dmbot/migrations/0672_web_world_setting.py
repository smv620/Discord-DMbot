"""0672_web_world_setting

The website sets where a campaign's story is set (#4292, the website half of #4173 slice 2b): one
more choice on the settings queue, `world`.
"""

from __future__ import annotations

# The settings queue (0197, last changed by 0671) lists its settings in the table's check and in the
# door's own allow-list and value checks, and keeps a value short. `world` is one of three shapes:
# `keep:<id>` (DMbot's guess, kept: the guess's own id, so a page from before a change can't keep
# another place), `world:<key>` (a world from the DM's list, by its key) or
# `own:<name>` (a world the DM typed, at most 80 characters as Discord's form takes). The door only
# checks the shape; the bot checks the key against the list and applies the same store calls as
# Discord's card (`keep_setting`, `choose_setting`), with their words when it refuses. No row
# changes. Each anchor must be found exactly the number of times given, so a drift stops the
# migration.
_SWAPS = (
    (
        "'ask_before_adding', 'channels_visibility') THEN",
        "'ask_before_adding', 'channels_visibility', 'world') THEN",
        1,
    ),
    (
        "OR (st = 'channels_visibility' AND val NOT IN ('people', 'everyone')) THEN",
        "OR (st = 'channels_visibility' AND val NOT IN ('people', 'everyone'))\n"
        "           OR (st = 'world'\n"
        "               AND val !~ '^(keep:[0-9a-f]{32}|world:[a-z_]{1,30}"
        "|own:[^[:cntrl:]]{1,80})$') THEN",
        1,
    ),
)


def _dollar(text: str) -> str:
    return "$q$" + text + "$q$"


_STEPS = "".join(
    f"\n        def := pg_temp.swap_n(def, {_dollar(old)}, {_dollar(new)}, {n});"
    for old, new, n in _SWAPS
)

SQL = (
    r"""
    DO $do$
    DECLARE
        d text;
    BEGIN
        SELECT pg_get_constraintdef(oid) INTO d FROM pg_constraint
            WHERE conname = 'setting_actions_setting_check'
              AND conrelid = 'setting_actions'::regclass;
        IF (length(d) - length(replace(d, '])', ''))) <> 2 THEN
            RAISE EXCEPTION 'the setting list did not have the expected shape';
        END IF;
        ALTER TABLE setting_actions DROP CONSTRAINT setting_actions_setting_check;
        EXECUTE 'ALTER TABLE setting_actions ADD CONSTRAINT setting_actions_setting_check '
            || replace(d, '])', ', ''world''::text])');
    END
    $do$;
    -- a world's name is longer than a switch's word, as the D&D Beyond invite is
    ALTER TABLE setting_actions DROP CONSTRAINT setting_actions_value_check;
    ALTER TABLE setting_actions
        ADD CONSTRAINT setting_actions_value_check
            CHECK (char_length(value)
                   <= CASE WHEN setting IN ('dndbeyond_invite', 'world') THEN 110 ELSE 40 END);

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
              AND p.proname = 'dmbot_web_setting_add';"""
    + _STEPS
    + r"""
        EXECUTE def;
    END
    $do$;
    """
)

# (The value check is written out again here with its present shape, 110 for the invite and now the
# world, else 40: a later migration that changes it reads this one's text first.)
ISOLATED_TABLES: tuple[str, ...] = ()

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = ()
