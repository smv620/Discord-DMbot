"""0665_claim_learned

A waiting visit keeps the game minute the table learned it (#5424; Supervisor's ruling on #5400).
"""

from __future__ import annotations

# The website words a waiting visit's question as Discord does ("learned on Day 5", and the day its
# words work out to), but the web role may not read the clock history against the claim's lines,
# which is what `store.learned_at` does. So the bot stores that one number when it files the claim:
# the same value `ClaimStore.visit_times` computes and the same column and check as
# `memory_relations.learned_game_time` (0656). Never words: a game minute stays right when the
# calendar or a mark changes. Its "when said" columns are `when_said` and `when_seen` (0656). NULL:
# not known (no clock ran, an import, no line) or a row from before this; the reader then works it
# out as before. `backstory_links` gets none: a lore upload has no learned time (rule 6). No row is
# filled, so no row-level security is opened.
SQL = r"""
    ALTER TABLE memory_claims
        ADD COLUMN learned_game_time BIGINT CHECK (learned_game_time >= 0);
"""
