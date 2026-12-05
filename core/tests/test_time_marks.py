"""The DM's mark, "today is the 10th day of summer" (#5389, docs/design/fact_times.md 2.4a, 7a):
the shape, its checks, and turning a time of the same summer into a game day. Pure."""

from __future__ import annotations

import pytest

from dmbot.timebot.marks import Mark, marks_from_json, marks_ok, marks_to_json
from dmbot.timebot.named_times import NamedTime, Order


def season(time: str = "summer", **kw: object) -> NamedTime:
    return NamedTime(cycle="season", time=time, **kw)  # type: ignore[arg-type]


def moon(time: str = "full", **kw: object) -> NamedTime:
    return NamedTime(cycle="moon", time=time, **kw)  # type: ignore[arg-type]


class TestMarkShape:
    def test_a_season_mark_needs_a_day_to_count_from(self) -> None:
        assert Mark(40, season(day=10)).position == 10
        assert Mark(40, season(edge="first")).position == 1
        for bad in (season(), season(part="early"), season(edge="last")):
            with pytest.raises(ValueError, match="not a mark"):
                Mark(40, bad)

    def test_game_day_starts_at_one(self) -> None:
        Mark(1, season(day=2))
        with pytest.raises(ValueError, match="not a mark"):
            Mark(0, season(day=2))

    def test_a_moon_mark_is_a_phase_with_nights(self) -> None:
        assert Mark(5, moon()).position == 0
        assert Mark(5, moon(nights=2)).position == 2

    def test_json_round_trip(self) -> None:
        for m in (
            Mark(40, season(day=10)),
            Mark(7, moon("new", nights=-1)),
            Mark(3, season(edge="first")),
        ):
            assert Mark.from_json(m.to_json()) == m

    @pytest.mark.parametrize(
        "text",
        [
            None,
            "",
            "nope",
            "[]",
            '{"day":40}',
            '{"in":{"cycle":"season","time":"summer","day":10}}',
            '{"day":"40","in":{"cycle":"season","time":"summer","day":10}}',
            '{"day":0,"in":{"cycle":"season","time":"summer","day":10}}',
            '{"day":40,"in":{"cycle":"season","time":"summer"}}',
            '{"day":40,"in":"summer"}',
            '{"day":40,"in":{"cycle":"season","time":"summer","day":10},"x":1}',
        ],
    )
    def test_from_json_rejects(self, text: str | None) -> None:
        assert Mark.from_json(text) is None


class TestGameDay:
    def test_the_example_from_the_design(self) -> None:
        # Day 40 is the 10th day of summer, so the 2nd day of summer is Day 32.
        mark = Mark(40, season(day=10))
        assert mark.game_day_of(season(day=2), same_session=True) == 32
        assert mark.game_day_of(season(day=10), same_session=True) == 40
        assert mark.game_day_of(season(day=12), same_session=True) == 42
        assert mark.game_day_of(season(edge="first"), same_session=True) == 31

    def test_unknown_distance_is_none(self) -> None:
        mark = Mark(40, season(day=10))
        for other in (season(), season(part="early"), season(edge="last")):
            assert mark.game_day_of(other, same_session=True) is None

    def test_only_the_same_summer(self) -> None:
        mark = Mark(40, season(day=10))
        assert mark.game_day_of(season("winter", day=2), same_session=True) is None
        assert mark.game_day_of(season(day=2, which="last"), same_session=True) is None
        assert mark.game_day_of(season(day=2)) is None  # learned apart, distance not known
        assert mark.game_day_of(season(day=2), days_apart=30) == 32
        assert mark.game_day_of(season(day=2), days_apart=31) is None

    def test_before_day_one_is_none(self) -> None:
        mark = Mark(3, season(day=10))
        assert mark.game_day_of(season(day=8), same_session=True) == 1
        assert mark.game_day_of(season(day=7), same_session=True) is None

    def test_moon_nights(self) -> None:
        mark = Mark(20, moon())
        assert mark.game_day_of(moon(nights=3), same_session=True) == 23
        assert mark.game_day_of(moon(), same_session=True) == 20
        assert mark.game_day_of(moon("new"), same_session=True) is None
        assert Mark(20, moon(nights=2)).game_day_of(moon(nights=-1), same_session=True) == 17
        assert mark.game_day_of(moon(nights=3), days_apart=8) is None


class TestMarkOrder:
    def test_a_mark_ties_two_phases_to_one_moon(self) -> None:
        mark = Mark(20, moon())
        both = {"same_session": True, "a_same_session": True, "b_same_session": True}
        assert mark.compare(moon("new"), moon("full"), **both) == Order("before")
        assert mark.compare(moon("waning"), moon("new"), **both) == Order("after")

    def test_without_a_mark_nothing_ties_them(self) -> None:
        from dmbot.timebot.named_times import compare

        assert compare(moon("new"), moon("full"), same_session=True) is None

    def test_not_tied_when_learned_too_far_from_the_mark(self) -> None:
        mark = Mark(20, moon())
        assert mark.compare(moon("new"), moon("full"), a_days_apart=8, b_days_apart=8) is None

    def test_a_mark_of_another_which_does_not_tie(self) -> None:
        mark = Mark(20, moon(which="last"))
        both = {"same_session": True, "a_same_session": True, "b_same_session": True}
        assert mark.compare(moon("new"), moon("full"), **both) is None

    def test_a_season_orders_as_without_a_mark(self) -> None:
        mark = Mark(40, season(day=10))
        got = mark.compare(season(day=2), season(day=3), same_session=True)
        assert got == Order("before", 1)


class TestMarkList:
    def test_one_per_cycle_and_which(self) -> None:
        summer = Mark(40, season(day=10))
        last_summer = Mark(5, season(day=3, which="last"))
        full = Mark(20, moon())
        assert marks_ok([summer, last_summer, full])
        assert not marks_ok([summer, Mark(41, season("winter", day=2))])  # two seasons, same which
        assert not marks_ok([full, Mark(21, moon("new"))])  # one moon mark, whatever the phase

    def test_list_round_trip(self) -> None:
        marks = [Mark(40, season(day=10)), Mark(20, moon(nights=1))]
        assert marks_from_json(marks_to_json(marks)) == marks
        assert marks_from_json(None) == []
        assert marks_from_json("") == []

    def test_a_list_that_breaks_the_rule_is_refused(self) -> None:
        with pytest.raises(ValueError, match="two marks"):
            marks_to_json([Mark(1, moon()), Mark(2, moon("new"))])
        text = (
            '[{"day":1,"in":{"cycle":"moon","time":"full"}},'
            '{"day":2,"in":{"cycle":"moon","time":"new"}}]'
        )
        assert marks_from_json(text) is None

    @pytest.mark.parametrize("text", ["nope", "{}", "[1]", '[{"day":1}]'])
    def test_a_bad_list_is_none_whole(self, text: str) -> None:
        assert marks_from_json(text) is None
