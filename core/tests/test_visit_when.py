"""What 📅 Change when writes on a kept visit (fact_times.md 2.7, #5407): pure, no database."""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import pytest

from dmbot.memory import visit_when as vw
from dmbot.memory.models import CONFIRMED, MemoryRuleError, Relation
from dmbot.timebot import named_times
from dmbot.timebot.calendar import minute_of
from dmbot.timebot.clock import MINUTES_PER_DAY, from_day_and_time

LEARNED = from_day_and_time(10, 15)  # Day 10, 3 pm


def visit(**when: Any) -> Relation:
    base = Relation(
        "a" * 32, "m" * 32, "located_in", "p" * 32, "was last seen in", 1.0, CONFIRMED, "dm", (),
        500, None, None, None, False, 500,
    )  # fmt: skip
    return dataclasses.replace(base, **when)


def day_choice(n: int) -> vw.VisitWhen:
    return vw.VisitWhen(vw.DAY, n)


class TestTheDay:
    def test_a_day_writes_its_minutes_and_dm(self) -> None:
        got = vw.changes(visit(learned_game_time=LEARNED), day_choice(2))
        assert got == {
            "when_from": "dm",
            "when_earliest": minute_of(2),
            "when_latest": minute_of(2) + MINUTES_PER_DAY - 1,
            "from_game_time": minute_of(2),
        }

    def test_the_day_it_was_learned_ends_when_it_was_learned(self) -> None:
        got = vw.changes(visit(learned_game_time=LEARNED), day_choice(10))
        assert got["when_latest"] == LEARNED

    def test_a_day_after_learning_is_refused_in_plain_words(self) -> None:
        with pytest.raises(MemoryRuleError) as err:
            vw.changes(visit(learned_game_time=LEARNED), day_choice(11))
        assert (
            str(err.value) == "That day is after the table heard about it. Pick Day 10 or earlier."
        )

    def test_with_no_learned_time_any_day_is_fine(self) -> None:
        got = vw.changes(visit(), day_choice(40))
        assert got["when_earliest"] == minute_of(40)

    @pytest.mark.parametrize("bad", [0, -1, 100_000])
    def test_a_day_the_clock_has_not_got_is_never_built(self, bad: int) -> None:
        with pytest.raises(ValueError):
            vw.VisitWhen(vw.DAY, bad)

    def test_a_day_choice_needs_a_day_and_the_others_have_none(self) -> None:
        with pytest.raises(ValueError):
            vw.VisitWhen(vw.DAY)
        with pytest.raises(ValueError):
            vw.VisitWhen(vw.LEARNED, 3)


class TestTheOthers:
    def test_as_it_was_learned(self) -> None:
        got = vw.changes(visit(learned_game_time=LEARNED), vw.VisitWhen(vw.LEARNED))
        assert got == {
            "when_from": "dm",
            "when_earliest": LEARNED,
            "when_latest": LEARNED,
            "from_game_time": LEARNED,
        }

    def test_as_it_was_learned_needs_a_learned_time(self) -> None:
        with pytest.raises(MemoryRuleError):
            vw.changes(visit(), vw.VisitWhen(vw.LEARNED))

    def test_not_known_clears_the_span_and_the_named_time_but_is_the_dms(self) -> None:
        got = vw.changes(
            visit(when_earliest=5, when_latest=9, when_in="{}", when_words="in the spring"),
            vw.VisitWhen(vw.UNKNOWN),
        )
        assert got == {
            "when_from": "dm",
            "when_earliest": None,
            "when_latest": None,
            "when_in": "",
            "from_game_time": None,
        }

    def test_each_choice_sets_the_known_day_to_its_own_earliest(self) -> None:
        old = visit(learned_game_time=LEARNED, from_game_time=3)
        for choice in (day_choice(2), vw.VisitWhen(vw.LEARNED), vw.VisitWhen(vw.UNKNOWN)):
            got = vw.changes(old, choice)
            assert got["from_game_time"] == got["when_earliest"]

    def test_a_different_summer_marks_the_named_time_apart_and_keeps_the_rest(self) -> None:
        named = named_times.read("the 2nd day of summer")
        assert named is not None
        got = vw.changes(visit(when_in=named.to_json()), vw.VisitWhen(vw.APART))
        assert set(got) == {"when_from", "when_in"}  # (the day is untouched)
        assert got["when_from"] == "dm"
        assert json.loads(str(got["when_in"])) == {**json.loads(named.to_json()), "apart": True}

    def test_a_different_summer_needs_a_named_time(self) -> None:
        with pytest.raises(MemoryRuleError):
            vw.changes(visit(), vw.VisitWhen(vw.APART))

    def test_two_summers_the_dm_split_are_never_ordered(self) -> None:
        a = named_times.read("the 2nd day of summer")
        b = named_times.read("the 3rd day of summer")
        assert a is not None and b is not None
        assert named_times.compare(a, b, same_session=True) is not None
        split = named_times.NamedTime.from_json(
            str(vw.changes(visit(when_in=b.to_json()), vw.VisitWhen(vw.APART))["when_in"])
        )
        assert split is not None
        assert named_times.compare(a, split, same_session=True) is None
