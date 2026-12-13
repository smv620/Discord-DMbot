"""0686_link_upload_kind

The kind of upload a waiting connection was read from (#5519, #3742 point 2).
"""

from __future__ import annotations

# A kept connection records its upload's kind on `memory_link_sources.upload_kind` (0635): the DM's
# own writing, or unknown. Until now the keep assumed "own writing" for every waiting connection,
# because both ways to upload were a DM's. The kind is now decided once, when the upload is read
# (`own_writing` only when the uploader is one of the campaign's DMs at that moment), and travels
# with the waiting connection (and a "which one?" question on the way), so the keep copies it and
# never assumes. Rows already waiting were all read from a DM's upload and are kept as they would
# have been (`own_writing`, the ruling on #5519: stored rows are not changed); a row written from
# now on without a kind is `unknown`, the safe side, since the poster only ever quotes own writing.
# (A waiting place parent DMbot assumed, which may come from a session's lines, gets the same label;
# it is harmless: an assumed row records no source, and a text that states it sets its own kind.)
SQL = r"""
    ALTER TABLE backstory_links
        ADD COLUMN upload_kind TEXT NOT NULL DEFAULT 'own_writing'
            CHECK (upload_kind IN ('own_writing', 'unknown'));
    ALTER TABLE backstory_links ALTER COLUMN upload_kind SET DEFAULT 'unknown';
    ALTER TABLE backstory_which
        ADD COLUMN upload_kind TEXT NOT NULL DEFAULT 'own_writing'
            CHECK (upload_kind IN ('own_writing', 'unknown'));
    ALTER TABLE backstory_which ALTER COLUMN upload_kind SET DEFAULT 'unknown';
"""
