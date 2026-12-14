/** @jsxImportSource preact */
// @vitest-environment happy-dom
// "Draw an area" under a map (#5535, 5c-2): pick a place, tap the picture round its edge or type the points, save, and take it back with
// Undo. A DM only, behind MAP_WORKBENCH_LIVE.
import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";

import { NAMES_METHODS, type MapItem } from "../src/account/api";
import { mockApi } from "../src/account/mock";
import MapArea from "../src/account/MapArea";
import MapPins from "../src/account/MapPins";
import { mapAreaWords as w } from "../src/content/map-area-words";
import { mapTraceWords as tw } from "../src/content/map-trace-words";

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

const WOOD = "a".repeat(32);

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

async function pickPlace(): Promise<void> {
  fireEvent.click(screen.getByRole("button", { name: w.button }));
  fireEvent.change(screen.getByLabelText(w.pickPlace), { target: { value: WOOD } });
}

describe("Draw an area", () => {
  it("is a method the page may ask for, and is hidden while the switch is off", async () => {
    expect(NAMES_METHODS).toContain("outlineMapArea");
    expect(NAMES_METHODS).toContain("clearMapArea");
    on.live = false;
    await open();
    expect(screen.queryByRole("button", { name: w.button })).toBeNull();
  });

  it("adds points by tapping the picture, saves them, and takes it back with Undo", async () => {
    const { api } = await open();
    await pickPlace();
    tap(20, 10);
    tap(100, 50);
    tap(40, 90);
    await screen.findByLabelText(w.across(3));
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    await screen.findByText(/Area saved: Kelvin/);
    expect(api.calls.find((c) => c.startsWith("outlineMapArea:"))).toContain(":[[0.1,0.1],[0.5,0.5],[0.2,0.9]]");
    fireEvent.click(screen.getByRole("button", { name: w.undo }));
    await screen.findByText(w.undone);
    expect(api.calls.some((c) => c.startsWith("changeMaps:") && c.includes('"action":"undo"'))).toBe(true);
  });

  it("asks for at least three points, and says a bad typed number is bad", async () => {
    const { api } = await open();
    await pickPlace();
    fireEvent.click(screen.getByRole("button", { name: w.addPoint }));
    fireEvent.click(screen.getByRole("button", { name: w.addPoint }));
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    expect((await screen.findAllByText(w.needThree)).length).toBeGreaterThan(0);
    expect(api.calls.some((c) => c.startsWith("outlineMapArea:"))).toBe(false);
    fireEvent.input(screen.getByLabelText(w.across(1)), { target: { value: "120" } });
    await screen.findByText(w.badPercent);
    fireEvent.click(screen.getByRole("button", { name: w.addPoint }));
    fireEvent.input(screen.getByLabelText(w.across(3)), { target: { value: "80" } });
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    await screen.findByText(/Area saved: Kelvin/);
    expect(api.calls.find((c) => c.startsWith("outlineMapArea:"))).toContain("0.8");
  });

  it("starts from a place's saved outline when it is picked again, and Undo-able edits replace it", async () => {
    const { api } = await open();
    await pickPlace();
    for (let i = 0; i < 3; i++) fireEvent.click(screen.getByRole("button", { name: w.addPoint }));
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    await screen.findByText(/Area saved: Kelvin/);
    fireEvent.click(screen.getByRole("button", { name: w.button }));
    fireEvent.change(screen.getByLabelText(w.pickPlace), { target: { value: WOOD } });
    expect(screen.getByLabelText(w.across(3))).toBeTruthy();
    expect(screen.getByText(w.soFar(3))).toBeTruthy();
    expect(api.calls.filter((c) => c.startsWith("outlineMapArea:")).length).toBe(1);
  });

  it("keeps the points after a refusal and says so", async () => {
    await open("100.cmp1.no-area");
    await pickPlace();
    for (let i = 0; i < 3; i++) fireEvent.click(screen.getByRole("button", { name: w.addPoint }));
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    await screen.findByText(w.noArea);
    expect(screen.getByLabelText(w.across(3))).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: w.close }));
    expect(screen.queryByLabelText(w.across(1))).toBeNull();
  });

  it("ignores a tap before a place is picked, lists places outlined and pinned first, and says when the list was cut", async () => {
    await open("100.cmp1.more-places");
    fireEvent.click(screen.getByRole("button", { name: w.button }));
    tap(20, 10);
    expect(screen.queryByLabelText(w.across(1))).toBeNull();
    expect(screen.getByText(w.more)).toBeTruthy();
    const names = [...(screen.getByLabelText(w.pickPlace) as HTMLSelectElement).options].map((o) => o.text);
    expect(names).toEqual([w.choosePlace, `Targos${w.pinnedMark}`, "Kelvin's Wood"]);
  });

  it("opens one panel at a time: Draw an area closes Trace a road and the other way round", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: tw.button }));
    expect(screen.getByLabelText(tw.heading)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: w.button }));
    expect(screen.queryByLabelText(tw.heading)).toBeNull();
    expect(screen.getByLabelText(w.heading)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: tw.button }));
    expect(screen.queryByLabelText(w.heading)).toBeNull();
  });
});

