/** @jsxImportSource preact */
// "Trace a road" under a map's pins (#5530, MapBot slice 5b-2): the DM picks one of the campaign's roads that has a place on this map,
// adds points in order (a tap on the picture adds one; the rows here are the way without a pointer) and saves. DMbot then measures
// along the line. DM only, behind MAP_WORKBENCH_LIVE. The picture, its taps and the drawn line live in MapPins; this is the panel.
import { useState } from "preact/hooks";

import { mapTraceWords as w } from "../content/map-trace-words";
import { ApiError, type AccountApi, type ApiErrorKind, type MapRoad } from "./api";

export const TRACE_MAX_POINTS = 60; // the same number as the door's text shape (migration 0689) and the bot

export type Tracing = { road: string; points: [number, number][] };

const refusals: Partial<Record<ApiErrorKind, string>> = {
  "map-no-road": w.noRoad,
  "map-too-few": w.needTwo,
  "map-not-yet": w.notYet,
  gone: w.gone,
  "not-allowed": w.notAllowed,
  "still-waiting": w.slow,
};

// A typed percent as a fraction of the picture, or null when it is not a number from 0 to 100.
function fraction(percent: string): number | null {
  const n = Number(percent);
  return percent.trim() === "" || !Number.isFinite(n) || n < 0 || n > 100 ? null : Math.round(n * 100) / 10000;
}

const percent = (f: number): string => String(Math.round(f * 1000) / 10);

