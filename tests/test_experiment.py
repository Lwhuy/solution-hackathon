import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from benchmarks import experiment


class ExperimentTests(unittest.TestCase):
    def test_finalist_requires_complete_development_evidence_and_freezes_one_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            candidate = "candidate"

            def score(repeat, commit, name, sets, seconds):
                folder = Path(tmp, "runs", "dev", str(repeat), commit, name, "attempt-1")
                folder.mkdir(parents=True, exist_ok=True)
                row = dict(valid=True, sets=sets, waste_mm2=10 - sets, wall_seconds=seconds)
                (folder / "measured.json").write_text(json.dumps(row))

            # A single speed improvement cannot open the holdout.
            for name in experiment.CASES["dev"]:
                score(1, experiment.BASE, name, 2, 3.0)
                score(1, candidate, name, 2, 1.0)
            with self.assertRaises(ValueError):
                experiment.freeze_finalist(candidate, Path(tmp))

            # A better sum cannot hide a lost set.
            first, second = experiment.CASES["dev"]
            score(1, candidate, first, 1, 1.0)
            score(1, candidate, second, 4, 1.0)
            with self.assertRaises(ValueError):
                experiment.freeze_finalist(candidate, Path(tmp))
            score(1, candidate, first, 2, 1.0)
            experiment.freeze_finalist(candidate, Path(tmp))
            self.assertEqual(json.loads(Path(tmp, "finalist.json").read_text())["commit"], candidate)
            for name in experiment.CASES["dev"]:
                score(1, "other", name, 3, 3.0)
            with self.assertRaises(ValueError):
                experiment.freeze_finalist("other", Path(tmp))

    def test_resume_keeps_interrupted_attempt_and_reuses_only_complete_measurements(self):
        version = "abc"
        blob = b'{}'
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp, "runs", "screen", "1", version, "example")
            (folder / "attempt-1").mkdir(parents=True)
            (folder / "attempt-1" / "input.json").write_bytes(blob)

            def run(source, reference, attempt, name, data, seconds):
                self.assertEqual(reference.name, experiment.BASE)
                self.assertEqual(source.name, version)
                attempt.mkdir(parents=True)
                (attempt / "input.json").write_bytes(data)
                return dict(valid=False, sets=0, waste_mm2=10, wall_seconds=1)

            with patch.object(experiment.contest_pair, "run", side_effect=run) as runner:
                first = experiment.trial("screen", 1, version, "example", blob, 6, Path(tmp))
                self.assertEqual(experiment.trial("screen", 1, version, "example", blob, 6, Path(tmp)), first)
                self.assertEqual(runner.call_count, 1)
                self.assertTrue((folder / "attempt-1" / "input.json").exists())
                with self.assertRaises(ValueError):
                    experiment.trial("screen", 1, version, "example", b'changed', 6, Path(tmp))

    def test_round_two_seals_before_loading_fresh_inputs(self):
        candidate = "candidate"
        baseline = experiment.BASE
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "round2"

            def score(stage, repeat, name, old, new):
                for commit, sets in [(baseline, old), (candidate, new)]:
                    directory = state / "runs" / stage / str(repeat) / commit / name / "attempt-1"
                    directory.mkdir(exist_ok=True, parents=True)
                    row = dict(valid=True, sets=sets, waste_mm2=100 - sets, wall_seconds=1)
                    (directory / "measured.json").write_text(json.dumps(row))

            for name in experiment.CASES["dev"]:
                score("dev", 1, name, 1, 2)
            experiment.require_dev_win(candidate, state)
            self.assertFalse((state / "finalist.json").exists())

            def final():
                with (patch.object(sys, "argv", ["experiment.py", "--round", "2", "final", candidate]),
                      patch.object(experiment, "STATE", root),
                      patch.object(experiment, "environment", return_value={}),
                      patch.object(experiment, "snapshot", side_effect=lambda ref, state: ref),
                      patch.object(experiment, "ZipFile", side_effect=AssertionError("opened"))):
                    experiment.main()

            regression = experiment.ROUND2_CASES["regression"]
            for name in regression[:-1]:
                score("regression", 1, name, 2, 2)
            with self.assertRaisesRegex(ValueError, "full regression"):
                final()
            score("regression", 1, regression[-1], 2, 2)
            with self.assertRaisesRegex(ValueError, "full regression"):
                final()
            score("regression", 1, regression[-1], 2, 3)
            score("regression", 2, regression[-1], 2, 1)
            with self.assertRaisesRegex(ValueError, "regressed"):
                final()
            self.assertFalse((state / "finalist.json").exists())

            score("regression", 2, regression[-1], 2, 3)
            with self.assertRaisesRegex(AssertionError, "opened"):
                final()
            self.assertEqual(json.loads((state / "finalist.json").read_bytes())["commit"], candidate)
            self.assertTrue((root / "run.lock").exists())
            self.assertFalse((root / "finalist.json").exists())

    def test_stages_use_disjoint_fixed_case_lists(self):
        self.assertEqual(experiment.ROUND2_CASES["regression"], experiment.CASES["final"])
        for cases in (experiment.CASES, experiment.ROUND2_CASES):
            names = [name for stage in cases.values() for name in stage]
            self.assertEqual(len(names), len(set(names)))
            self.assertEqual(len(cases["final"]), 6)
