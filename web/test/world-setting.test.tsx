/** @jsxImportSource preact */
// @vitest-environment happy-dom
// "Campaign setting" on a campaign's Settings tab (#4292, behind WORLD_LIVE; core web/campaign_settings.py, migration 0672): the line in each of
// its three states, ✅ Keep it, picking a listed world, typing one of its own, and the store's own words when it refuses. Names only.
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/preact";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";

import CampaignPageView from "../src/account/CampaignPage";
import { mockApi } from "../src/account/mock";
import WorldPanel from "../src/account/WorldPanel";
import { worldWords as w } from "../src/content/world-words";

const live = vi.hoisted(() => ({ on: false }));
vi.mock("../src/content/world-switch", () => ({
  get WORLD_LIVE() {
    return live.on;
  },
}));

afterEach(() => {
  cleanup();
  live.on = false;
});

const calls = (api: unknown, start: string): string[] =>
  (api as { calls: string[] }).calls.filter((c) => c.startsWith(start));
const slow = { timeout: 5000 };
const CHOICES = [
  { key: "pretend_realm", label: "Pretend Realm", description: "Pretendia" },
  { key: "pretend_vale", label: "Pretend Vale", description: "The Vale" },
];

async function open(
  ref: string,
  world: { id: string; name: string; guessed: boolean } | null,
) {
  const api = mockApi("table");
  // (the page reads the campaign again after a choice, so it asks the pretend API for it)
  await api.campaignPage?.(ref);
  render(
    <WorldPanel api={api} campaignRef={ref} world={world} choices={CHOICES} />,
  );
  return api;
}

describe("while it is switched off", () => {
  it("keeps the old line with its Discord steps", async () => {
    const api = mockApi("table");
    render(
      <div class="account">
        <CampaignPageView
          api={api}
          path="/account/campaigns/100.cmp1.wd-guess"
        />
      </div>,
    );
    await screen.findByRole("heading", { level: 2, name: "Settings" });
    expect(screen.queryByText(w.keep)).toBeNull();
  });
  it("shows the panel on Settings once on", async () => {
    live.on = true;
    const api = mockApi("table");
    render(
      <div class="account">
        <CampaignPageView
          api={api}
          path="/account/campaigns/100.cmp1.wd-guess"
        />
      </div>,
    );
    expect(await screen.findByText(w.guessed("Pretendia"))).toBeTruthy();
  });
});

describe("the line", () => {
  it("says a kept world, a guess, and none, in the agreed words", async () => {
    await open("100.cmp1.wd-set", {
      id: "w1",
      name: "Pretendia",
      guessed: false,
    });
    expect(screen.getByText("Campaign setting: Pretendia")).toBeTruthy();
    expect(screen.queryByRole("button", { name: w.keep })).toBeNull();
    cleanup();
    await open("100.cmp1.wd-guess", {
      id: "w1",
      name: "Pretendia",
      guessed: true,
    });
    expect(
      screen.getByText(
        "Campaign setting: Pretendia? DMbot guessed this from your adventure. Keep it, or pick another.",
      ),
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: w.pickAnother })).toBeTruthy();
    cleanup();
    await open("100.cmp1.wd-none", null);
    expect(screen.getByText(w.none)).toBeTruthy();
    expect(screen.getByRole("button", { name: w.pickOne })).toBeTruthy();
  });
});

