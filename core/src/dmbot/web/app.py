"""The website's API (#435): Discord sign-in, sessions and the account page's data.

Security rules (CLAUDE.md, #434, #435):
- Sign-in is Discord OAuth2 with a signed, browser-bound `state`. The Discord token is
  used once and revoked; it is never stored, logged, or put in a URL or cookie.
- The session cookie is httpOnly, Secure (on https), SameSite=Lax, and holds only a
  random token whose hash is stored.
- Every change (POST) needs the `X-DMbot-Request: 1` header, which a plain cross-site
  form can't send, and comes only from the website's own origin (CORS, exact origin).
- Logs carry ids only, never names, emails or tokens.
"""

import asyncio
import contextlib
import dataclasses
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import time
import urllib.parse
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from dmbot import consent_notify, entitlements, install, mail, plans
from dmbot.account_id import from_dmbot_id, to_dmbot_id
from dmbot.ai import TierClient
from dmbot.consent import ConsentStore
from dmbot.db import Database
from dmbot.link_tokens import check_link_token, check_unsubscribe_token
from dmbot.logs import mask_tokens
from dmbot.pictures.bucket import Bucket
from dmbot.recaps import voice
from dmbot.site_ask import answer as answer_words
from dmbot.site_ask.service import Limited, SiteAsk
from dmbot.timebot import calendar_setting as calendar_setting_pure
from dmbot.transcript import import_link
from dmbot.web import (
    admin_api,
    adventure,
    all_names,
    calendar_card,
    calendar_setting,
    campaign_backup,
    campaign_delete,
    campaign_settings,
    campaign_visits,
    channel_scope,
    clock_marks,
    connection_reads,
    continuity,
    deeds,
    discord_accounts,
    dm_players,
    email_change,
    email_signin,
    entitlements_writer,
    features_view,
    feedback,
    game_masters,
    graph_cleanup,
    hand_over,
    handover_accept,
    handover_offer,
    heard_waiting,
    house_file,
    house_rule_edit,
    import_clock,
    imports,
    join_choices,
    join_questions,
    languages,
    leave_questions,
    line_fixes,
    lore,
    lore_pdf,
    maps_upload,
    member_lookup,
    met_list,
    my_lines,
    names_smart,
    node_traits,
    npc_pages,
    offers,
    optional_rules,
    pack_updates,
    party_catch_up,
    party_characters,
    party_record,
    past_sessions,
    pc_icons,
    pictures,
    place_world,
    plot_threads,
    private_scenes,
    recap_style,
    relationships,
    report,
    restores,
    reveals,
    road_conditions,
    route_lengths,
    rule_sharing,
    rule_updates,
    script_make,
    secret_questions,
    see_as,
    session_notes,
    sessions,
    shared_recaps,
    sharing,
    sheets,
    strays,
    support,
    theatre_script,
    thread_card,
    thread_clues,
    thread_guesses,
    thread_progress,
    thread_suggestions,
    timeline,
    tokens,
    trait_offers,
    upload_notice,
    visit_whens,
    wait_counts,
    wizard,
    wizard_check,
    wizard_page,
    world_notes,
)
from dmbot.web import homebrew as homebrew_pages
from dmbot.web import house_rules as house_rule_pages
from dmbot.web import look_alikes as look_alike_pages
from dmbot.web import maps as map_pages
from dmbot.web import recap_audio as audio_links
from dmbot.web import rule_lookup as rule_lookup_pages
from dmbot.web import transcripts as transcript_pages
from dmbot.web.accounts import (
    account_email,
    active_subscription,
    customer_id,
    delete_person,
    dmbot_id,
    link_install,
    record_install,
    user_of_dmbot_id,
)
from dmbot.web.admin import CSRF_HEADER, AdminSessions, FailedTries, GoogleSignIn
from dmbot.web.ai_feed_read import read_feed
from dmbot.web.campaign_page import read_campaign
from dmbot.web.characters import build_characters
from dmbot.web.discord import DiscordError, DiscordOAuth
from dmbot.web.export import build_export
from dmbot.web.feedback import Discussions, FeedbackError, HumanCheck
from dmbot.web.hear import queue_hear, read_hear
from dmbot.web.improvement import read_choice as read_improvement
from dmbot.web.improvement import save_choice as save_improvement
from dmbot.web.kind_offers import read_kind_offers
from dmbot.web.limits import LIMITS, RateLimit, free_ticket_refusal
from dmbot.web.listen import MAX_CLIP_BYTES, queue_listen, read_listen, wait_for_answer
from dmbot.web.me import build_me
from dmbot.web.moving import MoveCodes, can_move
from dmbot.web.name_checks import answer as answer_name_check
from dmbot.web.name_checks import queue_more_names, read_campaign_checks, read_checks
from dmbot.web.name_checks import read_answer as read_name_answer
from dmbot.web.names import list_names, set_said_as, suggest_said_as
from dmbot.web.names_fixed import queue_undo_polled as queue_names_fixed_undo_polled
from dmbot.web.names_fixed import read_names_fixed
from dmbot.web.node_summary_route import read_node_summary
from dmbot.web.payments import (
    NotResumable,
    PaymentError,
    PaymentProvider,
    ResumeRefused,
    paid_plan_ids,
)
from dmbot.web.place_spellings import read_place_spellings
from dmbot.web.plot import answer_issue, answer_proposal, read_chat, read_plot, send_chat
from dmbot.web.public_paths import TUNNEL_HEADER, is_public, request_host
from dmbot.web.question_counts import read_questions, read_total
from dmbot.web.recap_choices import read_choices, set_choice
from dmbot.web.recap_requests import (
    STATUS,
    read_instructions,
    read_voice,
    rewrite,
    send_instructions,
    send_voice,
)
from dmbot.web.recaps import (
    RecapError,
    approve_recap,
    approve_unchecked,
    audio_again,
    decide,
    edit_recap,
    list_recaps,
    month_usage,
    read_recap,
    recap_calendar,
    redo_recap,
    set_beat_present,
    share_recap,
    upload_recap,
)
from dmbot.web.return_path import safe_return_path

# Every JSON answer of this API goes through the safe class, whether a route returns data or builds
# the response itself: no integer above 2^53 reaches a browser as a number (#4060).
from dmbot.web.safe_json import SafeJSONResponse as JSONResponse
from dmbot.web.sessions import Session
from dmbot.web.settings import WebSettings
from dmbot.web.support_ai import SupportHelper
from dmbot.web.support_mail import (
    MAX_BODY_BYTES,
    fresh_words,
    recipients,
    sender_address,
    ticket_of,
    verify_signature,
)
from dmbot.web.told_panel import read_told_panel
from dmbot.web.who_names import read_one as read_one_name_check

log = logging.getLogger(__name__)

REQUEST_HEADER = "X-DMbot-Request"
FRESH_SIGN_IN_SECONDS = 24 * 3600
DELETE_SIGN_IN_SECONDS = 15 * 60
STATE_SECONDS = 600
MAX_WEBHOOK_BYTES = 64 * 1024
# A feedback form: 2,000 characters (up to 4 bytes each, more once JSON-escaped), a
# contact and a Turnstile token.
MAX_FEEDBACK_BYTES = 32 * 1024
# A support ticket: 4,000 characters plus a subject and a Turnstile token (the same slack).
MAX_SUPPORT_BYTES = 48 * 1024
Clock = Callable[[], int]


