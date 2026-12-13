"""0680_web_links_ended

The relationships door says whether a connection has ended (#4585, the second half of #4569): an
old sighting reads "was in" on the website, as it does in Discord.
"""

from __future__ import annotations

# `dmbot_web_relationships` (a DM's Full View includes ended connections: its `is_dm OR ...
# to_session_at IS NULL`) now sends each connection's `ended`, true when a later sighting took its
# place (`to_session_at` is set). Only the words change on the API's side (`link_words`,
# `back_words`, `back_after` take `ended=`); nobody else is shown an ended row, so their `ended` is
# always false. The function is read back as it is and the anchor must be found exactly once, so a
# drift stops the migration instead of changing the wrong line (0471's way). No row is changed.
_SWAPS = (
    ("'assumed', r.assumed", "'assumed', r.assumed, 'ended', r.to_session_at IS NOT NULL", 1),
)


def _dollar(text: str) -> str:
    return "$q$" + text + "$q$"


def _swap(function: str, swaps: tuple[tuple[str, str, int], ...]) -> str:
    """One DO block: `function` read back as it is, each swap made (its settings come back with
    `pg_get_functiondef`, and CREATE OR REPLACE keeps its grants)."""
    steps = "".join(
        f"\n        def := pg_temp.swap_n(def, {_dollar(old)}, {_dollar(new)}, {n});"
        for old, new, n in swaps
    )
    return (
        r"""
    DO $do$
    DECLARE
        def text;
    BEGIN
        SELECT pg_get_functiondef(p.oid) INTO def FROM pg_proc p
            WHERE p.pronamespace = current_schema()::regnamespace
              AND p.proname = '"""
        + function
        + "';"
        + steps
        + r"""
        EXECUTE def;
    END
    $do$;
"""
    )


SQL = r"""
    CREATE OR REPLACE FUNCTION pg_temp.swap_n(def text, old text, new text, n integer) RETURNS text
    LANGUAGE plpgsql AS $f$
    BEGIN
        IF (length(def) - length(replace(def, old, ''))) <> length(old) * n THEN
            RAISE EXCEPTION 'not found % times: %', n, left(old, 80);
        END IF;
        RETURN replace(def, old, new);
    END
    $f$;
""" + _swap("dmbot_web_relationships", _SWAPS)

ISOLATED_TABLES: tuple[str, ...] = ()

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = ()
