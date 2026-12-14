/** @jsxImportSource preact */
// The "Pins and scale" panel under a map on the Maps page (#4672): the picture with DMbot's pins drawn on it, what DMbot knows of the
// map's scale, grid and north, and every mark with what it points to. Read only, DM only, behind MAP_PINS_LIVE. Paths and areas are
// listed, never drawn. Nothing here is shown to the players, and no id is ever shown.
import { useEffect, useState } from "preact/hooks";

import { mapPinsWords as w } from "../content/map-pins-words";
import { MAP_WORKBENCH_LIVE } from "../content/map-workbench-switch";
import { mapWorkbenchWords as bw } from "../content/map-workbench-words";
import { ApiError, type AccountApi, type ApiErrorKind, type MapFeatures, type MapItem } from "./api";
import MapArea, { AREA_MAX_POINTS, type Drawing } from "./MapArea";
import MapTrace, { TRACE_MAX_POINTS, type Tracing } from "./MapTrace";

// What each refusal of the scale says; anything else is the general "nothing changed".
const scaleRefusals: Partial<Record<ApiErrorKind, string>> = {
  "map-same-point": bw.sameBy,
  "map-bad-distance": bw.badDistance,
  "map-no-size": bw.noSize,
  "map-not-yet": bw.notYet,
  gone: bw.gone,
  "not-allowed": bw.notAllowed,
  "still-waiting": bw.slow,
};

// What each refusal of a moved pin says (#5528); anything else is the general "nothing changed".
const moveRefusals: Partial<Record<ApiErrorKind, string>> = {
  "map-no-pin": bw.noPin,
  "map-not-yet": bw.notYet,
  gone: bw.gone,
  "not-allowed": bw.notAllowed,
  "still-waiting": bw.slowMove,
};

type PinRow = MapFeatures["features"][number];

// Where a tap landed on the picture, as percents across and down to one decimal; null when the picture has no size yet.
function spotOf(event: MouseEvent): [string, string] | null {
  const box = (event.currentTarget as HTMLElement).getBoundingClientRect();
  if (box.width === 0 || box.height === 0) return null;
  return [
    Math.min(100, Math.max(0, ((event.clientX - box.left) / box.width) * 100)).toFixed(1),
    Math.min(100, Math.max(0, ((event.clientY - box.top) / box.height) * 100)).toFixed(1),
  ];
}

// A typed percent as a fraction of the picture, or null when it is not a number from 0 to 100.
function fraction(percent: string): number | null {
  const n = Number(percent);
  return percent.trim() === "" || !Number.isFinite(n) || n < 0 || n > 100 ? null : Math.round(n * 100) / 10000;
}

// A line's points for an SVG polyline drawn on a 0 to 100 square (the picture's own stretch).
function linePoints(flat: number[]): string {
  const out: string[] = [];
  for (let i = 0; i + 1 < flat.length; i += 2) out.push(`${flat[i]! * 100},${flat[i + 1]! * 100}`);
  return out.join(" ");
}

function sayTarget(f: MapFeatures["features"][number]): string {
  if (f.targetKind === null || f.target === null) return w.unmatched;
  if (f.targetKind === "place") return w.place(f.target);
  if (f.targetKind === "road") return w.road(f.target);
  return w.areaName(f.target);
}

