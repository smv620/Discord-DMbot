"""0684_drop_retired_channels

Drops what the retired game-time, rules and NPC channels left behind (#2892). Nothing reads or
writes any of it since #2877 (and the sweep that deleted the old channels, `retired_channels`,
is removed in the same change), so the columns and the table go.
"""

from __future__ import annotations

SQL = r"""
    -- The website's delete door again (replaces 0218's) without the three retired channel ids: it
    -- must change first, because a function that names a dropped column fails when it runs.
    CREATE OR REPLACE FUNCTION dmbot_web_delete_campaign(g BIGINT, c TEXT, typed TEXT) RETURNS JSONB
    LANGUAGE plpgsql SECURITY DEFINER AS $fn$
    DECLARE
        me BIGINT := dmbot_current_user();
        camp campaigns%ROWTYPE;
        is_dm BOOLEAN;
        had_channels BOOLEAN;
    BEGIN
        IF me IS NULL OR g IS NULL OR c IS NULL
           OR current_setting('dmbot.guild_id', true) IS DISTINCT FROM g::text THEN
            RETURN jsonb_build_object('status', 'not_found');
        END IF;
        SELECT * INTO camp FROM campaigns WHERE guild_id = g AND id = c FOR UPDATE;
        IF NOT FOUND THEN
            RETURN jsonb_build_object('status', 'not_found');
        END IF;
        SELECT EXISTS (SELECT 1 FROM campaign_dms d
                       WHERE d.guild_id = g AND d.campaign_id = c AND d.user_id = me) INTO is_dm;
        IF camp.owner_user_id IS DISTINCT FROM me THEN
            IF NOT is_dm OR NOT (g = ANY ((SELECT dmbot_web_guilds())::BIGINT[])) THEN
                RETURN jsonb_build_object('status', 'not_found');
            END IF;
            IF camp.owner_user_id IS NOT NULL THEN
                RETURN jsonb_build_object('status', 'not_the_owner');
            END IF;
        END IF;
        IF typed IS DISTINCT FROM camp.name_key THEN
            RETURN jsonb_build_object('status', 'name_mismatch');
        END IF;
        IF EXISTS (SELECT 1 FROM active_sessions a WHERE a.guild_id = g AND a.campaign_id = c) THEN
            RETURN jsonb_build_object('status', 'session_running');
        END IF;
        had_channels := camp.dm_screen_channel_id IS NOT NULL
            OR camp.transcript_channel_id IS NOT NULL
            OR camp.dmbchat_channel_id IS NOT NULL OR camp.dm_bot_channel_id IS NOT NULL;
        INSERT INTO web_delete_notices (
            guild_id, id, gone_id, campaign_name, by_user_id, other_dms,
            dm_screen_channel_id, transcript_channel_id,
            dmbchat_channel_id, dm_bot_channel_id, created_at)
        SELECT g, replace(gen_random_uuid()::TEXT, '-', ''), c, left(camp.name, 200), me,
               COALESCE((SELECT array_agg(d.user_id ORDER BY d.user_id) FROM campaign_dms d
                         WHERE d.guild_id = g AND d.campaign_id = c AND d.user_id <> me), '{}'),
               camp.dm_screen_channel_id, camp.transcript_channel_id,
               camp.dmbchat_channel_id, camp.dm_bot_channel_id,
               floor(extract(epoch FROM clock_timestamp()))::BIGINT;
        -- The server stays on the routing list until the bot has taken the note, so it is looked
        -- at even if this was its last campaign.
        INSERT INTO campaign_guilds (guild_id) VALUES (g) ON CONFLICT DO NOTHING;
        DELETE FROM campaigns WHERE guild_id = g AND id = c;
        RETURN jsonb_build_object('status', 'deleted', 'channels', had_channels);
    END
    $fn$;
    DO $do$
    BEGIN
        EXECUTE format(
            'ALTER FUNCTION dmbot_web_delete_campaign(BIGINT, TEXT, TEXT)'
            ' SET search_path = pg_catalog, %I, pg_temp',
            current_schema());
    END
    $do$;

    -- The table that listed the NPC channel's messages, and the retired channels' ids. Dropping
    -- the table takes its row-level security policies and index with it.
    DROP TABLE npcs_channel_messages;
    ALTER TABLE campaigns
        DROP COLUMN rules_channel_id,
        DROP COLUMN npcs_channel_id,
        DROP COLUMN gametime_channel_id;
    ALTER TABLE game_clocks
        DROP COLUMN players_channel_id,
        DROP COLUMN players_message_id;
    ALTER TABLE web_delete_notices
        DROP COLUMN gametime_channel_id,
        DROP COLUMN rules_channel_id,
        DROP COLUMN npcs_channel_id;
    """

# The table is gone, so it leaves the isolated list `0128` put it on (`migrations/__init__.py`
# subtracts these from what the files registered).
DROPPED_TABLES: tuple[str, ...] = ("npcs_channel_messages",)
