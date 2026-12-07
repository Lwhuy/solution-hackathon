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
STRESS = b'{"L":237,"W":124,"pieces":[{"id":"dot","quantity":40,"radius":0.125}]}'
DEPS = {"numpy": "2.5.5", "packingsolver": "0.1.1405", "shapely": "2.1.2"}


def log(event, **fields):
    with (STATE / "runs.jsonl").open("a", encoding="utf-8") as out:
        print(json.dumps(dict(event=event, timestamp=time.time(), **fields)), file=out)


def environment():
    packages = {name: importlib.metadata.version(name) for name in DEPS}
    if packages != DEPS or platform.python_version() != "3.13.16":
        raise ValueError(f"requires Python 3.13.16 and {DEPS}")
    digest = hashlib.sha256(DATA.read_bytes()).hexdigest()
    if digest != DATA_SHA:
        raise ValueError(f"unexpected dataset digest {digest}")
    return dict(python=sys.executable, version=sys.version, host=platform.node(),
                platform=platform.platform(), dataset=digest, baseline=BASE, cases=CASES,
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


def snapshot(ref):
    commit = git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
    folder = STATE / "sources" / commit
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


def trial(stage, repeat, commit, name, data, seconds):
    folder = STATE / "runs" / stage / str(repeat) / commit / name
    row = saved(folder, data)
    if row is not None:
        return row
    attempt = folder / f"attempt-{time.time_ns()}"
    source = STATE / "sources" / commit
    command = [sys.executable, str(source / "solve.py"), str(attempt / "input.json"),
               "--output", str(attempt / "layout.json"), "--seconds", str(seconds)]
    info = dict(stage=stage, repeat=repeat, commit=commit, case=name, directory=str(attempt),
                command=shlex.join(command))
    log("launch", **info)
    samples = []
    stop = threading.Event()
    thread = threading.Thread(target=sample_rss, args=(stop, samples), daemon=True)
    thread.start()
    try:
        row = contest_pair.run(source, STATE / "sources" / BASE, attempt, name, data, seconds)
    except BaseException as error:
        log("interrupted", **info, error=repr(error))
        raise
    finally:
        stop.set()
        thread.join()
    row["peak_sampled_group_rss_kib"] = max(samples, default=None)
    pin(attempt / "measured.json", row)
    log("measured", **info, result=row)
    return row


def compare(pairs):
    old, new = zip(*pairs)
    return {
        "all_valid": all(r["valid"] for r in (*old, *new)),
        "counts_retained": all(b["sets"] >= a["sets"] for a, b in pairs),
        "waste_reduction_mm2": math.fsum(a["waste_mm2"] - b["waste_mm2"] for a, b in pairs),
        "wall_reduction_s": math.fsum(a["wall_seconds"] - b["wall_seconds"] for a, b in pairs),
    }


def freeze_finalist(commit):
    summaries = []
    for replicate in (1, 2):
        pairs = []
        for name in CASES["dev"]:
            folder = STATE / "runs/dev" / str(replicate)
            rows = []
            for version in (BASE, commit):
                paths = list((folder / version / name).glob("attempt-*/measured.json"))
                if len(paths) == 1:
                    rows.append(json.loads(paths[0].read_bytes()))
            if len(rows) == 2:
                pairs.append(rows)
        if len(pairs) == len(CASES["dev"]):
            summaries.append(compare(pairs))
    if any(not s["all_valid"] or not s["counts_retained"] for s in summaries):
        raise ValueError("development comparison contains a failed or regressed case")
    quality_win = any(s["waste_reduction_mm2"] > 0 for s in summaries)
    speed_wins = [s for s in summaries if s["waste_reduction_mm2"] == 0 and s["wall_reduction_s"] > 0]
    if not quality_win and len(speed_wins) < 2:
        raise ValueError("final requires a full dev waste win or two tied-waste dev speed wins")
    pin(STATE / "finalist.json", {"commit": commit, "baseline": BASE})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=CASES)
    parser.add_argument("candidate", help="committed candidate Git revision")
    parser.add_argument("--against", default=BASE, help="current best Git revision")
    parser.add_argument("--repeat", type=int, default=1, help="independent replicate index")
    parser.add_argument("--case", action="append", help="run only this case in the stage (repeatable)")
    parser.add_argument("--hypothesis", default="")
    args = parser.parse_args()
    names = args.case or CASES[args.stage]
    if args.repeat < 1 or not set(names) <= set(CASES[args.stage]) or len(set(names)) != len(names):
        parser.error("use unique cases from the selected stage and a positive replicate index")
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        pin(STATE / "environment.json", environment())
        reference = STATE / "sources" / snapshot(BASE)
        if Path(contest_pair.__file__).read_bytes() != (reference / "benchmarks/contest_pair.py").read_bytes():
            parser.error("contest_pair.py differs from the frozen baseline runner")
        before, after = snapshot(args.against), snapshot(args.candidate)
        if args.stage == "final":
            if before != BASE:
                parser.error("the sealed comparison uses the original baseline")
            freeze_finalist(after)
        log("comparison", stage=args.stage, repeat=args.repeat, before=before, after=after,
            cases=names, hypothesis=args.hypothesis, command=shlex.join([sys.executable, *sys.argv]))
        archive_names = [n for n in names if n != "stress_19000"]
        with ZipFile(DATA) as archive:
            inputs = contest_pair.inputs(archive, archive_names) if archive_names else {}
        inputs["stress_19000"] = STRESS
        pairs = []
        for name in names:
            index = CASES[args.stage].index(name)
            order = [before, after] if (index + args.repeat) % 2 else [after, before]
            measured = {}
            for commit in dict.fromkeys(order):
                row = trial(args.stage, args.repeat, commit, name, inputs[name],
                            6 if args.stage == "screen" else 120)
                measured[commit] = row
                print(name, commit[:8], json.dumps(row), flush=True)
            pairs.append((measured[before], measured[after]))
        summary = compare(pairs)
        log("summary", stage=args.stage, repeat=args.repeat, before=before, after=after,
            cases=names, **summary)
        print(json.dumps(summary))


if __name__ == "__main__":
    main()
