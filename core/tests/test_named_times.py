"""The built-in season and moon words (#5388, docs/design/fact_times.md 2.4a): what is read, what
is never read, when two times are the same one, and what is ordered. Pure; no database."""

from __future__ import annotations

import pytest

from dmbot.timebot import named_times as nt
from dmbot.timebot.named_times import NamedTime, Order, compare, read, same_one


def season(time: str = "summer", **kw: object) -> NamedTime:
    return NamedTime(cycle="season", time=time, **kw)  # type: ignore[arg-type]


def moon(time: str = "full", **kw: object) -> NamedTime:
    return NamedTime(cycle="moon", time=time, **kw)  # type: ignore[arg-type]


class TestRead:
    @pytest.mark.parametrize(
        ("words", "expected"),
        [
            ("the 2nd day of summer", season(day=2)),
            ("the second day of summer", season(day=2)),
            ("the 10th day of the fall", season("autumn", day=10)),
            ("the first day of winter", season("winter", edge="first")),
            ("the 1st day of winter", season("winter", edge="first")),
            ("the last day of spring", season("spring", edge="last")),
            ("on the 3rd day of last summer", season(day=3, which="last")),
            ("early summer", season(part="early")),
            ("late autumn", season("autumn", part="late")),
            ("the middle of winter", season("winter", part="middle")),
            ("the end of autumn", season("autumn", part="late")),
            ("the beginning of spring", season("spring", part="early")),
            ("at midsummer", season(part="middle")),
            ("at midwinter", season("winter", part="middle")),
            ("in summer", season()),
            ("in the summer", season()),
            ("during the fall", season("autumn")),
            ("this summer", season()),
            ("that summer", season()),
            ("In the Fall", season("autumn")),
            ("last summer", season(which="last")),
            ("two summers ago", season(which="2 ago")),
            ("three winters back", season("winter", which="3 ago")),
            ("12 springs ago", season("spring", which="12 ago")),
            ("under the full moon", moon()),
            ("under the new moon", moon("new")),
            ("under the dark of the moon", moon("new")),
            ("on the waxing crescent moon", moon("waxing")),
            ("during the waning gibbous moon", moon("waning")),
            ("at the waxing quarter moon", moon("waxing")),
            ("last full moon", moon(which="last")),
            ("two full moons ago", moon(which="2 ago")),
            ("3 nights after the full moon", moon(nights=3)),
            ("three nights after the full moon", moon(nights=3)),
            ("the night before the new moon", moon("new", nights=-1)),
            ("a night after the new moon", moon("new", nights=1)),
            ("the night after that same moon's full moon", None),
            ("in mid summer", season(part="middle")),
            ("in mid-winter", season("winter", part="middle")),
            ("last early summer", season(part="early", which="last")),
            ("early last summer", season(part="early", which="last")),
            ("under the full moon, that same moon", moon(tied=True)),
        ],
    )
    def test_read(self, words: str, expected: NamedTime | None) -> None:
        assert read(words) == expected

    @pytest.mark.parametrize(
        "words",
        [
            "",
            "the fall of the city",
            "in the spring of the year",
            "a hot spring",
            "he will fall",
            "summer was hot",
            "the winter is coming",
            "half moon",
            "a crescent moon",
            "the moon is bright",
            "the full moon rose",
            "in the summer and in the winter",
            "last winter and this winter",
            "the full moon after the new moon",
            "the new moon in the winter",
            "1 summers ago",
            "the 100th day of summer",
            "8 nights after the full moon",
            "5 nights after",
            "a night before the half moon",
            "the 2nd day of midsummer",
            "at the summer festival",
            "on the winter solstice",
            "that spring was cold",
            "in spring's embrace",
            "the end of summer camp",
            "the last day of spring break",
            "late fall of rome",
            "the last spring of the war",
            "in mid spring",
            "a first quarter moon",
        ],
    )
    def test_never_read(self, words: str) -> None:
        assert read(words) is None

    def test_none_input(self) -> None:
        assert read(None) is None


