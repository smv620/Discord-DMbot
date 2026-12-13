# Deploying DMbot to a cloud server

DMbot runs as two containers (core and ears) on one Linux server. Nothing is opened to
the internet: the bot only makes outgoing connections to Discord (and to your
speech-to-text company, if you use `TRANSCRIBER=deepgram` or `cloud`).

## 1. Choose a server

Any provider that sells a plain Linux VM works (Hetzner, DigitalOcean, Linode/Akamai,
Vultr, AWS Lightsail, …). Pick **Ubuntu 24.04 LTS**.

| Transcription | Suggested size | Notes |
|---|---|---|
| `TRANSCRIBER=deepgram`, `cloud` or `none` | 1–2 vCPU, 2 GB RAM | Cheapest server. With `deepgram` or `cloud` you pay that company separately, per minute of speech. Build with `CORE_EXTRAS=dev`. |
| `whisper-local`, model `small` | 4+ vCPU, 8 GB RAM | Works for a typical table; a few seconds of delay. Prefer dedicated CPU over shared. |
| `whisper-local`, `large-v3`/`turbo` | NVIDIA GPU server | Best accuracy; costs much more. Needs the NVIDIA container toolkit (not covered here). |

Start small. You can switch `TRANSCRIBER` later by editing `.env` and running
`docker compose up -d`. Moving to `whisper-local` from a `CORE_EXTRAS=dev` build also
needs a rebuild (`--build`) without that line.

## 2. Install Docker

SSH into the server, then:

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER   # log out and back in after this
```

## 3. Get DMbot and configure it

Servers run the **`main`** branch: tested code that is ready to deploy. (`development` is
work in progress and `beta` is for testing; see CLAUDE.md.)

```bash
git clone --branch main https://github.com/smv620/Discord-DMbot.git
cd Discord-DMbot
cp .env.example .env
nano .env        # fill in DISCORD_TOKEN, EARS_SHARED_SECRET, TRANSCRIBER (and
                 # DEEPGRAM_API_KEY for deepgram), POSTGRES_ADMIN_PASSWORD,
                 # DMBOT_DB_PASSWORD, …
