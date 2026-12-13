/** @jsxImportSource preact */
// @vitest-environment happy-dom
// A kept visit's 📅 Change when (#5408, page half of #5407): the DM picks a day, "When it came up", "Not known" or "A different
// summer"; the store's refusal is shown in its own sentence; a player and a page with the switch off see nothing.
import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../src/account/api";
import { mockApi } from "../src/account/mock";
import VisitWhen from "../src/account/VisitWhen";
import { visitWhenWords as w } from "../src/content/visit-when-words";

const live = vi.hoisted(() => ({ on: true }));
vi.mock("../src/content/visit-when-switch", () => ({
  get VISIT_WHEN_LIVE() {
    return live.on;
  },
}));

afterEach(() => {
  cleanup();
  live.on = true;
});

const REF = "100.cmp1";
const noop = () => undefined;
function panel(offer = { learned: true, different: "" }, canEdit = true, onChanged: () => void = noop) {
  const api = mockApi("table");
  render(<VisitWhen api={api} refId={REF} id="v1" offer={offer} canEdit={canEdit} onChanged={onChanged} />);
  return api;
}
const open = () => fireEvent.click(screen.getByRole("button", { name: w.button }));

describe("a DM's 📅 Change when", () => {
  it("offers a day, when it came up and not known; 'A different summer' only for a season time", () => {
    panel();
    open();
    expect(screen.getByRole("button", { name: w.choiceDay })).toBeTruthy();
    expect(screen.getByRole("button", { name: w.choiceLearned })).toBeTruthy();
    expect(screen.getByRole("button", { name: w.choiceUnknown })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /A different/ })).toBeNull();
    cleanup();
    panel({ learned: true, different: "A different summer" });
    open();
    expect(screen.getByRole("button", { name: "A different summer" })).toBeTruthy();
  });

  it("leaves out 'When it came up' when the table's learned time isn't known", () => {
    panel({ learned: false, different: "" });
    open();
    expect(screen.queryByRole("button", { name: w.choiceLearned })).toBeNull();
  });

  it("a day is typed in one box, sent as the DM's words, and the page is read again", async () => {
    const changed = vi.fn();
    const api = panel(undefined, true, changed);
    open();
    fireEvent.click(screen.getByRole("button", { name: w.choiceDay }));
    expect(screen.getByLabelText(w.dayLabel)).toBeTruthy();
    fireEvent.input(screen.getByLabelText(w.dayLabel), { target: { value: "Day 3" } });
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    expect(await screen.findByText(w.saved)).toBeTruthy();
    expect(api.calls).toContain("changeVisitWhen:100.cmp1:v1:day:Day 3");
    expect(changed).toHaveBeenCalled();
  });

  it("the three one-press choices pass through", async () => {
    const api = panel({ learned: true, different: "A different moon" });
    open();
    fireEvent.click(screen.getByRole("button", { name: w.choiceLearned }));
    expect(await screen.findByText(w.saved)).toBeTruthy();
    open();
    fireEvent.click(screen.getByRole("button", { name: w.choiceUnknown }));
    await screen.findByText(w.saved);
    open();
    fireEvent.click(screen.getByRole("button", { name: "A different moon" }));
    await screen.findByText(w.saved);
    expect(api.calls).toEqual(
      expect.arrayContaining(["changeVisitWhen:100.cmp1:v1:learned", "changeVisitWhen:100.cmp1:v1:unknown", "changeVisitWhen:100.cmp1:v1:apart"]),
    );
  });

  it("a day the rules refuse shows the store's own sentence", async () => {
    panel();
    open();
    fireEvent.click(screen.getByRole("button", { name: w.choiceDay }));
    fireEvent.input(screen.getByLabelText(w.dayLabel), { target: { value: "Day 40" } });
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    expect(await screen.findByText("📅 Couldn't change it. That day is after the table heard about it. Pick Day 10 or earlier.")).toBeTruthy();
  });

  it("nothing is drawn for a player, for a visit with no offer, or with the switch off", () => {
    const { container } = render(<VisitWhen api={mockApi("table")} refId={REF} id="v1" offer={{ learned: true, different: "" }} canEdit={false} onChanged={noop} />);
    expect(container.textContent).toBe("");
    cleanup();
    const none = render(<VisitWhen api={mockApi("table")} refId={REF} id="v1" offer={undefined} canEdit={true} onChanged={noop} />);
    expect(none.container.textContent).toBe("");
    cleanup();
    live.on = false;
    const off = render(<VisitWhen api={mockApi("table")} refId={REF} id="v1" offer={{ learned: true, different: "" }} canEdit={true} onChanged={noop} />);
    expect(off.container.textContent).toBe("");
  });
});

describe("↩ Undo after 📅 Change when (#5515)", () => {
  it("offers one Undo after a change; pressing it puts the change back through the connection Undo and says so", async () => {
    const api = panel();
    open();
    fireEvent.click(screen.getByRole("button", { name: w.choiceUnknown }));
    await screen.findByText(w.saved);
    fireEvent.click(screen.getByRole("button", { name: w.undo }));
    expect(await screen.findByText(w.undone)).toBeTruthy();
    expect(api.calls.some((c) => c.startsWith('changeWebLink:100.cmp1:{"action":"undo"'))).toBe(true);
    expect(screen.queryByRole("button", { name: w.undo })).toBeNull();
  });

  it("says why when the change cannot be put back, in plain words, and offers no second try", async () => {
    const api = panel();
    api.changeWebLink = vi.fn().mockRejectedValue(new ApiError("undo-late"));
    open();
    fireEvent.click(screen.getByRole("button", { name: w.choiceUnknown }));
    await screen.findByText(w.saved);
    fireEvent.click(screen.getByRole("button", { name: w.undo }));
    expect(await screen.findByText(w.undoLate)).toBeTruthy();
    expect(screen.queryByRole("button", { name: w.undo })).toBeNull();
  });

  it("offers no Undo when nothing changed or the change is refused", async () => {
    panel();
    open();
    fireEvent.click(screen.getByRole("button", { name: w.choiceDay }));
    fireEvent.input(screen.getByLabelText(w.dayLabel), { target: { value: "Day 40" } });
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    await screen.findByText(/Couldn't change it/);
    expect(screen.queryByRole("button", { name: w.undo })).toBeNull();
  });
});

describe("the Undo's words", () => {
  it("are plain and exact", () => {
    expect(w.undo).toBe("↩ Undo");
    expect(w.undone).toBe("↩ Undone. The visit is as it was.");
    expect(w.undoLate).toBe("That was too long ago to put back.");
  });
});
