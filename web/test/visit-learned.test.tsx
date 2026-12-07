/** @jsxImportSource preact */
// @vitest-environment happy-dom
// When the table learned a visit (#5393, the website half of #5362): "learned on Day 5" shows under an opened visit line, in the
// words the API gives, and nothing for a connection with none.
import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";

import ConnectionPanel from "../src/account/WebConnectionPanel";
import { mockApi } from "../src/account/mock";
import type { WebEdge } from "../src/account/api";

afterEach(cleanup);

const edge = (learned?: string): WebEdge => ({
  a: "a1",
  b: "b1",
  label: "was last seen in",
  more: 0,
  links: [{ id: "v1", words: "was last seen in", secret: false, direction: "a-b", ...(learned ? { learned } : {}) }],
});

function show(e: WebEdge, canEdit = true) {
  render(
    <ConnectionPanel
      edge={e}
      nameOf={(id) => (id === "a1" ? "Mara" : "Targos")}
      kindOf={() => "npc"}
      canEdit={canEdit}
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

describe("a visit's learned time", () => {
  it("shows the API's words under the line, to the DM and to a player", () => {
    show(edge("learned on Summer 5th, 1201 AR"));
    expect(screen.getByText("learned on Summer 5th, 1201 AR")).toBeTruthy();
    cleanup();
    show(edge("learned on Day 5"), false);
    expect(screen.getByText("learned on Day 5")).toBeTruthy();
  });

  it("says nothing when it isn't known", () => {
    show(edge());
    expect(screen.queryByText(/learned on/)).toBeNull();
  });
});
