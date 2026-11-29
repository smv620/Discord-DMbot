"""The "who is he?" decision rule (#2790): accept, ask the DM, or keep an unnamed person. Invented
names; no AI."""

from __future__ import annotations

import unittest

from dmbot.memory.who_is_it import (
    NOT_LISTED,
    Candidate,
    Verdict,
    decide,
)


def ranked(*scores: float) -> list[Candidate]:
    return [Candidate(f"N{i}", s) for i, s in enumerate(scores)]


class TheRule(unittest.TestCase):
    def verdict(self, *scores: float) -> Verdict:
        return decide(ranked(*scores)).verdict

    def test_the_owners_cases_with_only_sure_answers_kept(self) -> None:
        # Below 80 nothing is accepted however clear the top pick stands (#2790, 2026-11-29): the
        # signal-to-noise accept was right 1 time in 7 on the calibration set.
        self.assertEqual(self.verdict(45, 44), Verdict.ASK)
        self.assertEqual(self.verdict(70), Verdict.ASK)  # alone: still not sure
        self.assertEqual(self.verdict(45, 40, 39, 39, 39), Verdict.ASK)
        self.assertEqual(self.verdict(50, 20, 15, 10, 5), Verdict.ASK)
        self.assertEqual(self.verdict(79.9, 0), Verdict.ASK)
        self.assertEqual(self.verdict(85, 10, 5), Verdict.ACCEPT)
        self.assertEqual(self.verdict(85, 84), Verdict.ACCEPT)  # 80 or more needs no comparing
        self.assertEqual(self.verdict(35), Verdict.UNNAMED)

    def test_someone_not_listed_competes_as_a_candidate(self) -> None:
        close = [Candidate("Ken", 45), Candidate(NOT_LISTED, 44)]
        self.assertEqual(decide(close).verdict, Verdict.ASK)
        on_top = [Candidate(NOT_LISTED, 60), Candidate("Ken", 30)]
        self.assertEqual(decide(on_top).verdict, Verdict.UNNAMED)
        high = [Candidate(NOT_LISTED, 90), Candidate("Ken", 5)]
        self.assertEqual(decide(high).verdict, Verdict.UNNAMED)

    def test_the_thresholds_are_inclusive_where_the_owner_said_at_least(self) -> None:
        self.assertEqual(self.verdict(80, 79), Verdict.ACCEPT)
        self.assertEqual(self.verdict(40), Verdict.ASK)  # one candidate at 40: asked
        self.assertEqual(self.verdict(39.9), Verdict.UNNAMED)

    def test_the_accepted_or_asked_name_is_the_top_one(self) -> None:
        d = decide([Candidate("Mira", 10), Candidate("Ken", 90), Candidate("Bram", 5)])
        self.assertEqual((d.verdict, d.name, d.top), (Verdict.ACCEPT, "Ken", 90))
        asked = decide([Candidate("Mira", 50), Candidate("Ken", 49)])
        self.assertEqual((asked.verdict, asked.name), (Verdict.ASK, "Mira"))
        clear = decide([Candidate("Mira", 10), Candidate("Ken", 60), Candidate("Bram", 5)])
        self.assertEqual((clear.verdict, clear.name), (Verdict.ASK, "Ken"))
        self.assertIsNone(decide([Candidate("Ken", 20)]).name)

    def test_only_the_top_five_count_and_order_does_not_matter(self) -> None:
        shuffled = [Candidate(n, s) for n, s in zip("ABCDEF", (5, 50, 10, 15, 20, 1), strict=True)]
        self.assertEqual(decide(shuffled).name, "B")
        many = ranked(50, 20, 15, 10, 5, 49, 48)
        self.assertEqual((decide(many).verdict, decide(many).name), (Verdict.ASK, "N0"))

    def test_untrusted_numbers_are_dropped_or_held_to_the_range(self) -> None:
        bad = [Candidate("Ken", 90), Candidate("Mira", float("nan")), Candidate("Bram", -50)]
        self.assertEqual(decide(bad).verdict, Verdict.ACCEPT)
        unsure = [Candidate("Ken", 70), Candidate("Bram", -50)]
        self.assertEqual(decide(unsure).verdict, Verdict.ASK)
        self.assertEqual(decide([Candidate("Ken", float("nan"))]).verdict, Verdict.UNNAMED)
        self.assertEqual(decide([Candidate("Ken", 150)]).verdict, Verdict.ACCEPT)

    def test_a_tie_with_someone_not_listed_goes_to_not_listed_in_either_order(self) -> None:
        for order in ([("Ken", 45), (NOT_LISTED, 45)], [(NOT_LISTED, 45), ("Ken", 45)]):
            with self.subTest(order=order):
                d = decide([Candidate(n, c) for n, c in order])
                self.assertEqual(d.verdict, Verdict.UNNAMED)

    def test_the_not_listed_words_match_however_the_ai_cases_them(self) -> None:
        d = decide([Candidate(" Someone Not Listed ", 90), Candidate("Ken", 5)])
        self.assertEqual(d.verdict, Verdict.UNNAMED)

    def test_no_candidates_is_an_unnamed_person(self) -> None:
        self.assertEqual(decide([]).verdict, Verdict.UNNAMED)


if __name__ == "__main__":
    unittest.main()