class TestShape:
    def test_json_round_trip(self) -> None:
        for t in (
            season(day=2),
            season("winter", which="last", edge="last"),
            season(part="middle", which="3 ago"),
            moon(nights=-2, tied=True),
            moon("waning"),
        ):
            assert NamedTime.from_json(t.to_json()) == t

    def test_json_is_small_and_leaves_empties_out(self) -> None:
        assert season().to_json() == '{"cycle":"season","time":"summer"}'

    @pytest.mark.parametrize(
        "text",
        [
            None,
            "",
            "not json",
            "[]",
            '{"cycle":"year","time":"summer"}',
            '{"cycle":"season","time":"full"}',
            '{"cycle":"moon","time":"summer"}',
            '{"cycle":"season","time":"summer","day":1}',
            '{"cycle":"season","time":"summer","day":"2"}',
            '{"cycle":"season","time":"summer","day":true}',
            '{"cycle":"season","time":"summer","day":2,"part":"early"}',
            '{"cycle":"season","time":"summer","nights":2}',
            '{"cycle":"season","time":"summer","tied":true}',
            '{"cycle":"moon","time":"full","nights":8}',
            '{"cycle":"moon","time":"full","nights":0}',
            '{"cycle":"moon","time":"full","day":2}',
            '{"cycle":"season","time":"summer","which":"next"}',
            '{"cycle":"season","time":"summer","which":"1 ago"}',
            '{"cycle":"season","time":"summer","tied":"yes"}',
            '{"cycle":"season","time":"summer","extra":1}',
        ],
    )
    def test_from_json_rejects(self, text: str | None) -> None:
        assert NamedTime.from_json(text) is None

    def test_constructor_refuses_a_bad_shape(self) -> None:
        with pytest.raises(ValueError, match="not a named time"):
            season(day=2, part="early")


class TestSameOne:
    def test_same_session_is_enough(self) -> None:
        assert same_one(season(day=2), season(day=3), same_session=True)

    def test_unknown_distance_is_not_the_same(self) -> None:
        assert not same_one(season(day=2), season(day=3))

    def test_season_limit_is_30_days(self) -> None:
        assert nt.SEASON_SAME_DAYS == 30
        assert same_one(season(), season(), days_apart=30)
        assert same_one(season(), season(), days_apart=-30)
        assert not same_one(season(), season(), days_apart=31)

    def test_moon_limit_is_7_days(self) -> None:
        assert nt.MOON_SAME_DAYS == 7
        assert same_one(moon(), moon(), days_apart=7)
        assert not same_one(moon(), moon(), days_apart=8)

    def test_different_season_or_which_is_never_the_same(self) -> None:
        assert not same_one(season(), season("winter"), same_session=True)
        assert not same_one(season(which="last"), season(), same_session=True)
        assert not same_one(season(which="2 ago"), season(which="3 ago"), same_session=True)

    def test_season_against_moon(self) -> None:
        assert not same_one(season(), moon(), same_session=True)

    def test_two_phases_need_something_tying_them(self) -> None:
        assert not same_one(moon("new"), moon("full"), same_session=True)
        assert same_one(moon("new"), moon("full"), same_session=True, one_moon=True)
        assert same_one(moon("new", tied=True), moon("full", tied=True), same_session=True)


class TestApart:
    """The DM's "a different summer" (fact_times 2.7)."""

    def test_json_round_trip_keeps_apart(self) -> None:
        one = season(day=3, apart=True)
        assert '"apart":true' in one.to_json()
        assert NamedTime.from_json(one.to_json()) == one

    def test_apart_is_left_out_when_not_set(self) -> None:
        assert "apart" not in season(day=3).to_json()

    def test_apart_must_be_a_bool(self) -> None:
        assert NamedTime.from_json('{"cycle":"season","time":"summer","apart":1}') is None

    def test_an_apart_time_is_never_the_same_one(self) -> None:
        plain, apart = season(day=2), season(day=3, apart=True)
        assert not same_one(plain, apart, same_session=True)
        assert not same_one(apart, plain, same_session=True)
        assert not same_one(apart, apart, same_session=True)
        assert compare(plain, apart, same_session=True) is None

    def test_a_moon_is_apart_too(self) -> None:
        assert not same_one(moon(apart=True), moon(), same_session=True)


