/**
 * The web API the account page talks to (#435, core/src/dmbot/web/), as the site sees it.
 *
 * Security rules (#434, #435):
 * - Sign-in happens on the API: the browser goes to /auth/discord/start and comes back to
 *   /account with an httpOnly session cookie. The site never sees a Discord token, and
 *   nothing is ever put in a URL or in localStorage.
 * - Every call sends the cookie (credentials: "include") and a custom header, so a plain
 *   cross-site form can't make one (the API rejects requests without it).
 * - Discord ids are strings: they don't fit in a JavaScript number.
 */
import type { PlanId } from "../content/pricing";

export type PlanStatus = "active" | "grace" | "lapsed";

export interface MyPlan {
  id: PlanId;
  status: PlanStatus;
  /** Listening hours used this billing month (can have a fraction). */
  hoursUsed: number;
  hoursCap: number;
  /** ISO date the hours start again (the next billing day), or null. */
  renewsOn: string | null;
  /** ISO date a failed payment must be fixed by (status "grace"), or null. */
  graceEndsOn: string | null;
  /** ISO date a cancelled plan ends (it works until then and does not renew), if it was. */
  endsOn?: string;
  /** What the plan is doing (#2165): renews, cancelled but still works, another plan starts at the
   * period's end, or stopped. Missing from an API older than that. */
  state?: "active" | "ending" | "changing" | "expired";
  /** ISO date a stopped plan ended (state "expired"). */
  endedOn?: string;
  /** The plan that starts on `nextPlanOn` (state "changing"). */
  nextPlan?: PlanId;
  nextPlanOn?: string;
}

export interface Campaign {
  id: string;
  name: string;
  serverName: string;
  /** ISO date and time of the last session, or null if never played. */
  lastPlayedAt: string | null;
  /** The latest of this person's own last visit, the campaign's last session and its creation (#5037); the account page's order. Absent from an older API. */
  lastAccessedAt?: string | null;
  status: "active" | "paused";
  /** "owner": uses your hours. "co-dm": you help run it. "player": you play in it (#2460). */
  role: "owner" | "co-dm" | "player";
  /** Importing older sessions works in this campaign's server (#2259), even while the site's own
   * IMPORT_LIVE is off: the owner's test servers. Missing from an API older than that. */
  importsOn?: boolean;
  /** The campaign's address, `<server>.<campaign>`, as the other pages' addresses (#2416). Missing
   * from an API older than that: the campaign is then not linked. */
  ref?: string;
  /** The facts on the card (#2460), each left out when there is none: DMbot is listening there
   * now, the sessions played, hours played (two decimals), player characters claimed, NPCs the
   * person may see, and when the campaign was started (ISO). Missing from an older API. */
  live?: boolean;
  sessions?: number;
  hoursPlayed?: number;
  players?: number;
  npcs?: number;
  startedAt?: string;
  /** An offer to hand this campaign over by email that nobody has answered yet (#2534; core #2532):
   * when it was sent and when it ends, never the address. Missing from an older API. */
  handover?: { sentAt: string; expiresAt: string } | null;
  /** False when the account's server list doesn't have this campaign's server, or DMbot isn't in it any more
   * (#2555; core #2554). Only the owner's campaigns can be like that. Missing from an older API. */
  serverReachable?: boolean;
  /** Whether this person may delete the campaign: the plan holder, or a game master of a campaign that
   * has no owner yet (#2555). Missing from an older API: the owner may. */
  canDelete?: boolean;
}

/** What the bot has switched on, as it wrote it when it last started (#3693): names and sentences only. */
export interface FeaturesList {
  /** Unix seconds. */
  writtenAt: number;
  on: { name: string; words: string }[];
  off: string[];
}

/** One campaign's own page (#2416): what to call it, and whether the person runs it. */
/** One call DMbot made to the AI inside a lore read or an import, as the DM's windows show it (#3710): the first
 * 500 characters of what was asked and of what came back, each ending "[...]" when there was more. */
export interface AiFeedEntry {
  /** The lore upload's id, or the id of the session the import made. */
  job: string;
  /** The call's number within its job. */
  n: number;
  /** Unix seconds. */
  at: number;
  service: string;
  model: string;
  step: string;
  prompt: string;
  reply: string | null;
  state: "waiting" | "done" | "failed";
  reason: string | null;
}

export interface AiFeedRead {
  entries: AiFeedEntry[];
  /** How many calls were not written (and so are not shown). */
  lost: number;
}

export interface CampaignPage {
  ref: string;
  name: string;
  serverName: string;
  /** "owner" and "co-dm" are the campaign's DMs; "player" is anyone else in its server. */
  role: "owner" | "co-dm" | "player";
  importsOn?: boolean;
  /** The campaign's current choices, for its game masters only (#2461). */
  settings?: CampaignSettings;
  /** What DMbot has switched on, for its game masters only; missing until the bot has written it (#3693). */
  features?: FeaturesList;
}

/** One of the three choices a game master can change on the Settings tab (#2484). */
export type CampaignSettingName = "visibility" | "level" | "retention";

/** A choice the queue carries: the three above, an optional rule switched on or off (#2753), or a game master
 * added or removed (#2768: `value` is the person's id, `on` true to add). */
export type QueuedSetting = CampaignSettingName | "optional_rule" | "co_dm" | "pause" | "story_mode" | "dndbeyond_invite" | "rulesets" | "share_improve" | "ask_before_adding" | "map_checks" | "rules_cards" | "channels_visibility" | "channel_person" | "world";

/** One person on the list a game master added by hand to those who see the campaign's channels (#3894). */
export interface ChannelPerson {
  userId: string;
  name: string;
}

/** Who can see a campaign's channels (#3894; core web/channel_scope.py): the choice, for every one of the campaign's people;
 * `byHand` and `max` only for a game master (a player never gets the list). */
export interface ChannelScope {
  visibility: "people" | "everyone";
  max?: number;
  byHand?: ChannelPerson[];
}

/** One of a campaign's game masters (#2768; core web/game_masters.py). `plan` is the one whose plan runs the
 * campaign (cannot be removed); `you` is the person looking (may leave). */
export interface GameMaster {
  userId: string;
  name: string;
  plan: boolean;
  you: boolean;
}

/** The campaign's game masters and the most it can have (#2768). */
export interface GameMasters {
  max: number;
  gameMasters: GameMaster[];
}

/** Someone a game master can offer as one more: a member who agreed to be recorded (#2768). */
export interface GameMasterCandidate {
  userId: string;
  name: string;
}

/** One optional rule from another book, as the Settings tab lists it (#2753; core web/optional_rules.py).
 * `changed` is true when the game master chose it, false when it follows the campaign's default. */
export interface OptionalRule {
  id: string;
  book: string;
  name: string;
  summary: string;
  on: boolean;
  changed: boolean;
}

/** The optional rules that apply to the campaign's main rules (#2753). */
export interface OptionalRules {
  /** The main rules in words, e.g. "2024 rules". */
  main: string;
  rules: OptionalRule[];
  /** A sentence about rules left out because the main rules have their own version, or "". */
  note: string;
  default: boolean;
}

/** Where a choice sent to the bot stands. `error` is the bot's word when it failed (`needs_confirm`,
 * `refused` with Discord's words in `note`, `not_allowed`, `not_found`, `bad_value`, `failed`); `note`
 * is what Discord would say about it. */
export interface CampaignSettingAnswer {
  state: "waiting" | "working" | "done" | "failed";
  error: string;
  setting: QueuedSetting;
  value: string;
  note: string;
  /** How long the choice has waited, in the shared shape (#3355): the stage, when it began and last moved, the
   * server's clock, and `stalled` or `failed` with a reason code. Times and codes only. Absent from an older server. */
  progress?: JobProgress | null;
}

/** A campaign's own calendar (#5364 slice 3; core's doors in 3a and 3b): the definition as `Layout.to_json` gives it, the day the clock starts on,
 * and the answers core words (the preview line, the problems). The page counts and prints nothing itself. */
export interface CalendarPart {
  name: string;
  days: number;
  kind: "month" | "season" | "festival";
}
export interface CalendarDef {
  name: string;
  parts: CalendarPart[];
  leap: { every: number; name: string; after: string } | null;
  weekdays: string[];
  yearLabel: string;
  /** How the voice says the year label, when it is not read as written (optional). */
  yearSay?: string;
}
/** Day 1 as a year, the part it falls in (by name) and the day in it (null for a one-day festival), and its weekday's name (null with none). */
export interface CalendarDayOne {
  year: number;
  part: string;
  day: number | null;
  weekday: string | null;
}
export type CalendarKind = "days" | "harptos" | "custom";
export interface CalendarRead {
  kind: CalendarKind;
  def: CalendarDef | null;
  dayOne: CalendarDayOne | null;
  line: string | null;
  /** False: there is no game clock yet, so the setting cannot be saved ("Set the game clock first"). */
  hasClock: boolean;
}
export interface CalendarBody {
  kind: CalendarKind;
  def?: CalendarDef;
  dayOne?: CalendarDayOne;
}
/** Core's answer to a preview (3a): the Day 1 line, today's date in this calendar when there is a clock, and a note when there is no clock yet; or the problems. */
export type CalendarPreview = { line: string; today?: string | null; note?: string } | { problems: string[] };
/** What the save's first answer is (core #5375): queued (an answer to follow), refused with core's words (nothing queued), or no clock / busy. */
export type CalendarSaved = { answer: string } | { problems: string[] } | { error: "no_clock" | "busy"; words: string };
export interface CalendarAnswer {
  state: "waiting" | "working" | "done" | "failed";
  error: "" | "bad_calendar" | "no_clock" | "not_allowed" | "failed";
  /** Core's own words for a failure. */
  words: string;
  /** The wait in core's shape: its stage, how long, when it last moved, the server's clock and whether it has stalled. */
  waits?: { stage: "queued" | "saving" | "done" | "failed"; waitedSeconds: number; lastMovedAt: number | null; now: number; stalled: boolean } | null;
}

/** A campaign's shared and followed house rules, for the DM (#2783). Never a share code (they are read in Discord,
 * #2460) and never a rule's words: names, versions and counts. */
export interface RuleSharing {
  published: null | { name: string; shared: boolean; version: number; hasCode: boolean };
  following: { name: string; publisher: string; version: number; updating: boolean }[];
  /** The sets other campaigns share in the same server, to follow from a list. */
  here: { setId: string; name: string; publisher: string; version: number; rules: number }[];
  /** How many house rules of its own the campaign could share. */
  ruleCount: number;
  /** Whether the owner's plan lets the campaign share. */
  canShare: boolean;
}
/** A newer version of a set the campaign follows, waiting for the next session (#4845): core's own words, shown as given. */
export interface RuleUpdate {
  name: string;
  publisher: string;
  from: number;
  to: number;
  /** Core's count, such as "2 rules" or "3 rules and 1 relationship". */
  words: string;
  lines: string[];
  /** How many more change lines there are beyond `lines`. */
  more: number;
}

/** A pack from another table that a campaign follows, with a newer version waiting or already taken (#4872). */
export interface PackUpdateItem {
  setId: string;
  name: string;
  publisher: string;
  from: number;
  to: number;
  words: string;
  lines: string[];
  more: number;
}
export interface PackUpdates {
  waiting: PackUpdateItem[];
  taken: PackUpdateItem[];
}
/** One side of a decided pair of house rules (#3697): `set` is "" for the campaign's own rule, else the followed set's name. */
export interface RuleSide {
  set: string;
  number: number;
}
/** Which of two house rules that disagree wins, as the DM decided (core `GET .../rule-decisions`, #3777). `a` and `b` are in the
 * store's order; `winner` says which. No rule words and no names: the page has the words from its House rules read. */
export interface RuleDecision {
  a: RuleSide;
  b: RuleSide;
  winner: "a" | "b";
  decidedAt: number;
}
export type RuleSharingChoice =
  // "W:L": the campaign's own rule W wins over its own rule L; "A:B": forget the answer for that pair (#3697). Own rules only:
  // a pair that involves a followed set's rule is read-only here and changed in Discord.
  | { action: "decide_clash" | "clear_clash"; arg: string }
  | { action: "publish"; arg: string }
  | { action: "stop_sharing" | "unfollow" }
  | { action: "look_code" | "follow_code"; arg: string }
  | { action: "follow_here"; arg: string };
/** Where one sharing choice stands: the shared progress shape and Discord's own words (`note`). */
export interface RuleSharingAnswer {
  state: "running" | "stalled" | "done" | "failed";
  stage: "waiting" | "sharing" | "done" | "failed";
  action: RuleSharingChoice["action"];
  startedAt: number;
  updatedAt: number;
  serverNow: number;
  reason: string | null;
  error: string;
  note: string;
}

/** One change to the campaign's own house rules for the bot to make (#3775). `version` is the rule's version the page showed, so
 * a rule another DM changed meanwhile is refused instead of overwritten. */
export type HouseRuleChange =
  | { action: "add"; rule: string; instead: string }
  | { action: "edit"; number: number; version: number; rule: string; instead: string }
  | { action: "remove"; number: number; version: number };
/** What the bot says about a change: the rule's number and version as soon as it is saved, then which other rules it may clash
 * with (numbers, and a followed set's name; never words) and whether DMbot could not check. */
export interface HouseRuleChangeResult {
  number?: number;
  version?: number;
  clashes?: { other: number; set: string }[];
  unchecked?: boolean;
}
/** Where one house rule change stands: the shared progress shape, the plain error word, and the result. */
export interface HouseRuleChangeAnswer {
  state: "running" | "stalled" | "done" | "failed";
  stage: "waiting" | "saving_rule" | "checking_rule" | "done" | "failed";
  action: HouseRuleChange["action"];
  startedAt: number;
  updatedAt: number;
  serverNow: number;
  reason: string | null;
  error?: string;
  result: HouseRuleChangeResult;
}

/** What ⚙️ Manage DMbot holds for a campaign today. */
export interface CampaignSettings {
  visibility: "private" | "peek" | "open";
  level: "quiet" | "normal" | "chatty";
  /** How long transcripts are kept (30, 90 or 365 days), or null for ever. */
  keepDays: number | null;
  paused: boolean;
  /** The Shared story switch (#2985); missing from an API older than that. */
  storyMode?: "off" | "watch" | "guide";
  /** The campaign's invite link from dndbeyond.com, "" when none (#2985); a game master's own, as Discord's form shows it. */
  dndbeyondInvite?: string;
  /** Discord's "Main rules" ("2024" or "2014") and "If missing" (the other one, or "none"), for game masters (#2985). */
  mainRules?: "2024" | "2014";
  fallbackRules?: "2024" | "2014" | "none";
  /** "Share this campaign's story to improve DMbot" (#3741): on or off; missing from an API older than that. */
  shareImprove?: boolean;
  /** "Map checks" (#4687; core #4730): on or off, the private note when a distance said at the table is far off a map. Missing from an API older than that. */
  mapChecks?: boolean;
  /** "Ask me before adding" (#3879; core #3887): on, DMbot asks before it adds what an upload found; off (the default), it adds what it is sure of. Missing from an API older than that. */
  askBeforeAdding?: boolean;
  /** The campaign's chosen world (#5238; core #5231): its name, or `guessed` when DMbot only guessed it from the adventure and the DM has not
   * kept it yet; null when none is set. Shown only; missing from an older API. */
  world?: { id: string; name: string; guessed: boolean } | null;
  /** The worlds a game master may pick from, by key (#4292): names only, a game master's alone, never shown to anyone else. */
  worldChoices?: { key: string; label: string; description: string }[];
  /** "Rules cards" (#5155; core #5157): on or off, a short card on the DM screen when a spell, condition or creature is named. A game master's read only; missing from an API older than that. */
  rulesCards?: boolean;
  gameMasters: number;
}

/** A Discord server you manage. */
export interface Server {
  id: string;
  name: string;
  hasDmbot: boolean;
  /** DMbot joined through a plain invite link and nobody has said who added it. */
  canLink: boolean;
  installedByYou: boolean;
}

export interface Person {
  id: string;
  name: string;
}

/** A campaign hand-over waiting for an answer (#614, #437). It ends after 7 days. */
export interface Offer {
  id: string;
  campaignId: string;
  campaignName: string;
  serverName: string;
  /** Incoming: who offers it. Outgoing: who it's offered to. */
  personName: string;
  /** ISO date and time the offer ends if nobody answers. */
  expiresAt: string;
}

/** A hand-over closed because the Discord accounts on a DMbot account changed (#4467). It names
 * no person and no account, and stays listed for a week. */
export interface ClosedOffer {
  id: string;
  campaignName: string;
  serverName: string;
}

/** Free access (#771, #806): never says why someone has it. */
export interface Access {
  kind: "free" | "paid" | "none";
  /** ISO date free access ends, or missing when it doesn't. */
  endsOn?: string;
  /** Free access while a paid plan still works and is still charged. */
  stillPaying?: boolean;
  /** That plan's name, as the API words it. */
  paidPlan?: string;
  /** ISO date a cancelled paid plan under free access ends (then it is not "still paying"). */
  paidPlanEndsOn?: string;
  /** Free access with no hours or campaign limit at all (the API says so; it is not guessed). */
  unlimited?: boolean;
  /** Hours for free access that has a cap (a grant "like Guild"); missing when it has none. */
  hours?: { used: number; cap: number; renewsOn: string | null };
}

/** The narrated-recaps add-on, as the API says it (#1389, web/me.py `recapAudio`). */
export interface RecapAudio {
  /** Guild, Pro, or free access: it comes with the plan. */
  included: boolean;
  /** Bought as an add-on and still running. */
  addOn: boolean;
  /** ISO date the add-on runs to, when it is one. */
  endsOn?: string;
  /** Can be bought now: for sale, a paid plan that works, and not already had. */
  canBuy: boolean;
}

/** One server a person could take a handed-over campaign to (#2534; core #2532). */
export interface HandoverServer {
  id: string;
  name: string;
  /** Where the campaign runs now. */
  current: boolean;
  /** False: DMbot has to be added to it first. */
  botIn: boolean;
  /** Why the campaign can't move to this server: a code (none is sent today since #5291), never set on the server
   * it runs on now. Missing from an API older than #2550. */
  why?: string | null;
}

/** What opening a hand-over link shows (#2534). `ended` covers expired, taken back, used and unknown
 * alike, so the page can't tell anyone which. */
export type HandoverLook =
  | { status: "ended" }
  | {
      status: "open";
      campaign: { name: string };
      from: { name: string };
      server: { id: string; name: string };
      canAccept: boolean;
      why: null | "try_it" | "no_plan" | "no_slot" | "owner";
      servers: HandoverServer[];
      /** A plain sentence, safe to show, on why the move this person asked for last time did not happen; the
       * offer is open again. Only the person who accepted ever gets one. Missing from an API older than #2550. */
      moveFailed?: string | null;
    };

/** One Discord account on a DMbot account (#2534). `key` is an opaque handle for removing it, never the
 * Discord number; the page shows `name` only. */
export interface DiscordAccount {
  key: string;
  name: string;
  /** The one signed in right now. */
  current: boolean;
  /** False for the last one. */
  canRemove: boolean;
}

export interface Me {
  user: Person;
  /** Signed in by email with no servers remembered from a Discord sign-in (#5354): the pages say to sign in with Discord. */
  noServers?: boolean;
  plan: MyPlan | null;
  /** Missing from an API older than #804: the site can go live first. */
  access?: Access;
  campaigns: Campaign[];
  servers: Server[];
  /** The Discord accounts on this DMbot account (#2534). Missing from an API older than #2533. */
  discordAccounts?: DiscordAccount[];
  // The API also sends `installs` (servers this person added DMbot to); the servers list
  // already says "You added DMbot here", so the page doesn't use it (#497).
  /** A first payment failed and none has gone through since (#922): the page says to try again. */
  firstPaymentFailed?: boolean;
  /** Where DMbot may record you. Missing from an API older than #1151. */
  recording?: RecordingEntry[];
  /** The account number (the Discord ID in base 36) and the minutes DMbot has run for this
   * account, all time (#1231). Missing from an API older than that. */
  dmbotId?: string;
  experiencePoints?: number;
  /** A paid, active plan: a move code can be asked for. */
  canMove?: boolean;
  /** A paid plan that still works: the Support form is for this account (#1340). Missing from
   * an API older than that, which shows no form. */
  canSupport?: boolean;
  /** The narrated-recaps add-on (#1390). Missing from an API older than #1389. */
  recapAudio?: RecapAudio;
  /** Hand-overs offered to you, and the ones you offered (#614). */
  offers: { incoming: Offer[]; outgoing: Offer[]; closed?: ClosedOffer[] };
}

/** One of the person's own characters (#1164), read-only. Fields are missing when the sheet has
 * not been read yet (a link only) or does not hold them. */
export interface Character {
  serverName: string;
  campaign: string | null;
  name: string | null;
  classLine: string | null;
  level: number | null;
  maxHp: number | null;
  ac: number | null;
  /** The online sheet's link, if there is one. */
  sheetLink: string | null;
  typedIn: boolean;
  readAt: string | null;
}

/** A server where this person said yes to recording (#1151). `on` is false when their yes was
 * given under older wording: DMbot records nobody until they say yes again in Discord. */
/** How many lines of theirs DMbot holds in a server and in how many sessions, and their "Delete my transcripts" that
 * is still open (#2769; core web/my_lines.py). Counts only. */
export interface MyLines {
  lines: number;
  sessions: number;
  open: { id: string; state: "waiting" | "working" } | null;
}
/** Where such a deletion stands: the shared progress shape, plus what it removed once done. */
export interface MyLinesStatus extends JobProgress {
  lines: number | null;
  sessions: number | null;
}

export interface RecordingEntry {
  serverId: string;
  serverName: string;
  /** ISO date they said yes. */
  agreedOn: string;
  on: boolean;
}

/** What the API says after a ticket is kept (#1340): whether the team can reply by email, that is,
 * whether the account has an address. */
export interface SupportReceipt {
  reply: boolean;
}

/** One of the person's own questions to the team (#1373): when it was sent (Unix seconds), the
 * subject, and where it stands. Never the words, and never anyone else's. */
export interface SupportQuestion {
  at: number;
  subject: string;
  /** "escalated": a person on the team has it (the helper gave it up, or the person asked). */
  status: "new" | "answered" | "closed" | "escalated";
  /** Who wrote the latest answer, and its first line (#1432). Missing from an API older than
   * that; null before any answer. The person's own words never come back. */
  answeredBy?: "helper" | "team" | null;
  latest?: string | null;
}

/** The person's own questions, newest first, and whether the team can reply by email (the
 * account has an address), so "answered" can say where to look (#1373). */
export interface MySupport {
  tickets: SupportQuestion[];
  reply: boolean;
}

/** One part of a question's whole conversation (#2193): who wrote it, the words, and when (Unix
 * seconds). "you" is the person's own first message and emailed replies. */
export interface SupportMessage {
  who: "you" | "helper" | "team";
  text: string;
  at: number;
}

/** What the Support form sends (#1340). */
export interface SupportTicket {
  subject: string;
  message: string;
  turnstile: string;
}

/** Whose address an email goes to: `payment` is the email on the payment account, `signin` the one the
 * person signed in with, `none` no address at all (#2334, #2349). */
export type EmailSource = "payment" | "signin" | "none";

/** The address DMbot emails this person at (#2349). `pending` is a new address that has been sent a
 * confirmation link and has not been confirmed yet. */
export interface MyEmail {
  address: string | null;
  source: EmailSource;
  pending: string | null;
}

/** Which address a recap's email goes to, and whether the DM's own email choice is on. */
export interface RecapEmail {
  address: string | null;
  source: EmailSource;
  on: boolean;
}

/** One session recap the DM reviews (#1382, #1386). The words come from the API already clean of
 * the music and voice cues the bot's own tools use, so the page shows `text` as it is. */
export interface Recap {
  /** The id in the page's address: `<server>.<campaign>.<session>`. */
  ref: string;
  campaign: string | null;
  serverName?: string;
  /** Unix seconds the session started. */
  sessionAt: number;
  /** The session's number in its campaign, as the transcripts number it (#2418); missing from an
   * older API, null when it can't be found. */
  sessionNumber?: number | null;
  /** How long the session ran, in seconds; null while it is still listening or if unknown. */
  sessionSeconds?: number | null;
  gameDay: string | null;
  state: string;
  status: "draft" | "posting" | "posted" | "dropped";
  /** Still being made: nothing to read yet. */
  working: boolean;
  title: string;
  text: string;
  /** The text with its cues, which is what an edit sends back. */
  summary: string;
  housekeeping: string[];
  /** Names the recap kept that DMbot didn't know: the DM's copy only, never posted (#2027). */
  toConfirm?: string[];
  /** Held until the DM answers DMbot's questions about names (#2169, #2210). Missing from an API
   * older than that: then nothing is held. */
  waitingForNames?: boolean;
  /** How many of those questions are left. */
  namesToAnswer?: number;
  /** Where this recap's email goes, for the signed-in DM only and about themselves only (#2334, #2335).
   * Missing from an API older than that: then the page names no address. */
  recapEmail?: RecapEmail;
  /** Written, and waiting for the checks to be able to run (#2280, #2297). While `working` is also
   * true, the page says so in one steady line instead of "still writing". Missing from an older API. */
  waitingForCheck?: boolean;
  /** While the recap is going out or its audio is being made (#2419): when the work started on the
   * server (Unix seconds), the step it is on, and the server's own clock now, so the page's running
   * clock is right whatever the browser's clock says and resumes after a reload. Missing from an
   * API or bot that doesn't record them yet. */
  postingSince?: number | null;
  postingStep?: "check" | "post" | "audio" | null;
  /** The same wait in the shared shape (#3355): the stage (`posting_check`, `posting_post`, `posting_audio`), when it
   * began and last moved, `stalled` when it has not moved for too long, and, when a post was refused and the recap is
   * a draft again, `failed` with a reason code (`plan`, `no_table_chat`, `cannot_check_secrets`, `secret_name`,
   * `player_stopped`, `send_failed`, `post_failed`). Null when nothing is posting. Missing from an older API. */
  postingProgress?: JobProgress | null;
  serverNow?: number;
  /** The posted message's link in Discord, when the bot kept it. */
  postedUrl?: string | null;
  /** Notes from the checks about a recap that still had things they were unsure of: the DM's copy
   * only, never posted or in a shared link (#2280). Missing from an older API. */
  criticNotes?: string[];
  /** Unix seconds the recap first waited for its check, 0 when it isn't waiting, and the numbers of
   * the sentences nothing has read (#2280). The page for reading and approving such a draft needs
   * #2305 and is not built yet. */
  uncheckedSince?: number;
  uncheckedSentences?: number[];
  /** Once the recap has waited 3 days: its draft, a sentence at a time (the numbers above count
   * these), for the DM to read before anything is shared (#2297). Empty or missing before that. */
  uncheckedDraft?: string[];
  /** Whether the API takes "approve it as it is" for such a draft (#2305). Missing from an older API. */
  canApproveUnchecked?: boolean;
  /** A fingerprint of the words this view shows, sent back with "approve it as it is" so that only the
   * words the DM read are approved (#2305). Missing from an older API. */
  textHash?: string;
  /** While it is being made: how far along (#2564, #2608). Missing from an API older than that. */
  progress?: JobProgress;
  /** Start the recap over is possible now (#2608): not while it is written or sent. */
  canMakeAgain?: boolean;
  /** When the DM last started it over (Unix seconds, 0: never). */
  restartedAt?: number;
  /** A recap written by someone at the table (#2609): who, null for DMbot's own; when it was added
   * (Unix seconds, 0 for DMbot's own). */
  writtenBy?: string | null;
  uploadedAt?: number;
  /** Why it couldn't be made, if it couldn't. */
  error: string;
  canEdit: boolean;
  canPost: boolean;
  canTryAgain: boolean;
  triesLeft: number;
  canDrop: boolean;
  /** The narration and music (#1383, #1418). Missing from an API older than that. */
  audio?: RecapAudioState;
  /** When the session's transcript was deleted by "Keep transcripts for" (Unix seconds, as the
   * Transcripts page has it), else null; the recap stays (#2022). Missing from an older API. */
  transcriptsDeletedAt?: number | null;
  /** How many days the table keeps transcripts (30, 90 or 365), null for forever. */
  keepDays?: number | null;
  /** When a fixed spelling changed this recap's text (Unix seconds), else null (#2178). A posted
   * recap's Discord message keeps the old spelling. Missing from an older API. */
  respelledAt?: number | null;
  /** The scenes and who was in each, in the order of the text (#2577; DM's view only). Missing from an
   * older API, and then the page shows nothing. */
  beats?: RecapBeat[];
  /** The player characters the DM may pick from for a scene (names only, DM's view only; #2577). */
  characters?: string[];
  /** The words a cue may use (#2084). Missing from an API older than #2083. */
  cueWords?: CueWords;
  /** The DM's approval of the text before any audio (#2083). Missing from an older API. */
  approval?: RecapApproval;
  /** On a list row: a public link is on (#2118). Missing from an older API. */
  shared?: boolean;
  /** The public link, for the DM of a posted recap (#2118). `path` is `/r/<token>`; the page adds
   * its own address. Missing from an older API. */
  share?: RecapShare;
}

/** One scene of a recap and the player characters who were there (#2577). `n` is stable while the recap
 * isn't written again. The DM's word wins: DMbot never changes a list the DM has set. */
export interface RecapBeat {
  n: number;
  present: string[];
  /** The DM set this list on the page (#2684); making the recap again clears it. Missing from an older API. */
  saved?: boolean;
}

/** One past session as the recap maker lists it (`GET /me/campaigns/{ref}/past-sessions`, #2610). */
export interface PastSession {
  /** What "make it again" takes. */
  ref: string;
  sessionAt: number;
  sessionNumber: number | null;
  sessionSeconds: number | null;
  /** Lines are kept, so a recap can be written from them. */
  hasTranscript: boolean;
  /** A recap waits for the DM's answers about names. */
  held: boolean;
  recap: null | {
    state: string;
    status: "draft" | "posting" | "posted" | "dropped";
    working: boolean;
    approved: boolean;
    writtenBy: string | null;
    canMakeAgain: boolean;
  };
}
export interface PastSessions {
  sessions: PastSession[];
}
/** A session that has notes, as a row in the list (#3027). Game masters only; newest first. */
export interface SessionNotesItem {
  sessionAt: number;
  sessionNumber: number | null;
  beats: number;
  writtenAt: number;
}
/** One kept picture of a campaign (#3275): `code` is its address (`/pictures/<code>`), `cursor` the paging key. */
export interface PictureItem {
  code: string;
  cursor: string;
  at: number;
  sessionNumber: number | null;
  poster: string;
  description: string;
  previewUrl: string;
  permanent: boolean;
  isPublic: boolean;
  /** The viewer posted it, so the viewer may make it private or delete it. */
  mine: boolean;
  /** A picture DMbot read out of an uploaded document (#4761): only the campaign's DMs are ever sent it. Absent from an older API. */
  dmOnly?: boolean;
  /** The upload it came from, when the API says (#4761). */
  uploadLabel?: string;
}
/** The storage a game master can see: the campaign's total and its permanent part, in megabytes (#3275). */
export interface PictureUsage {
  usedMb: number;
  limitMb: number;
  permanentMb: number;
  permanentLimitMb: number;
}
export interface PictureList {
  pictures: PictureItem[];
  /** Older pictures remain after this page. */
  more: boolean;
  isDm: boolean;
  /** Only for a game master. */
  usage: PictureUsage | null;
  /** The sessions and the posters the two filters offer. */
  sessions: number[];
  posters: string[];
}
export interface PictureFilter {
  session?: number;
  poster?: string;
  q?: string;
  /** The `cursor` of the last picture already shown, for the next page. */
  before?: string;
}
export type PictureAction = "make-private" | "make-public" | "delete" | "permanent" | "not-permanent";
/** The route's answer to a picture action (#3292): "done" when it is finished, "waiting" when the bot still has it. */
export interface PictureActionResult {
  state: "done" | "waiting";
  note: string;
  /** Sent with `waiting` (#3355 route 6, core #5329): the action the page can follow with `pictureActionLook`. */
  id?: string | number;
}
/** One look at a waiting picture action (#3355): its stage and times in the shared wait's words; `note` is the refusal's own words. */
export interface PictureActionLook {
  id: string | number;
  action: string;
  state: "waiting" | "working" | "done" | "refused" | "failed";
  stage: string;
  note: string;
  startedAt: number;
  updatedAt: number;
  serverNow: number;
  stalled: boolean;
}

