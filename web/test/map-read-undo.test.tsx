/** @jsxImportSource preact */
// @vitest-environment happy-dom
// The Undo of one map's read on World notes (#4698, behind MAP_READ_UNDO_LIVE): one button for each map whose read can still be taken
// back, Discord's words for each outcome, "from the {title} map" on the notes, and nothing of it while the switch is off.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../src/account/api";
import { mockApi } from "../src/account/mock";
import Names from "../src/account/Names";
import { worldNotesWords as w } from "../src/content/world-notes-words";

const live = vi.hoisted(() => ({ maps: true }));
vi.mock("../src/content/map-read-undo-switch", () => ({
  get MAP_READ_UNDO_LIVE() {
    return live.maps;
  },
}));

afterEach(() => {
  cleanup();
  live.maps = true;
});

async function open() {
  const api = mockApi("table");
  render(<Names api={api} path="/account/names/100.cmp1" />);
  await screen.findByRole("heading", { name: w.heading });
  return api;
}

describe("the Undo of a map's read", () => {
  it("offers one button for the map, named by its title", async () => {
    await open();
    expect(await screen.findByText(w.mapReadLine("Icewind Dale"))).toBeTruthy();
    expect(screen.getAllByRole("button", { name: w.mapUndoLabel("Icewind Dale") })).toHaveLength(1);
    expect(screen.getAllByText(/from the map "Icewind Dale"/).length).toBeGreaterThan(0);
  });

  it("takes the read back with the map's change number and says what that did", async () => {
    const api = await open();
    fireEvent.click(await screen.findByRole("button", { name: w.mapUndoLabel("Icewind Dale") }));
    expect(await screen.findByText('↩ Undone. Nothing from "Icewind Dale" is in World notes now. The map itself is still kept.')).toBeTruthy();
    expect(screen.queryByText(/where places sit/)).toBeNull();
    expect(api.calls.some((c) => c.includes('"action":"undo","batch":41'))).toBe(true);
    await waitFor(() => expect(screen.queryByText(w.mapReadLine("Icewind Dale"))).toBeNull());
  });

  it("says it was already undone when another DM did it first", async () => {
    const api = await open();
    const button = await screen.findByRole("button", { name: w.mapUndoLabel("Icewind Dale") });
    api.changeWorldNotes = async () => {
      throw new ApiError("gone");
    };
    fireEvent.click(button);
    expect(await screen.findByText(w.mapAlreadyUndone)).toBeTruthy();
  });

  it("says why when it was changed since or too long ago", async () => {
    const api = await open();
    const button = await screen.findByRole("button", { name: w.mapUndoLabel("Icewind Dale") });
    api.changeWorldNotes = async () => {
      throw new ApiError("changed");
    };
    fireEvent.click(button);
    expect(await screen.findByText(w.mapNotUndone)).toBeTruthy();
    api.changeWorldNotes = async () => {
      throw new ApiError("undo-late");
    };
    fireEvent.click(await screen.findByRole("button", { name: w.mapUndoLabel("Icewind Dale") }));
    expect(await screen.findByText(w.mapTooLate)).toBeTruthy();
  });

  it("shows nothing of it while the switch is off", async () => {
    live.maps = false;
    await open();
    await screen.findByText("Greywatch: Ruled by The Greywatch Guard");
    expect(screen.queryByText(w.mapReadLine("Icewind Dale"))).toBeNull();
    expect(screen.queryByText(/from the map "Icewind Dale"/)).toBeNull();
  });
});
