"""0683_web_visit_when_undo

The website's ↩ Undo after 📅 Change when on a visit (#5515, #5408): the queue door takes the
Undo of a `visit-when` change as it takes the Undo of a connection edit.
"""

from __future__ import annotations

# The `link-undo` branch of the queue door (`dmbot_web_name_action_add`, 0434) accepts a batch only
# when it is one this DM's own done `link-*` edit of this campaign made. A `visit-when` change is
# a connection edit too (Discord takes it back with the same connection Undo, `undo_connection=
# written.batch`), so the same check now also takes this DM's own done `visit-when`. Nothing
# widens past that: any other number still answers `not_found`. The SAME condition is in
# `ActionStore.link_batches_with` (the bot checks again), so the next widening changes both
# together. The function is read back as it is and the anchor must be found exactly once, so a
# drift stops the migration instead of changing the wrong line (0471's way). No row is changed.
_SWAPS = (
    (
        "                   AND p.action LIKE 'link-%' AND p.action <> 'link-undo'\n",
        "                   AND ((p.action LIKE 'link-%' AND p.action <> 'link-undo')\n"
        "                        OR p.action = 'visit-when')\n",
        1,
    ),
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
""" + _swap("dmbot_web_name_action_add", _SWAPS)

ISOLATED_TABLES: tuple[str, ...] = ()

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = ()
