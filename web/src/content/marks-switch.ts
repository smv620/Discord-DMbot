// The DM's marks of the day on a campaign's Settings (#5420, page half of #5416, fact_times slice 7b): see the marks and set or clear one,
// as 📌 Mark today does in Discord. Off until core's marks routes (#5419, migration 0664) are deployed and dev1 has set a mark, seen a refused
// one in core's sentence and cleared one, and a player's Settings shows none (docs/GO_LIVE.md, `MARKS_LIVE`). Never flipped in the same
// deploy as the core change.
export const MARKS_LIVE = false;
