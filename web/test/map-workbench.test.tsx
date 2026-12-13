/** @jsxImportSource preact */
// @vitest-environment happy-dom
// "Set the scale" under a map (#5523, 5a-2): two points on the picture, a distance, a save with Undo, and a refusal in plain words.
// A DM only, behind MAP_WORKBENCH_LIVE.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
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

async function open(ref = "100.cmp1") {
  const api = mockApi("table");
  const map: MapItem = (await api.maps!(ref)).maps[0]!;
  render(<MapPins api={api} campaignRef={ref} map={map} />);
  await screen.findByTitle("Targos");
  return { api, map };
}

function fill(label: string, value: string): void {
  fireEvent.input(screen.getByLabelText(label), { target: { value } });
}

async function setTwoPoints(): Promise<void> {
  fireEvent.click(screen.getByRole("button", { name: w.button }));
  fill(w.across(1), "10");
  fill(w.down(1), "50");
  fill(w.across(2), "60");
  fill(w.down(2), "50");
  fill(w.distance, "40");
}

describe("Set the scale", () => {
  it("is a method the page may ask for, and is hidden while the switch is off", async () => {
    expect(NAMES_METHODS).toContain("setMapScale");
    on.live = false;
    await open();
    expect(screen.queryByRole("button", { name: w.button })).toBeNull();
  });

  it("sends the two points as fractions with the distance, says what it did and takes it back with Undo", async () => {
    const { api } = await open();
    await setTwoPoints();
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    await screen.findByText(new RegExp(w.saved("40", "miles").replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
    const sent = api.calls.find((c) => c.startsWith("setMapScale:"))!;
    expect(sent).toContain('"ends":[0.1,0.5,0.6,0.5]');
    expect(sent).toContain('"distance":40');
    fireEvent.click(screen.getByRole("button", { name: w.undo }));
    await screen.findByText(w.undone);
    expect(api.calls.some((c) => c.startsWith("changeMaps:") && c.includes('"action":"undo"'))).toBe(true);
  });

  it("refuses a distance of zero before asking, and says the bot's refusals in plain words", async () => {
    const { api } = await open();
    await setTwoPoints();
    fill(w.distance, "0");
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    await screen.findByText(w.badDistance);
    expect(api.calls.some((c) => c.startsWith("setMapScale:"))).toBe(false);
  });

  it("says when two points are the same place, and when the picture's size isn't known", async () => {
    await open("100.cmp1.scale-fail");
    await setTwoPoints();
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    await screen.findByText(w.sameBy);
    cleanup();
    await open("100.cmp1.no-size");
    await setTwoPoints();
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    await waitFor(() => expect(screen.getByText(w.noSize)).toBeTruthy());
  });

  it("sets the two points from taps on the picture, then stops taking taps until they are cleared", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: w.button }));
    const box = document.querySelector("img")!.parentElement!;
    box.getBoundingClientRect = () => ({ left: 0, top: 0, width: 200, height: 100, right: 200, bottom: 100, x: 0, y: 0, toJSON: () => ({}) });
    fireEvent.click(box, { clientX: 20, clientY: 50 });
    await screen.findByText(w.pointTwo);
    fireEvent.click(box, { clientX: 120, clientY: 50 });
    await screen.findByText(w.ready);
    fireEvent.click(box, { clientX: 0, clientY: 0 });
    expect((screen.getByLabelText(w.across(1)) as HTMLInputElement).value).toBe("10.0");
    expect((screen.getByLabelText(w.across(2)) as HTMLInputElement).value).toBe("60.0");
    fireEvent.click(screen.getByRole("button", { name: w.again }));
    await screen.findByText(w.pointOne);
  });

  it("asks for both points before it saves", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: w.button }));
    fill(w.distance, "5");
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    await screen.findByText(w.needPoints);
  });
});
