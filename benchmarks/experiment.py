"""Run or resume a fixed CLI comparison. Use another --repeat index for a fresh pair."""
import argparse
import fcntl
import hashlib
import importlib.metadata
import io
import json
import math
import os
from pathlib import Path
import platform
import shlex
import subprocess
import sys
import tarfile
import threading
import time
from zipfile import ZipFile

if __package__:
    from . import contest_pair
else:
    import contest_pair

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "data/experiment"
DATA = ROOT / "data/official.zip"
DATA_SHA = "b68bd6c7b215943890ec591f30b7f960a809cdbf77f6bc09cf921294f3a1b9dc"
BASE = "1d6540bbf17ec81bd685d66f02e235aa3f26d8c8"
CASES = {
    "screen": ("set_000962", "set_000479", "set_000532", "set_000494"),
    "dev": ("set_000081", "set_000749"),
    "final": ("set_000967", "set_000248", "set_000213", "set_000089", "set_000742", "set_000041"),
    "checks": ("mixed_tight", "stress_19000"),
}
ROUND2_CASES = {
    **CASES,
    "regression": CASES["final"],
    # SHA-256 rank of unseen member names; the frozen selection is in round2/selection.json.
    "final": ("set_000371", "set_000815", "set_000626", "set_000271", "set_000554", "set_000293"),
}
STRESS = b'{"L":237,"W":124,"pieces":[{"id":"dot","quantity":40,"radius":0.125}]}'
DEPS = {"numpy": "2.5.5", "packingsolver": "0.1.1405", "shapely": "2.1.2"}


def log(state, event, **fields):
    with (state / "runs.jsonl").open("a", encoding="utf-8") as out:
        print(json.dumps(dict(event=event, timestamp=time.time(), **fields)), file=out)


def environment(cases):
    packages = {name: importlib.metadata.version(name) for name in DEPS}
    if packages != DEPS or platform.python_version() != "3.13.16":
        raise ValueError(f"requires Python 3.13.16 and {DEPS}")
    digest = hashlib.sha256(DATA.read_bytes()).hexdigest()
    if digest != DATA_SHA:
        raise ValueError(f"unexpected dataset digest {digest}")
    return dict(python=sys.executable, version=sys.version, host=platform.node(),
                platform=platform.platform(), dataset=digest, baseline=BASE, cases=cases,
                dependencies=packages, external_seconds=120, screen_seconds=6)


def pin(path, value):
    encoded = json.dumps(value, indent=2) + "\n"
    if path.exists():
        if path.read_text() != encoded:
            raise ValueError(f"frozen value differs in {path}")
    else:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(encoded)
        tmp.replace(path)


def git(*args):
    return subprocess.check_output(["git", "-C", ROOT, *args])


def snapshot(ref, state):
    commit = git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
    folder = state / "sources" / commit
    folder.mkdir(parents=True, exist_ok=True)
    # Re-extract from the immutable commit on resume, including any added solver modules.
    with tarfile.open(fileobj=io.BytesIO(git("archive", commit))) as tar:
        tar.extractall(folder, filter="data")
    return commit


def sample_rss(stop, samples):
    # Each CLI starts a new process group. Its PackingSolver workers inherit that group.
    try:
        while not stop.wait(0.25):
            table = subprocess.check_output(["ps", "-axo", "pid=,ppid=,pgid=,rss="], text=True)
            rows = [tuple(map(int, line.split())) for line in table.splitlines()]
            groups = {pid for pid, ppid, group, _ in rows if ppid == os.getpid() and group == pid}
            rss = sum(rss for _, _, group, rss in rows if group in groups)
            if rss:
                samples.append(rss)
    except (OSError, ValueError, subprocess.SubprocessError):
        return  # ps availability is independent of layout validity.


def saved(folder, data):
    for score in sorted(folder.glob("attempt-*/measured.json"), reverse=True):
        row = json.loads(score.read_bytes())
        paths = score.parent
        if (paths / "input.json").read_bytes() != data:
            raise ValueError(f"cached input changed in {paths}")
        if "layout_sha256" in row:
            digest = hashlib.sha256((paths / "layout.json").read_bytes()).hexdigest()
            if digest != row["layout_sha256"]:
                raise ValueError(f"cached layout changed in {paths}")
        return row


def trial(stage, repeat, commit, name, data, seconds, state=STATE):
    folder = state / "runs" / stage / str(repeat) / commit / name
    row = saved(folder, data)
    if row is not None:
        return row
    attempt = folder / f"attempt-{time.time_ns()}"
    source = state / "sources" / commit
    command = [sys.executable, str(source / "solve.py"), str(attempt / "input.json"),
               "--output", str(attempt / "layout.json"), "--seconds", str(seconds)]
    info = dict(stage=stage, repeat=repeat, commit=commit, case=name, directory=str(attempt),
                command=shlex.join(command))
    log(state, "launch", **info)
    samples = []
    stop = threading.Event()
    thread = threading.Thread(target=sample_rss, args=(stop, samples), daemon=True)
    thread.start()
    try:
        row = contest_pair.run(source, state / "sources" / BASE, attempt, name, data, seconds)
    except BaseException as error:
        log(state, "interrupted", **info, error=repr(error))
        raise
    finally:
        stop.set()
        thread.join()
    row["peak_sampled_group_rss_kib"] = max(samples, default=None)
    pin(attempt / "measured.json", row)
    log(state, "measured", **info, result=row)
    return row


