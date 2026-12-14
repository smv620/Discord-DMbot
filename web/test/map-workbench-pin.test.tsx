/** @jsxImportSource preact */
// @vitest-environment happy-dom
// "Move" on a pin under a map (#5528, 5a-3 of #5523): press Move, tap the new spot or type it, save, and take it back with Undo.
// A DM only, behind MAP_WORKBENCH_LIVE.
import { cleanup, fireEvent, render, screen, within } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";

import { NAMES_METHODS, type MapItem } from "../src/account/api";
import { mockApi } from "../src/account/mock";
import MapPins from "../src/account/MapPins";
import { mapWorkbenchWords as w } from "../src/content/map-workbench-words";

const on = vi.hoisted(() => ({ live: true }));
vi.mock("../src/content/map-workbench-switch", () => ({
  get MAP_WORKBENCH_LIVE() {
    return on.live;
  },
}));

afterEach(() => {
  cleanup();
  on.live = true;
});

const TARGOS = "f".repeat(32);

async function open(ref = "100.cmp1") {
  const api = mockApi("table");
  const map: MapItem = (await api.maps!(ref)).maps[0]!;
  render(<MapPins api={api} campaignRef={ref} map={map} />);
  await screen.findByTitle("Targos");
  return { api, map };
}

// The Move button on a pin's row, found by the pin's name in the marks list.
function moveButton(label: string): HTMLElement {
  const name = screen.getByText((_, el) => el?.tagName === "STRONG" && (el.textContent ?? "").startsWith(`${label}:`));
  return within(name.closest("li") as HTMLElement).getByRole("button", { name: `${w.move} ${label}` });
}

function fill(label: string, value: string): void {
  fireEvent.input(screen.getByLabelText(label), { target: { value } });
}

describe("Move a pin", () => {
  it("is a method the page may ask for, and is hidden while the switch is off", async () => {
    expect(NAMES_METHODS).toContain("moveMapPin");
    on.live = false;
    await open();
    expect(screen.queryByRole("button", { name: w.move })).toBeNull();
  });

  it("sends the pin's id and the typed percents, says it moved, and takes it back with Undo", async () => {
    const { api } = await open();
    fireEvent.click(moveButton("Targos"));
    fill(w.newAcross, "25");
    fill(w.newDown, "75");
    fireEvent.click(screen.getByRole("button", { name: w.moveSave }));
    await screen.findByText(w.moved("Targos"));
    const sent = api.calls.find((c) => c.startsWith("moveMapPin:"))!;
    expect(sent).toContain(`"pin":"${TARGOS}"`);
    expect(sent).toContain('"at":[0.25,0.75]');
    fireEvent.click(screen.getByRole("button", { name: w.undo }));
    await screen.findByText(w.movedBack);
    expect(api.calls.some((c) => c.startsWith("changeMaps:") && c.includes('"action":"undo"'))).toBe(true);
  });

  it("asks for a spot inside the picture, and Cancel closes the panel", async () => {
    const { api } = await open();
    fireEvent.click(moveButton("Targos"));
    fill(w.newAcross, "101");
    fill(w.newDown, "10");
    fireEvent.click(screen.getByRole("button", { name: w.moveSave }));
    await screen.findByText(w.needSpot);
    expect(api.calls.some((c) => c.startsWith("moveMapPin:"))).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: w.cancel }));
    expect(screen.queryByRole("button", { name: w.moveSave })).toBeNull();
  });

  it("fills the new spot from a tap on the picture", async () => {
    await open();
    fireEvent.click(moveButton("Targos"));
    const box = document.querySelector("img")!.parentElement!;
    box.getBoundingClientRect = () => ({ left: 0, top: 0, width: 200, height: 100, right: 200, bottom: 100, x: 0, y: 0, toJSON: () => ({}) });
    fireEvent.click(box, { clientX: 50, clientY: 25 });
    expect((screen.getByLabelText(w.newAcross) as HTMLInputElement).value).toBe("25.0");
    expect((screen.getByLabelText(w.newDown) as HTMLInputElement).value).toBe("25.0");
  });

  it("says a pin that isn't on the map any more in plain words", async () => {
    const { api } = await open("100.cmp1.no-pin");
    fireEvent.click(moveButton("Targos"));
    fill(w.newAcross, "10");
    fill(w.newDown, "10");
    fireEvent.click(screen.getByRole("button", { name: w.moveSave }));
    await screen.findByText(w.noPin);
    expect(api.calls.some((c) => c.startsWith("moveMapPin:"))).toBe(true);
  });

  it("asks for the spot before it saves", async () => {
    const { api } = await open();
    fireEvent.click(moveButton("Targos"));
    fireEvent.click(screen.getByRole("button", { name: w.moveSave }));
    await screen.findByText(w.needSpot);
    expect(api.calls.some((c) => c.startsWith("moveMapPin:"))).toBe(false);
  });
});