export default function MapTrace({
  api,
  campaignRef,
  map,
  roads,
  tracing,
  setTracing,
  changed,
}: {
  api: AccountApi;
  campaignRef: string;
  map: string;
  roads: MapRoad[];
  tracing: Tracing | null;
  setTracing: (next: Tracing | null) => void;
  changed: () => void; // the lines were saved or put back: read them again
}) {
  const [busy, setBusy] = useState(false);
  const [badNumber, setBadNumber] = useState(false); // a typed number outside 0 to 100 was refused: say so
  // `road`: a saved road, whose words are made from the next read of the roads (its length is only known then)
  const [said, setSaid] = useState<{ ok: boolean; text: string; batch: number | null; road?: string; back?: string } | null>(null);
  const open = tracing !== null;
  const points = tracing?.points ?? [];
  // A road that is no longer a road (its trace kept, its line not on the list any more) shows only Remove (#5533).
  const listed = roads.filter((r) => r.current || r.traced);
  const picked = roads.find((r) => r.id === tracing?.road);
  // (fails closed: a picked road that is not on the list any more is shown as ended, with only Remove)
  const ended = tracing !== null && tracing.road !== "" && picked?.current !== true;

  function pick(id: string): void {
    setSaid(null);
    const road = roads.find((r) => r.id === id);
    // (a road that is already traced starts from its line, so the DM can fix a bend instead of drawing it again;
    // a road that ended starts with no points, so its old line is not drawn and a tap adds nothing)
    const line: [number, number][] = [];
    if (road?.current !== false) for (let i = 0; road?.points && i + 1 < road.points.length; i += 2) line.push([road.points[i]!, road.points[i + 1]!]);
    setTracing({ road: id, points: line });
  }

  function change(next: [number, number][]): void {
    if (tracing) setTracing({ ...tracing, points: next });
    setSaid(null);
  }

  function edit(index: number, axis: 0 | 1, value: string): void {
    const f = fraction(value);
    setBadNumber(f === null);
    if (f === null) return;
    change(points.map((p, i) => (i === index ? (axis === 0 ? [f, p[1]] : [p[0], f]) : p) as [number, number]));
  }

  function swap(index: number, by: -1 | 1): void {
    const next = [...points];
    const other = index + by;
    if (other < 0 || other >= next.length) return;
    [next[index], next[other]] = [next[other]!, next[index]!];
    change(next);
  }

  async function save(): Promise<void> {
    if (!tracing || !api.traceMapRoad) return;
    if (points.length < 2) return setSaid({ ok: false, text: w.needTwo, batch: null });
    setBusy(true);
    setSaid(null);
    try {
      const made = await api.traceMapRoad(campaignRef, map, tracing.road, points);
      setSaid({ ok: true, text: w.savedPlain(roads.find((r) => r.id === tracing.road)?.label ?? ""), batch: made.batch, road: tracing.road });
      setTracing(null);
      changed();
    } catch (error) {
      setSaid({ ok: false, text: (error instanceof ApiError && refusals[error.kind]) || w.couldNot, batch: null });
    } finally {
      setBusy(false);
    }
  }

  async function removeTrace(): Promise<void> {
    if (!tracing || !api.clearMapTrace) return;
    setBusy(true);
    setSaid(null);
    try {
      const made = await api.clearMapTrace(campaignRef, map, tracing.road);
      setSaid({ ok: true, text: w.removed, batch: made.batch, back: w.putBack });
      setTracing(null);
      changed();
    } catch (error) {
      setSaid({ ok: false, text: (error instanceof ApiError && refusals[error.kind]) || w.couldNot, batch: null });
    } finally {
      setBusy(false);
    }
  }

  async function undo(batch: number, back: string = w.undone): Promise<void> {
    if (!api.changeMaps) return;
    setBusy(true);
    try {
      await api.changeMaps(campaignRef, { action: "undo", batch });
      setSaid({ ok: true, text: back, batch: null });
      changed();
    } catch {
      setSaid({ ok: false, text: w.undoCouldNot, batch: null });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div class="stack">
      <p class="small">
        <button type="button" class="button secondary" aria-expanded={open} onClick={() => { setSaid(null); setTracing(open ? null : { road: "", points: [] }); }}>
          {open ? w.close : w.button}
        </button>
      </p>
      {open && (
        <fieldset class="stack" aria-label={w.heading} aria-busy={busy}>
          <p class="small">{w.how}</p>
          {listed.length === 0 ? (
            <p class="muted">{w.noRoads}</p>
          ) : (
            <label>
              {w.pickRoad}
              <select value={tracing!.road} onChange={(e) => pick((e.currentTarget as HTMLSelectElement).value)}>
                <option value="">{w.chooseRoad}</option>
                {listed.map((r) => (
                  <option key={r.id} value={r.id}>{`${r.label}${r.traced ? w.tracedMark : ""}${r.lengthWords ? `, ${r.lengthWords}` : ""}${r.current ? "" : w.ended}`}</option>
                ))}
              </select>
            </label>
          )}
          {tracing!.road !== "" && ended && <p class="small" role="status">{w.endedLine}</p>}
          {tracing!.road !== "" && !ended && (
            <div class="stack">
              <h4 class="small">{w.points}</h4>
              {points.length === 0 && <p class="muted" role="status">{w.noPoints}</p>}
              {points.length === 1 && <p class="muted" role="status">{w.needTwo}</p>}
              {badNumber && <p class="warn" role="status">{w.badPercent}</p>}
              {points.length > 0 && <p class="small muted">{w.restart}</p>}
              <ol class="stack">
                {points.map((p, i) => (
                  <li key={i} class="row">
                    <label>
                      {w.across(i + 1)}
                      <input type="number" min="0" max="100" step="0.1" value={percent(p[0])} onInput={(e) => edit(i, 0, (e.currentTarget as HTMLInputElement).value)} />
                    </label>
                    <label>
                      {w.down(i + 1)}
                      <input type="number" min="0" max="100" step="0.1" value={percent(p[1])} onInput={(e) => edit(i, 1, (e.currentTarget as HTMLInputElement).value)} />
                    </label>
                    <button type="button" class="button secondary" aria-label={w.up(i + 1)} disabled={i === 0} onClick={() => swap(i, -1)}>↑</button>
                    <button type="button" class="button secondary" aria-label={w.later(i + 1)} disabled={i === points.length - 1} onClick={() => swap(i, 1)}>↓</button>
                    <button type="button" class="button secondary" aria-label={w.remove(i + 1)} onClick={() => change(points.filter((_, j) => j !== i))}>✕</button>
                  </li>
                ))}
              </ol>
              {points.length >= TRACE_MAX_POINTS && <p class="small">{w.full(TRACE_MAX_POINTS)}</p>}
              <p class="row">
                <button type="button" class="button secondary" disabled={points.length >= TRACE_MAX_POINTS} onClick={() => change([...points, points.length ? [...points[points.length - 1]!] as [number, number] : [0.5, 0.5]])}>{w.addPoint}</button>
                <button type="button" class="button secondary" disabled={points.length === 0} onClick={() => change(points.slice(0, -1))}>{w.removeLast}</button>
                <button type="button" class="button secondary" disabled={points.length === 0} onClick={() => change([])}>{w.clear}</button>
              </p>
              <p class="row">
                <button type="button" class="button" disabled={busy} onClick={() => void save()}>{busy ? w.saving : w.save}</button>
                <button type="button" class="button secondary" disabled={busy} onClick={() => { setTracing(null); setSaid(null); }}>{w.cancel}</button>
                {picked?.traced && (
                  <button type="button" class="button secondary" disabled={busy} onClick={() => void removeTrace()}>{busy ? w.removing : w.removeTrace}</button>
                )}
              </p>
            </div>
          )}
          {tracing!.road !== "" && ended && picked?.traced && (
            <p class="row">
              <button type="button" class="button secondary" disabled={busy} onClick={() => void removeTrace()}>{busy ? w.removing : w.removeTrace}</button>
            </p>
          )}
        </fieldset>
      )}
      {said && (
        <p class={said.ok ? "small" : "warn"} role={said.ok ? "status" : "alert"}>
          {said.text}
          {said.ok && said.batch !== null && (
            <>
              {" "}{w.wrong}{" "}
              <button type="button" class="button secondary" disabled={busy} onClick={() => void undo(said.batch!, said.back)}>{busy ? w.undoing : w.undo}</button>
            </>
          )}
        </p>
      )}
    </div>
  );
}
