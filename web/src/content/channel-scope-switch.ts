// The switch of "Who can see this campaign's channels" on a campaign's Settings tab (#3894, the website's half of #3891): the
// setting, the list of people a DM added by hand, and the plain line that a campaign's transcripts are for its people. In a file
// of its own so the Settings tab, which only asks "is it on?", does not carry the panel's words. Switched off until core's half
// is deployed (migration 0671, `GET /me/campaigns/{ref}/channel-scope`, the queue's `channels_visibility` and `channel_person`
// choices, and the bot applying them). Flip it with the What's new entry "Who can see the channels, on the website"
// (docs/GO_LIVE.md).
export const CHANNEL_SCOPE_LIVE = false;
