/** @jsxImportSource preact */
// The DM's marks of the day on a campaign's Settings (#5420, page half of #5416): the marks core words, a form to mark today and a button
// to take one away, as 📌 Mark today does in Discord. The page works out nothing about dates: every mark and every problem is core's own
// words, shown as they come. DM's own view only (the read answers a player with none); its own file, fetched only when a game master opens
// Settings. Drawn only behind MARKS_LIVE. Only a DM is ever given it: CampaignSettings draws it from the DM-only settings read, since core's marks
// read answers a player with an empty list, never an error. With no game clock core's own sentence says so when a mark is set.
import { useEffect, useRef, useState } from "preact/hooks";

import { MARKS_LIVE } from "../content/marks-switch";
import { marksWords as w } from "../content/marks-words";
import { ApiError, type AccountApi, type ClockMark } from "./api";

type Said = { ok: boolean; text: string };

export default function MarksPanel({ api, campaignRef }: { api: AccountApi; campaignRef: string }) {
  const [marks, setMarks] = useState<ClockMark[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [words, setWords] = useState("");
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<Said | null>(null);
  const live = useRef(true);
  useEffect(() => () => void (live.current = false), []);

  async function load(): Promise<void> {
    if (!api.clockMarks) return;
    try {
      const got = await api.clockMarks(campaignRef);
      if (!live.current) return;
      setMarks(got);
      setFailed(false);
    } catch (error) {
      // Not a game master (or no clock): nothing to show.
      if (error instanceof ApiError && (error.kind === "not-found" || error.kind === "not-allowed")) setMarks(null);
      else if (live.current) setFailed(true);
    }
  }
  useEffect(() => {
    setMarks(null);
    setSaid(null);
    void load();
  }, [api, campaignRef]);

  async function run(job: () => Promise<void>, ok: string): Promise<void> {
    if (busy) return;
    setBusy(true);
    setSaid(null);
    try {
      await job();
      setSaid({ ok: true, text: ok });
      setWords("");
    } catch (error) {
      const kind = error instanceof ApiError ? error.kind : "";
      // A refusal arrives as core's own sentence: shown as it is, so the DM learns what to type.
      const text = kind === "clock-mark" && error instanceof ApiError && error.note ? error.note : kind === "not-allowed" ? w.notAllowed : w.couldNot;
      setSaid({ ok: false, text });
    } finally {
      setBusy(false);
      // Read again after every outcome: the bot may have applied a change that failed on the way back.
      if (live.current) void load();
    }
  }

  if (!MARKS_LIVE || !api.clockMarks || !api.setClockMark) return null;
  if (failed && !marks)
    return (
      <div class="stack">
        <h3>{w.heading}</h3>
        <p role="alert" class="warn">{w.loadFailed}</p>
      </div>
    );
  if (!marks) return null;
  const label = (m: ClockMark): string => (m.cycle === "season" ? w.labelSeason : w.labelMoon);
  return (
    <div class="stack">
      <h3>{w.heading}</h3>
      <p>{w.lead}</p>
      {marks.length === 0 ? (
        <p class="muted">{w.none}</p>
      ) : (
        <ul class="stack">
          {marks.map((m) => (
            <li key={m.cycle} class="row">
              <span>
                <strong>{label(m)}:</strong> {m.words}
              </span>
              {api.clearClockMark && (
                <button type="button" class="button secondary" disabled={busy} onClick={() => void run(() => api.clearClockMark!(campaignRef, m.cycle), w.cleared)}>
                  {w.clear}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      <form
        class="stack"
        onSubmit={(e) => {
          e.preventDefault();
          const clean = words.trim();
          if (clean) void run(() => api.setClockMark!(campaignRef, clean), w.saved(clean));
        }}
      >
        <label>
          {w.formLabel}
          <input type="text" maxLength={60} value={words} placeholder={w.hint} disabled={busy} onInput={(e) => setWords((e.currentTarget as HTMLInputElement).value)} />
        </label>
        <button type="submit" class="button" disabled={busy || words.trim() === ""}>
          {w.button}
        </button>
      </form>
      {said && (
        <p role={said.ok ? "status" : "alert"} class={said.ok ? "small" : "warn"}>
          {said.text}
        </p>
      )}
    </div>
  );
}