describe("a game master", () => {
  it("keeps DMbot's guess with one press", async () => {
    const api = await open("100.cmp1.wd-guess", {
      id: "w1",
      name: "Pretendia",
      guessed: true,
    });
    fireEvent.click(screen.getByRole("button", { name: w.keep }));
    expect(
      await screen.findByText(w.savedKept("Pretendia"), undefined, slow),
    ).toBeTruthy();
    expect(calls(api, "setCampaignSetting")).toEqual([
      "setCampaignSetting:100.cmp1.wd-guess:world:keep:w1",
    ]);
    expect(screen.getByText("Campaign setting: Pretendia")).toBeTruthy();
  });

  it("picks a world from the menu, by its key", async () => {
    const api = await open("100.cmp1.wd-none", null);
    fireEvent.click(screen.getByRole("button", { name: w.pickOne }));
    expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual([
      w.pickPlaceholder,
      "Pretend Realm — Pretendia",
      "Pretend Vale — The Vale",
      `${w.own} — ${w.ownDescription}`,
    ]);
    fireEvent.change(screen.getByLabelText(w.pickLabel), {
      target: { value: "pretend_vale" },
    });
    fireEvent.click(screen.getByRole("button", { name: w.use }));
    expect(
      await screen.findByText(w.saved("The Vale"), undefined, slow),
    ).toBeTruthy();
    expect(calls(api, "setCampaignSetting")).toEqual([
      "setCampaignSetting:100.cmp1.wd-none:world:world:pretend_vale",
    ]);
  });

  it("types a world of their own", async () => {
    const api = await open("100.cmp1.wd-none", null);
    fireEvent.click(screen.getByRole("button", { name: w.pickOne }));
    fireEvent.change(screen.getByLabelText(w.pickLabel), {
      target: { value: "own" },
    });
    expect(screen.getByPlaceholderText(w.ownHint)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: w.use })); // (nothing typed yet: nothing is sent)
    expect(calls(api, "setCampaignSetting")).toHaveLength(0);
    fireEvent.input(screen.getByLabelText(w.ownLabel), {
      target: { value: " Golarion " },
    });
    fireEvent.click(screen.getByRole("button", { name: w.use }));
    expect(
      await screen.findByText(w.saved("Golarion"), undefined, slow),
    ).toBeTruthy();
    expect(calls(api, "setCampaignSetting")).toEqual([
      "setCampaignSetting:100.cmp1.wd-none:world:own:Golarion",
    ]);
  });

  it("says the store's own words, plain, when it refuses, and changes nothing", async () => {
    await open("100.cmp1.wd-guess.wd-refused", {
      id: "w1",
      name: "Pretendia",
      guessed: true,
    });
    fireEvent.click(screen.getByRole("button", { name: w.keep }));
    expect(
      await screen.findByText(
        "That guess had already changed. The card now shows the latest.",
        undefined,
        slow,
      ),
    ).toBeTruthy();
    expect(screen.getByText(w.guessed("Pretendia"))).toBeTruthy();
  });

  it("cannot keep a guess that is not the one on the page, and shows the one that is", async () => {
    const api = await open("100.cmp1.wd-guess", {
      id: "w-old",
      name: "Old guess",
      guessed: true,
    });
    fireEvent.click(screen.getByRole("button", { name: w.keep }));
    expect(
      await screen.findByText(
        "That guess had already changed. The card now shows the latest.",
        undefined,
        slow,
      ),
    ).toBeTruthy();
    expect(calls(api, "setCampaignSetting")).toEqual([
      "setCampaignSetting:100.cmp1.wd-guess:world:keep:w-old",
    ]);
    expect(await screen.findByText(w.guessed("Pretendia"))).toBeTruthy(); // (the page read the campaign again)
  });

  it("can cancel the menu", async () => {
    await open("100.cmp1.wd-none", null);
    fireEvent.click(screen.getByRole("button", { name: w.pickOne }));
    fireEvent.click(screen.getByRole("button", { name: w.cancel }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: w.pickOne })).toBeTruthy(),
    );
  });
});

describe("the page", () => {
  it("has no accessibility violations, closed and open", async () => {
    const { container } = render(
      <WorldPanel
        api={mockApi("table")}
        campaignRef="100.cmp1.wd-guess"
        world={{ id: "w1", name: "Pretendia", guessed: true }}
        choices={CHOICES}
      />,
    );
    expect(
      (
        await axe.run(container, {
          rules: { "color-contrast": { enabled: false } },
        })
      ).violations,
    ).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: w.pickAnother }));
    expect(
      (
        await axe.run(container, {
          rules: { "color-contrast": { enabled: false } },
        })
      ).violations,
    ).toEqual([]);
  });
});
