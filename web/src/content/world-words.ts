// The words of "Campaign setting" on a campaign's Settings tab (#4292), agreed with the ux-critic on #4173 and the same as Discord's
// settings card (core dm_screen/setting_field.py). Plain words. Only a DM changes it.
export const worldWords = {
  label: "Campaign setting",
  kept: (name: string): string => `Campaign setting: ${name}`,
  guessed: (name: string): string =>
    `Campaign setting: ${name}? DMbot guessed this from your adventure. Keep it, or pick another.`,
  none: "Campaign setting: not set. Pick one here, or open a big place's card (a region or bigger) and tap 🌍 Make it the setting.",
  keep: "✅ Keep it",
  pickAnother: "Pick another",
  pickOne: "Pick one",
  cancel: "Cancel",
  pickLabel: "Which world is your story in?",
  pickPlaceholder: "Pick a world",
  /** One line of the menu: the world's own name, then what it is. */
  option: (label: string, description: string): string =>
    `${label} — ${description}`,
  own: "Somewhere of my own",
  ownDescription: "Type its name",
  ownLabel: "Your world's name",
  ownHint: "Like Golarion or Middle Vale",
  use: "Use this world",
  saved: (name: string): string =>
    name ? `Campaign setting is now ${name}.` : "Saved.",
  savedKept: (name: string): string => (name ? `Kept: ${name}.` : "Saved."),
  ownNeeded: "Type its name to go on.",
  waiting: "Waiting for DMbot to pick it up.",
  working: "DMbot is saving it.",
  quiet:
    "DMbot hasn't answered yet. Your choice is still waiting. Reload this page in a minute to see it.",
  failed: "That didn't work. Nothing was changed. Try again in a moment.",
  loadFailed:
    "Saved, but we couldn't reload the setting. Reload the page to see it.",
  problems: {
    "not-allowed": "Only a DM of this campaign can change this.",
    "not-found": "That campaign isn't here any more.",
    "bad-value":
      "That isn't a world DMbot can use. Pick again, or type its name.",
    "too-soon":
      "You're changing things quickly. Wait a few seconds and try again.",
  } as Record<string, string>,
};