export interface SessionNotesList {
  sessions: SessionNotesItem[];
}
/** One numbered beat of a session's notes (#3027). `who` and `where` are empty when there are none. */
export interface SessionBeat {
  number: number;
  what: string;
  who: string[];
  where: string;
  kind: string;
}
export interface SessionNotes {
  sessionAt: number;
  sessionNumber: number | null;
  writtenAt: number;
  beats: SessionBeat[];
}
/** The after-session report (#2661; STORY_MEMORY 9a; shapes agreed on the issue). DM only: a player is
 * refused and nothing here is ever in the players' view. Only DMbot's own words and placeholders, never
 * a person's words or who said them. */
export interface ReportEvidence {
  /** A "source" holds a name (who told them), never words. */
  kind: "claim" | "line" | "clue" | "event" | "source";
  session: number;
  /** False: the words are gone; the page says "a line from session N, no longer available". */
  available: boolean;
  quote?: string;
}
export interface ReportStatement {
  text: string;
  /** Whose view it is: "The DM's view", "The party", or a character's name. */
  view: string;
  session?: number | null;
  evidence: ReportEvidence[];
}
export type ReportAction = "intended" | "fix" | "not_a_problem" | "remind";
export interface ReportAnswer {
  action: ReportAction | "fixed";
  at: number;
}
export interface ReportContradiction {
  id: string;
  reason: string;
  gameTimeKnown: boolean;
  first: ReportStatement;
  second: ReportStatement;
  answer: ReportAnswer | null;
  remindedFrom?: number | null;
}
export interface ReportDifference {
  id: string;
  reason: string;
  view: string;
  believes: string;
  truth: string;
  evidence: ReportEvidence[];
  answer: ReportAnswer | null;
  /** The connection "Fix the DM's view" opens in the Story Graph; null when there is none. */
  open: { a: string; b: string } | null;
  remindedFrom?: number | null;
  /** Set only for a lie (#3123); absent from an older API or any other item. */
  kind?: "lie";
  /** Who lied: a name, or null when they are gone or unknown. Only meaningful when `kind` is `lie`. */
  liar?: string | null;
}
export interface SessionReport {
  session: { at: number; number?: number | null };
  state: "none" | "making" | "ready" | "failed";
  /** A "make it again" on a session that already has a report that did not work (#2661): the report below
   * is the old one, still good. Missing when the last try worked or there was none. */
  lastRequest?: { state: "failed"; updatedAt: number } | null;
  /** While `making` or `failed`: the shared wait shape (counts and codes only). */
  progress?: JobProgress | null;
  counts: { contradictions: number; disguised: number; misunderstood: number; false: number; open: number; answered: number };
  /** Found but not sorted or graded (the call limit stopped the run): a count, never read as "nothing found". */
  notSorted?: number;
  /** A ready report the call limit cut short: the rest is checked after the next session. */
  leftForNextTime?: boolean;
  contradictions: ReportContradiction[];
  differences: { disguised: ReportDifference[]; misunderstood: ReportDifference[]; false: ReportDifference[] };
}
/** "Names fixed this session" (#2645; shapes agreed on the issue): what the name pass wrote into a session's
 * cleaned text, for the campaign's DM only. `forms[].heard` are transcript words: shown to that DM, never
 * logged, never on a public link or in a players' view. */
export interface NameFixForm {
  heard: string;
  times: number;
}
export interface NameFix {
  /** Its Undo's id (the pass's batch). */
  id: string;
  name: string;
  times: number;
  forms: NameFixForm[];
  undone: boolean;
}
export interface NamesFixed {
  fixed: NameFix[];
  /** Words the pass left as heard and asked the DM about: a count only. */
  unsure: number;
  /** New names it offered to the DM: a count only. */
  new: number;
}
/** Adding a recap someone wrote (`POST /me/campaigns/{ref}/recaps/upload`, #2609): `text` or `link`. */
export interface AddRecapInput {
  /** When the session began (Unix seconds). */
  session: number;
  writtenBy: string;
  text?: string;
  link?: string;
  title?: string;
  /** The DM said yes to replacing the recap the session has. */
  replace?: boolean;
  /** The DM said they may use it: asked once for a campaign. */
  rights?: boolean;
}

/** A recap's public link: on or off, and where it is. */
export interface RecapShare {
  on: boolean;
  path: string | null;
}
export type ShareAction = "on" | "off" | "new";

/** A shared recap as anyone with the link sees it: the table version only (#2118). */
export interface PublicRecap {
  title: string;
  text: string;
  /** Unix seconds; null for a recap the DM approved and shared without posting it (#2419). */
  postedAt: number | null;
  /** Only the kinds that exist; each is a full address that needs no sign-in. */
  audio: { voice?: string; music?: string };
  /** When it was played (Unix seconds), which session it was and how long it ran (#2418). Left out
   * by an older API. */
  sessionAt?: number | null;
  sessionNumber?: number | null;
  sessionSeconds?: number | null;
}

/** One place in a recap's text where a cue (《a mood》 or ((a pause or pace))) is wrong, as a
 * refused save says it (#2084, #2083). The API decides what is wrong; the page only shows it. */
export interface CueProblem {
  /** Which paragraph, counting from 1. */
  paragraph: number;
  /** A few words around the cue, so the DM can find it. */
  near: string;
  /** The cue as written. */
  cue: string;
  /** One of unknown, unclosed, mismatched, empty, no_words, inside_word today; any other word
   * gets a plain "this cue is wrong" line (#2083 may add kinds). */
  kind: string;
  /** The closest allowed word, or null when none is close. */
  suggest: string | null;
}

/** The words a cue may use, as the API checks them (#2084, #2083): the page shows these and
 * never keeps a list of its own. */
export interface CueWords {
  moods: string[];
  /** Other words that stand for a mood: `{ sad: "somber" }`. */
  synonyms: Record<string, string>;
  /** Pause and pace words. */
  pacing: string[];
}

/** What the DM approved a recap's text for (#2083, #2084). `approved` is true only while the text
 * is what was approved: an edit ends it. `choice` is empty until then. */
export type ApproveChoice = "voice" | "music" | "both" | "text";
export interface RecapApproval {
  approved: boolean;
  choice: ApproveChoice | "";
  /** Unix seconds, or null. */
  approvedAt: number | null;
  /** The recap is ready and not yet approved. */
  canApprove: boolean;
}

/** Reads the allowed cue words out of a recap as the API sends it. The field is `cueWords` or
 * `cue_words` (#2083 is not final), and a value of the wrong shape gives undefined, so the help
 * is simply not shown. */
export function readCueWords(body: unknown): CueWords | undefined {
  const w = (body as { cue_words?: unknown } | null)?.cue_words as
    Partial<CueWords> | undefined;
  if (!w || !Array.isArray(w.moods) || !Array.isArray(w.pacing))
    return undefined;
  const synonyms: Record<string, string> = {};
  for (const [from, to] of Object.entries(w.synonyms ?? {})) {
    if (typeof to === "string") synonyms[from] = to;
  }
  return {
    moods: w.moods.map(String),
    synonyms,
    pacing: w.pacing.map(String),
  };
}

/** A recap as the API sent it, with its cue words in the one spelling the page reads. */
export function recapFrom(body: unknown): Recap {
  const recap = body as Recap;
  const cueWords = readCueWords(body);
  return cueWords ? { ...recap, cueWords } : recap;
}

/** Reads the cue problems out of a refused save's or approval's body (`cue_problems`, as #2083's
 * code sends it); a body with none gives []. */
export function readCueProblems(body: unknown): CueProblem[] {
  const list = (body as { cue_problems?: unknown } | null)?.cue_problems;
  if (!Array.isArray(list)) return [];
  return list.flatMap((item): CueProblem[] => {
    const p = item as Partial<CueProblem> | null;
    if (!p || typeof p.paragraph !== "number" || typeof p.kind !== "string")
      return [];
    return [
      {
        paragraph: p.paragraph,
        near: String(p.near ?? ""),
        cue: String(p.cue ?? ""),
        kind: p.kind,
        suggest: typeof p.suggest === "string" ? p.suggest : null,
      },
    ];
  });
}

/** One campaign's recaps used this month, as `GET /me/recaps` says (`recapsThisMonth`, #1428,
 * #1444). `audio*` count the narrated ones. Missing from an API older than #1428. */
export interface RecapMonth {
  serverName?: string;
  campaign: string | null;
  used: number;
  allowed: number;
  audioUsed: number;
  audioAllowed: number;
}

/** Where a recap's audio has got to. `current`: made from the text as it is now. `error` is the
 * API's own plain sentence, shown as it is. */
export interface RecapAudioState {
  state: "off" | "queued" | "ready" | "failed";
  error: string;
  current: boolean;
  canAskAgain: boolean;
  /** The recap is already posted: a new narration is for this page, and the Discord message keeps
   * its old audio (#2183). Missing from an older API. */
  postedNote?: boolean;
  /** What the last making did (#2630): `new`, `voice` (only the changed paragraphs were spoken again,
   * the music kept), `all` (everything again; `why` says why) or `same`. Missing from an older API. */
  how?: RemakeHow | "";
  why?: RemakeWhy;
  /** While the audio is made: the shared progress shape (stage audio_voice / audio_music / audio_mix,
   * paragraphs spoken `done` of `total`). Missing from an older API, or when nothing is under way. */
  progress?: JobProgress | null;
}

/** What "Make the audio again" would do for this recap now (#2630; CloudDev's
 * `GET /me/recaps/{ref}/audio/remake`): only the voice, everything, nothing, or a first making. `why`
 * is a fixed code and says why everything is made again; `changed` of `total` paragraphs differ. */
export type RemakeHow = "voice" | "all" | "same" | "new";
export type RemakeWhy = "" | "paragraphs" | "moods" | "size" | "no_parts";
export interface RecapRemake {
  how: RemakeHow;
  why: RemakeWhy;
  changed: number;
  total: number;
}

/** The DM's three recap choices for a campaign (#1468), the same as the DM screen's 📜 Recaps panel.
 * `canAudio`: the narration switch may be offered (the campaign owner's plan has it, for every DM
 * of the campaign, owner or co-DM, #1470); `audioHow`: "part of your plan" or "an add-on". */
export interface RecapChoices {
  text: boolean;
  audio: boolean;
  email: boolean;
  canAudio: boolean;
  audioHow: string;
  /** Why the narration can't be made right now (#2419), for the greyed button: "plan" (not in the
   * plan), "allowance" (this month's are used up) or "not_set_up" (nothing here makes it); "" when
   * it can be made. Missing from an older API, which the page reads as "no reason known". */
  audioUnavailable?: AudioUnavailable | "";
}

// "unavailable" is what a co-DM is told instead of "plan" or "allowance" (they never learn the owner's plan).
export type AudioUnavailable = "plan" | "allowance" | "not_set_up" | "unavailable";

export type RecapChoice = "text" | "audio" | "email";

/** One name of the campaign, as the recap page lists it (#1451). `saidAs` is the DM's spelling
 * for the narrator, or null (the narrator says the name as written). Never a secret name. */
export interface CampaignName {
  id: string;
  text: string;
  kind: string;
  saidAs: string | null;
  /** The sessions that mention this name, as recap refs (`<server>.<campaign>.<session>`): lets the
   * recap page list the names found in its episode (#3675). Missing from an API that doesn't send
   * it: the page then offers no such list. */
  sessions?: string[];
}

/** A campaign with a saved transcript in one of the person's servers (#1501). `ref` is
 * `<server>.<campaign>`. */
export interface TranscriptCampaign {
  ref: string;
  name: string;
  serverName: string;
  sessions: number;
  /** How many days the campaign keeps transcripts (30, 90 or 365), null for until the game master
   * deletes them; missing from an older API (#1575). */
  keepDays?: number | null;
}

/** "Tell DMbot what to fix" (#2114; core #2113): the DM's note is queued, the bot sorts it into
 * points, and the page polls for them. Ids are only good for the request that made them. */
export interface FixPoint {
  id: string;
  text: string;
}
export interface FixPoints {
  corrections: FixPoint[];
  style: FixPoint[];
  /** Plain-words answers (story help, "DMbot can't do that"): shown as they are. */
  replies: string[];
}
/** One new name a recap asks the DM to check (#2113). `answering` while the bot is applying an
 * answer; `error` is the bot's word when the last answer failed. */
export interface NameCheck {
  id: string;
  name: string;
  /** What the recap says about it, in the story's words. */
  note: string;
  answering: boolean;
  error: string;
  /** Up to three longer names DMbot read from the quotes ("Harrow's keep"), for Change the words (#2593). */
  longerNames?: string[];
  /** Up to two short windows of the transcript around where the name was heard, for the DM only (#2403),
   * and how many more places there are. Missing from an API older than that. */
  places?: NamePlace[];
  morePlaces?: number;
  /** DMbot's short summary of the scene this name came up in (#3644). Missing when there is none, and from an older API. */
  scene?: string | null;
  /** The line the players are told about it, when a shared lore upload filled one (#3833). Missing when there is none, and from an older API. */
  playersText?: string | null;
  /** This waiting name is a list of names, so "These are separate names" applies (#3406). Missing from an API older than that. */
  isList?: boolean;
  /** Known groups the list may be: `members` already belong to the group, `others` do not (#3406). */
  groups?: NameGroupHint[];
  /** The one known name this waiting name sounds like, or null when there is none clear (#5215, core's `card_match`: confirmed, never secret
   * names only; `spelled` is true when someone spelled it out at the table). The card then asks "Sounds like X. The same, or new?". Missing from an older API. */
  soundsLike?: { id: string; name: string; spelled?: boolean } | null;
  /** DMbot's best guess at what this name is, a kind key, or null when it has none (#5218; core's `guess_kind` on every waiting name).
   * The kind menu starts on it when it is one of the list's kinds. Missing from an older API. */
  guess?: string | null;
  /** How the session-names reader found this name (#5144, core #5182): present only for a name it found; missing from an older API. */
  found?: NameFound;
  /** True when this name is also a rules word and the session used it like a name (#5220, core's `name_reader.rules_word` with a reader's
   * reason): the card adds a line above its question. Missing from an older API and for every other name. */
  rulesWord?: boolean;
}
/** What made a waiting name a name (#5144). `heard` is Discord's heard line as plain text; `line` is the one line that made it
 * a name, or null when none is kept or its speaker no longer agrees. */
export interface NameFound {
  how: "introduced" | "typed" | "addressed" | "place" | "spoken_of" | "scan" | "singled_out";
  times: number;
  typed: number;
  /** Every other spelling heard, in order (the card names three, then "and N more"; `heard` already says so). */
  also: string[];
  heard: string;
  /** DMbot's guess, a kind key, or null when it has none. */
  guess: string | null;
  line: { speaker: string; at: number; text: string } | null;
}
/** A group DMbot already knows that a list of names may be (#3406). */
export interface NameGroupHint {
  id: string;
  name: string;
  members: string[];
  others: string[];
}
/** The bot's word on the last answer to one name (#3406): its note in plain words, the batch to Undo, and the bot's
 * fixed refusal word when it failed. */
export interface NameAnswerResult {
  state: "waiting" | "working" | "done" | "failed";
  note: string;
  error: string | null;
  batch: number | null;
}
/** One window: lines the door only sends for speakers who agree to be recorded; a line whose words were
 * removed after "Stop recording me" is `{ removed: true }` with no speaker, time or words. */
export type NamePlaceLine = { removed: true } | { removed?: false; speaker: string; at: number; text: string };
/** Where an entry came from when no sentence is kept (#4557; core #5347): the DM's upload it was read from, the session a kept
 * story thread pointed at (with the lines still there from people who still agree; none means "That line was removed"), or
 * a name the DM typed. Read when the button is pressed, shown on the page only. */
export type NameOrigin =
  | { kind: "upload"; label: string; at: number }
  | { kind: "session"; session: number; at: number; lines: string[] }
  | { kind: "yours" };
export interface NamePlace {
  session: number;
  /** False when nothing of the window is left to show. */
  available: boolean;
  lines: NamePlaceLine[];
}
/** The Plot check of a recap (#2124; core #2122, #2123): PlotBot's questions, shown to the DM only. */
export type PlotAnswerKind = "fix" | "changed" | "fine" | "leave";
export interface PlotIssue {
  id: string;
  kind: string;
  level: "possible" | "probable" | "likely";
  /** The recap sentence's number, and its words. */
  sentence: number;
  sentenceText: string;
  reason: string;
  /** `session` is the earlier recap's title ("" when none). */
  source: { text: string; session: string };
  answer: { kind: PlotAnswerKind; note?: string } | null;
}
export interface PlotCheck {
  /** `unavailable`: the check can't run (switched off, or the bot didn't pick it up); it never holds Approve. */
  state: "checking" | "ready" | "unavailable";
  /** As of this read; the page also counts the questions it has seen answered. */
  approveBlocked: boolean;
  version: number;
  /** A fingerprint of the words that were checked. */
  textHash: string;
  issues: PlotIssue[];
  /** Earlier approved versions. `acceptedBy` is an account number: the page never shows it. */
  versions: { version: number; acceptedBy: string; acceptedAt: number }[];
}
/** A change PlotBot suggests keeping; nothing is saved unless the DM presses Save. */
export interface PlotProposal {
  id: string;
  kind: string;
  label: string;
  /** Plain words for why a Save failed (state `failed`). */
  error?: string;
  /** `saving`: Save was pressed and the bot is making the change. */
  state: "open" | "saving" | "saved" | "declined" | "failed";
}
/** One message of the DM's talk with PlotBot about one question (#2123). A DM message is `waiting` or
 * `working` until the bot has answered it, and `failed` with a short code when it could not. */
export interface PlotMessage {
  id: string;
  role: "dm" | "bot";
  text: string;
  state: "waiting" | "working" | "done" | "failed";
  error: string;
  proposals: PlotProposal[];
  at: number;
}

/** One name to check, opened on its own page (#3604): everything the Discord card shows, without a press, and DMbot's
 * top answers. `scene` (#3596) and `answers` (#3602) are missing from an API older than their doors. */
export interface ClarifyName {
  id: string;
  name: string;
  /** What the recap says about it, in the story's words. */
  note: string;
  /** A short who, where and what from the story; null when DMbot has none yet. */
  scene?: string | null;
  places: NamePlace[];
  morePlaces: number;
  /** DMbot's top answers, best first, with the Discord labels ("a.k.a. Ilse", "new NPC"). Each is a ready answer. */
  answers?: { label: string; answer: NameCheckAnswer }[];
  /** The kinds a new entry can be made as. */
  kinds: { key: string; label: string }[];
  answering: boolean;
}

export interface NameCheckList {
  names: NameCheck[];
  /** The known names an answer can say a name is the same as. */
  known: { id: string; name: string; kind: string }[];
  /** The kinds a name can be said to be. */
  kinds: { key: string; label: string }[];
}
export type NameCheckAnswer =
  | { action: "confirm"; kind: string }
  | { action: "same"; known: string }
  | { action: "respell"; text: string }
  | { action: "not_a_name" }
  | { action: "explain"; text: string }
  // The DM widens or corrects the name itself (#2593; core #2570). `heard` is how it was written down.
  | { action: "change_words"; words: string; heard?: string }
  // Splitting and grouping a list of names (#3406). `group` is the group's entry id; `batch` is the answer's batch.
  | { action: "split" }
  | { action: "join_group"; group: string }
  | { action: "make_group"; name: string }
  | { action: "undo"; batch: number };
export interface VoiceResult {
  state: FixState;
  /** Only when `done`: what was heard. */
  text?: string;
  /** Only when `failed`: "bad_clip", "too_long", "no_words", "transcribe_failed" or "no_consent". */
  error?: string;
  /** The bot's progress while it works on the words (#3355): the wait panel shows it. Missing from an older API. */
  progress?: JobProgress | null;
}
export type FixState = "waiting" | "working" | "done" | "failed";
export interface FixResult {
  state: FixState;
  /** Only when `done`. */
  points?: FixPoints;
  /** Only when `failed`: "sort_failed", "not_allowed" or "too_soon". */
  error?: string;
  /** The bot's progress while it sorts the note (#3355): the wait panel shows it. Missing from an older API. */
  progress?: JobProgress | null;
}
export interface Rewritten {
  recap: Recap;
  triesLeft: number;
  needsApproval: boolean;
}

/** Importing older sessions (#2107; core #2105). The files travel as text; nothing a speaker said
 * comes back, only names and counts. */
export interface ImportFileIn {
  name: string;
  text: string;
}
/** A member who said no to being recorded (#3306), whichever way they said it: the uploader learns only that they said no.
 * Their lines can never be ticked in; the page shows them greyed out. */
export type ImportBlocked = "said_no";
/** The consent wording an uploader confirms for the people they tick (#3306): the current version and the Discord
 * request's own text, one sentence or bullet to a line. The page shows it as it is and sends the version back. */
export interface ImportConsent {
  version: number;
  text: string;
  /** The words beside the tick, with `{name}` where the person's name goes. Sent once the uploader's own words are
   * live (#3305); an older answer has none and the page uses its own tick words. */
  tick?: string;
}
export interface ImportSuggestion {
  userId: string;
  name: string;
  /** Why this person: "remembered" from an earlier import, or the "display_name" matched. */
  why: string;
}
export interface ImportSpeaker {
  /** Exactly as written in the file. */
  label: string;
  lines: number;
  suggested: ImportSuggestion | null;
  /** A speaker without Discord that the campaign already has under this name (#3305 PR 1: `speaker`); null or missing
   * otherwise. The id is a negative number as text and means nothing to the page. */
  speaker?: { id: string; name: string } | null;
  /** Set when the member suggested for this name said no to being recorded (#3305 PR 1); they can't be ticked in. */
  blocked?: ImportBlocked | null;
}
export interface ImportPreviewFile {
  name: string;
  format: string | null;
  /** Why the file or doc can't be used, or null when it can. One of the codes the import API
   * returns: from the reader (`unreadable`, `unknown_format`, `no_speaker_names`), from the file
   * (`not_txt`, `too_big`, `empty`, `too_many_lines`, `too_many_speakers`) or from a Google Doc
   * link (`not_a_google_doc`, `repeated_link`, `doc_not_shared`, `doc_too_big`, `doc_unreachable`).
   * Each has plain words in `importPage.fileError`; test/import-error-codes.test.ts keeps the three
   * lists (core, this comment and those words) in step. */
  error: string | null;
  suggestedDate: string | null;
  lineCount: number;
  /** Lines of talk that is not the game (Craig's placeholders). */
  leftOut: number;
  speakers: ImportSpeaker[];
}
/** Why a recap can't be written for this campaign (#2229); absent when it can, or when the API
 * could not tell. `off` is a switch for the whole server, which the DM can't change. */
export type RecapsWhy = "off" | "campaign_off" | "plan";
export interface ImportPreview {
  files: ImportPreviewFile[];
  estimate: { sessions: number; fastCalls: number };
  /** Whether the bot would write a recap for this campaign; missing from an API older than #2227,
   * which the page reads as "no" so it never offers a tick the bot would refuse. */
  recapsPossible?: boolean;
  recapsWhy?: RecapsWhy;
}
export interface ImportMember {
  userId: string;
  name: string;
  /** Their Discord username when the bot has seen them (#4225): shown after the name when it differs. */
  username?: string | null;
  /** The DM has played with them before, in any campaign or server (#4226): listed first and marked. */
  before?: boolean;
  /** Whether they are recorded now: lines of a member who has not agreed are dropped. Missing when
   * only a suggestion has named them: Check says what is dropped. */
  agreed?: boolean;
  /** Set when they said no to being recorded (#3306); such a member can't be ticked in. */
  blocked?: ImportBlocked | null;
}
export interface ImportDropped {
  not_matched: number;
  not_agreed: number;
  bot: number;
  left_out: number;
}
export interface ImportCheckFile {
  name: string;
  error: string | null;
  leftOut: number;
  speakers: { label: string; kept: number; dropped: ImportDropped; confirmed?: boolean }[];
}
export interface ImportCheck {
  files: ImportCheckFile[];
  estimate: { sessions: number; fastCalls: number };
}
/** The mapping is `{ label: userId | "drop" }`; `order` starts at 1. */
/** What the API reads for one name (#3305 PR 1): a member's id as text (as before), `"drop"`, or an object. */
export type ImportChoiceOnWire =
  | string
  | { member: string }
  | { confirmed: boolean; member?: string }
  | { leave_out: true };
/** The page's choices as the API reads them. The page keeps its own simple shape (`label -> id | "drop" | "new"` and
 * the ticked labels); the objects are made here, the one place that knows the wire. A speaker without Discord that was
 * not ticked is sent as `{confirmed: false}`, which the API refuses (`not_ticked`) whatever the page did. */
export function wireMapping(mapping: Record<string, string>, confirmed: readonly string[] = []): Record<string, ImportChoiceOnWire> {
  const out: Record<string, ImportChoiceOnWire> = {};
  for (const [label, to] of Object.entries(mapping)) {
    const ticked = confirmed.includes(label);
    if (to === "new") out[label] = { confirmed: ticked };
    else if (ticked) out[label] = { confirmed: true, member: to };
    else out[label] = to;
  }
  return out;
}
export interface ImportPlan {
  /** `label -> userId | "drop" | "new"`: `"new"` is a speaker without Discord, kept by name (#3306). */
  mapping: Record<string, string>;
  /** The labels the uploader ticked ("I confirm … agreed to this"), sent with the wording's `consentVersion` (#3306). */
  confirmed?: string[];
  consentVersion?: number;
  /** `writeRecap` is sent only as `true`, and only for a session the DM ticked (#2221); the API
   * counts nothing else. */
  sessions: { file: string; date: string; order: number; writeRecap?: true }[];
}
export type ImportState = "waiting" | "working" | "done" | "failed";
/** How far a job has got, the same shape wherever a job is shown (#2564; CloudDev). Times are Unix seconds on
 * the server's clock; `stalled` is the server's word, worked out per stage; only counts and codes. */
/** What the Say it box hears while the bot turns a clip into letters (#3828): each look says `waiting` or `working` with the
 * shared progress, and `cancelled()` lets the page stop waiting ("Type it instead"). */
export interface VoiceWatch {
  onLook?: (look: { state: "waiting" | "working"; progress: JobProgress | null }) => void;
  cancelled?: () => boolean;
}

export interface JobProgress {
  stage: string;
  done?: number | null;
  total?: number | null;
  /** What done and total count: a code (`sessions`, `parts` or `lines`). */
  unit?: string | null;
  /** Running counts of what has been handled so far, by code: `words`, `calls`, `checks`, `names` (#3534). Counts only. */
  counts?: Record<string, number> | null;
  startedAt?: number | null;
  /** The last time it moved forward (not a heartbeat). Only grows. */
  updatedAt?: number | null;
  serverNow?: number | null;
  state: "running" | "stalled" | "failed" | "done";
  reason?: string | null;
}
/** What a DM gives for Upload lore (#3022): words (typed, or read from a text file in the browser) or a link, never
 * both. `choice` is how the lore is known: `world` general knowledge, `spoilers`, or `smart` (DMbot guesses). `speaker` is
 * a character's id ("whose backstory"), or "" for none. `rights` is the right-to-use box. */
export interface LoreInput {
  source: "paste" | "file" | "link";
  text?: string;
  link?: string;
  choice: "world" | "spoilers" | "smart";
  speaker: string;
  rights: boolean;
}
/** The lore PDF a DM sent from the website (#4762; core web/lore_pdf.py): numbers and words only, never the file's words. `ref`
 * names this file to the yes (so a replaced file is never read on the old yes); `pages`, `pictures` and `estimateUsd` come once
 * DMbot has counted it (nothing is sent to an AI before the yes); `estimateUsd` is dollars. `none` when nothing is waiting. */
