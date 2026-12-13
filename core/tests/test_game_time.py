"""The game-time executor (#5469, slice 1): `calendar`, `when` and `between` over today, dates and
marks, all arithmetic in code, a miss that is the same whatever was missing, and nothing a model
can ask its way past the fixed view. Invented names only."""

from __future__ import annotations

import unittest
from typing import Any, ClassVar

from dmbot.timebot import calendar as cal
from dmbot.timebot import game_time as gt
from dmbot.timebot import mark_phrases
from dmbot.timebot.clock import MINUTES_PER_DAY
from dmbot.timebot.marks import Mark

HARPTOS = cal.Calendar(cal.HARPTOS, start=cal.DayOne(1493, 0))  # Day 1 = Hammer 1st, 1493 DR
DAYS = cal.Calendar()


def view(
    day: int | None = 1, calendar: cal.Calendar = HARPTOS, marks: tuple[Mark, ...] = ()
) -> gt.View:
    return gt.View(calendar, None if day is None else (day - 1) * MINUTES_PER_DAY, marks)


def tool(day: int | None = 1, **kw: object) -> gt.GameTime:
    return gt.GameTime(view(day, **kw))  # type: ignore[arg-type]


class Words(unittest.TestCase):
    def test_days_are_worded_with_weeks_so_the_model_never_sums(self) -> None:
        self.assertEqual(gt.days_words(1), "1 day")
        self.assertEqual(gt.days_words(5), "5 days")
        self.assertEqual(gt.days_words(7), "7 days (1 week)")
        self.assertEqual(gt.days_words(12), "12 days (1 week and 5 days)")
        self.assertEqual(gt.days_words(15), "15 days (2 weeks and 1 day)")


class TheWeek(unittest.TestCase):
    def test_the_weeks_follow_the_calendars_own_week(self) -> None:
        from dmbot.timebot import layout as lay

        self.assertEqual(gt.week_length(DAYS), 7)
        self.assertIsNone(gt.week_length(HARPTOS))  # (a tenday: counted in days only)
        seasons = cal.Calendar(
            cal.CUSTOM, layout=lay.four_seasons(90), layout_start=lay.Start(1, 0, 0)
        )
        self.assertEqual(gt.week_length(seasons), 7)
        self.assertEqual(gt.days_words(12, None), "12 days")
        self.assertEqual(gt.days_words(12, 10), "12 days (1 week and 2 days)")
        got = tool(1).between({"kind": "today"}, {"kind": "date", "text": "Midsummer"})
        self.assertEqual(got["apart"], "212 days")  # Harptos: no weeks

    def test_value_lists_are_declared(self) -> None:
        self.assertEqual(gt.SURE, ("exact", "about", "order_only", "not_known"))
        self.assertEqual(gt.COMING, ("next", "last"))


class TheCalendar(unittest.TestCase):
    def test_the_lines_and_the_source(self) -> None:
        got = tool(5).calendar()
        self.assertTrue(got["found"])
        self.assertEqual(got["source"], gt.SOURCE_CALENDAR)
        self.assertIn("Today is Hammer 5th, 1493 DR", got["lines"])

    def test_days_only_says_so(self) -> None:
        got = tool(3, calendar=DAYS).calendar()
        self.assertIn("counts days", got["lines"][0])

    def test_a_mark_is_listed(self) -> None:
        mark = Mark(5, mark_phrases.find_mark("today is the 10th day of summer"))  # type: ignore[arg-type]
        got = tool(5, marks=(mark,)).calendar()
        self.assertEqual(len(got["marks"]), 1)


