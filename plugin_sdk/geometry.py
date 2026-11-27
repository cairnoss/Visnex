"""Normalized [0..1] 2D geometry helpers for ROIs and virtual line crossing."""

from __future__ import annotations

from typing import Optional, Sequence

Point = tuple[float, float]


def point_in_polygon(point: Point, polygon: Sequence[Point]) -> bool:
    """Ray-casting point-in-polygon check on normalized [0..1] coordinates."""
    if len(polygon) < 3:
        return False
    px, py = point
    inside = False
    n = len(polygon)
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        intersects = ((yi > py) != (yj > py)) and (
            px < (xj - xi) * (py - yi) / ((yj - yi) if abs(yj - yi) > 1e-12 else 1e-12) + xi
        )
        if intersects:
            inside = not inside
        j = i
    return inside


def rect_to_polygon(x: float, y: float, w: float, h: float) -> list[Point]:
    """Convert normalized (x, y, width, height) rectangle to 4-vertex polygon."""
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def _orientation(a: Point, b: Point, c: Point) -> float:
    """Signed 2D cross product (b - a) x (c - a)."""
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a: Point, b: Point, c: Point) -> bool:
    return (
        min(a[0], b[0]) - 1e-9 <= c[0] <= max(a[0], b[0]) + 1e-9
        and min(a[1], b[1]) - 1e-9 <= c[1] <= max(a[1], b[1]) + 1e-9
    )


def segments_intersect(p1: Point, p2: Point, q1: Point, q2: Point) -> bool:
    """Return True if segment p1->p2 intersects segment q1->q2."""
    o1 = _orientation(p1, p2, q1)
    o2 = _orientation(p1, p2, q2)
    o3 = _orientation(q1, q2, p1)
    o4 = _orientation(q1, q2, p2)

    if (o1 > 0 and o2 < 0 or o1 < 0 and o2 > 0) and (o3 > 0 and o4 < 0 or o3 < 0 and o4 > 0):
        return True
    if abs(o1) < 1e-9 and _on_segment(p1, p2, q1):
        return True
    if abs(o2) < 1e-9 and _on_segment(p1, p2, q2):
        return True
    if abs(o3) < 1e-9 and _on_segment(q1, q2, p1):
        return True
    if abs(o4) < 1e-9 and _on_segment(q1, q2, p2):
        return True
    return False


def line_crossing_direction(
    prev_point: Point,
    curr_point: Point,
    line_start: Point,
    line_end: Point,
) -> Optional[int]:
    """Determine if movement prev_point -> curr_point crossed line_start -> line_end.

    Returns:
        +1 if crossed from negative side to positive side of directed line,
        -1 if crossed from positive side to negative side,
        None if no crossing occurred.
    """
    if prev_point == curr_point:
        return None
    if not segments_intersect(prev_point, curr_point, line_start, line_end):
        return None
    o_prev = _orientation(line_start, line_end, prev_point)
    o_curr = _orientation(line_start, line_end, curr_point)
    if o_prev <= 0 and o_curr > 0:
        return 1
    if o_prev >= 0 and o_curr < 0:
        return -1
    return None