export interface LorePdf {
  state: "none" | "staged" | "estimating" | "estimated" | "reading" | "done" | "failed";
  ref?: string;
  sizeBytes?: number;
  pages?: number | null;
  pictures?: number | null;
  estimateUsd?: number | null;
  /** The cost in Discord's own sentence, in AI credits ("About 3 AI credits for the lore and its 5 pictures."), from core so the two cannot drift. Null until counted. */
  estimateWords?: string | null;
}
/** What a DM says to read the counted PDF: the file's `ref`, how it is known, whose it is and the right-to-use box. */
export interface LorePdfGo {
  ref: string;
  choice: "world" | "spoilers" | "smart";
  speaker: string;
  rights: boolean;
}
/** Where an upload stands: stages and counts only, never the words (#3022). Times are the server's seconds. */
export interface LoreUpload {
  id: string;
  /** The names the document found that are still waiting for the DM's OK, by kind: counts only (#3218). */
  waiting?: Record<string, number>;
  state: "waiting" | "working" | "done" | "failed";
  stage: string;
  error: string;
  source: "paste" | "file" | "link" | "pdf";
  choice: "world" | "spoilers" | "smart";
  namesFound: number;
  linksFound: number;
  /** Names past one document's limit that DMbot left out, a count only (#5072); missing from an older API. */
  namesCut?: number;
  done: number;
  total: number;
  createdAt: number;
  updatedAt: number;
  serverNow: number;
  /** The same wait in the shared shape (#3534): its own stage codes, a count with its unit, and the server's word on stalled. */
  progress?: JobProgress | null;
}
/** One file of the campaign's Shared story adventure (#3694 slice A; core #5300): counts, times and the file's name only, never its text. */
export interface AdventureDocument {
  id: string;
  name: string;
  characters: number;
  /** True when the text is gone (a restored campaign): the file must be given again. */
  restored: boolean;
  addedAt: number;
  /** Discord-style cost sentence for reading this file, or null for a file with no text or one already read (#3694 slice E). */
  estimate?: string | null;
  read: null | { status: "reading" | "done" | "stopped"; nextChunk: number; totalChunks: number; stopReason: string; skippedParts: number; updatedAt: number };
  found: { chapters: number; places: number; people: number; links: number };
}
export interface AdventureList {
  mode: string;
  documents: AdventureDocument[];
  documentsMax: number;
  charactersMax: number;
  charactersHeld: number;
}
/** One thing read from the adventure (slice B; core #5305): the book's own words, for the campaign's DMs only. `name` of a link is "From → To". */
export interface AdventureItem {
  kind: "chapter" | "place" | "person" | "link";
  name: string;
  summary: string;
  quote: string;
}
/** Where a file's removal stands (#3694 slice C; core #5307): the bot does it; `error` is `not_yours` or `failed` on a failure, and a file already gone counts as done. */
export interface AdventureRemoval {
  id: string;
  state: "waiting" | "working" | "done" | "failed";
  error: string;
  updatedAt: number;
}
/** Where giving a file stands (#3694 slice D; core #5309): the bot reads the staged file and keeps its text. Counts, times and the file's name only. */
export interface AdventureGive {
  state: "waiting" | "working" | "done" | "failed";
  stage: "waiting" | "reading" | "saving" | "done" | "failed";
  error: string;
  name: string;
  sizeBytes: number;
  characters: number;
  chunks: number;
  createdAt: number;
  updatedAt: number;
  serverNow: number;
}
/** Where starting a read stands (#3694 slice E; core #5315). `done` means the read started: from then its progress is the file's `read` in the list. */
export interface AdventureReadStart {
  state: "waiting" | "working" | "done" | "failed";
  error: string;
  documentId: string;
  createdAt: number;
  updatedAt: number;
  serverNow: number;
}
/** Where the table is in the adventure, from Discord's 🧭 Guide me (#3694 slice F; core #5317): `text` is Discord's own message, the book's own words, for the DM's page only; `chapters` fills the "I'm in another chapter" picker. */
export interface AdventureGuideAnswer {
  text: string;
  /** True when the DM named the chapter, false when it is DMbot's guess. */
  picked: boolean;
  chapter: { id: string; name: string } | null;
  chapters: { id: string; name: string }[];
}
export interface AdventureGuide {
  state: "waiting" | "working" | "done" | "failed";
  error: string;
  job: "read" | "pick" | "clear";
  documentId: string;
  answer: AdventureGuideAnswer | null;
  createdAt: number;
  updatedAt: number;
  serverNow: number;
}
/** Matching the adventure's names to the names DMbot remembers (#3694 slice G1; core #5318): the DM says which are the same, DMbot never guesses. */
export interface AdventureMatchPair {
  planId: string;
  planName: string;
  planKind: string;
  entityId: string;
  entityName: string;
}
/** One entry of the adventure a name can be linked to (slice G2; core #5328): `chapter` is "" when it is in none. */
export interface AdventureOption {
  planId: string;
  name: string;
  kind: string;
  chapter: string;
}
export type AdventureMatchPick = [bookId: string, tableId: string, answer: "same" | "not_same"];
export interface AdventureMatch {
  state: "waiting" | "working" | "done" | "failed";
  error: string;
  job: "suggest" | "decide" | "undo" | "options" | "pick" | "unpick";
  canUndo: boolean;
  /** `suggest`: the pairs; `decide`: how many were written and why the job stopped (a code, "" if it did not) and at which pick; `undo`: how many were taken back and a note (`too_late`, `changed_since` or ""). */
  answer: { pairs?: AdventureMatchPair[]; written?: number; refusal?: string; at?: number | null; undone?: number; note?: string; entity?: { id: string; name: string }; linked?: AdventureOption[]; options?: AdventureOption[]; total?: number; offset?: number; pageSize?: number } | null;
  createdAt: number;
  updatedAt: number;
  serverNow: number;
}
export interface AdventureRead {
  total: number;
  offset: number;
  items: AdventureItem[];
}
/** The calls of the Shared story adventure on the website (#3694, behind ADVENTURE_LIVE), kept apart from `AccountApi` so that their names cost the
 * first download nothing (`api-adventure.ts`, loaded on demand). Everything is for the campaign's DMs only: 404 for anyone else or while off. */
export interface AdventureApi {
  /** The files and how far each read is (slice A; core #5300). */
  adventure(campaignRef: string): Promise<AdventureList>;
  /** What was read from the adventure, fifty at a time (slice B). The book's own words: show them on the DM's page only. */
  adventureRead(campaignRef: string, offset: number): Promise<AdventureRead>;
  /** Give a file (slice D): the file itself is the body, its name goes in the address. 202 with the give to poll with `adventureGiving`. Refusals: `bad-file`, `not-on`, `too-many-masters` (the 20-file limit), `slow-down` (busy), `too-soon`, `uploads-off`, `not-found`. */
  adventureGive(campaignRef: string, file: Blob, name: string): Promise<{ give: string }>;
  adventureGiving(campaignRef: string, give: string): Promise<AdventureGive>;
  /** Read a file now (slice E): the DM's yes after the cost is shown. 202 with the start to poll; refusals `not-readable`, `slow-down` (busy), `too-soon`, `not-found`. */
  adventureStartRead(campaignRef: string, document: string): Promise<{ read: string }>;
  adventureStarting(campaignRef: string, read: string): Promise<AdventureReadStart>;
  /** Guide me (slice F): `read` asks where the table is, `pick` says which chapter it is in, `clear` goes back to DMbot's guess. Queued for the bot; poll with `adventureGuiding`. Refusals: `not-on` (not on Guide me), `slow-down` (busy), `too-soon`, `not-found`. */
  adventureGuide(campaignRef: string, document: string, job: "read" | "pick" | "clear", chapter?: string): Promise<{ guide: string }>;
  adventureGuiding(campaignRef: string, guide: string): Promise<AdventureGuide>;
  /** Match names (slice G1): `suggest` lists the pairs, `decide` writes the DM's answers (1 to 10), `undo` takes back a decide (its job id as `source`). Queued for the bot; poll with `adventureMatching`. Refusals: `not-on`, `slow-down` (busy), `too-soon`, `not-found`. */
  adventureMatch(campaignRef: string, body: { job: "suggest" } | { job: "decide"; picks: AdventureMatchPick[] } | { job: "undo"; source: string } | { job: "options"; entity: string; skip: number } | { job: "pick" | "unpick"; entity: string; plan: string }): Promise<{ match: string }>;
  adventureMatching(campaignRef: string, match: string): Promise<AdventureMatch>;
  /** Remove a file (slice C): queued for the bot, answered at once with the removal to poll with `adventureRemoval`. */
  adventureRemove(campaignRef: string, document: string): Promise<{ removal: string }>;
  adventureRemoval(campaignRef: string, removal: string): Promise<AdventureRemoval>;
}
/** One thing DMbot read from the DM's words about two names (#5293; core #5298): `sentence` is plain text built from its fields,
 * the same words as Discord, never the AI's own sentence. */
export interface ConnectionSaidProposal {
  number: number;
  first: string;
  second: string;
  kind: string;
  words: string;
  secret: boolean;
  sentence: string;
}
/** A read, a use or an undo of the DM's words, in the shared progress shape (`stage` waiting, reading, fixing, done or failed,
 * `reason` a code on a failure) plus what the job is (`job`) and, once a read is ready, what it found. */
export interface ConnectionSaidRead extends JobProgress {
  job: "read" | "use" | "undo";
  proposals?: ConnectionSaidProposal[];
  whoKnows?: "everyone" | "dm" | "some";
  characters?: { id: string; name: string }[];
  leftOut?: string[];
  /** The connection being corrected is replaced by Use this. */
  replacing?: boolean | Record<string, unknown> | null;
  canUndo?: boolean;
  undoError?: string | null;
  /** After an undo: true when part of it had changed since and was left. */
  partly?: boolean;
}
/** What the DM chose on a read: which proposals (their numbers), who knows (`keep` only for a correction of a hidden connection),
 * and the characters when it is `some` (only from those the read named). */
export interface ConnectionSaidUse {
  picks: number[];
  who: "everyone" | "dm" | "some" | "keep";
  characters: string[];
}
/** The small counts read of a running lore upload (#3534 part 3; core #5286): stage and counts only, never a word. */
export interface WaitCountsLore {
  kind: "lore";
  state: LoreUpload["state"];
  stage: string;
  done: number;
  total: number;
  wordsDone: number;
  callsMade: number;
  namesFound: number;
  linksFound: number;
  createdAt: number;
  updatedAt: number;
  serverNow: number;
}
/** The same for a running import: one entry for each of its sessions, in the order they were imported. */
export interface WaitCountsImport {
  kind: "import";
  serverNow: number;
  sessions: { file: string; state: string; scanFinished: boolean | null; stepDone: number; stepTotal: number; wordsDone: number; callsMade: number; startedAt: number; updatedAt: number }[];
}
/** What DMbot added by itself after a lore upload or an import, for the notice on the page (#3879; core #3887): counts and the
 * upload's label only, never a name. `none` when nothing was added by itself (the setting was on, or the read is old). */
export interface UploadNotice {
  state: "applying" | "done" | "none";
  /** While applying: the shared progress shape ("Adding what DMbot found: 40 of 110"). */
  progress?: JobProgress | null;
  label: string;
  counts: { names: number; byKind: Record<string, number>; connections: number;
    /** Hidden things a 🌍 Common knowledge read made known to everyone (#4589); absent from an older API. */
    revealed?: number;
  };
  /** The hidden things the upload made known to everyone (#4661; core #4746): at most 10 plain lines, and how many more. Absent from an older API. */
  revealedLines?: string[];
  revealedMore?: number;
  /** Until when Undo works (Unix seconds); null when it no longer does or never did. */
  undoUntil: number | null;
  /** What an Undo took back, once pressed. */
  undone: { took: number; of?: number } | null;
  /** The questions left for the DM from this upload. */
  questionsLeft: number;
  serverNow: number;
}
/** What one Undo this upload did (#3879): how many changes it took back, and of how many it had when the API says (core's answer
 * has the first only: the notice keeps no count of its changes). */
export interface UploadUndo {
  took: number;
  of?: number;
}
/** One "Does {older} still have it?" question (#4122; core web/hand_over.py): a one-of-a-kind item that two holders now have. `olderTie`
 * and `newerTie` name the question in an answer. Names are the DM's own words; DM only. */
export interface HandOverQuestion {
  item: string;
  itemName: string;
  older: string;
  olderName: string;
  newer: string;
  newerName: string;
  predicate: "owns" | "carries";
  olderTie: string;
  newerTie: string;
  madeAt: number;
}
/** What an answer to it was: the bot's own words for how it ended come as the error, and `undoable` is the id of the answer to
 * quote to take a "no" back. */
export interface HandOverAnswered {
  answerId: string;
  undoable: boolean;
}
/** One lineage or class question waiting for the DM (#3946; core web/trait_offers.py): what the lore said about a character the
 * campaign already has. `quote` and `upload` are the DM's own lore: DM only. */
export interface TraitOffer {
  /** The character's entry id, and who they are. */
  entity: string;
  who: string;
  /** "species" is the lineage; "class" adds to their classes; "language" adds a language they speak (#4271). */
  kind: "species" | "class" | "language";
  name: string;
  /** The trait's key, with `entity` and `kind` it names the question. */
  key: string;
  known: boolean;
  edition: string | null;
  /** The lineage DMbot has now (null for none), and the classes it has. */
  current: string | null;
  classes: string[];
  upload: string;
  quote: string;
}
/** One 🤫 Known or secret? answer's words, as the API gives them (#4598): the button, what it does, and what the page says after. */
export interface SecretAnswerWords {
  label: string;
  says: string;
  done: string;
}
/** One 🤫 question as the page draws it (#4598; core web/secret_questions.py): the words come from the API, the same as Discord's card.
 * `source` and an empty `says` or `done` are left out by the card. DM only. */
export interface SecretQuestion {
  id: string;
  kind: "narrow" | "replace" | "reveal";
  heading: string;
  source: string;
  keep: SecretAnswerWords;
  make: SecretAnswerWords;
}
/** The bot's answer to "Add all" or its Undo (#3222): counts and progress only, never a name. */
export interface ConfirmAnswer {
  /** The server's states (all_names.read_action): waiting and working are still going; done and failed are not. */
  state: "waiting" | "working" | "done" | "failed";
  stage: string;
  error?: string;
  /** What an "Add all" press did, counts only: {place: 5, npc: 7}; empty otherwise (#3207). */
  counts?: Record<string, number>;
  progress?: { done: number; total: number; at: number; createdAt: number; now: number };
  /** True when this answer can be taken back with Undo. */
  undo?: boolean;
}
/** One request about a campaign's house-rules file (#2985): stage and counts only, never the link or a rule. */
export interface HouseFileRequest {
  id: string;
  action: "link" | "unlink" | "check" | "upload";
  state: "waiting" | "working" | "done" | "failed";
  stage: string;
  error: string;
  toAdd: number;
  toChange: number;
  toRemove: number;
  rulesRead: number;
  createdAt: number;
  updatedAt: number;
}
/** Whether a house-rules file is connected, the site it is on (never the address) and a request's progress. */
export interface HouseFileState {
  linked: boolean;
  site: string;
  request: HouseFileRequest | null;
  serverNow: number;
}
export interface HouseFileInput {
  action: HouseFileRequest["action"];
  link?: string;
  text?: string;
}
/** The recap must-haves (#3329; docs/RECAP_STANDARD.md): what every recap of the campaign covers when the session had it.
 * `group` is one of the five headings for DMbot's own lines and "" for a line the DM added; `defaults` is true while the
 * campaign has no list of its own. Game masters only (the API leaves it out for anyone else). */
export interface RecapMusts {
  lines: { id: string; text: string; group: string }[];
  defaults: boolean;
}
/** The campaign's recap style (#2985): ids are the stores' own, to remove by. */
export interface RecapStyle {
  /** Missing from an API older than #3328. */
  musts?: RecapMusts;
  examples: { id: string; text: string }[];
  notes: { id: string; text: string }[];
  /** True when the campaign has no examples of its own, so DMbot's own are used. */
  defaults: boolean;
}
export interface RecapStyleChange {
  action: "add_example" | "remove_example" | "use_defaults" | "add_note" | "remove_note" | "save_musts" | "musts_defaults";
}
export interface RecapStyleAction {
  state: "waiting" | "working" | "done" | "failed";
  error: string;
  action: RecapStyleChange["action"];
  createdAt: number;
  updatedAt: number;
  serverNow: number;
}
export interface ImportStarted {
  importId: string;
  sessions: { file: string; state: ImportState; writeRecap?: boolean }[];
  estimate: { sessions: number; fastCalls: number };
  /** Asked again at the moment of starting, since the setting can change after Preview. */
  recapsPossible?: boolean;
  recapsWhy?: RecapsWhy;
}
/** Where one imported session has got to (#2230); an older API sends none and the page falls back
 * to the plain `state`. */
export type ImportStage =
  | "cleaning"
  | "checking_names"
  | "finding_names"
  | "waiting_for_names"
  | "starting_recap"
  | "writing_recap"
  | "recap_ready"
  | "recap_failed"
  | "recap_not_written"
  | "done"
  | "failed";
/** The clock offer on an imported session (#3199): where it ended in game time, and what came of the DM's answer. */
export interface ImportClock {
  state: "offered" | "set" | "dismissed" | "moved_on" | "split" | "expired";
  label: string;
}

export interface ImportProgress {
  /** The whole import's progress (#2564); missing from an API older than that. */
  import?: JobProgress;
  /** The names the import found that still wait for the DM's OK, by kind: counts only, empty for a player (#5276; core #5277). Missing from an older API. */
  waiting?: Record<string, number>;
  sessions: {
    file: string;
    date: string;
    state: ImportState;
    reason: string | null;
    stage?: ImportStage;
    /** This session's own progress in the shared job shape (#2564), nested because the session's `state`
     * above keeps its old words. Missing from an API older than that. */
    progress?: JobProgress;
    /** The clock offer for this session once it has ended (#3199); null or missing when there is none. */
    clock?: ImportClock | null;
    /** This session's own recap (its address is `/account/recaps/<recap>`), sent for the stages that
     * have a recap or a held one; null otherwise, missing from an API older than #2240. */
    recap?: string | null;
    /** The name questions its recap waits on. */
    namesToAnswer?: number;
    /** True when the name check for this session was given up. */
    namesUnchecked?: boolean;
    /** How many new names this session's name scan left out past its limit (#5072): a count, never a name. */
    namesCut?: number;
    /** The read of this session's connections (#3307), in the shared shape: stage `reading_connections` (piece n of m),
     * `waiting_for_limit` (carries on by itself) or `connections_read`. Null until it starts; missing from an older API. */
    story?: JobProgress | null;
    /** The name reader's stage for this session (#5127, the web half of #5091): `reading_names` (part n of m), `names_read` or
     * `names_stopped`. Null when the reader is off; missing from an older API. */
    names?: JobProgress | null;
    /** How many stretches of this session could not be read for names (0 when none; #5127). */
    namesUnread?: number;
  }[];
}

/** A speaker without Discord that a campaign kept when older sessions were imported (#3305): `id` is a negative number as
 * text and means nothing to the page; `lines` is how many lines they have in this campaign. Game masters only. */
export interface CampaignSpeaker {
  id: string;
  name: string;
  lines: number;
  /** True for a server member the uploader ticked in (#3337); missing or false for a speaker without Discord. */
  member?: boolean;
}
/** Where the removal of one speaker's lines stands (#3305 PR 2): the shared progress shape (stage `removing`), and once it is
 * done how many lines and sessions it touched. Counts only. */
export type SpeakerRemoval = JobProgress & { speaker?: string; lines?: number | null; sessions?: number | null };
/** One saved session of a campaign (#1501); times are Unix seconds, `endedAt` null when it was
 * still running or stopped early. */
export interface TranscriptSessionItem {
  number: number;
  startedAt: number;
  endedAt: number | null;
  lines: number;
  /** When its transcript was deleted (Unix seconds), else null; missing from an older API (#1548). */
  transcriptsDeletedAt?: number | null;
}

/** Where a session's script stands (#3899): `none` offers the button, `exists` says it was already made, `running` is the wait. */
export interface ScriptOffer {
  state: "none" | "exists" | "running";
  /** The same cost line Discord's "Make a script of this session?" gives; null when there is none to give. */
  cost: string | null;
  /** False when it cannot be made now (a plan without it, or scripts off), with the reason in `why`. */
  allowed: boolean;
  why: "plan" | "off" | null;
  progress?: JobProgress | null;
}

export type TranscriptVersion = "cleaned" | "heard";

/** One session to read: the file's header lines (`notes`) and its transcript, one string per line,
 * both made by the bot's own export, with the file's name for the download. */
export interface TranscriptView {
  number: number;
  version: TranscriptVersion;
  fileName: string;
  notes: string[];
  lines: string[];
  /** The offset to ask for the next page of lines (#1512), or null on the last (or missing from an
   * older API: there is no more). */
  next?: number | null;
  /** Set when this session's transcript was deleted: no lines, nothing to save (#1548). */
  transcriptsDeletedAt?: number | null;
  /** Where each "[… of off-topic chat skipped]" line is in THIS page's `lines`, and which stretch it stands
   * for (#2568; core #2567). Only the cleaned reading has them; no words are in them. */
  skips?: TranscriptSkip[];
  /** Lines kept, left out, and put back by a DM and still in force (cleaned reading). */
  filter?: { kept: number; leftOut: number; putBack: number };
  /** Who is reading, for a line fix (#2858; core #2882): a DM, or the player whose lines these are. */
  viewer?: { id: string; isDm: boolean };
  /** The lines this viewer may fix, by their index in THIS page's `lines`, with the speaker and start to name them to
   * the API (#2858). Only the cleaned reading has them. */
  fixable?: FixableLine[];
}

/** A line the viewer may fix: its index in the page's lines, and the speaker and start that name it (#2858). */
export interface FixableLine {
  line: number;
  speaker: string;
  startedMs: number;
}

/** A line fix's answer: a suggestion to the DM, or a change made at once (#2858). */
export type FixMode = "suggest" | "rewrite";

/** A line fix as the bot reports it (#2858): the shared progress shape, plus what was done. */
export interface FixAnswer extends JobProgress {
  mode: FixMode;
  /** "sent" for a suggestion to the DM, "changed" for a rewrite; null while it is still going. */
  result: "sent" | "changed" | null;
  /** True when a rewrite can be undone from the fix notes in Discord. */
  undo: boolean;
  /** Why it failed, as the words key it (`line_changed`, `secret`, …); null otherwise. */
  reason?: string | null;
}

/** One stretch of off-topic chat left out of the cleaned transcript. `line` is its marker's index in the
 * page's `lines`; `speaker`, `fromMs` and `toMs` name the stretch to the API (never a Discord id). */
export interface TranscriptSkip {
  line: number;
  speaker: number;
  fromMs: number;
  toMs: number;
  seconds: number;
  lines: number;
  /** True when a DM put it back. */
  putBack: boolean;
}

/** One line of a left-out stretch, as heard (rendered as text only). */
export interface StretchLine {
  when: string;
  who: string;
  text: string;
}

/** A campaign with house rules or a followed set in one of the person's servers (#1521). `ref` is
 * `<server>.<campaign>`. */
export interface HouseRuleCampaign {
  ref: string;
  name: string;
  serverName: string;
  rules: number;
  sets: number;
}

/** One of the campaign's own house rules, with its own number. `supersedes`: the book rule it
 * replaces; `fromSet`: the set it was merged in from, cited as the bot cites it. */
export interface HouseRuleItem {
  number: number;
  rule: string;
  supersedes: string | null;
  fromSet: string | null;
  /** How many times the rule was changed, sent back with an edit or a removal so a rule another DM changed is refused (#3775). */
  version?: number;
}

/** A house-rules set the campaign follows: its rules, cited as "<set> house rules, v4". */
export interface HouseRuleSet {
  name: string;
  version: number;
  cite: string;
  rules: { number: number; rule: string; supersedes: string | null }[];
}

export interface HouseRules {
  name: string;
  /** What the Download button saves the file as. */
  fileName: string;
  /** The campaign's own rules, newest number first (the order of the bot's list). */
  rules: HouseRuleItem[];
  sets: HouseRuleSet[];
}

/** A house-rules set or homebrew pack a campaign publishes (#2460). `hasCode`: a share code is on
 * (the code itself is read in Discord, never here). */
export interface SharedRuleSet {
  kind: "house-rules" | "homebrew";
  name: string;
  version: number;
  shared: boolean;
  hasCode: boolean;
}

/** A set or pack a campaign uses from another table. `updating` is false for one that stopped being
 * shared: its last version stays, marked "no longer updated". */
export interface FollowedRuleSet {
  kind: "house-rules" | "homebrew";
  name: string;
  publisher: string;
  version: number;
  updating: boolean;
}

/** One campaign you run that shares or uses rules. `ref` is `<server>.<campaign>`. */
export interface SharedRulesCampaign {
  ref: string;
  name: string;
  serverName: string;
  publishes: SharedRuleSet[];
  follows: FollowedRuleSet[];
}

/** One session on the Story timeline (#2462): its number, when it started and ended (Unix seconds),
 * its recap if one is approved (a player sees posted ones only; `ref` is its page, for a game master
 * only) and the names shown to the players at the table that session. */
export interface TimelineSession {
  number: number;
  startedAt: number;
  endedAt: number | null;
  recap: { title: string; posted: boolean; ref: string | null } | null;
  revealed: string[];
}

export interface Timeline {
  ref: string;
  name: string;
  /** Oldest first. */
  sessions: TimelineSession[];
}

/** A campaign with homebrew in one of the person's servers (#1525).
 * `ref` is `<server>.<campaign>`. */
export interface HomebrewCampaign {
  ref: string;
  name: string;
  serverName: string;
  entries: number;
  /** How many homebrew packs the campaign follows; missing from an older API (#1586). */
  packs?: number;
}

/** One homebrew entry. */
export interface HomebrewEntry {
  kind: string;
  name: string;
  summary: string | null;
  text: string;
  /** From a rulebook the game master shared, as the Discord players' card tags it (#1579);
   * missing from an older API, which shows no tag. */
  fromBook?: boolean;
  /** A 2014 book while the campaign plays a newer ruleset: tagged [Legacy 2014]. */
  legacy?: boolean;
  /** False when the game master turned it off (#1629): kept in the list, marked (off). Missing
   * from an older API, which means on. */
  enabled?: boolean;
  /** Where it came from, in the bot's words: "from dndbeyond.com", "credited to dndbeyond.com" or
   * "by Sam" (#1653). Null for the DM's own entries; never who added it. Missing from an older API. */
  source?: string | null;
}

/** A homebrew pack the campaign follows, with its entries. */
export interface HomebrewPack {
  name: string;
  version: number;
  entries: HomebrewEntry[];
}

export interface HomebrewPage {
  name: string;
  /** The packs the campaign follows; missing from an older API (#1586). */
  packs?: HomebrewPack[];
  /** What the Download button saves the file as. */
  fileName: string;
  /** Each kind's entries by name, kinds in no fixed order (the page orders them). */
  entries: HomebrewEntry[];
}

/** The three audio files, as short-lived addresses to play. */
export type RecapAudioLinks = Partial<
  Record<"voice" | "music" | "mix", string>
>;

export type RecapAction = "post" | "again" | "drop";

/** Who knows a name or a connection, for the DM's full view (#3167; core #3166). Five plain states. */
export type KnowWord = "secret" | "hidden_from_the_players" | "known_to_an_npc" | "partly_revealed" | "known_to_the_party" | "left_the_party";

/** One name on the Story Graph (#2324). `secret` is sent to the campaign's DMs only. */
export interface WebNode {
  id: string;
  name: string;
  /** Who knows it, in the DM's full view only (#3167). With it, the old secret and not-revealed words give way. */
  knowWord?: KnowWord;
  /** Who knows it in one line, worded by core (🌍 ✅ 👥 👤 🤫, a leaver with why), in the DM's full view only (#4778). */
  knowLine?: string;
  /** The kind's key ("npc", "place", ...). */
  kind: string;
  secret?: boolean;
  /** False: the story hasn't revealed it to the players yet (#2405). Only in a view that shows
   * unrevealed things: a DM's full view, or a player's peek. */
  revealed?: boolean;
  /** True when this name has an NPC page (#2887; core #2893). Absent from an older API. */
  page?: boolean;
  /** How an item changed hands (#4122; core graph_view): "Claude sold it to Belleros · Belleros has it now", in the API's words, only
   * from connections this viewer knows and only when one has ended. Absent otherwise. */
  history?: string;
  /** The quests this name is joined to directly, the most-connected first, even a quest outside the steps drawn
   * (#2992). Only for a DM in Full View: nobody else is told of a quest or a tie to one. */
  quests?: { id: string; name: string; links: number }[];
  /** A player character's icon (#3621, #3622): the picture to draw in its circle. `null` or missing: draw 👤. `hidden`: no
   * picture at all. Only on player character names, from an API that has the icons. */
  icon?: { kind: "discord" | "dndbeyond" | "picture" | "hidden"; url: string | null } | null;
  /** What was chosen for it; "default" is the usual order (the Discord picture, else the dndbeyond.com one, else 👤). */
  iconChoice?: IconChoice;
  /** True for the DM and for the player who plays this character: only then are the Icon buttons offered. */
  canSetIcon?: boolean;
  /** Which pictures exist to pick, sent only with `canSetIcon`. */
  iconHas?: { discord: boolean; dndbeyond: boolean; pictures?: boolean };
  /** True only on a person the story never named, in the DM's Full View (#3732; core #3733). `name` is then the label
   * ("unnamed - Ken's sister"), built from the anchor's current name. */
  unnamed?: boolean;
  /** Who they are in the story's words ("sister"). */
  unnamedWhat?: string;
  /** The name they hang from ("Ken"), or null when it isn't a name. */
  unnamedAnchor?: string | null;
}
/** `custom` is a picture the campaign keeps (#3622, core #5280), sent with its numeric `picture` id. */
export type IconChoice = "default" | "discord" | "dndbeyond" | "custom" | "hidden";

/** The Story Graph's clean-up (#3740; core `web/graph_cleanup.py`, GET `.../web/cleanup`, PR #3764): the characters and groups no
 * chain of connections links to a player character or the party, largest group first. Waiting, ended and secret connections
 * join a chain, rejected ones and `led_to` do not. DM and game masters only (anyone else gets "not found"). */
export interface CleanupEntry {
  id: string;
  /** For a person the story never named, already labelled by core ("unnamed - Ken's sister") from the anchor's present name. */
  name: string;
  kind: string;
  /** True: DMbot found it and the DM has not kept it yet. */
  waiting: boolean;
  unnamed?: boolean;
  /** Who they are in the story's words ("sister"), and the name they hang from; both only on a person never named. */
  unnamedWhat?: string | null;
  unnamedAnchor?: string | null;
  /** DMbot's short summary of the scene it came up in (#3596). Missing when none is kept: the page then offers "Where was it said?". */
  scene?: string;
}
/** One group of entries linked only to each other (an entry with no link is a group of one), with the connections inside it,
 * worded as the map words them (`WebEdge`). */
export interface CleanupGroup {
  entries: CleanupEntry[];
  links: WebEdge[];
}
/** The 15-minute check of the DM's fixes (#3741): counts only, and only when the campaign shares its story to improve DMbot.
 * Not sent by the door yet (core's #3741 PR); missing means "show nothing". */
export interface CleanupReview {
  /** "stopped": the last check gave up after three tries (#3789). */
  state: "off" | "idle" | "waiting" | "running" | "done" | "stopped";
  /** While `waiting`: whole minutes until DMbot looks, and how many fixes it will look at. */
  minutesLeft?: number;
  fixes?: number;
  /** When `done`: how many of the DM's connections DMbot should have caught. */
  missed?: number;
}
export interface CleanupView {
  groups: CleanupGroup[];
  /** Every isolated entry; `groups` holds at most 300 of them, so `truncated` says the list is cut. */
  total: number;
  truncated: boolean;
  /** True when the campaign has no player character yet (nothing is isolated then). Not sent by the door yet; missing means "unknown". */
  noPlayerCharacter?: boolean;
  review?: CleanupReview;
}

/** How sure the party is of a connection it only suspects (#2405, docs/STORY_MEMORY.md). */
export interface WebBelief {
  /** Under 1 for a theory. */
  confidence: number;
  /** Plain words for what it is, such as "Party theory" or "Accusation". */
  status: string;
  /** Full view only: the party believes this and the truth holds it false. */
  contradicted?: boolean;
}

/** One connection between two names, for the edge panel. `direction` says who does it to whom, from
 * the edge's `a` and `b`: "a-b" (a does it to b), "b-a", or "both". */
/** What sort of connection it is, worked out from its relationship type (core #2942). */
export type WebLinkKind = "family" | "ally" | "group" | "work" | "other";

