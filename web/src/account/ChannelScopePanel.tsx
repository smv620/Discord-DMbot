/** @jsxImportSource preact */
// "Who can see this campaign's channels" on a campaign's Settings tab (#3894, the website's half of #3891; core web/channel_scope.py):
// the choice (the campaign's people only, or everyone in the server), the people a game master added by hand with a search to add
// another, and the plain line that a campaign's transcripts are for its people. A game master changes it; any other of the campaign's
// people only reads the choice. Every change goes to the bot through the settings queue and waits for its answer, which applies the
// same store calls as Discord's 🔒 card; the wait shows what DMbot is doing, how long and when it last moved (#2564). Names only,
// never a line of a transcript. Loaded only when the Settings tab opens (LazyPanel), shown only while CHANNEL_SCOPE_LIVE.
import { useEffect, useRef, useState } from "preact/hooks";

import { channelScopeWords as w } from "../content/channel-scope-words";
import {
  ApiError,
  type AccountApi,
  type ChannelPerson,
  type ChannelScope,
  type JobProgress,
} from "./api";
import WorkProgress from "./WorkProgress";

const POLL_MS = 1500;
const POLLS = 40;
const SEARCH_DELAY_MS = 250;
const problem = (kind: string): string => w.problems[kind] ?? w.failed;
/** Discord's own words for a refusal come back as bold text; the page shows them plain. */
const plain = (note: string): string => note.replaceAll("**", "");

type Wait = {
  what: string;
  state: "sending" | "waiting" | "working" | "timed_out";
  since: number;
  progress?: JobProgress | null | undefined;
};
type Report = { kind: "saved" | "error"; text: string } | null;

