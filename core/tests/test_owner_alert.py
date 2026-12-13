"""`python -m dmbot.owner_alert` (#5461): only the three named problems are accepted, nothing a
caller passes can reach an email, the once-an-hour limit and the daily cap hold across separate
runs (the command is a fresh process each time), and the exit codes. Addresses are example.com; no
mail is really sent."""

from __future__ import annotations

import json
import os
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from email.message import EmailMessage
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from dmbot import alerts, owner_alert
from dmbot.alerts import Alerter
from dmbot.mail import load_mail_settings

ENV = {
    "SMTP_HOST": "smtp.example.com",
    "SMTP_USER": "sender@example.com",
    "SMTP_APP_PASSWORD": "not-a-real-password",
    "MAIL_FROM": "DMbot <sender@example.com>",
    "OWNER_ALERT_EMAIL": "owner@example.com",
}


class Rig:
    """One run of the command: a new alerter each time (as a new process would have), sharing the
    state file and the clock, with the mail captured."""

    def __init__(self, tmp: str, *, fail_mail: bool = False, env: dict[str, str] | None = None):
        self.path = Path(tmp) / owner_alert.FILE_NAME
        self.sent: list[EmailMessage] = []
        self.now = 1_700_000_000.0
        self.fail_mail = fail_mail
        self.env = ENV if env is None else env

    async def _transport(self, message: EmailMessage) -> None:
        if self.fail_mail:
            raise OSError("smtp refused owner@example.com")
        self.sent.append(message)

    async def run(self, name: str) -> int:
        alerter = Alerter(
            load_mail_settings(self.env), transport=self._transport, clock=lambda: self.now
        )
        return await owner_alert.run(name, self.path, alerter)


class WhatItAccepts(unittest.IsolatedAsyncioTestCase):
    async def test_the_three_host_problems_are_the_only_ones(self) -> None:
        self.assertEqual(
            set(alerts.HOST_PROBLEMS), {"SERVICE_RESTARTED", "HOST_DISK_FULL", "MEMORY_LOW"}
        )

    async def test_an_unknown_name_exits_2_and_sends_nothing(self) -> None:
        with TemporaryDirectory() as tmp:
            rig = Rig(tmp)
            for name in (
                "AI_KEY_REFUSED",  # (a real problem, but not one the host may raise)
                "DISK_FULL",
                "MAIL_FAILED",
                "memory_low",
                "",
                "MEMORY_LOW; rm -rf /",
                "The disk /srv/secret.txt is full",
            ):
                with self.subTest(name=name):
                    self.assertEqual(await rig.run(name), 2)
            self.assertEqual(rig.sent, [])
            self.assertFalse(rig.path.exists())  # (nothing was remembered either)

    async def test_only_the_fixed_sentence_is_sent(self) -> None:
        with TemporaryDirectory() as tmp:
            for name in alerts.HOST_PROBLEMS:
                rig = Rig(tmp)
                rig.path.unlink(missing_ok=True)
                self.assertEqual(await rig.run(name), 0)
                (message,) = rig.sent
                self.assertEqual(message.get_content().strip(), alerts.HOST_PROBLEMS[name].value)
                self.assertEqual(message["To"], "owner@example.com")
                self.assertEqual(message["Subject"], "DMbot needs attention")


class TheLimitsHoldAcrossRuns(unittest.IsolatedAsyncioTestCase):
    async def test_once_an_hour_for_each_problem(self) -> None:
        with TemporaryDirectory() as tmp:
            rig = Rig(tmp)
            self.assertEqual(await rig.run("MEMORY_LOW"), 0)
            rig.now += 600
            with self.assertLogs("dmbot.owner_alert", level="INFO") as logged:
                self.assertEqual(await rig.run("MEMORY_LOW"), 0)  # (held back: still exit 0)
            self.assertEqual(len(rig.sent), 1)
            self.assertEqual(
                logged.records[0].getMessage(),
                "Owner alert MEMORY_LOW: held back (told lately, or today's limit is used)",
            )
            self.assertEqual(await rig.run("HOST_DISK_FULL"), 0)  # (another problem: its own hour)
            self.assertEqual(len(rig.sent), 2)
            rig.now += alerts.ALERT_EVERY_S
            self.assertEqual(await rig.run("MEMORY_LOW"), 0)
            self.assertEqual(len(rig.sent), 3)

    async def test_the_daily_cap_holds_across_runs(self) -> None:
        with TemporaryDirectory() as tmp:
            rig = Rig(tmp)
            for _ in range(alerts.ALERT_DAILY_MAX):
                self.assertEqual(await rig.run("MEMORY_LOW"), 0)
                rig.now += alerts.ALERT_EVERY_S
            self.assertEqual(len(rig.sent), alerts.ALERT_DAILY_MAX)
            self.assertEqual(await rig.run("MEMORY_LOW"), 0)  # (held back by the day's cap)
            self.assertEqual(len(rig.sent), alerts.ALERT_DAILY_MAX)
            rig.now += alerts.ALERT_WINDOW_S
            self.assertEqual(await rig.run("MEMORY_LOW"), 0)  # (a day later: room again)
            self.assertEqual(len(rig.sent), alerts.ALERT_DAILY_MAX + 1)

    async def test_the_file_holds_only_names_and_times(self) -> None:
        with TemporaryDirectory() as tmp:
            rig = Rig(tmp)
            await rig.run("SERVICE_RESTARTED")
            data = json.loads(rig.path.read_text(encoding="utf-8"))
            self.assertEqual(data, {"last": {"SERVICE_RESTARTED": rig.now}, "sent": [rig.now]})

    async def test_times_that_cannot_be_real_do_not_hold_a_problem_back_for_good(self) -> None:
        with TemporaryDirectory() as tmp:
            rig = Rig(tmp)
            for last in ("Infinity", "-Infinity", "NaN", str(rig.now + 86400)):
                text = '{"last": {"MEMORY_LOW": ' + last + '}, "sent": [' + last + "]}"
                rig.path.write_text(text, encoding="utf-8")
                with self.subTest(last=last):
                    before = len(rig.sent)
                    self.assertEqual(await rig.run("MEMORY_LOW"), 0)
                    self.assertEqual(len(rig.sent), before + 1)
                    rig.now += alerts.ALERT_EVERY_S

    async def test_a_file_that_cannot_be_read_is_started_again_not_fatal(self) -> None:
        for junk in ("not json", '{"last": 5}', '{"last": {"MEMORY_LOW": "soon"}, "sent": []}', ""):
            with self.subTest(junk=junk), TemporaryDirectory() as tmp:
                rig = Rig(tmp)
                rig.path.write_text(junk, encoding="utf-8")
                with self.assertLogs("dmbot.owner_alert", level="WARNING"):
                    self.assertEqual(await rig.run("MEMORY_LOW"), 0)
                self.assertEqual(len(rig.sent), 1)


