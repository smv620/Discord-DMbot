/** @jsxImportSource preact */
// @vitest-environment happy-dom
// Signed in by email with no servers remembered (#5354): the line at the top of every signed-in page says to
// sign in with Discord and gives the button; with servers, or a Discord sign-in, it says nothing more.
import { cleanup, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";

import { httpApi, type AccountApi } from "../src/account/api";
import SignedInLine from "../src/account/SignedInLine";
import { signedInLine as w } from "../src/content/signed-in-words";

afterEach(cleanup);

const reply = (body: unknown): Response => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
const apiWith = (extra: Record<string, unknown>): AccountApi =>
  httpApi("https://api.example", (async () =>
    reply({ user: { id: "100", name: "Mira" }, plan: null, campaigns: [], servers: [], offers: { incoming: [], outgoing: [] }, ...extra })) as typeof fetch);

describe("the line for an email sign-in with no servers", () => {
  it("says to sign in with Discord and offers the one button", async () => {
    render(<SignedInLine api={apiWith({ noServers: true })} />);
    expect(await screen.findByText(w.noServers, { exact: false })).toBeTruthy();
    expect(screen.getAllByRole("link", { name: w.signIn })).toHaveLength(1);
    expect(screen.getByText(w.signOut)).toBeTruthy(); // (still signed in: Sign out stays)
  });

  it("says nothing more when the API doesn't say so", async () => {
    render(<SignedInLine api={apiWith({})} />);
    await screen.findByText(w.as, { exact: false });
    expect(screen.queryByText(w.noServers, { exact: false })).toBeNull();
    expect(screen.queryByRole("link", { name: w.signIn })).toBeNull();
  });
});
