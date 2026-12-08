/** @jsxImportSource preact */
// @vitest-environment happy-dom
// "Who can see this campaign's channels" on a campaign's Settings tab (#3894, behind CHANNEL_SCOPE_LIVE; core web/channel_scope.py):
// the choice for a game master and for a player, the people added by hand with a search to add another, and the plain line about
// transcripts. Names only, never a line of a transcript.
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/preact";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";

import ChannelScopePanel from "../src/account/ChannelScopePanel";
import CampaignPageView from "../src/account/CampaignPage";
import { mockApi } from "../src/account/mock";
import { channelScopeWords as w } from "../src/content/channel-scope-words";

const live = vi.hoisted(() => ({ on: false }));
vi.mock("../src/content/channel-scope-switch", () => ({
  get CHANNEL_SCOPE_LIVE() {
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

async function panel(ref = "100.cmp1") {
  const api = mockApi("table");
  render(<ChannelScopePanel api={api} campaignRef={ref} />);
  await screen.findByRole("heading", { name: w.heading });
  return api;
}

describe("while it is switched off", () => {
  it("shows nothing and asks for nothing", async () => {
    const api = mockApi("table");
    render(
      <div class="account">
        <CampaignPageView api={api} path="/account/campaigns/100.cmp1" />
      </div>,
    );
    await screen.findByRole("heading", { level: 2, name: "Settings" });
    expect(screen.queryByRole("heading", { name: w.heading })).toBeNull();
    expect(calls(api, "channelScope")).toHaveLength(0);
  });

  it("shows the panel on a game master's Settings once it is on", async () => {
    live.on = true;
    const api = mockApi("table");
    render(
      <div class="account">
        <CampaignPageView api={api} path="/account/campaigns/100.cmp1" />
      </div>,
    );
    expect(
      await screen.findByRole("heading", { name: w.heading }),
    ).toBeTruthy();
    expect(calls(api, "channelScope:100.cmp1")).toHaveLength(1);
  });
});

describe("a game master", () => {
  it("reads the choice, the line about transcripts and the people added by hand", async () => {
    await panel();
    expect(screen.getByText(w.saidPeople)).toBeTruthy();
    expect(screen.getByText(w.transcriptsPeople)).toBeTruthy();
    expect(
      screen
        .getByRole("button", { name: `${w.people} ✓` })
        .getAttribute("aria-pressed"),
    ).toBe("true");
    expect(screen.getByText("Gus Thornfield")).toBeTruthy();
    expect(screen.getByText(w.alsoSee)).toBeTruthy();
  });

  it("opens the channels to everyone and then says so, with the transcripts line following", async () => {
    const api = await panel();
    fireEvent.click(screen.getByRole("button", { name: w.everyone }));
    expect(calls(api, "setCampaignSetting")).toHaveLength(0); // one question first
    fireEvent.click(screen.getByRole("button", { name: w.yesEveryone }));
    expect(
      await screen.findByText(w.savedChoice(true), undefined, slow),
    ).toBeTruthy();
    expect(calls(api, "setCampaignSetting")).toEqual([
      "setCampaignSetting:100.cmp1:channels_visibility:everyone",
    ]);
    expect(screen.getByText(w.transcriptsEveryone)).toBeTruthy();
    expect(
      screen
        .getByRole("button", { name: `${w.everyone} ✓` })
        .getAttribute("aria-pressed"),
    ).toBe("true");
  });

  it("says Discord's own words, plain, when the channels could not be changed yet", async () => {
    await panel("100.cmp1.sc-notyet");
    fireEvent.click(screen.getByRole("button", { name: w.everyone }));
    fireEvent.click(screen.getByRole("button", { name: w.yesEveryone }));
    expect(
      await screen.findByText(
        "Saved, but the channels haven't changed yet. DMbot needs Manage Channels.",
        undefined,
        slow,
      ),
    ).toBeTruthy();
  });

  it("says Discord's warning when a role can still see the channels, and nothing when none can (#5447)", async () => {
    await panel("100.cmp1.sc-role");
    fireEvent.click(screen.getByRole("button", { name: w.everyone }));
    fireEvent.click(screen.getByRole("button", { name: w.yesEveryone }));
    await screen.findByRole("button", { name: `${w.everyone} ✓` }, slow);
    expect(screen.queryByText(/A role in this server still lets/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: w.people }));
    expect(
      await screen.findByText(
        "A role in this server still lets its members see these channels. Ask a server admin to take it off the channels' permissions.",
        undefined,
        slow,
      ),
    ).toBeTruthy();
  });

  it("adds a person found by name and takes one off the list", async () => {
    const api = await panel();
    await screen.findByRole("button", { name: w.addLabel("Dana") });
    fireEvent.input(screen.getByLabelText(w.searchLabel), {
      target: { value: "fay" },
    });
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: w.addLabel("Dana") }),
      ).toBeNull(),
    );
    fireEvent.click(
      await screen.findByRole("button", { name: w.addLabel("Fay Merrow") }),
    );
    expect(
      await screen.findByText(w.savedAdd("Fay Merrow"), undefined, slow),
    ).toBeTruthy();
    expect(calls(api, "setCampaignSetting")).toEqual([
      "setCampaignSetting:100.cmp1:channel_person:200000000000000003:on",
    ]);
    await waitFor(() =>
      expect(
        screen.getAllByText("Fay Merrow", { selector: "strong" }).length,
      ).toBe(1),
    );
    fireEvent.click(
      screen.getByRole("button", { name: w.removeLabel("Gus Thornfield") }),
    );
    expect(
      await screen.findByText(w.savedRemove("Gus Thornfield"), undefined, slow),
    ).toBeTruthy();
    expect(
      screen.queryByText("Gus Thornfield", { selector: "strong" }),
    ).toBeNull();
  });

  it("says Discord's refusal as a plain line and changes nothing on the list", async () => {
    await panel("100.cmp1.sc-refused");
    fireEvent.click(
      await screen.findByRole("button", { name: w.addLabel("Dana") }),
    );
    expect(
      await screen.findByText(
        "Bots can't be added. Pick a person.",
        undefined,
        slow,
      ),
    ).toBeTruthy();
    expect(screen.getAllByText("Dana", { selector: "strong" })).toHaveLength(1); // (still only in the search, not on the list)
    expect(screen.queryByText(w.savedAdd("Dana"))).toBeNull();
  });

  it("says where to add someone the search cannot find", async () => {
    await panel();
    expect(screen.getByText(w.inDiscord)).toBeTruthy();
  });
});

