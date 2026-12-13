/** @jsxImportSource preact */
// The house rule editor on a campaign's House rules page (#3775; core web/house_rule_edit.py): add, change and remove one of the
// campaign's own rules, the same things Discord's Add, Edit and Remove buttons do. Every change goes to the bot through a queue and
// waits for its answer (the bot applies it with the same store calls as Discord and checks the DM again); the wait shows what DMbot
// is doing, how long it has run and when it last moved (#2564). DMbot saves first and then checks the new words against the other
// rules; when they may clash it asks "Which wins?" and the DM picks (the answer goes through the rule sharing queue, #3697) with
// one button beside it that undoes the change. DMbot never picks a winner. For the campaign's game masters only: anyone else
// sees nothing. A rule from a followed set is never changed here. Loaded only on the House rules page (LazyPanel), shown only
// while HOUSE_RULE_EDIT_LIVE.
import { useEffect, useRef, useState } from "preact/hooks";

import { houseRuleEditWords as w } from "../content/house-rule-edit-words";
import {
  ApiError,
  type AccountApi,
  type HouseRuleChange,
  type HouseRuleChangeAnswer,
  type HouseRuleItem,
} from "./api";
import { GIVE_UP_MS, LATE_POLL_MS, OFFLINE_AFTER_MS, POLL_MS } from "./settings-timing";
import WorkProgress from "./WorkProgress";

const RULE_MAX = 500; // rules/house.py RULE_MAX; the door checks the same
const ENDS = ["not-allowed", "not-found", "signed-out"]; // looking again will not mend these
const problem = (kind: string): string => (Object.hasOwn(w.problems, kind) ? (w.problems[kind] as string) : (w.problems["server"] as string));

type Form = { kind: "add" } | { kind: "edit"; rule: HouseRuleItem };
type Clash = { mine: number; other: number; set: string; picked: boolean };
type Outcome = {
  text: string;
  failed?: boolean;
  words?: string; // a removed rule's words, to copy back
  undo?: { label: string; change: HouseRuleChange };
  clashes?: Clash[];
};
// Once a winner is picked the undo would remove the winning rule, so it goes away.
const withoutUndo = ({ undo: _undo, ...rest }: Outcome): Outcome => rest;
type Seen = { state: string; stage: string; startedAt: number; updatedAt: number; serverNow: number }; // what the wait line needs, from either queue
type Work = { answer: Seen | null; gaveUp: boolean };