class TheWhen(unittest.TestCase):
    def test_a_festival_by_name_with_its_date_and_a_ref(self) -> None:
        got = tool(1).when({"kind": "date", "text": "Midwinter"})
        (match,) = got["matches"]
        self.assertEqual(match["ref"], "t1")
        self.assertEqual(match["date"], "Midwinter, 1493 DR")
        self.assertEqual(match["source"], gt.SOURCE_CALENDAR)

    def test_day_n_and_today(self) -> None:
        got = tool(4).when({"kind": "date", "text": "Day 40"})
        self.assertEqual(got["matches"][0]["date"], "Alturiak 9th, 1493 DR")
        today = tool(4).when({"kind": "today"})
        self.assertEqual(today["matches"][0]["source"], gt.SOURCE_CLOCK)

    def test_plus_days_is_computed_in_code(self) -> None:
        got = tool(1).when({"kind": "today"}, plus_days=10)
        self.assertEqual(got["matches"][0]["date"], "Hammer 11th, 1493 DR")
        before = tool(1).when({"kind": "today"}, plus_days=-1)  # (before Day 1: no such day)
        self.assertEqual(before, {"found": False, "reason": gt.NOT_KNOWN})

    def test_misses_have_one_short_reason(self) -> None:
        for what in (
            {"kind": "date", "text": "the Feast of Nobody"},
            {"kind": "event", "text": "when we left Bryn Shander"},  # (slice 4)
            {"kind": "nonsense", "text": "x"},
            {"kind": "date"},
            {"kind": "date", "text": 5},
        ):
            self.assertEqual(tool().when(what), {"found": False, "reason": gt.NOTHING}, what)

    def test_a_day_before_the_start_or_past_the_limit_is_not_known_never_an_error(self) -> None:
        for text in ("Day 0", "Day 100000"):
            self.assertEqual(
                tool().when({"kind": "date", "text": text}),
                {"found": False, "reason": gt.NOT_KNOWN},
                text,
            )

    def test_no_clock_means_today_is_not_known(self) -> None:
        self.assertEqual(
            tool(None).when({"kind": "today"}), {"found": False, "reason": gt.NOT_KNOWN}
        )

    def test_a_non_whole_plus_days_is_a_miss(self) -> None:
        self.assertFalse(tool().when({"kind": "today"}, plus_days=1.5)["found"])  # type: ignore[arg-type]


class TheComing(unittest.TestCase):
    def test_next_and_last_say_which_midsummer(self) -> None:
        t = tool(250)  # (after Midsummer, day 213)
        nxt = t.when({"kind": "date", "text": "Midsummer", "coming": "next"})
        last = t.when({"kind": "date", "text": "Midsummer", "coming": "last"})
        self.assertEqual(nxt["matches"][0]["date"], "Midsummer, 1494 DR")
        self.assertEqual(last["matches"][0]["date"], "Midsummer, 1493 DR")

    def test_a_date_that_is_today_is_today_either_way(self) -> None:
        for coming in ("next", "last"):
            got = tool(213).between(
                {"kind": "today"}, {"kind": "date", "text": "Midsummer", "coming": coming}
            )
            self.assertEqual(got["days"], 0, coming)

    def test_any_other_value_means_next(self) -> None:
        got = tool(250).when({"kind": "date", "text": "Midsummer", "coming": "sideways"})
        self.assertEqual(got["matches"][0]["date"], "Midsummer, 1494 DR")

    def test_every_date_is_exactly_the_calendars_own_words(self) -> None:
        t = tool(250)
        got = t.when({"kind": "date", "text": "Day 40"})
        self.assertEqual(got["matches"][0]["date"], HARPTOS.words(39 * MINUTES_PER_DAY))


class TheBetween(unittest.TestCase):
    def test_how_long_until_a_festival(self) -> None:
        got = tool(1).between({"kind": "today"}, {"kind": "date", "text": "Midsummer"})
        self.assertTrue(got["known"])
        self.assertEqual(got["first"], "a")
        self.assertEqual(got["days"], 212)
        self.assertEqual(got["apart"], "212 days")
        self.assertEqual(got["sure"], "exact")

    def test_order_the_other_way_and_the_same_day(self) -> None:
        got = tool(50).between({"kind": "today"}, {"kind": "date", "text": "Day 40"})
        self.assertEqual((got["first"], got["days"]), ("b", 10))
        same = tool(5).between({"kind": "today"}, {"kind": "date", "text": "Day 5"})
        self.assertEqual((same["first"], same["apart"]), ("same", "the same day"))

    def test_a_ref_from_when_names_a_thing_again(self) -> None:
        t = tool(1)
        t.when({"kind": "date", "text": "Midwinter"})
        got = t.between({"kind": "ref", "text": "t1"}, {"kind": "today"})
        self.assertEqual((got["first"], got["days"]), ("b", 30))

    def test_an_unknown_side_is_not_known_and_gives_no_number(self) -> None:
        got = tool(1).between({"kind": "today"}, {"kind": "event", "text": "the war"})
        self.assertEqual(got, {"known": False, "sure": "not_known", "reason": gt.NOTHING})
        self.assertNotIn("days", got)

    def test_a_ref_the_executor_never_gave_is_a_miss(self) -> None:
        got = tool(1).between({"kind": "ref", "text": "t9"}, {"kind": "today"})
        self.assertFalse(got["known"])