describe("a player", () => {
  it("reads the choice and the transcripts line, with no buttons, no list and no search", async () => {
    const api = await panel("100.cmp1.web-player");
    expect(screen.getByText(w.saidPeople)).toBeTruthy();
    expect(screen.getByText(w.transcriptsPeople)).toBeTruthy();
    expect(screen.queryAllByRole("button")).toHaveLength(0);
    expect(screen.getByText(w.dmOnly)).toBeTruthy();
    expect(screen.queryByText("Gus Thornfield")).toBeNull();
    expect(calls(api, "channelScopeCandidates")).toHaveLength(0);
  });

  it("reads it when the campaign is open to everyone", async () => {
    await panel("100.cmp1.web-player.sc-everyone");
    expect(screen.getByText(w.saidEveryone)).toBeTruthy();
    expect(screen.getByText(w.transcriptsEveryone)).toBeTruthy();
  });
});

describe("a stranger", () => {
  it("is shown nothing at all, not even that the campaign is there", async () => {
    const api = mockApi("table");
    const { container } = render(
      <ChannelScopePanel api={api} campaignRef="100.cmp1.web-none" />,
    );
    await waitFor(() =>
      expect(calls(api, "channelScope:100.cmp1.web-none")).toHaveLength(1),
    );
    await waitFor(() => expect(container.textContent).toBe(""));
  });
});

describe("the page", () => {
  it("has no accessibility violations", async () => {
    const { container } = render(
      <ChannelScopePanel api={mockApi("table")} campaignRef="100.cmp1" />,
    );
    await screen.findByRole("heading", { name: w.heading });
    await screen.findByRole("button", { name: w.addLabel("Dana") });
    const results = await axe.run(container, {
      rules: { "color-contrast": { enabled: false } },
    });
    expect(results.violations).toEqual([]);
  });
});
