"""0675_web_calendar_card_door

The website's 📅 Calendar card (#5464): a read door for a campaign's calendar that its players may
call as well as its DMs, like the players' clock line in the table's chat.
"""

from __future__ import annotations

# `dmbot_web_calendar_card(g, c)`: NULL for anyone who is not a DM of the campaign or a player who
# has claimed a character in it (or who is not in the server), as 0192's card facts decide who a
# campaign's people are; else `{}` when the campaign has no game clock, or the calendar setting as
# `{kind, year, ordinal, def, minute, split}` (`def` is a calendar of its own's definition, NULL for
# the others). While the party is split `minute` is left out and
# `split` is true: the card shows the date only, and a split party's exact times and groups stay
# the DM's (the players' clock line says the same). Read only: no table or row changes. The
# DM-only `dmbot_web_game_clock` (0516) is untouched.
SQL = r"""
    CREATE FUNCTION dmbot_web_calendar_card(g BIGINT, c TEXT) RETURNS JSONB
    LANGUAGE plpgsql STABLE SECURITY DEFINER AS $fn$
    DECLARE
        me BIGINT := dmbot_current_user();
        clock game_clocks%ROWTYPE;
        is_split BOOLEAN;
    BEGIN
        IF dmbot_current_guild() IS DISTINCT FROM g
           OR NOT (g = ANY ((SELECT dmbot_web_guilds())::BIGINT[]))
           OR NOT (EXISTS (SELECT 1 FROM campaign_dms d
                           WHERE d.guild_id = g AND d.campaign_id = c AND d.user_id = me)
                   OR EXISTS (SELECT 1 FROM memory_entities e
                              WHERE e.guild_id = g AND e.campaign_id = c
                                AND e.status = 'confirmed' AND e.role = 'player_character'
                                AND e.played_by = me)) THEN
            RETURN NULL;
        END IF;
        SELECT * INTO clock FROM game_clocks WHERE guild_id = g AND campaign_id = c;
        IF NOT FOUND THEN
            RETURN '{}'::jsonb;
        END IF;
        SELECT EXISTS (SELECT 1 FROM game_clock_groups
                       WHERE guild_id = g AND campaign_id = c) INTO is_split;
        RETURN jsonb_build_object(
            'kind', clock.calendar_kind, 'year', clock.calendar_year,
            'ordinal', clock.calendar_ordinal, 'def', clock.calendar_def, 'split', is_split)
            || CASE WHEN is_split THEN '{}'::jsonb
                    ELSE jsonb_build_object('minute', clock.minute) END;
    END
    $fn$;

    DO $do$
    BEGIN
        EXECUTE format(
            'ALTER FUNCTION dmbot_web_calendar_card(BIGINT, TEXT)'
            ' SET search_path = pg_catalog, %I, pg_temp', current_schema());
    END
    $do$;
    REVOKE ALL ON FUNCTION dmbot_web_calendar_card(BIGINT, TEXT) FROM PUBLIC;
    """

ISOLATED_TABLES: tuple[str, ...] = ()

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = (
    ("dmbot_web_calendar_card", "dmbot_web_calendar_card(BIGINT, TEXT)"),
)