chmod 600 .env   # only you can read your secrets
```

To add or change a key later, for example from your phone over SSH, skip the editor:

```bash
cd Discord-DMbot
scripts/set-key                    # pick from a list of keys and tokens
scripts/set-key DEEPGRAM_API_KEY   # or name the one you want
```

Every other ordinary setting (the sender addresses, a model name, a limit) works the same
way with `scripts/set-variables`, which is for settings that are not secrets: it lists them
with (set) or (empty), shows the value that is there now, and pressing Enter alone leaves it
as it is. Type `-` to empty one. It keeps a private copy of the old `.env` before changing it.

Paste the key when asked. You won't see it as you paste; that's normal. Paste once, then
press Enter. The helper shows back only the key's length and last 4 characters, and
keeps `.env` at `chmod 600`. If DMbot is running it offers to restart it, which drops the
bot from voice for about a minute, so don't do it mid-session. Keys go into the server's
`.env` only: never paste them into chat or issues. It sets only keys, tokens and secrets;
edit `.env` for anything else, including the database passwords (see below).

Make both database passwords long, random, and letters and numbers only
(`openssl rand -hex 24`). Compose runs Postgres for you and sets `DATABASE_URL`; the
database is not reachable from outside the server.

`DATABASE_POOL_MAX` (optional, default 10, from 1 to 100) is how many database connections
one DMbot process may hold open. Leave it alone on the one-server setup. If you later run
several shard processes against one Postgres, give each a smaller number so the total stays
under Postgres's `max_connections` (or put PgBouncer in front). Changing it needs a restart.

Slash commands are always registered globally, so every server that adds DMbot gets
`/dmbot` (a new server can take a few minutes to show it). `DISCORD_DEV_GUILD_ID` is only for
development: set to your test server's ID, the commands are also copied there so changes show up
instantly. Customers' servers rely on the global commands. If you stop using a dev server, its
old copy of the commands stays there unless you remove it once: put that server's ID in
`DISCORD_CLEAR_GUILD_COMMANDS` (comma separated for several), restart DMbot once, then take the
variable out again. It never clears the `DISCORD_DEV_GUILD_ID` server (a listed id equal to it is
skipped with a warning). After the restart, check the log: it counts the global commands (`Slash
commands: N global commands registered`) and names each server it cleared (`Clearing the old
per-server commands in <id> (<name>)`). Make sure the name is the server you meant. For the owner's test
server today: if `DISCORD_DEV_GUILD_ID` is still set to it, it keeps its copy and shows each
command twice (expected); to stop that, unset `DISCORD_DEV_GUILD_ID` and list the server in
`DISCORD_CLEAR_GUILD_COMMANDS` for one restart. With the variable set, the dev
server lists each command twice (the global one and the copy); that is expected.

After every restart, read the `Features:` line in the log (`docker compose logs dmbot | grep
Features:`). It lists each switch with `on` or `off` (names only, never a value or a key), for
example `Features: time suggestions off, recaps on, recap audio off, ...`. If a feature you
meant to turn on says `off`, fix `.env` and restart before the live check, not at the table.
DMs can see the same list, in plain words, from Settings, **What's switched on**.

If you use `TRANSCRIBER=deepgram`, `cloud` or `none`, also add `CORE_EXTRAS=dev` to
`.env` for a much smaller image.

### Claude Code on the server

The server's Claude Code session runs in auto mode and keeps its approved commands in
`.claude/settings.local.json` (not in git). If prompts return after a fresh clone,
recreate it from this list.

```json
{
  "permissions": {
    "defaultMode": "auto",
    "allow": [
      "Bash(docker compose *)",
      "Bash(docker *)",
      "Bash(git *)",
      "Bash(gh *)",
      "Bash(scripts/*)",
      "Bash(./scripts/*)",
      "Bash(bash scripts/*)",
      "Bash(python3 *)",
      "Bash(python *)",
      "Bash(pytest *)",
      "Bash(ruff *)",
      "Bash(mypy *)",
      "Bash(npm *)",
      "Bash(node *)",
      "Bash(sleep *)",
      "Bash(curl *)",
      "Bash(psql *)",
      "Bash(pg_dump *)",
      "Bash(systemctl *)",
      "Bash(journalctl *)",
      "Bash(df *)",
      "Bash(free *)",
      "Bash(ps *)",
      "Bash(top *)",
      "Bash(ss *)",
      "Bash(chmod *)",
      "Bash(mkdir *)",
      "Bash(cp *)",
      "Bash(mv *)",
      "Bash(tar *)",
      "Bash(sed *)",
      "Bash(awk *)",
      "Bash(sort *)",
      "Bash(uniq *)",
      "Bash(xargs *)",
      "Bash(tee *)",
      "WebFetch(domain:docs.claude.com)",
      "WebFetch(domain:code.claude.com)",
      "WebFetch(domain:github.com)",
      "WebFetch(domain:api.github.com)"
    ],
    "deny": [
      "Read(./.env)",
      "Read(./**/.env)",
      "Bash(cat .env*)",
      "Bash(cat */.env*)",
      "Bash(docker compose config *)",
      "Bash(rm -rf /*)",
      "Bash(git push * main)",
      "Bash(git push * beta)",
      "Bash(git push * development)"
    ]
  }
}
```

## 4. Start it

```bash
docker compose up -d --build
docker compose logs -f        # watch it start; Ctrl+C stops watching, not the bot
```

(`GIT_COMMIT=$(git rev-parse HEAD)` in front is baked into the image, so DMbot can link to its
own documents at the commit it is running; without it, answers about DMbot carry no link.)

You should see `ears connected` in core's log and `logged in as …` from ears. The first
start with local Whisper downloads the model (a few hundred MB for `small`); it is kept
in a volume, so restarts are fast.

## 5. Everyday commands

| Task | Command |
|---|---|
| Update to the latest release | `git checkout main && git pull origin main && GIT_COMMIT=$(git rev-parse HEAD) docker compose up -d --build` |
| Test a beta on a test server | `git checkout beta && git pull origin beta && GIT_COMMIT=$(git rev-parse HEAD) docker compose up -d --build` |
| Restart | `docker compose restart` |
| Stop | `docker compose down` |
| See logs | `docker compose logs -f core` (or `ears`) |
| Status | `docker compose ps` |
| Update `.env` after an update changes `.env.example` | `scripts/update-env` (add `--check` to only look) |
| Add or change a key | `scripts/set-key` |
| Change any other setting (an address, a model, a limit) | `scripts/set-variables` |
| Set the admin page's password (#772) | `scripts/set-admin-password` |
| Free the disk after a deploy (#4075; dev1 only, as every Docker command here) | `docker image prune -a --filter "until=240h" -f` (images older than about the last five deploys) and `docker builder prune -f`; never `docker volume prune` (the database lives in a volume) |
| Put the admin API online (#836) | see "Put the admin API online" below |

**Watch the disk.** Old test images and build cache fill it quietly: on 2026-11-10 the Docker disk hit
100% and Postgres panicked on its checkpoint writes (#4075). DMbot now checks its data volume and temp
directory every ten minutes and warns at 85% and tells the owner at 95% (`DMBOT_DISK_WARN_PCT`,
`DMBOT_DISK_ALERT_PCT`), but it sees only the filesystem its own data volume and temp directory are on (usually the same Docker disk as the database's volume, but not another mount, the host's root disk or inodes): run
`df -h` after a deploy, and remove test images after each one.

**Watch the memory** (#5461). The bot reads the server's memory every ten minutes: a warning in its log at
85% used and an email to the owner at 95% (`DMBOT_MEMORY_WARN_PCT`, `DMBOT_MEMORY_ALERT_PCT`). What the bot
can't see, a disk outside its data or another container killed and restarted, the server's own timer
checks (#5462) and reports with `docker compose exec -T core python -m dmbot.owner_alert NAME`, where NAME
is `SERVICE_RESTARTED` or `HOST_DISK_FULL` (never `MEMORY_LOW`: the bot raises that itself, and both raising
it could email twice in an hour). The command accepts only those names, takes no other text, exits 0 when
sent or held back by the hourly limit, 1 when it couldn't send, and 2 for a word it doesn't accept.

Updates never change your `.env`. When one brings a new `.env.example`, run
`scripts/update-env`. It rebuilds `.env` in the new layout, keeps every value you had, and
puts settings it doesn't know at the end. Your old file is saved next to it as
`.env.backup-…`. If a value runs over several lines it stops and changes nothing, so fix
that line first. It then lists empty keys: fill in the ones you use with `scripts/set-key`.
Then restart with `docker compose up -d` (DMbot leaves voice for about a minute, so not
mid-session).

**After updating,** look at core's log (`docker compose logs core`). Updates never change
your `.env`, so if `.env.example` gained new settings, the log names them at start-up
("Your .env is missing …"). Copy those lines into `.env` (blank keeps the default) and
run `docker compose up -d`.

The containers restart automatically after a crash or a server reboot. A game that was
running picks up where it left off: DMbot rejoins the voice channel and posts a note in
the DM screen. A few seconds of speech during the restart can't be recovered.

DMbot won't rejoin, and says why in the DM screen, if the voice channel is gone or it's no
longer allowed in, if the session started more than 16 hours ago, or if it restarted five
times in a row (to stop a crash loop). `/dmbot stop` always ends a session for good, even
while DMbot is restarting.

### Put the admin API online

When you sign in to the admin page with Google, Google sends you back to the website's API
(#836), so that API must be reachable at `https://api.getdmbot.com`. A Cloudflare Tunnel
does that safely: the server only calls out to Cloudflare, so no new door is opened on it,
and Cloudflare looks after the secure padlock (HTTPS). Only the admin pages go through.
The pages customers will use stay closed until #498.

