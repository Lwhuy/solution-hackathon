# Fabric nesting solver development notes

This is a handoff for the team working on the IT Hackathon 2026 practice solver. It records how the solver works, what I changed in `1d6540b`, and the evidence behind those decisions. The goal is to place as many complete garment sets as possible on one sheet. The problem ranks layouts by total waste and uses runtime to break ties. An invalid layout or a run over 120 seconds scores the entire sheet as waste. [Problem statement](<competition/02 - Đề thi IT Hackathon 2026.docx>)

## How the solver got here

| Commit | What it added | Why |
| --- | --- | --- |
| `6ec89d6` | Shelf packing, a PackingSolver backend, a geometry validator, and a dataset benchmark | Produce a valid layout quickly and measure whether native search can fit more sets. |
| `651f39f` | Validated checkpoints and an early retry for one more set | Keep a layout the worker already found if a later search times out or fails. Try a feasible-looking target while search time is still available. |
| `9bebeca` | Official problem and competition materials | Keep the original requirements in the repository. |
| `fe79470` | Search uses 90% of the time budget | Reserve about 12 seconds at the default limit for process overhead and output. |
| `1d6540b` | UTF-8 input fixes, faster shelf placement, a shorter-budget search adjustment, regression tests, and benchmark results | Reduce input failures and improve the number of sets found early. |

## How a run works

1. The solver computes an upper bound on the number of sets and builds a shelf layout using piece bounding boxes. It validates that layout before using it as the starting result. [Solver](../solve.py)
2. The backend asks PackingSolver to fit specific numbers of complete sets. The default schedule uses 90-degree increments for initial probes and continuous rotation for retries. The worker validates improving layouts and saves them atomically so the solver can recover the last complete checkpoint if the worker stops. [Backend](../backend.py)
3. The validator checks set quantities, original vertex order, rigid rotation and translation, sheet containment, and the 1 mm cutter clearance. The CLI writes the best validated layout it found. [Validator](../validate.py)

## What I changed and why

- **Decode both input paths as UTF-8 with an optional BOM.** A BOM caused the file input to fail, and a legacy stdin encoding could corrupt a Unicode piece ID. Both paths now read bytes and decode with `utf-8-sig`. Regression tests cover a BOM-prefixed file and a UTF-8 piece ID read with Windows-1252 configured for standard I/O. [CLI tests](../tests/test_solve.py)
- **Use full-precision shelf coordinates.** Removing per-coordinate rounding reduces work while constructing the fallback layout. The 0.45-second comparison measures the shelf fallback by itself. The geometry validator still checks the result before it can be used. [Shelf implementation](../solve.py)
- **Lower the first target when its allocation falls below eight seconds.** The first probe is capped at 75% of the set-count upper bound, rounded down, or one more than the current layout, whichever is greater. At six seconds across 12 tuning cases, the 75% cap produced 168 sets and 30.893 m² of waste. The uncapped variant with the same shelf code produced 156 sets and 35.608 m² of waste. The 65% and 70% candidates fell between them. [Tuning results](../benchmarks/dataset_tuning.md#six-second-tuning-sweep)
- **Make the paired checks reproducible.** The CLI benchmark now accepts named archive cases and a solver budget. Both versions can be scored by the same validator under the same 120-second external deadline. The report records the dataset hash, fixed sample, and commands. [Benchmark runner](../benchmarks/contest_pair.py)

I also screened eight native search profiles on 12 cases, asking each profile to find one more set than the previous best. Across the 96 six-second probes, none reached the higher target. That screen covered changes to rotations, search mode, approximation, and sheet orientation. The shipped update uses the existing native search configuration. [Experiment details](../benchmarks/dataset_tuning.md#six-second-tuning-sweep)

## Verification results

All 27 unit tests passed with PackingSolver `0.1.1405` and Shapely `2.1.2`. Four new tests cover the two decoding fixes, the short first probe, and selection of named dataset cases.

| Solver budget | Complete sets on six holdout cases, `fe79470` → `1d6540b` | Waste (m²) |
| --- | ---: | ---: |
| 0.45 s | 81 → 92 | 25.083 → 21.708 |
| 2.5 s | 96 → 106 | 19.882 → 16.440 |
| 6 s | 106 → 110 | 16.191 → 14.961 |

Every held-out layout passed validation. Two individual runs lost one set each. The final solver matched the baseline set count on both 120-second public cases. The short-budget gains show that the solver finds more sets early across this sample. An improvement in full-budget packing quality remains to be demonstrated. [Per-case results](../benchmarks/dataset_tuning.md#held-out-comparison-with-fe79470)

| 120-second check | Complete sets | Updated solver wall time |
| --- | ---: | ---: |
| `set_000081` | 20 | 107.82 s |
| `set_000749` | 35 | 107.99 s |
| Synthetic 19,000-circle stress fixture | 475 | 107.92 s |

The stress fixture was reconstructed from the feedback and produced exactly 19,000 valid placements on the local Mac. This checks large-layout handling for that geometry. The original input and the reported worker failure on a 4 GB machine remain unverified. [Stress fixture and commands](../benchmarks/dataset_tuning.md#120-second-cli-checks)

## Reproduce or extend the work

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python solve.py input.json --output result.json
python validate.py input.json result.json
git diff fe79470..1d6540b
```

To assess competitiveness, the missing measurement is validated total waste on more fresh cases at the full deadline, ideally on grader-equivalent hardware. A timed-out search for one more set leaves open whether that set would fit. [Paired benchmark commands](../benchmarks/dataset_tuning.md#dataset-cases-and-reproduction)

This is a practice repository. For the final round, check the rules on working in a new repository, reusing existing code, and disclosing AI assistance. [Competition rules](<competition/03 - Thể lệ IT Hackathon.docx>)
