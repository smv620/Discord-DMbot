"""Configuration from environment variables (a .env file in the repo root works too)."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from dmbot import imports_switch
from dmbot.ai import DEFAULT_MODELS, AIModels
from dmbot.entitlements import parse_free_guilds, parse_free_users
from dmbot.logs import LOG_FORMATS, LOG_LEVELS
from dmbot.mail import MailConfigError, MailSettings, load_mail_settings
from dmbot.memory.continuity import Levels
from dmbot.memory.recall import DEFAULT_BUDGET
from dmbot.sharding import ShardConfigError, ShardSettings, parse_shards
from dmbot.transcription.config import (
    TranscriptionConfigError,
    TranscriptionSettings,
    load_transcription_settings,
)

# Characters of confirmed story the DM sidebar's prompt may hold (#1370): about one more
# "campaign names" section (five lines of up to 200), so the prompt stays near today's size.
SIDEBAR_RECALL_BUDGET = 1000


DEFAULT_POOL_MAX = 10  # today's value: nothing changes for a deployment that sets nothing
MAX_POOL_MAX = 100  # a typo like 1000 would eat Postgres' connection limit


class ConfigError(ValueError):
    pass


MAX_KEEP_DAYS = 3650  # ten years: plenty, and far from overflowing a timestamp


@dataclass(frozen=True, slots=True)
class Settings:
    discord_token: str = field(repr=False)
    ears_secret: str = field(repr=False)
    ears_host: str = "127.0.0.1"
    ears_port: int = 8765
    dev_guild_id: int | None = None
    # Servers whose old per-server copy of the slash commands is removed once at start (#1767).
    clear_guild_commands: tuple[int, ...] = ()
    database_url: str = field(default="", repr=False)  # contains the password
    # The most connections this process holds open to Postgres (#77). Ten is what DMbot always
    # used; with many shard pods, about 4 each keeps them under Postgres' own limit.
    database_pool_max: int = 10
    data_dir: Path = Path("data")
    transcription: TranscriptionSettings = field(default_factory=TranscriptionSettings)
    shards: ShardSettings = field(default_factory=ShardSettings)
    log_format: str = "text"
    log_level: str = "INFO"
    # AI text calls (reading a document into a names list). Empty: switched off.
    ai_key: str = field(default="", repr=False)
    # The model each AI tier uses (#1006): FAST, CAREFUL and DEEP. `ai_model_notice` is a
    # line to log at start-up when the old setting name was used.
    ai_models: AIModels = DEFAULT_MODELS
    ai_model_notice: str = ""
    # Who writes the recap (the creative tier, #2575): "anthropic" (the default) or "gemini", which
    # needs `gemini_key` (a billing-enabled Google key) and a Gemini name in AI_MODEL_CREATIVE.
    # Off unless set; with no key the writer stays on Anthropic and `ai_model_notice` says so.
    ai_provider_creative: str = "anthropic"
    # What the recap writer reads (#2590): the beat sheet (default) or the cleaned transcript with
    # PlotBot's guide. Apart from the provider, so each change is tested on its own.
    recap_writer_reads: str = "beats"
    # The careful tier's last editing pass over each finished recap (#2952). On unless
    # RECAP_FINAL_READ is 0.
    recap_final_read: bool = True
    # The writer's message front (the beats, the transcript and the blocks after it) is marked to be
    # remembered between the writer, its retries and its revisions (#4054). A write costs 1.25 times
    # an input token, so it is off until the server's logs show that recaps revise or retry often
    # enough to pay for it. Off unless RECAP_CACHE.
    recap_cache: bool = False
    # The disk check (#4075): a warning at this percent of the disk used, and the owner told at the
    # alert one.
    disk_warn_pct: int = 85
    disk_alert_pct: int = 95
    # The memory check (#5461): the same two levels, for the server's memory.
    memory_warn_pct: int = 85
    memory_alert_pct: int = 95
    # The split of a session's opening through the three-pass structured-output adapter (#2714):
    # a strong model drafts, a fast one fills the schema. Off unless RECAP_STRUCTURED_OUTPUT_SPLIT.
    recap_structured_output_split: bool = False
    # The same for the beat sheet. Off unless RECAP_STRUCTURED_OUTPUT_BEATS.
    recap_structured_output_beats: bool = False
    gemini_key: str = field(default="", repr=False)
    # Graph improvement reports posted to the owner's private repository (#3742): the repository as
    # owner/name and a fine-grained token for that one repository (Discussions: read and write).
    # Either empty: nothing is posted. The token is never printed or logged.
    improvements_repo: str = ""
    improvements_token: str = field(default="", repr=False)
    # How long Undo works on campaign memory; older change-log entries are deleted (#164).
    memory_keep_days: int = 30
    # The owner's own Discord accounts: free access, no caps (#771). Never logged.
    free_users: frozenset[int] = field(default=frozenset(), repr=False)
    free_guilds: frozenset[int] = field(default=frozenset(), repr=False)
    # Plan checks at /dmbot start and the hours warnings (#437 part 2). Off until the
    # website goes live (#498): the meter records either way, and nobody is refused
    # before they can pay. `site_url` is where the refusals send people.
    enforce_plans: bool = False
    site_url: str = ""
    # The DM sidebar's ways in (#935) use the answer engine (#934) only when this is on.
    # Off until the sidebar's 17 test answers have been read (#954).
    sidebar_on: bool = False
    # The story extractor (phase 5a, #1297) reads each session with one AI call per batch of
    # lines. Off, and not shown to customers, until it passes its measurement (#1282); with it
    # off nothing calls the AI and the after-session step has nothing to ask.
    story_extractor_on: bool = False
    ai_feed_on: bool = False  # the DM's live window on the AI's prompts and replies (#3710)
    # The second question of each batch (#2412): theories, reveals, frame-ups and divinations,
    # kept as beliefs for the DM to place. Off until the extractor is; it only runs when the
    # extractor does, inside the same call limits.
    story_readings_on: bool = False
    # The scene of each waiting question (#3596): a short AI summary of who, where and what, written
    # after the session from the lines the question came from. Off until the extractor is; it
    # only runs when the extractor does, inside the same call limits.
    story_scenes_on: bool = False
    # A third question of each batch (#3175 slice 4): deeds the party did, proposed for the DM to
    # record. Off until the extractor is; it only runs when the extractor does, inside the same
    # call limits. Nothing is stored yet while storing is not built.
    story_deeds_on: bool = False
    # A fourth question (#2996, part 2 slice 1): who learned what, proposed for the DM to keep.
    # Off until dev1's sample run; only runs when the extractor does, inside the same call limits.
    story_reveals_on: bool = False
    # Quests slice 5a (#4522): after a session, the new story threads the table's talk starts are
    # suggested on the 📜 card. Off until dev1's scored sample run shows the other counts no worse
    # (Supervisor's ruling C on #4522; docs/GO_LIVE.md)
    story_threads_on: bool = False
    # MapBot's "how far" and "which way" answers from kept maps (#4670 4b), and 4c's private note
    map_measure_on: bool = False
    # MapBot's layers from maps (#4259 slice 8a): what a map shows outright (a legend, a labelled
    # border, a colour key, a terrain symbol) written as layer rows for the DM to check. Off until
    # dev1's scored run on the sample map (rows found, wrong rows, false notes per layer).
    map_layers_on: bool = False
    # Ask the reveal question only of batches that could hold one (#2996): off until dev1's run
    # shows the kept reveals don't drop with it on.
    story_reveals_precheck: bool = False
    # Unnamed beings met in play kept apart from the names until the DM names one (#3172 slice 5),
    # asked in the claims call itself. Off until the DM's list of them (#4045) has merged
    # (Supervisor, 2026-11-10).
    met_unnamed_on: bool = False
    # A character's card says who they are in one sentence, where they were first met and when last
    # mentioned (#5050), made by a background job (DMBOT_CARD_SUMMARY, off until dev1 has read ten
    # cards on the sample campaign and they are right).
    card_summary_on: bool = False
    # A monthly budget for DMbot's AI, in dollars (#5270): warnings at 80% and 100%, nothing stops.
    # 0 is off.
    ai_monthly_budget_usd: float = 0.0
    # #4229 1d: the session reader also asks which languages a character was heard speaking, each
    # a question for the DM (DMBOT_SESSION_LANGUAGES, off until dev1's language_cases counts)
    session_languages_on: bool = False
    # docs/design/session_names.md slice 2: after a session, an AI reader lists the names said,
    # judged by what is said about them, never by capitals; joined with the scan's suggestions
    # (DMBOT_SESSION_NAMES, off until dev1's typed, no-capitals and spoken counts)
    session_names_on: bool = False
    # #5055 slice B (dev tools, server only): a folder where the after-session name step writes,
    # for a sample campaign only, each candidate with the fixed reason it ended with (empty: off)
    name_trace_dir: str = ""
    name_trace_guild: int = 0  # the test server: the trace is written there only (#5055 B)
    # #4537 slice 6b: the session reader also hears a player character saying goodbye to the
    # party, each an after-session question for the DM, never a closed stretch
    # (DMBOT_PARTY_LEAVES, off until the sample's counts show no false goodbye questions)
    party_leaves_on: bool = False
    # a character who joins a party with members is asked about ("What does Mira know about what
    # came before?") instead of copied what the party knows (DMBOT_PARTY_JOIN, #4537 slice 2b; off
    # until dev1's check on the test server)
    party_join_on: bool = False
    # #4260 10c-2: the session reader also hears snow, frost or heat the DM described in a named
    # place, and the DM gets a private note when it plainly can't fit the kept climate
    # (DMBOT_WEATHER_NOTES, off until dev1's weather_cases counts)
    weather_notes_on: bool = False
    # Private scenes between two player characters (#2996 rule 5), found by code after a session
    # from the game clock and who spoke: no AI call. Off until dev1 has checked it (Supervisor,
    # 2026-11-10).
    private_scenes_on: bool = False
    # Scene moves (#4173 slice 4): send only the DM lines whose stored numbers look like a move
    # to the AI. Off (Supervisor's ruling, 2026-11-13): every DM line goes to the one call until
    # dev1 has tuned the filter on the sample session (`devtools.scene_moves_tune`) to 95%.
    scene_filter_on: bool = False
    # Names read from an upload's pictures (#4003): the words the picture reading gives go through
    # the lore reader too, each name checked against the document's own; one it can't resolve waits
    # in Names to check, its note saying so. Off until the picture reading (CloudDev-lead's half) is
    # built and dev1 has checked a sample.
    picture_names_on: bool = False
    # Reading an uploaded PDF's pictures (#4003; Supervisor's ruling on #4003): its maps, tables
    # and handouts are taken out (`memory.pdf_pictures`) and their cost shown before the DM's yes.
    # Reading them (a vision call, slice b) and keeping them for the DMs alone (slice c) are still
    # to come, so this stays off until they are and dev1's counts on the invented fixture are in.
    picture_reading_on: bool = False
    # Who a waiting name is (#3602): after a session, the AI ranks the few entries each name to
    # check could be, kept for the DM's card and the website. It only ranks: nothing is applied.
    # Off until the extractor is; it only runs when the extractor does, inside the same call limits.
    story_who_on: bool = False
    story_who_apply_on: bool = False  # DMbot joins a name itself when sure (#3602, slice 4)
    # DMbot guesses which NPCs and groups know each lore statement (#2959 item 3 of 10-29)
    story_npc_guess_on: bool = False
    # A recap picks its beats by how much their names matter to the story (#3172 slice 4): the
    # importance rank sorts first and the connection score breaks ties. Off until dev1's
    # before-and-after `recap_run --score` table and the owner's go.
    recap_by_rank_on: bool = False
    # Discord's player pickers list the DM's remembered players first, marked (#4724, the Discord
    # half of #4226). Off until the website's half goes live with it (`REMEMBERED_PLAYERS_LIVE`).
    remembered_players_on: bool = False
    # The recap writer is given the land, climate, ruler, culture and people of the places a session
    # visited, as the players know them, as background (#4721, MapBot slice 10b). Off until dev1's
    # before-and-after `recap_run --score` counts are in and the owner's go.
    recap_colour_on: bool = False
    # The recap cites each partial reveal of the session (who learned something, never what) as a
    # non-specific sentence, and its checks refuse added detail (#4737, #2997). Off until dev1's
    # before-and-after `recap_run --score` counts are in and the owner's go.
    recap_reveals_on: bool = False
    # Mine family connections only (#2960; owner, 2026-10-29): a claim that is not a family role
    # is dropped in code, and no readings are asked. Off: every kind of claim, as before.
    story_family_only: bool = False
    # The theatrical transcript (#3244, stage 1 of #3242): a DM-only working copy of a session with
    # every "him" and "it" resolved in brackets. Off until dev1's measured run; with it off nothing
    # is asked of the AI and the session is exactly as it was.
    theatre_on: bool = False
    # The recap's "did we miss anything" check and its fact check also read the session's script
    # (#3901, part 2). Needs theatre_on; off until dev1's scores are in.
    recap_reads_script: bool = False
    # The worker (#2128): with it on, work that can be done away from Discord leaves the bot, and
    # what it wants said goes through the outbox (#3843: the recap-ready line first). Off, the bot
    # does it all itself as before, so flipping it back is the rollback.
    worker_on: bool = False
    # The name step of a session's end in the worker too (#4905 4c); needs DMBOT_WORKER. Off.
    worker_names_on: bool = False
    # The relationship reader beside the old one (#3244), on the test server only.
    rel_read_on: bool = False
    # The start-up wizard's link, offered first by the New campaign buttons (#3955): off until dev1
    # turns it on.
    wizard_link_on: bool = False
    # The Discord Game calendar's "Build on the website" link (#5382); flipped with the website's
    # CALENDAR_LIVE so the link never leads to a page that is not there.
    web_calendar_on: bool = False
    # A story role the importance reading proposes is matched to one the campaign has, by meaning
    # (#3172): needs meaning search and the Voyage key too. Off until dev1's golden-set counts.
    role_match: bool = False
    # After a session, PlotBot grades the contradictions one point of view holds (#2660), major or
    # minor, and the grades are kept for the DM. Off until the extractor is; it runs inside the
    # extractor's plan check and call limits (at most a few calls a session).
    story_contradictions_on: bool = False
    # After a session, the report for the website (#2661): PlotBot grades the minor contradictions
    # and sorts what the party has wrong, and the DM answers on the page. Same gates as the grades.
    story_report_on: bool = False
    # Images posted in the table chat are described once by the AI (#2450). Off until dev1 has run
    # a live check; with it off no image is fetched or sent anywhere. `table_images_per_day` is the
    # most images one campaign has described in a day (each counts toward its AI use); past it an
    # image is noted as not described.
    table_images_on: bool = False
    table_images_per_day: int = 40
    # Kept pictures (#3274): a picture posted by someone who agreed under consent version 7 is kept
    # with the campaign in a private Cloudflare R2 bucket and gets a link. Off until the consent
    # wording is live; with it off nothing is stored. `picture_storage_mb` is what one campaign may
    # keep (a setting so it can change later; the oldest non-permanent pictures go first, and
    # permanent ones may total 80% of it). The R2 keys come from `.env` and are never logged.
    pictures_kept: bool = False
    picture_storage_mb: int = 500
    r2_account_id: str = ""
    r2_access_key: str = field(default="", repr=False)
    r2_secret_key: str = field(default="", repr=False)
    r2_bucket: str = ""
    # The staging bucket the website puts a sent map in (#4347): the bot reads and deletes there
    # (the account is the pictures bucket's). Blank: a sent map answers `failed` and no upload is
    # possible, since the website's own key stays blank until this is set.
    r2_staging_bucket: str = ""
    r2_staging_access_key: str = field(default="", repr=False)
    r2_staging_secret_key: str = field(default="", repr=False)
    # Hand-over by email (#2532): off until slices B to D and the accept page are live. While it is
    # off, 🤝 Hand over keeps its member picker and the email route answers 404.
    handover_email_on: bool = False
    recaps_on: bool = False  # cinematic recaps (#1382): off until dev1's quality check
    # PlotBot's check of each recap before it is accepted (#2122); needs recaps on. Off by default.
    plot_check_on: bool = False
    # "Questions for you" (#3435): the private notices and reminders. Off by default until the
    # Questions message they point to is live; the counts for the website are written either way.
    questions_on: bool = False
    # Importing older sessions (#2105): off for everyone until dev1 has checked a real import,
    # and on for the listed servers alone (#2259). The web API reads the same two settings.
    imports_on: bool = False
    imports_servers: frozenset[int] = field(default=frozenset(), repr=False)
    # A time jump suggested from vague narration (#1758): the DM screen only, never automatic.
    # Off until dev1 has run a live check.
    time_suggestions: bool = False
    # The recap's narration and music (#1383): made only when recaps are on, a key and a voice
    # are set and the campaign's plan includes spoken recaps. No key: text-only, nothing fails.
    elevenlabs_key: str = field(default="", repr=False)
    elevenlabs_voice_id: str = ""
    elevenlabs_speech_model: str = "eleven_v3"  # the voice model; dev1 compares models by ear
    # Meaning search (#2664): the campaign's own text turned into numbers by Voyage AI, so PlotBot's
    # starting points find what a note means, not only its words. Off until the switch is 1 and a
    # key is set (scripts/set-key VOYAGE_API_KEY, by dev1 once the privacy page names Voyage).
    meaning_search: bool = False
    voyage_key: str = field(default="", repr=False)
    # The server secret that keys the one-way hash kept for a person after their account is deleted
    # (#4145, `dmbot.person_key`). Empty: the code that needs it refuses to run.
    person_key: str = field(default="", repr=False)
    voyage_embed_model: str = "voyage-3.5"
    voyage_rerank_model: str = "rerank-2.5"
    recap_audio_max_credits: int = 20000  # provider credits one recap may use (about $4; #3633)
    # The recap's mood cues reach the voice as delivery tags (#1983); 0 sends only whisper, sigh and
    # pauses, so dev1 can compare the two narrations by ear.
    recap_voice_tags: bool = True
    # "🎤 Say it" (#2316): a clip of the DM saying a name, turned into a respelling by a
    # speech-sound model on this server. Off until SAID_AS_VOICE=1 and SAID_AS_MODEL names a
    # folder with the model (dev1 installs it, #2318); never committed. Off or missing: the
    # website says to type it.
    said_as_voice: bool = False
    said_as_model: str = ""
    # The most recaps, and narrated recaps, one campaign may make in a calendar month (#1428).
    recaps_per_month: int = 10
    recap_audio_per_month: int = 8
    # The most credits Hear it (the website's 🔊 on a name) may spend for one campaign in a
    # calendar month (UTC): about a dollar at 5,000, some sixty clips of a name. It stops at or just
    # past this (the press that crosses it is made). Past it a press
    # says the voice is off and the page falls back to the browser's (#3818).
    hear_credits_per_month: int = 5000

    @property
    def pictures_ready(self) -> bool:
        """Kept pictures are on and the bucket is fully set up (#3274)."""
        return self.pictures_kept and all(
            (self.r2_account_id, self.r2_access_key, self.r2_secret_key, self.r2_bucket)
        )

    @property
    def maps_staging_ready(self) -> bool:
        """The pictures bucket is on and the staging bucket for sent maps is set up (#4347)."""
        return self.pictures_ready and all(
            (self.r2_staging_bucket, self.r2_staging_access_key, self.r2_staging_secret_key)
        )

    def imports_enabled_for(self, guild_id: int) -> bool:
        return imports_switch.enabled(self.imports_on, self.imports_servers, guild_id)

    @property
    def meaning_search_on(self) -> bool:
        return self.meaning_search and bool(self.voyage_key)

    @property
    def role_match_on(self) -> bool:
        """New story roles are matched by meaning (#3172): its own switch, inside meaning search."""
        return self.role_match and self.meaning_search_on

    @property
    def recap_audio_on(self) -> bool:
        return self.recaps_on and bool(self.elevenlabs_key) and bool(self.elevenlabs_voice_id)

    # Which model tier reads the transcript, and how many calls one session may make (#1363).
    story_extractor_tier: str = "fast"
    story_extractor_max_calls: int = 480
    cleaner_rank_max: int = 40  # "Did they mean…?" ranking calls a session; 0 turns it off (#2048)
    story_extractor_max_calls_day: int = 960  # per campaign, a day (two sessions' worth)
    # Continuity warnings (#1320): where each level starts and how much confirmed story a
    # campaign needs first. Backend settings, tuned on the golden set; no switch shown to anyone.
    continuity: Levels = field(default_factory=Levels)
    # A story thread (#1662) is stalled when this many sessions have started since it last moved.
    thread_stalled_sessions: int = 3
    # Website lore reads at the same time on one server, one a campaign (#4551). 2 for real
    # servers until a measurement shows more is safe; dev1 sets 5 on the test server only.
    server_jobs_at_once: int = 2
    # Document reads a server a day, Discord's button and the website's Upload lore together
    # (#4582): 20 for the operator's bill; the test server raises it for the two-stage sample.
    lore_reads_per_day: int = 20
    # Settle open pronouns in a lore read with the AI (#2790); off until the calibration run.
    who_is_it: bool = False
    # The most characters of story the recall service hands one helper (#1350).
    recall_budget: int = DEFAULT_BUDGET
    # The DM sidebar answers from recall (#1370): on by default; off is exactly the old prompt.
    sidebar_recall: bool = True
    # The sidebar's game-time tools (#5469): off until dev1's live run meets the bar.
    sidebar_time_tools: bool = False
    # The first live heads-up, a confirmed-dead character voiced at the table (#2068): off until
    # dev1's live check. The gap between two of them, in seconds.
    live_heads_up: bool = False
    live_heads_up_cooldown_s: float = 300.0
    secret_reveal_ask: bool = True  # ask the DM at once when they say a secret name (#2088)
    presession_note: bool = True  # the note on the DM screen when a session starts (#1403)
    sidebar_recall_budget: int = SIDEBAR_RECALL_BUDGET
    # Test recordings (#1019): servers where people who agreed to it have their voices saved
    # for DMbot's own tests, and where the files go. Empty: nothing is ever saved.
    test_recording_guilds: frozenset[int] = frozenset()
    test_recordings_dir: Path = Path("/var/lib/dmbot/test-recordings")
    # Who is messaged when DMbot's AI account is out of funds (#972): the owner and a backup
    # admin, by Discord user ID. None: not set (the problem is only logged). Never logged.
    admin_primary_id: int | None = field(default=None, repr=False)
    admin_secondary_id: int | None = field(default=None, repr=False)
    # Sending email (#1229). Nothing is sent unless SMTP is set up; offer emails also need a
    # postal address. The link secret signs unsubscribe links.
    mail: MailSettings = field(default_factory=MailSettings)
    link_token_secret: bytes = field(default=b"", repr=False)


def load_settings(env: Mapping[str, str] | None = None, *, worker: bool = False) -> Settings:
    """The settings from the environment. The worker (#3844) has no Discord connection, so it needs
    no token."""
    env = os.environ if env is None else env

    def get(name: str) -> str:
        return env.get(name, "").strip()

    needed = (
        ("EARS_SHARED_SECRET", "DATABASE_URL")
        if worker
        else (
            "DISCORD_TOKEN",
            "EARS_SHARED_SECRET",
            "DATABASE_URL",
        )
    )
    missing = [n for n in needed if not get(n)]
    if missing:
        raise ConfigError(
            f"Missing required settings: {', '.join(missing)}. "
            "Copy .env.example to .env and fill them in."
        )

    pool_raw = get("DATABASE_POOL_MAX") or str(DEFAULT_POOL_MAX)
    if not (pool_raw.isascii() and pool_raw.isdigit()) or not 1 <= int(pool_raw) <= MAX_POOL_MAX:
        raise ConfigError(f"DATABASE_POOL_MAX must be a number from 1 to {MAX_POOL_MAX}.")

    port_raw = get("EARS_WS_PORT") or "8765"
    if not port_raw.isdigit():
        raise ConfigError(f'EARS_WS_PORT must be a number, got "{port_raw}".')

    guild_raw = get("DISCORD_DEV_GUILD_ID")
    if guild_raw and not guild_raw.isdigit():
        raise ConfigError("DISCORD_DEV_GUILD_ID must be a server ID (digits only).")

    clear_raw = get("DISCORD_CLEAR_GUILD_COMMANDS")
    clear_ids = [part.strip() for part in clear_raw.split(",") if part.strip()]
    if not all(part.isdigit() for part in clear_ids):
        raise ConfigError(
            "DISCORD_CLEAR_GUILD_COMMANDS must be server IDs (digits only), separated by commas."
        )

    try:
        transcription = load_transcription_settings(env)
    except TranscriptionConfigError as exc:
        raise ConfigError(str(exc)) from exc

    try:
        shards = parse_shards(get("SHARD_COUNT"), get("SHARD_IDS"))
    except ShardConfigError as exc:
        raise ConfigError(str(exc)) from exc

    log_format = (get("LOG_FORMAT") or "text").lower()
    if log_format not in LOG_FORMATS:
        raise ConfigError(f'LOG_FORMAT must be "text" or "json", got "{log_format}".')
    log_level = (get("LOG_LEVEL") or "INFO").upper()
    if log_level not in LOG_LEVELS:
        raise ConfigError(f"LOG_LEVEL must be one of {', '.join(LOG_LEVELS)}.")

    keep_raw = get("MEMORY_CHANGELOG_KEEP_DAYS") or "30"
    keep_days = int(keep_raw) if keep_raw.isascii() and keep_raw.isdigit() else 0
    if not 1 <= keep_days <= MAX_KEEP_DAYS:
        raise ConfigError(
            f"MEMORY_CHANGELOG_KEEP_DAYS must be a whole number of days from 1 to "
            f'{MAX_KEEP_DAYS}, got "{keep_raw}".'
        )

    try:
        free_users = parse_free_users(get("DMBOT_FREE_USERS"))
        free_guilds = parse_free_guilds(get("DMBOT_FREE_GUILDS"))
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc

    enforce_raw = (get("DMBOT_ENFORCE_PLANS") or "0").lower()
    if enforce_raw not in ("0", "1", "true", "false", "on", "off"):
        raise ConfigError(
            'DMBOT_ENFORCE_PLANS must be 1 (on) or 0 (off), got "' + enforce_raw + '".'
        )

    continuity = _continuity_levels(get)
    stalled_raw = get("DMBOT_THREAD_STALLED_SESSIONS") or "3"
    if not (stalled_raw.isascii() and stalled_raw.isdigit() and int(stalled_raw) >= 1):
        raise ConfigError(
            f'DMBOT_THREAD_STALLED_SESSIONS must be a whole number from 1 up, got "{stalled_raw}".'
        )
    jobs_raw = get("DMBOT_SERVER_JOBS_AT_ONCE") or "2"
    if not (jobs_raw.isascii() and jobs_raw.isdigit() and 1 <= int(jobs_raw) <= 20):
        raise ConfigError(
            f'DMBOT_SERVER_JOBS_AT_ONCE must be a whole number from 1 to 20, got "{jobs_raw}".'
        )
    reads_raw = get("DMBOT_LORE_READS_PER_DAY") or "20"
    if not (reads_raw.isascii() and reads_raw.isdigit() and 1 <= int(reads_raw) <= 500):
        raise ConfigError(
            f'DMBOT_LORE_READS_PER_DAY must be a whole number from 1 to 500, got "{reads_raw}".'
        )
    who_raw = (get("DMBOT_WHO_IS_IT") or "0").lower()
    if who_raw not in ("0", "1", "true", "false", "on", "off"):
        raise ConfigError('DMBOT_WHO_IS_IT must be 1 (on) or 0 (off), got "' + who_raw + '".')
    recall_budget = _recall_budget(get)
    time_tools_raw = (get("DMBOT_SIDEBAR_TIME_TOOLS") or "0").lower()
    if time_tools_raw not in ("0", "1", "true", "false", "on", "off"):
        raise ConfigError(
            'DMBOT_SIDEBAR_TIME_TOOLS must be 1 (on) or 0 (off), got "' + time_tools_raw + '".'
        )
    sidebar_recall_raw = (get("DMBOT_SIDEBAR_RECALL") or "1").lower()
    if sidebar_recall_raw not in ("0", "1", "true", "false", "on", "off"):
        raise ConfigError(
            'DMBOT_SIDEBAR_RECALL must be 1 (on) or 0 (off), got "' + sidebar_recall_raw + '".'
        )
    live_raw = (get("DMBOT_LIVE_HEADS_UP") or "0").lower()
    if live_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError('DMBOT_LIVE_HEADS_UP must be 1 (on) or 0 (off), got "' + live_raw + '".')
    live_minutes_raw = get("DMBOT_LIVE_HEADS_UP_MINUTES") or "5"
    try:
        live_minutes = float(live_minutes_raw)
    except ValueError:
        live_minutes = -1.0
    if not 0 <= live_minutes <= 120:
        raise ConfigError(
            'DMBOT_LIVE_HEADS_UP_MINUTES must be a number from 0 to 120, got "'
            + live_minutes_raw
            + '".'
        )
    reveal_raw = (get("DMBOT_SECRET_REVEAL_ASK") or "1").lower()
    if reveal_raw not in ("0", "1", "true", "false", "on", "off"):
        raise ConfigError(
            'DMBOT_SECRET_REVEAL_ASK must be 1 (on) or 0 (off), got "' + reveal_raw + '".'
        )
    presession_raw = (get("DMBOT_PRESESSION_NOTE") or "1").lower()
    if presession_raw not in ("0", "1", "true", "false", "on", "off"):
        raise ConfigError(
            'DMBOT_PRESESSION_NOTE must be 1 (on) or 0 (off), got "' + presession_raw + '".'
        )
    sidebar_budget_raw = get("DMBOT_SIDEBAR_RECALL_BUDGET") or str(SIDEBAR_RECALL_BUDGET)
    if not (
        sidebar_budget_raw.isascii()
        and sidebar_budget_raw.isdigit()
        and 200 <= int(sidebar_budget_raw) <= 4000
    ):
        raise ConfigError(
            'DMBOT_SIDEBAR_RECALL_BUDGET must be a number from 200 to 4000, got "'
            + sidebar_budget_raw
            + '".'
        )

    suggestions_raw = (get("DMBOT_TIME_SUGGESTIONS") or "0").lower()
    if suggestions_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_TIME_SUGGESTIONS must be 1 (on) or 0 (off), got "' + suggestions_raw + '".'
        )
    extractor_raw = (get("DMBOT_STORY_EXTRACTOR") or "0").lower()
    if extractor_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_STORY_EXTRACTOR must be 1 (on) or 0 (off), got "' + extractor_raw + '".'
        )
    feed_raw = (get("DMBOT_AI_FEED") or "0").lower()
    if feed_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError('DMBOT_AI_FEED must be 1 (on) or 0 (off), got "' + feed_raw + '".')
    family_raw = (get("DMBOT_STORY_FAMILY_ONLY") or "0").lower()
    if family_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_STORY_FAMILY_ONLY must be 1 (on) or 0 (off), got "' + family_raw + '".'
        )
    reads_script_raw = (get("DMBOT_RECAP_READS_SCRIPT") or "0").lower()
    if reads_script_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_RECAP_READS_SCRIPT must be 1 (on) or 0 (off), got "' + reads_script_raw + '".'
        )
    theatre_raw = (get("DMBOT_THEATRE_ON") or "0").lower()
    if theatre_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError('DMBOT_THEATRE_ON must be 1 (on) or 0 (off), got "' + theatre_raw + '".')
    worker_raw = (get("DMBOT_WORKER") or "0").lower()
    if worker_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError('DMBOT_WORKER must be 1 (on) or 0 (off), got "' + worker_raw + '".')
    worker_names_raw = (get("DMBOT_WORKER_NAMES") or "0").lower()
    if worker_names_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_WORKER_NAMES must be 1 (on) or 0 (off), got "' + worker_names_raw + '".'
        )
    wizard_raw = (get("DMBOT_WIZARD_LINK") or "0").lower()
    if wizard_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError('DMBOT_WIZARD_LINK must be 1 (on) or 0 (off), got "' + wizard_raw + '".')
    web_calendar_raw = (get("DMBOT_WEB_CALENDAR") or "0").lower()
    if web_calendar_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_WEB_CALENDAR must be 1 (on) or 0 (off), got "' + web_calendar_raw + '".'
        )
    rel_read_raw = (get("DMBOT_REL_READ_ON") or "0").lower()
    if rel_read_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_REL_READ_ON must be 1 (on) or 0 (off), got "' + rel_read_raw + '".'
        )
    role_match_raw = (get("DMBOT_ROLE_MATCH") or "0").lower()
    if role_match_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_ROLE_MATCH must be 1 (on) or 0 (off), got "' + role_match_raw + '".'
        )
    readings_raw = (get("DMBOT_STORY_READINGS") or "0").lower()
    if readings_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_STORY_READINGS must be 1 (on) or 0 (off), got "' + readings_raw + '".'
        )
    scenes_raw = (get("DMBOT_STORY_SCENES") or "0").lower()
    if scenes_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError('DMBOT_STORY_SCENES must be 1 (on) or 0 (off), got "' + scenes_raw + '".')
    who_raw = (get("DMBOT_STORY_WHO") or "0").lower()
    if who_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError('DMBOT_STORY_WHO must be 1 (on) or 0 (off), got "' + who_raw + '".')
    who_apply_raw = (get("DMBOT_STORY_WHO_APPLY") or "0").lower()
    if who_apply_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_STORY_WHO_APPLY must be 1 (on) or 0 (off), got "' + who_apply_raw + '".'
        )
    npc_guess_raw = (get("DMBOT_STORY_NPC_GUESS") or "0").lower()
    if npc_guess_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_STORY_NPC_GUESS must be 1 (on) or 0 (off), got "' + npc_guess_raw + '".'
        )
    by_rank_raw = (get("DMBOT_RECAP_BY_RANK") or "0").lower()
    if by_rank_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_RECAP_BY_RANK must be 1 (on) or 0 (off), got "' + by_rank_raw + '".'
        )
    remembered_raw = (get("DMBOT_REMEMBERED_PLAYERS") or "0").lower()
    if remembered_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_REMEMBERED_PLAYERS must be 1 (on) or 0 (off), got "' + remembered_raw + '".'
        )
    colour_raw = (get("DMBOT_RECAP_COLOUR") or "0").lower()
    if colour_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError('DMBOT_RECAP_COLOUR must be 1 (on) or 0 (off), got "' + colour_raw + '".')
    recap_reveals_raw = (get("DMBOT_RECAP_REVEALS") or "0").lower()
    if recap_reveals_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_RECAP_REVEALS must be 1 (on) or 0 (off), got "' + recap_reveals_raw + '".'
        )
    precheck_raw = (get("DMBOT_STORY_REVEALS_PRECHECK") or "0").lower()
    if precheck_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_STORY_REVEALS_PRECHECK must be 1 (on) or 0 (off), got "' + precheck_raw + '".'
        )
    improvements_repo = (get("DMBOT_IMPROVEMENTS_REPO") or "").strip()
    if improvements_repo and (
        not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}", improvements_repo)
        or any(part in (".", "..") for part in improvements_repo.split("/"))
    ):
        raise ConfigError("DMBOT_IMPROVEMENTS_REPO must be owner/name, or empty.")
    card_raw = (get("DMBOT_CARD_SUMMARY") or "0").lower()
    if card_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError('DMBOT_CARD_SUMMARY must be 1 (on) or 0 (off), got "' + card_raw + '".')
    budget_raw = (get("DMBOT_AI_MONTHLY_BUDGET_USD") or "0").strip()
    try:
        ai_budget = float(budget_raw)
    except ValueError:
        ai_budget = -1.0
    if not 0 <= ai_budget < 1_000_000:  # (also refuses nan and inf)
        raise ConfigError("DMBOT_AI_MONTHLY_BUDGET_USD must be a number of dollars (0 for off).")
    met_raw = (get("DMBOT_MET_UNNAMED") or "0").lower()
    if met_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError('DMBOT_MET_UNNAMED must be 1 (on) or 0 (off), got "' + met_raw + '".')
    names_raw = (get("DMBOT_SESSION_NAMES") or "0").lower()
    if names_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError('DMBOT_SESSION_NAMES must be 1 (on) or 0 (off), got "' + names_raw + '".')
    languages_raw = (get("DMBOT_SESSION_LANGUAGES") or "0").lower()
    if languages_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_SESSION_LANGUAGES must be 1 (on) or 0 (off), got "' + languages_raw + '".'
        )
    leaves_raw = (get("DMBOT_PARTY_LEAVES") or "0").lower()
    if leaves_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError('DMBOT_PARTY_LEAVES must be 1 (on) or 0 (off), got "' + leaves_raw + '".')
    weather_raw = (get("DMBOT_WEATHER_NOTES") or "0").lower()
    if weather_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_WEATHER_NOTES must be 1 (on) or 0 (off), got "' + weather_raw + '".'
        )
    scene_filter_raw = (get("DMBOT_SCENE_FILTER") or "0").lower()
    if scene_filter_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_SCENE_FILTER must be 1 (on) or 0 (off), got "' + scene_filter_raw + '".'
        )
    private_raw = (get("DMBOT_PRIVATE_SCENES") or "0").lower()
    if private_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_PRIVATE_SCENES must be 1 (on) or 0 (off), got "' + private_raw + '".'
        )
    picture_raw = (get("DMBOT_PICTURE_NAMES") or "0").lower()
    if picture_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_PICTURE_NAMES must be 1 (on) or 0 (off), got "' + picture_raw + '".'
        )
    reading_raw = (get("DMBOT_PICTURE_READING") or "0").lower()
    if reading_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_PICTURE_READING must be 1 (on) or 0 (off), got "' + reading_raw + '".'
        )
    layers_raw = (get("DMBOT_MAP_LAYERS") or "0").lower()
    if layers_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError('DMBOT_MAP_LAYERS must be 1 (on) or 0 (off), got "' + layers_raw + '".')
    measure_raw = (get("DMBOT_MAP_MEASURE") or "0").lower()
    if measure_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError('DMBOT_MAP_MEASURE must be 1 (on) or 0 (off), got "' + measure_raw + '".')
    threads_raw = (get("DMBOT_STORY_THREADS") or "0").lower()
    if threads_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_STORY_THREADS must be 1 (on) or 0 (off), got "' + threads_raw + '".'
        )
    reveals_raw = (get("DMBOT_STORY_REVEALS") or "0").lower()
    if reveals_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_STORY_REVEALS must be 1 (on) or 0 (off), got "' + reveals_raw + '".'
        )
    deeds_raw = (get("DMBOT_STORY_DEEDS") or "0").lower()
    if deeds_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError('DMBOT_STORY_DEEDS must be 1 (on) or 0 (off), got "' + deeds_raw + '".')
    contradictions_raw = (get("DMBOT_STORY_CONTRADICTIONS") or "0").lower()
    if contradictions_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_STORY_CONTRADICTIONS must be 1 (on) or 0 (off), got "'
            + contradictions_raw
            + '".'
        )
    report_raw = (get("DMBOT_STORY_REPORT") or "0").lower()
    if report_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(f'DMBOT_STORY_REPORT must be 1 (on) or 0 (off), got "{report_raw}".')
    extractor_tier = (get("DMBOT_STORY_EXTRACTOR_TIER") or "fast").lower()
    if extractor_tier not in ("fast", "careful", "deep"):
        raise ConfigError(
            'DMBOT_STORY_EXTRACTOR_TIER must be fast, careful or deep, got "'
            + extractor_tier
            + '".'
        )
    extractor_calls_raw = get("DMBOT_STORY_EXTRACTOR_MAX_CALLS") or "480"
    if (
        not (extractor_calls_raw.isascii() and extractor_calls_raw.isdigit())
        or not 1 <= int(extractor_calls_raw) <= 5000
    ):
        raise ConfigError(
            'DMBOT_STORY_EXTRACTOR_MAX_CALLS must be a whole number from 1 to 5000, got "'
            + extractor_calls_raw
            + '".'
        )
    extractor_day_raw = get("DMBOT_STORY_EXTRACTOR_MAX_CALLS_DAY") or "960"
    if not (extractor_day_raw.isascii() and extractor_day_raw.isdigit()) or not (
        1 <= int(extractor_day_raw) <= 50000
    ):
        raise ConfigError(
            'DMBOT_STORY_EXTRACTOR_MAX_CALLS_DAY must be a whole number from 1 to 50000, got "'
            + extractor_day_raw
            + '".'
        )
    rank_raw = get("DMBOT_CLEANER_RANK_MAX") or "40"
    if not (rank_raw.isascii() and rank_raw.isdigit()) or int(rank_raw) > 1000:
        raise ConfigError(
            'DMBOT_CLEANER_RANK_MAX must be a whole number from 0 to 1000, got "' + rank_raw + '".'
        )
    recaps_raw = (get("DMBOT_RECAPS") or "0").lower()
    if recaps_raw not in ("0", "1", "true", "false", "on", "off"):
        raise ConfigError('DMBOT_RECAPS must be 1 (on) or 0 (off), got "' + recaps_raw + '".')
    handover_email_raw = (get("DMBOT_HANDOVER_EMAIL") or "0").lower()
    if handover_email_raw not in ("0", "1", "true", "false", "on", "off"):
        raise ConfigError(
            'DMBOT_HANDOVER_EMAIL must be 1 (on) or 0 (off), got "' + handover_email_raw + '".'
        )
    imports_raw = (get("DMBOT_IMPORTS") or "0").lower()
    if imports_raw not in ("0", "1", "true", "false", "on", "off"):
        raise ConfigError('DMBOT_IMPORTS must be 1 (on) or 0 (off), got "' + imports_raw + '".')
    try:
        imports_servers = imports_switch.parse_servers(get("DMBOT_IMPORTS_SERVERS"))
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
    voice_tags_raw = (get("DMBOT_RECAP_VOICE_TAGS") or "1").lower()
    if voice_tags_raw not in ("0", "1", "true", "false", "on", "off"):
        raise ConfigError(
            'DMBOT_RECAP_VOICE_TAGS must be 1 (on) or 0 (off), got "' + voice_tags_raw + '".'
        )
    said_as_raw = (get("SAID_AS_VOICE") or "0").lower()
    if said_as_raw not in ("0", "1", "true", "false", "on", "off"):
        raise ConfigError('SAID_AS_VOICE must be 1 (on) or 0 (off), got "' + said_as_raw + '".')
    audio_credits_raw = get("DMBOT_RECAP_AUDIO_MAX_CREDITS") or "20000"
    if not (audio_credits_raw.isascii() and audio_credits_raw.isdigit()) or not (
        1000 <= int(audio_credits_raw) <= 200000
    ):
        raise ConfigError(
            'DMBOT_RECAP_AUDIO_MAX_CREDITS must be a whole number from 1000 to 200000, got "'
            + audio_credits_raw
            + '".'
        )
    hear_raw = get("DMBOT_HEAR_CREDITS_PER_MONTH") or "5000"
    if not (hear_raw.isascii() and hear_raw.isdigit()) or not 100 <= int(hear_raw) <= 200000:
        raise ConfigError(
            'DMBOT_HEAR_CREDITS_PER_MONTH must be a whole number from 100 to 200000, got "'
            + hear_raw
            + '".'
        )
    monthly = {}
    for name, default in (("DMBOT_RECAPS_PER_MONTH", "10"), ("DMBOT_RECAP_AUDIO_PER_MONTH", "8")):
        raw = get(name) or default
        if not (raw.isascii() and raw.isdigit()) or not 1 <= int(raw) <= 1000:
            raise ConfigError(f'{name} must be a whole number from 1 to 1000, got "{raw}".')
        monthly[name] = int(raw)
    voice_id = get("ELEVENLABS_VOICE_ID")
    if voice_id and not (voice_id.isascii() and voice_id.isalnum() and len(voice_id) <= 64):
        raise ConfigError("ELEVENLABS_VOICE_ID must be the voice's id: letters and digits only.")
    speech_model = get("ELEVENLABS_SPEECH_MODEL") or "eleven_v3"
    if not (speech_model.isascii() and speech_model.replace("_", "").replace(".", "").isalnum()):
        raise ConfigError("ELEVENLABS_SPEECH_MODEL must be a model id such as eleven_v3.")
    meaning_raw = (get("DMBOT_MEANING_SEARCH") or "0").lower()
    if meaning_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(f'DMBOT_MEANING_SEARCH must be 1 (on) or 0 (off), got "{meaning_raw}".')
    voyage_models = []
    for name, default in (
        ("VOYAGE_EMBED_MODEL", "voyage-3.5"),
        ("VOYAGE_RERANK_MODEL", "rerank-2.5"),
    ):
        model = get(name) or default
        if not (
            model.isascii() and model.replace("-", "").replace(".", "").replace("_", "").isalnum()
        ):
            raise ConfigError(f"{name} must be a model name such as {default}.")
        voyage_models.append(model)
    images_raw = (get("DMBOT_TABLE_IMAGES") or "0").lower()
    if images_raw not in ("0", "1", "true", "false", "on", "off"):
        raise ConfigError('DMBOT_TABLE_IMAGES must be 1 (on) or 0 (off), got "' + images_raw + '".')
    disk_warn_pct = _percent(get, "DMBOT_DISK_WARN_PCT", 85)
    disk_alert_pct = _percent(get, "DMBOT_DISK_ALERT_PCT", 95)
    if disk_warn_pct >= disk_alert_pct:
        raise ConfigError(
            "DMBOT_DISK_WARN_PCT must be lower than DMBOT_DISK_ALERT_PCT, got "
            f"{disk_warn_pct} and {disk_alert_pct}."
        )
    memory_warn_pct = _percent(get, "DMBOT_MEMORY_WARN_PCT", 85)
    memory_alert_pct = _percent(get, "DMBOT_MEMORY_ALERT_PCT", 95)
    if memory_warn_pct >= memory_alert_pct:
        raise ConfigError(
            "DMBOT_MEMORY_WARN_PCT must be lower than DMBOT_MEMORY_ALERT_PCT, got "
            f"{memory_warn_pct} and {memory_alert_pct}."
        )
    images_day_raw = get("DMBOT_TABLE_IMAGES_PER_DAY") or "40"
    if not (images_day_raw.isascii() and images_day_raw.isdigit()) or not (
        1 <= int(images_day_raw) <= 1000
    ):
        raise ConfigError(
            'DMBOT_TABLE_IMAGES_PER_DAY must be a whole number from 1 to 1000, got "'
            + images_day_raw
            + '".'
        )
    kept_raw = (get("DMBOT_PICTURES_KEPT") or "0").lower()
    if kept_raw not in ("0", "1", "true", "false", "on", "off"):
        raise ConfigError('DMBOT_PICTURES_KEPT must be 1 (on) or 0 (off), got "' + kept_raw + '".')
    storage_raw = get("DMBOT_PICTURE_STORAGE_MB") or "500"
    if not (storage_raw.isascii() and storage_raw.isdigit()) or not (
        1 <= int(storage_raw) <= 1_000_000
    ):
        raise ConfigError(
            'DMBOT_PICTURE_STORAGE_MB must be a whole number of megabytes from 1 to 1000000, got "'
            + storage_raw
            + '".'
        )
    sidebar_raw = (get("DMBOT_SIDEBAR") or "0").lower()
    if sidebar_raw not in ("0", "1", "true", "false", "on", "off"):
        raise ConfigError('DMBOT_SIDEBAR must be 1 (on) or 0 (off), got "' + sidebar_raw + '".')
    party_join_raw = (get("DMBOT_PARTY_JOIN") or "0").lower()
    if party_join_raw not in ("0", "1", "true", "on", "false", "off"):
        raise ConfigError(
            'DMBOT_PARTY_JOIN must be 1 (on) or 0 (off), got "' + party_join_raw + '".'
        )

    ai_models, ai_notice = parse_ai_models(get)
    ai_provider_creative, ai_models, gemini_notice = parse_creative_provider(get, ai_models)
    ai_notice = " ".join(n for n in (ai_notice, gemini_notice) if n)

    admin_primary = _admin_id(get, "DMBOT_ADMIN_PRIMARY_ID")
    admin_secondary = _admin_id(get, "DMBOT_ADMIN_SECONDARY_ID")

    try:
        test_guilds = parse_server_ids(get("DMBOT_TEST_RECORDING_GUILDS"))
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc

    try:
        mail = load_mail_settings(env)
    except MailConfigError as exc:
        raise ConfigError(str(exc)) from exc
    link_secret = get("LINK_TOKEN_SECRET")
    if link_secret and len(link_secret) < 32:
        raise ConfigError("LINK_TOKEN_SECRET must be at least 32 characters (or empty).")

    return Settings(
        discord_token=get("DISCORD_TOKEN"),
        ears_secret=get("EARS_SHARED_SECRET"),
        ears_host=get("EARS_WS_HOST") or "127.0.0.1",
        ears_port=int(port_raw),
        dev_guild_id=int(guild_raw) if guild_raw else None,
        clear_guild_commands=tuple(int(part) for part in clear_ids),
        database_url=get("DATABASE_URL"),
        database_pool_max=int(pool_raw),
        data_dir=Path(get("DMBOT_DATA_DIR") or "data"),
        transcription=transcription,
        shards=shards,
        log_format=log_format,
        log_level=log_level,
        ai_key=get("ANTHROPIC_API_KEY"),
        ai_models=ai_models,
        ai_model_notice=ai_notice,
        ai_provider_creative=ai_provider_creative,
        recap_writer_reads=_recap_writer_reads(get),
        recap_final_read=_on_unless_off(get, "RECAP_FINAL_READ"),
        recap_cache=_on_off(get, "RECAP_CACHE"),
        disk_warn_pct=disk_warn_pct,
        disk_alert_pct=disk_alert_pct,
        memory_warn_pct=memory_warn_pct,
        memory_alert_pct=memory_alert_pct,
        recap_structured_output_split=_on_off(get, "RECAP_STRUCTURED_OUTPUT_SPLIT"),
        recap_structured_output_beats=_on_off(get, "RECAP_STRUCTURED_OUTPUT_BEATS"),
        gemini_key=get("GEMINI_API_KEY"),
        improvements_repo=improvements_repo,
        improvements_token=get("GITHUB_IMPROVEMENTS_TOKEN"),
        memory_keep_days=keep_days,
        free_users=free_users,
        free_guilds=free_guilds,
        enforce_plans=enforce_raw in ("1", "true", "on"),
        site_url=get("WEB_SITE_URL").rstrip("/"),
        mail=mail,
        link_token_secret=link_secret.encode("utf-8"),
        sidebar_on=sidebar_raw in ("1", "true", "on"),
        story_extractor_on=extractor_raw in ("1", "true", "on"),
        ai_feed_on=feed_raw in ("1", "true", "on"),
        story_readings_on=readings_raw in ("1", "true", "on"),
        story_scenes_on=scenes_raw in ("1", "true", "on"),
        story_deeds_on=deeds_raw in ("1", "true", "on"),
        story_reveals_on=reveals_raw in ("1", "true", "on"),
        story_threads_on=threads_raw in ("1", "true", "on"),
        map_measure_on=measure_raw in ("1", "true", "on"),
        map_layers_on=layers_raw in ("1", "true", "on"),
        story_reveals_precheck=precheck_raw in ("1", "true", "on"),
        met_unnamed_on=met_raw in ("1", "true", "on"),
        card_summary_on=card_raw in ("1", "true", "on"),
        ai_monthly_budget_usd=ai_budget,
        session_languages_on=languages_raw in ("1", "true", "on"),
        session_names_on=names_raw in ("1", "true", "on"),
        name_trace_dir=(get("DMBOT_NAME_TRACE_DIR") or "").strip(),
        name_trace_guild=_trace_guild(get("DMBOT_NAME_TRACE_GUILD")),
        party_leaves_on=leaves_raw in ("1", "true", "on"),
        party_join_on=party_join_raw in ("1", "true", "on"),
        weather_notes_on=weather_raw in ("1", "true", "on"),
        private_scenes_on=private_raw in ("1", "true", "on"),
        scene_filter_on=scene_filter_raw in ("1", "true", "on"),
        picture_names_on=picture_raw in ("1", "true", "on"),
        picture_reading_on=reading_raw in ("1", "true", "on"),
        story_who_on=who_raw in ("1", "true", "on"),
        # (applying needs the ranking: on alone does nothing)
        story_who_apply_on=who_apply_raw in ("1", "true", "on") and who_raw in ("1", "true", "on"),
        story_npc_guess_on=npc_guess_raw in ("1", "true", "on"),
        recap_by_rank_on=by_rank_raw in ("1", "true", "on"),
        remembered_players_on=remembered_raw in ("1", "true", "on"),
        recap_colour_on=colour_raw in ("1", "true", "on"),
        recap_reveals_on=recap_reveals_raw in ("1", "true", "on"),
        story_family_only=family_raw in ("1", "true", "on"),
        theatre_on=theatre_raw in ("1", "true", "on"),
        recap_reads_script=reads_script_raw in ("1", "true", "on")
        and theatre_raw in ("1", "true", "on"),
        worker_on=worker_raw in ("1", "true", "on"),
        worker_names_on=worker_names_raw in ("1", "true", "on")
        and worker_raw in ("1", "true", "on"),
        rel_read_on=rel_read_raw in ("1", "true", "on"),
        wizard_link_on=wizard_raw in ("1", "true", "on"),
        web_calendar_on=web_calendar_raw in ("1", "true", "on"),
        role_match=role_match_raw in ("1", "true", "on"),
        story_contradictions_on=contradictions_raw in ("1", "true", "on"),
        story_report_on=report_raw in ("1", "true", "on"),
        table_images_on=images_raw in ("1", "true", "on"),
        table_images_per_day=int(images_day_raw),
        pictures_kept=kept_raw in ("1", "true", "on"),
        picture_storage_mb=int(storage_raw),
        r2_account_id=get("R2_ACCOUNT_ID"),
        r2_access_key=get("R2_ACCESS_KEY_ID"),
        r2_secret_key=get("R2_SECRET_ACCESS_KEY"),
        r2_bucket=get("R2_BUCKET"),
        r2_staging_bucket=get("R2_STAGING_BUCKET"),
        r2_staging_access_key=get("R2_STAGING_ACCESS_KEY_ID"),
        r2_staging_secret_key=get("R2_STAGING_SECRET_ACCESS_KEY"),
        recaps_on=recaps_raw in ("1", "true", "on"),
        handover_email_on=handover_email_raw in ("1", "true", "on"),
        plot_check_on=recaps_raw in ("1", "true", "on")
        and (get("DMBOT_PLOT_CHECK") or "0").lower() in ("1", "true", "on"),
        questions_on=(get("DMBOT_QUESTIONS") or "0").lower() in ("1", "true", "on"),
        imports_on=imports_raw in ("1", "true", "on"),
        imports_servers=imports_servers,
        time_suggestions=suggestions_raw in ("1", "true", "on"),
        meaning_search=meaning_raw in ("1", "true", "on"),
        voyage_key=get("VOYAGE_API_KEY"),
        person_key=get("DMBOT_PERSON_KEY"),
        voyage_embed_model=voyage_models[0],
        voyage_rerank_model=voyage_models[1],
        elevenlabs_key=get("ELEVENLABS_API_KEY"),
        elevenlabs_voice_id=voice_id,
        elevenlabs_speech_model=speech_model,
        recap_audio_max_credits=int(audio_credits_raw),
        recap_voice_tags=voice_tags_raw in ("1", "true", "on"),
        said_as_voice=said_as_raw in ("1", "true", "on"),
        said_as_model=get("SAID_AS_MODEL"),
        recaps_per_month=monthly["DMBOT_RECAPS_PER_MONTH"],
        recap_audio_per_month=monthly["DMBOT_RECAP_AUDIO_PER_MONTH"],
        hear_credits_per_month=int(hear_raw),
        story_extractor_tier=extractor_tier,
        story_extractor_max_calls=int(extractor_calls_raw),
        story_extractor_max_calls_day=int(extractor_day_raw),
        cleaner_rank_max=int(rank_raw),
        continuity=continuity,
        thread_stalled_sessions=int(stalled_raw),
        server_jobs_at_once=int(jobs_raw),
        lore_reads_per_day=int(reads_raw),
        who_is_it=who_raw in ("1", "true", "on"),
        recall_budget=recall_budget,
        sidebar_recall=sidebar_recall_raw in ("1", "true", "on"),
        sidebar_time_tools=time_tools_raw in ("1", "true", "on"),
        live_heads_up=live_raw in ("1", "true", "on"),
        live_heads_up_cooldown_s=live_minutes * 60,
        secret_reveal_ask=reveal_raw in ("1", "true", "on"),
        presession_note=presession_raw in ("1", "true", "on"),
        sidebar_recall_budget=int(sidebar_budget_raw),
        admin_primary_id=admin_primary,
        admin_secondary_id=admin_secondary,
        test_recording_guilds=test_guilds,
        test_recordings_dir=Path(
            get("DMBOT_TEST_RECORDINGS_DIR") or "/var/lib/dmbot/test-recordings"
        ),
    )