class _Refused(Exception):
    """An answer to give that keeps the turn used (see send_feedback)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _system_clock() -> int:
    return int(time.time())


UPLOAD_BODY_MAX = 256 * 1024  # 50,000 characters of any script, in JSON (#2609)


def create_app(
    settings: WebSettings,
    db: Database,
    discord: DiscordOAuth,
    *,
    payments: PaymentProvider | None = None,
    discussions: Discussions | None = None,
    human_check: HumanCheck | None = None,
    feedback_limit: RateLimit | None = None,
    support_limit: RateLimit | None = None,
    export_limit: RateLimit | None = None,
    email_limit: RateLimit | None = None,
    mailer: mail.Mailer | None = None,
    move_codes: MoveCodes | None = None,
    route_limits: dict[str, RateLimit] | None = None,
    google: GoogleSignIn | None = None,
    helper: SupportHelper | None = None,
    smart_names: names_smart.SmartNames | None = None,
    said_as_ai: TierClient | None = None,
    smart_limit: RateLimit | None = None,
    site_ask: SiteAsk | None = None,
    admin_sessions: AdminSessions | None = None,
    admin_tries: FailedTries | None = None,
    upload_bucket: maps_upload.Bucket | None = None,
    clock: Clock = _system_clock,
) -> FastAPI:
    """`payments` None: no payment company is set up yet; buying answers payments_off.
    `discussions` None: the "Say hello" forms answer feedback_off. `human_check` None:
    no Turnstile check (settings allow that only on localhost)."""
    if feedback_limit is None:
        feedback_limit = RateLimit()
    if support_limit is None:
        # Support tickets (#1340): one per account per 10 minutes, counted by account (the
        # person is signed in), so a shared address can't hold one person's turn.
        support_limit = RateLimit()
    if email_limit is None:
        # Sign-in links (#1231): three a hour per email address, kept apart from the per-connection
        # limit so one person can't fill someone else's inbox from many connections. Room for a
        # lot of addresses at once: a full limiter lets links through (see the route), but a
        # flood of made-up addresses shouldn't fill it in the first place.
        email_limit = RateLimit(60 * 60, count=3, most=500_000)
    if export_limit is None:
        # The data export (#1150): once a minute per person, counted by account, not address.
        export_limit = RateLimit(60)
    said_as_limit = RateLimit(60, count=20)
    # A sent map (#4347): ten pictures in ten minutes for one person, counted by account.
    map_upload_limit = RateLimit(10 * 60, count=10)
    if upload_bucket is None and settings.uploads_ready:
        upload_bucket = Bucket(
            settings.pictures_r2_account,
            settings.maps_staging_r2_bucket,
            settings.maps_staging_r2_key,
            settings.maps_staging_r2_secret,
        )
    if smart_limit is None:
        # Search by meaning on the Names page (#2733): each search is two paid calls to Voyage AI,
        # so one person gets 20 a minute, counted by account.
        smart_limit = RateLimit(60, count=20)
    # One limiter per group of routes in limits.LIMITS (#1082); tests pass fake clocks.
    if route_limits is None:
        route_limits = {
            name: RateLimit(group.seconds, count=group.count) for name, group in LIMITS.items()
        }
    limited_paths = {path: name for name, group in LIMITS.items() for path in group.paths}
    app = FastAPI(
        title="DMbot web API",
        docs_url=None,  # no public API browser
        redoc_url=None,
        openapi_url=None,
        default_response_class=JSONResponse,  # (the safe one: no id above 2^53 as a number, #4060)
    )
    # The __Host- prefix makes browsers refuse a cookie unless it's Secure, set by this
    # exact host with Path=/ and no Domain: no other site or subdomain (the website shares
    # this API's site) can plant or read it. Plain names only for http://localhost testing.
    prefix = "__Host-" if settings.secure_cookies else ""
    session_cookie = f"{prefix}dmbot_session"
    state_cookie = f"{prefix}dmbot_signin"
    install_cookie = f"{prefix}dmbot_install"
    add_cookie = f"{prefix}dmbot_discord_add"  # adding a Discord account to this DMbot account
    # The page a signed-out person asked for (#2301), kept just long enough to come back to it.
    return_cookie = f"{prefix}dmbot_signin_next"
    account_page = f"{settings.site_url}/account"

    def limit_key(address: str) -> str:
        """One person can hold a whole IPv6 /64, so count by that block; an IPv4 address,
        or "unknown", is its own key."""
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            return address
        if ip.version == 6:
            return str(ipaddress.ip_network(f"{ip}/64", strict=False))
        return address

    def self_limit(request: Request) -> Response | None:
        """The API's own per-address limit on sign-in, install, billing and account
        deletion (#1082). The webhook is never limited here: its signature is the gate.
        A browser visit goes back to the site with a plain message; a call from the page
        gets a 429. The refusal says nothing about why beyond "too many tries"."""
        name = limited_paths.get(request.url.path)
        if name is None or request.method not in ("GET", "POST"):
            return None
        limit = route_limits[name]
        address = limit_key(client_address(request))
        verdict = limit.take(address)
        if verdict == "ok":
            return None
        wait = {"Retry-After": str(limit.retry_after(address) if verdict == "wait" else 60)}
        param = LIMITS[name].redirect_param
        if param is not None:
            return RedirectResponse(f"{account_page}?{param}=slow", status_code=302, headers=wait)
        if verdict == "busy":
            return JSONResponse({"error": "busy"}, status_code=503, headers=wait)
        return JSONResponse({"error": "slow_down"}, status_code=429, headers=wait)

    public_host = urlsplit(settings.api_url).hostname

    @app.middleware("http")
    async def guard(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Through the tunnel (it always sets this header), only the public paths exist (#2625); the
        # same empty 404 the tunnel gave before the list moved into code. From inside, never.
        # A request is from outside if it carries the tunnel's header OR names the public API
        # host: the gate must fail closed, so it does not depend on one detail of the tunnel (the
        # tunnel keeps the caller's Host). Inside callers use web-api:8080 or localhost.
        outside = TUNNEL_HEADER in request.headers or (
            public_host is not None and request_host(request) == public_host
        )
        if outside and not is_public(request.url.path):
            return Response(status_code=404)
        # The payment company's webhook and the mail service's inbound one are checked by their
        # signatures instead (they can't send our header or come from the website).
        webhook = request.url.path.startswith("/webhooks/") or request.url.path == "/mail/inbound"
        if request.method not in ("GET", "HEAD", "OPTIONS") and not webhook:
            origin = request.headers.get("origin")
            if request.headers.get(REQUEST_HEADER) != "1" or (
                origin is not None and origin != settings.site_origin
            ):
                return JSONResponse({"error": "not_allowed"}, status_code=403)
        # After the cross-site check, so a forged POST from another site can't use up a
        # visitor's count. (A forged GET to a sign-in route still can; that is accepted:
        # the wait is minutes, and the proxy's rules are the first line.)
        response = self_limit(request)
        try:
            if response is None:
                response = await call_next(request)
        except Exception:
            # Any crash is still JSON the website can read, inside the CORS wrapper below
            # (a FastAPI Exception handler runs outside it). The log has the path, no data.
            log.exception("Request failed: %s %s", request.method, mask_tokens(request.url.path))
            response = JSONResponse({"error": "server"}, status_code=500)
        # (every answer is `no-store`, except a character's icon picture, which says its own short
        # private cache: the page draws many of them and Supervisor ruled 300 seconds, #3623)
        if not (
            request.method == "GET"
            and "/pc-icons/" in request.url.path
            and request.url.path.endswith("/picture")
            and response.status_code == 200
        ):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    # Added after the guard, so it wraps it: refusals and errors carry CORS headers too,
    # and the website can read them as "not allowed" or "server", not as "network".
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.site_origin],  # exactly the website, never echoed back
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],  # every method a route uses (#2415)
        allow_headers=[REQUEST_HEADER, CSRF_HEADER, "Content-Type"],
        max_age=600,
    )

    def set_session_cookie(response: Response, token: str) -> None:
        response.set_cookie(
            session_cookie,
            token,
            max_age=settings.session_days * 86400,
            path="/",
            secure=settings.secure_cookies,
            httponly=True,
            samesite="lax",
        )

    async def current_session(request: Request) -> tuple[Session, str]:
        token = request.cookies.get(session_cookie)
        if not token:
            raise HTTPException(status_code=401, detail="signed_out")
        found = await sessions.find(db, token, now=clock())
        if found is None:
            raise HTTPException(status_code=401, detail="signed_out")
        return found, token

    Signed = Annotated[tuple[Session, str], Depends(current_session)]

    @app.exception_handler(HTTPException)
    async def plain_errors(_request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/auth/discord/start")
    async def sign_in_start(request: Request) -> Response:
        state = sessions.new_state(settings.secret_key, clock())
        response = RedirectResponse(
            discord.authorize_url(state, settings.oauth_redirect_uri), status_code=302
        )
        response.set_cookie(
            state_cookie,
            state,
            max_age=sessions.STATE_SECONDS,
            path="/",
            secure=settings.secure_cookies,
            httponly=True,
            samesite="lax",
        )
        back = safe_return_path(request.query_params.get("next"))
        if back is not None:
            response.set_cookie(
                return_cookie,
                back,
                max_age=sessions.STATE_SECONDS,
                path="/",
                secure=settings.secure_cookies,
                httponly=True,
                samesite="lax",
            )
        else:
            response.delete_cookie(return_cookie, path="/", secure=settings.secure_cookies)
        return response

    @app.get("/auth/discord/callback")
    async def sign_in_finish(request: Request) -> Response:
        # Read by hand (not as typed parameters) so nothing malformed becomes an error page.
        state = request.query_params.get("state", "")
        code = request.query_params.get("code", "")
        bound = tokens.read(settings.secret_key, "discordadd", state, now=clock())
        if bound is not None:  # an add of a Discord account, not a sign-in (#4473)
            return await discord_add_finish(request, state, code, bound)
        failed = RedirectResponse(f"{account_page}?signin=failed", status_code=302)
        failed.delete_cookie(state_cookie, path="/", secure=settings.secure_cookies)
        failed.delete_cookie(return_cookie, path="/", secure=settings.secure_cookies)
        cookie = request.cookies.get(state_cookie)
        if not code or not sessions.state_ok(settings.secret_key, state, cookie, clock()):
            return failed
        token: str | None = None
        try:
            token = await discord.exchange(code, settings.oauth_redirect_uri)
            user = await discord.user(token)
            guilds = await discord.guilds(token)
            session_token = await sessions.sign_in(
                db, user, guilds, now=clock(), days=settings.session_days
            )
        except DiscordError as exc:
            log.warning("Sign-in failed: %s", exc)
            return failed
        except sessions.AccountMoved:
            # This Discord account's plan moved to another one (#1230): say so plainly.
            moved = RedirectResponse(f"{account_page}?signin=moved", status_code=302)
            moved.delete_cookie(state_cookie, path="/", secure=settings.secure_cookies)
            moved.delete_cookie(return_cookie, path="/", secure=settings.secure_cookies)
            return moved
        except sessions.AccountRemoved:
            # Taken off a DMbot account, or added to one (#2533): it can't start another.
            removed = RedirectResponse(f"{account_page}?signin=removed", status_code=302)
            removed.delete_cookie(state_cookie, path="/", secure=settings.secure_cookies)
            removed.delete_cookie(return_cookie, path="/", secure=settings.secure_cookies)
            return removed
        except Exception:
            # A bad answer from Discord or a database problem: the person gets the plain
            # "try again" page, the log gets the details (no token, no names).
            log.exception("Sign-in failed unexpectedly")
            return failed
        finally:
            if token is not None:
                try:
                    await discord.revoke(token)
                except DiscordError as exc:
                    log.warning("Couldn't revoke a Discord sign-in token: %s", exc)
        log.info("Signed in: user %s", user.id)
        # Back to the page they asked for, checked again here: the cookie is only ever a hint, and
        # the address is always built on the site's own.
        back = safe_return_path(request.cookies.get(return_cookie))
        response = RedirectResponse(
            f"{settings.site_url}{back}" if back is not None else account_page, status_code=302
        )
        response.delete_cookie(state_cookie, path="/", secure=settings.secure_cookies)
        response.delete_cookie(return_cookie, path="/", secure=settings.secure_cookies)
        set_session_cookie(response, session_token)
        return response

    @app.post("/auth/logout", status_code=204)
    async def sign_out(request: Request) -> Response:
        """Always ends with the person signed out, even if the session had already gone."""
        token = request.cookies.get(session_cookie)
        if token:
            found = await sessions.find(db, token, now=clock())
            if found is not None:
                await sessions.sign_out(db, found.user_id, token)
        response = Response(status_code=204)
        response.delete_cookie(session_cookie, path="/", secure=settings.secure_cookies)
        return response

    @app.post("/me/sign-out-everywhere", status_code=204)
    async def sign_out_everywhere(signed: Signed) -> Response:
        """End every sign-in of the signed-in person, this one too (#1163). Needs a sign-in
        (401 otherwise), so nobody ends anyone else's."""
        session, _token = signed
        await sessions.sign_out_everywhere(db, session.user_id)
        log.info("A person signed out everywhere")
        response = Response(status_code=204)
        response.delete_cookie(session_cookie, path="/", secure=settings.secure_cookies)
        return response

    async def small_json(request: Request) -> dict[str, Any]:
        """A small JSON object from the request, or {} for anything else (never an error page).
        Reads at most 2 KB, whatever the headers claim, so a long body costs no memory."""
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > 2048:
                return {}
        try:
            raw = json.loads(body)
        except (ValueError, RecursionError):
            return {}
        return raw if isinstance(raw, dict) else {}

    email_tasks: set[asyncio.Task[None]] = set()
    app.state.email_tasks = email_tasks  # tests wait on these

    async def send_sign_in_link(email: str) -> None:
        """Look the address up, make the link and mail it: all after the answer has gone, so
        the answer takes the same time whether or not the address has an account."""
        if mailer is None:
            return  # nothing could be sent, so no link is made either
        try:
            made = await email_signin.make_link(db, email, now=clock())
            if made is not None:
                user_id, token = made
                # An account email (no unsubscribe): its kind has the link's own id, so each
                # link is its own email, and it counts toward the day's cap.
                result = await mailer.send(
                    user_id=user_id,
                    kind=f"sign-in:{email_signin.link_id(token)}",
                    to=email,
                    subject="Your DMbot sign-in link",
                    body=(
                        "Here is your DMbot sign-in link:\n\n"
                        f"{account_page}#email-link={token}\n\n"
                        "It works once and ends after 15 minutes. If you didn't ask for it, "
                        "you can ignore this email."
                    ),
                )
                if result != "sent":
                    log.warning("A sign-in link was not sent: %s", result)
        except Exception as exc:
            # The type only: mail libraries put the address in their messages.
            log.error("A sign-in link could not be made or sent: %s", type(exc).__name__)

    @app.post("/auth/email/request", status_code=202)
    async def email_sign_in_request(request: Request) -> dict[str, str]:
        """Email a one-use sign-in link if the address belongs to one account (#1231). The
        answer is the same words and the same status, and comes back at the same speed,
        whatever happens (no account, two accounts, too many asks, a mail error), so it never
        tells anyone whether an address has an account. Only a refusal for this connection's
        own count differs, and that says nothing about the address."""
        answer = {"message": "If that email belongs to a DMbot account, we've sent a link"}
        email = email_signin.clean_email((await small_json(request)).get("email"))
        if email is None:
            return answer
        key = hashlib.sha256(email.encode()).hexdigest()
        taken = email_limit.take(key)
        if taken == "busy":
            # So many different addresses at once that the limiter is full: links still go (the
            # per-connection limit is the brake), or one flood would stop everyone's.
            log.warning("Sign-in links are being asked for by very many different addresses")
        elif taken != "ok":
            return answer  # too many for this address: silently no email, same reply
        task = asyncio.create_task(send_sign_in_link(email))
        email_tasks.add(task)  # held until done, so it can't be collected half-way
        task.add_done_callback(email_tasks.discard)
        return answer

    @app.post("/auth/email/verify", status_code=204)
    async def email_sign_in_use(request: Request) -> Response:
        """Use an emailed link: the same session cookie a Discord sign-in makes. One use,
        15 minutes. The page posts the token (it came after a `#`, so no server or log saw it)."""
        token = (await small_json(request)).get("token")
        user_id = (
            await email_signin.redeem(db, token, now=clock()) if isinstance(token, str) else None
        )
        if user_id is None:
            raise HTTPException(status_code=400, detail="bad_link")
        try:
            session_token = await sessions.sign_in_by_email(
                db, user_id, now=clock(), days=settings.session_days
            )
        except LookupError:
            # The account went between the link being made and used.
            raise HTTPException(status_code=400, detail="bad_link") from None
        log.info("Signed in by email link: user %s", user_id)
        response = Response(status_code=204)
        set_session_cookie(response, session_token)
        return response

    @app.get("/personal")
    async def personal_page(uid: str = "", t: str = "") -> dict[str, Any]:
        """What a personal link (`?uid=&t=`) may show on /pricing and /hello: the Discord name
        and the experience points (#1231). Both need the signed code in `t`, so guessing an ID
        shows nothing. Every failure is the same 404, so it can't be used to find accounts."""
        try:
            user_id = from_dmbot_id(uid)
        except ValueError:
            raise HTTPException(status_code=404, detail="not_found") from None
        # With no LINK_TOKEN_SECRET set, personal links are off: nothing passes the check.
        if not check_link_token(uid, t, int(clock()), settings.link_token_secret):
            raise HTTPException(status_code=404, detail="not_found")
        async with db.user(user_id) as conn:
            cur = await conn.execute(
                "SELECT display_name FROM web_users WHERE user_id = %s", (user_id,)
            )
            row = await cur.fetchone()
            cur = await conn.execute("SELECT dmbot_minutes_total() AS minutes")
            minutes = await cur.fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="not_found")
        name = row["display_name"]
        return {
            "name": name or None,
            "experiencePoints": int(minutes["minutes"]) if minutes else 0,
        }

    @app.post("/me/move-code", status_code=202)
    async def move_code(request: Request, signed: Signed) -> dict[str, str]:
        """Email a move code to the account's payment email (#1231; the code itself is #1230's).
        Paid, active plans only, and never shown on screen: it only goes to the email."""
        session, _token = signed
        if move_codes is None:
            raise HTTPException(status_code=503, detail="move_off")
        plan, _grant, _access = await entitlements.plan_grant_access(db, session.user_id, clock())
        if not can_move(plan, clock()):
            raise HTTPException(status_code=403, detail="not_paid")
        # The database counts asks per account and per connection. The connection is a keyed
        # hash (HMAC with the server's secret): a plain hash of an IPv4 address reverses in
        # seconds, so the address could be read back from the table.
        source = hmac.new(
            settings.secret_key,
            f"move-code:{limit_key(client_address(request))}".encode(),
            hashlib.sha256,
        ).hexdigest()
        outcome = await move_codes.send_code(session.user_id, source)
        if outcome == "sent":
            log.info("A move code was sent for user %s", session.user_id)
            return {"message": "We've emailed a move code to your payment email."}
        # Plain words the page shows; none of them holds the code or the address.
        refusals = {
            "not_paid": (403, "not_paid"),
            "too_soon": (409, "too_soon"),
            "slow_down": (429, "slow_down"),
            "no_email": (409, "no_email"),
        }
        status, detail = refusals.get(outcome, (502, "email_failed"))
        raise HTTPException(status_code=status, detail=detail)

    @app.get("/me")
    async def me(signed: Signed) -> dict[str, Any]:
        session, _token = signed
        found = await build_me(
            db,
            session,
            now=clock(),
            recap_audio_for_sale=payments is not None and payments.recap_audio_for_sale,
            imports_for=settings.imports_enabled_for,
        )
        # The account's Discord accounts, by name and an opaque key (#2534, #2533 slice 4)
        found["discordAccounts"] = await discord_accounts.listing(db, session, settings.secret_key)
        return found

    @app.post("/me/discord-accounts/{key}/remove", status_code=204)
    async def remove_discord_account(key: str, signed: Signed) -> Response:
        """Take one Discord account off this DMbot account (#2533). The shared function says why
        it can't, in words the page shows as they are."""
        session, _token = signed
        fresh(session)
        done = await discord_accounts.remove(db, session, settings.secret_key, key, now=clock())
        if done.ok:
            return Response(status_code=204)
        if done.code in (discord_accounts.NOT_FOUND, "not_linked"):
            raise HTTPException(status_code=404, detail="not_found")
        # (the account in use is its own answer: it is not "the only one")
        raise HTTPException(
            status_code=409, detail="account_in_use" if done.code == "in_use" else "last_account"
        )

    change_limit = RateLimit(60 * 60, count=6)  # asks to change the email, counted by account
    handover_limit = RateLimit(  # offers by email, a minute's worth, by account
        60, count=6, clock=lambda: float(clock())
    )

    handover_open_limit = RateLimit(60, count=30, clock=lambda: float(clock()))  # by account

    async def mail_change_link(user_id: int, new: str, token: str) -> bool:
        """Mail the confirm link to the NEW address. False if it could not be sent."""
        if mailer is None:
            return False
        result = await mailer.send(
            user_id=user_id,
            kind=f"email-change:{email_change.link_id(token)}",
            to=new,
            subject="Confirm your new DMbot email",
            body=(
                "Someone asked to use this address for a DMbot account. To confirm, open this "
                f"link while you are signed in to that account:\n\n{account_page}"
                f"#email-confirm={token}\n\nIt works once and ends after 15 minutes. If you "
                "didn't ask for it, ignore this email and nothing changes."
            ),
        )
        if result != "sent":
            log.warning("An email-change link was not sent: %s", result)
        return result == "sent"

    @app.get("/me/email")
    async def me_email(signed: Signed) -> dict[str, Any]:
        """The address DMbot emails this person at, where it came from, and a change waiting
        for its link (#2349). Their own only."""
        session, _token = signed
        now = await email_change.read(db, session.user_id, now=int(clock()))
        return {"address": now.address, "source": now.source, "pending": now.pending}

    @app.put("/me/email")
    async def change_me_email(signed: Signed, request: Request) -> dict[str, Any]:
        """Ask to use another address: `{"address": "..."}`. A link goes to the new one and
        nothing changes until it is confirmed. A payment email is changed in Stripe."""
        session, _token = signed
        taken = change_limit.take(str(session.user_id))
        if taken != "ok":
            raise HTTPException(status_code=429, detail="slow_down" if taken == "wait" else "busy")
        made = await email_change.ask(
            db, session.user_id, (await small_json(request)).get("address"), now=int(clock())
        )
        if made is None:
            return {"pending": None}  # it is already the address in use
        if isinstance(made, str):
            status = {"bad_email": 400, "not_allowed": 403, "in_use": 409}[made]
            raise HTTPException(status_code=status, detail=made)
        new, token = made
        if not await mail_change_link(session.user_id, new, token):
            await email_change.cancel(db, session.user_id)
            raise HTTPException(status_code=502, detail="email_failed")
        log.info("An email change was asked for by user %s", session.user_id)
        return {"pending": new}

    @app.post("/me/email/confirm")
    async def confirm_me_email(signed: Signed, request: Request) -> dict[str, Any]:
        """The link's token (it came after a `#`, so no server saw it), posted by the signed-in
        account that asked: only that account can use it. One use, 15 minutes."""
        session, _token = signed
        done = await email_change.confirm(
            db, session.user_id, (await small_json(request)).get("token"), now=int(clock())
        )
        if done == "in_use":
            raise HTTPException(status_code=409, detail="in_use")
        if done is None:
            raise HTTPException(status_code=400, detail="bad_link")
        old, new = done
        if old and mailer is not None and old.lower() != new.lower():
            # Told to the OLD address: a stolen session cannot quietly move email sign-in.
            await mailer.send(
                user_id=session.user_id,
                kind=f"email-changed:{email_change.link_id(new + str(int(clock())))}",
                to=old,
                subject="Your DMbot email was changed",
                body=(
                    f"Your DMbot email was changed to {new}. If this wasn't you, sign in with "
                    f"Discord and sign out everywhere on your account page, then change it back: "
                    f"{account_page}"
                ),
            )
        log.info("An email change was confirmed by user %s", session.user_id)
        return {"address": new}

    @app.post("/me/handover/look")
    async def me_handover_look(signed: Signed, request: Request) -> dict[str, Any]:
        """What a hand-over link offers (#2532): `{"token"}`. Changes nothing; every link that
        opens nothing now answers `{"status": "ended"}`."""
        session, _token = signed
        if not settings.handover_email_on:  # off until the whole hand-over is live (#2532)
            raise HTTPException(status_code=404, detail="not_found")
        if handover_open_limit.take(str(session.user_id)) != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        return await handover_accept.look(
            db, session, (await small_json(request)).get("token"), now=int(clock())
        )

    @app.post("/me/handover/accept")
    async def me_handover_accept(signed: Signed, request: Request) -> dict[str, str]:
        """Accept: `{"token", "serverId"}`. Ownership moves to the signed-in DMbot account."""
        session, _token = signed
        if not settings.handover_email_on:  # off until the whole hand-over is live (#2532)
            raise HTTPException(status_code=404, detail="not_found")
        if handover_open_limit.take(str(session.user_id)) != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        body = await small_json(request)
        outcome, ref = await handover_accept.accept(
            db,
            session,
            body.get("token"),
            body.get("serverId"),
            now=int(clock()),
        )
        if outcome == "accepted" and ref is not None:
            return {"status": "accepted", "campaignRef": ref}
        if outcome == "moving":  # asked for another server; the bot moves it (#2532, slice C)
            return JSONResponse({"status": "moving"}, status_code=202)  # type: ignore[return-value]
        refusals = {
            "ended": (409, "ended"),
            "no_plan": (402, "not_on_a_paid_plan"),
            "try_it": (402, "not_on_a_paid_plan"),
            "no_slot": (402, "no_free_slot"),
            "owner": (403, "owner"),
            "bad_server": (422, "bad_server"),
        }
        status, code = refusals.get(outcome, (409, "ended"))
        raise HTTPException(status_code=status, detail=code)

    @app.post("/me/handover/decline")
    async def me_handover_decline(signed: Signed, request: Request) -> dict[str, str]:
        """No thanks: `{"token"}`."""
        session, _token = signed
        if not settings.handover_email_on:  # off until the whole hand-over is live (#2532)
            raise HTTPException(status_code=404, detail="not_found")
        if handover_open_limit.take(str(session.user_id)) != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        outcome = await handover_accept.decline(
            db,
            session,
            (await small_json(request)).get("token"),
        )
        if outcome != "declined":
            raise HTTPException(status_code=409, detail="ended")
        return {"status": "declined"}

    @app.delete("/me/email/pending", status_code=204)
    async def cancel_me_email(signed: Signed) -> Response:
        session, _token = signed
        await email_change.cancel(db, session.user_id)
        return Response(status_code=204)

    @app.post("/me/campaigns/{ref}/handover")
    async def me_campaign_handover(ref: str, signed: Signed, request: Request) -> dict[str, str]:
        """The owner offers the campaign to an email address (#2532): `{"email"}`. The answer is
        "emailed" whatever the address is; it never says whether it has an account or a plan."""
        session, _token = signed
        if not settings.handover_email_on:  # off until the accept page is live (#2532)
            raise HTTPException(status_code=404, detail="not_found")
        taken = handover_limit.take(str(session.user_id))
        if taken != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        outcome = await handover_offer.offer(
            db,
            session,
            mailer,
            ref,
            (await small_json(request)).get("email"),
            site_url=settings.site_url,
            now=int(clock()),
        )
        if outcome is None:
            raise HTTPException(status_code=404, detail="not_found")
        if outcome != "emailed":
            status = {"bad_email": 422, "too_soon": 429, "not_allowed": 409, "email_failed": 502}
            raise HTTPException(status_code=status[outcome], detail=outcome)
        return {"status": "emailed"}

    @app.delete("/me/campaigns/{ref}/handover")
    async def me_campaign_handover_withdraw(ref: str, signed: Signed) -> dict[str, str]:
        """The owner takes back the campaign's open offer (#2532)."""
        session, _token = signed
        if not settings.handover_email_on or not await handover_offer.withdraw(
            db, session, ref, now=int(clock())
        ):
            raise HTTPException(status_code=404, detail="not_found")
        return {"status": "withdrawn"}

    @app.get("/me/improvement")
    async def me_improvement(signed: Signed) -> dict[str, Any]:
        """Whether DMbot may use the signed-in person's words to improve itself (#1609)."""
        session, _token = signed
        return await read_improvement(db, session)

    @app.put("/me/improvement")
    async def set_me_improvement(signed: Signed, request: Request) -> dict[str, Any]:
        """Change it: `{"improve": true | false}`. Nothing is deleted by turning it off."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        improve = body.get("improve") if isinstance(body, dict) else None
        if not isinstance(improve, bool):
            raise HTTPException(status_code=422, detail="bad_choice")
        saved = await save_improvement(db, session, improve)
        log.info("A website improvement choice was saved")
        return saved

    @app.get("/me/characters")
    async def me_characters(signed: Signed) -> dict[str, Any]:
        """The signed-in person's own character sheets, read-only (#1164)."""
        session, _token = signed
        return {"characters": await build_characters(db, session)}

    recap_refusals = {
        "not_found": (404, "not_found"),
        "script_plan": (
            409,
            "plan",
        ),  # Make the script: the owner's plan has no story memory (#3899)
        "script_off": (409, "off"),  # Make the script: scripts are off on this server (#3899)
        "script_already": (409, "already"),  # Make the script: the session has one (#3899)
        "not_allowed": (409, "not_allowed"),
        "not_editable": (409, "not_editable"),
        "bad_text": (422, "bad_text"),
        "bad_clip": (422, "bad_clip"),  # a clip that is not audio, or cannot be made out (#2316)
        "server": (503, "server"),  # the AI did not answer (a suggestion, #3806)
        "voice_off": (
            409,
            "voice_off",
        ),  # spelling a spoken name is off (#3806)
        "not_available": (409, "not_available"),  # the Names page's search by meaning cannot run
        "fixed_lines": (422, "fixed_lines"),  # the opening or closing line was edited (#2630)
        "too_soon": (429, "too_soon"),
        "bad_id": (422, "bad_id"),  # a typed Discord id that is not a long number (#4225)
        "undone": (409, "undone"),  # Undo this upload: taken back, or changed nothing (#3879)
        "too_late": (409, "too_late"),  # Undo this upload: past its 7 days (#3879)
        "hour_full": (429, "hour_full"),  # thirty talk messages from the campaign this hour (#2545)
        "bad_answer": (422, "bad_answer"),  # PlotBot's issue answered with a word it lacks (#2122)
        "stale": (409, "stale"),  # the recap changed since its plot check (#2122) or scenes (#2577)
        "bad_present": (422, "bad_present"),  # a name that is not a character here (#2577)
        # PlotBot is still answering the last message (#2123); a recap being written or sent (#2608)
        "busy": (409, "busy"),
        "plot_open": (409, "plot_open"),  # Approve waits for PlotBot's open issues (#2122)
        "not_yet": (409, "not_yet"),  # a draft is approved unchecked only after 3 days (#2305)
        "changed": (409, "changed"),  # the draft was revised since the page showed it (#2305)
        "bad_hash": (422, "bad_hash"),
        "bad_choice": (422, "bad_choice"),
        "unavailable": (409, "unavailable"),  # the picture asked for is not there now (#3621)
        "too_big": (413, "too_big"),
        # The start-up wizard (#3955): the page words each of these
        "no_draft": (404, "no_draft"),
        "needs_name": (409, "needs_name"),
        "no_room": (402, "no_room"),  # the plan has no room for one more campaign
        "bad_document": (422, "bad_document"),
        "bad_patch": (422, "bad_patch"),
        "bad_key": (422, "bad_key"),
        "too_many": (413, "too_many"),
        # Importing older sessions (#2105)
        "not_a_dm": (403, "not_a_dm"),
        "not_on_a_paid_plan": (402, "not_on_a_paid_plan"),
        "try_it_campaign": (402, "try_it_campaign"),
        "too_many_files": (413, "too_many_files"),
        "bad_files": (422, "bad_files"),
        "bad_mapping": (422, "bad_mapping"),
        "blocked": (409, "blocked"),  # a member who said no cannot be ticked in (#3305)
        "nothing": (409, "nothing"),  # a speaker with no lines left to remove (#3305)
        "unknown_speaker": (404, "not_found"),  # a number that is nobody's in this campaign
        "not_ticked": (409, "not_ticked"),
        "stale_consent": (
            409,
            "stale_consent",
        ),  # the consent words changed (not the recap's "stale")
        "bad_date": (422, "bad_date"),
        "future_date": (422, "future_date"),  # a day that has not happened yet (#3483)
        "no_lines_kept": (422, "no_lines_kept"),
        "too_many_lines": (413, "too_many_lines"),
        "too_many_speakers": (413, "too_many_speakers"),
        "not_posted": (409, "not_posted"),  # a link needs a posted or approved recap (#2119)
        "bad_action": (422, "bad_action"),
        "not_in_plan": (409, "not_in_plan"),
        "audio_unavailable": (409, "audio_unavailable"),  # not set up here, or the month's used up
        "audio_off": (409, "audio_off"),
        "names_secret": (409, "names_secret"),  # the text names a secret (#2083)
        "needs_approval": (409, "needs_approval"),  # the text changed since it was approved
        "stopped_recording": (409, "stopped_recording"),  # a player in it is no longer recorded
        "no_tries": (409, "no_tries"),  # the recap has had all its tries (#2113)
        "needs_confirm": (409, "needs_confirm"),  # it has a recap: ask once, send `replace` (#2608)
        # Adding a recap written by someone at the table (#2609)
        "needs_rights": (409, "needs_rights"),  # the campaign's first: ask once, send `rights`
        "not_a_google_doc": (422, "not_a_google_doc"),
        "doc_not_shared": (422, "doc_not_shared"),
        "doc_too_big": (413, "doc_too_big"),
        "doc_unreachable": (422, "doc_unreachable"),
        "no_lines": (409, "no_lines"),  # the session's transcript is gone: upload one (#2608)
        "not_in_server": (403, "not_in_server"),  # an NPC page is for the server's people (#2265)
        "bad_page": (400, "bad_page"),  # a page past the end of the All names list (#2294)
        "bad_sort": (400, "bad_sort"),
        "bad_value": (400, "bad_value"),  # a shape that is wrong (a trait answer, #3946)
    }
    recap_files = audio_links.audio_files(settings.recap_audio_dir)

    @app.get("/me/questions")
    async def me_questions(signed: Signed) -> dict[str, Any]:
        """What waits for the signed-in game master, by campaign and kind (#3438). Counts only."""
        session, _token = signed
        return await read_questions(db, session, now=clock())

    @app.get("/me/questions/count")
    async def me_questions_count(signed: Signed) -> dict[str, int]:
        """Just the total across the signed-in game master's campaigns, for the account page."""
        session, _token = signed
        return await read_total(db, session, now=clock())

    @app.get("/me/recaps")
    async def me_recaps(signed: Signed) -> dict[str, Any]:
        """The signed-in DM's latest session recaps (#1382). A player sees none."""
        session, _token = signed
        return {
            "recaps": await list_recaps(db, session),
            # Per campaign: the month's count against the allowance (#1428); free access and
            # grants are not limited by the bot, whatever is shown here.
            "recapsThisMonth": await month_usage(
                db,
                session,
                now=clock(),
                recaps_allowed=settings.recaps_per_month,
                audio_allowed=settings.recap_audio_per_month,
            ),
        }

    @app.get("/me/recaps/{ref}")
    async def me_recap(ref: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await read_recap(db, session, ref)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.put("/me/recaps/{ref}/beats/{n}/present")
    async def me_recap_beat_present(
        ref: str, n: int, signed: Signed, request: Request
    ) -> dict[str, Any]:
        """Save who was in scene `n` (#2577): `{"present": [names]}`, the whole new list. The DM's
        alone; the recap's text is not changed (the list is kept on the scene)."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        present = body.get("present") if isinstance(body, dict) else None
        try:
            return await set_beat_present(db, session, ref, n, present)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.put("/me/recaps/{ref}")
    async def me_recap_edit(ref: str, signed: Signed, request: Request) -> Any:
        """Save the DM's edit of the text and the housekeeping (never logged)."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        summary = body.get("summary") if isinstance(body, dict) else None
        bullets = body.get("housekeeping") if isinstance(body, dict) else None
        if not isinstance(summary, str) or not (
            isinstance(bullets, list) and all(isinstance(b, str) for b in bullets)
        ):
            raise HTTPException(status_code=422, detail="bad_text")
        try:
            return await edit_recap(db, session, ref, summary=summary, housekeeping=bullets)
        except RecapError as err:
            if err.problems is not None:  # the cues are wrong: say where, and save nothing
                return JSONResponse(
                    {"error": "cue_problems", "cue_problems": err.problems}, status_code=422
                )
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # What the DM types on the recap page (#2113): queued for the bot to sort (no AI key here),
    # polled by the page. The words are never logged.
    instructions_limit = RateLimit(60, count=12)
    RESTORE_READ_S = 120  # the most a file may take to arrive (a phone on a poor line, 25 MB)
    restore_reading = asyncio.Semaphore(2)  # files being read and checked at once (#2745)
    restore_part_limit = RateLimit(3600, count=120)  # up to 24 files a copy, a few copies an hour
    restore_limit = RateLimit(3600, count=10)  # copies loaded on the page: big, so few (#2745)
    upload_limit = RateLimit(60, count=6)  # recaps written by the table, added on the page (#2609)
    name_answer_limit = RateLimit(60, count=60)  # a page of names answered one after another
    request_status = STATUS
    voice_types = voice.TYPES
    voice_max = voice.MAX_CLIP_BYTES

    async def bounded_json(request: Request, limit: int = 8 * 1024) -> Any:
        """A small JSON body, read with a running cap (a declared length is not trusted)."""
        length = request.headers.get("content-length", "")
        if length.isdecimal() and int(length) > limit:
            raise HTTPException(status_code=413, detail="too_big")
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > limit:
                raise HTTPException(status_code=413, detail="too_big")
        try:
            return json.loads(bytes(data))
        except ValueError:
            return None

    @app.post("/me/recaps/{ref}/instructions", status_code=202)
    async def me_recap_instructions(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        session, _token = signed
        if instructions_limit.take(f"instructions:{session.user_id}") != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        body = await bounded_json(request)
        try:
            return await send_instructions(
                db, session, ref, body.get("text") if isinstance(body, dict) else None
            )
        except RecapError as err:
            status, detail = request_status.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/recaps/{ref}/instructions/{request_id}")
    async def me_recap_instructions_state(
        ref: str, request_id: str, signed: Signed
    ) -> dict[str, Any]:
        session, _token = signed
        try:
            return await read_instructions(db, session, ref, request_id)
        except RecapError as err:
            status, detail = request_status.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # A short spoken note (#2113): the clip is held in memory and in the request row only until the
    # bot has written it down. The web side has no speech key either.
    voice_limit = RateLimit(60, count=6)

    @app.post("/me/recaps/{ref}/voice", status_code=202)
    async def me_recap_voice(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        session, _token = signed
        if voice_limit.take(f"voice:{session.user_id}") != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        kind = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if kind not in voice_types:
            raise HTTPException(status_code=415, detail="bad_type")
        length = request.headers.get("content-length", "")
        if length.isdecimal() and int(length) > voice_max:
            raise HTTPException(status_code=413, detail="too_big")
        data = bytearray()
        async for chunk in request.stream():  # a running cap: a declared length is not trusted
            data += chunk
            if len(data) > voice_max:
                raise HTTPException(status_code=413, detail="too_big")
        try:
            return await send_voice(
                db, session, ref, bytes(data), kind, outside=settings.outside_engine
            )
        except RecapError as err:
            status, detail = request_status.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/recaps/{ref}/voice/{request_id}")
    async def me_recap_voice_state(ref: str, request_id: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await read_voice(db, session, ref, request_id)
        except RecapError as err:
            status, detail = request_status.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/recaps/{ref}/rewrite")
    async def me_recap_rewrite(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        session, _token = signed
        if instructions_limit.take(f"rewrite:{session.user_id}") != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        body = await bounded_json(request)
        try:
            return await rewrite(db, session, ref, body)
        except RecapError as err:
            status, detail = request_status.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # The campaign's recaps with names waiting, for the Questions page (#3438): ids and counts only.
    @app.get("/me/campaigns/{ref}/names-to-check")
    async def me_campaign_name_checks(ref: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await read_campaign_checks(db, session, ref)
        except RecapError as err:
            status, detail = request_status.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # Names that look alike (#5259): the groups, for the DM, as Discord's 🔗 Look-alikes lists them.
    @app.get("/me/campaigns/{ref}/look-alikes")
    async def me_campaign_look_alikes(ref: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await look_alike_pages.read_groups(db, session, ref)
        except RecapError as err:
            status, detail = request_status.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # "Names that look alike": merge a group, say it is not the same, or take a merge back (#5259).
    @app.post("/me/campaigns/{ref}/look-alikes/merge", status_code=202)
    async def me_campaign_look_alike_merge(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        session, _token = signed
        try:
            body = await request.json()
            return {"answer": await look_alike_pages.queue_merge(db, session, ref, body)}
        except ValueError:
            raise HTTPException(status_code=400, detail="bad_action") from None
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/look-alikes/apart", status_code=202)
    async def me_campaign_look_alike_apart(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        session, _token = signed
        try:
            body = await request.json()
            return {"answer": await look_alike_pages.queue_apart(db, session, ref, body)}
        except ValueError:
            raise HTTPException(status_code=400, detail="bad_action") from None
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/look-alikes/{batch}/undo", status_code=202)
    async def me_campaign_look_alike_undo(ref: str, batch: str, signed: Signed) -> dict[str, str]:
        session, _token = signed
        try:
            return {"answer": await look_alike_pages.queue_undo(db, session, ref, batch)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # The words DMbot stopped asking about, for the DM to lift (#3577): the words, Never or Not
    # now.
    @app.get("/me/campaigns/{ref}/kind-offers")
    async def me_campaign_kind_offers(ref: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await read_kind_offers(db, session, ref)
        except RecapError as err:
            status, detail = request_status.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # The new spellings of a place waiting for the DM's yes or no (#3533): ids, the place, the
    # spelling.
    @app.get("/me/campaigns/{ref}/place-spellings")
    async def me_campaign_place_spellings(ref: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await read_place_spellings(db, session, ref)
        except RecapError as err:
            status, detail = request_status.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # Who holds and who was told each secret other name, for "Tell a character" (#3542).
    @app.get("/me/campaigns/{ref}/told-panel")
    async def me_campaign_told_panel(ref: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await read_told_panel(db, session, ref)
        except RecapError as err:
            status, detail = request_status.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # The recap's names to check, answered on its page (#2113): the list, and one answer at a time,
    # queued for the bot to apply like Discord's name check. The DM's words are never logged.
    @app.get("/me/recaps/{ref}/names-to-check")
    async def me_recap_name_checks(ref: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await read_checks(db, session, ref, outside_engine=settings.outside_engine)
        except RecapError as err:
            status, detail = request_status.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # One name to check on its own page (#3602, slice 3, #3604): its card and DMbot's ranked
    # answers, each a ready answer for the POST below. The DM's alone, like the list.
    @app.get("/me/recaps/{ref}/names-to-check/{entity_id}")
    async def me_recap_name_check(ref: str, entity_id: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await read_one_name_check(
                db,
                session,
                ref,
                entity_id,
                outside_engine=settings.outside_engine,
                card_summary=settings.card_summary_on,
            )
        except RecapError as err:
            status, detail = request_status.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/recaps/{ref}/names-to-check/{entity_id}", status_code=202)
    async def me_recap_name_answer(
        ref: str, entity_id: str, signed: Signed, request: Request
    ) -> dict[str, Any]:
        session, _token = signed
        if name_answer_limit.take(f"name-answer:{session.user_id}") != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        body = await bounded_json(request)
        try:
            return await answer_name_check(db, session, ref, entity_id, body)
        except RecapError as err:
            status, detail = request_status.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # The bot's word on the last answer to one name (#3406): the page follows a split or a group
    # with it, and reads "not found" as done. The DM's alone, like the list.
    @app.get("/me/recaps/{ref}/names-to-check/{entity_id}/answer")
    async def me_recap_name_answer_read(ref: str, entity_id: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await read_name_answer(db, session, ref, entity_id)
        except RecapError as err:
            status, detail = request_status.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # What the name pass fixed in the recap's session (#2684): the DM's alone. The spellings as
    # heard are transcript words and are never logged.
    @app.get("/me/recaps/{ref}/names-fixed")
    async def me_recap_names_fixed(ref: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await read_names_fixed(db, session, ref)
        except RecapError as err:
            status, detail = request_status.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/recaps/{ref}/names-fixed/{fix_id}/undo", status_code=202)
    async def me_recap_names_fixed_undo(ref: str, fix_id: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        if name_answer_limit.take(f"name-answer:{session.user_id}") != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        try:
            answer, poll = await queue_names_fixed_undo_polled(db, session, ref, fix_id)
            return {"answer": answer, "poll": poll}
        except RecapError as err:
            status, detail = request_status.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/recaps/{ref}/audio")
    async def me_recap_audio(ref: str, signed: Signed) -> dict[str, Any]:
        """Short-lived links to this recap's narration and music (#1418). Only for a DM of the
        campaign (the same rule as reading the recap), and only while the audio was made from the
        recap's text as it is now."""
        session, _token = signed
        try:
            recap = await read_recap(db, session, ref)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        if not recap["audio"]["current"]:
            return {"links": {}}
        return {"links": audio_links.links(recap_files, settings.secret_key, settings.api_url, ref)}

    @app.get("/me/recaps/{ref}/audio/remake")
    async def me_recap_audio_remake(ref: str, signed: Signed) -> dict[str, Any]:
        """What "Make it again" would do for this recap now (#2630): only the voice (`how: "voice"`,
        the changed paragraphs of `total`), everything again (`how: "all"` and `why`), nothing
        (`same`) or a first making (`new`). A DM of the campaign only, like reading the recap."""
        session, _token = signed
        try:
            recap = await read_recap(db, session, ref)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return audio_links.remake(
            recap_files,
            ref,
            recap,
            voice_tags=settings.recap_voice_tags,
            calendar=await recap_calendar(db, session, ref),
        )

    @app.post("/me/recaps/{ref}/audio/again")
    async def me_recap_audio_again(ref: str, signed: Signed) -> dict[str, Any]:
        """ "Make the audio again": at most once in 10 minutes for a recap, the database's rule."""
        session, _token = signed
        if not settings.recaps_on:  # DMBOT_RECAPS is off: nothing would make it
            raise HTTPException(status_code=409, detail="audio_off")
        try:
            facts = await read_choices(
                db, session, ref.rsplit(".", 1)[0], now=int(clock()),
                enforce_plans=settings.enforce_plans,
            )  # fmt: skip
            return await audio_again(db, session, ref, audio_in_plan=bool(facts["canAudio"]))
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/past-sessions")
    async def me_past_sessions(ref: str, signed: Signed) -> dict[str, Any]:
        """A campaign's past sessions with what each one's recap is (#2610), for its DMs: newest
        first, each with the `ref` that "make it again" takes. A player gets `not_allowed`."""
        session, _token = signed
        try:
            return await past_sessions.read_past_sessions(db, session, ref)
        except RecapError as err:
            if err.code == "not_allowed":
                raise HTTPException(status_code=403, detail="not_allowed") from None
            raise HTTPException(status_code=404, detail="not_found") from None

    @app.get("/me/campaigns/{ref}/session-notes")
    async def me_session_notes(ref: str, signed: Signed) -> dict[str, Any]:
        """Which sessions of a campaign have session notes (#3027), for its DMs alone: newest
        first, each with its number and how many beats. A player gets `not_allowed`."""
        session, _token = signed
        try:
            return await session_notes.read_notes_list(db, session, ref)
        except RecapError as err:
            if err.code == "not_allowed":
                raise HTTPException(status_code=403, detail="not_allowed") from None
            raise HTTPException(status_code=404, detail="not_found") from None

    @app.get("/me/campaigns/{ref}/session-notes/{at}")
    async def me_session_notes_of(ref: str, at: int, signed: Signed) -> dict[str, Any]:
        """One session's notes (#3027): its numbered beats, in words only. DM only; a session
        with no notes is a 404."""
        session, _token = signed
        try:
            return await session_notes.read_notes(db, session, ref, at)
        except RecapError as err:
            if err.code == "not_allowed":
                raise HTTPException(status_code=403, detail="not_allowed") from None
            raise HTTPException(status_code=404, detail="not_found") from None

    @app.get("/me/campaigns/{ref}/sessions/{at}/report")
    async def me_session_report(ref: str, at: str, signed: Signed) -> dict[str, Any]:
        """One session's after-session report (#2661): the minor contradictions and what the party
        has wrong, sorted, with the DM's answers. DM only: a player, a peek or another campaign's
        DM gets 403 `not_allowed`; a time that is not a time, or a campaign that is not there, 404.
        Nothing here is ever in a players' view."""
        session, _token = signed
        when = int(at) if re.fullmatch(r"[0-9]{1,11}", at) else 0  # (0 is refused)
        try:
            return await report.read_report(db, session, ref, when)
        except RecapError as err:
            if err.code == "not_allowed":
                raise HTTPException(status_code=403, detail="not_allowed") from None
            raise HTTPException(status_code=404, detail="not_found") from None

    @app.post("/me/campaigns/{ref}/sessions/{at}/report")
    async def me_session_report_answer(
        ref: str, at: str, signed: Signed, request: Request
    ) -> dict[str, Any]:
        """The DM's answer to one item of a session's report (#2661): `{id, action}` with action
        `intended`, `not_a_problem`, `remind`, `fix` or `undo`. Written at once (it records a
        decision and changes nothing in the story), answered `{answer}`. 409 `gone` when the item is
        no longer in that session's report or already has an answer; 403 for anyone but the
        campaign's DM."""
        session, _token = signed
        when = int(at) if re.fullmatch(r"[0-9]{1,11}", at) else 0  # (0 is refused)
        body = await bounded_json(request)
        try:
            return await report.answer_item(db, session, ref, when, body)
        except RecapError as err:
            if err.code == "not_allowed":
                raise HTTPException(status_code=403, detail="not_allowed") from None
            if err.code == "gone":
                raise HTTPException(status_code=409, detail="gone") from None
            if err.code == "bad_action":
                raise HTTPException(status_code=400, detail="bad_action") from None
            raise HTTPException(status_code=404, detail="not_found") from None

    @app.post("/me/campaigns/{ref}/sessions/{at}/report/make", status_code=202)
    async def me_session_report_make(ref: str, at: str, signed: Signed) -> dict[str, Any]:
        """Make the session's report, or make it again (#2661): queued for the bot, answered with
        the report as it now stands (`making`, with its progress). DM only: 403 `not_allowed`; 404
        for a session that is not the campaign's; 429 `too_soon` past five a campaign an hour. A
        report being made right now is not queued again: the same report comes back. 404 while
        DMBOT_WEB_REPORT_MAKE is off (the bot step that takes the request is #2805)."""
        session, _token = signed
        if not settings.report_make_on:
            raise HTTPException(status_code=404, detail="not_found")
        when = int(at) if re.fullmatch(r"[0-9]{1,11}", at) else 0  # (0 is refused)
        try:
            return await report.make_again(db, session, ref, when)
        except RecapError as err:
            if err.code == "not_allowed":
                raise HTTPException(status_code=403, detail="not_allowed") from None
            if err.code == "too_soon":
                raise HTTPException(status_code=429, detail="too_soon") from None
            raise HTTPException(status_code=404, detail="not_found") from None

    lore_refusals = {
        "not_allowed": (403, "not_allowed"),
        "needs_confirm": (409, "needs_confirm"),
        "busy": (409, "busy"),
        "too_soon": (429, "too_soon"),
        "bad_text": (422, "bad_text"),
        "too_long": (422, "too_long"),
        "bad_speaker": (422, "bad_speaker"),
    }

    @app.post("/me/campaigns/{ref}/lore", status_code=202)
    async def me_lore_add(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        """Upload campaign lore (#3022): `{"source": "paste"|"file"|"link", "text"|"link": ...,
        "choice": "world"|"spoilers"|"smart", "speaker": <character id or "">, "rights": true}`,
        queued for the bot, answered with its progress. DM only (403); 409 `needs_confirm` until
        `rights` is true, 409 `busy` while one is open, 429 `too_soon` past five an hour, 422 for
        words the door refuses. 404 while DMBOT_WEB_LORE is off."""
        session, _token = signed
        if not settings.lore_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            body = await bounded_json(
                request, 1_200_000
            )  # 262,144 characters at up to 4 bytes each
            return await lore.add(db, session, ref, body)
        except RecapError as err:
            status, detail = lore_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/lore")
    async def me_lore_latest(ref: str, signed: Signed) -> dict[str, Any]:
        """The newest upload of the last day, or `{"upload": null}`. DM only."""
        session, _token = signed
        if not settings.lore_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await lore.read(db, session, ref, None)
        except RecapError as err:
            status, detail = lore_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/lore/{upload}")
    async def me_lore_read(ref: str, upload: str, signed: Signed) -> dict[str, Any]:
        """One upload's progress: stage, counts, times; never its words. DM only; 404 if gone."""
        session, _token = signed
        if not settings.lore_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await lore.read(db, session, ref, upload)
        except RecapError as err:
            status, detail = lore_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # The small, fast counts read of a running upload or import (#3534 part 3): the page asks it
    # twice a second while a job runs and the tab is visible; it adds no words and does one keyed
    # read. Its own, looser limit, counted by account.
    counts_limit = RateLimit(60, count=240)

    @app.get("/me/campaigns/{ref}/wait-counts")
    async def me_wait_counts(
        ref: str, signed: Signed, kind: str = "", id: str = ""
    ) -> dict[str, Any]:
        """A running upload's (`kind=lore`) or import's (`kind=import`) stage and counts, for a DM
        of the campaign only: `404 not_found` for anyone else, a job that is not there or a bad
        id. Counts and times only."""
        session, _token = signed
        verdict = counts_limit.take(f"user-{session.user_id}")
        if verdict != "ok":
            raise HTTPException(
                status_code=429 if verdict == "wait" else 503,
                detail="slow_down" if verdict == "wait" else "busy",
                headers={"Retry-After": "5"},
            )
        try:
            return await wait_counts.read(db, session, ref, kind, id)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    house_file_refusals = {
        "not_allowed": (403, "not_allowed"),
        "busy": (409, "busy"),
        "too_soon": (429, "too_soon"),
        "bad_text": (422, "bad_text"),
        "too_long": (422, "too_long"),
    }

    @app.post("/me/campaigns/{ref}/house-file", status_code=202)
    async def me_house_file_add(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        """A request about the campaign's house-rules file (#2985): `{"action": "link"|"unlink"|
        "check"|"upload", "link": <https address>, "text": <the file's words>}`, queued for the
        bot, answered with the file's state and the request's progress. DM only (403); 409 `busy`
        while one is open, 429 `too_soon` past ten an hour, 422 for words the door refuses. 404
        while DMBOT_WEB_HOUSE_FILE is off."""
        session, _token = signed
        if not settings.house_file_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            body = await bounded_json(request, 900_000)  # 200,000 characters at up to 4 bytes each
            return await house_file.add(db, session, ref, body)
        except RecapError as err:
            status, detail = house_file_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/house-file")
    async def me_house_file_latest(ref: str, signed: Signed) -> dict[str, Any]:
        """Whether a file is connected, the site it is on and the newest request of the last day.
        Never the address. DM only."""
        session, _token = signed
        if not settings.house_file_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await house_file.read(db, session, ref, None)
        except RecapError as err:
            status, detail = house_file_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/house-file/{request_id}")
    async def me_house_file_read(ref: str, request_id: str, signed: Signed) -> dict[str, Any]:
        """One request's progress: stage, counts, times; never its words. DM only; 404 if gone."""
        session, _token = signed
        if not settings.house_file_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await house_file.read(db, session, ref, request_id)
        except RecapError as err:
            status, detail = house_file_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    style_refusals = {
        "not_allowed": (403, "not_allowed"),
        "bad_action": (400, "bad_action"),
        "bad_arg": (422, "bad_arg"),
        "too_long": (422, "too_long"),
        "too_soon": (429, "too_soon"),
        "full": (409, "full"),
        "empty": (422, "empty"),  # a blank must-have line (#3328)
        "too_many": (422, "too_many"),  # more than 40 must-have lines
    }

    house_rule_edit_refusals = {
        "not_allowed": (403, "not_allowed"),
        "bad_action": (400, "bad_action"),
        "bad_arg": (422, "bad_arg"),
        "empty": (422, "empty"),
        "too_long": (422, "too_long"),
        "too_soon": (429, "too_soon"),
    }

    @app.get("/me/campaigns/{ref}/house-rules/actions")
    async def me_house_rule_can_edit(ref: str, signed: Signed) -> dict[str, Any]:
        """Whether this person may change the campaign's house rules here: `{"canEdit": true}` for
        a DM, 403 for anyone else, so the page draws no editor for a player (#3775)."""
        session, _token = signed
        if not settings.house_rule_edit_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await house_rule_edit.can_edit(db, session, ref)
        except RecapError as err:
            status, detail = house_rule_edit_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/house-rules/actions", status_code=202)
    async def me_house_rule_change(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        """Queue one change to the campaign's own house rules for the bot (#3775): `{"action":
        "add" | "edit" | "remove", "number", "version", "rule", "instead"}` (`number` and
        `version` are the rule the page showed, for edit and remove). Answers `{"id": ...}`; poll
        `GET .../house-rules/actions/{id}`. DM only (403). 404 while DMBOT_WEB_HOUSE_RULE_EDIT is
        off."""
        session, _token = signed
        if not settings.house_rule_edit_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            body = await bounded_json(request, 16 * 1024)  # two 500-character boxes, all escaped
            return await house_rule_edit.add(db, session, ref, body)
        except RecapError as err:
            status, detail = house_rule_edit_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/house-rules/actions/{action_id}")
    async def me_house_rule_action(ref: str, action_id: str, signed: Signed) -> dict[str, Any]:
        """Where one queued house rule change stands: stage, times, the rule's number once it is
        saved, then the clash numbers; never its words. DM only."""
        session, _token = signed
        if not settings.house_rule_edit_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await house_rule_edit.action(db, session, ref, action_id)
        except RecapError as err:
            status, detail = house_rule_edit_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/recap-style")
    async def me_recap_style(ref: str, signed: Signed) -> dict[str, Any]:
        """The campaign's recap style: the DM's example recaps and standing notes, and whether
        DMbot's own examples are in use (#2985). DM only (403). 404 while DMBOT_WEB_RECAP_STYLE
        is off."""
        session, _token = signed
        if not settings.recap_style_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await recap_style.read(db, session, ref)
        except RecapError as err:
            status, detail = style_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/recap-style", status_code=202)
    async def me_recap_style_change(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        """Queue one change to the recap style for the bot: `{"action": "add_example" |
        "remove_example" | "use_defaults" | "add_note" | "remove_note", "arg": words or an id}`.
        Answers `{"id": ...}`; poll `GET …/recap-style/{id}`. DM only."""
        session, _token = signed
        if not settings.recap_style_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            body = await bounded_json(
                request, 128 * 1024
            )  # 8,000 characters, all escaped, with room
            return await recap_style.add(db, session, ref, body)
        except RecapError as err:
            status, detail = style_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.put("/me/campaigns/{ref}/recap-style/must-haves", status_code=202)
    async def me_recap_musts_save(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        """Save the campaign's whole must-have list (#3328): `{"lines": [text, ...]}`. Answers
        `{"id": ...}`; poll `GET …/recap-style/{id}`. An empty list or the defaults word for word
        brings the defaults back. 422 `empty`, `too_long`, `too_many`, `bad_arg`. DM only."""
        session, _token = signed
        if not settings.recap_style_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            body = await bounded_json(request, 256 * 1024)  # 40 lines of 300, all escaped
            return await recap_style.save_musts(db, session, ref, body)
        except RecapError as err:
            status, detail = style_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.delete("/me/campaigns/{ref}/recap-style/must-haves", status_code=202)
    async def me_recap_musts_defaults(ref: str, signed: Signed) -> dict[str, Any]:
        """Back to DMbot's own must-haves (#3328); answers `{"id": ...}` like a save. DM only."""
        session, _token = signed
        if not settings.recap_style_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await recap_style.use_musts_defaults(db, session, ref)
        except RecapError as err:
            status, detail = style_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/recap-style/{action_id}")
    async def me_recap_style_action(ref: str, action_id: str, signed: Signed) -> dict[str, Any]:
        """Where one queued change stands: its state, error word and times; never its words."""
        session, _token = signed
        if not settings.recap_style_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await recap_style.action(db, session, ref, action_id)
        except RecapError as err:
            status, detail = style_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/recaps/{ref}/again")
    async def me_recap_again(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        """Make the recap of a session, or make it again (#2608): `{"replace": true}` once the DM
        has said yes to "This session already has a recap. Make a new one?". `ref` may be a
        session that has no recap yet. 409 `needs_confirm`, `busy` or `no_lines`; the recap comes
        back as in `GET /me/recaps/{ref}`, queued."""
        session, _token = signed
        if not settings.recaps_on:
            raise HTTPException(status_code=409, detail="not_allowed")
        empty = False
        try:
            body = await request.json()
        except ValueError:
            body, empty = None, True
        if not empty and not isinstance(body, dict):
            raise HTTPException(status_code=422, detail="bad_action")  # (a retry spends a try)
        if empty:
            # No body is the page's "Try again (N left)" (the generic decision route's `again`):
            # retry the failed or finished draft in place. This path was shadowing it since #2608,
            # so the retry came back 409 and the page said "Something went wrong" (#3387).
            try:
                return await decide(
                    db, session, ref, "again",
                    plot_gate=settings.plot_check_on, outside_engine=settings.outside_engine,
                )  # fmt: skip
            except RecapError as err:
                status, detail = recap_refusals.get(err.code, (404, "not_found"))
                raise HTTPException(status_code=status, detail=detail) from None
        replace = body.get("replace", False)
        if not isinstance(replace, bool):
            raise HTTPException(status_code=422, detail="bad_action")
        try:
            return await redo_recap(db, session, ref, replace=replace)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/recaps/upload")
    async def me_recap_upload(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        """Add a recap written by someone at the table as a session's recap (#2609). Body:
        `{"session": <Unix seconds the session began>, "writtenBy": "Mira", "text": "..."}` or
        `"link": "<a shared Google Doc>"` in place of `text`; optional `"title"`; `"replace": true`
        once the DM said yes to replacing the session's recap (the old one is kept as an earlier
        version); `"rights": true` once for the campaign ("written by someone at your table, and
        you have their OK to use it"). A `.txt` or `.md` file is read by the page and sent as
        `text`. 409 `needs_rights`, `needs_confirm`, `busy`; 422 `bad_text`; 413 `too_big`. The
        recap comes back as in `GET /me/recaps/{ref}`, with `writtenBy` set."""
        session, _token = signed
        if upload_limit.take(f"recap-upload:{session.user_id}") != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        body = await bounded_json(request, UPLOAD_BODY_MAX)
        try:
            return await upload_recap(db, session, ref, body, read_link=import_link.read_doc)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/recaps/{ref}/plot")
    async def me_recap_plot(ref: str, signed: Signed) -> Any:
        """PlotBot's check of this recap (#2122): its issues and the DM's answers, the accepted
        versions, and whether Approve must wait. DMs only; anyone else gets `not_found`."""
        session, _token = signed
        try:
            return await read_plot(db, session, ref, on=settings.plot_check_on)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/recaps/{ref}/plot/{issue}/answer")
    async def me_recap_plot_answer(ref: str, issue: str, signed: Signed, request: Request) -> Any:
        """The DM's answer to one issue: `{"kind": "fix" | "changed" | "fine" | "leave",
        "note"?: text}`. The updated issue. 409 `stale` when the text changed since the check."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        kind = body.get("kind") if isinstance(body, dict) else None
        note = body.get("note", "") if isinstance(body, dict) else ""
        if not isinstance(kind, str) or not isinstance(note, str):
            raise HTTPException(status_code=422, detail="bad_answer")
        try:
            return await answer_issue(db, session, ref, issue, kind, note)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/recaps/{ref}/plot/{issue}/chat")
    async def me_recap_plot_chat_send(
        ref: str, issue: str, signed: Signed, request: Request
    ) -> Any:
        """The DM's message about one issue: `{"text"}`. Queued for PlotBot; poll the GET below.
        The words are the DM's own: never logged, never in a transcript or on a public link."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        text = body.get("text") if isinstance(body, dict) else None
        if not isinstance(text, str):
            raise HTTPException(status_code=422, detail="bad_text")
        if not settings.plot_check_on:  # nothing would answer: the page says PlotBot is not on
            raise HTTPException(status_code=409, detail="not_allowed")
        try:
            return await send_chat(db, session, ref, issue, text)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/recaps/{ref}/plot/{issue}/chat")
    async def me_recap_plot_chat_read(ref: str, issue: str, signed: Signed) -> Any:
        """The DM's own talk about one issue, with PlotBot's proposals and where each stands."""
        session, _token = signed
        try:
            return await read_chat(db, session, ref, issue)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/recaps/{ref}/plot/{issue}/proposals/{proposal}")
    async def me_recap_plot_proposal(
        ref: str, issue: str, proposal: str, signed: Signed, request: Request
    ) -> Any:
        """Save or Not that: `{"action": "save" | "decline"}`. Nothing is saved without Save."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        action = body.get("action") if isinstance(body, dict) else None
        if not isinstance(action, str):
            raise HTTPException(status_code=422, detail="bad_answer")
        try:
            return await answer_proposal(db, session, ref, issue, proposal, action)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/recaps/{ref}/approve")
    async def me_recap_approve(ref: str, signed: Signed, request: Request) -> Any:
        """✅ Approve the text and pick what to make (#2083): `{"choice": "voice" | "music" |
        "both" | "text"}`. Wrong cues refuse it (422 with `cue_problems`); an audio choice
        needs the campaign owner's plan to include it."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        choice = body.get("choice") if isinstance(body, dict) else None
        post = body.get("post", False) if isinstance(body, dict) else False
        if not isinstance(choice, str) or not isinstance(post, bool):
            raise HTTPException(status_code=422, detail="bad_choice")
        try:
            facts = await read_choices(
                db, session, ref.rsplit(".", 1)[0], now=int(clock()),
                enforce_plans=settings.enforce_plans,
                audio_on=settings.recap_audio_on,
                audio_allowed=settings.recap_audio_per_month,
            )  # fmt: skip
            return await approve_recap(
                db,
                session,
                ref,
                choice,
                audio_in_plan=bool(facts["canAudio"]),
                audio_unavailable=str(facts["audioUnavailable"]),
                post=post,
                outside_engine=settings.outside_engine,
                plot_gate=settings.plot_check_on,  # (checked inside the approval's own lock)
            )
        except RecapError as err:
            if err.problems is not None:
                return JSONResponse(
                    {"error": "cue_problems", "cue_problems": err.problems}, status_code=422
                )
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/recaps/{ref}/approve-unchecked")
    async def me_recap_approve_unchecked(ref: str, signed: Signed, request: Request) -> Any:
        """Approve, as it is, a draft that waited 3 days for its last check (#2305):
        `{"textHash": <the recap's textHash the page showed>}`. The database's door holds it to a
        DM of the campaign, to the 3 days (409 `not_yet` before) and to that text (409 `changed`
        if the draft was revised since); the bot's worker then finishes the recap. A non-DM gets
        `not_found`. A second press answers the same and changes nothing."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        expected = body.get("textHash") if isinstance(body, dict) else None
        try:
            return await approve_unchecked(db, session, ref, expected)  # type: ignore[arg-type]
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # The public, read-only link of a posted recap (#2118): no sign-in, the token is the key.
    # Per address, because anyone can call it; the same answer for every way it can fail.
    # The page itself is strict; the audio has its own, looser one (a player asks for a file in
    # several ranges). Behind a proxy, settings.client_ip_header must be set or every visitor shares
    # one address.
    shared_limit = RateLimit(60, count=30)
    shared_audio_limit = RateLimit(60, count=240)

    def shared_gate(request: Request, limit: RateLimit = shared_limit) -> None:
        verdict = limit.take(limit_key(client_address(request)))
        if verdict != "ok":
            raise HTTPException(
                status_code=429 if verdict == "wait" else 503,
                detail="slow_down" if verdict == "wait" else "busy",
                headers={"Retry-After": "60"},
            )

    @app.get("/recaps/{token}")
    async def shared_recap(token: str, request: Request) -> JSONResponse:
        shared_gate(request)
        found = await shared_recaps.read_shared(db, recap_files, token, settings.api_url)
        if found is None:
            raise HTTPException(status_code=404, detail="not_found")
        return JSONResponse(
            found, headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"}
        )

    @app.get("/recaps/{token}/audio/{kind}")
    async def shared_recap_audio(token: str, kind: str, request: Request) -> FileResponse:
        shared_gate(request, shared_audio_limit)
        path = await shared_recaps.audio_for(db, recap_files, token, kind)
        if path is None:
            raise HTTPException(status_code=404, detail="not_found")
        return FileResponse(
            path,
            media_type="audio/mpeg",
            headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"},
        )

    # The link of a kept picture (#3274): no sign-in for a public one, the code is the key. Per
    # address. The limit is looser than the recap link's (120 a minute, not 30) because a gallery
    # page loads up to 24 previews through it. Whatever it answers, the code is never
    # logged and never sent on to the bucket's address as a referrer.
    picture_limit = RateLimit(60, count=120)

    def picture_signer() -> Callable[[str], str] | None:
        if not (
            settings.pictures_r2_account
            and settings.pictures_r2_bucket
            and settings.pictures_r2_key
            and settings.pictures_r2_secret
        ):
            return None
        return lambda key: pictures.presign_get(
            account=settings.pictures_r2_account,
            bucket=settings.pictures_r2_bucket,
            key=key,
            access_key=settings.pictures_r2_key,
            secret_key=settings.pictures_r2_secret,
            now=datetime.fromtimestamp(clock(), UTC),
        )

    async def picture_link(code: str, request: Request, preview: bool) -> Response:
        shared_gate(request, picture_limit)
        viewer: Session | None = None
        token = request.cookies.get(session_cookie)
        if token:
            viewer = await sessions.find(db, token, now=clock())
        link = await pictures.resolve_link(db, code, viewer, sign=picture_signer(), preview=preview)
        headers = {
            "Cache-Control": "no-store",
            "X-Robots-Tag": "noindex, nofollow",
            "Referrer-Policy": "no-referrer",
        }
        if link is None:
            raise HTTPException(status_code=404, detail="not_found", headers=headers)
        if link.kind == "redirect":
            return RedirectResponse(link.url, status_code=302, headers=headers)
        status = {"private": 403, "removed": 410, "not_open": 503}[link.kind]
        return HTMLResponse(
            "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
            f"<title>Picture</title><p style='font:16px system-ui;padding:2rem'>{link.words}</p>",
            status_code=status,
            headers=headers,
        )

    @app.get("/pictures/{code}")
    async def picture_open(code: str, request: Request) -> Response:
        return await picture_link(code, request, preview=False)

    @app.get("/pictures/{code}/preview")
    async def picture_preview(code: str, request: Request) -> Response:
        return await picture_link(code, request, preview=True)

    @app.post("/me/campaigns/{ref}/pictures/{code}")
    async def me_picture_act(ref: str, code: str, signed: Signed, request: Request) -> JSONResponse:
        """Make a picture private or public, mark it permanent or not, or delete it (#3274):
        `{"action": "private" | "public" | "permanent" | "unpermanent" | "delete"}`. The change is
        queued for the bot, which applies it with its locks and limits; this waits a few seconds for
        its answer. 200 `done`, 202 `waiting` with an `id` to follow at `.../pictures/actions/{id}`
        (it will happen), 409 with the reason and the words
        for a refusal. The poster or a game master; a game master only for permanent."""
        who, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        action = body.get("action") if isinstance(body, dict) else None
        if not isinstance(action, str) or action not in pictures.ACTIONS:
            raise HTTPException(status_code=400, detail="bad_action")
        try:
            got = await pictures.act_on_picture(db, who, ref, code, action)
        except pictures.PictureRefused as err:
            status = {"not_found": 404, "not_allowed": 403, "too_soon": 429, "bad_action": 400}.get(
                err.code, 409
            )
            return JSONResponse({"detail": err.code, "note": err.words}, status_code=status)
        except RecapError as err:
            if err.code == "not_allowed":
                raise HTTPException(status_code=403, detail="not_allowed") from None
            raise HTTPException(status_code=404, detail="not_found") from None
        return JSONResponse(got, status_code=200 if got["state"] == "done" else 202)

    @app.get("/me/campaigns/{ref}/pictures/actions/{action_id}")
    async def me_picture_action(ref: str, action_id: str, signed: Signed) -> dict[str, Any]:
        """How a picture choice is going, for the page that clicked it (#3355, route 6): the stage,
        when it was asked and last moved, the server's clock and whether it has stalled."""
        who, _token = signed
        try:
            return await pictures.read_action(db, who, ref, action_id)
        except RecapError:
            raise HTTPException(status_code=404, detail="not_found") from None

    @app.get("/me/campaigns/{ref}/pictures")
    async def me_pictures(
        ref: str,
        signed: Signed,
        session: str = "",
        poster: str = "",
        q: str = "",
        before: str = "0",
    ) -> dict[str, Any]:
        """A campaign's kept pictures for the gallery (#3274), newest first, to any member of its
        server; `usage` is for the DMs only."""
        who, _token = signed
        try:
            return await pictures.read_pictures(
                db,
                who,
                ref,
                session_number=session,
                poster=poster,
                q=q,
                before=before,
                storage_mb=settings.picture_storage_mb,
                api_url=settings.api_url,
            )
        except RecapError as err:
            if err.code == "not_allowed":
                raise HTTPException(status_code=403, detail="not_allowed") from None
            raise HTTPException(status_code=404, detail="not_found") from None

    @app.post("/me/recaps/{ref}/share")
    async def me_recap_share(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        """Turn the link of a posted recap on or off, or make a new one: `{"action": "on" |
        "off" | "new"}`. DMs of the campaign only."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        action = body.get("action") if isinstance(body, dict) else None
        try:
            return await share_recap(
                db, session, ref, action if isinstance(action, str) else "",
                outside_engine=settings.outside_engine,
            )  # fmt: skip
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/recap-audio/{ref}/{kind}")
    async def recap_audio_file(ref: str, kind: str, e: str = "", s: str = "") -> FileResponse:
        """One audio file, for a link made by the route above. The signature is the whole check."""
        path = audio_links.file_for(recap_files, settings.secret_key, ref, kind, e, s)
        if path is None:
            raise HTTPException(status_code=404, detail="not_found")
        return FileResponse(
            path, media_type="audio/mpeg", headers={"Cache-Control": "private, no-store"}
        )

    @app.get("/me/campaigns/{ref}")
    async def me_campaign(ref: str, signed: Signed) -> dict[str, Any]:
        """One campaign's own page (#2416): its name and the person's role in it. Anyone not in the
        campaign's server, and a campaign that isn't there, get the same 404."""
        session, _token = signed
        try:
            return await read_campaign(
                db,
                session,
                ref,
                imports_for=settings.imports_enabled_for,
                features=lambda: features_view.read_features(settings.status_dir),
            )
        except RecapError:
            raise HTTPException(status_code=404, detail="not_found") from None

    @app.get("/me/campaigns/{ref}/all-names")
    async def me_campaign_all_names(
        ref: str,
        signed: Signed,
        q: str = "",
        kind: str = "",
        sort: str = "name",
        page: str = "1",
        size: str = str(all_names.PAGE_SIZE),
        unnamed: str = "",
        sources: str = "",
    ) -> dict[str, Any]:
        """A page of the campaign's names for the All names page (#2294). `unnamed=1` asks for the
        people the story never named too (#2803; a DM's list only). A DM gets everything; a
        server manager who is not a DM gets no secret names; anyone else gets "not found". A page
        that is not a number is the same plain refusal as one past the end (400 "bad_page"), not
        FastAPI's own 422 (#2376)."""
        session, _token = signed
        try:
            # Plain ASCII digits only, at most nine: "²", "--1" and a 5,000-digit page are not
            # pages, and must not reach int() (which would raise a 500).
            number = int(page) if re.fullmatch(r"[0-9]{1,9}", page) else 0  # (0 is refused)
            wanted = int(size) if re.fullmatch(r"[0-9]{1,4}", size) else 0  # (0 is refused)
            chosen = [s for s in sources.split(",") if s]
            if len(chosen) > all_names.SOURCES_MAX or not all(
                all_names.SOURCE_ID.match(s) for s in chosen
            ):
                raise RecapError("bad_page")  # (an upload choice the page never offers)
            return await all_names.read_page(
                db,
                session,
                ref,
                q=q,
                kind=kind,
                sort=sort,
                page=number,
                size=wanted,
                unnamed=unnamed == "1",
                sources=chosen or None,
                cards=bool(getattr(settings, "card_summary_on", False)),
            )
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/name-sources")
    async def me_campaign_name_sources(ref: str, signed: Signed) -> dict[str, Any]:
        """The uploads the campaign's names were read from, for the Names page's "found in"
        filter (#3675). A DM only: an upload's label can name a private backstory."""
        session, _token = signed
        try:
            return await all_names.list_sources(db, session, ref)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/all-names/search")
    async def me_campaign_all_names_search(
        ref: str, signed: Signed, request: Request
    ) -> dict[str, Any]:
        """The Names page's search by meaning (#2733): the names closest in meaning to the DM's
        words, best first, with `capped` (the campaign has more numbers than one search compares).
        The words are in the body, never the address: an address is written to logs on the way.
        A DM only ("not found" for anyone else). When the search cannot run (off, no credit,
        Voyage AI not answering, too slow) the refusal is "not_available" and the page falls back
        to the letters search."""
        session, _token = signed
        taken = smart_limit.take(f"user-{session.user_id}")
        if taken != "ok":
            raise HTTPException(status_code=429, detail="slow_down" if taken == "wait" else "busy")
        try:
            body = await request.json()
        except ValueError:
            body = None
        words = body.get("q") if isinstance(body, dict) else None
        try:
            if not isinstance(words, str):
                raise RecapError("bad_text")
            return await names_smart.search(db, session, ref, words, smart_names)
        except RecapError as err:
            smart_limit.give_back(f"user-{session.user_id}")  # a refused search costs no turn
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/web")
    async def me_campaign_web(
        ref: str,
        signed: Signed,
        center: str | None = None,
        hops: str = "2",
        view: str | None = None,
    ) -> dict[str, Any]:
        """The relationship web around one name (#2323): names within `hops` steps and the
        connections among them. A DM gets everything (secret flagged); any other member of the
        server gets the players' view; anyone else "not found"."""
        session, _token = signed
        try:
            steps = int(hops) if re.fullmatch(r"[0-9]{1,3}", hops) else 0  # (0 is refused)
            return await relationships.read_web(
                db, session, ref, center=center, hops=steps, view=view
            )
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/web/see-as")
    async def me_campaign_web_see_as(
        ref: str,
        signed: Signed,
        viewer: str,
        center: str | None = None,
        hops: str = "2",
    ) -> dict[str, Any]:
        """The story graph the way the party, a player character or an NPC knows it (#2999): the
        DM's graph with everything that viewer does not know removed. DM only."""
        session, _token = signed
        try:
            steps = int(hops) if re.fullmatch(r"[0-9]{1,3}", hops) else 0  # (0 is refused)
            return await see_as.read_see_as(db, session, ref, viewer, center=center, hops=steps)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/web/viewers")
    async def me_campaign_web_viewers(ref: str, signed: Signed, q: str = "") -> dict[str, Any]:
        """The characters a DM may "see as" (#2999), player characters first, searchable by name
        for a big cast. DM only."""
        session, _token = signed
        try:
            return await see_as.read_viewers(db, session, ref, q)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/web/overview")
    async def me_campaign_web_overview(
        ref: str, signed: Signed, view: str | None = None
    ) -> dict[str, Any]:
        """Every name the caller may see, which have no connection yet and the groups of linked ones
        (#2632), so the Story graph never looks empty while the campaign is not. Same people, same
        names and same view rules as the web above."""
        session, _token = signed
        try:
            return await relationships.read_overview(db, session, ref, view=view)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/web/characters")
    async def me_campaign_web_characters(ref: str, signed: Signed) -> dict[str, Any]:
        """The campaign's player characters, for "Who knows this?" (#2935). DM only."""
        session, _token = signed
        try:
            return await relationships.read_characters(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/web/cleanup")
    async def me_campaign_web_cleanup(ref: str, signed: Signed) -> dict[str, Any]:
        """The graph clean-up: the characters and groups no chain links to the party, largest
        group first, each with its links and scenes (#3740). DM only; anyone else "not found"."""
        session, _token = signed
        try:
            return await graph_cleanup.read_cleanup(db, session, ref, now=clock())
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/web/cleanup/{entity_id}/places")
    async def me_campaign_web_cleanup_places(
        ref: str, entity_id: str, signed: Signed
    ) -> dict[str, Any]:
        """ "Where was it said?" for one character or group on the graph clean-up page, kept or
        waiting (#3767). DM only; anyone else, or an id that is not one, "not found"."""
        session, _token = signed
        try:
            return await graph_cleanup.read_places(
                db, session, ref, entity_id, outside_engine=settings.outside_engine
            )
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/web/find")
    async def me_campaign_web_find(
        ref: str, signed: Signed, q: str = "", view: str | None = None
    ) -> dict[str, Any]:
        """The names to offer under the Story graph's "Find a name" box: the names the caller may
        see in this view, by main name (#2989)."""
        session, _token = signed
        try:
            return {"names": await relationships.find_names(db, session, ref, q, view=view or None)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/web/size")
    async def me_campaign_web_size(
        ref: str,
        signed: Signed,
        center: str | None = None,
        hops: str = "2",
        view: str | None = None,
    ) -> dict[str, int]:
        """How many names the web around one name would draw, so the page can warn first."""
        session, _token = signed
        try:
            steps = int(hops) if re.fullmatch(r"[0-9]{1,3}", hops) else 0
            return await relationships.read_size(
                db, session, ref, center=center, hops=steps, view=view
            )
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/web/version")
    async def me_campaign_web_version(ref: str, signed: Signed) -> dict[str, int]:
        """The Story Graph's version number only: the page reads the whole graph when it changes."""
        session, _token = signed
        try:
            return await relationships.read_version(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/web/nodes/{node}/summary")
    async def me_campaign_web_node_summary(
        ref: str, node: str, signed: Signed, peek: str | None = None
    ) -> dict[str, Any]:
        """Who or what one name is, in two or three plain sentences (#3236). Only `text`, `more`,
        `needsPeek` and `version`; a player's is built from what their characters know."""
        session, _token = signed
        try:
            return await read_node_summary(db, session, ref, node, peek=peek == "1")
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/web/nodes/{node}/traits")
    async def me_campaign_web_node_traits(ref: str, node: str, signed: Signed) -> dict[str, Any]:
        """A character's lineage and class, for a DM of the campaign only (#3925)."""
        session, _token = signed
        try:
            return await node_traits.read(db, session, ref, node)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/know-line")
    async def me_campaign_know_line(ref: str, request: Request, signed: Signed) -> dict[str, Any]:
        """The one line of who knows it, for a pick not yet made (#5332): `{"characters": [ids],
        "common": false}` gives `{"line": "✅ The whole party knows"}`, worded by core's own
        `party_icons.line` against the party now. DM of the campaign only (404 otherwise)."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(status_code=400, detail="bad_target") from None
        try:
            return await relationships.know_line_of(db, session, ref, body)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/calendar")
    async def me_campaign_calendar(ref: str, signed: Signed) -> dict[str, Any]:
        """The Game calendar panel (#5364): `{kind, def, dayOne, line, hasClock}`, worded by core.
        A game master only (404 otherwise)."""
        session, _token = signed
        try:
            return await calendar_setting.read(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/calendar/card")
    async def me_campaign_calendar_card(ref: str, signed: Signed) -> dict[str, Any]:
        """The 📅 Calendar card (#5464): `{lines: [words]}`, worded by core. A DM or a player of
        the campaign (404 otherwise); read only."""
        session, _token = signed
        try:
            return await calendar_card.read(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/calendar/preview")
    async def me_campaign_calendar_preview(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, Any]:
        """What a calendar being typed would say: `{"line": "Day 1 is …"}` or `{"problems": […]}`
        in core's own words. Nothing is stored or logged. A game master only (404 otherwise)."""
        session, _token = signed
        raw = await request.body()
        if len(raw) > calendar_setting_pure.MAX_BODY:  # (refused before it is read)
            return {"problems": [calendar_setting_pure.PROBLEMS["big"]]}
        try:
            body = json.loads(raw)
        except ValueError:
            body = None
        try:
            return await calendar_setting.preview(db, session, ref, body)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/calendar", status_code=202)
    async def me_campaign_calendar_save(
        ref: str, request: Request, response: Response, signed: Signed
    ) -> dict[str, Any]:
        """Save the calendar the body names (the preview's body): `{"answer": id}` (polled at the
        answers route), or `{"problems": […]}` / `{"error", "words"}` when it cannot be saved. A
        game master only (404 otherwise)."""
        session, _token = signed
        raw = await request.body()
        if len(raw) > calendar_setting_pure.MAX_BODY:
            response.status_code = 200  # (nothing was queued: not "accepted")
            return {"problems": [calendar_setting_pure.PROBLEMS["big"]]}
        try:
            body = json.loads(raw)
        except ValueError:
            body = None
        try:
            queued = await calendar_setting.save(db, session, ref, body)
            if "answer" not in queued:
                response.status_code = 200  # (refused with words: nothing was queued)
            return queued
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/calendar/answers/{answer}")
    async def me_campaign_calendar_answer(ref: str, answer: str, signed: Signed) -> dict[str, Any]:
        """How a calendar save is going: `{state, error, words, waits}`. The DM who asked only."""
        session, _token = signed
        try:
            return await calendar_setting.read_answer(db, session, ref, answer)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/route-length", status_code=202)
    async def me_campaign_route_length(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """🛣️ Length on a route: `{"on", "id", "words"}` (#4392); polled at the answers route."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await route_lengths.queue_set(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/route-length/keep", status_code=202)
    async def me_campaign_route_length_keep(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """✅ Length is right: `{"on", "id"}` (#4392)."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await route_lengths.queue_keep(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/route-length/{batch}/undo", status_code=202)
    async def me_campaign_route_length_undo(ref: str, batch: str, signed: Signed) -> dict[str, str]:
        """↩ Undo of a length change made from the page (#4392)."""
        session, _token = signed
        try:
            return {"answer": await route_lengths.queue_undo(db, session, ref, batch)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/visit-when", status_code=202)
    async def me_campaign_visit_when(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """📅 Change when on a kept visit: `{"id", "choice", "day"}` (#5408); polled at the answers
        route."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await visit_whens.queue_set(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/marks")
    async def me_campaign_marks(ref: str, signed: Signed) -> dict[str, Any]:
        """The DM's marks of the day, worded (#5419): `{marks: [{cycle, words}]}`; none for
        anyone who is not a DM of the campaign."""
        session, _token = signed
        try:
            return await clock_marks.read(db, session, ref)
        except RecapError:
            raise HTTPException(status_code=404, detail="not_found") from None

    @app.post("/me/campaigns/{ref}/marks", status_code=202)
    async def me_campaign_marks_set(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """Mark today: `{"words"}` (#5419); polled at the answers route."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await clock_marks.queue_set(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/marks/clear", status_code=202)
    async def me_campaign_marks_clear(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """Take a mark away: `{"cycle": "season" | "moon"}` (#5419)."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await clock_marks.queue_clear(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/visit", status_code=204)
    async def me_campaign_visit(ref: str, signed: Signed) -> None:
        """The person opened this campaign's pages (#5037): its time goes on their own row, once a
        minute at most. Never an error the page must show: a campaign not theirs records nothing."""
        session, _token = signed
        try:
            await campaign_visits.record(db, session, ref)
        except RecapError:
            return None
        except Exception:  # (a visit that cannot be noted is no reason to fail: counts only)
            log.warning("campaign visit: not recorded", exc_info=False)

    @app.post("/me/campaigns/{ref}/road-condition", status_code=202)
    async def me_campaign_road_condition(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """🚧 Condition on a road or route place: `{"on", "id", "value", "words"}` (#4451)."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await road_conditions.queue_set(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/road-condition/keep", status_code=202)
    async def me_campaign_road_condition_keep(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """✅ Condition is right: `{"id"}` of a road (#4451)."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await road_conditions.queue_keep(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/road-condition/show", status_code=202)
    async def me_campaign_road_condition_show(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """👁️ / 🙈 a road's condition: `{"id", "shown"}` (#4451)."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await road_conditions.queue_show(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    relationship_refusals = {
        "not_found": (404, "not_found"),
        "bad_hops": (400, "bad_hops"),
        "bad_view": (400, "bad_view"),
        "bad_visit": (400, "bad_visit"),
        "peek_off": (403, "peek_off"),
        "not_allowed": (403, "not_allowed"),
        "bad_action": (400, "bad_action"),
        "bad_name": (400, "bad_name"),
        "too_long": (400, "too_long"),
        "needs_confirm": (400, "needs_confirm"),
        "bad_target": (400, "bad_target"),
        "too_soon": (429, "too_soon"),
    }
    # A sent map's own refusals (#4347); the rest are the relationship ones above.
    map_upload_refusals = {
        "needs_rights": (400, "needs_rights"),
        "bad_file": (400, "bad_file"),
        "uploads_off": (503, "uploads_off"),
        "failed": (502, "failed"),
    }

    @app.post("/me/campaigns/{ref}/web/peek")
    async def me_campaign_web_peek(ref: str, signed: Signed) -> dict[str, Any]:
        """A player turns the peek behind the DM screen on (#2404), after the page's warning: the
        DM is told once for this visit. 403 `peek_off` when the DM screen is private; the API
        re-checks the person and the visibility on every call, so the switch unlocks nothing."""
        session, _token = signed
        try:
            return await relationships.peek(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/web/reveal", status_code=202)
    async def me_campaign_web_reveal(ref: str, signed: Signed, request: Request) -> dict[str, str]:
        """The DM shows one name or connection to the players (#2405). Queued for the bot like the
        other edits; the answer is polled at `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await relationships.queue_reveal(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/web/links", status_code=202)
    async def me_campaign_web_link_add(
        ref: str, signed: Signed, request: Request
    ) -> dict[str, str]:
        """Add a connection between two names (DM only, re-checked every call). Queued for the bot;
        the answer is polled at `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await relationships.queue_add(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/web/links/{link_id}", status_code=202)
    async def me_campaign_web_link_edit(
        ref: str, link_id: str, signed: Signed, request: Request
    ) -> dict[str, str]:
        """Change the words of a connection, make it secret or known, or remove it."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await relationships.queue_edit(db, session, ref, link_id, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/web/links/{batch}/undo", status_code=202)
    async def me_campaign_web_link_undo(ref: str, batch: str, signed: Signed) -> dict[str, str]:
        """Take back one connection edit by the change number its answer carried (#4156, the
        Story Graph panel's ↩ Undo). DM only; queued for the bot, which says `gone`, `changed`
        or `too_late` in the answer polled at `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            return {"answer": await relationships.queue_link_undo(db, session, ref, batch)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/web/waiting")
    async def me_campaign_web_waiting_list(ref: str, signed: Signed) -> dict[str, Any]:
        """What waits for the DM (#2652): claims, a backstory's connections (with the upload each
        came from) and "Which Mara?" questions, with the counts. DM only."""
        session, _token = signed
        try:
            return await relationships.read_waiting(
                db, session, ref, outside_engine=settings.outside_engine
            )
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/web/waiting", status_code=202)
    async def me_campaign_web_waiting(ref: str, signed: Signed, request: Request) -> dict[str, str]:
        """Answer a connection that waits for the DM, or Keep all from a backstory (#2635,
        #2642): `{kind: "claim" | "backstory" | "which", action, id, secret}` (a "which" pick
        also carries `entity`, #2652). Queued for the bot, which
        makes the very calls the DM screen's buttons make; the answer is polled at
        `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await relationships.queue_waiting(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/web/readings")
    async def me_campaign_web_readings(ref: str, signed: Signed) -> dict[str, Any]:
        """What people believe, waiting for the DM (#2412): theories, reveals, frame-ups and what
        a spell showed, kept as beliefs and never as facts. DM only."""
        session, _token = signed
        try:
            return await relationships.read_readings(
                db, session, ref, outside_engine=settings.outside_engine
            )
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/web/readings", status_code=202)
    async def me_campaign_web_readings_answer(
        ref: str, signed: Signed, request: Request
    ) -> dict[str, str]:
        """Keep a reading as a belief, say no to it, or undo a keep: `{action: "place" | "no" |
        "undo", id}`. Queued for the bot; the answer is polled at `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await relationships.queue_reading(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/web/answers/{answer}")
    async def me_campaign_web_answer(ref: str, answer: str, signed: Signed) -> dict[str, Any]:
        """Where one of the signed-in DM's own connection edits stands, with the edge as it now
        stands once it is done."""
        session, _token = signed
        try:
            return await relationships.read_answer(db, session, ref, answer)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    name_refusals = {
        "not_found": (404, "not_found"),
        "not_allowed": (403, "not_allowed"),
        "bad_action": (400, "bad_action"),
        "bad_name": (400, "bad_name"),
        "bad_kind": (400, "bad_kind"),
        "bad_player": (400, "bad_player"),
        "too_long": (400, "too_long"),
        "needs_confirm": (400, "needs_confirm"),
        "bad_target": (400, "bad_target"),
        "too_soon": (429, "too_soon"),
    }

    @app.post("/me/campaigns/{ref}/all-names/{entity_id}", status_code=202)
    async def me_campaign_all_names_act(
        ref: str, entity_id: str, signed: Signed, request: Request
    ) -> dict[str, str]:
        """One DM action on a name (#2294): queued for the bot, which applies it the way the
        Discord name card does. The answer is polled at `.../all-names/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await all_names.queue_action(db, session, ref, entity_id, body)}
        except RecapError as err:
            status, detail = name_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/all-names-confirm", status_code=202)
    async def me_campaign_names_confirm(
        ref: str, signed: Signed, request: Request
    ) -> dict[str, str]:
        """ "Add all" for the names an upload found, or the Undo of one press (#3207): queued for
        the bot; the answer is polled at `.../all-names/answers/{answer}` like any name action."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await all_names.queue_confirm(db, session, ref, body)}
        except RecapError as err:
            status, detail = name_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/ai-feed/{kind}/{job}")
    async def me_campaign_ai_feed(
        ref: str, kind: str, job: str, signed: Signed, after: int = 0
    ) -> dict[str, Any]:
        """What DMbot asked the AI in one lore upload or import, and what came back, cut to 500
        characters (#3710): a campaign's DM or game master only, 404 while the switch is off."""
        if not settings.ai_feed_on:
            raise HTTPException(status_code=404, detail="not_found")
        session, _token = signed
        try:
            return await read_feed(db, session, ref, kind, job, after)
        except RecapError as err:
            status, detail = name_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/all-names-matches")
    async def me_campaign_name_matches(ref: str, signed: Signed) -> dict[str, Any]:
        """DMbot's own matches the DM has not answered yet (#3602): DM only."""
        session, _token = signed
        try:
            return await all_names.read_matches(db, session, ref)
        except RecapError as err:
            status, detail = name_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/all-names-matches/{batch}/{answer}", status_code=202)
    async def me_campaign_name_match_answer(
        ref: str, batch: str, answer: str, signed: Signed
    ) -> dict[str, str]:
        """ "Yes, that's right" (`confirm`) or the Undo (`undo`) of one of DMbot's own matches,
        queued for the bot; the answer is polled at `.../all-names/answers/{answer}`."""
        session, _token = signed
        try:
            return {"answer": await all_names.queue_match(db, session, ref, batch, answer)}
        except RecapError as err:
            status, detail = name_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/met")
    async def me_campaign_met_list(ref: str, signed: Signed) -> dict[str, Any]:
        """The creatures and people the party met that nobody named (#4084): DM only."""
        session, _token = signed
        try:
            return await met_list.listed(db, session, ref)
        except RecapError as err:
            status, detail = name_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/met/{met_id}", status_code=202)
    async def me_campaign_met_answer(
        ref: str, met_id: str, signed: Signed, request: Request
    ) -> dict[str, str]:
        """Give one of them a name, say it is a name the campaign has, or remove it (#4084),
        queued for the bot; the answer is polled at `.../all-names/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await met_list.queue(db, session, ref, met_id, body)}
        except RecapError as err:
            status, detail = name_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/maps")
    async def me_maps_list(ref: str, signed: Signed) -> dict[str, Any]:
        """A campaign's maps (#4347), cut by the player rule in the database door: a DM sees every
        map, anyone else the maps shown to the table and usable plus their own."""
        session, _token = signed
        try:
            return await map_pages.read(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/maps", status_code=202)
    async def me_maps_add(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """Send a picture to be a map (#4347): the picture itself as the body, its name in
        `X-Map-Title` (percent-encoded) and the person's own yes to "Is this a map you're allowed to
        use and save in this campaign?" as `X-Map-Rights: yes`. Answers 202 with the answer id the
        page polls (`.../web/answers/{id}` gives `mapId` and the change for Undo)."""
        session, _token = signed
        if map_upload_limit.take(f"user-{session.user_id}") != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        try:
            await maps_upload.ensure_person(db, session, ref)  # (before any of the body is read)
        except RecapError as err:
            map_upload_limit.give_back(f"user-{session.user_id}")
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        data = bytearray()
        too_big = HTTPException(status_code=413, detail="bad_file")
        try:
            if int(request.headers.get("content-length") or 0) > maps_upload.MAX_BYTES:
                raise too_big
            async for chunk in request.stream():
                data.extend(chunk)
                if len(data) > maps_upload.MAX_BYTES:
                    raise too_big  # (a body that lies about its length is cut off here)
        except ValueError:
            raise HTTPException(status_code=400, detail="bad_file") from None
        try:
            return {
                "answer": await maps_upload.add(
                    db,
                    session,
                    ref,
                    upload_bucket,
                    bytes(data),
                    urllib.parse.unquote(request.headers.get("x-map-title", "")),
                    rights=request.headers.get("x-map-rights") == "yes",
                )
            }
        except RecapError as err:
            if err.code in ("needs_rights", "bad_name", "uploads_off"):
                # (refused before any work: no turn spent. A bad file already cost a decode.)
                map_upload_limit.give_back(f"user-{session.user_id}")
            status, detail = map_upload_refusals.get(
                err.code, relationship_refusals.get(err.code, (404, "not_found"))
            )
            raise HTTPException(status_code=status, detail=detail) from None

    # A lore PDF sent from the website (#4762, step 1): a DM only; staged for the bot to count.
    pdf_upload_limit = RateLimit(10 * 60, count=6)

    @app.get("/me/campaigns/{ref}/lore-pdf")
    async def me_lore_pdf_read(ref: str, signed: Signed) -> dict[str, Any]:
        """The staged PDF's state and numbers, or `{state: "none"}`. DM only."""
        session, _token = signed
        try:
            return await lore_pdf.read(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/lore-pdf")
    async def me_lore_pdf_stage(ref: str, request: Request, signed: Signed) -> dict[str, Any]:
        """Send a lore PDF (the file itself as the body, at most `lore_pdf.MAX_BYTES`): staged and
        noted, replacing the campaign's earlier one. DM only; the check comes before any of the
        body is read."""
        session, _token = signed
        if pdf_upload_limit.take(f"user-{session.user_id}") != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        try:
            await lore_pdf.ensure_dm(db, session, ref)
        except RecapError as err:
            pdf_upload_limit.give_back(f"user-{session.user_id}")
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        data = bytearray()
        too_big = HTTPException(status_code=413, detail="bad_file")
        try:
            if int(request.headers.get("content-length") or 0) > lore_pdf.MAX_BYTES:
                raise too_big
            async for chunk in request.stream():
                data.extend(chunk)
                if len(data) > lore_pdf.MAX_BYTES:
                    raise too_big  # (a body that lies about its length is cut off here)
        except ValueError:
            raise HTTPException(status_code=400, detail="bad_file") from None
        try:
            return await lore_pdf.stage(
                db, session, ref, upload_bucket, bytes(data), int(time.time())
            )
        except RecapError as err:
            if err.code == "uploads_off":
                pdf_upload_limit.give_back(f"user-{session.user_id}")
            status, detail = map_upload_refusals.get(
                err.code, relationship_refusals.get(err.code, (404, "not_found"))
            )
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/lore-pdf/estimate", status_code=202)
    async def me_lore_pdf_estimate(ref: str, signed: Signed) -> dict[str, str]:
        """Ask the bot to count the staged PDF's pages and pictures and price the read (no AI is
        called): 202 with the answer id the page polls. DM only."""
        session, _token = signed
        try:
            return {"answer": await lore_pdf.estimate(db, session, ref)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/lore-pdf/go", status_code=202)
    async def me_lore_pdf_go(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        """The DM's yes to the counted PDF (#4762 step 3): `{"ref", "choice", "speaker", "rights":
        true}`, queued like any lore upload and answered with its progress (poll
        `/me/campaigns/{ref}/lore/{id}`). DM only; 409 `needs_confirm`, `not_counted` or `busy`,
        404 when the file is gone or is not the one the DM saw, 429 `too_soon`. 404 while
        DMBOT_WEB_LORE is off."""
        session, _token = signed
        if not settings.lore_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await lore_pdf.go(db, session, ref, await bounded_json(request, 4_096))
        except RecapError as err:
            status, detail = lore_refusals.get(err.code, (404, "not_found"))
            if err.code == "not_counted":
                status, detail = 409, "not_counted"
            raise HTTPException(status_code=status, detail=detail) from None

    @app.delete("/me/campaigns/{ref}/lore-pdf", status_code=204)
    async def me_lore_pdf_drop(ref: str, signed: Signed) -> None:
        """The DM's "Never mind": the staged PDF and its row go."""
        session, _token = signed
        try:
            await lore_pdf.drop(db, session, ref, upload_bucket)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/maps/{map_id}/features")
    async def me_campaign_map_features(ref: str, map_id: str, signed: Signed) -> dict[str, Any]:
        """A map's pins, scale, grid and north (#4672): DM only, nothing for anyone else."""
        session, _token = signed
        try:
            return await map_pages.read_features(db, session, ref, map_id)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/maps/{map_id}/use", status_code=202)
    async def me_campaign_map_use(
        ref: str, map_id: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """A DM's yes or no to using a map `{yes: bool}`; polled at `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await map_pages.queue_use(db, session, ref, map_id, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/maps/{map_id}/show", status_code=202)
    async def me_campaign_map_show(
        ref: str, map_id: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """Show a map to the table, or hide it again `{shown: bool}` (a DM)."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await map_pages.queue_show(db, session, ref, map_id, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/maps/{map_id}/remove", status_code=202)
    async def me_campaign_map_remove(ref: str, map_id: str, signed: Signed) -> dict[str, str]:
        """Take a picture's map status away; the picture stays (a DM)."""
        session, _token = signed
        try:
            return {"answer": await map_pages.queue_remove(db, session, ref, map_id)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/maps/{map_id}/takeback", status_code=202)
    async def me_campaign_map_takeback(ref: str, map_id: str, signed: Signed) -> dict[str, str]:
        """A poster takes their own map back (the picture stays kept)."""
        session, _token = signed
        try:
            return {"answer": await map_pages.queue_takeback(db, session, ref, map_id)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/maps/{map_id}/scale", status_code=202)
    async def me_campaign_map_scale(
        ref: str, map_id: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """The DM's scale `{ends: [x1, y1, x2, y2], distance, unit}` from two clicked points on the
        picture (#5523); 404 while DMBOT_WEB_MAP_WORKBENCH is off; polled at
        `.../web/answers/{answer}`."""
        if not settings.map_workbench_on:
            raise HTTPException(status_code=404, detail="not_found")
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await map_pages.queue_scale(db, session, ref, map_id, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/maps/{map_id}/pin", status_code=202)
    async def me_campaign_map_pin(
        ref: str, map_id: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """The DM drags one pin `{pin, at: [x, y]}` (#5523); 404 while DMBOT_WEB_MAP_WORKBENCH
        is off."""
        if not settings.map_workbench_on:
            raise HTTPException(status_code=404, detail="not_found")
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await map_pages.queue_pin(db, session, ref, map_id, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/maps/{map_id}/trace", status_code=202)
    async def me_campaign_map_trace(
        ref: str, map_id: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """The DM traces a road `{road, points: [[x, y], ...]}` (#5530); 404 while
        DMBOT_WEB_MAP_WORKBENCH is off."""
        if not settings.map_workbench_on:
            raise HTTPException(status_code=404, detail="not_found")
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await map_pages.queue_trace(db, session, ref, map_id, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/maps/{map_id}/trace/clear", status_code=202)
    async def me_campaign_map_trace_clear(
        ref: str, map_id: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """The DM takes its trace of a road off the map `{road}` (#5530); 404 while
        DMBOT_WEB_MAP_WORKBENCH is off."""
        if not settings.map_workbench_on:
            raise HTTPException(status_code=404, detail="not_found")
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await map_pages.queue_trace_clear(db, session, ref, map_id, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/maps/{map_id}/area", status_code=202)
    async def me_campaign_map_area(
        ref: str, map_id: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """The DM draws a place's outline `{place, points: [[x, y], ...]}` (#5535); 404 while
        DMBOT_WEB_MAP_WORKBENCH is off."""
        if not settings.map_workbench_on:
            raise HTTPException(status_code=404, detail="not_found")
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await map_pages.queue_area(db, session, ref, map_id, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/maps/{map_id}/area/clear", status_code=202)
    async def me_campaign_map_area_clear(
        ref: str, map_id: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """The DM takes its outline of a place off the map `{place}` (#5535); 404 while
        DMBOT_WEB_MAP_WORKBENCH is off."""
        if not settings.map_workbench_on:
            raise HTTPException(status_code=404, detail="not_found")
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await map_pages.queue_area_clear(db, session, ref, map_id, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/maps/{batch}/undo", status_code=202)
    async def me_campaign_map_undo(ref: str, batch: str, signed: Signed) -> dict[str, str]:
        """↩ Undo of a Maps press by the change number its answer carried."""
        session, _token = signed
        try:
            return {"answer": await map_pages.queue_undo(db, session, ref, batch)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/world-notes")
    async def me_campaign_world_notes(ref: str, signed: Signed) -> dict[str, Any]:
        """DMbot's guesses about places and languages, for the DM to check (#4285): DM only,
        nothing for anyone else."""
        session, _token = signed
        try:
            return await world_notes.read(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/world-notes/keep", status_code=202)
    async def me_campaign_world_keep(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """✅ Keep the lines the DM was shown; polled at `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await world_notes.queue_keep(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/world-notes/not", status_code=202)
    async def me_campaign_world_not(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """🚫 Not right on one line."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await world_notes.queue_not(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/world-notes/bias", status_code=202)
    async def me_campaign_world_bias(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """✏️ Change on a feeling DMbot read (#4932): `{"id": "bias:…", "step": …}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await world_notes.queue_bias(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/world-notes/{batch}/undo", status_code=202)
    async def me_campaign_world_undo(ref: str, batch: str, signed: Signed) -> dict[str, str]:
        """↩ Undo of a ✅ or 🚫 by the change number its answer carried."""
        session, _token = signed
        try:
            return {"answer": await world_notes.queue_undo(db, session, ref, batch)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/party-record")
    async def me_campaign_party_record(ref: str, signed: Signed) -> dict[str, Any]:
        """Each player character's stretches in the party (#4778): DM only, nothing for anyone
        else."""
        session, _token = signed
        try:
            return await party_record.read(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/party-record/leave", status_code=202)
    async def me_campaign_party_leave(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """`{"character", "why"}`; polled at `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await party_record.queue_leave(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/party-record/back", status_code=202)
    async def me_campaign_party_back(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """`{"character"}`: the character is in the party again."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await party_record.queue_back(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/catch-up/choices", status_code=202)
    async def me_campaign_catch_up_choices(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """`{"entry"}`: who is missing what on this entry's card (#4793); polled at
        `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await party_catch_up.queue_choices(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/catch-up", status_code=202)
    async def me_campaign_catch_up(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """`{"member", "entry"}`: give the member what the rest of the party knows on this card."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await party_catch_up.queue_tell(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/party-record/{batch}/undo", status_code=202)
    async def me_campaign_party_undo(ref: str, batch: str, signed: Signed) -> dict[str, str]:
        """↩ Undo of a leave or a return by the change number its answer carried."""
        session, _token = signed
        try:
            return {"answer": await party_record.queue_undo(db, session, ref, batch)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/rule-update")
    async def me_campaign_rule_update(ref: str, signed: Signed) -> dict[str, Any]:
        """The newer version of the house-rules set the campaign follows, as the lines of what
        changed (#4841): DM only."""
        session, _token = signed
        try:
            return await rule_updates.read(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/rule-update/pick", status_code=202)
    async def me_campaign_rule_pick(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """`{"version", "kept"}`: Pick changes on a followed set (#4841 C2); polled at
        `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await rule_updates.queue_pick(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/rule-update/{take}/undo", status_code=202)
    async def me_campaign_rule_undo(ref: str, take: str, signed: Signed) -> dict[str, str]:
        """↩️ Undo of a pick, by the id its answer carried."""
        session, _token = signed
        try:
            return {"answer": await rule_updates.queue_undo(db, session, ref, take)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/pack-updates")
    async def me_campaign_pack_updates(ref: str, signed: Signed) -> dict[str, Any]:
        """The homebrew packs the campaign follows that have a newer version waiting, and the
        updates DMbot already took, as the lines of what changed (#4841): DM only."""
        session, _token = signed
        try:
            return await pack_updates.read(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/pack-updates/undo-last", status_code=202)
    async def me_campaign_pack_undo_last(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """`{"setId", "version"}`: ↩️ Undo of the update DMbot took on a pack (#4841); polled at
        `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await pack_updates.queue_undo_last(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/pack-updates/pick", status_code=202)
    async def me_campaign_pack_pick(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """`{"setId", "version", "kept"}`: Pick changes on a followed pack (#4841 packs P3);
        polled at `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await pack_updates.queue_pick(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/pack-updates/{take}/undo", status_code=202)
    async def me_campaign_pack_undo(ref: str, take: str, signed: Signed) -> dict[str, str]:
        """↩️ Undo of a pack pick, by the id its answer carried."""
        session, _token = signed
        try:
            return {"answer": await pack_updates.queue_undo(db, session, ref, take)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/rule-update/taken")
    async def me_campaign_rule_taken(ref: str, signed: Signed) -> dict[str, Any]:
        """The update DMbot already took on the followed set, as the lines of what changed
        (#4841 C3): DM only."""
        session, _token = signed
        try:
            return await rule_updates.read_taken(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/rule-update/undo-last", status_code=202)
    async def me_campaign_rule_undo_last(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """`{"version"}`: ↩️ Undo of the update DMbot took (#4841 C3); polled at
        `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await rule_updates.queue_undo_last(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/heard-questions")
    async def me_campaign_heard_questions(ref: str, signed: Signed) -> dict[str, Any]:
        """The "Did they mean…?" questions waiting for the DM (#4841 B): DM only."""
        session, _token = signed
        try:
            return await heard_waiting.read(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/heard-questions/pick", status_code=202)
    async def me_campaign_heard_pick(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """`{"question", "index"}`: a name picked; polled at `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await heard_waiting.queue_pick(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/heard-questions/keep", status_code=202)
    async def me_campaign_heard_keep(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """`{"question"}`: "Keep as heard"."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await heard_waiting.queue_keep(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/heard-questions/type", status_code=202)
    async def me_campaign_heard_type(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """`{"question", "name"}`: "Type it…". The typed words are never logged."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await heard_waiting.queue_type(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/join-questions/{group}/choices")
    async def me_campaign_join_choices(ref: str, group: str, signed: Signed) -> dict[str, Any]:
        """The sessions and story threads that have something to give the characters of one join
        question, as the bot last worked them out for this DM (#4799): DM only."""
        session, _token = signed
        try:
            return await join_choices.read(db, session, ref, group)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/join-questions/choices", status_code=202)
    async def me_campaign_join_choices_ask(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """`{"group"}`: have the bot work the choices out; polled at `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await join_choices.queue_read(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/join-questions/choose", status_code=202)
    async def me_campaign_join_choose(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """`{"group", "session"}` or `{"group", "thread"}`: one pick (#4799); polled at
        `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await join_choices.queue_pick(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/reveals")
    async def me_campaign_reveals(ref: str, signed: Signed) -> list[dict[str, Any]]:
        """What the characters learned, waiting to be kept, as the bot last worked it out for this
        DM (#3863): DM only."""
        session, _token = signed
        try:
            return await reveals.read(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/reveals/ask", status_code=202)
    async def me_campaign_reveals_ask(ref: str, signed: Signed) -> dict[str, str]:
        """Have the bot work the list out (it reads only, no AI call); polled at
        `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            return {"answer": await reveals.queue_ask(db, session, ref)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/reveals/answer", status_code=202)
    async def me_campaign_reveals_answer(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """`{"id", "answer": "keep" | "not"}`; polled at `.../web/answers/{answer}`; the Undo of a
        keep is `join-undo`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await reveals.queue_answer(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/leave-questions")
    async def me_campaign_leave_questions(ref: str, signed: Signed) -> dict[str, Any]:
        """The "Still in the party?" questions waiting for the DM (#4895), by character names:
        DM only."""
        session, _token = signed
        try:
            return await leave_questions.read(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/leave-questions/answer", status_code=202)
    async def me_campaign_leave_answer(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """`{"character", "answer"}`: "Left the party" or "Still in the party" for one character;
        polled at `.../web/answers/{answer}` (a "left" answer carries its change number)."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await leave_questions.queue_answer(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/deeds")
    async def me_campaign_deeds(ref: str, signed: Signed) -> dict[str, Any]:
        """The deeds the party did that wait for the DM (#3591), as Discord's deed card shows
        them: DM only."""
        session, _token = signed
        try:
            return await deeds.read(db, session, ref, outside_engine=settings.outside_engine)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/deeds/answer", status_code=202)
    async def me_campaign_deeds_answer(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """`{"choice": "record" | "not", "deed"}` or `{"choice": "undo", "batch"}`; polled at
        `.../web/answers/{answer}` (a recorded one carries its change number)."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await deeds.queue_answer(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/continuity")
    async def me_campaign_continuity(ref: str, signed: Signed) -> dict[str, Any]:
        """The heads-ups the bot last worked out for the DM (#3695), as Discord's continuity card
        words them: DM only."""
        session, _token = signed
        try:
            return await continuity.read(db, session, ref, outside_engine=settings.outside_engine)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/continuity/ask", status_code=202)
    async def me_campaign_continuity_ask(ref: str, signed: Signed) -> dict[str, str]:
        """Ask the bot to work the heads-ups out now; polled at `.../web/answers/{answer}`
        (carries how many it found)."""
        session, _token = signed
        try:
            return {"answer": await continuity.ask(db, session, ref)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/continuity/answer", status_code=202)
    async def me_campaign_continuity_answer(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """`{"claim", "choice": "changed" | "not"}`; polled at `.../web/answers/{answer}` (`gone`
        or `refused` when it did not apply)."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await continuity.answer(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/plot-threads")
    async def me_campaign_plot_threads(ref: str, signed: Signed) -> dict[str, Any]:
        """The campaign's story threads, as Discord's threads card shows them (#3696): DM only."""
        session, _token = signed
        try:
            return await plot_threads.read(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/plot-threads/state", status_code=202)
    async def me_campaign_plot_thread_state(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """`{"thread", "state"}`: a thread's new state (a state word) or "check" (Checked, still
        going); polled at `.../web/answers/{answer}` (#3696 slice 2a). DM only."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await plot_threads.queue_state(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/plot-threads/involve", status_code=202)
    async def me_campaign_plot_thread_involve(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """`{"thread", "who", "role"}`: someone or something has a part in a thread (#3696 slice
        2b); polled at `.../web/answers/{answer}`. DM only."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await plot_threads.queue_involve(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/plot-threads/new", status_code=202)
    async def me_campaign_plot_thread_new(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """`{"kind", "state", "name"}`: start a thread or a promise (#3696 slice 2c); polled at
        `.../web/answers/{answer}`, which carries the new thread's id. DM only."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await plot_threads.queue_new(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/plot-threads/due", status_code=202)
    async def me_campaign_plot_thread_due(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """`{"promise", "due"}`: a promise's due note, empty clears it (#3696 slice 2c); polled at
        `.../web/answers/{answer}`. DM only."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await plot_threads.queue_due(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/plot-threads/party", status_code=202)
    async def me_campaign_plot_thread_party(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """`{"promise", "side", "who"}`: who made a promise, or who it was made to (#3696 slice
        2c); polled at `.../web/answers/{answer}`. DM only."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await plot_threads.queue_party(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/more-names", status_code=202)
    async def me_campaign_more_names(ref: str, signed: Signed) -> dict[str, str]:
        """📝 More names (#5081): turns the names an imported session's scan held back into names
        to check, as Discord's button does; polled at `.../web/answers/{answer}`. DM only."""
        session, _token = signed
        try:
            return {"answer": await queue_more_names(db, session, ref)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/plot-threads/link", status_code=202)
    async def me_campaign_plot_thread_link(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """`{"thread", "how", "event" | "newEvent"}`: an event moved a thread along or ended it
        (#3696 slice 2d); polled at `.../web/answers/{answer}`. DM only."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await plot_threads.queue_link(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/plot-threads/led-to", status_code=202)
    async def me_campaign_plot_thread_led_to(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """`{"from", "to"}`: what one thing led to
        (#3696 slice 2d); polled at `.../web/answers/{answer}`. DM only."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await plot_threads.queue_led_to(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/join-questions")
    async def me_campaign_join_questions(ref: str, signed: Signed) -> dict[str, Any]:
        """The join questions waiting for the DM (#4778): "What does Mira know about what came
        before?", by character names. DM only, nothing for anyone else."""
        session, _token = signed
        try:
            return await join_questions.read(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/join-questions/answer", status_code=202)
    async def me_campaign_join_answer(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """`{"group", "answer": "everyone" | "party"}`; polled at `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await join_questions.queue_answer(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/join-questions/{batch}/undo", status_code=202)
    async def me_campaign_join_undo(ref: str, batch: str, signed: Signed) -> dict[str, str]:
        """↩ Undo of "What the party knows" by the change number its answer carried."""
        session, _token = signed
        try:
            return {"answer": await join_questions.queue_undo(db, session, ref, batch)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/threads/{thread}/card")
    async def me_campaign_thread_card(ref: str, thread: str, signed: Signed) -> dict[str, Any]:
        """A kept story thread's steps, rewards and more (#4476): DM only, nothing for anyone
        else."""
        session, _token = signed
        try:
            return await thread_card.read(db, session, ref, thread)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/threads/{thread}/change", status_code=202)
    async def me_campaign_thread_change(
        ref: str, thread: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """One change to a kept thread's parts or branches (#4476); polled at
        `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await thread_card.change(db, session, ref, thread, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/names/{entity}/languages")
    async def me_campaign_languages(ref: str, entity: str, signed: Signed) -> dict[str, Any]:
        """A character's languages (#4271): DM only, nothing for anyone else."""
        session, _token = signed
        try:
            return await languages.read(db, session, ref, entity)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/names/{entity}/languages/change", status_code=202)
    async def me_campaign_languages_change(
        ref: str, entity: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """One change to a character's languages (#4271); polled at `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await languages.change(db, session, ref, entity, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/secret-questions")
    async def me_campaign_secret_questions(ref: str, signed: Signed) -> dict[str, Any]:
        """The 🤫 Known or secret? questions waiting for the DM (#4598): DM only, nothing for
        anyone else."""
        session, _token = signed
        try:
            return await secret_questions.read(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/secret-questions/change", status_code=202)
    async def me_campaign_secret_questions_change(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """One answer to a 🤫 question (#4598); polled at `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await secret_questions.change(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/threads/{thread}/clues")
    async def me_campaign_thread_clues(ref: str, thread: str, signed: Signed) -> dict[str, Any]:
        """A story thread's clues and how many are found (#4625): DM only, nothing for anyone
        else (a clue's tie, its false-lead word and the count are the DM's alone)."""
        session, _token = signed
        try:
            return await thread_clues.read(db, session, ref, thread)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/threads/{thread}/guesses")
    async def me_campaign_thread_guesses(ref: str, thread: str, signed: Signed) -> dict[str, Any]:
        """The table's guesses at a story thread, in Discord's words (#4665): DM only, nothing for
        anyone else."""
        session, _token = signed
        try:
            return await thread_guesses.read(db, session, ref, thread)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/threads/{thread}/clues/change", status_code=202)
    async def me_campaign_thread_clues_change(
        ref: str, thread: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """One change to a thread's clues (#4625); polled at `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await thread_clues.change(db, session, ref, thread, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/party-characters")
    async def me_campaign_party_characters(ref: str, signed: Signed) -> dict[str, Any]:
        """The party's player characters, for 👥 Some know (#4680): DM only, nothing for anyone
        else."""
        session, _token = signed
        try:
            return await party_characters.read(db, session, ref)
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/thread-progress")
    async def me_campaign_thread_progress(ref: str, signed: Signed) -> dict[str, Any]:
        """The "Progress to check" lines on story threads (#4616): DM only, nothing for anyone
        else."""
        session, _token = signed
        try:
            return await thread_progress.read(
                db, session, ref, outside_engine=settings.outside_engine
            )
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/thread-progress/change", status_code=202)
    async def me_campaign_thread_progress_change(
        ref: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """One "Progress to check" answer (#4616); polled at `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await thread_progress.change(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/threads")
    async def me_campaign_threads(ref: str, signed: Signed) -> dict[str, Any]:
        """The story threads DMbot found in an upload, waiting for the DM (#4457): DM only,
        nothing for anyone else."""
        session, _token = signed
        try:
            return await thread_suggestions.read(
                db, session, ref, outside_engine=settings.outside_engine
            )
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/threads/keep", status_code=202)
    async def me_campaign_thread_keep(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """✅ Keep a story thread, with the people left on; polled at `.../web/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await thread_suggestions.queue_keep(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/threads/not", status_code=202)
    async def me_campaign_thread_not(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """🚫 Not a story thread: never suggested again."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await thread_suggestions.queue_not(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/threads/undo", status_code=202)
    async def me_campaign_thread_undo(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """↩ Undo of a keep (its change number) or of a 🚫 (the suggestion's id)."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await thread_suggestions.queue_undo(db, session, ref, body)}
        except RecapError as err:
            status, detail = relationship_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/names/{entity_id}/world")
    async def me_campaign_place_world(ref: str, entity_id: str, signed: Signed) -> dict[str, Any]:
        """A place's land, climate and ruler (#4287): DM only, nothing for anyone else."""
        session, _token = signed
        try:
            return await place_world.read(db, session, ref, entity_id)
        except RecapError as err:
            status, detail = name_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/names/{entity_id}/world/table")
    async def me_campaign_place_world_table(
        ref: str, entity_id: str, signed: Signed
    ) -> dict[str, Any]:
        """What the table may be told of a place's land, climate and ruler (#4311): any member of
        the server, cut by the gate and the one players' rule."""
        session, _token = signed
        try:
            return await place_world.read_table(db, session, ref, entity_id)
        except RecapError as err:
            status, detail = name_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/private-scenes")
    async def me_campaign_private_scenes(ref: str, signed: Signed) -> dict[str, Any]:
        """The times two player characters were alone together while the party was split
        (#4102): DM only. No word of what was said."""
        session, _token = signed
        try:
            return await private_scenes.listed(db, session, ref)
        except RecapError as err:
            status, detail = name_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/private-scenes/{scene_id}/not-private")
    async def me_campaign_private_scene_not_private(
        ref: str, scene_id: str, signed: Signed
    ) -> dict[str, str]:
        """ "Not private" (#4102): DMbot never counts this scene again. DM only."""
        session, _token = signed
        try:
            return await private_scenes.not_private(db, session, ref, scene_id)
        except RecapError as err:
            if err.code == "gone":
                raise HTTPException(status_code=409, detail="gone") from None
            status, detail = name_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/players")
    async def me_remembered_players(signed: Signed) -> dict[str, Any]:
        """The signed-in DM's own list of players they have played with, across campaigns and
        servers (#4226). Only theirs: the database door reads the signed-in person's rows."""
        session, _token = signed
        try:
            return await dm_players.remembered(db, session)
        except RecapError as err:
            status, detail = name_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/players/{player}/forget")
    async def me_forget_player(player: str, signed: Signed) -> dict[str, int]:
        """ "Forget this player" (#4226): removes one row from the DM's own list."""
        session, _token = signed
        try:
            return await dm_players.forget_player(db, session, player)
        except RecapError as err:
            if err.code == "gone":
                raise HTTPException(status_code=409, detail="gone") from None
            status, detail = name_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/remembered-by")
    async def me_remembered_by(signed: Signed) -> dict[str, Any]:
        """Which DMs remember the signed-in person (#4226): who, since when, how many campaigns."""
        session, _token = signed
        try:
            return await dm_players.remembered_by(db, session)
        except RecapError as err:
            status, detail = name_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/remembered-by/{dm}/clear")
    async def me_clear_remembered_by(dm: str, signed: Signed) -> dict[str, int]:
        """Clear one DM's memory of the signed-in person, or every DM's with `all` (#4226)."""
        session, _token = signed
        try:
            return await dm_players.clear(db, session, dm)
        except RecapError as err:
            status, detail = name_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/all-names/answers/{answer}")
    async def me_campaign_all_names_answer(ref: str, answer: str, signed: Signed) -> dict[str, Any]:
        """Where the signed-in DM's own action stands: waiting, working, done (with the changed
        name's row) or failed (with why)."""
        session, _token = signed
        try:
            return await all_names.read_action(db, session, ref, answer)
        except RecapError as err:
            status, detail = name_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    setting_refusals = {
        "not_found": (404, "not_found"),
        "not_allowed": (403, "not_allowed"),
        "bad_setting": (400, "bad_setting"),
        "bad_value": (400, "bad_value"),
        "too_soon": (429, "too_soon"),
        # A game master change the website can turn away at once (#2768); the bot checks again.
        "plan_holder": (409, "plan_holder"),
        "too_many": (409, "too_many"),
        "unknown_person": (400, "unknown_person"),
        # Pause is the owner's alone (#2985): a game master who is not the owner is told so.
        "not_owner": (403, "not_owner"),
        # Turning the Shared story switch on needs the right-to-use confirmation (#2985).
        "needs_confirm": (400, "needs_confirm"),
    }

    line_delete_refusals = {
        "nothing_to_delete": (409, "nothing_to_delete"),  # no lines of theirs in that server
        "too_soon": (429, "too_soon"),
    }

    delete_refusals = {
        "not_found": (404, "not_found"),
        "not_the_owner": (403, "not_the_owner"),
        "session_running": (409, "session_running"),
        "name_mismatch": (422, "name_mismatch"),
    }

    @app.post("/me/campaigns/{ref}/delete")
    async def me_campaign_delete(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        """Delete the campaign, by its owner (#2554): the typed name, as Discord asks. Whether or
        not DMbot can reach its server; Discord's channels stay, and the answer says so."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return await campaign_delete.delete(db, session, ref, body, audio=recap_files)
        except RecapError as err:
            status, detail = delete_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    backup_refusals = {
        "not_found": (404, "not_found"),
        "too_soon": (429, "too_soon"),
    }

    @app.post("/me/campaigns/{ref}/backup", status_code=202)
    async def me_campaign_backup(ref: str, signed: Signed) -> dict[str, str]:
        """Ask for a complete copy of the campaign (#2554): the owner in any server, a game master
        in a server on the session's list. DMbot builds it from its database (so a server it
        cannot reach works). Poll `.../backup/{id}`; the copy is kept 15 minutes at most."""
        session, _token = signed
        try:
            return {"id": await campaign_backup.request(db, session, ref)}
        except RecapError as err:
            status, detail = backup_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/backup/{backup_id}")
    async def me_campaign_backup_status(ref: str, backup_id: str, signed: Signed) -> dict[str, Any]:
        """Where the person's own copy stands, in the shared progress shape (stage, startedAt,
        updatedAt, serverNow, state, reason), with `ready`, `fileName`, `size`, `expiresAt` and the
        transcripts files still to fetch (`parts`: number and size; `partsTotal`)."""
        session, _token = signed
        try:
            return await campaign_backup.status(db, session, ref, backup_id)
        except RecapError as err:
            status, detail = backup_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/backup/{backup_id}/file")
    async def me_campaign_backup_file(ref: str, backup_id: str, signed: Signed) -> Response:
        """The copy, once; it is removed as it is sent. It holds the DM's secrets: a download for
        the person, with `Cache-Control: no-store`."""
        session, _token = signed
        try:
            raw, name = await campaign_backup.fetch(db, session, ref, backup_id)
        except RecapError as err:
            status, detail = backup_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        safe = re.sub(r"[^A-Za-z0-9._#-]", "-", name)[:120] or "campaign.dmbot.json.gz"
        return Response(
            raw,
            media_type="application/gzip",
            headers={
                "Content-Disposition": f'attachment; filename="{safe}"',
                "Cache-Control": "no-store",
            },
        )

    restore_refusals: dict[str, tuple[int, str]] = {
        "not_found": (404, "not_found"),
        "too_big": (413, "too_big"),
        "not_a_backup": (422, "not_a_backup"),
        "too_many_parts": (422, "too_many_parts"),
        "bad_part": (422, "bad_part"),
        "too_soon": (429, "too_soon"),
        "busy": (409, "busy"),
        "missing": (409, "missing"),
        "not_receiving": (409, "not_receiving"),
        "working": (409, "working"),
        "plan": (402, "plan"),
    }

    def restore_refusal(err: RecapError) -> HTTPException:
        status, detail = restore_refusals.get(err.code, (404, "not_found"))
        return HTTPException(status_code=status, detail=detail)

    async def restore_enabled() -> None:
        """Off until the bot applies and sweeps staged restores (#2746): the routes say 404."""
        if not settings.web_restore_on:
            raise HTTPException(status_code=404, detail="not_found")

    async def bounded_bytes(request: Request, limit: int) -> bytes:
        """A file's bytes, read with a running cap (a declared length is not trusted)."""
        length = request.headers.get("content-length", "")
        if length.isdecimal() and int(length) > limit:
            raise HTTPException(status_code=413, detail="too_big")
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > limit:
                raise HTTPException(status_code=413, detail="too_big")
        return bytes(data)

    async def read_restore_body(request: Request) -> bytes:
        """A file's bytes with a running cap and a time limit, so one slow sender cannot hold the
        two places for everyone else."""
        try:
            async with asyncio.timeout(RESTORE_READ_S):
                return await bounded_bytes(request, restores.MAX_BODY_BYTES)
        except TimeoutError:
            raise HTTPException(status_code=408, detail="too_slow") from None

    @app.post("/me/restores/{server_id}", status_code=202, dependencies=[Depends(restore_enabled)])
    async def me_restore_stage(
        server_id: int, signed: Signed, request: Request, replace: str | None = None
    ) -> Any:
        """Load a backup from the website (#2745). The body is the copy itself (the file from
        `/dmbot backup`, as bytes); `?replace=<server>.<campaign>` swaps one of the person's own
        campaigns for it, otherwise it becomes a new campaign. Staged for the bot, which checks
        the plan, the free slot and the rights again when it applies it. Answers `{id, name,
        partsWanted, state}`. 413 `too_big`, 422 `not_a_backup` or `too_many_parts`, 409 `busy`
        (with the id of the one pending), 429 `too_soon`, 404 `not_found`."""
        session, _token = signed
        if restore_limit.take(f"restore:{session.user_id}") != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        # What the address alone can say (the server has DMbot, the campaign is theirs to replace,
        # the plan allows it) is judged before any of a body of up to 25 MB is read. At most two
        # files are read and decoded at once, and a slow sender gives up after RESTORE_READ_S, so
        # memory and the two places stay free.
        try:
            await restores.authorize(
                db,
                session,
                server_id,
                replace,
                now=int(clock()),
                enforce_plans=settings.enforce_plans,
            )
        except RecapError as err:
            raise restore_refusal(err) from None
        async with restore_reading:
            raw = await read_restore_body(request)
            try:
                return await restores.stage(db, session, server_id, replace, raw)
            except RecapError as err:
                if err.code == "busy" and err.problems:
                    # Says which one is pending, so the page can show that one instead.
                    return JSONResponse(
                        {"error": "busy", "id": err.problems[0].get("id")}, status_code=409
                    )
                raise restore_refusal(err) from None

    @app.put(
        "/me/restores/{server_id}/{restore_id}/parts/{number}",
        dependencies=[Depends(restore_enabled)],
    )
    async def me_restore_part(
        server_id: int, restore_id: str, number: int, signed: Signed, request: Request
    ) -> dict[str, Any]:
        """One transcripts file of a staged copy (numbers 1 to the count it asked for; sending
        a number again replaces it). Answers `{received}`."""
        session, _token = signed
        if restore_part_limit.take(f"restore-part:{session.user_id}") != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        if not any(g.id == server_id for g in session.guilds):
            raise HTTPException(status_code=404, detail="not_found")
        async with restore_reading:
            raw = await read_restore_body(request)
            try:
                return await restores.add_part(db, session, server_id, restore_id, number, raw)
            except RecapError as err:
                raise restore_refusal(err) from None

    @app.post(
        "/me/restores/{server_id}/{restore_id}/go",
        status_code=202,
        dependencies=[Depends(restore_enabled)],
    )
    async def me_restore_go(
        server_id: int, restore_id: str, signed: Signed, request: Request
    ) -> dict[str, str]:
        """Send the staged copy to the bot. `{"without": true}` restores without the transcripts
        files (all of them or none, as in Discord). 409 `missing` while files are still to come."""
        session, _token = signed
        body = await bounded_json(request)
        without = bool(body.get("without")) if isinstance(body, dict) else False
        try:
            await restores.go(db, session, server_id, restore_id, without=without)
        except RecapError as err:
            raise restore_refusal(err) from None
        return {"id": restore_id}

    @app.get("/me/restores/{server_id}", dependencies=[Depends(restore_enabled)])
    async def me_restore_latest(server_id: int, signed: Signed) -> dict[str, Any]:
        """The person's latest restore in that server (so a closed page finds its way back), in
        the shape of `GET /me/restores/{server_id}/{id}`. 404 when there is none."""
        session, _token = signed
        try:
            return await restores.status(db, session, server_id, None)
        except RecapError as err:
            raise restore_refusal(err) from None

    @app.get("/me/restores/{server_id}/{restore_id}", dependencies=[Depends(restore_enabled)])
    async def me_restore_status(server_id: int, restore_id: str, signed: Signed) -> dict[str, Any]:
        """Where the person's own restore stands, in the shared progress shape (stage, startedAt,
        updatedAt, serverNow, state, reason, done/total for the writing), with `name`, `replacing`,
        `partsWanted`, `partsReceived`, `campaign` (once it is made), `leftOut`, `expiresAt`."""
        session, _token = signed
        try:
            return await restores.status(db, session, server_id, restore_id)
        except RecapError as err:
            raise restore_refusal(err) from None

    @app.delete(
        "/me/restores/{server_id}/{restore_id}",
        status_code=204,
        dependencies=[Depends(restore_enabled)],
    )
    async def me_restore_cancel(server_id: int, restore_id: str, signed: Signed) -> Response:
        """Take a restore back before the bot starts it, or clear one that has ended."""
        session, _token = signed
        try:
            await restores.cancel(db, session, server_id, restore_id)
        except RecapError as err:
            raise restore_refusal(err) from None
        return Response(status_code=204)

    @app.get("/me/campaigns/{ref}/backup/{backup_id}/file/{n}")
    async def me_campaign_backup_part(ref: str, backup_id: str, n: int, signed: Signed) -> Response:
        """One transcripts file of the copy (#2772), once; removed as it is sent. The status lists
        the numbers still waiting. Same care as the main file: no store, a download."""
        session, _token = signed
        try:
            raw, name = await campaign_backup.fetch_part(db, session, ref, backup_id, n)
        except RecapError as err:
            status, detail = backup_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        safe = re.sub(r"[^A-Za-z0-9._-]", "-", name)[:160] or "transcripts.dmbot.json.gz"
        return Response(
            raw,
            media_type="application/gzip",
            headers={
                "Content-Disposition": f'attachment; filename="{safe}"',
                "Cache-Control": "no-store",
            },
        )

    @app.post("/me/campaigns/{ref}/settings", status_code=202)
    async def me_campaign_setting(ref: str, signed: Signed, request: Request) -> dict[str, str]:
        """One choice for the campaign's settings (#2463): who can see the DM screen, how much
        DMbot says, how long transcripts are kept. DM only, re-checked by the bot when it applies
        it. The answer is polled at `.../settings/answers/{answer}`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {
                "answer": await campaign_settings.queue_setting(
                    db,
                    session,
                    ref,
                    body,
                    co_dms_on=settings.co_dms_on,
                    pause_on=settings.pause_on,
                    story_mode_on=settings.story_mode_on,
                    invite_on=settings.invite_on,
                    rulesets_on=settings.rulesets_on,
                )
            }
        except RecapError as err:
            status, detail = setting_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/optional-rules")
    async def me_campaign_optional_rules(ref: str, signed: Signed) -> dict[str, Any]:
        """The optional rules that apply to the campaign's main rules and which are on (#2753), for
        its DMs only: `{main, rules: [{id, book, name, summary, on, changed}], note, default}`.
        A player or another campaign's DM gets 403 `not_allowed`; a bad address 404."""
        session, _token = signed
        try:
            return await optional_rules.read_rules(db, session, ref)
        except RecapError as err:
            status, detail = setting_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/settings/answers/{answer}")
    async def me_campaign_setting_answer(ref: str, answer: str, signed: Signed) -> dict[str, Any]:
        """Where the signed-in DM's own choice stands: waiting, working, done or failed (with
        why, and the words Discord would say)."""
        session, _token = signed
        try:
            return await campaign_settings.read_setting(db, session, ref, answer)
        except RecapError as err:
            status, detail = setting_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/game-masters")
    async def me_campaign_game_masters(ref: str, signed: Signed) -> dict[str, Any]:
        """The campaign's game masters (#2768), for its DMs only: `{max, gameMasters: [{userId,
        name, plan, you}]}`. A player or another campaign's DM gets 403 `not_allowed`; a bad
        address 404."""
        session, _token = signed
        if not settings.co_dms_on:  # off until the bot can apply a change (#2768)
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await game_masters.read_game_masters(db, session, ref)
        except RecapError as err:
            status, detail = setting_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/game-masters/candidates")
    async def me_campaign_game_master_candidates(
        ref: str, signed: Signed, q: str = ""
    ) -> dict[str, Any]:
        """Who a DM can offer as one more game master, searched by name (#2768): `{people:
        [{userId, name}]}`, at most 25, the campaign's own people and the server's members who
        agreed to be recorded. DM only, as the list."""
        session, _token = signed
        if not settings.co_dms_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await game_masters.read_candidates(db, session, ref, q)
        except RecapError as err:
            status, detail = setting_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/channel-scope")
    async def me_campaign_channel_scope(ref: str, signed: Signed) -> dict[str, Any]:
        """Who can see the campaign's channels (#3894): `{visibility: "people" | "everyone"}`, and
        for a DM also `{max, byHand: [{userId, name}]}`. Anyone who may not read the campaign's
        transcripts gets 404. Changes go through the settings queue."""
        session, _token = signed
        try:
            return await channel_scope.read_scope(db, session, ref)
        except RecapError as err:
            status, detail = setting_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/channel-scope/candidates")
    async def me_campaign_channel_scope_candidates(
        ref: str, signed: Signed, q: str = ""
    ) -> dict[str, Any]:
        """Who a DM can add to the list, searched by name (#3894): `{people: [{userId, name}]}`,
        at most 25, server members DMbot has seen. DM only, as the list."""
        session, _token = signed
        try:
            return await channel_scope.read_candidates(db, session, ref, q)
        except RecapError as err:
            status, detail = setting_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/names")
    async def me_campaign_names(ref: str, signed: Signed) -> dict[str, Any]:
        """The campaign's confirmed public names with the narrator's spelling (#1451). DM only; a
        player or another campaign's DM gets "not found". Never a secret name or a person."""
        session, _token = signed
        try:
            return {"names": await list_names(db, session, ref)}
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.put("/me/campaigns/{ref}/names/{alias_id}/said-as")
    async def me_campaign_name_said_as(
        ref: str, alias_id: str, signed: Signed, request: Request
    ) -> dict[str, bool]:
        """Set or clear how the narrator says one name: `{"saidAs": "Kah-zeth"}` or `null`."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        # The key must be there: a body without it is a mistake, not a request to clear.
        said = body.get("saidAs") if isinstance(body, dict) and "saidAs" in body else 0
        if said is not None and not isinstance(said, str):
            raise HTTPException(status_code=422, detail="bad_text")
        try:
            await set_said_as(db, session, ref, alias_id, said)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return {"ok": True}

    @app.post("/me/campaigns/{ref}/names/{alias_id}/said-as/suggest")
    async def me_campaign_name_said_as_suggest(
        ref: str, alias_id: str, signed: Signed
    ) -> dict[str, str]:
        """DMbot's suggestion for how to say one name (#3806): `{"suggestion": "Kah-zeth"}`, or an
        empty one when it has none. Not saved: the DM presses Save. DM only."""
        session, _token = signed
        # A press is a paid AI call: the same per-person limit as the meaning search.
        taken = said_as_limit.take(f"user-{session.user_id}")
        if taken != "ok":
            raise HTTPException(status_code=429, detail="slow_down" if taken == "wait" else "busy")
        try:
            said = await suggest_said_as(
                db,
                session,
                ref,
                alias_id,
                said_as_ai,
                now=clock(),
                enforce_plans=settings.enforce_plans,
            )
        except RecapError as err:
            said_as_limit.give_back(f"user-{session.user_id}")  # a refused press costs no turn
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return {"suggestion": said}

    @app.post("/me/campaigns/{ref}/names/{alias_id}/said-as/from-voice")
    async def me_campaign_name_said_as_from_voice(
        ref: str, alias_id: str, signed: Signed, request: Request
    ) -> Any:
        """🎤 Say it (#2316): the body is one short clip (webm, ogg or wav, at most 1 MB and 10
        seconds). The bot turns it into a respelling on this server and clears the clip as it
        writes the answer; this waits up to 20 seconds and answers `{respelling, ipa}`, or 202
        `{id}` to poll. `voice_off` when it is switched off or the plan has no narration."""
        session, _token = signed
        # Stop reading at the limit: a body bigger than a clip is refused without being kept.
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_CLIP_BYTES:
            raise HTTPException(status_code=413, detail="too_big")
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_CLIP_BYTES:
                raise HTTPException(status_code=413, detail="too_big")
        try:
            heard = await queue_listen(
                db,
                session,
                ref,
                alias_id,
                bytes(body),
                request.headers.get("content-type"),
                voice_on=settings.said_as_voice_on,
                now=clock(),
                enforce_plans=settings.enforce_plans,
            )
            answer = await wait_for_answer(lambda: read_listen(db, session, ref, heard))
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        if answer is None:
            return JSONResponse({"id": heard}, status_code=202)
        if answer["state"] == "failed":
            status, detail = recap_refusals.get(answer["error"], (503, "server"))
            raise HTTPException(status_code=status, detail=detail)
        return {"respelling": answer["respelling"], "ipa": answer["ipa"]}

    @app.get("/me/campaigns/{ref}/names/{alias_id}/said-as/from-voice/{heard}")
    async def me_campaign_name_said_as_heard(
        ref: str, alias_id: str, heard: str, signed: Signed
    ) -> dict[str, Any]:
        """Where one clip stands (for the page, when the answer took longer than the first wait).
        Only the DM who sent it can read it; never the clip."""
        session, _token = signed
        try:
            return await read_listen(db, session, ref, heard)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/names/{alias_id}/said-as/hear")
    async def me_campaign_name_hear(
        ref: str, alias_id: str, signed: Signed, request: Request
    ) -> dict[str, str]:
        """🔊 Hear it (#3807): queue the box's words, possibly unsaved, to be said in the recap
        narrator's voice: `{"text": "Kah-zeth"}` answers `{"id": ...}` to poll. The key stays with
        the bot, so this only queues. `voice_off` when narration is not set up or the owner's plan
        has none (the page falls back to the browser's voice); 429 `too_soon` past 20 a minute."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        words = body.get("text") if isinstance(body, dict) else None
        try:
            press = await queue_hear(
                db,
                session,
                ref,
                alias_id,
                words,
                audio_on=settings.recap_audio_on,
                now=clock(),
                enforce_plans=settings.enforce_plans,
            )
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return {"id": press}

    @app.get("/me/campaigns/{ref}/names/{alias_id}/said-as/hear/{press}")
    async def me_campaign_name_hear_read(
        ref: str, alias_id: str, press: str, signed: Signed
    ) -> dict[str, Any]:
        """Where one press of Hear it stands, and the clip once it is done (base64 WAV, handed
        over once). Only the DM who pressed can read it."""
        session, _token = signed
        try:
            return await read_hear(db, session, ref, press)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/recap-choices")
    async def me_recap_choices(ref: str, signed: Signed) -> dict[str, Any]:
        """The DM's three recap choices for a campaign (#1468). DM only; anyone else gets "not
        found"."""
        session, _token = signed
        try:
            return await read_choices(
                db,
                session,
                ref,
                now=clock(),
                enforce_plans=settings.enforce_plans,
                audio_on=settings.recap_audio_on,
                audio_allowed=settings.recap_audio_per_month,
            )
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/recap-choices")
    async def me_recap_choice(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        """Change one choice: `{"which": "text"|"audio"|"email", "on": true|false}` (#1468)."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        which = body.get("which") if isinstance(body, dict) else None
        on = body.get("on") if isinstance(body, dict) else None
        if not isinstance(which, str) or not isinstance(on, bool):
            raise HTTPException(status_code=422, detail="bad_choice")
        try:
            return await set_choice(
                db, session, ref, which, on, now=clock(), enforce_plans=settings.enforce_plans
            )
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # A campaign's session transcripts, for the campaign's people (#1501, #3891): shared by the
    # project's rule, so not DM-only; anyone in the server only when the campaign's channels are
    # open to everyone. The words are the same text Discord's download carries.
    @app.get("/me/transcripts")
    async def me_transcript_campaigns(signed: Signed) -> dict[str, Any]:
        """The campaigns with a saved transcript in the person's servers (those the plan rule lets
        them read)."""
        session, _token = signed
        return {
            "campaigns": await transcript_pages.list_campaigns(
                db, session, now=clock(), enforce_plans=settings.enforce_plans
            )
        }

    # Importing older sessions (#2105): DMs of the campaign only (the doors check), paid plans only.
    # The files travel in the JSON body as text ({name, text}); nothing is kept or logged.
    # Importing is the heaviest thing the API does: a few a minute for a person is plenty.
    import_limit = RateLimit(60, count=6)

    async def imports_enabled(ref: str) -> None:
        """Off by default (DMBOT_IMPORTS): the routes do not exist for anyone until dev1 has
        checked a real import. DMBOT_IMPORTS_SERVERS turns them on for chosen servers alone
        (#2259); the server comes from the address, so a server that is off costs no lookup."""
        try:
            guild_id, _ = imports.ref_parts(ref)
        except RecapError:
            raise HTTPException(status_code=404, detail="not_found") from None
        if not settings.imports_enabled_for(guild_id):
            raise HTTPException(status_code=404, detail="not_found")

    async def import_body(request: Request, session: Session) -> dict[str, Any]:
        """The JSON body, read with a running size cap (a declared length is not trusted) and
        parsed away from the event loop. Counted per account before anything is read."""
        key = f"import:{session.user_id}"
        if import_limit.take(key) != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        length = request.headers.get("content-length", "")
        if length.isdecimal() and int(length) > imports.MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="too_big")
        chunks: list[bytes] = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > imports.MAX_BODY_BYTES:
                raise HTTPException(status_code=413, detail="too_big")
            chunks.append(chunk)
        try:
            body = await asyncio.to_thread(json.loads, b"".join(chunks))
        except ValueError:
            raise HTTPException(status_code=422, detail="bad_files") from None
        if not isinstance(body, dict):
            raise HTTPException(status_code=422, detail="bad_files")
        return body

    def import_refusal(err: RecapError) -> HTTPException:
        status, detail = recap_refusals.get(err.code, (404, "not_found"))
        return HTTPException(status_code=status, detail=detail)

    @app.post("/me/campaigns/{ref}/imports/preview", dependencies=[Depends(imports_enabled)])
    async def me_import_preview(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        session, _token = signed
        try:  # the DM and the plan come first: nothing is read for anyone who may not import
            await imports.authorize(
                db, session, ref, outside=settings.outside_engine,
                now=int(clock()), enforce_plans=settings.enforce_plans,
            )  # fmt: skip
        except RecapError as err:
            raise import_refusal(err) from None
        body = await import_body(request, session)
        try:
            return await imports.preview(
                db, session, ref, body.get("files"), links=body.get("links"),
                outside=settings.outside_engine, now=int(clock()),
                enforce_plans=settings.enforce_plans, site_recaps_on=settings.recaps_on,
            )  # fmt: skip
        except RecapError as err:
            raise import_refusal(err) from None

    @app.get("/me/campaigns/{ref}/imports/members", dependencies=[Depends(imports_enabled)])
    async def me_import_members(ref: str, signed: Signed, q: str = "") -> dict[str, Any]:
        session, _token = signed
        try:
            return await imports.search_members(
                db, session, ref, q, outside=settings.outside_engine,
                now=int(clock()), enforce_plans=settings.enforce_plans,
            )  # fmt: skip
        except RecapError as err:
            raise import_refusal(err) from None

    @app.get("/me/campaigns/{ref}/imports/consent", dependencies=[Depends(imports_enabled)])
    async def me_import_consent(ref: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:  # only a DM of the campaign (on a plan that imports) is shown the words
            await imports.authorize(
                db, session, ref, outside=settings.outside_engine,
                now=int(clock()), enforce_plans=settings.enforce_plans,
            )  # fmt: skip
        except RecapError as err:
            raise import_refusal(err) from None
        return imports.consent_words(
            cloud=settings.outside_engine is not None,
            company="Deepgram" if settings.outside_engine == "deepgram" else None,
        )

    @app.get("/me/campaigns/{ref}/speakers", dependencies=[Depends(imports_enabled)])
    async def me_speakers(ref: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await imports.speakers(
                db, session, ref, outside=settings.outside_engine,
                now=int(clock()), enforce_plans=settings.enforce_plans,
            )  # fmt: skip
        except RecapError as err:
            raise import_refusal(err) from None

    @app.post(
        "/me/campaigns/{ref}/speakers/{speaker}/remove",
        status_code=202,
        dependencies=[Depends(imports_enabled)],
    )
    async def me_speaker_remove(ref: str, speaker: str, signed: Signed) -> dict[str, Any]:
        """Ask the bot to remove one speaker's lines from this campaign (#3305): `{status, id}`,
        the same id again while one is open. 403 not a DM, 409 `nothing` when they have no lines
        here, 429 `too_soon`. This campaign only; another campaign's lines of the same person are
        not touched."""
        session, _token = signed
        try:
            return await imports.remove_speaker(
                db, session, ref, speaker, outside=settings.outside_engine,
                now=int(clock()), enforce_plans=settings.enforce_plans,
            )  # fmt: skip
        except RecapError as err:
            raise import_refusal(err) from None

    @app.get(
        "/me/campaigns/{ref}/speakers/removals/{removal_id}",
        dependencies=[Depends(imports_enabled)],
    )
    async def me_speaker_removal(ref: str, removal_id: str, signed: Signed) -> dict[str, Any]:
        """Where a removal stands, in the shared progress shape, with counts once done (#3305)."""
        session, _token = signed
        try:
            return await imports.speaker_removal(
                db, session, ref, removal_id, outside=settings.outside_engine, now=int(clock())
            )
        except RecapError as err:
            raise import_refusal(err) from None

    @app.post("/me/campaigns/{ref}/imports/check", dependencies=[Depends(imports_enabled)])
    async def me_import_check(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        session, _token = signed
        try:  # the DM and the plan come first: nothing is read for anyone who may not import
            await imports.authorize(
                db, session, ref, outside=settings.outside_engine,
                now=int(clock()), enforce_plans=settings.enforce_plans,
            )  # fmt: skip
        except RecapError as err:
            raise import_refusal(err) from None
        body = await import_body(request, session)
        try:
            return await imports.check(
                db, session, ref, body.get("files"), body.get("mapping"),
                links=body.get("links"), outside=settings.outside_engine, now=int(clock()),
                enforce_plans=settings.enforce_plans,
            )  # fmt: skip
        except RecapError as err:
            raise import_refusal(err) from None

    @app.post(
        "/me/campaigns/{ref}/imports", status_code=202, dependencies=[Depends(imports_enabled)]
    )
    async def me_import(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        session, _token = signed
        try:  # the DM and the plan come first: nothing is read for anyone who may not import
            await imports.authorize(
                db, session, ref, outside=settings.outside_engine,
                now=int(clock()), enforce_plans=settings.enforce_plans,
            )  # fmt: skip
        except RecapError as err:
            raise import_refusal(err) from None
        body = await import_body(request, session)
        try:
            return await imports.confirm(
                db, session, ref, body.get("files"), body.get("plan"),
                links=body.get("links"), outside=settings.outside_engine, now=int(clock()),
                enforce_plans=settings.enforce_plans, site_recaps_on=settings.recaps_on,
            )  # fmt: skip
        except RecapError as err:
            raise import_refusal(err) from None

    @app.get("/me/campaigns/{ref}/imports/{import_id}", dependencies=[Depends(imports_enabled)])
    async def me_import_progress(ref: str, import_id: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await imports.progress(
                db, session, ref, import_id, outside=settings.outside_engine
            )
        except RecapError as err:
            raise import_refusal(err) from None

    @app.get("/me/campaigns/{ref}/pc-icons/{entity_id}/picture")
    async def me_pc_icon_picture(ref: str, entity_id: str, request: Request) -> Response:
        """The picture a character's icon is (#3623), for a signed-in member of the campaign's
        server, while the picture is still kept and not the DM's alone. The small preview's bytes
        are sent by the website itself (private cache, at most `PREVIEW_MAX_BYTES`), so the page
        needs no other image host; full pictures keep the signed redirect. Anyone else, no picture,
        or one that cannot be read gets the one `not_found`. The picture's public code is never
        involved."""
        shared_gate(request, picture_limit)
        headers = {
            "Cache-Control": "private, max-age=300",
            "X-Robots-Tag": "noindex, nofollow",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
        }
        token = request.cookies.get(session_cookie)
        viewer = await sessions.find(db, token, now=clock()) if token else None
        sign = picture_signer()
        data: bytes | None = None
        kind: str | None = None
        if viewer is not None and sign is not None:
            try:
                keys = await pc_icons.file_keys(db, viewer, ref, entity_id)
            except RecapError:
                keys = None
            if keys is not None:
                key = keys[1] or keys[0]
                kind = pc_icons.content_type(key)
                data = await pc_icons.fetch_bytes(sign(key)) if kind is not None else None
        if data is None or kind is None:
            raise HTTPException(status_code=404, detail="not_found", headers=headers)
        return Response(content=data, media_type=kind, headers=headers)

    @app.post("/me/campaigns/{ref}/pc-icons/{entity_id}")
    async def me_pc_icon(
        ref: str, entity_id: str, signed: Signed, request: Request
    ) -> dict[str, Any]:
        """Choose a player character's Story Graph icon (#3621): `{choice: "default" | "discord" |
        "dndbeyond" | "hidden"}`, or `{choice: "custom", picture: <a kept picture's id>}` (#3623).
        The campaign's DM or the character's own player only (decided in SQL); one instant write,
        answered `{previous, now}` (and `previousPicture`) for the page's Undo."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return await pc_icons.set_icon(db, session, ref, entity_id, body)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post(
        "/me/campaigns/{ref}/imports/{import_id}/clock",
        status_code=202,
        dependencies=[Depends(imports_enabled)],
    )
    async def me_import_clock(
        ref: str, import_id: str, signed: Signed, request: Request
    ) -> dict[str, str]:
        """The DM's answer to the clock offer of an imported session (#3199): Set it or Not now,
        queued for the bot (one quick write, no stage). The page reads the import's progress to
        see how it ended."""
        session, _token = signed
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return {"answer": await import_clock.choose(db, session, ref, import_id, body)}
        except RecapError as err:
            raise import_refusal(err) from None

    @app.get("/me/campaigns/{ref}/transcripts")
    async def me_transcripts(ref: str, signed: Signed) -> dict[str, Any]:
        """The campaign's sessions that have lines, newest first."""
        session, _token = signed
        try:
            return await transcript_pages.list_sessions(
                db, session, ref, now=clock(), enforce_plans=settings.enforce_plans
            )
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/timeline")
    async def me_timeline(ref: str, signed: Signed) -> dict[str, Any]:
        """The campaign's sessions in order with their recaps and the names shown at the table
        (#2462). The campaign's people read it (#3891); a game master sees more recaps."""
        session, _token = signed
        try:
            return await timeline.read_timeline(
                db, session, ref, now=clock(), enforce_plans=settings.enforce_plans
            )
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/transcripts/{number}")
    async def me_transcript(
        ref: str, number: int, signed: Signed, version: str = "cleaned", offset: int = 0
    ) -> dict[str, Any]:
        """One session to read: `?version=cleaned` (the default) or `heard`, a page of lines from
        `?offset=` (the answer's `next` is the offset of the following page)."""
        session, _token = signed
        try:
            return await transcript_pages.read_session(
                db,
                session,
                ref,
                number,
                version,
                now=clock(),
                enforce_plans=settings.enforce_plans,
                offset=offset,
            )
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/transcripts/{number}/stretch")
    async def me_transcript_stretch(
        ref: str, number: int, speaker: str, fromMs: int, toMs: int, signed: Signed
    ) -> dict[str, Any]:
        """The as-heard words of one stretch the off-topic filter skipped (#2567), for anyone who
        may read the session's as-heard file."""
        session, _token = signed
        try:
            return await transcript_pages.stretch(
                db,
                session,
                ref,
                number,
                speaker,
                fromMs,
                toMs,
                now=clock(),
                enforce_plans=settings.enforce_plans,
            )
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/transcripts/{number}/put-back")
    async def me_transcript_put_back(
        ref: str, number: int, request: Request, signed: Signed
    ) -> dict[str, Any]:
        """A DM puts a skipped stretch back into the cleaned transcript (#2567)."""
        return await _choose_stretch(ref, number, await small_json(request), signed, True)

    @app.post("/me/campaigns/{ref}/transcripts/{number}/leave-out")
    async def me_transcript_leave_out(
        ref: str, number: int, request: Request, signed: Signed
    ) -> dict[str, Any]:
        """A DM leaves a stretch out again (the undo of put-back, #2567)."""
        return await _choose_stretch(ref, number, await small_json(request), signed, False)

    async def _choose_stretch(
        ref: str, number: int, body: dict[str, Any], signed: Any, put_back: bool
    ) -> dict[str, Any]:
        session, _token = signed
        speaker, from_ms, to_ms = body.get("speaker"), body.get("fromMs"), body.get("toMs")
        if (
            not isinstance(speaker, str)
            or type(from_ms) is not int
            or type(to_ms) is not int  # (a JSON true is an int in Python)
        ):
            raise HTTPException(status_code=422, detail="bad_choice")
        try:
            return await transcript_pages.choose(
                db,
                session,
                ref,
                number,
                speaker,
                from_ms,
                to_ms,
                put_back=put_back,
                now=clock(),
                enforce_plans=settings.enforce_plans,
            )
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    line_fix_refusals = {
        "bad_text": (400, "bad_text"),
        "same": (400, "same"),
        "bad_choice": (422, "bad_choice"),
        "not_yours": (403, "not_yours"),
        "not_recorded": (403, "not_recorded"),
        "not_found": (404, "not_found"),
        "open": (409, "open"),  # this line already has a fix waiting for the DM
        "many": (409, "many"),  # three of this person's fixes are waiting
        "no_dm_screen": (409, "no_dm_screen"),
        "queue_full": (429, "queue_full"),  # twenty waiting in the campaign: a flood guard only
    }

    @app.post("/me/campaigns/{ref}/transcripts/{number}/fix", status_code=202)
    async def me_transcript_fix(
        ref: str, number: int, request: Request, signed: Signed
    ) -> dict[str, str]:
        """Fix one spoken line (#2858): the line's own speaker suggests new words for the DM to
        check, a DM of the campaign rewrites any spoken line. `{answer, mode}`; poll
        `.../fix/{answer}`. 404 while DMBOT_WEB_LINE_FIX is off."""
        session, _token = signed
        if not settings.line_fix_on:
            raise HTTPException(status_code=404, detail="not_found")
        body = await small_json(request)
        speaker, started, text = body.get("speaker"), body.get("startedMs"), body.get("text")
        if not isinstance(speaker, str) or type(started) is not int or not isinstance(text, str):
            raise HTTPException(status_code=422, detail="bad_choice")
        try:
            made = await line_fixes.request(
                db,
                session,
                ref,
                number,
                speaker,
                started,
                text,
                now=clock(),
                enforce_plans=settings.enforce_plans,
            )
        except RecapError as err:
            status, detail = line_fix_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return {"answer": made["id"], "mode": made["mode"]}

    @app.get("/me/campaigns/{ref}/transcripts/{number}/fix/{answer}")
    async def me_transcript_fix_status(
        ref: str, number: int, answer: str, signed: Signed
    ) -> dict[str, Any]:
        """Where the person's own fix stands, in the shared progress shape (#2858), with `result`
        ("sent" or "changed") once it is done."""
        session, _token = signed
        if not settings.line_fix_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await line_fixes.status(
                db,
                session,
                ref,
                number,
                answer,
                now=clock(),
                enforce_plans=settings.enforce_plans,
            )
        except RecapError:
            raise HTTPException(status_code=404, detail="not_found") from None

    # What DMbot holds of the DM's adventure (#3694 slice A): read-only, a DM of the campaign
    # only. 404 while DMBOT_WEB_ADVENTURE is off. Counts and the DM's file names, never a word of
    # the book.
    @app.get("/me/campaigns/{ref}/adventure")
    async def me_adventure(ref: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        if not settings.adventure_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await adventure.held(db, session, ref)
        except RecapError:
            raise HTTPException(status_code=404, detail="not_found") from None

    # What was read from it (#3694 slice B), 50 lines a page: the book's own words, so a DM of the
    # campaign only, never logged. 404 while DMBOT_WEB_ADVENTURE is off.
    @app.get("/me/campaigns/{ref}/adventure/read")
    async def me_adventure_read(ref: str, signed: Signed, offset: int = 0) -> dict[str, Any]:
        session, _token = signed
        if not settings.adventure_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await adventure.read_nodes(db, session, ref, offset)
        except RecapError:
            raise HTTPException(status_code=404, detail="not_found") from None

    # Remove one file of the adventure (#3694 slice C): queued for the bot, one confirmation on
    # the page. Poll the removal. 404 while DMBOT_WEB_ADVENTURE is off, and for a file or a
    # campaign that is not the caller's.
    @app.post("/me/campaigns/{ref}/adventure/{document}/remove", status_code=202)
    async def me_adventure_remove(ref: str, document: str, signed: Signed) -> dict[str, str]:
        session, _token = signed
        if not settings.adventure_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return {"removal": await adventure.remove(db, session, ref, document)}
        except RecapError:
            raise HTTPException(status_code=404, detail="not_found") from None

    @app.get("/me/campaigns/{ref}/adventure/removals/{removal}")
    async def me_adventure_removal(ref: str, removal: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        if not settings.adventure_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await adventure.removal(db, session, ref, removal)
        except RecapError:
            raise HTTPException(status_code=404, detail="not_found") from None

    # Give a file for the adventure (#3694 slice D): the file itself is the body, its name is the
    # `name` query. A DM of the campaign only, checked before any of the body is read; staged in
    # the same bucket as a lore PDF and read by the bot. Poll `.../adventure/gives/{id}`.
    give_refusals = {
        "bad_file": (400, "bad_file"),
        "uploads_off": (503, "uploads_off"),
        "failed": (502, "failed"),
        "not_on": (409, "not_on"),
        "too_many": (409, "too_many"),
        "busy": (409, "busy"),
        "too_soon": (429, "too_soon"),
    }

    @app.post("/me/campaigns/{ref}/adventure/give", status_code=202)
    async def me_adventure_give(
        ref: str, request: Request, signed: Signed, name: str = ""
    ) -> dict[str, str]:
        session, _token = signed
        if not settings.adventure_on:
            raise HTTPException(status_code=404, detail="not_found")
        if pdf_upload_limit.take(f"user-{session.user_id}") != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        try:
            await lore_pdf.ensure_dm(db, session, ref)
        except RecapError:
            pdf_upload_limit.give_back(f"user-{session.user_id}")
            raise HTTPException(status_code=404, detail="not_found") from None
        limit = adventure.PDF_MAX_BYTES
        data = bytearray()
        too_big = HTTPException(status_code=413, detail="bad_file")
        try:
            if int(request.headers.get("content-length") or 0) > limit:
                raise too_big
            async for chunk in request.stream():
                data.extend(chunk)
                if len(data) > limit:
                    raise too_big  # (a body that lies about its length is cut off here)
        except ValueError:
            raise HTTPException(status_code=400, detail="bad_file") from None
        try:
            return {
                "give": await adventure.give(db, session, ref, upload_bucket, name, bytes(data))
            }
        except RecapError as err:
            if err.code in ("uploads_off", "not_on", "too_many", "busy"):
                pdf_upload_limit.give_back(f"user-{session.user_id}")
            status, detail = give_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/adventure/gives/{give_id}")
    async def me_adventure_giving(ref: str, give_id: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        if not settings.adventure_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await adventure.giving(db, session, ref, give_id)
        except RecapError:
            raise HTTPException(status_code=404, detail="not_found") from None

    # "Yes, read it" for one file (#3694 slice E): queued for the bot, which makes the plan check
    # and starts the read as Discord's button does. Poll `.../adventure/reads/{id}` for whether it
    # started; the read's own progress is the file's `read` in the adventure list.
    read_refusals = {
        "gone": (404, "not_found"),
        "not_readable": (409, "not_readable"),
        "already_read": (409, "already_read"),
        "busy": (409, "busy"),
        "too_soon": (429, "too_soon"),
    }

    @app.post("/me/campaigns/{ref}/adventure/{document}/read", status_code=202)
    async def me_adventure_read_start(ref: str, document: str, signed: Signed) -> dict[str, str]:
        session, _token = signed
        if not settings.adventure_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return {"read": await adventure.read(db, session, ref, document)}
        except RecapError as err:
            status, detail = read_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/adventure/reads/{read_id}")
    async def me_adventure_reading(ref: str, read_id: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        if not settings.adventure_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await adventure.reading(db, session, ref, read_id)
        except RecapError:
            raise HTTPException(status_code=404, detail="not_found") from None

    # Guide me for one file (#3694 slice F): queued for the bot, which answers with the same
    # function as Discord's 🧭. `job` is `read`, `pick` (with `chapter`) or `clear`. Poll
    # `.../adventure/guides/{id}`. The answer is the book's own names: a DM only, never logged.
    guide_refusals = {
        "gone": (404, "not_found"),
        "not_guide": (409, "not_guide"),
        "bad_job": (400, "bad_job"),
        "busy": (409, "busy"),
        "too_soon": (429, "too_soon"),
    }

    @app.post("/me/campaigns/{ref}/adventure/{document}/guide", status_code=202)
    async def me_adventure_guide(
        ref: str, document: str, signed: Signed, job: str = "read", chapter: str = ""
    ) -> dict[str, str]:
        session, _token = signed
        if not settings.adventure_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return {"guide": await adventure.guide(db, session, ref, document, job, chapter)}
        except RecapError as err:
            status, detail = guide_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/adventure/guides/{guide_id}")
    async def me_adventure_guiding(ref: str, guide_id: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        if not settings.adventure_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await adventure.guiding(db, session, ref, guide_id)
        except RecapError:
            raise HTTPException(status_code=404, detail="not_found") from None

    # Match to files (#3694 G1, G2): queued for the bot, which does what Discord's 🔗 does.
    # The body is `{"job": "suggest"}`; `{"job": "decide", "picks": [[book id, table id, "same" |
    # "not_same"], ...]}` (at most ten); `{"job": "undo", "source": <a write job's id>}`; or, for
    # one table entry, `{"job": "options", "entity": id, "skip": n}` and `{"job": "pick" |
    # "unpick", "entity": id, "plan": id}`. Poll `.../adventure/matches/{id}`. The answer holds the
    # book's and the table's names: a DM only.
    match_refusals = {
        "not_on": (409, "not_on"),
        "bad_job": (400, "bad_job"),
        "nothing_to_undo": (409, "nothing_to_undo"),
        "busy": (409, "busy"),
        "too_soon": (429, "too_soon"),
    }

    @app.post("/me/campaigns/{ref}/adventure/matches", status_code=202)
    async def me_adventure_match(ref: str, body: dict[str, Any], signed: Signed) -> dict[str, str]:
        session, _token = signed
        if not settings.adventure_on:
            raise HTTPException(status_code=404, detail="not_found")
        job, source, raw = body.get("job"), body.get("source", ""), body.get("picks", [])
        if job in adventure.ENTRY_JOBS:  # one table entry: options, pick or unpick (slice G2)
            entity, plan, skip = body.get("entity"), body.get("plan", ""), body.get("skip", 0)
            if (
                not isinstance(entity, str)
                or not isinstance(plan, str)
                or not isinstance(skip, int)
                or isinstance(skip, bool)
            ):
                raise HTTPException(status_code=400, detail="bad_job")
            try:
                made = await adventure.match_entry(db, session, ref, str(job), entity, plan, skip)
            except RecapError as err:
                status, detail = match_refusals.get(err.code, (404, "not_found"))
                raise HTTPException(status_code=status, detail=detail) from None
            return {"match": made}
        picks: list[tuple[str, str, str]] = []
        if not isinstance(job, str) or not isinstance(source, str) or not isinstance(raw, list):
            raise HTTPException(status_code=400, detail="bad_job")
        for item in raw:
            if (
                not isinstance(item, list)
                or len(item) != 3
                or not all(isinstance(part, str) for part in item)
            ):
                raise HTTPException(status_code=400, detail="bad_job")
            picks.append((item[0], item[1], item[2]))
        try:
            return {"match": await adventure.match(db, session, ref, job, picks, source)}
        except RecapError as err:
            status, detail = match_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/adventure/matches/{match_id}")
    async def me_adventure_matching(ref: str, match_id: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        if not settings.adventure_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await adventure.matching(db, session, ref, match_id)
        except RecapError:
            raise HTTPException(status_code=404, detail="not_found") from None

    # A connection said in the DM's own words (#2940 slice C): queued for the bot, which reads it,
    # shows proposals, and writes only what the DM confirms. 404 while DMBOT_WEB_CONNECTION_SAID is
    # off. The DM's words are never logged.
    connection_read_refusals = {
        "bad_text": (400, "bad_text"),
        "bad_choice": (422, "bad_choice"),
        "busy": (409, "busy"),  # a read of this campaign is running
        "hour_full": (429, "hour_full"),  # ten reads this hour
        "not_ready": (409, "not_ready"),
        "not_found": (404, "not_found"),
    }

    def connection_said_gate() -> None:
        if not settings.connection_said_on:
            raise HTTPException(status_code=404, detail="not_found")

    @app.post("/me/campaigns/{ref}/connections/read", status_code=202)
    async def me_connection_read(ref: str, request: Request, signed: Signed) -> dict[str, str]:
        """Read the DM's words about two entries: `{a, b, text, edit?}`. `{answer}`; poll
        `.../connections/read/{answer}`."""
        session, _token = signed
        connection_said_gate()
        body = await small_json(request)
        try:
            return {"answer": await connection_reads.request(db, session, ref, body)}
        except RecapError as err:
            status, detail = connection_read_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/connections/read/{answer}")
    async def me_connection_read_status(ref: str, answer: str, signed: Signed) -> dict[str, Any]:
        """Where the DM's own read stands, in the shared progress shape, with the proposals once
        it is ready."""
        session, _token = signed
        connection_said_gate()
        try:
            return await connection_reads.status(db, session, ref, answer)
        except RecapError:
            raise HTTPException(status_code=404, detail="not_found") from None

    @app.post("/me/campaigns/{ref}/connections/read/{answer}/use", status_code=202)
    async def me_connection_use(
        ref: str, answer: str, request: Request, signed: Signed
    ) -> dict[str, str]:
        """Use this: `{picks, who, characters}`. Poll the same address as the read."""
        session, _token = signed
        connection_said_gate()
        body = await small_json(request)
        try:
            await connection_reads.use(db, session, ref, answer, body)
        except RecapError as err:
            status, detail = connection_read_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return {"answer": answer}

    @app.post("/me/campaigns/{ref}/connections/read/{answer}/undo", status_code=202)
    async def me_connection_undo(ref: str, answer: str, signed: Signed) -> dict[str, str]:
        """Undo what Use this wrote, whole. Poll the same address."""
        session, _token = signed
        connection_said_gate()
        try:
            await connection_reads.undo(db, session, ref, answer)
        except RecapError as err:
            status, detail = connection_read_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return {"answer": answer}

    @app.get("/me/campaigns/{ref}/transcripts/{number}/download")
    async def me_transcript_download(
        ref: str, number: int, signed: Signed, version: str = "cleaned"
    ) -> Response:
        """The same text file Discord's download button gives, `export.render`'s bytes."""
        session, _token = signed
        try:
            name, text = await transcript_pages.render(
                db,
                session,
                ref,
                number,
                version,
                now=clock(),
                enforce_plans=settings.enforce_plans,
            )
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return Response(
            text.encode("utf-8"),
            media_type="text/plain; charset=utf-8",
            # `name` is a slug of letters, digits and dashes (export.file_name): safe in a header.
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    @app.get("/me/campaigns/{ref}/transcripts/{number}/script")
    async def me_transcript_script(ref: str, number: int, signed: Signed) -> Response:
        """The session's theatrical script as a text file (#3244), for the campaign's DMs only: a
        player gets 403 `not_allowed`, a session with no script 404 `no_script`."""
        session, _token = signed
        try:
            name, text = await theatre_script.render_script(
                db, session, ref, number, now=clock(), enforce_plans=settings.enforce_plans
            )
        except RecapError as err:
            known = {"not_allowed": 403, "no_script": 404, "too_big": 413}
            code = err.code if err.code in known else "not_found"
            raise HTTPException(status_code=known.get(code, 404), detail=code) from None
        return Response(
            text.encode("utf-8"),
            media_type="text/plain; charset=utf-8",
            # `name` is a slug of letters, digits and dashes (theatre_script.file_name).
            headers={
                "Content-Disposition": f'attachment; filename="{name}"',
                "Cache-Control": "no-store",
            },
        )

    # The lineage and class questions waiting for the DM (#3946). DMs only.
    @app.get("/me/campaigns/{ref}/trait-offers")
    async def me_trait_offers(ref: str, signed: Signed) -> dict[str, Any]:
        """What the lore said about characters the campaign already has, waiting for a yes or no."""
        session, _token = signed
        try:
            return await trait_offers.waiting(db, session, ref)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/trait-offers/answer")
    async def me_trait_answer(ref: str, body: dict[str, Any], signed: Signed) -> JSONResponse:
        """Queue Yes (`keep`) or No (`never`) for one question; answers `{id}` to poll."""
        session, _token = signed
        try:
            made = await trait_offers.answer(
                db, session, ref, body.get("entity"), body.get("kind"), body.get("key"),
                body.get("answer"),
            )  # fmt: skip
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return JSONResponse({"id": made}, status_code=202)

    @app.get("/me/campaigns/{ref}/trait-offers/answer/{answer_id}")
    async def me_trait_answer_state(ref: str, answer_id: str, signed: Signed) -> dict[str, Any]:
        """Where one answer stands: the state, the error word, the change for Undo, the wait."""
        session, _token = signed
        try:
            return await trait_offers.read_answer(db, session, ref, answer_id)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # "Does Claude still have it?": a one-of-a-kind item two characters have (#4122). DMs only.
    @app.get("/me/campaigns/{ref}/hand-over-questions")
    async def me_hand_over_questions(ref: str, signed: Signed) -> dict[str, Any]:
        """The questions waiting: the item, who had it first, who has it now."""
        session, _token = signed
        try:
            return await hand_over.waiting(db, session, ref)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/hand-over-questions/answer")
    async def me_hand_over_answer(ref: str, body: dict[str, Any], signed: Signed) -> JSONResponse:
        """Queue `no`, `both` or `undo` (with `undoes`) for one question, named by `olderTie` and
        `newerTie`; answers `{id}` to poll."""
        session, _token = signed
        try:
            made = await hand_over.answer(
                db, session, ref, body.get("olderTie"), body.get("newerTie"), body.get("answer"),
                body.get("undoes"),
            )  # fmt: skip
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return JSONResponse({"id": made}, status_code=202)

    @app.get("/me/campaigns/{ref}/hand-over-questions/answer/{answer_id}")
    async def me_hand_over_answer_state(ref: str, answer_id: str, signed: Signed) -> dict[str, Any]:
        """Where one answer stands: the state, the error word, whether Undo is offered, the wait."""
        session, _token = signed
        try:
            return await hand_over.read_answer(db, session, ref, answer_id)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # What one upload or import added, for the Lore and Import pages' notice (#3879). DMs only.
    @app.get("/me/campaigns/{ref}/upload-notice")
    async def me_upload_notice(
        ref: str, kind: str, signed: Signed, source: str = Query(alias="id")
    ) -> dict[str, Any]:
        """The notice for one upload (`kind` lore or import, and its `id`): counts and times."""
        session, _token = signed
        try:
            return await upload_notice.read(db, session, ref, kind, source)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/upload-notice/undo")
    async def me_upload_undo(ref: str, body: dict[str, Any], signed: Signed) -> JSONResponse:
        """Queue "Undo this upload" for one upload (`kind`, `id`); answers `{id}` to poll."""
        session, _token = signed
        try:
            made = await upload_notice.undo(db, session, ref, body.get("kind"), body.get("id"))
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return JSONResponse({"id": made}, status_code=202)

    @app.get("/me/campaigns/{ref}/upload-notice/undo/{undo_id}")
    async def me_upload_undo_state(ref: str, undo_id: str, signed: Signed) -> dict[str, Any]:
        """Where one undo stands: the state, the error word, how many changes it took back."""
        session, _token = signed
        try:
            return await upload_notice.read_undo(db, session, ref, undo_id)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # Who is this Discord ID? (#4225, point 5): a person picker's typed id, looked up by the bot in
    # the server; the page shows the name before the id is used. No campaign is touched.
    member_lookup_limit = RateLimit(60, count=30)  # questions asked: 30 a minute, per account

    @app.post("/me/member-lookup/{guild}")
    async def me_member_lookup(guild: int, body: dict[str, Any], signed: Signed) -> JSONResponse:
        """Ask who a typed Discord id is in this server; answers `{id}` to poll."""
        session, _token = signed
        if member_lookup_limit.take(f"member-lookup:{session.user_id}") != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        try:
            made = await member_lookup.ask(db, session, guild, body.get("id"))
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return JSONResponse({"id": made}, status_code=202)

    @app.get("/me/member-lookup/{guild}/{lookup_id}")
    async def me_member_lookup_state(guild: int, lookup_id: str, signed: Signed) -> dict[str, Any]:
        """Where the question stands: `state` (waiting, working, done, failed), `outcome` (found or
        not_here), the `name` once found and whether they have `agreed` to be recorded here."""
        session, _token = signed
        try:
            return await member_lookup.read(db, session, guild, lookup_id)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # The campaign start-up wizard (#3955, docs/WIZARD_DESIGN.md): a draft the steps fill in, kept
    # until Finish. Only the DM who started it (the doors check, in the server it was started in).
    # The website calls no AI: a document is only opened and counted (`wizard_check`), and the
    # campaign is made by the bot's finish run. Files travel in the JSON body as base64.
    wizard_limit = RateLimit(60, count=60)  # saving answers and adding documents, per account

    async def wizard_body(
        request: Request, session: Session, limit: int = wizard_check.MAX_SMALL_BODY_BYTES
    ) -> dict[str, Any]:
        """The JSON body, read with a running size cap (a declared length is not trusted) and
        parsed away from the event loop. Counted per account before anything is read. Only the
        request that adds a file takes the big cap (#4001)."""
        if wizard_limit.take(f"wizard:{session.user_id}") != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        length = request.headers.get("content-length", "")
        if length.isdecimal() and int(length) > limit:
            raise HTTPException(status_code=413, detail="too_big")
        chunks: list[bytes] = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise HTTPException(status_code=413, detail="too_big")
            chunks.append(chunk)
        try:
            body = await asyncio.to_thread(json.loads, b"".join(chunks) or b"{}")
        except ValueError:
            raise HTTPException(status_code=422, detail="bad_patch") from None
        if not isinstance(body, dict):
            raise HTTPException(status_code=422, detail="bad_patch")
        return body

    def wizard_refusal(err: RecapError) -> HTTPException:
        status, detail = recap_refusals.get(err.code, (404, "not_found"))
        return HTTPException(status_code=status, detail=detail)

    @app.get("/me/wizard/{guild}/members")
    async def me_wizard_members(guild: int, signed: Signed, q: str = "") -> dict[str, Any]:
        """Who a character's player can be (#4204): this server's members by Discord name, those
        who played with this DM here before first. This one server only."""
        session, _token = signed
        try:
            return {"members": await wizard.members(db, session, guild, q)}
        except RecapError as err:
            raise wizard_refusal(err) from None

    @app.get("/me/wizard/{guild}")
    async def me_wizard_get(guild: int, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            found = await wizard.get(db, session, guild)
        except RecapError as err:
            raise wizard_refusal(err) from None
        if not found:
            return {}
        # The worlds step 10 offers (#4292): names only, to the DM who started the draft; never in
        # the site's own files (Supervisor's condition 1 on #4173).
        return {
            **found,
            "answers": wizard.to_page(found["answers"]),
            "worldChoices": wizard.world_choices(),
        }

    @app.post("/me/wizard/{guild}")
    async def me_wizard_start(guild: int, signed: Signed, request: Request) -> dict[str, str]:
        session, _token = signed
        body = await wizard_body(request, session)
        try:
            if not await wizard.has_room(
                db, session, now=int(clock()), enforce_plans=settings.enforce_plans
            ):
                raise RecapError("no_room")
            await wizard.start(db, session, guild, str(body.get("name", "")))
        except RecapError as err:
            raise wizard_refusal(err) from None
        return {"status": "ok"}

    @app.put("/me/wizard/{guild}/step")
    async def me_wizard_step(guild: int, signed: Signed, request: Request) -> dict[str, str]:
        session, _token = signed
        body = await wizard_body(request, session)
        answers = body.get("answers")
        try:
            if not isinstance(answers, dict):
                raise RecapError("bad_patch")
            step = body.get("step")
            await wizard.update(
                db,
                session,
                guild,
                step,  # type: ignore[arg-type]
                wizard.from_page(answers),
            )
        except RecapError as err:
            raise wizard_refusal(err) from None
        return {"status": "ok"}

    @app.post("/me/wizard/{guild}/skip")
    async def me_wizard_skip(guild: int, signed: Signed, request: Request) -> dict[str, str]:
        session, _token = signed
        body = await wizard_body(request, session)
        try:
            await wizard.skip(db, session, guild, body.get("step"))  # type: ignore[arg-type]
        except RecapError as err:
            raise wizard_refusal(err) from None
        return {"status": "ok"}

    @app.post("/me/wizard/{guild}/documents")
    async def me_wizard_document_add(
        guild: int, signed: Signed, request: Request
    ) -> dict[str, Any]:
        """Check one document (an upload as base64, pasted text, or a Drive file's id) and keep it
        in its slot. Answers its name, pages, words and status; the text is never given back."""
        session, _token = signed
        body = await wizard_body(request, session, wizard_check.MAX_BODY_BYTES)
        slot, name = str(body.get("slot", "")), str(body.get("name", ""))
        try:
            if await wizard.get(db, session, guild) is None:  # the draft and the server first
                raise RecapError("no_draft")
            if body.get("drive_id"):
                source, checked = "drive", wizard_check.Checked("", 0, 0, "ok", "")
            elif "data" in body:
                data = body.get("data")
                if isinstance(data, str) and len(data) > wizard_check.base64_limit(name):
                    source, checked = "upload", wizard_check.too_big_file()  # (not decoded)
                else:
                    raw = wizard_check.decode(data)
                    if raw is None:
                        raise RecapError("bad_document")
                    source, checked = "upload", await wizard_check.check_file(name, raw)
            elif body.get("source") == "link":
                link = wizard_check.check_link(str(body.get("text", "")))
                if link is None:
                    raise RecapError("bad_document")
                source, checked = "link", link
            else:
                source, checked = "upload", wizard_check.check_text(str(body.get("text", "")))
            made = await wizard.add_document(
                db, session, guild, slot=slot, name=name, source=source,
                text=checked.text, drive_id=str(body.get("drive_id", "")),
                pages=checked.pages, words=checked.words, status=checked.status,
                reason=checked.reason,
            )  # fmt: skip
        except RecapError as err:
            raise wizard_refusal(err) from None
        return {
            "id": made, "name": name, "slot": slot, "pages": checked.pages,
            "words": checked.words, "status": checked.status, "reason": checked.reason,
            "picturePages": checked.picture_pages,
        }  # fmt: skip

    @app.delete("/me/wizard/{guild}/documents/{doc}")
    async def me_wizard_document_remove(guild: int, doc: str, signed: Signed) -> dict[str, str]:
        session, _token = signed
        try:
            await wizard.remove_document(db, session, guild, doc)
        except RecapError as err:
            raise wizard_refusal(err) from None
        return {"status": "ok"}

    @app.post("/me/wizard/{guild}/rights")
    async def me_wizard_rights(guild: int, signed: Signed, request: Request) -> dict[str, str]:
        session, _token = signed
        body = await wizard_body(request, session)
        try:
            await wizard.confirm_rights(db, session, guild, str(body.get("kind", "")))
        except RecapError as err:
            raise wizard_refusal(err) from None
        return {"status": "ok"}

    @app.post("/me/wizard/{guild}/page-text")
    async def me_wizard_page_text(guild: int, signed: Signed, request: Request) -> dict[str, Any]:
        """The pasted campaign page, read for the name and characters it holds. Nothing is
        stored; an unrecognised page answers empty and the page says so."""
        session, _token = signed
        body = await wizard_body(request, session)
        try:
            # Only the DM with a draft in this server: no draft, no reading (and a server that is
            # not in the session's list is refused by `get` itself).
            if await wizard.get(db, session, guild) is None:
                raise RecapError("no_draft")
        except RecapError as err:
            raise wizard_refusal(err) from None
        text = body.get("text")
        if not isinstance(text, str) or len(text) > wizard_page.MAX_TEXT:
            raise HTTPException(status_code=422, detail="bad_document")
        found = wizard_page.read(text)
        return {"name": found.name, "characters": list(found.characters)}

    @app.post("/me/wizard/{guild}/finish")
    async def me_wizard_finish(guild: int, signed: Signed) -> dict[str, str]:
        session, _token = signed
        try:
            if not await wizard.has_room(
                db, session, now=int(clock()), enforce_plans=settings.enforce_plans
            ):
                raise RecapError("no_room")
            return {"id": await wizard.finish(db, session, guild)}
        except RecapError as err:
            raise wizard_refusal(err) from None

    @app.get("/me/wizard/{guild}/finish")
    async def me_wizard_finish_state(guild: int, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await wizard.finish_state(db, session, guild) or {}
        except RecapError as err:
            raise wizard_refusal(err) from None

    @app.delete("/me/wizard/{guild}")
    async def me_wizard_discard(guild: int, signed: Signed) -> dict[str, str]:
        session, _token = signed
        try:
            await wizard.discard(db, session, guild)
        except RecapError as err:
            raise wizard_refusal(err) from None
        return {"status": "ok"}

    # Make a session's script from the website (#3899): the offer, one press, the wait. DMs only.
    @app.get("/me/campaigns/{ref}/transcripts/{number}/script-offer")
    async def me_script_offer(ref: str, number: int, signed: Signed) -> dict[str, Any]:
        """Whether the session's script can be made now, and what it would cost."""
        session, _token = signed
        try:
            return await script_make.offer(
                db,
                session,
                ref,
                number,
                theatre_on=settings.theatre_on,
                now=clock(),
                enforce_plans=settings.enforce_plans,
            )
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/transcripts/{number}/script")
    async def me_script_make(ref: str, number: int, signed: Signed) -> dict[str, str]:
        """Queue the script of a session for the bot; answers `{id}` to poll."""
        session, _token = signed
        try:
            made = await script_make.queue(
                db,
                session,
                ref,
                number,
                theatre_on=settings.theatre_on,
                now=clock(),
                enforce_plans=settings.enforce_plans,
            )
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return {"id": made}

    @app.get("/me/campaigns/{ref}/transcripts/{number}/script/{make}")
    async def me_script_make_read(
        ref: str, number: int, make: str, signed: Signed
    ) -> dict[str, Any]:
        """Where one press stands (any DM of the campaign): state, error word and progress."""
        session, _token = signed
        try:
            return await script_make.read(db, session, ref, make)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # A campaign's house rules, for anyone in the server (#1521): the table's rules, which every
    # member may read in Discord; no plan rule, as the bot has none for them.
    @app.get("/me/house-rules")
    async def me_house_rule_campaigns(signed: Signed) -> dict[str, Any]:
        """The campaigns with a house rule or a followed set in the person's servers."""
        session, _token = signed
        return {"campaigns": await house_rule_pages.list_campaigns(db, session)}

    # The Shared rules page (#2460 part 2): what the person's campaigns publish and follow.
    @app.get("/me/campaigns/{ref}/rule-sharing")
    async def me_campaign_rule_sharing(ref: str, signed: Signed) -> dict[str, Any]:
        """What the campaign shares and follows, the sets it could follow in its server, how many
        house rules it has and whether its plan lets it share (#2783), for its DMs only: a player
        or another campaign's DM gets 403 `not_allowed`; a bad address 404. Never a share code."""
        session, _token = signed
        try:
            return await rule_sharing.read_sharing(
                db, session, ref, now=clock(), enforce_plans=settings.enforce_plans
            )
        except RecapError as err:
            status, detail = setting_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/rule-decisions")
    async def me_campaign_rule_decisions(ref: str, signed: Signed) -> dict[str, Any]:
        """Which of two disagreeing house rules wins, as the DM decided (#3697): the pairs, for
        the campaign's DMs only (a player gets 403 `not_allowed`). Changing one is a choice on
        `.../rule-sharing` (`decide_clash`, `clear_clash`). 404 while DMBOT_WEB_RULE_SHARING is
        off."""
        session, _token = signed
        if not settings.rule_sharing_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return {"decisions": await rule_sharing.read_decisions(db, session, ref)}
        except RecapError as err:
            status, detail = setting_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    sharing_refusals = {
        **setting_refusals,
        "bad_action": (400, "bad_action"),
        "bad_arg": (400, "bad_arg"),
        "plan": (403, "plan"),
        "no_rules": (409, "no_rules"),
    }

    @app.post("/me/campaigns/{ref}/rule-sharing", status_code=202)
    async def me_campaign_rule_sharing_do(
        ref: str, signed: Signed, request: Request
    ) -> dict[str, str]:
        """One sharing choice of a DM, queued for the bot (#2783): publish the house rules, stop
        sharing, look at a set by its share code, follow a set shared in the server or by code,
        stop following. Re-checked by the bot when it applies it. Polled at
        `.../rule-sharing/answers/{answer}`. 404 while DMBOT_WEB_RULE_SHARING is off."""
        session, _token = signed
        if not settings.rule_sharing_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            answer = await rule_sharing.queue_action(
                db, session, ref, body, now=clock(), enforce_plans=settings.enforce_plans
            )
        except RecapError as err:
            status, detail = sharing_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return {"answer": answer}

    @app.get("/me/campaigns/{ref}/rule-sharing/answers/{answer}")
    async def me_campaign_rule_sharing_answer(
        ref: str, answer: str, signed: Signed
    ) -> dict[str, Any]:
        """Where the signed-in DM's own sharing choice stands, in the shared progress shape
        (#2783)."""
        session, _token = signed
        if not settings.rule_sharing_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await rule_sharing.read_action(db, session, ref, answer, now=clock())
        except RecapError as err:
            status, detail = sharing_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    sheet_refusals = {
        **setting_refusals,
        "bad_action": (400, "bad_action"),
        "bad_link": (400, "bad_link"),
        "bad_document": (400, "bad_document"),
        "bad_typed": (400, "bad_typed"),
        "not_allowed": (403, "not_allowed"),
        "too_soon": (429, "too_soon"),
        "read_too_soon": (429, "read_too_soon"),
        "queue_full": (429, "queue_full"),
    }

    @app.get("/me/campaigns/{ref}/sheets")
    async def me_campaign_sheets(ref: str, signed: Signed) -> dict[str, Any]:
        """The character sheets the person may see in a campaign (#2816): a player's own
        characters' sheets, and for a DM every sheet, read only. A bad address or a server the
        person isn't in is 404. 404 while DMBOT_WEB_SHEETS is off."""
        session, _token = signed
        if not settings.sheets_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await sheets.read_sheets(db, session, ref)
        except RecapError as err:
            status, detail = sheet_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.post("/me/campaigns/{ref}/sheets/{entity}", status_code=202)
    async def me_campaign_sheets_do(
        ref: str, entity: str, signed: Signed, request: Request
    ) -> dict[str, str]:
        """One sheet choice, queued for the bot (#2816): a player links their character's D&D
        Beyond sheet (`link`, with the character's link) or forgets it (`forget`); a DM asks for
        the campaign's sheets to be read again (`read_again`, on the address's `-`). The bot
        fetches and applies it, checking again who plays the character. Polled at
        `.../sheets/answers/{answer}`. 404 while DMBOT_WEB_SHEETS is off."""
        session, _token = signed
        if not settings.sheets_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            answer = await sheets.queue_action(db, session, ref, entity, body)
        except RecapError as err:
            status, detail = sheet_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return {"answer": answer}

    @app.get("/me/campaigns/{ref}/sheets/answers/{answer}")
    async def me_campaign_sheets_answer(ref: str, answer: str, signed: Signed) -> dict[str, Any]:
        """Where the signed-in person's own sheet choice stands, in the shared progress shape
        (#2816)."""
        session, _token = signed
        if not settings.sheets_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await sheets.read_action(db, session, ref, answer, now=clock())
        except RecapError as err:
            status, detail = sheet_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/shared-rules")
    async def me_shared_rules(signed: Signed) -> dict[str, Any]:
        """The campaigns the person runs that publish or follow a house-rules set or homebrew
        pack, read-only; a player of a table sees nothing here."""
        session, _token = signed
        return {"campaigns": await sharing.list_sharing(db, session)}

    @app.get("/me/campaigns/{ref}/house-rules")
    async def me_house_rules(ref: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await house_rule_pages.read_rules(db, session, ref)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    # The rule lookup (#5156): a DM types a name, the same card `/dmbot rule` sends comes back. Read
    # only; nothing is stored and the typed words are never logged.
    rule_lookup_limit = RateLimit(10, count=20)

    @app.post("/me/campaigns/{ref}/rule-lookup")
    async def me_rule_lookup(ref: str, signed: Signed, request: Request) -> dict[str, Any]:
        """`{"name": "Fireball"}` → `{"kind", "parts", "close"}`."""
        session, _token = signed
        if rule_lookup_limit.take(f"rule-lookup:{session.user_id}") != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        length = request.headers.get("content-length", "")
        if not length.isdecimal() or int(length) > rule_lookup_pages.BODY_MAX:
            raise HTTPException(status_code=413, detail="too_big")
        try:
            body = await request.json()
        except ValueError:
            body = None
        typed = body.get("name") if isinstance(body, dict) else None
        if not isinstance(typed, str):
            raise HTTPException(status_code=422, detail="bad_text")
        try:
            return await rule_lookup_pages.look_up(db, session, ref, typed)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/house-rules/download")
    async def me_house_rules_download(ref: str, signed: Signed) -> Response:
        """The file the bot's Download button sends, byte for byte."""
        session, _token = signed
        try:
            name, text = await house_rule_pages.render(db, session, ref)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return Response(
            text.encode(),
            media_type="text/plain; charset=utf-8",
            # `name` is `house_file.filename`'s slug (letters, digits, dashes): safe in a header.
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    # An NPC's page and the caller's private notes on it (#2265): any member of the campaign's
    # server. A note is read and written only by its own person; nothing here logs one.
    npc_note_limit = RateLimit(60, count=60)

    def npc_refusal(err: RecapError) -> HTTPException:
        status, detail = recap_refusals.get(err.code, (404, "not_found"))
        return HTTPException(status_code=status, detail=detail)

    @app.get("/me/campaigns/{ref}/npcs/{entry}")
    async def me_npc_page(ref: str, entry: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await npc_pages.read_page(
                db, session, ref, entry, cards=bool(getattr(settings, "card_summary_on", False))
            )
        except RecapError as err:
            raise npc_refusal(err) from None

    @app.put("/me/campaigns/{ref}/npcs/{entry}/note")
    async def me_npc_note(ref: str, entry: str, signed: Signed, request: Request) -> dict[str, Any]:
        """Save or clear my note: `{"body": "..."}` (empty clears it)."""
        session, _token = signed
        if npc_note_limit.take(f"npc-note:{session.user_id}") != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        length = request.headers.get("content-length", "")
        if not length.isdecimal() or int(length) > npc_pages.NOTE_MAX * 8:
            raise HTTPException(status_code=413, detail="too_big")  # (read nothing bigger)
        try:
            body = await request.json()
        except ValueError:
            body = None
        text = body.get("body") if isinstance(body, dict) else None
        try:
            await npc_pages.save_note(db, session, ref, entry, text)
        except RecapError as err:
            raise npc_refusal(err) from None
        return {"ok": True}

    @app.get("/me/npc-notes")
    async def me_npc_notes(campaign: str, signed: Signed) -> Response:
        """All of my notes in one campaign, as a file (including those on names no longer
        listed)."""
        session, _token = signed
        try:
            found = await npc_pages.my_notes(db, session, campaign)
        except RecapError as err:
            raise npc_refusal(err) from None
        return Response(
            json.dumps(found, ensure_ascii=False, indent=2).encode(),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="my-npc-notes.json"'},
        )

    @app.delete("/me/npc-notes")
    async def me_npc_notes_delete(campaign: str, signed: Signed) -> dict[str, Any]:
        """Delete all of my notes in one campaign."""
        session, _token = signed
        if npc_note_limit.take(f"npc-note:{session.user_id}") != "ok":
            raise HTTPException(status_code=429, detail="too_soon")
        try:
            return {"deleted": await npc_pages.delete_my_notes(db, session, campaign)}
        except RecapError as err:
            raise npc_refusal(err) from None

    # A campaign's homebrew the DM let the players know (#1525): any member of the server; hidden
    # entries never leave the database. No plan rule, as the bot has none for homebrew.
    @app.get("/me/homebrew")
    async def me_homebrew_campaigns(signed: Signed) -> dict[str, Any]:
        """The campaigns with a shown homebrew entry in the person's servers."""
        session, _token = signed
        return {"campaigns": await homebrew_pages.list_campaigns(db, session)}

    @app.get("/me/campaigns/{ref}/homebrew")
    async def me_homebrew(ref: str, signed: Signed) -> dict[str, Any]:
        session, _token = signed
        try:
            return await homebrew_pages.read_homebrew(db, session, ref)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/campaigns/{ref}/homebrew/download")
    async def me_homebrew_download(ref: str, signed: Signed) -> Response:
        """The bot's homebrew file for the shown entries, byte for byte."""
        session, _token = signed
        try:
            name, text = await homebrew_pages.render(db, session, ref)
        except RecapError as err:
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None
        return Response(
            text.encode(),
            media_type="text/plain; charset=utf-8",
            # `name` is `homebrew_file.filename`'s slug (letters, digits, dashes): safe in a header.
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    @app.post("/me/recaps/{ref}/{action}")
    async def me_recap_decide(ref: str, action: str, signed: Signed) -> Any:
        """Post to the table (the bot sends it), Try again, or Don't post."""
        session, _token = signed
        try:
            return await decide(
                db, session, ref, action,
                plot_gate=settings.plot_check_on, outside_engine=settings.outside_engine,
            )  # fmt: skip
        except RecapError as err:
            if err.problems is not None:  # posting an unapproved draft checks its cues first
                return JSONResponse(
                    {"error": "cue_problems", "cue_problems": err.problems}, status_code=422
                )
            status, detail = recap_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/transcripts/{server_id}/mine")
    async def my_lines_counts(server_id: str, signed: Signed) -> dict[str, Any]:
        """How many lines the signed-in person has in one of their servers, in how many sessions,
        and their "Delete my transcripts" that is open, if any (#2769). Their own lines only;
        counts, never words. 404 while DMBOT_WEB_LINE_DELETE is off."""
        session, _token = signed
        if not settings.line_delete_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await my_lines.counts(db, session, server_id)
        except RecapError:
            raise HTTPException(status_code=404, detail="not_found") from None

    @app.post("/me/transcripts/{server_id}/delete", status_code=202)
    async def my_lines_delete(server_id: str, signed: Signed) -> dict[str, str]:
        """Ask the bot to delete the signed-in person's own lines in one of their servers, as
        Discord's 🗑 button does (#2769): `{id}`, the same one again while a request is open.
        409 `nothing` when they have no lines there, 429 `too_soon` past ten requests an hour."""
        session, _token = signed
        if not settings.line_delete_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return {"id": await my_lines.request(db, session, server_id)}
        except RecapError as err:
            status, detail = line_delete_refusals.get(err.code, (404, "not_found"))
            raise HTTPException(status_code=status, detail=detail) from None

    @app.get("/me/transcripts/{server_id}/delete/{deletion_id}")
    async def my_lines_status(server_id: str, deletion_id: str, signed: Signed) -> dict[str, Any]:
        """Where the person's own deletion stands, in the shared progress shape, with the counts it
        removed once done (#2769)."""
        session, _token = signed
        if not settings.line_delete_on:
            raise HTTPException(status_code=404, detail="not_found")
        try:
            return await my_lines.status(db, session, server_id, deletion_id)
        except RecapError:
            raise HTTPException(status_code=404, detail="not_found") from None

    @app.post("/me/recording/{server_id}/stop", status_code=204)
    async def stop_recording(server_id: str, signed: Signed) -> Response:
        """Stop recording the signed-in person in one of their servers (#1151): the same stop
        the bot's Menu writes (the consent store's own revoke). The notification to the bot
        goes out in the same transaction as the delete, so it is delivered when the delete
        commits, and only when a consent was removed. Only their own consent, only in servers
        on their session's list; asking twice is fine. Starting again stays in Discord."""
        session, _token = signed
        try:
            guild_id = int(server_id)
        except ValueError:
            raise HTTPException(status_code=404, detail="not_found") from None
        if guild_id not in {int(g.id) for g in session.guilds}:
            raise HTTPException(status_code=404, detail="not_found")

        async def tell_the_bot(conn: Any) -> None:
            await consent_notify.send(conn, guild_id, session.user_id)

        scoped = db.as_person(session.user_id, session.id_hash)
        await ConsentStore(scoped).revoke(guild_id, session.user_id, in_transaction=tell_the_bot)
        log.info("A recording stop was made on the website")
        return Response(status_code=204)

    @app.get("/me/export")
    async def me_export(signed: Signed) -> Response:
        """Download everything DMbot holds about the signed-in person (#1150). Their own
        rows only. The log says that an export happened, never what was in it."""
        session, _token = signed
        taken = export_limit.take(f"user-{session.user_id}")
        if taken != "ok":
            raise HTTPException(status_code=429, detail="slow_down" if taken == "wait" else "busy")
        try:
            data = await build_export(db, session, now=clock())
        except BaseException:
            export_limit.give_back(f"user-{session.user_id}")  # a failed export costs no turn
            raise
        log.info("A data export was made")
        return Response(
            content=json.dumps(data, indent=2, ensure_ascii=False),
            media_type="application/json",
            headers={
                "Content-Disposition": 'attachment; filename="dmbot-my-data.json"',
                "Cache-Control": "no-store",
            },
        )

    # Adding DMbot to a server, and the account

    def fresh(session: Session, seconds: int = FRESH_SIGN_IN_SECONDS) -> None:
        """Acting for a server needs a recent sign-in (the list of servers someone manages
        is as old as their session); deleting the account, a very recent one."""
        if clock() - session.created_at > seconds:
            raise HTTPException(status_code=403, detail="sign_in_again")

    def managed(session: Session, server_id: str) -> int:
        try:
            guild_id = int(server_id)
        except ValueError:
            raise HTTPException(status_code=404, detail="not_found") from None
        if session.managed(guild_id) is None:
            raise HTTPException(status_code=403, detail="not_allowed")
        return guild_id

    @app.get("/auth/discord/add")
    async def discord_add_start(request: Request) -> Response:
        """Sends the browser to Discord so the person can sign in as another Discord account and add
        it to this DMbot account (#2533, #4473). A plain link (GET), so every answer is a redirect
        to the account page. The state is bound to this one DMbot account and this browser, used
        once and short-lived; Discord signs in as whichever account it is already logged in with, so
        the page tells the person to switch accounts in Discord first."""
        try:
            session, _token = await current_session(request)
            fresh(session)
        except HTTPException:
            return RedirectResponse(f"{account_page}?discord=signed_out", status_code=302)
        state = tokens.make(
            settings.secret_key,
            "discordadd",
            str(session.user_id),
            now=clock(),
            seconds=STATE_SECONDS,
        )
        response = RedirectResponse(
            discord.authorize_url(state, settings.oauth_redirect_uri), status_code=302
        )
        response.set_cookie(
            add_cookie,
            state,
            max_age=STATE_SECONDS,
            path="/",
            secure=settings.secure_cookies,
            httponly=True,
            samesite="lax",
        )
        return response

    async def discord_add_finish(request: Request, state: str, code: str, bound: str) -> Response:
        """Discord's answer for an add (the same address as a sign-in, told apart by the state):
        the added Discord account never gets a session here, it is only put on the account."""

        def back(result: str) -> RedirectResponse:
            response = RedirectResponse(f"{account_page}?discord={result}", status_code=302)
            response.delete_cookie(add_cookie, path="/", secure=settings.secure_cookies)
            return response

        try:
            session, _token = await current_session(request)
        except HTTPException:
            return back("signed_out")
        cookie = request.cookies.get(add_cookie) or ""
        if bound != str(session.user_id) or not hmac.compare_digest(
            state.encode(), cookie.encode()
        ):
            return back("failed")
        if not code:  # (Discord sends no code when the person said no)
            return back("cancelled")
        token: str | None = None
        try:
            token = await discord.exchange(code, settings.oauth_redirect_uri)
            added = await discord.user(token)
            result = await discord_accounts.add(db, session, added.id, now=clock())
        except DiscordError as exc:
            log.warning("Adding a Discord account failed: %s", exc)
            return back("failed")
        except Exception:
            log.exception("Adding a Discord account failed unexpectedly")
            return back("failed")
        finally:
            if token is not None:
                try:
                    await discord.revoke(token)
                except DiscordError as exc:
                    log.warning("Couldn't revoke a Discord token: %s", exc)
        log.info("A Discord account was added: %s", result)
        return back(result)

    @app.get("/install")
    async def install_start(request: Request, server_id: str = "") -> Response:
        """Sends the browser to Discord to add DMbot to one server the person manages.
        A plain link (GET): the website navigates here, so every answer is a redirect
        back to the account page, never raw JSON."""
        try:
            session, _token = await current_session(request)
            fresh(session)
            guild_id = managed(session, server_id)
        except HTTPException as exc:
            return RedirectResponse(f"{account_page}?install={exc.detail}", status_code=302)
        state = tokens.make(
            settings.secret_key,
            "install",
            f"{session.user_id}-{guild_id}",
            now=clock(),
            seconds=STATE_SECONDS,
        )
        response = RedirectResponse(
            discord.install_url(
                state, settings.install_redirect_uri, guild_id, install.permissions().value
            ),
            status_code=302,
        )
        response.set_cookie(
            install_cookie,
            state,
            max_age=STATE_SECONDS,
            path="/",
            secure=settings.secure_cookies,
            httponly=True,
            samesite="lax",
        )
        return response

    @app.get("/install/callback")
    async def install_finish(request: Request) -> Response:
        def back(result: str) -> RedirectResponse:
            response = RedirectResponse(f"{account_page}?install={result}", status_code=302)
            response.delete_cookie(install_cookie, path="/", secure=settings.secure_cookies)
            return response

        failed = back("failed")
        try:
            session, _token = await current_session(request)
        except HTTPException:
            return back("signed_out")
        state = request.query_params.get("state", "")
        code = request.query_params.get("code", "")
        cookie = request.cookies.get(install_cookie) or ""
        data = tokens.read(settings.secret_key, "install", state, now=clock())
        if not code or data is None or not hmac.compare_digest(state.encode(), cookie.encode()):
            return failed
        try:
            user_raw, guild_raw = data.split("-")
            if int(user_raw) != session.user_id:
                return failed
            guild_id = int(guild_raw)
        except ValueError:
            return failed
        token: str | None = None
        try:
            # The server comes from Discord's answer to the code, never from the address
            # (anyone can type a guild_id into a link), and the person from Discord too:
            # whoever approved on Discord must be the person signed in here.
            token, added_to = await discord.exchange_install(code, settings.install_redirect_uri)
            approver = await discord.user(token)
            if added_to != guild_id:
                return failed
            if approver.id != session.user_id:
                # Discord was signed in as someone else: DMbot joined, but not as theirs.
                return back("other_account")
            result = await record_install(
                db, session.user_id, guild_id, now=clock(), session=session.id_hash
            )
        except DiscordError as exc:
            log.warning("Install failed: %s", exc)
            return failed
        except Exception:
            log.exception("Install failed unexpectedly")
            return failed
        finally:
            if token is not None:
                try:
                    await discord.revoke(token)
                except DiscordError as exc:
                    log.warning("Couldn't revoke an install token: %s", exc)
        log.info("DMbot installed on server %s by user %s: %s", guild_id, session.user_id, result)
        return back("done" if result == "recorded" else result)

    @app.post("/servers/{server_id}/link", status_code=204)
    async def link_server(server_id: str, signed: Signed) -> Response:
        """Records that this person added DMbot to a server it joined through a plain link."""
        session, _token = signed
        fresh(session)
        guild_id = managed(session, server_id)
        result = await link_install(db, session.user_id, guild_id, session=session.id_hash)
        if result != "linked":
            raise HTTPException(status_code=409, detail=result)
        return Response(status_code=204)

    def delete_binding(session: Session, cookie_token: str) -> str:
        # The confirmation belongs to this one session: a copy can't delete an account
        # made later, or be used from another browser.
        return f"{session.user_id}-{sessions.hash_token(cookie_token)[:32]}"

    @app.post("/account/delete/request")
    async def delete_request(signed: Signed) -> dict[str, str]:
        """Step 1 of deleting the account: a 10-minute confirmation for step 2."""
        session, cookie_token = signed
        fresh(session, DELETE_SIGN_IN_SECONDS)
        confirm = tokens.make(
            settings.secret_key,
            "delete",
            delete_binding(session, cookie_token),
            now=clock(),
            seconds=STATE_SECONDS,
        )
        return {"confirm_token": confirm}

    @app.post("/account/delete/confirm")
    async def delete_confirm(signed: Signed, request: Request) -> Response:
        """Step 2: with step 1's confirmation, stop payments, then delete the account."""
        session, cookie_token = signed
        fresh(session, DELETE_SIGN_IN_SECONDS)
        try:
            body = await request.json()
        except ValueError:
            body = None
        given = body.get("confirm_token") if isinstance(body, dict) else None
        if not isinstance(given, str) or tokens.read(
            settings.secret_key, "delete", given, now=clock()
        ) != delete_binding(session, cookie_token):
            raise HTTPException(status_code=403, detail="confirm_again")
        # Stop the payments first: a deleted account must never be charged again. The
        # subscription ends with the month already paid for (no refund, no new charge).
        subscription = await active_subscription(db, session.user_id)
        if subscription is not None:
            if payments is None or subscription[0] != payments.name:
                raise HTTPException(status_code=503, detail="payments_unavailable")
            try:
                await payments.cancel(subscription_id=subscription[1])
            except PaymentError as exc:
                log.warning("Couldn't stop a subscription for a deletion: %s", exc)
                raise HTTPException(status_code=502, detail="payments_unavailable") from exc
        add_on = await entitlements_writer.recap_audio_subscription(db, session.user_id)
        if add_on is not None:  # the recap audio add-on is a second subscription (#1389)
            if payments is None:
                raise HTTPException(status_code=503, detail="payments_unavailable")
            try:
                await payments.cancel(subscription_id=add_on)
            except PaymentError as exc:
                log.warning("Couldn't stop the recap audio add-on for a deletion: %s", exc)
                raise HTTPException(status_code=502, detail="payments_unavailable") from exc
        await delete_person(db, session.user_id, now=clock())
        log.info("Account deleted: user %s", session.user_id)
        response = Response(status_code=204)
        response.delete_cookie(session_cookie, path="/", secure=settings.secure_cookies)
        return response

    # Plans and payments

    @app.post("/plan/try-it", status_code=204)
    async def try_it(signed: Signed) -> Response:
        session, _token = signed
        _plan, access = await entitlements.plan_and_access(db, session.user_id, clock())
        if access.kind in ("free", "grant"):
            # Free access covers them: their one trial isn't used up for nothing (#771).
            raise HTTPException(status_code=409, detail="has_free_access")
        result = await entitlements_writer.start_try_it(db, session.user_id, now=clock())
        if not result.started:
            # "try_it_used": only once per Discord user; "has_plan": a plan already works.
            raise HTTPException(status_code=409, detail=f"try_it_{result.reason}")
        log.info("Try It started: user %s", session.user_id)
        return Response(status_code=204)

    # Hand-over offers (#614): answered with the same store code as the bot's buttons.

    async def answer_offer(signed: tuple[Session, str], ref: str, what: offers.Answer) -> Response:
        session, _token = signed
        outcome = await offers.answer(
            db, session, ref, what, now=clock(), enforce_plans=settings.enforce_plans
        )
        if outcome == "no_free_slot":
            raise HTTPException(status_code=409, detail="no_free_slot")
        if outcome == "gone":
            # Answered, withdrawn, expired, or never this person's: the page reloads.
            raise HTTPException(status_code=409, detail="offer_gone")
        log.info("Hand-over offer %s %s by user %s", ref, outcome, session.user_id)
        return Response(status_code=204)

    @app.post("/offers/{ref}/accept", status_code=204)
    async def accept_offer(ref: str, signed: Signed) -> Response:
        return await answer_offer(signed, ref, "accept")

    @app.post("/offers/{ref}/decline", status_code=204)
    async def decline_offer(ref: str, signed: Signed) -> Response:
        return await answer_offer(signed, ref, "decline")

    @app.post("/offers/{ref}/withdraw", status_code=204)
    async def withdraw_offer(ref: str, signed: Signed) -> Response:
        return await answer_offer(signed, ref, "withdraw")

    def require_payments() -> PaymentProvider:
        if payments is None:
            raise HTTPException(status_code=503, detail="payments_off")
        return payments

    @app.post("/billing/checkout")
    async def checkout(signed: Signed, request: Request) -> dict[str, str]:
        provider = require_payments()
        session, _token = signed
        try:
            body = await request.json()
            plan_id = str(body["plan"]) if isinstance(body, dict) else ""
        except (ValueError, KeyError):
            plan_id = ""
        # The price comes from plans.json by id, never from the request.
        if plan_id not in paid_plan_ids():
            raise HTTPException(status_code=400, detail="unknown_plan")
        plan = plans.load().by_id[plan_id]
        current, access = await entitlements.plan_and_access(db, session.user_id, clock())
        if access.kind in ("free", "grant"):
            # Free access covers them: never a price or a payment (#771).
            raise HTTPException(status_code=409, detail="has_free_access")
        if current is not None and current.plan != "try-it" and current.status != "lapsed":
            # A paid plan is working: change it on the billing page, never a second
            # subscription.
            raise HTTPException(status_code=409, detail="has_paid_plan")
        email = await account_email(db, session.user_id)
        try:
            url = await provider.checkout_url(
                user_id=session.user_id,
                email=email,
                plan=plan,
                return_url=account_page,
                dmbot_id=await dmbot_id(db, session.user_id),
                customer_id=await customer_id(db, session.user_id),
            )
        except PaymentError as exc:
            log.warning("Checkout failed: %s", exc)
            raise HTTPException(status_code=502, detail="payments_unavailable") from exc
        return {"url": url}

    @app.post("/billing/extra-hours")
    async def extra_hours(signed: Signed) -> dict[str, str]:
        """The page to buy +10 hours for this month (#1089). Only for a paid plan that
        works now (active, or in the payment grace): the writer ignores hours bought on
        Try It or without a plan, so selling them there would take money for nothing."""
        provider = require_payments()
        session, _token = signed
        current, access = await entitlements.plan_and_access(db, session.user_id, clock())
        if access.kind in ("free", "grant"):
            raise HTTPException(status_code=409, detail="has_free_access")
        # usable(), not just "not lapsed": an overdue plan can't use the hours either, and
        # the page then refreshes to what is true now.
        if current is None or current.plan == "try-it" or not current.usable(clock()):
            raise HTTPException(status_code=409, detail="no_paid_plan")
        email = await account_email(db, session.user_id)
        try:
            url = await provider.extra_hours_checkout_url(
                user_id=session.user_id,
                email=email,
                return_url=account_page,
                dmbot_id=await dmbot_id(db, session.user_id),
                customer_id=await customer_id(db, session.user_id),
            )
        except PaymentError as exc:
            log.warning("Extra hours checkout failed: %s", exc)
            raise HTTPException(status_code=502, detail="payments_unavailable") from exc
        return {"url": url}

    @app.post("/billing/recap-audio")
    async def recap_audio(signed: Signed) -> dict[str, str]:
        """The page to subscribe to the recap audio add-on (#1389). Hidden (404) until its price
        is set, as if the route did not exist. Only for a working paid plan that does not
        already have spoken recaps: Guild and Pro include them, free access has them, and a
        second subscription would charge for nothing."""
        provider = require_payments()
        if not provider.recap_audio_for_sale:
            raise HTTPException(status_code=404, detail="not_found")
        session, _token = signed
        current, access = await entitlements.plan_and_access(db, session.user_id, clock())
        if access.recap_audio:
            raise HTTPException(status_code=409, detail="already_included")
        if current is None or current.plan == "try-it" or not current.usable(clock()):
            raise HTTPException(status_code=409, detail="no_paid_plan")
        if not current.has_customer:
            # A plan set by hand has no customer at the company: the add-on's would be a
            # different one, and its events could not follow an account move (#1230).
            raise HTTPException(status_code=409, detail="no_paid_plan")
        if await entitlements_writer.recap_audio_subscription(db, session.user_id) is not None:
            # One already exists (it may have run out unpaid): a second would charge twice.
            raise HTTPException(status_code=409, detail="already_subscribed")
        email = await account_email(db, session.user_id)
        try:
            url = await provider.recap_audio_checkout_url(
                user_id=session.user_id,
                email=email,
                return_url=account_page,
                dmbot_id=await dmbot_id(db, session.user_id),
                customer_id=await customer_id(db, session.user_id),
            )
        except PaymentError as exc:
            log.warning("Recap audio checkout failed: %s", exc)
            raise HTTPException(status_code=502, detail="payments_unavailable") from exc
        return {"url": url}

    @app.post("/billing/portal")
    async def billing_portal(signed: Signed, request: Request) -> dict[str, str]:
        provider = require_payments()
        session, _token = signed
        # Only Change plan asks for the plan list; Fix my payment and Stop paying want the
        # ordinary page (#2165).
        try:
            body = await request.json()
            wants_plans = isinstance(body, dict) and body.get("flow") == "plans"
        except ValueError:
            wants_plans = False
        plan = await entitlements.get(db, session.user_id)
        customer = await customer_id(db, session.user_id)
        if plan is None or customer is None:
            raise HTTPException(status_code=409, detail="no_paid_plan")
        try:
            # Change plan opens straight on choosing a plan (#2165), when there is a subscription
            # to change; the ordinary page opens if the company refuses that.
            url = await provider.billing_url(
                customer_id=customer,
                return_url=account_page,
                subscription_id=(
                    await entitlements_writer.plan_subscription(db, session.user_id)
                    if wants_plans
                    else None
                ),
            )
        except PaymentError as exc:
            log.warning("Billing page failed: %s", exc)
            raise HTTPException(status_code=502, detail="payments_unavailable") from exc
        return {"url": url}

    @app.post("/billing/renew")
    async def billing_renew(signed: Signed) -> dict[str, bool]:
        """Renew (#2165): undo a cancellation that has not taken effect yet. The plan runs on to
        its date and renews as before, with no new charge. Only for a paid plan that was
        cancelled and still works."""
        provider = require_payments()
        session, _token = signed
        plan = await entitlements.get(db, session.user_id)
        subscription = await entitlements_writer.plan_subscription(db, session.user_id)
        # Only a plan that is paid up: one in its payment grace has a failed invoice to fix first.
        if plan is None or plan.ends_at is None or subscription is None or plan.status != "active":
            raise HTTPException(status_code=409, detail="not_ending")
        if plan.ends_at <= int(clock()):
            raise HTTPException(status_code=409, detail="not_ending")  # it has run out already
        try:
            await provider.resume(subscription_id=subscription)
        except NotResumable as exc:
            # Ended, or its payment is overdue: nothing to renew from here.
            log.warning("Renew not possible: %s", exc)
            raise HTTPException(status_code=409, detail="not_ending") from exc
        except ResumeRefused as exc:
            # The company won't undo it from here (a plan change is scheduled, say): its billing
            # page can. The page says so.
            log.warning("Renew refused by the company: %s", exc)
            raise HTTPException(status_code=409, detail="use_billing_page") from exc
        except PaymentError as exc:
            log.warning("Renew failed: %s", exc)
            raise HTTPException(status_code=502, detail="payments_unavailable") from exc
        await entitlements_writer.clear_cancel(db, session.user_id, now=int(clock()))
        return {"ok": True}

    async def release_recap_audio(user_id: int) -> None:
        """Cancel this person's add-on subscription at the company and clear it here (#1389):
        its plan ended, or now includes audio, so it would only keep charging. Never raises: a
        failure is logged loudly for a person (the add-on gives nothing without a working plan,
        and the entitlement checks that, so nobody gets it free)."""
        try:
            sub = await entitlements_writer.recap_audio_subscription(db, user_id)
            if sub is None or payments is None:
                return
            try:
                await payments.cancel(subscription_id=sub)
            except Exception:
                await strays.note(db, sub)  # the hourly sweep tries again (#1399)
                raise
            await entitlements_writer.forget_recap_audio(db, user_id, now=clock())
        except Exception as exc:  # the company, the database: nothing here may fail the webhook
            log.error("Couldn't cancel a recap audio add-on: %s", type(exc).__name__)

    async def cancel_stray_add_on(subscription_id: str | None) -> None:
        """An add-on subscription that must not exist (a second one, or one bought with no
        working plan): cancelled at the company so it stops charging."""
        if subscription_id is None or payments is None:
            return
        try:
            await payments.cancel(subscription_id=subscription_id)
        except Exception as exc:
            await strays.note(db, subscription_id)  # the hourly sweep tries again (#1399)
            log.error(
                "Couldn't cancel a stray recap audio subscription: %s: kept for a retry",
                type(exc).__name__,
            )

    async def recap_audio_follow_up(event: Any, outcome: str) -> None:
        """What a payment event means for the add-on's billing, after it is applied (#1389)."""
        if event.kind == "subscription_ended" and outcome == "applied":
            await release_recap_audio(event.user_id)  # the add-on goes with the plan
        elif (
            event.kind in ("subscription_started", "subscription_renewed")
            and outcome == "applied"
            and event.plan in entitlements.RECAP_AUDIO_PLANS
        ):
            await release_recap_audio(event.user_id)  # the plan now includes audio
        elif event.kind in ("recap_audio_started", "recap_audio_renewed") and outcome == "ignored":
            await cancel_stray_add_on(event.subscription_id)

    @app.post("/webhooks/{provider_name}")
    async def webhook(provider_name: str, request: Request) -> Response:
        """The payment company's events: signature checked, each applied once."""
        if payments is None or provider_name != payments.name:
            raise HTTPException(status_code=404, detail="not_found")
        # Read at most 64 KB, whatever Content-Length says (or doesn't).
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_WEBHOOK_BYTES:
                raise HTTPException(status_code=413, detail="too_large")
        if not payments.verify(body, request.headers):
            log.warning("Payment webhook with a bad signature refused")
            raise HTTPException(status_code=400, detail="bad_signature")
        try:
            event = payments.parse(body)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            log.error("A signed payment event couldn't be read: needs a person to look at it")
            raise HTTPException(status_code=400, detail="bad_event") from None
        if event is None:
            return Response(status_code=200)  # an event DMbot doesn't use
        if event.kind in ("plan_scheduled", "plan_unscheduled") and event.user_id == 0:
            # A plan schedule doesn't name the person: ask the company whose subscription it is.
            # One that isn't a plan's (the add-on, or made outside DMbot) is not ours.
            try:
                owner = (
                    None
                    if event.subscription_id is None
                    else await payments.subscription_owner(subscription_id=event.subscription_id)
                )
            except PaymentError as exc:
                log.warning("Couldn't find whose plan a schedule is: %s", exc)
                raise HTTPException(status_code=503, detail="retry_later") from exc
            if owner is None:
                return Response(status_code=200)
            event = dataclasses.replace(event, user_id=owner)
        outcome = await entitlements_writer.apply_event(db, event, now=clock())
        log.info("Payment event %s for user %s: %s", event.event_id, event.user_id, outcome)
        if outcome == "retry":
            # Too early (its "started" hasn't arrived): the company delivers it again later.
            raise HTTPException(status_code=503, detail="retry_later")
        if outcome == "rejected":
            raise HTTPException(status_code=422, detail="bad_event")
        await recap_audio_follow_up(event, outcome)
        return Response(status_code=200)

    # The "Say hello" forms (#665): no sign-in needed.

    def client_address(request: Request) -> str:
        # Behind Cloudflare and Caddy the connection comes from the proxy, so the
        # visitor's own address is in the header the proxy sets (settings.client_ip_header).
        # Only that header, and only when it holds a real address.
        if settings.client_ip_header:
            forwarded = request.headers.get(settings.client_ip_header, "").strip()
            with contextlib.suppress(ValueError):
                return str(ipaddress.ip_address(forwarded))
        return request.client.host if request.client else "unknown"

    @app.post("/email/unsubscribe")
    async def email_unsubscribe(request: Request) -> dict[str, bool]:
        """The unsubscribe link in an offer email (#1229): the page sends the `uid` and `t`
        from the link. A signed token proves the link came from us, so this needs no
        sign-in; it never says whether the person has an account."""
        body = await request.body()
        if len(body) > 1024:
            raise HTTPException(status_code=413, detail="too_long")
        try:
            raw = json.loads(body)
            uid, token = str(raw["uid"]), str(raw["t"])
            user_id = from_dmbot_id(uid)
        except (ValueError, KeyError, TypeError):
            raise HTTPException(status_code=400, detail="bad_link") from None
        if not check_unsubscribe_token(uid, token, settings.link_token_secret):
            raise HTTPException(status_code=400, detail="bad_link")
        # The link carries the ID the account was made with; the account may have moved to a
        # new Discord ID since (#1230).
        current = await user_of_dmbot_id(db, uid)
        await mail.unsubscribe(db, current or user_id, now=int(clock()))
        return {"ok": True}

    @app.post("/site/ask")
    async def site_ask_route(request: Request) -> JSONResponse:
        """The search bar's short answer (#3856): `{q}` in, `{answer, link}` out. No sign-in. Off
        (404) unless the switch and both Cloudflare settings are set. Over a limit: 429 with
        `{"limit": "hour" | "day"}` so the page picks its words. Neither the question nor the
        answer nor the address is logged."""
        if site_ask is None:
            raise HTTPException(status_code=404, detail="not_found")
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > 2048:
                raise HTTPException(status_code=413, detail="too_long")
        try:
            raw = json.loads(body)
        except (ValueError, RecursionError):
            raw = None
        question = answer_words.read_question(raw.get("q") if isinstance(raw, dict) else None)
        if question is None:
            raise HTTPException(status_code=400, detail="bad_question")
        try:
            reply = await site_ask.ask(client_address(request), question)
        except Limited as limited:
            return JSONResponse({"limit": limited.limit}, status_code=429)
        return JSONResponse({"answer": reply.answer, "link": reply.link})

    @app.post("/feedback")
    async def send_feedback(request: Request) -> dict[str, str]:
        if discussions is None:
            raise HTTPException(status_code=503, detail="feedback_off")
        with contextlib.suppress(ValueError):
            if int(request.headers.get("content-length", "0")) > MAX_FEEDBACK_BYTES:
                raise HTTPException(status_code=413, detail="too_long")
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_FEEDBACK_BYTES:
                raise HTTPException(status_code=413, detail="too_long")
        try:
            raw = json.loads(body)
        except (ValueError, RecursionError):  # RecursionError: "[[[[..." nested too deep
            raw = None
        message = feedback.read_message(raw)
        if isinstance(message, str):
            raise HTTPException(status_code=400, detail=message)
        address = client_address(request)
        turn = feedback.rate_key(address)
        taken = feedback_limit.take(turn)
        if taken != "ok":
            raise HTTPException(status_code=429, detail="slow_down" if taken == "wait" else "busy")
        try:
            if human_check is not None:
                token = str((raw.get("turnstile") if isinstance(raw, dict) else None) or "")
                if not await human_check.verify(token, address):
                    if token:
                        # A wrong answer uses the turn: otherwise one address could make
                        # us ask Cloudflare without end. No answer at all costs nothing.
                        raise _Refused("not_human")
                    raise HTTPException(status_code=400, detail="not_human")
            # Once GitHub has the post, the turn is used, whatever happens next.
            posted = await feedback.post(db, discussions, message, now=clock())
        except _Refused as refused:
            raise HTTPException(status_code=400, detail=refused.code) from None
        except FeedbackError as exc:
            feedback_limit.give_back(turn)
            log.warning("Feedback couldn't be posted: %s", exc)
            raise HTTPException(status_code=502, detail="feedback_unavailable") from exc
        except BaseException:
            feedback_limit.give_back(turn)
            raise
        log.info("Feedback posted: discussion %s", posted.number)
        return {"url": posted.url}

    @app.post("/support", status_code=201)
    async def send_support(request: Request, signed: Signed) -> dict[str, bool]:
        """A private support ticket from a signed-in person with an account (#1340, #1435: Try It
        too). Never public: it goes to
        the support_tickets table (support.py), and its words are never logged or emailed."""
        session, _token = signed
        with contextlib.suppress(ValueError):
            if int(request.headers.get("content-length", "0")) > MAX_SUPPORT_BYTES:
                raise HTTPException(status_code=413, detail="too_long")
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_SUPPORT_BYTES:
                raise HTTPException(status_code=413, detail="too_long")
        try:
            raw = json.loads(body)
        except (ValueError, RecursionError):  # RecursionError: "[[[[..." nested too deep
            raw = None
        ticket = support.read_ticket(raw)
        if isinstance(ticket, str):
            raise HTTPException(status_code=400, detail=ticket)
        now = clock()
        plan, _grant, access = await entitlements.plan_grant_access(db, session.user_id, now)
        if not support.may_write(plan, access):
            # No account yet: pointed to the public Q&A, on the page itself.
            raise HTTPException(status_code=403, detail="not_paying")
        if support.is_free(plan, now):
            waiting, today = await support.recent(db, session.user_id, now=now)
            if (why := free_ticket_refusal(waiting, today)) is not None:
                raise HTTPException(status_code=429, detail=why)
        # Free access may have no plan row: its kind is the label kept with the ticket.
        plan_label = plan.plan if plan else access.kind
        turn = str(session.user_id)
        taken = support_limit.take(turn)
        if taken != "ok":
            raise HTTPException(status_code=429, detail="slow_down" if taken == "wait" else "busy")
        try:
            if human_check is not None:
                address = client_address(request)
                token = str((raw.get("turnstile") if isinstance(raw, dict) else None) or "")
                if not await human_check.verify(token, address):
                    if token:
                        # A wrong answer uses the turn, so guessing Turnstile answers is slow.
                        raise _Refused("not_human")
                    raise HTTPException(status_code=400, detail="not_human")
            ticket_id = await support.add(db, session.user_id, plan_label, ticket, now=now)
        except _Refused as refused:
            raise HTTPException(status_code=400, detail=refused.code) from None
        except FeedbackError as exc:
            support_limit.give_back(turn)
            log.warning("A support ticket's human check couldn't run: %s", exc)
            raise HTTPException(status_code=502, detail="support_unavailable") from exc
        except BaseException:
            support_limit.give_back(turn)
            raise
        # Ids only: never the subject or the message.
        log.info("Support ticket added by user %s", session.user_id)
        if settings.support_team_email and mailer is not None:
            # The ticket is already kept: a failed email loses nothing, the admin page lists it.
            await mailer.notify_team(
                settings.support_team_email,
                "A DMbot support ticket is waiting",
                "An account sent a support ticket.\n\n"
                f"DMbot ID: {to_dmbot_id(session.user_id)}\nPlan: {plan_label}\n\n"
                f"Read it on the admin page: {settings.site_url}/admin\n",
                sender=mailer.settings.alerts_sender,  # (#1431: alerts come from their own address)
            )
        if helper is not None:
            await helper.acknowledge(ticket_id)  # one short thank-you; never raises
        # Whether the team can reply by email: the thank-you says so, or says what to do (#1340).
        return {"ok": True, "reply": await account_email(db, session.user_id) is not None}

    inbound_counts: dict[str, int] = {}
    inbound_seen: dict[str, float] = {}  # webhook ids handled lately: a retry is not read twice

    @app.post("/mail/inbound")
    async def inbound_mail(request: Request) -> dict[str, bool]:
        """A person's emailed reply to a support ticket (#1431), sent by the mail service's
        inbound webhook. Signed (Svix style) with MAIL_INBOUND_SECRET; without the secret the
        route does not exist. A message to no ticket, with a wrong token, or from any address but
        the ticket owner's account address is dropped and only counted (the log never holds who or
        what), and the service is still told "ok" so it does not send the same mail again."""
        if not settings.mail_inbound_secret or helper is None:
            raise HTTPException(status_code=404, detail="not_found")
        with contextlib.suppress(ValueError):
            if int(request.headers.get("content-length", "0")) > MAX_BODY_BYTES:
                raise HTTPException(status_code=413, detail="too_long")
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BODY_BYTES:
                raise HTTPException(status_code=413, detail="too_long")
        if not verify_signature(
            settings.mail_inbound_secret, request.headers, body, now=float(clock())
        ):
            raise HTTPException(status_code=401, detail="bad_signature")

        message_id = request.headers.get("svix-id", "")
        moment = float(clock())
        for old in [k for k, at in inbound_seen.items() if moment - at > 600]:
            del inbound_seen[old]
        if message_id in inbound_seen:
            return {"ok": True}  # a retry of a message already read
        inbound_seen[message_id] = moment

        def dropped(why: str) -> dict[str, bool]:
            inbound_counts[why] = inbound_counts.get(why, 0) + 1
            log.info("Inbound support mail dropped (%s); %d so far", why, inbound_counts[why])
            return {"ok": True}

        try:
            data = json.loads(body)
        except (ValueError, RecursionError):
            return dropped("not_json")
        if isinstance(data, dict) and isinstance(data.get("data"), dict):
            data = data["data"]  # some services wrap the message
        if not isinstance(data, dict):
            return dropped("not_json")
        ticket_id = ticket_of(recipients(data.get("to")), settings.link_token_secret)
        if ticket_id is None:
            return dropped("bad_token")
        found = await support.one(db, ticket_id)
        owner = (found.email or "").lower() if found is not None else ""
        if found is None or not owner or sender_address(data.get("from")) != owner:
            return dropped("unknown_sender")
        text = data.get("text")
        sent = await helper.sent_emails(ticket_id) if isinstance(text, str) else []
        words = fresh_words(text, sent=sent) if isinstance(text, str) else ""
        if not words:
            return dropped("empty")
        if not await helper.customer_replied(ticket_id, words):
            return dropped("not_kept")
        log.info("Inbound support mail kept on ticket %s", ticket_id)  # the number only
        return {"ok": True}

    @app.get("/support/mine")
    async def my_support(signed: Signed) -> dict[str, Any]:
        """The signed-in person's own questions to the team, newest first (#1373): when they were
        sent, the subject and where each stands. Never the words and never anyone else's. `reply`
        says whether the team can answer by email, so "answered" can tell them where to look."""
        session, _token = signed
        rows = await support.mine(db, session.user_id)
        reply = bool(rows) and await account_email(db, session.user_id) is not None
        return {
            "tickets": [
                {
                    "at": r.created_at,
                    "subject": r.subject,
                    "status": r.status,
                    # Who wrote the latest answer and its first line (#1432); null before one.
                    "answeredBy": {"ai": "helper", "person": "team"}.get(r.answered_by or ""),
                    "latest": r.latest,
                }
                for r in rows
            ],
            "reply": reply,
        }

    @app.get("/support/mine/{sent}")
    async def my_support_thread(sent: int, signed: Signed) -> dict[str, Any]:
        """The whole conversation of one of the signed-in person's own questions (#2193): their
        words, the helper's answers, their emailed replies and the team's, oldest first, each
        with who wrote it and when. The question is named by its sent time, as the list gives
        it. Another account's question and a missing one both answer 404. Nothing is logged."""
        session, _token = signed
        # A time outside BIGINT can't name a ticket, and psycopg would send it as numeric (a 500).
        if not 0 <= sent < 2**63:
            raise HTTPException(status_code=404, detail="not_found")
        turns = await support.my_thread(db, session.user_id, sent)
        if turns is None:
            raise HTTPException(status_code=404, detail="not_found")
        return {
            "messages": [{"who": t.who, "text": t.text, "at": t.created_at} for t in turns],
        }

    # The admin page's sign-in (#772); off while ADMIN_EMAILS is empty. Its sessions and
    # locks count seconds on their own steady clock (not `clock`, the wall time used for
    # signed tokens), so a changed system time can't end or extend them. Only the spent
    # Google states use `clock`, as they mirror the signed sign-in cookie's own life.
    app.include_router(
        admin_api.router(
            settings,
            db=db,
            google=google,
            helper=helper,
            admin_sessions=admin_sessions or AdminSessions(),
            tries=admin_tries or FailedTries(),
            client_address=client_address,
            clock=clock,
        )
    )

    return app
