"""0674_campaign_facts_last_work

My Account orders a person's campaigns by when each was last used (#5037). An import or a lore
upload made from Discord moved nothing, because the facts door did not say when one finished
(#5043). It now also returns `lastWorkAt`: the newest finished import (`session_imports`, when it
was loaded) or finished lore upload (`lore_uploads`, when it last changed) of the campaign, or
null when there is none. A time only: no file name, no text, no person.
"""

from __future__ import annotations

# The door is read back from the database as it is and each anchor must be found exactly once, so
# a drift stops the migration instead of editing the wrong line (the 0403, 0443 and 0454 way).
SQL = r"""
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
              AND p.proname = 'dmbot_web_campaign_facts';
        def := pg_temp.swap_n(
            def, $q$'startedAt', x.created_at, 'lastPlayedAt', x.last_played_at,$q$,
            $q$'startedAt', x.created_at, 'lastPlayedAt', x.last_played_at,
                'lastWorkAt', x.last_work_at,$q$, 1);
        def := pg_temp.swap_n(
            def, $q$k.last_played_at, d.user_id IS NOT NULL AS is_dm,$q$,
            $q$k.last_played_at, d.user_id IS NOT NULL AS is_dm,
                    NULLIF(GREATEST(
                        COALESCE((SELECT max(i.imported_at) FROM session_imports i
                                  WHERE i.guild_id = g AND i.state = 'done'
                                    AND EXISTS (SELECT 1 FROM transcript_sessions t
                                                WHERE t.guild_id = g AND t.id = i.session_id
                                                  AND t.campaign_id = k.id)), 0),
                        COALESCE((SELECT max(u.updated_at) FROM lore_uploads u
                                  WHERE u.guild_id = g AND u.campaign_id = k.id
                                    AND u.state = 'done'), 0)), 0) AS last_work_at,$q$, 1);
        EXECUTE def;
    END
    $do$;
"""

ISOLATED_TABLES: tuple[str, ...] = ()

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = ()
