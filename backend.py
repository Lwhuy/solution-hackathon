"""One-bin PackingSolver search and conversion to contest placements."""

import json
import math
import os
import sys
from threading import Lock


def pack(instance: dict, sets: int, seconds: float, rotations: str, checkpoint_path=None) -> dict | None:
    if sets <= 0 or seconds <= 0:
        return None

    from packingsolver import irregular

    allowed = {
        "cardinal": [(angle, angle, False) for angle in (0, 90, 180, 270)],
        "continuous": [(0, 360, False)],
    }["cardinal" if rotations == "paired" else rotations]
    builder = irregular.InstanceBuilder()
    builder.set_objective(irregular.Objective.Feasibility)
    builder.set_item_item_minimum_spacing(1.0)
    builder.add_bin_type(irregular.build_rectangle(0, instance["L"], 0, instance["W"]))
    pieces = instance["pieces"]
    groups = []
    paired_any = False
    for piece_index, piece in enumerate(pieces):
        copies = sets * piece["quantity"]
        if "vertices" in piece:
            # Shape preprocessing loses precision with far-away input origins.
            x0, y0 = piece["vertices"][0]
            vertices = [(x - x0, y - y0) for x, y in piece["vertices"]]
            if rotations == "paired" and copies >= 2:
                from pairing import compact_pair

                pair = compact_pair(vertices)
                if pair:
                    shapes = [irregular.ItemShape(irregular.ShapeWithHoles(irregular.build_shape(v)))
                              for v in pair]
                    builder.add_item_type(shapes, copies=copies // 2, allowed_rotations=allowed)
                    groups.append((piece_index, pair))
                    paired_any = True
                    copies %= 2
                    if not copies:
                        continue
            shape = irregular.build_shape(vertices)
        else:
            vertices = None
            shape = irregular.build_circle(piece["radius"])
        groups.append((piece_index, [vertices]))
        builder.add_item_type(shape, copies=copies, allowed_rotations=allowed if vertices else None)
    if rotations == "paired" and not paired_any:
        return None

    params = irregular.OptimizeParameters()
    params.verbosity_level = 0
    params.time_limit = seconds
    if checkpoint_path is None:
        output = irregular.optimize(builder.build(), params)
        return _layout(output.solution, pieces, groups)

    best = None
    lock = Lock()

    def checkpoint(output):
        nonlocal best
        # Native search threads can report simultaneously, including while validation releases the GIL.
        with lock:
            layout = _layout(output.solution, pieces, groups, best["sets"] if best else 0)
            result = _validated(instance, layout)
            if result is None:
                return
            pending = f"{checkpoint_path}.tmp"
            with open(pending, "w", encoding="utf-8") as stream:
                stream.write(json.dumps(result, allow_nan=False, separators=(",", ":")))
            os.replace(pending, checkpoint_path)
            best = result

    params.new_solution_callback = checkpoint
    output = irregular.optimize(builder.build(), params)
    checkpoint(output)
    return best["layout"] if best else None


def _layout(solution, pieces, groups, best_count=0):
    if solution.number_of_bins() != 1:
        return None
    counts = [0] * len(pieces)
    for native_type, (piece_index, members) in enumerate(groups):
        counts[piece_index] += solution.item_copies(native_type) * len(members)
    complete_sets = min(n // piece["quantity"] for n, piece in zip(counts, pieces))
    if complete_sets <= best_count:
        return None

    items_by_type = [[] for _ in pieces]
    for item in solution.bin(0).items:
        if item.mirror:
            return None
        piece_index, members = groups[item.item_type_id]
        items_by_type[piece_index].extend((item, vertices) for vertices in members)
    placements = []
    for piece, items in zip(pieces, items_by_type):
        quantity = piece["quantity"]
        for index, (item, vertices) in enumerate(items[: complete_sets * quantity]):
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


def _validated(instance, layout):
    if layout is None:
        return None
    from validate import validate

    try:
        count = validate(instance, layout)
    except ValueError as error:
        print(f"PackingSolver candidate rejected: {error}", file=sys.stderr)
        return None
    return {"sets": count, "layout": layout}


if __name__ == "__main__":
    request = json.load(sys.stdin)
    layout = pack(**request)
    result = _validated(request["instance"], layout) if request.get("checkpoint_path") is None else None
    json.dump(result, sys.stdout, allow_nan=False, separators=(",", ":"))
