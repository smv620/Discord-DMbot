"""0666_web_waiting_when

The website's waiting-visit question says when (#5400, the web half of #5398): "Was Mira in Far
Hall on Day 3? The party learned it on Day 5", as Discord's card does.
"""

from __future__ import annotations

# One DM-only read door, `dmbot_web_waiting_when(g, c, ids)`, gives for the waiting claim ids a
# page draws the reader's time words (`when_said`), whether the table watched it (`when_seen`),
# the game minute the table learned it (`learned_game_time`, stored at filing by 0665) and the
# campaign's calendar setting (as `dmbot_web_visit_learned` gives it). The API words them with the
# same pure code Discord uses (`read_when`, `visit_card`); the page never sees a game minute. DM
# only, like the waiting list itself. A lore connection has no such card in Discord yet (its card
# uses no time words), so none is given here and the two stay level. It answers only for rows that
# still wait. Read only: no table or row changes.
SQL = r"""
    CREATE FUNCTION dmbot_web_waiting_when(g BIGINT, c TEXT, ids TEXT[]) RETURNS JSONB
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
            'claims', COALESCE((
                SELECT jsonb_agg(jsonb_build_object(
                           'id', k.id, 'said', k.when_said, 'seen', k.when_seen,
                           'learned', k.learned_game_time) ORDER BY k.id)
                FROM (SELECT id, when_said, when_seen, learned_game_time FROM memory_claims
                      WHERE guild_id = g AND campaign_id = c AND id = ANY (ids)
                        AND status = 'proposed' LIMIT 20000) k), '[]'::jsonb));
    END
    $fn$;
    DO $do$
    BEGIN
        EXECUTE format(
            'ALTER FUNCTION dmbot_web_waiting_when(BIGINT, TEXT, TEXT[])'
            ' SET search_path = pg_catalog, %I, pg_temp', current_schema());
    END
    $do$;
    REVOKE ALL ON FUNCTION dmbot_web_waiting_when(BIGINT, TEXT, TEXT[]) FROM PUBLIC;
    """

ISOLATED_TABLES: tuple[str, ...] = ()

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = (
    ("dmbot_web_waiting_when", "dmbot_web_waiting_when(BIGINT, TEXT, TEXT[])"),
)
