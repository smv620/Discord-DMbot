"""0668_web_kept_newer

The website's DM line about a newer visit kept from the players (#5418, the web half of #5417,
fact_times.md 8, answer 2): "Kept from the players: last known in Bryn Shander (Day 12)".
"""

from __future__ import annotations

# The rule that picks the two visits (`whereabouts.kept_newer`) needs a mover's visit rows and the
# first transcript line of the claim that made each (`store._first_lines`). The web role may not
# read those tables, so one DM-only read door, `dmbot_web_kept_newer(g, c, ids)`, gives them for
# the movers of the connection ids a page draws: each mover's confirmed "located in" rows as the
# table holds them (the API builds the same `Relation` the store does and runs the one pure rule,
# so the website and Discord never disagree), the claims' session and line numbers for those
# visits (numbers only, never words), the object names, and the campaign's calendar setting (as
# `dmbot_web_visit_learned` gives it). DM only, like the DM's own view that asks for it: anyone
# else gets NULL. Only movers with a visit kept from the players are given, so the common case
# costs nothing. Read only: no table or row changes.
SQL = r"""
    CREATE FUNCTION dmbot_web_kept_newer(g BIGINT, c TEXT, ids TEXT[]) RETURNS JSONB
    LANGUAGE plpgsql STABLE SECURITY DEFINER AS $fn$
    DECLARE
        clock game_clocks%ROWTYPE;
        cal JSONB := '{}'::jsonb;
    BEGIN
        IF dmbot_current_guild() IS DISTINCT FROM g
           OR NOT (g = ANY ((SELECT dmbot_web_guilds())::BIGINT[]))
           OR NOT EXISTS (SELECT 1 FROM campaign_dms d
                          WHERE d.guild_id = g AND d.campaign_id = c
                            AND d.user_id = dmbot_current_user()) THEN
            RETURN NULL;
        END IF;
        SELECT * INTO clock FROM game_clocks WHERE guild_id = g AND campaign_id = c;
        IF FOUND THEN
            cal := jsonb_build_object(
                'kind', clock.calendar_kind, 'year', clock.calendar_year,
                'ordinal', clock.calendar_ordinal, 'def', clock.calendar_def);
        END IF;
        RETURN jsonb_build_object(
            'calendar', cal,
            'movers', COALESCE((
                SELECT jsonb_agg(jsonb_build_object(
                    'id', m.id, 'kind', m.type,
                    'visits', (SELECT COALESCE(jsonb_agg(to_jsonb(r) ORDER BY r.id), '[]'::jsonb)
                               FROM (SELECT * FROM memory_relations v
                                     WHERE v.guild_id = g AND v.campaign_id = c
                                       AND v.subject_id = m.id AND v.predicate = 'located_in'
                                       AND v.status = 'confirmed'
                                     ORDER BY v.id LIMIT 200) r),
                    'claims', (SELECT COALESCE(jsonb_agg(jsonb_build_object(
                                   'fact_id', k.fact_id, 'session', k.session_started_at,
                                   'lines', k.lines) ORDER BY k.id), '[]'::jsonb)
                               FROM memory_claims k
                               WHERE k.guild_id = g AND k.campaign_id = c
                                 AND k.fact_id IN (SELECT v.id FROM memory_relations v
                                                   WHERE v.guild_id = g AND v.campaign_id = c
                                                     AND v.subject_id = m.id
                                                     AND v.predicate = 'located_in'
                                                     AND v.status = 'confirmed')),
                    'places', (SELECT COALESCE(jsonb_object_agg(p.id, p.name), '{}'::jsonb)
                               FROM memory_entities p
                               WHERE p.guild_id = g AND p.campaign_id = c
                                 AND p.id IN (SELECT v.object_id FROM memory_relations v
                                              WHERE v.guild_id = g AND v.campaign_id = c
                                                AND v.subject_id = m.id
                                                AND v.predicate = 'located_in'
                                                AND v.status = 'confirmed')))
                    ORDER BY m.id)
                FROM memory_entities m
                WHERE m.guild_id = g AND m.campaign_id = c AND m.status = 'confirmed'
                  AND m.id IN (SELECT DISTINCT x.subject_id FROM memory_relations x
                               WHERE x.guild_id = g AND x.campaign_id = c AND x.id = ANY (ids)
                                 AND x.predicate = 'located_in' AND x.status = 'confirmed'
                               LIMIT 50)
                  AND EXISTS (SELECT 1 FROM memory_relations h
                              WHERE h.guild_id = g AND h.campaign_id = c AND h.subject_id = m.id
                                AND h.predicate = 'located_in' AND h.status = 'confirmed'
                                AND (h.secret OR h.unrevealed))
                ), '[]'::jsonb));
    END
    $fn$;
    DO $do$
    BEGIN
        EXECUTE format(
            'ALTER FUNCTION dmbot_web_kept_newer(BIGINT, TEXT, TEXT[])'
            ' SET search_path = pg_catalog, %I, pg_temp', current_schema());
    END
    $do$;
    REVOKE ALL ON FUNCTION dmbot_web_kept_newer(BIGINT, TEXT, TEXT[]) FROM PUBLIC;
    """

ISOLATED_TABLES: tuple[str, ...] = ()

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = (
    ("dmbot_web_kept_newer", "dmbot_web_kept_newer(BIGINT, TEXT, TEXT[])"),
)