class Scope(unittest.TestCase):
    def test_no_call_takes_who_or_which_campaign(self) -> None:
        import inspect

        for name in ("calendar", "when", "between"):
            params = set(inspect.signature(getattr(gt.GameTime, name)).parameters) - {"self"}
            self.assertFalse(
                params & {"campaign", "campaign_id", "audience", "user", "group"}, name
            )

    def test_a_custom_calendar_works_the_same(self) -> None:
        from dmbot.timebot import layout as lay

        custom = cal.Calendar(
            cal.CUSTOM,
            layout=lay.Layout(
                "Cinder",
                (lay.Part("Ash", 3), lay.Part("Ember", 1, lay.FESTIVAL), lay.Part("Soot", 2)),
            ),
            layout_start=lay.Start(10, 0, 0),
        )
        got = tool(1, calendar=custom).between({"kind": "today"}, {"kind": "date", "text": "Ember"})
        self.assertEqual(got["days"], 3)


def summer_mark(day: int = 5) -> Mark:
    named = mark_phrases.find_mark("today is the 10th day of summer")
    assert named is not None
    return Mark(day, named)


class TheMarks(unittest.TestCase):
    def test_a_time_of_the_marked_summer_is_a_real_day_with_its_source(self) -> None:
        got = tool(5, marks=(summer_mark(5),)).when(
            {"kind": "date", "text": "the 12th day of summer"}
        )
        (match,) = got["matches"]
        self.assertEqual(match["date"], HARPTOS.words(6 * MINUTES_PER_DAY))  # (Day 7)
        self.assertEqual(match["source"], gt.SOURCE_MARK)

    def test_a_ref_keeps_its_source(self) -> None:
        t = tool(5, marks=(summer_mark(5),))
        t.when({"kind": "date", "text": "the 12th day of summer"})
        got = t.between({"kind": "ref", "text": "t1"}, {"kind": "today"})
        self.assertEqual(got["source"], sorted({gt.SOURCE_MARK, gt.SOURCE_CLOCK}))

    def test_nothing_before_day_one_and_no_mark_means_no_answer(self) -> None:
        early = tool(5, marks=(summer_mark(5),)).when(
            {"kind": "date", "text": "the 2nd day of summer"}
        )
        self.assertFalse(early["found"])  # (that is before Day 1)
        none = tool(5).when({"kind": "date", "text": "the 12th day of summer"})
        self.assertEqual(none, {"found": False, "reason": gt.NOTHING})

    def test_a_mark_far_from_today_is_not_trusted(self) -> None:
        far = tool(400, marks=(summer_mark(5),)).when(
            {"kind": "date", "text": "the 12th day of summer"}
        )
        self.assertFalse(far["found"])

    def test_the_second_mark_is_tried_when_the_first_does_not_fit(self) -> None:
        moon = mark_phrases.find_mark("tonight is the full moon")
        assert moon is not None
        got = tool(5, marks=(Mark(5, moon), summer_mark(5))).when(
            {"kind": "date", "text": "the 12th day of summer"}
        )
        self.assertTrue(got["found"])


