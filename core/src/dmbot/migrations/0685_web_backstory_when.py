"""0685_web_backstory_when

The website's waiting backstory visit says when the text says it happened (#5517, the web half of
#5398 for a lore file's visit): "Bram was in Veldmoor two days ago? Said in Bram's backstory."
"""

from __future__ import annotations

# The waiting door (`dmbot_web_waiting`, DM only) now sends each backstory connection's
# `when_said` as `whenSaid`: the reader's short words for when a visit happened, already checked
# against the row's quote when it was queued (0657), never the quote itself and never a game time.
# `waiting_visits.backstory_question` words it with the same pure function Discord's card uses
# (`place_words.said_visit_question`). The function is read back as it is and the anchor must be
# found exactly once, so a drift stops the migration instead of changing the wrong line (0471's
# way). No row is changed.
_SWAPS = (
    (
        "'truth', l.truth, 'upload', l.upload,",
        "'truth', l.truth, 'upload', l.upload,\n                    'whenSaid', l.when_said,",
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
""" + _swap("dmbot_web_waiting", _SWAPS)

ISOLATED_TABLES: tuple[str, ...] = ()

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = ()
