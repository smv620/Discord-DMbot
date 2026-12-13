/** @jsxImportSource preact */
// @vitest-environment happy-dom
// A waiting visit's question says when (#5400, the website half of #5398): core's own words, the same as Discord's card, replace the
// plain line; a claim that is no visit keeps its line.
import { cleanup, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";

import { mockApi } from "../src/account/mock";
import WebWaiting from "../src/account/WebWaiting";
import { waitingWords as w } from "../src/content/web-waiting";

vi.mock("../src/content/web-waiting", async (original) => {
  const real = await original<typeof import("../src/content/web-waiting")>();
  return {
    ...real,
    get WEB_WAITING_LIVE() {
      return true;
    },
  };
});

afterEach(() => cleanup());

const QUESTION = "Mira Voss was in Far Hall on Day 3? The party learned it on Day 5 (session of 14 Nov).";

async function open(ref: string) {
  render(<WebWaiting api={mockApi("table")} campaignRef={ref} />);
  await screen.findByRole("heading", { name: w.heading });
}

describe("a waiting visit", () => {
  it("is asked with when, in the words core sends", async () => {
    await open("100.cmp1.visit");
    expect(screen.getByText(QUESTION)).toBeTruthy();
    expect(screen.queryByText("Mira Voss went to Far Hall")).toBeNull();
  });

  it("leaves a claim that is no visit with its usual line", async () => {
    await open("100.cmp1");
    expect(screen.getByText("Mira Voss knows Far Hall")).toBeTruthy();
    expect(screen.queryByText(QUESTION)).toBeNull();
  });
});

describe("an upload's visit (#4585)", () => {
  const ASKED = "Bram went to Veldmoor: in Bram's backstory?";

  it("asks whether it happened, naming the file, in the words core sends", async () => {
    await open("100.cmp1.upvisit");
    expect(screen.getByText(ASKED, { exact: false })).toBeTruthy();
    expect(screen.queryByText("was in", { exact: false })).toBeNull();
  });

  it("leaves a connection that is no visit with its usual line", async () => {
    await open("100.cmp1");
    expect(screen.queryByText(ASKED, { exact: false })).toBeNull();
    expect(screen.getAllByText("knows", { exact: false }).length).toBeGreaterThan(0);
  });
});