def parse_server_ids(raw: str) -> frozenset[int]:
    """`DMBOT_TEST_RECORDING_GUILDS`: Discord server ids, comma-separated. Raises ValueError."""
    ids = [part.strip() for part in raw.split(",") if part.strip()]
    if not all(p.isascii() and p.isdigit() and 0 < int(p) < 2**63 for p in ids):
        raise ValueError(
            "DMBOT_TEST_RECORDING_GUILDS must be Discord server numbers (digits only), "
            "separated by commas. Fix it in .env and start again."
        )
    return frozenset(int(p) for p in ids)


MODEL_NAME = re.compile(r"^claude-[a-z0-9][a-z0-9._-]{1,80}$")
GEMINI_MODEL_NAME = re.compile(r"^gemini-[a-z0-9][a-z0-9._-]{1,80}$")
NO_GEMINI_KEY_NOTICE = (
    "AI_PROVIDER_CREATIVE is gemini but GEMINI_API_KEY is empty, so the recap is written by the "
    "Anthropic model as before. Set the key (scripts/set-key GEMINI_API_KEY) and restart to use "
    "Gemini."
)
OLD_MODEL_NOTICE = (
    "Your .env still has AI_MODEL. It works for now, as AI_MODEL_FAST (the model for all the "
    "quick jobs, not only Find names as before), but please rename it to AI_MODEL_FAST, "
    "keeping the same value. A future update will stop reading AI_MODEL."
)
BOTH_MODEL_NOTICE = (
    "Your .env has both AI_MODEL and AI_MODEL_FAST. Only AI_MODEL_FAST is used; delete the "
    "AI_MODEL line."
)


