"""0661_knower_learned

A character's own learned time for a fact (#5412, fact_times slice 6; fact_times.md 2.9).
"""

from __future__ import annotations

# A knower row says which character knows a statement. A character told later ("Tell Mira", a
# "Let me choose" catch-up, a join, a kept "who learned what", a secret name told) learned it at
# another moment from the table: the session it was then and the game minute of the clock of the
# character's own group. Empty is "as the fact says" (2.9), the common case, so there is no backfill
# and no row-level security is opened. The two are independent: a press between sessions with no
# clock has a session and no game time. `learned_session_at` is real time (Unix seconds) and
# `learned_game_time` game minutes, both 64-bit, as the relation's own (0656).
SQL = r"""
    ALTER TABLE memory_knowers
        ADD COLUMN learned_session_at BIGINT CHECK (learned_session_at >= 0),
        ADD COLUMN learned_game_time BIGINT CHECK (learned_game_time >= 0);
"""
