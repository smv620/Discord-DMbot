"""0660_web_visit_when

The website's 📅 Change when on a kept visit (#5408, fact_times.md 2.7): the DM picks a day, "as it
was learned", "not known" or, for a season or moon time, "a different one", as Discord's screen does
(`ui/visit_when.py`).

One action goes on the queue door. `visit-when`: `<relation id> day <the DM's words>` (1 to 60
characters; the bot reads them with the campaign's calendar), or `<relation id> learned`,
`<relation id> unknown`, `<relation id> apart`. The bot runs `MemoryStore.set_visit_when`, which
checks that the caller is a DM, that the line is a kept visit and every rule about the times
(refusals come back as short codes mapped to the store's words). Filed under no name, no target and
no flag; the door checks only the shape and the bot checks the rest again.

The read door `dmbot_web_visit_whens` tells a DM, for the visits on the page, whether the table's
learned time is known (so "As it was learned" can be offered) and what season or moon the time sits
in (`when_in`, read whole). A player gets nothing: the panel is the DM's alone. The queue door's
lists, shape check and the table's action list are read back as they are and each anchor must be
found exactly the number of times given. No row changes.
"""

from __future__ import annotations

ACTIONS = ("visit-when",)
_ID = "[0-9a-f]{32}"
_QUEUE_SWAPS = (
    # the allowed actions, the actions without a flag, and the ones filed under no name
    (
        "'route-undo', 'maps-use'",
        "'route-undo', 'visit-when', 'maps-use'",
        3,
    ),
    # the text's shape
    (
        "           OR (act = 'route-undo' AND clean !~ '^[0-9]{1,15}$')\n",
        f"           OR (act = 'visit-when'\n"
        f"               AND clean !~ '^{_ID} (day .{{1,60}}|learned|unknown|apart)$')\n"
        "           OR (act = 'route-undo' AND clean !~ '^[0-9]{1,15}$')\n",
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

    CREATE FUNCTION dmbot_web_visit_whens(g BIGINT, c TEXT, ids TEXT[]) RETURNS JSONB
    LANGUAGE plpgsql STABLE SECURITY DEFINER AS $fn$
    BEGIN
        IF dmbot_current_guild() IS DISTINCT FROM g
           OR NOT (g = ANY ((SELECT dmbot_web_guilds())::BIGINT[]))
           OR NOT EXISTS (SELECT 1 FROM campaign_dms d
                          WHERE d.guild_id = g AND d.campaign_id = c
                            AND d.user_id = dmbot_current_user()) THEN
            RETURN NULL;
        END IF;
        RETURN COALESCE((
            SELECT jsonb_agg(jsonb_build_object(
                       'id', r.id, 'predicate', r.predicate, 'detail', r.detail,
                       'kind', e.type, 'learned', r.learned_game_time IS NOT NULL,
                       'when_in', r.when_in)
                       ORDER BY r.id)
            FROM (SELECT * FROM memory_relations
                  WHERE guild_id = g AND campaign_id = c AND id = ANY (ids)
                    AND status = 'confirmed' AND predicate = 'located_in' LIMIT 20000) r
            JOIN memory_entities e ON e.guild_id = g AND e.campaign_id = c
                                   AND e.id = r.subject_id), '[]'::jsonb);
    END
    $fn$;
    DO $do$
    BEGIN
        EXECUTE format(
            'ALTER FUNCTION dmbot_web_visit_whens(BIGINT, TEXT, TEXT[])'
            ' SET search_path = pg_catalog, %I, pg_temp', current_schema());
    END
    $do$;
    REVOKE ALL ON FUNCTION dmbot_web_visit_whens(BIGINT, TEXT, TEXT[]) FROM PUBLIC;
    """
)

ISOLATED_TABLES: tuple[str, ...] = ()

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = (
    ("dmbot_web_visit_whens", "dmbot_web_visit_whens(BIGINT, TEXT, TEXT[])"),
)
