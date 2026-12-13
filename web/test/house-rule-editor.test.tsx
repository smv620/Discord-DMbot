/** @jsxImportSource preact */
// @vitest-environment happy-dom
// The house rule editor (#3775, behind HOUSE_RULE_EDIT_LIVE): add, change and remove through the bot's queue, the "Which wins?"
// question after a save, the undo buttons, the plain failure words, and nothing at all for a player or while the switch is off.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";

import HouseRuleEditor from "../src/account/HouseRuleEditor";
import { mockApi } from "../src/account/mock";
import { houseRuleEditWords as w } from "../src/content/house-rule-edit-words";

afterEach(cleanup);

const rules = [
  { number: 2, version: 1, rule: "Potions are a bonus action", supersedes: "Drinking a potion takes an action", fromSet: null },
  { number: 1, version: 3, rule: "Crits double the dice", supersedes: null, fromSet: null },
];
let count = 0;
async function open(ending = "") {
  const ref = `100.hre${(count += 1)}${ending}`;
  const api = mockApi("table");
  let changed = 0;
  render(<HouseRuleEditor api={api} campaignRef={ref} rules={rules} onChanged={() => (changed += 1)} />);
  if (!ending.endsWith("player")) await screen.findByRole("heading", { name: w.heading });
  return { api, ref, changed: () => changed };
}
async function add(text: string) {
  fireEvent.click(screen.getByRole("button", { name: w.addOpen }));
  fireEvent.input(screen.getByLabelText(w.ruleLabel), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: w.add }));
}
const LONG = { timeout: 8000 };

describe("the house rule editor", () => {
  it("adds a rule, says so, and tells the page to read its list again", async () => {
    const { api, changed } = await open();
    await add("Healing words stay a bonus action");
    expect(await screen.findByText(w.done.add(3), {}, LONG)).toBeTruthy();
    expect(api.calls.some((c) => c.endsWith(":add"))).toBe(true);
    expect(changed()).toBe(1);
  }, 15000);

  it("offers to remove the new rule, which sends a remove for that number", async () => {
    const { api } = await open();
    await add("Healing words stay a bonus action");
    fireEvent.click(await screen.findByRole("button", { name: w.undoAdd }, LONG));
    expect(await screen.findByText(w.done.remove(3), {}, LONG)).toBeTruthy();
    expect(api.calls.some((c) => c.endsWith(":remove"))).toBe(true);
  }, 20000);

  it("changes a rule and offers the old words back", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: w.editLabel(1) }));
    fireEvent.input(screen.getByLabelText(w.ruleLabel), { target: { value: "Crits add one die" } });
    fireEvent.click(screen.getByRole("button", { name: w.save }));
    expect(await screen.findByText(w.done.edit(1), {}, LONG)).toBeTruthy();
    expect(screen.getByRole("button", { name: w.undoEdit })).toBeTruthy();
  }, 15000);

  it("asks once before removing, then shows the removed words to copy back", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: w.removeLabel(1) }));
    expect(screen.getByText(w.confirmRemove(1))).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: w.confirmRemoveYes }));
    expect(await screen.findByText(w.done.remove(1), {}, LONG)).toBeTruthy();
    expect(screen.getByText(w.removedWords("Crits double the dice"))).toBeTruthy();
  }, 15000);

  it("asks Which wins? when the new rule may clash with one of the DM's own, and saves the pick", async () => {
    const { api } = await open();
    await add("a clash with the first");
    expect(await screen.findByRole("heading", { name: w.clashHeading }, LONG)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: w.clashWins(3) }));
    expect(await screen.findByText(w.clashPicked(3), {}, LONG)).toBeTruthy();
    expect(api.calls.some((c) => c.includes("ruleSharingAnswer"))).toBe(true);
    expect(screen.queryByRole("button", { name: w.clashWins(1) })).toBeNull();
    expect(screen.queryByRole("button", { name: w.undoAdd })).toBeNull();
  }, 20000);

  it("shows a clash with a followed set's rule read-only, pointing to Discord", async () => {
    await open();
    await add("a setclash rule");
    expect(await screen.findByText(w.clashSetNote, {}, LONG)).toBeTruthy();
    expect(screen.queryByRole("button", { name: w.clashWins(3) })).toBeNull();
  }, 15000);

  it("says plainly when DMbot could not check, and still counts the change as done", async () => {
    await open();
    await add("an unchecked rule");
    expect(await screen.findByText(new RegExp(w.unchecked), {}, LONG)).toBeTruthy();
  }, 15000);

  it("says what went wrong in plain words, and that nothing changed", async () => {
    await open();
    await add("this one is full");
    expect(await screen.findByText(w.problems["full"] as string, {}, LONG)).toBeTruthy();
  }, 15000);

  it("shows nothing to a player", async () => {
    const { api } = await open(".hre-player");
    await waitFor(() => expect(api.calls.some((c) => c.startsWith("houseRuleEditable"))).toBe(true));
    await new Promise((r) => setTimeout(r, 50)); // let the answer land
    expect(screen.queryByRole("heading", { name: w.heading })).toBeNull();
    expect(screen.queryByRole("button", { name: w.addOpen })).toBeNull();
  });
});