def _unquote(raw: str) -> str:
    """A value without the spaces and quotes a phone adds around it."""
    return raw.strip().strip("\"'").strip()


def parse_ai_models(get: Callable[[str], str]) -> tuple[AIModels, str]:
    """The model for each AI tier, from `AI_MODEL_FAST`, `AI_MODEL_CAREFUL`, `AI_MODEL_DEEP`,
    `AI_MODEL_CREATIVE` and `AI_MODEL_FORMATTING` (empty: that tier's default). The old
    `AI_MODEL`, if set, stands for FAST for now; the second value is the line to log about
    that (or ""). A value that isn't a Claude model name stops start-up, naming the setting
    (never the value)."""
    old = get("AI_MODEL")
    notice = ""
    chosen: dict[str, str] = {}
    for tier, name in (
        ("fast", "AI_MODEL_FAST"),
        ("careful", "AI_MODEL_CAREFUL"),
        ("deep", "AI_MODEL_DEEP"),
        ("creative", "AI_MODEL_CREATIVE"),
        ("formatting", "AI_MODEL_FORMATTING"),
    ):
        raw, shown = _unquote(get(name)), name  # (a phone adds quotes)
        if tier == "fast":
            if old and raw:
                notice = BOTH_MODEL_NOTICE
            elif old:
                raw, shown, notice = _unquote(old), "AI_MODEL", OLD_MODEL_NOTICE
        gemini_writes = (
            tier == "creative" and _unquote(get("AI_PROVIDER_CREATIVE")).lower() == "gemini"
        )
        if (
            raw and not gemini_writes and not MODEL_NAME.match(raw)
        ):  # (a Gemini name: checked later)
            raise ConfigError(
                f"{shown} in .env isn't a Claude model name. Use something like "
                f"{getattr(DEFAULT_MODELS, tier)} (no quotes or spaces), or leave it empty to "
                "use that one."
            )
        chosen[tier] = raw or getattr(DEFAULT_MODELS, tier)
    return AIModels(**chosen), notice


