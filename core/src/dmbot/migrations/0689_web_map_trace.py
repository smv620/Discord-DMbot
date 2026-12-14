"""0689_web_map_trace

The website's map workbench, trace a road (#5530, MapBot layers slice 5b;
docs/design/mapbot_layers.md §4.1, §4.2 and §9): the DM traces a road as a line of points on a
kept map. The line is a `map_features` row (`shape = 'path'`, `relation_id` = the road,
`source = 'dm'`), so measuring can follow the road instead of a straight line.

Two actions go on the queue door, in the `maps-*` family (0487, 0688), filed under no name, no
target and no flag; the door checks only each text's shape and the bot checks the rest again (the
DM, the map, the road, the picture):
- `maps-trace`: `<map id> <road id>` then 2 to 60 points, each `x y` as fractions of the picture
  (0 to 1, up to 4 decimals). A new trace for the same road on the same map replaces the old line.
- `maps-trace-clear`: `<map id> <road id>`: takes the DM's trace of that road off the map.
Each is one batch, so the page's ↩ Undo (`maps-undo`) takes it back. A trace is longer than the
table's usual 100 characters (60 points are about 800), so `maps-trace` takes the same longer limit
as a merge of many names.
One DM trace per road per map is kept by a partial unique index, in the database and not only in
the code (Supervisor's ruling on #5530). The queue door's lists, shape check and the table's action
and text limits are read back as they are and each anchor must be found exactly the number of times
given. No row changes.

A read door, `dmbot_web_map_roads(g, c, m)`, gives the DM the roads for the trace panel: NULL for
anyone who is not a DM of the campaign; `{status: 'not_found'}` for a map not in the campaign; else
`{status: 'ok', width, height, roads}` where `roads` are the kept, current `route_to` roads with a
place pinned on this map (at most 50) and every road the DM has traced on it, even one that has
since ended (`current` false: the DM's own work is shown with Remove, never dropped). Each road is
`{id, label ("A to B", the names alphabetically), traced, current, points (the DM's line)}`. Read
only; players never reach it.
"""

from __future__ import annotations