class TheEdges(unittest.TestCase):
    def test_a_yearless_date_with_no_clock_is_not_known_but_a_dated_one_is(self) -> None:
        self.assertFalse(tool(None).when({"kind": "date", "text": "Midsummer"})["found"])
        self.assertFalse(tool(None).when({"kind": "date", "text": "Hammer 1st"})["found"])
        dated = tool(None).when({"kind": "date", "text": "Midsummer, 1493 DR"})
        self.assertTrue(dated["found"])
        self.assertTrue(tool(None).when({"kind": "date", "text": "Day 40"})["found"])

    def test_between_gives_one_reason_whichever_side_missed(self) -> None:
        clockless = tool(None)
        a = clockless.between({"kind": "today"}, {"kind": "date", "text": "Day 4"})
        b = clockless.between({"kind": "date", "text": "Day 4"}, {"kind": "today"})
        self.assertEqual(a, b)
        self.assertEqual(a["reason"], gt.NOT_KNOWN)
        mixed = tool(None).between({"kind": "today"}, {"kind": "event", "text": "x"})
        self.assertEqual(mixed["reason"], gt.NOTHING)

    def test_refs_are_capped_and_a_miss_uses_none(self) -> None:
        t = tool(1)
        t.when({"kind": "date", "text": "Nobody"})  # (a miss takes no name)
        for _ in range(gt.MAX_REFS):
            self.assertTrue(t.when({"kind": "today"})["found"])
        self.assertEqual(t.when({"kind": "today"}), {"found": False, "reason": gt.NOTHING})

    def test_huge_or_odd_inputs_are_misses_never_errors(self) -> None:
        t = tool(1)
        self.assertEqual(t.when({"kind": "today"}, plus_days=10**30)["reason"], gt.NOT_KNOWN)
        self.assertFalse(t.when({"kind": "today"}, plus_days=True)["found"])
        self.assertFalse(t.when({"kind": "date", "text": "Day 1000000000"})["found"])
        self.assertEqual(t.when({"kind": "date", "text": "Day 1000000000"})["reason"], gt.NOT_KNOWN)
        for odd in ("today", None, ["x"]):
            self.assertFalse(t.when(odd)["found"])  # type: ignore[arg-type]
        self.assertTrue(t.when({"kind": "date", "text": "Midsummer", "coming": ["x"]})["found"])

    def test_the_calendar_without_a_clock_has_no_today(self) -> None:
        lines = tool(None).calendar()["lines"]
        self.assertFalse(any(x.startswith("Today") for x in lines))


