/** @jsxImportSource preact */
// @vitest-environment happy-dom
// "Trace a road" under a map (#5530, 5b-2): pick a road, tap the picture or type the points, save, and take it back with Undo.
// A DM only, behind MAP_WORKBENCH_LIVE.
import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";

import { NAMES_METHODS, type MapItem } from "../src/account/api";
import { mockApi } from "../src/account/mock";
import MapPins from "../src/account/MapPins";
import { mapTraceWords as w } from "../src/content/map-trace-words";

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

function picture(): HTMLElement {
  return document.querySelector("img")!.parentElement!;
}

function tap(x: number, y: number): void {
  const box = picture();
  box.getBoundingClientRect = () => ({ left: 0, top: 0, width: 200, height: 100, right: 200, bottom: 100, x: 0, y: 0, toJSON: () => ({}) });
  fireEvent.click(box, { clientX: x, clientY: y });
}

async function pickRoad(): Promise<void> {
  fireEvent.click(screen.getByRole("button", { name: w.button }));
  fireEvent.change(screen.getByLabelText(w.pickRoad), { target: { value: "1".repeat(32) } });
}

describe("Trace a road", () => {
  it("is a method the page may ask for, and is hidden while the switch is off", async () => {
    expect(NAMES_METHODS).toContain("traceMapRoad");
    expect(NAMES_METHODS).toContain("clearMapTrace");
    on.live = false;
    await open();
    expect(screen.queryByRole("button", { name: w.button })).toBeNull();
  });

  it("adds points by tapping the picture, saves them, and takes it back with Undo", async () => {
    const { api } = await open();
    await pickRoad();
    tap(20, 10);
    tap(100, 50);
    await screen.findByLabelText(w.across(2));
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    await screen.findByText(/Road traced/);
    const sent = api.calls.find((c) => c.startsWith("traceMapRoad:"))!;
    expect(sent).toContain(":[[0.1,0.1],[0.5,0.5]]");
    fireEvent.click(screen.getByRole("button", { name: w.undo }));
    await screen.findByText(w.undone);
    expect(api.calls.some((c) => c.startsWith("changeMaps:") && c.includes('"action":"undo"'))).toBe(true);
  });

  it("takes typed points and asks for at least two", async () => {
    const { api } = await open();
    await pickRoad();
    fireEvent.click(screen.getByRole("button", { name: w.addPoint }));
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    await screen.findByText(w.needTwo);
    expect(api.calls.some((c) => c.startsWith("traceMapRoad:"))).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: w.addPoint }));
    fireEvent.input(screen.getByLabelText(w.across(2)), { target: { value: "80" } });
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    await screen.findByText(/Road traced/);
    expect(api.calls.find((c) => c.startsWith("traceMapRoad:"))).toContain("0.8");
  });

  it("says so when the road is gone, and Cancel closes the panel", async () => {
    const { api } = await open("100.cmp1.no-road");
    await pickRoad();
    fireEvent.click(screen.getByRole("button", { name: w.addPoint }));
    fireEvent.click(screen.getByRole("button", { name: w.addPoint }));
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    await screen.findByText(w.noRoad);
    expect(api.calls.some((c) => c.startsWith("traceMapRoad:"))).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: w.cancel }));
    expect(screen.queryByLabelText(w.across(1))).toBeNull();
  });
});
