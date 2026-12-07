import json
import subprocess
import sys
import unittest
from collections import Counter
from contextlib import redirect_stderr
from importlib.util import find_spec
from io import StringIO
from math import dist
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch


class BackendTests(unittest.TestCase):
    @unittest.skipUnless(find_spec("packingsolver"), "PackingSolver is required")
    def test_compound_pairs_restore_odd_singleton_and_native_circles(self):
        from backend import pack
        from validate import validate

        instance = {"L": 65, "W": 36, "pieces": [
            {"id": "triangle", "quantity": 1, "vertices": [[5, 4], [19, 4], [5, 18]]},
            {"id": "disc", "quantity": 1, "radius": 1},
        ]}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "best.json"
            layout = pack(instance, 7, 1, "paired", checkpoint_path=path)
            self.assertEqual(validate(instance, layout), 7)
            self.assertEqual(json.loads(path.read_bytes()), {"sets": 7, "layout": layout})

    @unittest.skipUnless(find_spec("packingsolver"), "PackingSolver is required")
    def test_rotated_polygon_and_circles_form_complete_sets(self):
        from backend import pack

        polygon = [[1_000_000 + x, y - 1_000_000] for x, y in [(7, 11), (17, 11), (17, 121), (7, 91)]]
        instance = {
            "L": 350,
            "W": 60,
            "pieces": [
                {"id": "panel", "quantity": 2, "vertices": polygon},
                {"id": "disc", "quantity": 1, "radius": 9},
            ],
        }
        output = pack(instance, sets=2, seconds=2.0, rotations="cardinal")
        self.assertIsNotNone(output)
        pieces = output["placements"]
        self.assertEqual(
            Counter((p["set_id"], p["piece_id"]) for p in pieces),
            {(1, "panel"): 2, (2, "panel"): 2, (1, "disc"): 1, (2, "disc"): 1},
        )
        for placement in pieces:
            if placement["piece_id"] == "disc":
                x, y = placement["center"]
                self.assertTrue(9 - 1e-6 <= x <= 341 + 1e-6)
                self.assertTrue(9 - 1e-6 <= y <= 51 + 1e-6)
                continue
            points = placement["vertices"]
            self.assertEqual(len(points), len(polygon))
            self.assertAlmostEqual(points[0][0], points[1][0])
            for i, start in enumerate(points):
                self.assertAlmostEqual(dist(start, points[i - 1]), dist(polygon[i], polygon[i - 1]))
            self.assertGreater(
                sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1])),
                0,
            )

        from validate import validate

        self.assertEqual(validate(instance, output), 2)

    @unittest.skipUnless(find_spec("packingsolver"), "PackingSolver is required")
    def test_checkpoint_publishes_valid_improvements_and_considers_final_output(self):
        from backend import pack
        from packingsolver import irregular
        from validate import validate

        instance = {"L": 20, "W": 2, "pieces": [{"id": "disc", "quantity": 1, "radius": 1}]}

        def circles(*centers):
            items = [SimpleNamespace(item_type_id=0, mirror=False, bl_corner=SimpleNamespace(x=x, y=1))
                     for x in centers]
            return SimpleNamespace(solution=SimpleNamespace(
                number_of_bins=lambda: 1, item_copies=lambda i: len(items),
                bin=lambda i: SimpleNamespace(items=items),
            ))

        with TemporaryDirectory() as directory:
            path = Path(directory) / "best.json"

            def optimize(native_instance, params):
                for centers, expected in [
                    ((1,), 1), ((1,), 1), ((1, 1), 1), ((1, 4), 2), ((1,), 2),
                ]:
                    params.new_solution_callback(circles(*centers))
                    self.assertEqual(json.loads(path.read_text())["sets"], expected)
                return circles(1, 4, 7)

            with (patch.object(irregular, "OptimizeParameters", SimpleNamespace),
                  patch.object(irregular, "optimize", optimize),
                  patch("validate.validate", wraps=validate) as check,
                  redirect_stderr(StringIO())):
                layout = pack(instance, 3, 1, "cardinal", checkpoint_path=path)
            self.assertEqual(check.call_count, 4)
            self.assertEqual(json.loads(path.read_text()), {"sets": 3, "layout": layout})
            self.assertEqual(validate(instance, layout), 3)

    def test_expired_subprocess_request_returns_json_null(self):
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve().parents[1] / "backend.py")],
            input=json.dumps({"instance": {}, "sets": 1, "seconds": 0, "rotations": "cardinal"}),
            text=True,
            capture_output=True,
            timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(json.loads(result.stdout))
