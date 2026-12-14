"""Inside a DM's outline on a map (#5536 6a; the outlines of 5c, #5535): the even-odd rule, so an
outline that crosses itself still has one answer; a point on an edge is inside; an outline with no
area holds nothing; and the smallest outline that holds a pin answers, never a tie. Pure: no
database. Invented ids."""

from __future__ import annotations

import unittest

from dmbot.maps import measure as m

SQUARE = (0.2, 0.2, 0.8, 0.2, 0.8, 0.8, 0.2, 0.8)
# A "C": the square with a bite out of its right side, so (0.7, 0.5) is outside
C_SHAPE = (0.2, 0.2, 0.8, 0.2, 0.8, 0.4, 0.4, 0.4, 0.4, 0.6, 0.8, 0.6, 0.8, 0.8, 0.2, 0.8)
# A bow tie: crosses itself at (0.5, 0.5)
BOW_TIE = (0.2, 0.2, 0.8, 0.8, 0.8, 0.2, 0.2, 0.8)


class Inside(unittest.TestCase):
    def test_a_point_inside_and_outside_a_square(self) -> None:
        self.assertTrue(m.inside(0.5, 0.5, SQUARE))
        self.assertFalse(m.inside(0.9, 0.5, SQUARE))
        self.assertFalse(m.inside(0.5, 0.1, SQUARE))

    def test_a_concave_outline(self) -> None:
        self.assertTrue(m.inside(0.3, 0.5, C_SHAPE))
        self.assertFalse(m.inside(0.7, 0.5, C_SHAPE))  # (in the bite)
        self.assertTrue(m.inside(0.7, 0.3, C_SHAPE))

    def test_a_crossing_outline_by_the_even_odd_rule(self) -> None:
        self.assertTrue(m.inside(0.7, 0.5, BOW_TIE))  # (the right lobe)
        self.assertTrue(m.inside(0.3, 0.5, BOW_TIE))  # (the left lobe)
        self.assertFalse(m.inside(0.5, 0.25, BOW_TIE))  # (between the lobes)

    def test_a_point_on_an_edge_or_a_corner_is_inside(self) -> None:
        self.assertTrue(m.inside(0.5, 0.2, SQUARE))
        self.assertTrue(m.inside(0.8, 0.5, SQUARE))
        self.assertTrue(m.inside(0.2, 0.2, SQUARE))

    def test_a_ray_through_corners_and_a_point_on_a_slanted_edge(self) -> None:
        diamond = (0.5, 0.1, 0.9, 0.5, 0.5, 0.9, 0.1, 0.5)
        self.assertTrue(m.inside(0.3, 0.5, diamond))  # (the ray passes through a corner)
        self.assertFalse(m.inside(0.05, 0.5, diamond))  # (through two corners)
        self.assertTrue(m.inside(0.5, 0.1, diamond))  # (a corner itself)
        self.assertTrue(m.inside(0.3, 0.3, diamond))  # (on a slanted edge)

    def test_a_corner_drawn_twice_still_holds(self) -> None:
        twice = (0.2, 0.2, 0.2, 0.2, 0.8, 0.2, 0.5, 0.8, 0.2, 0.2)
        self.assertTrue(m.inside(0.5, 0.4, twice))

    def test_an_outline_with_no_area_holds_nothing(self) -> None:
        self.assertFalse(m.inside(0.5, 0.5, (0.2, 0.2, 0.8, 0.8, 0.5, 0.5)))  # (a line)
        self.assertFalse(m.inside(0.5, 0.5, (0.2, 0.2, 0.8, 0.8)))  # (two points)
        self.assertFalse(m.inside(0.5, 0.5, (0.2, 0.2, 0.8, 0.2, 0.8)))  # (an odd count)


