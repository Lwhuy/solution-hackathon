import unittest

from validate import validate


class ValidateTests(unittest.TestCase):
    circle = {"id": "circle", "quantity": 1, "radius": 1}
    triangle = {"id": "triangle", "quantity": 1, "vertices": [[0, 0], [4, 0], [1, 2]]}

    def check(self, pieces, *placements):
        return validate({"L": 10, "W": 10, "pieces": pieces}, {"placements": list(placements)})

    def test_empty_solution_is_valid(self):
        self.assertEqual(self.check([self.circle]), 0)

    def test_complete_sets_can_have_sparse_integer_ids(self):
        first = {"set_id": 4, "piece_id": "circle", "center": [1, 1]}
        second = {"set_id": 19, "piece_id": "circle", "center": [4, 1]}
        self.assertEqual(self.check([self.circle], first, second), 2)

    def test_circle_clearance_tolerance_and_exact_radius(self):
        first = {"set_id": 1, "piece_id": "circle", "center": [1, 1]}
        second = {"set_id": 2, "piece_id": "circle", "center": [3.9999995, 1]}
        self.assertEqual(self.check([self.circle], first, second), 2)
        for center in ([3.999998, 1], [3.12, 3.12]):
            with self.subTest(center=center), self.assertRaises(ValueError):
                self.check([self.circle], first, dict(second, center=center))

    def test_circle_bounds_tolerance(self):
        placement = {"set_id": 1, "piece_id": "circle", "center": [0.9999995, 1]}
        self.assertEqual(self.check([self.circle], placement), 1)
        with self.assertRaises(ValueError):
            self.check([self.circle], dict(placement, center=[0.999998, 1]))

    def test_arbitrary_proper_rotation_with_rounded_coordinates(self):
        placement = {
            "set_id": 1,
            "piece_id": "triangle",
            "vertices": [[3, 3], [6.194542040, 5.407260093], [2.595005464, 5.199086043]],
        }
        self.assertEqual(self.check([self.triangle], placement), 1)

    def test_wrong_vertex_correspondence_or_shape_is_invalid(self):
        bad_vertices = (
            [[5, 0], [1, 0], [4, 2]],
            [[4, 0], [1, 2], [0, 0]],
            [[0, 0], [4.01, 0], [1, 2]],
            [[0, 0], [4, 0]],
        )
        for vertices in bad_vertices:
            with self.subTest(vertices=vertices), self.assertRaises(ValueError):
                self.check([self.triangle], {"set_id": 1, "piece_id": "triangle", "vertices": vertices})

    def test_concave_cavity_is_valid_but_containment_is_invalid(self):
        vertices = [[0, 0], [6, 0], [6, 2], [2, 2], [2, 6], [0, 6]]
        corner = {"id": "corner", "quantity": 1, "vertices": vertices}
        polygon = {"set_id": 1, "piece_id": "corner", "vertices": vertices}
        circle = {"set_id": 1, "piece_id": "circle", "center": [4, 4]}
        self.assertEqual(self.check([corner, self.circle], polygon, circle), 1)
        with self.assertRaises(ValueError):
            self.check([corner, self.circle], polygon, dict(circle, center=[1, 1]))

    def test_gap_is_checked_on_the_reconstructed_polygon(self):
        rectangle = {"id": "rectangle", "quantity": 1, "vertices": [[0, 0], [4, 0], [4, 2], [0, 2]]}
        polygon = {
            "set_id": 1,
            "piece_id": "rectangle",
            "vertices": [[0, 0], [4.0000015, 0], [4.0000015, 2], [0, 2]],
        }
        circle = {"set_id": 1, "piece_id": "circle", "center": [6, 1]}
        self.assertEqual(self.check([rectangle, self.circle], polygon, circle), 1)

    def test_any_incomplete_set_invalidates_solution(self):
        placement = {"set_id": 1, "piece_id": "circle", "center": [1, 1]}
        with self.assertRaises(ValueError):
            self.check([dict(self.circle, quantity=2)], placement)
        with self.assertRaises(ValueError):
            self.check([self.circle], placement, dict(placement, center=[4, 1]))

    def test_malformed_placements_are_invalid(self):
        good = {"set_id": 1, "piece_id": "circle", "center": [1, 1]}
        malformed = (
            None,
            dict(good, set_id=True),
            dict(good, set_id=1.0),
            dict(good, piece_id=[]),
            dict(good, piece_id="missing"),
            dict(good, center=[1, float("nan")]),
            dict(good, center=[1, 10**1000]),
            dict(good, center=[True, 1]),
            dict(good, vertices=[]),
        )
        for placement in malformed:
            with self.subTest(placement=placement), self.assertRaises(ValueError):
                self.check([self.circle], placement)


if __name__ == "__main__":
    unittest.main()
