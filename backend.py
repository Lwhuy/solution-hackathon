"""One-bin PackingSolver search and conversion to contest placements."""

import json
import math
import sys


def pack(instance: dict, sets: int, seconds: float, rotations: str) -> dict | None:
    if sets <= 0 or seconds <= 0:
        return None

    from packingsolver import irregular

    allowed = {
        "cardinal": [(angle, angle, False) for angle in (0, 90, 180, 270)],
        "continuous": [(0, 360, False)],
    }[rotations]
    builder = irregular.InstanceBuilder()
    builder.set_objective(irregular.Objective.Feasibility)
    builder.set_item_item_minimum_spacing(1.0)
    builder.add_bin_type(irregular.build_rectangle(0, instance["L"], 0, instance["W"]))
    pieces = instance["pieces"]
    local_vertices = []
    for piece in pieces:
        if "vertices" in piece:
            # Shape preprocessing loses precision with far-away input origins.
            x0, y0 = piece["vertices"][0]
            vertices = [(x - x0, y - y0) for x, y in piece["vertices"]]
            shape = irregular.build_shape(vertices)
        else:
            vertices = None
            shape = irregular.build_circle(piece["radius"])
        local_vertices.append(vertices)
        builder.add_item_type(shape, copies=sets * piece["quantity"], allowed_rotations=allowed if vertices else None)

    params = irregular.OptimizeParameters()
    params.verbosity_level = 0
    params.time_limit = seconds
    output = irregular.optimize(builder.build(), params)
    solution = output.solution
    if solution.number_of_bins() != 1:
        return None

    items_by_type = [[] for _ in pieces]
    for item in solution.bin(0).items:
        if item.mirror:
            return None
        items_by_type[item.item_type_id].append(item)
    complete_sets = min(len(items) // piece["quantity"] for piece, items in zip(pieces, items_by_type))
    if complete_sets == 0:
        return None

    placements = []
    for piece, vertices, items in zip(pieces, local_vertices, items_by_type):
        quantity = piece["quantity"]
        for index, item in enumerate(items[: complete_sets * quantity]):
            x, y = item.bl_corner.x, item.bl_corner.y
            placement = {"set_id": index // quantity + 1, "piece_id": piece["id"]}
            if vertices is not None:
                angle = math.radians(item.angle)
                c, s = math.cos(angle), math.sin(angle)
                # Reapply the solver's rigid transform to the original vertices in their input order.
                placement["vertices"] = [[x + c * u - s * v, y + s * u + c * v] for u, v in vertices]
            else:
                placement["center"] = [x, y]
            placements.append(placement)
    return {"placements": placements}


if __name__ == "__main__":
    request = json.load(sys.stdin)
    layout = pack(**request)
    result = None
    if layout is not None:
        from validate import validate

        try:
            count = validate(request["instance"], layout)
        except ValueError as error:
            print(f"PackingSolver candidate rejected: {error}", file=sys.stderr)
        else:
            result = {"sets": count, "layout": layout}
    json.dump(result, sys.stdout, allow_nan=False, separators=(",", ":"))
