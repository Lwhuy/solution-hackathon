import json
import signal
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from benchmarks import experiment


class ExperimentTests(unittest.TestCase):
    def test_interrupted_wait_kills_cli_process_group(self):
        with (tempfile.TemporaryDirectory() as tmp,
              patch.object(experiment.contest_pair.subprocess, "Popen") as launch,
              patch.object(experiment.contest_pair.os, "killpg") as kill):
            process = launch.return_value
            process.pid = 123
            process.returncode = None
            process.wait.side_effect = [KeyboardInterrupt, None]
            with self.assertRaises(KeyboardInterrupt):
                experiment.contest_pair.run(Path(tmp), Path(tmp), Path(tmp, "case"), "case", b"{}")
            kill.assert_called_once_with(123, signal.SIGKILL)
            self.assertEqual(process.wait.call_count, 2)

    def test_finalist_requires_complete_development_evidence_and_freezes_one_commit(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(experiment, "STATE", Path(tmp)):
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
                experiment.freeze_finalist(candidate)

            # A better sum cannot hide a lost set.
            first, second = experiment.CASES["dev"]
            score(1, candidate, first, 1, 1.0)
            score(1, candidate, second, 4, 1.0)
            with self.assertRaises(ValueError):
                experiment.freeze_finalist(candidate)
            score(1, candidate, first, 2, 1.0)
            experiment.freeze_finalist(candidate)
            self.assertEqual(json.loads(Path(tmp, "finalist.json").read_text())["commit"], candidate)
            for name in experiment.CASES["dev"]:
                score(1, "other", name, 3, 3.0)
            with self.assertRaises(ValueError):
                experiment.freeze_finalist("other")

    def test_resume_keeps_interrupted_attempt_and_reuses_only_complete_measurements(self):
        version = "abc"
        blob = b'{}'
        with tempfile.TemporaryDirectory() as tmp, patch.object(experiment, "STATE", Path(tmp)):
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
                first = experiment.trial("screen", 1, version, "example", blob, 6)
                self.assertEqual(experiment.trial("screen", 1, version, "example", blob, 6), first)
                self.assertEqual(runner.call_count, 1)
                self.assertTrue((folder / "attempt-1" / "input.json").exists())
                with self.assertRaises(ValueError):
                    experiment.trial("screen", 1, version, "example", b'changed', 6)

    def test_stages_use_disjoint_fixed_case_lists(self):
        names = [name for cases in experiment.CASES.values() for name in cases]
        self.assertEqual(len(names), len(set(names)))