First one Discord step (step A), because the API will not start without it, then the
Cloudflare steps (1 to 5).

**Step A, you (the owner), for Discord sign-in (once; do it only if dev1 says the website's
Discord sign-in isn't set, because the API won't start without it):**
- Open https://discord.com/developers/applications, then your app (the DMbot one), then
  **OAuth2**. You will see two different things there:
  - The **Client ID** is a long number that is always shown. It is not secret: type it to dev1
    in the Claude Code window where dev1 runs (not GitHub).
  - The **Client Secret** is hidden. Press **Reset Secret** (Discord may ask for your
    password or a code). A long mix of letters and digits appears **once**. Copy it at once
    and, on the server, type `scripts/set-key DISCORD_CLIENT_SECRET` and paste it there,
    never into a chat. If it asks "Restart DMbot now?", press Enter (that means no) and
    ignore the docker compose line it shows. If you lose the secret, press Reset Secret again
    and set it again.
  - **Redirects** (same page): leave it empty for now. Customer sign-in stays closed until
    #498, and the admin page signs in with Google, not Discord. When it is time, dev1 gives
    you the exact address to paste.
- **If dev1 says the Discord secret is already set, do not press Reset Secret:** it would
  stop the secret that is in use.
- **Only the OAuth2 page is safe.** The page called **Bot** has a **Reset Token** button: do
  not press it. That is the bot's own key (`DISCORD_TOKEN`); resetting it logs the bot out
  of Discord until the new one is set on the server. If you are unsure which page you are
  on, stop and ask dev1.