export default function MapPins({ api, campaignRef, map }: { api: AccountApi; campaignRef: string; map: MapItem }) {
  const [data, setData] = useState<MapFeatures | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [picture, setPicture] = useState(true); // (a picture that cannot load hides; the lists still show)
  const [setting, setSetting] = useState(false); // the "Set the scale" panel is open
  const [spots, setSpots] = useState<[string, string, string, string]>(["", "", "", ""]); // two points, as percents
  const [next, setNext] = useState<0 | 1 | null>(0); // which point a click on the picture sets
  const [distance, setDistance] = useState("");
  const [unit, setUnit] = useState<"feet" | "miles">("miles");
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<{ ok: boolean; text: string; batch: number | null } | null>(null);
  const [tracing, setTracing] = useState<Tracing | null>(null); // the "Trace a road" panel is open, with the line so far (#5530)
  const [drawing, setDrawing] = useState<Drawing | null>(null); // the "Draw an area" panel is open, with the outline so far (#5535)
  const [moving, setMoving] = useState<string | null>(null); // the pin whose "Move" panel is open (#5528)
  const [moveSpot, setMoveSpot] = useState<[string, string]>(["", ""]); // where the DM puts it, as percents
  const [moveBusy, setMoveBusy] = useState(false);
  const [moveSaid, setMoveSaid] = useState<{ ok: boolean; text: string; batch: number | null } | null>(null);

  useEffect(() => {
    let live = true;
    if (!api.mapFeatures) return;
    api
      .mapFeatures(campaignRef, map.id)
      .then((got) => live && setData(got))
      .catch((error) => live && setProblem(error instanceof ApiError && error.kind === "not-allowed" ? w.notDm : w.failed));
    return () => {
      live = false;
    };
  }, [api, campaignRef, map.id]);

  const workbench = MAP_WORKBENCH_LIVE && api.setMapScale !== undefined;
  const movable = MAP_WORKBENCH_LIVE && api.moveMapPin !== undefined;
  const traceable = MAP_WORKBENCH_LIVE && api.traceMapRoad !== undefined;
  const areable = MAP_WORKBENCH_LIVE && api.outlineMapArea !== undefined;
  // (only one of "Set the scale", "Move", "Trace a road" and "Draw an area" is open at a time)
  function startTracing(next: Tracing | null): void {
    if (next) {
      setSetting(false);
      setMoving(null);
      setDrawing(null);
    }
    setTracing(next);
  }
  function startDrawing(next: Drawing | null): void {
    if (next) {
      setSetting(false);
      setMoving(null);
      setTracing(null);
    }
    setDrawing(next);
  }

  function click(event: MouseEvent): void {
    if (drawing !== null) {
      // (a tap adds the next point round the edge; with no place picked yet a tap does nothing)
      const hit = busy ? null : spotOf(event);
      // (a place that is no longer an area takes no points: only Remove is offered for it)
      const pickedPlace = places.find((p) => p.id === drawing.place);
      if (drawing.place !== "" && pickedPlace?.current === true && hit && drawing.points.length < AREA_MAX_POINTS) {
        setDrawing({ ...drawing, points: [...drawing.points, [Number(hit[0]) / 100, Number(hit[1]) / 100]] });
      }
      return;
    }
    if (tracing !== null) {
      // (a tap adds the next point of the road; with no road picked yet a tap does nothing)
      const hit = busy ? null : spotOf(event);
      // (a road that is no longer a road takes no points: only Remove is offered for it)
      const pickedRoad = roads.find((r) => r.id === tracing.road);
      if (tracing.road !== "" && pickedRoad?.current === true && hit && tracing.points.length < TRACE_MAX_POINTS) {
        setTracing({ ...tracing, points: [...tracing.points, [Number(hit[0]) / 100, Number(hit[1]) / 100]] });
      }
      return;
    }
    if (moving !== null) {
      const hit = moveBusy ? null : spotOf(event);
      if (hit) setMoveSpot(hit);
      return;
    }
    if (!setting || busy || next === null) return; // both points set: a stray tap moves nothing
    const hit = spotOf(event);
    if (!hit) return;
    const [across, down] = hit;
    const at = next * 2;
    setSpots((was) => {
      const now: [string, string, string, string] = [...was];
      now[at] = across;
      now[at + 1] = down;
      return now;
    });
    setNext(next === 0 ? 1 : null);
  }

  // Read the scale again after a change, without holding the buttons: a read that fails leaves what is shown.
  function refresh(): void {
    void api.mapFeatures?.(campaignRef, map.id).then(setData, () => undefined);
  }

  async function saveScale(): Promise<void> {
    const ends = spots.map(fraction);
    const far = Number(distance);
    if (ends.some((e) => e === null) || !api.setMapScale) return setSaid({ ok: false, text: bw.needPoints, batch: null });
    if (!(Math.round(far * 100) > 0 && far < 1e6)) return setSaid({ ok: false, text: bw.badDistance, batch: null });
    setBusy(true);
    setSaid(null);
    try {
      const made = await api.setMapScale(campaignRef, map.id, { ends: ends as [number, number, number, number], distance: far, unit });
      setSaid({ ok: true, text: bw.saved(String(far), unit), batch: made.batch });
      refresh();
    } catch (error) {
      setSaid({ ok: false, text: (error instanceof ApiError && scaleRefusals[error.kind]) || bw.couldNot, batch: null });
    } finally {
      setBusy(false);
    }
  }

  // Opens the Move panel for one pin; only one of "Set the scale" and "Move" is open at a time (#5528).
  function openMove(id: string): void {
    setSetting(false);
    setTracing(null);
    setDrawing(null);
    setMoving(id);
    setMoveSpot(["", ""]);
    setMoveSaid(null);
  }

  async function saveMove(pin: PinRow): Promise<void> {
    const at = moveSpot.map(fraction);
    if (at.some((e) => e === null) || !api.moveMapPin) return setMoveSaid({ ok: false, text: bw.needSpot, batch: null });
    setMoveBusy(true);
    setMoveSaid(null);
    try {
      const made = await api.moveMapPin(campaignRef, map.id, { pin: pin.id, at: [at[0]!, at[1]!] });
      setMoveSaid({ ok: true, text: bw.moved(pin.label), batch: made.batch });
      setMoving(null);
      setMoveSpot(["", ""]);
      refresh();
    } catch (error) {
      setMoveSaid({ ok: false, text: (error instanceof ApiError && moveRefusals[error.kind]) || bw.couldNot, batch: null });
    } finally {
      setMoveBusy(false);
    }
  }

  async function undoMove(batch: number): Promise<void> {
    if (!api.changeMaps) return;
    setMoveBusy(true);
    try {
      await api.changeMaps(campaignRef, { action: "undo", batch });
      setMoveSaid({ ok: true, text: bw.movedBack, batch: null });
      refresh();
    } catch {
      setMoveSaid({ ok: false, text: bw.undoCouldNot, batch: null });
    } finally {
      setMoveBusy(false);
    }
  }

  async function undoScale(batch: number): Promise<void> {
    if (!api.changeMaps) return;
    setBusy(true);
    try {
      await api.changeMaps(campaignRef, { action: "undo", batch });
      setSaid({ ok: true, text: bw.undone, batch: null });
      refresh();
    } catch {
      setSaid({ ok: false, text: bw.undoCouldNot, batch: null });
    } finally {
      setBusy(false);
    }
  }

  if (problem) return <p class="warn" role="alert">{problem}</p>;
  if (!data) return <p class="muted" role="status">{w.loading}</p>;

  const pins = data.features.filter((f) => f.shape === "pin");
  const roads = data.roads ?? [];
  const places = data.places ?? [];
  const scale = data.scale === null ? w.noScale : w.scale(data.scale.unit, w.from[data.scale.from] ?? "");
  const grid =
    data.grid.kind === "none" ? null : data.grid.from ? w.grid(data.grid.kind, w.from[data.grid.from] ?? "") : `Grid: ${data.grid.kind}.`;
  const north = data.north.from === "assumed" ? w.northAssumed : w.north(data.north.angle, w.from[data.north.from] ?? "");

  return (
    <section class="stack" aria-labelledby={`pins-${map.id}`}>
      <h3 id={`pins-${map.id}`}>{w.heading}</h3>
      <p class="small">{w.privacy}</p>
      {picture && (
        <div style={`position: relative; max-width: 100%${setting || moving !== null || tracing !== null || drawing !== null ? "; cursor: crosshair" : ""}`} onClick={click}>
          <img src={map.openUrl} alt={map.title} style="max-width: 100%; display: block" onError={() => setPicture(false)} />
          {setting &&
            ([0, 2] as const).map((at) => {
              const x = fraction(spots[at]!);
              const y = fraction(spots[at + 1]!);
              return x === null || y === null ? null : (
                <span
                  key={`scale-${at}`}
                  aria-hidden="true"
                  style={`position: absolute; left: ${x * 100}%; top: ${y * 100}%; transform: translate(-50%, -50%); padding: 0 0.35em; font-weight: bold; background: Canvas; color: CanvasText; border: 2px solid currentColor; border-radius: 0.3em`}
                >
                  {at / 2 + 1}
                </span>
              );
            })}
          {moving !== null &&
            (() => {
              const x = fraction(moveSpot[0]);
              const y = fraction(moveSpot[1]);
              return x === null || y === null ? null : (
                <span
                  aria-hidden="true"
                  style={`position: absolute; left: ${x * 100}%; top: ${y * 100}%; transform: translate(-50%, -50%); padding: 0 0.35em; font-weight: bold; background: Canvas; color: CanvasText; border: 2px solid currentColor; border-radius: 0.3em`}
                >
                  ✕
                </span>
              );
            })()}
          {(roads.some((r) => r.traced) || places.some((p) => p.outlined) || (tracing !== null && tracing.points.length > 0) || (drawing !== null && drawing.points.length > 0)) && (
            <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true" style="position: absolute; left: 0; top: 0; width: 100%; height: 100%; pointer-events: none">
              {roads.map((r) => r.traced && r.points && r.id !== tracing?.road && (
                <polyline key={r.id} points={linePoints(r.points)} fill="none" stroke="currentColor" stroke-width="0.6" vector-effect="non-scaling-stroke" />
              ))}
              {places.map((p) => p.outlined && p.points && p.id !== drawing?.place && (
                <polygon key={p.id} points={linePoints(p.points)} fill="currentColor" fill-opacity="0.12" stroke="currentColor" stroke-width="0.6" vector-effect="non-scaling-stroke" />
              ))}
              {drawing !== null && drawing.points.length > 0 && (
                <polygon points={linePoints(drawing.points.flat())} fill="currentColor" fill-opacity="0.12" stroke="currentColor" stroke-width="0.6" stroke-dasharray="2 1" vector-effect="non-scaling-stroke" />
              )}
              {tracing !== null && tracing.points.length > 0 && (
                <polyline points={linePoints(tracing.points.flat())} fill="none" stroke="currentColor" stroke-width="0.6" stroke-dasharray="2 1" vector-effect="non-scaling-stroke" />
              )}
            </svg>
          )}
          {drawing !== null &&
            drawing.points.map((p, i) => (
              <span
                key={`area-${i}`}
                aria-hidden="true"
                style={`position: absolute; left: ${p[0] * 100}%; top: ${p[1] * 100}%; transform: translate(-50%, -50%); padding: 0 0.3em; font-size: 0.8em; font-weight: bold; background: Canvas; color: CanvasText; border: 1px solid currentColor; border-radius: 0.3em`}
              >
                {i + 1}
              </span>
            ))}
          {tracing !== null &&
            tracing.points.map((p, i) => (
              <span
                key={`trace-${i}`}
                aria-hidden="true"
                style={`position: absolute; left: ${p[0] * 100}%; top: ${p[1] * 100}%; transform: translate(-50%, -50%); padding: 0 0.3em; font-size: 0.8em; font-weight: bold; background: Canvas; color: CanvasText; border: 1px solid currentColor; border-radius: 0.3em`}
              >
                {i + 1}
              </span>
            ))}
          {pins.map((f) => (
            <span
              key={f.id}
              title={f.label}
              aria-label={f.label}
              style={`position: absolute; left: ${f.points[0]! * 100}%; top: ${f.points[1]! * 100}%; width: 0.7em; height: 0.7em; margin: -0.35em 0 0 -0.35em; border-radius: 50%; border: 2px solid currentColor; ${f.source === "dm" ? "background: currentColor;" : "background: transparent;"}`}
            />
          ))}
        </div>
      )}
      <p class="small">{scale}</p>
      {traceable && (
        <MapTrace api={api} campaignRef={campaignRef} map={map.id} roads={roads} tracing={tracing} setTracing={startTracing} changed={refresh} />
      )}
      {areable && (
        <MapArea api={api} campaignRef={campaignRef} map={map.id} places={places} more={data.placesMore === true} drawing={drawing} setDrawing={startDrawing} changed={refresh} />
      )}
      {workbench && (
        <div class="stack">
          <p class="small">
            <button type="button" class="button secondary" aria-expanded={setting} onClick={() => { setMoving(null); setTracing(null); setDrawing(null); setSetting(!setting); }}>{bw.button}</button>
          </p>
          {setting && (
            <fieldset class="stack" aria-label={bw.heading} aria-busy={busy}>
              <p class="small">{bw.how}</p>
              <p class="small" role="status">{next === null ? bw.ready : next === 0 ? bw.pointOne : bw.pointTwo}</p>
              {([1, 2] as const).map((n) => (
                <p class="row" key={n}>
                  <label>
                    {bw.across(n)}
                    <input type="number" min="0" max="100" step="0.1" value={spots[(n - 1) * 2]} onInput={(e) => setSpots((was) => { const now: [string, string, string, string] = [...was]; now[(n - 1) * 2] = (e.currentTarget as HTMLInputElement).value; return now; })} />
                  </label>
                  <label>
                    {bw.down(n)}
                    <input type="number" min="0" max="100" step="0.1" value={spots[(n - 1) * 2 + 1]} onInput={(e) => setSpots((was) => { const now: [string, string, string, string] = [...was]; now[(n - 1) * 2 + 1] = (e.currentTarget as HTMLInputElement).value; return now; })} />
                  </label>
                </p>
              ))}
              <p class="row">
                <label>
                  {bw.distance}
                  <input type="number" min="0" step="any" value={distance} onInput={(e) => { setDistance((e.currentTarget as HTMLInputElement).value); setSaid(null); }} />
                </label>
                <label>
                  {bw.unit}
                  <select value={unit} onChange={(e) => setUnit((e.currentTarget as HTMLSelectElement).value as "feet" | "miles")}>
                    <option value="miles">{bw.miles}</option>
                    <option value="feet">{bw.feet}</option>
                  </select>
                </label>
              </p>
              <p class="row">
                <button type="button" class="button" disabled={busy} onClick={() => void saveScale()}>{busy ? bw.saving : bw.save}</button>
                <button type="button" class="button secondary" disabled={busy} onClick={() => { setSpots(["", "", "", ""]); setNext(0); setSaid(null); }}>{bw.again}</button>
              </p>
            </fieldset>
          )}
          {said && (
            <p class={said.ok ? "small" : "warn"} role={said.ok ? "status" : "alert"}>
              {said.text}
              {said.ok && said.batch !== null && (
                <>
                  {" "}{bw.wrong}{" "}
                  <button type="button" class="button secondary" disabled={busy} onClick={() => void undoScale(said.batch!)}>{busy ? bw.undoing : bw.undo}</button>
                </>
              )}
            </p>
          )}
        </div>
      )}
      {grid && <p class="small">{grid}</p>}
      <p class="small">{north}</p>
      <h4 class="small">{w.marks}</h4>
      {data.features.length === 0 ? (
        <p class="muted">{w.none}</p>
      ) : (
        <ul class="stack" aria-label={w.marks}>
          {data.features.map((f) => (
            <li key={f.id}>
              <p class="small">
                <strong>{`${f.label}: ${w.shape[f.shape] ?? ""}`}</strong>
              </p>
              <p class="small">{sayTarget(f)}</p>
              <p class="small">{w.source[f.source] ?? ""}</p>
              {movable && f.shape === "pin" && (
                <p class="row">
                  <button type="button" class="button secondary" aria-label={`${bw.move} ${f.label}`} aria-expanded={moving === f.id} disabled={moveBusy} onClick={() => openMove(f.id)}>{bw.move}</button>
                </p>
              )}
              {moving === f.id && (
                <fieldset class="stack" aria-label={`${bw.move} ${f.label}`} aria-busy={moveBusy}>
                  <p class="small">{bw.moveHow(f.label)}</p>
                  <p class="row">
                    <label>
                      {bw.newAcross}
                      <input type="number" min="0" max="100" step="0.1" value={moveSpot[0]} onInput={(e) => setMoveSpot((was) => [(e.currentTarget as HTMLInputElement).value, was[1]])} />
                    </label>
                    <label>
                      {bw.newDown}
                      <input type="number" min="0" max="100" step="0.1" value={moveSpot[1]} onInput={(e) => setMoveSpot((was) => [was[0], (e.currentTarget as HTMLInputElement).value])} />
                    </label>
                  </p>
                  <p class="row">
                    <button type="button" class="button" disabled={moveBusy} onClick={() => void saveMove(f)}>{moveBusy ? bw.moving : bw.moveSave}</button>
                    <button type="button" class="button secondary" disabled={moveBusy} onClick={() => { setMoving(null); setMoveSpot(["", ""]); setMoveSaid(null); }}>{bw.cancel}</button>
                  </p>
                </fieldset>
              )}
            </li>
          ))}
        </ul>
      )}
      {moveSaid && (
        <p class={moveSaid.ok ? "small" : "warn"} role={moveSaid.ok ? "status" : "alert"}>
          {moveSaid.text}
          {moveSaid.ok && moveSaid.batch !== null && (
            <>
              {" "}
              <button type="button" class="button secondary" disabled={moveBusy} onClick={() => void undoMove(moveSaid.batch!)}>{moveBusy ? bw.undoing : bw.undo}</button>
            </>
          )}
        </p>
      )}
    </section>
  );
}
