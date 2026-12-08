// The words of the start-up wizard (#3956; docs/PLAN.md, "The campaign start-up wizard"; the doors are in docs/WIZARD_DESIGN.md).
// Plain words, one short page for each step. The PLAN's own sentences (Skip, the defaults) are used as written. Nothing here ever
// holds a document's words or a character sheet's: the pages show names the DM typed, file names, and counts.

import { minimumAge } from "./legal";

export type WizardStepId = "where" | "confirm" | "players" | "lore" | "secrets" | "rules" | "house" | "homebrew" | "data" | "world" | "finish";

/** The steps in order; the number is the step the draft keeps. */
export const WIZARD_STEPS: readonly WizardStepId[] = ["where", "confirm", "players", "lore", "secrets", "rules", "house", "homebrew", "data", "world", "finish"];

/** The seven supplements the rules step offers (PLAN, step 6). The codes are core's (wizard.py refuses any other). Choosing one only tells the rules advisor which books the table uses. */
// The books step 6 offers, alphabetical by title for the screen. Core keeps its own order; that only affects how saved values are sorted.
export const SUPPLEMENTS: readonly { code: string; title: string }[] = [
  { code: "bigby", title: "Bigby Presents: Glory of the Giants (2023)" },
  { code: "fizban", title: "Fizban's Treasury of Dragons (2021)" },
  { code: "ravnica", title: "Guildmasters' Guide to Ravnica (2018)" },
  { code: "mordenkainen", title: "Mordenkainen Presents: Monsters of the Multiverse (2022)" },
  { code: "theros", title: "Mythic Odysseys of Theros (2020)" },
  { code: "tasha", title: "Tasha's Cauldron of Everything (2020)" },
  { code: "xanathar", title: "Xanathar's Guide to Everything (2017)" },
];

// The consent button's label exactly as the bot has it (core/src/dmbot/consent_words.py), as the Help page quotes it.
const consentButton = `I'm ${minimumAge} or older, record me`;