def _percent(get: Callable[[str], str], name: str, default: int) -> int:
    """A percentage setting: a whole number from 1 to 99 (empty is the default)."""
    raw = _unquote(get(name))
    if not raw:
        return default
    if not (raw.isascii() and raw.isdigit()) or not 1 <= int(raw) <= 99:
        raise ConfigError(f'{name} in .env must be a whole number from 1 to 99, got "{raw}".')
    return int(raw)


def _on_off(get: Callable[[str], str], name: str) -> bool:
    """A switch that is off unless set: 1/on/true or 0/off/false (also when empty). Anything else
    is an error, so a typo never silently leaves a switch where it was."""
    raw = _unquote(get(name)).lower()
    if raw in ("", "0", "off", "false"):
        return False
    if raw in ("1", "on", "true"):
        return True
    raise ConfigError(f"{name} in .env must be 1 (on) or 0 (off).")


def _on_unless_off(get: Callable[[str], str], name: str) -> bool:
    """A switch that is on unless turned off: 0/off/false. Empty is on; anything else errors."""
    raw = _unquote(get(name)).lower()
    if raw in ("", "1", "on", "true"):
        return True
    if raw in ("0", "off", "false"):
        return False
    raise ConfigError(f"{name} in .env must be 1 (on) or 0 (off).")


