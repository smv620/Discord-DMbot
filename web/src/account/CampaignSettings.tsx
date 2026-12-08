/** @jsxImportSource preact */
// The Settings group of a campaign's page (#2461, #2484): the game masters' current choices, and the
// three the site can change (who can see the DM screen, how much DMbot says, how long transcripts are
// kept). A choice is sent to the bot through the website's queue; the bot applies it exactly as
// Discord's button does and the page waits for its answer. Hand over, pause and delete stay in
// Discord, and their steps are shown only to the campaign's owner.
import { useEffect, useRef, useState } from "preact/hooks";

import { campaignPage as words } from "../content/campaign-page";
import { WORLD_LIVE } from "../content/world-switch";
import { CHANNEL_SCOPE_LIVE } from "../content/channel-scope-switch";
import { CO_DMS_LIVE } from "../content/game-masters-switch";
import { OPTIONAL_RULES_LIVE } from "../content/optional-rules-switch";
import { PAUSE_LIVE } from "../content/pause-switch";
import { stageWords } from "../content/work-progress";
import { AUTO_ADD_LIVE } from "../content/auto-add-switch";
import { MAP_CHECKS_LIVE } from "../content/map-checks-switch";
import { RULES_CARDS_LIVE } from "../content/rules-cards-switch";
import { CALENDAR_LIVE } from "../content/calendar-switch";
import { MARKS_LIVE } from "../content/marks-switch";
import { SHARE_STORY_LIVE } from "../content/share-story-switch";
import { FEATURES_LIST_LIVE } from "../content/features-list-switch";
import { INVITE_LIVE } from "../content/invite-switch";
import { KIND_OFFERS_LIVE } from "../content/kind-offers-switch";
import { RULESETS_LIVE } from "../content/rulesets-switch";
import { STORY_MODE_LIVE } from "../content/story-mode-switch";
import { ApiError, type AccountApi, type CampaignPage, type CampaignSettingName, type JobProgress } from "./api";
import LazyPanel from "./LazyPanel";
import { useObservedWait } from "./useObservedWait";
import WorkProgress from "./WorkProgress";
import { GIVE_UP_MS, LATE_POLL_MS, OFFLINE_AFTER_MS, POLL_MS, SLOW_AFTER_MS } from "./settings-timing";

// (the timings are re-exported for the pages and tests that already import them from here)
export { GIVE_UP_MS, LATE_POLL_MS, OFFLINE_AFTER_MS, POLL_MS, SLOW_AFTER_MS };

type Phase =
  | { kind: "idle" }
  // `late`: past OFFLINE_AFTER_MS, so the page says DMbot is not answering, but keeps any progress the bot still reports.
  | { kind: "saving"; seen: "waiting" | "working"; progress?: JobProgress | null | undefined; late?: boolean }
  | { kind: "saved"; note: string }
  | { kind: "error"; message: string }
  | { kind: "confirm"; value: string };

const current = (s: NonNullable<CampaignPage["settings"]>): Record<CampaignSettingName, string> => ({
  visibility: s.visibility,
  level: s.level === "quiet" || s.level === "normal" ? s.level : "", // "chatty" is an old choice Discord no longer offers: press neither, so both can be chosen
  retention: s.keepDays === null ? "forever" : String(s.keepDays),
});

const label = (setting: CampaignSettingName, value: string): string =>
  words.options[setting]?.find(([v]) => v === value)?.[1] ?? value;

/** A shorter limit than the one kept now: it deletes old sessions, so it is asked about first. */
function shorter(now: string, next: string): boolean {
  if (next === "forever") return false;
  if (now === "forever") return true;
  return Number(next) < Number(now);
}

