/** @jsxImportSource preact */
// @vitest-environment happy-dom
// The DM's marks of the day (#5420, page half of #5416): the marks as core words them, mark today, a refusal in core's own sentence,
// and take one away. Nothing shows for a player or with the switch off.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";

import { marksWords as w } from "../src/content/marks-words";
import { mockApi } from "../src/account/mock";
import MarksPanel from "../src/account/MarksPanel";

const live = vi.hoisted(() => ({ on: true }));
vi.mock("../src/content/marks-switch", () => ({
  get MARKS_LIVE() {
    return live.on;
  },
}));

afterEach(() => {
  cleanup();
  live.on = true;
});

describe("the marks of the day", () => {
  it("shows the marks core words", async () => {
    render(<MarksPanel api={mockApi("table")} campaignRef="100.cmp1" />);
    expect(await screen.findByText("the 10th day of summer")).toBeTruthy();
  });

  it("marks today and shows the new mark", async () => {
    const api = mockApi("table");
    render(<MarksPanel api={api} campaignRef="100.cmp1" />);
    await screen.findByText("the 10th day of summer");
    fireEvent.input(screen.getByLabelText(w.formLabel), { target: { value: "two nights after the full moon" } });
    fireEvent.click(screen.getByRole("button", { name: w.button }));
    expect(await screen.findByText(w.saved("two nights after the full moon"))).toBeTruthy();
    await waitFor(() => expect(screen.getByText("two nights after the full moon")).toBeTruthy());
  });

  it("says why in core's own sentence when it cannot read it", async () => {
    render(<MarksPanel api={mockApi("table")} campaignRef="100.cmp1" />);
    await screen.findByText("the 10th day of summer");
    fireEvent.input(screen.getByLabelText(w.formLabel), { target: { value: "sometime" } });
    fireEvent.click(screen.getByRole("button", { name: w.button }));
    expect((await screen.findByRole("alert")).textContent).toContain("DMbot couldn't read that.");
  });

  it("takes a mark away", async () => {
    render(<MarksPanel api={mockApi("table")} campaignRef="100.cmp1" />);
    await screen.findByText("the 10th day of summer");
    fireEvent.click(screen.getByRole("button", { name: w.clear }));
    expect(await screen.findByText(w.none)).toBeTruthy();
  });

  it("shows nothing with the switch off", async () => {
    live.on = false;
    const { container } = render(<MarksPanel api={mockApi("table")} campaignRef="100.cmp1" />);
    await new Promise((r) => setTimeout(r, 30));
    expect(container.textContent).toBe("");
  });
});
