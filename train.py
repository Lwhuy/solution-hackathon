"""Compare geometry-based strategies on the public practice cases, offline."""

import argparse
import json
import math
import re
from hashlib import file_digest, sha256
from pathlib import Path, PurePosixPath
from time import perf_counter
from zipfile import BadZipFile, ZipFile

from solve import STRATEGIES, set_area

SPLIT_SEED = "ITHackathon-public-split-v1/"
CONTEST_SECONDS = 120


def _evaluate(archive, members, strategies, solve, validate, seconds):
    cases = {strategy: [] for strategy in strategies}
    for member in members:
        instance = json.loads(archive.read(str(member)))
        fabric_area = instance["L"] * instance["W"]
        area = set_area(instance)
        for strategy in strategies:
            started = perf_counter()
            result = solve(instance, time_limit=seconds, strategy=strategy)
            elapsed = perf_counter() - started
            trial = {"case": member.name, "solve_seconds": elapsed}
            try:
                if elapsed > CONTEST_SECONDS:
                    raise ValueError("Contest time limit exceeded")
                sets = validate(instance, result)
                trial["valid"] = True
            except ValueError as error:
                sets = 0
                trial.update(valid=False, error=str(error))
            trial.update(sets=sets, waste_mm2=fabric_area - sets * area)
            cases[strategy].append(trial)

    scores = {}
    for strategy, trials in cases.items():
        scores[strategy] = {
            "total_waste_mm2": math.fsum(row["waste_mm2"] for row in trials),
            "total_solve_seconds": math.fsum(row["solve_seconds"] for row in trials),
            "total_sets": sum(row["sets"] for row in trials),
            "valid_cases": sum(row["valid"] for row in trials),
            "cases": trials,
        }
    return scores


def benchmark(archive, solve, validate, *, train_count, holdout_count, seconds):
    if not 0 < seconds <= CONTEST_SECONDS:
        raise ValueError(
            f"seconds must be greater than zero and at most {CONTEST_SECONDS}"
        )
    members = [
        member
        for member in map(PurePosixPath, archive.namelist())
        if member.parent.name == "train"
        and re.fullmatch(r"set_[0-9]{6}\.json", member.name)
    ]
    if len({member.name for member in members}) != len(members):
        raise ValueError("Dataset ZIP contains duplicate case names")
    if len(members) < 2:
        raise ValueError(
            "Dataset ZIP must contain at least two train/set_NNNNNN.json cases"
        )

    # A fixed holdout pool keeps an input out of tuning even when sample sizes change.
    members.sort(
        key=lambda member: sha256((SPLIT_SEED + member.name).encode()).digest()
    )
    holdout_pool = max(1, len(members) // 5)
    train_pool = len(members) - holdout_pool
    if not 1 <= train_count <= train_pool or not 1 <= holdout_count <= holdout_pool:
        raise ValueError(
            f"Sample sizes must be 1–{train_pool} for training and 1–{holdout_pool} for holdout"
        )

    train = _evaluate(
        archive,
        members[holdout_pool : holdout_pool + train_count],
        STRATEGIES,
        solve,
        validate,
        seconds,
    )
    best_waste = min(score["total_waste_mm2"] for score in train.values())
    tied = (
        strategy
        for strategy, score in train.items()
        if score["total_waste_mm2"] - best_waste < 0.01
    )
    winner = min(tied, key=lambda strategy: train[strategy]["total_solve_seconds"])

    holdout_strategies = ("balanced",) if winner == "balanced" else ("balanced", winner)
    holdout = _evaluate(
        archive, members[:holdout_count], holdout_strategies, solve, validate, seconds
    )
    return {
        "split_seed": SPLIT_SEED,
        "train_pool_count": train_pool,
        "holdout_pool_count": holdout_pool,
        "search_seconds_per_case": seconds,
        "profile": "short_budget" if seconds < CONTEST_SECONDS else "contest_budget",
        "winner": winner,
        "train": train,
        "holdout": holdout,
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Short budgets compare early search behavior. Use --seconds 120 for a contest-budget run.",
    )
    default_archive = Path(__file__).with_name("data") / "official.zip"
    parser.add_argument(
        "archive",
        nargs="?",
        type=Path,
        default=default_archive,
        help="public dataset ZIP",
    )
    parser.add_argument(
        "--train-count",
        type=int,
        default=20,
        help="number of tuning cases (default: 20)",
    )
    parser.add_argument(
        "--holdout-count",
        type=int,
        default=10,
        help="number of holdout cases (default: 10)",
    )
    parser.add_argument(
        "--seconds", type=float, default=1, help="search budget per case (default: 1)"
    )
    parser.add_argument(
        "--output", type=Path, help="write report JSON to this path instead of stdout"
    )
    args = parser.parse_args()
    if args.output and args.output.resolve() == args.archive.resolve():
        parser.error("The report path must differ from the dataset ZIP path")

    from solve import solve
    from validate import validate

    try:
        with args.archive.open("rb") as dataset:
            dataset_sha256 = file_digest(dataset, "sha256").hexdigest()
            dataset.seek(0)
            with ZipFile(dataset) as archive:
                report = benchmark(
                    archive,
                    solve,
                    validate,
                    train_count=args.train_count,
                    holdout_count=args.holdout_count,
                    seconds=args.seconds,
                )
        report["dataset_sha256"] = dataset_sha256
        serialized = json.dumps(report, indent=2) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(serialized, encoding="utf-8")
        else:
            print(serialized, end="")
    except (BadZipFile, OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