describe("Remove an outline", () => {
  it("takes the outline off with the area's own words, and Undo puts it back", async () => {
    const { api } = await open();
    await pickPlace();
    tap(20, 10);
    tap(100, 10);
    tap(60, 50);
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    await screen.findByText(/Area saved/);
    await pickPlace();
    fireEvent.click(screen.getByRole("button", { name: w.removeArea }));
    await screen.findByText(/Area removed/);
    const removed = api.calls.find((c) => c.startsWith("clearMapArea:"))!;
    expect(removed).toContain(`:${WOOD}`);
    expect(screen.queryByLabelText(w.pickPlace)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: w.undo }));
    await screen.findByText(/Area put back/);
    expect(api.calls.some((c) => c.startsWith("changeMaps:") && c.includes('"action":"undo"'))).toBe(true);
  });

  it("a place that was never drawn has no Remove the area button", async () => {
    await open();
    await pickPlace();
    expect(screen.queryByRole("button", { name: w.removeArea })).toBeNull();
  });

  it("a place that is no longer an area is marked and offers only Remove, and a tap on the picture adds nothing", async () => {
    const { api } = await open("100.cmp1.ended");
    fireEvent.click(screen.getByRole("button", { name: w.button }));
    expect(screen.getByRole("option", { name: /no longer an area/ })).toBeTruthy();
    fireEvent.change(screen.getByLabelText(w.pickPlace), { target: { value: "b".repeat(32) } });
    await screen.findByText(w.endedLine);
    expect(screen.queryByRole("button", { name: w.save })).toBeNull();
    expect(screen.queryByRole("button", { name: w.addPoint })).toBeNull();
    const marks = () => picture().querySelectorAll("span").length;
    const before = marks();
    tap(20, 10);
    expect(marks()).toBe(before);
    expect(api.calls.some((c) => c.startsWith("outlineMapArea:"))).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: w.removeArea }));
    await screen.findByText(/Area removed/);
    expect(api.calls.some((c) => c.startsWith("clearMapArea:") && c.includes("b".repeat(32)))).toBe(true);
  });

  it("leaves out a place that is neither an area nor outlined", async () => {
    await open("100.cmp1.ended");
    fireEvent.click(screen.getByRole("button", { name: w.button }));
    expect(screen.queryByRole("option", { name: /Old Mill/ })).toBeNull();
  });

  it("a picked place that is missing from the list shows as ended, with no Save and no Remove", async () => {
    render(<MapArea api={mockApi("table")} campaignRef="100.cmp1" map="m1" places={[]} more={false} drawing={{ place: WOOD, points: [] }} setDrawing={() => undefined} changed={() => undefined} />);
    await screen.findByText(w.endedLine);
    expect(screen.queryByRole("button", { name: w.save })).toBeNull();
    expect(screen.queryByRole("button", { name: w.removeArea })).toBeNull();
  });

  it("says so when the place has no area any more", async () => {
    const { api } = await open("100.cmp1.no-area");
    await pickPlace();
    fireEvent.click(screen.getByRole("button", { name: w.removeArea }));
    await screen.findByText(w.noArea);
    expect(api.calls.some((c) => c.startsWith("clearMapArea:"))).toBe(true);
  });
});
