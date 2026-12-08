"""Run a contest-budget CLI case and score the exact file it produced."""

import argparse
from contextlib import suppress
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import signal
import subprocess
import sys
from time import monotonic, time
from zipfile import ZipFile

SECONDS = 120
MIXED = {
    "L": 11, "W": 2,
    "pieces": [
        {"id": "pocket", "quantity": 1, "vertices": [[0, 0], [0, -2], [2, -2], [2, 0]]},
        {"id": "button", "quantity": 1, "radius": 1},
    ],
}


def inputs(archive, names=()):
    members = {p.stem: str(p) for p in map(PurePosixPath, archive.namelist())
               if p.parent.name == "train" and re.fullmatch(r"set_[0-9]{6}\.json", p.name)}
    if not names:
        ranked = sorted(members, key=lambda s: hashlib.sha256(
            ("ITHackathon-public-split-v1/" + s + ".json").encode()).digest())
        names = ["set_000000", "set_000015", "set_000735", "set_000628", *ranked[12:14], "mixed_tight"]
    return {name: json.dumps(MIXED).encode() if name == "mixed_tight" else archive.read(members[name])
            for name in names}


def run(source, reference, folder, name, data, seconds=SECONDS):
    sys.path.insert(0, str(reference))
    from solve import set_area
    from validate import validate

    folder.mkdir(parents=True, exist_ok=False)
    case_file = folder / "input.json"
    case_file.write_bytes(data)
    output = folder / "layout.json"
    command = [sys.executable, str(source / "solve.py"), str(case_file),
               "--output", str(output), "--seconds", str(seconds)]
    with (folder / "stdout.txt").open("wb") as stdout, (folder / "stderr.txt").open("wb") as stderr:
        wall_start = time()
        start = monotonic()
        process = subprocess.Popen(command, cwd=source, stdout=stdout, stderr=stderr,
                                   start_new_session=True)
        timed_out = False
        try:
            process.wait(timeout=max(0, SECONDS - (monotonic() - start)))
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as error:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            if isinstance(error, KeyboardInterrupt):
                raise
            timed_out = True
        active_elapsed = monotonic() - start
        elapsed = time() - wall_start
        # Some hosts pause the monotonic clock in sleep while native solver deadlines advance.
        if abs(elapsed - active_elapsed) > 2.0:
            raise RuntimeError(f"{name}: clocks diverged ({elapsed:.2f}s wall, {active_elapsed:.2f}s active); rerun the pair")

    instance = json.loads(data)
    record = {"case": name, "wall_seconds": round(elapsed, 4),
              "timed_out": timed_out, "returncode": process.returncode,
              "stdout": (folder / "stdout.txt").read_text(errors="replace"),
              "stderr": (folder / "stderr.txt").read_text(errors="replace")}
    saved_sets = None
    if output.exists():
        saved = output.read_bytes()
        record["layout_sha256"] = hashlib.sha256(saved).hexdigest()
        try:
            saved_sets = validate(instance, json.loads(saved))
        except (ValueError, KeyError, TypeError) as error:
            record["validation_error"] = str(error)
    record["saved_sets"] = saved_sets
    record["valid"] = (not timed_out and elapsed <= SECONDS and process.returncode == 0
                       and saved_sets is not None)
    record["sets"] = saved_sets if record["valid"] else 0
    record["waste_mm2"] = instance["L"] * instance["W"] - record["sets"] * set_area(instance)
    (folder / "result.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("source", type=Path, help="directory containing solve.py to run")
    parser.add_argument("reference", type=Path, help="fixed baseline validator and area calculation")
    parser.add_argument("out", type=Path, help="fresh directory per variant")
    parser.add_argument("cases", nargs="*", help="dataset case IDs or mixed_tight (default: original benchmark cases)")
    parser.add_argument("--seconds", type=float, default=SECONDS, help="solver budget (default: 120)")
    args = parser.parse_args()
    if not 0 < args.seconds <= SECONDS:
        parser.error("solver budget must be greater than 0 and at most 120 seconds")
    with ZipFile(args.archive) as archive:
        try:
            cases = inputs(archive, args.cases)
        except KeyError as error:
            parser.error(f"case not found in the dataset: {error.args[0]}")
    for case, data in cases.items():
        record = run(args.source.resolve(), args.reference.resolve(),
                     args.out.resolve() / case, case, data, args.seconds)
        print(json.dumps(record), flush=True)


if __name__ == "__main__":
    main()
