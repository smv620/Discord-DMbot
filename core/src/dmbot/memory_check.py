"""A warning before the server runs out of memory (#5461).

When Linux runs out of memory it kills a process, Docker restarts it, and nobody is told: at the
table DMbot drops out of voice for about a minute. Every few minutes this reads `/proc/meminfo`
(inside a container that shows the host's memory, which is what runs out) and compares what is
available with the total. At the warning level (85% used by default) a WARNING line is logged, at
the alert level (95%) an ERROR line and one fixed message to the owner by the existing owner alert
(`alerts`, never to a DM, a player or a channel). Each level speaks at most once an hour. Only
percentages and free gigabytes ever appear in the log. It copies `disk_check` and shares its
levels and its timing, so the two behave alike.

Other containers' memory and restarts can't be seen from here: those checks run on the host and
raise their alert through `python -m dmbot.owner_alert`.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from dmbot.alerts import Problem, raise_alert
from dmbot.disk_check import ALERT, CHECK_EVERY_S, GB, SAY_EVERY_S, WARN, level_of

log = logging.getLogger(__name__)

MEMINFO = Path("/proc/meminfo")


@dataclass(frozen=True, slots=True)
class Reading:
    used_pct: int
    free_gb: float


@dataclass(frozen=True, slots=True)
class Result:
    """One look: what was read (None when it could not be), and the owner alerts that are due. The
    alerts are sent by the caller, on the event loop (`raise_alert` starts a task, which a worker
    thread cannot)."""

    reading: Reading | None
    alerts: list[Problem]


def parse_meminfo(text: str) -> tuple[int, int]:
    """(total, available) bytes from the text of `/proc/meminfo`. Pure. A file that does not hold
    both numbers, or holds ones that make no sense, is a ValueError: "available" is what the kernel
    says new work could use without swapping, so it is the right measure, never "free"."""
    found: dict[str, int] = {}
    for line in text.splitlines():
        name, _, rest = line.partition(":")
        if name in ("MemTotal", "MemAvailable"):
            parts = rest.split()
            if (
                len(parts) != 2
                or parts[1] != "kB"
                or not (parts[0].isascii() and parts[0].isdigit())
            ):
                raise ValueError("odd line")
            found[name] = int(parts[0]) * 1024
    total, available = found.get("MemTotal", 0), found.get("MemAvailable", -1)
    if total <= 0 or not 0 <= available <= total:
        raise ValueError("odd numbers")
    return total, available


def read_meminfo(path: Path = MEMINFO) -> tuple[int, int]:
    return parse_meminfo(path.read_text(encoding="ascii", errors="replace"))


class MemoryWatch:
    """Reads the server's memory and says so when it is running out."""

    def __init__(
        self,
        *,
        warn_pct: int = 85,
        alert_pct: int = 95,
        read: Callable[[], tuple[int, int]] = read_meminfo,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._warn, self._alert_at = warn_pct, alert_pct
        self._read = read
        self._clock = clock
        self._said: dict[str, float] = {}  # level -> when it was last said

    def _due(self, level: str) -> bool:
        now = self._clock()
        last = self._said.get(level)
        if last is not None and now - last < SAY_EVERY_S:
            return False
        self._said[level] = now
        return True

    def check(self) -> Result:
        """One look (in a worker thread: it only reads and logs). A file that cannot be read or
        makes no sense is one WARNING line an hour and no alert: a broken check must not wake the
        owner."""
        try:
            total, available = self._read()
        except (OSError, ValueError) as exc:  # no /proc (not Linux), or a file of odd contents
            if self._due("unreadable"):
                log.warning(
                    "Memory check: couldn't read the memory figures (%s)", type(exc).__name__
                )
            return Result(None, [])
        # Rounded down, as the disk check's: 94.6% is 94% and a warning, never "95% used".
        pct = math.floor((total - available) * 100 / total)
        reading = Reading(pct, round(available / GB, 1))
        level = level_of(pct, self._warn, self._alert_at)
        if level == ALERT and self._due(ALERT):
            log.error(
                "Memory check: the server's memory is %d%% used, %.1f GB free",
                reading.used_pct, reading.free_gb,
            )  # fmt: skip
            return Result(reading, [Problem.MEMORY_LOW])
        if level == WARN and self._due(WARN):
            log.warning(
                "Memory check: the server's memory is %d%% used, %.1f GB free",
                reading.used_pct, reading.free_gb,
            )  # fmt: skip
        return Result(reading, [])


async def look(watch: MemoryWatch) -> Result:
    """One look from the event loop: the reading in a worker thread, the owner alert from here.
    Never raises: a failed look is one line."""
    try:
        result = await asyncio.to_thread(watch.check)
    except Exception as exc:  # the check must never stop the bot
        log.warning("Memory check failed (%s)", type(exc).__name__)
        return Result(None, [])
    if Problem.MEMORY_LOW in result.alerts:
        try:  # (a named problem, as `alerts` requires of every caller: never a value that was read)
            raise_alert(Problem.MEMORY_LOW)
        except Exception as exc:  # an alert that cannot start is a line, not the end of the loop
            log.warning("Memory check: couldn't raise the owner alert (%s)", type(exc).__name__)
    return result


__all__ = ["CHECK_EVERY_S", "MemoryWatch", "Reading", "Result", "look", "parse_meminfo"]
