"""Build a compact rigid pair while retaining both original polygon outlines."""

import math

import numpy as np
import shapely


def compact_pair(vertices):
    source = np.asarray(vertices, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        rectangle = shapely.oriented_envelope(shapely.Polygon(source))
    if rectangle.geom_type != "Polygon":
        return None
    corners = list(rectangle.exterior.coords)
    dx, dy = np.subtract(corners[1], corners[0])
    align = -math.atan2(dy, dx)
    # Fixing the relative pose costs flexibility. Require 6% less box area.
    best_area = 0.94 * 2 * rectangle.area
    best = None
    for angle in (0, math.pi / 2, align, align + math.pi / 2):
        c, s = math.cos(angle), math.sin(angle)
        first = source @ np.array([[c, s], [-s, c]])
        first -= first.min(axis=0)
        width, height = first.max(axis=0)
        polygon = shapely.Polygon(first)
        opposite = [width, height] - first
        offsets = np.linspace(-height, height, 25)
        for sign in (1, -1):
            low = np.zeros_like(offsets)
            high = np.full_like(offsets, width + 1.00002)
            for _ in range(16):
                middle = (low + high) / 2
                shifts = np.column_stack((sign * middle, offsets))
                moving = shapely.polygons(opposite + shifts[:, None, :])
                fits = shapely.distance(polygon, moving) >= 1.00001
                high = np.where(fits, middle, high)
                low = np.where(fits, low, middle)
            areas = (width + high) * (height + np.abs(offsets))
            index = int(areas.argmin())
            if areas[index] < best_area:
                second = opposite + [sign * high[index], offsets[index]]
                if polygon.distance(shapely.Polygon(second)) >= 1.000005:
                    origin = np.minimum(first.min(axis=0), second.min(axis=0))
                    best = [(first - origin).tolist(), (second - origin).tolist()]
                    best_area = areas[index]
    return best