ACTIONS = ("maps-trace", "maps-trace-clear")
_MAP = "[0-9a-f]{32}"
_FRAC = r"(0|1|0\.[0-9]{1,4}|1\.0{1,4})"  # 0 to 1, at most 4 decimals
_QUEUE_SWAPS = (
    # the allowed actions, the actions without a flag, and the ones filed under no name
    (
        "'maps-pin', 'maps-use'",
        "'maps-pin', 'maps-trace', 'maps-trace-clear', 'maps-use'",
        3,
    ),
    # the longer text limit of a merge of many names (a trace is about 800 characters)
    (
        "'world-keep', 'maps-add', 'thread-keep'",
        "'world-keep', 'maps-add', 'maps-trace', 'thread-keep'",
        1,
    ),
    # the texts' shapes
    (
        "           OR (act = 'visit-when'\n",
        f"           OR (act = 'maps-trace' AND clean !~ '^{_MAP} {_MAP} ({_FRAC} {_FRAC} ){{1,59}}"
        f"{_FRAC} {_FRAC}$')\n"
        f"           OR (act = 'maps-trace-clear' AND clean !~ '^{_MAP} {_MAP}$')\n"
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

    -- The table's own text limit: a trace may be as long as a merge of many names.
    DO $do$
    DECLARE
        d text;
        old text := $q$'merge-many'::text, $q$;
    BEGIN
        SELECT pg_get_constraintdef(oid) INTO d FROM pg_constraint
            WHERE conname = 'name_actions_text_check' AND conrelid = 'name_actions'::regclass;
        IF (length(d) - length(replace(d, old, ''))) <> length(old) THEN
            RAISE EXCEPTION 'the text limit did not have the expected shape';
        END IF;
        ALTER TABLE name_actions DROP CONSTRAINT name_actions_text_check;
        EXECUTE 'ALTER TABLE name_actions ADD CONSTRAINT name_actions_text_check '
            || replace(d, old, old || $q$'maps-trace'::text, $q$);
    END
    $do$;

    -- One DM trace per road per map: a new trace replaces the row's points, never a second row.
    CREATE UNIQUE INDEX map_features_one_dm_trace
        ON map_features (guild_id, campaign_id, map_id, relation_id)
        WHERE shape = 'path' AND source = 'dm' AND status <> 'rejected'
            AND relation_id IS NOT NULL;

    CREATE FUNCTION dmbot_web_map_roads(g BIGINT, c TEXT, m TEXT) RETURNS JSONB
    LANGUAGE plpgsql STABLE SECURITY DEFINER AS $fn$
    DECLARE
        k RECORD;
    BEGIN
        IF dmbot_current_guild() IS DISTINCT FROM g
           OR NOT (g = ANY ((SELECT dmbot_web_guilds())::BIGINT[]))
           OR NOT EXISTS (SELECT 1 FROM campaign_dms d
                          WHERE d.guild_id = g AND d.campaign_id = c
                            AND d.user_id = dmbot_current_user()) THEN
            RETURN NULL;
        END IF;
        SELECT * INTO k FROM campaign_maps x
            WHERE x.guild_id = g AND x.campaign_id = c AND x.id = m;
        IF NOT FOUND THEN
            RETURN jsonb_build_object('status', 'not_found');
        END IF;
        RETURN jsonb_build_object('status', 'ok', 'width', k.width, 'height', k.height,
            'roads', COALESCE((
                SELECT jsonb_agg(jsonb_build_object(
                    'id', q.id, 'label', q.label, 'traced', q.points IS NOT NULL,
                    'current', q.current, 'points', to_jsonb(q.points))
                    ORDER BY q.label, q.id)
                FROM (
                    SELECT * FROM (
                    SELECT r.id,
                        LEAST(s.name, t.name) || ' to ' || GREATEST(s.name, t.name) AS label,
                        (r.status = 'confirmed' AND r.to_session_at IS NULL) AS current,
                        (SELECT f.points FROM map_features f
                            WHERE f.guild_id = g AND f.campaign_id = c AND f.map_id = m
                              AND f.relation_id = r.id AND f.shape = 'path' AND f.source = 'dm'
                              AND f.status <> 'rejected') AS points
                    FROM memory_relations r
                    JOIN memory_entities s ON s.guild_id = r.guild_id
                        AND s.campaign_id = r.campaign_id AND s.id = r.subject_id
                    JOIN memory_entities t ON t.guild_id = r.guild_id
                        AND t.campaign_id = r.campaign_id AND t.id = r.object_id
                    WHERE r.guild_id = g AND r.campaign_id = c AND r.predicate = 'route_to'
                      AND (
                        (r.status = 'confirmed' AND r.to_session_at IS NULL AND EXISTS (
                            SELECT 1 FROM map_features p
                            WHERE p.guild_id = g AND p.campaign_id = c AND p.map_id = m
                              AND p.shape = 'pin' AND p.status <> 'rejected'
                              AND p.place_id IN (r.subject_id, r.object_id)))
                        OR EXISTS (
                            SELECT 1 FROM map_features f
                            WHERE f.guild_id = g AND f.campaign_id = c AND f.map_id = m
                              AND f.relation_id = r.id AND f.shape = 'path' AND f.source = 'dm'
                              AND f.status <> 'rejected'))
                    ) z
                    -- (a traced road is always listed: the cut falls on untraced ones)
                    ORDER BY (z.points IS NULL), z.label, z.id
                    LIMIT 50) q), '[]'::jsonb));
    END
    $fn$;

    DO $do$
    BEGIN
        EXECUTE format(
            'ALTER FUNCTION dmbot_web_map_roads(BIGINT, TEXT, TEXT)'
            ' SET search_path = pg_catalog, %I, pg_temp', current_schema());
    END
    $do$;
    REVOKE ALL ON FUNCTION dmbot_web_map_roads(BIGINT, TEXT, TEXT) FROM PUBLIC;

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

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = (
    ("dmbot_web_map_roads", "dmbot_web_map_roads(BIGINT, TEXT, TEXT)"),
)
