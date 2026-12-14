/** @jsxImportSource preact */
// "Draw an area" under a map's pins (#5535, MapBot slice 5c-2): the DM picks one of the campaign's area places (a forest, a region),
// adds points round its edge in order (a tap on the picture adds one; the rows here are the way without a pointer) and saves.
// DM only, behind MAP_WORKBENCH_LIVE. The picture, its taps and the drawn shape live in MapPins; this is the panel. Taking an outline
// off, and a place that stopped being an area, are in place too (#5541, 5c-3).
import { useState } from "preact/hooks";

import { mapAreaWords as w } from "../content/map-area-words";
import { ApiError, type AccountApi, type ApiErrorKind, type MapPlace } from "./api";

export const AREA_MAX_POINTS = 60; // the same number as the door's text shape (migration 0690) and the bot

export type Drawing = { place: string; points: [number, number][] };

const refusals: Partial<Record<ApiErrorKind, string>> = {
  "map-no-area": w.noArea,
  "map-area-too-few": w.needThree,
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

export default function MapArea({
  api,
  campaignRef,
  map,
  places,
  more,
  drawing,
  setDrawing,
  changed,
}: {
  api: AccountApi;
  campaignRef: string;
  map: string;
  places: MapPlace[];
  more: boolean;
  drawing: Drawing | null;
  setDrawing: (next: Drawing | null) => void;
  changed: () => void; // an outline was saved or put back: read the map again
}) {
  const [busy, setBusy] = useState(false);
  const [badNumber, setBadNumber] = useState(false);
  const [said, setSaid] = useState<{ ok: boolean; text: string; batch: number | null; back?: string } | null>(null);
  const open = drawing !== null;
  const points = drawing?.points ?? [];
  // A place that is no longer an area keeps its outline on the list, with only Remove offered (#5541); it fails closed.
  const listed = places.filter((p) => p.current || p.outlined);
  const picked = places.find((p) => p.id === drawing?.place);
  const ended = open && drawing.place !== "" && picked?.current !== true;

  function pick(id: string): void {
    setSaid(null);
    const place = places.find((p) => p.id === id);
    // (a place that is already outlined starts from its shape, so the DM can fix an edge instead of drawing it again;
    // a place that is no longer an area starts with no points, so its old outline is not drawn and a tap adds nothing)
    const line: [number, number][] = [];
    if (place?.current !== false) for (let i = 0; place?.points && i + 1 < place.points.length; i += 2) line.push([place.points[i]!, place.points[i + 1]!]);
    setDrawing({ place: id, points: line });
  }

  function change(next: [number, number][]): void {
    if (drawing) setDrawing({ ...drawing, points: next });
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
    if (!drawing || !api.outlineMapArea) return;
    if (points.length < 3) return setSaid({ ok: false, text: w.needThree, batch: null });
    setBusy(true);
    setSaid(null);
    try {
      const made = await api.outlineMapArea(campaignRef, map, drawing.place, points);
      setSaid({ ok: true, text: w.saved(places.find((p) => p.id === drawing.place)?.name ?? ""), batch: made.batch });
      setDrawing(null);
      changed();
    } catch (error) {
      setSaid({ ok: false, text: (error instanceof ApiError && refusals[error.kind]) || w.couldNot, batch: null });
    } finally {
      setBusy(false);
    }
  }

  async function removeArea(): Promise<void> {
    if (!drawing || !api.clearMapArea) return;
    setBusy(true);
    setSaid(null);
    try {
      const made = await api.clearMapArea(campaignRef, map, drawing.place);
      setSaid({ ok: true, text: w.removed, batch: made.batch, back: w.putBack });
      setDrawing(null);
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
        <button type="button" class="button secondary" aria-expanded={open} onClick={() => { setSaid(null); setDrawing(open ? null : { place: "", points: [] }); }}>
          {open ? w.close : w.button}
        </button>
      </p>
      {open && (
        <fieldset class="stack" aria-label={w.heading} aria-busy={busy}>
          <p class="small">{w.how}</p>
          <p class="small">{w.howTyped}</p>
          {listed.length === 0 ? (
            <p class="muted">{w.noPlaces}</p>
          ) : (
            <label>
              {w.pickPlace}
              <select value={drawing!.place} disabled={busy} onChange={(e) => pick((e.currentTarget as HTMLSelectElement).value)}>
                <option value="">{w.choosePlace}</option>
                {listed.map((p) => (
                  <option key={p.id} value={p.id}>{`${p.name}${p.outlined ? w.outlinedMark : ""}${p.pinned ? w.pinnedMark : ""}${p.current ? "" : w.ended}`}</option>
                ))}
              </select>
            </label>
          )}
          {more && <p class="small muted" role="status">{w.more}</p>}
          {drawing!.place !== "" && ended && <p class="small" role="status">{w.endedLine}</p>}
          {drawing!.place !== "" && !ended && (
            <div class="stack">
              <h4 class="small">{w.points}</h4>
              {points.length === 0 && <p class="muted" role="status">{w.noPoints}</p>}
              {points.length > 0 && <p class="small" role="status">{w.soFar(points.length)}</p>}
              {points.length > 0 && points.length < 3 && <p class="muted" role="status">{w.needThree}</p>}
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
              {points.length >= AREA_MAX_POINTS && <p class="small">{w.full(AREA_MAX_POINTS)}</p>}
              <p class="row">
                <button type="button" class="button secondary" disabled={points.length >= AREA_MAX_POINTS} onClick={() => change([...points, points.length ? [...points[points.length - 1]!] as [number, number] : [0.5, 0.5]])}>{w.addPoint}</button>
                <button type="button" class="button secondary" disabled={points.length === 0} onClick={() => change(points.slice(0, -1))}>{w.removeLast}</button>
                <button type="button" class="button secondary" disabled={points.length === 0} onClick={() => change([])}>{w.clear}</button>
              </p>
              <p class="row">
                <button type="button" class="button" disabled={busy} onClick={() => void save()}>{busy ? w.saving : w.save}</button>
                <button type="button" class="button secondary" disabled={busy} onClick={() => { setDrawing(null); setSaid(null); }}>{w.cancel}</button>
                {picked?.outlined && api.clearMapArea && (
                  <button type="button" class="button secondary" disabled={busy} onClick={() => void removeArea()}>{busy ? w.removing : w.removeArea}</button>
                )}
              </p>
            </div>
          )}
          {drawing!.place !== "" && ended && picked?.outlined && api.clearMapArea && (
            <p class="row">
              <button type="button" class="button secondary" disabled={busy} onClick={() => void removeArea()}>{busy ? w.removing : w.removeArea}</button>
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