export default function ChannelScopePanel({
  api,
  campaignRef,
}: {
  api: AccountApi;
  campaignRef: string;
}) {
  const [scope, setScope] = useState<
    ChannelScope | "loading" | "failed" | "none"
  >("loading");
  const [people, setPeople] = useState<ChannelPerson[] | "loading" | "failed">(
    "loading",
  );
  const [query, setQuery] = useState("");
  const [wait, setWait] = useState<Wait | null>(null);
  const [report, setReport] = useState<Report>(null);
  const [asking, setAsking] = useState(false); // the one confirmation before opening the channels to everyone
  const live = useRef(true);
  const busyNow = useRef(false); // one change at a time: a second press while one is waiting is ignored
  const looked = useRef(0); // the newest search; an older answer arriving late is dropped
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);

  const read = async () => {
    if (!api.channelScope) return setScope("failed");
    try {
      const found = await api.channelScope(campaignRef);
      if (live.current) setScope(found);
    } catch (error) {
      // Not one of the campaign's people (or gone): nothing to show, and nothing said about the campaign.
      if (
        live.current &&
        error instanceof ApiError &&
        (error.kind === "not-found" || error.kind === "not-allowed")
      )
        return setScope("none");
      if (live.current)
        setScope((before) => (typeof before === "object" ? before : "failed"));
    }
  };
  const search = async (text: string) => {
    if (!api.channelScopeCandidates) return setPeople("failed");
    const mine = (looked.current += 1);
    try {
      const found = await api.channelScopeCandidates(campaignRef, text);
      if (live.current && mine === looked.current) setPeople(found);
    } catch {
      if (live.current && mine === looked.current) setPeople("failed");
    }
  };
  useEffect(() => {
    void read();
  }, [api, campaignRef]);
  const isDm = typeof scope === "object" && scope.byHand !== undefined;
  useEffect(() => {
    if (!isDm) return;
    const timer = setTimeout(
      () => void search(query),
      query === "" ? 0 : SEARCH_DELAY_MS,
    );
    return () => clearTimeout(timer);
  }, [api, campaignRef, query, isDm]);

  /** Queue one change, follow the bot's answer, then read the list again. `said` is the line for a clean finish. */
  async function change(
    what: string,
    body: {
      setting: "channels_visibility" | "channel_person";
      value: string;
      on?: boolean;
    },
    said: string,
  ) {
    if (
      busyNow.current ||
      !api.setCampaignSetting ||
      !api.campaignSettingAnswer
    )
      return;
    busyNow.current = true;
    setReport(null);
    const since = Math.floor(Date.now() / 1000);
    setWait({ what, state: "sending", since });
    let queued = false;
    try {
      const id = await api.setCampaignSetting(campaignRef, body);
      queued = true;
      for (let i = 0; i < POLLS && live.current; i++) {
        await new Promise((r) => setTimeout(r, POLL_MS));
        const got = await api.campaignSettingAnswer(campaignRef, id);
        if (!live.current) return;
        if (got.state === "done") {
          setWait(null);
          await read();
          void search(query);
          return setReport({ kind: "saved", text: plain(got.note) || said });
        }
        if (got.state === "failed") {
          setWait(null);
          await read(); // the list may have changed under the person
          return setReport({
            kind: "error",
            text:
              got.error === "refused" && got.note ? plain(got.note) : w.failed,
          });
        }
        setWait({
          what,
          state: got.state === "working" ? "working" : "waiting",
          since,
          progress: got.progress,
        });
      }
      if (live.current) setWait({ what, state: "timed_out", since });
    } catch (error) {
      if (!live.current) return;
      if (queued) setWait({ what, state: "timed_out", since });
      else {
        setWait(null);
        setReport({
          kind: "error",
          text: problem(error instanceof ApiError ? error.kind : ""),
        });
      }
    } finally {
      busyNow.current = false;
    }
  }

  if (scope === "none") return null;
  if (scope === "loading")
    return (
      <p class="muted" role="status">
        {w.loading}
      </p>
    );
  if (scope === "failed")
    return (
      <p class="warn" role="alert">
        {w.failedToLoad}
      </p>
    );
  const everyone = scope.visibility === "everyone";
  const byHand = scope.byHand;
  const busy = wait !== null; // (a timed-out change may still be queued: no second press until the page is reloaded)
  const max = scope.max ?? 25;
  return (
    <section
      class="stack"
      aria-labelledby="channel-scope-heading"
      id="channel-scope"
    >
      <h3 id="channel-scope-heading">{w.heading}</h3>
      <p>{everyone ? w.saidEveryone : w.saidPeople}</p>
      <p>{everyone ? w.transcriptsEveryone : w.transcriptsPeople}</p>
      {everyone && <p class="small muted">{w.everyoneWarning}</p>}
      <p class="small muted">{w.scopeNote}</p>
      {byHand === undefined && <p class="small muted">{w.dmOnly}</p>}
      <p class={report?.kind === "saved" ? "" : "small muted"} role="status">
        {report?.kind === "saved" ? report.text : ""}
      </p>
      <p class="warn small" role="alert">
        {report?.kind === "error" ? report.text : ""}
      </p>
      {wait && wait.state === "timed_out" && <p role="status">{w.quiet}</p>}
      {wait && wait.state !== "timed_out" && (
        <WorkProgress
          stage={wait.state === "working" ? w.working : w.waiting}
          startedAt={wait.progress?.startedAt ?? wait.since}
          updatedAt={wait.progress?.updatedAt}
          serverNow={wait.progress?.serverNow}
          state={wait.progress?.state ?? "running"}
        />
      )}
      {byHand !== undefined && (
        <>
          <p class="small muted">{w.tap}</p>
          <div class="row" role="group" aria-label={w.choose}>
            {(["people", "everyone"] as const).map((choice) => (
              <button
                key={choice}
                type="button"
                class={
                  scope.visibility === choice ? "button" : "button secondary"
                }
                aria-pressed={scope.visibility === choice}
                aria-disabled={busy}
                onClick={() => {
                  if (scope.visibility === choice || busy) return;
                  if (choice === "everyone") return setAsking(true);
                  void change(
                    choice,
                    { setting: "channels_visibility", value: choice },
                    w.savedChoice(false),
                  );
                }}
              >
                {choice === "everyone" ? w.everyone : w.people}
                {scope.visibility === choice ? ` ✓` : ""}
              </button>
            ))}
          </div>
          {asking && (
            <div class="stack" role="group" aria-label={w.askEveryone}>
              <p>{w.askEveryone}</p>
              <span class="row">
                <button
                  type="button"
                  class="button secondary"
                  onClick={() => setAsking(false)}
                >
                  {w.cancel}
                </button>
                <button
                  type="button"
                  class="button"
                  onClick={() => {
                    setAsking(false);
                    void change(
                      "everyone",
                      { setting: "channels_visibility", value: "everyone" },
                      w.savedChoice(true),
                    );
                  }}
                >
                  {w.yesEveryone}
                </button>
              </span>
            </div>
          )}
          <h4>{w.listHeading}</h4>
          <p class="muted small">{w.listLead(max)}</p>
          {byHand.length === 0 ? (
            <p class="small muted">{w.nobody}</p>
          ) : (
            <ul class="campaigns">
              {byHand.map((p) => (
                <li key={p.userId}>
                  <span class="row">
                    <strong>{p.name}</strong>
                    <button
                      type="button"
                      class="button secondary"
                      aria-label={w.removeLabel(p.name)}
                      aria-disabled={busy}
                      onClick={() =>
                        !busy &&
                        void change(
                          p.userId,
                          {
                            setting: "channel_person",
                            value: p.userId,
                            on: false,
                          },
                          w.savedRemove(p.name),
                        )
                      }
                    >
                      {w.remove}
                    </button>
                  </span>
                </li>
              ))}
            </ul>
          )}
          <p class="small muted">{w.alsoSee}</p>
          <h4>{w.addHeading}</h4>
          {byHand.length >= max ? (
            <p class="small muted">{w.full(max)}</p>
          ) : (
            <div class="stack">
              <label class="stack">
                <span>{w.searchLabel}</span>
                <input
                  type="search"
                  value={query}
                  onInput={(e) =>
                    setQuery((e.target as HTMLInputElement).value)
                  }
                  maxLength={60}
                  autocomplete="off"
                />
              </label>
              {people === "loading" && (
                <p class="muted small" role="status">
                  {query.trim() === "" ? w.loadingMembers : w.searching}
                </p>
              )}
              {people === "failed" && (
                <p class="warn small" role="alert">
                  {w.searchFailed}
                </p>
              )}
              {Array.isArray(people) && people.length === 0 && (
                <p class="small muted">
                  {query.trim() === "" ? w.nobodyToAdd : w.noMatch}
                </p>
              )}
              <p class="small muted">{w.inDiscord}</p>
              {Array.isArray(people) && people.length > 0 && (
                <ul class="campaigns">
                  {people.map((c) => (
                    <li key={c.userId}>
                      <span class="row">
                        <strong>{c.name}</strong>
                        <button
                          type="button"
                          class="button"
                          aria-label={w.addLabel(c.name)}
                          aria-disabled={busy}
                          onClick={() =>
                            !busy &&
                            void change(
                              c.userId,
                              {
                                setting: "channel_person",
                                value: c.userId,
                                on: true,
                              },
                              w.savedAdd(c.name),
                            )
                          }
                        >
                          {w.add}
                        </button>
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}