/** Where a connection came from (#2946, API #3540). The API cuts it for a player: a session number or unknown, never a label. */
export type WebLinkSource = { type: "session"; n: number } | { type: "upload"; label: string; line?: number } | { type: "dm" } | { type: "unknown" };
/** A road's condition as the bot keeps it (#4451): its value, the DM's words for "other", the session it began, and the value before. */
export interface RoadCondition {
  value: "open" | "hard" | "closed" | "gone" | "other";
  words: string;
  since: number | null;
  before: { value: "open" | "hard" | "closed" | "gone" | "other"; words: string } | null;
  /** DMbot read this, for the DM's view: "Condition is right" keeps it (#4451). */
  read?: boolean;
  /** The DM has shown it to the players (a connection, #4451). */
  shown?: boolean;
}
export interface WebLink {
  id: string;
  /** A road (#4451): the DM may set its condition. Absent for anything else. */
  road?: boolean;
  condition?: RoadCondition;
  words: string;
  /** A route (#4392): the DM may set its length. Absent for any other connection. */
  route?: boolean;
  /** The route's stated length (#4392): DMbot's read (`read` true, DM only) or the DM's own words. */
  length?: RouteLength;
  /** When the table learned a visit, in the campaign's calendar words: "learned on Day 5" (#5393). Absent when not known. Shown as given. */
  learned?: string;
  /** The DM's own view only (#5418, the web half of #5417): on the visit the players see as last known, a newer visit kept from them, in core's words: "Kept from the players: last known in Bryn Shander (Day 12)". Absent for anyone else. Shown as given. */
  keptNewer?: string;
  /** A kept visit the DM may change the time of (#5408, DM's own view only): whether the table's learned time is known (so "When it came up" is offered)
   * and the words of "A different summer" / "A different moon" when its time sits in a season or a moon, else "". */
  when?: VisitWhenOffer;
  /** The table's own words as said, without the curly quotes `words` shows them in (#3574): only for a connection with no kind
   * of its own. The edit form starts from these. Missing for every other connection and from an older API. */
  rawWords?: string;
  secret: boolean;
  /** Who knows the connection, in the DM's full view only (#3167). */
  knowWord?: KnowWord;
  knowLine?: string;
  /** Who may know a held connection, for the DM's full view (#2935 D4, #3214): only the DM, some characters, or
   * everyone at the table. Absent from an older API. */
  who?: "dm" | "some" | "all" | "common";
  /** The characters that know it, when `who` is "some". */
  /** The characters that know it, when `who` is "some". `guess` is DMbot's guess of an NPC who knows it (#3940): the DM's
   * view only, never a player's. */
  knownBy?: { id: string; name: string; guess?: "sure" | "likely"; status?: "party" | "left" | "npc" }[];
  direction: "a-b" | "b-a" | "both";
  /** How a two-way connection reads with both names ("are rivals", "are friends or allies"), sent only when `direction` is
   * "both" (#4154, core #4166); the page writes "A ↔ B · <pairWords>". Absent from an older API. */
  pairWords?: string;
  /** The kind of connection, for the map's colours and filters (#2942). Absent from an older API. */
  kind?: WebLinkKind;
  /** How it reads from the second name when that differs ("has as a member"); null or missing
   * when it reads the same either way or has no fixed reading back (#2666). */
  back?: string | null;
  /** The words after the far name when the connection reads into the middle name and the name goes in the middle of
   * the line (#3363): "Aldmoor is where Tavin was last seen" is `back` "is where" and `backAfter` "was last seen".
   * Empty or missing for every other connection, and from an API that does not send it yet. */
  backAfter?: string | null;
  /** Where it came from (#2946). Missing from an older API: the page then shows nothing. */
  source?: WebLinkSource;
  /** The words of the lore or session this connection was read from, for a DM only (#3606, #3607). Missing when none is
   * recorded, and from an older API. */
  quote?: string | null;
  /** DMbot's reason for a connection it inferred from the lore, for the DM only (#3928); never a quote beside it. */
  inferred?: string | null;
  /** DMbot's check of a pronoun, in plain words, for a DM only (#2859). */
  check?: string;
  /** False: not revealed to the players yet (#2405). */
  revealed?: boolean;
  /** A theory the party holds rather than a fact (#2405). */
  belief?: WebBelief;
  /** The DM pinned it as 100% truth (#2448, API #2447). Sent to a DM in the full view only; the page
   * also drops it for anyone else. */
  pinned?: boolean;
  /** DMbot assumed this place's parent from where the story was (#4304, core #4173 slice 3). Sent to a DM in the full
   * view only, for a line the DM has not said is right; the page also drops it for anyone else. */
  assumed?: boolean;
}

/** The line between two names: the most relevant connection's words, "(+more)" for the others. */
export interface WebEdge {
  a: string;
  b: string;
  label: string;
  more: number;
  links: WebLink[];
}

/** The web around one name, within some number of hops (#2324, API #2323). */
export interface WebGraph {
  /** The name in the middle (the API's pick when the page asked for none). */
  center: string;
  nodes: WebNode[];
  edges: WebEdge[];
  /** The API stopped at its cap of names. */
  truncated: boolean;
  /** The largest number of hops that is useful for this campaign. */
  maxHops: number;
  /** Only the campaign's DMs can change anything. */
  canEdit: boolean;
  /** Who may see the DM screen's things in this campaign (#2405): "private" is the DM only. */
  visibility?: "private" | "peek" | "open";
  /** A player may turn peeking on (the visibility allows it). */
  canPeek?: boolean;
  /** Which web this is. */
  view?: WebView;
  /** The web as one character knows it (#2999): whose it is. Null or left out for the DM's own web. */
  seeAs?: { viewer: string; name: string } | null;
  /** How many unnamed people still wait to be kept (#3732): only in the DM's Full View, left out otherwise. */
  waitingUnnamed?: number;
}

/** One group of linked names, as the overview lists it (#2632): the name to put in the middle to see it. */
export interface WebGroup {
  center: string;
  centerName: string;
  size: number;
  /** The centre name has a page. */
  page?: boolean;
}

/** Every name the person may see, with the ones that have no connection yet and the groups of linked
 * names (#2632). The graph alone draws one centre's web, so a young campaign looked almost empty. */
export interface WebOverview {
  counts: {
    names: number;
    /** Connections the person may see (a DM's include the secret ones). */
    connections: number;
    connectedNames: number;
    notConnected: number;
  };
  /** The names with no connection yet, by kind then name. A list, not drawn. */
  tray: WebNode[];
  /** Groups of two or more linked names, the largest first. */
  groups: WebGroup[];
  /** The API stopped at its cap of names. */
  truncated: boolean;
  canEdit: boolean;
  view?: WebView;
}

export interface WebQuery {
  /** null: the API picks the most connected name. */
  center: string | null;
  hops: number;
  /** "players": exactly what a player sees. "full": everything, for a DM or a player who peeks.
   * Left out, the API picks for the person (#2405). */
  view?: WebView;
  /** A character's id, or "party": read the web as that one knows it (#2999). Left out for the DM's own web. */
  seeAs?: string;
}

/** A name a DM may look at the web as (#2999): a player character or an NPC. */
export interface WebViewer {
  id: string;
  name: string;
  kind: "pc" | "npc";
  /** Where the name sits in the list, which the API orders (#4887): the party, then those who left, then the rest. */
  group: "party" | "left" | "other";
  /** Why a name is shown, such as "Retired" for one who left (#4887); left out when there is nothing to say. */
  note?: string;
}
export interface WebViewers {
  viewers: WebViewer[];
  /** Every name that matches, so the page can say when it shows only some. */
  total: number;
}

/** Which web the page asks for (#2405). */
export type WebView = "players" | "full";

/** A picked name's summary (#3243): `needsPeek` holds the text back from a player until they ask for it. */
/** One trait of a character (#3925): a lineage ("species") or a class; `known` is false for a word the rules do not have. */
export interface NodeTrait {
  kind: "species" | "class";
  name: string;
  known: boolean;
  edition: "2014" | "2024" | "";
}
export interface NodeSummary {
  text: string;
  /** How many neighbours the caps left out (the text says "and N more"); 0 while the spoiler gate holds the text (#3236). */
  more?: number;
  needsPeek: boolean;
  version: "dm" | "players";
}

/** A name or a connection the DM shows the players (#2405). */
export type WebRevealTarget = { kind: "name" | "link"; id: string };

/** A route's length as the page shows it: DMbot's read (`read`, DM only) or the DM's words. */
export interface RouteLength {
  words: string;
  read?: boolean;
}
/** A mark of the day, as core words it ("the 10th day of summer"), one for each cycle at most (#5420). */
export interface ClockMark {
  cycle: "season" | "moon";
  words: string;
}

/** What 📅 Change when offers on one kept visit (#5408). */
export interface VisitWhenOffer {
  learned: boolean;
  different: string;
}
/** The DM's choice for a visit's time (#5408): a day in their own words ("Day 12", or a date), as it came up, not known, or a different summer or moon. */
export type VisitWhenChange = { id: string } & ({ choice: "day"; day: string } | { choice: "learned" | "unknown" | "apart" });
export type RouteLengthChange = { action: "set"; on: "connection" | "place"; id: string; words: string } | { action: "keep"; on: "connection" | "place"; id: string } | { action: "undo"; batch: number };
/** One change to the connections between names (DM only). */
export type WebLinkChange =
  | { action: "add"; a: string; b: string; words: string; secret: boolean }
  | { action: "words"; id: string; words: string }
  | { action: "secret"; id: string; secret: boolean }
  | { action: "pin"; id: string; pinned: boolean }
  // ✅ That's right on a place's assumed parent (#4304): clears the mark, one change for the page's Undo.
  | { action: "right"; id: string }
  // Which way a connection reads (#4154, core #4166), relative to the edge's own two names. Turning one round writes it anew, so its id
  // changes: take the link from the answer's edge. Both ways, or back to one way, keeps the id.
  | { action: "direction"; id: string; direction: "a-b" | "b-a" | "both" }
  // A "knows (…)" connection's feeling, one of the nine words (#3606, #3607): sent as a feeling, never as the catch-all words.
  | { action: "feeling"; id: string; feeling: string }
  // How the two people of a `knows` connection know each other (#3882, core #3889): "met", "aware" or "" (not said).
  | { action: "knows-how"; id: string; how: "met" | "aware" | "" }
  // "everyone" is the table's answer; the read side calls the same answer "all" (WebLink.who). The bot's door takes
  // these names with #3202, so this change is not sent while WHO_KNOWS_LIVE is off.
  // "common" is 🌍 Common knowledge (#4559): no characters, and the bot shows the names to the players first.
  // `shown` is every character the picker's list showed while it was open (at most 50, the most recent): the bot never
  // removes or confirms a guess the page did not show (#4968 ruling, core #4976). Omitted when the list showed nobody.
  | { action: "who"; id: string; who: "dm" | "some" | "everyone" | "common"; characters?: string[]; shown?: string[] }
  | { action: "remove"; id: string; confirm: true }
  // Takes back an earlier edit by its `batch` (core #4156); `id` is any link of the pair, the route's path wants one.
  | { action: "undo"; id: string; batch: number };

/** One of DMbot's guesses about a place's land, climate or ruler, for the DM to check (#4285). */
export interface WorldPlaceNote {
  id: string;
  entityId: string;
  name: string;
  layer: "terrain" | "climate" | "control" | "culture" | "population";
  /** A named culture's name, for a culture row (#4412); absent or null otherwise. */
  culture?: string | null;
  value: string;
  /** The table's own words, when the value is "other" (the same as Discord's card). */
  words: string;
  /** "partly" for a land, "dry" or "wet" for a climate, or how a group holds the place (rules, claims, occupies, protects). */
  how: string | null;
  rulerId: string | null;
  ruler: string | null;
  /** "lore" or "session"; `fromSession` is when that session was, in seconds, or null. */
  from: string;
  fromSession: number | null;
  /** The map this line was read from, its title and that map's latest read as a change number (#4698; core 0679): null when the line
   * did not come from a map or its read can no longer be taken back; absent from an API older than that. */
  mapId?: string | null;
  mapTitle?: string | null;
  layersBatch?: string | null;
}
/** One of DMbot's guesses of a language a character speaks. */
export interface WorldLanguageNote {
  id: string;
  entityId: string;
  name: string;
  language: string;
  from: string;
  fromSession: number | null;
}
/** A road whose length DMbot read that a kept map disagrees with (#4677): for the DM to keep, with no "Not right" (the length or
 * the map may be the one that is off). `name` and `note` are the API's words. `id` is the keep id as the door sends it, `road:<32 hex>`. */
export interface WorldRoadNote {
  id: string;
  name: string;
  note: string;
  fromSession: number | null;
}
/** A guess of how a people feels toward another (#4932, #4959): its keep id is `bias:<32 hex>`, the same as its id. */
export interface WorldFeelingNote {
  id: string;
  entityId: string;
  name: string;
  target: string;
  step: "Hostile" | "Unfriendly" | "Wary" | "Friendly" | "Devoted";
}
/** The card a "Look up a rule" box shows (#5156; core #5160): `parts` in Discord's markdown, one page each; `close` names
 * the close matches for "none". Errors: not-found, bad-text, too-soon. */
export interface RuleCard {
  kind: "card" | "homebrew" | "none" | "dm_only";
  parts: string[];
  close: string[];
}
/** One heads-up from this session (#3695): where the story may clash with itself (a line now and one earlier), what it is about, and
 * the choice the DM has. Only the DM sees these; the door answers anyone else with not-allowed. */
export interface ContinuityHit {
  id: string;
  kind: string;
  level: string;
  name: string;
  now: { subject: string; relationship: string; object: string; details: string };
  earlier: { subject: string; relationship: string; object: string; details: string } | null;
  /** The words the story used earlier, for a clash (DMbot's own sentence); null when there are none. */
  earlierWords?: string | null;
  /** What was said at the table, in the card's words (for example "Kesh carries Heartseeker (in the cellar)"); plain text. Absent or empty: the page builds it from `now`. */
  nowWords?: string | null;
  ended: "dead" | "destroyed" | null;
  earlierSession: number | null;
  quote: string | null;
  pinned: boolean;
  learner: string | null;
  listed: string[] | null;
  choice: "story_changed" | "they_learned_it" | "still_here" | "alive_after_all";
}
export interface ContinuityHits {
  total: number;
  hits: ContinuityHit[];
}
export interface WorldNotes {
  places: WorldPlaceNote[];
  languages: WorldLanguageNote[];
  /** The Roads group (#4784, behind ROADS_LIVE); an empty list when there is none, absent from an older API. */
  roads?: WorldRoadNote[];
  /** The Feelings group (#4932): missing from an API older than core's door, then the group shows nothing. */
  feelings?: WorldFeelingNote[];
}
/** A character's stretch in the party (#4778 a2): `from` and `to` are unix seconds (`to` null while open); `ended` is why it ended
 * ("left", "retired", "died", "away") and `session` the session it began at, each null when unknown. */
export interface PartyRecordSpan {
  from: number;
  to: number | null;
  ended: string | null;
  session: number | null;
}
export interface PartyRecordCharacter {
  id: string;
  name: string;
  inParty: boolean;
  spans: PartyRecordSpan[];
}
/** A member who is behind the rest of the party on one entry (#4793): `count` is how many things they are missing. */
export interface CatchUpChoice {
  id: string;
  count: number;
}
/** A message that a new character joined the party (#4778 part b): the DM's question about it, by character names. `answer` is
 * "waiting", or "everyone" when "Only what everyone knows" was chosen (the DM may still choose "What the party knows"). */
/** One option a "Did they mean…?" question offers: `index` is its place in Discord's list, sent back as it is (#4841 B1). */
export interface HeardOption {
  index: number;
  id: string;
  name: string;
}
/** A "Did they mean…?" question waiting for the DM: the word as heard, who said it (null when unknown), and the names it can be. */
export interface HeardQuestion {
  id: string;
  heard: string;
  speaker: string | null;
  options: HeardOption[];
}
export interface HeardQuestions {
  total: number;
  questions: HeardQuestion[];
}
/** The "Let me choose" choices of a join question (#4891): what each session and story thread would give. `choices` is null until they are worked out. */
export interface JoinChoices {
  madeAt: number | null;
  choices: null | {
    members: { id: string; name: string }[];
    sessions: { at: number; number: number; counts: Record<string, number> }[];
    threads: { id: string; name: string; counts: Record<string, number> }[];
    sessionsInAll: number;
    threadsInAll: number;
    nobody: boolean;
  };
}
/** What a pick gave (#4891): the first eight characters of each member's id and how many; `first` when it answered the question. */
export interface JoinChoose {
  chose: { id: string; count: number }[];
  choseMore: number;
  first: boolean;
  batch: number | null;
}
export interface JoinGroup {
  group: string;
  answer: "waiting" | "everyone";
  names: string[];
  /** "join" (a new character) or "back" (a character coming back to the party, #4791); a missing kind reads as "join". */
  kind?: "join" | "back";
}
/** The "Still in the party?" questions waiting for the DM (#4895, core #4898): a character marked dead, or a goodbye heard at the table. DM only. */
export interface LeaveGroup {
  group: string;
  kind: "died" | "leave";
  characters: { id: string; name: string }[];
}
/** One deed the party did, waiting to be recorded (#3591): who did it, what, who it mattered to, how it landed, and its kind. */
export interface DeedWaiting {
  id: string;
  doer: string;
  text: string;
  viewers: string[];
  effect: string;
  kind: string;
}
/** The deeds waiting (#3591): the count, and the oldest first (at most 50). */
export interface DeedQuestions {
  total: number;
  deeds: DeedWaiting[];
}
/** Record or Not this one (by its id), or take a recorded one back by its batch (#3591). */
export type DeedChange = { deed: string; answer: "record" | "not" } | { undo: number };
/** One thing the characters learned, waiting to be kept (#3863 step 2): who, what, how, and whether a player or a guess is in it. */
export interface RevealProposal {
  id: string;
  who: string;
  what: string;
  how: string;
  player: boolean;
  guessing: boolean;
}
/** One press on World notes: ✅ Keep the shown lines (at most 25), 🚫 Not right on one, or ↩ Undo by its change number. */
export type WorldNotesChange =
  | { action: "keep"; ids: string[] }
  | { action: "not"; id: string }
  | { action: "bias"; id: string; step: WorldFeelingNote["step"] }
  | { action: "undo"; batch: number };
/** The DM's scale: two points on the picture, each 0 to 1 across and down, and how far apart they are. */
export interface MapScaleChange {
  ends: [number, number, number, number];
  distance: number;
  unit: "feet" | "miles";
}
/** Where the DM puts one of DMbot's pins: its id, and the new spot on the picture (0 to 1 across and down) (#5528). */
export interface MapPinMove {
  pin: string;
  at: [number, number];
}
/** What a press gave back: how many a Keep kept, and the change it made (for Undo; none when nothing changed). */
export interface WorldNotesResult {
  kept: number | null;
  batch: number | null;
}

/** A kept story thread's quest sheet (#4547, #4476): the thread, its people, its steps and rewards. DM only. */
export interface ThreadCard {
  thread: { id: string; name: string; kind: string; state: string; stateWords: string; description: string };
  people: { id: string; name: string; role: string }[];
  /** Parts DMbot read that the DM has not kept yet. */
  waiting: number;
  /** Objectives done, of all standing ones. */
  done: number;
  of: number;
  parts: ThreadCardPart[];
  bigger: { id: string; name: string } | null;
  branches: { id: string; name: string }[];
}
export interface ThreadCardPart {
  id: string;
  kind: string;
  words: string;
  /** A dated time limit's countdown in Discord's words ("3 days left (due Day 10)"); "" when it has no date (#4503). */
  dateWords: string;
  state: string;
  underId: string | null;
  who: { id: string; name: string } | null;
  about: { id: string; name: string } | null;
  amount: number | null;
  unit: string;
  owed: number | null;
  due: "" | "up_front" | "afterwards";
  terms: string;
  limitKind: string;
  dated: boolean;
  fromRead: boolean;
  tableKnows: boolean;
}

/** One change to a kept thread's steps, rewards and more from the quest sheet (#4562). `part` is the part's id from the card. */
export type ThreadPartsChange =
  | { action: "add"; kind: string; words: string; state?: string; due?: "up_front" | "afterwards"; limit?: "soft" | "hard" }
  | { action: "fix"; part: string; field: "words" | "words_story"; value: string }
  | { action: "state"; part: string; state: string }
  | { action: "show"; part: string; shown: boolean }
  | { action: "remove"; part: string }
  | { action: "date"; part: string; days: number | null }
  | { action: "undo"; batch: string };

/** A story thread DMbot found in an upload, waiting for the DM (#4482, #4457): a quest or a hook to keep, rename or turn down. DM only. */
export interface StoryThreads {
  suggestions: StoryThreadSuggestion[];
}
export interface StoryThreadSuggestion {
  id: string;
  kind: "quest" | "hook";
  name: string;
  aim: string;
  quote: string;
  upload: string;
  people: { index: number; role: string; name: string }[];
  /** The lines the DM can keep with it (#4501): a step, a reward or a branch, in the card's order; a line's position is its number. */
  lines: { words: string; what: string; branch: boolean }[];
  /** True when DMbot heard it in a session, not in an upload (#4526): the card says "heard", not "found in your lore". */
  session: boolean;
  /** Up to three of the lines it was heard in, as spoken (#4526); "" lines never. Only for a session suggestion. */
  heard: string[];
}
/** A thread's state as core names it (memory/threads.py): "active" is "Happening now". */
export type PlotThreadState = "hinted" | "open" | "active" | "resolved" | "abandoned";
/** The campaign's open plot threads, read for the Names page (#3696, slice 1): DM only. Every word is core's; the page only labels it. */
export interface PlotThreads {
  /** The campaign's "stalled after N sessions" setting (DMBOT_THREAD_STALLED_SESSIONS). */
  after: number;
  /** In play first (happening now, open, hinted; the quietest first, then by name), then resolved and dropped by name. At most 100. */
  threads: PlotThread[];
  /** How many threads are stalled, for the line that says so. */
  stalledCount: number;
  /** The stalled line ready-made, when the answer sends it; the page builds it from stalledCount and after until then. */
  stalledLine?: string;
  /** Every thread the campaign has, so the page can say when the list is cut at 100. */
  total: number;
}
export interface PlotThread {
  id: string;
  name: string;
  kind: "thread" | "quest" | "mystery" | "hook" | "goal" | "promise";
  state: PlotThreadState | null;
  /** STATE_WORDS, or PROMISE_WORDS for a promise; "" when there is no state yet. */
  stateWords: string;
  /** The history lines, as core words them, oldest first. */
  history: string[];
  involved: { id: string; name: string; role: string }[];
  /** Who moved the thread; endsIt is true for the one that ended it. */
  movers: { id: string; name: string; endsIt: boolean; session: number | null }[];
  cameFrom: { id: string; name: string }[];
  ledTo: { id: string; name: string }[];
  promise: { by: string[]; to: string[]; due: string } | null;
  /** Known sessions since the thread was last touched (from the shared count, #4909). */
  quiet: number;
  /** Worked out from state and quiet, never stored (threads.is_stalled). */
  stalled: boolean;
}
/** One press on the story threads card: keep one (the people and lines ticked, a new name if renamed), turn one down, or Undo. */
/** One thread with lines waiting for the DM (#4616): `more` lines wait behind the ones shown, `sessions` is how many sessions said them. */
/** One clue tied to a story thread (#4625; core `thread_clues.py`): `found` once a character finds it, `falseLead` when the DM marked it. */
export interface ThreadClue {
  id: string;
  name: string;
  falseLead: boolean;
  found: boolean;
}
/** A thread's clues with the count in Discord's words (empty when there is nothing to say). DM only. */
export interface ThreadClues {
  count: string;
  clues: ThreadClue[];
}
/** The table's guesses about a story thread (#4665): the lines as the API gives them, in Discord's words. DM only. */
export interface ThreadGuesses {
  lines: string[];
}
/** One change to a thread's clues: add by name, mark or unmark a false lead, take one off, or Undo a change by its batch. */
export type ThreadCluesChange =
  | { action: "add"; name: string }
  | { action: "word"; clue: string; falseLead: boolean }
  | { action: "off"; clue: string }
  | { action: "undo"; batch: number };
export interface ThreadProgressThread {
  id: string;
  name: string;
  kind: string;
  lines: { id: string; text: string }[];
  more: number;
  sessions: number;
  /** When the one session was heard, in seconds, or null when there is more than one or no date. */
  sessionAt: number | null;
}
export type ThreadProgressChange =
  | { action: "keep"; on: string[]; off: string[] }
  | { action: "none"; lines: string[] }
  | { action: "undo"; batch: number }
  | { action: "undo"; lines: string[] };
export type StoryThreadsChange =
  | { action: "keep"; id: string; on: number[]; name?: string; lines: number[] }
  | { action: "not"; id: string }
  | { action: "undo"; keep: number }
  | { action: "undo"; not: string };
export interface StoryThreadsResult {
  batch: number | null;
}

/** A character's languages on the Names page (#4621, #4271): a sheet's languages read only, else the DM's and the ones DMbot found. DM only. */
export interface CharacterLanguages {
  hasSheet: boolean;
  languages: { id?: string; name: string; source: "sheet" | "dm" | "read" }[];
}
/** One press on a character's languages: add one, mark the found ones right, take one away, or Undo by its batch. */
export type LanguagesChange =
  | { action: "add"; name: string }
  | { action: "remove"; language: string }
  | { action: "check" }
  | { action: "undo"; batch: number };

/** One picture on the Maps page (#4347). A DM sees every map; a player sees the maps shown to the table and usable, plus their own
 * (`shown` and `state` only on their own rows). `via` says where it was added. */
export interface MapItem {
  id: string;
  title: string;
  addedBy: string;
  via: "website" | "discord";
  mine: boolean;
  shown?: boolean;
  state?: "usable" | "waiting" | "declined";
  openUrl: string;
}
/** A player character of the campaign's party, to tick who knows a waiting claim (#4680 part 1). `id` is the character's entry id. */
export interface PartyCharacter {
  id: string;
  name: string;
}
/** A map's pin, path or area (#4672; core `maps.py` `read_features`): `points` are fractions of the picture, across then down, in pairs. */
export interface MapFeature {
  id: string;
  shape: "pin" | "path" | "area";
  points: number[];
  label: string;
  status: "read" | "confirmed";
  source: "read" | "dm" | "import";
  targetKind: "place" | "road" | "area" | null;
  target: string | null;
}
/** What DMbot knows of a map: its scale, grid and north, and the marks on it. DM only (#4672). */
export interface MapFeatures {
  audience: "dm" | "table";
  scale: { value: number; unit: "feet" | "miles"; from: "read" | "dm" | "import" } | null;
  grid: { kind: "none" | "square" | "hex"; cellPx: number | null; cellDistance: number | null; from: "read" | "dm" | "import" | null };
  north: { angle: number; from: "read" | "dm" | "assumed" };
  features: MapFeature[];
  /** The roads the DM may trace on this map (#5530); missing from an API older than that. */
  roads?: MapRoad[];
  /** The area places the DM may outline on this map (#5535), outlined first, then pinned here, then by name; missing from an API older than that. */
  places?: MapPlace[];
  /** True when the place list was cut (at 200): the page says so. */
  placesMore?: boolean;
}
/** One area place of the campaign (a forest, a region): whether the DM has outlined it on this map, whether a pin of it is here, whether it is still an area place, and (outlined) the outline as fractions across then down in pairs. */
export interface MapPlace {
  id: string;
  name: string;
  outlined: boolean;
  pinned: boolean;
  current: boolean;
  points?: number[];
}
/** One road of the campaign with a place on this map: whether the DM has traced it, whether it is still a kept road, and (traced) the line as fractions across then down in pairs, with its length in words when the map has a scale. */
export interface MapRoad {
  id: string;
  label: string;
  traced: boolean;
  current: boolean;
  points?: number[];
  lengthWords?: string;
}
export interface MapsRead {
  canManage: boolean;
  maps: MapItem[];
}
/** One press on the Maps page: a DM's yes or no to read a map, show or hide it, remove it, a poster's take-back, or Undo by its batch. */
export type MapsChange =
  | { action: "use"; id: string; yes: boolean }
  | { action: "show"; id: string; shown: boolean }
  | { action: "remove"; id: string }
  | { action: "takeback"; id: string }
  | { action: "undo"; batch: number };
/** What a press gave back: the change it made (for Undo; none when nothing changed). */
export interface MapsResult {
  batch: number | null;
}
/** A picture sent to be a map. `rights` is always true: the page sends nothing without the person's yes. */
export interface MapUpload {
  file: File;
  title: string;
  rights: true;
}
/** How an upload is going: the stage, how many seconds it has run, and how many seconds since it last moved. */
export interface MapUploadLook {
  stage: "sending" | "saving";
  seconds: number;
  quiet: number;
}

/** What a connection edit gave back: the edge as it now stands, and the `batch` that made the change (for Undo). */
export type WebLinkResult = (WebEdge | { removed: true }) & { batch?: number | null };

/** Words DMbot stopped asking about (#3577, core 0360): the table's own words and the DM's answer, "never" or "later" (Not now). */
export interface KindOffer {
  words: string;
  state: "never" | "later";
}
/** A new spelling of a place the campaign already has, waiting for the game master's yes or no (#3533, core #3532). */
export interface PlaceSpelling {
  /** The proposed other name's id. */
  id: string;
  /** The place's id: the answer is filed under it. */
  placeId: string;
  /** The place as the campaign knows it ("Northhaven"). */
  place: string;
  /** The new spelling ("North Haven"). */
  spelling: string;
}
/** The three lines at the top of a character's card (#5051): sent to a DM only, and only while CARD_SUMMARY_LIVE. */
export interface CardSummaryFields {
  /** The sentence on who they are; null or absent while it is not written yet. */
  who?: string | null;
  /** True while DMbot is writing the sentence (`who` is then null). */
  whoPending?: boolean;
  /** A scene line on the first meeting, words only. */
  firstMet?: string | null;
  /** A scene line on the last mention, words only. */
  lastMentioned?: string | null;
}
/** One name in a campaign's memory, as the Names page lists it (#2295). */
export interface NameRow extends CardSummaryFields {
  id: string;
  name: string;
  /** The kind's key; its words are in the page's `kinds`. */
  kind: string;
  /** Other names it goes by: nicknames and old spellings. */
  others: string[];
  /** Only the campaign's DMs see a secret name. */
  secret: boolean;
  /** "Players don't know this one yet" on the whole entry (#2321); what the secret switch sets. */
  hidden?: boolean;
  /** A thing or place the story keeps coming back to but never names, kept without a name of its own (#5175; core's `described`).
   * Missing from an older API and while the reader is off. */
  described?: boolean;
  /** A place's size (#4173): plane, world, region, settlement, district, street, building or room; null when it has none. Only places have one. */
  placeLevel?: string | null;
  /** Who set it: "read" (DMbot read it from the lore's words) or "dm"; null when there is no size. */
  placeLevelFrom?: "read" | "dm" | null;
  /** Land, water or a road (#4173 slice 6a): "water", "route", or null for land. */
  form?: "water" | "route" | null;
  formFrom?: "read" | "dm" | null;
  /** True on the campaign's one setting, a confirmed place (#4173 slice 2). */
  setting?: boolean;
  /** For a DM: which of `others` are secret names. */
  secretOthers?: string[];
  /** The NPC's own page (#2266), for an NPC; null otherwise. */
  npcId: string | null;
  /** For a DM, when the entry has a main name: its id, which the said-as calls take (#2317). */
  aliasId?: string;
  /** For a DM, how the narrator says that main name; null when it says it as written (#2317). */
  saidAs?: string | null;
  /** How often the name has been mentioned, for choosing which of several to keep (#2427). Missing
   * from an API that doesn't send it. */
  mentions?: number;
  /** A person the story described and never named (#2803): the name is how the page calls them ("Ken's
   * sister"). Only a DM's list has them, in the group `not_named`. */
  unnamed?: boolean;
  /** For an unnamed person: who they are, in the story's words ("sister"). */
  unnamedWhat?: string;
  /** DMbot's short summary of the scene this unnamed person came up in, for a DM only (#3644, core #3601). Missing when there is none. */
  scene?: string | null;
  /** For an unnamed person: the name they hang from ("Ken"), or null when it is not a name. */
  unnamedAnchor?: string | null;
  /** The line the players are told about this name (#3568, core #3564): a DM's list only, null when there is none. Missing
   * from an older API. */
  playersText?: string | null;
}

