"""0659_description_from

Where an entry's description words came from (#5333, for the graph-improvement poster, #3742).
"""

from __future__ import annotations

# Every writer of `memory_entities.description` now says where its words came from: the DM typed
# them ('dm'), they were read from a lore upload ('upload', with the upload's kind, as
# `memory_link_sources.upload_kind`), from a picture ('picture'), or heard at the table
# ('session', with who said the lines). NULL is unknown: every description written before this
# column, and any written by DMbot in its own fixed words. Unknown is held: the poster never quotes
# it. No row is filled, so no row-level security is opened. An upload always has its kind and a
# session its speakers, and nothing else has either, as the store writes them
# (`description_from.columns`): a session with nobody recorded is written unknown instead.
SQL = r"""
    ALTER TABLE memory_entities
        ADD COLUMN description_from TEXT
            CHECK (description_from IN ('dm', 'upload', 'picture', 'session')),
        ADD COLUMN description_upload_kind TEXT
            CHECK (description_upload_kind IN ('own_writing', 'unknown')),
        ADD COLUMN description_speakers BIGINT[],
        ADD CONSTRAINT memory_entities_description_upload_kind
            CHECK ((description_upload_kind IS NOT NULL)
                   = (description_from IS NOT DISTINCT FROM 'upload')),
        ADD CONSTRAINT memory_entities_description_speakers
            CHECK ((coalesce(cardinality(description_speakers), 0) > 0)
                   = (description_from IS NOT DISTINCT FROM 'session'));
"""
