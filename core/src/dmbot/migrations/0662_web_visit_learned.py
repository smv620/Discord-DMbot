"""0662_web_visit_learned

The website's "learned <day>" after a visit's line (#5393, the web half of #5362): the card in
Discord says when the table learned a kept visit, in the campaign's calendar words, to anyone who
may read the card. One read door, `dmbot_web_visit_learned(g, c, ids)`, gives `learned_game_time`
for the connection ids a page draws (only visits have one) and the campaign's calendar setting
(`kind`, `year`, `ordinal`, `def`, as `dmbot_web_game_clock` does) so the API can word the day as
the card does. Unlike the clock door it is not DM-only: it answers any member of the campaign's
server, as the route-length door (0589) does, because Discord's card shows the same words to them.
It gives no game minute to the page (the API words it) and nothing for a connection that is not
confirmed. The ids come from the page the API has already shaped for the reader, so a held-back
connection is never asked about (a caller that guessed a 32-hex id could ask the door directly
and would get only a game day of a confirmed visit). Read only: no table or row changes.
"""

from __future__ import annotations

SQL = r"""
    CREATE FUNCTION dmbot_web_visit_learned(g BIGINT, c TEXT, ids TEXT[]) RETURNS JSONB
    LANGUAGE plpgsql STABLE SECURITY DEFINER AS $fn$
    DECLARE
        clock game_clocks%ROWTYPE;
        cal JSONB := '{}'::jsonb;
    BEGIN
        IF dmbot_current_guild() IS DISTINCT FROM g
           OR NOT (g = ANY ((SELECT dmbot_web_guilds())::BIGINT[]))
           OR NOT EXISTS (SELECT 1 FROM campaigns WHERE guild_id = g AND id = c) THEN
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
            'visits', COALESCE((
                SELECT jsonb_agg(jsonb_build_object('id', r.id, 'learned', r.learned_game_time)
                                 ORDER BY r.id)
                FROM (SELECT id, learned_game_time FROM memory_relations
                      WHERE guild_id = g AND campaign_id = c AND id = ANY (ids)
                        AND status = 'confirmed' AND predicate = 'located_in'
                        AND learned_game_time IS NOT NULL LIMIT 20000) r), '[]'::jsonb));
    END
    $fn$;
    DO $do$
    BEGIN
        EXECUTE format(
            'ALTER FUNCTION dmbot_web_visit_learned(BIGINT, TEXT, TEXT[])'
            ' SET search_path = pg_catalog, %I, pg_temp', current_schema());
    END
    $do$;
    REVOKE ALL ON FUNCTION dmbot_web_visit_learned(BIGINT, TEXT, TEXT[]) FROM PUBLIC;
    """

ISOLATED_TABLES: tuple[str, ...] = ()

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = (
    ("dmbot_web_visit_learned", "dmbot_web_visit_learned(BIGINT, TEXT, TEXT[])"),
)