def _recap_writer_reads(get: Callable[[str], str]) -> str:
    """`RECAP_WRITER_READS`: `beats` (the default, also when empty) or `transcript` (#2590)."""
    raw = _unquote(get("RECAP_WRITER_READS")).lower() or "beats"
    if raw not in ("beats", "transcript"):
        raise ConfigError("RECAP_WRITER_READS in .env must be beats or transcript.")
    return raw


def parse_creative_provider(
    get: Callable[[str], str], models: AIModels
) -> tuple[str, AIModels, str]:
    """(who writes the recap, the models to use, a line to log). `AI_PROVIDER_CREATIVE` is
    `anthropic` (the default, also when empty) or `gemini`. With `gemini`, AI_MODEL_CREATIVE must
    be a Gemini model name (nothing here guesses one) and GEMINI_API_KEY must be set; with no key
    the writer is the Anthropic default instead and the line says so. A bad value stops start-up
    naming the setting (never the value of a key)."""
    provider = _unquote(get("AI_PROVIDER_CREATIVE")).lower() or "anthropic"
    if provider not in ("anthropic", "gemini"):
        raise ConfigError("AI_PROVIDER_CREATIVE in .env must be anthropic or gemini.")
    if provider == "anthropic":
        return provider, models, ""
    if not get("GEMINI_API_KEY"):  # first: with no key nothing here may stop start-up
        return "anthropic", replace(models, creative=DEFAULT_MODELS.creative), NO_GEMINI_KEY_NOTICE
    name = _unquote(get("AI_MODEL_CREATIVE"))
    if not GEMINI_MODEL_NAME.match(name):
        raise ConfigError(
            "AI_PROVIDER_CREATIVE is gemini, so AI_MODEL_CREATIVE in .env must be a Gemini model "
            "name (it starts with gemini-, no quotes or spaces)."
        )
    return provider, replace(models, creative=name), ""


