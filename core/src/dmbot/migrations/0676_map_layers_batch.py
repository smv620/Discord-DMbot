"""0676_map_layers_batch

The change-log batch of a map's latest layer read (#4698, the website's Undo of a map read).
"""

from __future__ import annotations

# A close read writes what the map shows outright as layer rows in a batch of their own
# (`MapStore.record_positions`, #4700), and until now only Discord's note knew that batch. Keeping
# it on the map lets the website's World notes offer the same one Undo (`world-undo`, which takes a
# batch). It is housekeeping like `pins_read_at` (0530): not in the change log and not in a backup,
# since a batch means nothing once the change log it points into is gone (a restore starts it
# empty). NULL: no layer read, or the latest wrote no rows. A later read replaces it, so an Undo
# never takes back a read the DM has since replaced. Empty for every existing map, so there is no
# backfill and no row-level security is opened.
SQL = r"""
    ALTER TABLE campaign_maps
        ADD COLUMN layers_batch BIGINT CHECK (layers_batch > 0);
"""
