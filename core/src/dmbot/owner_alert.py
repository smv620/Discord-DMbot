"""`python -m dmbot.owner_alert NAME`: a way for the server's own checks to tell the owner (#5461).

Core can see neither the host's other disks nor other containers' restarts, and must not be given
the Docker socket, so those checks run on the host (a script, cron). When one finds a problem it
runs this inside the core container with one word: `SERVICE_RESTARTED`, `HOST_DISK_FULL` or
`MEMORY_LOW`. Anything else exits 2 and sends nothing. It takes no free text, so no file name, log
line or player word can reach an email: the sentence is the fixed one in `alerts.Problem`.

It is a fresh process each time, so the once-an-hour limit and the daily cap of `alerts` are kept
in a small file, `owner-alerts.json`, in `DMBOT_DATA_DIR` (the volume core already has), and the
file is locked while it is read and written so two checks at once cannot both send. Only the
problems' names and the times they went out are in it.

Exit codes: 0 when the owner was told or the limit held it back (the owner was told lately), 1 when
the send failed (or alerts are off, which the log says), 2 for a word it does not accept. The log
holds the problem's fixed name and nothing the caller passed.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

from dmbot import alerts
from dmbot.mail import MailConfigError, load_mail_settings

log = logging.getLogger("dmbot.owner_alert")

FILE_NAME = "owner-alerts.json"
EXIT_OK, EXIT_FAILED, EXIT_BAD_NAME = 0, 1, 2


def _load(path: Path) -> tuple[dict[str, float], list[float]]:
    """What the last runs remembered. A missing file is a first run; one that cannot be read is
    treated the same (and logged), because telling the owner once too often beats never."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        last = {str(k): float(v) for k, v in data["last"].items()}
        sent = [float(t) for t in data["sent"]]
    except FileNotFoundError:
        return {}, []
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        log.warning(
            "The owner alert file couldn't be read (%s): starting it again", type(exc).__name__
        )
        return {}, []
    return last, sent


def _save(path: Path, last: dict[str, float], sent: list[float]) -> None:
    """Written whole to a temporary file and renamed, so a reader never sees half of it."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".owner-alerts-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"last": last, "sent": sent}, handle)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


@contextlib.contextmanager
def _locked(path: Path) -> Iterator[None]:
    """One run at a time on this file (a lock file beside it, released when the run ends)."""
    try:
        import fcntl  # (Linux and macOS: the server's own container; not on Windows)
    except ImportError:  # pragma: no cover - a development machine only
        yield
        return
    with open(path.with_name(path.name + ".lock"), "a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


async def run(name: str, path: Path, alerter: alerts.Alerter) -> int:
    """Tell the owner about `name`, once an hour and within the day's cap, remembering in the file
    at `path` (the caller holds its lock). Returns the exit code."""
    if name not in alerts.HOST_PROBLEMS:
        log.error("Not a problem this command tells the owner about")  # (never the word given)
        return EXIT_BAD_NAME
    alerter.restore(*_load(path))
    result = await alerter.alert_host(name)
    if result is alerts.HostResult.SENT:
        try:
            _save(path, *alerter.remembered())
        except OSError as exc:  # it went out, but the memory of it couldn't be written
            log.error("Couldn't write the owner alert file (%s)", type(exc).__name__)
    elif result is alerts.HostResult.HELD:
        log.info("Owner alert %s: held back (told lately, or today's limit is used)", name)
    return EXIT_FAILED if result is alerts.HostResult.FAILED else EXIT_OK


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    logging.basicConfig(
        level=logging.INFO, stream=sys.stderr, format="%(levelname)s %(name)s: %(message)s"
    )
    if len(args) != 1 or args[0] not in alerts.HOST_PROBLEMS:  # exactly one known word, no text
        print(
            "usage: python -m dmbot.owner_alert " + "|".join(alerts.HOST_PROBLEMS), file=sys.stderr
        )
        raise SystemExit(EXIT_BAD_NAME)  # (nothing is read, written or sent)
    load_dotenv(find_dotenv(usecwd=True))
    try:
        mail = load_mail_settings(os.environ)
    except MailConfigError as exc:
        print(f"Configuration problem: {exc}", file=sys.stderr)
        raise SystemExit(EXIT_FAILED) from exc
    alerter = alerts.Alerter(mail)  # (no Discord here: the email is the way, or the exit code says)
    alerter.say_if_off()
    path = Path(os.environ.get("DMBOT_DATA_DIR") or "data") / FILE_NAME
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with _locked(path):  # (held across the send, so two checks at once can't both send)
            code = asyncio.run(run(args[0], path, alerter))
    except OSError as exc:
        log.error("Couldn't open the owner alert file (%s)", type(exc).__name__)
        code = EXIT_FAILED
    raise SystemExit(code)


if __name__ == "__main__":
    main()
