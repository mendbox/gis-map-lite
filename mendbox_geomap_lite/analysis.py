# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure-Python geometry for the analysis tools: Voronoi cells from Delaunay neighbours, colour ramps for slope, aspect, height."""
import math


def _clip(poly, a, b, c):
    """Keep the part of the polygon where a*x + b*y <= c (Sutherland-Hodgman, one half-plane)."""
    out = []
    n = len(poly)
    for i in range(n):
        p, q = poly[i], poly[(i + 1) % n]
        fp, fq = a * p[0] + b * p[1] - c, a * q[0] + b * q[1] - c
        if fp <= 0:
            out.append(p)
        if (fp < 0 < fq) or (fq < 0 < fp):
            t = fp / (fp - fq)
            out.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
    return out


def voronoi_cells(sites, neighbours, bbox):
    """sites: [(x, y)]. neighbours: {i: set of j} (the Delaunay graph). bbox: (xmin, ymin, xmax, ymax) the cells are cut to.
    Every cell starts as the box and is cut by the bisector with each neighbour. Returns [polygon or None per site]."""
    x0, y0, x1, y1 = bbox
    out = []
    for i, (px, py) in enumerate(sites):
        poly = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        for j in neighbours.get(i, ()):
            qx, qy = sites[j]
            a, b = qx - px, qy - py
            c = (qx * qx + qy * qy - px * px - py * py) / 2.0
            poly = _clip(poly, a, b, c)
            if len(poly) < 3:
                break
        out.append(poly if len(poly) >= 3 else None)
    return out


def neighbours_from_triangles(tris):
    nb = {}
    for t in tris:
        for k in range(3):
            a, b = t[k], t[(k + 1) % 3]
            nb.setdefault(a, set()).add(b)
            nb.setdefault(b, set()).add(a)
    return nb


# ramps: value -> (r, g, b) linear 0..1 --------------------------------------------------------------------------
def _lerp(stops, v):
    if v <= stops[0][0]:
        return stops[0][1]
    for (v0, c0), (v1, c1) in zip(stops, stops[1:]):
        if v <= v1:
            t = (v - v0) / (v1 - v0) if v1 > v0 else 0.0
            return tuple(c0[i] + (c1[i] - c0[i]) * t for i in range(3))
    return stops[-1][1]


SLOPE_STOPS = [(0, (0.10, 0.45, 0.15)), (5, (0.45, 0.70, 0.20)), (12, (0.95, 0.90, 0.25)), (20, (0.95, 0.55, 0.10)),
               (30, (0.85, 0.15, 0.10)), (45, (0.45, 0.05, 0.25)), (70, (0.15, 0.02, 0.15))]
HEIGHT_STOPS = [(0.0, (0.05, 0.25, 0.55)), (0.25, (0.15, 0.55, 0.30)), (0.5, (0.85, 0.85, 0.40)), (0.75, (0.60, 0.40, 0.25)), (1.0, (0.98, 0.98, 0.98))]
ASPECT = {"N": (0.20, 0.45, 0.90), "E": (0.95, 0.80, 0.15), "S": (0.90, 0.25, 0.20), "W": (0.20, 0.75, 0.45)}


def slope_color(deg):
    return _lerp(SLOPE_STOPS, deg)


def height_color(t):
    return _lerp(HEIGHT_STOPS, max(0.0, min(1.0, t)))


def aspect_color(compass_deg, slope_deg):
    """Blend of the four compass colours by direction; flat ground (< 1 degree) is grey."""
    if slope_deg < 1.0:
        return (0.55, 0.55, 0.55)
    a = math.radians(compass_deg)
    wn, we, ws, ww = (max(0.0, math.cos(a)), max(0.0, math.sin(a)), max(0.0, -math.cos(a)), max(0.0, -math.sin(a)))
    tot = wn + we + ws + ww
    cols = (ASPECT["N"], ASPECT["E"], ASPECT["S"], ASPECT["W"])
    ws_ = (wn, we, ws, ww)
    return tuple(sum(w * c[i] for w, c in zip(ws_, cols)) / tot for i in range(3))


def slope_aspect(nx, ny, nz):
    """Face normal -> (slope in degrees, compass bearing the ground faces: 0 = north, 90 = east)."""
    ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
    nx, ny, nz = nx / ln, ny / ln, max(-1.0, min(1.0, nz / ln))
    slope = math.degrees(math.acos(abs(nz)))
    compass = (math.degrees(math.atan2(nx, ny)) + 360.0) % 360.0
    return slope, compass