def compare(pairs):
    old, new = zip(*pairs)
    return {
        "all_valid": all(r["valid"] for r in (*old, *new)),
        "counts_retained": all(b["sets"] >= a["sets"] for a, b in pairs),
        "waste_reduction_mm2": math.fsum(a["waste_mm2"] - b["waste_mm2"] for a, b in pairs),
        "wall_reduction_s": math.fsum(a["wall_seconds"] - b["wall_seconds"] for a, b in pairs),
    }


def recorded_pairs(state, stage, replicate, refs, names):
    folder = state / "runs" / stage / str(replicate)
    pairs = {}
    for name in names:
        rows = []
        for ref in refs:
            scores = list((folder / ref / name).glob("attempt-*/measured.json"))
            if len(scores) > 1:
                raise ValueError(f"ambiguous scores for {stage} {replicate} {name} {ref}")
            if scores:
                rows.append(json.loads(scores[0].read_bytes()))
        if len(rows) == 2:
            pairs[name] = rows
    return pairs


def require_dev_win(commit, state):
    summaries = []
    for replicate in (1, 2):
        pairs = recorded_pairs(state, "dev", replicate, (BASE, commit), CASES["dev"])
        if len(pairs) == len(CASES["dev"]):
            summaries.append(compare(list(pairs.values())))
    if any(not s["all_valid"] or not s["counts_retained"] for s in summaries):
        raise ValueError("development comparison contains a failed or regressed case")
    quality_win = any(s["waste_reduction_mm2"] > 0 for s in summaries)
    speed_wins = [s for s in summaries if s["waste_reduction_mm2"] == 0 and s["wall_reduction_s"] > 0]
    if not quality_win and len(speed_wins) < 2:
        raise ValueError("final requires a full dev waste win or two tied-waste dev speed wins")


def freeze_finalist(commit, state=STATE, require_regression=False):
    require_dev_win(commit, state)
    if require_regression:
        names = ROUND2_CASES["regression"]
        pairs = recorded_pairs(state, "regression", 1, (BASE, commit), names)
        if len(pairs) != len(names) or compare(list(pairs.values()))["waste_reduction_mm2"] < 0.01:
            raise ValueError("final requires a full regression waste reduction of at least 0.01 mm²")
        for folder in (state / "runs/regression").iterdir():
            repeat = recorded_pairs(state, "regression", folder.name, (BASE, commit), names)
            if repeat:
                scores = compare(list(repeat.values()))
                if not scores["all_valid"] or not scores["counts_retained"]:
                    raise ValueError("regression comparison contains a failed or regressed case")
    pin(state / "finalist.json", {"commit": commit, "baseline": BASE})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--round", type=int, choices=(1, 2), default=1)
    parser.add_argument("stage", choices=ROUND2_CASES)
    parser.add_argument("candidate", help="committed candidate Git revision")
    parser.add_argument("--against", default=BASE, help="current best Git revision")
    parser.add_argument("--repeat", type=int, default=1, help="independent replicate index")
    parser.add_argument("--case", action="append", help="run only this case in the stage (repeatable)")
    parser.add_argument("--hypothesis", default="")
    args = parser.parse_args()
    cases = ROUND2_CASES if args.round == 2 else CASES
    state = STATE / "round2" if args.round == 2 else STATE
    if args.stage not in cases:
        parser.error(f"{args.stage} is not a stage in round {args.round}")
    names = args.case or cases[args.stage]
    if args.repeat < 1 or not set(names) <= set(cases[args.stage]) or len(set(names)) != len(names):
        parser.error("use unique cases from the selected stage and a positive replicate index")
    state.mkdir(parents=True, exist_ok=True)
    with (STATE / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if contest_pair.SECONDS != 120:
            parser.error("the external CLI deadline must be 120 seconds")
        pin(state / "environment.json", environment(cases))
        snapshot(BASE, state)
        before, after = snapshot(args.against, state), snapshot(args.candidate, state)
        if args.stage in {"final", "regression"}:
            if before != BASE:
                parser.error("the final and regression comparisons use the original baseline")
            if args.stage == "regression":
                require_dev_win(after, state)
            else:
                freeze_finalist(after, state, require_regression=args.round == 2)
        log(state, "comparison", stage=args.stage, repeat=args.repeat, before=before, after=after,
            cases=names, hypothesis=args.hypothesis, command=shlex.join([sys.executable, *sys.argv]))
        archive_names = [n for n in names if n != "stress_19000"]
        with ZipFile(DATA) as archive:
            inputs = contest_pair.inputs(archive, archive_names) if archive_names else {}
        inputs["stress_19000"] = STRESS
        pairs = []
        for name in names:
            index = cases[args.stage].index(name)
            order = [before, after] if (index + args.repeat) % 2 else [after, before]
            measured = {}
            for commit in dict.fromkeys(order):
                row = trial(args.stage, args.repeat, commit, name, inputs[name],
                            6 if args.stage == "screen" else 120, state)
                measured[commit] = row
                print(name, commit[:8], json.dumps(row), flush=True)
            pairs.append((measured[before], measured[after]))
        summary = compare(pairs)
        log(state, "summary", stage=args.stage, repeat=args.repeat, before=before, after=after,
            cases=names, **summary)
        print(json.dumps(summary))


if __name__ == "__main__":
    main()