export const wizardWords = {
  title: "Set up a campaign",
  notYet: "This page isn't available yet.",
  loading: "Loading…",
  signedOut: "You've been signed out. Sign in again, then come back to this page.",
  network: "We couldn't reach DMbot. Check your connection and try again.",
  needsName: "Give the campaign a name first.",
  badAnswer: "One of your answers can't be used. Check the page and try again.",
  noServer: "Open this page from Discord: use ＋ New campaign and pick \"Set up step by step on the website\".",
  failed: "We couldn't load this. Reload the page to try again.",
  expired: "Your unfinished setup was kept for 7 days and has been removed. You can start again.",
  noRoom: "Your plan has no room for another campaign. Change your plan or remove a campaign, then come back.",
  tooFast: "Too many tries at once. Wait a moment, then try again.",
  notAllowed: "You and DMbot both need to be in this server. Open this page again from ＋ New campaign in Discord, or sign out and back in if you joined the server recently.",
  saved: "Saved. You can leave and come back: your answers are kept for 7 days.",
  saving: "Saving…",
  step: (n: number, of: number): string => `Step ${n} of ${of}`,
  // The campaign's name, above the step line once it is named (#4301); the page cuts a long one with an ellipsis, so the full name is in its title.
  settingUp: (name: string): string => `Setting up: ${name}`,
  back: "Back",
  next: "Next",
  skip: "Skip",
  start: "Start",
  startLead: "A few short questions, one page each. You can skip any of them.",

  // The Skip words are PLAN's, as written. Skip asks only for the name, then the defaults apply.
  skipSays: "DMbot will use the defaults. You can upload your lore and story later from DMbot's menus.",
  skipAsk: "Skip the rest of the setup?",
  skipName: "What is the campaign called?",
  skipYes: "Skip and make the campaign",
  skipRights: "A file needs its box ticked first. Go back to the page with the file, tick the box, then try again.",
  skipNo: "Keep going",

  discard: "Throw this setup away",
  discardAsk: "Throw away everything entered so far?",
  discardYes: "Yes, throw it away",
  discardNo: "No, keep it",

  // Step 1: where the campaign is.
  where: {
    heading: "Where is your campaign?",
    lead: "Tell DMbot where your campaign's notes are. Pick one, or skip it and add things later.",
    dndbeyond: "A campaign on dndbeyond.com",
    file: "A file from my computer",
    drive: "A Google Drive file or folder",
    inviteLabel: "The campaign's invite link",
    inviteHint: "The link you send players so they can join on dndbeyond.com.",
    inviteBad: "That doesn't look like a dndbeyond.com campaign invite link. Copy it from the campaign's page and paste it here.",
    // The dndbeyond.com limit, in the PLAN's plain words.
    limit: "DMbot can't open a dndbeyond.com campaign page, because it is behind your sign-in, and DMbot never asks for your password. It keeps your invite link as the campaign's \"Join on dndbeyond.com\" button. To add characters, give each character's public sheet link, or paste the text of the campaign page below.",
    sheetLabel: "A character's public sheet link",
    sheetHint: "On dndbeyond.com, open the character and make its sheet public, then copy its link.",
    sheetAdd: "Add the character",
    sheetWaiting: "Reading the sheet…",
    sheetFound: (name: string): string => `Found ${name}.`,
    sheetPrivate: "That sheet is private. On dndbeyond.com, make it public, then try again.",
    sheetNotFound: "DMbot couldn't find a sheet at that link.",
    sheetSlow: "dndbeyond.com was too slow. Try again in a minute.",
    pasteLabel: "Optional: paste the text of the campaign's page",
    pasteHint: "Open the campaign page on dndbeyond.com, select everything, copy it and paste it here. DMbot looks for the campaign's name and the characters. The text is not kept.",
    pasteRead: "Look for the characters",
    pasteNone: "I couldn't find the characters in that text. You can add them by hand.",
    // Shown when the text was used but the box is empty (a reload: the text is kept in the page's memory only, never on the server).
    pastedEarlier: (n: number): string => `You pasted this page's text earlier. DMbot found ${n} ${n === 1 ? "character" : "characters"} in it (step 2). Paste it again only to read it again.`,
    pasteFound: (n: number): string => `Found ${n} ${n === 1 ? "character" : "characters"}. You will check them on the next page.`,
    fileLead: "You will add your files on the pages that follow: lore, secrets, rules, house rules and homebrew.",
    driveLead: "On the pages that follow, choose a Google Drive file or folder. DMbot can only see the files you pick.",
  },

  // Step 2: confirm the name and the characters.
  confirm: {
    heading: "Check the name and the characters",
    nameLabel: "The campaign's name",
    charactersLabel: "Player characters",
    none: "No characters yet. Add one below, or carry on and add them later.",
    fullLabel: "Character's full name",
    partyLabel: "What the party calls them",
    partyHint: "Optional. For example 'Tav' for 'Tavin Ashgrove'. Add one name at a time.",
    partyAdd: "Add",
    partyNamesList: "Names the party uses",
    partyFull: "That's the most: 8 names.",
    // The label reads "Public character sheet link from dndbeyond.com (optional)"; "dndbeyond.com" is a link to its site, so it comes in pieces.
    sheetLabelBefore: "Public character sheet link from ",
    sheetLabelLink: "dndbeyond.com",
    sheetLabelAfter: " (optional)",
    sheetLabel: "Public character sheet link from dndbeyond.com (optional)",
    add: "Add this character to the campaign",
    remove: "Remove",
    tooMany: "A setup holds up to 12 characters. Add the rest later from the Names page.",
  },

  // Step 3: who plays each character.
  players: {
    heading: "Who plays each character?",
    lead: "You can skip this. Pick who plays each character, or set it later on the Names page.",
    pending: "Not set yet",
    placeholder: "Pick a player…",
    none: "There are no characters to match yet.",
    before: "played with you before",
    open: "Show the players",
    listLabel: (character: string): string => `Players for ${character}`,
    noMatch: (typed: string): string => `No one called ${typed} is in this server's member list. Pick a name from the list, or leave it as Not set yet.`,
    noPlayerYet: (n: number): string => `${n} ${n === 1 ? "character has" : "characters have"} no player yet`,
    cannotSee: "DMbot can't see this server's members yet. You can set who plays each character later on the Names page.",
    loading: "Loading this server's members…",
    pickedEarlier: "Picked earlier",
  },

  // Steps 4 and 5: lore and secrets.
  lore: {
    heading: "Lore everyone knows",
    lead: "The backdrop of your campaign: the world, its places and its people, as the whole table knows them.",
  },
  secrets: {
    heading: "Secrets not yet revealed",
    lead: "What only you know so far: hidden identities, plots, hiding places. DMbot keeps these on your DM screen and does not send them to players.",
  },
  docs: {
    checkOnly: "DMbot only checks that it can open each file and counts its pages and words. It reads nothing until you press \"Make the campaign\".",
    add: "Add a file",
    addLink: "Add a link",
    addDrive: "Choose from Google Drive",
    linkLabel: "A link",
    linkBad: "A link must start with https://.",
    linkTooLong: "That link is too long for DMbot to keep. Use a shorter one.",
    remove: "Remove",
    none: "Nothing added.",
    // Step 8's homebrew links (#4211): only pages published on dndbeyond.com can be read.
    homebrewLinkLabel: "A link to homebrew you published on dndbeyond.com",
    homebrewLinkAdd: "Add this link",
    homebrewLinkBad: "DMbot can only read links from dndbeyond.com. Check the address and try again.",
    homebrewLinkMany: "That's the most links you can add here. Add the rest from the Homebrew page later.",
    // Step 7 also takes house rules typed in, so a DM with no file isn't sent away (#4211): kept as one document.
    typedLabel: "Or type your house rules here",
    typedNote: "One rule per line. Numbers are optional. DMbot reads them when you press \"Make the campaign\".",
    typedAdd: "Add these rules",
    typedName: "Typed house rules",
    typedEmpty: "Type at least one rule first.",
    // Pages that are only pictures (#4030): DMbot cannot read them, so the person types the text that matters into a file.
    picturePages: (n: number): string =>
      n === 1
        ? "1 page is pictures only, so DMbot can't read it. If it holds text that matters (tables, handouts, map names), type it into a text file and add that too."
        : `${n} pages are pictures only, so DMbot can't read them. If they hold text that matters (tables, handouts, map names), type it into a text file and add that too.`,
    counts: (pages: number, words: number): string =>
      `${pages > 0 ? `${pages} ${pages === 1 ? "page" : "pages"}, ` : ""}${words} ${words === 1 ? "word" : "words"}`,
    checking: "Checking the file…",
    unreadable: {
      empty: "This file is empty.",
      scanned: "This PDF looks scanned. Paste its text, or upload a text version.",
      locked: "This file is locked with a password.",
      too_big: "This file is too big. A PDF can be up to 50 MB and other files up to 10 MB. For a bigger PDF, add it in Discord.",
      doc_too_big: "This file has more text than DMbot reads at once. Split it into parts and add each part.",
      not_text: "DMbot can't read this kind of file. Use a text, Markdown, PDF or Word file.",
    } as Record<string, string>,
    full: "A setup holds up to 20 files. Remove one to add another.",
    // The right-to-use confirmation (CLAUDE.md, IP): required before DMbot reads shared material.
    rights: "I have the right to use what I add here, including any homebrew pages I link to.",
    rightsNote: "DMbot doesn't check this. It is recorded with your name and the date, and the files and links stay in this campaign only.",
    rightsNeeded: "Tick the box to say you have the right to use these files and links.",
  },

  // Step 6: rules.
  rules: {
    heading: "Which rules do you play?",
    lead: "Pick the rules DMbot uses first. You can pick a second set for when the first has no answer.",
    current: "5e current (2024)",
    legacy: "5e legacy (2014)",
    primaryLabel: "Primary rule set",
    secondaryLabel: "Secondary rule set (optional)",
    secondaryHint: "Used only when the primary rule set has no answer.",
    none: "None",
    uploadOwn: "Upload your own rule set…",
    houseNote: "House rules and homebrew come in the next steps. Don't add them here.",
    same: "The two sets must be different.",
    supplementsLabel: "Books your table uses",
    supplementsNote: "Choosing a book only tells DMbot's rules advisor which books you use. No book's text is stored.",
    ownLabel: "Your own ruleset",
    ownLead: "To add your own rules as a file, tick the box first.",
    ownRights: "I have the right to use this ruleset.",
  },

  // Steps 7 and 8.
  house: {
    later: "Not yet. After you finish, add your house rules on your campaign's House rules page.",
    heading: "House rules",
    lead: "Rules your table has changed. Add files, links, or one document that lists many links.",
  },
  homebrew: {
    later: "Not yet. After you finish, add your homebrew on your campaign's Homebrew page. You can add links there once the campaign exists.",
    heading: "Homebrew",
    lead: "Your own items, spells, monsters, lineages, classes and more. Add files, links, or one document that lists many links.",
  },

  // Step 9: data for improving DMbot.
  data: {
    heading: "Help improve DMbot?",
    lead: "Let DMbot use this campaign's story and transcripts to improve itself? It is your choice, and only for this campaign.",
    yes: "Yes, use this campaign's story",
    no: "No, keep it to this campaign",
    note: "Players still choose for themselves whether to be recorded.",
    pick: "Pick Yes or No to go on.",
  },

  // Step 10: where the story is set (#4292). The question and the lines are the ones agreed with the ux-critic on #4173; the menu's words
  // are the settings page's (world-words.ts). Skipping leaves the campaign with no setting.
  world: {
    heading: "🌍 Where is your story set?",
    lead: "Then DMbot knows which places are inside your world.",
    note: "You can change it later in the campaign's settings.",
    chosen: (name: string): string => `Saved: ${name}`,
    unsaved: "Not saved yet. Press Use this world.",
    none: "Nothing chosen yet. You can skip this.",
    own: "Use this world",
  },

  // Step 11: finish.
  finish: {
    heading: "Ready to make the campaign",
    lead: "DMbot will make the campaign, read your lore, then your secrets, and add what it is sure of. Afterwards it lists names for you to check. You don't need to press anything else.",
    summaryName: "Name",
    summaryRules: "Rules",
    summaryFiles: (n: number): string => `${n} ${n === 1 ? "file" : "files"} added`,
    summarySkipped: "Skipped steps use the defaults.",
    summaryData: (choice: "yes" | "no" | "none"): string =>
      `Help improve DMbot: ${choice === "yes" ? "yes, use this campaign's story" : choice === "no" ? "no, keep it to this campaign" : "not chosen (off)"}`,
    button: "Make the campaign",
    retry: "Try again",
    stages: {
      campaign: "Making the campaign",
      party: "Adding the party",
      rules: "Setting the rules",
      house_homebrew: "Adding house rules and homebrew",
      house: "Reading your house rules",
      homebrew: "Reading your homebrew",
      data_use: "Saving your choice",
      lore: "Reading the lore",
      secrets: "Reading the secrets",
      sure: "Adding what DMbot is sure of",
      clean: "Finishing up",
    } as Record<string, string>,
    done: "Your campaign is ready.",
    open: "Open the campaign",
    openDiscord: "Open in Discord",
    noChannels: "DMbot couldn't make the campaign's channels. In Discord, type /dmbot start in your server to set them up.",
    // What to do next in Discord (#4219), one line each; the bold words are the buttons and commands as Discord shows them.
    nextHeading: "Next, in Discord",
    next: [
      "Open your campaign's DM Bot channel. Your menu is there, with ⚙️ Manage DMbot.",
      "When you play, join your table's voice channel and type /dmbot start. DMbot asks which voice channel is the table the first time.",
      `Each player presses "${consentButton}" on DMbot's message to be recorded. Nobody is recorded until they do.`,
      "DMbot sends you a private message when there is something to check, like ✅ Check everything after a session.",
    ] as readonly string[],
    // The finish run's failure words (docs/WIZARD_DESIGN.md, 4.4).
    errors: {
      plan: "Your plan has no room for another campaign.",
      "not-allowed": "You and DMbot both need to be in this server. Open this page again from ＋ New campaign in Discord, or sign out and back in if you joined the server recently.",
      gone: "The setup was thrown away before it finished. Start again.",
      "no-key": "Your campaign is ready. DMbot can't read the lore until you add an AI key in Settings. Nothing is lost.",
      failed: "Something went wrong. Nothing you entered is lost. Try again in a minute.",
      party_failed: "Your campaign is ready, but DMbot couldn't add the party. Open the campaign and add the characters on its Names page.",
      channels_failed: "Your campaign is ready, but DMbot couldn't make its Discord channels. Check that DMbot may manage channels in your server. They are made the first time you type /dmbot start.",
      world_failed: "Your campaign is ready, but DMbot couldn't save where your story is set. Pick it again under Campaign setting in the campaign's Settings.",
      lore_failed: "Your campaign is ready, but DMbot couldn't read your lore. Add it again from the campaign's Lore page.",
      drive_gone: "Your campaign is ready, but a Google Drive file couldn't be read. Add it again from the campaign's pages.",
      house_unreadable: "Your campaign is ready, but DMbot couldn't read your house rules. Add them again from the campaign's House rules page.",
      house_failed: "Your campaign is ready, but DMbot couldn't add your house rules. Add them again from the campaign's House rules page.",
      homebrew_unreadable: "Your campaign is ready, but DMbot couldn't read your homebrew. Add it again from the campaign's Homebrew page.",
      homebrew_link_failed: "Your campaign is ready, but DMbot couldn't read a homebrew link. Add it again from the campaign's Homebrew page.",
      doc_link_failed: "Your campaign is ready, but DMbot couldn't read a link you added. Add it again from the campaign's pages.",
      homebrew_failed: "Your campaign is ready, but DMbot couldn't add your homebrew. Add it again from the campaign's Homebrew page.",
      docs_left: "Your campaign is ready. Add your house rules and homebrew on the campaign's House rules and Homebrew pages.",
      bad_answers: "Some of your answers couldn't be used. Go back, check them, and try again.",
      no_rights: "Tick the box that says you have the right to use your files, then try again.",
      lost: "DMbot stopped partway. Try again: it carries on where it stopped.",
    } as Record<string, string>,
    // The lore reader's pass and what it has found so far (#4213): a stage word, a count and two numbers, never a word of a document.
    passes: {
      first_read: "Reading the lore",
      reading: "Reading the lore",
      finding_names: "Finding names",
      finding_links: "Finding how they connect",
      sorting: "Working out what the players know",
    } as Record<string, string>,
    passPart: (done: number, total: number): string => `part ${done} of ${total}`,
    foundSoFar: (names: number, links: number): string =>
      `Found so far: ${names} ${names === 1 ? "name" : "names"}, ${links} ${links === 1 ? "connection" : "connections"}`,
    // What the run could not use, one line for each kind, when the campaign was made anyway (counts only: never a name or a link).
    notes: {
      house_unreadable: (n: number): string => `${n} ${n === 1 ? "house rules file" : "house rules files"} couldn't be read. Add ${n === 1 ? "it" : "them"} again from the House rules page.`,
      homebrew_unreadable: (n: number): string => `${n} ${n === 1 ? "homebrew file" : "homebrew files"} couldn't be read. Add ${n === 1 ? "it" : "them"} again from the Homebrew page.`,
      doc_link_failed: (n: number): string => `${n} ${n === 1 ? "link" : "links"} couldn't be read. Add ${n === 1 ? "it" : "them"} again from the campaign's pages.`,
      // Not a failure (#5095): names past one document's limit, the Lore page's words with where to upload the parts; "as many as" because the count is summed over the documents.
      names_cut: (n: number): string => `As many as ${n} more ${n === 1 ? "name was" : "names were"} left out. DMbot lists up to 200 names from one document. To get ${n === 1 ? "it" : "them"}, split the document and upload each part on the campaign's Lore page.`,
      homebrew_link_failed: (n: number): string => `${n} homebrew ${n === 1 ? "link" : "links"} couldn't be read. Add ${n === 1 ? "it" : "them"} again from the Homebrew page.`,
    } as Record<string, (n: number) => string>,
    // How the DM is told (#4213): from the start of the run, not after a minute. A private message in Discord, no email.
    told: "You can leave this page. When the campaign is ready, DMbot sends you a private message in Discord with what to check, and this page will say Ready. No email is sent.",
    toldClosed: "If your Discord private messages are closed, look in your campaign's DM Bot channel.",
    // The running clock, redrawn twice a second, and when the bot last moved (counts and times only, never a word of a document).
    runningFor: (seconds: number): string => `Running for ${seconds >= 60 ? `${Math.floor(seconds / 60)} min ` : ""}${seconds % 60} s`,
    lastProgress: (seconds: number): string => (seconds < 1 ? "Last progress just now" : `Last progress ${seconds} s ago`),
    working: "Working…",
  },
} as const;
