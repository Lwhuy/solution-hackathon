import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from validate import validate


STRATEGIES = ("balanced", "cardinal", "continuous")
DEFAULT_STRATEGY = "balanced"
ENGINE = Path(__file__).with_name("backend.py")


def set_area(instance):
    area = 0.0
    for piece in instance["pieces"]:
        if "radius" in piece:
            shape_area = math.pi * piece["radius"] ** 2
        else:
            vertices = piece["vertices"]
            x0, y0 = vertices[0]
            offsets = [(x - x0, y - y0) for x, y in vertices]
            shape_area = abs(math.fsum(
                x1 * y2 - x2 * y1
                for (x1, y1), (x2, y2) in zip(offsets, offsets[1:] + offsets[:1])
            )) / 2
        area += shape_area * piece["quantity"]
    return area


def shelf_layout(instance, target, deadline):
    length, width = instance["L"], instance["W"]
    shapes = []
    for piece in instance["pieces"]:
        if "radius" in piece:
            radius = piece["radius"]
            w = h = 2 * radius
            key, points = "center", [(radius, radius)]
        else:
            options = []
            vertices = piece["vertices"]
            for rotated in (vertices, [(-y, x) for x, y in vertices]):
                left, bottom = map(min, zip(*rotated))
                right, top = map(max, zip(*rotated))
                if right - left <= length and top - bottom <= width:
                    options.append((top - bottom, right - left, left, bottom, rotated))
            if not options:
                return None
            h, w, left, bottom, rotated = min(options, key=lambda option: option[:2])
            key = "vertices"
            points = [(x - left, y - bottom) for x, y in rotated]
        if w > length or h > width:
            return None
        shapes.append((h, w, piece["id"], piece["quantity"], key, points))
    shapes.sort(key=lambda shape: shape[:2], reverse=True)

    placements = []
    x = y = row_height = 0
    for h, w, piece_id, quantity, key, points in shapes:
        for copy in range(target * quantity):
            if perf_counter() >= deadline:
                return None
            if x + w > length:
                x, y, row_height = 0, y + row_height + 1, 0
            if y + h > width:
                return None
            placed = [[x + px, y + py] for px, py in points]
            placements.append({
                "set_id": copy // quantity + 1,
                "piece_id": piece_id,
                key: placed[0] if key == "center" else placed,
            })
            x += w + 1
            row_height = max(row_height, h)
    return {"placements": placements}


def try_engine(instance, target, budget, rotations):
    deadline = perf_counter() + budget
    try:
        with TemporaryDirectory(prefix="nesting-") as folder:
            checkpoint = Path(folder) / "best.json"
            request = json.dumps({
                "instance": instance,
                "sets": target,
                "seconds": max(0.01, budget - min(0.8, max(0.15, budget * 0.20))),
                "rotations": rotations,
                "checkpoint_path": str(checkpoint),
            })
            try:
                subprocess.run(
                    [sys.executable, str(ENGINE)], input=request, text=True,
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True,
                    timeout=max(0, deadline - perf_counter()),
                )
            except subprocess.TimeoutExpired:
                pass  # The worker may already have published a validated layout.
            except subprocess.CalledProcessError as error:
                lines = (error.stderr or "").strip().splitlines()
                print(f"PackingSolver attempt failed: {lines[-1] if lines else error}", file=sys.stderr)

            if not checkpoint.exists():
                return None
            response = json.loads(checkpoint.read_bytes())
            if (not isinstance(response, dict)
                    or type(response.get("sets")) is not int or not 0 < response["sets"] <= target
                    or not isinstance(response.get("layout"), dict)
                    or not isinstance(response["layout"].get("placements"), list)):
                raise ValueError("malformed PackingSolver checkpoint")
            return response
    except (OSError, ValueError) as error:
        print(f"PackingSolver attempt failed: {error}", file=sys.stderr)
        return None