class WhenTheSendFails(unittest.IsolatedAsyncioTestCase):
    async def test_a_failed_send_exits_1_and_is_tried_again_next_time(self) -> None:
        with TemporaryDirectory() as tmp:
            rig = Rig(tmp, fail_mail=True)
            with self.assertLogs("dmbot.alerts", level="ERROR") as logged:
                self.assertEqual(await rig.run("HOST_DISK_FULL"), 1)
            self.assertNotIn("owner@example.com", "\n".join(logged.output))
            self.assertFalse(rig.path.exists())  # (nothing was sent, so nothing to hold back)
            rig.fail_mail = False
            rig.now += 60
            self.assertEqual(await rig.run("HOST_DISK_FULL"), 0)
            self.assertEqual(len(rig.sent), 1)

    async def test_with_no_owner_address_nothing_is_sent_and_it_exits_1(self) -> None:
        with TemporaryDirectory() as tmp:
            rig = Rig(tmp, env={**ENV, "OWNER_ALERT_EMAIL": ""})
            self.assertEqual(await rig.run("MEMORY_LOW"), 1)
            self.assertEqual(rig.sent, [])


class TheLock(unittest.TestCase):
    def test_a_second_run_waits_until_the_first_has_finished(self) -> None:
        import threading
        import time

        order: list[str] = []
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / owner_alert.FILE_NAME

            def second() -> None:
                with owner_alert._locked(path):
                    order.append("second")

            with owner_alert._locked(path):
                thread = threading.Thread(target=second)
                thread.start()
                time.sleep(0.2)  # (long enough for it to have run, had it not been held)
                order.append("first")
            thread.join(timeout=5)
        self.assertEqual(order, ["first", "second"])


@contextmanager
def _env(**values: str) -> Iterator[None]:
    with mock.patch.dict(os.environ, values, clear=True):
        yield


class TheCommand(unittest.TestCase):
    def test_main_wants_exactly_one_known_word_and_touches_nothing_otherwise(self) -> None:
        with TemporaryDirectory() as tmp, _env(DMBOT_DATA_DIR=tmp, **ENV):
            for args in ([], ["MEMORY_LOW", "extra"], ["NOT_A_PROBLEM"], ["--help"]):
                with self.subTest(args=args), self.assertRaises(SystemExit) as stop:
                    owner_alert.main(args)
                self.assertEqual(stop.exception.code, 2)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_main_sends_through_the_alerter_and_remembers_in_the_data_dir(self) -> None:
        sent: list[EmailMessage] = []

        async def transport(message: EmailMessage) -> None:
            sent.append(message)

        with (
            TemporaryDirectory() as tmp,
            _env(DMBOT_DATA_DIR=tmp, **ENV),
            mock.patch("dmbot.owner_alert.load_dotenv"),
            mock.patch.object(
                alerts,
                "Alerter",
                lambda settings: Alerter(load_mail_settings(ENV), transport=transport),
            ),
            self.assertRaises(SystemExit) as stop,
        ):
            try:
                owner_alert.main(["MEMORY_LOW"])
            finally:  # (the file is read before the temporary folder goes)
                remembered = json.loads((Path(tmp) / owner_alert.FILE_NAME).read_text("utf-8"))
        self.assertEqual(stop.exception.code, 0)
        self.assertEqual(len(sent), 1)
        self.assertEqual(list(remembered["last"]), ["MEMORY_LOW"])

    def test_a_bad_mail_setting_exits_1(self) -> None:
        with (
            TemporaryDirectory() as tmp,
            _env(DMBOT_DATA_DIR=tmp, **{**ENV, "OWNER_ALERT_EMAIL": "not an address"}),
            mock.patch("dmbot.owner_alert.load_dotenv"),
            self.assertRaises(SystemExit) as stop,
        ):
            owner_alert.main(["MEMORY_LOW"])
        self.assertEqual(stop.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
