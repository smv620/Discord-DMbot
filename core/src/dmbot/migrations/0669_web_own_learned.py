"""0669_web_own_learned

The website's "learned on <day>" for a player's own character (#5413, the web half of #5412): when
a character was told a kept visit later than the table (Tell Mira, a catch-up, a join), their own
day replaces the table's, as Discord's name card does (`MemoryStore.own_learned_times`).
"""

from __future__ import annotations

# One read door, `dmbot_web_own_learned(g, c, ids, who)`, applies the store's rule for the
# connection ids a page draws: the earliest game minute among the character's own knower rows, no
# entry when one of the rows has no time of its own (the character learned it with the table: the
# fact's own time stands), and a null minute when their moment had no clock. `who` NULL means the
# caller's own player characters (`played_by = dmbot_current_user()`: who plays whom is read here,
# never taken from the request); a character id means that one character and is DM only (the DM's
# "See as..."). Anyone else asking for a character gets NULL. It gives game minutes and the
# campaign's calendar setting, as `dmbot_web_visit_learned` does; the API words them. Read only:
# no table or row changes. Only visits (confirmed `located_in`) are answered: a page's ids also
# hold other connections.
SQL = r"""
    CREATE FUNCTION dmbot_web_own_learned(g BIGINT, c TEXT, ids TEXT[], who TEXT)
    RETURNS JSONB
    LANGUAGE plpgsql STABLE SECURITY DEFINER AS $fn$
    DECLARE
        clock game_clocks%ROWTYPE;
        cal JSONB := '{}'::jsonb;
        mine TEXT[];
    BEGIN
        IF dmbot_current_guild() IS DISTINCT FROM g
           OR NOT (g = ANY ((SELECT dmbot_web_guilds())::BIGINT[]))
           OR NOT EXISTS (SELECT 1 FROM campaigns WHERE guild_id = g AND id = c) THEN
            RETURN NULL;
        END IF;
        IF who IS NULL THEN
            SELECT COALESCE(array_agg(e.id ORDER BY e.id), '{}') INTO mine
            FROM memory_entities e
            WHERE e.guild_id = g AND e.campaign_id = c AND e.type = 'character'
              AND e.role = 'player_character' AND e.status = 'confirmed'
              AND e.played_by = dmbot_current_user();
        ELSE
            IF NOT EXISTS (SELECT 1 FROM campaign_dms d
                           WHERE d.guild_id = g AND d.campaign_id = c
                             AND d.user_id = dmbot_current_user()) THEN
                RETURN NULL;
            END IF;
            SELECT COALESCE(array_agg(e.id), '{}') INTO mine
            FROM memory_entities e
            WHERE e.guild_id = g AND e.campaign_id = c AND e.type = 'character'
              AND e.role = 'player_character' AND e.status = 'confirmed' AND e.id = who;
        END IF;
        SELECT * INTO clock FROM game_clocks WHERE guild_id = g AND campaign_id = c;
        IF FOUND THEN
            cal := jsonb_build_object(
                'kind', clock.calendar_kind, 'year', clock.calendar_year,
                'ordinal', clock.calendar_ordinal, 'def', clock.calendar_def);
        END IF;
        RETURN jsonb_build_object(
            'calendar', cal,
            'visits', COALESCE((
                SELECT jsonb_agg(jsonb_build_object('id', t.relation_id, 'learned', t.learned)
                                 ORDER BY t.relation_id)
                FROM (SELECT k.relation_id, min(k.learned_game_time) AS learned
                      FROM memory_knowers k
                      JOIN memory_relations r
                        ON r.guild_id = k.guild_id AND r.campaign_id = k.campaign_id
                       AND r.id = k.relation_id
                      WHERE k.guild_id = g AND k.campaign_id = c
                        AND cardinality(k.hidden_by) = 0  -- (rows a hide put to sleep are left out)
                        AND k.relation_id = ANY (ids) AND r.status = 'confirmed'
                        AND r.predicate = 'located_in'
                        AND k.perspective_id IN (SELECT p.id FROM memory_perspectives p
                                                 WHERE p.guild_id = g AND p.campaign_id = c
                                                   AND p.entity_id = ANY (mine))
                      GROUP BY k.relation_id
                      HAVING bool_and(k.learned_session_at IS NOT NULL
                                      OR k.learned_game_time IS NOT NULL)
                      LIMIT 20000) t), '[]'::jsonb));
    END
    $fn$;
    DO $do$
    BEGIN
        EXECUTE format(
            'ALTER FUNCTION dmbot_web_own_learned(BIGINT, TEXT, TEXT[], TEXT)'
            ' SET search_path = pg_catalog, %I, pg_temp', current_schema());
    END
    $do$;
    REVOKE ALL ON FUNCTION dmbot_web_own_learned(BIGINT, TEXT, TEXT[], TEXT) FROM PUBLIC;
    """

ISOLATED_TABLES: tuple[str, ...] = ()

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = (
    ("dmbot_web_own_learned", "dmbot_web_own_learned(BIGINT, TEXT, TEXT[], TEXT)"),
)
