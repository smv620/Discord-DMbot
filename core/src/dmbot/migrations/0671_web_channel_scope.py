"""0671_web_channel_scope

The website's half of "Who can see this campaign's channels" (#3894; the rule is #3891, the owner's
ruling of 2026-11-09): the setting itself, the list of people a DM added by hand, and who a DM can
offer to add.
"""

from __future__ import annotations

# Two more choices on the settings queue (0197, last changed by 0612): `channels_visibility`
# ('people' or 'everyone', the two values Discord's card offers) and `channel_person` (one member
# added to or taken off the by-hand list; `value` is their Discord id and `turn_on` says add or
# remove, as for a game master in 0259). The table's setting list, its `turn_on` rule and the queue
# door's own allow-list and value checks are read back as they are and each anchor must be found
# exactly the number of times given, so a drift stops the migration. The bot applies each choice
# through the store calls Discord's buttons make (`set_channels_visibility`, `add_channel_person`,
# `remove_channel_person`). No row changes.
_SWAPS = (
    (
        "'rules_cards',\n           'ask_before_adding') THEN",
        "'rules_cards',\n           'ask_before_adding', 'channels_visibility') THEN",
        1,
    ),
    (
        "OR (st IN ('rules_cards', 'ask_before_adding')\n"
        "               AND val NOT IN ('on', 'off')) THEN",
        "OR (st IN ('rules_cards', 'ask_before_adding')\n"
        "               AND val NOT IN ('on', 'off'))\n"
        "           OR (st = 'channels_visibility' AND val NOT IN ('people', 'everyone')) THEN",
        1,
    ),
)


def _dollar(text: str) -> str:
    return "$q$" + text + "$q$"


_STEPS = "".join(
    f"\n        def := pg_temp.swap_n(def, {_dollar(old)}, {_dollar(new)}, {n});"
    for old, new, n in _SWAPS
)

