/** @jsxImportSource preact */
// @vitest-environment happy-dom
// The DM's "Kept from the players" line (#5418, the website half of #5417): core's words show under an opened visit line when the API gives
// them (only the DM's own view does), and nothing otherwise.
import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";

import ConnectionPanel from "../src/account/WebConnectionPanel";
import { mockApi } from "../src/account/mock";
import type { WebEdge } from "../src/account/api";

afterEach(cleanup);

const LINE = "Kept from the players: last known in Bryn Shander (Day 12)";
const edge = (keptNewer?: string): WebEdge => ({
  a: "a1",
  b: "b1",
  label: "was last seen in",
  more: 0,
  links: [{ id: "v1", words: "was last seen in", secret: false, direction: "a-b", ...(keptNewer ? { keptNewer } : {}) }],
});

function show(e: WebEdge) {
  render(
    <ConnectionPanel
      edge={e}
      nameOf={(id) => (id === "a1" ? "Mara" : "Targos")}
      kindOf={() => "npc"}
      canEdit={true}
      act={(async () => null) as never}
      reveal={async () => null}
      revealing={new Set()}
      api={mockApi("table")}
      refId="100.cmp1"
      onClose={() => undefined}
    />,
  );
  fireEvent.click(screen.getAllByRole("button").find((b) => b.getAttribute("aria-controls")?.startsWith("web-link-")) as HTMLElement);
}

describe("a newer visit kept from the players", () => {
  it("shows core's words under the line", () => {
    show(edge(LINE));
    expect(screen.getByText(`🤫 ${LINE}`)).toBeTruthy();
  });

  it("says nothing when the API gives none", () => {
    show(edge());
    expect(screen.queryByText(/Kept from the players/)).toBeNull();
  });
});
