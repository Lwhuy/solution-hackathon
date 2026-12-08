# Sealed solver comparison

The frozen finalist `79db4b3` saved 210,782.00 mm² on the two development cases. The sealed evaluation failed both the waste and set-retention requirements. The solver in the main checkout is the original baseline.

## Primary 120-second comparison

All 12 layouts passed the validator from `1d6540b` by the external 120-second deadline.

| Case | Sets, baseline → finalist | Waste, baseline → finalist (mm²) | Wall, baseline → finalist (s) |
| --- | ---: | ---: | ---: |
| `set_000967` | 20 → 20 | 1,915,161.90 → 1,915,161.90 | 100.6532 → 107.5552 |
| `set_000248` | 9 → 9 | 2,078,378.82 → 2,078,378.82 | 107.5370 → 107.5620 |
| `set_000213` | 8 → 8 | 2,481,996.49 → 2,481,996.49 | 107.5790 → 107.5401 |
| `set_000089` | 20 → 19 | 1,688,209.34 → 2,053,798.88 | 107.7741 → 107.5714 |
| `set_000742` | 7 → 7 | 1,989,420.19 → 1,989,420.19 | 107.8694 → 107.9921 |
| `set_000041` | 26 → 26 | 1,719,552.29 → 1,719,552.29 | 107.6496 → 107.5828 |
| **Total** | **90 → 89** | **11,872,719.03 → 12,238,308.56** | **639.0623 → 645.8036** |

The reverse-order repeat on `set_000089` reproduced 20 → 19 sets. The baseline took 107.7986 s and the finalist took 107.5656 s. Both layouts passed.
The largest sampled process-group RSS on the primary comparison was 792,880 KiB for the baseline and 1,882,832 KiB for the finalist.

## Separate fixture checks

| Fixture | Sets, baseline → finalist | Wall, baseline → finalist (s) | Sampled peak RSS, baseline → finalist (KiB) |
| --- | ---: | ---: | ---: |
| `mixed_tight` | 2 → 2 | 0.2705 → 0.3906 | 59,968 → 61,200 |
| `stress_19000` | 475 → 475 | 107.9608 → 107.7566 | 2,621,712 → 2,832,224 |

Both stress layouts had exactly 19,000 circle placements. All four fixture layouts passed. The frozen finalist passed 28 unit tests and the main checkout passed 30.

## Reproduce or resume

Use the fixed Python environment and dataset described in the [README](../README.md#resume-paired-experiments). Completed results are reused. Use fresh repeat indices for independent runs after the development gate.

```sh
.venv/bin/python benchmarks/experiment.py dev 79db4b3
.venv/bin/python benchmarks/experiment.py final 79db4b3
.venv/bin/python benchmarks/experiment.py final 79db4b3 --repeat 2 --case set_000089
.venv/bin/python benchmarks/experiment.py checks 79db4b3
```

The frozen finalist is available on `practice/paired-probe`. The harness saves the raw audit evidence and scored layouts under `data/experiment/`.
