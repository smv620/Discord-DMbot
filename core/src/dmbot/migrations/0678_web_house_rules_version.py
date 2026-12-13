"""0678_web_house_rules_version

The website's house rules read carries each rule's version (#3775).
"""

from __future__ import annotations

# The house rule editor (0677) sends the version of the rule the page showed, so a rule another DM
# changed meanwhile is refused (`unchanged_since`) instead of overwritten, exactly as Discord's Edit
# and Remove buttons do. The read had no version, so it is added to each rule: a plain count of
# changes, nothing a reader could not already see in the rule itself. Nothing else about the read
# changes (it is still for anyone in the server). Replacing a function drops its `SET search_path`,
# so that is put back, as 0385 does; the grant of the web role is kept by the replace.
SQL = r"""
    CREATE OR REPLACE FUNCTION dmbot_web_house_rules(g BIGINT, c TEXT) RETURNS JSONB
    LANGUAGE plpgsql SECURITY DEFINER AS $fn$
    DECLARE
        camp campaigns%ROWTYPE;
    BEGIN
        IF dmbot_current_guild() IS DISTINCT FROM g
           OR NOT (g = ANY ((SELECT dmbot_web_guilds())::BIGINT[])) THEN
            RETURN NULL;
        END IF;
        SELECT * INTO camp FROM campaigns WHERE guild_id = g AND id = c;
        IF NOT FOUND THEN
            RETURN NULL;
        END IF;
        RETURN jsonb_build_object(
            'name', camp.name,
            'rules', COALESCE((
                SELECT jsonb_agg(jsonb_build_object(
                           'number', r.number, 'rule', r.rule, 'supersedes', r.supersedes,
                           'fromSet', r.from_set, 'version', r.version) ORDER BY r.number DESC)
                FROM house_rules r WHERE r.guild_id = g AND r.campaign_id = c), '[]'::jsonb),
            'sets', COALESCE((
                SELECT jsonb_agg(jsonb_build_object(
                           'name', f.set_name, 'version', f.version,
                           'rules', CASE WHEN jsonb_typeof(f.content -> 'rules') = 'array'
                                         THEN f.content -> 'rules' ELSE '[]'::jsonb END)
                       ORDER BY f.position, f.followed_at, f.set_id)
                FROM rule_set_follows f
                WHERE f.guild_id = g AND f.campaign_id = c AND f.kind = 'house_rules'),
                '[]'::jsonb));
    END
    $fn$;
    DO $do$
    BEGIN
        EXECUTE format(
            'ALTER FUNCTION dmbot_web_house_rules(BIGINT, TEXT)'
            ' SET search_path = pg_catalog, %I, pg_temp',
            current_schema());
    END
    $do$;
    REVOKE ALL ON FUNCTION dmbot_web_house_rules(BIGINT, TEXT) FROM PUBLIC;
"""

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = ()