def _admin_id(get: Callable[[str], str], name: str) -> int | None:
    """An admin's Discord user ID: empty, or 17 to 20 digits. Anything else stops start-up
    naming the setting, never its value (it is a person's ID)."""
    raw = get(name)
    if not raw:
        return None
    if not (raw.isascii() and raw.isdigit() and 17 <= len(raw) <= 20):
        raise ConfigError(f"{name} must be empty or a Discord user ID (17 to 20 digits).")
    return int(raw)


def _recall_budget(get: Callable[[str], str]) -> int:
    """How many characters of the story one recall may hold (#1350). Unset: the default."""
    raw = get("DMBOT_RECALL_BUDGET")
    if not raw:
        return DEFAULT_BUDGET
    if not (raw.isascii() and raw.isdigit() and 200 <= int(raw) <= 50_000):
        raise ConfigError(f'DMBOT_RECALL_BUDGET must be a number from 200 to 50000, got "{raw}".')
    return int(raw)


def _continuity_levels(get: Callable[[str], str]) -> Levels:
    """The continuity-warning settings (#1320): each level's starting point (0 to 1, in order)
    and how much confirmed story a campaign needs before any warning. Unset: the defaults."""
    defaults = Levels()

    def number(name: str, default: float) -> float:
        raw = get(name)
        if not raw:
            return default
        try:
            value = float(raw)
        except ValueError:
            value = -1.0
        if not 0 < value <= 1:
            raise ConfigError(f'{name} must be a number above 0 and up to 1, got "{raw}".')
        return value

    def whole(name: str, default: int) -> int:
        raw = get(name)
        if not raw:
            return default
        if not (raw.isascii() and raw.isdigit() and int(raw) >= 1):
            raise ConfigError(f'{name} must be a whole number from 1 up, got "{raw}".')
        return int(raw)

    levels = Levels(
        possible=number("DMBOT_CONTINUITY_POSSIBLE", defaults.possible),
        probable=number("DMBOT_CONTINUITY_PROBABLE", defaults.probable),
        likely=number("DMBOT_CONTINUITY_LIKELY", defaults.likely),
        min_facts=whole("DMBOT_CONTINUITY_MIN_FACTS", defaults.min_facts),
        min_sessions=whole("DMBOT_CONTINUITY_MIN_SESSIONS", defaults.min_sessions),
    )
    if not levels.possible <= levels.probable <= levels.likely:
        raise ConfigError(
            "DMBOT_CONTINUITY_POSSIBLE, _PROBABLE and _LIKELY must be in that order, "
            "smallest first."
        )
    return levels


def _trace_guild(raw: str | None) -> int:
    """DMBOT_NAME_TRACE_GUILD: the test server's number, or 0 (the trace is off)."""
    text = (raw or "").strip()
    if not text:
        return 0
    if not text.isdigit():
        raise ConfigError('DMBOT_NAME_TRACE_GUILD must be a server number, got "' + text + '".')
    return int(text)