class Crossing(unittest.TestCase):
    def test_a_bow_tie_crosses_and_a_square_or_a_c_does_not(self) -> None:
        self.assertTrue(m.crosses(BOW_TIE))
        self.assertFalse(m.crosses(SQUARE))
        self.assertFalse(m.crosses(C_SHAPE))

    def test_a_figure_eight_through_its_own_corner_crosses(self) -> None:
        eight = (0.2, 0.2, 0.5, 0.5, 0.8, 0.8, 0.8, 0.2, 0.5, 0.5, 0.2, 0.8)
        self.assertTrue(m.crosses(eight))
        touching = (0.2, 0.2, 0.8, 0.8, 0.8, 0.2, 0.5, 0.5, 0.2, 0.8)
        self.assertTrue(m.crosses(touching))

    def test_a_bow_tie_holds_points_though_its_lobes_cancel_in_size(self) -> None:
        self.assertLess(m.area_size(BOW_TIE), 1e-9)
        self.assertTrue(m.inside(0.7, 0.5, BOW_TIE))


class TheSize(unittest.TestCase):
    def test_the_shoelace_size_either_way_round(self) -> None:
        self.assertAlmostEqual(m.area_size(SQUARE), 0.36)
        backwards = tuple(v for i in range(3, -1, -1) for v in SQUARE[2 * i : 2 * i + 2])
        self.assertAlmostEqual(m.area_size(backwards), 0.36)

    def test_too_few_points_have_no_size(self) -> None:
        self.assertEqual(m.area_size((0.1, 0.1, 0.2, 0.2)), 0.0)


class TheHolder(unittest.TestCase):
    PIN = m.Pin("map1", "targos", 0.5, 0.5)

    def area(self, place: str, points: tuple[float, ...], map_id: str = "map1") -> m.Area:
        return m.Area(map_id, place, points)

    def test_the_smallest_outline_that_holds_the_pin_answers(self) -> None:
        dale = self.area("dale", (0.0, 0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0))
        towns = self.area("towns", SQUARE)
        far = self.area("far", (0.85, 0.85, 0.95, 0.85, 0.95, 0.95))
        got = m.holder(self.PIN, [dale, towns, far])
        self.assertEqual(got, towns)

    def test_its_own_outline_never_counts(self) -> None:
        self.assertIsNone(m.holder(self.PIN, [self.area("targos", SQUARE)]))

    def test_another_maps_outline_never_counts(self) -> None:
        self.assertIsNone(m.holder(self.PIN, [self.area("towns", SQUARE, map_id="map2")]))

    def test_two_outlines_of_one_size_are_a_tie_and_answer_nothing(self) -> None:
        a = self.area("north", SQUARE)
        b = self.area("south", (0.2, 0.2, 0.8, 0.2, 0.8, 0.8, 0.2, 0.8))
        self.assertIsNone(m.holder(self.PIN, [a, b]))

    def test_equal_sizes_in_other_places_or_shapes_are_a_tie(self) -> None:
        moved = self.area("moved", (0.1, 0.1, 0.7, 0.1, 0.7, 0.7, 0.1, 0.7))
        long = self.area("long", (0.3, 0.05, 0.7, 0.05, 0.7, 0.95, 0.3, 0.95))
        square = self.area("square", SQUARE)
        self.assertIsNone(m.holder(self.PIN, [square, moved]))
        self.assertIsNone(m.holder(self.PIN, [square, long]))

    def test_a_figure_eight_beside_another_gives_no_answer(self) -> None:
        eight = self.area("eight", (0.2, 0.2, 0.5, 0.5, 0.8, 0.8, 0.8, 0.2, 0.5, 0.5, 0.2, 0.8))
        whole = self.area("whole", (0.0, 0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0))
        pin = m.Pin("map1", "targos", 0.7, 0.5)
        self.assertIsNone(m.holder(pin, [eight, whole]))

    def test_a_crossing_outline_with_another_gives_no_answer(self) -> None:
        bow = self.area("bow", BOW_TIE)
        towns = self.area("towns", (0.0, 0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0))
        pin = m.Pin("map1", "targos", 0.7, 0.5)  # (in the bow tie's right lobe)
        self.assertEqual(m.holder(pin, [bow]), bow)  # (alone, it answers)
        self.assertIsNone(m.holder(pin, [bow, towns]))  # (its size can't be compared)

    def test_no_outline_holds_it(self) -> None:
        far = self.area("far", (0.85, 0.85, 0.95, 0.85, 0.95, 0.95))
        self.assertIsNone(m.holder(self.PIN, [far]))


if __name__ == "__main__":
    unittest.main()
