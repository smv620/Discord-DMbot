"""The DM's events for the date tools (#5469 slices 4 and 4b): each part is kept apart (one that
is slow or fails leaves out only itself), a cold lookup gives no visits but never an error, and a
visit becomes an event with its names. Invented names only."""

from __future__ import annotations

import asyncio
import time
import unittest
from types import SimpleNamespace
from typing import Any

from dmbot.sidebar import dm_events as de
from dmbot.timebot.clock import MINUTES_PER_DAY as DAY


def visit(label: str = "Mara was in Targos", day: int | None = 9, **kw: Any) -> Any:
    return SimpleNamespace(
        **{
            "label": label,
            "day": day,
            "words": "",
            "about": False,
            "names": frozenset({"mara", "targos"}),
            **kw,
        }
    )


class FakeMemory:
    def __init__(self, limits: Any = None, visits: Any = None) -> None:
        self.limits = [("Garret", 30 * DAY)] if limits is None else limits
        self.visits = [visit()] if visits is None else visits
        self.visit_calls = 0

    async def dated_time_limits(self, guild_id: int, campaign_id: str) -> Any:
        if isinstance(self.limits, Exception):
            raise self.limits
        if self.limits == "slow":
            await asyncio.sleep(5)
        return self.limits

    async def dm_visit_times(self, guild_id: int, campaign_id: str, lookup: Any) -> Any:
        self.visit_calls += 1
        if isinstance(self.visits, Exception):
            raise self.visits
        return self.visits


async def rest_day_3() -> int | None:
    return 2 * DAY + 5


async def a_lookup(seconds: float) -> Any:
    return object()


async def no_lookup(seconds: float) -> Any:
    return None


def run(**kw: Any) -> list[Any]:
    args: dict[str, Any] = {"last_long_rest": rest_day_3, "memory": FakeMemory(), "names": a_lookup}
    args.update(kw)
    return asyncio.run(de.dm_events(1, "c1", **args))


class TheEvents(unittest.TestCase):
    def test_the_rest_the_limits_and_the_visits_are_all_there(self) -> None:
        got = run()
        self.assertEqual([(e.kind, e.day) for e in got], [("rest", 3), ("limit", 31), ("visit", 9)])
        self.assertEqual(got[2].source, "a fact you confirmed")

    def test_no_clock_and_no_rest_yet_leave_out_the_rest(self) -> None:
        async def none() -> int | None:
            return None

        async def zero() -> int | None:
            return 0

        for reader in (none, zero):
            self.assertEqual([e.kind for e in run(last_long_rest=reader)], ["limit", "visit"])

    def test_a_failing_clock_keeps_the_rest(self) -> None:
        async def broken() -> int | None:
            raise RuntimeError("down")

        self.assertEqual([e.kind for e in run(last_long_rest=broken)], ["limit", "visit"])

    def test_a_failed_or_slow_limits_read_keeps_the_rest_and_the_visits(self) -> None:
        for bad in (RuntimeError("down"), "slow"):
            with self.subTest(str(bad)):
                original = de.PART_WAIT_S
                de.PART_WAIT_S = 0.05
                try:
                    got = run(memory=FakeMemory(limits=bad))
                finally:
                    de.PART_WAIT_S = original
                self.assertEqual([e.kind for e in got], ["rest", "visit"])

    def test_a_slow_visit_read_keeps_the_rest_and_the_limits(self) -> None:
        async def slow_names(seconds: float) -> Any:
            await asyncio.sleep(5)

        class SlowVisits(FakeMemory):
            async def dm_visit_times(self, guild_id: int, campaign_id: str, lookup: Any) -> Any:
                await asyncio.sleep(5)

        for kw in ({"names": slow_names}, {"memory": SlowVisits()}):
            with self.subTest(list(kw)):
                original = de.PART_WAIT_S
                de.PART_WAIT_S = 0.05
                try:
                    got = run(**kw)
                finally:
                    de.PART_WAIT_S = original
                self.assertEqual([e.kind for e in got], ["rest", "limit"])

    def test_slow_parts_wait_together_not_one_after_another(self) -> None:
        async def slow_rest() -> int | None:
            await asyncio.sleep(5)
            return None

        class SlowAll(FakeMemory):
            async def dated_time_limits(self, guild_id: int, campaign_id: str) -> Any:
                await asyncio.sleep(5)

            async def dm_visit_times(self, guild_id: int, campaign_id: str, lookup: Any) -> Any:
                await asyncio.sleep(5)

        original = de.PART_WAIT_S
        de.PART_WAIT_S = 0.2
        try:
            started = time.monotonic()
            got = run(last_long_rest=slow_rest, memory=SlowAll())
            took = time.monotonic() - started
        finally:
            de.PART_WAIT_S = original
        self.assertEqual(got, [])
        self.assertLess(took, 0.5)  # (one after another would be 0.6 s)

    def test_a_failing_visit_read_keeps_the_clock_events(self) -> None:
        got = run(memory=FakeMemory(visits=RuntimeError("down")))
        self.assertEqual([e.kind for e in got], ["rest", "limit"])

    def test_a_cold_lookup_gives_no_visits_and_never_reads_them(self) -> None:
        memory = FakeMemory()
        got = run(memory=memory, names=no_lookup)
        self.assertEqual([e.kind for e in got], ["rest", "limit"])
        self.assertEqual(memory.visit_calls, 0)

    def test_no_memory_or_no_names_means_no_visits(self) -> None:
        self.assertEqual([e.kind for e in run(memory=None)], ["rest"])
        self.assertEqual([e.kind for e in run(names=None)], ["rest", "limit"])

    def test_a_visits_about_and_names_are_carried_and_its_words_cut(self) -> None:
        seen = visit("Mara was in Bryn", None, words="a\nb " + "y" * 200, about=True)
        got = run(memory=FakeMemory(visits=[seen]))
        event = got[-1]
        self.assertEqual((event.day, event.about), (None, True))
        self.assertEqual(event.names, frozenset({"mara", "targos"}))
        self.assertTrue(event.words.startswith("a b yy"))
        self.assertLessEqual(len(event.words), 80)


if __name__ == "__main__":
    unittest.main()
