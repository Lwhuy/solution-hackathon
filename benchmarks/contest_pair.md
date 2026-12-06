# Full-budget CLI comparison

The original solver and the checkpointed version produced the same complete-set count on every case. Public cases totaled **89 sets and 10.934 m² of waste** for each version. The original used **679.57 s** of summed wall time and the updated version used **688.73 s**. The original won the runtime tiebreak in this run. The raw report includes the source hashes and per-layout validation results. [Benchmark data](contest_pair.json)

| Case | Original sets | Updated sets | Original seconds | Updated seconds |
| --- | ---: | ---: | ---: | ---: |
| 000000 | 31 | 31 | 118.68 | 118.82 |
| 000015 | 10 | 10 | 118.74 | 118.74 |
| 000735 | 15 | 15 | 86.05 | 95.03 |
| 000628 | 10 | 10 | 118.73 | 118.71 |
| 000281 | 13 | 13 | 118.72 | 118.72 |
| 000855 | 10 | 10 | 118.65 | 118.70 |
| Mixed fixture | 2 | 2 | 0.27 | 0.27 |

All outputs passed the local checker within the deadline. On 000855, a native polygon operation failed during one original probe and two updated probes. Both solvers retained a valid ten-set layout. The comparison measures the two changes together. The timeout-recovery unit test separately exercises a published checkpoint surviving worker termination.

## Method

The two versions get the same six public inputs and one synthetic mixed-shape input. The public examples are 000000 and 000015. Cases 000735 and 000628 appeared in earlier experiments. Cases 000281 and 000855 are the next two cases after the 12 originally examined in the repository’s fixed holdout ordering (ranks 13 and 14, counting from one). The separate 11 × 2 mm fixture fits two sets of one 2 × 2 mm square and one radius-1 mm circle, with exactly 1 mm gaps. Public totals exclude this fixture.

Both versions use the default strategy and request 120 seconds. The timer starts before launching the Python interpreter and stops after process exit, so it includes interpreter startup, input reads and output serialization and writes. The POSIX harness terminates the process group at the external deadline. After the run, the baseline validator reads the saved layout. A missing or invalid layout, a nonzero exit, or a deadline miss scores zero sets and the whole sheet as waste. Each accepted layout scores sheet area minus validated sets times the area per set. The JSON records wall time, exit status, diagnostics and the SHA-256 of each available layout.

## Reproduce

Run from the project root using a Python environment with `requirements.txt` installed. Supply the organizers’ archive as `data/official.zip`, as described in the repository README. Use a new results directory for each run. First extract the baseline source.

```sh
work=$(mktemp -d)
mkdir "$work/baseline"
git archive 6ec89d6fe38bc85628e5ffa84238cad2bc9208d7 | tar -x -C "$work/baseline"
```

Each pair runs on the same machine at the same time. The launch order alternates between cases. On macOS, run the following in a shell started with `caffeinate -i bash` to inhibit idle sleep. The harness rejects a trial when elapsed calendar and monotonic time differ by more than two seconds. Each invocation retains the input, layout, stdout, stderr and score under the scratch directory. Set `work` and extract the baseline in that same shell.

```sh
set -e
run_case() {
  source_dir=$PWD
  if [ "$1" = baseline ]; then source_dir="$work/baseline"; fi
  python benchmarks/contest_pair.py data/official.zip "$source_dir" "$work/baseline" \
    "$work/results/$1" "$2"
}
first=baseline
second=candidate
for case_id in set_000000 set_000015 set_000735 set_000628 set_000281 set_000855 mixed_tight; do
  run_case "$first" "$case_id" &
  first_pid=$!
  run_case "$second" "$case_id" &
  second_pid=$!
  wait "$first_pid"
  wait "$second_pid"
  previous=$first
  first=$second
  second=$previous
done
```

The cases were selected before the candidate trials. Each pair has one scored run per version. Both processes share the CPU, and native search can vary with host load. An earlier trial experienced system sleep and was excluded from the comparison.
