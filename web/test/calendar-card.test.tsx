/** @jsxImportSource preact */
// @vitest-environment happy-dom
// The 📅 Calendar card on a campaign's page (#5464): a game master and a player both open it, it shows core's lines as they come (today's
// line bold), shows the wait while DMbot answers, says what to do when it cannot, and keeps nothing when the campaign changes.
import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";

import CalendarCard from "../src/account/CalendarCard";
import CampaignPageView from "../src/account/CampaignPage";
import { mockApi } from "../src/account/mock";
import { calendarCardWords as w } from "../src/content/calendar-card-words";

afterEach(cleanup);

describe("the 📅 Calendar card", () => {
  it("shows core's lines when it is opened, today's line bold, and hides them again", async () => {
    const api = mockApi("table");
    render(<CalendarCard api={api} campaignRef="100.cmp1" />);
    expect(screen.queryByText("Hammer: 30 days")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: w.button }));
    expect(await screen.findByText("Hammer: 30 days")).toBeTruthy();
    expect(screen.getByText("Today is Flamerule 14th, 1492 DR ◀ today", { selector: "strong" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: w.hide }));
    expect(screen.queryByText("Hammer: 30 days")).toBeNull();
  });

  it("says what to do when DMbot cannot show it, and when the campaign is not found", async () => {
    const api = mockApi("table");
    const down = render(<CalendarCard api={api} campaignRef="100.cmp1.card-down" />);
    fireEvent.click(screen.getByRole("button", { name: w.button }));
    expect((await screen.findByRole("alert")).textContent).toBe(w.failed);
    down.unmount();
    render(<CalendarCard api={api} campaignRef="100.cmp1.web-none" />);
    fireEvent.click(screen.getByRole("button", { name: w.button }));
    expect((await screen.findByRole("alert")).textContent).toBe(w.notFound);
  });

  it("forgets the lines when the campaign changes", async () => {
    const api = mockApi("table");
    const view = render(<CalendarCard api={api} campaignRef="100.cmp1" />);
    fireEvent.click(screen.getByRole("button", { name: w.button }));
    await screen.findByText("Hammer: 30 days");
    view.rerender(<CalendarCard api={api} campaignRef="100.cmp2" />);
    expect(screen.queryByText("Hammer: 30 days")).toBeNull();
  });

  it("is on a game master's page and on a player's page", async () => {
    const api = mockApi("table");
    const dm = render(<CampaignPageView api={api} path="/account/campaigns/100.cmp1" />);
    expect(await screen.findByRole("heading", { name: w.heading })).toBeTruthy();
    dm.unmount();
    render(<CampaignPageView api={api} path="/account/campaigns/100.cmp1.cp-player" />);
    expect(await screen.findByRole("heading", { name: w.heading })).toBeTruthy();
  });
});