class TheEvents(unittest.TestCase):
    """Slice 4: events the caller read for this question (a visit, a limit, a session, a rest)."""

    def make(self, day: int | None = 20) -> gt.GameTime:
        events = (
            gt.Event("Mara was in Bryn Shander", "visit", 5, "a fact you confirmed"),
            gt.Event("Mara was in Targos", "visit", 9, "a fact you confirmed"),
            gt.Event("Garret deadline", "limit", 30, "a time limit you set"),
            gt.Event("The party's last long rest", "rest", 18, "the game clock"),
            gt.Event(
                "The ice road crossing", "visit", None, "a fact you confirmed", words="in winter"
            ),
        )
        return gt.GameTime(
            gt.View(HARPTOS, None if day is None else (day - 1) * MINUTES_PER_DAY, events=events)
        )

    def test_a_deadline_is_found_by_its_kind_and_name(self) -> None:
        got = self.make().when({"kind": "event", "text": "the Garret deadline", "coming": "none"})
        self.assertTrue(got["found"])
        self.assertEqual(got["matches"][0]["ref"], "t1")
        self.assertEqual(got["matches"][0]["source"], "a time limit you set")

    def test_two_matches_come_back_labelled_and_each_has_a_ref(self) -> None:
        got = self.make().when({"kind": "event", "text": "when Mara was in", "coming": "none"})
        self.assertEqual(
            [m["label"] for m in got["matches"]], ["Mara was in Bryn Shander", "Mara was in Targos"]
        )
        self.assertEqual([m["ref"] for m in got["matches"]], ["t1", "t2"])

    def test_between_with_two_matches_asks_which_one(self) -> None:
        game = self.make()
        got = game.between(
            {"kind": "event", "text": "Mara was in", "coming": "none"},
            {"kind": "today", "text": "", "coming": "none"},
        )
        self.assertFalse(got["known"])
        self.assertEqual(got["reason"], "which_one")
        self.assertEqual(len(got["matches"]), 2)

    def test_between_an_event_and_today_counts_in_code(self) -> None:
        got = self.make().between(
            {"kind": "event", "text": "Bryn Shander", "coming": "none"},
            {"kind": "today", "text": "", "coming": "none"},
        )
        self.assertTrue(got["known"])
        self.assertEqual(got["days"], 15)
        self.assertEqual(got["first"], "a")

    def test_a_ref_from_when_names_the_event_again(self) -> None:
        game = self.make()
        game.when({"kind": "event", "text": "Mara was in", "coming": "none"})
        got = game.between(
            {"kind": "ref", "text": "t2", "coming": "none"},
            {"kind": "ref", "text": "t1", "coming": "none"},
        )
        self.assertEqual(got["days"], 4)

    def test_the_last_long_rest_needs_no_name(self) -> None:
        got = self.make().when({"kind": "event", "text": "the last long rest", "coming": "none"})
        self.assertEqual(got["matches"][0]["label"], "The party's last long rest")

    def test_an_event_with_no_day_gives_its_words_not_a_date(self) -> None:
        got = self.make().when({"kind": "event", "text": "ice road crossing", "coming": "none"})
        self.assertEqual(got["matches"][0]["words"], "in winter")
        self.assertNotIn("date", got["matches"][0])
        gap = self.make().between(
            {"kind": "event", "text": "ice road crossing", "coming": "none"},
            {"kind": "today", "text": "", "coming": "none"},
        )
        self.assertEqual(gap["reason"], gt.NOT_KNOWN)

    def test_nothing_by_that_name_is_one_plain_miss(self) -> None:
        got = self.make().when({"kind": "event", "text": "the dragon's birth", "coming": "none"})
        self.assertEqual(got, {"found": False, "reason": gt.NOTHING})
        empty = self.make().when({"kind": "event", "text": "the", "coming": "none"})
        self.assertEqual(empty["reason"], gt.NOTHING)

    def test_more_than_three_matches_says_so(self) -> None:
        many = tuple(
            gt.Event(f"Mara was in Town{i}", "visit", i, "a fact you confirmed")
            for i in range(1, 6)
        )
        game = gt.GameTime(gt.View(HARPTOS, 0, events=many))
        got = game.when({"kind": "event", "text": "Mara was in", "coming": "none"})
        self.assertEqual(len(got["matches"]), 3)
        self.assertTrue(got["more"])
        asked = game.between(
            {"kind": "event", "text": "Mara was in", "coming": "none"},
            {"kind": "today", "text": "", "coming": "none"},
        )
        self.assertTrue(asked["more"])

    def test_a_deadline_with_no_name_fits_every_limit(self) -> None:
        got = self.make().when({"kind": "event", "text": "the deadline", "coming": "none"})
        self.assertEqual([m["label"] for m in got["matches"]], ["Garret deadline"])

    def test_no_events_given_is_what_slice_1_did(self) -> None:
        got = tool().when({"kind": "event", "text": "Garret deadline", "coming": "none"})
        self.assertEqual(got["reason"], gt.NOTHING)


