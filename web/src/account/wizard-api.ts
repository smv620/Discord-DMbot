// The start-up wizard's API (#3956; the doors are in docs/WIZARD_DESIGN.md, section 3). In a file of its own, with its own
// pretend API (wizard-mock.ts), so the wizard page carries no weight on the other account pages. Every call names the server
// (`guild`, its Discord id as text); nothing here holds a document's words: only names, counts and choices come back.

export type WizardSlot = "lore" | "secrets" | "ruleset" | "house" | "homebrew";

export interface WizardCharacter {
  /** The character's full name. */
  full: string;
  /** The names the party calls them, each added on its own (#4300): at most 8, the list may be empty. */
  partyNames?: string[];
  /** The one name an older draft kept (#4300): read as a list of one, and no longer sent. */
  partyName?: string;
  /** The public sheet link, or "" when none was given. */
  sheetUrl: string;
  /** "pending", or the Discord id (as text) of the player. */
  player: string;
}

export interface WizardDoc {
  id: string;
  slot: WizardSlot;
  name: string;
  source: "upload" | "link" | "drive";
  pages: number;
  words: number;
  status: "ok" | "unreadable";
  /** Why a file could not be read: empty, scanned, locked, too_big or not_text. */
  reason: string;
  /** Pages that hold only pictures, from this upload's own answer (#4030). The server does not keep it: a re-read draft has none. */
  picturePages?: number;
}

export interface WizardAnswers {
  name: string;
  invite: string;
  source: "" | "dndbeyond" | "file" | "drive";
  pageTextUsed: boolean;
  characters: WizardCharacter[];
  /** The rules to play with and the fallback: "2024" or "2014". */
  target: "2024" | "2014";
  /** The rules used when the first has no answer: the other set, or "none" (core FALLBACK_NONE). */
  fallback: "2024" | "2014" | "none";
  /** The books the person ticked; null until they change a box, so an untouched step keeps the defaults (Xanathar's and Tasha's rules are on). */
  supplements: string[] | null;
  dataUse: boolean;
  skipped: number[];
  /** Step 8's published homebrew pages (#4211): dndbeyond.com addresses, at most 20. The server keeps this key in this spelling. */
  homebrew_links: string[];
  /** Step 10's world (#4292): "" (none chosen), "world:<key>" or "own:<name>". */
  world: string;
}

export interface WizardDraft {
  /** The step the person is on, 1 to 11 (the last is the finish page). */
  step: number;
  answers: WizardAnswers;
  documents: WizardDoc[];
  /** The worlds step 10 offers (#4292), as the server lists them for a DM: names only, never in the site's own files. */
  worldChoices?: { key: string; label: string; description: string }[];
  /** Whether the right-to-use box was ticked for shared material and for an uploaded ruleset. */
  rights: { shared: boolean; ruleset: boolean };
  /** Unix seconds, and the server's own clock now. */
  expiresAt: number;
  serverNow: number;
}

export type WizardFinishStage = "campaign" | "party" | "rules" | "house_homebrew" | "house" | "homebrew" | "data_use" | "lore" | "secrets" | "sure" | "clean";

export interface WizardFinish {
  state: "waiting" | "working" | "done" | "failed";
  stage: WizardFinishStage | "";
  part: number;
  ofParts: number;
  /** One of the finish run's words: plan, not-allowed, gone, no-key, failed or lost; empty when none. */
  error: string;
  /** While the lore is read (#4213): the reader's pass as one stage word, how far through it, and what it has found so far. Numbers and a word only. */
  pass: string;
  passDone: number;
  passTotal: number;
  foundNames: number;
  foundLinks: number;
  /** What could not be used, as words and counts only ("house_unreadable:2 homebrew_link_failed:1"); empty when nothing. */
  notes: string;
  /** Set once the campaign exists, so the page can link to it from then on. */
  campaignRef: string;
  /** The campaign's DM Bot channel id (as text) once the bot has made it, for the Open in Discord link; empty when there is none (#4219). */
  dmBotChannel: string;
  createdAt: number;
  movedAt: number;
  serverNow: number;
}

export interface WizardSheetRead {
  state: "waiting" | "done" | "failed";
  /** The character's name once read; the failure word otherwise (private, not_found or slow). */
  name: string;
  error: string;
}

export interface WizardPageText {
  name: string;
  characters: { full: string; partyName?: string; partyNames?: string[] }[];
}

/** The refusals the pages word: no_room, too_fast, not_allowed, expired, bad_value, too_big, rights_needed. */
export class WizardError extends Error {
  constructor(public kind: string, public key = "") {
    super(kind);
  }
}

