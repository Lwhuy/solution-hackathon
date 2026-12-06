import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from solve import solve, try_engine
from validate import validate


class SolverTests(unittest.TestCase):
    def test_cli_reads_utf8_file_with_bom(self):
        instance = {"L": 2, "W": 2, "pieces": [{"id": "disc", "quantity": 1, "radius": 1}]}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "input.json"
            path.write_text(json.dumps(instance), encoding="utf-8-sig")
            result = subprocess.run(
                [sys.executable, str(Path(__file__).resolve().parents[1] / "solve.py"),
                 str(path), "--seconds", "1"],
                capture_output=True, timeout=5,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(validate(instance, json.loads(result.stdout)), 1)

    def test_cli_reads_utf8_stdin_with_legacy_stdio_encoding(self):
        instance = {"L": 2, "W": 2, "pieces": [{"id": "nút", "quantity": 1, "radius": 1}]}
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve().parents[1] / "solve.py"), "--seconds", "1"],
            input=json.dumps(instance, ensure_ascii=False).encode("utf-8"),
            env={**os.environ, "PYTHONIOENCODING": "cp1252"},
            capture_output=True, timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(validate(instance, json.loads(result.stdout)), 1)

    def test_worker_timeout_recovers_published_layout(self):
        instance = {"L": 2, "W": 2, "pieces": [{"id": "disc", "quantity": 1, "radius": 1}]}
        witness = {"sets": 1, "layout": {"placements": [
            {"set_id": 1, "piece_id": "disc", "center": [1, 1]},
        ]}}
        with TemporaryDirectory() as folder:
            worker = Path(folder) / "worker.py"
            worker.write_text(
                "import json, pathlib, sys, time\n"
                "checkpoint = pathlib.Path(json.load(sys.stdin)['checkpoint_path'])\n"
                f"checkpoint.write_text({json.dumps(witness)!r})\n"
                "checkpoint.with_suffix('.tmp').write_text('{')\n"
                "time.sleep(10)\n",
                encoding="utf-8",
            )
            with patch("solve.ENGINE", worker):
                recovered = try_engine(instance, 1, 0.8, "cardinal")
        self.assertEqual(recovered, witness)
        self.assertEqual(validate(instance, recovered["layout"]), 1)

    def test_nearest_count_is_retried_before_another_midpoint(self):
        instance = {"L": 40, "W": 40, "pieces": [{"id": "disc", "quantity": 1, "radius": 3}]}
        probes = []

        def miss(instance, target, budget, rotations):
            probes.append((target, rotations, budget))
            return None

        with patch("solve.try_engine", side_effect=miss):
            answer = solve(instance, time_limit=120)
        shelf_count = validate(instance, answer)
        self.assertGreater(probes[0][0], shelf_count + 2)
        self.assertEqual(probes[1][:2], (shelf_count + 1, "continuous"))
        self.assertLess(probes[1][2], probes[-1][2])
        self.assertEqual(probes[-1][0], shelf_count + 1)

    def test_short_first_probe_aims_lower_than_full_budget_probe(self):
        instance = {"L": 60, "W": 60, "pieces": [{"id": "disc", "quantity": 1, "radius": 5}]}
        with (patch("solve.perf_counter", return_value=1000),
              patch("solve.try_engine", return_value=None) as attempt):
            fallback = solve(instance, time_limit=6)
            short_target = attempt.call_args_list[0].args[1]
            attempt.reset_mock()
            solve(instance, time_limit=120)
            full_target = attempt.call_args_list[0].args[1]

        self.assertLess(validate(instance, fallback), short_target)
        self.assertLess(short_target, full_target)

    def test_contest_search_leaves_twelve_seconds_for_output_and_overhead(self):
        instance = {"L": 8, "W": 2, "pieces": [{"id": "disc", "quantity": 1, "radius": 1}]}
        with (patch("solve.perf_counter", return_value=1000),
              patch("solve.try_engine", return_value=None) as attempt):
            layout = solve(instance)

        self.assertEqual(validate(instance, layout), 3)
        self.assertLessEqual(attempt.call_args.args[2], 108)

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
