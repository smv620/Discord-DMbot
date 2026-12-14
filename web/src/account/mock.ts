/**
 * A pretend API for building and testing the account page before the real one (#435)
 * exists. Used by the tests, and in the browser only when the site is built with
 * PUBLIC_API_BASE=mock (then ?demo=<scenario> picks what to show). Never in production.
 *
 * The names are our own invented cast (docs/test-scripts/), never real people.
 */
import { plotThreadsWords } from "../content/plot-threads-words";
import type { PlanId } from "../content/pricing";
import type {
  ContinuityHit,
  ContinuityHits,
  DeedQuestions,
  DeedWaiting,
  AccountApi,
  BackupFile,
  Campaign,
  Character,
  ImportProgress,
  Me,
  MyEmail,
  NameChanged,
  NameChange,
  NameThemResult,
  NameThemStep,
  NameKind,
  NameRow,
  MapItem,
  NamesPage,
  NameSource,
  UploadNotice,
  UploadUndo,
  ScriptOffer,
  MatchRow,
  MetItem,
  PlaceWorldRow,
  PrivateScene,
  NamesQuery,
  SmartNamesAnswer,
  Offer,
  Person,
  CampaignName,
  PastSession,
  Recap,
  ReportAnswer,
  ReportDifference,
  ReportContradiction,
  SessionReport,
  RecapChoices,
  RecordingEntry,
  SupportQuestion,
  TranscriptVersion,
  WebEdge,
  WebGraph,
  WebGroup,
  WebLink,
  WebLinkSource,
  KindOffer,
  ToldName,
  WebLinkChange,
  WebNode,
  WebQuery,
  CampaignPage,
  CampaignSettingAnswer,
  OptionalRules,
  GameMaster,
  ChannelPerson,
  ChannelScope,
  GameMasterCandidate,
  GameMasters,
  CharacterSheets,
  SheetAnswer,
  QueuedSetting,
  Timeline,
  WebRevealTarget,
  Reading,
  Waiting,
  MyNpcNote,
  CardSummaryFields,
  NpcPage,
  RuleDecision,
  RuleSharing,
  HeardQuestions,
  RuleUpdate,
  JoinChoices,
  JoinChoose,
  PackUpdates,
  RuleSharingAnswer,
  HouseRuleChange,
  HouseRuleChangeResult,
  RuleSharingChoice,
} from "./api";
import type { AdventureApi, CalendarBody, CalendarDayOne, CalendarDef, RevealProposal, WorldFeelingNote, PartyRecordCharacter, ThreadClue, ThreadClues, ThreadCluesChange, ThreadProgressThread, StoryThreadSuggestion, ThreadCardPart, WorldLanguageNote, WorldPlaceNote, WorldRoadNote, CleanupView, ImportClock, TraitOffer, HandOverQuestion, NameAnswerResult, NameGroupHint, SecretQuestion, PlotThreads, LeaveGroup } from "./api";
import { ApiError, type ClockMark, type WaitingClaim, type WaitingBackstory, type HouseFileRequest, type HouseFileState, type AiFeedRead, type LoreUpload, type LorePdf, type RecapStyle, type RecapStyleAction, type WebLinkKind, type FixAnswer, type FixMode, type PlotIssue, type PlotMessage, type PlotProposal, type WaitingLook, type IconChoice } from "./api";
import { NAME_LIMIT } from "../content/names-words";
import { FEELINGS, type Feeling } from "../content/knows-feeling-words";
import { knowsHowOf, withKnowsHow } from "../content/knows-how-words";
import { MUSTS_LINE_CHARS, MUSTS_MAX_LINES } from "../content/recap-style-words";

/** Found in the built files only if the pretend API was included; check-csp fails a real
 * build that contains it. */
export const MOCK_MARKER = "dmbot-pretend-api-7f3c";

export const scenarios = [
  "signed-out",
  "no-plan",
  "try-it",
  "table",
  "grace",
  "lapsed",
  "offers",
  "free",
  "free-until",
  "free-paying",
  "lost-server",
  "down",
] as const;
export type Scenario = (typeof scenarios)[number];

/** The ?demo= value if it names a scenario, otherwise "table". */
export function pickScenario(value: string | null): Scenario {
  return scenarios.find((s) => s === value) ?? "table";
}

/** Invented optional rules for the pretend API (#2753); the real list comes from the API's catalog. */
const PRETEND_RULES = [
  { id: "pretend-rest", book: "A Pretend Guide", name: "Going without a rest", summary: "After a long day without rest, make a save or gain a level of tiredness." },
  { id: "pretend-bones", book: "A Pretend Guide", name: "Brittle bones", summary: "A hard fall can break a bone." },
  { id: "pretend-cart", book: "Another Pretend Book", name: "Carts and loads", summary: "A cart carries as much as the party can push." },
];

/** Invented people for the pretend game masters (#2768): the first is the plan holder and the person looking. */
const PRETEND_GAME_MASTERS: GameMaster[] = [{ userId: "100000000000000001", name: "Belleros", plan: true, you: true }];
const PRETEND_MEMBERS: GameMasterCandidate[] = [
  { userId: "200000000000000001", name: "Dana" },
  { userId: "200000000000000002", name: "Eli" },
  { userId: "200000000000000003", name: "Fay Merrow" },
];
const GAME_MASTERS_MAX = 5;
/** The pretend list of worlds a game master may pick from (#4292); invented names, the real list is core's and a game master's alone. */
const PRETEND_WORLDS = [
  { key: "pretend_realm", label: "Pretend Realm", description: "Pretendia" },
  { key: "pretend_vale", label: "Pretend Vale", description: "The Vale" },
];
/** The pretend list of people added by hand to those who see a campaign's channels (#3894): one is already on it. */
const PRETEND_BY_HAND: ChannelPerson[] = [{ userId: "200000000000000009", name: "Gus Thornfield" }];
const CHANNEL_PEOPLE_MAX = 25;

const user: Person = { id: "100000000000000001", name: "Belleros" };

const campaigns: Campaign[] = [
  {
    id: "cmp-brynwater",
    ref: "100.cmp1",
    name: "The Brynwater Crossing",
    serverName: "Thursday Table",
    lastPlayedAt: "2026-10-02T19:30:00Z",
    status: "active",
    role: "owner",
    // The card's facts (#2460).
    live: true,
    sessions: 12,
    hoursPlayed: 41.5,
    players: 4,
    npcs: 27,
    startedAt: "2026-03-14T18:00:00Z",
    // A test server: importing is on here though the site's own switch is off (#2260).
    importsOn: true,
  },
  {
    id: "cmp-ashen",
    ref: "100.cmp2",
    name: "Ashen Crown",
    serverName: "Gorrak's Hall",
    lastPlayedAt: null,
    status: "paused",
    role: "owner",
  },
  {
    id: "cmp-varrow",
    ref: "100.cmp3.cp-co",
    name: "Shrine of Varrow",
    serverName: "Thursday Table",
    lastPlayedAt: "2026-09-25T18:00:00Z",
    status: "active",
    role: "co-dm",
    sessions: 3,
    hoursPlayed: 9,
    players: 3,
  },
  // A campaign the person plays in (#2460): a card with no DM tools.
  {
    id: "cmp-lantern",
    ref: "100.cmp4",
    name: "The Lantern Road",
    serverName: "Thursday Table",
    lastPlayedAt: "2026-09-18T18:00:00Z",
    status: "active",
    role: "player",
    sessions: 5,
    hoursPlayed: 15.5,
    players: 5,
    npcs: 8,
    startedAt: "2026-06-01T18:00:00Z",
  },
];

const servers = [
  {
    id: "200000000000000001",
    name: "Thursday Table",
    hasDmbot: true,
    canLink: false,
    installedByYou: true,
  },
  {
    id: "200000000000000002",
    name: "Quillon's Corner",
    hasDmbot: false,
    canLink: false,
    installedByYou: false,
  },
  {
    id: "200000000000000003",
    name: "Brynwater Players",
    hasDmbot: true,
    canLink: true,
    installedByYou: false,
  },
];

export const candidates: Person[] = [
  { id: "100000000000000002", name: "Oskar Vane" },
  { id: "100000000000000003", name: "Mirelle" },
];

/** Hand-overs for the "offers" scenario (#614). "offer-full" is refused: no free slot. */
export const incomingOffers: Offer[] = [
  {
    id: "offer-ember",
    campaignId: "cmp-ember",
    campaignName: "Embers of Caldry",
    serverName: "Quillon's Corner",
    personName: "Oskar Vane",
    expiresAt: "2026-10-14T18:00:00Z",
  },
  {
    id: "offer-full",
    campaignId: "cmp-tidewatch",
    campaignName: "Tidewatch",
    serverName: "Brynwater Players",
    personName: "Mirelle",
    expiresAt: "2026-10-12T18:00:00Z",
  },
];

export const outgoingOffer: Offer = {
  id: "offer-ashen",
  campaignId: "cmp-ashen",
  campaignName: "Ashen Crown",
  serverName: "Gorrak's Hall",
  personName: "Mirelle",
  expiresAt: "2026-10-13T18:00:00Z",
};

export const characters: Character[] = [
  {
    serverName: "Thursday Table",
    campaign: "The Brynwater Crossing",
    name: "Testa",
    classLine: "Bard 2",
    level: 2,
    maxHp: 14,
    ac: 13,
    sheetLink: null,
    typedIn: true,
    readAt: "2026-10-02T19:30:00Z",
  },
  {
    serverName: "Gorrak's Hall",
    campaign: "Ashen Crown",
    name: "Brannoch",
    classLine: "Ranger 3 / Druid 3",
    level: 6,
    maxHp: 52,
    ac: 16,
    sheetLink: "https://sheets.example/characters/12345678",
    typedIn: false,
    readAt: "2026-10-03T10:00:00Z",
  },
];

export const recording: RecordingEntry[] = [
  {
    serverId: "srv-thursday",
    serverName: "Thursday Table",
    agreedOn: "2026-09-20",
    on: true,
  },
  {
    serverId: "srv-gorrak",
    serverName: "Gorrak's Hall",
    agreedOn: "2026-08-02",
    on: true,
  },
];

export function scenarioMe(scenario: Scenario): Me | null {
  const base = {
    user,
    campaigns,
    servers,
    recording,
    dmbotId: "1P0Z4F6N2K9",
    discordAccounts: [
      { key: "d1", name: "Mira (main)", current: true, canRemove: true },
      { key: "d2", name: "Mira on the phone", current: false, canRemove: true },
    ],
    experiencePoints: 1245,
    canMove: false,
    canSupport: false,
    offers: { incoming: [], outgoing: [] },
  };
  switch (scenario) {
    case "signed-out":
    case "down":
      return null;
    case "no-plan":
      return { ...base, plan: null, campaigns: [] };
    case "try-it":
      return {
        ...base,
        canSupport: true,
        campaigns: campaigns.slice(0, 1),
        plan: {
          id: "try-it",
          status: "active",
          hoursUsed: 2.4,
          hoursCap: 8,
          renewsOn: "2026-11-01",
          graceEndsOn: null,
        },
      };
    case "table":
      return {
        ...base,
        canMove: true,
        canSupport: true,
        plan: {
          id: "table",
          status: "active",
          hoursUsed: 11.2,
          hoursCap: 18,
          renewsOn: "2026-10-14",
          graceEndsOn: null,
        },
      };
    case "lost-server":
      // The table plan, plus a campaign of yours on a server DMbot can't reach any more (#2555).
      return {
        ...base,
        canMove: true,
        canSupport: true,
        campaigns: [
          ...campaigns,
          { id: "cmp-hollow", ref: "300.cmp9", name: "Lost Hollow", serverName: "", lastPlayedAt: null, status: "paused", role: "owner", serverReachable: false },
        ],
        plan: { id: "table", status: "active", hoursUsed: 11.2, hoursCap: 18, renewsOn: "2026-10-14", graceEndsOn: null },
      };
    case "grace":
      return {
        ...base,
        plan: {
          id: "two-tables",
          status: "grace",
          hoursUsed: 30,
          hoursCap: 43,
          renewsOn: "2026-10-14",
          graceEndsOn: "2026-10-12",
        },
      };
    case "lapsed":
      return {
        ...base,
        plan: {
          id: "table",
          status: "lapsed",
          hoursUsed: 0,
          hoursCap: 18,
          renewsOn: null,
          graceEndsOn: null,
        },
      };
    case "free":
      return { ...base, plan: null, access: { kind: "free" } };
    case "free-until":
      return {
        ...base,
        plan: null,
        access: { kind: "free", endsOn: "2026-12-31" },
      };
    case "free-paying":
      return {
        ...base,
        plan: {
          id: "table",
          status: "active",
          hoursUsed: 3,
          hoursCap: 18,
          renewsOn: "2026-10-14",
          graceEndsOn: null,
        },
        access: { kind: "free", stillPaying: true, paidPlan: "Table" },
      };
    case "offers":
      return {
        ...base,
        offers: {
          incoming: incomingOffers,
          outgoing: [outgoingOffer],
          closed: [{ id: "offer-closed", campaignName: "Lanternfall", serverName: "Quillon's Corner" }],
        },
        plan: {
          id: "two-tables",
          status: "active",
          hoursUsed: 6,
          hoursCap: 43,
          renewsOn: "2026-10-14",
          graceEndsOn: null,
        },
      };
  }
}

/** Two pretend recaps for the DM's review page (#1386): one ready, one posted. */
export function mockRecaps(): Recap[] {
  const base = {
    campaign: "The Brynwater Crossing",
    serverName: "Thursday Table",
    gameDay: null,
    state: "ready",
    working: false,
    error: "",
    recapEmail: { address: "dm@example.com", source: "signin", on: true } as const,
    audio: {
      state: "off",
      error: "",
      current: false,
      canAskAgain: false,
    } as const,
  };
  return [
    {
      ...base,
      ref: "200000000000000001.cmp1.1791000000",
      sessionAt: 1791000000,
      sessionNumber: 4,
      sessionSeconds: 2 * 3600 + 35 * 60,
      status: "draft",
      title: "The ferry at dusk",
      text: "The party crossed the Brynwater at dusk.\n\nThe ferryman asked Ka'zeth for a story, not coin.",
      summary:
        "[music: calm] The party crossed the Brynwater at dusk.\n\nThe ferryman asked Ka'zeth for a story, not coin.",
      housekeeping: [
        "Mira is down to 4 hit points.",
        "The party owes the ferryman a story.",
      ],
      toConfirm: ["Brynwater Ferry"],
      // Who was in each scene (#2577); scene 3's first save finds the recap changed (`stale`).
      beats: [
        { n: 1, present: ["Mira", "Tavian"] },
        { n: 2, present: [] },
        { n: 3, present: ["Brannoch"] },
      ],
      characters: ["Mira", "Tavian", "Brannoch"],
      canMakeAgain: true,
      canEdit: true,
      canPost: true,
      canTryAgain: true,
      triesLeft: 2,
      canDrop: true,
      approval: { approved: false, choice: "", approvedAt: null, canApprove: true },
      share: { on: false, path: null },
    },
    {
      ...base,
      ref: "200000000000000001.cmp1.1790000000",
      share: { on: false, path: null },
      sessionAt: 1790000000,
      status: "posted",
      title: "The vault door",
      text: "The vault stayed shut.",
      summary: "The vault stayed shut.",
      housekeeping: [],
      beats: [{ n: 1, present: ["Mira"] }],
      canEdit: false,
      canPost: false,
      canTryAgain: false,
      triesLeft: 2,
      canDrop: false,
    },
    // Written but unchecked for 3 days (#2297): the draft to read, one sentence marked.
    {
      ...base,
      ref: "200000000000000001.cmp9.1789000000",
      campaign: "The Quiet Choir",
      share: { on: false, path: null },
      sessionAt: 1789000000,
      status: "draft",
      state: "prose",
      working: true,
      waitingForCheck: true,
      title: "",
      text: "",
      summary: "",
      housekeeping: [],
      canEdit: false,
      canPost: false,
      canTryAgain: false,
      triesLeft: 2,
      canDrop: true,
      uncheckedSince: 1788000000,
      uncheckedDraft: [
        "The party reached the river at dusk.",
        "Mira kept quiet because she feared the ferryman.",
        "They crossed after he asked for a story.",
      ],
      uncheckedSentences: [2],
      canApproveUnchecked: true,
      textHash: "hash-of-the-draft",
    },
  ];
}

/** What the import preview and start say about recaps (#2229): a campaign whose address ends in
 * `.recaps-off`, `.recaps-campaign_off`, `.recaps-plan` or `.recaps-unknown` gets that case, any
 * other can have recaps. */
function recapFacts(ref: string): { recapsPossible: boolean; recapsWhy?: "off" | "campaign_off" | "plan" } {
  const why = /\.recaps-([a-z_]+)$/.exec(ref)?.[1];
  if (why === "unknown") return { recapsPossible: false };
  if (why === "off" || why === "campaign_off" || why === "plan") return { recapsPossible: false, recapsWhy: why };
  return { recapsPossible: true };
}


/** The pretend campaign behind the Names page (#2295): about fifty names across the kinds, some secret,
 * some with other names. Which view comes back depends on the campaign's address: ending in
 * `.names-manager` is a server manager who isn't a DM of it (no secret names, nothing to change), and
 * `.names-none` is someone who may not see the list (not found). Any other address is a DM. */
const NAME_KINDS: { key: string; label: string }[] = [
  { key: "npc", label: "NPCs" },
  { key: "player_character", label: "PCs" },
  { key: "place", label: "Places" },
  { key: "group", label: "Groups" },
  { key: "item", label: "Items" },
  { key: "event", label: "Events" },
];

// What the pretend meaning search "knows" about a few names, and words that mean the same: a stand-in for
// the real embeddings (#2733), so the page can be built and tested before they exist.
const MEANINGS: Record<string, string> = {
  "Mira Voss": "ferrywoman boatwoman river friend of Captain Brask",
  "Captain Brask": "soldier guard captain friend of Mira Voss leader of Brask's Company",
  "The Tide Wardens": "sea guards tide watchers soldiers",
  "Ashen Crown Keep": "castle fortress stronghold burned ruin",
  "Sister Ilse": "priest cleric nun temple healer",
  Stormglass: "weather glass storm magic item",
};
const SAME_MEANING = [
  ["priest", "cleric", "nun", "holy", "temple"],
  ["castle", "fortress", "keep", "stronghold"],
  ["ferry", "ferrywoman", "boatwoman", "boat"],
  ["soldier", "guard", "guards", "warden", "wardens", "captain"],
];
const STOP = new Set(["of", "the", "a", "an", "and", "to", "is", "who", "that"]);
function meaningTokens(text: string): Set<string> {
  const out = new Set<string>();
  for (const w of text.toLowerCase().split(/[^a-z']+/)) {
    if (!w || STOP.has(w)) continue;
    out.add(w);
    for (const group of SAME_MEANING) if (group.includes(w)) group.forEach((g) => out.add(g));
  }
  return out;
}

function startNames(): NameRow[] {
  const people = ["Mira Voss", "Aldric Thorn", "Sister Ilse", "Captain Brask", "Old Pell", "Tamsin Reed", "Gorrak", "The Ferryman", "Lady Orsolya", "Dunmar", "Hobb Fenwick", "Yselle", "Corvin", "Brother Anselm", "Nadia Quill"];
  const places = ["Brynwater Crossing", "The Gilded Hook", "Ashen Crown Keep", "Varrow Shrine", "Saltmarsh", "Greywatch", "The Low Docks", "Thorn Hollow", "Windmere"];
  const groups = ["The Tide Wardens", "Red Lantern Guild", "House Orsolya", "The Quiet Choir", "Brask's Company"];
  const items = ["The Brass Compass", "Voss's Ledger", "Shrine Key", "Stormglass", "The Ferrywoman's Token"];
  const events = ["The Night of Lanterns", "The Flooding", "The Council at Greywatch"];
  const rows: NameRow[] = [];
  const add = (kind: string, names: string[], npc: boolean): void => {
    for (const name of names) {
      const n = rows.length + 1;
      rows.push({
        id: `n${n}`,
        name,
        kind,
        others: n % 4 === 0 ? [`${name.split(" ")[0]}`, `${name} the Elder`] : n % 7 === 0 ? [`${name.split(" ").pop()}`] : [],
        secret: n % 9 === 0,
        npcId: npc ? `n${n}` : null,
        mentions: ((n * 7) % 11) + 1,
      });
    }
  };
  add("npc", people, true);
  add("place", places, false);
  add("group", groups, false);
  add("item", items, false);
  add("event", events, false);
  // A long name and a long unbroken word, for the layout checks.
  rows.push({ id: `n${rows.length + 1}`, name: "Ser Alaric-of-the-Many-Hills-and-Rivers-Beyond-the-Greywatch-Wall", kind: "npc", others: ["Alaric-of-the-Many-Hills-and-Rivers-Beyond-the-Greywatch-Wall-Elder-Brother"], secret: false, npcId: `n${rows.length + 1}` });
  return rows;
}

function namesView(ref: string): "dm" | "manager" | "none" {
  if (/\.names-none$/.test(ref)) return "none";
  if (/\.names-manager$/.test(ref)) return "manager";
  return "dm";
}

/** The pretend campaign behind the Story Graph (#2324): the Names page's names joined by a few
 * made-up connections, so every ring has something in it. `.web-big` makes a campaign of 350 names
 * (the page warns before drawing it), `.web-manager` a server manager who isn't a DM (no secrets, no
 * editing) and `.web-none` someone who may not see it (not found). */
interface WebState {
  nodes: WebNode[];
  /** Each connection belongs to a pair (a, b) and has an order: later is newer. */
  links: {
    id: string;
    a: string;
    b: string;
    words: string;
    secret: boolean;
    direction: WebLink["direction"];
    revealed?: boolean;
    belief?: WebLink["belief"];
    pinned?: boolean;
    assumed?: boolean;
    check?: string;
    quote?: string;
    line?: number;
  }[];
  nextLink: number;
}

/** The kind of a pretend connection, from its words: family, friends and allies, groups, work, other. */
function pretendKind(words: string): WebLinkKind {
  if (/grew up with|kin|family/.test(words)) return "family";
  if (/trusts|works with|friend/.test(words)) return "ally";
  if (/member|guild|order/.test(words)) return "group";
  if (/serves|guards|owes/.test(words)) return "work";
  return "other";
}

function startWeb(big: boolean, lonely = false): WebState {
  const base = startNames();
  const nodes: WebNode[] = base.map((n) => ({ id: n.id, name: n.name, kind: n.kind, secret: n.secret }));
  if (big) {
    for (let i = nodes.length; i < 350; i += 1) nodes.push({ id: `n${i + 1}`, name: `Villager ${i + 1}`, kind: "npc", secret: false });
  }
  const words = ["works with", "owes a debt to", "is afraid of", "guards", "trusts", "serves", "is hunting", "grew up with"];
  const links: WebState["links"] = [];
  const connect = (a: number, b: number, secret = false): void => {
    if (a === b || a >= nodes.length || b >= nodes.length) return;
    const id = `l${links.length + 1}`;
    links.push({ id, a: nodes[a]!.id, b: nodes[b]!.id, words: words[links.length % words.length]!, secret, direction: links.length % 5 === 0 ? "both" : "a-b" });
  };
  for (let i = 0; i < nodes.length; i += 1) {
    connect(i, (i + 1) % nodes.length);
    if (i % 3 === 0) connect(i, (i * 7 + 3) % nodes.length, i % 9 === 0);
  }
  // A big campaign has hubs everyone is tied to, so a few steps out reach nearly every name.
  if (big) for (let i = 12; i < nodes.length; i += 1) connect(i, i % 40);
  // Two connections between one pair, one of them secret: the line says "(+1)".
  connect(0, 1, true);
  connect(0, 1);
  // Not revealed to the players yet (#2405): two names and one connection that comes from a backstory.
  for (const i of [3, 8]) if (nodes[i]) nodes[i]!.revealed = false;
  const byId = (id: string) => links.find((l) => l.id === id);
  // One connection the DM pinned as 100% truth (#2448).
  const l2 = byId("l2");
  if (l2) l2.pinned = true;
  // DMbot's check on one connection (#2859): the DM's full view only.
  const l3 = byId("l3");
  if (l3) l3.check = "DMbot matched this name from your text.";
  const l4 = byId("l4");
  if (l4) l4.revealed = false;
  // Theories the party holds: one it is unsure of, one it is wrong about (full view marks that).
  // Two ordinary connections between names everyone can see, so a player's view has them too.
  const plain = links.filter((l) => {
    const ends = [l.a, l.b].map((id) => nodes.find((n) => n.id === id));
    const pairs = links.filter((o) => (o.a === l.a && o.b === l.b) || (o.a === l.b && o.b === l.a));
    return !l.secret && l.revealed !== false && pairs.length === 1 && ends.every((n) => n && !n.secret && n.revealed !== false);
  });
  // The first the party is wrong about (full view says so); the second is only a hunch.
  if (plain[0]) plain[0].belief = { confidence: 0.6, status: "Party theory", contradicted: true };
  if (plain[1]) plain[1].belief = { confidence: 0.3, status: "Accusation" };
  // A young campaign (#2632): most names have no connection yet, and a second small group stands apart.
  if (lonely) {
    const extra: WebNode[] = [
      { id: "lone-mill", name: "Old Mill", kind: "place", secret: false },
      { id: "lone-tree", name: "Hollow Tree", kind: "place", secret: false },
      { id: "lone-venn", name: "Brother Venn", kind: "npc", secret: false },
      { id: "lone-wardens", name: "The Wardens", kind: "group", secret: false },
      { id: "pair-brask", name: "Brask", kind: "npc", secret: false },
      { id: "pair-ford", name: "Tolle Ford", kind: "place", secret: false },
    ];
    nodes.push(...extra);
    links.push({ id: "lp1", a: "pair-brask", b: "pair-ford", words: "lives at", secret: false, direction: "a-b" });
  }
  return { nodes, links, nextLink: links.length + 1 };
}

// What the characters learned, waiting in a pretend campaign (#3863 step 2): a player's, a guess, and one already known.
function pretendReveals(): RevealProposal[] {
  return [
    { id: "rv-player", who: "Tavin", what: "the ferryman owes the mill a favour", how: "overheard at the ford", player: true, guessing: false },
    { id: "rv-guess", who: "Mira", what: "the cellar door is trapped", how: "guessed from a sound", player: false, guessing: true },
    { id: "rv-known", who: "Brynn", what: "the heir is alive", how: "a rumour in the tavern", player: false, guessing: false },
  ];
}

/** Six heads-ups from this session in the pretend campaign (#3695): a clash, an ended one, a pinned one, a secret clue with a list and one without, and one more clash. */
function pretendContinuity(): ContinuityHit[] {
  const at = { subject: "", relationship: "", object: "", details: "" };
  const now = (subject: string, relationship: string, object: string) => ({ ...at, subject, relationship, object });
  return [
    { id: "c1".repeat(16), kind: "clash", level: "probable", name: "Captain Brask", now: now("Captain Brask", "is", "at the ferry"), earlier: null, earlierWords: "Brask is in the keep", nowWords: "Captain Brask is at the ferry", ended: null, earlierSession: 2, quote: "Brask was in the keep", pinned: false, learner: null, listed: null, choice: "story_changed" },
    { id: "c2".repeat(16), kind: "ended", level: "likely", name: "Old Pell", now: now("Old Pell", "is", "alive"), earlier: null, earlierWords: null, nowWords: "Old Pell is alive", ended: "dead", earlierSession: 1, quote: "Pell died at the mill", pinned: false, learner: null, listed: null, choice: "alive_after_all" },
    { id: "c3".repeat(16), kind: "clash", level: "possible", name: "Tamsin Reed", now: now("Tamsin Reed", "lives", "in Greywatch"), earlier: null, earlierWords: "Tamsin lives in the hills", nowWords: "Tamsin Reed lives in Greywatch", ended: null, earlierSession: null, quote: null, pinned: true, learner: null, listed: null, choice: "still_here" },
    { id: "c4".repeat(16), kind: "knows_a_secret", level: "likely", name: "the cellar key", now: now("Mira Voss", "knows", "the cellar key"), earlier: null, earlierWords: null, nowWords: "Mira Voss knows the cellar key", ended: null, earlierSession: null, quote: null, pinned: false, learner: "Brewner", listed: ["Mira Voss"], choice: "they_learned_it" },
    { id: "c5".repeat(16), kind: "knows_a_secret", level: "probable", name: "the mill plan", now: now("Aldric Thorn", "knows", "the mill plan"), earlier: null, earlierWords: null, nowWords: "Aldric Thorn knows the mill plan", ended: null, earlierSession: null, quote: null, pinned: false, learner: null, listed: null, choice: "they_learned_it" },
    { id: "c6".repeat(16), kind: "clash", level: "possible", name: "Sister Ilse", now: now("Sister Ilse", "is", "in the crypt"), earlier: null, earlierWords: "Ilse left the abbey", nowWords: "Sister Ilse is in the crypt", ended: "destroyed", earlierSession: 3, quote: null, pinned: false, learner: null, listed: null, choice: "story_changed" },
  ];
}
/** Two deeds the party did in the pretend campaign (#3591): ids are 32 hex characters, as the page sends them. */
function pretendDeeds(): (DeedWaiting & { done: boolean })[] {
  return [
    { id: "a1".repeat(16), doer: "Mira Voss", text: "pulled Tavin out of the river", viewers: ["Tavin"], effect: "Helped them", kind: "rescue", done: false },
    { id: "b2".repeat(16), doer: "Captain Brask", text: "turned away the ferrymen at dusk", viewers: ["Old Pell", "Tamsin Reed"], effect: "Annoyed them", kind: "", done: false },
  ];
}
// The "Still in the party?" questions waiting in a pretend campaign (#4895): one death, one goodbye with two in it.
function pretendLeaveGroups(): LeaveGroup[] {
  return [
    { group: "dead-okthandom", kind: "died", characters: [{ id: "lv-okthandom", name: "Okthandom" }] },
    {
      group: "bye-tavin",
      kind: "leave",
      characters: [
        { id: "lv-tavin", name: "Tavin" },
        { id: "lv-brynn", name: "Brynn Ashwood-of-the-Northern-Wastes" },
      ],
    },
  ];
}

// The open plot threads (#3696, slice 1): in play first, then resolved or dropped; one stalled, one promise, one with no state yet.
function pretendPlotThreads(): PlotThreads {
  return {
    after: 3,
    stalledCount: 1,
    total: 4,
    threads: [
      {
        id: "a1".repeat(16), name: "The drowned bell", kind: "thread", state: "active", stateWords: "Happening now",
        history: ["Open (Session 2)", "checked, still going (Session 4)"],
        involved: [{ id: "pc-cerric", name: "Cerric", role: "quest giver" }, { id: "npc-tavin", name: "Tavin", role: "" }],
        movers: [{ id: "pc-cerric", name: "Cerric", endsIt: false, session: 4 }],
        cameFrom: [{ id: "b2".repeat(16), name: "The river mill" }], ledTo: [{ id: "c3".repeat(16), name: "The bell tower" }],
        promise: null, quiet: 0, stalled: false,
      },
      {
        id: "d4".repeat(16), name: "Mira's word to the guard", kind: "promise", state: "open", stateWords: "Promised",
        history: ["Open (Session 3)"],
        involved: [{ id: "pc-mira", name: "Mira", role: "" }],
        movers: [], cameFrom: [], ledTo: [],
        promise: { by: ["Mira"], to: ["Guard 1"], due: "before the next full moon" }, quiet: 1, stalled: false,
      },
      {
        id: "e5".repeat(16), name: "The missing courier", kind: "quest", state: "hinted", stateWords: "Hinted",
        history: ["Hinted (Session 1)"],
        involved: [], movers: [], cameFrom: [], ledTo: [],
        promise: null, quiet: 3, stalled: true,
      },
      {
        id: "f6".repeat(16), name: "The hooded stranger", kind: "mystery", state: null, stateWords: "",
        history: [],
        involved: [], movers: [], cameFrom: [], ledTo: [],
        promise: null, quiet: 0, stalled: false,
      },
    ],
  };
}

/** The pretend names a DM may look at the web as (#2999): two player characters first, then NPCs. */
const PRETEND_VIEWERS: { id: string; name: string; kind: "pc" | "npc"; group: "party" | "left" | "other"; note?: string }[] = [
  { id: "pc-cerric", name: "Cerric", kind: "pc", group: "party" },
  { id: "pc-mira", name: "Mira", kind: "pc", group: "party" },
  { id: "npc-tavin", name: "Tavin", kind: "npc", group: "left", note: "Retired" },
  ...Array.from({ length: 28 }, (_, i) => ({ id: `npc-guard-${i + 1}`, name: `Guard ${i + 1}`, kind: "npc" as const, group: "other" as const })),
];

function webView(ref: string): "dm" | "manager" | "none" {
  if (/\.web-none$/.test(ref)) return "none";
  if (/\.web-(manager|player|private|open)$/.test(ref)) return "manager"; // not a DM
  return "dm";
}

/** Who may see the DM screen's things in a pretend campaign (#2405): `.web-private` is the DM only,
 * `.web-open` everyone, anything else lets players peek. */
function webVisibility(ref: string): "private" | "peek" | "open" {
  return /\.web-private$/.test(ref) ? "private" : /\.web-open$/.test(ref) ? "open" : "peek";
}

/** The pretend readings (#2412): `r-gone` is not waiting any more when answered, `r-busy` can't be written now. */
function pretendReadings(): Reading[] {
  const base = { why: null, waitingOn: [] as string[], canPlace: true, sessionAt: 1791000000, liar: null };
  return [
    { ...base, id: "r1", rule: "theory", who: "the party", statement: "Mira Voss took the key", sureness: "fairly sure" },
    { ...base, id: "r2", rule: "reveal", who: "Rook", statement: "Roan is the one who warned the harbour", sureness: "seen" },
    { ...base, id: "r-gone", rule: "accusation", who: "the party", statement: "Brannoch burned the ferry", sureness: "doubtful" },
    { ...base, id: "r-busy", rule: "false_clue", who: "the DM's view", statement: "Far Hall hid the second key", sureness: "false" },
    { ...base, id: "r-name", rule: "theory", who: "the party", statement: "Newcomer sent the letter", sureness: "a guess", canPlace: false, why: "name_first", waitingOn: ["Newcomer"] },
    { ...base, id: "r-lie", rule: "lie", who: "Rook", liar: "Valyra", statement: "The ferryman sold the map", sureness: "a guess" },
    { ...base, id: "r-lie-unknown", rule: "lie", who: "the party", statement: "The innkeeper hid the ledger", sureness: "a guess" },
    { ...base, id: "r-plot", rule: "plot", who: "the DM's view", statement: "The ferryman plans to sink the barge", sureness: "secret plot" },
  ];
}

/** The pretend lineage and class questions (#3946): a lineage that changes one, and a class that adds one. */
function pretendHandOvers(): HandOverQuestion[] {
  return [
    { item: "a".repeat(32), itemName: "Frost Brand", older: "b".repeat(32), olderName: "Claude", newer: "c".repeat(32), newerName: "Belleros", predicate: "owns", olderTie: "d".repeat(32), newerTie: "e".repeat(32), madeAt: 1_800_000_000 },
    { item: "f".repeat(32), itemName: "the Lantern of Ash", older: "1".repeat(32), olderName: "Mira Voss", newer: "2".repeat(32), newerName: "Okra", predicate: "carries", olderTie: "3".repeat(32), newerTie: "4".repeat(32), madeAt: 1_800_000_100 },
  ];
}

/** The pretend 🧵 Progress to check threads (#4616): one heard in one session with a date, one heard in two with none. */
function pretendThreadProgress(): ThreadProgressThread[] {
  return [
    {
      id: "t1",
      name: "Find Garret",
      kind: "quest",
      sessions: 1,
      sessionAt: 1790000000,
      more: 0,
      lines: [
        { id: "a".repeat(32), text: "New · In the way: the cave is trapped" },
        { id: "b".repeat(32), text: "Done: find Garret" },
        { id: "c".repeat(32), text: "This thread: happening now" },
      ],
    },
    { id: "t2", name: "Free the Mill", kind: "quest", sessions: 2, sessionAt: null, more: 0, lines: [{ id: "d".repeat(32), text: "Clue found: the torn letter (by Ash)" }] },
  ];
}

/** The pretend 🤫 Known or secret? questions (#4598): a narrowing and a reveal, the words as the API gives them. */
function pretendSecretQuestions(): SecretQuestion[] {
  return [
    {
      id: "q1",
      kind: "narrow",
      heading: "Bob Tamsin is an ally of Ilsa sounds like a secret, but your players already know it.",
      source: `From "Tavin's tale, 3 Nov".`,
      keep: { label: "Keep it known", says: "Keep it known: nothing changes, and DMbot won't ask this again.", done: "Left as known. DMbot won't ask about this again." },
      make: { label: "Make it secret", says: "Make it secret: this connection is hidden from your players in DMbot. Undo takes it back.", done: "Done: Bob Tamsin is an ally of Ilsa is a secret now. Undo takes it back." },
    },
    {
      id: "q2",
      kind: "reveal",
      heading: "Your players know the name Old Bob. Only you know it is Bob Tamsin.",
      source: "",
      keep: { label: "Keep it secret", says: "Keep it secret: they don't learn it is Bob Tamsin, and DMbot won't ask this again.", done: "Kept secret. DMbot won't ask about this again." },
      make: { label: "Let them know", says: "Let them know: your players learn that Old Bob is Bob Tamsin. Undo takes it back.", done: "Done: your players now know Old Bob is Bob Tamsin. Undo takes it back." },
    },
  ];
}

function pretendTraitOffers(): TraitOffer[] {
  return [
    { entity: "e1", who: "Torvin", kind: "species", name: "Dwarf", key: "dwarf", known: true, edition: "2024", current: "Human", classes: [], upload: "Notes, 9 Nov", quote: "Torvin Ashgrove is a dwarf of the northern holds." },
    { entity: "e2", who: "Mira Voss", kind: "class", name: "Cleric", key: "cleric", known: true, edition: "2024", current: null, classes: ["Fighter"], upload: "", quote: "" },
    { entity: "e3", who: "Brewner", kind: "language", name: "Giant", key: "giant", known: true, edition: "2024", current: null, classes: [], upload: "Session 4 notes", quote: "Brewner speaks Giant, the tongue of the hill clans." },
  ];
}

/** A pretend API with in-memory state. `calls` records what the page asked for. */
/** The pretend list of what waits for the DM, a fresh copy for each campaign the page opens. A campaign ref ending
 * `.shown-held` also has two claims: a yes on one the bot shows to the players, and one it keeps hidden (#3974, #3986). */
function pretendWaiting(ref = ""): Waiting {
  // A companion claim (#5348), only for a campaign whose ref ends `.companion`: its keep is refused by the companion rule.
  const companion: WaitingClaim[] = ref.endsWith(".companion")
    ? [{ id: "c-companion", statement: "Glyph travels with Cerric", canSecret: false, means: "a companion who goes along, like a hireling, a familiar or a rescued prisoner" }]
    : [];
  // A visit claim (#5400), only for a campaign whose ref ends `.visit`: the question the API words as Discord's card does.
  const visit: WaitingClaim[] = ref.endsWith(".visit")
    ? [{ id: "c-visit", statement: "Mira Voss went to Far Hall", canSecret: true, question: "Mira Voss was in Far Hall on Day 3? The party learned it on Day 5 (session of 14 Nov)." }]
    : [];
  // An upload's visit (#4585), only for a campaign whose ref ends `.upvisit`: the question the API words as Discord's card does.
  const upVisit: WaitingBackstory[] = ref.endsWith(".upvisit")
    ? [{ id: "b-visit", subject: "Bram", object: "Veldmoor", how: "was in", secret: false, upload: "Bram's backstory", ready: true, waitingOn: [], question: "Bram went to Veldmoor: in Bram's backstory?" }]
    : [];
  const shownHeld: WaitingClaim[] = ref.endsWith(".shown-held")
    ? [
        { id: "c3-shown", statement: "Tavin is Mira's cousin", canSecret: false },
        { id: "c4-held", statement: "Mira Voss grew up in Far Hall", canSecret: false },
        { id: "c5-scene", statement: "The Ferryman sold Mira the map", canSecret: false },
        { id: "c6-split", statement: "Roan heard the bell in the tower", canSecret: false },
      ]
    : [];
  return {
    claims: [
      ...companion,
      ...visit,
      {
        id: "c1",
        statement: "Mira Voss knows Far Hall",
        canSecret: true,
        at: 1791000000,
        startingFeeling: "🤔 **Mithral Keep** (Tala's home) is unfriendly toward dwarves, and **Brewner** is a dwarf. You decide how they feel.",
      },
      { id: "c2", statement: "Roan is dead", canSecret: false },
      ...shownHeld,
    ],
    backstory: [
      { id: "b1", subject: "Rook", object: "Far Hall", how: "knows", secret: false, upload: "Lore, 24 Oct", ready: true, waitingOn: [], quote: "Rook has been to Far Hall." },
      { id: "b2", subject: "Rook", object: "Mira Voss", how: "grew up with", secret: true, upload: "Lore, 24 Oct", ready: true, waitingOn: [], check: "DMbot wasn't sure who the text means. Please check." },
      { id: "b3", subject: "Rook", object: "Newcomer", how: "knows", secret: false, upload: "Lore, 24 Oct", ready: false, waitingOn: ["Newcomer"] },
      { id: "b4", subject: "Mira Voss", object: "Harrow's Keep", how: "grew up in", secret: false, upload: "", ready: true, waitingOn: [] },
      ...upVisit,
    ],
    which: [
      {
        id: "w1", word: "Mara", other: "Rook", otherIsSubject: true, how: "knows", secret: false, upload: "Lore, 24 Oct",
        candidates: [
          { id: "e1", name: "Mara Ashgrove", limited: false },
          { id: "e2", name: "Mara Vell", limited: true },
        ],
        quote: "Rook knows Sister Mara",
      },
    ],
    counts: { claims: 0, backstory: 0, ready: 0, which: 0, all: 0 },
  };
}
/** A campaign ref ending `.ties` has a fact kept for "Which one?" (#3463): two entries share the name Mira. */
function tiesWaiting(): Waiting {
  return {
    claims: [
      {
        id: "t1", statement: "Rook is the sister of Mira", canSecret: true, at: 1791000000,
        choices: [
          {
            side: "object", words: "Mira",
            entries: [
              { id: "e5", name: "Mira", kind: "character", note: "the ferrywoman", tag: "NPC" },
              { id: "e6", name: "Mira", kind: "character", note: "a smuggler's daughter", tag: "NPC · secret" },
            ],
          },
        ],
      },
    ],
    backstory: [],
    which: [],
    counts: { claims: 0, backstory: 0, ready: 0, which: 0, all: 0 },
  };
}
/** A campaign ref ending `.pronoun` has only pronoun questions (#2831): one with a name, one with none. */
function pronounWaiting(): Waiting {
  return {
    claims: [],
    backstory: [],
    which: [
      {
        id: "w2", word: "she", pronoun: true, other: "Rook", otherIsSubject: false, how: "grew up with", secret: false, upload: "Lore, 24 Oct",
        candidates: [{ id: "e3", name: "Mara Ashgrove", limited: false }],
        quote: "She grew up with Rook",
        check: "You chose someone else for this one.",
      },
      { id: "w3", word: "he", pronoun: true, other: "Rook", otherIsSubject: true, how: "knows", secret: false, upload: "Lore, 24 Oct", candidates: [] },
    ],
    counts: { claims: 0, backstory: 0, ready: 0, which: 0, all: 0 },
  };
}
/** The pretend "Fix this line" answers' modes, by answer (#2858). */
const fixes = new Map<string, FixMode>();
/** The sessions and lore the pretend campaign's names are found in (#3675). */
const MOCK_NAME_SOURCES: NameSource[] = [
  { id: "s1", kind: "session", label: "Session 1" },
  { id: "s2", kind: "session", label: "Session 2" },
  { id: "s3", kind: "session", label: "Session 3" },
  { id: "l1", kind: "lore", label: "The Brynwater handout" },
];

/** Which of those a pretend name is found in: spread by its id so every choice shows something different. */
function mockSourcesOf(id: string): string[] {
  const n = [...id].reduce((sum, c) => sum + c.charCodeAt(0), 0);
  return MOCK_NAME_SOURCES.filter((_, i) => (n + i) % 3 !== 0).map((s) => s.id);
}

// "Did they mean…?" questions the mock holds (#4857): a pick or a keep takes its question out of the list.
const HEARD_WAITING: HeardQuestions["questions"] = [
  {
    id: "h1",
    heard: "Vorrun",
    speaker: "Wren",
    options: [
      { index: 0, id: "n1", name: "Vorun" },
      { index: 2, id: "n2", name: "Vorrin the Tall" },
    ],
  },
  { id: "h2", heard: "Sterling", speaker: null, options: [{ index: 1, id: "n3", name: "Sterling Vale" }] },
];
const heardDone = new Set<string>();

export function mockApi(scenario: Scenario): AccountApi & { calls: string[] } {
  const removedClaims = new Map<string, WaitingClaim>(); // answered claims, kept for "Undo all" (#3645)
  const waitingState: Record<string, Waiting> = {}; // (fresh for each pretend API)
  const handOverState: Record<string, { list: HandOverQuestion[]; no: Map<string, HandOverQuestion> }> = {}; // by campaign (#4122)
  const traitState: Record<string, TraitOffer[]> = {}; // the lineage and class questions left, by campaign (#3946)
  const threadClueState: Record<string, ThreadClue[]> = {}; // the clues of a story thread, by campaign and thread (#4625)
  let clueBatch = 0;
  const threadProgressState: Record<string, ThreadProgressThread[]> = {}; // the 🧵 Progress to check threads left, by campaign (#4616)
  const secretState: Record<string, SecretQuestion[]> = {}; // the 🤫 Known or secret? questions left, by campaign (#4598)
  const readingState: Record<string, { list: Reading[]; kept: Map<string, Reading> }> = {}; // (#2412) by campaign
  console.info(MOCK_MARKER, "pretend API in use:", scenario);
  let me = scenarioMe(scenario);
  let failedMove = false; // the move asked for failed: the offer is open again with the reason
  let moveState: "none" | "moving" | "failing" = "none"; // a campaign the bot is moving: `look` says ended meanwhile (#2550)
  let movedIn = 0; // looks at /me before a campaign the bot is moving shows up (#2550)
  let loreNow: LoreUpload | null = null; // the pretend upload (#3022)
  let lorePdfNow: LorePdf | null = null; // the pretend staged lore PDF (#4762)
  // Pretend house-rules file (#2985): `.hf-match` compares equal, `.hf-fail` cannot be read, `.hf-player` is for a non-game-master,
  // `.hf-none` is off. The link is never kept; only its site.
  let houseFileSite = "";
  let houseFilePending = ""; // the site of a link request, set only when the request is done (as the bot would)
  let houseFileNow: HouseFileRequest | null = null;
  let houseFileLooks = 0;
  let loreLooks = 0;
  const adventureRemovals = new Map<string, { document: string; looks: number }>(); // (removing a file of the adventure, #3694 slice C)
  const adventureGone = new Set<string>();
  const adventureMatches = new Map<string, { ref: string; body: Parameters<AdventureApi["adventureMatch"]>[1]; looks: number }>(); // (match names, #3694 slice G1)
  const adventureMatched = new Set<string>();
  const adventureUndoers = new Map<string, () => void>();
  const adventureLinks = new Map<string, Set<string>>(); // (one name's links to the adventure, #3694 slice G2)
  const adventureGuides = new Map<string, { ref: string; job: "read" | "pick" | "clear"; document: string; looks: number }>(); // (Guide me, #3694 slice F)
  const adventurePick = new Map<string, string>();
  const adventureStarts = new Map<string, { ref: string; document: string; looks: number }>(); // (starting a read, #3694 slice E)
  const adventureReading = new Map<string, number>(); // (a started read's progress: it moves each time the list is read)
  const adventureGives = new Map<string, { ref: string; name: string; size: number; looks: number }>(); // (giving a file, #3694 slice D)
  const adventureGiven: { ref: string; name: string; size: number }[] = [];
  const saidJobs = new Map<string, { text: string; looks: number; job: "read" | "use" | "undo"; edit?: string | undefined; partly?: boolean }>(); // (say a connection in words, #5293)
  let quickLooks = 0; // (the half-second counts reads of a running job, #3534 part 3)
  let aiFeedLooks = 0;
  // DMbot's own matches (#3602): two waiting in the table scenario, answered one at a time.
  let metNow: MetItem[] = [
    { id: "a".repeat(32), what: "barbarians", count: 2, sessionStartedAt: 1_700_000_000 },
    { id: "b".repeat(32), what: "rats", count: 0, sessionStartedAt: 1_700_000_000 },
    { id: "c".repeat(32), what: "a wolf", count: 1, sessionStartedAt: 1_699_000_000 },
  ];
  let scenesNow: PrivateScene[] = [
    { id: "d".repeat(32), first: "Rook", second: "Mira Voss", sessionStartedAt: 1_700_000_000, into: 65, minutes: 12, lines: 9 },
    { id: "e".repeat(32), first: "Brynn", second: "Rook", sessionStartedAt: 1_699_000_000, into: 7, minutes: 1, lines: 4 },
  ];
  let matchesNow: MatchRow[] =
    scenario === "table"
      ? [
          { batch: "9001", keepId: "e".repeat(32), keepName: "Old Tam", spelling: "The Ferry Lady", at: 1_790_000_000 },
          { batch: "9002", keepId: "f".repeat(32), keepName: "Mira Voss", spelling: "the smith", at: 1_790_000_100 },
        ]
      : [];
  // "Add all" answers under a finished upload (#3222): each press is an answer the page polls; Undo takes it back.
  const confirmAnswers = new Map<string, { action: "add" | "undo"; counts: Record<string, number>; looks: number; createdAt: number; at: number }>();
  // The pretend recap style (#2985): a change takes effect after two looks, as the bot's would.
  const defaultMusts = [
    ["framing", "Where the session began and how the party felt."],
    ["framing", "Where the party stood when it ended."],
    ["framing", "A cliffhanger, when the session ended on one."],
    ["travel", "Every change of place, with the route and how long it took."],
    ["travel", "A clear step whenever the scene changes."],
    ["travel", "Scouting that gave the party something useful."],
    ["action", "Each fight, and how hard it was."],
    ["action", "Any moment a character nearly died."],
    ["action", "Treasure and items gained or lost."],
    ["plot", "Twists, betrayals and shocking rolls."],
    ["plot", "The new clue or the puzzle solved."],
    ["character", "Moments between the player characters."],
    ["character", "The non-player characters who matter to the story."],
  ] as const;
  // The must-haves (#3329): DMbot's own thirteen until the DM saves a list of their own (`own` set).
  const mustsNow: { own: string[] | null } = { own: null };
  const styleNow = { examples: [{ id: "11", text: "The silver lock clicked and Mira let out her breath." }] as { id: string; text: string }[], notes: [] as { id: string; text: string }[] };
  let speakersNow: { id: string; name: string; lines: number; member?: boolean }[] = [{ id: "-1", name: "Old Pip", lines: 12 }, { id: "-2", name: "The Ferryman", lines: 3 }, { id: "9001", name: "Ash", lines: 5, member: true }];
  const removals = new Map<string, { speaker: string; looks: number; at: number; lines: number }>();
  const styleChanges = new Map<string, { action: RecapStyleAction["action"]; arg: string; looks: number; at: number }>();
  let putBackNow = false; // session 2's left-out stretch has been put back by a DM (#2568)
  const myEmail: MyEmail = {
    address: "dm@example.com",
    source: scenario === "table" ? "payment" : "signin",
    pending: null,
  };
  const memory = startNames();
  // The pretend restores of a backup loaded from the website (#2745), by server.
  interface PretendRestore {
    id: string;
    name: string;
    replacing: boolean;
    wanted: number;
    got: Set<number>;
    without: boolean;
    /** -1 until Load it; then how many looks it has moved on. */
    stageNo: number;
    state: "running" | "done" | "failed";
    failing: boolean;
    campaign: string;
    moved?: number;
  }
  const restores = new Map<string, PretendRestore>();
  let restoreCount = 0;
  // Words DMbot stopped asking about (#3577): the table's own words and the DM's answer.
  const kindOfferRows: KindOffer[] = [
    { words: "sworn on the ashes of", state: "never" },
    { words: "carries the lantern for", state: "later" },
  ];
  // Spellings of a place waiting for a yes or no (#3533): the pretend places "Saltmarsh" and "Greywatch" each have a new spelling.
  const spellingQuestions: { id: string; placeId: string; place: string; spelling: string }[] = [
    { id: "sp1", placeId: "n24", place: "Saltmarsh", spelling: "Salt Marsh" },
    { id: "sp2", placeId: "n25", place: "Greywatch", spelling: "Grey Watch" },
  ];
  // Secret other names and who holds or was told them (#3542): "the guard" is a secret name of the entry n1, held by one
  // player character and told to another.
  const toldRows: ToldName[] = [
    { id: "sn1", name: "the guard", entryId: "n1", holders: [{ id: "pc1", name: "Tavin" }], told: [{ id: "pc2", name: "Wen" }] },
  ];
  // People the story never named (#2803), shown only for a campaign ref ending `.not-named`; what each name/join
  // step changed is kept by the answer id, so an Undo can put it back.
  const unnamedPeople: NameRow[] = [
    { id: "u1", name: "Ken's sister", kind: "not_named", others: [], secret: false, npcId: null, unnamed: true, unnamedWhat: "sister", unnamedAnchor: "Ken", scene: "Ken met her at the harbour <b>market</b> while the party waited for the ferry." },
    { id: "u2", name: "the ferryman's cousin", kind: "not_named", others: [], secret: false, npcId: null, unnamed: true, unnamedWhat: "cousin", unnamedAnchor: "The Ferryman" },
  ];
  const nameSteps = new Map<string, { unnamed: NameRow; named?: NameRow; joined?: { into: NameRow; others: string[] } }>();
  // How each listed name is said (#2317), by the name's id; the id the said-as calls take is `al-<id>`.
  const memorySaid = new Map<string, string | null>();
  // The line the players are told about each name (#3568), by the name's id.
  const playersLines = new Map<string, string>();
  // A place's land, climate and ruler (#4287), by the name's id; the groups the ruler menu offers; and two places' sizes for the climate rule.
  const worldRows = new Map<string, PlaceWorldRow[]>();
  // The pretend Saltmarsh (#4990): its culture is dwarves (strong) and the named Illuskan (some); who lives here is halflings
  // (most) and humans with no share said. Shown to the DM only; a player's read is refused (placeWorld below).
  worldRows.set("n24", [
    { layer: "culture", value: "dwarf", words: "", group: null, groupName: null, how: "strong", part: "", read: false, source: "dm", shown: true, cultureId: null, culture: null },
    { layer: "culture", value: "", words: "", group: null, groupName: null, how: "some", part: "", read: false, source: "dm", shown: true, cultureId: "culture-illuskan", culture: "Illuskan" },
    { layer: "population", value: "halfling", words: "", group: null, groupName: null, how: "most", part: "", read: false, source: "dm", shown: true, cultureId: null, culture: null },
    { layer: "population", value: "human", words: "", group: null, groupName: null, how: "", part: "", read: false, source: "dm", shown: true, cultureId: null, culture: null },
  ]);
  const worldGroups = [{ id: "a".repeat(32), name: "Ten-Towns" }, { id: "b".repeat(32), name: "The Arcane Brotherhood" }];
  // The campaign's named cultures (#4412): a named culture is made by "Something else…" with words, and reused by its id.
  const cultureList: { id: string; name: string }[] = [{ id: "culture-illuskan", name: "Illuskan" }];
  const worldLevel = (name: string): string | null => (name === "Brynwater Crossing" ? "settlement" : name === "Saltmarsh" ? "region" : null);
  // A place's size, kind and setting (#4173), by the name's id: nothing is set until a DM sets it, except "Saltmarsh", which DMbot read as a town.
  const placeFacts = new Map<string, { level: string | null; levelFrom: "read" | "dm" | null; form: "water" | "route" | null; formFrom: "read" | "dm" | null; setting: boolean }>();
  // The card summary (#5051): one character with all three lines, one lore-only, one still being written.
  const cardSummaries: Record<string, CardSummaryFields> = {
    "Mira Voss": {
      who: "A ferrywoman who works the Brynwater crossing.",
      firstMet: "First met: Session 3, 15 Nov: when the party reached the ferry landing at dusk.",
      lastMentioned: "Last mentioned: Session 9, 21 Nov: in the argument over the ferry's price.",
    },
    "Aldric Thorn": {
      who: "A ferryman on the Brynwater road, in the old ferry's records.",
      firstMet: "First met: In your lore: Icewind Dale notes, under 'Brynwater Crossing'.",
      lastMentioned: "Not mentioned at the table yet.",
    },
    "Old Pell": { who: null, whoPending: true },
  };
  const factsOf = (n: NameRow) => {
    if (n.kind !== "place") return {};
    const f = placeFacts.get(n.id) ?? (n.name === "Saltmarsh" ? { level: "settlement", levelFrom: "read" as const, form: null, formFrom: null, setting: false } : { level: null, levelFrom: null, form: null, formFrom: null, setting: false });
    return { placeLevel: f.level, placeLevelFrom: f.levelFrom, form: f.form, formFrom: f.formFrom, setting: f.setting };
  };
  /** A name for the said-as calls: a recap page's name, or a main name from the Names page. */
  const sayable = (id: string): { text: string; set: (v: string | null) => void } | undefined => {
    const recap = names.find((n) => n.id === id);
    if (recap) return { text: recap.text, set: (v) => void (recap.saidAs = v) };
    const row = memory.find((n) => `al-${n.id}` === id);
    return row ? { text: row.name, set: (v) => void memorySaid.set(row.id, v) } : undefined;
  };
  // My private notes on NPCs, by entry id (#2266). "old" is one on a name no longer listed.
  const npcNotes = new Map<string, string>([["old", "He owed me a favour."]]);
  // One pretend web per campaign address, started on first use.
  const webs = new Map<string, WebState>();
  const web = (ref: string): WebState => {
    let found = webs.get(ref);
    if (!found) {
      webs.set(ref, (found = startWeb(/\.web-big$/.test(ref), /\.web-lonely$/.test(ref))));
      // A "knows (wary)" connection with its lore line, for the feeling picker (#3607).
      // An unnamed person (#3732): in a campaign reference ending ".unnamed" the DM's map holds Ken's sister, with a line to the first name.
      if (/\.unnamed$/.test(ref)) {
        found.nodes.push({ id: "u1", name: "unnamed - Ken's sister", kind: "npc", unnamed: true, unnamedWhat: "sister", unnamedAnchor: "Ken" });
        found.links.push({ id: "lu1", a: found.nodes[0]!.id, b: "u1", words: "sister of", secret: false, direction: "a-b" });
      }
      // `.knowshow`: three `knows` connections, one for each way the story can say (#3882).
      if (/\.knowshow$/.test(ref)) {
        found.links.push({ id: "kh1", a: found.nodes[0]!.id, b: found.nodes[5]!.id, words: "has met (wary)", secret: false, direction: "a-b" });
        found.links.push({ id: "kh2", a: found.nodes[0]!.id, b: found.nodes[4]!.id, words: "has heard of", secret: false, direction: "a-b" });
        found.links.push({ id: "kh3", a: found.nodes[1]!.id, b: found.nodes[5]!.id, words: "knows", secret: false, direction: "a-b" });
      }
      if (/\.feeling$/.test(ref)) found.links.push({ id: "lf1", a: found.nodes[0]!.id, b: found.nodes[5]!.id, words: "knows (wary)", secret: false, direction: "a-b", quote: "They argued over the toll, and neither would give way.", line: 67 });
    }
    return found;
  };
  /** Edges from connections: one per pair, labelled with the newest known connection (the newest at all
   * if every one is secret and the viewer may see them). */
  const pretendSource = (id: string, dm: boolean): WebLinkSource => {
    const n = Number(id.replace(/\D/g, "")) || 0;
    if (!dm) return n % 2 === 0 ? { type: "session", n: (n % 5) + 1 } : { type: "unknown" };
    return [{ type: "session", n: (n % 5) + 1 }, { type: "upload", label: "Notes on the Vale" }, { type: "dm" }, { type: "unknown" }][n % 4] as WebLinkSource;
  };
  const edgesOf = (links: WebState["links"], dm: boolean, full: boolean, pins = false): WebEdge[] => {
    const pairs = new Map<string, WebState["links"]>();
    for (const l of links) {
      if (l.secret && !dm) continue;
      const key = [l.a, l.b].sort().join("|");
      (pairs.get(key) ?? pairs.set(key, []).get(key)!).push(l);
    }
    return [...pairs.values()].map((group) => {
      const known = group.filter((l) => !l.secret);
      const label = (known.length > 0 ? known : group).at(-1)!.words;
      return {
        a: group[0]!.a,
        b: group[0]!.b,
        label,
        more: group.length - 1,
        links: group.map((l) => ({
          id: l.id,
          words: l.words,
          secret: l.secret,
          direction: l.direction,
          ...(l.direction === "both" ? { pairWords: `are connected (“${l.words}”)` } : {}),
          // What the real API works out from the relationship type (core #2942), here from the pretend words.
          kind: pretendKind(l.words),
          ...(full ? { revealed: l.revealed !== false } : {}),
          // Where it came from (#2946): the DM gets all four kinds, a player only a session or unknown (never a label).
          source: l.line && pins ? { ...(pretendSource(l.id, pins) as { type: "upload"; label: string }), type: "upload" as const, line: l.line } : pretendSource(l.id, pins),
          // The words it came from are the DM's alone, like a pin (#3607).
          ...(pins && l.quote !== undefined ? { quote: l.quote } : {}),
          // The DM's alone (#2448): sent to a DM in the full view, never to a player or a peeker.
          ...(pins && l.pinned ? { pinned: true } : {}),
          // The DM's alone, like a pin (#4304).
          ...(pins && l.assumed ? { assumed: true } : {}),
          // DMbot's check is the DM's alone, like a pin: never to a player or a peeker (#2859).
          ...(pins && l.check ? { check: l.check } : {}),
          ...(l.belief ? { belief: full ? l.belief : { confidence: l.belief.confidence, status: l.belief.status } } : {}),
        })),
      };
    });
  };
  // Two pretend quests that sit outside the drawn web, so the page can be built with "Cluster by quest" (#2992): a
  // DM in Full View is told of them, nobody else. The first names are in the bell quest, the second also in the heist.
  const pretendQuests = (id: string): { id: string; name: string; links: number }[] => {
    const n = Number(id.replace(/\D/g, "")) || 0;
    if (n % 4 === 1) return [{ id: "q-bell", name: "Find the Lost Bell", links: 2 }, { id: "q-heist", name: "The Keep Heist", links: 1 }];
    if (n % 4 === 2) return [{ id: "q-heist", name: "The Keep Heist", links: 1 }];
    return [];
  };
  // What each connection edit changed, for Undo (the numbers only go up).
  let lastBatch = 0;
  // DMbot's guesses for the DM to check (#4285): a few lines of each kind, ids shaped as the door's are.
  // The Roads group (#4784, behind ROADS_LIVE): two roads whose length a kept map disagrees with. Their ids are the door's keep ids,
  // `road:` and 32 hex, as core sends them; a road has no 🚫, so a "not" on one is refused.
  const worldRoads: WorldRoadNote[] = [
    { id: `road:${"c1".repeat(16)}`, name: "Targos to Bryn Shander", note: "The map puts it three hours' ride apart; the lore says two days.", fromSession: 1_700_000_000 },
    { id: `road:${"c2".repeat(16)}`, name: "Bryn Shander to Icewind Dale", note: "Forty miles on the map; the lore says it is a week's walk.", fromSession: null },
  ];
  const worldNotes: { places: WorldPlaceNote[]; languages: WorldLanguageNote[]; roads: WorldRoadNote[]; feelings: WorldFeelingNote[] } = {
    places: [
      { id: `place:${"a1".repeat(16)}`, entityId: "n24", name: "Saltmarsh", layer: "terrain", value: "swamp", words: "", how: null, rulerId: null, ruler: null, from: "session", fromSession: 1_700_000_000, mapId: "m1", mapTitle: "Icewind Dale", layersBatch: "41" },
      { id: `place:${"a2".repeat(16)}`, entityId: "n24", name: "Saltmarsh", layer: "climate", value: "temperate", words: "", how: "wet", rulerId: null, ruler: null, from: "session", fromSession: 1_700_000_000, mapId: "m1", mapTitle: "Icewind Dale", layersBatch: "41" },
      { id: `place:${"a3".repeat(16)}`, entityId: "n25", name: "Greywatch", layer: "control", value: "", words: "", how: "rules", rulerId: "g1", ruler: "The Greywatch Guard", from: "lore", fromSession: null },
    ],
    languages: [{ id: `language:${"b1".repeat(16)}`, entityId: "n3", name: "Brother Venn", language: "Giant", from: "lore", fromSession: null }],
    roads: worldRoads,
    // The Feelings group (#4959): DMbot's guesses of how a people feels toward another, for the DM to keep, change or turn down.
    feelings: [
      { id: `bias:${"d1".repeat(16)}`, entityId: "n7", name: "Mithral Keep", target: "elves", step: "Unfriendly" },
      { id: `bias:${"d2".repeat(16)}`, entityId: "n8", name: "Greywatch", target: "the Ashen Court", step: "Wary" },
    ],
  };
  const worldBatches = new Map<number, { places: WorldPlaceNote[]; languages: WorldLanguageNote[]; roads: WorldRoadNote[]; feelings: WorldFeelingNote[] }>();
  // The story threads DMbot found in an upload (#4482), waiting for the DM; a keep or a 🚫 takes one out, and Undo puts it back.
  const storyThreadList: StoryThreadSuggestion[] = [
    {
      id: "a1".repeat(16), kind: "quest", name: "Find the heir", aim: "Bring the heir home before the pass closes.",
      quote: "Garret needs his heir brought back by the new moon.", upload: "Notes, 9 Nov",
      people: [{ index: 0, role: "quest giver", name: "Keegan Velryn" }, { index: 1, role: "target", name: "Garret Velryn" }],
      lines: [{ words: "Find the heir", what: "a step", branch: false }, { words: "The old pass", what: "a branch", branch: true }],
      session: false,
      heard: [],
    },
    {
      id: "b2".repeat(16), kind: "hook", name: "Ask about the bell", aim: "A lead nobody has taken up yet.",
      quote: "", upload: "Notes, 9 Nov", people: [],
      lines: [{ words: "Ask the sexton", what: "a step", branch: false }, { words: "The bell tower", what: "a branch", branch: true }],
      session: false,
      heard: [],
    },
    {
      id: "c3".repeat(16), kind: "hook", name: "Keegan's cap", aim: "Where the cap went.",
      quote: "", upload: "the session of 14 Nov 2026", people: [{ index: 0, role: "quest giver", name: "Keegan Velryn" }],
      lines: [], session: true, heard: ["Keegan wrings his cap.", "We'll find him."],
    },
  ];
  const storyThreadBatches = new Map<number, StoryThreadSuggestion>();
  // A character's languages (#4621): the DM's and the ones DMbot found, and a character with a sheet's (read only).
  let lastLanguageId = 10;
  let lastLanguageBatch = 0;
  const charLanguages = new Map<string, { hasSheet: boolean; languages: { id?: string; name: string; source: "sheet" | "dm" | "read" }[] }>([
    ["lang-dm", { hasSheet: false, languages: [{ id: "l1", name: "Common", source: "dm" }, { id: "l2", name: "Giant", source: "read" }] }],
    ["lang-sheet", { hasSheet: true, languages: [{ name: "Elvish", source: "sheet" }, { name: "Dwarvish", source: "sheet" }] }],
  ]);
  const storyThreadTurnedDown = new Map<string, StoryThreadSuggestion>();
  // The Maps page (#4347): the pictures a DM or a player added. A DM sees them all; a player sees the shown usable ones and their own.
  let mapList: { id: string; title: string; addedBy: string; via: "website" | "discord"; mine: boolean; shown: boolean; state: "usable" | "waiting" | "declined" }[] = [
    { id: "m1", title: "Icewind Dale", addedBy: "Ana", via: "discord", mine: false, shown: true, state: "usable" },
    { id: "m2", title: "The Keep, floor 1", addedBy: "Ana", via: "website", mine: false, shown: false, state: "usable" },
    { id: "m3", title: "Harbour sketch", addedBy: "Ben", via: "website", mine: true, shown: false, state: "waiting" },
    { id: "m4", title: "Old road", addedBy: "Cy", via: "discord", mine: false, shown: false, state: "declined" },
    { id: "m5", title: "Cave", addedBy: "Dee", via: "website", mine: false, shown: false, state: "waiting" },
  ];
  // What each Maps change did, to put back on Undo (by its batch number).
  const mapBatches = new Map<number, () => void>();
  // The DM's traced roads (#5530), by road id: the line as fractions across then down.
  const roadTraces = new Map<string, number[]>();
  // The DM's outlines of area places (#5535), by place id: the outline as fractions across then down.
  const areaOutlines = new Map<string, number[]>();
  const mockPlaces = [
    { id: "a".repeat(32), name: "Kelvin's Wood", pinned: false },
    { id: "b".repeat(32), name: "Targos", pinned: true },
  ];
  // The place a `.ended` map reads as no longer an area (#5541).
  const endedPlace = "b".repeat(32);
  const mockRoads = [
    { id: "1".repeat(32), label: "Bryn Shander to Targos" },
    { id: "2".repeat(32), label: "Easthaven to Targos" },
  ];
  // The road a `.ended` map reads as no longer a road (#5533): traced, but not on the list any more.
  const endedRoad = "2".repeat(32);
  // Where DMbot's pins sit after a DM moves one (#5528): the fixture's spots, with any move laid over them; Undo puts the old spot back.
  const movedPins = new Map<string, [number, number]>();
  const pinPlaces = <T extends { id: string; points: number[] }>(features: T[]): T[] =>
    features.map((f) => (movedPins.has(f.id) ? { ...f, points: movedPins.get(f.id)! } : f));
  let mapSeq = 5;
  const linkBatches = new Map<number, { id: string; a: string; b: string; words: string; secret: boolean; direction: "a-b" | "b-a" | "both"; pinned?: boolean }[]>();
  // Who knows a held connection (#3214): the DM's answers, kept by link id for the pretend web.
  const linkWho = new Map<string, { who: "dm" | "some" | "all" | "common"; knownBy: { id: string; name: string; guess?: "sure" | "likely" }[] }>();
  // Player character icons (#3621, #3622): in a campaign reference ending ".icons" the first three names are player
  // characters: the first has a Discord avatar and a dndbeyond.com portrait, the second only a portrait, the third none.
  const pcChoice = new Map<string, IconChoice>();
  const pcHas = (id: string): { discord: boolean; dndbeyond: boolean; pictures: boolean } => ({ discord: id === "n1", dndbeyond: id === "n1" || id === "n2", pictures: true });
  const pcPicture = new Map<string, number>(); // the picture a `custom` choice points at, by campaign and character
  const pretendIcons = (ref: string, n: WebNode, dm: boolean): WebNode => {
    if (!["n1", "n2", "n3"].includes(n.id)) return n;
    const choice = pcChoice.get(`${ref}:${n.id}`) ?? "default";
    const has = pcHas(n.id);
    const picture = (who: string): string => `data:image/svg+xml;utf8,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" fill="#7a5c9e"/><text x="32" y="44" font-size="34" text-anchor="middle" fill="#fff">${who}</text></svg>`)}`;
    const shown: WebNode["icon"] =
      choice === "hidden"
        ? { kind: "hidden", url: null }
        : choice === "custom" && pcPicture.has(`${ref}:${n.id}`)
          ? { kind: "picture", url: picture("P") }
        : (choice === "discord" || (choice === "default" && has.discord)) && has.discord
          ? { kind: "discord", url: picture("D") }
          : (choice === "dndbeyond" || choice === "default") && has.dndbeyond
            ? { kind: "dndbeyond", url: picture("B") }
            : null;
    return { ...n, kind: "player_character", icon: shown, iconChoice: choice, canSetIcon: dm, ...(dm ? { iconHas: has } : {}) };
  };
  const webGraphOf = (ref: string, query: WebQuery): WebGraph => {
    const view = webView(ref);
    if (view === "none") throw new ApiError("not-found");
    const dm = view === "dm";
    const visibility = webVisibility(ref);
    // What the person is shown (#2405): a DM sees everything unless they ask for the players' view; a
    // player sees the players' view unless they peek, which the campaign's DM-screen setting allows or not.
    if (!dm && query.view === "full" && visibility === "private") throw new ApiError("peek-off");
    const all = dm ? query.view !== "players" : query.view === "full";
    const state = web(ref);
    // An unnamed person is the DM's alone, in the Full View: never a player's, a peek's or the players' view (#3732).
    const visible = new Set(
      state.nodes.filter((n) => (all || (!n.secret && n.revealed !== false)) && (!n.unnamed || (dm && all))).map((n) => n.id),
    );
    const usable = state.links.filter(
      (l) => visible.has(l.a) && visible.has(l.b) && (all || (!l.secret && l.revealed !== false)),
    );
    const centre = query.center && visible.has(query.center) ? query.center : [...visible][0]!;
    // Hops over every usable connection, as the real API counts them.
    const near = new Map<string, number>([[centre, 0]]);
    const queue = [centre];
    for (let i = 0; i < queue.length; i += 1) {
      const here = queue[i]!;
      if ((near.get(here) ?? 0) >= query.hops) continue;
      for (const l of usable) {
        const there = l.a === here ? l.b : l.b === here ? l.a : null;
        if (there !== null && !near.has(there)) {
          near.set(there, (near.get(here) ?? 0) + 1);
          queue.push(there);
        }
      }
    }
    // A name changed on the Names routes (rename, kind) shows here too: they are the same names.
    const current = (n: WebNode): WebNode => {
      const live = memory.find((m) => m.id === n.id);
      const now = { ...n, name: live?.name ?? n.name, kind: live?.kind ?? n.kind };
      return /\.icons/.test(ref) ? pretendIcons(ref, now, view === "dm") : now;
    };
    const nodes = state.nodes
      .filter((n) => near.has(n.id))
      .map((n) =>
        all
          ? { ...current(n), revealed: n.revealed !== false, page: current(n).kind === "npc", ...(dm ? { quests: pretendQuests(n.id) } : {}) }
          : { id: n.id, name: current(n).name, kind: current(n).kind, page: current(n).kind === "npc" },
      );
    const edges = edgesOf(usable.filter((l) => near.has(l.a) && near.has(l.b)), all, all, view === "dm" && all);
    // Who knows (#3167): in the DM's full view the first five names and the first five connections carry one
    // state each, so every state is on the page; a player's and a peek's web carry none.
    const knowStates = ["secret", "hidden_from_the_players", "known_to_an_npc", "partly_revealed", "known_to_the_party", "left_the_party"] as const;
    // The states go on the names and connections drawn here that the players already see, so every state is on the
    // page and the older words on the others stay.
    const openNames = nodes
      .filter((n) => {
        const s = state.nodes.find((x) => x.id === n.id);
        return s !== undefined && !s.secret && s.revealed !== false;
      })
      .slice(0, knowStates.length)
      .map((n) => n.id);
    const openLinks = edges
      .flatMap((e) => e.links)
      .filter((l) => {
        const s = state.links.find((x) => x.id === l.id);
        return s !== undefined && !s.secret && s.revealed !== false;
      })
      .slice(0, knowStates.length)
      .map((l) => l.id);
    const knownNodes = dm && all
      ? nodes.map((n) => {
          const slot = openNames.indexOf(n.id);
          return slot >= 0 ? { ...n, knowWord: knowStates[slot]! } : n;
        })
      : nodes;
    const knownEdges = dm && all
      ? edges.map((e) => ({
          ...e,
          links: e.links.map((l) => {
            const slot = openLinks.indexOf(l.id);
            return slot >= 0 ? { ...l, knowWord: knowStates[slot]! } : l;
          }),
        }))
      : edges;
    // The held connections of the DM's full view carry an answer: the first is "only the DM", the second "some" (two
    // pretend characters), the third "everyone", unless the DM has answered one (#3214).
    const heldLinks = edges
      .flatMap((e) => e.links)
      .filter((l) => {
        const s = state.links.find((x) => x.id === l.id);
        return s !== undefined && (s.secret === true || s.revealed === false);
      })
      .map((l) => l.id);
    // The fourth held connection (#4970): DMbot's guesses, sure and likely, and one character it names with no guess.
    const defaultWho: { who: "dm" | "some" | "all" | "common"; knownBy: { id: string; name: string; guess?: "sure" | "likely" }[] }[] = [
      { who: "dm", knownBy: [] },
      { who: "some", knownBy: [{ id: "pc-cerric", name: "Cerric" }, { id: "pc-mira", name: "Mira" }] },
      { who: "all", knownBy: [] },
      {
        who: "some",
        knownBy: [{ id: "pc-cerric", name: "Cerric", guess: "sure" }, { id: "pc-mira", name: "Mira", guess: "likely" }, { id: "npc-tavin", name: "Tavin" }],
      },
    ];
    const whoEdges =
      dm && all
        ? knownEdges.map((e) => ({
            ...e,
            links: e.links.map((l) => {
              const at = heldLinks.indexOf(l.id);
              const answer = linkWho.get(l.id) ?? (at >= 0 && at < defaultWho.length ? defaultWho[at] : undefined);
              return answer ? { ...l, who: answer.who, knownBy: answer.knownBy } : l;
            }),
          }))
        : knownEdges;
    return {
      center: centre,
      nodes: knownNodes,
      edges: whoEdges.map((e) => ({ ...e, links: e.links.map((l) => ({ ...l, ...routeOf(l.id), ...(dm && all && /last seen in/.test(l.words) ? { when: { learned: true, different: "" }, keptNewer: "Kept from the players: last known in Bryn Shander (Day 12)" } : {}) })) })),
      truncated: false,
      maxHops: 8,
      canEdit: dm && all,
      view: all ? "full" : "players",
      ...(dm && all && /\.unnamed$/.test(ref) ? { waitingUnnamed: 2 } : {}),
      ...(dm ? {} : { visibility, canPeek: visibility !== "private" }),
    };
  };
  // The questions sent in this visit (#1373): the pretend API starts with none, as a new account has.
  let questions: SupportQuestion[] = [];
  // "Use what I say and type to improve DMbot" (#1610): on until the person turns it off.
  let improve = true;
  const calls: string[] = [];
  const houseRuleChanges = new Map<string, { change: HouseRuleChange; polls: number }>();
  // Route lengths in a pretend campaign (#4392): by id, "" when none, and the batches Undo can take back.
  // The routes the pretend campaign shows (#4986): the connection l1 has DMbot's read, the place Greywatch a length the DM kept,
  // and Saltmarsh a route with no length yet. Places are keyed by name, since their ids follow the order the names were made in.
  const routeLengths = new Map<string, { words: string; read: boolean }>([
    ["l1", { words: "two days by cart", read: true }],
    ["Greywatch", { words: "a day on foot", read: false }],
    ["Saltmarsh", { words: "", read: false }],
  ]);
  const routeKey = (id: string): string => {
    const n = memory.find((x) => x.id === id);
    return n && n.kind === "place" ? n.name : id;
  };
  const routeOf = (id: string) => {
    const r = routeLengths.get(id);
    return r ? { route: true as const, ...(r.words ? { length: { words: r.words, read: r.read } } : {}) } : {};
  };
  // The DM's marks (#5420), worded as core words them; a mark set replaces the one of its cycle.
  const marks: ClockMark[] = [{ cycle: "season", words: "the 10th day of summer" }];
  const routeBatches = new Map<number, { id: string; prev: { words: string; read: boolean } }>();
  let routeBatch = 0;
  // The join question's groups per campaign (#4778 part b): made when first read, then changed by the answers.
  const joinState: Record<string, { group: string; answer: "waiting" | "everyone"; names: string[] }[]> = {};
  // The "Still in the party?" questions waiting, by campaign (#4895). An answer takes its character out of the list.
  const leaveState: Record<string, LeaveGroup[]> = {};
  // The deeds the party did, per campaign (#3591): one still waiting, one already recorded (its change can be taken back).
  const deedState: Record<string, { deeds: (DeedWaiting & { done: boolean })[]; undo: Map<number, string>; batch: number }> = {};
  // The heads-ups from this session, per campaign (#3695): six, one of each form, so the panel shows five and then "more waiting".
  const continuityState: Record<string, ContinuityHit[]> = {};
  const continuityOf = (ref: string) => (continuityState[ref] ??= pretendContinuity());
  const deedsOf = (ref: string) => (deedState[ref] ??= { deeds: pretendDeeds(), undo: new Map(), batch: 0 });
  // What the characters learned, waiting, by campaign (#3863 step 2). A keep or a not takes its proposal out of the list.
  const revealState: Record<string, RevealProposal[]> = {};
  // The open plot threads by campaign (#3696): a state change is kept here, so the next read shows it.
  const plotThreadsOf: Record<string, PlotThreads> = {};
  let plotThreadSeq = 0; // the ids of threads started in the pretend campaign (#3696, slice 2c)
  // The party record (#4778 a2): Wren is in the party; Ash left and is out. A leave or a return is one change, with one Undo.
  const pretendParty = (): PartyRecordCharacter[] => [
    { id: "p1".repeat(16), name: "Wren", inParty: true, spans: [{ from: 1700000000, to: null, ended: null, session: 2 }] },
    { id: "p2".repeat(16), name: "Ash", inParty: false, spans: [{ from: 1690000000, to: 1705000000, ended: "left", session: 1 }] },
  ];
  let partyState: PartyRecordCharacter[] = pretendParty();
  // "Catch up" (#4793): who is behind the rest of the party on each entry. n24 has two members behind, n25 one.
  let catchUpState: Record<string, { id: string; count: number }[]> = {
    n24: [
      { id: "p1".repeat(16), count: 1 },
      { id: "p2".repeat(16), count: 3 },
    ],
    n25: [{ id: "p2".repeat(16), count: 2 }],
    // Two shown and two more left out (the card's "more" line).
    n26: [
      { id: "p1".repeat(16), count: 1 },
      { id: "p2".repeat(16), count: 2 },
    ],
  };
  const catchUpMore: Record<string, number> = { n26: 2 };
  const catchUpBatches = new Map<number, { entry: string; choice: { id: string; count: number } }>();
  const partyBatches = new Map<number, PartyRecordCharacter[]>();
  let lastPartyBatch = 70;
  const pretendJoinGroups = () => [
    { group: "e1".repeat(16), answer: "waiting" as const, names: ["Mira"], kind: "join" as const },
    { group: "e2".repeat(16), answer: "waiting" as const, names: ["Tavin", "Oskar"], kind: "join" as const },
  ];
  // The kept pictures (#3275): five pretend pictures, each 100 MB; the permanent ones count toward the limit.
  // The pretend game calendars (#5364): by campaign, what was last saved.
  const calendars = new Map<string, { kind: "days" | "harptos" | "custom"; def: CalendarDef | null; dayOne: CalendarDayOne | null }>();
  const calendarAsked = new Map<string, { ref: string; body: CalendarBody }>();
  let calendarSaves = 0;
  const ordinal = (n: number): string => `${n}${n % 100 >= 11 && n % 100 <= 13 ? "th" : ["th", "st", "nd", "rd"][n % 10] ?? "th"}`;
  function calendarProblems(body: CalendarBody): string[] {
    if (body.kind !== "custom") return [];
    const def = body.def;
    if (!def || def.parts.length === 0) return ["The year needs at least one part."];
    const bad: string[] = [];
    if (def.parts.some((p) => p.name.trim() === "" || /^\d+$/.test(p.name.trim()))) bad.push("A part needs a name that is not only a number.");
    if (new Set(def.parts.map((p) => p.name.toLowerCase())).size !== def.parts.length) bad.push("No two parts can have the same name.");
    if (def.parts.some((p) => !Number.isInteger(p.days) || p.days < 1)) bad.push("Every part needs at least one day.");
    if (!body.dayOne || !def.parts.some((p) => p.name === body.dayOne?.part)) bad.push("Day 1 needs a part of the year.");
    return bad;
  }
  function calendarLine(kind: "days" | "harptos" | "custom", def: CalendarDef | null, one: CalendarDayOne | null): string | null {
    if (kind === "days" || one === null) return null;
    const label = kind === "custom" && def?.yearLabel ? ` ${def.yearLabel}` : kind === "harptos" ? " DR" : "";
    const day = one.day === null ? "" : ` ${ordinal(one.day)}`;
    return `Day 1 is ${one.part}${day}, ${one.year}${label}`;
  }
  // How many times each waiting picture action has been looked at (#3355).
  const pictureLooks = new Map<string, number>();
  const pictureRows = [
    { code: "pic-1", at: 1791004000, sessionNumber: 2, poster: "Mira", description: "A map of the Brass Ford", permanent: false, isPublic: true },
    { code: "pic-2", at: 1791003000, sessionNumber: 2, poster: "Cerric", description: "Cerric's oath scroll", permanent: true, isPublic: true },
    { code: "pic-3", at: 1791002000, sessionNumber: 2, poster: "Mira", description: "A storm over the ford", permanent: false, isPublic: false },
    { code: "pic-4", at: 1790002000, sessionNumber: null, poster: "Cerric", description: "The ferryman's boat", permanent: false, isPublic: true },
    { code: "pic-5", at: 1790001000, sessionNumber: null, poster: "Mira", description: "A torn page from a diary", permanent: false, isPublic: true },
    // A picture DMbot read out of an uploaded document (#4761): DM only, never public; a player's view never lists it.
    { code: "pic-6", at: 1790000500, sessionNumber: null, poster: "DMbot", description: "A map from the Keep's handout", permanent: false, isPublic: false, dmOnly: true, uploadLabel: "The Sunken Keep" },
  ].map((p, i) => ({ ...p, n: i + 1 }));
  const PICTURE_MB = 100;
  const PERMANENT_LIMIT_MB = 400;
  const permanentMb = (): number => pictureRows.filter((p) => p.permanent).length * PICTURE_MB;
  // The clock offer (#3259): the file of the last import, and the DM's answer for each session file. A file name
  // ending in -split.txt answers "split" and -moved.txt answers "moved_on" once the DM has said set.
  let lastImportFile: string | null = null;
  const clockAnswers = new Map<string, "set" | "not-now">();
  const clockOf = (file: string): ImportClock => {
    const answer = clockAnswers.get(file);
    const label = "Day 5, evening";
    if (!answer) return { state: "offered", label };
    if (answer === "not-now") return { state: "dismissed", label };
    if (file.endsWith("-split.txt")) return { state: "split", label };
    if (file.endsWith("-moved.txt")) return { state: "moved_on", label };
    return { state: "set", label };
  };
  const lateLooks = new Map<string, number>();
  const lineDeletions: { id: string; serverId: string; looks: number }[] = [];
  const deletedLines = new Set<string>();
  // The pretend rule sharing's memory, per campaign ref (#2783).
const sharingState = new Map<string, RuleSharing>();
// The pretend decided pairs of house rules (#3697) by campaign: rule 2 wins over rule 1, and a followed set's rule 1 over own rule 2.
const ruleDecisionState = new Map<string, RuleDecision[]>();
function ruleDecisionsOf(ref: string): RuleDecision[] {
  const found = ruleDecisionState.get(ref) ?? (/\.rd-none$/.test(ref) ? [] : [
    { a: { set: "", number: 1 }, b: { set: "", number: 2 }, winner: "b" as const, decidedAt: 1_800_000_000 },
    { a: { set: "", number: 2 }, b: { set: "Red Table", number: 1 }, winner: "b" as const, decidedAt: 1_800_100_000 },
  ]);
  ruleDecisionState.set(ref, found);
  return found;
}
const sharingChoices = new Map<string, { ref: string; choice: RuleSharingChoice; looks: number }>();
let sharingCount = 0;
const SHARING_HERE = [
  { setId: "b".repeat(32), name: "Frostfell Table Rules", publisher: "The Winter Court", version: 3, rules: 4 },
  { setId: "c".repeat(32), name: "Quick Combat", publisher: "Harbor Nights", version: 1, rules: 2 },
];
const SHARING_CODE = "ABCDEFGHJK";
// Campaigns whose newer version was picked (#4855): the follow has ended, so no update waits for them any more.
const pickedRules = new Set<string>();
let ruleTakes = 0;

function sharingOf(ref: string): RuleSharing {
  const known = sharingState.get(ref);
  if (known) return structuredClone(known);
  const start: RuleSharing = {
    published: null,
    following: [],
    here: structuredClone(SHARING_HERE),
    ruleCount: /\.rs-norules$/.test(ref) ? 0 : 3,
    canShare: !/\.rs-free$/.test(ref),
  };
  sharingState.set(ref, start);
  return structuredClone(start);
}
/** What the bot would do with a choice, and the words it would say (Discord's own, in the real thing). */
function applySharing(ref: string, choice: RuleSharingChoice): string {
  const now = sharingOf(ref);
  let note = "";
  if (choice.action === "publish") {
    now.published = { name: choice.arg, shared: true, version: 1, hasCode: false };
    note = `Shared as ${choice.arg}.`;
  } else if (choice.action === "stop_sharing") {
    if (now.published) now.published.shared = false;
    note = "Stopped sharing. Campaigns that follow it keep their copy.";
  } else if (choice.action === "look_code") {
    note = choice.arg === SHARING_CODE ? "Found Frostfell Table Rules from The Winter Court: 4 rules would be copied." : "That code doesn't match a set.";
  } else if (choice.action === "follow_code" || choice.action === "follow_here") {
    const set = choice.action === "follow_here" ? now.here.find((h) => h.setId === choice.arg) : SHARING_HERE[0];
    if (set) {
      now.following = [{ name: set.name, publisher: set.publisher, version: set.version, updating: true }];
      note = `Now following ${set.name}.`;
    }
  } else if (choice.action === "unfollow") {
    now.following = [];
    note = "Stopped following.";
  } else if (choice.action === "decide_clash" || choice.action === "clear_clash") {
    const [x, y] = choice.arg.split(":").map(Number) as [number, number];
    const kept = ruleDecisionsOf(ref).filter((d) => !(d.a.set === "" && d.b.set === "" && ((d.a.number === x && d.b.number === y) || (d.a.number === y && d.b.number === x))));
    if (choice.action === "decide_clash") {
      const [lo, hi] = x < y ? [x, y] : [y, x];
      kept.push({ a: { set: "", number: lo }, b: { set: "", number: hi }, winner: x === lo ? "a" : "b", decidedAt: 1_800_200_000 });
      note = `✅ Rule ${x} wins over rule ${y}.`;
    } else {
      note = "Done. If those two rules clash again, DMbot will ask which one wins.";
    }
    ruleDecisionState.set(ref, kept);
  }
  sharingState.set(ref, now);
  return note;
}
// The pretend uploads' notices (#3879): how many times each was looked at, and which were undone.
const autoLooks = new Map<string, number>();
const undoneUploads = new Map<string, UploadUndo>();
// Scripts made from the pretend website (#3899), by campaign and session.
const madeScripts = new Set<string>();
const settingAnswers = new Map<string, { ref: string; setting: QueuedSetting; value: string; confirm?: boolean; on?: boolean }>();
  // The pretend optional rules (#2753): the catalog's ids with a few invented rules, and the game master's choices by campaign.
  const ruleChoices = new Map<string, Map<string, boolean>>();
  // The pretend game masters (#2768) by campaign: the plan holder, then whoever the game master adds.
  const gameMasterLists = new Map<string, GameMaster[]>();
  const gameMastersOf = (ref: string): GameMaster[] => {
    const found = gameMasterLists.get(ref) ?? PRETEND_GAME_MASTERS.map((g) => ({ ...g }));
    gameMasterLists.set(ref, found);
    return found;
  };
  // Who can see each pretend campaign's channels (#3894): the choice and the people added by hand.
  const channelScopes = new Map<string, { visibility: "people" | "everyone"; byHand: ChannelPerson[] }>();
  const channelScopeOf = (ref: string) => {
    const found = channelScopes.get(ref) ?? { visibility: /\.sc-everyone$/.test(ref) ? ("everyone" as const) : ("people" as const), byHand: PRETEND_BY_HAND.map((p) => ({ ...p })) };
    channelScopes.set(ref, found);
    return found;
  };
  // Where each pretend campaign's story is set (#4292): `.wd-guess` starts with a guess, `.wd-set` with a kept world, `.wd-none` with none.
  const worlds = new Map<string, { id: string; name: string; guessed: boolean } | null>();
  const worldOf = (ref: string) => {
    if (!worlds.has(ref))
      worlds.set(ref, /\.wd-guess$/.test(ref) ? { id: "w1", name: "Pretendia", guessed: true } : /\.wd-set$/.test(ref) ? { id: "w1", name: "Pretendia", guessed: false } : null);
    return worlds.get(ref) ?? null;
  };
  const reachable = async (): Promise<void> => {
    if (scenario === "down") throw new ApiError("network");
  };
  const signedIn = (): Me => {
    if (!me) throw new ApiError("signed-out");
    return me;
  };

  const recaps = mockRecaps();
  // The DM's recap choices, as the API says them (#1468).
  const choices: RecapChoices = {
    text: true,
    audio: true,
    email: true,
    canAudio: true,
    audioHow: "part of your plan",
    audioUnavailable: "",
  };
  // The campaign's public names, as the API lists them (#1451).
  const names: CampaignName[] = [
    { id: "a".repeat(32), text: "Ka'zeth", kind: "full", saidAs: null },
    { id: "b".repeat(32), text: "Brynwater", kind: "full", saidAs: "Brin-water" },
  ];
  let rightGiven = false; // the API asked once for the right to use text someone else wrote (#2609)
  // Recaps made or added on the past-sessions list, by the session's start time. The pretend sessions: 4 has
  // an approved recap, 3 has none, 2's recap failed, 1 has no transcript kept.
  const made = new Map<number, string>();
  const staleSeen = new Set<string>(); // recaps whose scene 3 already answered `stale` (#2577)
  const namesUndone = new Set<string>(); // name fixes undone (#2645), by recap and id
  const importWaitingNow: Record<string, number> = { place: 5, character: 7 }; // an import's names still waiting, by kind (#5276)
  const moreNamesPressed = new Set<string>(); // campaigns whose 📝 More names was pressed (#5081)
  // 🔗 Look-alikes (#5259): two groups; a merge or None are the same takes one away, and Undo of batch 21 puts the merged one back.
  const lookAlikeGroups = new Map<string, { id: string; name: string; kind: string; heard: number }[][]>();
  const mergedLookAlikes = new Map<number, { ref: string; group: { id: string; name: string; kind: string; heard: number }[] }>();
  const lookAlikesOf = (ref: string) =>
    lookAlikeGroups.get(ref) ??
    lookAlikeGroups
      .set(ref, [
        [
          { id: "l1".repeat(16), name: "Bel-Eros", kind: "NPC", heard: 7 },
          { id: "l2".repeat(16), name: "Beleros", kind: "NPC", heard: 2 },
          { id: "l3".repeat(16), name: "Baleros", kind: "place", heard: 1 },
        ],
        [
          { id: "m1".repeat(16), name: "Harrow's Keep", kind: "place", heard: 4 },
          { id: "m2".repeat(16), name: "Harrows Keep", kind: "place", heard: 1 },
        ],
      ])
      .get(ref)!;
  // The after-session report (#2661) the pretend API keeps by campaign and session.
  const reports = new Map<string, { made: boolean; failed?: boolean; tries: number; answers: Map<string, ReportAnswer>; looks?: number }>();
  const reportItems = (): { contradictions: ReportContradiction[]; differences: SessionReport["differences"] } => {
    const ev = (kind: "claim" | "line" | "clue" | "event" | "source", session: number, available: boolean, quote?: string) => ({
      kind, session, available, ...(quote ? { quote } : {}),
    });
    const contradictions: ReportContradiction[] = [
      {
        id: "c1", reason: "Both say where the ferryman is, and they differ.", gameTimeKnown: true,
        first: { text: "The ferryman is dead.", view: "The DM's view", session: 3, evidence: [ev("claim", 3, true, "found him in the reeds")] },
        second: { text: "The ferryman rowed the party across the river.", view: "The DM's view", session: 4, evidence: [ev("line", 4, false)] },
        answer: null,
      },
      {
        id: "c2", reason: "Two different owners for the Brass Compass.", gameTimeKnown: false,
        first: { text: "Captain Brask owns the Brass Compass.", view: "The DM's view", session: 2, evidence: [ev("event", 2, true)] },
        second: { text: "Mira Voss owns the Brass Compass.", view: "The DM's view", session: 4, evidence: [ev("line", 4, false), ev("clue", 4, true)] },
        answer: null, remindedFrom: 3,
      },
    ];
    const diff = (id: string, view: string, believes: string, truth: string, reason: string, open: ReportDifference["open"]): ReportDifference => ({
      id, view, believes, truth, reason, evidence: [ev("line", 4, false), ev("claim", 3, true, "swore on the Circle")], answer: null, open,
    });
    const differences = {
      disguised: [
        diff("d-lie", "The party", "Aldric is loyal to the Lantern Circle.", "Aldric serves the Ashen Crown.", "Aldric has hidden it on purpose.", { a: "n2", b: "n12" }),
        {
          ...diff("d-lie2", "Cerric", "Valyra hid the key", "", "Cerric swore it was true.", null),
          evidence: [ev("source", 4, true), ev("claim", 3, true, "swore on the Circle")],
          kind: "lie" as const,
          liar: "Valyra",
        },
        {
          ...diff("d-lie3", "The party", "The harbour master sold the map", "", "The party thinks someone is lying.", null),
          evidence: [ev("source", 4, false)],
          kind: "lie" as const,
          liar: null,
        },
      ],
      misunderstood: [diff("d-mix", "Tamsin, a player character", "The shrine key opens the keep.", "The shrine key opens the shrine only.", "They saw it fit a lock and guessed the rest.", { a: "n1", b: "n20" })],
      false: [diff("d-plan", "The party", "Old Pell is a priest.", "Old Pell is a smuggler.", "Nothing said so, but they all say it.", null)],
    };
    return { contradictions, differences };
  };
  const reportOf = (campaignRef: string, at: number): SessionReport => {
    const key = `${campaignRef}:${at}`;
    const got = reports.get(key) ?? { made: !campaignRef.endsWith(".report-none") && !campaignRef.endsWith(".report-failed"), tries: 0, answers: new Map<string, ReportAnswer>() };
    reports.set(key, got);
    const session = { at, number: 4 };
    const none = { contradictions: 0, disguised: 0, misunderstood: 0, false: 0, open: 0, answered: 0 };
    if (got.failed) {
      return { session, state: "failed", progress: { stage: "grading", done: 2, total: 5, unit: "items", startedAt: 1791000000, updatedAt: 1791000040, serverNow: 1791000100, state: "failed", reason: "The AI helper stopped answering." }, counts: none, contradictions: [], differences: { disguised: [], misunderstood: [], false: [] } };
    }
    if (!got.made) return { session, state: "none", counts: none, contradictions: [], differences: { disguised: [], misunderstood: [], false: [] } };
    if (got.looks === undefined && got.tries > 0) {
      got.looks = 0;
    }
    if (got.looks !== undefined && got.looks < 2) {
      got.looks += 1;
      return { session, state: "making", progress: { stage: got.looks === 1 ? "reading" : "grading", done: got.looks === 1 ? null : 2, total: got.looks === 1 ? null : 5, unit: "items", startedAt: 1791000000, updatedAt: 1791000000 + got.looks * 10, serverNow: 1791000000 + got.looks * 12, state: "running" }, counts: none, contradictions: [], differences: { disguised: [], misunderstood: [], false: [] } };
    }
    // A ready report the call limit cut short: never "nothing to check" (core `left_for_next_time`).
    if (campaignRef.endsWith(".report-cut")) return { session, state: "ready", counts: none, notSorted: 3, leftForNextTime: true, contradictions: [], differences: { disguised: [], misunderstood: [], false: [] } };
    if (campaignRef.endsWith(".report-empty")) return { session, state: "ready", counts: none, contradictions: [], differences: { disguised: [], misunderstood: [], false: [] } };
    const items = reportItems();
    const withAnswer = <T extends { id: string; answer: ReportAnswer | null }>(x: T): T => ({ ...x, answer: got.answers.get(x.id) ?? null });
    const contradictions = items.contradictions.map(withAnswer);
    const differences = {
      disguised: items.differences.disguised.map(withAnswer),
      misunderstood: items.differences.misunderstood.map(withAnswer),
      false: items.differences.false.map(withAnswer),
    };
    const all = [...contradictions, ...differences.disguised, ...differences.misunderstood, ...differences.false];
    const answered = all.filter((x) => x.answer).length;
    return {
      session, state: "ready",
      counts: { contradictions: contradictions.length, disguised: differences.disguised.length, misunderstood: differences.misunderstood.length, false: differences.false.length, open: all.length - answered, answered },
      contradictions, differences,
    };
  };
  const startMade = (sessionAt: number, writtenBy?: string): Recap => {
    const ref = `100.cmp1.${sessionAt}`;
    const base = recaps[0]!;
    const now = Math.floor(Date.now() / 1000);
    const next: Recap = {
      ...base,
      ref,
      sessionAt,
      title: "A made recap",
      working: true,
      state: "queued",
      restartedAt: now,
      serverNow: now,
      writtenBy: writtenBy ?? null,
      uploadedAt: writtenBy ? now : 0,
    };
    recaps.push(next);
    writing.set(ref, 2);
    made.set(sessionAt, ref);
    return { ...next };
  };
  const audioAsked = new Set<string>(); // a recap asked for again once: the next ask is "too soon"
  const fixLooks = new Map<string, number>();
  // The recap's names to check (#2114 part 3): an answered name shows "answering" on the next look
  // and is gone on the one after, as the bot's queue would. `Garrick` answers with a failure.
  const nameLooks = new Map<string, number>();
  const nameChanges = new Map<string, { words: string; error: string; looks: number }>();
  const nameFailed = new Set<string>();
  // Split, group and Undo answers (#3406): the bot's result for each name, read on the second look. An Undo that
  // works takes the answer back, so the name has none left and the page reads it as done.

  const nameAnswers = new Map<string, { looks: number; result: NameAnswerResult }>();
  const clarified = new Set<string>(); // names answered on the page of one name (#3604)
  // The Plot check (#2124): the recap text last checked, the questions, and how many "checking" looks are left.
  const plotText = new Map<string, string>();
  const plotLooks = new Map<string, number>();
  const plotIssues = new Map<string, PlotIssue[]>();
  const plotTalk = new Map<string, PlotMessage[]>(); // the talk about each question
  const plotAnswerIn = new Map<string, number>(); // looks left before PlotBot answers
  const plotWontSave = new Set<string>(); // notes whose Save fails (a message with "nosave" in it)
  const plotSavingSeen = new Set<string>(); // notes that have been read once as "saving"
  const seedPlot = (): PlotIssue[] => [
    {
      id: "i1",
      kind: "dead_acts",
      level: "likely",
      sentence: 1,
      sentenceText: "Ulfgar opened the gate.",
      reason: "Ulfgar died in session 6.",
      source: { text: "Ulfgar fell to the ghoul at the bridge.", session: "The Bridge at Dusk" },
      answer: null,
    },
    {
      id: "i2",
      kind: "item_twice",
      level: "probable",
      sentence: 2,
      sentenceText: "Mara kept the silver key.",
      reason: "The silver key was last with Brannoch.",
      source: { text: "Brannoch pocketed the silver key.", session: "The Silver Key" },
      answer: null,
    },
  ];
  const voiceLooks = new Map<string, { looks: number; size: number }>();
  let sharedCount = 0;
  // A recap asked to try again is "being made" for one more read, then ready (the real API takes
  // minutes; the page polls). The page must show the working state at once, not the old failure.
  const writing = new Map<string, number>();
  const settle = (r: Recap): void => {
    writing.delete(r.ref);
    Object.assign(r, { working: false, state: "ready", canTryAgain: r.status === "draft" && r.triesLeft > 0 });
    if (r.progress) r.progress = { ...r.progress, state: "done" };
  };
  const find = async (ref: string): Promise<Recap> => {
    await reachable();
    signedIn();
    const found = recaps.find((r) => r.ref === ref);
    if (!found) throw new ApiError("not-found");
    return found;
  };

  // The choice's answer without its progress (#3355): the long body `campaignSettingAnswer` puts the progress on.
  const settingAnswerBase = async (ref: string, answer: string): Promise<CampaignSettingAnswer> => {
      calls.push(`campaignSettingAnswer:${ref}:${answer}`);
      await reachable();
      signedIn();
      const asked = settingAnswers.get(answer);
      if (!asked || asked.ref !== ref) throw new ApiError("not-found");
      const base = { setting: asked.setting, value: asked.value, note: "", error: "" };
      if (/\.cs-(offline|stalled)$/.test(ref)) return { ...base, state: "waiting" };
      // `.cs-working`: the bot has taken the choice and is saving it (the stage the bot reports, #3347).
      if (/\.cs-working$/.test(ref)) return { ...base, state: "working" };
      // `.cs-late`: the bot answers on the 40th look, long after the page gave up waiting live.
      if (/\.cs-late$/.test(ref) && (lateLooks.set(answer, (lateLooks.get(answer) ?? 0) + 1).get(answer) ?? 0) < 40)
        return { ...base, state: "waiting" };
      if (/\.cs-refused$/.test(ref)) return { ...base, state: "failed", error: "refused", note: "That limit is **not** allowed." };
      if (
        /\.cs-failed$/.test(ref) ||
        (asked.setting === "optional_rule" && /\.or-failed$/.test(ref)) ||
        (asked.setting === "co_dm" && /\.gm-failed$/.test(ref))
      )
        return { ...base, state: "failed", error: "failed" };
      if (asked.setting === "co_dm") {
        const list = gameMastersOf(ref);
        const person = list.find((g) => g.userId === asked.value);
        if (asked.on === true) {
          const member = PRETEND_MEMBERS.find((m) => m.userId === asked.value);
          if (person) return { ...base, state: "failed", error: "refused", note: `**${person.name}** is already a game master.` };
          if (!member) return { ...base, state: "failed", error: "bad_value" };
          if (list.length >= GAME_MASTERS_MAX)
            return { ...base, state: "failed", error: "refused", note: `A campaign can have at most ${GAME_MASTERS_MAX} game masters. Remove one before adding another.` };
          list.push({ userId: member.userId, name: member.name, plan: false, you: false });
          return { ...base, state: "done", note: `**${member.name}** is now a game master.` };
        }
        if (!person) return { ...base, state: "failed", error: "refused", note: "They aren't a game master any more." };
        if (person.plan)
          return { ...base, state: "failed", error: "refused", note: `**${person.name}** holds this campaign's plan, so they can't be removed.` };
        list.splice(list.indexOf(person), 1);
        return { ...base, state: "done", note: `**${person.name}** is no longer a game master.` };
      }
      // Where the story is set (#4292): `.wd-refused` is the store's own refusal; keep needs a guess; a world sets it, a kept one.
      if (asked.setting === "world") {
        if (/\.wd-refused$/.test(ref)) return { ...base, state: "failed", error: "refused", note: "That guess had already changed. The card now shows the latest." };
        const now = worldOf(ref);
        if (asked.value.startsWith("keep:")) {
          if (!now?.guessed || asked.value !== `keep:${now.id}`) return { ...base, state: "failed", error: "refused", note: "That guess had already changed. The card now shows the latest." };
          worlds.set(ref, { ...now, guessed: false });
          return { ...base, state: "done" };
        }
        const picked = asked.value.startsWith("own:") ? asked.value.slice(4) : (PRETEND_WORLDS.find((w) => `world:${w.key}` === asked.value)?.description ?? "");
        if (!picked) return { ...base, state: "failed", error: "bad_value" };
        worlds.set(ref, { id: "w2", name: picked, guessed: false });
        return { ...base, state: "done" };
      }
      // Who can see the channels (#3894): `.sc-refused` is Discord's own refusal, `.sc-notyet` saves but could not change the channels yet.
      if (asked.setting === "channels_visibility") {
        if (/\.sc-refused$/.test(ref)) return { ...base, state: "failed", error: "refused", note: "That didn't save." };
        channelScopeOf(ref).visibility = asked.value === "everyone" ? "everyone" : "people";
        const note = /\.sc-notyet$/.test(ref)
          ? "Saved, but the channels haven't changed yet. DMbot needs **Manage Channels**."
          : /\.sc-role$/.test(ref) && asked.value === "people"
            ? "A role in this server still lets its members see these channels. Ask a server admin to take it off the channels' permissions."
            : "";
        return { ...base, state: "done", note };
      }
      if (asked.setting === "channel_person") {
        const scope = channelScopeOf(ref);
        const known = [...PRETEND_MEMBERS, ...PRETEND_BY_HAND].find((m) => m.userId === asked.value);
        if (asked.on === true) {
          if (/\.sc-refused$/.test(ref)) return { ...base, state: "failed", error: "refused", note: "Bots can't be added. Pick a person." };
          if (!known) return { ...base, state: "failed", error: "bad_value" };
          if (scope.byHand.length >= CHANNEL_PEOPLE_MAX)
            return { ...base, state: "failed", error: "refused", note: `The list is full (${CHANNEL_PEOPLE_MAX} people). Remove someone first.` };
          if (!scope.byHand.some((p) => p.userId === known.userId)) scope.byHand.push({ userId: known.userId, name: known.name });
          return { ...base, state: "done" };
        }
        scope.byHand = scope.byHand.filter((p) => p.userId !== asked.value);
        return { ...base, state: "done" };
      }
      // Sharing the story (#3741): `.ss-failed` is a refusal, with nothing changed; every other campaign says done at once.
      if (asked.setting === "ask_before_adding") return { ...base, state: "done" };
      // Map checks (#4687): a refusal is `.mc-refused`, with nothing changed; every other campaign says done at once.
      if (asked.setting === "map_checks") {
        if (/\.mc-refused$/.test(ref)) return { ...base, state: "failed", error: "refused" };
        return { ...base, state: "done" };
      }
      // Rules cards (#5155): a refusal is `.rc-refused`, with nothing changed; every other campaign says done at once.
      if (asked.setting === "rules_cards") {
        if (/\.rc-refused$/.test(ref)) return { ...base, state: "failed", error: "refused" };
        return { ...base, state: "done" };
      }
      if (asked.setting === "share_improve") {
        if (/\.ss-failed$/.test(ref)) return { ...base, state: "failed", error: "refused" };
        return { ...base, state: "done" };
      }
      if (asked.setting === "pause") {
        if (/\.pa-noroom$/.test(ref) && asked.on === false)
          return { ...base, state: "failed", error: "refused", note: "You have no free place on your plan. Pause another campaign first." };
        return { ...base, state: "done", note: asked.on ? "Paused." : "Unpaused." };
      }
      if (asked.setting === "rulesets") {
        if (/\.rs-refused$/.test(ref)) return { ...base, state: "failed", error: "refused", note: "**Your plan** can't change the `rules`." };
        return { ...base, state: "done", note: "" };
      }
      if (asked.setting === "dndbeyond_invite") {
        if (/\.di-refused$/.test(ref)) return { ...base, state: "failed", error: "refused", note: "**Your plan** doesn't allow a `join` button." };
        return { ...base, state: "done", note: "" };
      }
      if (asked.setting === "story_mode") {
        if (/\.sm-refused$/.test(ref)) return { ...base, state: "failed", error: "refused", note: "**Shared story** needs a `confirmation`." };
        return { ...base, state: "done", note: "" };
      }
      if (asked.setting === "optional_rule") {
        const rule = PRETEND_RULES.find((r) => r.id === asked.value);
        if (!rule) return { ...base, state: "failed", error: "bad_value" };
        const mine = ruleChoices.get(ref) ?? new Map<string, boolean>();
        mine.set(rule.id, asked.on === true);
        ruleChoices.set(ref, mine);
        return { ...base, state: "done", note: `${rule.name} is now ${asked.on ? "on" : "off"}.` };
      }
      if (asked.setting === "retention" && asked.value === "30" && asked.confirm !== true)
        return { ...base, state: "failed", error: "needs_confirm" };
      const note =
        asked.setting === "retention" ? `Saved. Sessions older than ${asked.value} days are deleted every night.` : "";
      return { ...base, state: "done", note };
    };
  // The Shared story adventure's calls (#3694), apart from the rest as in the real client: `adventureApi` hands them out.
  const adventureMock: AdventureApi = {
    // The Shared story adventure (#3694 slices A and B): made-up files and chapters only. A reference ending ".no-adventure" is a campaign with
    // none, ".adventure-off" has Shared story off, ".player" is not a DM (404).
    async adventure(ref) {
      calls.push(`adventure:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      const at = Math.floor(Date.now() / 1000);
      const none = ref.includes(".no-adventure");
      const built = {
        mode: ref.includes(".adventure-off") ? "off" : ref.includes(".adventure-watch") ? "watch" : "guide",
        documents: none
          ? []
          : [
              { id: "d1", name: "The Glass Orchard.pdf", characters: 120000, restored: false, addedAt: at - 9000, read: { status: "done" as const, nextChunk: 40, totalChunks: 40, stopReason: "", skippedParts: 2, updatedAt: at - 8000 }, found: { chapters: 12, places: 1, people: 30, links: 4 } },
              { id: "d2", name: "Second Book.docx", characters: 40000, restored: false, addedAt: at - 800, read: { status: "stopped" as const, nextChunk: 5, totalChunks: 20, stopReason: "month_cap", skippedParts: 0, updatedAt: at - 300 }, found: { chapters: 0, places: 0, people: 0, links: 0 } },
              { id: "d3", name: "Notes.txt", characters: 3000, restored: true, addedAt: at - 100, read: null, found: { chapters: 0, places: 0, people: 0, links: 0 } },
            ],
        documentsMax: 20,
        charactersMax: 2000000,
        charactersHeld: none ? 0 : 163000,
      };
      const added = adventureGiven.filter((g) => g.ref === ref).map((g, i) => ({ id: `g${i + 1}`, name: g.name, characters: 5000, restored: false, addedAt: Math.floor(Date.now() / 1000), read: null, found: { chapters: 0, places: 0, people: 0, links: 0 } }));
      const sentence = "Reading this file costs about 12 AI credits. You have 480 left this month.";
      const docs = [...built.documents, ...added].map((d) => {
        const step = adventureReading.get(`${ref}:${d.id}`);
        if (step === undefined) return { ...d, estimate: d.read === null && !d.restored ? sentence : d.read?.status === "stopped" ? sentence : null };
        adventureReading.set(`${ref}:${d.id}`, step + 1);
        const done = step >= 3;
        return {
          ...d,
          estimate: null,
          read: { status: done ? ("done" as const) : ("reading" as const), nextChunk: done ? 20 : 5 + step * 5, totalChunks: 20, stopReason: "", skippedParts: 0, updatedAt: Math.floor(Date.now() / 1000) },
          found: done ? { chapters: 3, places: 2, people: 9, links: 1 } : d.found,
        };
      });
      return { ...built, documents: docs.filter((d) => !adventureGone.has(`${ref}:${d.id}`)) };
    },
    // Guide me (#3694 slice F): a made-up answer; the DM's pick is kept per campaign until cleared.
    async adventureGuide(ref, document, job, chapter) {
      calls.push(`adventureGuide:${ref}:${document}:${job}:${chapter ?? "-"}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      if (ref.includes(".not-guide")) throw new ApiError("not-on");
      const id = `guide-${adventureGuides.size + 1}`;
      if (job === "pick" && chapter) adventurePick.set(ref, chapter);
      if (job === "clear") adventurePick.delete(ref);
      adventureGuides.set(id, { ref, job, document, looks: 0 });
      return { guide: id };
    },
    async adventureGuiding(ref, guide) {
      calls.push(`adventureGuiding:${ref}:${guide}`);
      await reachable();
      signedIn();
      const got = adventureGuides.get(guide);
      if (!got) throw new ApiError("not-found");
      got.looks += 1;
      const at = Math.floor(Date.now() / 1000);
      const base = { error: "", job: got.job, documentId: got.document, createdAt: at - got.looks, updatedAt: at, serverNow: at };
      if (got.looks < 2) return { ...base, state: "working" as const, answer: null };
      const chapters = [
        { id: "c1", name: "Made-up chapter one" },
        { id: "c2", name: "Made-up chapter two" },
        { id: "c3", name: "Made-up chapter three" },
      ];
      const picked = adventurePick.get(ref);
      const chosen = chapters.find((c) => c.id === picked) ?? null;
      return {
        ...base,
        state: "done" as const,
        answer: {
          text: chosen ? `The table is in ${chosen.name} (you said so).\nAhead: a made-up place.` : "The table seems to be in Made-up chapter two.\nAhead: a made-up place.",
          picked: chosen !== null,
          chapter: chosen,
          chapters,
        },
      };
    },
    // Match names (#3694 slice G1): two made-up pairs; answers are kept per campaign, and a save of a pair named "Gate" is refused as already linked.
    async adventureMatch(ref, body) {
      calls.push(`adventureMatch:${ref}:${body.job}${body.job === "decide" ? `:${body.picks.map((p) => `${p[0]}>${p[1]}=${p[2]}`).join(",")}` : ""}${body.job === "undo" ? `:${body.source}` : ""}${body.job === "options" ? `:${body.skip}` : ""}${body.job === "pick" || body.job === "unpick" ? `:${body.plan}` : ""}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      if (ref.includes(".match-busy")) throw new ApiError("slow-down");
      const id = `match-${adventureMatches.size + 1}`;
      adventureMatches.set(id, { ref, body, looks: 0 });
      return { match: id };
    },
    async adventureMatching(ref, match) {
      calls.push(`adventureMatching:${ref}:${match}`);
      await reachable();
      signedIn();
      const got = adventureMatches.get(match);
      if (!got) throw new ApiError("not-found");
      got.looks += 1;
      const at = Math.floor(Date.now() / 1000);
      const base = { error: "", job: got.body.job, canUndo: false, createdAt: at - got.looks, updatedAt: at, serverNow: at };
      if (got.looks < 2) return { ...base, state: "working" as const, answer: null };
      // One name's own links (#3694 slice G2): thirty made-up entries in the book, up to twenty-five a page; a name "Taken" refuses a pick.
      if (got.body.job === "options" || got.body.job === "pick" || got.body.job === "unpick") {
        const body = got.body;
        const key = `${ref}:${body.entity}`;
        const mine = adventureLinks.get(key) ?? new Set<string>();
        const entry = (n: number) => ({ planId: `p${n}`, name: `Entry ${n}`, kind: n % 2 ? "character" : "place", chapter: n % 3 ? `Chapter ${n % 3}` : "" });
        const all = Array.from({ length: ref.includes(".link-none") ? 0 : 30 }, (_, i) => entry(i + 1));
        if (body.job === "options") {
          const rest = all.filter((e) => !mine.has(e.planId));
          return { ...base, state: "done" as const, answer: { entity: { id: body.entity, name: "Mira" }, linked: all.filter((e) => mine.has(e.planId)), options: rest.slice(body.skip, body.skip + 25), total: rest.length, offset: body.skip, pageSize: 25 } };
        }
        if (body.job === "pick" && ref.includes(".link-taken")) return { ...base, state: "done" as const, answer: { written: 0, refusal: "taken_book", at: 0 } };
        const had = mine.has(body.plan);
        if (body.job === "pick") mine.add(body.plan);
        else mine.delete(body.plan);
        adventureLinks.set(key, mine);
        const wrote = body.job === "pick" ? !had : had;
        if (wrote) adventureUndoers.set(match, () => (body.job === "pick" ? mine.delete(body.plan) : mine.add(body.plan)));
        return { ...base, state: "done" as const, canUndo: wrote, answer: { written: wrote ? 1 : 0, refusal: "", at: null } };
      }
      if (got.body.job === "suggest") {
        const left = [
          { planId: "b1", planName: "Captain Varn", planKind: "character", entityId: "e1", entityName: "Varn" },
          { planId: "b2", planName: "The Salt Gate", planKind: "place", entityId: "e2", entityName: "Gate" },
        ].filter((p) => !adventureMatched.has(`${ref}:${p.planId}`));
        return { ...base, state: "done" as const, answer: { pairs: ref.includes(".match-none") ? [] : left } };
      }
      if (got.body.job === "decide") {
        const picks = got.body.picks;
        const stopAt = picks.findIndex((p) => p[0] === "b2" && p[2] === "same" && ref.includes(".match-taken"));
        const written = stopAt === -1 ? picks.length : stopAt;
        for (const p of picks.slice(0, written)) adventureMatched.add(`${ref}:${p[0]}`);
        return { ...base, state: "done" as const, canUndo: written > 0, answer: { written, refusal: stopAt === -1 ? "" : "taken_book", at: stopAt === -1 ? null : stopAt } };
      }
      if (got.body.job === "undo") adventureUndoers.get(got.body.source)?.(); // (a link change taken back)
      for (const key of [...adventureMatched].filter((k) => k.startsWith(`${ref}:`))) adventureMatched.delete(key);
      return { ...base, state: "done" as const, answer: { undone: 1, note: ref.includes(".match-late") ? "too_late" : "" } };
    },
    async adventureStartRead(ref, document) {
      calls.push(`adventureStartRead:${ref}:${document}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      if (document === "d1") throw new ApiError("not-readable");
      if (document === "d3") throw new ApiError("not-readable");
      const id = `read-${adventureStarts.size + 1}`;
      adventureStarts.set(id, { ref, document, looks: 0 });
      return { read: id };
    },
    async adventureStarting(ref, read) {
      calls.push(`adventureStarting:${ref}:${read}`);
      await reachable();
      signedIn();
      const got = adventureStarts.get(read);
      if (!got) throw new ApiError("not-found");
      got.looks += 1;
      const at = Math.floor(Date.now() / 1000);
      const base = { error: "", documentId: got.document, createdAt: at - got.looks, updatedAt: at, serverNow: at };
      if (got.looks < 2) return { ...base, state: "working" as const };
      adventureReading.set(`${ref}:${got.document}`, 0); // (the read has started: its progress is in the list from now)
      return { ...base, state: "done" as const };
    },
    async adventureGive(ref, file, name) {
      calls.push(`adventureGive:${ref}:${name}:${file.size}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      if (name.includes("badfile")) throw new ApiError("bad-file");
      if (name.includes("busyfile")) throw new ApiError("slow-down");
      const id = `give-${adventureGives.size + 1}`;
      adventureGives.set(id, { ref, name, size: file.size, looks: 0 });
      return { give: id };
    },
    async adventureGiving(ref, give) {
      calls.push(`adventureGiving:${ref}:${give}`);
      await reachable();
      signedIn();
      const got = adventureGives.get(give);
      if (!got) throw new ApiError("not-found");
      got.looks += 1;
      const at = Math.floor(Date.now() / 1000);
      const base = { error: "", name: got.name, sizeBytes: got.size, characters: 0, chunks: 0, createdAt: at - got.looks, updatedAt: at, serverNow: at };
      if (got.looks === 1) return { ...base, state: "waiting" as const, stage: "waiting" as const };
      if (got.looks === 2) return { ...base, state: "working" as const, stage: "reading" as const };
      if (got.name.includes("dupfile")) return { ...base, state: "failed" as const, stage: "failed" as const, error: "already" };
      if (got.name.includes("emptyfile")) return { ...base, state: "failed" as const, stage: "failed" as const, error: "no_text" };
      adventureGiven.push({ ref, name: got.name, size: got.size });
      return { ...base, state: "done" as const, stage: "done" as const, characters: 5000, chunks: 3 };
    },
    async adventureRemove(ref, document) {
      calls.push(`adventureRemove:${ref}:${document}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      if (!["d1", "d2", "d3"].includes(document)) throw new ApiError("not-found");
      const id = `rm-${adventureRemovals.size + 1}`;
      adventureRemovals.set(id, { document, looks: 0 });
      return { removal: id };
    },
    async adventureRemoval(ref, removal) {
      calls.push(`adventureRemoval:${ref}:${removal}`);
      await reachable();
      signedIn();
      const got = adventureRemovals.get(removal);
      if (!got) throw new ApiError("not-found");
      got.looks += 1;
      const at = Math.floor(Date.now() / 1000);
      if (got.looks < 2) return { id: removal, state: "working" as const, error: "", updatedAt: at };
      if (got.document === "d2") return { id: removal, state: "failed" as const, error: "failed", updatedAt: at }; // (the second file always fails: the failure words)
      adventureGone.add(`${ref}:${got.document}`);
      return { id: removal, state: "done" as const, error: "", updatedAt: at };
    },
    async adventureRead(ref, offset) {
      calls.push(`adventureRead:${ref}:${offset}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      const total = ref.includes(".nothing-read") ? 0 : 120;
      const items = Array.from({ length: Math.max(0, Math.min(50, total - offset)) }, (_, i) => {
        const n = offset + i + 1;
        const kind = (["chapter", "place", "person", "link"] as const)[n % 4]!;
        return { kind, name: kind === "link" ? `Gate ${n} → Key ${n}` : `Made-up ${kind} ${n}`, summary: `A made-up line about number ${n}.`, quote: n % 3 === 0 ? `“A made-up quote ${n}.”` : "" };
      });
      return { total, offset, items };
    },
  };
  return {
    calls,
    adventureApi: async () => adventureMock,
    async recaps() {
      calls.push("recaps");
      await reachable();
      signedIn();
      return recaps.map((r) => ({ ...r }));
    },
    async recap(ref) {
      calls.push(`recap:${ref}`);
      const r = await find(ref);
      const left = writing.get(ref);
      if (left !== undefined) {
        if (left <= 1) settle(r);
        else writing.set(ref, left - 1);
      }
      return { ...r };
    },
    // Recaps for past sessions (#2610): the shapes of `GET past-sessions`, `POST /me/recaps/{ref}/again` and
    // `POST /me/campaigns/{ref}/recaps/upload`, and their codes (#2613, #2614).
    async pictures(campaignRef, filter) {
      calls.push(`pictures:${campaignRef}:${JSON.stringify(filter)}`);
      await reachable();
      signedIn();
      const dm = !campaignRef.endsWith(".player");
      // Newest first; a page is three. `before` is a cursor "at:n": the pictures after it in that order, so a
      // picture deleted since (or a filter that hides it) does not restart the list, as on the server.
      const cursorOf = (p: { at: number; n: number }): string => `${p.at}:${p.n}`;
      let rows = [...pictureRows].sort((a, b) => b.at - a.at || b.n - a.n);
      if (filter.before) {
        const [at, n] = filter.before.split(":").map(Number);
        rows = rows.filter((p) => p.at < at! || (p.at === at && p.n < n!));
      }
      if (!dm) rows = rows.filter((p) => !(p as { dmOnly?: boolean }).dmOnly);
      if (filter.session !== undefined) rows = rows.filter((p) => p.sessionNumber === filter.session);
      if (filter.poster) rows = rows.filter((p) => p.poster === filter.poster);
      if (filter.q) {
        const needle = filter.q.trim().toLowerCase();
        rows = rows.filter((p) => p.description.toLowerCase().includes(needle));
      }
      const page = rows.slice(0, 3);
      return {
        pictures: page.map((p) => ({
          code: p.code,
          cursor: cursorOf(p),
          at: p.at,
          sessionNumber: p.sessionNumber,
          poster: p.poster,
          description: p.description,
          previewUrl: `/pictures/preview-${p.n}.webp`,
          permanent: p.permanent,
          isPublic: p.isPublic,
          mine: p.poster === "Mira",
          ...((p as { dmOnly?: boolean }).dmOnly ? { dmOnly: true, uploadLabel: (p as { uploadLabel?: string }).uploadLabel } : {}),
        })),
        more: rows.length > 3,
        isDm: dm,
        usage: dm
          ? { usedMb: 312, limitMb: 500, permanentMb: permanentMb(), permanentLimitMb: PERMANENT_LIMIT_MB }
          : null,
        sessions: [2],
        posters: ["Cerric", "Mira"],
      };
    },
    async pictureAction(campaignRef, code, action) {
      calls.push(`pictureAction:${campaignRef}:${code}:${action}`);
      await reachable();
      signedIn();
      const dm = !campaignRef.endsWith(".player");
      if (!dm && (action === "permanent" || action === "not-permanent")) throw new ApiError("not-allowed");
      const picture = pictureRows.find((p) => p.code === code);
      if (!picture) throw new ApiError("not-found");
      // Only the poster or a DM may change a picture; the server's refusal says so in its words (#3275).
      if (!dm && picture.poster !== "Mira") {
        throw Object.assign(new ApiError("refused"), { note: "Only the person who posted it or a DM can do that." });
      }
      // Deleting pic-5 answers "waiting" (the bot still has it) and still removes the picture, so the page's
      // "Working on it" state can be tested; every other success answers "done".
      const waiting = action === "delete" && code === "pic-5";
      if (action === "delete") {
        pictureRows.splice(pictureRows.indexOf(picture), 1);
      } else if (action === "make-private") {
        picture.isPublic = false;
      } else if (action === "make-public") {
        picture.isPublic = true;
      } else if (action === "permanent") {
        // Picture 5 is the fifth permanent pick the limit refuses: four pictures fill 400 MB.
        if (!picture.permanent && permanentMb() + PICTURE_MB > PERMANENT_LIMIT_MB) throw new ApiError("permanent-full");
        picture.permanent = true;
      } else {
        picture.permanent = false;
      }
      return waiting ? { state: "waiting" as const, note: "", id: "act-5" } : { state: "done" as const, note: "" };
    },
    // How the waiting delete of pic-5 stands (#3355): working on the first look, done on the second.
    async pictureActionLook(campaignRef, id) {
      calls.push(`pictureActionLook:${campaignRef}:${id}`);
      await reachable();
      signedIn();
      const looks = (pictureLooks.get(String(id)) ?? 0) + 1;
      pictureLooks.set(String(id), looks);
      const now = Math.floor(Date.now() / 1000);
      return {
        id,
        action: "delete",
        state: looks > 1 ? ("done" as const) : ("working" as const),
        stage: looks > 1 ? "done" : "working",
        note: "",
        startedAt: now - 5,
        updatedAt: now,
        serverNow: now,
        stalled: false,
      };
    },
    async sessionNotesList(campaignRef) {
      calls.push(`sessionNotesList:${campaignRef}`);
      await reachable();
      signedIn();
      if (campaignRef.endsWith(".player")) throw new ApiError("not-allowed");
      return {
        sessions: [
          { sessionAt: 1791000000, sessionNumber: 2, beats: 3, writtenAt: 1791003700 },
          { sessionAt: 1790000000, sessionNumber: null, beats: 1, writtenAt: 1790003700 },
        ],
      };
    },
    async sessionNotes(campaignRef, at) {
      calls.push(`sessionNotes:${campaignRef}:${at}`);
      await reachable();
      signedIn();
      if (campaignRef.endsWith(".player")) throw new ApiError("not-allowed");
      if (at === 1791000000) return { sessionAt: at, sessionNumber: 2, writtenAt: 1791003700, beats: [{ number: 1, what: "The party crosses the river", who: ["Cerric", "Mira"], where: "The Brass Ford", kind: "travel" }, { number: 2, what: "Cerric swears an oath", who: ["Cerric"], where: "", kind: "talk" }, { number: 3, what: "A storm closes the ford", who: [], where: "The Brass Ford", kind: "event" }] };
      if (at === 1790000000) {
        return {
          sessionAt: at, sessionNumber: null, writtenAt: 1790003700,
          beats: [{ number: 1, what: "The party meets the ferryman", who: ["Mira"], where: "", kind: "talk" }],
        };
      }
      throw new ApiError("not-found");
    },
    async pastSessions(campaignRef) {
      calls.push(`pastSessions:${campaignRef}`);
      await reachable();
      signedIn();
      if (campaignRef.endsWith(".player")) throw new ApiError("not-allowed");
      const ref = (at: number): string => `${campaignRef}.${at}`;
      const ready = (approved: boolean): NonNullable<PastSession["recap"]> => ({
        state: "ready", status: "draft", working: false, approved, writtenBy: null, canMakeAgain: true,
      });
      const mine = (at: number): PastSession["recap"] => {
        const r = recaps.find((x) => x.ref === made.get(at));
        return r
          ? { state: r.state, status: "draft", working: r.working, approved: false, writtenBy: r.writtenBy ?? null, canMakeAgain: !r.working }
          : null;
      };
      return {
        sessions: [
          { ref: ref(1791000000), sessionAt: 1791000000, sessionNumber: 4, sessionSeconds: 9300, hasTranscript: true, held: false, recap: ready(true) },
          { ref: ref(1790000000), sessionAt: 1790000000, sessionNumber: 3, sessionSeconds: 7200, hasTranscript: true, held: false, recap: mine(1790000000) },
          { ref: ref(1789000000), sessionAt: 1789000000, sessionNumber: 2, sessionSeconds: 5400, hasTranscript: true, held: false,
            recap: { state: "failed", status: "draft", working: false, approved: false, writtenBy: null, canMakeAgain: true } },
          { ref: ref(1788000000), sessionAt: 1788000000, sessionNumber: 1, sessionSeconds: 3600, hasTranscript: false, held: false, recap: null },
        ],
      };
    },
    // The after-session report (#2661), the shapes agreed on the issue. A campaign ending in `.report-none`
    // starts with no report (Make it, then a short wait with progress); `.report-failed` fails the first
    // time; `.report-empty` has nothing to check; `.player` is refused. Answers keep their place until a
    // reload, and Undo puts an item back.
    async sessionReport(campaignRef, at) {
      calls.push(`sessionReport:${campaignRef}:${at}`);
      await reachable();
      signedIn();
      if (campaignRef.endsWith(".player")) throw new ApiError("not-allowed");
      return reportOf(campaignRef, at);
    },
    async makeSessionReport(campaignRef, at) {
      calls.push(`makeSessionReport:${campaignRef}:${at}`);
      await reachable();
      signedIn();
      if (campaignRef.endsWith(".player")) throw new ApiError("not-allowed");
      const got = reports.get(`${campaignRef}:${at}`) ?? { made: false, tries: 0, answers: new Map<string, ReportAnswer>() };
      reports.set(`${campaignRef}:${at}`, got);
      got.tries += 1;
      got.made = !(campaignRef.endsWith(".report-failed") && got.tries === 1);
      got.failed = !got.made;
      return reportOf(campaignRef, at);
    },
    async answerReport(campaignRef, at, id, action) {
      calls.push(`answerReport:${campaignRef}:${at}:${id}:${action}`);
      await reachable();
      signedIn();
      const got = reports.get(`${campaignRef}:${at}`);
      if (!got) throw new ApiError("gone");
      if (action === "undo") {
        got.answers.delete(id);
        return;
      }
      if (id === "c-gone" || (got.answers.has(id) && got.answers.get(id)?.action !== "remind")) throw new ApiError("gone");
      if (id === "d-mix" && action === "fix") throw new ApiError("cannot-write");
      got.answers.set(id, { action, at: 1791000500 });
    },
    // "Names fixed this session" (#2645), the shapes agreed on the issue. A recap whose address contains
    // `.names-none` has nothing fixed; `.player` is refused. Undo marks the line undone (the line stays,
    // as "Put back"); the id `nf-gone` was already changed since (`gone`) and `nf-busy` can't be written now.
    // Who was in a scene (#2577), the shapes agreed on the issue: refused when the recap can't be edited or
    // a name is not one of its characters; scene 3 finds the recap changed the first time (`stale`).
    async setBeatPresent(recapRef, n, present) {
      calls.push(`setBeatPresent:${recapRef}:${n}:${present.join("|")}`);
      await reachable();
      signedIn();
      const r = await find(recapRef);
      if (!r.canEdit) throw new ApiError("not-allowed");
      const beat = r.beats?.find((b) => b.n === n);
      if (!beat) throw new ApiError("stale"); // no such scene: the recap was made again since the page read it
      if (n === 3 && !staleSeen.has(recapRef)) {
        staleSeen.add(recapRef);
        beat.present = ["Brannoch", "Mira"]; // what the newer text says
        throw new ApiError("stale");
      }
      if (present.some((name) => !(r.characters ?? []).includes(name))) throw new ApiError("bad-present");
      beat.present = [...present];
      beat.saved = true;
      return { n, present: [...present], saved: true };
    },
    async namesFixed(recapRef) {
      calls.push(`namesFixed:${recapRef}`);
      await reachable();
      signedIn();
      if (recapRef.includes(".player")) throw new ApiError("not-allowed");
      const none = recapRef.includes(".names-none");
      return {
        fixed: none
          ? []
          : [
              { id: "nf-kethrandil", name: "Kethrandil", times: 8, forms: [{ heard: "Keirandal", times: 5 }, { heard: "Kethrandel", times: 3 }], undone: namesUndone.has(`${recapRef}:nf-kethrandil`) },
              { id: "nf-gone", name: "Oskar Vane", times: 2, forms: [{ heard: "Oscar Vain", times: 2 }], undone: false },
              { id: "nf-busy", name: "Brindlemoor", times: 1, forms: [{ heard: "Brindle more", times: 1 }], undone: namesUndone.has(`${recapRef}:nf-busy`) },
            ],
        unsure: none ? 0 : 2,
        new: none ? 0 : 1,
      };
    },
    async undoNameFix(recapRef, id, onLook) {
      calls.push(`undoNameFix:${recapRef}:${id}`);
      await reachable();
      signedIn();
      if (id === "nf-gone") throw new ApiError("gone");
      if (id === "nf-busy") throw new ApiError("cannot-write");
      // The pretend bot takes the undo, works on it, and (for `nf-stalled`) nobody has moved it for ten minutes (#3355).
      const now = Math.floor(Date.now() / 1000);
      const stalled = id === "nf-stalled";
      const at = stalled ? now - 600 : now - 2;
      onLook?.({ stage: "waiting", startedAt: at, updatedAt: at, serverNow: now, state: stalled ? "stalled" : "running" });
      if (!stalled) onLook?.({ stage: "working", startedAt: at, updatedAt: now - 1, serverNow: now, state: "running" });
      namesUndone.add(`${recapRef}:${id}`);
      return { putBack: 8 };
    },
    async moreNames(campaignRef, onLook) {
      calls.push(`moreNames:${campaignRef}`);
      await reachable();
      signedIn();
      if (campaignRef.includes("player")) throw new ApiError("not-found");
      onLook?.({ done: 20, total: 120 }); // (core's real shape: counts, no stage)
      // The pretend bot makes 12 and 40 still wait; asking again finds none.
      const first = !moreNamesPressed.has(campaignRef);
      moreNamesPressed.add(campaignRef);
      return first ? { made: 12, left: 40 } : { made: 0, left: 0 };
    },
    async makeRecap(recapRef, replace) {
      calls.push(`makeRecap:${recapRef}${replace ? ":replace" : ""}`);
      await reachable();
      signedIn();
      const at = Number(recapRef.split(".").pop());
      if (at === 1788000000) throw new ApiError("no-lines");
      if (at === 1791000000 && !replace) throw new ApiError("needs-confirm");
      if (made.has(at) && recaps.find((x) => x.ref === made.get(at))?.working) throw new ApiError("busy");
      return startMade(at);
    },
    async addRecap(campaignRef, input) {
      calls.push(`addRecap:${campaignRef}:${input.session}:${input.link ? "link" : "text"}${input.replace ? ":replace" : ""}${input.rights ? ":rights" : ""}`);
      await reachable();
      signedIn();
      if (!rightGiven && !input.rights) throw new ApiError("needs-rights");
      if (input.link && input.link.includes("private")) throw new ApiError("doc-not-shared");
      if (input.link && !input.link.startsWith("https://docs.google.com/")) throw new ApiError("not-a-google-doc");
      if (input.session === 1791000000 && !input.replace) throw new ApiError("needs-confirm");
      rightGiven = true;
      return startMade(input.session, input.writtenBy);
    },
    async saveRecap(ref, summary, housekeeping) {
      calls.push(`saveRecap:${ref}`);
      const r = await find(ref);
      if (!r.canEdit) throw new ApiError("not-editable");
      Object.assign(r, { summary, text: summary, housekeeping });
      return { ...r };
    },
    async approveUnchecked(ref, textHash) {
      calls.push(`approveUnchecked:${ref}:${textHash}`);
      const r = await find(ref);
      if (!r.canApproveUnchecked) throw new ApiError("not-allowed");
      if (textHash !== r.textHash) throw new ApiError("changed"); // revised since the page showed it
      // As the bot would: the draft is finished as it stands, to edit and approve as usual.
      const text = (r.uncheckedDraft ?? []).join(" ");
      Object.assign(r, {
        working: false, waitingForCheck: false, state: "ready", text, summary: text, title: "Session recap",
        canEdit: true, canPost: true, canTryAgain: true, uncheckedSince: 0, uncheckedDraft: [],
        uncheckedSentences: [], canApproveUnchecked: false,
        approval: { approved: false, choice: "", approvedAt: null, canApprove: true },
      });
      return { ...r };
    },
    async approveRecap(ref, choice, options) {
      calls.push(`approveRecap:${ref}:${choice}${options?.post ? ":post" : ""}`);
      const r = await find(ref);
      if (!r.approval?.canApprove) throw new ApiError("not-allowed");
      if (choice !== "text" && !choices.canAudio) throw new ApiError("not-in-plan");
      if (choice !== "text" && choices.audioUnavailable) throw new ApiError("audio-unavailable");
      r.approval = { approved: true, choice, approvedAt: 1791000100, canApprove: false };
      // As the API does: an audio choice queues the audio, which the page then waits for.
      if (choice !== "text")
        r.audio = { state: "queued", error: "", current: false, canAskAgain: false };
      if (options?.post) {
        // As the API does in the same call: handed to the bot, so nothing is left to edit or post.
        const now = Math.floor(Date.now() / 1000);
        Object.assign(r, {
          status: "posting",
          canEdit: false,
          canPost: false,
          canDrop: false,
          canTryAgain: false,
          postingSince: now,
          postingStep: "check",
          postingProgress: { stage: "posting_check", startedAt: now, updatedAt: now, serverNow: now, state: "running" },
          serverNow: now,
        });
      }
      return { ...r };
    },
    // Importing older sessions (#2107). Speakers are the "Name:" at the start of each line; Cerric
    // is suggested as Stormy (who agreed) and Ash has not agreed to be recorded.
    // A Google Doc link (#2140) is read as a file named "Google Doc N.txt". A link with "private" in
    // it is not shared, "notadoc" is not a Google Doc, and a link pasted twice is flagged the second time.
    async importPreview(ref, files, links = []) {
      calls.push(
        `importPreview:${ref}:${files.map((f) => f.name).join(",")}${links.length ? `|links:${links.length}` : ""}`,
      );
      const docs = links.map((link, i) => {
        const name = `Google Doc ${i + 1}.txt`;
        const error = links.indexOf(link) !== i || link.includes("repeat")
          ? "repeated_link"
          : link.includes("notadoc")
            ? "not_a_google_doc"
            : link.includes("private")
              ? "doc_not_shared"
              : link.includes("unreachable")
                ? "doc_unreachable"
                : link.includes("toobig")
                  ? "doc_too_big"
                  : null;
        return { name, text: error ? "" : "Cerric: Hello from the doc\nMira: And hello", error };
      });
      return {
        files: [...files, ...docs.map((d) => ({ name: d.name, text: d.text }))].map((f) => {
          const bad = docs.find((d) => d.name === f.name)?.error;
          if (bad)
            return { name: f.name, format: null, error: bad, suggestedDate: null, lineCount: 0, leftOut: 0, speakers: [] };
          // Files named with "unknown" or "nonames" stand in for the reader's two new refusals (#2302).
          const refusal = f.name.includes("unknown") ? "unknown_format" : f.name.includes("nonames") ? "no_speaker_names" : null;
          if (refusal)
            return { name: f.name, format: null, error: refusal, suggestedDate: null, lineCount: 0, leftOut: 0, speakers: [] };
          if (!f.name.toLowerCase().endsWith(".txt"))
            return { name: f.name, format: null, error: "not_txt", suggestedDate: null, lineCount: 0, leftOut: 0, speakers: [] };
          const counts = new Map<string, number>();
          for (const line of f.text.split("\n")) {
            const who = /^([^:]{1,40}):/.exec(line)?.[1];
            if (who) counts.set(who, (counts.get(who) ?? 0) + 1);
          }
          const day = /(\d{4}-\d{2}-\d{2})/.exec(f.name)?.[1] ?? null;
          return {
            name: f.name,
            format: "plain",
            error: counts.size === 0 ? "empty" : null,
            suggestedDate: day,
            lineCount: [...counts.values()].reduce((a, b) => a + b, 0),
            leftOut: 0,
            speakers: [...counts].map(([label, lines]) => ({
              label,
              lines,
              suggested: label === "Cerric" ? { userId: "1", name: "Stormy", why: "remembered" } : null,
              // A label the campaign already keeps as a speaker without Discord (#3306).
              ...(label === "Old Pip" ? { speaker: { id: "-1", name: "Old Pip" } } : {}),
            })),
          };
        }),
        estimate: { sessions: files.length + links.length, fastCalls: 14 * (files.length + links.length) },
        ...recapFacts(ref),
      };
    },
    async importMembers(ref, q) {
      calls.push(`importMembers:${ref}:${q}`);
      const all = [
        { userId: "1", name: "Stormy", agreed: true },
        { userId: "2", name: "Ash", agreed: false },
        { userId: "3", name: "Mira", agreed: true, before: true },
        // Said Stop recording me: can never be ticked in (#3306).
        { userId: "4", name: "Dax", agreed: false, blocked: "said_no" as const },
      ];
      return all.filter((m) => m.name.toLowerCase().includes(q.toLowerCase()));
    },
    async importConsent(ref) {
      calls.push(`importConsent:${ref}`);
      return {
        version: 7,
        text: "DMbot records your voice at the table and writes it down.\nEveryone in the Discord server can read the transcripts.",
      };
    },
    async importCheck(ref, files, mapping, links = [], confirm) {
      calls.push(`importCheck:${ref}${links.length ? `|links:${links.length}` : ""}${confirm ? `|confirmed:${confirm.confirmed.join(",")}@${confirm.consentVersion}` : ""}`);
      if (confirm && confirm.consentVersion !== 7) throw new ApiError("stale");
      if (Object.entries(mapping).some(([, to]) => to === "4")) throw new ApiError("said-no");
      for (const [label, to] of Object.entries(mapping))
        if (to === "new" && !(confirm?.confirmed ?? []).includes(label)) throw new ApiError("not-ticked");
      files = [
        ...files,
        ...links.map((_, i) => ({ name: `Google Doc ${i + 1}.txt`, text: "Cerric: Hello from the doc\nMira: And hello" })),
      ];
      const members: Record<string, boolean> = { "1": true, "2": false, "3": true };
      return {
        files: files.map((f) => {
          const counts = new Map<string, number>();
          for (const line of f.text.split("\n")) {
            const who = /^([^:]{1,40}):/.exec(line)?.[1];
            if (who) counts.set(who, (counts.get(who) ?? 0) + 1);
          }
          // A doc with "later" in its link opened at Preview but is not shared any more at Check.
          const lostDoc = links.some((l, i) => l.includes("later") && f.name === `Google Doc ${i + 1}.txt`);
          return {
            name: f.name,
            error: lostDoc ? "doc_not_shared" : null,
            leftOut: 0,
            speakers: [...counts].map(([label, n]) => {
              const to = mapping[label] ?? "drop";
              const ticked = (confirm?.confirmed ?? []).includes(label);
              const kept = to !== "drop" && (members[to] || ticked) ? n : 0;
              return {
                label,
                kept,
                ...(ticked ? { confirmed: true } : {}),
                dropped: {
                  not_matched: to === "drop" ? n : 0,
                  not_agreed: to !== "drop" && !members[to] && !ticked ? n : 0,
                  bot: 0,
                  left_out: 0,
                },
              };
            }),
          };
        }),
        estimate: { sessions: files.length, fastCalls: 14 * files.length },
      };
    },
    async importStart(ref, _files, plan, links = []) {
      calls.push(
        `importStart:${ref}:${plan.sessions.map((s) => `${s.order}=${s.file}@${s.date}${s.writeRecap ? "#recap" : ""}`).join(",")}${links.length ? `|links:${links.join(" ")}` : ""}`,
      );
      if (links.some((l) => l.includes("later"))) throw new ApiError("bad-files");
      lastImportFile = plan.sessions[0]?.file ?? null;
      return {
        importId: "imp1",
        sessions: plan.sessions.map((s) => ({ file: s.file, state: "waiting" as const })),
        estimate: { sessions: plan.sessions.length, fastCalls: 14 * plan.sessions.length },
        ...recapFacts(ref),
      };
    },
    async importClock(ref, importId, file, choice) {
      calls.push(`importClock:${ref}:${importId}:${file}:${choice}`);
      await reachable();
      signedIn();
      clockAnswers.set(file, choice);
    },
    async importProgress(ref, importId) {
      calls.push(`importProgress:${ref}:${importId}`);
      const seen = calls.filter((c) => c.startsWith("importProgress:")).length;
      const state = seen < 2 ? ("working" as const) : ("done" as const);
      const now = Math.floor(Date.now() / 1000);
      const file = lastImportFile ?? "session-1-2026-09-14.txt";
      return {
        // The names the scan found that still wait for the DM (#5276): counts by kind, once the import is done.
        ...(state === "done" ? { waiting: { ...importWaitingNow } } : {}),
        // The whole import's progress, the shared shape (#2564).
        import: {
          stage: state === "done" ? "done" : "cleaning",
          done: state === "done" ? 1 : 0,
          total: 1,
          unit: "sessions",
          startedAt: now - 30,
          updatedAt: now - 2,
          serverNow: now,
          state: state === "done" ? ("done" as const) : ("running" as const),
          reason: null,
        },
        sessions: [
          {
            file,
            date: "2026-09-14",
            state,
            reason: null,
            stage: state === "done" ? ("done" as const) : ("cleaning" as const),
            clock: clockOf(file),
            // The name reader's stage on this session (#5127): part 3 of 8 while the import runs, then read once it is done.
            names:
              state === "done"
                ? {
                    stage: "names_read" as const,
                    done: 8,
                    total: 8,
                    unit: "parts" as const,
                    startedAt: now - 20,
                    updatedAt: now - 2,
                    serverNow: now,
                    state: "done" as const,
                    reason: null,
                  }
                : {
                    stage: "reading_names" as const,
                    done: 3,
                    total: 8,
                    unit: "parts" as const,
                    startedAt: now - 20,
                    updatedAt: now - 2,
                    serverNow: now,
                    state: "running" as const,
                    reason: null,
                  },
          },
          {
            file: "session-2-2026-09-21.txt",
            date: "2026-09-21",
            state: "done" as const,
            reason: null,
            stage: "done" as const,
            clock: null,
            // Read, with two parts that could not be checked for names (#5127).
            names: {
              stage: "names_read" as const,
              done: 8,
              total: 8,
              unit: "parts" as const,
              startedAt: now - 90,
              updatedAt: now - 60,
              serverNow: now,
              state: "done" as const,
              reason: null,
            },
            namesUnread: 2,
          },
          {
            file: "session-3-2026-09-28.txt",
            date: "2026-09-28",
            state: "done" as const,
            reason: null,
            stage: "done" as const,
            clock: null,
            // The reader stopped early (#5127): some names may be missing; the session itself is safe.
            names: {
              stage: "names_stopped" as const,
              done: 2,
              total: 8,
              unit: "parts" as const,
              startedAt: now - 90,
              updatedAt: now - 40,
              serverNow: now,
              state: "failed" as const,
              reason: null,
            },
          },
        ],
      };
    },
    async recapChoices(campaignRef) {
      calls.push(`recapChoices:${campaignRef}`);
      await reachable();
      signedIn();
      return { ...choices };
    },
    async setRecapChoice(campaignRef, which, on) {
      calls.push(`setRecapChoice:${campaignRef}:${which}:${on}`);
      await reachable();
      signedIn();
      if (which === "audio" && on && !choices.canAudio) throw new ApiError("not-in-plan");
      choices[which] = on;
      return { ...choices };
    },
    // The Story Graph (#2324): rings out from a name, the way the real API counts hops.
    async webGraph(ref, query: WebQuery): Promise<WebGraph> {
      if (query.seeAs !== undefined) {
        // The web as one character, or the party, knows it: read-only, as the players see it (#2999).
        calls.push(`seeAs:${ref}:${query.seeAs}`);
        await reachable();
        signedIn();
        if (webView(ref) === "none") throw new ApiError("not-found");
        if (webView(ref) !== "dm") throw new ApiError("not-allowed");
        const who = query.seeAs === "party" ? { id: "party", name: "The party" } : PRETEND_VIEWERS.find((v) => v.id === query.seeAs);
        if (!who) throw new ApiError("not-found");
        const plain: WebQuery = { center: query.center, hops: query.hops, view: "players" };
        return { ...webGraphOf(ref, plain), canEdit: false, seeAs: { viewer: who.id, name: who.name } };
      }
      calls.push(`webGraph:${ref}:center=${query.center ?? ""}:hops=${query.hops}${query.view ? `:view=${query.view}` : ""}`);
      await reachable();
      signedIn();
      return webGraphOf(ref, query);
    },
    // The names a DM may look at the web as (#2999): the list narrowed by the box, player characters first.
    async webViewers(ref, q) {
      calls.push(`webViewers:${ref}:${q}`);
      await reachable();
      signedIn();
      if (webView(ref) === "none") throw new ApiError("not-found");
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const needle = q.trim().toLowerCase();
      const all = PRETEND_VIEWERS.filter((v) => v.name.toLowerCase().includes(needle));
      return { viewers: all.slice(0, 25), total: all.length };
    },
    // A road's or route place's condition (#4451): DM only; the mock keeps no state, the page's own list is what it draws.
    async roadCondition(ref, change) {
      calls.push(`roadCondition:${ref}:${change.on}:${change.id}:${change.value}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      return { batch: 90 };
    },
    async keepRoadCondition(ref, id) {
      calls.push(`keepRoadCondition:${ref}:${id}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
    },
    async showRoadCondition(ref, id, shown) {
      calls.push(`showRoadCondition:${ref}:${id}:${shown}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
    },
    async undoRouteLength(ref, batch) {
      calls.push(`undoRouteLength:${ref}:${batch}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
    },
    async changeVisitWhen(ref, change) {
      calls.push(`changeVisitWhen:${ref}:${change.id}:${change.choice}${change.choice === "day" ? `:${change.day}` : ""}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      // The store's own refusal for a day after the table heard of it (the mock's visit was learned on Day 10).
      if (change.choice === "day" && /(^|\D)(1[1-9]|[2-9]\d)(\D|$)/.test(change.day)) {
        const failure = new ApiError("visit-when");
        failure.note = "That day is after the table heard about it. Pick Day 10 or earlier.";
        throw failure;
      }
      // One change, one Undo (#5515): the batch is kept like a connection edit's, so the page's ↩ Undo goes through changeWebLink.
      const batch = ++lastBatch;
      linkBatches.set(batch, web(ref).links.map((l) => ({ ...l })));
      return { batch };
    },
    // The 📅 Calendar card (#5464): core's lines for a made-up Harptos month; `.web-none` is not in the campaign, `.card-down` fails.
    async calendarCard(ref) {
      calls.push(`calendarCard:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) === "none") throw new ApiError("not-found");
      if (/\.card-down$/.test(ref)) throw new ApiError("unavailable");
      return ["Harptos calendar, year 1492 DR", "Today is Flamerule 14th, 1492 DR ◀ today", "Hammer: 30 days", "Midwinter: 1 day", "Alturiak: 30 days"];
    },
    async clockMarks(ref) {
      calls.push(`clockMarks:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      return marks.map((m) => ({ ...m }));
    },
    async setClockMark(ref, words) {
      calls.push(`setClockMark:${ref}:${words}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      if (!/summer|winter|spring|autumn|moon/i.test(words)) {
        const failure = new ApiError("clock-mark");
        failure.note = "DMbot couldn't read that. Try the 10th day of summer, the first day of winter or two nights after the full moon.";
        throw failure;
      }
      const cycle = /moon/i.test(words) ? "moon" : "season";
      const at = marks.findIndex((m) => m.cycle === cycle);
      if (at >= 0) marks.splice(at, 1);
      marks.push({ cycle, words: words.toLowerCase() });
    },
    async clearClockMark(ref, cycle) {
      calls.push(`clearClockMark:${ref}:${cycle}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const at = marks.findIndex((m) => m.cycle === cycle);
      if (at >= 0) marks.splice(at, 1);
    },
    async changeRouteLength(ref, change) {
      calls.push(`changeRouteLength:${ref}:${change.action}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      if (change.action === "undo") {
        const back = routeBatches.get(change.batch);
        if (!back) throw new ApiError("undo-late");
        routeBatches.delete(change.batch);
        routeLengths.set(back.id, back.prev);
        return { batch: null };
      }
      const prev = routeLengths.get(routeKey(change.id));
      if (!prev) throw new ApiError("gone");
      // A keep of a length that is already the DM's own is refused as changed; the same words again change nothing.
      if (change.action === "keep" && !prev.read) throw new ApiError("changed");
      const words = change.action === "set" ? change.words.trim() : prev.words;
      if (change.action === "set" && words === prev.words) return { batch: null };
      routeLengths.set(routeKey(change.id), { words, read: false });
      const batch = ++routeBatch;
      routeBatches.set(batch, { id: routeKey(change.id), prev });
      return { batch };
    },
    // A character's lineage and class (#3925): DM only. "pc-cerric" is a Dwarf and a Cleric, "npc-guard-1" has none; any other node has none.
    async nodeTraits(ref, node) {
      calls.push(`nodeTraits:${ref}:${node}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      if (node === "pc-cerric") {
        return [
          { kind: "species", name: "Dwarf", known: true, edition: "2024" },
          { kind: "class", name: "Cleric", known: true, edition: "2014" },
          { kind: "class", name: "Skald", known: false, edition: "" },
        ];
      }
      return [];
    },
    // The short summary of a picked name (#3243): a pretend DM reads it at once; a player's first name is behind a
    // spoiler gate until they ask with `peek`. An id that is not on the graph is not found.
    async webNodeSummary(ref, id, peek) {
      calls.push(`webNodeSummary:${ref}:${id}${peek ? ":peek" : ""}`);
      await reachable();
      signedIn();
      const view = webView(ref);
      if (view === "none") throw new ApiError("not-found");
      const nodes = web(ref).nodes;
      const node = nodes.find((n) => n.id === id);
      if (!node) throw new ApiError("not-found");
      const version = view === "dm" ? "dm" : "players";
      await new Promise((r) => setTimeout(r, 200));
      if (version === "players" && !peek && node.id === nodes[0]?.id) return { text: "", needsPeek: true, version };
      return {
        text: `${node.name} is a pretend ${node.kind.replace(/_/g, " ")} in this story. It has come up in the pretend sessions.`,
        needsPeek: false,
        version,
      };
    },
    // The overview (#2632): every visible name, the ones with no connection yet, and the groups.
    async webFind(ref, query) {
      calls.push(`webFind:${ref}:${query.q}${query.view ? `:view=${query.view}` : ""}`);
      await reachable();
      signedIn();
      const view = webView(ref);
      if (view === "none") throw new ApiError("not-found");
      const all = view === "dm" ? query.view !== "players" : query.view === "full";
      const needle = query.q.trim().toLowerCase();
      if (needle === "") return [];
      return web(ref)
        .nodes.filter((n) => (all || (!n.secret && n.revealed !== false)) && n.name.toLowerCase().includes(needle))
        .slice(0, 8)
        .map((n) => ({ id: n.id, name: n.name, kind: n.kind }));
    },
    async webOverview(ref, query) {
      calls.push(`webOverview:${ref}${query.view ? `:view=${query.view}` : ""}`);
      await reachable();
      signedIn();
      const view = webView(ref);
      if (view === "none") throw new ApiError("not-found");
      const dm = view === "dm";
      const visibility = webVisibility(ref);
      if (!dm && query.view === "full" && visibility === "private") throw new ApiError("peek-off");
      const all = dm ? query.view !== "players" : query.view === "full";
      const state = web(ref);
      const seen = state.nodes.filter((n) => all || (!n.secret && n.revealed !== false));
      const ids = new Set(seen.map((n) => n.id));
      const usable = state.links.filter(
        (l) => ids.has(l.a) && ids.has(l.b) && (all || (!l.secret && l.revealed !== false)),
      );
      const degree = new Map<string, number>(seen.map((n) => [n.id, 0]));
      for (const l of usable) {
        degree.set(l.a, (degree.get(l.a) ?? 0) + 1);
        degree.set(l.b, (degree.get(l.b) ?? 0) + 1);
      }
      const nodeOf = (n: WebNode): WebNode =>
        all ? { ...n, revealed: n.revealed !== false, page: n.kind === "npc" } : { id: n.id, name: n.name, kind: n.kind, page: n.kind === "npc" };
      const left = new Set(seen.filter((n) => (degree.get(n.id) ?? 0) > 0).map((n) => n.id));
      const groups: WebGroup[] = [];
      while (left.size > 0) {
        const start = [...left][0]!;
        const part = new Set([start]);
        const queue = [start];
        for (let i = 0; i < queue.length; i += 1) {
          for (const l of usable) {
            const there = l.a === queue[i] ? l.b : l.b === queue[i] ? l.a : null;
            if (there !== null && !part.has(there)) {
              part.add(there);
              queue.push(there);
            }
          }
        }
        part.forEach((id) => left.delete(id));
        const centre = [...part].sort((x, y) => (degree.get(y) ?? 0) - (degree.get(x) ?? 0))[0]!;
        const centreNode = state.nodes.find((n) => n.id === centre)!;
        groups.push({ center: centre, centerName: centreNode.name, size: part.size, page: centreNode.kind === "npc" });
      }
      groups.sort((x, y) => y.size - x.size);
      const tray = seen.filter((n) => (degree.get(n.id) ?? 0) === 0).map(nodeOf);
      // Who knows each unconnected name (#3192): the DM's full view puts a state on each of the first five (the fixture's tray has four).
      const trayStates = ["secret", "hidden_from_the_players", "known_to_an_npc", "partly_revealed", "known_to_the_party", "left_the_party"] as const;
      const knownTray = dm && all ? tray.map((n, i) => (i < trayStates.length ? { ...n, knowWord: trayStates[i]! } : n)) : tray;
      return {
        counts: { names: seen.length, connections: usable.length, connectedNames: seen.length - tray.length, notConnected: tray.length },
        tray: knownTray,
        groups,
        truncated: false,
        canEdit: dm && all,
        view: all ? "full" : "players",
      };
    },
    // The version number (#3294): here a hash of the pretend story, so it moves whenever a name or connection does.
    async webVersion(ref) {
      calls.push(`webVersion:${ref}`);
      await reachable();
      signedIn();
      const text = JSON.stringify(web(ref));
      let h = 0;
      for (let i = 0; i < text.length; i += 1) h = (h * 31 + text.charCodeAt(i)) % 2147483647;
      return { version: h };
    },
    async webSize(ref, query: WebQuery) {
      calls.push(`webSize:${ref}:center=${query.center ?? ""}:hops=${query.hops}`);
      await reachable();
      signedIn();
      return { names: webGraphOf(ref, query).nodes.length };
    },
    // A player who agreed to the warning peeks (#2405); the DM would be told once on the DM screen.
    // What waits for the DM (#2635, #2652): a fact, a condition (no "keep it secret"), connections from two
    // uploads (one waiting on a name) and a "Which Mara?" question. Answers remove what they answer.
    async myQuestions() {
      calls.push("myQuestions");
      const now = Math.floor(Date.now() / 1000);
      return {
        serverNow: now,
        campaigns: [
          {
            ref: "100.cmp1",
            name: "The Ashen Road",
            total: 17,
            guesses: matchesNow.length,
            countedAt: now - 30,
            kinds: [
              { kind: "names", count: 3, oldest: now - 86_400 },
              { kind: "connections", count: 12, oldest: now - 7_200 },
              { kind: "heard", count: 2, oldest: now - 3_600 },
            ],
          },
          { ref: "100.cmp2", name: "Salt and Smoke", total: 0, countedAt: now - 60, kinds: [] },
        ],
      };
    },
    async campaignNameChecks(campaignRef) {
      calls.push(`campaignNameChecks:${campaignRef}`);
      return { recaps: [{ ref: `${campaignRef}.100`, at: 1_799_000_000, count: 3 }] };
    },
    async questionsTotal() {
      calls.push("questionsTotal");
      return { total: 17 };
    },
    async webWaiting(ref) {
      calls.push(`webWaiting:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      const waiting = (waitingState[ref] ??= (/\.pronoun$/.test(ref) ? pronounWaiting() : /\.ties$/.test(ref) ? tiesWaiting() : pretendWaiting(ref)));
      return structuredClone({
        ...waiting,
        counts: {
          claims: waiting.claims.length,
          backstory: waiting.backstory.length,
          ready: waiting.backstory.filter((b) => b.ready).length,
          which: waiting.which.length,
          all: waiting.claims.length + waiting.backstory.length + waiting.which.length,
        },
      });
    },
    // The party's player characters, for the "Some know" picker on a waiting claim (#4680 part 1): DM only. A ref ending
    // `.party-none` has an empty party.
    async partyCharacters(ref) {
      calls.push(`partyCharacters:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      if (/\.party-none$/.test(ref)) return [];
      return [
        { id: "p1", name: "Wren" },
        { id: "p2", name: "Ash" },
      ];
    },
    // The line of a pick not yet made (#5332): the same words as Discord's `party_icons.line`, for a party of three.
    async knowLine(ref, pick) {
      calls.push(`knowLine:${ref}:${pick.characters.join(",")}:${pick.common}`);
      await reachable();
      signedIn();
      if (pick.common) return { line: "🌍 Everyone knows" };
      if (pick.characters.length === 0) return { line: "🤫 No one in the party knows" };
      if (pick.characters.length >= 3) return { line: "✅ The whole party knows" };
      return { line: `👥 Known to: ${pick.characters.length} of the party` };
    },
    async answerWaiting(ref, answer, onLook) {
      calls.push(
        `answerWaiting:${ref}:${answer.kind}:${answer.action}:${"ids" in answer ? answer.ids.join(",") : answer.id}${"entity" in answer ? `:${answer.entity}` : ""}${"secret" in answer && answer.secret ? ":secret" : ""}`,
      );
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      const waiting = (waitingState[ref] ??= (/\.pronoun$/.test(ref) ? pronounWaiting() : /\.ties$/.test(ref) ? tiesWaiting() : pretendWaiting(ref)));
      // The companion rule (#5348): a keep of this companion claim is refused, with the store's own sentence.
      if (answer.kind === "claim" && answer.action === "confirm" && answer.id === "c-companion") {
        throw Object.assign(new ApiError("companion"), { note: "Only a character who isn't a player character can be a companion." });
      }
      const ids = "ids" in answer ? answer.ids : [answer.id];
      // Family ties (#3463): a pick settles one name of a kept claim (the claim becomes an ordinary waiting one
      // once none is left), and Undo puts it back; "None of these" is the ordinary reject below.
      if (answer.kind === "claim" && (answer.action === "pick" || answer.action === "unpick")) {
        const claim = waiting.claims.find((c) => c.id === answer.id);
        const original = tiesWaiting().claims.find((c) => c.id === answer.id);
        if (!claim || !original) throw new ApiError("gone");
        if (answer.action === "pick") {
          const open = claim.choices ?? [];
          if (!open.some((q) => q.side === answer.side && q.entries.some((e) => e.id === answer.entity))) throw new ApiError("gone");
          claim.choices = open.filter((q) => q.side !== answer.side);
        } else {
          claim.choices = structuredClone(original.choices ?? []);
        }
        return {};
      }
      if (answer.kind === "which" && answer.action === "pick") {
        const q = waiting.which.find((x) => x.id === answer.id);
        if (!q?.candidates.some((c) => c.id === answer.entity)) throw new ApiError("gone");
      }
      // The pretend bot queues the answer, works on it, and (for Keep all) counts the connections as it goes (#2921).
      const look = (stage: string, extra: WaitingLook = {}): void =>
        onLook?.({ waits: { stage, waitedSeconds: 0, lastMovedAt: Math.floor(Date.now() / 1000), stalled: false, now: Math.floor(Date.now() / 1000) }, ...extra });
      look("queued");
      look("working");
      if (answer.action === "keep_all") for (let k = 1; k <= ids.length; k += 1) look("working", { progress: { done: k, total: ids.length } });
      // Answers to a claim say which change they made, so a press of "All true" / "All secret" can be undone (#3645).
      if (answer.kind === "claim" && answer.action === "undo") {
        const back = removedClaims.get(`${ref}:${answer.id}`);
        if (!back) throw new ApiError("gone");
        removedClaims.delete(`${ref}:${answer.id}`);
        waiting.claims.push(back);
        return {};
      }
      if (answer.kind === "claim" && answer.action === "confirm" && ref.endsWith(".bulk-refuse") && answer.id === "c1") throw new ApiError("cannot-write");
      const before = waiting.claims.length + waiting.backstory.length + waiting.which.length;
      for (const c of waiting.claims) if (ids.includes(c.id)) removedClaims.set(`${ref}:${c.id}`, c);
      waiting.claims = waiting.claims.filter((c) => !ids.includes(c.id));
      waiting.backstory = waiting.backstory.filter((b) => !(ids.includes(b.id) && (b.ready || answer.action === "skip")));
      waiting.which = waiting.which.filter((q) => !ids.includes(q.id));
      if (before === waiting.claims.length + waiting.backstory.length + waiting.which.length) throw new ApiError("gone");
      // "Some know" (#4680 part 1) takes the claim off the list like a yes, and gives a batch so Undo takes it back.
      if (answer.kind === "claim" && answer.action === "some") return { batch: 100 + Number(answer.id.replace(/\D/g, "")) };
      if (answer.kind === "claim" && answer.action === "confirm") {
        // A yes the bot showed to the players, or kept hidden beside another hidden connection (#3974, #3986).
        // (each also gives a batch, so Undo takes it back, as for an ordinary yes)
        const batch = 100 + Number(answer.id.replace(/\D/g, ""));
        if (answer.id.endsWith("-shown")) return { shown: 1, batch };
        if (answer.id.endsWith("-held")) return { held: 1, batch };
        if (answer.id.endsWith("-scene")) return { scene: 1, batch };
        if (answer.id.endsWith("-split")) return { split: 1, batch };
        return { batch };
      }
      return answer.action === "keep_all" ? { kept: ids.length } : {};
    },
    // What people believe (#2412), the shapes of core PR 2693: DM only (anyone else gets not-found). Placing a
    // reading answers `a-<id>` and can be undone with that answer's id; `r-gone` is already gone,
    // `r-busy` can't be written now, `r-lie-unknown` names a liar DMbot can't find, `r-name` waits on a new name.
    async webReadings(ref) {
      calls.push(`webReadings:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      const state = (readingState[ref] ??= { list: pretendReadings(), kept: new Map() });
      return structuredClone({ readings: state.list, counts: { readings: state.list.length }, capped: false });
    },
    async answerReading(ref, answer, onLook) {
      calls.push(`answerReading:${ref}:${answer.action}:${answer.id}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      const state = (readingState[ref] ??= { list: pretendReadings(), kept: new Map() });
      const at = Math.floor(Date.now() / 1000);
      onLook?.({ waits: { stage: "queued", waitedSeconds: 0, lastMovedAt: at, stalled: false } });
      onLook?.({ waits: { stage: "working", waitedSeconds: 1, lastMovedAt: at, stalled: false } });
      if (answer.action === "undo") {
        const back = state.kept.get(answer.id);
        if (!back) throw new ApiError("gone");
        state.kept.delete(answer.id);
        state.list.push(back);
        return { answerId: `u-${answer.id}`, undoable: false };
      }
      const found = state.list.find((r) => r.id === answer.id);
      if (!found || answer.id === "r-gone") {
        state.list = state.list.filter((r) => r.id !== answer.id);
        throw new ApiError("gone");
      }
      if (!found.canPlace) throw new ApiError("name-first");
      if (answer.id === "r-busy") throw new ApiError("cannot-write");
      if (answer.id === "r-lie-unknown") throw new ApiError("unknown-liar");
      state.list = state.list.filter((r) => r.id !== answer.id);
      if (answer.action === "no") return { answerId: `a-${answer.id}`, undoable: false };
      state.kept.set(`a-${answer.id}`, found);
      return { answerId: `a-${answer.id}`, undoable: true };
    },
    async webPeek(ref) {
      calls.push(`webPeek:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "manager" || webVisibility(ref) === "private") throw new ApiError("peek-off");
    },
    // A DM shows a name or a connection to the players (#2405).
    async webReveal(ref, target: WebRevealTarget) {
      calls.push(`webReveal:${ref}:${target.kind}:${target.id}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const state = web(ref);
      const found = target.kind === "name" ? state.nodes.find((n) => n.id === target.id) : state.links.find((l) => l.id === target.id);
      if (!found) throw new ApiError("not-found");
      found.revealed = true;
    },
    async setPcIcon(ref, entityId, choice, picture) {
      calls.push(`setPcIcon:${ref}:${entityId}:${choice}${picture !== undefined ? `:${picture}` : ""}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError(webView(ref) === "none" ? "not-found" : "not-allowed");
      if (!["n1", "n2", "n3"].includes(entityId)) throw new ApiError("not-found");
      const has = pcHas(entityId);
      if ((choice === "discord" && !has.discord) || (choice === "dndbeyond" && !has.dndbeyond)) throw new ApiError("unavailable");
      if (choice === "custom" && !Number.isInteger(picture)) throw new ApiError("unavailable");
      const previous = pcChoice.get(`${ref}:${entityId}`) ?? "default";
      const previousPicture = pcPicture.get(`${ref}:${entityId}`) ?? null;
      pcChoice.set(`${ref}:${entityId}`, choice);
      if (choice === "custom") pcPicture.set(`${ref}:${entityId}`, picture!);
      else pcPicture.delete(`${ref}:${entityId}`);
      return { previous, now: choice, previousPicture };
    },
    async changeWebLink(ref, change: WebLinkChange) {
      calls.push(`changeWebLink:${ref}:${JSON.stringify(change)}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError(webView(ref) === "none" ? "not-found" : "not-allowed");
      const state = web(ref);
      // Each edit is a batch that Undo can take back while nothing has been done since (core #4156): the snapshot is what it put back.
      if (change.action === "undo") {
        const kept = linkBatches.get(change.batch);
        if (!kept) throw new ApiError("not-found");
        if (change.batch !== Math.max(...linkBatches.keys())) throw new ApiError("changed");
        state.links.splice(0, state.links.length, ...kept.map((l) => ({ ...l })));
        linkBatches.delete(change.batch);
        return { removed: true, batch: null };
      }
      const before = state.links.map((l) => ({ ...l }));
      const edit = (): WebEdge | { removed: true } => {
        const edgeOf = (a: string, b: string): WebEdge | { removed: true } => {
          const found = edgesOf(state.links.filter((l) => (l.a === a && l.b === b) || (l.a === b && l.b === a)), true, true, true);
          return found[0] ?? { removed: true };
        };
        if (change.action === "add") {
          if (change.words.trim() === "") throw new ApiError("bad-name");
          if (!state.nodes.some((n) => n.id === change.a) || !state.nodes.some((n) => n.id === change.b)) throw new ApiError("not-found");
          state.links.push({ id: `l${state.nextLink++}`, a: change.a, b: change.b, words: change.words.trim(), secret: change.secret, direction: "a-b" });
          return edgeOf(change.a, change.b);
        }
        const link = state.links.find((l) => l.id === change.id);
        if (!link) throw new ApiError("not-found");
        if (change.action === "words") {
          if (change.words.trim() === "") throw new ApiError("bad-name");
          link.words = change.words.trim();
        } else if (change.action === "direction") {
          // Both ways or one way keeps the id; turning a one-way connection round writes it anew, with a new id (core #4166).
          if (change.direction === link.direction) return edgeOf(link.a, link.b);
          if (link.direction === "both" || change.direction === "both") link.direction = change.direction;
          else {
            [link.a, link.b] = [link.b, link.a];
            link.id = `l${state.nextLink++}`;
          }
        } else if (change.action === "secret") {
          link.secret = change.secret;
        } else if (change.action === "pin") {
          link.pinned = change.pinned;
        } else if (change.action === "right") {
          link.assumed = false;
        } else if (change.action === "feeling") {
          // Only a "knows (…)" connection takes a feeling, and only one of the nine words; it stays a "knows" (#3606).
          if (!/^knows \(/.test(link.words) || !FEELINGS.includes(change.feeling as Feeling)) throw new ApiError("bad-name");
          link.words = `knows (${change.feeling})`;
        } else if (change.action === "knows-how") {
          // Only a `knows` connection says how its two people know each other (#3882); the feeling stays.
          if (knowsHowOf(link.words) === null) throw new ApiError("bad-name");
          link.words = withKnowsHow(link.words, change.how);
        } else if (change.action === "who") {
          // Who knows a held connection (#3214): "everyone" is the table; "some" names the characters picked. "common" (#4559)
          // is refused as `cannot-show` while the ref ends `.common-refused` (a connection whose names the players are not shown).
          if (change.who === "common" && /\.common-refused$/.test(ref)) throw new ApiError("cannot-show");
          const picked = (change.characters ?? []).map((id) => PRETEND_VIEWERS.find((v) => v.id === id)).filter((v) => v !== undefined);
          linkWho.set(
            link.id,
            change.who === "dm"
              ? { who: "dm", knownBy: [] }
              : change.who === "everyone"
                ? { who: "all", knownBy: [] }
                : change.who === "common"
                  ? { who: "common", knownBy: [] }
                  : { who: "some", knownBy: picked.map((v) => ({ id: v.id, name: v.name })) },
          );
        } else {
          if (change.confirm !== true) throw new ApiError("needs-confirm");
          state.links.splice(state.links.indexOf(link), 1);
        }
        return edgeOf(link.a, link.b);
      };
      const drawn = edit();
      const batch = ++lastBatch;
      linkBatches.set(batch, before);
      return { ...drawn, batch };
    },
    async recapStyle(ref): Promise<RecapStyle> {
      calls.push(`recapStyle:${ref}`);
      await reachable();
      signedIn();
      return {
        musts: {
          defaults: mustsNow.own === null,
          lines:
            mustsNow.own === null
              ? defaultMusts.map(([group, text], i) => ({ id: `d${i + 1}`, text, group }))
              : mustsNow.own.map((text, i) => ({ id: `m${i + 1}`, text, group: "" })),
        },
        examples: [...styleNow.examples],
        notes: [...styleNow.notes],
        defaults: styleNow.examples.length === 0,
      };
    },
    async changeRecapStyle(ref, action, arg = "") {
      calls.push(`changeRecapStyle:${ref}:${action}:${arg.length}`);
      await reachable();
      signedIn();
      if (action === "add_example" && styleNow.examples.length >= 3) throw new ApiError("full");
      const id = String(styleChanges.size + 1).padStart(32, "0");
      styleChanges.set(id, { action, arg, looks: 0, at: Math.floor(Date.now() / 1000) });
      return { id };
    },
    // Pretend removal of a speaker without Discord's lines (#3305 PR 2): the removal moves on by the number of looks.
    async campaignSpeakers(ref) {
      calls.push(`campaignSpeakers:${ref}`);
      await reachable();
      signedIn();
      return speakersNow.map((s) => ({ ...s }));
    },
    async removeSpeaker(ref, speaker) {
      calls.push(`removeSpeaker:${ref}:${speaker}`);
      await reachable();
      signedIn();
      const found = speakersNow.find((s) => s.id === speaker);
      if (!found) throw new ApiError("not-found");
      if (found.lines === 0) throw new ApiError("nothing");
      const id = String(removals.size + 1).padStart(32, "0");
      removals.set(id, { speaker, looks: 0, at: Math.floor(Date.now() / 1000), lines: found.lines });
      return { id };
    },
    async speakerRemoval(ref, id) {
      calls.push(`speakerRemoval:${ref}:${id}`);
      await reachable();
      signedIn();
      const r = removals.get(id);
      if (!r) throw new ApiError("not-found");
      r.looks += 1;
      const now = Math.floor(Date.now() / 1000);
      const done = r.looks >= 2;
      if (done) speakersNow = speakersNow.filter((s) => s.id !== r.speaker);
      return {
        stage: "removing",
        state: done ? "done" : "running",
        startedAt: r.at,
        updatedAt: now,
        serverNow: now,
        reason: null,
        speaker: r.speaker,
        lines: done ? r.lines : null,
        sessions: done ? 2 : null,
      };
    },
    async saveRecapMusts(ref, lines) {
      calls.push(`saveRecapMusts:${ref}:${lines.length}`);
      await reachable();
      signedIn();
      if (lines.length > MUSTS_MAX_LINES) throw new ApiError("musts-full");
      if (lines.some((l) => l.length > MUSTS_LINE_CHARS)) throw new ApiError("musts-too-long");
      const id = String(styleChanges.size + 1).padStart(32, "0");
      styleChanges.set(id, { action: "save_musts", arg: JSON.stringify(lines), looks: 0, at: Math.floor(Date.now() / 1000) });
      return { id };
    },
    async recapMustsDefaults(ref) {
      calls.push(`recapMustsDefaults:${ref}`);
      await reachable();
      signedIn();
      const id = String(styleChanges.size + 1).padStart(32, "0");
      styleChanges.set(id, { action: "musts_defaults", arg: "", looks: 0, at: Math.floor(Date.now() / 1000) });
      return { id };
    },
    async recapStyleAction(ref, id): Promise<RecapStyleAction> {
      calls.push(`recapStyleAction:${ref}:${id}`);
      await reachable();
      signedIn();
      const c = styleChanges.get(id);
      if (!c) throw new ApiError("not-found");
      c.looks += 1;
      const now = Math.floor(Date.now() / 1000);
      if (c.looks === 2) {
        if (c.action === "add_example") styleNow.examples.push({ id: String(100 + styleNow.examples.length), text: c.arg });
        else if (c.action === "remove_example") styleNow.examples = styleNow.examples.filter((e) => e.id !== c.arg);
        else if (c.action === "use_defaults") styleNow.examples = [];
        else if (c.action === "save_musts") {
          const saved = JSON.parse(c.arg) as string[];
          mustsNow.own = saved.length === 0 ? null : saved;
        }
        else if (c.action === "musts_defaults") mustsNow.own = null;
        else if (c.action === "add_note") styleNow.notes.push({ id: String(200 + styleNow.notes.length), text: c.arg });
        else styleNow.notes = styleNow.notes.filter((n) => n.id !== c.arg);
      }
      const state = c.looks >= 2 ? "done" : c.looks === 1 ? "working" : "waiting";
      return { state, error: "", action: c.action, createdAt: c.at, updatedAt: now, serverNow: now };
    },
    // Pretend Upload lore (#3022): the words are not kept; the upload moves on by the number of looks, as the bot's would.
    // A speaker "refuse" is one the door turns away, and a second add while one is open is `slow-down`.
    async loreAdd(ref, input): Promise<LoreUpload> {
      calls.push(`loreAdd:${ref}:${input.source}:${input.choice}:${input.speaker || "-"}:${input.rights ? "rights" : "no-rights"}:${(input.text ?? input.link ?? "").length}`);
      await reachable();
      signedIn();
      if (!input.rights) throw new ApiError("needs-confirm");
      if (input.speaker === "refuse") throw new ApiError("bad-speaker");
      if (loreNow && loreNow.state !== "done" && loreNow.state !== "failed") throw new ApiError("slow-down");
      const at = Math.floor(Date.now() / 1000);
      loreLooks = 0;
      loreNow = { id: "0".repeat(31) + "1", state: "waiting", stage: "waiting", error: "", source: input.source, choice: input.choice, namesFound: 0, linksFound: 0, done: 0, total: 0, createdAt: at, updatedAt: at, serverNow: at };
      return loreNow;
    },
    // Pretend a lore PDF (#4762): sending one stages it, counting gives pages, pictures and a cost, the yes opens an upload like any
    // lore (polled with `loreRead`). A file named "bad" is refused as not a PDF; a yes with the wrong ref is `not-found`.
    async lorePdf(ref): Promise<LorePdf> {
      calls.push(`lorePdf:${ref}`);
      await reachable();
      signedIn();
      return lorePdfNow ?? { state: "none" };
    },
    async lorePdfSend(ref, file): Promise<LorePdf> {
      calls.push(`lorePdfSend:${ref}:${file.size}`);
      await reachable();
      signedIn();
      if ((file as File).name === "bad.pdf") throw new ApiError("bad-file");
      lorePdfNow = { state: "staged", ref: "a".repeat(31) + String(file.size % 10), sizeBytes: file.size, pages: null, pictures: null, estimateUsd: null };
      return lorePdfNow;
    },
    async lorePdfCount(ref): Promise<LorePdf> {
      calls.push(`lorePdfCount:${ref}`);
      await reachable();
      signedIn();
      if (!lorePdfNow) throw new ApiError("not-found");
      lorePdfNow = { ...lorePdfNow, state: "estimated", pages: 12, pictures: 5, estimateUsd: 0.4, estimateWords: "About 400 AI credits for the lore and its 5 pictures." };
      return lorePdfNow;
    },
    async lorePdfGo(ref, input): Promise<LoreUpload> {
      calls.push(`lorePdfGo:${ref}:${input.choice}:${input.speaker || "-"}:${input.rights ? "rights" : "no-rights"}`);
      await reachable();
      signedIn();
      if (!input.rights) throw new ApiError("needs-confirm");
      if (!lorePdfNow || lorePdfNow.ref !== input.ref) throw new ApiError("not-found");
      if (lorePdfNow.state !== "estimated") throw new ApiError("not-counted");
      if (loreNow && loreNow.state !== "done" && loreNow.state !== "failed") throw new ApiError("slow-down");
      const at = Math.floor(Date.now() / 1000);
      loreLooks = 0;
      lorePdfNow = { ...lorePdfNow, state: "reading" };
      loreNow = { id: "0".repeat(31) + "2", state: "waiting", stage: "waiting", error: "", source: "pdf", choice: input.choice, namesFound: 0, linksFound: 0, done: 0, total: 0, createdAt: at, updatedAt: at, serverNow: at };
      return loreNow;
    },
    async lorePdfDrop(ref): Promise<void> {
      calls.push(`lorePdfDrop:${ref}`);
      await reachable();
      signedIn();
      lorePdfNow = null;
    },
    async houseFile(ref, id): Promise<HouseFileState> {
      calls.push(`houseFile:${ref}:${id ?? "-"}`);
      await reachable();
      signedIn();
      if (/\.hf-none$/.test(ref)) throw new ApiError("not-found");
      if (/\.hf-player$/.test(ref)) throw new ApiError("not-allowed");
      if (id && houseFileNow && id !== houseFileNow.id) throw new ApiError("not-found");
      const at = Math.floor(Date.now() / 1000);
      if (houseFileNow && (houseFileNow.state === "waiting" || houseFileNow.state === "working")) {
        houseFileLooks += 1;
        if (houseFileNow.state === "waiting" && houseFileLooks >= 2) houseFileNow = { ...houseFileNow, state: "working", stage: "reading", updatedAt: at };
        else if (houseFileNow.state === "working" && houseFileLooks >= 4) {
          if (/\.hf-fail$/.test(ref)) houseFileNow = { ...houseFileNow, state: "failed", error: "unreadable", updatedAt: at };
          else {
            const match = /\.hf-match$/.test(ref);
            const compares = houseFileNow.action !== "unlink";
            houseFileNow = { ...houseFileNow, state: "done", stage: compares ? "compared" : "done", toAdd: compares && !match ? 2 : 0, toChange: compares && !match ? 1 : 0, toRemove: compares && !match ? 3 : 0, rulesRead: compares ? 12 : 0, updatedAt: at };
            if (houseFileNow.action === "unlink") houseFileSite = "";
            if (houseFileNow.action === "link") houseFileSite = houseFilePending;
          }
        }
      }
      return { linked: houseFileSite !== "", site: houseFileSite, request: houseFileNow, serverNow: at };
    },
    async houseFileAdd(ref, input): Promise<HouseFileState> {
      calls.push(`houseFileAdd:${ref}:${input.action}:${(input.text ?? input.link ?? "").length}`);
      await reachable();
      signedIn();
      if (/\.hf-none$/.test(ref)) throw new ApiError("not-found");
      if (/\.hf-player$/.test(ref)) throw new ApiError("not-allowed");
      if (houseFileNow && (houseFileNow.state === "waiting" || houseFileNow.state === "working")) throw new ApiError("slow-down");
      if (input.action === "link") {
        // (the door: https, no login details, no port, no spaces)
        if (!/^https:\/\/[^/?#@:\s]+([/?#]\S*)?$/.test(input.link ?? "")) throw new ApiError("bad-text");
        houseFilePending = new URL(input.link as string).host;
      }
      const at = Math.floor(Date.now() / 1000);
      houseFileLooks = 0;
      houseFileNow = { id: "0".repeat(31) + "2", action: input.action, state: "waiting", stage: "waiting", error: "", toAdd: 0, toChange: 0, toRemove: 0, rulesRead: 0, createdAt: at, updatedAt: at };
      return { linked: houseFileSite !== "", site: houseFileSite, request: houseFileNow, serverNow: at };
    },
    // What DMbot asked the AI (#3710): a few calls that arrive one by one as the pretend job runs. The words are in
    // their own file, loaded only when a pretend feed is asked for, so the pages stay within their weight budget.
    async aiFeed(ref, kind, job, after): Promise<AiFeedRead> {
      calls.push(`aiFeed:${ref}:${kind}:${job.slice(0, 4)}:${after}`);
      await reachable();
      signedIn();
      aiFeedLooks += 1;
      return (await import("./mock-ai-feed")).pretendFeed(job, aiFeedLooks);
    },
    async loreRead(ref, id): Promise<LoreUpload | null> {
      calls.push(`loreRead:${ref}:${id ?? "-"}`);
      await reachable();
      signedIn();
      if (!loreNow || (id && id !== loreNow.id)) return null;
      loreLooks += 1;
      const at = Math.floor(Date.now() / 1000);
      if (loreNow.state === "waiting" && loreLooks >= 2) loreNow = { ...loreNow, state: "working", stage: "reading", updatedAt: at };
      else if (loreNow.state === "working" && loreLooks >= 4)
        loreNow = { ...loreNow, state: "done", stage: "done", namesFound: 4, linksFound: 3, updatedAt: at, waiting: { place: 5, character: 7, group: 2 } };
      loreNow = { ...loreNow, serverNow: at };
      return loreNow;
    },
    // Say a connection in words (#5293; core #5298): a read waits one look, reads one, then is ready. Words with "nothing" are read as no
    // connection, "unreadable" fail, "secret" ask who knows from the start, and every ready read has two things DMbot understood.
    async saidSend(ref, input) {
      calls.push(`saidSend:${ref}:${input.a}:${input.b}:${input.edit ?? "-"}:${input.text.length}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      if (input.text.length > 1000 || input.text.trim() === "") throw new ApiError("bad-text");
      if (input.text.includes("hourfull")) throw new ApiError("hour-full");
      if (input.text.includes("busy")) throw new ApiError("slow-down");
      const answer = `said-${saidJobs.size + 1}`;
      saidJobs.set(answer, { text: input.text, looks: 0, job: "read", edit: input.edit });
      return { answer };
    },
    async saidRead(ref, answer) {
      calls.push(`saidRead:${ref}:${answer}`);
      await reachable();
      signedIn();
      const job = saidJobs.get(answer);
      if (!job) throw new ApiError("not-found");
      job.looks += 1;
      const at = Math.floor(Date.now() / 1000);
      const base = { startedAt: at - job.looks, updatedAt: at, serverNow: at };
      if (job.job === "undo" && job.text.includes("undofail") && job.looks >= 2) return { ...base, job: "undo", stage: "failed", state: "failed" as const, reason: "failed" };
      if (job.job !== "read" && job.looks >= 2) {
        return { ...base, job: job.job, stage: "done", state: "done" as const, ...(job.job === "use" ? { canUndo: true } : { partly: job.partly ?? false }) };
      }
      if (job.job !== "read") return { ...base, job: job.job, stage: "fixing", state: "running" as const };
      if (job.looks < 2) return { ...base, job: "read", stage: job.looks < 1 ? "waiting" : "reading", state: "running" as const };
      if (job.text.includes("unreadable")) return { ...base, job: "read", stage: "failed", state: "failed" as const, reason: "unreadable" };
      if (job.text.includes("nothing")) return { ...base, job: "read", stage: "failed", state: "failed" as const, reason: "nothing" };
      return {
        ...base,
        job: "read",
        stage: "done",
        state: "done" as const,
        proposals: [
          { number: 1, first: "Mara", second: "Tavin", kind: "owes", words: "owes", secret: false, sentence: "Mara “owes” Tavin" },
          { number: 2, first: "Tavin", second: "Mara", kind: "knows", words: "knows", secret: job.text.includes("secret"), sentence: "Tavin knows Mara" },
        ],
        whoKnows: job.text.includes("secret") ? "dm" : "everyone",
        characters: [{ id: "n1", name: "Tavin" }],
        leftOut: job.text.includes("stranger") ? ["Zed"] : [],
        replacing: job.edit ? true : null,
      };
    },
    async saidUse(ref, answer, use) {
      calls.push(`saidUse:${ref}:${answer}:${use.picks.join(",")}:${use.who}:${use.characters.join(",")}`);
      await reachable();
      signedIn();
      const job = saidJobs.get(answer);
      if (!job) throw new ApiError("not-found");
      if (use.picks.length === 0) throw new ApiError("bad-choice");
      saidJobs.set(answer, { ...job, job: "use", looks: 0 });
    },
    async saidUndo(ref, answer) {
      calls.push(`saidUndo:${ref}:${answer}`);
      await reachable();
      signedIn();
      const job = saidJobs.get(answer);
      if (!job) throw new ApiError("not-found");
      saidJobs.set(answer, { ...job, job: "undo", looks: 0, partly: job.text.includes("partly") });
    },
    // The half-second counts read (#3534 part 3): numbers only; the words climb with each look of a running upload.
    async waitCounts(ref, kind, id) {
      calls.push(`waitCounts:${ref}:${kind}:${id}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      const at = Math.floor(Date.now() / 1000);
      quickLooks += 1;
      if (kind === "lore") {
        if (!loreNow || id !== loreNow.id) throw new ApiError("not-found");
        return { kind: "lore", state: loreNow.state, stage: loreNow.stage, done: loreNow.done, total: loreNow.total, wordsDone: quickLooks * 120, callsMade: Math.floor(quickLooks / 4), namesFound: loreNow.namesFound, linksFound: loreNow.linksFound, createdAt: loreNow.createdAt, updatedAt: Math.max(loreNow.updatedAt, at), serverNow: at };
      }
      return { kind: "import", serverNow: at, sessions: [{ file: "one.txt", state: "working", scanFinished: false, stepDone: quickLooks, stepTotal: 40, wordsDone: quickLooks * 90, callsMade: Math.floor(quickLooks / 4), startedAt: at - 20, updatedAt: at }] };
    },
    async confirmKinds(ref, upload, kinds, source) {
      calls.push(`confirmKinds:${ref}:${upload}:${kinds === "all" ? "all" : kinds.join(",")}${source === "import" ? ":import" : ""}`);
      await reachable();
      signedIn();
      // An import's names (#5276) are the two kinds its scan left; an upload's are the lore reading's.
      if (source !== "import" && (!loreNow || upload !== loreNow.id)) throw new ApiError("not-found");
      const waiting = source === "import" ? importWaitingNow : (loreNow?.waiting ?? {});
      const chosen = kinds === "all" ? Object.keys(waiting) : kinds;
      const counts = Object.fromEntries(chosen.filter((k) => (waiting[k] ?? 0) > 0).map((k) => [k, waiting[k]!]));
      const at = Math.floor(Date.now() / 1000);
      const id = `confirm-${confirmAnswers.size + 1}`;
      confirmAnswers.set(id, { action: "add", counts, looks: 0, createdAt: at, at });
      return { answer: id };
    },
    // DMbot's own matches (#3602): two waiting in the table scenario, answered one at a time.
    async nameMatches(ref): Promise<MatchRow[]> {
      calls.push(`nameMatches:${ref}`);
      await reachable();
      signedIn();
      if (namesView(ref) !== "dm") throw new ApiError("not-allowed");
      return matchesNow.map((m) => ({ ...m }));
    },
    // "Met but not named" (#4084): three in the table scenario; naming a name the campaign already has answers `name-exists`.
    async metList(ref): Promise<MetItem[]> {
      calls.push(`metList:${ref}`);
      await reachable();
      signedIn();
      if (namesView(ref) !== "dm") throw new ApiError("not-allowed");
      return metNow.map((m) => ({ ...m }));
    },
    async answerMet(ref, id, answer, onLook) {
      calls.push(`answerMet:${ref}:${id}:${JSON.stringify(answer)}`);
      await reachable();
      signedIn();
      if (namesView(ref) !== "dm") throw new ApiError("not-allowed");
      const found = metNow.find((m) => m.id === id);
      if (!found) throw new ApiError("gone");
      if (answer.action === "name") {
        const name = answer.name.trim();
        if (name === "") throw new ApiError("bad-name");
        if (/^waiting\b/i.test(name)) throw new ApiError("met-waiting");
        if (/^mira\b/i.test(name)) throw new ApiError("name-exists");
      }
      onLook?.({ waits: null });
      await new Promise((ok) => setTimeout(ok, 200));
      metNow = metNow.filter((m) => m.id !== id);
    },
    // "Private scenes" (#4102): two in the table scenario; a second "Not private" on one says gone.
    async placeWorld(ref, placeId) {
      calls.push(`placeWorld:${ref}:${placeId}`);
      // The DM's door: a player's read is refused, as the real one answers nothing to a player.
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const named = memory.find((n) => n.id === placeId);
      if (!named || named.kind !== "place") throw new ApiError("not-found");
      // A route place (#5010): Greywatch is a road with a hard going condition the DM set; other places are not roads.
      const route = named.name === "Greywatch" ? { road: true, condition: { value: "hard" as const, words: "", since: 3, before: null, read: false, shown: false } } : {};
      return { level: worldLevel(named.name), form: null, rows: (worldRows.get(placeId) ?? []).map((r) => ({ ...r })), groups: worldGroups.map((g) => ({ ...g })), cultures: cultureList.map((c) => ({ ...c })), ...route, ...routeOf(named.name) };
    },
    // The quest sheet of the mock's kept thread (#4547): the example the spec gives, for its one thread node.
    async threadCard(ref, thread) {
      calls.push(`threadCard:${ref}:${thread}`);
      if (thread !== "thread-heir") throw new ApiError("not-found");
      const part = (id: string, kind: string, words: string, state: string, extra: Partial<ThreadCardPart> = {}): ThreadCardPart => ({
        id, kind, words, state, underId: null, who: null, about: null, amount: null, unit: "", owed: null, due: "",
        terms: "", limitKind: "", dated: false, dateWords: "", fromRead: false, tableKnows: false, ...extra,
      });
      return {
        thread: { id: thread, name: "Bring the heir home", kind: "Quest", state: "active", stateWords: "Happening now", description: "Bring the heir home." },
        people: [
          { id: "n-keegan", name: "Keegan Velryn", role: "quest giver" },
          { id: "n-garret", name: "Garret Velryn", role: "target" },
        ],
        waiting: 2,
        done: 1,
        of: 2,
        parts: [
          part("p1", "reward", "50 gold", "owed", { amount: 50, unit: "gold", owed: 0, due: "up_front" }),
          part("p2", "reward", "A route map", "owed"),
          part("p3", "help", "A team of sleds", "to_keep"),
          part("p4", "objective", "Find the heir", "done"),
          part("p5", "objective", "Cross the pass", "to_do"),
          part("p6", "time_limit", "Before the new moon", "running"),
        ],
        bigger: null,
        branches: [],
      };
    },
    // The quest sheet's edit controls (#4562): each press is recorded, and an Undo gives back no batch.
    async changeThreadParts(ref, thread, change) {
      calls.push(`changeThreadParts:${ref}:${thread}:${JSON.stringify(change)}`);
      if (thread !== "thread-heir") throw new ApiError("not-found");
      if (change.action === "undo") return { batch: null };
      // The mock has no game clock for day 13 (the spec's example): a date that day is refused as the bot would (#4503).
      if (change.action === "date" && change.days === 13) throw new ApiError("no-clock");
      return { batch: 1 };
    },
    // The story threads DMbot found (#4482): two suggestions, each with one step and one branch as a line; a keep, a turn-down and their Undo
    // are recorded and change the list as the bot would.
    // A story thread's clues (#4625): DM only. The pretend thread `t1` has three; a `.player` ref is refused.
    async threadClues(ref, thread): Promise<ThreadClues> {
      calls.push(`threadClues:${ref}:${thread}`);
      await reachable();
      signedIn();
      if (/\.player$/.test(ref)) throw new ApiError("not-allowed");
      const key = `${ref}:${thread}`;
      const clues = (threadClueState[key] ??= thread === "t1"
        ? [
            { id: "k1", name: "Torn map", falseLead: false, found: true },
            { id: "k2", name: "Muddy boot print", falseLead: false, found: false },
            { id: "k3", name: "Odd smell", falseLead: true, found: false },
          ]
        : []);
      return {
        count: thread === "t1" ? "1 of 3 clues found (1 is a false lead). Not yet found: 2." : "",
        clues: structuredClone(clues),
      };
    },
    // The table's guesses about a thread (#4665): `t1` has two lines (with the markdown the API keeps), `t2` one; a `.player` ref is refused.
    async threadGuesses(ref, thread): Promise<{ lines: string[] }> {
      calls.push(`threadGuesses:${ref}:${thread}`);
      await reachable();
      signedIn();
      if (/\.player$/.test(ref)) throw new ApiError("not-allowed");
      if (thread === "t1") return { lines: ["💭 **Guesses:**", "• Cerric is sure Mira Vell poisoned the Old Well", "• The whole party thinks the miller lied"] };
      if (thread === "t2") return { lines: ["💭 **Guess:** Oswin doubts the old guide is honest"] };
      return { lines: [] };
    },
    async changeThreadClues(ref, thread, change: ThreadCluesChange): Promise<{ batch: number | null }> {
      calls.push(`changeThreadClues:${ref}:${thread}:${change.action}`);
      await reachable();
      signedIn();
      if (change.action === "undo") return { batch: null };
      const key = `${ref}:${thread}`;
      const clues = (threadClueState[key] ??= []);
      if (change.action === "add") clues.push({ id: `n${clues.length + 1}`, name: change.name, falseLead: false, found: false });
      if (change.action === "word") {
        const clue = clues.find((c) => c.id === change.clue);
        if (!clue) throw new ApiError("not-found");
        clue.falseLead = change.falseLead;
      }
      if (change.action === "off") {
        const at = clues.findIndex((c) => c.id === change.clue);
        if (at < 0) throw new ApiError("not-found");
        clues.splice(at, 1);
      }
      clueBatch += 1;
      return { batch: 200 + clueBatch };
    },
    // The 🧵 Progress to check lines (#4616): DM only. A keep or a none takes its lines off the list (a thread with none left goes).
    async threadProgress(ref): Promise<ThreadProgressThread[]> {
      calls.push(`threadProgress:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      return structuredClone((threadProgressState[ref] ??= pretendThreadProgress()));
    },
    async changeThreadProgress(ref, change) {
      const ids = change.action === "keep" ? [...change.on, ...change.off] : change.action === "none" ? change.lines : "lines" in change ? change.lines : [String(change.batch)];
      calls.push(`changeThreadProgress:${ref}:${change.action}:${ids.join(",")}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      if (change.action === "undo") return { batch: null };
      const list = (threadProgressState[ref] ??= pretendThreadProgress());
      for (const t of list) t.lines = t.lines.filter((l) => !ids.includes(l.id));
      for (let i = list.length - 1; i >= 0; i--) if (list[i]!.lines.length === 0) list.splice(i, 1);
      return { batch: change.action === "keep" && change.on.length > 0 ? 41 : null };
    },
    async storyThreads(ref) {
      calls.push(`storyThreads:${ref}`);
      return { suggestions: storyThreadList.map((t) => ({ ...t, people: t.people.map((p) => ({ ...p })), lines: t.lines.map((l) => ({ ...l })) })) };
    },
    // The open plot threads (#3696, slice 1): read only, DM only (a player is refused).
    async plotThreads(ref) {
      calls.push(`plotThreads:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      return structuredClone((plotThreadsOf[ref] ??= pretendPlotThreads()));
    },
    // A state change or "check" (#3696, slice 2a): a thread not in the list is gone; "check" needs a live thread.
    async changePlotThreadState(ref, change) {
      calls.push(`changePlotThreadState:${ref}:${change.thread}:${change.state}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const list = (plotThreadsOf[ref] ??= pretendPlotThreads());
      const t = list.threads.find((x) => x.id === change.thread);
      if (!t) throw new ApiError("gone");
      const live = t.state === "hinted" || t.state === "open" || t.state === "active";
      if (change.state === "check") {
        if (!live) throw new ApiError("gone");
        t.quiet = 0;
        t.stalled = false;
        return;
      }
      t.state = change.state;
      t.stateWords = plotThreadsWords.stateWord(t.kind === "promise", change.state);
      t.quiet = 0;
      t.stalled = false;
    },
    // Starts a thread or a promise (#3696, slice 2c): DM only; the new thread is kept, so the next read shows it.
    async addPlotThread(ref, change) {
      calls.push(`addPlotThread:${ref}:${change.kind}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const list = (plotThreadsOf[ref] ??= pretendPlotThreads());
      const id = (++plotThreadSeq).toString(16).padStart(32, "0");
      const promise = change.kind === "promise";
      list.threads.push({
        id,
        name: change.name,
        kind: change.kind,
        state: change.state,
        stateWords: plotThreadsWords.stateWord(promise, change.state),
        history: [],
        involved: [],
        movers: [],
        cameFrom: [],
        ledTo: [],
        promise: promise ? { by: [], to: [], due: "" } : null,
        quiet: 0,
        stalled: false,
      });
      list.total += 1;
      return { id };
    },
    // A promise's due note, and who made it or it was made to (#3696, slice 2c): DM only; a thread that is not a promise is gone.
    async setPlotThreadDue(ref, change) {
      calls.push(`setPlotThreadDue:${ref}:${change.promise}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const t = (plotThreadsOf[ref] ??= pretendPlotThreads()).threads.find((x) => x.id === change.promise);
      if (!t || !t.promise) throw new ApiError("gone");
      t.promise = { ...t.promise, due: change.due };
    },
    async addPlotThreadParty(ref, change) {
      calls.push(`addPlotThreadParty:${ref}:${change.promise}:${change.side}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const t = (plotThreadsOf[ref] ??= pretendPlotThreads()).threads.find((x) => x.id === change.promise);
      const who = names.find((n) => n.id === change.who);
      if (!t || !t.promise || !who) throw new ApiError("gone");
      t.promise = change.side === "by" ? { ...t.promise, by: [...t.promise.by, who.text] } : { ...t.promise, to: [...t.promise.to, who.text] };
    },
    // Links an event to a thread (#3696, slice 2d): DM only; a thread or an event not in the lists is gone. A new event joins the names.
    async linkPlotThreadEvent(ref, change) {
      calls.push(`linkPlotThreadEvent:${ref}:${change.thread}:${change.how}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const t = (plotThreadsOf[ref] ??= pretendPlotThreads()).threads.find((x) => x.id === change.thread);
      if (!t) throw new ApiError("gone");
      let event: CampaignName | undefined;
      if ("newEvent" in change) {
        event = { id: (++plotThreadSeq).toString(16).padStart(32, "0"), text: change.newEvent, kind: "event", saidAs: null };
        names.push(event);
      } else {
        event = names.find((n) => n.id === change.event && n.kind === "event");
      }
      if (!event) throw new ApiError("gone");
      t.movers = [...t.movers, { id: event.id, name: event.text, endsIt: change.how === "ended", session: null }];
    },
    // One thread led to another (#3696, slice 2d): DM only; a thread not in the list is gone. A thread target also lists the origin as came from.
    async plotThreadLedTo(ref, change) {
      calls.push(`plotThreadLedTo:${ref}:${change.from}:${change.to}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const list = (plotThreadsOf[ref] ??= pretendPlotThreads());
      const from = list.threads.find((x) => x.id === change.from);
      const toThread = list.threads.find((x) => x.id === change.to);
      const toName = names.find((n) => n.id === change.to);
      if (!from || (!toThread && !toName)) throw new ApiError("gone");
      const to = toThread ?? { id: change.to, name: toName!.text };
      from.ledTo = [...from.ledTo, { id: to.id, name: to.name }];
      if (toThread) toThread.cameFrom = [...toThread.cameFrom, { id: from.id, name: from.name }];
    },
    // Adds one name to a thread with its part (#3696, slice 2b): DM only; a thread or a name not in the list is gone.
    async addPlotThreadInvolved(ref, change) {
      calls.push(`addPlotThreadInvolved:${ref}:${change.thread}:${change.who}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const list = (plotThreadsOf[ref] ??= pretendPlotThreads());
      const t = list.threads.find((x) => x.id === change.thread);
      const who = names.find((n) => n.id === change.who);
      if (!t || !who) throw new ApiError("gone");
      t.involved = [...t.involved, { id: who.id, name: who.text, role: change.role }];
    },
    async changeStoryThreads(ref, change) {
      calls.push(`changeStoryThreads:${ref}:${JSON.stringify(change)}`);
      if (change.action === "undo") {
        const back = "keep" in change ? storyThreadBatches.get(change.keep) : storyThreadTurnedDown.get(change.not);
        if (!back) throw new ApiError("gone");
        if ("keep" in change) storyThreadBatches.delete(change.keep);
        else storyThreadTurnedDown.delete(change.not);
        storyThreadList.push(back);
        return { batch: null };
      }
      const at = storyThreadList.findIndex((t) => t.id === change.id);
      if (at < 0) throw new ApiError("gone");
      const [gone] = storyThreadList.splice(at, 1);
      if (change.action === "not") {
        storyThreadTurnedDown.set(change.id, gone!);
        return { batch: null };
      }
      const batch = ++lastBatch;
      storyThreadBatches.set(batch, gone!);
      return { batch };
    },
    // A character's languages (#4621): one with the DM's and DMbot's (ids), one with a sheet (read only).
    async characterLanguages(ref, entity) {
      calls.push(`characterLanguages:${ref}:${entity}`);
      const row = charLanguages.get(entity);
      if (!row) throw new ApiError("not-allowed");
      return { hasSheet: row.hasSheet, languages: row.languages.map((l) => ({ ...l })) };
    },
    async changeCharacterLanguages(ref, entity, change) {
      calls.push(`changeCharacterLanguages:${ref}:${entity}:${JSON.stringify(change)}`);
      const row = charLanguages.get(entity);
      if (!row) throw new ApiError("not-allowed");
      if (change.action === "undo") return { batch: null };
      if (change.action === "add") row.languages.push({ id: `l${++lastLanguageId}`, name: change.name, source: "dm" });
      if (change.action === "remove") row.languages = row.languages.filter((l) => l.id !== change.language);
      if (change.action === "check") row.languages = row.languages.map((l) => (l.source === "read" ? { ...l, source: "dm" as const } : l));
      return { batch: ++lastLanguageBatch };
    },
    async worldNotes(ref) {
      calls.push(`worldNotes:${ref}`);
      return {
        places: worldNotes.places.map((n) => ({ ...n })),
        languages: worldNotes.languages.map((n) => ({ ...n })),
        roads: worldNotes.roads.map((n) => ({ ...n })),
        feelings: worldNotes.feelings.map((n) => ({ ...n })),
      };
    },
    // ✅, 🚫 and ↩ Undo on World notes (#4285): a line checked meanwhile is "gone", as the real bot says.
    async changeWorldNotes(ref, change) {
      calls.push(`changeWorldNotes:${ref}:${JSON.stringify(change)}`);
      // One map's read (#4698; the one pretend map's batch is 41): its lines go; a second press finds nothing, which is "already undone".
      if (change.action === "undo" && change.batch === 41) {
        if (!worldNotes.places.some((n) => n.layersBatch === "41")) throw new ApiError("gone");
        worldNotes.places = worldNotes.places.filter((n) => n.layersBatch !== "41");
        return { kept: null, batch: null };
      }
      if (change.action === "undo") {
        const back = worldBatches.get(change.batch);
        if (!back) throw new ApiError("gone");
        worldBatches.delete(change.batch);
        worldNotes.places.push(...back.places);
        worldNotes.languages.push(...back.languages);
        worldNotes.roads.push(...back.roads);
        worldNotes.feelings.push(...back.feelings);
        return { kept: null, batch: null };
      }
      // A feeling changed to another step leaves the list, as a kept line does; Undo puts it back as it was (#4959).
      if (change.action === "bias") {
        const feeling = worldNotes.feelings.find((n) => n.id === change.id);
        if (!feeling) throw new ApiError("gone");
        worldNotes.feelings = worldNotes.feelings.filter((n) => n.id !== change.id);
        const batch = ++lastBatch;
        worldBatches.set(batch, { places: [], languages: [], roads: [], feelings: [feeling] });
        return { kept: null, batch };
      }
      const ids = change.action === "keep" ? change.ids : [change.id];
      const places = worldNotes.places.filter((n) => ids.includes(n.id));
      const languages = worldNotes.languages.filter((n) => ids.includes(n.id));
      if (change.action === "not" && change.id.startsWith("road:")) throw new ApiError("bad-action");
      const roads = worldNotes.roads.filter((n) => ids.includes(n.id));
      const feelings = worldNotes.feelings.filter((n) => ids.includes(n.id));
      if (places.length + languages.length + roads.length + feelings.length === 0) throw new ApiError("gone");
      worldNotes.roads = worldNotes.roads.filter((n) => !ids.includes(n.id));
      worldNotes.places = worldNotes.places.filter((n) => !ids.includes(n.id));
      worldNotes.languages = worldNotes.languages.filter((n) => !ids.includes(n.id));
      worldNotes.feelings = worldNotes.feelings.filter((n) => !ids.includes(n.id));
      const batch = ++lastBatch;
      worldBatches.set(batch, { places, languages, roads, feelings });
      return { kept: change.action === "keep" ? places.length + languages.length + roads.length + feelings.length : null, batch };
    },
    // The Maps page (#4347). A ref ending `.player` is a player's campaign: the player rule applies, and `shown` and `state` are only on their own rows.
    // A map's pins, scale, grid and north (#4672): DM only. A ref ending `.pins-none` has none; `.pins-fail` cannot be read.
    async mapFeatures(ref, map) {
      calls.push(`mapFeatures:${ref}:${map}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      if (/\.pins-fail$/.test(ref)) throw new ApiError("server");
      if (/\.pins-none$/.test(ref)) return { audience: "dm", scale: null, grid: { kind: "none", cellPx: null, cellDistance: null, from: null }, north: { angle: 0, from: "assumed" }, features: [] };
      const ended = /\.ended$/.test(ref);
      if (ended && !roadTraces.has(endedRoad)) roadTraces.set(endedRoad, [0.2, 0.2, 0.6, 0.6]);
      // The place a `.ended` map reads as no longer an area (#5541), and a `.no-area` map's first place outlined, as the roads are.
      if (ended && !areaOutlines.has(endedPlace)) areaOutlines.set(endedPlace, [0.2, 0.2, 0.6, 0.2, 0.6, 0.6]);
      if (/\.no-area$/.test(ref) && !areaOutlines.has(mockPlaces[0]!.id)) areaOutlines.set(mockPlaces[0]!.id, [0.3, 0.3, 0.7, 0.3, 0.5, 0.7]);
      // (a `.no-road` map has its first road traced, so Remove the trace has something to refuse; #5533)
      if (/\.no-road$/.test(ref) && !roadTraces.has(mockRoads[0]!.id)) roadTraces.set(mockRoads[0]!.id, [0.3, 0.3, 0.7, 0.7]);
      return {
        audience: "dm",
        scale: { value: 0.05, unit: "miles", from: "read" },
        grid: { kind: "square", cellPx: 40, cellDistance: 5, from: "dm" },
        north: { angle: 90, from: "read" },
        features: pinPlaces([
          { id: "f".repeat(32), shape: "pin", points: [0.2, 0.5], label: "Targos", status: "read", source: "read", targetKind: "place", target: "Targos" },
          { id: "e".repeat(32), shape: "pin", points: [0.8, 0.5], label: "Kelvin's Cairn", status: "read", source: "read", targetKind: null, target: null },
          { id: "d".repeat(32), shape: "pin", points: [0.5, 0.2], label: "Easthaven", status: "confirmed", source: "dm", targetKind: "place", target: "Easthaven" },
          { id: "c".repeat(32), shape: "path", points: [0.2, 0.5, 0.5, 0.2, 0.8, 0.5], label: "Road", status: "read", source: "read", targetKind: "road", target: "Bryn Shander to Targos" },
        ]),
        places: mockPlaces
          .map((p) => {
            const points = areaOutlines.get(p.id);
            return { id: p.id, name: p.name, outlined: points !== undefined, pinned: p.pinned, current: !(ended && p.id === endedPlace), ...(points ? { points } : {}) };
          })
          // (a `.ended` map also has a place that is neither an area nor outlined: the list leaves it out; #5541)
          .concat(ended ? [{ id: "c".repeat(32), name: "Old Mill", outlined: false, pinned: false, current: false }] : [])
          .sort((x, y) => Number(y.outlined) - Number(x.outlined) || Number(y.pinned) - Number(x.pinned) || x.name.localeCompare(y.name)),
        placesMore: /\.more-places$/.test(ref),
        roads: mockRoads.map((r) => {
          const points = roadTraces.get(r.id);
          return { id: r.id, label: r.label, traced: points !== undefined, current: !(ended && r.id === endedRoad), ...(points ? { points, lengthWords: "about 40 miles" } : {}) };
        }),
      };
    },
    async maps(ref) {
      calls.push(`maps:${ref}`);
      const player = /\.player$/.test(ref);
      const rows = mapList.filter((m) => !player || (m.shown && m.state === "usable") || m.mine);
      return {
        canManage: !player,
        maps: rows.map((m) => {
          const row: MapItem = { id: m.id, title: m.title, addedBy: m.addedBy, via: m.via, mine: m.mine, openUrl: `/account/pictures/${m.id}` };
          if (!player || m.mine) {
            row.shown = m.shown;
            row.state = m.state;
          }
          return row;
        }),
      };
    },
    // The DM's own scale (#5523): a ref ending `.scale-fail` is refused as the same point, `.no-size` as a picture of unknown size.
    async setMapScale(ref, map, scale) {
      calls.push(`setMapScale:${ref}:${map}:${JSON.stringify(scale)}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      if (/\.scale-fail$/.test(ref)) throw new ApiError("map-same-point");
      if (/\.no-size$/.test(ref)) throw new ApiError("map-no-size");
      if (!mapList.some((m) => m.id === map)) throw new ApiError("gone");
      const batch = ++lastBatch;
      mapBatches.set(batch, () => undefined);
      return { batch };
    },
    // The DM's outline of an area place (#5535): a ref ending `.no-area` is refused as a place that isn't one any more.
    async outlineMapArea(ref, map, place, points) {
      calls.push(`outlineMapArea:${ref}:${map}:${place}:${JSON.stringify(points)}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      if (/\.no-area$/.test(ref) || !mockPlaces.some((p) => p.id === place)) throw new ApiError("map-no-area");
      if (points.length < 3) throw new ApiError("map-area-too-few");
      const was = areaOutlines.get(place);
      areaOutlines.set(place, points.flat());
      const batch = ++lastBatch;
      mapBatches.set(batch, () => (was ? areaOutlines.set(place, was) : areaOutlines.delete(place)));
      return { batch };
    },
    async clearMapArea(ref, map, place) {
      calls.push(`clearMapArea:${ref}:${map}:${place}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      if (/\.no-area$/.test(ref)) throw new ApiError("map-no-area");
      const was = areaOutlines.get(place);
      if (!was) throw new ApiError("map-no-area");
      areaOutlines.delete(place);
      const batch = ++lastBatch;
      mapBatches.set(batch, () => areaOutlines.set(place, was));
      return { batch };
    },
    // The DM's traced road (#5530): a ref ending `.no-road` is refused as a road that isn't on the map's list any more.
    async traceMapRoad(ref, map, road, points) {
      calls.push(`traceMapRoad:${ref}:${map}:${road}:${JSON.stringify(points)}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      if (/\.no-road$/.test(ref) || !mockRoads.some((r) => r.id === road)) throw new ApiError("map-no-road");
      if (points.length < 2) throw new ApiError("map-too-few");
      const was = roadTraces.get(road);
      roadTraces.set(road, points.flat());
      const batch = ++lastBatch;
      mapBatches.set(batch, () => (was ? roadTraces.set(road, was) : roadTraces.delete(road)));
      return { batch };
    },
    async clearMapTrace(ref, map, road) {
      calls.push(`clearMapTrace:${ref}:${map}:${road}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      if (/\.no-road$/.test(ref)) throw new ApiError("map-no-road");
      const was = roadTraces.get(road);
      if (!was) throw new ApiError("map-no-road");
      roadTraces.delete(road);
      const batch = ++lastBatch;
      mapBatches.set(batch, () => roadTraces.set(road, was));
      return { batch };
    },
    // A DM moves one of DMbot's pins (#5528): a ref ending `.no-pin` is refused as a pin that isn't on the map any more.
    async moveMapPin(ref, map, move) {
      calls.push(`moveMapPin:${ref}:${map}:${JSON.stringify(move)}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      if (!mapList.some((m) => m.id === map)) throw new ApiError("gone");
      if (/\.no-pin$/.test(ref) || !["f", "e", "d"].some((c) => move.pin === c.repeat(32))) throw new ApiError("map-no-pin");
      const was = movedPins.get(move.pin);
      const batch = ++lastBatch;
      movedPins.set(move.pin, move.at);
      mapBatches.set(batch, () => {
        if (was) movedPins.set(move.pin, was);
        else movedPins.delete(move.pin);
      });
      return { batch };
    },
    async changeMaps(ref, change) {
      calls.push(`changeMaps:${ref}:${JSON.stringify(change)}`);
      if (change.action === "undo") {
        const back = mapBatches.get(change.batch);
        if (!back) throw new ApiError("gone");
        mapBatches.delete(change.batch);
        back();
        return { batch: null };
      }
      // A player can only take back their own map; a map hidden from the table is not theirs to see, so it reads as gone.
      const m = mapList.find((x) => x.id === change.id);
      if (!m || (/\.player$/.test(ref) && !m.mine && !(m.shown && m.state === "usable"))) throw new ApiError("gone");
      if (/\.player$/.test(ref) && change.action !== "takeback" && !(change.action === "remove" && m.mine)) throw new ApiError("not-allowed");
      let undo: () => void;
      if (change.action === "use") {
        if (m.state !== "waiting") throw new ApiError("gone");
        const was = m.state;
        m.state = change.yes ? "usable" : "declined";
        undo = () => {
          m.state = was;
        };
      } else if (change.action === "show") {
        const was = m.shown;
        m.shown = change.shown;
        undo = () => {
          m.shown = was;
        };
      } else {
        if (change.action === "takeback" && !m.mine) throw new ApiError("not-allowed");
        const at = mapList.indexOf(m);
        mapList = mapList.filter((x) => x !== m);
        undo = () => {
          mapList.splice(at, 0, m);
        };
      }
      const batch = ++lastBatch;
      mapBatches.set(batch, undo);
      return { batch };
    },
    // A picture sent to be a map: the stages it goes through, then the map is added (a player's waits for a DM's yes).
    async addMap(ref, upload, onLook) {
      calls.push(`addMap:${ref}:${upload.title}`);
      const player = /\.player$/.test(ref);
      onLook?.({ stage: "sending", seconds: 1, quiet: 0 });
      onLook?.({ stage: "saving", seconds: 2, quiet: 0 });
      const id = `m${++mapSeq}`;
      mapList = [...mapList, { id, title: upload.title, addedBy: player ? "Ben" : "Ana", via: "website", mine: true, shown: false, state: player ? "waiting" : "usable" }];
      const batch = ++lastBatch;
      mapBatches.set(batch, () => {
        mapList = mapList.filter((x) => x.id !== id);
      });
      return { mapId: id, batch };
    },
    async placeWorldTable(ref, placeId) {
      calls.push(`placeWorldTable:${ref}:${placeId}`);
      const named = memory.find((n) => n.id === placeId);
      if (!named || named.kind !== "place") throw new ApiError("not-found");
      // only what the DM confirmed and showed: no "read" row and no hidden one (the real door also cuts by what the reader may know)
      // The table shows what the DM kept and showed: land, climate, ruler, and culture and who lives here (#4412).
      return { rows: (worldRows.get(placeId) ?? []).filter((r) => r.shown && !r.read).map((r) => ({ layer: r.layer, value: r.value, words: r.words, groupName: r.groupName, how: r.how, part: r.part, culture: r.culture ?? null })) };
    },
    async privateScenes(ref): Promise<PrivateScene[]> {
      calls.push(`privateScenes:${ref}`);
      await reachable();
      signedIn();
      if (namesView(ref) !== "dm") throw new ApiError("not-allowed");
      return scenesNow.map((x) => ({ ...x }));
    },
    async notPrivateScene(ref, id) {
      calls.push(`notPrivateScene:${ref}:${id}`);
      await reachable();
      signedIn();
      if (namesView(ref) !== "dm") throw new ApiError("not-allowed");
      const found = scenesNow.find((x) => x.id === id);
      if (!found) throw new ApiError("gone");
      scenesNow = scenesNow.filter((x) => x.id !== id);
      return { first: found.first, second: found.second };
    },
    async answerMatch(ref, batch, answer, onLook) {
      calls.push(`answerMatch:${ref}:${batch}:${answer}`);
      await reachable();
      signedIn();
      const found = matchesNow.find((m) => m.batch === batch);
      if (!found) throw new ApiError("gone");
      onLook?.({ waits: null });
      await new Promise((ok) => setTimeout(ok, 300));
      // Yes keeps the match; Undo takes it back. Either way it is answered and leaves the list.
      matchesNow = matchesNow.filter((m) => m.batch !== batch);
    },
    async confirmUndo(ref, answer) {
      calls.push(`confirmUndo:${ref}:${answer}`);
      await reachable();
      signedIn();
      const added = confirmAnswers.get(answer);
      if (!added || added.action !== "add") throw new ApiError("not-found");
      const at = Math.floor(Date.now() / 1000);
      const id = `confirm-${confirmAnswers.size + 1}`;
      confirmAnswers.set(id, { action: "undo", counts: added.counts, looks: 0, createdAt: at, at });
      return { answer: id };
    },
    async confirmAnswer(ref, answer) {
      calls.push(`confirmAnswer:${ref}:${answer}`);
      await reachable();
      signedIn();
      const got = confirmAnswers.get(answer);
      if (!got) throw new ApiError("not-found");
      got.looks += 1;
      const at = Math.floor(Date.now() / 1000);
      const progress = { done: Math.min(got.looks, 2), total: 2, at, createdAt: got.createdAt, now: at };
      if (got.looks < 2) return { state: "working", stage: "adding", progress };
      if (got.action === "add" && loreNow?.waiting) {
        // A done add takes its names off the waiting counts, as the bot does (#3222).
        const left = { ...loreNow.waiting };
        for (const [k, n] of Object.entries(got.counts)) left[k] = Math.max(0, (left[k] ?? 0) - n);
        loreNow = { ...loreNow, waiting: left };
      }
      return { state: "done", stage: "done", counts: got.counts, undo: got.action === "add", progress };
    },
    // The pretend campaign page (#2416): a ref ending `.cp-none` is one nobody may see, `.cp-player` one
    // the person plays in without running it, `.cp-co` one they help run.
    async visitCampaign(ref): Promise<void> {
      calls.push(`visitCampaign:${ref}`);
    },
    async campaignPage(ref): Promise<CampaignPage> {
      calls.push(`campaignPage:${ref}`);
      await reachable();
      signedIn();
      if (/\.cp-none$/.test(ref)) throw new ApiError("not-found");
      const mine = campaigns.find((c) => c.ref === ref);
      const role = /\.cp-player$/.test(ref) ? "player" : /\.cp-co$/.test(ref) ? "co-dm" : "owner";
      return {
        ref,
        name: mine?.name ?? "The Brynwater Crossing",
        serverName: mine?.serverName ?? "Thursday Table",
        role,
        importsOn: mine?.importsOn ?? false,
        // Only a DM gets the campaign's current choices (#2461), as the real API does.
        ...(role === "player"
          ? {}
          : {
              settings: {
                visibility: "peek", level: "normal", keepDays: 90, paused: false, storyMode: "off", shareImprove: false, mapChecks: true, askBeforeAdding: false, rulesCards: false, dndbeyondInvite: "", mainRules: "2024", fallbackRules: "2014", gameMasters: 2,
                worldChoices: PRETEND_WORLDS,
                // `.wd-guess` has only DMbot's guess, `.wd-set` a world the DM chose, `.wd-none` none; any other campaign shows no line (an older API).
                ...(/\.wd-(guess|set|none)$/.test(ref) ? { world: worldOf(ref) } : {}),
              } as const,
              // What the bot has switched on (#3693): a DM's page only, like the settings.
              features: {
                writtenAt: 1_790_000_000,
                on: [
                  { name: "Written recaps", words: "DMbot writes a recap of each session for you to read first." },
                  { name: "Clock suggestions", words: "DMbot offers to move the game clock when time passes. You choose." },
                ],
                off: ["Spoken recaps"],
              },
            }),
      };
    },
    // The pretend settings queue (#2484): the bot answers on the next look, as the real one does within
    // seconds. A ref ending `.cs-offline` is never answered (the bot is away), `.cs-refused` is
    // refused by Discord's rules, `.cs-failed` goes wrong; a shorter keep-time needs `confirm`.
    async setCampaignSetting(ref, choice): Promise<string> {
      calls.push(`setCampaignSetting:${ref}:${choice.setting}:${choice.value}${choice.on === undefined ? "" : choice.on ? ":on" : ":off"}${choice.confirm ? ":confirm" : ""}`);
      await reachable();
      signedIn();
      if (/\.cp-none$/.test(ref)) throw new ApiError("not-found");
      if (/\.cp-player$/.test(ref)) throw new ApiError("not-allowed");
      // The server's door refuses turning the Shared story switch on without the right-to-use confirmation.
      if (choice.setting === "story_mode" && choice.value !== "off" && choice.confirm !== true) throw new ApiError("needs-confirm");
      // The server's door: "<main>/<fallback>", both offered, the fallback not the main rules.
      if (choice.setting === "rulesets" && !/^(2024|2014)\/(2024|2014|none)$/.test(choice.value)) throw new ApiError("bad-value");
      // The server's door: sharing the story is "on" or "off" (#3741).
      if (choice.setting === "share_improve" && choice.value !== "on" && choice.value !== "off") throw new ApiError("bad-value");
      // The server's door: Map checks is "on" or "off" (#4687).
      if (choice.setting === "map_checks" && choice.value !== "on" && choice.value !== "off") throw new ApiError("bad-value");
      // The server's door: Rules cards is "on" or "off" (#5155).
      if (choice.setting === "rules_cards" && choice.value !== "on" && choice.value !== "off") throw new ApiError("bad-value");
      if (choice.setting === "ask_before_adding" && choice.value !== "on" && choice.value !== "off") throw new ApiError("bad-value");
      if (choice.setting === "rulesets" && choice.value.split("/")[0] === choice.value.split("/")[1]) throw new ApiError("bad-value");
      // The server's door: the one standard invite shape, or empty to remove it.
      if (choice.setting === "dndbeyond_invite" && choice.value !== "" && !/^https:\/\/(www\.)?dndbeyond\.com\/campaigns\/join\/[A-Za-z0-9]{4,64}$/.test(choice.value)) throw new ApiError("bad-value");
      const id = `a${settingAnswers.size + 1}`;
      settingAnswers.set(id, { ref, ...choice });
      return id;
    },
    // Invented rules, not the real catalog's text. A campaign ending `.or-none` has no rules to offer; `.or-failed` fails to save.
    async campaignOptionalRules(ref): Promise<OptionalRules> {
      calls.push(`campaignOptionalRules:${ref}`);
      await reachable();
      signedIn();
      if (/\.cp-none$/.test(ref)) throw new ApiError("not-found");
      if (/\.cp-player$/.test(ref)) throw new ApiError("not-allowed");
      const chosen = ruleChoices.get(ref) ?? new Map<string, boolean>();
      const rules = /\.or-none$/.test(ref)
        ? []
        : PRETEND_RULES.map((r) => ({ ...r, on: chosen.get(r.id) ?? true, changed: chosen.has(r.id) }));
      return { main: "2024 rules", rules, note: "", default: true };
    },
    // A ref ending `.gm-failed` fails to save; `.gm-full` already has five; `.gm-nobody` has nobody to offer.
    async campaignSheets(ref): Promise<CharacterSheets> {
      calls.push(`campaignSheets:${ref}`);
      await reachable();
      signedIn();
      if (/\.sheets-none(\.|$)/.test(ref)) throw new ApiError("not-found");
      // `.sheets-dm`: the DM's view (every sheet, read only); otherwise the player's own, with a sheet and one without.
      const dm = /\.sheets-dm(\.|$)/.test(ref);
      const sheet = {
        entityId: "sh-sorrel",
        name: "Sorrel",
        mine: !dm,
        source: "dndbeyond" as const,
        url: "https://www.dndbeyond.com/characters/12345",
        fetchedAt: 1791000000,
        summary: { species: "Elf", level: 3, classes: [{ name: "Wizard", level: 3, subclass: null }], maxHp: 18, ac: 12 },
      };
      const bare = { entityId: "sh-ivy", name: "Ivy", mine: !dm, source: null, url: null, fetchedAt: null, summary: null };
      return { isDm: dm, sheets: dm ? [sheet] : [sheet, bare] };
    },
    async chooseSheet(ref, entity, choice): Promise<string> {
      calls.push(`chooseSheet:${ref}:${entity}:${JSON.stringify(choice)}`);
      await reachable();
      signedIn();
      if (/\.sheets-dm(\.|$)/.test(ref) && choice.action !== "read_again") throw new ApiError("not-allowed");
      if (choice.action === "link" && !/^https:\/\/www\.dndbeyond\.com\/characters\/[0-9]{1,12}$/.test(choice.url)) {
        throw new ApiError("bad-link");
      }
      if (choice.action === "document" && !/^https:\/\/[^\s/]+/i.test(choice.url)) throw new ApiError("bad-document-link");
      if (/\.sheets-slow(\.|$)/.test(ref)) throw new ApiError("too-soon");
      return "sheet-answer";
    },
    async fixTranscriptLine(ref, number, line, text) {
      calls.push(`fixTranscriptLine:${ref}:${number}:${line.speaker}:${line.startedMs}:${text}`);
      await reachable();
      signedIn();
      if (!text.trim() || [...text].length > 200) throw new ApiError("bad-text");
      // The mock's own rule: a fix ending in "!" is a rewrite made at once, any other is a suggestion to the DM.
      const mode: FixMode = text.endsWith("!") ? "rewrite" : "suggest";
      const answer = `fix-${number}-${line.startedMs}-${fixes.size + 1}`;
      fixes.set(answer, mode);
      return { answer, mode };
    },
    async fixAnswer(ref, number, answer): Promise<FixAnswer> {
      calls.push(`fixAnswer:${ref}:${number}:${answer}`);
      await reachable();
      signedIn();
      const mode: FixMode = fixes.get(answer) ?? "suggest";
      if (mode === "rewrite") return { stage: "done", state: "done", mode, result: "changed", undo: true, reason: null };
      return { stage: "done", state: "done", mode, result: "sent", undo: false, reason: null };
    },
    async sheetAnswer(ref, answer): Promise<SheetAnswer> {
      calls.push(`sheetAnswer:${ref}:${answer}`);
      await reachable();
      signedIn();
      if (/\.sheets-stuck(\.|$)/.test(ref)) {
        return { state: "running", stage: "waiting", action: "link", entityId: "sh-ivy", error: null, startedAt: 1, updatedAt: 1 };
      }
      return { state: "done", stage: "done", action: "link", entityId: "sh-ivy", error: null };
    },
    async campaignGameMasters(ref): Promise<GameMasters> {
      calls.push(`campaignGameMasters:${ref}`);
      await reachable();
      signedIn();
      if (/\.cp-none$/.test(ref)) throw new ApiError("not-found");
      if (/\.cp-player$/.test(ref)) throw new ApiError("not-allowed");
      const list = gameMastersOf(ref);
      if (/\.gm-full$/.test(ref))
        while (list.length < GAME_MASTERS_MAX)
          list.push({ userId: `3000000000000000${list.length}`, name: `Pretend DM ${list.length}`, plan: false, you: false });
      return { max: GAME_MASTERS_MAX, gameMasters: list.map((g) => ({ ...g })) };
    },
    async campaignGameMasterCandidates(ref, query): Promise<GameMasterCandidate[]> {
      calls.push(`campaignGameMasterCandidates:${ref}:${query}`);
      await reachable();
      signedIn();
      if (/\.cp-none$/.test(ref)) throw new ApiError("not-found");
      if (/\.cp-player$/.test(ref)) throw new ApiError("not-allowed");
      if (/\.gm-nobody$/.test(ref)) return [];
      const have = new Set(gameMastersOf(ref).map((g) => g.userId));
      const q = query.trim().toLowerCase();
      return PRETEND_MEMBERS.filter((m) => !have.has(m.userId) && (q === "" || m.name.toLowerCase().includes(q)));
    },
    // Who can see the channels (#3894): a game master gets the list; any other of the campaign's people only the choice.
    async channelScope(ref): Promise<ChannelScope> {
      calls.push(`channelScope:${ref}`);
      await reachable();
      signedIn();
      if (/\.cp-none$/.test(ref) || webView(ref) === "none") throw new ApiError("not-found");
      const scope = channelScopeOf(ref);
      if (webView(ref) !== "dm") return { visibility: scope.visibility };
      return { visibility: scope.visibility, max: CHANNEL_PEOPLE_MAX, byHand: scope.byHand.map((p) => ({ ...p })) };
    },
    async channelScopeCandidates(ref, query): Promise<ChannelPerson[]> {
      calls.push(`channelScopeCandidates:${ref}:${query}`);
      await reachable();
      signedIn();
      if (/\.cp-none$/.test(ref) || webView(ref) === "none") throw new ApiError("not-found");
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const have = new Set(channelScopeOf(ref).byHand.map((p) => p.userId));
      const q = query.trim().toLowerCase();
      return PRETEND_MEMBERS.filter((m) => !have.has(m.userId) && (q === "" || m.name.toLowerCase().includes(q)));
    },
    // The game calendar (#5364 slice 3): a game master only (`.player` is not found); `.cal-noclock` has no game clock; `.cal-refused` is a save
    // the bot refuses. The words are core's in the real API; the pretend ones read the same shape ("Day 1 is Summer 2nd, 1201 AR").
    async calendar(ref) {
      calls.push(`calendar:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      const mine = calendars.get(ref) ?? { kind: "harptos" as const, def: null, dayOne: { year: 1491, part: "Hammer", day: 1, weekday: null } };
      return { ...mine, line: calendarLine(mine.kind, mine.def, mine.dayOne), hasClock: !/\.cal-noclock$/.test(ref) };
    },
    async calendarPreview(ref, body) {
      calls.push(`calendarPreview:${ref}:${body.kind}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      const problems = calendarProblems(body);
      return problems.length > 0 ? { problems } : { line: calendarLine(body.kind, body.def ?? null, body.dayOne ?? null) ?? "" };
    },
    async saveCalendar(ref, body) {
      calls.push(`saveCalendar:${ref}:${body.kind}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      if (/\.cal-noclock$/.test(ref)) return { error: "no_clock" as const, words: "Set the game clock first." };
      const refused = /\.cal-refused$/.test(ref) ? ["A part needs a name that is not only a number."] : calendarProblems(body);
      if (refused.length > 0) return { problems: refused };
      const id = `cal-${++calendarSaves}`;
      calendarAsked.set(id, { ref, body });
      return { answer: id };
    },
    async calendarAnswer(ref, answer) {
      calls.push(`calendarAnswer:${ref}:${answer}`);
      await reachable();
      signedIn();
      const asked = calendarAsked.get(answer);
      if (!asked || asked.ref !== ref) throw new ApiError("not-found");
      const now = Math.floor(Date.now() / 1000);
      calendars.set(ref, { kind: asked.body.kind, def: asked.body.def ?? null, dayOne: asked.body.dayOne ?? null });
      return { state: "done" as const, error: "" as const, words: "", waits: { stage: "done" as const, waitedSeconds: 3, lastMovedAt: now - 1, now, stalled: false } };
    },
    async campaignSettingAnswer(ref, answer): Promise<CampaignSettingAnswer> {
      // The shared progress shape (#3355) is put on whatever the pretend bot answered below; `.cs-stalled` is a
      // choice nobody has taken for ten minutes.
      const got = await settingAnswerBase(ref, answer);
      const now = Math.floor(Date.now() / 1000);
      const stalled = /\.cs-stalled$/.test(ref) && got.state === "waiting";
      const started = stalled ? now - 600 : now - 3;
      return {
        ...got,
        progress: {
          stage: got.state === "failed" ? "failed" : got.state,
          startedAt: started,
          updatedAt: got.state === "waiting" ? started : now - 1,
          serverNow: now,
          state: got.state === "failed" ? "failed" : got.state === "done" ? "done" : stalled ? "stalled" : "running",
          reason: got.state === "failed" ? got.error || "setting_failed" : null,
        },
      };
    },
    // The pretend NPC pages (#2266): entry "gone" is not found; a campaign ending `.npc-outside` is
    // one the person is not in; `.npc-dm` shows a DM's own note.
    async npcPage(ref, entry): Promise<NpcPage> {
      calls.push(`npcPage:${ref}:${entry}`);
      await reachable();
      signedIn();
      if (/\.npc-outside$/.test(ref)) throw new ApiError("not-in-server");
      if (entry === "gone") throw new ApiError("not-found");
      const isDm = /\.npc-dm$/.test(ref);
      return {
        id: entry,
        name: "Mira Voss",
        kind: "npc",
        isGroup: false,
        alsoCalled: ["Voss", "the Ferrywoman"],
        groups: ["The Brynwater Ferrymen"],
        groupsMore: 0,
        ties: ["Captain Harl Brask (works for)"],
        tiesMore: 2,
        recaps: [{ ref: `${ref}.1791000000`, title: "The night on the ferry", day: "12 Oct" }],
        myNote: npcNotes.get(entry) ?? "",
        isDm,
        dmNote: isDm ? "Knows who burned the mill." : null,
        // The card summary is the DM's alone (the API sends none to anyone else).
        ...(isDm ? cardSummaries["Mira Voss"] : {}),
      };
    },
    async saveNpcNote(ref, entry, body): Promise<void> {
      calls.push(`saveNpcNote:${ref}:${entry}:${body}`);
      await reachable();
      signedIn();
      if (body.length > 5000) throw new ApiError("bad-text");
      if (body === "") npcNotes.delete(entry);
      else npcNotes.set(entry, body);
    },
    async myNpcNotes(ref): Promise<MyNpcNote[]> {
      calls.push(`myNpcNotes:${ref}`);
      await reachable();
      signedIn();
      return [...npcNotes].map(([id, body]) => ({
        id,
        name: id === "old" ? "Old Tam" : "Mira Voss",
        body,
        updatedAt: 1791000000,
        listed: id !== "old",
      }));
    },
    async deleteMyNpcNotes(ref): Promise<number> {
      calls.push(`deleteMyNpcNotes:${ref}`);
      await reachable();
      signedIn();
      const n = npcNotes.size;
      npcNotes.clear();
      return n;
    },
    // What DMbot added by itself after an upload (#3879, core #3887). `.autoadd-applying`: two looks while it is applying, then done;
    // `.autoadd-none`: nothing was added by itself; `.autoadd-old`: done and past the undo; `.autoadd-fail`: the read fails.
    async uploadNotice(ref, source): Promise<UploadNotice> {
      calls.push(`uploadNotice:${ref}:${source.kind}:${source.id}`);
      await reachable();
      signedIn();
      if (/\.autoadd-fail$/.test(ref)) throw new ApiError("server");
      const now = 1790000000;
      const looks = (autoLooks.get(source.id) ?? 0) + 1;
      autoLooks.set(source.id, looks);
      const base = { label: "Lore, 24 Oct", serverNow: now, questionsLeft: 3, undone: undoneUploads.get(source.id) ?? null };
      const counts = { names: 62, byKind: { npc: 30, place: 24, group: 8 }, connections: 48, revealed: /\.autoadd-revealed$/.test(ref) ? 3 : /\.autoadd-many$/.test(ref) ? 14 : 0 };
      // The hidden things the upload made known (#4661): three lines, or ten and four more past them.
      const revealedFields = /\.autoadd-revealed$/.test(ref)
        ? { revealedLines: ["Ash Morrow", "Ash Morrow is a member of Master Orlen", "Bram Tull is also called The Grey Hand"], revealedMore: 0 }
        : /\.autoadd-many$/.test(ref)
          ? { revealedLines: Array.from({ length: 10 }, (_, i) => `Person ${String(i + 1).padStart(2, "0")}`), revealedMore: 4 }
          : {};
      if (/\.autoadd-none$/.test(ref)) return { ...base, state: "none", counts: { names: 0, byKind: {}, connections: 0 }, undoUntil: null };
      if (/\.autoadd-applying$/.test(ref) && looks <= 2) {
        return { ...base, state: "applying", counts, undoUntil: null, progress: { stage: "adding", done: looks * 20, total: 110, unit: "names", startedAt: now - 30, updatedAt: now - 2, serverNow: now, state: "running" } };
      }
      return { ...base, ...revealedFields, state: "done", counts, undoUntil: /\.autoadd-old$/.test(ref) ? null : now + 7 * 86400 };
    },
    async undoUpload(ref, source, onLook): Promise<UploadUndo> {
      calls.push(`undoUpload:${ref}:${source.kind}:${source.id}`);
      await reachable();
      signedIn();
      onLook?.(null);
      if (/\.autoadd-old$/.test(ref)) throw new ApiError("undo-late");
      if (undoneUploads.has(source.id)) throw new ApiError("undo-done");
      const got = { took: 60, of: 62 + 48 };
      undoneUploads.set(source.id, got);
      return got;
    },
    // The hand-over question (#4122). A campaign ref ending `.handover` has two; `.handover-gone` says an answer was already given
    // meanwhile; `-fail` cannot be saved; `-late` and `-changed` cannot undo; `-notallowed` is refused. Only a game master sees them.
    async handOverQuestions(ref): Promise<HandOverQuestion[]> {
      calls.push(`handOverQuestions:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      return structuredClone((handOverState[ref] ??= { list: /\.handover/.test(ref) ? pretendHandOvers() : [], no: new Map() }).list);
    },
    async answerHandOver(ref, question, answer, undoes, onLook) {
      calls.push(`answerHandOver:${ref}:${question.olderTie}:${answer}${undoes ? `:${undoes}` : ""}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      onLook?.({ waits: null, progress: null });
      if (/\.handover-fail/.test(ref)) throw new ApiError("server");
      const state = (handOverState[ref] ??= { list: pretendHandOvers(), no: new Map() });
      if (/\.handover-notallowed/.test(ref)) {
        const refused = new ApiError("not-allowed");
        refused.note = "not-allowed";
        throw refused;
      }
      if (answer === "undo") {
        const back = undoes ? state.no.get(undoes) : undefined;
        if (/\.handover-late/.test(ref) || /\.handover-changed/.test(ref)) {
          const failure = new ApiError("server");
          failure.note = /late/.test(ref) ? "too-late" : "changed";
          throw failure;
        }
        if (!back) throw new ApiError("gone");
        state.no.delete(undoes!);
        state.list.unshift(back);
        return { answerId: undoes!, undoable: false };
      }
      const at = state.list.findIndex((q) => q.olderTie === question.olderTie && q.newerTie === question.newerTie);
      if (at < 0 || /\.handover-gone/.test(ref)) {
        if (at >= 0) state.list.splice(at, 1);
        throw new ApiError("gone");
      }
      const [gone] = state.list.splice(at, 1);
      const id = `a${at}${question.olderTie.slice(0, 4)}`.padEnd(32, "0");
      if (answer === "no") state.no.set(id, gone!);
      return { answerId: id, undoable: answer === "no" };
    },
    // The lineage and class questions (#3946). A campaign ref ending `.traits` has one of each; `.traits-gone` says an answer was
    // already given meanwhile; `.traits-fail` cannot be saved. Only a game master sees them.
    async traitOffers(ref): Promise<TraitOffer[]> {
      calls.push(`traitOffers:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      return structuredClone((traitState[ref] ??= /\.traits/.test(ref) ? pretendTraitOffers() : []));
    },
    async answerTrait(ref, offer, how, onLook) {
      calls.push(`answerTrait:${ref}:${offer.kind}:${offer.key}:${how}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      onLook?.({ waits: null, progress: null });
      if (/\.traits-fail/.test(ref)) throw new ApiError("server");
      // The bot's own words for an answer that ended badly (`refused`, `not-allowed`, `lost`), as the real client gives them in `note`.
      const word = /\.traits-(refused|notallowed|lost)/.exec(ref)?.[1];
      if (word) {
        const failure = new ApiError(word === "notallowed" ? "not-allowed" : "server");
        failure.note = word === "notallowed" ? "not-allowed" : word;
        throw failure;
      }
      const list = (traitState[ref] ??= pretendTraitOffers());
      const at = list.findIndex((o) => o.entity === offer.entity && o.kind === offer.kind && o.key === offer.key);
      if (at < 0 || /\.traits-gone/.test(ref)) {
        if (at >= 0) list.splice(at, 1);
        throw new ApiError("gone");
      }
      list.splice(at, 1);
      return how === "keep" ? { batch: 700 + at } : {};
    },
    // The 🤫 Known or secret? questions (#4598): the DM's own. A keep or a make takes the question off the list; a make's
    // Undo (by its batch, 41 here) puts nothing back, since the mock keeps no change to undo.
    async secretQuestions(ref): Promise<SecretQuestion[]> {
      calls.push(`secretQuestions:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      return structuredClone((secretState[ref] ??= pretendSecretQuestions()));
    },
    async answerSecret(ref, change) {
      calls.push(`answerSecret:${ref}:${change.action}:${change.action === "undo" ? change.batch : change.question}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      if (change.action === "undo") return { batch: null };
      const list = (secretState[ref] ??= pretendSecretQuestions());
      const at = list.findIndex((q) => q.id === change.question);
      if (at < 0) throw new ApiError("gone");
      list.splice(at, 1);
      return { batch: change.action === "make" ? 41 : null };
    },
    // The join question (#4778 part b): two messages, one name and two names. A "party" answer carries its change number (61) and
    // what the party gave (3); the group with no things to give carries none. A second answer to a group is "gone".
    async lookAlikes(ref) {
      calls.push(`lookAlikes:${ref}`);
      await reachable();
      signedIn();
      if (ref.includes("player")) throw new ApiError("not-found");
      const groups = lookAlikesOf(ref);
      return { groups: structuredClone(groups), count: groups.length };
    },
    async mergeLookAlikes(ref, body, onLook) {
      calls.push(`mergeLookAlikes:${ref}:${JSON.stringify(body)}`);
      await reachable();
      signedIn();
      if (ref.includes("player")) throw new ApiError("not-found");
      const now = Math.floor(Date.now() / 1000);
      onLook?.({ stage: "working", startedAt: now - 2, updatedAt: now - 1, serverNow: now, state: "running" });
      const groups = lookAlikesOf(ref);
      const at = groups.findIndex((g) => g.some((n) => n.id === body.keep));
      if (at < 0) throw new ApiError("gone");
      lookAlikeGroups.set(ref, groups.filter((_, i) => i !== at));
      mergedLookAlikes.set(21, { ref, group: groups[at]! });
      return { batch: 21, secret: null };
    },
    async lookAlikesApart(ref, ids) {
      calls.push(`lookAlikesApart:${ref}:${ids.join(",")}`);
      await reachable();
      signedIn();
      const groups = lookAlikesOf(ref);
      lookAlikeGroups.set(ref, groups.filter((g) => !g.some((n) => ids.includes(n.id))));
    },
    async undoLookAlikes(ref, batch) {
      calls.push(`undoLookAlikes:${ref}:${batch}`);
      await reachable();
      signedIn();
      const merged = mergedLookAlikes.get(batch);
      if (!merged) throw new ApiError("undo-late");
      mergedLookAlikes.delete(batch);
      lookAlikeGroups.set(ref, [...lookAlikesOf(ref), merged.group]);
    },
    async heardQuestions(ref): Promise<HeardQuestions> {
      calls.push(`heardQuestions:${ref}`);
      await reachable();
      signedIn();
      const questions = HEARD_WAITING.filter((q) => !heardDone.has(q.id)).map((q) => structuredClone(q));
      return { total: questions.length, questions };
    },
    async heardPick(ref, question, index): Promise<{ code: string | null }> {
      calls.push(`heardPick:${ref}:${question}:${index}`);
      await reachable();
      signedIn();
      heardDone.add(question);
      return { code: "fixed" };
    },
    async heardType(ref, question, name): Promise<{ code: string | null }> {
      calls.push(`heardType:${ref}:${question}:${name}`);
      await reachable();
      signedIn();
      // Refusals by the words of core's check; a name the campaign already has is refused as already there (#4865).
      const refuse = (kind: "typed-problem" | "typed-refused", reason?: string): never => {
        const err = new ApiError(kind);
        if (reason !== undefined) err.reason = reason;
        throw err;
      };
      if (name.trim() === "") refuse("typed-problem", "empty");
      if (name.includes("|")) refuse("typed-problem", "bar");
      if (name.length > 60) refuse("typed-problem", "too long");
      if (name.trim().split(/\s+/).length > 8) refuse("typed-problem", "too many words");
      if (name === "Wren") refuse("typed-refused");
      heardDone.add(question);
      return { code: "fixed-new" };
    },
    async heardKeep(ref, question): Promise<{ code: string | null }> {
      calls.push(`heardKeep:${ref}:${question}`);
      await reachable();
      signedIn();
      heardDone.add(question);
      return { code: "kept" };
    },
    async joinQuestions(ref): Promise<{ group: string; answer: "waiting" | "everyone"; names: string[] }[]> {
      calls.push(`joinQuestions:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      return structuredClone(joinState[ref] ??= pretendJoinGroups());
    },
    async joinChoices(ref, group): Promise<JoinChoices> {
      calls.push(`joinChoices:${ref}:${group}`);
      await reachable();
      signedIn();
      return {
        madeAt: 1_800_000_000,
        choices: {
          members: [{ id: "n1234567", name: "Mira" }],
          sessions: [{ at: 1000, number: 3, counts: { n1234567: 14 } }],
          threads: [{ id: "t1", name: "The Ashen Road", counts: { n1234567: 9 } }],
          sessionsInAll: 2,
          threadsInAll: 1,
          nobody: false,
        },
      };
    },
    async askJoinChoices(ref, group): Promise<void> {
      calls.push(`askJoinChoices:${ref}:${group}`);
      await reachable();
      signedIn();
    },
    async joinChoose(ref, group, pick): Promise<JoinChoose> {
      calls.push(`joinChoose:${ref}:${group}:${JSON.stringify(pick)}`);
      await reachable();
      signedIn();
      return { chose: [{ id: "n1234567", count: 14 }], choseMore: 0, first: true, batch: 9 };
    },
    async answerJoin(ref, change) {
      calls.push(`answerJoin:${ref}:${change.action}:${change.action === "undo" ? change.batch : change.group}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      if (change.action === "undo") return { batch: null, given: null };
      const list = (joinState[ref] ??= pretendJoinGroups());
      const at = list.findIndex((g) => g.group === change.group);
      if (at < 0 || (change.action === "everyone" && list[at]!.answer === "everyone")) throw new ApiError("gone");
      if (change.action === "everyone") {
        list[at] = { ...list[at]!, answer: "everyone" };
        return { batch: null, given: null };
      }
      const [done] = list.splice(at, 1);
      return done!.names.length === 2 ? { batch: null, given: null } : { batch: 61, given: 3 };
    },
    // The "Still in the party?" questions (#4895): DM only. A "left" answer gives its batch, for the Undo through answerJoin's undo.
    async revealQuestions(ref): Promise<RevealProposal[]> {
      calls.push(`revealQuestions:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      return structuredClone((revealState[ref] ??= pretendReveals()));
    },
    async answerReveal(ref, change): Promise<{ batch: number | null }> {
      calls.push(`answerReveal:${ref}:${change.id}:${change.answer}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const list = (revealState[ref] ??= pretendReveals());
      const at = list.findIndex((p) => p.id === change.id);
      if (at < 0) throw new ApiError("gone");
      list.splice(at, 1);
      // "rv-known" was already known for sure: a keep changes nothing and has no batch to undo.
      if (change.answer === "keep" && change.id !== "rv-known") return { batch: 81 };
      return { batch: null };
    },
    async leaveQuestions(ref): Promise<LeaveGroup[]> {
      calls.push(`leaveQuestions:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      return structuredClone((leaveState[ref] ??= pretendLeaveGroups()));
    },
    async continuityHits(ref): Promise<ContinuityHits> {
      calls.push(`continuityHits:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const hits = continuityOf(ref);
      return { total: hits.length, hits: hits.slice(0, 50) };
    },
    async askContinuity(ref): Promise<{ count: number }> {
      calls.push(`askContinuity:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      return { count: continuityOf(ref).length };
    },
    async answerContinuity(ref, change): Promise<void> {
      calls.push(`answerContinuity:${ref}:${change.claim}:${change.choice}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const hits = continuityOf(ref);
      const at = hits.findIndex((h) => h.id === change.claim);
      if (at < 0) throw new ApiError("gone");
      // Story changed and Wasn't real both settle the heads-up; the page then reads the list again.
      hits.splice(at, 1);
    },
    async deedQuestions(ref): Promise<DeedQuestions> {
      calls.push(`deedQuestions:${ref}`);
      await reachable();
      signedIn();
      // The door answers only the DM of the campaign, with nothing to anyone else (#3591).
      if (webView(ref) !== "dm") return { total: 0, deeds: [] };
      const open = deedsOf(ref).deeds.filter((d) => !d.done).map(({ done: _done, ...d }) => d);
      return { total: open.length, deeds: open.slice(0, 50) };
    },
    async answerDeed(ref, change): Promise<{ batch: number | null }> {
      calls.push(`answerDeed:${ref}:${"undo" in change ? `undo:${change.undo}` : `${change.deed}:${change.answer}`}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const state = deedsOf(ref);
      if ("undo" in change) {
        const id = state.undo.get(change.undo);
        if (id === undefined) throw new ApiError("undo-late");
        state.undo.delete(change.undo);
        const deed = state.deeds.find((d) => d.id === id);
        if (deed) deed.done = false;
        return { batch: null };
      }
      const deed = state.deeds.find((d) => d.id === change.deed);
      if (!deed || deed.done) throw new ApiError("gone");
      deed.done = true;
      if (change.answer === "not") return { batch: null };
      const batch = ++state.batch;
      state.undo.set(batch, deed.id);
      return { batch };
    },
    async answerLeave(ref, change): Promise<{ batch: number | null }> {
      calls.push(`answerLeave:${ref}:${change.character}:${change.answer}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const list = (leaveState[ref] ??= pretendLeaveGroups());
      const group = list.find((g) => g.characters.some((c) => c.id === change.character));
      if (!group) throw new ApiError("gone");
      group.characters = group.characters.filter((c) => c.id !== change.character);
      const left = change.answer === "left";
      return { batch: left ? 71 : null };
    },
    // The party record (#4778 a2): DM only. A leave of someone not in the party is `not-in-party`; a return of someone in it is `already-back`.
    async partyRecord(ref) {
      calls.push(`partyRecord:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      return structuredClone(partyState);
    },
    async partyLeave(ref, character, why) {
      calls.push(`partyLeave:${ref}:${character}:${why}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const c = partyState.find((p) => p.id === character);
      if (!c) throw new ApiError("not-a-pc");
      if (!c.inParty) throw new ApiError("not-in-party");
      partyBatches.set(++lastPartyBatch, structuredClone(partyState));
      const open = c.spans[c.spans.length - 1];
      if (open) Object.assign(open, { to: 1710000000, ended: why });
      c.inParty = false;
      return { batch: lastPartyBatch };
    },
    async partyBack(ref, character) {
      calls.push(`partyBack:${ref}:${character}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const c = partyState.find((p) => p.id === character);
      if (!c) throw new ApiError("not-a-pc");
      if (c.inParty) throw new ApiError("already-back");
      // Ash is asked what she knows (join); Wren's return asks nothing (none). Either way Undo is offered (core's card).
      const asked = c.name === "Ash" ? ("join" as const) : ("none" as const);
      partyBatches.set(++lastPartyBatch, structuredClone(partyState));
      c.inParty = true;
      c.spans.push({ from: 1711000000, to: null, ended: null, session: null });
      return { batch: lastPartyBatch, asked };
    },
    // "Catch up" (#4793): DM only. An entry with nothing behind gives no choices; a member who is no longer behind is `nothing-left`.
    async catchUpChoices(ref, entry) {
      calls.push(`catchUpChoices:${ref}:${entry}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      return { choices: structuredClone(catchUpState[entry] ?? []), more: catchUpMore[entry] ?? 0 };
    },
    async catchUp(ref, member, entry) {
      calls.push(`catchUp:${ref}:${member}:${entry}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const list = catchUpState[entry] ?? [];
      const choice = list.find((c) => c.id === member);
      if (!choice) throw new ApiError("nothing-left");
      const p = partyState.find((x) => x.id === member);
      if (p && !p.inParty) throw new ApiError("not-in-party");
      catchUpState[entry] = list.filter((c) => c.id !== member);
      const batch = ++lastPartyBatch;
      catchUpBatches.set(batch, { entry, choice: { ...choice } });
      return { batch, told: choice.count };
    },
    async partyUndo(ref, batch) {
      calls.push(`partyUndo:${ref}:${batch}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      const caught = catchUpBatches.get(batch);
      if (caught) {
        catchUpBatches.delete(batch);
        catchUpState[caught.entry] = [...(catchUpState[caught.entry] ?? []), caught.choice];
        return;
      }
      const before = partyBatches.get(batch);
      if (!before) throw new ApiError("undo-late");
      partyBatches.delete(batch);
      partyState = before;
    },
    async nameSources(ref): Promise<NameSource[]> {
      calls.push(`nameSources:${ref}`);
      await reachable();
      signedIn();
      return MOCK_NAME_SOURCES;
    },
    // The graph clean-up page (#3740, #3762): the DM's view only. The data is in its own file, loaded on demand.
    async cleanupPlaces(ref, id) {
      calls.push(`cleanupPlaces:${ref}:${id}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-found");
      // One pretend window for the people the clean-up lists (ids e1..e6), none for any other id.
      if (!/^e[1-6]$/.test(id)) throw new ApiError("not-found");
      // e3: read from an upload (no sentence kept); e2: typed by the DM and nothing else (#4557). Every other id keeps its one window.
      const window = [{ session: 2, available: true, lines: [{ speaker: "Mira", at: 1_800_000_000, text: "They talked about it by the fire." }] }];
      if (id === "e3") return { places: [], morePlaces: 0, origins: [{ kind: "upload" as const, label: "Harrow notes", at: 1_731_628_800 }] };
      if (id === "e2") return { places: [], morePlaces: 0, origins: [{ kind: "yours" as const }] };
      return { places: window, morePlaces: 0 };
    },
    async graphCleanup(ref): Promise<CleanupView> {
      calls.push(`graphCleanup:${ref}`);
      await reachable();
      signedIn();
      if (webView(ref) !== "dm") throw new ApiError("not-allowed");
      return (await import("./mock-cleanup")).pretendCleanup(ref.split(".").pop() ?? "cleanup");
    },
    async allNames(ref, query: NamesQuery): Promise<NamesPage> {
      calls.push(
        `allNames:${ref}:q=${query.q}:kind=${query.kind}:sort=${query.sort}:page=${query.page}` +
          (query.size === undefined ? "" : `:size=${query.size}`) +
          (query.sources?.length ? `:sources=${query.sources.join(",")}` : ""),
      );
      await reachable();
      signedIn();
      const view = namesView(ref);
      if (view === "none") throw new ApiError("not-found");
      const withUnnamed = view === "dm" && query.unnamed === true && /\.not-named$/.test(ref);
      const visible = [...(withUnnamed ? unnamedPeople : []), ...memory].filter((n) => view === "dm" || !n.secret);
      const kinds: NameKind[] = [{ key: "not_named", label: "Not named yet" }, ...NAME_KINDS].map((k) => ({ ...k, count: visible.filter((n) => n.kind === k.key).length })).filter((k) => k.count > 0);
      const needle = query.q.trim().toLowerCase();
      const found = visible
        .filter((n) => query.kind === "" || query.kind.split(",").includes(n.kind))
        .filter((n) => !query.sources?.length || mockSourcesOf(n.id).some((s) => query.sources!.includes(s)))
        .filter((n) => needle === "" || [n.name, ...n.others].some((x) => x.toLowerCase().includes(needle)));
      const sorted = [...found].sort((a, b) => (query.sort === "name" ? a.name.localeCompare(b.name) : Number(b.id.slice(1)) - Number(a.id.slice(1))));
      const pageSize = query.size ?? 50;
      if (![20, 50, 200, 500].includes(pageSize)) throw new ApiError("bad-page");
      const pages = Math.max(1, Math.ceil(sorted.length / pageSize));
      if (query.page < 1 || query.page > pages) throw new ApiError("bad-page");
      return {
        campaign: "The Brynwater Crossing",
        canEdit: view === "dm",
        // A DM's rows carry the main name's id and how it is said (#2317); a manager's do not.
        names: sorted
          .slice((query.page - 1) * pageSize, query.page * pageSize)
          .map((n) => ({ ...n, others: [...n.others], ...factsOf(n), ...(view === "dm" ? { aliasId: `al-${n.id}`, saidAs: memorySaid.get(n.id) ?? null, playersText: playersLines.get(n.id) ?? null, ...(cardSummaries[n.name] ?? {}) } : {}) })),
        kinds,
        total: sorted.length,
        page: query.page,
        pages,
        pageSize,
      };
    },
    async smartNames(ref, words): Promise<SmartNamesAnswer> {
      calls.push(`smartNames:${ref}`); // (never the words: they are the DM's own typing)
      await reachable();
      signedIn();
      const view = namesView(ref);
      if (view !== "dm") throw new ApiError("not-found");
      if (/\.smart-off$/.test(ref)) throw new ApiError("not-available");
      const wanted = meaningTokens(words);
      const scored = memory
        .map((n) => {
          const have = meaningTokens([n.name, ...n.others, MEANINGS[n.name] ?? ""].join(" "));
          return { n, score: [...wanted].filter((w) => have.has(w)).length };
        })
        .filter((x) => x.score > 0)
        .sort((a, b) => b.score - a.score || a.n.name.localeCompare(b.n.name));
      const names = scored.slice(0, 50).map(({ n }) => ({ ...n, others: [...n.others], aliasId: `al-${n.id}`, saidAs: memorySaid.get(n.id) ?? null }));
      // `.smart-capped`: a campaign with more notes than the search reads, so only the newest were searched.
      return /\.smart-capped$/.test(ref) ? { names, capped: true } : { names };
    },
    async changeName(ref, id, change: NameChange): Promise<NameChanged> {
      calls.push(`changeName:${ref}:${id}:${JSON.stringify(change)}`);
      await reachable();
      signedIn();
      if (namesView(ref) !== "dm") throw new ApiError("not-allowed");
      if (change.action === "remove" && unnamedPeople.some((u) => u.id === id)) {
        // A person the story never named, not worth keeping (owner request): removed like any name.
        unnamedPeople.splice(unnamedPeople.findIndex((u) => u.id === id), 1);
        return { removed: true };
      }
      const row = memory.find((n) => n.id === id);
      if (!row) throw new ApiError("not-found");
      if (change.action === "told-add" || change.action === "told-remove") {
        // Tell one character a secret other name is this entry, or take it back (#3542); repeating either is done.
        if (/\.told-fails\b/.test(ref)) throw new ApiError("bad-target");
        const secret = toldRows.find((x) => x.id === change.alias && x.entryId === id);
        if (!secret) throw new ApiError("not-found");
        const [from, to] = change.action === "told-add" ? [secret.holders, secret.told] : [secret.told, secret.holders];
        const at = from.findIndex((x) => x.id === change.character);
        if (at >= 0) to.push(...from.splice(at, 1));
        else if (!to.some((x) => x.id === change.character)) throw new ApiError("bad-target");
        return { ...row, others: [...row.others] };
      }
      if (change.action === "map-culture" || change.action === "map-population") {
        // A culture or who lives here (#4412): one row per lineage (or named culture); null clears the layer; "other" makes a named culture.
        if (row.kind !== "place") throw new ApiError("bad-target");
        const layer = change.action === "map-culture" ? "culture" : "population";
        const mine = worldRows.get(id) ?? [];
        if (change.value === null) {
          worldRows.set(id, mine.filter((r) => r.layer !== layer));
          return { ...row, others: [...row.others] };
        }
        // A named culture is stored with an empty value and its id (as the store does); "Something else" reuses a name already kept.
        let cultureId: string | null = null;
        let culture: string | null = null;
        let value = change.value;
        if (change.value === "other") {
          const words = (change.words ?? "").trim();
          if (!words) throw new ApiError("bad-target");
          const existing = cultureList.find((c) => c.name.toLowerCase() === words.toLowerCase());
          const made = existing ?? { id: `culture-${cultureList.length + 1}`, name: words };
          if (!existing) cultureList.push(made);
          cultureId = made.id;
          culture = made.name;
          value = "";
        } else {
          const named = cultureList.find((c) => c.id === change.value);
          if (named) {
            cultureId = named.id;
            culture = named.name;
            value = "";
          }
        }
        const rest = mine.filter((r) => !(r.layer === layer && (cultureId !== null ? r.cultureId === cultureId : r.value === value)));
        rest.push({ layer, value: value ?? "", words: "", group: null, groupName: null, how: change.how ?? "", part: "", read: false, source: "dm", shown: false, cultureId, culture });
        worldRows.set(id, rest);
        return { ...row, others: [...row.others] };
      }
      if (change.action === "map-terrain" || change.action === "map-climate" || change.action === "map-control" || change.action === "map-show") {
        // A place's land, climate and ruler (#4287): the same rules as the store: climate only on a region or bigger, a group must exist.
        if (row.kind !== "place") throw new ApiError("bad-target");
        const mine = worldRows.get(id) ?? [];
        if (change.action === "map-show") {
          worldRows.set(id, mine.map((r) => ({ ...r, shown: change.shown })));
          return { ...row, others: [...row.others] };
        }
        const layer = change.action === "map-terrain" ? "terrain" : change.action === "map-climate" ? "climate" : "control";
        if (layer === "climate" && !["plane", "world", "region", null].includes(worldLevel(row.name))) throw new ApiError("bad-target");
        const rest = mine.filter((r) => r.layer !== layer);
        const value = change.action === "map-control" ? change.group : change.value;
        if (value !== null) {
          const group = change.action === "map-control" ? worldGroups.find((g) => g.id === change.group) : undefined;
          if (change.action === "map-control" && !group) throw new ApiError("bad-target");
          rest.push({ layer, value: change.action === "map-control" ? "" : (value as string), words: "", group: group?.id ?? null, groupName: group?.name ?? null, how: change.action === "map-control" ? change.how : change.how, part: "", read: false, source: "dm", shown: false });
        }
        worldRows.set(id, rest);
        return { ...row, others: [...row.others] };
      }
      if (change.action === "place-size" || change.action === "place-form" || change.action === "place-setting") {
        // A place's size, kind and setting (#4173): only a place has them, and a setting is a region or bigger.
        if (row.kind !== "place") throw new ApiError("bad-target");
        const f = { ...factsOf(row) } as { placeLevel?: string | null };
        const was = placeFacts.get(id) ?? { level: (f.placeLevel ?? null) as string | null, levelFrom: (row.name === "Saltmarsh" ? "read" : null) as "read" | "dm" | null, form: null as "water" | "route" | null, formFrom: null as "read" | "dm" | null, setting: false };
        if (change.action === "place-size") placeFacts.set(id, { ...was, level: change.size, levelFrom: change.size === null ? null : "dm" });
        else if (change.action === "place-form") placeFacts.set(id, { ...was, form: change.form, formFrom: change.form === null ? null : "dm" });
        else {
          if (change.setting && !["plane", "world", "region"].includes(was.level ?? "")) throw new ApiError("bad-target");
          for (const [other, value] of placeFacts) if (change.setting && value.setting) placeFacts.set(other, { ...value, setting: false });
          placeFacts.set(id, { ...was, setting: change.setting });
        }
        return { ...row, others: [...row.others] };
      }
      if (change.action === "players-line") {
        // The line the players are told (#3568): a blank clears it; over 120 letters is refused, never cut.
        const line = change.line.split(/\s+/).filter(Boolean).join(" ");
        if (line.includes("[fail]")) throw new ApiError("server"); // (a line with this in it is how a test makes the save fail)
        if (line.length > 120) throw new ApiError("ticket-too-long");
        if (line === "") playersLines.delete(id);
        else playersLines.set(id, line);
        return { ...row, others: [...row.others] };
      }
      const taken = (text: string): boolean =>
        memory.some((n) => n.id !== id && [n.name, ...n.others].some((x) => x.toLowerCase() === text.trim().toLowerCase()));
      switch (change.action) {
        case "spell": {
          const next = change.name.trim();
          if (next === "") throw new ApiError("bad-name");
          if (next.length > NAME_LIMIT) throw new ApiError("ticket-too-long");
          if (taken(next)) throw new ApiError("name-exists");
          row.name = next;
          break;
        }
        case "kind":
          if (!NAME_KINDS.some((k) => k.key === change.kind)) throw new ApiError("bad-kind");
          if (change.player !== undefined) {
            // The bot's two refusals: not an ID (or not for a player character), and an ID nobody in the server has.
            if (change.kind !== "player_character" || !/^[1-9][0-9]{14,18}$/.test(change.player)) throw new ApiError("bad-player");
            if (change.confirmed !== true) throw new ApiError("bad-player"); // nothing links without the confirmation
            if (change.player.endsWith("0000")) throw new ApiError("unknown-id");
            if (change.player.endsWith("9999")) throw new ApiError("bot-player");
          }
          row.kind = change.kind;
          if (change.kind !== "npc") row.npcId = null;
          break;
        case "add-other": {
          const other = change.other.trim();
          if (other === "") throw new ApiError("bad-name");
          if (taken(other) || row.others.includes(other)) throw new ApiError("name-exists");
          row.others.push(other);
          break;
        }
        case "remove-other":
          row.others = row.others.filter((o) => o !== change.other);
          break;
        case "hide":
          row.hidden = change.hidden;
          break;
        case "secret":
          break; // a single other name's switch: the pretend memory keeps none
        case "merge": {
          const into = memory.find((n) => n.id === change.into);
          if (!into || into.id === id) throw new ApiError("not-found");
          into.others.push(row.name, ...row.others.filter((o) => !into.others.includes(o)));
          memory.splice(memory.indexOf(row), 1);
          return { ...into, others: [...into.others] };
        }
        case "merge-many": {
          // The queue action of #2427: every other name goes into this one, in one change.
          const others = [...new Set(change.others)].map((other) => memory.find((n) => n.id === other));
          if (others.length === 0 || others.some((o) => !o)) throw new ApiError("not-found");
          if (change.others.includes(id)) throw new ApiError("bad-target");
          for (const other of others as NameRow[]) {
            row.others.push(other.name, ...other.others.filter((o) => !row.others.includes(o)));
            memory.splice(memory.indexOf(other), 1);
          }
          return { ...row, others: [...row.others] };
        }
        case "remove":
          memory.splice(memory.indexOf(row), 1);
          return { removed: true };
      }
      return { ...row, others: [...row.others] };
    },
    async campaignKindOffers(ref) {
      calls.push(`campaignKindOffers:${ref}`);
      await reachable();
      signedIn();
      if (namesView(ref) !== "dm") throw new ApiError("not-allowed"); // a player is never sent the words
      return kindOfferRows.map((x) => ({ ...x }));
    },
    async liftKindOffer(ref, words) {
      calls.push(`liftKindOffer:${ref}:${words}`);
      await reachable();
      signedIn();
      if (namesView(ref) !== "dm") throw new ApiError("not-allowed");
      if (/\.lift-fails$/.test(ref)) throw new ApiError("server");
      const at = kindOfferRows.findIndex((x) => x.words === words);
      if (at < 0) throw new ApiError("not-found");
      kindOfferRows.splice(at, 1);
    },
    async placeSpellings(ref) {
      calls.push(`placeSpellings:${ref}`);
      await reachable();
      signedIn();
      if (namesView(ref) !== "dm") throw new ApiError("not-allowed"); // a player never sees a proposed name
      return spellingQuestions.map((x) => ({ ...x }));
    },
    async answerPlaceSpelling(ref, spelling, yes) {
      const id = spelling.id;
      calls.push(`answerPlaceSpelling:${ref}:${id}:${yes}`);
      await reachable();
      signedIn();
      if (namesView(ref) !== "dm") throw new ApiError("not-allowed");
      if (/\.spelling-fails\b/.test(ref)) throw new ApiError("server");
      const at = spellingQuestions.findIndex((x) => x.id === id);
      if (at < 0) throw new ApiError("gone");
      const [asked] = spellingQuestions.splice(at, 1);
      if (yes && asked) {
        const row = memory.find((n) => n.name === asked.place);
        if (row) row.others = [...row.others, asked.spelling];
      }
    },
    async toldPanel(ref) {
      calls.push(`toldPanel:${ref}`);
      await reachable();
      signedIn();
      if (namesView(ref) !== "dm") throw new ApiError("not-allowed");
      return toldRows.map((x) => ({ ...x, holders: x.holders.map((h) => ({ ...h })), told: x.told.map((t) => ({ ...t })) }));
    },
    async nameThem(ref, id, step: NameThemStep): Promise<NameThemResult> {
      calls.push(`nameThem:${ref}:${id}:${JSON.stringify(step)}`);
      await reachable();
      signedIn();
      if (namesView(ref) !== "dm") throw new ApiError("not-allowed");
      if (/\.timed-out\b/.test(ref)) throw new ApiError("still-waiting");
      if (step.action === "kind") {
        // Who an ID is: the pretend bot's answers, by how the ID ends.
        if (!/^[1-9][0-9]{14,18}$/.test(step.player)) throw new ApiError("bad-player");
        if (step.player.endsWith("0000")) throw new ApiError("unknown-id");
        if (step.player.endsWith("9999")) throw new ApiError("bot-player");
        if (step.player.endsWith("1111")) throw new ApiError("lookup-failed");
        return { state: "player", name: "SomeUser", inServer: !step.player.endsWith("5555") };
      }
      const answer = `ans${nameSteps.size + 1}`;
      if (step.action === "name-undo") {
        const done = nameSteps.get(step.answer);
        if (!done) throw new ApiError("gone");
        nameSteps.delete(step.answer);
        if (done.named) memory.splice(memory.indexOf(done.named), 1);
        if (done.joined) done.joined.into.others = done.joined.others;
        unnamedPeople.push(done.unnamed);
        return { state: "done", row: null, undo: null, answer: step.answer };
      }
      const person = unnamedPeople.find((n) => n.id === id);
      if (!person) throw new ApiError("gone");
      if (/\.ambiguous\b/.test(ref)) throw new ApiError("ambiguous");
      if (step.action === "name-join") {
        const into = memory.find((n) => n.id === step.into);
        if (!into) throw new ApiError("not-found");
        nameSteps.set(answer, { unnamed: person, joined: { into, others: [...into.others] } });
        unnamedPeople.splice(unnamedPeople.indexOf(person), 1);
        return { state: "done", row: { ...into, others: [...into.others] }, undo: answer, answer };
      }
      const next = step.name.trim();
      if (next === "") throw new ApiError("bad-name");
      if (next.length > NAME_LIMIT) throw new ApiError("ticket-too-long");
      const known = memory.find((n) => [n.name, ...n.others].some((x) => x.toLowerCase() === next.toLowerCase()));
      if (known) return { state: "question", other: { id: known.id, name: known.name } };
      const named: NameRow = { id: person.id, name: next, kind: "npc", others: [], secret: false, npcId: person.id };
      memory.push(named);
      nameSteps.set(answer, { unnamed: person, named });
      unnamedPeople.splice(unnamedPeople.indexOf(person), 1);
      return { state: "done", row: { ...named }, undo: answer, answer };
    },
    async transcriptCampaigns() {
      calls.push("transcriptCampaigns");
      await reachable();
      signedIn();
      return [
        {
          ref: "200000000000000001.cmp1",
          name: "The Brynwater Crossing",
          serverName: "Thursday Table",
          sessions: 2,
          keepDays: 90,
        },
      ];
    },
    async transcriptSessions(campaignRef) {
      calls.push(`transcriptSessions:${campaignRef}`);
      await reachable();
      signedIn();
      if (campaignRef !== "200000000000000001.cmp1") throw new ApiError("not-found");
      return {
        name: "The Brynwater Crossing",
        keepDays: 90,
        sessions: [
          {
            number: 3,
            startedAt: 1_792_000_000,
            endedAt: 1_792_003_600,
            lines: 0,
            transcriptsDeletedAt: 1_792_500_000,
          },
          { number: 2, startedAt: 1_791_000_000, endedAt: 1_791_007_200, lines: 3 },
          { number: 1, startedAt: 1_790_000_000, endedAt: 1_790_003_600, lines: 2 },
        ],
      };
    },
    async transcript(campaignRef, number, version) {
      calls.push(`transcript:${campaignRef}:${number}:${version}`);
      await reachable();
      signedIn();
      if (campaignRef !== "200000000000000001.cmp1" || ![1, 2, 3].includes(number))
        throw new ApiError("not-found");
      if (number === 3)
        return {
          number,
          version,
          fileName: "",
          notes: [],
          lines: [],
          next: null,
          transcriptsDeletedAt: 1_792_500_000,
        };
      return mockTranscript(number, version, putBackNow);
    },
    async transcriptStretch(campaignRef, number, skip) {
      calls.push(`transcriptStretch:${campaignRef}:${number}:${skip.speaker}:${skip.fromMs}:${skip.toMs}`);
      await reachable();
      signedIn();
      if (number !== 2 || skip.speaker !== MOCK_SKIP.speaker) throw new ApiError("not-found");
      // (a line with markup in it: it must be shown as text, never as HTML)
      return [
        { when: "0:01:02", who: "Mia", text: "did you see the match" },
        { when: "0:01:05", who: "Ash", text: "<b>no</b> I missed it" },
        { when: "0:01:09", who: "Mia", text: "unreal" },
      ];
    },
    // (a campaign address ending `.player` is a player's: the API refuses them both, as it refuses anyone who isn't a DM)
    async transcriptPutBack(campaignRef, number, skip) {
      calls.push(`transcriptPutBack:${campaignRef}:${number}:${skip.speaker}:${skip.fromMs}:${skip.toMs}`);
      await reachable();
      signedIn();
      if (campaignRef.endsWith(".player")) throw new ApiError("not-allowed");
      const was = putBackNow;
      putBackNow = true;
      return was ? 0 : 3;
    },
    async transcriptLeaveOut(campaignRef, number, skip) {
      calls.push(`transcriptLeaveOut:${campaignRef}:${number}:${skip.speaker}:${skip.fromMs}:${skip.toMs}`);
      await reachable();
      signedIn();
      if (campaignRef.endsWith(".player")) throw new ApiError("not-allowed");
      const was = putBackNow;
      putBackNow = false;
      return was ? 3 : 0;
    },
    async transcriptFile(campaignRef, number, version) {
      calls.push(`transcriptFile:${campaignRef}:${number}:${version}`);
      await reachable();
      signedIn();
      const view = mockTranscript(number, version);
      return new Blob([[...view.notes, "", ...view.lines].join("\n") + "\n"], {
        type: "text/plain",
      });
    },
    // The pretend script of a session (#3244): session 1 has one, the rest have none; a ref ending `.player`
    // is a player's, who may not save it.
    // Making a script from the website (#3899). A campaign ending `.script-plan` is on a plan without scripts, `.script-off` has
    // them switched off, `.script-fail` fails the job; session 1 already has its script, and a made one is kept for the session.
    async scriptOffer(campaignRef, number): Promise<ScriptOffer> {
      calls.push(`scriptOffer:${campaignRef}:${number}`);
      await reachable();
      signedIn();
      if (campaignRef.endsWith(".player")) throw new ApiError("not-allowed");
      if (number === 1 || madeScripts.has(`${campaignRef}:${number}`)) return { state: "exists", cost: null, allowed: true, why: null };
      if (/\.script-plan$/.test(campaignRef)) return { state: "none", cost: null, allowed: false, why: "plan" };
      if (/\.script-off$/.test(campaignRef)) return { state: "none", cost: null, allowed: false, why: "off" };
      return { state: "none", cost: "This will take about 3 AI calls. About 40 AI credits for the script.", allowed: true, why: null };
    },
    async makeScript(campaignRef, number, onLook): Promise<void> {
      calls.push(`makeScript:${campaignRef}:${number}`);
      await reachable();
      signedIn();
      if (campaignRef.endsWith(".player")) throw new ApiError("not-allowed");
      if (/\.script-plan$/.test(campaignRef)) throw new ApiError("plan-needed");
      if (/\.script-off$/.test(campaignRef)) throw new ApiError("script-off");
      if (number === 1 || madeScripts.has(`${campaignRef}:${number}`)) throw new ApiError("script-already");
      for (let i = 1; i <= 2; i++) {
        onLook?.({ stage: "script_writing", done: i, total: 3, unit: "parts", startedAt: 100, updatedAt: 100 + i, serverNow: 102, state: "running" });
        await new Promise((r) => setTimeout(r, 600));
      }
      if (/\.script-fail$/.test(campaignRef)) throw new ApiError("server");
      madeScripts.add(`${campaignRef}:${number}`);
    },
    async transcriptScript(campaignRef, number) {
      calls.push(`transcriptScript:${campaignRef}:${number}`);
      await reachable();
      signedIn();
      if (campaignRef.endsWith(".player")) throw new ApiError("not-allowed");
      if (number !== 1 && !madeScripts.has(`${campaignRef}:${number}`)) throw new ApiError("no-script");
      return new Blob(
        ["The Silver Lock, session 1: the script\n\nMira [Belleros's character] draws her sword.\n"],
        { type: "text/plain" },
      );
    },
    // The pretend Story timeline (#2462): a campaign ending `.tl-empty` has no sessions, `.tl-player`
    // is a player's view (posted recaps only, no address).
    async timeline(campaignRef): Promise<Timeline> {
      calls.push(`timeline:${campaignRef}`);
      await reachable();
      signedIn();
      if (/\.tl-none$/.test(campaignRef)) throw new ApiError("not-found");
      const player = /\.tl-player$/.test(campaignRef);
      const base = {
        ref: campaignRef,
        name: "The Brynwater Crossing",
      };
      if (/\.tl-empty$/.test(campaignRef)) return { ...base, sessions: [] };
      return {
        ...base,
        sessions: [
          {
            number: 1,
            startedAt: 1_790_000_000,
            endedAt: 1_790_010_800,
            recap: { title: "The river crossing", posted: true, ref: player ? null : `${campaignRef}.1790000000` },
            revealed: ["Ferryman Odo", "Hollow Mill"],
          },
          {
            number: 2,
            startedAt: 1_790_600_000,
            endedAt: 1_790_607_200,
            recap: player ? null : { title: "The abbey at dusk", posted: false, ref: `${campaignRef}.1790600000` },
            revealed: [],
          },
          { number: 3, startedAt: 1_791_200_000, endedAt: null, recap: null, revealed: [] },
        ],
      };
    },
    async sharedRules() {
      calls.push("sharedRules");
      await reachable();
      signedIn();
      return [
        {
          ref: "200000000000000001.cmp1",
          name: "The Brynwater Crossing",
          serverName: "Thursday Table",
          publishes: [
            { kind: "house-rules", name: "Brynwater table rules", version: 3, shared: true, hasCode: true },
            { kind: "homebrew", name: "Marsh creatures", version: 1, shared: false, hasCode: false },
          ],
          follows: [
            { kind: "homebrew", name: "Frostmaiden pack", publisher: "The Long Winter", version: 4, updating: true },
            { kind: "house-rules", name: "Old Guard rules", publisher: "Grey Keep", version: 2, updating: false },
          ],
        },
      ];
    },
    async houseRuleCampaigns() {
      calls.push("houseRuleCampaigns");
      await reachable();
      signedIn();
      return [
        {
          ref: "200000000000000001.cmp1",
          name: "The Brynwater Crossing",
          serverName: "Thursday Table",
          rules: 2,
          sets: 1,
        },
      ];
    },
    // The pretend rule sharing (#2783). Ref endings pick a case: `.rs-player` is a player (refused), `.rs-free` a
    // campaign whose plan does not allow sharing, `.rs-norules` one with no rules of its own, `.rs-offline` a bot
    // that never answers, `.rs-failed` one that refuses. The share code that finds a set is "ABCDEFGHJK".
    async ruleUpdate(ref): Promise<{ update: RuleUpdate | null }> {
      calls.push(`ruleUpdate:${ref}`);
      await reachable();
      signedIn();
      // A campaign whose ref ends ".ru-update" (or ".ru-small", with nothing more to list) has a newer version of "Tavern rules"
      // waiting; the rest have none, and a picked one has none any more (#4855).
      if (!/\.ru-(update|small)$/.test(ref) || pickedRules.has(ref)) return { update: null };
      return {
        update: {
          name: "Tavern rules",
          publisher: "The Lantern table",
          from: 2,
          to: 3,
          words: "3 rules and 1 relationship",
          lines: ["Rule 2 now says a short rest is one hour.", "A new rule on torches.", "Rule 5 is gone."],
          more: /\.ru-small$/.test(ref) ? 0 : 2,
        },
      };
    },
    async packUpdates(ref): Promise<PackUpdates> {
      calls.push(`packUpdates:${ref}`);
      await reachable();
      signedIn();
      // A campaign whose ref ends ".pk-updates" follows one pack with a newer version waiting and one DMbot already took (#4872).
      if (!/\.pk-updates$/.test(ref)) return { waiting: [], taken: [] };
      return {
        waiting: [
          { setId: "s1", name: "Lantern Tavern pack", publisher: "The Lantern table", from: 1, to: 2, words: "2 rules", lines: ["Rule 1 now says a torch lasts an hour.", "A new rule on rope."], more: 0 },
        ],
        taken: [
          { setId: "s2", name: "Moor Road pack", publisher: "The Moor table", from: 3, to: 4, words: "1 rule", lines: ["Rule 1 is new."], more: 0 },
        ],
      };
    },
    async packUpdatePick(ref, setId, version, kept): Promise<{ kept: number; left: number; skipped: number; take: number | null }> {
      calls.push(`packUpdatePick:${ref}:${setId}:${version}:${kept.join(",")}`);
      await reachable();
      signedIn();
      return { kept: kept.length, left: 2 - kept.length, skipped: 0, take: 7 };
    },
    async packUpdateUndo(ref, take): Promise<void> {
      calls.push(`packUpdateUndo:${ref}:${take}`);
      await reachable();
      signedIn();
    },
    async packUpdateUndoLast(ref, setId, version): Promise<{ back: number | null }> {
      calls.push(`packUpdateUndoLast:${ref}:${setId}:${version}`);
      await reachable();
      signedIn();
      return { back: 3 };
    },
    async ruleTaken(ref): Promise<{ taken: RuleUpdate | null }> {
      calls.push(`ruleTaken:${ref}`);
      await reachable();
      signedIn();
      // A campaign whose ref ends ".ru-taken" has taken "Tavern rules" version 3, from version 2, and can undo it (#4867).
      if (!/\.ru-taken$/.test(ref)) return { taken: null };
      return {
        taken: {
          name: "Tavern rules",
          publisher: "The Lantern table",
          from: 2,
          to: 3,
          words: "3 rules and 1 relationship",
          lines: ["Rule 2 now says a short rest is one hour.", "A new rule on torches.", "Rule 5 is gone."],
          more: 0,
        },
      };
    },
    async ruleUpdateUndoLast(ref, version): Promise<{ back: number | null }> {
      calls.push(`ruleUpdateUndoLast:${ref}:${version}`);
      await reachable();
      signedIn();
      return { back: 2 };
    },
    async ruleUpdatePick(ref, version, kept): Promise<{ kept: number; left: number; take: number | null }> {
      calls.push(`ruleUpdatePick:${ref}:${version}:${kept.join(",")}`);
      await reachable();
      signedIn();
      pickedRules.add(ref);
      ruleTakes += 1;
      return { kept: kept.length, left: 3 - kept.length, take: ruleTakes };
    },
    async ruleUpdateUndo(ref, take): Promise<void> {
      calls.push(`ruleUpdateUndo:${ref}:${take}`);
      await reachable();
      signedIn();
    },
    async ruleSharing(ref): Promise<RuleSharing> {
      calls.push(`ruleSharing:${ref}`);
      await reachable();
      signedIn();
      if (/\.rs-player$/.test(ref)) throw new ApiError("not-allowed");
      return sharingOf(ref);
    },
    async chooseRuleSharing(ref, choice): Promise<string> {
      calls.push(`chooseRuleSharing:${ref}:${choice.action}${"arg" in choice ? `:${choice.arg}` : ""}`);
      await reachable();
      signedIn();
      if (/\.rs-player$/.test(ref)) throw new ApiError("not-allowed");
      const mine = sharingOf(ref);
      if (choice.action === "publish" && !mine.canShare) throw new ApiError("plan-needed");
      if (choice.action === "publish" && mine.ruleCount === 0) throw new ApiError("no-rules");
      const id = String(++sharingCount).padStart(32, "0");
      sharingChoices.set(id, { ref, choice, looks: 0 });
      return id;
    },
    async ruleDecisions(ref): Promise<RuleDecision[]> {
      calls.push(`ruleDecisions:${ref}`);
      await reachable();
      signedIn();
      if (/\.rs-player$/.test(ref)) throw new ApiError("not-allowed");
      return structuredClone(ruleDecisionsOf(ref));
    },
    async ruleSharingAnswer(ref, answer): Promise<RuleSharingAnswer> {
      calls.push(`ruleSharingAnswer:${ref}:${answer}`);
      await reachable();
      signedIn();
      const asked = sharingChoices.get(answer);
      if (!asked || asked.ref !== ref) throw new ApiError("not-found");
      const base = { action: asked.choice.action, startedAt: 1_800_000_000, updatedAt: 1_800_000_000, serverNow: 1_800_000_005, reason: null, error: "", note: "" };
      if (/\.rs-offline$/.test(ref)) return { ...base, state: "running", stage: "waiting" };
      asked.looks += 1;
      if (asked.looks < 2) return { ...base, state: "running", stage: "sharing" };
      if (/\.rs-failed$/.test(ref))
        return { ...base, state: "failed", stage: "failed", reason: "failed", error: "failed", note: "That code doesn't match a set. Check it and try again." };
      return { ...base, state: "done", stage: "done", note: applySharing(ref, asked.choice) };
    },
    async houseRules(campaignRef) {
      calls.push(`houseRules:${campaignRef}`);
      await reachable();
      signedIn();
      if (campaignRef !== "200000000000000001.cmp1") throw new ApiError("not-found");
      return mockHouseRules();
    },
    async houseRuleEditable(campaignRef) {
      calls.push(`houseRuleEditable:${campaignRef}`);
      await reachable();
      signedIn();
      return !/\.hre-player$/.test(campaignRef);
    },
    async changeHouseRule(campaignRef, change) {
      calls.push(`changeHouseRule:${campaignRef}:${change.action}`);
      await reachable();
      signedIn();
      const id = `hre${houseRuleChanges.size + 1}`;
      houseRuleChanges.set(id, { change, polls: 0 });
      return id;
    },
    async houseRuleChangeAnswer(campaignRef, id) {
      calls.push(`houseRuleChangeAnswer:${campaignRef}:${id}`);
      await reachable();
      signedIn();
      const asked = houseRuleChanges.get(id);
      if (!asked) throw new ApiError("not-found");
      asked.polls += 1;
      const { change } = asked;
      const words = change.action === "remove" ? "" : change.rule;
      const base = {
        action: change.action,
        startedAt: 1_000,
        updatedAt: 1_000 + asked.polls * 1_000,
        serverNow: 1_000 + asked.polls * 1_000,
        reason: null,
      };
      if (asked.polls < 2) {
        return { ...base, state: "running", stage: "saving_rule", result: {} };
      }
      const error = /\bfull\b/.test(words) ? "full" : /\bchanged\b/.test(words) ? "changed" : /\bgone\b/.test(words) ? "gone" : null;
      if (error) return { ...base, state: "failed", stage: "failed", error, result: {} };
      const number = change.action === "add" ? 3 : change.number;
      const result: HouseRuleChangeResult = {
        number,
        version: change.action === "add" ? 1 : change.version + 1,
      };
      if (/\bsetclash\b/.test(words)) result.clashes = [{ other: 1, set: "Red Table" }];
      else if (/\bclash\b/.test(words)) result.clashes = [{ other: 1, set: "" }];
      else if (/\bunchecked\b/.test(words)) result.unchecked = true;
      return { ...base, state: "done", stage: "done", result };
    },
    async houseRulesFile(campaignRef) {
      calls.push(`houseRulesFile:${campaignRef}`);
      await reachable();
      signedIn();
      const rules = mockHouseRules();
      return new Blob(
        [
          [
            `House rules: ${rules.name}`,
            ...[...rules.rules].reverse().map((r) => `${r.number}. ${r.rule}`),
          ].join("\n") + "\n",
        ],
        { type: "text/plain" },
      );
    },
    async improvement() {
      calls.push("improvement");
      await reachable();
      signedIn();
      return improve;
    },
    async setImprovement(on) {
      calls.push(`setImprovement:${on}`);
      await reachable();
      signedIn();
      improve = on;
      return improve;
    },
    async homebrewCampaigns() {
      calls.push("homebrewCampaigns");
      await reachable();
      signedIn();
      return [
        {
          ref: "200000000000000001.cmp1",
          name: "The Brynwater Crossing",
          serverName: "Thursday Table",
          entries: 5,
          packs: 1,
        },
      ];
    },
    async homebrew(campaignRef) {
      calls.push(`homebrew:${campaignRef}`);
      await reachable();
      signedIn();
      if (campaignRef !== "200000000000000001.cmp1") throw new ApiError("not-found");
      return mockHomebrew();
    },
    async homebrewFile(campaignRef) {
      calls.push(`homebrewFile:${campaignRef}`);
      await reachable();
      signedIn();
      const shown = mockHomebrew();
      return new Blob(
        [
          [`Homebrew: ${shown.name}`, ...shown.entries.map((e) => `## ${e.name} (${e.kind})`)].join(
            "\n",
          ) + "\n",
        ],
        { type: "text/plain" },
      );
    },
    async campaignNames(campaignRef) {
      calls.push(`campaignNames:${campaignRef}`);
      await reachable();
      signedIn();
      return names.map((n) => ({ ...n }));
    },
    // "Look up a rule" (#5156): a card for a known name, the none answer with close names for "nobody", the three errors.
    async ruleLookup(campaignRef, name) {
      calls.push(`ruleLookup:${campaignRef}:${name}`);
      if (name.trim() === "" || name.length > 100) throw new ApiError("bad-text");
      if (/toosoon/i.test(name)) throw new ApiError("too-soon");
      if (/notallowed/i.test(name)) throw new ApiError("not-found");
      if (/nobody/i.test(name)) return { kind: "none" as const, parts: ["No rule, spell or creature by that name was found."], close: ["Fireball", "Firebolt"] };
      return { kind: "card" as const, parts: ["**Fireball**\n*3rd-level evocation*\nA bright streak flies to a point you choose."], close: [] };
    },
    // "How to say it" (#2317): a made-up respelling, the first half in capitals (suggest) or the second
    // (from a recording), so the two can be told apart in a demo.
    async suggestSaidAs(campaignRef, nameId) {
      calls.push(`suggestSaidAs:${campaignRef}:${nameId}`);
      await reachable();
      signedIn();
      const found = sayable(nameId);
      if (!found) throw new ApiError("not-found");
      const half = Math.ceil(found.text.length / 2);
      return `${found.text.slice(0, half).toUpperCase()}-${found.text.slice(half).toLowerCase()}`;
    },
    // 🔊 Hear it in the narrator's voice (#3807): a campaign reference ending `.hear-off` has no narration (the browser's voice
    // reads it instead), `.hear-soon` is pressed too often, `.hear-slow` takes its time, and any other answers with a tiny WAV.
    async hearSaidAs(campaignRef, nameId, text, onLook) {
      calls.push(`hearSaidAs:${campaignRef}:${nameId}:${text}`);
      await reachable();
      signedIn();
      if (!sayable(nameId)) throw new ApiError("not-found");
      if (text.trim() === "" || text.length > 80) throw new ApiError("bad-text");
      if (/\.hear-off$/.test(campaignRef)) throw new ApiError("voice-off");
      if (/\.hear-soon$/.test(campaignRef)) throw new ApiError("too-soon");
      onLook?.(null);
      if (/\.hear-slow$/.test(campaignRef)) await new Promise((r) => setTimeout(r, 4000));
      // A 44-byte WAV header with no samples: enough for a pretend clip.
      return new Blob([new Uint8Array(44)], { type: "audio/wav" });
    },
    async respellFromVoice(campaignRef, nameId, clip, watch) {
      calls.push(`respellFromVoice:${campaignRef}:${nameId}:${clip.type}`);
      await reachable();
      signedIn();
      const found = sayable(nameId);
      if (!found) throw new ApiError("not-found");
      if (clip.size === 0) throw new ApiError("bad-clip");
      if (/\.voice-off$/.test(campaignRef)) throw new ApiError("voice-off");
      // `.voice-slow`: a 202, then waiting, then working, then done; `.voice-busy` stays waiting (a table is recording).
      if (/\.voice-(slow|busy)$/.test(campaignRef)) {
        const busy = /\.voice-busy$/.test(campaignRef);
        for (let i = 0; i < (busy ? 40 : 3); i++) {
          if (watch?.cancelled?.()) throw new ApiError("server");
          watch?.onLook?.({ state: busy || i === 0 ? "waiting" : "working", progress: null });
          await new Promise((r) => setTimeout(r, busy ? 1000 : 600));
        }
      }
      const half = Math.ceil(found.text.length / 2);
      return `${found.text.slice(0, half).toLowerCase()}-${found.text.slice(half).toUpperCase()}`;
    },
    async saveSaidAs(campaignRef, nameId, saidAs) {
      calls.push(`saveSaidAs:${campaignRef}:${nameId}:${saidAs ?? ""}`);
      await reachable();
      signedIn();
      const found = sayable(nameId);
      if (!found) throw new ApiError("not-found");
      found.set(saidAs === null || saidAs.trim() === "" ? null : saidAs.trim());
    },
    async recapAudioLinks(ref) {
      calls.push(`recapAudioLinks:${ref}`);
      await find(ref);
      // The real API sends none unless the audio matches the text; the page only asks then.
      return { voice: "#demo-voice", music: "#demo-music", mix: "#demo-mix" };
    },
    async askRecapAudioAgain(ref) {
      calls.push(`askRecapAudioAgain:${ref}`);
      const r = await find(ref);
      if (audioAsked.has(ref)) throw new ApiError("too-soon");
      audioAsked.add(ref);
      r.audio = {
        state: "queued",
        error: "",
        current: false,
        canAskAgain: false,
      };
      return { ...r };
    },
    // What making the audio again would do (#2630): a pretend small change, one paragraph of three.
    async recapAudioRemake(ref) {
      calls.push(`recapAudioRemake:${ref}`);
      await find(ref);
      return { how: "voice", why: "", changed: 1, total: 3 };
    },
    // "Tell DMbot what to fix" (#2114). The note is sorted into the same points every time; the
    // first look says "working", the next says "done", as the bot's queue would.
    async nameChecks(ref) {
      calls.push(`nameChecks:${ref}`);
      await reachable();
      signedIn();
      const names = [
        { id: "a".repeat(32), name: "Brannoch", note: "A smith in Eastmarch.", scene: "The party reached Brannoch's forge as the storm broke.", playersText: "The smith of Eastmarch." },
        { id: "b".repeat(32), name: "Veshla", note: "Spoken of as the queen's rider." },
        {
          id: "c".repeat(32),
          name: "Garrick",
          note: "",
          // How the session-names reader found it (#5144): heard five times, with a guess and the line that made it a name.
          found: {
            how: "introduced" as const,
            times: 5,
            typed: 0,
            also: ["Garrik", "gar rick"],
            heard: "Garrick: a new name? Heard 5 times, sometimes as Garrik or gar rick.",
            guess: "npc",
            line: { speaker: "Mira", at: 2210, text: "This is Garrick, the ferryman." },
          },
        },
        // Lists of names (#3406): a split or a group is offered on these; "Brannoch and Veshla" has a group DMbot knows.
        { id: "f".repeat(32), name: "Aldmoor, Quillgate and Fenwick", note: "Three towns named together.", isList: true, groups: [] as NameGroupHint[] },
        {
          id: "1".repeat(32),
          name: "Brannoch and Veshla",
          note: "Two names named together.",
          isList: true,
          groups: [{ id: "d".repeat(32), name: "The Ashen Circle", members: ["Brannoch"], others: ["Veshla"] }] as NameGroupHint[],
        },
      ].flatMap((card) => {
        const key = `${ref}:${card.id}`;
        // Change the words (#2593): one look "answering" under the old words, then the same card with the new ones.
        const changed = nameChanges.get(key);
        const places =
          card.id === "a".repeat(32)
            ? [
                { session: 12, available: true, lines: [{ speaker: "Mira", at: 1840, text: "…we rode to Brannoch's forge before dark…" }, { removed: true as const }] },
                { session: 9, available: false, lines: [] },
              ]
            : [];
        let n = { ...card, places, morePlaces: places.length > 0 ? 3 : 0, longerNames: card.id === "a".repeat(32) ? ["Brannoch's Forge", "Brannoch the smith"] : [] };
        if (changed) {
          changed.looks += 1;
          if (changed.looks === 1) return [{ ...n, answering: true, error: "" }];
          n = { ...n, name: changed.error === "" ? changed.words : n.name };
          return [{ ...n, answering: false, error: changed.error }];
        }
        const looks = nameLooks.get(key); // undefined: not answered yet
        if (looks === undefined) return [{ ...n, answering: false, error: "" }];
        nameLooks.set(key, looks + 1);
        if (nameFailed.has(key)) return [{ ...n, answering: false, error: "gone" }];
        return looks === 0 ? [{ ...n, answering: true, error: "" }] : []; // gone from the next look
      });
      return {
        names,
        known: [
          { id: "d".repeat(32), name: "The Silver Hall", kind: "place" },
          { id: "e".repeat(32), name: "Queen Mara", kind: "npc" },
        ],
        kinds: [
          { key: "npc", label: "A person" },
          { key: "place", label: "A place" },
          { key: "thing", label: "A thing" },
        ],
      };
    },
    // The Plot check (#2124; core #2122, #2123): two questions the first time; a recap whose text changed
    // shows "checking" for one look, then the new question list. A DM's message is "waiting" for one look,
    // then PlotBot's answer is there with a suggested note; Save reads "saving" for one look, then "saved".
    async plotCheck(ref) {
      calls.push(`plotCheck:${ref}`);
      await reachable();
      signedIn();
      const r = await find(ref.replace(/\.(hour-full|timed-out)$/, "")); // (#2774: the endings only pick a case)
      const seen = plotText.get(ref);
      if (seen !== undefined && seen !== r.text) {
        plotText.set(ref, r.text);
        plotIssues.delete(ref);
        plotLooks.set(ref, 0);
      }
      if (seen === undefined) plotText.set(ref, r.text);
      const looks = plotLooks.get(ref);
      if (looks !== undefined && looks < 1) {
        plotLooks.set(ref, looks + 1);
        return { state: "checking" as const, approveBlocked: true, version: 2, textHash: "h", issues: [], versions: [] };
      }
      const issues = plotIssues.get(ref) ?? seedPlot();
      plotIssues.set(ref, issues);
      return {
        state: "ready" as const,
        approveBlocked: issues.some((i) => i.answer === null),
        version: 2,
        textHash: "h",
        issues: issues.map((i) => ({ ...i })),
        versions: [{ version: 1, acceptedBy: "100000000000000001", acceptedAt: 1790000000 }],
      };
    },
    async answerPlotIssue(ref, issue, answer) {
      calls.push(`answerPlotIssue:${ref}:${issue}:${JSON.stringify(answer)}`);
      await reachable();
      signedIn();
      const found = (plotIssues.get(ref) ?? []).find((i) => i.id === issue);
      if (!found) throw new ApiError("not-found");
      found.answer = answer.note ? { kind: answer.kind, note: answer.note } : { kind: answer.kind };
      return { ...found };
    },
    async plotChatSend(ref, issue, text) {
      calls.push(`plotChatSend:${ref}:${issue}`);
      await reachable();
      signedIn();
      if (!(plotIssues.get(ref) ?? []).some((i) => i.id === issue)) throw new ApiError("not-found");
      if (text.trim() === "" || text.length > 1000) throw new ApiError("bad-text");
      const key = `${ref}:${issue}`;
      const talk = plotTalk.get(key) ?? [];
      if (talk.some((m) => m.role === "dm" && m.state === "waiting")) throw new ApiError("slow-down");
      if (/\.hour-full$/.test(ref)) throw new ApiError("hour-full"); // thirty messages this hour, on any issue (#2774)
      if (talk.filter((m) => m.role === "dm").length >= 15) throw new ApiError("too-soon");
      plotTalk.set(key, [...talk, { id: `m${talk.length}`, role: "dm", text, state: "waiting", error: "", proposals: [], at: 1790000000 + talk.length }]);
      plotAnswerIn.set(key, 1); // PlotBot's answer shows on the next look
    },
    async plotChat(ref, issue) {
      calls.push(`plotChat:${ref}:${issue}`);
      await reachable();
      signedIn();
      const key = `${ref}:${issue}`;
      let talk = plotTalk.get(key) ?? [];
      const left = plotAnswerIn.get(key);
      if (left !== undefined) {
        if (left > 0) plotAnswerIn.set(key, left - 1);
        else {
          plotAnswerIn.delete(key);
          // The first message gets an answer with a suggested note; "fail" in the words makes the bot give up.
          const asked = talk.filter((m) => m.role === "dm" && m.state === "waiting");
          if (asked.some((m) => /nosave/.test(m.text))) plotWontSave.add(`p${talk.length}`);
          // "silent" in the words: PlotBot never answered, which the API ends with a plain sentence (#2774).
          talk = talk.map((m) =>
            m.role === "dm" && m.state === "waiting"
              ? /silent/.test(m.text)
                ? { ...m, state: "failed" as const, error: "PlotBot didn't answer. Ask it again." }
                : { ...m, state: /fail/.test(m.text) ? ("failed" as const) : ("done" as const), error: /fail/.test(m.text) ? "no_answer" : "" }
              : m,
          );
          if (asked.length > 0 && !/fail|silent/.test(asked[0]!.text))
            talk = [
              ...talk,
              {
                id: `b${talk.length}`,
                role: "bot",
                text: "Thanks. If Ulfgar is alive again from session 7, I can suggest a note. You decide.",
                state: "done",
                error: "",
                proposals: [{ id: `p${talk.length}`, kind: "condition", label: "Ulfgar: alive again from session 7", state: "open" }],
                at: 1790000100 + talk.length,
              },
            ];
        }
      }
      // A note being saved reads "saving" on the first look and "saved" on the one after.
      talk = talk.map((m) => ({
        ...m,
        proposals: m.proposals.map((p) => {
          if (p.state !== "saving") return p;
          const seen = plotSavingSeen.has(p.id);
          plotSavingSeen.add(p.id);
          if (!seen) return p;
          if (/\.timed-out$/.test(ref)) return { ...p, state: "failed" as const, error: "PlotBot didn't save this in time. Ask it again." }; // (#2774)
          return plotWontSave.has(p.id)
            ? { ...p, state: "failed" as const, error: "Ulfgar's note changed while it was being saved, so nothing was changed." }
            : { ...p, state: "saved" as const };
        }),
      }));
      plotTalk.set(key, talk);
      return talk.map((m) => ({ ...m, proposals: m.proposals.map((p) => ({ ...p })) }));
    },
    async decidePlotProposal(ref, issue, proposal, action) {
      calls.push(`decidePlotProposal:${ref}:${issue}:${proposal}:${action}`);
      await reachable();
      signedIn();
      const key = `${ref}:${issue}`;
      let found: PlotProposal | undefined;
      plotTalk.set(
        key,
        (plotTalk.get(key) ?? []).map((m) => ({
          ...m,
          proposals: m.proposals.map((p) => {
            if (p.id !== proposal) return p;
            if (p.state !== "open") throw new ApiError("not-allowed");
            found = { ...p, state: action === "save" ? "saving" : "declined" };
            return found;
          }),
        })),
      );
      if (!found) throw new ApiError("not-found");
      return found;
    },
    async answerNameCheck(ref, id, answer) {
      calls.push(`answerNameCheck:${ref}:${id.slice(0, 1)}:${JSON.stringify(answer)}`);
      await reachable();
      signedIn();
      if (answer.action === "respell" && answer.text.trim() === "") throw new ApiError("bad-text");
      if (answer.action === "change_words") {
        const w = answer.words.trim();
        const error = w === "" ? "empty" : w.length > 100 ? "too_long" : w === "Veshla" ? "already_known" : w === "Zeta" ? "secret_clash" : w === "Odd" ? "odd_code" : "";
        nameChanges.set(`${ref}:${id}`, { words: w, error, looks: 0 });
        return;
      }
      if (id === "c".repeat(32)) nameFailed.add(`${ref}:${id}`);
      nameLooks.set(`${ref}:${id}`, 0);
      // The page of one name (#3604) follows its own answer: a plain answer is "done" with a batch to Undo.
      if (answer.action === "same" || answer.action === "confirm" || answer.action === "not_a_name") {
        clarified.add(`${ref}:${id}`);
        nameAnswers.set(`${ref}:${id}`, { looks: 0, result: { state: "done", note: "Done.", error: null, batch: 11 } });
      }
      if (answer.action === "split" || answer.action === "join_group" || answer.action === "make_group" || answer.action === "undo") {
        const key = `${ref}:${id}`;
        if (answer.action === "undo") {
          // A batch that cannot be taken back (99 here) is refused; any other works and leaves no answer behind.
          if (answer.batch === 11) clarified.delete(key);
          if (answer.batch === 99) nameAnswers.set(key, { looks: 0, result: { state: "failed", note: "", error: "answered", batch: null } });
          else nameAnswers.delete(key);
          return;
        }
        const list = id === "f".repeat(32) || id === "1".repeat(32);
        const result: NameAnswerResult =
          answer.action === "split"
            ? list
              ? { state: "done", note: "Split into 3 names.", error: null, batch: 7 }
              : { state: "failed", note: "", error: "not_a_list", batch: null }
            : answer.action === "join_group"
              ? answer.group === "d".repeat(32)
                ? { state: "done", note: "Added to the group The Ashen Circle.", error: null, batch: 8 }
                : { state: "failed", note: "", error: "not_found", batch: null }
              : answer.name === "Taken"
                ? { state: "failed", note: "", error: "spelling_taken", batch: null }
                : { state: "done", note: `Made the group ${answer.name}.`, error: null, batch: 9 };
        nameAnswers.set(key, { looks: 0, result });
      }
    },
    async clarifyName(ref, id) {
      calls.push(`clarifyName:${ref}:${id.slice(0, 1)}`);
      await reachable();
      signedIn();
      if (ref.endsWith(".player")) throw new ApiError("not-allowed");
      if (clarified.has(`${ref}:${id}`)) throw new ApiError("not-found"); // already answered
      if (id !== "a".repeat(32)) throw new ApiError("not-found");
      return {
        id,
        name: "Brannoch",
        note: "A smith in Eastmarch.",
        scene: ref.includes(".no-scene") ? null : "Brannoch the smith mends Mira's sword in Eastmarch while the party waits out the storm.",
        places: [{ session: 12, available: true, lines: [{ speaker: "Mira", at: 1840, text: "…we rode to Brannoch's forge before dark…" }] }],
        morePlaces: 2,
        // `.ranked`: what core's ranked fill sends (#5264, core #5295): DMbot's stored answers first, then the ranked entries, five
        // at most, each label carrying its most significant detail, and the card's own "new <kind>" last. Two share a name.
        answers: ref.includes(".no-answers")
          ? []
          : ref.includes(".ranked")
            ? [
                { label: "a.k.a. Veshla (a smith who mends swords)", answer: { action: "same" as const, known: "k".repeat(32) } },
                { label: "a.k.a. Veshla (a ship of the Silver League)", answer: { action: "same" as const, known: "l".repeat(32) } },
                { label: "a.k.a. Brannock (an NPC)", answer: { action: "same" as const, known: "m".repeat(32) } },
                { label: "new NPC", answer: { action: "confirm" as const, kind: "npc" } },
              ]
            : [
              { label: "a.k.a. Veshla", answer: { action: "same" as const, known: "k".repeat(32) } },
              { label: "new NPC", answer: { action: "confirm" as const, kind: "npc" } },
            ],
        kinds: [{ key: "npc", label: "NPC" }, { key: "place", label: "Place" }],
        answering: false,
      };
    },
    async nameAnswerResult(ref, id) {
      calls.push(`nameAnswerResult:${ref}:${id.slice(0, 1)}`);
      await reachable();
      signedIn();
      const entry = nameAnswers.get(`${ref}:${id}`);
      if (!entry) throw new ApiError("not-found");
      entry.looks += 1;
      if (entry.looks === 1) return { state: "working", note: "", error: null, batch: null };
      return entry.result;
    },
    async sendFix(ref, text) {
      calls.push(`sendFix:${ref}`);
      const r = await find(ref);
      if (!r.canEdit) throw new ApiError("not-editable");
      if (text.trim() === "") throw new ApiError("bad-text");
      if (text.length > 1000) throw new ApiError("too-big");
      fixLooks.set("r1", 0);
      return { requestId: "r1" };
    },
    async fixResult(ref, requestId) {
      calls.push(`fixResult:${ref}:${requestId}`);
      const looks = (fixLooks.get(requestId) ?? 0) + 1;
      fixLooks.set(requestId, looks);
      if (looks < 2) return { state: "working" as const, progress: { stage: "working", state: "running" as const, startedAt: Math.floor(Date.now() / 1000) - 3, updatedAt: Math.floor(Date.now() / 1000) - 1, serverNow: Math.floor(Date.now() / 1000) } };
      return {
        state: "done" as const,
        points: {
          corrections: [
            { id: "c1", text: "Fix the innkeeper's name" },
            { id: "c2", text: "Shorten the second part" },
          ],
          style: [{ id: "s1", text: "A warmer voice" }],
          replies: ["I can't add story that didn't happen. That's your call."],
        },
      };
    },
    // "Speak instead" (#2113 part 2). The clip is never kept: only its size and type are looked at.
    // A clip of 7 bytes is a DM who has not agreed to be recorded, 13 bytes has no words in it.
    async sendVoice(ref, clip) {
      calls.push(`sendVoice:${ref}:${clip.type}:${clip.size}`);
      const r = await find(ref);
      if (!r.canEdit) throw new ApiError("not-editable");
      if (clip.type !== "audio/webm" && clip.type !== "audio/ogg") throw new ApiError("bad-type");
      if (clip.size > 2 * 1024 * 1024) throw new ApiError("too-big");
      voiceLooks.set("v1", { looks: 0, size: clip.size });
      return { requestId: "v1" };
    },
    async voiceResult(ref, requestId) {
      calls.push(`voiceResult:${ref}:${requestId}`);
      const seen = voiceLooks.get(requestId) ?? { looks: 0, size: 0 };
      seen.looks += 1;
      voiceLooks.set(requestId, seen);
      if (seen.looks < 2) return { state: "working" as const, progress: { stage: "working", state: "running" as const, startedAt: Math.floor(Date.now() / 1000) - 3, updatedAt: Math.floor(Date.now() / 1000) - 1, serverNow: Math.floor(Date.now() / 1000) } };
      if (seen.size === 7) return { state: "failed" as const, error: "no_consent" };
      if (seen.size === 13) return { state: "failed" as const, error: "no_words" };
      return { state: "done" as const, text: "Change the innkeeper's name to Brannoch." };
    },
    async rewriteWith(ref, requestId, corrections, style) {
      calls.push(`rewriteWith:${ref}:${requestId}:${corrections.join("+")}|${style.join("+")}`);
      const r = await find(ref);
      if (r.triesLeft <= 0) throw new ApiError("no-tries");
      const known = new Set(["c1", "c2", "s1"]);
      if ([...corrections, ...style].some((id) => !known.has(id))) throw new ApiError("bad-choice");
      r.triesLeft -= 1;
      r.working = true;
      r.canEdit = false;
      r.canPost = false;
      r.canTryAgain = false;
      r.approval = { approved: false, choice: "", approvedAt: null, canApprove: false };
      return { recap: { ...r }, triesLeft: r.triesLeft, needsApproval: true };
    },
    // Sharing a recap by a link (#2119, #2419). Only a posted or approved recap can have one.
    async shareRecap(ref, action) {
      calls.push(`shareRecap:${ref}:${action}`);
      const r = await find(ref);
      const unposted = r.status === "draft" && r.approval?.approved === true;
      if (r.status === "dropped" || (r.status === "draft" && !unposted))
        throw new ApiError("not-posted");
      if (action === "off") r.share = { on: false, path: null };
      else if (action === "new" || !r.share?.on) {
        sharedCount += 1;
        r.share = { on: true, path: `/r/secret${sharedCount}` };
      }
      r.shared = r.share?.on ?? false;
      return { ...(r.share ?? { on: false, path: null }) };
    },
    async publicRecap(token) {
      calls.push(`publicRecap:${token}`);
      await reachable();
      const r = recaps.find((x) => x.share?.on && x.share.path === `/r/${token}`);
      if (!r) throw new ApiError("not-found");
      return {
        title: r.title,
        text: r.text,
        postedAt: r.sessionAt,
        sessionAt: r.sessionAt,
        sessionNumber: r.sessionNumber ?? null,
        sessionSeconds: r.sessionSeconds ?? null,
        audio: {},
      };
    },
    async decideRecap(ref, action) {
      calls.push(`${action}Recap:${ref}`);
      const r = await find(ref);
      if (action === "again" && !r.canTryAgain)
        throw new ApiError("not-allowed");
      if (action === "post")
        {
          const now = Math.floor(Date.now() / 1000);
          Object.assign(r, {
            status: "posting",
            canEdit: false,
            canPost: false,
            postingSince: now,
            postingStep: "check",
            postingProgress: { stage: "posting_check", startedAt: now, updatedAt: now, serverNow: now, state: "running" },
            serverNow: now,
          });
        }
      if (action === "drop")
        Object.assign(r, { status: "dropped", canEdit: false, canPost: false });
      if (action === "again") r.triesLeft -= 1;
      if (r.status !== "draft")
        Object.assign(r, { canTryAgain: false, canDrop: false });
      else r.canTryAgain = r.triesLeft > 0;
      if (action === "again") {
        Object.assign(r, { working: true, state: "working", canTryAgain: false, canDrop: false });
        writing.set(ref, 1);
      }
      return { ...r };
    },
    async me() {
      calls.push("me");
      await reachable();
      if (movedIn > 0) {
        movedIn -= 1;
        if (movedIn === 0 && me) {
          me = { ...me, campaigns: [...me.campaigns, { id: "cmp-silver", ref: "s2.cmp9", name: "The Silver Hall", serverName: "Sunday Table", lastPlayedAt: null, status: "active", role: "owner" }] };
        }
      }
      return me;
    },
    signInUrl: () => "#demo-sign-in",
    async signOutEverywhere() {
      calls.push("signOutEverywhere");
      me = null;
    },
    async signOut() {
      calls.push("signOut");
      me = null;
    },
    async emailSignInRequest(email) {
      calls.push(`email-request:${email}`);
    },
    async emailSignInUse(token) {
      calls.push(`email-use:${token}`);
      if (token !== "good-link") throw new ApiError("bad-link");
      me = scenarioMe("table");
    },
    // The owner's side of a hand-over by email (#2534): one open offer per campaign, and an answer that
    // never says anything about the address. `bad` is not an address; `many@example.com` is over the limit.
    async offerHandover(ref, email) {
      calls.push(`offerHandover:${ref}:${email}`);
      await reachable();
      signedIn();
      if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) throw new ApiError("bad-email");
      if (email.startsWith("many@")) throw new ApiError("too-soon");
      if (!me?.campaigns.some((x) => x.ref === ref)) throw new ApiError("not-found");
      // (copied, never changed in place: the pretend campaigns are shared by every test)
      const open = { sentAt: "2026-10-23T12:00:00Z", expiresAt: "2026-10-30T12:00:00Z" };
      me = { ...me, campaigns: me.campaigns.map((x) => (x.ref === ref ? { ...x, handover: open } : x)) };
    },
    async deleteCampaign(ref, name) {
      calls.push(`deleteCampaign:${ref}:${name}`);
      await reachable();
      signedIn();
      const found = me?.campaigns.find((x) => x.ref === ref);
      if (!found) throw new ApiError("not-found");
      if (found.role !== "owner") throw new ApiError("not-allowed");
      if (/running/i.test(found.name)) throw new ApiError("session-running");
      if (name.split(/\s+/).join(" ").toLowerCase() !== found.name.split(/\s+/).join(" ").toLowerCase()) throw new ApiError("name-mismatch");
      // (copied, never changed in place: the pretend campaigns are shared by every test)
      me = { ...me!, campaigns: me!.campaigns.filter((x) => x.ref !== ref) };
      return { channelsLeft: found.serverReachable === false };
    },
    // A backup loaded from the website (#2745): one pretend restore per server. The file's name says how many
    // transcripts files it "asks for" (`name-parts-3.dmbot.json.gz`); one called `bad-...` is not a backup. After
    // Load it the pretend DMbot moves one stage on each look: waiting, checking, writing (part by part), done. A
    // server whose id ends in 9 refuses with "plan" at the end, to show a failure.
    async restoreStage(serverId, file, replaceRef) {
      calls.push(`restoreStage:${serverId}:${replaceRef ?? "new"}`);
      await reachable();
      signedIn();
      const fileName = file instanceof File ? file.name : "";
      if (/^bad/i.test(fileName)) throw new ApiError("not-a-backup");
      const current = restores.get(serverId);
      if (current && current.state === "running") throw new ApiError("slow-down");
      const wanted = Number(/parts-(\d+)/.exec(fileName)?.[1] ?? 0);
      const name = fileName.replace(/(-parts-\d+)?\.dmbot.*$/i, "").replace(/\.[a-z]+$/i, "") || "Your campaign";
      const made: PretendRestore = {
        id: `rs${++restoreCount}`,
        name,
        replacing: replaceRef !== undefined,
        wanted,
        got: new Set(),
        without: false,
        stageNo: -1,
        state: "running",
        failing: serverId.endsWith("9"),
        campaign: replaceRef ?? `${serverId}.restored`,
      };
      restores.set(serverId, made);
      return { id: made.id, name, partsWanted: wanted };
    },
    async restorePart(serverId, id, number, file) {
      calls.push(`restorePart:${serverId}:${id}:${number}`);
      await reachable();
      signedIn();
      const found = restores.get(serverId);
      if (!found || found.id !== id) throw new ApiError("not-found");
      if (found.stageNo >= 0) throw new ApiError("not-receiving");
      if (number < 1 || number > found.wanted || file.size === 0) throw new ApiError("bad-part");
      found.got.add(number);
    },
    async restoreGo(serverId, id, without) {
      calls.push(`restoreGo:${serverId}:${id}:${without ? "without" : "with"}`);
      await reachable();
      signedIn();
      const found = restores.get(serverId);
      if (!found || found.id !== id) throw new ApiError("not-found");
      if (found.stageNo >= 0) throw new ApiError("not-receiving");
      if (!without && found.got.size !== found.wanted) throw new ApiError("files-missing");
      found.without = without;
      found.stageNo = 0;
    },
    async restoreStatus(serverId, id) {
      calls.push(`restoreStatus:${serverId}:${id ?? "latest"}`);
      await reachable();
      signedIn();
      const found = restores.get(serverId);
      if (!found || (id !== undefined && found.id !== id)) return null;
      const now = Math.floor(Date.now() / 1000);
      if (found.stageNo >= 0 && found.state === "running") {
        found.stageNo += 1;
        found.moved = now;
      }
      const writing = found.wanted > 0 && !found.without ? found.wanted : 1;
      const order = ["restore_waiting", "restore_reading", ...Array.from({ length: writing }, () => "restore_writing")];
      let stage = "restore_receiving";
      let done: number | undefined;
      if (found.stageNo >= 0) {
        if (found.stageNo >= order.length) {
          found.state = found.failing ? "failed" : "done";
          stage = found.failing ? "failed" : "done";
        } else {
          stage = order[found.stageNo]!;
          if (stage === "restore_writing") done = found.stageNo - 2;
        }
      }
      return {
        id: found.id,
        name: found.name,
        replacing: found.replacing,
        replaceRef: found.replacing ? found.campaign : null,
        partsWanted: found.wanted,
        partsReceived: found.got.size,
        withoutParts: found.without,
        campaign: found.state === "done" ? found.campaign : null,
        leftOut: found.state === "done" && found.wanted > 0 ? 2 : 0,
        expiresAt: now + 86400,
        stage,
        state: found.state,
        reason: found.state === "failed" ? "plan" : null,
        startedAt: now - 5,
        updatedAt: found.moved ?? now - 5,
        serverNow: now,
        ...(done !== undefined ? { done, total: writing, unit: "parts" } : {}),
      };
    },
    async restoreCancel(serverId, id) {
      calls.push(`restoreCancel:${serverId}:${id}`);
      await reachable();
      signedIn();
      const found = restores.get(serverId);
      if (!found || found.id !== id || (found.stageNo >= 0 && found.state === "running")) throw new ApiError("not-found");
      restores.delete(serverId);
    },
    async campaignBackup(ref, onProgress, onFile) {
      calls.push(`campaignBackup:${ref}`);
      await reachable();
      signedIn();
      if (me?.plan?.id === "try-it") throw new ApiError("no-backup");
      // DMbot's own answers while it builds the copy (stage, times), as the real API gives them.
      const now = Math.floor(Date.now() / 1000);
      for (const stage of ["waiting", "reading", "packing"]) {
        onProgress?.({ stage, state: "running", startedAt: now, updatedAt: now, serverNow: now });
      }
      // A ref ending `.bk-parts` has two transcripts files besides the main one; `.bk-toomany` has more
      // than one backup carries; `.bk-partfail` loses its second file on the way.
      if (/\.bk-toomany$/.test(ref)) throw new ApiError("backup-too-many-files");
      const stem = "pretend-campaign-2026-10-27";
      const names = /\.bk-(parts|partfail)$/.test(ref)
        ? [`${stem}.dmbot.json.gz`, `${stem}.transcripts-1-of-2.dmbot.json.gz`, `${stem}.transcripts-2-of-2.dmbot.json.gz`]
        : [`${stem}.dmbot.json.gz`];
      onFile?.(0, names.length);
      const files: BackupFile[] = [];
      for (const name of names) {
        if (/\.bk-partfail$/.test(ref) && files.length === 2) throw new ApiError("backup-part");
        files.push({ name, blob: new Blob([JSON.stringify({ campaign: ref, file: name })], { type: "application/gzip" }) });
        onFile?.(files.length, names.length);
      }
      return { files };
    },
    async takeBackHandover(ref) {
      calls.push(`takeBackHandover:${ref}`);
      await reachable();
      signedIn();
      if (!me?.campaigns.some((x) => x.ref === ref)) throw new ApiError("not-found");
      me = { ...me, campaigns: me.campaigns.map((x) => (x.ref === ref ? { ...x, handover: null } : x)) };
    },
    // The hand-over accept page (#2534). Tokens: `open` (can accept), `no-plan`, `try-it`, `own`, `late`
    // (ended); `gone-after` looks open and ends before accepting.
    async handoverLook(token) {
      calls.push(`handoverLook:${token}`);
      await reachable();
      signedIn();
      if (token === "late" || !/^[\w-]{1,200}$/.test(token)) return { status: "ended" };
      if (moveState === "moving") return { status: "ended" };
      if (moveState === "failing") {
        // The first look after accepting still says ended; the next shows the move did not happen.
        moveState = "none";
        failedMove = true;
        return { status: "ended" };
      }
      const why = token === "no-plan" ? "no_plan" : token === "try-it" ? "try_it" : token === "own" ? "owner" : null;
      // `shares` greys one server out with a generic reason; `failed` has a move that did not happen last time (#2550).
      return {
        status: "open",
        campaign: { name: "The Silver Hall" },
        from: { name: "Mira" },
        server: { id: "s1", name: "Friday Night Dice" },
        canAccept: why === null,
        why,
        servers:
          [
            { id: "s1", name: "Friday Night Dice", current: true, botIn: true },
            { id: "s2", name: "Sunday Table", current: false, botIn: true, why: token === "shares" ? "other" : null }, // (a generic reason: none is sent today)
            { id: "s3", name: "New Server", current: false, botIn: false },
          ],
        moveFailed: token === "failed" || failedMove ? "A session is running. Try again after it ends." : null,
      };
    },
    async handoverAccept(token, serverId) {
      calls.push(`handoverAccept:${token}:${serverId}`);
      await reachable();
      signedIn();
      if (token === "gone-after") throw new ApiError("ended");
      if (serverId === "s3") throw new ApiError("bad-server");
      // Another server than where it runs: the bot moves it, and it appears under the person's campaigns.
      if (serverId !== "s1") {
        if (token === "movefail") moveState = "failing";
        else {
          moveState = "moving";
          movedIn = 2; // it shows up on the second look
        }
        return { moving: true };
      }
      return { campaignRef: "s1.cmp1" };
    },
    async handoverDecline(token) {
      calls.push(`handoverDecline:${token}`);
      await reachable();
      signedIn();
      if (token === "gone-after") throw new ApiError("ended");
    },
    addDiscordUrl: () => "#demo-add-discord",
    async removeDiscordAccount(key) {
      calls.push(`removeDiscordAccount:${key}`);
      await reachable();
      signedIn();
      const list = me?.discordAccounts ?? [];
      const found = list.find((a) => a.key === key);
      if (!found) throw new ApiError("not-found");
      if (list.length <= 1) throw new ApiError("last-account");
      const left = list.filter((a) => a.key !== key);
      me = { ...me!, discordAccounts: left.map((a) => ({ ...a, canRemove: left.length > 1 })) };
    },
    async getMoveCode() {
      calls.push("move-code");
      signedIn();
    },
    // The email setting (#2349). A confirmation link is "sent"; nothing changes until it is opened.
    async myEmail() {
      calls.push("myEmail");
      await reachable();
      signedIn();
      return { ...myEmail };
    },
    // The pretend link's code is "good-code": it confirms the waiting change, anything else is a bad link.
    async confirmEmail(token) {
      calls.push("confirmEmail");
      await reachable();
      signedIn();
      if (token !== "good-code" || !myEmail.pending) throw new ApiError("bad-link");
      myEmail.address = myEmail.pending;
      myEmail.pending = null;
    },
    async cancelEmailChange() {
      calls.push("cancelEmailChange");
      await reachable();
      signedIn();
      myEmail.pending = null;
    },
    async changeEmail(address) {
      calls.push(`changeEmail:${address}`);
      await reachable();
      signedIn();
      if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(address.trim())) throw new ApiError("bad-email");
      if (myEmail.source === "payment") throw new ApiError("not-allowed");
      if (address.trim().toLowerCase() === "taken@example.com") throw new ApiError("in-use");
      myEmail.pending = address.trim();
      return { pending: myEmail.pending };
    },
    async sendSupport(ticket) {
      calls.push("support");
      signedIn();
      questions = [
        {
          at: Math.floor(Date.now() / 1000),
          subject: ticket.subject,
          status: "new",
        },
        ...questions,
      ];
      return { reply: true };
    },
    async mySupport() {
      calls.push("my-support");
      signedIn();
      return { tickets: questions, reply: true };
    },
    async supportThread(at) {
      calls.push("support-thread");
      signedIn();
      const found = questions.find((q) => q.at === at);
      if (!found) throw new ApiError("not-found");
      // The mock has only the first message; the real API adds the helper's and the team's.
      return [{ who: "you", text: found.subject, at }];
    },
    async startTryIt() {
      calls.push("startTryIt");
      const now = signedIn();
      me = {
        ...now,
        plan: {
          id: "try-it",
          status: "active",
          hoursUsed: 0,
          hoursCap: 8,
          renewsOn: null,
          graceEndsOn: null,
        },
      };
    },
    async checkoutUrl(plan: PlanId) {
      calls.push(`checkout:${plan}`);
      return `#demo-checkout-${plan}`;
    },
    async billingPortalUrl() {
      calls.push("portal");
      return "#demo-billing";
    },
    async renewPlan() {
      calls.push("renew");
      if (me?.plan?.state !== "ending") throw new ApiError("not-ending");
      const { endsOn: _ended, ...rest } = me.plan;
      me = { ...me, plan: { ...rest, state: "active" } };
    },
    async recapAudioUrl() {
      calls.push("recap-audio");
      return "#demo-recap-audio";
    },
    async extraHoursUrl() {
      calls.push("extra-hours");
      return "#demo-extra-hours";
    },
    async characters() {
      calls.push("characters");
      signedIn();
      return characters;
    },
    async downloadExport() {
      calls.push("export");
      return new Blob(['{"about":"pretend export"}'], {
        type: "application/json",
      });
    },
    installUrl: (serverId: string) => `#demo-install-${serverId}`,
    async linkServer(serverId: string) {
      calls.push(`link:${serverId}`);
      const now = signedIn();
      me = {
        ...now,
        servers: now.servers.map((s) =>
          s.id === serverId
            ? { ...s, canLink: false, installedByYou: true }
            : s,
        ),
      };
    },
    async handoverCandidates(campaignId: string) {
      calls.push(`candidates:${campaignId}`);
      return campaignId === "cmp-ashen" ? [] : candidates;
    },
    async handover(campaignId: string, toUserId: string) {
      // Hand-over is an offer the other person accepts (#437): the campaign stays yours
      // until then, with the offer and Withdraw on its row.
      calls.push(`handover:${campaignId}:${toUserId}`);
      const now = signedIn();
      const campaign = now.campaigns.find((c) => c.id === campaignId);
      const person = candidates.find((p) => p.id === toUserId);
      if (!campaign || !person) throw new ApiError("not-allowed");
      const offer: Offer = {
        id: `offer-${campaignId}`,
        campaignId,
        campaignName: campaign.name,
        serverName: campaign.serverName,
        personName: person.name,
        expiresAt: "2026-10-15T18:00:00Z",
      };
      me = {
        ...now,
        offers: { ...now.offers, outgoing: [...now.offers.outgoing, offer] },
      };
    },
    async acceptOffer(offerId: string) {
      calls.push(`accept:${offerId}`);
      const now = signedIn();
      if (offerId === "offer-full") throw new ApiError("no-free-slot");
      const offer = now.offers.incoming.find((o) => o.id === offerId);
      if (!offer) throw new ApiError("offer-gone");
      const taken: Campaign = {
        id: offer.campaignId,
        name: offer.campaignName,
        serverName: offer.serverName,
        lastPlayedAt: null,
        status: "active",
        role: "owner",
      };
      me = {
        ...now,
        campaigns: [...now.campaigns, taken],
        offers: {
          ...now.offers,
          incoming: now.offers.incoming.filter((o) => o.id !== offerId),
        },
      };
    },
    async declineOffer(offerId: string) {
      calls.push(`decline:${offerId}`);
      const now = signedIn();
      me = {
        ...now,
        offers: {
          ...now.offers,
          incoming: now.offers.incoming.filter((o) => o.id !== offerId),
        },
      };
    },
    // The pretend "Delete my transcripts" (#2769): "srv-thursday" has 12 lines in 3 sessions, "srv-gorrak" none. The bot
    // answers on the second look; `.myLinesFail` is set by a test that wants a failure. Deleted lines stay deleted.
    async myLines(serverId: string) {
      calls.push(`myLines:${serverId}`);
      await reachable();
      signedIn();
      if (!(me?.recording ?? []).some((r) => r.serverId === serverId)) throw new ApiError("not-found");
      const open = lineDeletions.find((d) => d.serverId === serverId && d.looks < 3);
      const gone = deletedLines.has(serverId);
      return {
        lines: serverId === "srv-thursday" && !gone ? 12 : 0,
        sessions: serverId === "srv-thursday" && !gone ? 3 : 0,
        open: open ? { id: open.id, state: "waiting" as const } : null,
      };
    },
    async deleteMyLines(serverId: string) {
      calls.push(`deleteMyLines:${serverId}`);
      await reachable();
      signedIn();
      if (serverId !== "srv-thursday" || deletedLines.has(serverId)) throw new ApiError("nothing-to-delete");
      const open = lineDeletions.find((d) => d.serverId === serverId && d.looks < 3);
      if (open) return open.id;
      const id = `d${lineDeletions.length + 1}`.padEnd(32, "0");
      lineDeletions.push({ id, serverId, looks: 0 });
      return id;
    },
    async myLinesStatus(serverId: string, id: string) {
      calls.push(`myLinesStatus:${serverId}:${id}`);
      await reachable();
      signedIn();
      const found = lineDeletions.find((d) => d.id === id && d.serverId === serverId);
      if (!found) throw new ApiError("not-found");
      found.looks += 1;
      const now = Math.floor(Date.now() / 1000);
      const base = { startedAt: now, updatedAt: now, serverNow: now, reason: null };
      if (found.looks === 1) return { ...base, stage: "waiting", state: "running" as const, lines: null, sessions: null };
      if (found.looks === 2) return { ...base, stage: "deleting", state: "running" as const, lines: null, sessions: null };
      deletedLines.add(serverId);
      return { ...base, stage: "done", state: "done" as const, lines: 12, sessions: 3 };
    },
    async stopRecording(serverId: string) {
      calls.push(`stop-recording:${serverId}`);
      const now = signedIn();
      me = {
        ...now,
        recording: (now.recording ?? []).filter((r) => r.serverId !== serverId),
      };
    },
    async withdrawOffer(offerId: string) {
      calls.push(`withdraw:${offerId}`);
      const now = signedIn();
      me = {
        ...now,
        offers: {
          ...now.offers,
          outgoing: now.offers.outgoing.filter((o) => o.id !== offerId),
        },
      };
    },
    async requestDelete() {
      calls.push("requestDelete");
      return "demo-token";
    },
    async confirmDelete(token: string) {
      calls.push(`confirmDelete:${token}`);
      me = null;
    },
  };
}

/** A pretend transcript in the shape the API gives: the file's header lines and its lines. */
/** Session 2's cleaned reading has one left-out stretch (#2568): its marker is the third line. */
const MOCK_SKIP = { line: 2, speaker: 1, fromMs: 62_000, toMs: 76_000, seconds: 14, lines: 3 };

function mockTranscript(number: number, version: TranscriptVersion, putBack = false) {
  const heard = version === "heard";
  const skipped = number === 2 && !heard;
  return {
    number,
    version,
    fileName: `the-brynwater-crossing-session-${number}-${heard ? "as-heard" : "cleaned"}.txt`,
    notes: [
      `DMbot transcript: The Brynwater Crossing, session ${number}`,
      "Started 2026-10-02 19:30 UTC, ran 1 h",
      heard
        ? "As heard: every word exactly as DMbot heard it."
        : "Cleaned: DMbot fixed the spelling of names it was sure about.",
    ],
    lines: [
      "[0:00:12] (Speaker 1) {Cerric}: We cross the river at dusk.",
      heard
        ? "[0:00:40] (Speaker 2): Kazeth draws his sword."
        : "[0:00:40] (Speaker 2): Ka'zeth draws his sword.",
      ...(heard ? ["[0:01:02] (Speaker 1) {non-game_content}: did you see the match"] : []),
      ...(skipped && !putBack ? ["[0:01:02] (Speaker 1) [14s of off-topic chat skipped]"] : []),
      ...(skipped && putBack ? ["[0:01:02] (Speaker 1): did you see the match"] : []),
    ],
    ...(skipped ? { skips: [{ ...MOCK_SKIP, putBack }], filter: { kept: 412, leftOut: putBack ? 6 : 9, putBack: putBack ? 3 : 0 } } : {}),
    // The DM may fix any spoken line of the cleaned reading (#2858); the as-heard reading has no fixes.
    // (only the spoken line; the off-topic marker has no words to fix)
    ...(heard ? {} : { viewer: { id: "pretend-dm", isDm: true }, fixable: [{ line: 1, speaker: "Speaker 2", startedMs: 40_000 }] }),
  };
}

/** Pretend house rules in the shape the API gives: the campaign's own, newest number first, then a
 * followed set's. */
function mockHouseRules() {
  return {
    name: "The Brynwater Crossing",
    fileName: "house-rules-the-brynwater-crossing.txt",
    rules: [
      {
        number: 2,
        version: 1,
        rule: "Potions are a bonus action",
        supersedes: "Drinking a potion takes an action",
        fromSet: null,
      },
      { number: 1, version: 3, rule: "Crits double the dice", supersedes: null, fromSet: null },
    ],
    sets: [
      {
        name: "Red Table",
        version: 4,
        cite: "Red Table house rules, v4",
        rules: [{ number: 1, rule: "Inspiration stacks", supersedes: null }],
      },
    ],
  };
}

/** Pretend shared homebrew in the shape the API gives: by name, the page groups it by kind. */
function mockHomebrew() {
  return {
    name: "The Brynwater Crossing",
    fileName: "homebrew-the-brynwater-crossing.txt",
    packs: [
      {
        name: "Frost Pack",
        version: 2,
        entries: [
          { kind: "spell", name: "Ice Lance", summary: "A cold bolt", text: "Cold damage." },
          { kind: "item", name: "Aurora Cloak", summary: null, text: "Shimmers." },
        ],
      },
    ],
    entries: [
      { kind: "spell", name: "Frost Lance", summary: "A bolt of ice", text: "A spear of ice hits a target within 60 feet for 3d6 cold damage." },
      { kind: "item", name: "Moon Lamp", summary: null, text: "Glows silver at night and never needs oil.", fromBook: true, legacy: false, source: "from dndbeyond.com" },
      { kind: "monster", name: "Mud Wight", summary: "Slow and sticky", text: "Slows anyone it touches.", fromBook: true, legacy: true },
    ],
  };
}

/** One imported session in each stage the API can report (#2230), for the page's tests and demos:
 * the old shape, with no stage, is covered in the tests. */
export const everyImportStage: ImportProgress = {
  sessions: [
    ...(
      [
        "cleaning",
        "checking_names",
        "finding_names",
        "waiting_for_names",
        "starting_recap",
        "writing_recap",
        "recap_ready",
        "recap_failed",
        "recap_not_written",
        "done",
        "failed",
      ] as const
    ).map((stage, i) => ({
      file: `${stage}.txt`,
      date: `2026-09-${String(i + 1).padStart(2, "0")}`,
      state: stage === "done" || stage.startsWith("recap_") ? ("done" as const) : stage === "failed" ? ("failed" as const) : ("working" as const),
      reason: null,
      stage,
      namesToAnswer: stage === "waiting_for_names" ? 3 : 0,
      namesUnchecked: false,
    })),
  ],
};
