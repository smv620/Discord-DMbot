// The switch of "Campaign setting" on a campaign's Settings tab (#4292, the website half of #4173 slice 2b): keep DMbot's guess at where the
// story is set, or pick a world, from the page. In a file of its own so the Settings tab only asks "is it on?". Switched off until core's
// half is deployed (migration 0672, the queue's `world` choice, and the bot applying it with Discord's own calls). Flip it with the
// What's new entry "Pick where your story is set, on the website" (docs/GO_LIVE.md).
export const WORLD_LIVE = false;
