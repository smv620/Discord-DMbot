"""0677_web_house_rule_actions

Add, change and remove a house rule on the website (#3775, core half).
"""

from __future__ import annotations

from dmbot.migrations._shared import (
    _isolate,
)

# The limit of rules/house.py (RULE_MAX: the rule and "instead of" each). A web door cannot import
# it, so the bot checks the same number again and a test keeps this in step.
RULE_CHARS = 500

# A person's account deletion drops the choices they queued (the table holds their ID and, for up
# to a day or until the bot ends a row, their own words). `dmbot_forget_house_rule_actions()`,
# called from `accounts.delete_person`, deletes the person's rows; the policies are for the
# function's owner only and open only while it runs (its own `dmbot.owner_sync` value, as 0655
# does).
DELETED: tuple[tuple[str, str], ...] = (("web_house_rule_actions", "user_id"),)
_GATE = "dmbot_owner_sync() = ''forget_house_rule_actions''"

WEB_HOUSE_RULE_ACTIONS = (
    r"""
    -- What a DM chose on the website about the campaign's own house rules (#3775), waiting for
    -- the bot: add a rule, change one, remove one. The website has no right to write the house
    -- rule tables, so its door only checks the signed-in DM and the shape of the choice and
    -- queues it here; the bot applies it with the same store calls as Discord's buttons (the DM
    -- check, the 200-rule cap, the length limits and "someone changed it meanwhile" are checked
    -- again then) and then runs the same clash check Discord runs. `rule` and `instead` are the
    -- DM's own words: the bot BLANKS them in the statement that ends the row, and the doors do
    -- the same for any finished row it missed, so no words wait here for a DM who never comes
    -- back. `number` and `version` are the rule the page was showing (`edit`, `remove`; 0 for
    -- `add`). `result` is what the page reads back: the rule's number and version as soon as it
    -- is saved, then which of the campaign's other rules it may clash with (numbers and a
    -- followed set's name, never a rule's words). A row lives a day at most, is gone with its
    -- campaign, left out of backups, isolated per server and read back only by the DM who made
    -- it.
    CREATE TABLE web_house_rule_actions (
        guild_id    BIGINT NOT NULL,
        campaign_id TEXT NOT NULL,
        -- ON UPDATE CASCADE like the tables a move rewrites (#2550).
        FOREIGN KEY (campaign_id, guild_id)
            REFERENCES campaigns (id, guild_id) ON DELETE CASCADE ON UPDATE CASCADE,
        id          TEXT NOT NULL CHECK (id ~ '^[0-9a-f]{32}$'),
        seq         BIGINT GENERATED ALWAYS AS IDENTITY,
        user_id     BIGINT NOT NULL CHECK (user_id > 0),
        action      TEXT NOT NULL CHECK (action IN ('add', 'edit', 'remove')),
        number      INTEGER NOT NULL DEFAULT 0 CHECK (number >= 0),
        version     INTEGER NOT NULL DEFAULT 0 CHECK (version >= 0),
        rule        TEXT NOT NULL DEFAULT '' CHECK (char_length(rule) <= @RULE_CHARS@),
        instead     TEXT NOT NULL DEFAULT '' CHECK (char_length(instead) <= @RULE_CHARS@),
        state       TEXT NOT NULL DEFAULT 'waiting'
            CHECK (state IN ('waiting', 'working', 'done', 'failed')),
        stage       TEXT NOT NULL DEFAULT 'waiting'
            CHECK (stage IN ('waiting', 'saving_rule', 'checking_rule', 'done', 'failed')),
        error       TEXT NOT NULL DEFAULT '' CHECK (error ~ '^[a-z_]{0,40}$'),
        result      JSONB NOT NULL DEFAULT '{}'::jsonb
            CHECK (jsonb_typeof(result) = 'object' AND pg_column_size(result) <= 4000),
        created_at  BIGINT NOT NULL,
        claimed_at  BIGINT NOT NULL DEFAULT 0,
        updated_at  BIGINT NOT NULL,
        PRIMARY KEY (guild_id, id),
        -- The state and the stage move together, so the page (which reads the stage) and the
        -- answer (which comes with `done` or `failed`) can never disagree.
        CHECK ((state, stage) IN (('waiting', 'waiting'), ('working', 'saving_rule'),
                                  ('working', 'checking_rule'), ('done', 'done'),
                                  ('failed', 'failed')))
    );
    CREATE INDEX web_house_rule_actions_open ON web_house_rule_actions (guild_id, seq)
        WHERE state IN ('waiting', 'working');
    """
    + _isolate("web_house_rule_actions")
    + r"""
    -- Queue one choice. The door checks what it can see: the caller is a DM of the campaign, the
    -- action is one of the three, the words have the right shape and the campaign's queue is not
    -- full. Answers 'ok' with the id, or 'bad_action', 'bad_arg' or 'too_soon' (ten open at
    -- once); NULL for anyone who is not a DM of the campaign (a player, another campaign's DM).
    -- A second press with the same words on the same rule gets the open one back. A choice the
    -- bot took and went quiet on for ten minutes goes back to waiting (it is not applied twice:
    -- the bot keeps what it already saved in `result`); one nobody took in half an hour ends as
    -- failed `not_taken` with its words blanked.
    CREATE FUNCTION dmbot_web_house_rule_action_add(
        g BIGINT, c TEXT, act TEXT, num INTEGER, ver INTEGER, r TEXT, i TEXT
    ) RETURNS JSONB
    LANGUAGE plpgsql SECURITY DEFINER AS $fn$
    DECLARE
        rid TEXT := replace(gen_random_uuid()::TEXT, '-', '');
        now_s BIGINT := floor(extract(epoch FROM clock_timestamp()))::BIGINT;
        have TEXT;
        want_r TEXT := COALESCE(r, '');
        want_i TEXT := COALESCE(i, '');
        want_n INTEGER := COALESCE(num, 0);
        want_v INTEGER := COALESCE(ver, 0);
    BEGIN
        IF dmbot_current_guild() IS DISTINCT FROM g
           OR NOT (g = ANY ((SELECT dmbot_web_guilds())::BIGINT[]))
           OR NOT EXISTS (SELECT 1 FROM campaign_dms d
                          WHERE d.guild_id = g AND d.campaign_id = c
                            AND d.user_id = dmbot_current_user()) THEN
            RETURN NULL;
        END IF;
        IF act IS NULL OR act NOT IN ('add', 'edit', 'remove') THEN
            RETURN jsonb_build_object('status', 'bad_action');
        END IF;
        -- Trimmed of every kind of white space the bot's `str.split()` drops, so the door and
        -- the bot count the same characters.
        want_r := btrim(want_r, E' \t\r\n\f\v');
        want_i := btrim(want_i, E' \t\r\n\f\v');
        IF (act IN ('add', 'edit') AND (want_r = '' OR char_length(want_r) > @RULE_CHARS@
                                        OR char_length(want_i) > @RULE_CHARS@))
           OR (act = 'remove' AND (want_r <> '' OR want_i <> ''))
           OR (act = 'add' AND (want_n <> 0 OR want_v <> 0))
           OR (act IN ('edit', 'remove') AND (want_n < 1 OR want_v < 1)) THEN
            RETURN jsonb_build_object('status', 'bad_arg');
        END IF;
        PERFORM pg_advisory_xact_lock(hashtextextended('house_rule_action:' || g::TEXT || c, 0));
        UPDATE web_house_rule_actions x SET rule = '', instead = ''
            WHERE x.guild_id = g AND x.campaign_id = c AND x.state IN ('done', 'failed')
              AND (x.rule <> '' OR x.instead <> '');
        DELETE FROM web_house_rule_actions x
            WHERE x.guild_id = g AND x.campaign_id = c AND x.created_at < now_s - 86400;
        UPDATE web_house_rule_actions x SET state = 'waiting', stage = 'waiting', claimed_at = 0,
                                            updated_at = now_s
            WHERE x.guild_id = g AND x.campaign_id = c AND x.state = 'working'
              AND x.updated_at < now_s - 600;
        UPDATE web_house_rule_actions x SET state = 'failed', stage = 'failed',
                                            error = 'not_taken', rule = '', instead = '',
                                            updated_at = now_s
            WHERE x.guild_id = g AND x.campaign_id = c AND x.state = 'waiting'
              AND x.updated_at < now_s - 1800;
        SELECT x.id INTO have FROM web_house_rule_actions x
            WHERE x.guild_id = g AND x.campaign_id = c AND x.user_id = dmbot_current_user()
              AND x.action = act AND x.number = want_n AND x.version = want_v
              AND x.rule = want_r AND x.instead = want_i AND x.state IN ('waiting', 'working');
        IF have IS NOT NULL THEN
            RETURN jsonb_build_object('status', 'ok', 'id', have);
        END IF;
        IF (SELECT count(*) FROM web_house_rule_actions x
            WHERE x.guild_id = g AND x.campaign_id = c AND x.state IN ('waiting', 'working')) >= 10
        THEN
            RETURN jsonb_build_object('status', 'too_soon');
        END IF;
        INSERT INTO web_house_rule_actions (guild_id, campaign_id, id, user_id, action, number,
                                            version, rule, instead, created_at, updated_at)
            VALUES (g, c, rid, dmbot_current_user(), act, want_n, want_v, want_r, want_i,
                    now_s, now_s);
        RETURN jsonb_build_object('status', 'ok', 'id', rid);
    END
    $fn$;

    -- The state of one choice, for the DM who made it (nobody else's): its state, stage, plain
    -- error word, result and times. Never its words. The same stale-choice sweep as the add
    -- door, so a page that only reads still sees an untaken choice end. NULL when there is no
    -- such choice of the caller's in this campaign, or it is over a day old.
    CREATE FUNCTION dmbot_web_house_rule_action(g BIGINT, c TEXT, aid TEXT) RETURNS JSONB
    LANGUAGE plpgsql SECURITY DEFINER AS $fn$
    DECLARE
        r web_house_rule_actions%ROWTYPE;
        now_s BIGINT := floor(extract(epoch FROM clock_timestamp()))::BIGINT;
    BEGIN
        IF dmbot_current_guild() IS DISTINCT FROM g
           OR NOT (g = ANY ((SELECT dmbot_web_guilds())::BIGINT[]))
           OR NOT EXISTS (SELECT 1 FROM campaign_dms d
                          WHERE d.guild_id = g AND d.campaign_id = c
                            AND d.user_id = dmbot_current_user()) THEN
            RETURN NULL;
        END IF;
        PERFORM pg_advisory_xact_lock(hashtextextended('house_rule_action:' || g::TEXT || c, 0));
        UPDATE web_house_rule_actions x SET rule = '', instead = ''
            WHERE x.guild_id = g AND x.campaign_id = c AND x.state IN ('done', 'failed')
              AND (x.rule <> '' OR x.instead <> '');
        UPDATE web_house_rule_actions x SET state = 'waiting', stage = 'waiting', claimed_at = 0,
                                            updated_at = now_s
            WHERE x.guild_id = g AND x.campaign_id = c AND x.state = 'working'
              AND x.updated_at < now_s - 600;
        UPDATE web_house_rule_actions x SET state = 'failed', stage = 'failed',
                                            error = 'not_taken', rule = '', instead = '',
                                            updated_at = now_s
            WHERE x.guild_id = g AND x.campaign_id = c AND x.state = 'waiting'
              AND x.updated_at < now_s - 1800;
        SELECT a.* INTO r FROM web_house_rule_actions a
            WHERE a.guild_id = g AND a.campaign_id = c AND a.id = aid
              AND a.user_id = dmbot_current_user() AND a.created_at >= now_s - 86400;
        IF NOT FOUND THEN
            RETURN NULL;
        END IF;
        RETURN jsonb_build_object('state', r.state, 'stage', r.stage, 'error', r.error,
            'action', r.action, 'result', r.result, 'createdAt', r.created_at,
            'updatedAt', r.updated_at, 'serverNow', now_s);
    END
    $fn$;
    DO $do$
    BEGIN
        EXECUTE format(
            'ALTER FUNCTION dmbot_web_house_rule_action_add(BIGINT, TEXT, TEXT, INTEGER,'
            ' INTEGER, TEXT, TEXT) SET search_path = pg_catalog, %I, pg_temp', current_schema());
        EXECUTE format(
            'ALTER FUNCTION dmbot_web_house_rule_action(BIGINT, TEXT, TEXT)'
            ' SET search_path = pg_catalog, %I, pg_temp', current_schema());
    END
    $do$;
    REVOKE ALL ON FUNCTION dmbot_web_house_rule_action_add(
        BIGINT, TEXT, TEXT, INTEGER, INTEGER, TEXT, TEXT) FROM PUBLIC;
    REVOKE ALL ON FUNCTION dmbot_web_house_rule_action(BIGINT, TEXT, TEXT) FROM PUBLIC;

    DO $do$
    BEGIN
"""
    + "".join(
        f"""        EXECUTE format('CREATE POLICY forget_house_rule_actions_read ON {t}
            FOR SELECT TO %I
            USING ({_GATE} AND {column} = dmbot_current_user())', current_user);
        EXECUTE format('CREATE POLICY forget_house_rule_actions_delete ON {t}
            FOR DELETE TO %I
            USING ({_GATE} AND {column} = dmbot_current_user())', current_user);
"""
        for t, column in DELETED
    )
    + r"""
    END
    $do$;
    CREATE FUNCTION dmbot_forget_house_rule_actions() RETURNS VOID
        LANGUAGE plpgsql SECURITY DEFINER
        AS $fn$
    DECLARE
        before TEXT := COALESCE(current_setting('dmbot.owner_sync', true), '');
    BEGIN
        IF dmbot_current_user() IS NULL THEN
            RETURN;
        END IF;
        PERFORM set_config('dmbot.owner_sync', 'forget_house_rule_actions', true);
        DELETE FROM web_house_rule_actions WHERE user_id = dmbot_current_user();
        -- (an error rolls the setting back, so only success restores it)
        PERFORM set_config('dmbot.owner_sync', before, true);
    END
    $fn$;
    DO $do$
    BEGIN
        EXECUTE format(
            'ALTER FUNCTION dmbot_forget_house_rule_actions()'
            ' SET search_path = pg_catalog, %I, pg_temp', current_schema());
    END
    $do$;
    REVOKE ALL ON FUNCTION dmbot_forget_house_rule_actions() FROM PUBLIC;
"""
)

SQL = WEB_HOUSE_RULE_ACTIONS.replace("@RULE_CHARS@", str(RULE_CHARS))

ISOLATED_TABLES: tuple[str, ...] = ("web_house_rule_actions",)

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = (
    (
        "dmbot_web_house_rule_action_add",
        "dmbot_web_house_rule_action_add(BIGINT, TEXT, TEXT, INTEGER, INTEGER, TEXT, TEXT)",
    ),
    ("dmbot_web_house_rule_action", "dmbot_web_house_rule_action(BIGINT, TEXT, TEXT)"),
    # Account deletion's call, made on the website like the other forgets.
    ("dmbot_forget_house_rule_actions", "dmbot_forget_house_rule_actions()"),
)