export interface NameKind {
  key: string;
  label: string;
  /** How many names of this kind the campaign has, whatever is typed in the search. */
  count: number;
}

export type NameSort = "name" | "newest";

/** One page of the Names list. `canEdit` is true for the campaign's DMs only. */
export interface NamesPage {
  campaign: string;
  canEdit: boolean;
  names: NameRow[];
  kinds: NameKind[];
  total: number;
  page: number;
  pages: number;
  pageSize: number;
}

/** The answer to "Search by meaning" (#2733): the campaign's names nearest in meaning to the words, best
 * first, at most 50, in the same row shape as the list. Needs the meaning search deployed (core, after #2664):
 * without it the API refuses with `not-available` and the page says so. */
export interface SmartNamesAnswer {
  names: NameRow[];
  /** True when only the newest notes were searched (the search looks at the newest 10,000 at most; core #2756). */
  capped?: boolean;
}

/** One being the party met that nobody named (#4084, core 0438): `count` 1 is one being, 0 is "several". */
export interface MetItem {
  id: string;
  what: string;
  count: number;
  /** Unix seconds of the session it was met in, or null. */
  sessionStartedAt: number | null;
}
/** The DM's answer to one of them: a name for it, the name it is already (an entry id), or take it off the list. */
export type MetAnswer = { action: "name"; name: string } | { action: "join"; target: string } | { action: "remove" };

/** One match DMbot made by itself that the DM has not answered (#3602). Names, the change's number and
 * when only: never a line of the transcript. */
/** One time two player characters were alone together while the party was split (#4102, core 0439): names, the session's start (Unix
 * seconds), about how many minutes and how many lines. Never a word of what was said. */
export interface PrivateScene {
  id: string;
  first: string;
  second: string;
  sessionStartedAt: number;
  /** Minutes into the session the scene began. */
  into: number;
  minutes: number;
  lines: number;
}

export interface MatchRow {
  /** The change's number, in digits: what an answer is queued by. */
  batch: string;
  keepId: string;
  keepName: string;
  /** The waiting name DMbot put with it. */
  spelling: string;
  /** Unix seconds. */
  at: number;
}

export interface NamesQuery {
  q: string;
  /** Kind keys joined with commas ("npc,place"), or "" for every kind. */
  kind: string;
  sort: NameSort;
  page: number;
  /** Names per page: 20, 50, 200 or 500 (core refuses any other); the API's usual (50) when missing. */
  size?: number;
  /** Ask for the people the story never named too (#2803): without it the list, its counts and its totals
   * leave them out, whatever the page's switch says. A DM's list only; anyone else gets none either way. */
  unnamed?: boolean;
  /** Only names found in these sessions or lore (ids from `nameSources`), #3675. Missing or empty: the
   * full campaign. */
  sources?: string[];
}

/** A session or a piece of uploaded lore that names are found in (#3675). */
export interface NameSource {
  id: string;
  kind: "session" | "lore";
  /** Words for the list: "Session 4", or the lore's title. */
  label: string;
}

/** One secret other name in the Story Graph's name panel and who holds or was told it (#3542, core #3563). */
export interface ToldName {
  /** The secret name's id. */
  id: string;
  /** The secret name's words ("the guard"). */
  name: string;
  /** The entry it belongs to. */
  entryId: string;
  /** Player characters that hold the name and were not told. */
  holders: { id: string; name: string }[];
  /** Characters that were told it is this entry. */
  told: { id: string; name: string }[];
}
/** What a DM can do to one name: the same actions as the name card in Discord (#2295). */
export type NameChange =
  // Tell one character a secret other name is this entry, or take that back (#3542): done, not an error, when repeated.
  | { action: "told-add" | "told-remove"; alias: string; character: string }
  // The line the players are told about a name; a blank clears it (#3568).
  | { action: "players-line"; line: string }
  // A place's size, kind and setting (#4173): `size` null is "Not sure"; `form` null is land; the bot refuses a name that is not a place.
  | { action: "place-size"; size: string | null }
  | { action: "place-form"; form: "water" | "route" | null }
  | { action: "place-setting"; setting: boolean }
  // A place's land, climate and ruler (#4287): a null value (or group) is "Not sure"; `how` is the shade ("" for none).
  | { action: "map-terrain" | "map-climate"; value: string | null; how: string }
  | { action: "map-control"; group: string | null; how: string }
  // A place's culture and who lives here (#4412): `value` is a lineage key, "other" (with `words`), a named culture's id, or null
  // to clear every row of the layer; `how` is the strength (culture) or the share (who lives here), "" for none.
  | { action: "map-culture" | "map-population"; value: string | null; how?: string; words?: string }
  | { action: "map-show"; shown: boolean }
  | { action: "spell"; name: string }
  // `player`: for a player character, the Discord ID of who plays it (#2985); the bot checks the person is in the server.
  | { action: "kind"; kind: string; player?: string; confirmed?: true }
  | { action: "add-other"; other: string }
  | { action: "remove-other"; other: string }
  // "Players don't know this one yet" on the whole entry; `secret` is one other name (#2294).
  | { action: "hide"; hidden: boolean }
  | { action: "secret"; other: string; secret: boolean }
  | { action: "merge"; into: string }
  // Several names into the one the request is about (the kept name, whose id is in the path): one
  // change, one Undo, all or nothing (#2427, the contract CloudDev wrote on #2426).
  | { action: "merge-many"; others: string[] }
  | { action: "remove"; confirm: true };

/** The three steps of giving a name to someone the story never named (#2803; the bot applies each one). */
export type NameThemStep =
  | { action: "name"; name: string }
  // "Yes, the same person": joined into the name DMbot already knows, which is kept.
  | { action: "name-join"; into: string }
  // Takes back a name just given or a join; `answer` is the id the step came back with.
  | { action: "name-undo"; answer: string }
  // Who a Discord ID is (#3004): the bot asks Discord and writes nothing; the answer is shown for the DM to confirm.
  | { action: "kind"; kind: "player_lookup"; player: string };

/** How a step ended: done (`undo` is the id to take it back with, null when it can't be), or a question
 * because DMbot already knows someone with that name. */
export type NameThemResult =
  | { state: "done"; row: NameRow | null; undo: string | null; answer: string }
  | { state: "question"; other: { id: string; name: string } }
  | { state: "player"; name: string; inServer: boolean };

/** What the bot says about a queued name change (#2294). */
export interface NameAnswer {
  state: "waiting" | "working" | "done" | "failed";
  row: NameRow | null;
  removed?: boolean;
  /** A store-side refusal, such as "exists" or "not_found". */
  error?: string | null;
  /** The entry DMbot already knows, when a new name is one (#2803). */
  other?: { id: string; name: string } | null;
  /** True while the step can still be undone (#2803). */
  undo?: boolean;
  /** Who a looked-up Discord ID is: the name Discord shows, and whether they are in this server yet (#3004). */
  player?: { name: string; inServer: boolean } | null;
}
export const NAME_POLL_MS = 1000;
export const NAME_POLLS = 60;
export const READING_POLLS = 150;
/** What the web's answers say about one queued edit of a connection or a reveal (#2323, #2405). */
export interface WebAnswer {
  state: "waiting" | "working" | "done" | "failed";
  error?: string | null;
  /** A refused companion keep (#5348; core #5346): the store's own sentence for why, shown as it is. Missing for any other refusal. */
  why?: string | null;
  /** "📝 More names" (#5081): the names now waiting in the check, and how many still wait behind the button. */
  made?: number | null;
  /** A look-alike merge that joined a secret name (#5259): Discord's one extra line, or null. */
  secret?: string | null;
  /** A "Let me choose" pick (#4891): what it gave, how much more, and whether it answered the question. */
  chose?: { id: string; count: number }[] | null;
  choseMore?: number | null;
  first?: boolean | null;
  /** A refused typed name (#4865): the reason, for a `typed-problem`. */
  reason?: string | null;
  /** A saved "Did they mean…?" answer (#4857): `kept`, `fixed`, `fixed-new` or `line-kept`. */
  code?: string | null;
  /** The version an Undo of an update DMbot took went back to (#4867). */
  back?: number | null;
  /** A pack pick (#4873): the changes that were already the campaign's own, so they stayed as they were. */
  skipped?: number | null;
  /** A pick of house rules (#4855): how many changes were left out, and the id for Undo. */
  left?: number | null;
  take?: number | null;
  edge?: WebEdge | null;
  removed?: boolean;
  /** The change batch a connection edit made, for its Undo (core #4156). */
  batch?: number | null;
  /** World notes (#4285): how many a ✅ Keep kept. */
  kept?: number | null;
  /** "Catch up" (#4793): how many things were told; and who is behind (a choices answer: at most four, and `more` left out). */
  told?: number | null;
  choices?: CatchUpChoice[] | null;
  more?: number | null;
  /** A return to the party (#4778 a2): what the bot asked, "back", "join" (what they know) or "none". */
  asked?: "back" | "join" | "none" | null;
  /** The join question's "What the party knows" (#4778): how many things the party gave, or null (`given`, Supervisor's ruling). */
  given?: number | null;
  /** An Undo of a name fix: how many lines were put back (#2645). */
  putBack?: number | null;
  /** An answer about a reading (#2412): whether it can be undone, and where the wait stands. */
  undoable?: boolean;
  waits?: WaitingWaits;
  /** A Keep all on "Waiting for you" (#2921) has how many connections are done of how many; the Undo of a name
   * fix (#3355) has the shared shape (stage, times, state). Told apart by `countsOf` and `sharedOf`. */
  progress?: { done: number; total: number } | JobProgress | null;
}
export const countsOf = (p: WebAnswer["progress"]): { done: number; total: number } | null => (p && !("stage" in p) ? p : null);
export const sharedOf = (p: WebAnswer["progress"]): JobProgress | null => (p && "stage" in p ? p : null);

/** The changed row, or `{ removed: true }` after a removal. */
export type NameChanged = NameRow | { removed: true };

/** One character's sheet as the page shows it (#2816): names and numbers only, the link to the player and the DMs. */
export interface SheetCharacter {
  entityId: string;
  name: string;
  /** True for the character the person plays. */
  mine: boolean;
  /** Where the sheet came from: a link from dndbeyond.com, or typed in; null when there is none. */
  source: "dndbeyond" | "typed" | null;
  /** The link, for the player and the campaign's DMs only; null when there isn't one. */
  url: string | null;
  fetchedAt: number | null;
  summary: {
    species: string | null;
    level: number | null;
    classes: { name: string; level: number; subclass: string | null }[];
    maxHp: number | null;
    ac: number | null;
  } | null;
}

export interface CharacterSheets {
  /** True for the campaign's DMs, who see every sheet and only read them. */
  isDm: boolean;
  sheets: SheetCharacter[];
}

/** One choice on a character sheet (#2816, #2832): a player links, forgets or types in their own; a DM reads them
 * again. `typed` (#2832): `names` is a comma-separated string; the bot keeps at most 20 of them. */
export type SheetChoice =
  | { action: "link"; url: string }
  | { action: "forget" }
  | { action: "read_again" }
  | { action: "typed"; className: string; level: number; species: string; names: string }
  /** A public web page or PDF the player made, read by the bot later (#2843). The page only checks its shape. */
  | { action: "document"; url: string };

/** Where a sheet choice stands, in the shared progress shape (#2816). */
export interface SheetAnswer {
  state: "running" | "stalled" | "done" | "failed";
  stage: string;
  action: string;
  entityId: string;
  error: string | null;
  progress?: JobProgress | null;
  startedAt?: number | null;
  updatedAt?: number | null;
}

/** One NPC's page, as the players see it, plus the caller's own note (#2266). */
export interface NpcPage extends CardSummaryFields {
  id: string;
  name: string;
  kind: string;
  isGroup: boolean;
  alsoCalled: string[];
  groups: string[];
  groupsMore: number;
  ties: string[];
  tiesMore: number;
  /** Posted recaps that mention the name; `ref` is `<server>.<campaign>.<time>`. */
  recaps: { ref: string; title: string; day: string }[];
  /** The caller's own private note; empty when there is none. */
  myNote: string;
  isDm: boolean;
  /** The DM's own note on the entry, for a DM of the campaign only; null for anyone else. */
  dmNote: string | null;
}

/** One of the caller's notes. `listed` is false for a name that has left the NPC list. */
export interface MyNpcNote {
  id: string;
  name: string;
  body: string;
  updatedAt: number;
  listed: boolean;
}

/** What waits for the DM (#2635, #2652; core `GET /me/campaigns/{ref}/web/waiting`, DMs only). */
export interface WaitingClaim {
  id: string;
  /** The claim as one plain line, "Mira Voss knows Far Hall". */
  statement: string;
  /** A visit's question with when, in the words of Discord's card: "Mira Voss was in Far Hall on Day 3? The party learned it on Day 5 (session of 14 Nov)." (#5400); missing for a claim that is no visit, which keeps its `statement`. */
  question?: string;
  /** "True, but keep it secret" is not offered for a condition ("Roan is dead"). */
  canSecret: boolean;
  /** When the session it was said in began (Unix seconds). */
  at?: number | null;
  /** Set while a name in it could be two entries (Family ties, #3463): the questions still to answer. */
  choices?: WaitingChoice[];
  /** What "travels with" means, when this claim says a companion goes along (#5165, core #5164's words); missing for any other. */
  means?: string;
  /** The first meeting's reminder, in Discord's marks (`**name**` bold, a backslash escapes); shown only with FIRST_FEELING_LIVE (#4942). */
  startingFeeling?: string | null;
}
/** One name in a kept claim and the entries it could mean; each carries its kind, a note and a plain tag. */
export interface WaitingChoice {
  side: "subject" | "object";
  words: string;
  entries: { id: string; name: string; kind: string; note: string; tag: string }[];
}
export interface WaitingBackstory {
  id: string;
  /** What "travels with" means, when this connection is that one (#5165); missing for any other. */
  means?: string;
  subject: string;
  object: string;
  /** The connection in words, "knows" or "grew up in". */
  how: string;
  quote?: string;
  secret: boolean;
  /** The label of the upload it came from; empty for one queued before labels. */
  upload: string;
  /** A visit's question, in the words of Discord's card: "Bram went to Veldmoor: in Bram's backstory?" (#4585); missing for a connection that is no visit, which keeps its `how`. */
  question?: string;
  /** False while a name in it is not confirmed yet; `waitingOn` says which. */
  ready: boolean;
  waitingOn: string[];
  /** DMbot's check of a pronoun, in plain words, for a DM only (#2859). */
  check?: string;
  /** When the campaign already has a connection between the two (#4430): how it reads now ("knows") and whether players cannot
   * see it now. Missing for a new connection. Filled by the core half of #4429; until then every card reads as new. */
  now?: { how: string; hidden: boolean };
  /** DMbot's guess at why the text says this, when it is not stated outright (#4430). */
  guess?: string;
  /** An item that changed hands (#4122): how it moved (sold, gave, traded, stolen, lost), who had it before, or "" for none. */
  handOver?: "" | "sold" | "gave" | "traded" | "stolen" | "lost";
  handOverFrom?: string;
  handOverName?: string | null;
}
export interface WaitingWhich {
  id: string;
  /** The written name, "Mara". */
  word: string;
  /** True for a question about a pronoun ("she"): its candidates may be one name or none. */
  pronoun?: boolean;
  other: string;
  otherIsSubject: boolean;
  how: string;
  quote?: string;
  secret: boolean;
  upload: string;
  candidates: { id: string; name: string; limited: boolean }[];
  /** DMbot's check of a pronoun, in plain words, for a DM only (#2859). */
  check?: string;
}
export interface Waiting {
  claims: WaitingClaim[];
  backstory: WaitingBackstory[];
  which: WaitingWhich[];
  /** The true sizes (the lists are cut at their caps). */
  counts: { claims: number; backstory: number; ready: number; which: number; all: number };
}
/** One kind of question waiting in a campaign: its key, how many, and when the oldest one began (Unix seconds). */
export interface QuestionKind {
  kind: string;
  count: number;
  oldest: number | null;
}
/** One campaign's waiting questions. `countedAt` is when the bot last counted them (Unix seconds). */
export interface QuestionCampaign {
  ref: string;
  name: string;
  total: number;
  kinds: QuestionKind[];
  countedAt: number | null;
  /** How many of DMbot's own matches wait for the DM (#3701): a count, from the same door as the Names page's
   * list. Missing from an API older than that. */
  guesses?: number;
}
/** One name in a group of look-alikes (#5259): Discord's short kind word and how often it was heard. */
export interface LookAlikeName {
  id: string;
  name: string;
  kind: string;
  heard: number;
}
export interface LookAlikes {
  /** Each group most heard first; `count` is how many groups wait. */
  groups: LookAlikeName[][];
  count: number;
}
export interface CampaignNameChecks {
  /** `other` is the one group of names no recap has linked (#5186, core #5203): last in the list, its ref ends in `.0` and opens the same card. Missing from an older API. */
  recaps: { ref: string; at: number; count: number; other?: boolean }[];
}
export interface QuestionCounts {
  campaigns: QuestionCampaign[];
  /** The server's clock (Unix seconds), so "catching up" does not depend on the computer's. */
  serverNow: number;
}
/** What people believe (#2412 slice 3b; core PR 2693): readings DMbot found that the DM may keep as a belief.
 * DMbot's own words only: names, a relationship, whose view and how sure; never a line or a speaker. */
export type ReadingRule = "theory" | "accusation" | "lie" | "reveal" | "confession" | "evasion" | "false_clue" | "plot";
export interface Reading {
  id: string;
  rule: ReadingRule;
  /** Whose belief: "the party", "the DM's view" or a character's name. */
  who: string;
  statement: string;
  /** In words: "fairly sure", "doubtful", "a guess", "seen", "dodged", "false", "secret plot". */
  sureness: string;
  /** Who lied, for a suspected lie only (#3121): a name, or null when it is gone or unknown. Null on any other rule. */
  liar: string | null;
  /** The session's day (Unix seconds). */
  sessionAt: number;
  /** False while a new name in it has to be answered first, in Check new names. */
  canPlace: boolean;
  why: string | null;
  waitingOn: string[];
}
export interface Readings {
  readings: Reading[];
  counts: { readings: number };
  /** The list is cut at a cap: `counts.readings` is the true size. */
  capped: boolean;
}
/** Where an answer's wait stands: counts and stages only. */
export interface ReadingWaits {
  stage: string;
  waitedSeconds: number;
  lastMovedAt: number;
  stalled: boolean;
}
export type ReadingAnswer = { action: "place" | "no"; id: string } | { action: "undo"; id: string };
/** What the page hears while an answer about a reading waits (once a second). */
export interface ReadingLook {
  waits: ReadingWaits | null;
}
/** Where an answer on "Waiting for you" stands (#2921; core #2923): counts and stages only, never a connection's words. */
export interface WaitingWaits {
  stage: string;
  waitedSeconds: number;
  lastMovedAt: number;
  stalled: boolean;
  /** The server's clock when it was read (Unix seconds), so a wrong clock on the computer shows no wrong age. */
  now?: number;
}
/** What the page hears while an answer on "Waiting for you" waits, each time it looks. */
export interface WaitingLook {
  waits?: WaitingWaits | null;
  progress?: { done: number; total: number } | null;
}
/** One answer to a waiting item; the API queues it for the bot and the page waits for it. */
export type WaitingAnswer =
  | { kind: "claim"; action: "confirm" | "reject"; id: string; secret?: boolean }
  | { kind: "claim"; action: "pick"; id: string; side: "subject" | "object"; entity: string }
  | { kind: "claim"; action: "unpick"; id: string }
  // Takes back one answer of an "All true" / "All secret" press (#3645): `batch` is the change the answer made.
  | { kind: "claim"; action: "undo"; id: string; batch: number }
  // "Some know" (#4680 part 1): the claim is held back from the players and known to exactly these party characters (1 to 25 ids).
  | { kind: "claim"; action: "some"; id: string; characters: string[] }
  | { kind: "backstory"; action: "keep" | "skip"; id: string; secret?: boolean }
  | { kind: "backstory"; action: "keep_all"; ids: string[] }
  // "Some know" on a backstory connection (#4680 part 2): kept held back from the players, known to exactly these characters.
  | { kind: "backstory"; action: "some"; id: string; characters: string[] }
  | { kind: "which"; action: "pick"; id: string; entity: string }
  | { kind: "which"; action: "neither"; id: string };

/** Sent on `window` whenever the real API answers "not signed in" (#2301). */
export const SIGNED_OUT_EVENT = "dmbot:signed-out";

/** Why a call failed, in a form the page can turn into plain words. */
export type ApiErrorKind =
  | "nothing-left" // "Catch up" has nothing left to give (#4793)
  | "not-in-party" // a leave of someone not in the party now (#4778 a2)
  | "already-back" // a return of someone already back (#4778 a2)
  | "not-a-pc" // a character that is not a player character now (#4778 a2)
  | "nothing-to-undo" // the adventure match has nothing to take back (#3694 slice G1)
  | "not-readable" // the file has no text to read, or its text is gone (#3694 slice E; a file read already has no Read button, so that rare refusal reads as the general one)
  | "not-on" // Shared story is not on, or the right to use the material is not on record (#3694 slice D)
  | "bad-file" // a sent map is not a PNG, JPEG or WebP picture the page can use, or is too big (#4347)
  | "uploads-off" // sending a map is not set up on the server yet (#4347)
  | "undo-late" // an upload older than 7 days cannot be undone (#3879)
  | "only-dm" // a "Did they mean…?" answer by someone who is not the DM (#4857)
  | "name-gone" // the name picked is no longer in the campaign (#4857)
  | "expired" // the question is closed (#4857)
  | "cant-check" // DMbot cannot check the names right now (#4857)
  | "not-saved" // the answer was not saved; nothing changed (#4857)
  | "typed-problem" // a typed name the bot cannot use; its reason says which (#4865)
  | "typed-refused" // a typed name that is already in the campaign (#4865)
  | "nothing-left-out" // a pick of a newer version that leaves nothing out (#4855)
  | "no-room" // the house rules of the campaign and the set together are over the limit (#4855)
  | "no-clock" // a date was asked for, but the campaign has no game clock to count it on (#4503)
  | "undo-done" // an upload that was already undone (#3879)
  | "unavailable" // a player character's icon picture that is not there any more (#3621, #3622)
  | "ambiguous" // two people could be the one a new name is for, so nothing was changed (#2803)
  | "hour-full" // the campaign's game masters have sent thirty talk messages to PlotBot this hour (#2774)
  | "plan-needed" // sharing house rules needs a plan that allows it (#2783)
  | "no-rules" // there is no house rule of the campaign's own to share (#2783)
  | "bad-choice" // a sharing choice the API cannot read (#2783)
  | "not-owner" // only the campaign's owner can pause it (#2985)
  | "full" // three examples already, so no fourth (#2985)
  | "busy" // a recap that is being written or sent now can't be made again (#2608, #2609)
  | "no-lines" // the session's transcript is gone, so there is nothing to write from (#2608)
  | "needs-rights" // the campaign's first added recap: say you may use it (#2609)
  | "not-a-google-doc" // a link that is not a Google Doc (#2609)
  | "doc-not-shared" // a Google Doc that is not shared with the link (#2609)
  | "doc-unreachable" // a Google Doc DMbot could not fetch (#2609)
  | "doc-too-big" // a Google Doc that is too long (#2609)
  | "network" // couldn't reach the API
  | "peek-off" // the DM turned peeking off, so the full view is closed (#2405)
  | "bad-target" // a merge, secret or remove the rules refuse for this name (#2379)
  | "names-not-shown" // showing a connection whose name is still held back from the players (#3426)
  | "cannot-show" // a 🌍 Common knowledge answer for what the players are not shown yet (#4559)
  | "name-unnamed" // ... or whose end is a person the story never named (#3426)
  | "still-waiting" // a queued name change the bot hasn't answered yet (#2294)
  | "clock-mark" // 📌 Mark today refused; core's sentence says why (#5420)
  | "map-no-road" // a road that isn't on this map's list any more (#5530)
  | "map-too-few" // a trace of fewer than two points (#5530)
  | "map-no-area" // a place that isn't one you can outline on this map (#5535)
  | "map-area-too-few" // an outline of fewer than three points (#5535)
  | "map-same-point" // the scale's two points are one place (#5523)
  | "map-no-size" // DMbot doesn't know the picture's size yet (#5523)
  | "map-bad-distance" // a scale distance that isn't more than zero (#5523)
  | "map-no-pin" // a pin that isn't on this map any more (#5523)
  | "map-not-yet" // the map hasn't had the DM's yes yet (#5523)
  | "visit-when" // 📅 Change when refused by the store's rules; its sentence says why (#5408)
  | "companion" // a keep of a companion the companion rule refuses; the store's sentence says why (#5348)
  | "gone" // a waiting connection that is not waiting any more (#2635)
  | "name-first" // a new name in it has to be answered first, in Check new names (#2635)
  | "stopped-recording" // someone it cites is no longer recorded, so the fact was thrown away (#2635)
  | "cannot-write" // the rules refuse to write that fact now; it stays waiting (#2635)
  | "queue-full" // too many connections wait already: answer some first (#2652)
  | "bad-reading" // the reading is not one DMbot can keep (#2412)
  | "unknown-character" // a character in it is not in this campaign (#2412)
  | "unknown-liar" // the one who lied is not known, or is not a character in this campaign (#3121)
  | "waiting-already" // the belief is already waiting to be kept (#2412)
  | "plot-is-known" // the secret plot is already known (#2412)
  | "already-known" // the belief is already kept (#2412)
  | "stale" // the recap (or the consent wording) changed since the page read it (#2577, #3306)
  | "said-no" // a member who said no to being recorded can't be ticked in (#3306)
  | "not-ticked" // a speaker was chosen for keeping without the uploader's tick (#3306)
  | "bot-picked" // a bot can't be kept (#3306)
  | "not-available" // the meaning search can't be used for this campaign yet (no vectors made, or switched off) (#2733)
  | "bad-present" // a name that isn't one of the campaign's characters (#2577)
  | "not-in-server" // an NPC page is for the people in the campaign's Discord server (#2266)
  | "bad-type" // a spoken note in a format the API doesn't read (#2113)
  | "bad-clip" // a spoken note that can't be heard as audio
  | "voice-off" // turning a recording into letters is switched off on the server (#2316)
  | "no-consent" // the DM has not agreed to be recorded
  | "signed-out" // the session ended
  | "no-free-slot" // accepting a hand-over: you have no free campaign slot
  | "not-allowed" // not your campaign, or not allowed right now
  | "no-script" // the session has no script yet (#3244)
  | "script-already" // the script was already made (#3899)
  | "script-off" // scripts are switched off on the server (#3899)
  | "nothing" // the speaker has no lines left to remove (#3305)
  | "not-counted" // a lore PDF's pages and pictures are not counted yet (#4762)
  | "permanent-full" // the permanent pictures are full (400 MB): unmark one to make room (#3275)
  | "refused" // the bot refused a picture action; the error's `note` says why (#3275)
  | "sign-in-again" // acting for a server or deleting needs a sign-in from the last day
  | "try-it-used" // Try It was used before
  | "has-plan" // a plan already works (Try It or a second checkout)
  | "payments-off" // the payment company isn't set up yet
  | "already-linked" // someone else already said they added DMbot to this server
  | "not-installed" // DMbot isn't in that server yet
  | "offer-gone" // the hand-over offer ended, expired or was answered already
  | "confirm-again" // the delete confirmation ran out (10 minutes) or belongs elsewhere
  | "no-paid-plan" // the billing page needs a paid plan
  | "free-access" // free access: there's nothing to pay for
  | "slow-down" // too many tries from this address (the API limits sign-in, billing, delete)
  | "bad-link" // an emailed sign-in link that is wrong, used or ended (#1231)
  | "bad-speaker" // "whose backstory" is not a character of this campaign (#3022)
  | "bad-text" // a fix must be between 1 and 200 characters (#2858)
  | "same" // a fix that is what the line already says (#2858)
  | "not-yours" // only the speaker or the DM may fix a line (#2858)
  | "not-recorded" // the speaker has stopped being recorded, so the line can't be changed (#2858)
  | "line-changed" // the line was changed by someone else since the page was read (#2858)
  | "line-gone" // the line is gone (#2858)
  | "not-written" // DMbot could not save the change (#2858)
  | "not-available" // fixing lines is not on right now (#2858)
  | "fix-open" // this line already has a fix waiting for the DM (#2858)
  | "fix-many" // the person already has three fixes waiting for the DM (#2858)
  | "no-dm-screen" // the campaign has no DM screen to send a fix to (#2858)
  | "fix-queue-full" // too many fixes are waiting in this campaign (#2858)
  | "fix-bad-choice" // a fix choice the bot does not know (#2858)
  | "player-stopped" // the speaker has stopped being recorded (#2858)
  | "secret" // the change would reveal a secret, so it can't be made (#2858)
  | "bad-document-link" // a document link the bot can't read (#2843); its own words, not the character link's
  | "not-ready" // the API has no move codes yet (#1231)
  | "no-email" // no payment email is stored yet, so a move code has nowhere to go (#1246)
  | "needs-approval" // "Make the audio again" on a text that is no longer approved (#2090)
  | "too-soon" // the account moved less than 30 days ago (#1246)
  | "read-too-soon" // a DM asked for the sheets to be read again less than a minute ago (#2816)
  | "email-failed" // the move code could not be emailed just now (#1246)
  | "not-paying" // a support ticket needs an account with a plan, Try It too (#1340, #1435)
  | "one-waiting" // a free account already has a question waiting (#1435)
  | "daily-limit" // a free account sent 3 questions in the last day (#1435)
  | "not-human" // the person check wasn't passed or wasn't there (#1340)
  | "ticket-empty" // the subject or the message was empty (#1340)
  | "ticket-too-long" // the message is over 4,000 letters (#1340)
  | "subject-too-long" // the subject is over 120 letters (#1340)
  | "not-found" // a recap that isn't there, or isn't yours to see (#1386)
  | "not-ending" // Renew when the plan was not cancelled, or has already run out (#2165)
  | "use-billing-page" // the company will not undo the cancellation from here: renew on its page (#2165)
  | "in-use" // another account already uses that address (#2349)
  | "bad-email" // an address that is not an email address (#2349)
  | "bad-name" // a name that is empty or has a letter DMbot can't keep (#2295)
  | "bad-kind" // a kind the campaign doesn't have (#2295)
  | "bad-player" // a Discord ID that is not an ID (#2985)
  | "bot-player" // that ID is a bot, which cannot play a character (#2985)
  | "unknown-id" // Discord does not know that ID (#3004)
  | "lookup-failed" // Discord could not be asked: nothing was linked (#3004)
  | "name-exists" // another name already goes by that (#2295)
  | "met-waiting" // the name is still waiting in the name check (#4084)
  | "needs-confirm" // a removal sent without its confirmation (#2295)
  | "bad-page" // a page of the Names list that isn't there any more (#2295)
  | "no-tries" // no Try again left, so no rewrite (#2114)
  | "sort-failed" // DMbot could not sort the note into points (#2114)
  | "not-editable" // the recap was posted, dropped or is being made, so it can't change (#1386)
  | "bad-text" // the recap text is empty or too long (#1386)
  | "bad-cues" // the recap text has cues that are wrong; `cueProblems` says where (#2084)
  | "fixed-lines" // the opening or closing line of a recap was edited; they are DMbot's (#2630)
  | "already-included" // the plan already has narrated recaps (#1390)
  | "already-subscribed" // the add-on is already bought (#1390)
  | "audio-off" // narration isn't switched on, so nothing would make it (#2183)
  | "audio-unavailable" // the narration can't be made here, or this month's are used up (#2419)
  | "not-in-plan" // the narration can't be turned on: the plan doesn't have it (#1468)
  | "bad-choice" // not one of the three recap choices (#1468)
  | "too-big" // a transcript too long to show or save as one file (#1512)
  | "too-many-lines" // a file has more lines than one import takes (#2107)
  | "musts-full" // the recap must-haves list already has 40 lines (#3329)
  | "musts-empty" // a must-haves line that is empty (#3329)
  | "musts-too-long" // a must-haves line is over 300 characters (#3346)
  | "too-many-speakers" // a file has more different names than one import takes (#2107)
  | "try-it-campaign" // importing is not part of Try It (#2107)
  | "too-many-files" // more than 20 files in one import (#2107)
  | "bad-files" // the files could not be read as sent (#2107)
  | "bad-mapping" // the speaker choices don't fit the files (#2107)
  | "bad-date" // a session's date is not a date (#2107)
  | "future-date" // a session's date is a day that has not happened yet (#3491)
  | "no-lines-kept" // every line of a file would be dropped (#2107)
  | "not-posted" // only a posted or approved recap can have a public link (#2118, #2119)
  | "bad-action" // not one of on, off or new (#2118)
  | "bad-setting" // a campaign setting the site does not change (#2484)
  | "bad-value" // a choice Discord does not offer for it (#2484)
  | "plan-holder" // the game master whose plan runs the campaign cannot be removed (#2768)
  | "too-many-masters" // the campaign already has the most game masters (#2768)
  | "unknown-person" // not someone DMbot can offer as a game master (#2768)
  | "bad-answer" // the Plot check's answer was not one it takes (#2122)
  | "plot-open" // Approve waits for the Plot check's open questions (#2122)
  | "not-yet" // a draft is opened as it is only after 3 days of waiting (#2305)
  | "changed" // the draft was revised since the page showed it (#2305)
  | "bad-hash" // the page sent no fingerprint of the words (#2305)
  | "ended" // a hand-over offer that has ended (#2534)
  | "owner-offer" // the person is the campaign's own owner (#2534)
  | "bad-server" // a server DMbot can't run the campaign on (#2534)
  | "session-running" // a session is running, so the campaign can't be deleted (#2555)
  | "name-mismatch" // the typed name isn't the campaign's (#2555)
  | "no-backup" // a Try It campaign has no backup (#2555)
  | "backup-failed" // the copy could not be made, or was not ready in time (#2751)
  | "nothing-to-delete" // the person has no lines of theirs in that server to delete (#2769)
  | "backup-too-many-files" // more transcripts files than one backup carries (#2772)
  | "backup-part" // one file of a backup did not come through, so the set is not complete (#2772)
  | "backup-unfinished" // a copy that can never be a whole backup (its main file already taken, or files missing)
  | "account-in-use" // the Discord account in use now can't be removed (#4473)
  | "last-account" // the only Discord account on a DMbot account can't be removed (#2534)
  | "not-a-backup" // the file is not a DMbot backup (#2745)
  | "too-many-parts" // the copy asks for more transcripts files than the restore takes (#2745)
  | "bad-part" // a transcripts file that is not one of the copy's (#2745)
  | "files-missing" // transcripts files are still to come (#2745)
  | "not-receiving" // the copy has already gone to DMbot (#2745)
  | "restore-plan" // the plan has no loading of copies, or no free campaign slot (#2745)
  | "too-slow" // a file took too long to arrive (#2745)
  | "restore-working" // DMbot has started the restore, so it can't be taken back (#2745)
  | "server"; // anything else

