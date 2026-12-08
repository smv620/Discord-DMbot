"""0656_fact_times

When a fact happened and when the table learned it (#5362; docs/design/fact_times.md, slice 2).
"""

from __future__ import annotations

# A fact carries two times (fact_times.md 2.1). "Learned" is `learned_game_time`, the game minute
# of the clock when the table first heard it; until this, only the real session (`from_session_at`)
# was kept. "Happened" is the story's own words (`when_words`), a span of game minutes only when
# code can work one out from the clock (`when_earliest`, `when_latest`; never the AI's sum, rule 2),
# who said it (`when_from`), and where it sits inside a season or a moon with no calendar
# (`when_in`, `timebot.named_times.NamedTime.to_json`: one small JSON value, read whole and compared
# in code, never searched in SQL, so text and not five columns; '' for none). The claim keeps the
# reader's words and whether the table saw it (`when_said`, `when_seen`), for slice 3.
#
# Nothing happens after it was learned (rule 3), so the database refuses a `when_latest` or a
# `when_earliest` after `learned_game_time` when both are set (a span may have only its start),
# and a span that ends before it starts. Every column has a default and nothing fills it yet, so
# no row changes and no row-level security is opened. The
# columns sit on rows that are already isolated, backed up and moved with their campaign: nothing
# new for `campaigns/tables.py` or the move cascade.
SQL = r"""
    ALTER TABLE memory_relations
        ADD COLUMN when_words TEXT NOT NULL DEFAULT ''
            CHECK (char_length(when_words) <= 200),
        ADD COLUMN when_earliest BIGINT CHECK (when_earliest >= 0),
        ADD COLUMN when_latest BIGINT CHECK (when_latest >= 0),
        ADD COLUMN when_from TEXT NOT NULL DEFAULT ''
            CHECK (when_from IN ('', 'said', 'worked_out', 'seen', 'dm')),
        ADD COLUMN when_in TEXT NOT NULL DEFAULT ''
            CHECK (char_length(when_in) <= 200),
        ADD COLUMN learned_game_time BIGINT CHECK (learned_game_time >= 0),
        ADD CONSTRAINT memory_relations_when_span
            CHECK (when_earliest IS NULL OR when_latest IS NULL OR when_earliest <= when_latest),
        ADD CONSTRAINT memory_relations_when_not_after_learned
            CHECK (when_latest IS NULL OR learned_game_time IS NULL
                   OR when_latest <= learned_game_time),
        ADD CONSTRAINT memory_relations_when_start_not_after_learned
            CHECK (when_earliest IS NULL OR learned_game_time IS NULL
                   OR when_earliest <= learned_game_time);
    ALTER TABLE memory_claims
        ADD COLUMN when_said TEXT NOT NULL DEFAULT ''
            CHECK (char_length(when_said) <= 200),
        ADD COLUMN when_seen BOOLEAN NOT NULL DEFAULT false;
"""
