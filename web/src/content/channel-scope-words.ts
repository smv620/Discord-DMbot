// The words of "Who can see this campaign's channels" on a campaign's Settings tab (#3894), the same as Discord's 🔒 card
// (core dm_screen/channel_sync_ui.py) where there is one. Plain words. Only a DM changes it; a player only reads it.
export const channelScopeWords = {
  heading: "Who can see this campaign's channels",
  loading: "Loading who can see the channels…",
  failedToLoad:
    "We couldn't load who can see the channels. Reload the page, or try again in a minute.",
  people: "Campaign people only",
  everyone: "Everyone in the server",
  /** What the saved choice means, for the DM and for a player. */
  saidPeople:
    "Only the people in this campaign can see its DM Bot and transcript channels. That means its DMs, its players and anyone recorded at its table, plus the people you add below.",
  saidEveryone:
    "Everyone in the server can see this campaign's DM Bot and transcript channels.",
  /** The line about transcripts: the same rule on the website. */
  transcriptsPeople:
    "Only the people in this campaign can read its transcripts.",
  transcriptsEveryone:
    "Everyone in the server can read this campaign's transcripts.",
  choose: "Choose who can see them",
  tap: "Tap a choice to change it.",
  scopeNote:
    "This covers the DM Bot and transcript channels. The DM screen has its own setting.",
  everyoneWarning:
    "Everyone in the server can then read the full transcripts, spoilers included.",
  askEveryone:
    "Let everyone in the server see the channels and read the transcripts? That includes spoilers.",
  yesEveryone: "Yes, let everyone see",
  cancel: "Cancel",
  dmOnly: "Only a DM of this campaign can change this.",
  chosen: "chosen",
  // The list of people added by hand (Discord's 👥 Add or remove people).
  listHeading: "People you added",
  listLead: (max: number): string =>
    `People you add here can see the channels and read the transcripts too. You can add up to ${max}.`,
  nobody: "You haven't added anyone yet.",
  alsoSee:
    "DMs, players and anyone recorded at the table always can see them. They aren't listed here.",
  remove: "Remove",
  removeLabel: (name: string): string => `Remove ${name}`,
  addHeading: "Add a person",
  searchLabel: "Search for a member by name",
  add: "Add",
  addLabel: (name: string): string => `Add ${name}`,
  searching: "Looking…",
  loadingMembers: "Loading members…",
  noMatch: "No one found with that name. Try fewer letters.",
  nobodyToAdd: "No one else to add right now.",
  /** Always shown under the search: DMbot keeps names only for people who agreed to be recorded here, and game masters. */
  inDiscord:
    "Don't see them? You can add anyone in your server from Discord. Type /dmbot settings, then tap 🔒 Who can see the channels, then 👥 Add or remove people.",
  full: (max: number): string =>
    `The list is full (${max} people). Remove someone first.`,
  searchFailed: "We couldn't look that up. Try again in a moment.",
  // The wait for the bot's answer (#2564): DMbot's stage, how long, when it last moved.
  waiting: "Waiting for DMbot to pick it up.",
  working: "DMbot is changing it.",
  quiet:
    "DMbot hasn't answered yet. Your change is still waiting and will apply when DMbot is back. Reload this page in a minute to see it.",
  savedChoice: (everyone: boolean): string =>
    everyone
      ? "Everyone in the server can see the channels now."
      : "Only the campaign's people can see the channels now.",
  savedAdd: (name: string): string =>
    `${name} can see this campaign's channels now.`,
  savedRemove: (name: string): string =>
    `${name} is off the list. They can still see the channels if they are a DM, a player or recorded at the table.`,
  failed:
    "That didn't work. Try again in a moment. If it keeps failing, use /dmbot settings in Discord.",
  problems: {
    "not-allowed": "Only a DM of this campaign can change this.",
    "not-found": "That campaign isn't here any more.",
    "bad-value": "That person isn't in this server any more. Search again.",
    "unknown-person":
      "That person isn't in this server any more. Search again.",
    "too-many-masters": "The list is full (25 people). Remove someone first.",
    "too-soon":
      "You're changing things quickly. Wait a few seconds and try again.",
  } as Record<string, string>,
};
