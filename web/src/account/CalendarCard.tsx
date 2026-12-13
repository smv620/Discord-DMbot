/** @jsxImportSource preact */
// The 📅 Calendar card on a campaign's page (#5464): a game master or a player reads the campaign's calendar (its months and festival
// days in order, the leap rule, the weekdays, and where today falls), as lines worded by core, the same words as Discord's button. The page
// counts no dates: every line is core's, shown as it comes. Nothing is changed or kept. Its own file, fetched only when the page shows it.
import { useEffect, useRef, useState } from "preact/hooks";

import { calendarCardWords as words } from "../content/calendar-card-words";
import { ApiError, type AccountApi } from "./api";
import SavingWait from "./SavingWait";

export default function CalendarCard({ api, campaignRef }: { api: AccountApi; campaignRef: string }) {
  const [lines, setLines] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  // A second press while one is with DMbot is ignored; an answer asked for an earlier campaign is dropped.
  const flight = useRef(false);
  const live = useRef(true);
  const now = useRef(campaignRef);
  now.current = campaignRef;
  useEffect(() => () => void (live.current = false), []);
  useEffect(() => {
    setLines(null);
    setProblem(null);
  }, [campaignRef]);

  async function show(): Promise<void> {
    if (flight.current || !api.calendarCard) return;
    const asked = campaignRef;
    flight.current = true;
    setBusy(true);
    setProblem(null);
    try {
      const got = await api.calendarCard(asked);
      if (live.current && now.current === asked) setLines(got);
    } catch (error) {
      if (live.current && now.current === asked) {
        setLines(null);
        setProblem(error instanceof ApiError && error.kind === "not-found" ? words.notFound : words.failed);
      }
    } finally {
      flight.current = false;
      if (live.current) setBusy(false);
    }
  }

  return (
    <section class="stack" aria-labelledby="calendar-card-heading">
      <h3 id="calendar-card-heading">{words.heading}</h3>
      <p class="muted">{words.lead}</p>
      {lines === null ? (
        <button type="button" class="button secondary" disabled={busy} onClick={() => void show()}>
          {words.button}
        </button>
      ) : (
        <button type="button" class="button secondary" onClick={() => setLines(null)}>
          {words.hide}
        </button>
      )}
      <SavingWait active={busy} stage={words.stage} whatToDo={words.slow} />
      {problem && (
        <p role="alert" class="warn">
          {problem}
        </p>
      )}
      {lines && (
        <ul class="stack" aria-label={words.heading}>
          {lines.map((line, i) => (
            <li key={i}>{line.includes(words.today) ? <strong>{line}</strong> : line}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