**You (the owner), in Cloudflare (after step A):**
1. Go to https://one.dash.cloudflare.com, then Networks, then Tunnels (newer screens:
   Networks, then Connectors, then Cloudflare Tunnels), then Create a tunnel. Pick
   "Cloudflared" and name it `dmbot-api`. Cloudflare then shows an "Install and Run" page
   with a choice of system (Windows, Mac, Debian, Docker and so on) and a long command with
   the token inside it. Pick Docker (any choice will do: only the text matters) and **do
   not run any command shown there.** The token is only the very long text that starts
   with `eyJ`, after `--token` (or after `install`). You don't need to copy or keep it now:
   when dev1 says the update is in (step 4), open the tunnel's page in Cloudflare and copy
   it again from its install command. Never paste it into a chat, an email, an issue, or the
   Claude Code window. If Cloudflare won't show it again, tell dev1 (a new tunnel is easy to
   make).
2. Continue stays grey ("No connection detected yet"). That is normal: leave the page with
   Cancel or the back arrow. It stays grey because nothing is connected until dev1 starts
   the tunnel. You should now see `dmbot-api` in your list of tunnels, marked Inactive or
   Down. That is right, and the tunnel is already saved. If it isn't in the list, tell dev1.
3. Add the route. Go to https://one.dash.cloudflare.com, then Networks, then Tunnels (or
   Connectors, then Cloudflare Tunnels), then
   `dmbot-api`, then "Published application routes" (older screens call it "Public
   Hostname"), then Add, and fill in:
   - Subdomain: `api`
   - Domain: pick `getdmbot.com` from the list
   - Path: `^/admin(/|$)` (copy it exactly, including the `^` at the start and the `$`
     near the end)
   - Service type: HTTP (Cloudflare may ask for this first)
   - URL: `web-api:8080` (if Cloudflare insists on a full address, use
     `http://web-api:8080`)

   Save. The Path is what keeps everything except the admin pages closed, so never leave
   it empty: if Cloudflare rejects it, stop and tell dev1. Cloudflare adds the DNS record
   itself: don't add one by hand.

   **Stripe and the signed-in website (#1096; Supervisor's decision, 2026-10-17).** Stripe
   delivers its payment events to `https://api.getdmbot.com/webhooks/stripe`, and the signed-in
   site (sign-in, the account page, checkout, the billing portal) calls the paths below, so the
   tunnel needs **one more route**, added the same way as the one above (Subdomain `api`,
   Domain `getdmbot.com`, Service type HTTP, URL `web-api:8080`) with this Path, copied exactly:

       ^/(webhooks/stripe$|auth/|me(/|$)|billing/)

   Everything else stays closed until the website goes live (#498). Check it from outside with
   an unsigned empty POST, which must be refused but not with a 404:
   `curl -s -o /dev/null -w '%{http_code}\n' -X POST https://api.getdmbot.com/webhooks/stripe -d '{}'`
   (400 or 401, not 404), and `https://api.getdmbot.com/health` must still answer 404.

   **Support mail by email (#1431).** For people's emailed replies to reach their support
   question, the mail service's inbound webhook must POST to `https://api.getdmbot.com/mail/inbound`,
   so the tunnel needs one more route like the one above with the Path `^/mail/inbound$` (same
   service and URL). That route is signed (the service's signing secret is `MAIL_INBOUND_SECRET`
   in `.env`, set with `scripts/set-key`) and answers 404 while the secret is empty. The
   senders are `MAIL_SUPPORT_FROM` (info@) and `MAIL_ALERTS_FROM` (the `<dmbot private>` email, docs/EMAIL.md); the helper needs
   `ANTHROPIC_API_KEY` too. Until all of it is set, tickets are still kept and the team still
   replies from the admin page.

   **Replies go to a subdomain (#1717).** The main domain's mail (info@, support@, the `<dmbot private>` email and the
   rest) goes to the team's inboxes through Cloudflare Email Routing, so the mail service must
   not take it over. People's replies go to `reply.getdmbot.com`, which only the mail service
   receives:
   1. Open https://resend.com/domains, add `reply.getdmbot.com` (or turn on receiving for it) and
      add the MX record Resend shows on the name `reply` in Cloudflare DNS
      (https://dash.cloudflare.com, then the domain, then DNS). Leave the main domain's Email
      Routing records alone.
   2. Open https://resend.com/webhooks and add the endpoint
      `https://api.getdmbot.com/mail/inbound` for the received-email event. Its signing secret
      (it starts with `whsec_`) goes into `MAIL_INBOUND_SECRET` with `scripts/set-key`.
   3. dev1 sets `MAIL_REPLY_DOMAIN=reply.getdmbot.com` with `scripts/set-variables`, adds the
      tunnel route `^/mail/inbound$` (as above, only now, not before) and restarts the web API.
   An older email's reply address (on the main domain) still reads, if it ever arrives: the
   token proves the ticket, not the domain.

   **Recap audio (#2616, #2625; added by the owner on 2026-10-24).** The recap page's audio player
   and the Discord Listen link fetch the files from `https://api.getdmbot.com/recap-audio/…`, so the
   tunnel has one more route like the ones above, with this Path, copied exactly:

       ^/recap-audio/

   It is safe to leave open: every audio link is signed and runs out, and the route checks that
   signature and nothing else. Without this route, Cloudflare answers an empty 404 and the player
   stays silent.
   To check it from outside, run
   `curl -s https://api.getdmbot.com/recap-audio/x/full`.
   It must answer the app's own `{"detail":"not_found"}`, not an empty page.

   **The routes the tunnel has today** (all Subdomain `api`, Domain `getdmbot.com`, Service type HTTP,
   URL `web-api:8080`). Keep this list in step with Cloudflare:

   | Path | What it is for | Added |
   |---|---|---|
   | `^/admin(/\|$)` | the admin page | at setup (#836) |
   | `^/(webhooks/stripe$\|auth/\|me(/\|$)\|billing/)` | Stripe's events and the signed-in site | #1096 |
   | `^/mail/inbound$` | people's emailed replies, from Resend (docs/EMAIL.md) | #1431, #1717 |
   | `^/support(/\|$)` | the website's support pages (dev1 read it on 2026-10-24; the owner confirms it in the dashboard) | #1431 |
   | `^/recap-audio/` | the recap audio player and the Discord Listen link | 2026-10-24 |

   Any other path gets an empty 404 from Cloudflare before it reaches DMbot. #2625 replaces this
   list with one route, `^/`, and a tested list of open paths in the code. Until dev1 deploys that,
   a new public path needs its own route here (see the next paragraph for the change to one route).

   **One route for the whole API (#2625; Supervisor's decision, 2026-10-24).** The routes above
   (`^/admin…`, the Stripe, sign-in, `/me`, billing and support route, and `^/mail/inbound$`)
   were the list of paths the outside world may reach, kept in the Cloudflare dashboard. That
   list now lives in the code (`core/src/dmbot/web/public_paths.py`): a request that comes through
   the tunnel to any other path gets the same empty 404 from the app itself, and a test fails
   when a route has not been sorted. So the tunnel needs only **one** route. **Do this only after
   dev1 has deployed this change and says so** (until then the old routes stay exactly as they
   are, or the closed paths open up):
   1. dev1 deploys, then runs `scripts/check-public-paths` from a computer outside the server.
      Every line must say `ok`.
   2. The owner adds one route as above (Subdomain `api`, Domain `getdmbot.com`, Service type
      HTTP, URL `web-api:8080`) with the Path `^/` (copied exactly).
   3. dev1 runs `scripts/check-public-paths` again. Every line must still say `ok`, and the three
      "stays closed" lines (`/health`, `/personal`, a path that doesn't exist) must still be the
      empty 404. If one of them isn't, the owner deletes the new route at once and tells dev1.
   4. The owner removes the old routes one by one: every route in the table "The routes the tunnel
      has today" except the new `^/` one. Nothing changes: the app now keeps what they kept.
      dev1 then adds `^/` as the table's last row and removes the rows that are gone.
   **Interim:** the owner added one route, Path `^/recap-audio/`, to `web-api:8080` on 2026-10-24,
   so recap audio plays on the website until the single route is in. Don't ask for it again. It
   is safe: each audio link is signed and expires.
   A new public route is added in `public_paths.py` (with its reason) in the same change that
   adds the route: no dashboard step.

**You (the owner), on the server, once dev1 says the update is in:**

4. Copy the token again from the tunnel's page in Cloudflare (open
   https://one.dash.cloudflare.com, then Networks, then Tunnels, then `dmbot-api`). Open your
   server connection (ssh) as for the earlier steps, `cd Discord-DMbot`, type this and press
   Enter:

       scripts/set-key CLOUDFLARE_TUNNEL_TOKEN

   When it asks for the value, paste the token and press Enter. You won't see it as you
   type. It may ask "Restart DMbot now?": press Enter (that means no). It may also print
   "Not restarted..." and a `docker compose up -d` line: ignore it and don't type it, dev1
   starts the tunnel. When you see "Saved CLOUDFLARE_TUNNEL_TOKEN", it worked. If you
   pasted the wrong thing, run the same command again and paste the right token. If it says
   "Not saved. CLOUDFLARE_TUNNEL_TOKEN isn't one of DMbot's keys", stop: don't edit
   anything and don't follow its `nano .env` hint. Tell dev1 "set-key doesn't know the
   tunnel key" (the update isn't in yet). Nothing was changed.
5. Tell dev1, in the Claude Code window where dev1 runs (not GitHub): "tunnel ready"
   (just those words, never the token). dev1 will reply with the result, usually within a
   few minutes. If nothing comes back, ask again.

If any step shows an error, or Cloudflare says something you don't understand, stop and
tell dev1 what the screen says (never the token). Nothing is broken by stopping: the
tunnel stays off until dev1 starts it.

**dev1:**
0. Before the owner's step 4: update the server's checkout (`git pull`), run
   `scripts/update-env --check`, then `scripts/update-env` so `.env` gets the new
   `CLOUDFLARE_TUNNEL_TOKEN` line. Confirm with `scripts/set-key`: its list must show
   `CLOUDFLARE_TUNNEL_TOKEN` (press Enter to cancel). Only then tell the owner: "The update
   is in. Do step 4."
1. Make the website API ready to start, or the tunnel connects but answers 502:
   - When the owner sends the Discord Client ID, set `DISCORD_CLIENT_ID` with `nano .env` (it
     isn't secret; set-key only takes keys), then confirm `scripts/set-key` lists
     `DISCORD_CLIENT_SECRET` as "set" (press Enter to cancel).
   - Check the settings (this prints no secrets):
     `grep -E '^(COMPOSE_PROFILES|WEB_CLIENT_IP_HEADER|WEB_API_URL|WEB_SITE_URL|WEB_API_PORT)=' .env`.
     `COMPOSE_PROFILES` must include `web`, `WEB_CLIENT_IP_HEADER` must be `CF-Connecting-IP`,
     `WEB_API_URL` must be `https://api.getdmbot.com` and `WEB_SITE_URL` the website's address
     (`https://dev.getdmbot.com`, #833). `WEB_API_PORT` must be empty or 8080, the port the
     owner's route points at. Fix them with `nano .env` (set-key only takes keys).
   - The API also won't start without its database role (`DMBOT_WEB_DB_PASSWORD`), the Discord
     sign-in (`DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET`) and `WEB_SECRET_KEY`.
   - Run `docker compose up -d web-api`, then `docker compose logs --tail 20 web-api`. An
     error names the setting to fix: fix it and run both again.
   - Check `scripts/set-key` lists `CLOUDFLARE_TUNNEL_TOKEN` as "set" (press Enter to cancel):
     with the `web` profile on and no token, the tunnel keeps restarting.
2. Wait for the owner's "tunnel ready", then run `docker compose up -d cloudflared`, then
   `docker compose logs --tail 20 cloudflared`. Look for "Registered tunnel connection".
3. Check from any computer (each prints a number):
   - `curl -s -o /dev/null -w '%{http_code}\n' https://api.getdmbot.com/health` must print
     404. web-api itself always answers 200 here, so a 404 proves Cloudflare is keeping
     the other paths closed. If it prints 200, the limit is off: run
     `docker compose stop cloudflared` at once and tell the Supervisor.
   - `curl -s -o /dev/null -w '%{http_code}\n' https://api.getdmbot.com/admin/auth/ways`
     must be an answer from DMbot itself: 404 while `ADMIN_EMAILS` is empty (the admin page
     isn't on yet), 200 after "Turn on the admin page". A Cloudflare error page (502 or 530)
     means the route or web-api is wrong.
   - Optional second check: `https://api.getdmbot.com/me` must print 404 as well. A 401
     also means the limit is off.
4. If it fails:
   - No "Registered tunnel connection": the token is missing or wrong. Ask the owner to run
     set-key again, then `docker compose up -d --force-recreate cloudflared`.
   - A 502 or 530: check `docker compose logs --tail 20 web-api`, then the route
     (subdomain, domain, URL) with the owner.
   - `/health` or `/me` answers as web-api would: stop the tunnel (see above) and fix the
     Path with the owner.
5. When it works, record the result in the testing log.

To turn it off, dev1 runs `docker compose stop cloudflared`. The admin page then can't be
reached from outside until it is started again. To remove the token as well, empty the
`CLOUDFLARE_TUNNEL_TOKEN=` line with `nano .env` (set-key can't empty a value).

### Put the test website online (dev.getdmbot.com)

Until the real website opens (#498), the test website shows the work in progress. These
three links all show the same site: https://dev.getdmbot.com, https://getdmbot.com and
https://www.getdmbot.com. Search engines are told to skip them. The admin page works only at
https://dev.getdmbot.com/admin.

**You (the owner), in Cloudflare.** It is safe to stop at any step. If a step shows an error
or looks different, stop and tell dev1 the step number and what the screen says. A
screenshot is fine, as long as it shows no password or key.
1. Go to https://dash.cloudflare.com. In the left menu press Workers & Pages. Open the
   project named `getdmbot`. If you can't find it, stop and tell dev1.
2. Press Settings, then Variables and Secrets (it may be called Environment variables). If
   you can't find it, stop and tell dev1.
3. You already added `PUBLIC_DEV_API_BASE` for Preview. Now add the same one for Production.
   Press Add variable. In Name type `PUBLIC_DEV_API_BASE`. In Value type
   `https://api.getdmbot.com`. Choose Production (not Preview). Leave the type as Text. This
   is a public address, not a secret.
4. Press Save. The list must now show `PUBLIC_DEV_API_BASE` twice, once for Production and
   once for Preview. If you only see one, stop and tell dev1.
5. Press DNS, then Records (for `getdmbot.com`). Look for a row named `dev` with the Target
   `getdmbot.pages.dev`. Don't change it. If there is no `dev` row, or the Target is
   different, stop and tell dev1.
6. Go back to the `getdmbot` project and press Deployments.
7. Find the top row marked Production. Press the three dots on that row, then press Retry
   deployment. (The new setting only applies to builds started after you saved it.)
8. Wait until that row says Success. This can take a few minutes. If it says Failed, stop
   and tell dev1.
9. Open https://dev.getdmbot.com. If you see the DMbot website, go to the next step. If you
   see an error, wait 5 minutes and reload. If it still shows an error after 15 minutes,
   stop and tell dev1.
10. Type this in the Claude Code window that dev1 is running in (not GitHub): dev site ready

That's everything for you. dev1 does the rest and will tell you when the admin page is ready.
When it is, sign in at https://dev.getdmbot.com/admin.

**dev1:**
- The site is built from the `development` branch, talks to the real API at
  `https://api.getdmbot.com`, and gets `X-Robots-Tag: noindex, nofollow`. Pull request
  previews keep the pretend API. A `development` build fails without `PUBLIC_DEV_API_BASE`,
  so the variable must be set for Production as well as Preview.
1. Check `WEB_SITE_URL` is already `https://dev.getdmbot.com` (the tunnel section set it;
   change it with `nano .env` only if it isn't, since set-key only takes keys, then
   `docker compose up -d web-api`). The API lets only that one address talk to it (sign-in
   cookies and CORS both follow `WEB_SITE_URL`), so a wrong value shows up as the page
   saying it can't reach DMbot. Check `docker compose ps web-api` shows it running.
2. Check from any computer, on both https://dev.getdmbot.com/ and https://getdmbot.com/
   (the home pages, not `/admin`, which has its own noindex header): `curl -sI <address>`
   must contain `noindex`, and its Content-Security-Policy line must name
   `https://api.getdmbot.com` in `connect-src`. If either is missing, check the variable
   under Production (owner steps 3 and 4) and the Retry (steps 7 and 8), then tell the owner.
3. Record the result in the testing log, and tell the owner the dev site is up and they can
   go on to "Turn on the admin page" (the next section in this file).

When the website goes live (#498), production moves to the `main` branch after a promotion,
`WEB_SITE_URL` becomes https://getdmbot.com and the tunnel's Path limit comes off. Then
https://dev.getdmbot.com moves to the `development` preview build, with a bypass for Pages'
preview login.

### Turn on the admin page

The admin page (`/admin` on the website, never linked) is for giving free access (#772).
The owner sets the password and, if wanted, Google sign-in; dev1 adds the other settings
and restarts the website. Your email and the Google Client ID never go in the repository,
an issue or a PR.

**You (the owner):**
0. Tell dev1 you're turning on the admin page. If you want Google sign-in, dev1 gives you
   a redirect address for step 3.
1. On the server: log in with ssh, then `cd Discord-DMbot`.
2. Type `scripts/set-admin-password`. Pick a password of 16 or more characters (a long
   sentence works). You won't see it as you type. Type it only there, never into a chat.
   If it shows an error, tell dev1 what it says (never the password).
3. Optional, for Google sign-in, in the Google Cloud console
   (https://console.cloud.google.com/auth/clients; Google may call these pages "Google Auth
   Platform": Branding, Audience, Clients):
   - The OAuth consent screen (Audience): External, kept in Testing, with the email
     you'll sign in with as a test user.
   - Credentials (Clients) → Create credentials → OAuth client ID → Web application. Its
     redirect address is the one dev1 gave you. Copy the Client ID and Client secret
     now; Google may not show the secret again.
   - On the server, type `scripts/set-key GOOGLE_CLIENT_SECRET` and paste the Client
     secret. If it asks "Restart DMbot now?", press Enter (that means no), and skip its
     line about docker compose: dev1 restarts the website part.
4. Tell dev1, in the Claude Code window where dev1 runs (not GitHub): "admin password
   set", the email you'll sign in with (for Google, that Google account's email), and
   the Client ID if you made one. Never the password.

**dev1:**
1. When the owner says they're starting and wants Google sign-in, give them the redirect
   address: your `WEB_API_URL` value followed by `/admin/auth/google/callback`.
2. When the owner says it's done, edit `.env` (`nano .env`; set-key only takes keys):
   set `ADMIN_EMAILS` to the owner's email, `GOOGLE_CLIENT_ID` if the owner gave one, and
   `WEB_CLIENT_IP_HEADER` to match how the API is served (`CF-Connecting-IP` behind
   Cloudflare). The website won't start with a Client secret and no Client ID: if you
   must restart it before the ID arrives, empty `GOOGLE_CLIENT_SECRET` first.
3. Run `docker compose up -d web-api`, then check `docker compose logs --tail 20 web-api`.
   An error names the setting to fix: fix it and run both again.
4. When it's clean, send the owner the full link (`WEB_SITE_URL` + `/admin`) to sign in,
   and record the result in the testing log (no email).

### Logs

On a server, both parts write one JSON object per line (`LOG_FORMAT=json`, the Compose
default), with `shard_id`, `guild_id` (the Discord server) and `campaign_id` where known,
so a log collector can filter by server or campaign. Logs never contain names, what was
said, or keys. Set `LOG_FORMAT=text` in `.env` for easier reading by eye.

### Growing past one shard

One core + ears pair with one shard is enough until DMbot is in a few thousand servers.
To split the load, run more pairs, each with the **same** `SHARD_COUNT` and its own
`SHARD_IDS` (e.g. `SHARD_COUNT=4`: `SHARD_IDS=0,1` on one, `2,3` on another). A core
refuses an ears whose shard settings differ, and says so in the log.

## Data and backups

Campaigns and consent live in Postgres, in the `postgres-data` Docker volume. Back it
up with:

```bash
docker compose exec -T postgres pg_dump -U postgres -Fc dmbot > dmbot-$(date +%F).dump
```
Restore into a fresh install with
`docker compose exec -T postgres pg_restore -U postgres -d dmbot --clean < dmbot-DATE.dump`.
The Whisper model is kept in its own volume and downloads again if lost, so it needs no backup.

### The person key (`DMBOT_PERSON_KEY`)

After someone deletes their account, DMbot keeps a scrambled code made from their Discord ID that
cannot be turned back into the ID (#4145). It lets DMbot see that the same person has come back, so
they get no second free trial and nobody is emailed after asking not to be. The code is made with
`DMBOT_PERSON_KEY`.

1. Make a long random string: `openssl rand -hex 32`.
2. Run `scripts/set-key DMBOT_PERSON_KEY` and paste it when asked.
3. Copy it into your password manager. dev1 sets it on the server before the code that uses it is
   deployed.

**Never change it, and never lose it.** The codes only match under the same key: with a new or lost
key, everyone whose account was deleted looks new, and may be given a second trial or emailed after
asking not to be. There is no job to re-make the codes yet, so a change would need one built first.
Back the key up with the rest of `.env` (it is not in the database dumps).

## Security checklist

- `.env` is `chmod 600` and never committed (it is in `.gitignore`).
- No ports are published; `docker compose ps` should show no `0.0.0.0:` mappings.
- Keep the server patched: `sudo apt update && sudo apt upgrade` monthly.
- Use SSH keys, not passwords, to log in to the server.