def solve(instance: dict, time_limit: float = 120, strategy: str = DEFAULT_STRATEGY) -> dict:
    if not math.isfinite(time_limit) or not 0 < time_limit <= 120:
        raise ValueError("time limit must be greater than 0 and at most 120 seconds")
    if strategy not in STRATEGIES:
        raise ValueError(f"unrecognized strategy: {strategy}")
    start = perf_counter()
    deadline = start + time_limit * 0.90
    length, width = instance["L"], instance["W"]
    if any(2 * piece.get("radius", 0) > min(length, width) for piece in instance["pieces"]):
        return {"placements": []}
    # Use the checker's containment tolerance when deriving the area upper bound.
    upper = math.floor((length + 2e-6) * (width + 2e-6) / set_area(instance))
    # A disk centered on any point of each piece is disjoint from the disks of other pieces.
    # This keeps the bound finite in practice even for nearly zero-area polygons.
    radius = (1 - 1e-6) / 2
    expanded_area = (length + 2e-6 + 2 * radius) * (width + 2e-6 + 2 * radius)
    pieces_per_set = sum(piece["quantity"] for piece in instance["pieces"])
    upper = min(upper, math.floor(expanded_area / (math.pi * radius**2 * pieces_per_set)))
    best, best_count = {"placements": []}, 0

    # Keep a cheap feasible incumbent before starting the native search.
    shelf_deadline = start + min(0.5, time_limit * 0.15)
    ceiling = upper
    while best_count < ceiling and perf_counter() < shelf_deadline:
        target = min((best_count + ceiling + 1) // 2, max(64, 2 * best_count + 1))
        layout = shelf_layout(instance, target, shelf_deadline)
        if layout is None:
            ceiling = target - 1
        else:
            best, best_count = layout, target
    try:
        validate(instance, best)
    except ValueError:
        best, best_count = {"placements": []}, 0

    def consider(target, budget, rotations):
        nonlocal best, best_count
        candidate = try_engine(instance, target, budget, rotations)
        if candidate is not None and candidate["sets"] > best_count:
            best, best_count = candidate["layout"], candidate["sets"]

    probe_rotations = "cardinal" if strategy == "balanced" else strategy
    retry_rotations = "continuous" if strategy == "balanced" else strategy
    first_probe = True
    ceiling = upper
    while best_count < ceiling:
        remaining = deadline - perf_counter()
        budget = min(8.0, remaining * 0.70)
        if budget < 0.55:
            break
        target = min((best_count + ceiling + 1) // 2, max(64, 2 * best_count + 1))
        if first_probe and budget < 8.0:
            # Leave short runs a better chance to finish their first native layout.
            target = min(target, max(best_count + 1, int(upper * 0.75)))
        consider(target, budget, probe_rotations)
        if best_count < target:
            ceiling = target - 1
        if first_probe and best_count < upper:
            first_probe = False
            # Try one more complete set while there is still time for wider probes.
            retry_budget = min(12.0, (deadline - perf_counter()) * 0.50)
            if retry_budget >= 0.55:
                consider(best_count + 1, retry_budget, retry_rotations)

    remaining = deadline - perf_counter()
    if (strategy == "balanced" and best_count < upper and remaining >= 14
            and any("vertices" in piece for piece in instance["pieces"])):
        consider(best_count + 1, min(24.0, remaining * 0.5), "paired")

    # A short failed probe only informs scheduling. Give the next count a longer trial.
    while best_count < upper:
        remaining = deadline - perf_counter()
        if remaining < 0.55:
            break
        before = best_count
        consider(best_count + 1, remaining, retry_rotations)
        if best_count == before:
            break
    return best


def main():
    parser = argparse.ArgumentParser(description="Nest complete garment sets on one sheet.")
    parser.add_argument("input", nargs="?", type=Path, help="input JSON path (default: stdin)")
    parser.add_argument("-o", "--output", type=Path, help="output JSON path (default: stdout)")
    parser.add_argument("--seconds", type=float, default=120, help="per-case time limit, at most 120")
    parser.add_argument("--strategy", choices=STRATEGIES, default=DEFAULT_STRATEGY)
    args = parser.parse_args()
    if args.input and args.output and args.input.resolve() == args.output.resolve():
        parser.error("input and output paths must differ")
    try:
        raw = args.input.read_bytes() if args.input else sys.stdin.buffer.read()
        instance = json.loads(raw.decode("utf-8-sig"))
        output = solve(instance, args.seconds, args.strategy)
        encoded = json.dumps(output, allow_nan=False, separators=(",", ":")) + "\n"
        if args.output:
            args.output.write_text(encoded, encoding="utf-8")
        else:
            sys.stdout.write(encoded)
    except (OSError, KeyError, ValueError, TypeError, RuntimeError) as error:
        parser.exit(1, f"solve: {error}\n")


if __name__ == "__main__":
    main()