/** A member of this server the DM can name as a character's player (#4204): the Discord id (as text, never shown), the name, and
 * whether they played with this DM in an earlier campaign on this server. */
export interface WizardMember {
  userId: string;
  name: string;
  before: boolean;
}

export interface WizardApi {
  /** The draft, or null when there is none. */
  get(guild: string): Promise<WizardDraft | null>;
  /** Make the draft (or give back the existing one). Refuses with no_room when the plan has no room. */
  start(guild: string, name: string): Promise<WizardDraft>;
  /** Merge answers into the draft and move to `step`. Refuses with bad_value (and the key) for a wrong value. */
  set(guild: string, step: number, patch: Partial<WizardAnswers>): Promise<WizardDraft>;
  skip(guild: string, step: number): Promise<WizardDraft>;
  /** Read one public sheet link: queued for the bot; `sheetState` follows it. */
  sheet(guild: string, url: string): Promise<string>;
  sheetState(guild: string, id: string): Promise<WizardSheetRead>;
  /** The optional pasted campaign page: the name and characters found by the plain reader. The text is not kept. */
  pageText(guild: string, text: string): Promise<WizardPageText>;
  /** Add one checked document: a file's bytes are checked on the server (no AI), a link or Drive file is kept as it is. */
  docAdd(guild: string, slot: WizardSlot, input: { name: string; source: "upload" | "link" | "drive"; text?: string; link?: string; data?: string }): Promise<WizardDoc>;
  docRemove(guild: string, id: string): Promise<void>;
  rights(guild: string, kind: "shared" | "ruleset"): Promise<void>;
  finish(guild: string): Promise<string>;
  finishState(guild: string): Promise<WizardFinish | null>;
  discard(guild: string): Promise<void>;
  /** This server's members, those who played with this DM here first. Rejects when the list cannot be read. */
  members(guild: string): Promise<WizardMember[]>;
}

/** The largest file the server reads, in bytes (core name_documents.MAX_DOCUMENT_BYTES); a bigger one is refused before sending. */
export const MAX_FILE_BYTES = 10 * 1024 * 1024;

/** The largest PDF the page sends, in bytes: the website takes less than Discord (100 MB), since a file goes as base64 in one request. Must match core MAX_WEB_PDF_BYTES (core/src/dmbot/web/wizard_check.py). */
export const MAX_PDF_BYTES = 50 * 1024 * 1024;

/** The size limit for a file by its name: a PDF (any case) gets MAX_PDF_BYTES, every other type MAX_FILE_BYTES. */
export function maxBytesFor(name: string): number {
  return name.toLowerCase().endsWith(".pdf") ? MAX_PDF_BYTES : MAX_FILE_BYTES;
}

/** Bytes as base64, in pieces so a big file does not overflow the call stack. */
export function toBase64(bytes: Uint8Array): string {
  let text = "";
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(text);
}

/** A new draft's answers: nothing chosen yet (the books are `null` until a box changes, so the defaults hold). */
export function emptyAnswers(): WizardAnswers {
  return { name: "", invite: "", source: "", pageTextUsed: false, characters: [], target: "2024", fallback: "2014", supplements: null, dataUse: false, skipped: [], homebrew_links: [], world: "" };
}

/** What the DM chose about helping improve DMbot (#4212): nothing is pre-selected, so there is a third state the draft's yes/no cannot hold.
 * It is kept in this tab (sessionStorage, so a reload keeps it) and "not chosen" is sent to the server as off. */
export type DataChoice = "yes" | "no" | "none";

const dataKey = (guild: string): string => `dmbot.wizard.data.${guild}`;

/** The pick kept in this tab for this server, or what the draft says when there is none (a yes is known to the server). */
export function readDataChoice(guild: string, dataUse: boolean): DataChoice {
  try {
    const kept = window.sessionStorage.getItem(dataKey(guild));
    if (kept === "yes" || kept === "no") return kept === "yes" && !dataUse ? "none" : kept;
  } catch {
    // (no storage here: the draft's yes still shows, a no shows as not chosen)
  }
  return dataUse ? "yes" : "none";
}

export function keepDataChoice(guild: string, choice: DataChoice): void {
  try {
    if (choice === "none") window.sessionStorage.removeItem(dataKey(guild));
    else window.sessionStorage.setItem(dataKey(guild), choice);
  } catch {
    // (no storage here: the pick lasts while the wizard is open)
  }
}
