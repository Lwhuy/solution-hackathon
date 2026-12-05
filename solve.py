import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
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
            placed = [[round(x + px, 10), round(y + py, 10)] for px, py in points]
            placements.append({
                "set_id": copy // quantity + 1,
                "piece_id": piece_id,
                key: placed[0] if key == "center" else placed,
            })
            x += w + 1
            row_height = max(row_height, h)
    return {"placements": placements}


def try_engine(instance, target, budget, rotations):
    request = {
        "instance": instance,
        "sets": target,
        "seconds": max(0.01, budget - min(0.8, max(0.15, budget * 0.20))),
        "rotations": rotations,
    }
    try:
        result = subprocess.run(
            [sys.executable, str(ENGINE)],
            input=json.dumps(request),
            capture_output=True,
            text=True,
            timeout=budget,
            check=True,
        )
        response = json.loads(result.stdout)
        if response is not None and (
            not isinstance(response, dict)
            or type(response.get("sets")) is not int
            or not isinstance(response.get("layout"), dict)
        ):
            raise ValueError("malformed PackingSolver response")
        return response
    except subprocess.TimeoutExpired:
        return None
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        diagnostic = getattr(error, "stderr", None)
        message = diagnostic.strip().splitlines()[-1] if diagnostic and diagnostic.strip() else error
        print(f"PackingSolver attempt failed: {message}", file=sys.stderr)
        return None


def solve(instance: dict, time_limit: float = 120, strategy: str = DEFAULT_STRATEGY) -> dict:
    if not math.isfinite(time_limit) or not 0 < time_limit <= 120:
        raise ValueError("time limit must be greater than 0 and at most 120 seconds")
    if strategy not in STRATEGIES:
        raise ValueError(f"unrecognized strategy: {strategy}")
    start = perf_counter()
    deadline = start + time_limit - min(0.8, time_limit * 0.12)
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

    ceiling = upper
    while best_count < ceiling:
        remaining = deadline - perf_counter()
        if remaining < 0.55:
            break
        target = min((best_count + ceiling + 1) // 2, max(64, 2 * best_count + 1))
        rotations = "cardinal" if strategy == "balanced" else strategy
        budget = min(8.0, remaining * 0.70)
        consider(target, budget, rotations)
        if best_count < target:
            ceiling = target - 1

    # A short failed probe only informs scheduling. Give the next count a longer trial.
    while best_count < upper:
        remaining = deadline - perf_counter()
        if remaining < 0.55:
            break
        before = best_count
        rotations = "continuous" if strategy == "balanced" else strategy
        consider(best_count + 1, remaining, rotations)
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
        instance = json.loads(args.input.read_text(encoding="utf-8") if args.input else sys.stdin.read())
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
