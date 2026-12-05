import argparse
import json
import math
from collections import Counter, defaultdict

from shapely import Point, Polygon, STRtree, box


EPSILON = 1e-6
GAP = 1.0


def _point(value, length, width):
    if (not isinstance(value, list) or len(value) != 2
            or any(type(coordinate) not in (int, float) for coordinate in value)):
        raise ValueError("expected a two-number coordinate")
    x, y = value
    # Submitted coordinates can differ from an in-bounds reconstruction by one more epsilon.
    padding = 3 * EPSILON
    if not (-padding <= x <= length + padding and -padding <= y <= width + padding):
        raise ValueError("non-finite or out-of-fabric coordinate")
    return complex(x, y)


def _mean(points):
    return complex(math.fsum(point.real for point in points),
                   math.fsum(point.imag for point in points)) / len(points)


def _center_original(vertices):
    origin = complex(*vertices[0])
    points = [complex(*vertex) - origin for vertex in vertices]
    center = _mean(points)
    return [point - center for point in points]


def _fit_polygon(original, submitted, length, width):
    if not isinstance(submitted, list) or len(submitted) != len(original):
        raise ValueError("wrong number of vertices")
    submitted = [_point(vertex, length, width) for vertex in submitted]
    center = _mean(submitted)
    products = [source.conjugate() * (target - center)
                for source, target in zip(original, submitted)]
    angle = math.atan2(math.fsum(value.imag for value in products),
                       math.fsum(value.real for value in products))
    rotation = complex(math.cos(angle), math.sin(angle))
    fitted = [source * rotation + center for source in original]
    if any(abs(target - fit) > EPSILON for target, fit in zip(submitted, fitted)):
        raise ValueError("vertices do not match a rigid rotation and translation")
    return Polygon([(point.real, point.imag) for point in fitted])


def validate(instance: dict, output: dict) -> int:
    """Return the number of complete sets in a valid layout, or raise ValueError."""
    if not isinstance(output, dict) or not isinstance(output.get("placements"), list):
        raise ValueError("expected an object with a placements list")
    length, width = instance["L"], instance["W"]
    pieces = {piece["id"]: piece for piece in instance["pieces"]}
    required = Counter({piece_id: piece["quantity"] for piece_id, piece in pieces.items()})
    originals = {piece_id: _center_original(piece["vertices"])
                 for piece_id, piece in pieces.items() if "vertices" in piece}
    counts = defaultdict(Counter)
    shapes = []
    extents = []

    for index, placement in enumerate(output["placements"], start=1):
        if not isinstance(placement, dict) or type(placement.get("set_id")) is not int:
            raise ValueError(f"placement {index} needs an integer set_id")
        piece_id = placement.get("piece_id")
        if not isinstance(piece_id, str) or piece_id not in pieces:
            raise ValueError(f"placement {index} has an unknown piece_id")

        radius = pieces[piece_id].get("radius", 0)
        try:
            if radius:
                if "vertices" in placement:
                    raise ValueError("a circle only takes a center")
                center = _point(placement.get("center"), length, width)
                geometry = Point(center.real, center.imag)
            else:
                if "center" in placement:
                    raise ValueError("a polygon only takes vertices")
                geometry = _fit_polygon(originals[piece_id], placement.get("vertices"), length, width)
        except ValueError as error:
            raise ValueError(f"placement {index}: {error}") from error

        x0, y0, x1, y1 = geometry.bounds
        extent = x0 - radius, y0 - radius, x1 + radius, y1 + radius
        x0, y0, x1, y1 = extent
        if x0 < -EPSILON or y0 < -EPSILON or x1 > length + EPSILON or y1 > width + EPSILON:
            raise ValueError(f"placement {index} does not fit on the fabric")
        shapes.append((geometry, radius))
        extents.append(extent)
        counts[placement["set_id"]][piece_id] += 1

    for set_id, count in counts.items():
        if count != required:
            raise ValueError(f"set {set_id} does not have the required quantities")

    tree = STRtree([box(*extent) for extent in extents])
    for index, (x0, y0, x1, y1) in enumerate(extents):
        geometry, radius = shapes[index]
        nearby = tree.query(box(x0 - GAP, y0 - GAP, x1 + GAP, y1 + GAP))
        for other_index in nearby:
            if other_index <= index:
                continue
            other, other_radius = shapes[other_index]
            if geometry.distance(other) < GAP - EPSILON + radius + other_radius:
                raise ValueError(f"placements {index + 1} and {other_index + 1} violate cutter clearance")

    return len(counts)


def main():
    parser = argparse.ArgumentParser(description="Validate a fabric layout from JSON files.")
    parser.add_argument("instance", type=argparse.FileType("r", encoding="utf-8-sig"))
    parser.add_argument("output", type=argparse.FileType("r", encoding="utf-8-sig"))
    args = parser.parse_args()
    try:
        count = validate(json.load(args.instance), json.load(args.output))
    except (OSError, ValueError) as error:
        parser.exit(1, f"Invalid: {error}\n")
    print(f"Valid: {count} complete sets")


if __name__ == "__main__":
    main()