/** A backup loaded from the website (#2745; core web/restores.py). The shared progress shape, plus what the page
 * needs: the copy's own name (from the file the person picked), how many transcripts files it asked for and has,
 * and, once it has ended, the campaign it made and how many lines were left out for people who had deleted theirs. */
export interface RestoreStatus extends JobProgress {
  id: string;
  name: string;
  /** The restore swaps one of the person's own campaigns for the copy. */
  replacing: boolean;
  /** The campaign it replaces (its address), so the page can name it after a reload. */
  replaceRef: string | null;
  partsWanted: number;
  partsReceived: number;
  /** The person chose to restore without the transcripts files. */
  withoutParts: boolean;
  /** The new (or replaced) campaign's address, once it is made. */
  campaign: string | null;
  leftOut: number;
  /** Unix seconds the staged copy is deleted if nothing happened. */
  expiresAt: number;
}

/** How the page asks for a copy being made on DMbot's side (#2751): first after 1.5 s, then slower, to 10 s. */
export const BACKUP_POLL_MS = 1500;
export const BACKUP_POLL_MAX_MS = 10_000;
export const BACKUP_GIVE_UP_MS = 16 * 60_000;
/** One file that has not arrived in this long is a download that is stuck (DMbot keeps the copy 15 minutes). */
export const BACKUP_FILE_TIMEOUT_MS = 3 * 60_000;
/** What a failed copy's `reason` means to the page (core web/campaign_backup.py REASONS). */
export const backupReasons: Record<string, ApiErrorKind> = {
  plan: "no-backup",
  too_big: "too-big",
  too_many_files: "backup-too-many-files",
  not_allowed: "not-allowed",
  not_found: "not-found",
};

