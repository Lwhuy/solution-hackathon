import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from solve import solve
from validate import validate


class SolverTests(unittest.TestCase):
    def test_complete_mixed_sets_with_native_circle(self):
        instance = {
            "L": 11,
            "W": 2,
            "pieces": [
                {"id": "pocket", "quantity": 1, "vertices": [[0, 0], [0, -2], [2, -2], [2, 0]]},
                {"id": "button", "quantity": 1, "radius": 1},
            ],
        }
        answer = solve(instance, time_limit=1)
        self.assertEqual(validate(instance, answer), 2)

    def test_impossible_circle_returns_empty_solution(self):
        instance = {"L": 12, "W": 3, "pieces": [{"id": "disc", "quantity": 1, "radius": 2}]}
        self.assertEqual(solve(instance, time_limit=1), {"placements": []})

    def test_failed_native_attempt_preserves_validated_shelves(self):
        instance = {"L": 8, "W": 2, "pieces": [{"id": "disc", "quantity": 1, "radius": 1}]}
        with TemporaryDirectory() as folder:
            failed_engine = Path(folder) / "failed_engine.py"
            failed_engine.write_text("raise RuntimeError('no native result')", encoding="utf-8")
            with patch("solve.ENGINE", failed_engine):
                answer = solve(instance, time_limit=1.1)
        self.assertEqual(validate(instance, answer), 3)

    def test_tiny_polygon_keeps_a_witness_under_a_short_deadline(self):
        instance = {
            "L": 6000,
            "W": 1500,
            "pieces": [{"id": "triangle", "quantity": 1, "vertices": [[0, 0], [1e-6, 0], [0, 1e-6]]}],
        }
        self.assertGreater(validate(instance, solve(instance, time_limit=0.1)), 0)

    def test_uses_geometry_to_improve_bounding_box_layout(self):
        instance = {
            "L": 11,
            "W": 10,
            "pieces": [
                {"id": "L", "quantity": 1, "vertices": [[0, 0], [6, 0], [6, 2], [2, 2], [2, 6], [0, 6]]},
                {"id": "circle", "quantity": 1, "radius": 1},
            ],
        }
        started = perf_counter()
        answer = solve(instance, time_limit=4)
        self.assertGreaterEqual(validate(instance, answer), 2)
        self.assertLess(perf_counter() - started, 4.5)


if __name__ == "__main__":
    unittest.main()
