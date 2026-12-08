import json
import math
import signal
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from benchmarks.contest_pair import inputs, run
from train import benchmark
from validate import validate


def archive_with_cases(indices):
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        for index in indices:
            instance = {
                "L": 100 + index,
                "W": 50,
                "pieces": [
                    {"id": "circle", "quantity": 2, "radius": 2},
                ],
            }
            archive.writestr(
                f"dataset/train/set_{index:06d}.json", json.dumps(instance)
            )
    return ZipFile(data)


def layout(sets):
    return {
        "placements": [
            {
                "piece_id": "circle",
                "set_id": 1 + index // 2,
                "center": [2 + 5 * index, 2],
            }
            for index in range(2 * sets)
        ]
    }


class BenchmarkTests(unittest.TestCase):
    def test_interrupt_kills_and_reaps_the_solver_group(self):
        with (TemporaryDirectory() as folder,
              patch("benchmarks.contest_pair.subprocess.Popen") as launch,
              patch("benchmarks.contest_pair.os.killpg") as kill):
            process = launch.return_value
            process.pid = 123
            process.wait.side_effect = [KeyboardInterrupt, None]
            root = Path(folder)
            with self.assertRaises(KeyboardInterrupt):
                run(root, root, root / "attempt", "synthetic", b"{}")
            kill.assert_called_once_with(123, signal.SIGKILL)
            self.assertEqual(process.wait.call_count, 2)
            self.assertFalse((root / "attempt/result.json").exists())

    def test_contest_runner_loads_requested_dataset_cases_in_order(self):
        with archive_with_cases([17, 42]) as archive:
            cases = inputs(archive, ["set_000042", "mixed_tight", "set_000017"])

        self.assertEqual(list(cases), ["set_000042", "mixed_tight", "set_000017"])
        self.assertEqual(json.loads(cases["set_000042"])["L"], 142)
        self.assertEqual(json.loads(cases["set_000017"])["L"], 117)

    def test_picks_winner_on_training_and_penalizes_incomplete_layouts(self):
        def solve(instance, time_limit, strategy):
            holdout_case = instance["L"] in {100, 106}
            if strategy == "continuous":
                return {"placements": layout(1)["placements"][:1]}
            better = "balanced" if holdout_case else "cardinal"
            return layout(2 if strategy == better else 1)

        with archive_with_cases(range(10)) as archive:
            report = benchmark(
                archive, solve, validate, train_count=2, holdout_count=2, seconds=1
            )

        self.assertEqual(report["winner"], "cardinal")
        self.assertEqual(set(report["holdout"]), {"balanced", "cardinal"})
        self.assertLess(
            report["holdout"]["balanced"]["total_waste_mm2"],
            report["holdout"]["cardinal"]["total_waste_mm2"],
        )
        trial = report["train"]["cardinal"]["cases"][0]
        self.assertEqual(trial["sets"], 2)
        self.assertAlmostEqual(trial["waste_mm2"], 109 * 50 - 16 * math.pi)
        rejected = report["train"]["continuous"]["cases"][0]
        self.assertFalse(rejected["valid"])
        self.assertEqual(rejected["sets"], 0)
        self.assertEqual(rejected["waste_mm2"], 109 * 50)

    def test_keeps_holdout_stable_when_training_sample_and_zip_order_change(self):
        def solve(instance, time_limit, strategy):
            return layout(2 if strategy == "balanced" else 1)

        with (
            archive_with_cases(range(10)) as forward,
            archive_with_cases(reversed(range(10))) as reverse,
        ):
            small = benchmark(
                forward, solve, validate, train_count=1, holdout_count=2, seconds=1
            )
            larger = benchmark(
                reverse, solve, validate, train_count=4, holdout_count=2, seconds=1
            )

        self.assertEqual(set(larger["holdout"]), {"balanced"})
        small_holdout = [row["case"] for row in small["holdout"]["balanced"]["cases"]]
        large_holdout = [row["case"] for row in larger["holdout"]["balanced"]["cases"]]
        sampled_training = {row["case"] for row in larger["train"]["balanced"]["cases"]}
        self.assertEqual(small_holdout, large_holdout)
        self.assertTrue(sampled_training.isdisjoint(large_holdout))


if __name__ == "__main__":
    unittest.main()