/** One file of a downloaded backup, with the name Discord's own backup gives it (#2772). */
export interface BackupFile {
  name: string;
  blob: Blob;
}
/** A backup as a set: the main file first, then its transcripts files in order. Keep them together. */
export interface BackupSet {
  files: BackupFile[];
}
/** A name safe to save under: letters, digits, dots, dashes and underscores. */
export const safeBackupName = (name: string, fallback: string): string => name.replace(/[^A-Za-z0-9._#-]+/g, "-").slice(0, 160) || fallback;

export class ApiError extends Error {
  /** The words the server gave with a refusal, when it gave some (#3275): shown as they are. */
  note?: string;
  /** The reason a typed name was refused: `empty`, `bar`, `unreadable`, `too long`, `too many words`, `link`, `secret`, `two` or `cant-check` (#4865). */
  reason?: string;
  constructor(
    readonly kind: ApiErrorKind,
    readonly cueProblems: CueProblem[] = [],
  ) {
    super(kind);
    this.name = "ApiError";
  }
}

export interface AccountApi {
  /** Who is signed in, or null when nobody is. */
  me(): Promise<Me | null>;
  /** Where the "Sign in with Discord" button goes. */
  signInUrl(): string;
  signOut(): Promise<void>;
  /** End every sign-in this person has, this one too (#1163). */
  signOutEverywhere(): Promise<void>;
  /** Start the free Try It plan (no card). */
  startTryIt(): Promise<void>;
  /** The payment company's checkout page for a paid plan. */
  checkoutUrl(plan: PlanId): Promise<string>;
  /** The payment company's page to change plan, fix a payment or stop. */
  billingPortalUrl(flow?: "plans"): Promise<string>;
  /** Renew (#2165): undo a cancellation that has not taken effect. The plan renews on its date as before. */
  renewPlan?(): Promise<void>;
  /** The payment company's page to add narrated recaps (#1390). Missing from an API older than #1389. */
  recapAudioUrl?(): Promise<string>;
  /** The payment company's page to buy more hours for this month (a paid, working plan). */
  extraHoursUrl(): Promise<string>;
  /** The file for "Download my data": the person's own data as JSON (#1150). Fetched from the
   * page, so a refusal (once a minute, or signed out) can be said in words. */
  downloadExport(): Promise<Blob>;
  /** Email a one-use sign-in link if the address has an account (#1231). It always resolves
   * the same way, so the page can't tell anyone whether an address has an account. */
  emailSignInRequest?(email: string): Promise<void>;
  /** Use the token from an emailed link: signs this browser in (#1231). */
  emailSignInUse?(token: string): Promise<void>;
  /** Email a move code to the payment email (paid plans, #1231). */
  getMoveCode?(): Promise<void>;
  /** The owner hands a campaign over by email (#2534; core #2532). Always answers the same, whatever the
   * address is: the page never learns whether it has an account or a plan. */
  offerHandover?(ref: string, email: string): Promise<void>;
  /** Take the open offer back. */
  takeBackHandover?(ref: string): Promise<void>;
  /** Delete a campaign for good, with its name typed to confirm (#2555; core #2554). `channelsLeft` is true
   * when DMbot couldn't reach the server, so its Discord channels stay. Only the plan holder may. */
  deleteCampaign?(ref: string, name: string): Promise<{ channelsLeft: boolean }>;
  /** Load a backup (#2745; core web/restores.py): the copy's file goes to DMbot, which applies it after checking the
   * plan, the free slot and the rights again. `replaceRef` swaps one of the person's own campaigns for it; none
   * makes a new one. Answers the copy's own name and how many transcripts files it asks for. A restore of theirs
   * that is still on its way refuses with `slow-down`: `restoreStatus(serverId)` finds it. Missing from an older API. */
  restoreStage?(
    serverId: string,
    file: Blob,
    replaceRef?: string,
  ): Promise<{ id: string; name: string; partsWanted: number }>;
  /** One transcripts file of a staged copy (1 to the count it asked for); the same number again replaces it. */
  restorePart?(serverId: string, id: string, number: number, file: Blob): Promise<void>;
  /** Send the staged copy to DMbot, with every transcripts file in, or without any (`without`). */
  restoreGo?(serverId: string, id: string, without: boolean): Promise<void>;
  /** Where the person's restore stands; with no id, their latest in that server. Null when there is none. */
  restoreStatus?(serverId: string, id?: string): Promise<RestoreStatus | null>;
  /** Take a staged copy back before DMbot starts it, or clear one that has ended. */
  restoreCancel?(serverId: string, id: string): Promise<void>;
  /** The whole campaign as a backup file, offered on the campaign's page and before Delete (anyone in the server; not Try It). DMbot builds it
   * from its database (#2554): asked for with a POST, polled in the shared progress shape (`onProgress` hears each
   * answer: stage, how long, last moved), then fetched once. Refusals: `no-backup` (the plan has no copies),
   * `too-big`, `not-allowed`, `not-found`, `too-soon`, `backup-too-many-files` (more transcripts files than one
   * backup carries), `backup-part` (one of its files did not come through, so the set is not complete) and
   * `backup-failed` (it could not be made, or took longer than the 15 minutes it is kept). The answer is the
   * main file and every transcripts file, the same set Discord's `/dmbot backup` sends (#2772); `onFile` hears
   * how many are fetched ("2 of 7"). */
  campaignBackup?(
    ref: string,
    onProgress?: (progress: JobProgress) => void,
    onFile?: (done: number, total: number) => void,
  ): Promise<BackupSet>;
  /** The hand-over accept page (#2534; core #2532). The token is sent in the body, never in an address. */
  handoverLook?(token: string): Promise<HandoverLook>;
  /** `{moving: true}` (HTTP 202) when the campaign has to move to another server first: the bot does it within
   * about a minute (#2550). */
  handoverAccept?(token: string, serverId: string): Promise<{ campaignRef: string } | { moving: true }>;
  handoverDecline?(token: string): Promise<void>;
  /** Where "Add a Discord account" goes: Discord's own sign-in, then back to My Account with a result (#2534). */
  addDiscordUrl?(): string;
  /** Take one Discord account off this DMbot account; never the last (#2534). */
  removeDiscordAccount?(key: string): Promise<void>;
  /** The email DMbot uses for this person (recap emails, #2349): only their own, never logged.
   * Missing from an API older than that. */
  myEmail?(): Promise<MyEmail>;
  /** Ask to change it: a confirmation link goes to the new address and nothing changes until it is
   * opened. Not for a payment email, which is changed with the payment company. */
  changeEmail?(address: string): Promise<{ pending: string | null }>;
  /** Open the emailed link's code (`#email-confirm=...`): changes the email, but only for the same
   * signed-in account that asked. A wrong, used or ended code is `bad-link`. */
  confirmEmail?(token: string): Promise<void>;
  /** Stop a change that is waiting for its link, so a typo can be cancelled. */
  cancelEmailChange?(): Promise<void>;
  /** Send a private ticket to the DMbot team (paid plans, #1340). Missing from an API older
   * than that. `turnstile` is Cloudflare's token, or "" when the site has no key. */
  sendSupport?(ticket: SupportTicket): Promise<SupportReceipt>;
  /** The DM's recent session recaps, newest first (#1386). Missing from an API older than that. */
  recaps?(): Promise<Recap[]>;
  /** The same list with each campaign's recaps used this month (#1444). The page prefers it;
   * `thisMonth` is empty from an API older than #1428. */
  recapList?(): Promise<{ recaps: Recap[]; thisMonth: RecapMonth[] }>;
  /** A campaign's past sessions with what each one's recap is (DMs only; #2608). */
  pastSessions?(campaignRef: string): Promise<PastSessions>;
  /** A campaign's sessions that have notes, for its game masters only (#3027). Missing from an older API. */
  sessionNotesList?(campaignRef: string): Promise<SessionNotesList>;
  /** One session's numbered notes, `at` in Unix seconds (#3027). Missing from an older API. */
  sessionNotes?(campaignRef: string, at: number): Promise<SessionNotes>;
  /** The kept pictures of a campaign, three at a time, newest first (#3275). Missing from an older API. */
  pictures?(campaignRef: string, filter: PictureFilter): Promise<PictureList>;
  /** One picture's action (#3275): a refusal throws an ApiError whose `note` says why; a 202 answers "waiting". */
  pictureAction?(campaignRef: string, code: string, action: PictureAction): Promise<PictureActionResult>;
  /** How a waiting picture action stands (#3355): only the person who asked is answered. */
  pictureActionLook?(campaignRef: string, id: string | number): Promise<PictureActionLook>;
  /** The after-session report for one session (DMs only; #2661), `at` in Unix seconds. Missing from an
   * API older than the report. */
  sessionReport?(campaignRef: string, at: number): Promise<SessionReport>;
  /** Start making the report (`state` was `none` or `failed`); the report comes back as it stands. */
  makeSessionReport?(campaignRef: string, at: number): Promise<SessionReport>;
  /** One answer to one item, queued for the bot like #2638's; resolves once it is saved. `undo` puts the
   * item back to open. A refusal is an `ApiError` (`gone`, `cannot-write`, `queue-full`). */
  answerReport?(campaignRef: string, at: number, id: string, action: ReportAction | "undo"): Promise<void>;
  /** Save who was in one scene before the recap is approved (DM only; #2577): the whole new list, 0 to 12
   * names, each one of the recap's `characters`. Refusals: `not-found`, `stale`, `not-allowed`,
   * `bad-present`. */
  setBeatPresent?(recapRef: string, n: number, present: string[]): Promise<RecapBeat>;
  /** "📝 More names" on the Questions page (#5081, core #5055 B): queued for the bot, a DM only, one press makes at most 300
   * names to check. Resolves with the names now waiting and the names still behind the button. `onLook` hears how far it is (counts only,
   * `{done, total}` with no stage: core's names-more answer sends no more). A refusal is an `ApiError` (`not-found`, `too-soon`). Missing from an older API. */
  moreNames?(campaignRef: string, onLook?: (progress: { done: number; total: number } | null) => void): Promise<{ made: number; left: number }>;
  /** What the name pass fixed in this recap's session (DMs only; #2645). Missing from an older API. */
  namesFixed?(recapRef: string): Promise<NamesFixed>;
  /** Undo one fix, queued for the bot like the DM screen's Undo; resolves with how many lines were put back.
   * A refusal is an `ApiError` (`gone`, `not-allowed`, `cannot-write`, `queue-full`). */
  /** `onLook` hears the shared progress of the wait each time the page looks (#3355); null before the server sends it. */
  undoNameFix?(recapRef: string, id: string, onLook?: (progress: JobProgress | null) => void): Promise<{ putBack: number }>;
  /** Make a recap for a session, or make it again (`POST /me/recaps/{ref}/again`, #2608); `replace` after
   * the DM said yes to "This session already has a recap". The recap comes back, queued. */
  makeRecap?(recapRef: string, replace: boolean): Promise<Recap>;
  /** Add a recap someone wrote (#2609); the recap comes back with `writtenBy` set. */
  addRecap?(campaignRef: string, input: AddRecapInput): Promise<Recap>;
  recap?(ref: string): Promise<Recap>;
  /** Save the DM's edit of the recap text and its housekeeping bullets. */
  saveRecap?(
    ref: string,
    summary: string,
    housekeeping: string[],
  ): Promise<Recap>;
  /** Approve the text and pick what to make: voice-over, music, both or text only (#2083). The
   * API checks the cues again and refuses with `bad-cues`; any choice but text queues audio. */
  /** `post`: approve the text-only choice and hand it to the bot to post, in one call (#2419). An
   * older API ignores it and leaves the recap approved and not posted. */
  approveRecap?(ref: string, choice: ApproveChoice, options?: { post?: boolean }): Promise<Recap>;
  /** "Use this draft as it is" for a recap unchecked for 3 days (#2297, #2305): it then goes on as
   * a finished draft for the DM to edit and approve as usual. Missing from an older API. */
  approveUnchecked?(ref: string, textHash: string): Promise<Recap>;
  /** Short-lived addresses of the recap's audio (#1418). Empty when there is none to play. */
  recapAudioLinks?(ref: string): Promise<RecapAudioLinks>;
  /** The DM's three recap choices for a campaign, and whether the narration may be offered
   * (#1468). `campaignRef` is `<server>.<campaign>`. Missing from an API older than that. */
  recapChoices?(campaignRef: string): Promise<RecapChoices>;
  /** Change one of them; answers all three as they are now. */
  setRecapChoice?(
    campaignRef: string,
    which: RecapChoice,
    on: boolean,
  ): Promise<RecapChoices>;
  /** One page of a campaign's names, searched, filtered and sorted (#2295). `ref` is
   * `<server>.<campaign>`. Missing from an API older than that. */
  allNames?(ref: string, query: NamesQuery): Promise<NamesPage>;
  /** The sessions and lore a name can be found in, for the Names page's Partial campaign filter (#3675). */
  nameSources?(ref: string): Promise<NameSource[]>;
  /** What DMbot added by itself after one lore upload or one import (#3879; core #3887). A DM or game master only. */
  uploadNotice?(ref: string, source: { kind: "lore" | "import"; id: string }): Promise<UploadNotice>;
  /** Undo this upload (#3879): queued for the bot, which takes back the upload's own changes newest first; resolves with what was
   * taken back once it is done. Refusals: "too-late" (past 7 days), "already" (done once), "not-allowed". */
  undoUpload?(ref: string, source: { kind: "lore" | "import"; id: string }, onLook?: (progress: JobProgress | null) => void): Promise<UploadUndo>;
  /** The "Does Claude still have it?" questions waiting for the DM (#4122), oldest first; a DM of the campaign only. */
  handOverQuestions?(ref: string): Promise<HandOverQuestion[]>;
  /** One answer: `no` (not any more), `both`, or `undo` (with `undoes`, the id of the `no` to take back): queued for the bot and polled;
   * rejects `gone`, `not-allowed`, `too-late`, `changed`, or `server`, with the bot's word in `note`. */
  answerHandOver?(ref: string, question: Pick<HandOverQuestion, "olderTie" | "newerTie">, answer: "no" | "both" | "undo", undoes?: string, onLook?: (look: WaitingLook) => void): Promise<HandOverAnswered>;
  /** The lineage and class questions waiting for the DM (#3946); a DM of the campaign only (anyone else gets `not-found`). */
  traitOffers?(ref: string): Promise<TraitOffer[]>;
  /** Yes (`keep`) or No (`never`) to one of them: queued for the bot, which applies it as the DM; resolves with the change's number
   * when there is one. Rejects `gone` when it was answered meanwhile. `onLook` hears the wait each time the page looks. */
  answerTrait?(ref: string, offer: Pick<TraitOffer, "entity" | "kind" | "key">, how: "keep" | "never", onLook?: (look: WaitingLook) => void): Promise<{ batch?: number }>;
  /** The 🤫 Known or secret? questions (#4598): DM only, one at a time on the Questions page; the door answers anyone else with nothing. */
  secretQuestions?(ref: string): Promise<SecretQuestion[]>;
  /** Keep (changes nothing) or make (one change, one Undo) for a question; Undo takes back a make by its `batch` (#4598). */
  answerSecret?(ref: string, change: { action: "keep" | "make"; question: string } | { action: "undo"; batch: number }): Promise<{ batch: number | null }>;
  /** A player character's stretches in the party (#4778 a2): DM only; the door answers anyone else with nothing. */
  partyRecord?(ref: string): Promise<PartyRecordCharacter[]>;
  /** "Has left the party" with why (#4778 a2); Undo by its change number. */
  partyLeave?(ref: string, character: string, why: "left" | "retired" | "died" | "away"): Promise<{ batch: number | null }>;
  /** "Back in the party" (#4778 a2): `asked` says what DMbot asks next, and `batch` is for Undo when it asks "what they know". */
  partyBack?(ref: string, character: string): Promise<{ batch: number | null; asked: "back" | "join" | "none" | null }>;
  partyUndo?(ref: string, batch: number): Promise<void>;
  /** Who is behind the rest of the party on one entry, party order, at most four (#4793): `more` is how many were left out. DM only. */
  catchUpChoices?(ref: string, entry: string): Promise<{ choices: CatchUpChoice[]; more: number }>;
  /** Catch one member up on an entry (#4793): `told` is how many things, `batch` is the change for Undo (use `partyUndo`). */
  catchUp?(ref: string, member: string, entry: string): Promise<{ batch: number | null; told: number | null }>;
  /** The join questions waiting for the DM (#4778 part b): DM only; the door answers anyone else with nothing. */
  joinQuestions?(ref: string): Promise<JoinGroup[]>;
  /** The look-alike groups of a campaign (#5259, DM only). Missing from an older API. */
  lookAlikes?(ref: string): Promise<LookAlikes>;
  /** Merge the ticked names into `keep` as one change; `apart` are the unticked ones, remembered as not the same. Queued for the bot. Resolves
   * with the batch for Undo and Discord's extra line when a secret name was joined. `onLook` hears the wait's progress. */
  mergeLookAlikes?(ref: string, body: { keep: string; others: string[]; apart: string[] }, onLook?: (progress: JobProgress | null) => void): Promise<{ batch: number | null; secret: string | null }>;
  /** "None are the same" for every pair of the group's names; remembered. */
  lookAlikesApart?(ref: string, ids: string[]): Promise<void>;
  /** Take a whole merge back by its batch. Refusals: `undo-late`, `changed`. */
  undoLookAlikes?(ref: string, batch: number): Promise<void>;
  /** The "Did they mean…?" questions waiting for the DM, oldest first (#4857). */
  heardQuestions?(ref: string): Promise<HeardQuestions>;
  /** Keep the name the bot picked (`index` as Discord's list gives it); resolves with the code the bot saved (#4857). */
  heardPick?(ref: string, question: string, index: number): Promise<{ code: string | null }>;
  /** Keep the word as heard; resolves with the code the bot saved (#4857). */
  heardKeep?(ref: string, question: string): Promise<{ code: string | null }>;
  /** A name typed for a waiting question ("Type it…", #4865); resolves with the code the bot saved (`fixed-new`). */
  heardType?(ref: string, question: string, name: string): Promise<{ code: string | null }>;
  /** The "Let me choose" choices of a join question (#4891). */
  joinChoices?(ref: string, group: string): Promise<JoinChoices>;
  /** Asks the bot to work the choices out; resolves when they are kept. */
  askJoinChoices?(ref: string, group: string): Promise<void>;
  /** One pick: a session (by its time) or a story thread (by its id); resolves with what it gave and its Undo batch (#4891). */
  joinChoose?(ref: string, group: string, pick: { session: number } | { thread: string }): Promise<JoinChoose>;
  /** "Only what everyone knows" or "What the party knows" for one message, or Undo of the latter by its change number. `given` is how
   * many things the party gave (null when nothing was copied). */
  answerJoin?(
    ref: string,
    change: { action: "everyone" | "party"; group: string } | { action: "undo"; batch: number },
  ): Promise<{ batch: number | null; given: number | null }>;
  /** The "Still in the party?" questions waiting for the DM (#4895): DM only; the door answers anyone else with nothing. */
  leaveQuestions?(ref: string): Promise<LeaveGroup[]>;
  /** What the characters learned, waiting to be kept (#3863 step 2): DM only; the page asks the bot first, then reads the list. */
  revealQuestions?(ref: string): Promise<RevealProposal[]>;
  /** Keep one proposal, or Not this one (#3863 step 2). `batch` is the change for Undo through answerJoin's undo; null when it changed nothing. */
  answerReveal?(ref: string, change: { id: string; answer: "keep" | "not" }): Promise<{ batch: number | null }>;
  /** "Left the party" or "Still in the party" for one character (#4895): `batch` is the change for Undo (use `answerJoin`'s undo). */
  answerLeave?(ref: string, change: { character: string; answer: "left" | "stays" }): Promise<{ batch: number | null }>;
  /** The deeds the party did, waiting to be recorded (#3591): DM only; the door answers anyone else with nothing. */
  deedQuestions?(ref: string): Promise<DeedQuestions>;
  /** Record or Not this one, or take a recorded one back (#3591): `batch` is null when nothing changed. */
  answerDeed?(ref: string, change: DeedChange): Promise<{ batch: number | null }>;
  /** The clean-up page's read (#3740): the groups not linked to a player character. A DM or game master only. */
  graphCleanup?(ref: string): Promise<CleanupView>;
  /** "Where was it said?" for one clean-up entry (#3767; core GET `.../web/cleanup/{id}/places`): the same places `NamePlaces` draws. A DM or game master only. */
  cleanupPlaces?(ref: string, id: string): Promise<{ places: NamePlace[]; morePlaces: number; origins?: NameOrigin[] }>;
  /** DMbot's own matches the DM has not answered (#3602; DM only: anyone else gets `not-allowed`). Missing from
   * an API older than that. */
  nameMatches?(ref: string): Promise<MatchRow[]>;
  /** "Met but not named" (#4084): the creatures and people the party met that nobody named. A DM only. */
  metList?(ref: string): Promise<MetItem[]>;
  /** Queues one answer and waits for the bot. Refusals: `name-exists`, `met-waiting`, `gone`, `bad-name`, `bad-target`. */
  answerMet?(ref: string, id: string, answer: MetAnswer, onLook?: (look: WaitingLook) => void): Promise<void>;
  /** "Private scenes" (#4102): the DM's list. A DM only. */
  privateScenes?(ref: string): Promise<PrivateScene[]>;
  /** A place's land, climate and ruler (#4287), for a DM only: its rows and the campaign's groups for the ruler menu. */
  placeWorld?(ref: string, placeId: string): Promise<PlaceWorld>;
  /** What the table may be told of a place's land, climate and ruler (#4311), for any member: only confirmed, shown rows the caller may know. */
  placeWorldTable?(ref: string, placeId: string): Promise<PlaceWorldTable>;
  /** "Not private": DMbot never counts this scene again. Resolves with the two names; refuses `gone` when it was already marked. */
  notPrivateScene?(ref: string, id: string): Promise<{ first: string; second: string }>;
  /** "Yes, that's right" or the Undo of one of them: queued for the bot, which applies it as the DM; resolves when
   * it is done, rejects with the bot's reason. `onLook` hears the wait each time the page looks (#2564). */
  answerMatch?(ref: string, batch: string, answer: "confirm" | "undo", onLook?: (look: WaitingLook) => void): Promise<void>;
  /** Names by meaning, for "ice goddess" or "friend of Brannoc" (#2733). The words go in a POST body, never the
   * address (a query string is written to logs). Missing from an API older than that. */
  smartNames?(ref: string, words: string): Promise<SmartNamesAnswer>;
  /** One change to one name (DMs only); the same action as the name card in Discord. */
  /** One campaign's page (#2416). Missing from an API older than that. */
  campaignPage?(campaignRef: string): Promise<CampaignPage>;
  /** Notes that this person opened the campaign's pages, for the account page's order (#5037): a time only, once a minute at most. */
  visitCampaign?(campaignRef: string): Promise<void>;
  /** Upload lore (#3022; core web/lore.py): DMbot reads the words and offers the names and connections for the DM to
   * check. Answers where it stands. Refusals: `needs-confirm` (the right-to-use box was not ticked), `slow-down` (one is
   * already open: `loreRead(ref)` finds it), `too-soon` (five an hour), `bad-text`, `ticket-too-long`, `bad-speaker`,
   * `not-allowed`, `not-found` while the server switch is off. Missing from an older API. */
  loreAdd?(campaignRef: string, input: LoreInput): Promise<LoreUpload>;
  /** The campaign's house-rules file (#2985; core web/house_file.py): whether one is connected, the site it is on, and
   * the newest request (or the one `id` names). DM only: `not-allowed` for anyone else, `not-found` while the server
   * switch is off. Missing from an older API. */
  houseFile?(campaignRef: string, id?: string): Promise<HouseFileState>;
  /** Queue a request about the file: connect or change it, stop using it, compare now, or upload text once. Answers the
   * state with that request. Refusals: `slow-down` (one is already open: `houseFile(ref)` finds it), `too-soon` (ten an
   * hour), `bad-text`, `ticket-too-long`, `not-allowed`, `not-found` while the server switch is off. */
  houseFileAdd?(campaignRef: string, input: HouseFileInput): Promise<HouseFileState>;
  /** The campaign's recap style (#2985; core web/recap_style.py): the DM's own example recaps and standing notes, and
   * whether DMbot's own examples are in use. DM only. */
  recapStyle?(campaignRef: string): Promise<RecapStyle>;
  /** Queue one change to the recap style for the bot; answers the id to look at with `recapStyleAction`. Refusals:
   * `bad-action`, `bad-choice` (nothing, too many words, or a bad id), `ticket-too-long`, `too-soon`, `not-allowed`,
   * `not-found` while the server switch is off. */
  changeRecapStyle?(campaignRef: string, action: RecapStyleChange["action"], arg?: string): Promise<{ id: string }>;
  /** Where a queued change stands: state, error word, times; never its words. */
  recapStyleAction?(campaignRef: string, id: string): Promise<RecapStyleAction>;
  /** The campaign's speakers without Discord, for its game masters (#3305). */
  campaignSpeakers?(campaignRef: string): Promise<CampaignSpeaker[]>;
  /** Ask the bot to remove one speaker's lines from this campaign; the id to follow it with (#3305 PR 2). */
  removeSpeaker?(campaignRef: string, speaker: string): Promise<{ id: string }>;
  /** Where that removal stands. */
  speakerRemoval?(campaignRef: string, id: string): Promise<SpeakerRemoval>;
  /** Save the whole must-haves list, in the order shown (#3329); an empty list is the same as the defaults. Followed with `recapStyleAction`. */
  saveRecapMusts?(campaignRef: string, lines: string[]): Promise<{ id: string }>;
  /** Back to DMbot's own list of must-haves (#3329). Followed with `recapStyleAction`. */
  recapMustsDefaults?(campaignRef: string): Promise<{ id: string }>;
  /** One upload's progress, or with no id the newest of the last day; null when there is none. */
  /** The calls DMbot made to the AI in one lore upload or import since `after` (Unix seconds; the calls still
   * waiting are always included), for a campaign's game masters only (#3710). Missing from an older API. */
  aiFeed?(ref: string, kind: "lore" | "import", job: string, after: number): Promise<AiFeedRead>;
  loreRead?(campaignRef: string, id?: string): Promise<LoreUpload | null>;
  /** Say a connection in words (#5293, behind CONNECTION_SAID_LIVE): the DM's words about two names are queued (`answer`), read by the
   * bot, and polled with `saidRead`; `saidUse` writes the chosen ones and `saidUndo` takes them all back (both answer at once and are
   * polled the same way). `edit` is the id of the connection being corrected. Refusals: `bad-text`, `bad-choice`, `slow-down` (a read
   * of this campaign is running), `hour-full`, `not-found`. */
  /** The Shared story adventure's calls (#3694), in a file of their own that loads only when the Upload lore page opens "Your adventure": the
   * method names are not in this first download. Missing from a pretend API without them. */
  adventureApi?(): Promise<AdventureApi>;
  saidSend?(campaignRef: string, input: { a: string; b: string; text: string; edit?: string }): Promise<{ answer: string }>;
  saidRead?(campaignRef: string, answer: string): Promise<ConnectionSaidRead>;
  saidUse?(campaignRef: string, answer: string, use: ConnectionSaidUse): Promise<void>;
  saidUndo?(campaignRef: string, answer: string): Promise<void>;
  /** The small counts read the page asks twice a second while an upload or import runs and its tab is visible (#3534 part 3, behind WAIT_COUNTS_LIVE). Rejects when the job is gone or the person is not its DM. */
  waitCounts?(campaignRef: string, kind: "lore" | "import", id: string): Promise<WaitCountsLore | WaitCountsImport>;
  /** A lore PDF (#4762, behind LORE_PDF_LIVE): what is waiting (`none` when nothing is), sending one (the file itself; a new one
   * replaces the old), asking DMbot to count its pages and pictures (no AI; `onLook` hears the wait), the DM's yes (the same
   * upload as any lore, polled with `loreRead`) and "Never mind". Refusals: `bad-file`, `uploads-off`, `slow-down` (one is
   * already being read, or a read is open), `not-counted`, `needs-confirm`, `not-found` (nothing waiting, or another file than
   * the one shown), `too-soon`, `bad-speaker`, `not-allowed`. */
  lorePdf?(campaignRef: string): Promise<LorePdf>;
  lorePdfSend?(campaignRef: string, file: Blob): Promise<LorePdf>;
  lorePdfCount?(campaignRef: string, onLook?: (progress: JobProgress | null) => void): Promise<LorePdf>;
  lorePdfGo?(campaignRef: string, input: LorePdfGo): Promise<LoreUpload>;
  lorePdfDrop?(campaignRef: string): Promise<void>;
  /** One NPC's page. `campaignRef` is `<server>.<campaign>`, `entry` the NPC's id (#2266). */
  npcPage?(campaignRef: string, entry: string): Promise<NpcPage>;
  /** Save my private note on an NPC; an empty note clears it. */
  saveNpcNote?(campaignRef: string, entry: string, body: string): Promise<void>;
  /** All of my notes in a campaign, including those on names no longer listed. */
  myNpcNotes?(campaignRef: string): Promise<MyNpcNote[]>;
  /** Delete all of my notes in a campaign; how many there were. */
  deleteMyNpcNotes?(campaignRef: string): Promise<number>;
  changeName?(ref: string, id: string, change: NameChange): Promise<NameChanged>;
  /** The words DMbot stopped asking about (DM only; #3577). */
  campaignKindOffers?(ref: string): Promise<KindOffer[]>;
  /** Lift a Never or Not now: the words may be offered again after the next session. The bot applies it, so this waits for its answer. */
  liftKindOffer?(ref: string, words: string): Promise<void>;
  /** The spellings of places waiting for a yes or no (DM only; #3533, core migration 0354). */
  placeSpellings?(ref: string): Promise<PlaceSpelling[]>;
  /** Yes: the spelling becomes another name of the place. No: it is turned down and not offered again. The
   * bot applies it, so this waits for its answer like any name change. */
  answerPlaceSpelling?(ref: string, spelling: PlaceSpelling, yes: boolean): Promise<void>;
  /** Give a name to someone the story never named, join them into a name DMbot knows, or undo either (#2803).
   * `onLook` hears each time the bot's answer is read, for the wait panel. Missing from an API older than that. */
  /** The secret other names of a campaign and who holds or was told each (DM only; #3542). */
  toldPanel?(ref: string): Promise<ToldName[]>;
  nameThem?(ref: string, id: string, step: NameThemStep, onLook?: () => void): Promise<NameThemResult>;
  /** The Story Graph around a name (#2324, API #2323). Missing from an older API. */
  webGraph?(ref: string, query: WebQuery): Promise<WebGraph>;
  /** How many names that web would draw, asked before drawing so a big one can be warned about. */
  webSize?(ref: string, query: WebQuery): Promise<{ names: number }>;
  /** The Story Graph's version number only (#3294): it goes up with every change to the story, so the page makes a
   * full read only when it or the view has changed. Without it the page reads the graph at every turn. */
  webVersion?(ref: string): Promise<{ version: number }>;
  /** The Story Graph's overview: counts, names with no connection yet, groups (#2632). Missing from an API
   * older than that: then the page is the graph alone. */
  webOverview?(ref: string, query: { view?: WebView }): Promise<WebOverview>;
  /** The names to offer under "Find a name" in this view: only what the caller may see there, so a DM in
   * Players View is never offered a name the players don't know (#2989). Missing from an older API. */
  webFind?(ref: string, query: { q: string; view?: WebView }): Promise<{ id: string; name: string; kind: string }[]>;
  /** The short summary of a picked name (#3243). `peek` answers a spoiler gate for a player. Missing from an older API. */
  webNodeSummary?(ref: string, id: string, peek?: boolean): Promise<NodeSummary>;
  /** A road's or route place's condition (#4451): queued for the bot and waited for. `on` is "connection" or "place"; `words` only with "other". */
  roadCondition?(
    ref: string,
    change: { on: "connection" | "place"; id: string; value: "open" | "hard" | "closed" | "gone" | "none" | "other"; words?: string },
  ): Promise<{ batch: number | null }>;
  /** Marks a connection's condition as the DM has checked it (#4451). */
  keepRoadCondition?(ref: string, id: string): Promise<void>;
  /** Shows or hides a connection's condition from the players (#4451). */
  showRoadCondition?(ref: string, id: string, shown: boolean): Promise<void>;
  /** Takes back a route-length or condition change by its batch number (#4451): the route-length undo. */
  undoRouteLength?(ref: string, batch: number): Promise<void>;
  /** A route's stated length (#4392): the DM sets it, keeps DMbot's read, or undoes a change. `batch` is null for "Nothing changed". */
  changeRouteLength?(ref: string, change: RouteLengthChange): Promise<{ batch: number | null }>;
  /** 📅 Change when on a kept visit (#5408): queued for the bot and waited for. A refusal is an ApiError of kind "visit-when" whose `note` is the store's own sentence. */
  // Resolves with the change the bot made (one batch, with the mover's visits put in order again), for the page's ↩ Undo (#5515); null when nothing changed.
  changeVisitWhen?(ref: string, change: VisitWhenChange): Promise<{ batch: number | null }>;
  /** The DM's marks of the day, worded by core (#5420): none for anyone else or with no clock. */
  clockMarks?(ref: string): Promise<ClockMark[]>;
  /** The 📅 Calendar card (#5464): the campaign's calendar as plain lines worded by core, for a game master or a player. */
  calendarCard?(ref: string): Promise<string[]>;
  /** 📌 Mark today (#5420): queued for the bot and waited for. A refusal is an ApiError of kind "clock-mark" whose `note` is core's sentence. */
  setClockMark?(ref: string, words: string): Promise<void>;
  /** Take a mark away (#5420). */
  clearClockMark?(ref: string, cycle: ClockMark["cycle"]): Promise<void>;
  /** A character's lineage and class as the rules name them (#3925): DM only; a refused read draws nothing. */
  nodeTraits?(ref: string, node: string): Promise<NodeTrait[]>;
  /** The names a DM may look at the web as, player characters first; `q` narrows them (#2999). */
  webViewers?(ref: string, q: string): Promise<WebViewers>;
  /** "Add all" under a finished upload (#3222): queue the kinds ("all" or the kind keys); the answer is polled. */
  confirmKinds?(ref: string, upload: string, kinds: "all" | string[], source?: "upload" | "import"): Promise<{ answer: string }>;
  /** Undo an "Add all" answer (#3222): queued, then polled like the others. */
  confirmUndo?(ref: string, answer: string): Promise<{ answer: string }>;
  /** One look at an "Add all" or Undo answer (#3222). */
  confirmAnswer?(ref: string, answer: string): Promise<ConfirmAnswer>;
  /** Every question DMbot waits on, for each campaign the person is a game master of (#3438): counts by kind, written
   * by the bot (#3435). DM only; missing from an API older than that. */
  myQuestions?(): Promise<QuestionCounts>;
  /** The campaign's recaps that have names waiting to be checked, oldest first (#3438): ids, session times and
   * counts only. The Questions page opens each recap's own list. DM only; missing from an older API. */
  campaignNameChecks?(campaignRef: string): Promise<CampaignNameChecks>;
  /** Just the total, for the badge on the links (#3438); fails to no badge. */
  questionsTotal?(): Promise<{ total: number }>;
  /** What waits for the DM, and one answer to it (#2635, #2652). `answerWaiting` resolves with how many
   * connections a Keep all kept, when the API says. Missing from an API older than that. */
  webWaiting?(ref: string): Promise<Waiting>;
  /** `onLook` hears how the wait stands each time the page looks (#2921). */
  answerWaiting?(ref: string, answer: WaitingAnswer, onLook?: (look: WaitingLook) => void): Promise<{ kept?: number; batch?: number; shown?: number; held?: number; scene?: number; split?: number }>;
  /** What people believe, waiting for the DM, and one answer to it (#2412; DM only: anyone else gets
   * `not-found`). `answerReading` queues the answer for the bot and waits for it, telling `onLook` how the
   * wait stands each time it looks; it resolves with the answer's id and whether it can be undone. */
  webReadings?(ref: string): Promise<Readings>;
  answerReading?(
    ref: string,
    answer: ReadingAnswer,
    onLook?: (look: ReadingLook) => void,
  ): Promise<{ answerId: string; undoable: boolean }>;
    /** A player who agreed to the warning peeks behind the DM screen; the DM is told once (#2405). */
  webPeek?(ref: string): Promise<void>;
  /** A DM shows a name or a connection to the players (#2405). */
  webReveal?(ref: string, target: WebRevealTarget): Promise<void>;
/** Add, reword, mark secret or remove a connection. Resolves with the edge as it now stands, or
   * `{ removed: true }` when the last connection between two names went. */
  /** Choose a player character's icon (#3622): instant, and the answer holds what it was, to post back for Undo. */
  /** `picture` goes with `custom`. The answer carries `previousPicture` when the icon it replaced was a picture, so Undo can write it back. */
  setPcIcon?(ref: string, entityId: string, choice: IconChoice, picture?: number): Promise<{ previous: IconChoice; now: IconChoice; previousPicture?: number | null }>;
  changeWebLink?(ref: string, change: WebLinkChange): Promise<WebLinkResult>;
  /** DMbot's guesses about places and languages, for a DM to check (#4285; core 0481). DM only. */
  worldNotes?(ref: string): Promise<WorldNotes>;
  /** The heads-ups from this session waiting for the DM (#3695): DM only; the door answers anyone else with not-allowed. */
  continuityHits?(ref: string): Promise<ContinuityHits>;
  /** The bot looks for new heads-ups, and says how many it found (#3695). */
  askContinuity?(ref: string): Promise<{ count: number }>;
  /** "Story changed" (`changed`) or "Wasn't real" (`not`) for one heads-up (#3695). */
  answerContinuity?(ref: string, change: { claim: string; choice: "changed" | "not" }): Promise<void>;
  /** "Look up a rule" (#5156; core #5160): the same card as `/dmbot rule`, for a game master only. */
  ruleLookup?(campaignRef: string, name: string): Promise<RuleCard>;
  /** The quest sheet of a kept story thread (#4547): DM only; a refused or missing thread shows nothing. */
  threadCard?(ref: string, thread: string): Promise<ThreadCard>;
  /** One change to a kept thread's parts from the quest sheet (#4562): gives back the change it made, for Undo. DM only. */
  changeThreadParts?(ref: string, thread: string, change: ThreadPartsChange): Promise<{ batch: number | null }>;
  /** ✅ Keep, 🚫 Not right or ↩ Undo on World notes; waits for the bot. */
  changeWorldNotes?(ref: string, change: WorldNotesChange): Promise<WorldNotesResult>;
  /** The story threads DMbot found in an upload (#4482): DM only; the list is read again after every press. */
  storyThreads?(ref: string): Promise<StoryThreads>;
  changeStoryThreads?(ref: string, change: StoryThreadsChange): Promise<StoryThreadsResult>;
  /** The open plot threads, read for the Names page (#3696, slice 1). DM only. */
  plotThreads?(ref: string): Promise<PlotThreads>;
  /** Changes one thread's state, or "check" (still going) for a live thread (#3696, slice 2a). Waits for the bot; no Undo. */
  changePlotThreadState?(ref: string, change: { thread: string; state: PlotThreadState | "check" }): Promise<void>;
  /** Adds a name to a thread with its part (#3696, slice 2b). Waits for the bot; no Undo. */
  addPlotThreadInvolved?(ref: string, change: { thread: string; who: string; role: string }): Promise<void>;
  /** Starts a thread, or a promise (kind "promise", state "open") (#3696, slice 2c). Waits for the bot; resolves with the new thread's id. */
  addPlotThread?(ref: string, change: { kind: PlotThread["kind"]; state: PlotThreadState; name: string }): Promise<{ id: string }>;
  /** Sets a promise's due note; an empty note clears it (#3696, slice 2c). */
  setPlotThreadDue?(ref: string, change: { promise: string; due: string }): Promise<void>;
  /** Names who made a promise ("by") or who it was made to ("to") (#3696, slice 2c). */
  addPlotThreadParty?(ref: string, change: { promise: string; side: "by" | "to"; who: string }): Promise<void>;
  /** Links an event to a thread: it moved the thread along, or ended it. An event is picked (`event`) or made on the spot (`newEvent`) (#3696, slice 2d). */
  linkPlotThreadEvent?(
    ref: string,
    change: { thread: string; how: "moved" | "ended" } & ({ event: string } | { newEvent: string }),
  ): Promise<void>;
  /** Says that one thread led to another thread or event (#3696, slice 2d). */
  plotThreadLedTo?(ref: string, change: { from: string; to: string }): Promise<void>;
  /** The 🧵 Progress to check lines a session's talk changed on the story threads (#4616): DM only; nothing for anyone else. */
  threadProgress?(ref: string): Promise<ThreadProgressThread[]>;
  /** Keep the ticked lines and turn the rest down, none happened, or take either back (#4616; core thread_progress.py). */
  changeThreadProgress?(ref: string, change: ThreadProgressChange): Promise<{ batch: number | null }>;
  /** The party's player characters, for the "Some know" picker on a waiting claim (#4680 part 1). DM only. */
  partyCharacters?(ref: string): Promise<PartyCharacter[]>;
  /** The one "who knows it" line for a pick not yet made (#5332, core #5338): DM only; nothing is stored. */
  knowLine?(ref: string, pick: { characters: string[]; common: boolean }): Promise<{ line: string }>;
  /** A story thread's clues (#4625): DM only; the door answers anyone else with nothing. */
  threadClues?(ref: string, thread: string): Promise<ThreadClues>;
  /** The table's guesses about a story thread (#4665), read only: DM only; the door answers anyone else with nothing. */
  threadGuesses?(ref: string, thread: string): Promise<ThreadGuesses>;
  /** Add, mark, take off or undo a clue on a thread (#4625). */
  changeThreadClues?(ref: string, thread: string, change: ThreadCluesChange): Promise<{ batch: number | null }>;
  /** A character's languages (#4621): DM only; a place has none. */
  characterLanguages?(ref: string, entity: string): Promise<CharacterLanguages>;
  changeCharacterLanguages?(ref: string, entity: string, change: LanguagesChange): Promise<{ batch: number | null }>;
  /** The Maps page (#4347): the maps the person may see, cut by the player rule at the door. */
  maps?(ref: string): Promise<MapsRead>;
  /** A DM's yes or no, show or hide, remove, a poster's take-back, or Undo; waits for the bot and gives back the change for Undo. */
  changeMaps?(ref: string, change: MapsChange): Promise<MapsResult>;
  /** A map's pins, scale, grid and north (#4672): DM only. Read only; nothing here is shown to the table. */
  mapFeatures?(ref: string, map: string): Promise<MapFeatures>;
  /** The DM's own scale from two points clicked on the picture (as fractions 0 to 1) and the distance between them (#5523): queued for the bot and waited for; gives back the change for Undo (`changeMaps` undo). Refusals are ApiErrors of kind "map-same-point", "map-no-size", "map-bad-distance", "map-not-yet", "gone" or "not-allowed". */
  setMapScale?(ref: string, map: string, scale: MapScaleChange): Promise<MapsResult>;
  /** The DM traces a road (#5530): 2 to 60 points as fractions of the picture; queued, waited for, gives back the change for Undo. Refusals: "map-no-road", "map-too-few", "map-not-yet", "gone", "not-allowed", "still-waiting". */
  traceMapRoad?(ref: string, map: string, road: string, points: [number, number][]): Promise<MapsResult>;
  /** The DM takes its trace of a road off the map (#5530); gives back the change for Undo. */
  clearMapTrace?(ref: string, map: string, road: string): Promise<MapsResult>;
  /** The DM draws a place's outline (#5535): 3 to 60 points as fractions of the picture; queued, waited for, gives back the change for Undo. Refusals: "map-no-area", "map-area-too-few", "map-not-yet", "gone", "not-allowed", "still-waiting". */
  outlineMapArea?(ref: string, map: string, place: string, points: [number, number][]): Promise<MapsResult>;
  /** The DM takes its outline of a place off the map (#5535); one change, so Undo puts it back. */
  clearMapArea?(ref: string, map: string, place: string): Promise<MapsResult>;
  /** Moves one of DMbot's pins to a new spot the DM tapped or typed (#5528): queued for the bot and waited for; gives back the change for Undo (`changeMaps` undo). Refusals are ApiErrors of kind "map-no-pin", "map-not-yet", "gone", "not-allowed" or "still-waiting". */
  moveMapPin?(ref: string, map: string, move: MapPinMove): Promise<MapsResult>;
  /** A picture sent to be a map, with progress reported as it goes; gives back the new map and the batch for Undo. */
  addMap?(ref: string, upload: MapUpload, onLook?: (look: MapUploadLook) => void): Promise<{ mapId: string; batch: number | null }>;
  /** The campaigns with a transcript in the person's servers, for anyone in them (#1501). Missing
   * from an API older than that. */
  transcriptCampaigns?(): Promise<TranscriptCampaign[]>;
  /** A campaign's name and its saved sessions, newest first. `campaignRef` is `<server>.<campaign>`. */
  transcriptSessions?(
    campaignRef: string,
  ): Promise<{
    name: string;
    keepDays?: number | null;
    sessions: TranscriptSessionItem[];
  }>;
  /** One session to read, in one version. */
  transcript?(
    campaignRef: string,
    number: number,
    version: TranscriptVersion,
    offset?: number,
  ): Promise<TranscriptView>;
  /** The same text as a file to save, as Discord's download button gives it. */
  /** The as-heard words of one left-out stretch (anyone who may read the transcript; #2568). */
  transcriptStretch?(campaignRef: string, number: number, skip: TranscriptSkip): Promise<StretchLine[]>;
  /** A DM puts a stretch back into the cleaned transcript, or leaves it out again; answers how many lines changed. */
  transcriptPutBack?(campaignRef: string, number: number, skip: TranscriptSkip): Promise<number>;
  transcriptLeaveOut?(campaignRef: string, number: number, skip: TranscriptSkip): Promise<number>;
  transcriptFile?(
    campaignRef: string,
    number: number,
    version: TranscriptVersion,
  ): Promise<Blob>;
  /** Whether this session's script can be made from the website, and what it would cost (#3899). A game master only. */
  scriptOffer?(campaignRef: string, number: number): Promise<ScriptOffer>;
  /** Make this session's script (#3899): one press, queued for the bot, which runs the same job as Discord's button; resolves
   * when the script is made. Refusals: "plan-needed" (Try It), "script-already", "script-off", "not-allowed". */
  makeScript?(campaignRef: string, number: number, onLook?: (progress: JobProgress | null) => void): Promise<void>;
  /** A session's script as a text file (#3244), for game masters. A session with none throws "no-script". */
  transcriptScript?(campaignRef: string, number: number): Promise<Blob>;
  /** Send one settings choice to the bot (#2484): the answer to poll. A shorter transcript limit
   * deletes old sessions, so it goes with `confirm: true` once the game master has said yes. */
  setCampaignSetting?(
    campaignRef: string,
    choice: { setting: QueuedSetting; value: string; confirm?: boolean; on?: boolean },
  ): Promise<string>;
  /** The optional rules that apply to the campaign and which are on (#2753), for its game masters. Missing
   * from an API older than that. A rule is switched with `setCampaignSetting({setting: "optional_rule",
   * value: <id>, on})`. */
  campaignOptionalRules?(campaignRef: string): Promise<OptionalRules>;
  /** The campaign's game masters (#2768), for its game masters. Missing from an API older than that. A change is
   * sent with `setCampaignSetting({setting: "co_dm", value: <userId>, on})`. */
  campaignGameMasters?(campaignRef: string): Promise<GameMasters>;
  /** The character sheets the person may see in a campaign (#2816): their own, and for a DM all of them, read only. */
  campaignSheets?(campaignRef: string): Promise<CharacterSheets>;
  /** One sheet choice (#2816), queued for the bot: returns the answer's id to poll. `entity` is "-" for a DM's read again. */
  chooseSheet?(campaignRef: string, entity: string, choice: SheetChoice): Promise<string>;
  /** Asks to fix one line of a session's cleaned transcript; the answer comes back through `fixAnswer` (#2858). */
  fixTranscriptLine?(
    campaignRef: string,
    number: number,
    line: { speaker: string; startedMs: number },
    text: string,
  ): Promise<{ answer: string; mode: FixMode }>;
  /** Where one line fix stands (#2858). */
  fixAnswer?(campaignRef: string, number: number, answer: string): Promise<FixAnswer>;
  /** Where one of the person's own sheet choices stands (#2816). */
  sheetAnswer?(campaignRef: string, answer: string): Promise<SheetAnswer>;
  /** Who can be offered as a game master, searched by name (#2768): at most 25, members who agreed to be recorded. */
  campaignGameMasterCandidates?(campaignRef: string, query: string): Promise<GameMasterCandidate[]>;
  /** Who can see the campaign's channels (#3894): the choice, and for a game master the people added by hand. */
  channelScope?(campaignRef: string): Promise<ChannelScope>;
  /** Who a game master can add to that list, searched by name (#3894): at most 25. */
  channelScopeCandidates?(campaignRef: string, query: string): Promise<ChannelPerson[]>;
  /** Where a choice sent with `setCampaignSetting` stands. */
  campaignSettingAnswer?(campaignRef: string, answer: string): Promise<CampaignSettingAnswer>;
  /** The campaign's game calendar (#5364 slice 3): a game master only. */
  calendar?(campaignRef: string): Promise<CalendarRead>;
  /** What a definition would say for Day 1, or core's own words on what is wrong with it. Answered at once, nothing stored. */
  calendarPreview?(campaignRef: string, body: CalendarBody): Promise<CalendarPreview>;
  /** Queues the save for the bot (or says why not, in core's words). */
  saveCalendar?(campaignRef: string, body: CalendarBody): Promise<CalendarSaved>;
  calendarAnswer?(campaignRef: string, answer: string): Promise<CalendarAnswer>;
  /** The campaign's sessions in order with recaps and what was revealed (#2462). Missing from an
   * older API. */
  timeline?(campaignRef: string): Promise<Timeline>;
  /** The campaigns with house rules in the person's servers, for anyone in them (#1521). Missing
   * from an API older than that. */
  houseRuleCampaigns?(): Promise<HouseRuleCampaign[]>;
  /** The sets and packs your campaigns share and use (#2460), for the campaigns you run. Missing
   * from an older API. */
  sharedRules?(): Promise<SharedRulesCampaign[]>;
  /** A campaign's house rules and the sets it follows. `campaignRef` is `<server>.<campaign>`. */
  houseRules?(campaignRef: string): Promise<HouseRules>;
  /** The same rules as the file the bot's Download button sends. */
  houseRulesFile?(campaignRef: string): Promise<Blob>;
  /** What the campaign shares and follows (DMs only, #2783); "not allowed" for anyone else. */
  ruleSharing?(campaignRef: string): Promise<RuleSharing>;
  /** Queue one sharing choice for the bot; resolves with the id to look at. */
  chooseRuleSharing?(campaignRef: string, choice: RuleSharingChoice): Promise<string>;
  /** Where a choice sent with `chooseRuleSharing` stands. */
  ruleSharingAnswer?(campaignRef: string, answer: string): Promise<RuleSharingAnswer>;
  /** The newer version of a followed set waiting for the campaign, if any (#4845); the page never takes it. */
  ruleUpdate?(campaignRef: string): Promise<{ update: RuleUpdate | null }>;
  /** Keep only the changes at these indexes of the newer version (0-based, #4855); leaving any out ends the follow. */
  ruleUpdatePick?(campaignRef: string, version: number, kept: number[]): Promise<{ kept: number; left: number; take: number | null }>;
  /** Undo a pick made within a day (#4855). */
  ruleUpdateUndo?(campaignRef: string, take: number): Promise<void>;
  /** The newer version DMbot already took for a followed set, while it can still be undone (#4867). */
  ruleTaken?(campaignRef: string): Promise<{ taken: RuleUpdate | null }>;
  /** The packs a campaign follows from other tables: a newer version waiting, or one DMbot already took (#4872). */
  packUpdates?(campaignRef: string): Promise<PackUpdates>;
  /** Undo the update DMbot took for one pack, back to the version before it (#4872); resolves with the version it went back to. */
  packUpdateUndoLast?(campaignRef: string, setId: string, version: number): Promise<{ back: number | null }>;
  /** Keep only the changes at these indexes of a pack's newer version (0-based, #4873); the rest leave the follow and become the campaign's own homebrew. */
  packUpdatePick?(campaignRef: string, setId: string, version: number, kept: number[]): Promise<{ kept: number; left: number; skipped: number; take: number | null }>;
  /** Undo a pick of a pack made within a day (#4873). */
  packUpdateUndo?(campaignRef: string, take: number): Promise<void>;
  /** Undo the update DMbot took, back to the version before it (#4867); resolves with the version it went back to. */
  ruleUpdateUndoLast?(campaignRef: string, version: number): Promise<{ back: number | null }>;
  /** The pairs of house rules the DM has decided between (#3697). A game master only. */
  ruleDecisions?(campaignRef: string): Promise<RuleDecision[]>;
  /** Whether this person may add, change and remove the campaign's house rules here (#3775): a game master. */
  houseRuleEditable?(campaignRef: string): Promise<boolean>;
  /** Queue one change to the campaign's own house rules for the bot; resolves with the id to look at. */
  changeHouseRule?(campaignRef: string, change: HouseRuleChange): Promise<string>;
  /** Where a change sent with `changeHouseRule` stands. */
  houseRuleChangeAnswer?(campaignRef: string, id: string): Promise<HouseRuleChangeAnswer>;
  /** Whether DMbot may use this person's words to improve itself (#1610); on by default. Missing
   * from an older API, which shows no switch. */
  improvement?(): Promise<boolean>;
  /** Turn that on or off for this person, and say what is saved. */
  setImprovement?(on: boolean): Promise<boolean>;
  /** The campaigns with homebrew the DM shared, for anyone in the server (#1525). Missing from an
   * API older than that. */
  homebrewCampaigns?(): Promise<HomebrewCampaign[]>;
  /** A campaign's shared homebrew. `campaignRef` is `<server>.<campaign>`. */
  homebrew?(campaignRef: string): Promise<HomebrewPage>;
  /** The same entries as the file the bot writes for them. */
  homebrewFile?(campaignRef: string): Promise<Blob>;
  /** The campaign's public names with the narrator's spelling (#1451). `campaignRef` is the
   * recap's address without its last part: `<server>.<campaign>`. */
  campaignNames?(campaignRef: string): Promise<CampaignName[]>;
  /** Set (a string) or clear (null) how the narrator says one name. */
  saveSaidAs?(
    campaignRef: string,
    nameId: string,
    saidAs: string | null,
  ): Promise<void>;
  /** "How to say it" (#2317, API #2316): a respelling of the written name, for the DM to take, change or
   * ignore. Missing from an API older than that. */
  suggestSaidAs?(campaignRef: string, nameId: string): Promise<string>;
  /** 🔊 Hear it in the recap narrator's voice (#3807; core #3817): the words in the box (maybe unsaved) are queued for the bot,
   * which makes a short clip with the narrator's voice; the clip comes back once as a WAV. Resolves with the clip. `onLook` is
   * told the shared progress of each look. Refusals: "voice-off" (narration isn't set up or the plan has none), "too-soon",
   * "bad-text", "not-found". */
  hearSaidAs?(campaignRef: string, nameId: string, text: string, onLook?: (progress: JobProgress | null) => void): Promise<Blob>;
  /** One short recording of the DM saying the name (webm or ogg, at most 10 seconds and 1 MB); the
   * API turns it into a respelling and deletes the clip. Resolves with the respelling, unsaved. */
  respellFromVoice?(campaignRef: string, nameId: string, clip: Blob, watch?: VoiceWatch): Promise<string>;
  /** "Make the audio again": the API allows it once in 10 minutes for a recap. */
  askRecapAudioAgain?(ref: string): Promise<Recap>;
  /** What that would do (#2630): only the voice or the whole audio, and why. Missing from an API older
   * than #2630; the page then offers "Make the audio again" as before. */
  recapAudioRemake?(ref: string): Promise<RecapRemake>;
  /** "Tell DMbot what to fix" (#2114): send a note, follow the request, and rewrite with the points
   * the DM kept. Missing from an API older than #2113. */
  /** The recap's new names to check, and the choices for answering them (#2114 part 3). */
  nameChecks?(ref: string): Promise<NameCheckList>;
  /** The Plot check (#2124). Missing from an API older than #2122. */
  plotCheck?(ref: string): Promise<PlotCheck>;
  answerPlotIssue?(ref: string, issue: string, answer: { kind: PlotAnswerKind; note?: string }): Promise<PlotIssue>;
  /** The DM's message about one question: queued for PlotBot, who answers a little later. */
  plotChatSend?(ref: string, issue: string, text: string): Promise<void>;
  /** The talk about one question, oldest first; ask again while a message is waiting. */
  plotChat?(ref: string, issue: string): Promise<PlotMessage[]>;
  /** Save or decline a suggested note; saving also answers the issue "the story changed". */
  decidePlotProposal?(ref: string, issue: string, proposal: string, action: "save" | "decline"): Promise<PlotProposal>;
  /** Queue one answer for the bot; the name leaves the list once it is applied. */
  answerNameCheck?(ref: string, id: string, answer: NameCheckAnswer): Promise<void>;
  /** One name to check on its own page (#3604). Missing from an API older than its door. */
  clarifyName?(ref: string, id: string): Promise<ClarifyName>;
  /** The bot's word on the last answer to this name: its note in plain words, the batch to Undo, the refusal word (#3406). */
  nameAnswerResult?(ref: string, id: string): Promise<NameAnswerResult>;
  sendFix?(ref: string, text: string): Promise<{ requestId: string }>;
  fixResult?(ref: string, requestId: string): Promise<FixResult>;
  /** "Speak instead" (#2113 part 2): send a recorded note (webm or ogg, at most 2 MB and 2 minutes) and
   * follow the request. The clip is turned into words and deleted at once; only the words come back. */
  sendVoice?(ref: string, clip: Blob): Promise<{ requestId: string }>;
  voiceResult?(ref: string, requestId: string): Promise<VoiceResult>;
  rewriteWith?(
    ref: string,
    requestId: string,
    corrections: string[],
    style: string[],
  ): Promise<Rewritten>;
  /** Importing older sessions (#2107): look at the files, find people to match, check what would be
   * kept, start, and follow the work. Missing from an API older than #2105. */
  importPreview?(
    ref: string,
    files: ImportFileIn[],
    links?: string[],
  ): Promise<ImportPreview>;
  importMembers?(ref: string, q: string): Promise<ImportMember[]>;
  importCheck?(
    ref: string,
    files: ImportFileIn[],
    mapping: Record<string, string>,
    links?: string[],
    confirm?: { confirmed: string[]; consentVersion: number },
  ): Promise<ImportCheck>;
  /** The consent wording the uploader confirms for people they tick in (#3306). */
  importConsent?(ref: string): Promise<ImportConsent>;
  importStart?(
    ref: string,
    files: ImportFileIn[],
    plan: ImportPlan,
    links?: string[],
  ): Promise<ImportStarted>;
  importProgress?(ref: string, importId: string): Promise<ImportProgress>;
  /** Set the game clock to where an imported session ended, or say "not now" (#3259). Resolves once the choice is queued. */
  importClock?(ref: string, importId: string, file: string, choice: "set" | "not-now"): Promise<void>;
  /** Turn a posted recap's public link on, off, or make a new one (#2118). */
  shareRecap?(ref: string, action: ShareAction): Promise<RecapShare>;
  /** A shared recap by its link's secret, for anyone, signed in or not (#2118). */
  publicRecap?(token: string): Promise<PublicRecap>;
  /** Post to the table (the bot sends it), Try again, or Don't post. */
  decideRecap?(ref: string, action: RecapAction): Promise<Recap>;
  /** The person's own questions to the team (#1373). Missing from an API older than that. */
  mySupport?(): Promise<MySupport>;
  /** The whole conversation of one of the person's own questions, oldest first, named by the time
   * it was sent as the list gives it (#2193). Missing from an API older than that. */
  supportThread?(at: number): Promise<SupportMessage[]>;
  /** The person's own characters. Missing from an API older than #1164. */
  characters?(): Promise<Character[]>;
  /** Stop recording me in one server (#1151). Starting again stays in Discord. */
  stopRecording(serverId: string): Promise<void>;
  /** The person's own line counts in a server, and a deletion of theirs that is open (#2769). Missing from an older
   * API, and answering `not-found` while the server has it switched off. */
  myLines?(serverId: string): Promise<MyLines>;
  /** Ask the bot to delete the person's own lines in the server, as Discord's 🗑 button does; the id of the request
   * (the same one again while it is open). Refusals: `nothing-to-delete`, `too-soon`, `not-found`. */
  deleteMyLines?(serverId: string): Promise<string>;
  /** Where that deletion stands. */
  myLinesStatus?(serverId: string, id: string): Promise<MyLinesStatus>;
  /** Where "Add DMbot" goes: the API, which sends the browser on to Discord. */
  installUrl(serverId: string): string;
  /** Say you added DMbot to a server it joined through a plain link. */
  linkServer(serverId: string): Promise<void>;
  /** The campaign's other DMs, who can be offered it (never filtered by plan: the owner
   * must not learn whether someone pays, #437). Missing until the API has the route
   * (#704's follow-up); the page then shows no Hand over button. */
  handoverCandidates?(campaignId: string): Promise<Person[]>;
  /** Offer a campaign to one of them. Missing until the API has the route, as above. */
  handover?(campaignId: string, toUserId: string): Promise<void>;
  /** Take a campaign offered to you (needs a free campaign slot now). */
  acceptOffer(offerId: string): Promise<void>;
  /** Say no to a campaign offered to you. */
  declineOffer(offerId: string): Promise<void>;
  /** Take back a hand-over you offered. */
  withdrawOffer(offerId: string): Promise<void>;
  /** Step 1 of deleting the account: returns a short-lived token for step 2. */
  requestDelete(): Promise<string>;
  /** Step 2: delete the account and its data now. */
  confirmDelete(token: string): Promise<void>;
}

/** The fix routes' own codes (#2858). Kept apart from the shared table so a bare `open` or `many` from any other
 * route can never show the fix words. Only the two fix calls read it. */
export const fixErrorKinds: Record<string, ApiErrorKind> = {
  bad_text: "bad-text",
  bad_speaker: "bad-speaker",
  same: "same",
  not_yours: "not-yours",
  not_recorded: "not-recorded",
  line_changed: "line-changed",
  line_gone: "line-gone",
  not_written: "not-written",
  not_available: "not-available",
  open: "fix-open",
  many: "fix-many",
  no_dm_screen: "no-dm-screen",
  queue_full: "queue-full",
  bad_choice: "bad-choice",
  player_stopped: "player-stopped",
  secret: "secret",
};

export const errorKinds: Record<string, ApiErrorKind> = {
  companion: "companion", // a refused companion keep (#5348)
  map_no_road: "map-no-road", // (#5530)
  map_too_few: "map-too-few",
  map_no_area: "map-no-area", // (#5535)
  map_area_too_few: "map-area-too-few",
  map_same_point: "map-same-point", // (#5523)
  map_no_size: "map-no-size",
  map_bad_distance: "map-bad-distance",
  map_no_pin: "map-no-pin",
  map_not_yet: "map-not-yet",
  visit_when: "visit-when", // a refused 📅 Change when (#5408)
  clock_mark: "clock-mark", // a refused 📌 Mark today (#5420)
  plan: "plan-needed",
  no_clock: "no-clock", // a date asked for with no game clock (#4503)
  no_rules: "no-rules",
  not_owner: "not-owner",
  full: "full",
  bad_arg: "bad-choice",
  gone: "gone",
  only_dm: "only-dm",
  name_gone: "name-gone",
  expired: "expired",
  cant_check: "cant-check",
  not_saved: "not-saved",
  typed_problem: "typed-problem",
  typed_refused: "typed-refused",
  ambiguous: "ambiguous",
  cannot_write: "cannot-write",
  queue_full: "queue-full",
  stale: "stale",
  blocked: "said-no",
  stale_consent: "stale",
  not_ticked: "not-ticked",
  bot: "bot-picked",
  bad_reading: "bad-reading",
  unknown_character: "unknown-character",
  unknown_liar: "unknown-liar",
  waiting_already: "waiting-already",
  plot_is_known: "plot-is-known",
  already_known: "already-known",
  bad_present: "bad-present",
  not_available: "not-available",
  no_lines: "no-lines",
  needs_rights: "needs-rights",
  not_a_google_doc: "not-a-google-doc",
  doc_not_shared: "doc-not-shared",
  doc_unreachable: "doc-unreachable",
  doc_too_big: "doc-too-big",
  no_free_slot: "no-free-slot",
  not_allowed: "not-allowed",
  unavailable: "unavailable",
  sign_in_again: "sign-in-again",
  try_it_used: "try-it-used",
  try_it_has_plan: "has-plan",
  has_paid_plan: "has-plan",
  payments_off: "payments-off",
  already_linked: "already-linked",
  not_installed: "not-installed",
  confirm_again: "confirm-again",
  no_paid_plan: "no-paid-plan",
  offer_gone: "offer-gone",
  name_first: "name-first",
  stopped_recording: "stopped-recording",
  has_free_access: "free-access",
  slow_down: "slow-down",
  busy: "slow-down",
  bad_link: "bad-link",
  bad_document: "bad-document-link",
  move_off: "not-ready",
  not_paid: "no-paid-plan",
  no_email: "no-email",
  too_soon: "too-soon",
  bad_file: "bad-file",
  uploads_off: "uploads-off",
  nothing: "nothing",
  not_counted: "not-counted",
  read_too_soon: "read-too-soon",
  hour_full: "hour-full",
  bad_answer: "bad-answer",
  plot_open: "plot-open",
  not_yet: "not-yet",
  changed: "changed",
  nothing_left_out: "nothing-left-out",
  no_room: "no-room",
  bad_hash: "bad-hash",
  ended: "ended",
  owner: "owner-offer",
  bad_server: "bad-server",
  last_account: "last-account",
  in_use: "in-use",
  not_a_backup: "not-a-backup",
  too_many_parts: "too-many-parts",
  bad_part: "bad-part",
  missing: "files-missing",
  not_receiving: "not-receiving",
  working: "restore-working",
  too_slow: "too-slow",
  not_the_owner: "not-allowed",
  session_running: "session-running",
  name_mismatch: "name-mismatch",
  no_backup_on_this_plan: "no-backup",
  needs_approval: "needs-approval",
  email_failed: "email-failed",
  not_paying: "not-paying",
  one_waiting: "one-waiting",
  daily: "daily-limit",
  not_human: "not-human",
  empty: "ticket-empty",
  too_long: "ticket-too-long",
  subject_too_long: "subject-too-long",
  already_included: "already-included",
  already_subscribed: "already-subscribed",
  not_found: "not-found",
  bad_email: "bad-email",
  account_in_use: "account-in-use",
  bad_target: "bad-target",
  names_not_shown: "names-not-shown",
  cannot_show: "cannot-show",
  name_unnamed: "name-unnamed",
  // The web's views: a visit the API doesn't know is no more than a failed try, so the page says
  // its generic line rather than a reason (#2405).
  bad_visit: "server",
  peek_off: "peek-off",
  not_in_server: "not-in-server",
  bad_name: "bad-name",
  bad_kind: "bad-kind",
  bad_player: "bad-player",
  unknown_id: "unknown-id",
  lookup_failed: "lookup-failed",
  bot_player: "bot-player",
  exists: "name-exists",
  needs_confirm: "needs-confirm",
  bad_page: "bad-page",
  not_ending: "not-ending",
  use_billing_page: "use-billing-page",
  not_in_plan: "not-in-plan",
  audio_unavailable: "audio-unavailable",
  audio_off: "audio-off",
  bad_choice: "bad-choice",
  too_big: "too-big",
  not_editable: "not-editable",
  bad_speaker: "bad-speaker",
  bad_text: "bad-text",
  fixed_lines: "fixed-lines",
  no_tries: "no-tries",
  sort_failed: "sort-failed",
  bad_type: "bad-type",
  bad_clip: "bad-clip",
  undo_late: "undo-late",
  undo_done: "undo-done",
  // core's words for Undo this upload (0417): the door's refusals and the bot's outcome words (#3879, #4078)
  too_late: "undo-late",
  not_in_party: "not-in-party", // the party record's words (#4778 a2)
  already_back: "already-back",
  not_a_pc: "not-a-pc",
  nothing_left: "nothing-left", // "Catch up" has nothing left to give (#4793)
  undone: "undo-done",
  already: "undo-done",
  voice_off: "voice-off",
  no_consent: "no-consent",
  not_a_dm: "not-allowed",
  not_on_a_paid_plan: "no-paid-plan",
  too_many_lines: "too-many-lines",
  too_many_speakers: "too-many-speakers",
  try_it_campaign: "try-it-campaign",
  too_many_files: "too-many-files",
  bad_files: "bad-files",
  bad_mapping: "bad-mapping",
  bad_date: "bad-date",
  future_date: "future-date",
  no_lines_kept: "no-lines-kept",
  not_posted: "not-posted",
  bad_action: "bad-action",
  bad_setting: "bad-setting",
  bad_value: "bad-value",
  nothing_to_delete: "nothing-to-delete",
  plan_holder: "plan-holder",
  too_many: "too-many-masters",
  unknown_person: "unknown-person",
};

/** The recap routes answer 409 `busy` ("being written or sent now"), which the shared code table reads as
 * "slow down" for the sign-in and billing routes; here it means the recap is busy. */
export async function busyAsBusy<T>(run: () => Promise<T>): Promise<T> {
  try {
    return await run();
  } catch (error) {
    if (error instanceof ApiError && error.kind === "slow-down") throw new ApiError("busy");
    throw error;
  }
}

/** An import request's body with its Google Doc links, only when there are any (#2140). */
export function withLinks<T extends object>(
  body: T,
  links: string[] | undefined,
): T & { links?: string[] } {
  return links && links.length > 0 ? { ...body, links } : body;
}

/** What the calls in the on-demand areas share with `httpApi` (#3010). */
export interface ApiHelpers {
  call: (method: "GET" | "POST" | "PUT" | "DELETE", path: string, body?: unknown, asFile?: boolean, raw?: Blob, anonymous?: boolean, kinds?: Record<string, ApiErrorKind>) => Promise<unknown>;
  restoreCall: ApiHelpers["call"];
  waitForAnswer: (path: string, onLook?: (got: WebAnswer) => void, polls?: number, extraKinds?: Record<string, ApiErrorKind>) => Promise<WebAnswer>;
  root: string;
  url: (path: string, body?: unknown) => Promise<string>;
}

/** The calls of each area, by name: what `httpApi` stands in for until the area's file is loaded. */
export const ACCOUNT_METHODS = ["emailSignInRequest", "emailSignInUse", "offerHandover", "deleteCampaign", "restoreStage", "restorePart", "restoreGo", "restoreStatus", "restoreCancel", "campaignBackup", "takeBackHandover", "handoverLook", "handoverAccept", "handoverDecline", "removeDiscordAccount", "getMoveCode", "myEmail", "changeEmail", "confirmEmail", "cancelEmailChange", "sendSupport", "mySupport", "supportThread", "signOutEverywhere", "startTryIt", "checkoutUrl", "billingPortalUrl", "renewPlan", "extraHoursUrl", "downloadExport", "characters", "linkServer", "acceptOffer", "declineOffer", "withdrawOffer", "stopRecording", "myLines", "deleteMyLines", "myLinesStatus", "requestDelete", "confirmDelete"] as const satisfies readonly (keyof AccountApi)[];
export const RECAPS_METHODS = ["recapAudioUrl", "recaps", "pastSessions", "sessionReport", "makeSessionReport", "answerReport", "setBeatPresent", "makeRecap", "addRecap", "recapList", "recap", "saveRecap", "approveRecap", "approveUnchecked", "recapAudioLinks", "recapChoices", "setRecapChoice", "askRecapAudioAgain", "plotCheck", "answerPlotIssue", "plotChatSend", "plotChat", "decidePlotProposal", "recapAudioRemake", "sendFix", "fixResult", "sendVoice", "voiceResult", "rewriteWith", "importPreview", "importMembers", "importConsent", "importCheck", "importStart", "importProgress", "importClock", "shareRecap", "publicRecap", "decideRecap"] as const satisfies readonly (keyof AccountApi)[];
export const NAMES_METHODS = ["saidSend", "saidRead", "saidUse", "saidUndo", "placeWorld", "placeWorldTable", "namesFixed", "undoNameFix", "moreNames", "campaignNames", "suggestSaidAs", "hearSaidAs", "respellFromVoice", "saveSaidAs", "nameChecks", "answerNameCheck", "nameAnswerResult", "npcPage", "saveNpcNote", "myNpcNotes", "deleteMyNpcNotes", "allNames", "nameMatches", "answerMatch", "metList", "answerMet", "privateScenes", "notPrivateScene", "smartNames", "changeName", "nameThem", "toldPanel", "placeSpellings", "answerPlaceSpelling", "webGraph", "webSize", "webVersion", "webOverview", "webFind", "webNodeSummary", "nodeTraits", "roadCondition", "keepRoadCondition", "showRoadCondition", "undoRouteLength", "webViewers", "confirmKinds", "confirmUndo", "confirmAnswer", "webWaiting", "answerWaiting", "myQuestions", "questionsTotal", "campaignNameChecks", "webReadings", "answerReading", "webPeek", "webReveal", "changeWebLink", "worldNotes", "changeWorldNotes", "storyThreads", "changeStoryThreads", "threadCard", "changeThreadParts", "characterLanguages", "changeCharacterLanguages", "maps", "changeMaps", "addMap", "mapFeatures", "setMapScale", "traceMapRoad", "clearMapTrace", "outlineMapArea", "clearMapArea", "moveMapPin", "nameSources", "uploadNotice", "undoUpload", "traitOffers", "answerTrait", "handOverQuestions", "answerHandOver", "graphCleanup", "cleanupPlaces", "clarifyName", "setPcIcon", "campaignKindOffers", "liftKindOffer", "secretQuestions", "answerSecret", "joinQuestions", "answerJoin", "partyRecord", "partyLeave", "partyBack", "partyUndo", "catchUpChoices", "catchUp", "threadProgress", "changeThreadProgress", "threadClues", "changeThreadClues", "partyCharacters", "knowLine", "ruleLookup", "threadGuesses", "ruleUpdatePick", "ruleUpdateUndo", "ruleUpdateUndoLast", "lookAlikes", "mergeLookAlikes", "lookAlikesApart", "undoLookAlikes", "heardQuestions", "heardPick", "heardKeep", "heardType", "packUpdateUndoLast", "packUpdatePick", "packUpdateUndo", "joinChoices", "askJoinChoices", "joinChoose", "plotThreads", "changePlotThreadState", "addPlotThreadInvolved", "addPlotThread", "setPlotThreadDue", "addPlotThreadParty", "linkPlotThreadEvent", "plotThreadLedTo", "leaveQuestions", "answerLeave", "revealQuestions", "answerReveal", "changeRouteLength", "changeVisitWhen", "clockMarks", "calendarCard", "setClockMark", "clearClockMark", "deedQuestions", "answerDeed", "continuityHits", "askContinuity", "answerContinuity"] as const satisfies readonly (keyof AccountApi)[];
export const CAMPAIGN_METHODS = ["transcriptCampaigns", "transcriptSessions", "transcript", "transcriptFile", "transcriptScript", "scriptOffer", "makeScript", "transcriptStretch", "transcriptPutBack", "transcriptLeaveOut", "sessionNotesList", "sessionNotes", "pictures", "pictureAction", "pictureActionLook", "setCampaignSetting", "campaignOptionalRules", "campaignGameMasters", "campaignSheets", "chooseSheet", "sheetAnswer", "fixTranscriptLine", "fixAnswer", "campaignGameMasterCandidates", "channelScope", "channelScopeCandidates", "campaignSettingAnswer", "calendar", "calendarPreview", "saveCalendar", "calendarAnswer", "timeline", "sharedRules", "houseRuleCampaigns", "houseRules", "ruleSharing", "chooseRuleSharing", "ruleSharingAnswer", "houseRulesFile", "improvement", "setImprovement", "homebrewCampaigns", "homebrew", "homebrewFile", "campaignPage", "visitCampaign", "loreAdd", "loreRead", "waitCounts", "lorePdf", "lorePdfSend", "lorePdfCount", "lorePdfGo", "lorePdfDrop", "aiFeed", "recapStyle", "changeRecapStyle", "recapStyleAction", "campaignSpeakers", "removeSpeaker", "speakerRemoval", "saveRecapMusts", "recapMustsDefaults", "houseFile", "houseFileAdd", "ruleDecisions", "houseRuleEditable", "changeHouseRule", "houseRuleChangeAnswer", "ruleUpdate", "ruleTaken", "packUpdates"] as const satisfies readonly (keyof AccountApi)[];

/** A stand-in for each call of an area: the first use loads the area's file (once), and every call goes to it. */
let adventureCalls: Promise<AdventureApi> | null = null;

function lazyArea<K extends keyof AccountApi>(names: readonly K[], load: () => Promise<{ default: (h: ApiHelpers) => Record<string, unknown> }>, h: ApiHelpers): Pick<AccountApi, K> {
  let area: Promise<Record<string, unknown>> | null = null;
  return Object.fromEntries(
    names.map((name) => [name, (...args: unknown[]) => (area ??= load().then((m) => m.default(h)))
      .then((a) => (a[name] as (...a: unknown[]) => unknown)(...args))]),
  ) as Pick<AccountApi, K>;
}

/** The real API over HTTP. `base` is the API's address, e.g. "https://api.example". */
export function httpApi(
  base: string,
  fetcher: typeof fetch = fetch,
): AccountApi {
  const root = base.replace(/\/+$/, "");

  async function call(
    method: "GET" | "POST" | "PUT" | "DELETE",
    path: string,
    body?: unknown,
    asFile = false,
    raw?: Blob,
    anonymous = false,
    kinds: Record<string, ApiErrorKind> = errorKinds,
  ): Promise<unknown> {
    let response: Response;
    try {
      // A call for someone who is not signed in (a shared recap's link) sends no cookie and no custom
      // header: it needs neither, and a plain GET stays a simple request.
      const init: RequestInit = anonymous
        ? { method, credentials: "omit", headers: { Accept: "application/json" } }
        : {
            method,
            credentials: "include",
            headers: { "X-DMbot-Request": "1", Accept: "application/json" },
          };
      if (raw !== undefined) {
        // A recorded clip goes as it is, with its own type; the API reads webm and ogg only.
        init.headers = { ...init.headers, "Content-Type": raw.type };
        init.body = raw;
      } else if (body !== undefined) {
        init.headers = { ...init.headers, "Content-Type": "application/json" };
        init.body = JSON.stringify(body);
      }
      response = await fetcher(`${root}${path}`, init);
    } catch {
      throw new ApiError("network");
    }
    if (response.status === 401) {
      // Tell the page's "who is signed in" line, which asked only once when the page opened: a
      // sign-in that ends later (expired, signed out elsewhere) must show its Sign in button (#2301).
      if (!anonymous && typeof window !== "undefined") window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
      throw new ApiError("signed-out");
    }
    if (!response.ok) {
      let code = "";
      let note: string | undefined;
      let cueProblems: CueProblem[] = [];
      try {
        const body: unknown = await response.json();
        // Most routes answer {"error": code}; the import routes' refusals are {"detail": code}.
        const found = body as { error?: unknown; detail?: unknown; note?: unknown };
        code = String(
          found.error ?? (typeof found.detail === "string" ? found.detail : ""),
        );
        // A refusal can carry its own words (the picture route, #3275); they are shown as the server gave them.
        if (typeof found.note === "string" && found.note) note = found.note;
        cueProblems = readCueProblems(body);
      } catch {
        // No JSON body: a plain server error.
      }
      // A 404 whose code isn't a known one is a route or page the server doesn't have (an older API:
      // FastAPI's own answer is {"detail":"Not Found"}; or the proxy's page): that is "not found", not
      // an outage. A 404 with a known code keeps what the code says (errorKinds is read first).
      const kind =
        kinds[code] ??
        (response.status === 403
          ? "not-allowed"
          : response.status === 404
            ? "not-found"
            : "server");
      // Cue problems are the page's answer, unless the recap can't be changed at all: then the
      // reload that goes with "not-allowed" and "not-editable" matters more.
      if (
        (cueProblems.length > 0 || code === "cue_problems") &&
        kind !== "not-allowed" &&
        kind !== "not-editable"
      ) {
        throw new ApiError("bad-cues", cueProblems);
      }
      const failure = new ApiError(kind);
      if (note) failure.note = note;
      throw failure;
    }
    if (response.status === 204) return null;
    return asFile ? response.blob() : response.json();
  }

  // A copy the person may not load (no plan that allows it, or no free campaign slot) reaches the page as its
  // own word: "plan" means something else for the rest of the site, so only the restore calls see this (#2745).
  const restoreCall: typeof call = async (...args) => {
    try {
      return await call(...args);
    } catch (error) {
      if (error instanceof ApiError && error.kind === "plan-needed") throw new ApiError("restore-plan");
      throw error;
    }
  };

  /** Wait for the bot's answer to one queued edit, asking about once a second for up to a minute.
   * A failed look is not an answer (the bot may still apply the change); only "signed out" stops.
   * A change that is not done in time ends as "still-waiting", never as "nothing changed". */
  // `extraKinds` maps the codes this one answer can fail with (a deed's "refused", #3591) on top of the shared list.
  async function waitForAnswer(path: string, onLook?: (got: WebAnswer) => void, polls = NAME_POLLS, extraKinds: Record<string, ApiErrorKind> = {}): Promise<WebAnswer> {
    for (let i = 0; i < polls; i++) {
      let got: WebAnswer | null = null;
      try {
        got = (await call("GET", path)) as WebAnswer;
        onLook?.(got);
      } catch (error) {
        if (error instanceof ApiError && error.kind === "signed-out") throw error;
      }
      if (got?.state === "done") return got;
      if (got?.state === "failed") {
        const failure = new ApiError(extraKinds[got.error ?? ""] ?? errorKinds[got.error ?? ""] ?? "server");
        // A refused companion keep says why, in the store's own sentence (#5348): shown as given, never edited.
        if ((failure.kind === "companion" || failure.kind === "visit-when" || failure.kind === "clock-mark") && typeof got.why === "string" && got.why) failure.note = got.why;
        throw failure;
      }
      if (i < polls - 1) await new Promise((r) => setTimeout(r, NAME_POLL_MS));
    }
    throw new ApiError("still-waiting");
  }

  const url = async (path: string, body?: unknown): Promise<string> =>
    ((await call("POST", path, body)) as { url: string }).url;

  // The rest of the calls load when a page first uses them (#3010): each area is its own file, fetched on demand,
  // so a page does not carry the calls of the other pages. Every call is still there to ask for (`api.x?.(...)`).
  const helpers: ApiHelpers = { call, restoreCall, waitForAnswer, root, url };
  return {
    async me() {
      try {
        return (await call("GET", "/me")) as Me;
      } catch (error) {
        if (error instanceof ApiError && error.kind === "signed-out")
          return null;
        throw error;
      }
    },
    // Back to the page the person is on after Discord (#2301). Only an /account page is sent: the
    // API checks the same rule again, so this is a courtesy, not the guard.
    signInUrl: () => {
      const here = typeof window === "undefined" ? "" : window.location.pathname;
      return `${root}/auth/discord/start${here.startsWith("/account") ? `?next=${encodeURIComponent(here)}` : ""}`;
    },
    signOut: async () => {
      await call("POST", "/auth/logout");
    },
    addDiscordUrl: () => `${root}/auth/discord/add?next=${encodeURIComponent("/account")}`,
    installUrl: (serverId) =>
      `${root}/install?server_id=${encodeURIComponent(serverId)}`,
    ...lazyArea(ACCOUNT_METHODS, () => import("./api-account"), helpers),
    ...lazyArea(RECAPS_METHODS, () => import("./api-recaps"), helpers),
    ...lazyArea(NAMES_METHODS, () => import("./api-names"), helpers),
    // The adventure's calls have no names in this first download: one door, and the file loads when it is first used.
    adventureApi: () => (adventureCalls ??= import("./api-adventure").then((m) => m.default(helpers))),
    ...lazyArea(CAMPAIGN_METHODS, () => import("./api-campaign"), helpers),
  };
}

/** One open row of a place's land, climate or ruler (#4287). `read` is true until the DM confirms it ("DMbot read this"). */
export interface PlaceWorldRow {
  layer: "terrain" | "climate" | "control" | "culture" | "population";
  /** A culture row's named culture (#4412): its id and name, when the culture is one the campaign has named. */
  cultureId?: string | null;
  culture?: string | null;
  value: string;
  words: string;
  group: string | null;
  groupName: string | null;
  how: string;
  part: string;
  read: boolean;
  source: string;
  shown: boolean;
}
export interface PlaceWorld {
  /** The place's size and form (null when none): a climate is for a region or bigger, land only for land. */
  level: string | null;
  form: "water" | "route" | null;
  rows: PlaceWorldRow[];
  groups: { id: string; name: string }[];
  /** A route place (#5010): the DM may set its condition. Absent for any other place. */
  road?: boolean;
  /** The route place's condition (#5010), the same shape as a road link's (#4996). */
  condition?: RoadCondition;
  /** The route place's stated length (#4392): the DM may set it when `route` is set. */
  route?: boolean;
  length?: RouteLength;
  /** The campaign's named cultures, for the culture picker (#4412). */
  cultures?: { id: string; name: string }[];
}

/** What the table may be told of a place's land, climate and ruler: words only, no DM-only mark and no group the reader may not know. */
export interface PlaceWorldTable {
  rows: { layer: "terrain" | "climate" | "control" | "culture" | "population"; value: string; words: string; groupName: string | null; how: string; part: string; culture?: string | null }[];
}
