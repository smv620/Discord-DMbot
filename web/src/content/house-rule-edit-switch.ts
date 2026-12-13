// The switch of the house rule editor on the House rules page (#3775): add, change and remove one of the campaign's own rules, then
// "Which wins?" when the new words clash with another rule. It stays off until core's queue and doors (#5501, migrations 0677 and
// 0678) are merged and deployed, DMBOT_WEB_HOUSE_RULE_EDIT and DMBOT_WEB_RULE_SHARING (the "Which wins?" answer goes through that
// queue) are on, and the bot is restarted with the change (docs/GO_LIVE.md).
export const HOUSE_RULE_EDIT_LIVE = false;
