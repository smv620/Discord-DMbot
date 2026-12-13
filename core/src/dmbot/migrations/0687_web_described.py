"""0687_web_described

The website's core fields for a thing the story keeps coming back to but never names (#5175, the
core half of #5173's website part): a waiting name's `described`, and a read door that says which of
some names are such entries.
"""

from __future__ import annotations

# `dmbot_recap_name_found` (0616, 0619) now sends each waiting name's `described`: the story's own
# words for it, NULL for a name (`memory_entities.described`, 0614). The name card writes Discord's
# 🔖 line from it. It is a read-back swap in 0471's way: the live function is read back, the one
# anchor is checked to occur exactly once, and its settings and grants come back with it. It stays
# the DM's door.
#
# `dmbot_web_described(g, c, ids)` answers, for ids the Names page already lists, which are
# described entries, so a kept one can say "Described in the story, no name of its own." It gives a
# name only if it is confirmed and not held back from players, or the caller is a DM, as the Names
# page's own list does (a name kept secret by its spelling is left out of that list, so its id is
# never asked); NULL for anyone who is not in the server. Ids and a yes only, never the words. No
# row changes.
_SWAPS = (
    ("'createdAt', e.created_at,", "'createdAt', e.created_at, 'described', e.described,", 1),
)


def _dollar(text: str) -> str:
    return "$q$" + text + "$q$"


def _swap(function: str, swaps: tuple[tuple[str, str, int], ...]) -> str:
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


SQL = (
    r"""
    CREATE OR REPLACE FUNCTION pg_temp.swap_n(def text, old text, new text, n integer) RETURNS text
    LANGUAGE plpgsql AS $f$
    BEGIN
        IF (length(def) - length(replace(def, old, ''))) <> length(old) * n THEN
            RAISE EXCEPTION 'not found % times: %', n, left(old, 80);
        END IF;
        RETURN replace(def, old, new);
    END
    $f$;
"""
    + _swap("dmbot_recap_name_found", _SWAPS)
    + r"""
    CREATE FUNCTION dmbot_web_described(g BIGINT, c TEXT, ids TEXT[]) RETURNS JSONB
    LANGUAGE plpgsql STABLE SECURITY DEFINER AS $fn$
    DECLARE
        is_dm BOOLEAN;
    BEGIN
        IF dmbot_current_guild() IS DISTINCT FROM g
           OR NOT (g = ANY ((SELECT dmbot_web_guilds())::BIGINT[])) THEN
            RETURN NULL;
        END IF;
        SELECT EXISTS (SELECT 1 FROM campaign_dms d
                       WHERE d.guild_id = g AND d.campaign_id = c
                         AND d.user_id = dmbot_current_user()) INTO is_dm;
        RETURN COALESCE((
            SELECT jsonb_agg(e.id ORDER BY e.id)
            FROM memory_entities e
            WHERE e.guild_id = g AND e.campaign_id = c AND e.id = ANY (ids[1:200])
              AND e.described IS NOT NULL AND e.status = 'confirmed'
              AND e.merged_into IS NULL
              AND (is_dm OR (NOT e.audience_limited AND NOT e.hidden_from_players
                                  AND NOT e.unnamed))),
            '[]'::jsonb);
    END
    $fn$;

    DO $do$
    BEGIN
        EXECUTE format(
            'ALTER FUNCTION dmbot_web_described(BIGINT, TEXT, TEXT[])'
            ' SET search_path = pg_catalog, %I, pg_temp', current_schema());
    END
    $do$;
    REVOKE ALL ON FUNCTION dmbot_web_described(BIGINT, TEXT, TEXT[]) FROM PUBLIC;
"""
)

ISOLATED_TABLES: tuple[str, ...] = ()

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = (
    ("dmbot_web_described", "dmbot_web_described(BIGINT, TEXT, TEXT[])"),
)
