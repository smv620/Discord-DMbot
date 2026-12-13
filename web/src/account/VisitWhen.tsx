/** @jsxImportSource preact */
// 📅 Change when on a kept visit (#5408, page half of #5407): the DM says when the visit happened, as Discord's screen does:
// a day in their own words, "When it came up", "Not known" or, for a season or moon time, "A different summer". The store's
// refusals are shown in its own sentence. DM's own view only; drawn only behind VISIT_WHEN_LIVE, with it off nothing shows.
import { useState } from "preact/hooks";

import { VISIT_WHEN_LIVE } from "../content/visit-when-switch";
import { visitWhenWords as w } from "../content/visit-when-words";
import { ApiError, type AccountApi, type VisitWhenOffer } from "./api";
import SavingWait from "./SavingWait";

type Said = { ok: boolean; text: string };

export default function VisitWhen({
  api,
  refId,
  id,
  offer,
  canEdit,
  onChanged,
}: {
  api: AccountApi;
  refId: string;
  id: string;
  offer: VisitWhenOffer | undefined;
  canEdit: boolean;
  onChanged: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [asking, setAsking] = useState(false);
  const [day, setDay] = useState("");
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<Said | null>(null);
  const [batch, setBatch] = useState<number | null>(null); // the last change's batch, for ↩ Undo (#5515)
  if (!VISIT_WHEN_LIVE || !canEdit || !offer) return null;

  async function send(change: { choice: "day"; day: string } | { choice: "learned" | "unknown" | "apart" }): Promise<void> {
    if (busy) return;
    setBusy(true);
    setSaid(null);
    setBatch(null);
    try {
      if (!api.changeVisitWhen) throw new ApiError("server");
      const made = await api.changeVisitWhen(refId, { id, ...change });
      setBatch(typeof made?.batch === "number" ? made.batch : null);
      setSaid({ ok: true, text: w.saved });
      setOpen(false);
      setAsking(false);
      setDay("");
    } catch (error) {
      const kind = error instanceof ApiError ? error.kind : "";
      // A refusal of the rules arrives as the store's own sentence: shown as it is, so the DM learns why.
      const text = error instanceof ApiError && kind === "visit-when" && error.note ? `${w.couldNotChange} ${error.note}` : kind === "gone" ? w.gone : kind === "not-allowed" ? w.notAllowed : w.couldNot;
      setSaid({ ok: false, text });
    } finally {
      setBusy(false);
      // The page is read again after every outcome: the server may have applied a change that failed on the way back (#5035).
      onChanged();
    }
  }

  // ↩ Undo of the one change: the connection Undo, which puts the mover's visits back in their old order too (core #5515).
  async function undo(): Promise<void> {
    if (busy || batch === null) return;
    setBusy(true);
    try {
      if (!api.changeWebLink) throw new ApiError("server");
      // (the route's path wants a link id but core ignores it, as the connection panel's Undo does)
      await api.changeWebLink(refId, { action: "undo", id: "0".repeat(32), batch });
      setBatch(null);
      setSaid({ ok: true, text: w.undone });
    } catch (error) {
      const kind = error instanceof ApiError ? error.kind : "";
      setSaid({ ok: false, text: kind === "undo-late" ? w.undoLate : kind === "not-found" ? w.undoGone : kind === "changed" ? w.undoChanged : w.undoCouldNot });
      if (kind === "undo-late" || kind === "not-found" || kind === "changed") setBatch(null); // (pressing again could only fail the same way)
    } finally {
      setBusy(false);
      onChanged();
    }
  }

  return (
    <div class="stack">
      <button type="button" class="button secondary" aria-expanded={open} disabled={busy} onClick={() => setOpen(!open)}>
        {w.button}
      </button>
      {open && (
        <div class="stack" role="group" aria-label={w.heading}>
          <p class="small muted">{w.heading}</p>
          <p class="small muted">{w.hint}</p>
          <div class="row">
            <button type="button" class="button secondary" aria-expanded={asking} disabled={busy} onClick={() => setAsking(!asking)}>
              {w.choiceDay}
            </button>
            {offer.learned && (
              <button type="button" class="button secondary" disabled={busy} onClick={() => void send({ choice: "learned" })}>
                {w.choiceLearned}
              </button>
            )}
            <button type="button" class="button secondary" disabled={busy} onClick={() => void send({ choice: "unknown" })}>
              {w.choiceUnknown}
            </button>
            {offer.different && (
              <button type="button" class="button secondary" disabled={busy} onClick={() => void send({ choice: "apart" })}>
                {offer.different}
              </button>
            )}
          </div>
          {asking && (
            <form
              class="stack"
              onSubmit={(e) => {
                e.preventDefault();
                if (day.trim()) void send({ choice: "day", day: day.trim() });
              }}
            >
              <label>
                {w.dayLabel}
                <input type="text" value={day} maxLength={60} placeholder={w.dayPlaceholder} disabled={busy} onInput={(e) => setDay((e.target as HTMLInputElement).value)} />
              </label>
              <div class="row">
                <button type="submit" class="button" disabled={busy || !day.trim()}>
                  {w.save}
                </button>
              </div>
            </form>
          )}
        </div>
      )}
      {said && (
        <p class={said.ok ? "small" : "small warn"} role={said.ok ? "status" : "alert"}>
          {said.text}
        </p>
      )}
      {batch !== null && !busy && (
        <div class="row">
          <button type="button" class="button secondary" onClick={() => void undo()}>
            {w.undo}
          </button>
        </div>
      )}
      <SavingWait active={busy} />
    </div>
  );
}
