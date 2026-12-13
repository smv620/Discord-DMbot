"""The sidebar's stage lines (#5478, #5486): one line at the first stage, one "still working" line
with the time if the wait goes on, none after the answer, none for a table question."""

from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from dmbot.sidebar import stage


class TheLines(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.said: list[str] = []

        async def speaker(text: str) -> None:
            self.said.append(text)

        self.speaker = speaker

    async def test_a_quick_answer_gets_the_stage_line_and_no_still_line(self) -> None:
        async with stage.speaking(self.speaker):
            stage.say(stage.CALENDAR)
        await asyncio.sleep(0)
        self.assertEqual(self.said, [stage.CALENDAR])

    async def test_a_long_wait_says_so_once_with_the_time(self) -> None:
        with mock.patch.object(stage, "STILL_AFTER_S", 0.05):
            async with stage.speaking(self.speaker):
                stage.say(stage.CALENDAR)
                await asyncio.sleep(0.2)
        self.assertEqual(len(self.said), 2)
        self.assertEqual(self.said[0], stage.CALENDAR)
        self.assertIn("Still working", self.said[1])
        self.assertIn("seconds so far", self.said[1])

    async def test_a_plain_wait_with_no_stage_line_is_told_still_working(self) -> None:
        with mock.patch.object(stage, "STILL_AFTER_S", 0.05):
            async with stage.speaking(self.speaker):
                await asyncio.sleep(0.2)
        self.assertEqual(len(self.said), 1)
        self.assertIn("Still working", self.said[0])

    async def test_a_quick_plain_answer_says_nothing(self) -> None:
        async with stage.speaking(self.speaker):
            await asyncio.sleep(0)
        await asyncio.sleep(0.01)
        self.assertEqual(self.said, [])

    async def test_an_answer_that_fails_stops_the_still_line(self) -> None:
        with mock.patch.object(stage, "STILL_AFTER_S", 0.05):
            with self.assertRaises(RuntimeError):
                async with stage.speaking(self.speaker):
                    raise RuntimeError("the answer failed")
            await asyncio.sleep(0.2)
        self.assertEqual(self.said, [])

    async def test_an_answer_that_is_cancelled_stops_the_still_line(self) -> None:
        async def waiting() -> None:
            async with stage.speaking(self.speaker):
                await asyncio.sleep(30)

        with mock.patch.object(stage, "STILL_AFTER_S", 0.2):
            task = asyncio.get_running_loop().create_task(waiting())
            await asyncio.sleep(0.01)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            await asyncio.sleep(0.4)
        self.assertEqual(self.said, [])

    async def test_nothing_is_said_after_the_answer(self) -> None:
        with mock.patch.object(stage, "STILL_AFTER_S", 0.1):
            async with stage.speaking(self.speaker):
                stage.say(stage.CALENDAR)
            await asyncio.sleep(0.3)
        self.assertEqual(self.said, [stage.CALENDAR])

    async def test_a_table_question_gets_nothing(self) -> None:
        with mock.patch.object(stage, "STILL_AFTER_S", 0.01):
            async with stage.speaking(None):
                stage.say(stage.CALENDAR)
                await asyncio.sleep(0.05)
        self.assertEqual(self.said, [])

    async def test_a_failing_speaker_never_raises(self) -> None:
        async def broken(text: str) -> None:
            raise RuntimeError("down")

        async with stage.speaking(broken):
            stage.say(stage.CALENDAR)
