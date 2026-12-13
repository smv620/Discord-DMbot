"""Which event a question names in the date tools (#5469, slice 4a): a `GameTime.when` question of
kind `event` finds the story's events by the kind its words say and by the words of their labels,
so slice 4b (visits) cannot change those answers silently. Invented names only."""

from __future__ import annotations

import unittest

from dmbot.timebot import calendar as cal
from dmbot.timebot import game_time as gt
from dmbot.timebot.clock import MINUTES_PER_DAY

HARPTOS = cal.Calendar(cal.HARPTOS, start=cal.DayOne(1493, 0))  # Day 1 = Hammer 1st, 1493 DR
TODAY_DAY = 20
SOURCE = "the DM's notes"

# (label, kind, day), in the order the story gives them.
EVENTS = [
    ("Mara was in Bryn Shander", "visit", 5),
    ("Mara was in Targos", "visit", 9),
    ("Garret time limit", "limit", 30),
    ("Hlin's job time limit", "limit", 12),
    ("The party's last long rest", "rest", 18),
    ("Session one", "session", 3),
]


def tool() -> gt.GameTime:
    events = tuple(gt.Event(label, kind, day, SOURCE) for label, kind, day in EVENTS)
    return gt.GameTime(gt.View(HARPTOS, (TODAY_DAY - 1) * MINUTES_PER_DAY, events=events))


def event(text: str) -> dict[str, object]:
    return {"kind": "event", "text": text, "coming": "none"}


def labels(got: dict[str, object]) -> list[str]:
    matches = got["matches"]
    assert isinstance(matches, list)
    return [m["label"] for m in matches]


class TheEvents(unittest.TestCase):
    def test_each_question_names_these_events(self) -> None:
        # Each row: (the question's words, the labels it must name, in order). The empty list means
        # a miss, which is pinned as the same miss whatever was missing.
        miss = {"found": False, "reason": gt.NOTHING}
        cases: list[tuple[str, list[str] | dict[str, object]]] = [
            ("Garret deadline", ["Garret time limit"]),
            ("the deadline", ["Garret time limit", "Hlin's job time limit"]),
            ("when did Hlin's job expire", ["Hlin's job time limit"]),
            ("the last long rest", ["The party's last long rest"]),
            # Pinned as the code gives it: "rested" is not a kind word, and no label has it.
            ("when we rested", miss),
            ("Mara was in Bryn Shander", ["Mara was in Bryn Shander"]),
            ("Mara was in", ["Mara was in Bryn Shander", "Mara was in Targos"]),
            ("Bryn", ["Mara was in Bryn Shander"]),
            # Pinned as the code gives it: "first" is a skip word, so this is every session.
            ("the first session", ["Session one"]),
            ("Ox", miss),
            ("the", miss),
            ("dragon", miss),
            # A visit's kind is not a limit: the kind filter, not the name words, keeps it out.
            ("Garret visit", miss),
        ]
        for text, expected in cases:
            with self.subTest(text):
                got = tool().when(event(text))
                if isinstance(expected, dict):
                    self.assertEqual(got, expected)
                else:
                    self.assertTrue(got["found"])
                    self.assertEqual(labels(got), expected)

    def test_refs_follow_the_order_of_the_matches(self) -> None:
        t = tool()
        got = t.when(event("Mara was in"))
        matches = got["matches"]
        assert isinstance(matches, list)
        self.assertEqual(matches[0]["ref"], "t1")
        self.assertEqual(matches[1]["ref"], "t2")
        self.assertEqual(t.refs, {"t1": (5, SOURCE), "t2": (9, SOURCE)})  # (Day 5 and Day 9)


if __name__ == "__main__":
    unittest.main()
