"""0690_web_map_area

The website's map workbench, draw an area (#5535, MapBot layers slice 5c;
docs/design/mapbot_layers.md §4.1, §4.2 and §8.2): the DM draws the outline of an area place (a
forest, a region) on a kept map. The outline is a `map_features` row (`shape = 'area'`,
`place_id` = the place, `source = 'dm'`, `status = 'confirmed'`). The AI never draws one, and 5c
never ties an outline to a layer fact (`fact_id` stays NULL: slice 8 is GraphEngineer's).

Two actions go on the queue door, in the `maps-*` family (0487, 0688, 0689), filed under no name,
no target and no flag; the door checks only each text's shape and the bot checks the rest again
(the DM, the map, the place, the picture):
- `maps-area`: `<map id> <place id>` then 3 to 60 points, each `x y` as fractions of the picture
  (0 to 1, up to 4 decimals). A new outline for the same place on the same map replaces the old.
  The outline is closed by the last point joining the first; the first point is not repeated.
- `maps-area-clear`: `<map id> <place id>`: takes the DM's outline of that place off the map.
Each is one batch, so the page's ↩ Undo (`maps-undo`) takes it back. An outline is longer than the
table's usual 100 characters (60 points are about 800), so `maps-area` takes the same longer limit
as a merge of many names. One DM outline per place per map is kept by a partial unique index, in
the database and not only in the code. The queue door's lists, shape check and the table's action
and text limits are read back as they are and each anchor must be found exactly the number of
times given. No row changes.

A read door, `dmbot_web_map_places(g, c, m)`, gives the DM the places for the outline panel: NULL
for anyone who is not a DM of the campaign; `{status: 'not_found'}` for a map not in the campaign;
else `{status: 'ok', more, places}` where `places` are the kept places whose form is an area (not
water or a route), and every place the DM has outlined on this map, even one that has since
stopped being an area (`current` false: the DM's own work is shown with Remove, never dropped).
Each is `{id, name, outlined, pinned (a pin of it is on this map), current, points (the DM's
outline)}`. Ordered outlined first, then pinned on this map, then by name and id, at most 200;
`more` is true when the list was cut (Supervisor's ruling on #5535). Read only; players never
reach it.
"""

from __future__ import annotations

ACTIONS = ("maps-area", "maps-area-clear")
_MAP = "[0-9a-f]{32}"
_FRAC = r"(0|1|0\.[0-9]{1,4}|1\.0{1,4})"  # 0 to 1, at most 4 decimals
_QUEUE_SWAPS = (
    # the allowed actions, the actions without a flag, and the ones filed under no name
    (
        "'maps-pin', 'maps-trace', 'maps-trace-clear', 'maps-use'",
        "'maps-area', 'maps-area-clear', 'maps-pin', 'maps-trace', 'maps-trace-clear', 'maps-use'",
        3,
    ),
    # the longer text limit of a merge of many names (an outline is about 800 characters)
    (
        "'world-keep', 'maps-add', 'maps-trace', 'thread-keep'",
        "'world-keep', 'maps-add', 'maps-area', 'maps-trace', 'thread-keep'",
        1,
    ),
    # the texts' shapes
    (
        "           OR (act = 'visit-when'\n",
        f"           OR (act = 'maps-area' AND clean !~ '^{_MAP} {_MAP} ({_FRAC} {_FRAC} ){{2,59}}"
        f"{_FRAC} {_FRAC}$')\n"
        f"           OR (act = 'maps-area-clear' AND clean !~ '^{_MAP} {_MAP}$')\n"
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

    -- The table's own text limit: an outline may be as long as a merge of many names.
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
            || replace(d, old, old || $q$'maps-area'::text, $q$);
    END
    $do$;

    -- One DM outline per place per map: a new one replaces the row's points, never a second row.
    CREATE UNIQUE INDEX map_features_one_dm_area
        ON map_features (guild_id, campaign_id, map_id, place_id)
        WHERE shape = 'area' AND source = 'dm' AND status <> 'rejected'
            AND place_id IS NOT NULL;

    CREATE FUNCTION dmbot_web_map_places(g BIGINT, c TEXT, m TEXT) RETURNS JSONB
    LANGUAGE plpgsql STABLE SECURITY DEFINER AS $fn$
    DECLARE
        k RECORD;
        listed JSONB;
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
        -- (one more than the cap is read, only to know whether the list was cut)
        SELECT COALESCE(jsonb_agg(jsonb_build_object(
                   'id', q.id, 'name', q.name, 'outlined', q.points IS NOT NULL,
                   'pinned', q.pinned, 'current', q.current, 'points', to_jsonb(q.points))
                   ORDER BY q.rank), '[]'::jsonb) INTO listed
        FROM (
            SELECT z.*, row_number() OVER (
                ORDER BY (z.points IS NULL), NOT z.pinned, z.name, z.id) AS rank
            FROM (
                SELECT e.id, e.name,
                    (e.status = 'confirmed' AND e.form IS NULL) AS current,
                    (SELECT f.points FROM map_features f
                        WHERE f.guild_id = g AND f.campaign_id = c AND f.map_id = m
                          AND f.place_id = e.id AND f.shape = 'area' AND f.source = 'dm'
                          AND f.status <> 'rejected') AS points,
                    EXISTS (SELECT 1 FROM map_features p
                        WHERE p.guild_id = g AND p.campaign_id = c AND p.map_id = m
                          AND p.place_id = e.id AND p.shape = 'pin'
                          AND p.status <> 'rejected') AS pinned
                FROM memory_entities e
                WHERE e.guild_id = g AND e.campaign_id = c AND e.type = 'place'
                  AND ((e.status = 'confirmed' AND e.form IS NULL)
                       OR EXISTS (SELECT 1 FROM map_features f
                            WHERE f.guild_id = g AND f.campaign_id = c AND f.map_id = m
                              AND f.place_id = e.id AND f.shape = 'area' AND f.source = 'dm'
                              AND f.status <> 'rejected'))
            ) z
            ORDER BY rank
            LIMIT 201) q;
        RETURN jsonb_build_object('status', 'ok', 'more', jsonb_array_length(listed) > 200,
            'places', COALESCE((SELECT jsonb_agg(v ORDER BY ord)
                FROM jsonb_array_elements(listed) WITH ORDINALITY AS t(v, ord)
                WHERE ord <= 200), '[]'::jsonb));
    END
    $fn$;

    DO $do$
    BEGIN
        EXECUTE format(
            'ALTER FUNCTION dmbot_web_map_places(BIGINT, TEXT, TEXT)'
            ' SET search_path = pg_catalog, %I, pg_temp', current_schema());
    END
    $do$;
    REVOKE ALL ON FUNCTION dmbot_web_map_places(BIGINT, TEXT, TEXT) FROM PUBLIC;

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
    ("dmbot_web_map_places", "dmbot_web_map_places(BIGINT, TEXT, TEXT)"),
)
