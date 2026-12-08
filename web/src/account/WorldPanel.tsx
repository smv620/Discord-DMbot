/** @jsxImportSource preact */
// "Campaign setting" on a campaign's Settings tab (#4292, the website half of #4173 slice 2b; the same line and buttons as Discord's ⚙️ card):
// where the story is set. Kept: its name. A guess: its name with ✅ Keep it and Pick another. None: how to set one. Picking is a menu of the
// worlds the page was given (a game master's alone, never public site content) and "Somewhere of my own", which opens a field for the name.
// Each choice goes to the bot through the settings queue (Discord's own calls and words) and waits for its answer with the shared wait panel
// (#2564); the page then reads the campaign again so the line is what the bot saved. Names only. Loaded when the Settings tab opens
// (LazyPanel), shown only while WORLD_LIVE.
import { useEffect, useRef, useState } from "preact/hooks";

import { worldWords as w } from "../content/world-words";
import {
  ApiError,
  type AccountApi,
  type CampaignSettingAnswer,
  type JobProgress,
} from "./api";
import WorkProgress from "./WorkProgress";

const POLL_MS = 1500;
const POLLS = 40;
const OWN = "own";
type Choice = { key: string; label: string; description: string };
type World = { id: string; name: string; guessed: boolean } | null;
type Wait = {
  state: CampaignSettingAnswer["state"] | "sending" | "timed_out";
  since: number;
  progress?: JobProgress | null | undefined;
};
/** Discord's own words for a refusal come back as bold text; the page shows them plain. */
const plain = (note: string): string => note.replaceAll("**", "");

export default function WorldPanel({
  api,
  campaignRef,
  world,
  choices,
}: {
  api: AccountApi;
  campaignRef: string;
  world: World;
  choices: Choice[];
}) {
  const [now, setNow] = useState<World>(world);
  const [picking, setPicking] = useState(false);
  const [pick, setPick] = useState("");
  const [typed, setTyped] = useState("");
  const [wait, setWait] = useState<Wait | null>(null);
  const [said, setSaid] = useState("");
  const [problem, setProblem] = useState("");
  const live = useRef(true);
  const busyNow = useRef(false);
  useEffect(() => () => void (live.current = false), []);

  async function go(value: string): Promise<void> {
    if (!api.setCampaignSetting || !api.campaignSettingAnswer)
      return setProblem(w.failed);
    if (busyNow.current) return;
    busyNow.current = true;
    setProblem("");
    setSaid("");
    const since = Math.floor(Date.now() / 1000);
    setWait({ state: "sending", since });
    let queued = false;
    try {
      const id = await api.setCampaignSetting(campaignRef, {
        setting: "world",
        value,
      });
      queued = true;
      for (let i = 0; i < POLLS && live.current; i++) {
        await new Promise((r) => setTimeout(r, POLL_MS));
        const got = await api.campaignSettingAnswer(campaignRef, id);
        if (!live.current) return;
        if (got.state === "done") {
          setWait(null);
          setPicking(false);
          try {
            const page = await api.campaignPage?.(campaignRef);
            if (live.current && page?.settings?.world !== undefined)
              setNow(page.settings.world);
            if (live.current)
              setSaid(
                value.startsWith("keep:")
                  ? w.savedKept(page?.settings?.world?.name ?? "")
                  : w.saved(page?.settings?.world?.name ?? ""),
              );
          } catch {
            if (live.current) setProblem(w.loadFailed);
          }
          return;
        }
        if (got.state === "failed") {
          setWait(null);
          setProblem(
            got.error === "refused" && got.note ? plain(got.note) : w.failed,
          );
          try {
            // (a guess that changed under the DM: show what is there now, so the next press is on that)
            const page = await api.campaignPage?.(campaignRef);
            if (live.current && page?.settings?.world !== undefined)
              setNow(page.settings.world);
          } catch {
            /* (the words above already say it failed) */
          }
          return;
        }
        setWait({
          state: got.state === "working" ? "working" : "waiting",
          since,
          progress: got.progress,
        });
      }
      if (live.current) setWait({ state: "timed_out", since });
    } catch (error) {
      if (!live.current) return;
      if (queued) setWait({ state: "timed_out", since });
      else {
        setWait(null);
        setProblem(
          w.problems[error instanceof ApiError ? error.kind : ""] ?? w.failed,
        );
      }
    } finally {
      busyNow.current = false;
    }
  }

  // (a change that timed out may still go through, so it blocks nothing here: the DM reloads to see it)
  const busy = wait !== null && wait.state !== "timed_out";
  const value =
    pick === OWN
      ? typed.trim() === ""
        ? ""
        : `own:${typed.trim()}`
      : pick === ""
        ? ""
        : `world:${pick}`;
  return (
    <div class="stack" id="campaign-setting">
      <span class="campaign-name">{w.label}</span>
      <p>
        {now === null
          ? w.none
          : now.guessed
            ? w.guessed(now.name)
            : w.kept(now.name)}
      </p>
      <p class="small muted" role="status">
        {said}
      </p>
      <p class="warn small" role="alert">
        {problem}
      </p>
      {wait?.state === "timed_out" && <p role="status">{w.quiet}</p>}
      {wait && wait.state !== "timed_out" && (
        <WorkProgress
          stage={wait.state === "working" ? w.working : w.waiting}
          startedAt={wait.progress?.startedAt ?? wait.since}
          updatedAt={wait.progress?.updatedAt}
          serverNow={wait.progress?.serverNow}
          state={wait.progress?.state ?? "running"}
        />
      )}
      {!picking && (
        <span class="row">
          {now?.guessed && (
            <button
              type="button"
              class="button"
              aria-disabled={busy}
              onClick={() => !busy && void go(`keep:${now.id}`)}
            >
              {w.keep}
            </button>
          )}
          <button
            type="button"
            class="button secondary"
            aria-disabled={busy}
            onClick={() => !busy && setPicking(true)}
          >
            {now === null ? w.pickOne : w.pickAnother}
          </button>
        </span>
      )}
      {picking && (
        <div class="stack">
          <label class="stack">
            <span>{w.pickLabel}</span>
            <select
              value={pick}
              onChange={(e) => setPick((e.target as HTMLSelectElement).value)}
            >
              <option value="">{w.pickPlaceholder}</option>
              {choices.map((c) => (
                <option key={c.key} value={c.key}>
                  {w.option(c.label, c.description)}
                </option>
              ))}
              <option value={OWN}>{w.option(w.own, w.ownDescription)}</option>
            </select>
          </label>
          {pick === OWN && (
            <label class="stack">
              <span>{w.ownLabel}</span>
              <input
                type="text"
                value={typed}
                maxLength={80}
                placeholder={w.ownHint}
                onInput={(e) => setTyped((e.target as HTMLInputElement).value)}
              />
            </label>
          )}
          {pick === OWN && typed.trim() === "" && (
            <p class="small muted">{w.ownNeeded}</p>
          )}
          <span class="row">
            <button
              type="button"
              class="button secondary"
              onClick={() => {
                setPicking(false);
                setPick("");
                setTyped("");
              }}
            >
              {w.cancel}
            </button>
            <button
              type="button"
              class="button"
              aria-disabled={busy || value === ""}
              onClick={() => !busy && value !== "" && void go(value)}
            >
              {w.use}
            </button>
          </span>
        </div>
      )}
    </div>
  );
}