SQL = (
    r"""
    DO $do$
    DECLARE
        d text;
    BEGIN
        SELECT pg_get_constraintdef(oid) INTO d FROM pg_constraint
            WHERE conname = 'setting_actions_setting_check'
              AND conrelid = 'setting_actions'::regclass;
        IF (length(d) - length(replace(d, '])', ''))) <> 2 THEN
            RAISE EXCEPTION 'the setting list did not have the expected shape';
        END IF;
        ALTER TABLE setting_actions DROP CONSTRAINT setting_actions_setting_check;
        EXECUTE 'ALTER TABLE setting_actions ADD CONSTRAINT setting_actions_setting_check '
            || replace(d, '])', ', ''channels_visibility''::text, ''channel_person''::text])');
    END
    $do$;
    -- `turn_on` is set exactly for the settings that carry a yes or no of their own: an optional
    -- rule, a game master, pause, and now one person added to or taken off the channels' list.
    ALTER TABLE setting_actions DROP CONSTRAINT setting_actions_turn_on_check;
    ALTER TABLE setting_actions
        ADD CONSTRAINT setting_actions_turn_on_check
            CHECK ((setting IN ('optional_rule', 'co_dm', 'pause', 'channel_person'))
                   = (turn_on IS NOT NULL));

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
              AND p.proname = 'dmbot_web_setting_add';"""
    + _STEPS
    + r"""
        EXECUTE def;
    END
    $do$;

    -- Who may see the campaign's channels, as the campaign page shows it (#3894). For anyone who
    -- may read the campaign's transcripts (the same test the transcript pages ask: its people, or
    -- everyone in the server when it is open) it gives the choice; for a DM of the campaign it also
    -- gives the people added by hand, each with the name the campaign or the server already shows
    -- for them. NULL for anyone else, so a stranger is told nothing of the campaign. Ids and names
    -- only, never a line of a transcript. The names table is opened for the one call and shut again
    -- (as the game masters' door does).
    CREATE FUNCTION dmbot_web_channel_scope(g BIGINT, c TEXT) RETURNS JSONB
    LANGUAGE plpgsql SECURITY DEFINER AS $fn$
    DECLARE
        choice TEXT;
        is_dm BOOLEAN;
        listed JSONB;
        before TEXT := COALESCE(current_setting('dmbot.import_names', true), '');
    BEGIN
        IF NOT dmbot_web_reads_campaign(g, c) THEN
            RETURN NULL;
        END IF;
        SELECT k.channels_visibility INTO choice
            FROM campaigns k WHERE k.guild_id = g AND k.id = c;
        IF NOT FOUND THEN
            RETURN NULL;
        END IF;
        is_dm := EXISTS (SELECT 1 FROM campaign_dms d
                         WHERE d.guild_id = g AND d.campaign_id = c
                           AND d.user_id = dmbot_current_user());
        IF NOT is_dm THEN
            RETURN jsonb_build_object('visibility', choice);
        END IF;
        PERFORM set_config('dmbot.import_names', 'on', true);
        SELECT COALESCE(jsonb_agg(jsonb_build_object(
                   'userId', p.user_id::TEXT,
                   'name', COALESCE(
                       (SELECT e.name FROM memory_entities e
                        WHERE e.guild_id = g AND e.campaign_id = c AND e.type = 'person'
                          AND e.status = 'confirmed' AND e.played_by = p.user_id
                        ORDER BY e.name LIMIT 1),
                       (SELECT CASE WHEN m.display_name <> '' THEN m.display_name
                                    ELSE m.username END
                        FROM member_directory m
                        WHERE m.guild_id = g AND m.user_id = p.user_id
                          AND (m.display_name <> '' OR m.username <> '')
                          AND (EXISTS (SELECT 1 FROM consent x
                                       WHERE x.guild_id = g AND x.user_id = m.user_id)
                               OR EXISTS (SELECT 1 FROM campaign_dms dd
                                          WHERE dd.guild_id = g AND dd.user_id = m.user_id))),
                       '')) ORDER BY p.added_at, p.user_id), '[]'::jsonb)
        INTO listed
        FROM campaign_channel_people p WHERE p.guild_id = g AND p.campaign_id = c;
        PERFORM set_config('dmbot.import_names', before, true);
        RETURN jsonb_build_object('visibility', choice, 'byHand', listed);
    END
    $fn$;
    DO $do$
    BEGIN
        EXECUTE format(
            'ALTER FUNCTION dmbot_web_channel_scope(BIGINT, TEXT)'
            ' SET search_path = pg_catalog, %I, pg_temp', current_schema());
    END
    $do$;
    REVOKE ALL ON FUNCTION dmbot_web_channel_scope(BIGINT, TEXT) FROM PUBLIC;

    -- Who a DM can add to the list, searched by name: the server's members the directory holds
    -- (people who agree to be recorded here, and DMs; anyone else is added in Discord), not
    -- already on the list, at most 25. DM only (NULL for anyone else).
    CREATE FUNCTION dmbot_web_channel_person_candidates(g BIGINT, c TEXT, q TEXT) RETURNS JSONB
    LANGUAGE plpgsql SECURITY DEFINER AS $fn$
    DECLARE
        listed JSONB;
        before TEXT := COALESCE(current_setting('dmbot.import_names', true), '');
    BEGIN
        IF dmbot_current_guild() IS DISTINCT FROM g
           OR NOT (g = ANY ((SELECT dmbot_web_guilds())::BIGINT[]))
           OR NOT EXISTS (SELECT 1 FROM campaign_dms d
                          WHERE d.guild_id = g AND d.campaign_id = c
                            AND d.user_id = dmbot_current_user()) THEN
            RETURN NULL;
        END IF;
        PERFORM set_config('dmbot.import_names', 'on', true);
        SELECT COALESCE(jsonb_agg(jsonb_build_object('userId', m.user_id::TEXT, 'name', m.name)
                        ORDER BY (lower(m.name) = lower(q)) DESC, lower(m.name), m.user_id),
                        '[]'::jsonb)
        INTO listed
        FROM (SELECT d.user_id,
                     CASE WHEN d.display_name <> '' THEN d.display_name ELSE d.username END AS name
              FROM member_directory d
              WHERE d.guild_id = g AND (d.display_name <> '' OR d.username <> '')
                -- the directory is lazy about forgetting: only someone who agrees now, or a DM
                AND (EXISTS (SELECT 1 FROM consent x
                             WHERE x.guild_id = g AND x.user_id = d.user_id)
                     OR EXISTS (SELECT 1 FROM campaign_dms dd
                                WHERE dd.guild_id = g AND dd.user_id = d.user_id))
                AND (q = '' OR position(lower(q) IN lower(d.display_name || ' ' || d.username)) > 0)
                AND NOT EXISTS (SELECT 1 FROM campaign_channel_people p
                                WHERE p.guild_id = g AND p.campaign_id = c
                                  AND p.user_id = d.user_id)
              ORDER BY (lower(CASE WHEN d.display_name <> '' THEN d.display_name
                                   ELSE d.username END) = lower(q)) DESC,
                       lower(CASE WHEN d.display_name <> '' THEN d.display_name
                                  ELSE d.username END), d.user_id
              LIMIT 25) m;
        PERFORM set_config('dmbot.import_names', before, true);
        RETURN listed;
    END
    $fn$;
    DO $do$
    BEGIN
        EXECUTE format(
            'ALTER FUNCTION dmbot_web_channel_person_candidates(BIGINT, TEXT, TEXT)'
            ' SET search_path = pg_catalog, %I, pg_temp', current_schema());
    END
    $do$;
    REVOKE ALL ON FUNCTION dmbot_web_channel_person_candidates(BIGINT, TEXT, TEXT) FROM PUBLIC;

    -- Queue one person added to or taken off the list. Same guard as `dmbot_web_setting_add`: the
    -- caller is a DM of the campaign in a server on the session's list, and the campaign's queue is
    -- not full. Quick refusals only, so the page answers at once; the bot checks again when it
    -- applies the change (the person is in the server and not a bot, the list's limit). An add is
    -- for a member the candidates door lists: a made-up id is 'unknown_person'. 'ok' with the id,
    -- 'bad_value' for a malformed id or no yes/no, 'too_many' for an add at the limit
    -- (`max_people`, Discord's own limit, passed in so the number lives in one place),
    -- 'too_soon'; NULL for anyone not a DM.
    CREATE FUNCTION dmbot_web_channel_person_add(
        g BIGINT, c TEXT, uid TEXT, on_ BOOLEAN, max_people INT
    )
    RETURNS JSONB
    LANGUAGE plpgsql SECURITY DEFINER AS $fn$
    DECLARE
        qid TEXT := replace(gen_random_uuid()::TEXT, '-', '');
        now_s BIGINT := floor(extract(epoch FROM clock_timestamp()))::BIGINT;
        who BIGINT;
        known BOOLEAN;
        before TEXT := COALESCE(current_setting('dmbot.import_names', true), '');
    BEGIN
        IF dmbot_current_guild() IS DISTINCT FROM g
           OR NOT (g = ANY ((SELECT dmbot_web_guilds())::BIGINT[]))
           OR NOT EXISTS (SELECT 1 FROM campaign_dms d
                          WHERE d.guild_id = g AND d.campaign_id = c
                            AND d.user_id = dmbot_current_user()) THEN
            RETURN NULL;
        END IF;
        -- The lock first, so two quick adds cannot both pass the limit check below.
        PERFORM pg_advisory_xact_lock(hashtextextended('setting_action:' || g::TEXT || c, 0));
        IF uid IS NULL OR uid !~ '^[1-9][0-9]{0,18}$' OR on_ IS NULL THEN
            RETURN jsonb_build_object('status', 'bad_value');
        END IF;
        IF length(uid) = 19 AND uid > '9223372036854775807' THEN
            RETURN jsonb_build_object('status', 'bad_value');  -- (beyond the database's id range)
        END IF;
        who := uid::BIGINT;
        IF on_ THEN
            PERFORM set_config('dmbot.import_names', 'on', true);
            known := EXISTS (SELECT 1 FROM member_directory m
                             WHERE m.guild_id = g AND m.user_id = who
                               AND (EXISTS (SELECT 1 FROM consent x
                                            WHERE x.guild_id = g AND x.user_id = m.user_id)
                                    OR EXISTS (SELECT 1 FROM campaign_dms dd
                                               WHERE dd.guild_id = g AND dd.user_id = m.user_id)));
            PERFORM set_config('dmbot.import_names', before, true);
            IF NOT known THEN
                RETURN jsonb_build_object('status', 'unknown_person');
            END IF;
            IF (SELECT count(*) FROM campaign_channel_people p
                WHERE p.guild_id = g AND p.campaign_id = c) >= max_people
               AND NOT EXISTS (SELECT 1 FROM campaign_channel_people p
                               WHERE p.guild_id = g AND p.campaign_id = c
                                 AND p.user_id = who) THEN
                RETURN jsonb_build_object('status', 'too_many');
            END IF;
        END IF;
        DELETE FROM setting_actions a
            WHERE a.guild_id = g AND a.campaign_id = c AND a.created_at < now_s - 3600;
        IF (SELECT count(*) FROM setting_actions a
            WHERE a.guild_id = g AND a.campaign_id = c AND a.state IN ('waiting', 'working')) >= 10
        THEN
            RETURN jsonb_build_object('status', 'too_soon');
        END IF;
        INSERT INTO setting_actions (guild_id, campaign_id, id, user_id, setting, value, turn_on,
                                     created_at)
            VALUES (g, c, qid, dmbot_current_user(), 'channel_person', uid, on_, now_s);
        RETURN jsonb_build_object('status', 'ok', 'id', qid);
    END
    $fn$;
    DO $do$
    BEGIN
        EXECUTE format(
            'ALTER FUNCTION dmbot_web_channel_person_add(BIGINT, TEXT, TEXT, BOOLEAN, INT)'
            ' SET search_path = pg_catalog, %I, pg_temp', current_schema());
    END
    $do$;
    REVOKE ALL ON FUNCTION dmbot_web_channel_person_add(BIGINT, TEXT, TEXT, BOOLEAN, INT)
        FROM PUBLIC;
    """
)

ISOLATED_TABLES: tuple[str, ...] = ()

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = (
    ("dmbot_web_channel_scope", "dmbot_web_channel_scope(BIGINT, TEXT)"),
    (
        "dmbot_web_channel_person_candidates",
        "dmbot_web_channel_person_candidates(BIGINT, TEXT, TEXT)",
    ),
    (
        "dmbot_web_channel_person_add",
        "dmbot_web_channel_person_add(BIGINT, TEXT, TEXT, BOOLEAN, INT)",
    ),
)
