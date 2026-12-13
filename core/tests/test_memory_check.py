"""The memory check (#5461): reading /proc/meminfo, the thresholds, each level said at most once an
hour, the owner told at the alert level by the usual fixed message, a file that cannot be read or
makes no sense, and the settings. Invented numbers; no real memory is read."""

from __future__ import annotations

import asyncio
import logging
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, cast

from dmbot import alerts
from dmbot.alerts import Problem
from dmbot.config import ConfigError, Settings, load_settings
from dmbot.disk_check import SAY_EVERY_S
from dmbot.memory_check import MemoryWatch, Result, look, parse_meminfo, read_meminfo
from tests.test_config import BASE

GB = 1024**3
MEMINFO = """MemTotal:       16384000 kB
MemFree:          500000 kB
MemAvailable:    8192000 kB
Buffers:          100000 kB
"""


class ReadingMeminfo(unittest.TestCase):
    def test_it_reads_the_total_and_what_is_available_in_bytes(self) -> None:
        self.assertEqual(parse_meminfo(MEMINFO), (16384000 * 1024, 8192000 * 1024))

    def test_a_file_without_both_numbers_is_refused(self) -> None:
        for text in (
            "",
            "MemTotal: 100 kB\n",  # (no MemAvailable: an old kernel)
            "MemAvailable: 100 kB\n",
            "MemTotal: 0 kB\nMemAvailable: 0 kB\n",
            "MemTotal: 100 kB\nMemAvailable: 200 kB\n",  # (more available than there is)
            "MemTotal: lots kB\nMemAvailable: 100 kB\n",
            "MemTotal: 100 MB\nMemAvailable: 50 MB\n",  # (a unit it does not know)
            "MemTotal: 100\nMemAvailable: 50\n",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_meminfo(text)

    def test_a_real_file_is_read_and_a_missing_one_is_an_oserror(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "meminfo"
            path.write_text(MEMINFO, encoding="ascii")
            self.assertEqual(read_meminfo(path)[0], 16384000 * 1024)
            with self.assertRaises(OSError):
                read_meminfo(Path(tmp) / "nothing")


class TheWatch(unittest.TestCase):
    def watch(self, used_pct: int) -> tuple[MemoryWatch, list[float]]:
        clock = [0.0]
        self.used = used_pct

        def read() -> tuple[int, int]:
            return 16 * GB, (100 - self.used) * 16 * GB // 100

        return MemoryWatch(read=read, clock=lambda: clock[0]), clock

    def test_a_healthy_server_says_nothing(self) -> None:
        watch, _ = self.watch(40)
        with self.assertNoLogs("dmbot.memory_check", level="WARNING"):
            got = watch.check()
        assert got.reading is not None
        self.assertEqual((got.reading.used_pct, got.reading.free_gb), (40, 9.6))
        self.assertEqual(got.alerts, [])

    def test_the_warning_level_logs_a_warning_with_counts_only_and_tells_no_one(self) -> None:
        watch, _ = self.watch(88)
        with self.assertLogs("dmbot.memory_check", level="WARNING") as logged:
            got = watch.check()
        self.assertEqual(len(logged.records), 1)
        self.assertEqual(logged.records[0].levelno, logging.WARNING)
        self.assertEqual(
            logged.records[0].getMessage(),
            "Memory check: the server's memory is 88% used, 1.9 GB free",
        )
        self.assertEqual(got.alerts, [])

    def test_the_alert_level_logs_an_error_and_asks_to_tell_the_owner(self) -> None:
        watch, _ = self.watch(96)
        with self.assertLogs("dmbot.memory_check", level="ERROR") as logged:
            got = watch.check()
        self.assertEqual(logged.records[0].levelno, logging.ERROR)
        self.assertEqual(got.alerts, [Problem.MEMORY_LOW])

    def test_the_level_is_the_percent_rounded_down(self) -> None:
        """94.6% is 94% and a warning: it is never logged "95% used" at the warning level."""
        watch = MemoryWatch(read=lambda: (1000, 54))
        with self.assertLogs("dmbot.memory_check", level="WARNING") as logged:
            got = watch.check()
        self.assertEqual(got.alerts, [])
        self.assertIn("94% used", logged.records[0].getMessage())

    def test_each_level_is_said_once_an_hour_and_again_after(self) -> None:
        watch, clock = self.watch(96)
        self.assertEqual(len(watch.check().alerts), 1)
        clock[0] += 600
        self.assertEqual(watch.check().alerts, [])  # (ten minutes later: still the same hour)
        clock[0] += SAY_EVERY_S
        self.assertEqual(len(watch.check().alerts), 1)

    def test_a_warning_is_said_once_an_hour_too(self) -> None:
        watch, clock = self.watch(88)
        with self.assertLogs("dmbot.memory_check", level="WARNING"):
            watch.check()
        clock[0] += 600
        with self.assertNoLogs("dmbot.memory_check", level="WARNING"):
            watch.check()
        clock[0] += SAY_EVERY_S
        with self.assertLogs("dmbot.memory_check", level="WARNING"):
            watch.check()

    def test_a_server_that_got_worse_is_said_at_the_new_level_at_once(self) -> None:
        watch, clock = self.watch(88)
        with self.assertLogs("dmbot.memory_check", level="WARNING"):
            watch.check()
        self.used = 97
        clock[0] += 60
        with self.assertLogs("dmbot.memory_check", level="ERROR"):
            got = watch.check()
        self.assertEqual(got.alerts, [Problem.MEMORY_LOW])

    def test_the_levels_can_be_moved(self) -> None:
        watch = MemoryWatch(warn_pct=50, alert_pct=60, read=lambda: (100, 35))  # (65% used)
        with self.assertLogs("dmbot.memory_check", level="ERROR"):
            self.assertEqual(watch.check().alerts, [Problem.MEMORY_LOW])

    def test_an_unreadable_or_odd_file_logs_once_an_hour_and_alerts_nothing(self) -> None:
        clock = [0.0]
        for error in (FileNotFoundError("/proc/meminfo"), ValueError("odd numbers")):
            clock[0] += 10 * SAY_EVERY_S

            def read(error: Exception = error) -> tuple[int, int]:
                raise error

            watch = MemoryWatch(read=read, clock=lambda: clock[0])
            with self.assertLogs("dmbot.memory_check", level="WARNING") as logged:
                got = watch.check()
            self.assertEqual(got, Result(None, []))
            self.assertEqual(
                logged.records[0].getMessage(),
                f"Memory check: couldn't read the memory figures ({type(error).__name__})",
            )
            self.assertNotIn("/proc", logged.records[0].getMessage())
            with self.assertNoLogs("dmbot.memory_check", level="WARNING"):
                watch.check()  # (the same trouble a moment later is not said again)


class TheRealPath(unittest.IsolatedAsyncioTestCase):
    """The look is made in a worker thread, but the owner alert must start on the event loop:
    `raise_alert` starts a task, which a thread cannot (as in the disk check)."""

    async def test_the_alert_reaches_the_alerter_from_a_look_made_in_a_thread(self) -> None:
        told: list[Problem] = []

        class Stand:
            async def alert(self, problem: Problem) -> None:
                told.append(problem)

        watch = MemoryWatch(read=lambda: (100, 2))
        before = alerts._current
        alerts._current = cast(Any, Stand())
        try:
            with self.assertLogs("dmbot.memory_check", level="ERROR"):
                got = await look(watch)
            for _ in range(3):
                await asyncio.sleep(0)  # (let the task `raise_alert` started run)
        finally:
            alerts._current = before
        self.assertEqual(got.alerts, [Problem.MEMORY_LOW])
        self.assertEqual(told, [Problem.MEMORY_LOW])

    async def test_a_look_that_fails_is_a_line_and_not_an_error(self) -> None:
        class Broken(MemoryWatch):
            def check(self) -> Result:
                raise RuntimeError("boom")

        with self.assertLogs("dmbot.memory_check", level="WARNING") as logged:
            got = await look(Broken())
        self.assertEqual(got, Result(None, []))
        self.assertEqual(logged.records[0].getMessage(), "Memory check failed (RuntimeError)")


class TheSettings(unittest.TestCase):
    def settings(self, **env: str) -> Settings:
        return load_settings({**BASE, **env})

    def test_the_defaults_are_85_and_95(self) -> None:
        got = self.settings()
        self.assertEqual((got.memory_warn_pct, got.memory_alert_pct), (85, 95))

    def test_they_can_be_set(self) -> None:
        got = self.settings(DMBOT_MEMORY_WARN_PCT="70", DMBOT_MEMORY_ALERT_PCT="90")
        self.assertEqual((got.memory_warn_pct, got.memory_alert_pct), (70, 90))

    def test_a_bad_value_or_warn_not_below_alert_refuses_to_start(self) -> None:
        for env in (
            {"DMBOT_MEMORY_WARN_PCT": "abc"},
            {"DMBOT_MEMORY_ALERT_PCT": "0"},
            {"DMBOT_MEMORY_ALERT_PCT": "100"},
            {"DMBOT_MEMORY_WARN_PCT": "96"},
            {"DMBOT_MEMORY_WARN_PCT": "90", "DMBOT_MEMORY_ALERT_PCT": "90"},
        ):
            with self.subTest(env=env), self.assertRaises(ConfigError):
                self.settings(**env)


if __name__ == "__main__":
    unittest.main()
