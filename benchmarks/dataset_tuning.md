# Dataset tuning

The update reads UTF-8 with an optional BOM on both CLI input paths, uses full-precision shelf coordinates, and caps the first native target when its budget falls below eight seconds. The cap is 75% of the set-count upper bound rounded down or one more than the current layout, whichever is greater.

## Six-second tuning sweep

I picked the cap by total validated waste on 12 training cases. All four variants used unrounded shelf coordinates.

| First-probe cap | Valid cases | Complete sets | Waste (m²) |
| --- | ---: | ---: | ---: |
| No cap | 12 / 12 | 156 | 35.608 |
| 65% | 12 / 12 | 160 | 33.964 |
| 70% | 12 / 12 | 163 | 32.693 |
| 75% | 12 / 12 | 168 | 30.893 |

An earlier screen ran eight native profiles on each of 12 previously measured training cases to target one additional set. None reached the target in its six-second probe budget. The profiles covered cardinal and continuous rotation, 45° increments, minimum-rectangle alignment, tree search, maximal spaces, finer approximation, and a swapped sheet orientation.

## Held-out comparison with `fe79470`

Every layout passed the same validator. The table records complete sets from the previous version to the update at each requested solver budget.

| Case | 0.45 s | 2.5 s | 6 s |
| --- | ---: | ---: | ---: |
| `set_000081` | 13 → 15 | 15 → 18 | 15 → 18 |
| `set_000869` | 15 → 19 | 19 → 19 | 19 → 21 |
| `set_000071` | 17 → 21 | 21 → 24 | 24 → 24 |
| `set_000513` | 12 → 13 | 13 → 16 | 16 → 16 |
| `set_000636` | 13 → 13 | 13 → 15 | 17 → 16 |
| `set_000566` | 11 → 11 | 15 → 14 | 15 → 15 |
| **Total sets** | **81 → 92** | **96 → 106** | **106 → 110** |
| Waste (m²) | 25.083 → 21.708 | 19.882 → 16.440 | 16.191 → 14.961 |

At 0.45 seconds, the solver uses the shelf fallback alone.

## 120-second CLI checks

| Case | Previous sets | Updated sets | Previous wall time | Updated wall time |
| --- | ---: | ---: | ---: | ---: |
| set_000081 | 20 | 20 | 107.87 s | 107.82 s |
| set_000749 | 35 | 35 | 108.04 s | 107.99 s |

Both runs with the updated solver produced valid layouts within the 120-second external deadline.

The synthetic stress fixture below produced **475 complete sets and 19,000 placements** in **107.92 s**, with no worker errors reported. It uses a 237 × 124 mm sheet and 40 circles of radius 0.125 mm per set. The fixture was reconstructed from the feedback's approximate piece count and shape size.

```json
{"L": 237, "W": 124, "pieces": [{"id": "dot", "quantity": 40, "radius": 0.125}]}
```

Save it as `stress.json` and run `python solve.py stress.json --output stress-layout.json`, then `python validate.py stress.json stress-layout.json`.

## Dataset cases and reproduction

The archive has SHA-256 `b68bd6c7b215943890ec591f30b7f960a809cdbf77f6bc09cf921294f3a1b9dc`. Cases use the fixed SHA-256 ordering in `train.py`. Tuning used ranks 237–248 and holdout used ranks 31–36. Runs used Python 3.13.16 on Apple Silicon macOS with PackingSolver 0.1.1405 and Shapely 2.1.2. Each profile ran once per case and budget, with up to two concurrent trials in the short-budget sweeps. Wall time includes process startup and output.

Tuning case IDs in rank order

```text
set_000962 set_000479 set_000532 set_000494 set_000633 set_000820
set_000914 set_000188 set_000273 set_000570 set_000461 set_000521
```

To reproduce the held-out and full-budget checks, run from the repository root with the pinned dependencies and `data/official.zip` in place.

```bash
work=$(mktemp -d)
mkdir "$work/baseline"
git archive fe79470 | tar -x -C "$work/baseline"

cases=(set_000081 set_000869 set_000071 set_000513 set_000636 set_000566)
for budget in 0.45 2.5 6; do
  python benchmarks/contest_pair.py data/official.zip "$work/baseline" "$work/baseline" \
    "$work/baseline-$budget" "${cases[@]}" --seconds "$budget"
  python benchmarks/contest_pair.py data/official.zip "$PWD" "$work/baseline" \
    "$work/candidate-$budget" "${cases[@]}" --seconds "$budget"
done

python benchmarks/contest_pair.py data/official.zip "$work/baseline" "$work/baseline" \
  "$work/baseline-120" set_000081 set_000749
python benchmarks/contest_pair.py data/official.zip "$PWD" "$work/baseline" \
  "$work/candidate-120" set_000081 set_000749
```

The harness keeps the input, exact layout, diagnostic output, and scored result for each run.
