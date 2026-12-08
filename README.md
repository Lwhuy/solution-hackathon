# IT Hackathon 2026 practice solver

This command-line solver maximizes the number of complete garment sets on one sheet. It starts with a shelf layout, then uses PackingSolver to test higher set counts. The solver keeps the most complete sets it can validate. It runs offline after installation and computes each layout from the supplied geometry.

This repository is for practice. The updated qualifying statement and Article 9 require the final-round entry to extend the qualifying work and require teams to open a new repository after the final-round announcement. Article 10 requires disclosure of AI assistance. The practice code was developed with assistance from OpenAI Codex. The search uses [PackingSolver](https://github.com/fontanf/packingsolver), and the local checker uses [Shapely](https://github.com/shapely/shapely).

## Setup and run

Use Python 3.12 or newer on a platform supported by the pinned wheels.

```sh
python -m pip install -r requirements.txt
python solve.py input.json --output result.json
python validate.py input.json result.json
python -m unittest discover -s tests -v
```

`solve.py` defaults to a 120-second time limit. The search schedules probes for the first 90% of the limit, leaving about 12 seconds at the default setting for startup, subprocess overhead, and output. Pass `--seconds` for a shorter run or `--strategy` to compare rotation strategies. Input and output default to standard input and output when paths are omitted.

After the first PackingSolver probe, the solver tries one more set than its current best. This early retry gets up to 12 seconds and at most half the remaining search time. The balanced strategy uses continuous rotation for the retry. Each worker validates improving layouts and atomically saves them in a private temporary directory. If a worker times out or exits with an error, the parent can recover its latest completed checkpoint. The directory is removed after each probe.

The validator checks complete-set quantities, rigid rotation with original vertex correspondence, sheet containment, and 1 mm Euclidean clearance. It treats circles analytically and permits edge contact. PackingSolver candidates are checked inside the timed worker. The CLI reserves time for output, but very large layouts can incur additional serialization cost. A failed search for a higher count leaves feasibility unknown.

## Tune and benchmark

Download the [organizers’ dataset archive](https://codeload.github.com/miqua2308/ITHackathon/zip/74dc598ba24ae50e4b483cc6d452a932927db66c) to `data/official.zip`. The archive is used directly. Its 1,000 inputs stay out of Git.

```sh
python train.py data/official.zip --train-count 24 --holdout-count 12 --seconds 2.5 --output benchmarks/training.json
```

The benchmark uses a fixed split with 800 tuning cases and 200 holdout cases. It samples the requested counts from those pools, compares three rotation strategies on tuning waste and solve time, then evaluates the selected strategy and the balanced baseline on the held-out sample. The report records validity, complete-set count, waste, and runtime per case. This tunes a heuristic. The solver reads neither the benchmark report nor the dataset at runtime.

The checked-in report uses a short budget. Use `--seconds 120` to measure performance at the full contest limit.

The [schedule tuning report](benchmarks/schedule_tuning.json) records the dataset hash, exact settings, and per-case results for 12 tuning cases at 25 seconds and six fresh holdout cases at 120 seconds. It also records 19-second native trials at a known feasible set count for the default engine, periodic packing, and direct trigonometry.

The [earlier full-budget CLI comparison](benchmarks/contest_pair.md) measures checkpointing and the earlier retry against the original solver on the same inputs.

The [dataset tuning comparison](benchmarks/dataset_tuning.md) lists the training and holdout cases used to tune the first probe for short runs and compares the updated solver with `fe79470` at the 120-second budget.

### Resume paired experiments

Use Python 3.13.16 and install the versions in `requirements.txt` plus `numpy==2.5.5` in the same environment. Use the same interpreter path when resuming on this host.

```sh
.venv/bin/python benchmarks/experiment.py screen CANDIDATE --hypothesis 'Describe the change'
.venv/bin/python benchmarks/experiment.py dev CANDIDATE
.venv/bin/python benchmarks/experiment.py final CANDIDATE
.venv/bin/python benchmarks/experiment.py checks CANDIDATE
```

Pass a Git revision as `CANDIDATE`. Screen and development runs can compare to a promoted revision with `--against REVISION`. The runner fixes the ZIP digest, disjoint case lists, and Python environment. It runs one CLI at a time, enforces the external 120-second deadline, and scores its saved output with the validator and area calculation from `1d6540b`. It opens the sealed comparison after a full-budget development win and pins that finalist.

The data under `data/experiment/` includes inputs, layouts, scores, diagnostics, commands, and sampled process-group peak RSS where available. Reuse the command to resume, or pass `--repeat 2` for an independent run with reversed pair order. On macOS, prefix a long command with `caffeinate -i` to keep the host awake.

The [sealed experiment results](benchmarks/experiment_results.md) record the final comparison with `1d6540b`, the decisive repeat, and both fixture checks.

Round two stores its measurements under `data/experiment/round2/`. Pass `--round 2` to use the original six as a regression suite and six previously unused archive cases as the sealed holdout. Run `screen` and `dev` first, then `regression` and `final` with the same candidate revision. The regression suite must reproduce the original acceptance target before the independent holdout opens.