class TheVisits(unittest.TestCase):
    """Slice 4b: a confirmed visit as an event, found by its label, another name, or "leave"."""

    def make(self) -> gt.GameTime:
        visit = gt.Event(
            "Garret was in Bryn Shander",
            "visit",
            5,
            "a fact you confirmed",
            names=frozenset({"garret", "bryn shander", "the missing brother"}),
        )
        return gt.GameTime(gt.View(HARPTOS, 19 * MINUTES_PER_DAY, events=(visit,)))

    def ask(self, text: str) -> list[str]:
        got = self.make().when({"kind": "event", "text": text, "coming": "none"})
        return [m["label"] for m in got.get("matches", [])]

    def test_a_visit_is_found_by_the_label_another_name_or_leave(self) -> None:
        for text in (
            "when was Garret in Bryn Shander",
            "when did we leave Bryn Shander",
            "when was the missing brother seen",
        ):
            with self.subTest(text):
                self.assertEqual(self.ask(text), ["Garret was in Bryn Shander"])

    def order_game(self, later: Any, *, second_day: int | None = None) -> gt.GameTime:
        def undated(label: str, day: int | None, token: str) -> gt.Event:
            return gt.Event(label, "visit", day, "a fact you confirmed", order=token)

        events = (
            undated("Garret was in Bryn Shander", None, "g"),
            undated("Mara was in Targos", second_day, "m"),
        )
        return gt.GameTime(gt.View(HARPTOS, 19 * MINUTES_PER_DAY, events=events), later=later)

    A: ClassVar[dict[str, Any]] = {
        "kind": "event",
        "text": "when was Garret in Bryn Shander",
        "coming": "none",
    }
    B: ClassVar[dict[str, Any]] = {
        "kind": "event",
        "text": "when was Mara in Targos",
        "coming": "none",
    }

    def test_two_visits_with_no_day_are_put_in_order_only(self) -> None:
        for answer, first in ((1, "b"), (-1, "a")):
            with self.subTest(answer):
                got = self.order_game(lambda x, y, a=answer: a).between(self.A, self.B)
                self.assertEqual(
                    (got["known"], got["sure"], got["first"]), (True, "order_only", first)
                )
                self.assertNotIn("days", got)
                self.assertIn("isn't known", got["apart"])

    def test_visits_nothing_orders_are_not_known(self) -> None:
        for answer in (None, 0):
            with self.subTest(answer):
                got = self.order_game(lambda x, y, a=answer: a).between(self.A, self.B)
                self.assertEqual((got["known"], got["sure"]), (False, "not_known"))
        no_order = self.order_game(None).between(self.A, self.B)
        self.assertEqual(no_order["sure"], "not_known")

    def test_a_ref_to_an_undated_visit_orders_like_its_words(self) -> None:
        game = self.order_game(lambda x, y: 1)
        refs = []
        for what in (self.A, self.B):
            (match,) = game.when(what)["matches"]
            self.assertNotIn("date", match)
            refs.append({"kind": "ref", "text": match["ref"]})
        self.assertEqual(len({r["text"] for r in refs}), 2)
        by_ref = game.between(refs[0], refs[1])
        self.assertEqual(by_ref, game.between(self.A, self.B))
        self.assertEqual((by_ref["sure"], by_ref["first"]), ("order_only", "b"))
        mixed = game.between(refs[0], self.B)
        self.assertEqual(mixed, by_ref)

    def test_a_later_that_raises_is_not_known(self) -> None:
        def broken(x: Any, y: Any) -> int:
            raise ValueError("bad record")

        got = self.order_game(broken).between(self.A, self.B)
        self.assertEqual((got["known"], got["sure"]), (False, "not_known"))

    def test_a_date_against_an_undated_visit_stays_not_known(self) -> None:
        game = self.order_game(lambda x, y: 1)
        for other in ({"kind": "today"}, {"kind": "date", "text": "Day 3"}):
            with self.subTest(other["kind"]):
                self.assertEqual(game.between(self.A, other)["sure"], "not_known")

    def test_a_dated_visit_is_never_ordered_by_later(self) -> None:
        def boom(x: Any, y: Any) -> int:
            raise AssertionError("later was asked about a dated visit")

        got = self.order_game(boom, second_day=7).between(self.A, self.B)
        self.assertEqual(got["sure"], "not_known")

    def test_a_different_place_is_nothing_by_that_name(self) -> None:
        self.assertEqual(self.ask("when did we leave Targos"), [])

    def test_a_word_is_matched_within_one_name_never_across_several(self) -> None:
        two = (
            gt.Event(
                "Garret was in Waterdeep",
                "visit",
                5,
                "a fact you confirmed",
                names=frozenset({"garret", "waterdeep", "targos"}),
            ),
            gt.Event(
                "Hlin was in Targos",
                "visit",
                7,
                "a fact you confirmed",
                names=frozenset({"hlin", "targos", "neverwinter"}),
            ),
        )
        game = gt.GameTime(gt.View(HARPTOS, 19 * MINUTES_PER_DAY, events=two))
        got = game.when({"kind": "event", "text": "when was Garret in Targos", "coming": "none"})
        self.assertEqual([m["label"] for m in got["matches"]], ["Garret was in Waterdeep"])
        miss = game.when(
            {"kind": "event", "text": "when did Hlin leave Waterdeep", "coming": "none"}
        )
        self.assertFalse(miss["found"])

    def test_a_question_with_a_deadline_and_a_leave_word_may_mean_either_kind(self) -> None:
        mixed = (
            gt.Event("Garret time limit", "limit", 30, "a time limit you set"),
            gt.Event("Garret was in Targos", "visit", 9, "a fact you confirmed"),
        )
        game = gt.GameTime(gt.View(HARPTOS, 19 * MINUTES_PER_DAY, events=mixed))
        got = game.when({"kind": "event", "text": "Garret deadline leave", "coming": "none"})
        self.assertEqual(len(got["matches"]), 2)