class TestCompare:
    def test_days_by_number_with_distance(self) -> None:
        assert compare(season(day=2), season(day=3), same_session=True) == Order("before", 1)
        assert compare(season(day=9), season(day=3), same_session=True) == Order("after", 6)
        assert compare(season(day=4), season(day=4), same_session=True) == Order("same", 0)

    def test_first_any_day_last(self) -> None:
        first, last = season(edge="first"), season(edge="last")
        assert compare(first, season(day=5), same_session=True) == Order("before", 4)
        assert compare(season(day=5), first, same_session=True) == Order("after", 4)
        assert compare(first, season(day=2), same_session=True) == Order("before", 1)
        assert compare(season(day=2), first, same_session=True) == Order("after", 1)
        assert compare(season(day=5), last, same_session=True) == Order("before")
        assert compare(last, season(day=5), same_session=True) == Order("after")
        assert compare(first, last, same_session=True) == Order("before")
        assert compare(last, first, same_session=True) == Order("after")
        assert compare(first, first, same_session=True) == Order("same", 0)

    def test_parts_in_order(self) -> None:
        early, mid, late = (season(part=p) for p in ("early", "middle", "late"))
        assert compare(early, mid, same_session=True) == Order("before")
        assert compare(late, mid, same_session=True) == Order("after")
        assert compare(mid, mid, same_session=True) == Order("same")

    def test_a_day_against_a_part_is_not_ordered(self) -> None:
        assert compare(season(day=2), season(part="early"), same_session=True) is None
        assert compare(season(edge="first"), season(part="late"), same_session=True) is None
        assert compare(season(), season(day=2), same_session=True) is None

    def test_different_seasons_never_ordered(self) -> None:
        assert compare(season(day=2), season("winter", day=3), same_session=True) is None

    def test_too_far_apart_never_ordered(self) -> None:
        assert compare(season(day=2), season(day=3), days_apart=31) is None
        assert compare(season(day=2), season(day=3), days_apart=30) == Order("before", 1)

    def test_nights_from_one_phase(self) -> None:
        full = moon("full")
        assert compare(full, moon(nights=3), same_session=True) == Order("before", 3)
        assert compare(moon(nights=5), moon(nights=3), same_session=True) == Order("after", 2)
        assert compare(moon("new", nights=-1), moon("new"), same_session=True) == Order("before", 1)

    def test_two_phases_ordered_only_when_tied(self) -> None:
        assert compare(moon("new"), moon("full"), same_session=True) is None
        order = compare(moon("new"), moon("full"), same_session=True, one_moon=True)
        assert order == Order("before")
        tied = compare(moon("waning", tied=True), moon("full", tied=True), same_session=True)
        assert tied == Order("after")

    def test_phase_order(self) -> None:
        names = ("new", "waxing", "full", "waning")
        for i, a in enumerate(names):
            for j, b in enumerate(names):
                got = compare(moon(a), moon(b), same_session=True, one_moon=True)
                assert got is not None
                assert got.direction == ("before" if i < j else "after" if i > j else "same")

    def test_nights_do_not_order_different_phases(self) -> None:
        got = compare(moon("new", nights=-1), moon("full"), same_session=True, one_moon=True)
        assert got is None
        got = compare(moon("new", nights=5), moon("full"), same_session=True, one_moon=True)
        assert got is None

    def test_which_one_must_match(self) -> None:
        assert compare(season(which="last", day=2), season(day=3), same_session=True) is None
        assert compare(moon(which="last"), moon(), same_session=True) is None
