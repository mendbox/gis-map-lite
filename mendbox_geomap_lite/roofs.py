# SPDX-License-Identifier: GPL-3.0-or-later
"""Pitched roofs for any footprint. Pure Python (no bpy).

Idea: fit the minimum-area rectangle around the footprint, put a ridge along its long axis and
slope every plane at one pitch. Height over the footprint is the minimum of 2 (gabled) or 4 (hipped)
linear planes. Triangles of the footprint are cut along every crease line, so each piece is flat.
"""
import math

EPS = 1e-9
PITCH_DEG = 28.0       # typical clay-tile roof
MAX_RIDGE_H = 5.5      # m, cap for very wide buildings


def _hull(pts):
    p = sorted(set(pts))
    if len(p) < 3:
        return p
    def cross(o, a, b): return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo = []
    for q in p:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], q) <= 0: lo.pop()
        lo.append(q)
    up = []
    for q in reversed(p):
        while len(up) >= 2 and cross(up[-2], up[-1], q) <= 0: up.pop()
        up.append(q)
    return lo[:-1] + up[:-1]


def min_rect(pts):
    """Smallest-area rectangle: (cx, cy, ux, uy, L, W) with u the long axis, L >= W half sizes."""
    h = _hull(pts)
    best = None
    for i in range(len(h)):
        a, b = h[i], h[(i + 1) % len(h)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        n = math.hypot(dx, dy)
        if n < 1e-9: continue
        ux, uy = dx / n, dy / n
        us = [p[0] * ux + p[1] * uy for p in h]
        vs = [-p[0] * uy + p[1] * ux for p in h]
        l, w = max(us) - min(us), max(vs) - min(vs)
        if best is None or l * w < best[0]:
            best = (l * w, ux, uy, (max(us) + min(us)) / 2, (max(vs) + min(vs)) / 2, l, w)
    if best is None:
        return None
    _, ux, uy, cu, cv, l, w = best
    cx, cy = cu * ux - cv * uy, cu * uy + cv * ux
    if w > l:  # make u the long axis
        ux, uy, l, w = -uy, ux, w, l
    return cx, cy, ux, uy, l / 2.0, w / 2.0


def _clip(subject, clip):
    """Sutherland-Hodgman: polygon `subject` clipped by convex CCW polygon `clip`."""
    out = subject
    for k in range(len(clip)):
        a, b = clip[k], clip[(k + 1) % len(clip)]
        inp, out = out, []
        if not inp:
            break
        def side(p): return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
        for m in range(len(inp)):
            p, q = inp[m], inp[(m + 1) % len(inp)]
            sp, sq = side(p), side(q)
            if sp >= 0:
                out.append(p)
            if (sp > 0 and sq < 0) or (sp < 0 and sq > 0):
                t = sp / (sp - sq)
                out.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
    return out


def _area(poly):
    return sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1]
               for i in range(len(poly))) / 2.0


class Roof:
    """Facets of a gabled or hipped roof over the minimum rectangle of a footprint."""

    def __init__(self, outer, shape, tag_height=None):
        r = min_rect(outer)
        self.ok = r is not None and r[5] > 0.5
        if not self.ok:
            return
        cx, cy, ux, uy, L, W = r
        vx, vy = -uy, ux
        t = math.tan(math.radians(PITCH_DEG))
        t = tag_height / W if tag_height is not None and tag_height > 0 else min(t, MAX_RIDGE_H / W)
        self.t, self.W, self.L = t, W, L
        self.sin = t / math.sqrt(1 + t * t)
        M = 1.0  # facets reach past the rectangle so the footprint is always covered

        def w(u, v):
            return (cx + u * ux + v * vx, cy + u * uy + v * vy)
        hip = shape == "hipped"
        e = L - W if hip else None
        self.facets = []  # (polygon CCW, z(u,v) kind, tangent axis)
        if hip:
            self.facets = [
                ([w(-L - M, -W - M), w(L + M, -W - M), w(e, 0), w(-e, 0)], "front", (ux, uy)),
                ([w(L + M, W + M), w(-L - M, W + M), w(-e, 0), w(e, 0)], "back", (ux, uy)),
                ([w(L + M, -W - M), w(L + M, W + M), w(e, 0)], "right", (vx, vy)),
                ([w(-L - M, W + M), w(-L - M, -W - M), w(-e, 0)], "left", (vx, vy)),
            ]
            segs = [(w(-e, 0), w(e, 0)), (w(e, 0), w(L, -W)), (w(e, 0), w(L, W)), (w(-e, 0), w(-L, -W)),
                    (w(-e, 0), w(-L, W))]
        else:
            self.facets = [
                ([w(-L - M, -W - M), w(L + M, -W - M), w(L + M, 0), w(-L - M, 0)], "front", (ux, uy)),
                ([w(L + M, W + M), w(-L - M, W + M), w(-L - M, 0), w(L + M, 0)], "back", (ux, uy)),
            ]
            segs = [(w(-L - M, 0), w(L + M, 0))]
        self.segs = segs
        self._c = (cx, cy, ux, uy, vx, vy, L, W)

    def z_at(self, x, y):
        cx, cy, ux, uy, vx, vy, L, W = self._c
        u, v = (x - cx) * ux + (y - cy) * uy, (x - cx) * vx + (y - cy) * vy
        z = self.t * (W - abs(v))
        if len(self.facets) == 4:
            z = min(z, self.t * (L - abs(u)))
        return max(0.0, z)

    def edge_points(self, a, b):
        """a->b with extra points where it crosses a crease segment."""
        ts = [0.0, 1.0]
        dx, dy = b[0] - a[0], b[1] - a[1]
        for p, q in self.segs:
            ex, ey = q[0] - p[0], q[1] - p[1]
            den = dx * ey - dy * ex
            if abs(den) < 1e-12:
                continue
            t = ((p[0] - a[0]) * ey - (p[1] - a[1]) * ex) / den
            s = ((p[0] - a[0]) * dy - (p[1] - a[1]) * dx) / den
            if 1e-6 < t < 1 - 1e-6 and -1e-6 <= s <= 1 + 1e-6:
                ts.append(t)
        ts = sorted(set(round(t, 9) for t in ts))
        return [(a[0] + dx * t, a[1] + dy * t) for t in ts]

    def pieces(self, tri_xy):
        out = []
        sub = [tuple(p[:2]) for p in tri_xy]
        for k, (poly, _, _) in enumerate(self.facets):
            c = _clip(sub, poly)
            if len(c) >= 3 and abs(_area(c)) > 1e-6:
                out.append((c, k))
        return out

    def uv(self, k, x, y, z):
        tx, ty = self.facets[k][2]
        return (x * tx + y * ty, z / self.sin)