export default function HouseRuleEditor({
  api,
  campaignRef,
  rules,
  onChanged,
}: {
  api: AccountApi;
  campaignRef: string;
  /** The campaign's rules from the House rules read; only the campaign's own (not merged in from a set) are shown here. */
  rules: HouseRuleItem[];
  /** Called after a change, so the page's own list is read again. */
  onChanged: () => void;
}) {
  const [editable, setEditable] = useState<boolean | "loading" | "failed">("loading");
  const [form, setForm] = useState<Form | null>(null);
  const [rule, setRule] = useState("");
  const [instead, setInstead] = useState("");
  const [removing, setRemoving] = useState<number | null>(null);
  const [work, setWork] = useState<Work | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const inFlight = useRef(false);
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);

  useEffect(() => {
    if (!api.houseRuleEditable) return setEditable("failed");
    let current = true; // a late answer for an earlier campaign must not decide for this one
    setEditable("loading");
    api.houseRuleEditable(campaignRef).then(
      (yes) => current && live.current && setEditable(yes),
      () => current && live.current && setEditable("failed"),
    );
    return () => {
      current = false;
    };
  }, [api, campaignRef]);

  /** Queue one thing and wait for the bot. The final answer, or null when it failed or the page gave up (the outcome says which). */
  async function wait<T extends { state: "running" | "stalled" | "done" | "failed"; error?: string; startedAt: number; updatedAt: number; serverNow: number; reason: string | null }>(
    send: () => Promise<string>,
    look: (id: string) => Promise<T>,
    show: (got: T | null, gaveUp: boolean) => void,
  ): Promise<{ answer: T | null; error: string }> {
    let id: string;
    try {
      id = await send();
    } catch (error) {
      return { answer: null, error: error instanceof ApiError ? error.kind : "server" };
    }
    const started = Date.now();
    for (let i = 0; live.current; i += 1) {
      const behind = Date.now() - started > OFFLINE_AFTER_MS;
      await new Promise((r) => setTimeout(r, behind ? LATE_POLL_MS : POLL_MS[Math.min(i, POLL_MS.length - 1)]));
      if (!live.current) break;
      const final = Date.now() - started > GIVE_UP_MS;
      let got: T;
      try {
        got = await look(id);
      } catch (error) {
        if (error instanceof ApiError && ENDS.includes(error.kind)) return { answer: null, error: error.kind };
        if (!final) continue; // a look that fails is tried again until the hour is up
        show(null, true);
        return { answer: null, error: "gave-up" };
      }
      if (got.state === "done") return { answer: got, error: "" };
      if (got.state === "failed") return { answer: got, error: got.error || "failed" };
      if (final) {
        show(got, true);
        return { answer: null, error: "gave-up" };
      }
      show(got, false);
    }
    return { answer: null, error: "gave-up" };
  }

  /** Send one change and report what came of it. One at a time: a second press while one is on its way is ignored. */
  async function change(sent: HouseRuleChange, before?: HouseRuleItem): Promise<void> {
    if (inFlight.current || !api.changeHouseRule || !api.houseRuleChangeAnswer) return;
    inFlight.current = true;
    setOutcome(null);
    setRemoving(null);
    setWork({ answer: null, gaveUp: false });
    try {
      const got = await wait<HouseRuleChangeAnswer>(
        () => api.changeHouseRule!(campaignRef, sent),
        (id) => api.houseRuleChangeAnswer!(campaignRef, id),
        (answer, gaveUp) => live.current && setWork({ answer, gaveUp }),
      );
      if (!live.current) return;
      if (got.error === "gave-up") return; // the wait line says so and stays
      setWork(null);
      onChanged(); // whatever the bot answered, the list may have changed under the person
      if (got.error || !got.answer) return setOutcome({ text: problem(got.error || "server"), failed: true });
      const result = got.answer.result;
      const n = result.number ?? ("number" in sent ? sent.number : 0);
      if (sent.action === "remove") {
        return setOutcome({ text: w.done.remove(n), ...(before ? { words: before.rule } : {}) });
      }
      const next: Outcome = { text: w.done[sent.action](n) };
      if (result.unchecked) next.text = `${next.text} ${w.unchecked}`;
      if (typeof result.number === "number" && typeof result.version === "number") {
        if (sent.action === "add") {
          next.undo = { label: w.undoAdd, change: { action: "remove", number: result.number, version: result.version } };
        } else if (before) {
          next.undo = {
            label: w.undoEdit,
            change: { action: "edit", number: result.number, version: result.version, rule: before.rule, instead: before.supersedes ?? "" },
          };
        }
        const clashes = (result.clashes ?? []).map((c) => ({ mine: result.number as number, other: c.other, set: c.set, picked: false }));
        if (clashes.length > 0) next.clashes = clashes;
      }
      setOutcome(next);
      setForm(null);
    } finally {
      inFlight.current = false;
      if (live.current) setWork((now) => (now?.gaveUp ? now : null));
    }
  }

  /** "Rule N wins": the answer goes through the rule sharing queue, which applies Discord's own call. */
  async function pick(clash: Clash, winner: number): Promise<void> {
    if (inFlight.current || !api.chooseRuleSharing || !api.ruleSharingAnswer) return;
    inFlight.current = true;
    setWork({ answer: null, gaveUp: false });
    const loser = winner === clash.mine ? clash.other : clash.mine;
    try {
      const got = await wait(
        () => api.chooseRuleSharing!(campaignRef, { action: "decide_clash", arg: `${winner}:${loser}` }),
        (id) => api.ruleSharingAnswer!(campaignRef, id),
        (answer, gaveUp) => live.current && setWork({ answer, gaveUp }),
      );
      if (!live.current) return;
      if (got.error === "gave-up") return; // the wait line says so and stays; the pick may still land
      setWork(null);
      if (got.error || !got.answer) return setOutcome((o) => ({ ...(o ?? { text: "" }), text: problem(got.error || "server"), failed: true }));
      setOutcome((o) => (o ? withoutUndo({ ...o, text: w.clashPicked(winner), failed: false, clashes: (o.clashes ?? []).map((c) => (c === clash ? { ...c, picked: true } : c)) }) : o));
    } finally {
      inFlight.current = false;
      if (live.current) setWork((now) => (now?.gaveUp ? now : null));
    }
  }

  if (editable === "loading" || editable === false || editable === "failed") return null; // a player sees no editor, and no word about why
  const own = rules.filter((r) => r.fromSet === null);
  const busy = work !== null;
  const open = (next: Form) => {
    setOutcome(null);
    setRemoving(null);
    setForm(next);
    setRule(next.kind === "edit" ? next.rule.rule : "");
    setInstead(next.kind === "edit" ? (next.rule.supersedes ?? "") : "");
  };
  const submit = (e: Event) => {
    e.preventDefault();
    if (busy || !form || rule.trim() === "") return;
    if (form.kind === "add") return void change({ action: "add", rule, instead });
    return void change({ action: "edit", number: form.rule.number, version: form.rule.version as number, rule, instead }, form.rule);
  };
  const left = (text: string): number => [...text].length;
  const name = (c: Clash): string => (c.set === "" ? w.clashOwn(c.other) : w.clashSet(c.other, c.set));

  return (
    <section class="stack" aria-labelledby="house-rule-edit-heading">
      <h3 id="house-rule-edit-heading">{w.heading}</h3>
      <p class="small">{w.lead}</p>

      {form === null ? (
        <p>
          <button type="button" class="button" aria-disabled={busy} onClick={() => !busy && open({ kind: "add" })}>
            {w.addOpen}
          </button>
        </p>
      ) : (
        <form class="stack" onSubmit={submit}>
          <h4>{form.kind === "add" ? w.addHeading : w.editHeading(form.rule.number)}</h4>
          <label>
            {w.ruleLabel}
            <textarea value={rule} rows={3} maxLength={RULE_MAX} onInput={(e) => setRule((e.currentTarget as HTMLTextAreaElement).value)} />
          </label>
          <p class="small muted">{w.count(left(rule), RULE_MAX)}</p>
          <label>
            {w.insteadLabel}
            <input type="text" value={instead} maxLength={RULE_MAX} onInput={(e) => setInstead((e.currentTarget as HTMLInputElement).value)} />
          </label>
          <p class="small muted">{w.insteadHelp}</p>
          <p class="row">
            <button type="submit" class="button" aria-disabled={busy || rule.trim() === ""}>
              {form.kind === "add" ? w.add : w.save}
            </button>
            <button type="button" class="button secondary" aria-disabled={busy} onClick={() => !busy && setForm(null)}>
              {w.cancel}
            </button>
          </p>
        </form>
      )}

      {work && !work.gaveUp && (
        <WorkProgress
          stage={w.stage[work.answer?.stage ?? "waiting"] ?? (w.stage["waiting"] as string)}
          startedAt={work.answer?.startedAt}
          updatedAt={work.answer?.updatedAt}
          serverNow={work.answer?.serverNow}
          state={work.answer?.state === "stalled" ? "stalled" : "running"}
          whatToDo={w.quiet}
        />
      )}
      {work?.gaveUp && <WorkProgress stage={w.stage["waiting"] as string} state="stalled" frozen whatToDo={w.gaveUp} />}

      <div role="status" aria-live="polite" class="stack">
        {outcome && (
          <p class={outcome.failed ? "warn" : undefined} role={outcome.failed ? "alert" : undefined}>
            {outcome.text}
          </p>
        )}
        {outcome?.words && <p class="small">{w.removedWords(outcome.words)}</p>}
      </div>

      {outcome?.clashes && outcome.clashes.length > 0 && (
        <div class="stack">
          <h4>{w.clashHeading}</h4>
          {outcome.clashes.map((c) => (
            <div key={`${c.mine}:${c.set}:${c.other}`} class="stack">
              <p>{w.clashLine(c.mine, name(c))}</p>
              {c.set === "" ? (
                !c.picked && (
                  <p class="row">
                    <button type="button" class="button secondary" aria-disabled={busy} onClick={() => !busy && void pick(c, c.mine)}>
                      {w.clashWins(c.mine)}
                    </button>
                    <button type="button" class="button secondary" aria-disabled={busy} onClick={() => !busy && void pick(c, c.other)}>
                      {w.clashWins(c.other)}
                    </button>
                  </p>
                )
              ) : (
                <p class="small muted">{w.clashSetNote}</p>
              )}
            </div>
          ))}
          <p class="small muted">{w.clashKeepBoth}</p>
        </div>
      )}
      {outcome?.undo && (
        <p>
          <button type="button" class="button secondary" aria-disabled={busy} onClick={() => !busy && outcome.undo && void change(outcome.undo.change)}>
            {outcome.undo.label}
          </button>
        </p>
      )}

      <h4>{w.ownHeading}</h4>
      {own.length === 0 ? (
        <p class="small muted">{w.noRules}</p>
      ) : (
        <ul class="stack">
          {own.map((r) => (
            <li key={r.number} class="stack">
              <span>{`${r.number}. ${r.rule}`}</span>
              {removing === r.number ? (
                <p class="row">
                  <span class="small">{w.confirmRemove(r.number)}</span>
                  <button type="button" class="button secondary" aria-disabled={busy} onClick={() => !busy && void change({ action: "remove", number: r.number, version: r.version as number }, r)}>
                    {w.confirmRemoveYes}
                  </button>
                  <button type="button" class="button secondary" onClick={() => setRemoving(null)}>
                    {w.cancel}
                  </button>
                </p>
              ) : (
                r.version !== undefined && (
                <p class="row">
                  <button type="button" class="button secondary" aria-disabled={busy} aria-label={w.editLabel(r.number)} onClick={() => !busy && open({ kind: "edit", rule: r })}>
                    {w.edit}
                  </button>
                  <button type="button" class="button secondary" aria-disabled={busy} aria-label={w.removeLabel(r.number)} onClick={() => !busy && (setForm(null), setRemoving(r.number))}>
                    {w.remove}
                  </button>
                </p>
                )
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
