"""0673_wizard_world_step

The wizard's new step, "Where is your story set?" (#4292), comes after the data step, so the steps
before it keep their numbers and a draft already begun keeps its place: the draft saves ten
steps (the finish page after it is still the page's own). The draft's key list takes `world`
(`world:<key>` for one of the DM's worlds or `own:<name>` for a typed one; the shape is checked by
the website's wrapper and again by the bot at Finish, which is also what turns it into the
campaign's setting). Nothing is stored anywhere but the DM's own draft.
"""

from __future__ import annotations

# Each door is read back from the database as it is and every anchor must be found exactly once, so
# a drift stops the migration instead of editing the wrong line (the 0403, 0443 and 0454 way).
_KEYS_OLD = "'skipped', 'homebrew_links')"
_KEYS_NEW = "'skipped', 'homebrew_links', 'world')"

SQL = (
    r"""
    CREATE OR REPLACE FUNCTION pg_temp.swap_n(def text, old text, new text, n integer) RETURNS text
    LANGUAGE plpgsql AS $f$
    BEGIN
        IF (length(def) - length(replace(def, old, ''))) <> length(old) * n THEN
            RAISE EXCEPTION 'not found % times: %', n, left(old, 80);
        END IF;
        RETURN replace(def, old, new);
    END
    $f$;
    ALTER TABLE wizard_drafts DROP CONSTRAINT wizard_drafts_step_check;
    ALTER TABLE wizard_drafts ADD CONSTRAINT wizard_drafts_step_check CHECK (step BETWEEN 1 AND 10);
    DO $do$
    DECLARE
        def text;
    BEGIN
        SELECT pg_get_functiondef(p.oid) INTO def FROM pg_proc p
            WHERE p.pronamespace = current_schema()::regnamespace
              AND p.proname = 'dmbot_web_wizard_set';
        def := pg_temp.swap_n(def, 'st > 9 OR patch IS NULL', 'st > 10 OR patch IS NULL', 1);
        def := pg_temp.swap_n(def, $q$"""
    + _KEYS_OLD
    + r"""$q$, $q$"""
    + _KEYS_NEW
    + r"""$q$, 1);
        EXECUTE def;
        SELECT pg_get_functiondef(p.oid) INTO def FROM pg_proc p
            WHERE p.pronamespace = current_schema()::regnamespace
              AND p.proname = 'dmbot_web_wizard_skip';
        def := pg_temp.swap_n(def, 'st > 9 THEN', 'st > 10 THEN', 1);
        def := pg_temp.swap_n(def, 'LEAST(st + 1, 9)', 'LEAST(st + 1, 10)', 1);
        EXECUTE def;
    END
    $do$;
"""
)

ISOLATED_TABLES: tuple[str, ...] = ()

WEB_ROLE_FUNCTIONS: tuple[tuple[str, str], ...] = ()