/** Discord's words with its `**bold**` marks taken out: the page shows plain text. */
const plain = (note: string): string =>
  note
    .replaceAll("**", "")
    .replace(/<[@#][&!]?\d+>/g, "") // channel and role mentions mean nothing on a web page
    .replace(/\s*\n+\s*/g, " ")
    .trim();

function refusal(kind: string): string {
  if (kind === "not-allowed") return words.notAllowed;
  if (kind === "not-found") return words.campaignGone;
  if (kind === "bad-value" || kind === "bad-setting") return words.badChoice;
  if (kind === "too-soon") return words.tooSoon;
  return words.failed;
}

function answerWords(error: string, note: string): string {
  if (error === "refused") return `${words.refused} ${plain(note)}`;
  if (error === "not_allowed") return words.notAllowed;
  if (error === "not_found") return words.campaignGone;
  if (error === "bad_value" || error === "bad_setting") return words.badChoice;
  return words.failed;
}

function Control({
  id,
  setting,
  value,
  phase,
  onChoose,
  onConfirm,
  onKeep,
}: {
  id: string;
  setting: CampaignSettingName;
  value: string;
  phase: Phase;
  onChoose: (v: string) => void;
  onConfirm: (v: string) => void;
  onKeep: () => void;
}) {
  const busy = phase.kind === "saving"; // (also while the bot is not answering: a second tap would queue a second change)
  const options = words.options[setting] ?? [];
  // The wait shows the shared panel (#3347); only a finished or refused change is said in words.
  const seen = useObservedWait(phase.kind === "saving", phase.kind === "saving" ? phase.seen : "");
  const line =
    phase.kind === "saved"
      ? phase.note || words.saved // the bot's own note already starts with "Saved."
      : phase.kind === "error"
        ? phase.message
        : "";
  return (
    <li>
      <div role="group" aria-labelledby={id} class="stack">
        <span class="campaign-name" id={id}>
          {words.controls[setting]}
        </span>
        <span class="row">
          {options.map(([v, text]) => (
            <button
              key={v}
              type="button"
              class={v === value ? "button" : "button secondary"}
              aria-pressed={v === value}
              disabled={busy}
              onClick={() => v !== value && onChoose(v)}
            >
              {text}
            </button>
          ))}
        </span>
      </div>
      {phase.kind === "confirm" && (
        <div class="panel" role="group" aria-labelledby={`${id}-warning`}>
          <p id={`${id}-warning`}>{words.retentionWarning(label(setting, phase.value))}</p>
          <p class="row">
            <button type="button" class="button" onClick={() => onConfirm(phase.value)}>
              {words.deleteAfter(label(setting, phase.value))}
            </button>
            <button type="button" class="button secondary" onClick={onKeep}>
              {words.keepAsIs}
            </button>
          </p>
        </div>
      )}
      {phase.kind === "saving" && seen.startedAt !== null && (
        <WorkProgress
          stage={stageWords(words.stage, phase.seen === "working" ? "saving" : "waiting")}
          startedAt={phase.progress?.startedAt ?? seen.startedAt}
          updatedAt={phase.progress?.updatedAt ?? seen.movedAt}
          // With no progress from the bot, the page's own clock is used: no skew correction for it.
          serverNow={phase.progress?.serverNow ?? Math.floor(Date.now() / 1000)}
          state={phase.progress?.state ?? (phase.late || seen.quiet ? "stalled" : "running")}
        />
      )}
      {phase.kind === "saving" && phase.late && <p class="small">{words.offline}</p>}
      {/* Two steady live regions: a region whose role changes after it appears is often not read out. */}
      <p class="small muted" role="status">
        {phase.kind === "error" ? "" : line}
      </p>
      <p class="warn small" role="alert">
        {phase.kind === "error" ? line : ""}
      </p>
    </li>
  );
}

export default function CampaignSettings({
  api,
  campaignRef,
  page,
}: {
  api: AccountApi;
  campaignRef: string;
  page: CampaignPage;
}) {
  const s = page.settings;
  const owner = page.role === "owner";
  const [values, setValues] = useState<Record<CampaignSettingName, string> | null>(s ? current(s) : null);
  // Set when the owner pauses or unpauses from the panel below, so the row above agrees without a reload.
  const [pausedNow, setPausedNow] = useState<boolean | null>(null);
  const [phases, setPhases] = useState<Record<CampaignSettingName, Phase>>({
    visibility: { kind: "idle" },
    level: { kind: "idle" },
    retention: { kind: "idle" },
  });
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);
  const set = (setting: CampaignSettingName, phase: Phase) =>
    live.current && setPhases((before) => ({ ...before, [setting]: phase }));

  async function send(setting: CampaignSettingName, value: string, confirm: boolean) {
    if (!api.setCampaignSetting || !api.campaignSettingAnswer) return set(setting, { kind: "error", message: words.failed });
    set(setting, { kind: "saving", seen: "waiting" });
    let answer: string;
    try {
      answer = await api.setCampaignSetting(campaignRef, { setting, value, ...(confirm ? { confirm: true } : {}) });
    } catch (error) {
      return set(setting, { kind: "error", message: refusal(error instanceof ApiError ? error.kind : "server") });
    }
    const started = Date.now();
    for (let i = 0; live.current; i += 1) {
      const behind = Date.now() - started > OFFLINE_AFTER_MS;
      await new Promise((r) => setTimeout(r, behind ? LATE_POLL_MS : POLL_MS[Math.min(i, POLL_MS.length - 1)]));
      if (!live.current) return;
      const waited = Date.now() - started;
      // What the page says while it waits, whether the look worked or not: a site that cannot be
      // reached must not leave "Saving…" showing for an hour.
      // While the bot has not answered, the wait shows its stage and progress; past the offline time it also says so,
      // and keeps showing whatever progress the bot still reports.
      const say = (state?: "waiting" | "working", progress?: JobProgress | null) => {
        const late = waited > OFFLINE_AFTER_MS;
        if (state !== undefined) return set(setting, { kind: "saving", seen: state === "working" ? "working" : "waiting", progress, late });
        if (late && live.current)
          setPhases((before) => {
            const cur = before[setting];
            return cur.kind === "saving" ? { ...before, [setting]: { ...cur, late: true } } : before;
          });
      };
      // The queue forgets a choice after an hour. Look once more before giving up, in case the
      // answer came just now.
      const final = waited > GIVE_UP_MS;
      let got;
      try {
        got = await api.campaignSettingAnswer(campaignRef, answer);
      } catch (error) {
        // The queue forgets a choice after an hour; before that a look that fails is tried again.
        if (error instanceof ApiError && error.kind === "not-found") return set(setting, { kind: "error", message: words.timedOut });
        // Being signed out or no longer a game master will not mend by waiting.
        if (error instanceof ApiError && (error.kind === "not-allowed" || error.kind === "signed-out")) return set(setting, { kind: "error", message: refusal(error.kind) });
        if (final) return set(setting, { kind: "error", message: words.timedOut });
        say();
        continue; // a look that fails is tried again until the hour is up
      }
      if (got.state === "done") {
        setValues((before) => (before ? { ...before, [setting]: value } : before));
        return set(setting, { kind: "saved", note: plain(got.note) });
      }
      if (got.state === "failed") {
        if (got.error === "needs_confirm") return set(setting, { kind: "confirm", value });
        return set(setting, { kind: "error", message: answerWords(got.error, got.note) });
      }
      if (final) return set(setting, { kind: "error", message: words.timedOut });
      // Offline is a thing to say, not a reason to stop: the bot may still answer within the hour.
      say(got.state, got.progress);
    }
  }

  function choose(setting: CampaignSettingName, value: string) {
    if (setting === "retention" && values && shorter(values.retention, value)) return set(setting, { kind: "confirm", value });
    void send(setting, value, false);
  }

  const settingRows: CampaignSettingName[] = ["visibility", "level", "retention"];
  const discordOnly: "handOver"[] = owner ? ["handOver"] : [];
  return (
    <section class="stack" aria-labelledby="settings-heading" id="settings">
      <h2 id="settings-heading">{words.groups.settings}</h2>
      <p class="muted small">{words.settingsLead}</p>
      <ul class="campaigns">
        {values &&
          settingRows.map((setting) => (
            <Control
              key={setting}
              id={`setting-${setting}`}
              setting={setting}
              value={values[setting]}
              phase={phases[setting]}
              onChoose={(v) => choose(setting, v)}
              onConfirm={(v) => void send(setting, v, true)}
              onKeep={() => set(setting, { kind: "idle" })}
            />
          ))}
        <li>
          <span class="campaign-name">{words.settingsLabels.gameMasters}</span>
          {s && <span class="block">{words.gameMastersCount(s.gameMasters)}</span>}
          {/* The list is changed on the page below once the website can (CO_DMS_LIVE); until then, in Discord. */}
          {!(CO_DMS_LIVE && api.campaignGameMasters) && (
            <span class="small muted block">{words.doThisInDiscord(words.paths.gameMasters)}</span>
          )}
        </li>
        <li>
          <span class="campaign-name">{words.settingsLabels.pause}</span>
          {s && <span class="block">{(pausedNow ?? s.paused) ? words.pausedYes : words.pausedNo}</span>}
          {/* Every game master sees whether it is paused; only the owner is given the steps. */}
          {owner && !(PAUSE_LIVE && api.setCampaignSetting) && (
            <span class="small muted block">{words.doThisInDiscord(words.paths.pause)}</span>
          )}
        </li>
        {WORLD_LIVE && s && s.world !== undefined && s.worldChoices && api.setCampaignSetting && (
          <li>
            <LazyPanel key={`world-${campaignRef}`} load={() => import("./WorldPanel")} what="the campaign's setting" props={{ api, campaignRef, world: s.world, choices: s.worldChoices }} />
          </li>
        )}
        {!(WORLD_LIVE && s?.worldChoices && api.setCampaignSetting) && s && s.world !== undefined && (
          <li>
            <span class="campaign-name">{words.world.label}</span>
            <span class="block">
              {s.world === null ? words.world.none : s.world.guessed ? words.world.guessed(s.world.name) : words.world.chosen(s.world.name)}
            </span>
            {(s.world === null || s.world.guessed) && (
              <span class="small muted block">{s.world === null ? words.world.chooseInDiscord : words.world.keepInDiscord}</span>
            )}
          </li>
        )}
        {discordOnly.map((key) => (
          <li key={key}>
            <span class="campaign-name">{words.settingsLabels[key]}</span>
            <span class="small muted block">{words.doThisInDiscord(words.paths[key])}</span>
          </li>
        ))}
        {!owner && <li class="small muted">{words.ownerOnlyNote}</li>}
      </ul>
      {PAUSE_LIVE && owner && s && api.setCampaignSetting && (
        <LazyPanel load={() => import("./PausePanel")} what="pause" props={{ api, campaignRef, paused: pausedNow ?? s.paused, onChanged: setPausedNow }} />
      )}
      {MAP_CHECKS_LIVE && s && s.mapChecks !== undefined && api.setCampaignSetting && (
        <LazyPanel load={() => import("./MapChecksPanel")} what="map checks" props={{ api, campaignRef, on: s.mapChecks }} />
      )}
      {RULES_CARDS_LIVE && s && s.rulesCards !== undefined && api.setCampaignSetting && (
        <LazyPanel load={() => import("./RulesCardsPanel")} what="rules cards" props={{ api, campaignRef, on: s.rulesCards }} />
      )}
      {/* A game master's own panel (#5364 slice 3): the calendar reads its own door, which answers a player with not found, so it shows nothing for one. */}
      {CALENDAR_LIVE && s && s.mapChecks !== undefined && api.calendar !== undefined && (
        <LazyPanel key={campaignRef} load={() => import("./CalendarPanel")} what="the game calendar" props={{ api, campaignRef }} />
      )}
      {/* The DM's marks of the day (#5420): its own door answers a player with nothing, so it shows nothing for one. */}
      {MARKS_LIVE && s && s.mapChecks !== undefined && api.clockMarks !== undefined && (
        <LazyPanel key={`marks-${campaignRef}`} load={() => import("./MarksPanel")} what="the marks of the day" props={{ api, campaignRef }} />
      )}
      {SHARE_STORY_LIVE && s && s.shareImprove !== undefined && api.setCampaignSetting && (
        <LazyPanel load={() => import("./ShareStoryPanel")} what="sharing the story" props={{ api, campaignRef, on: s.shareImprove }} />
      )}
      {AUTO_ADD_LIVE && s && s.askBeforeAdding !== undefined && api.setCampaignSetting && (
        <LazyPanel load={() => import("./AskBeforeAddingPanel")} what="Ask me before adding" props={{ api, campaignRef, on: s.askBeforeAdding }} />
      )}
      {STORY_MODE_LIVE && s?.storyMode && api.setCampaignSetting && (
        <LazyPanel load={() => import("./StoryModePanel")} what="the shared story" props={{ api, campaignRef, mode: s.storyMode }} />
      )}
      {RULESETS_LIVE && s?.mainRules && s.fallbackRules && api.setCampaignSetting && (
        <LazyPanel load={() => import("./RulesetsPanel")} what="the main rules" props={{ api, campaignRef, main: s.mainRules, fallback: s.fallbackRules }} />
      )}
      {INVITE_LIVE && s?.dndbeyondInvite !== undefined && api.setCampaignSetting && (
        <LazyPanel load={() => import("./InvitePanel")} what="the campaign invite" props={{ api, campaignRef, invite: s.dndbeyondInvite }} />
      )}
      {CO_DMS_LIVE && api.campaignGameMasters && (
        <LazyPanel load={() => import("./GameMasters")} what="the game masters" props={{ api, campaignRef }} />
      )}
      {/* Who can see the campaign's channels (#3894): any of the campaign's people reads the choice; only a game master gets the list and the buttons. */}
      {CHANNEL_SCOPE_LIVE && api.channelScope && api.setCampaignSetting && (
        <LazyPanel key={`scope-${campaignRef}`} load={() => import("./ChannelScopePanel")} what="who can see the channels" props={{ api, campaignRef }} />
      )}
      {KIND_OFFERS_LIVE && api.campaignKindOffers && (
        <LazyPanel load={() => import("./KindOffersPanel")} what="the words DMbot stopped asking about" props={{ api, campaignRef }} />
      )}
      {FEATURES_LIST_LIVE && page.features && (
        <LazyPanel load={() => import("./FeaturesList")} what="what is switched on" props={{ features: page.features }} />
      )}
      {OPTIONAL_RULES_LIVE && api.campaignOptionalRules && (
        <LazyPanel
          load={() => import("./OptionalRules")}
          what="the optional rules"
          props={{ api, campaignRef }}
        />
      )}
    </section>
  );
}
