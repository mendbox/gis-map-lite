# SPDX-License-Identifier: GPL-3.0-or-later
"""Paint the ground map (land use, water, roads) into an RGB image. Pure Python, PNG written with zlib."""
import math
import struct
import zlib

PALETTE = {
    "ground": (158, 152, 140), "green": (132, 164, 104), "wood": (92, 132, 82), "sand": (222, 208, 160),
    "field": (138, 150, 104), "plaza": (186, 174, 156), "paving": (232, 226, 212), "water": (96, 148, 190), "kerb": (186, 180, 170), "walk": (210, 203, 190),
    "road": (84, 84, 90), "road_minor": (98, 97, 100), "yard": (140, 134, 124),
    "mark": (236, 233, 226), "ballast": (150, 144, 134), "rail": (58, 56, 54), "tunnel": (176, 172, 168),
}


class Canvas:
    def __init__(self, x0, y0, x1, y1, px_m, base):
        self.x0, self.y1, self.px = x0, y1, px_m  # x0 = west, y1 = north edge
        self.w = max(1, int(math.ceil((x1 - x0) / px_m)))
        self.h = max(1, int(math.ceil((y1 - y0) / px_m)))
        self.buf = bytearray(bytes(base) * (self.w * self.h))

    def _to_px(self, p):
        return ((p[0] - self.x0) / self.px, (self.y1 - p[1]) / self.px)

    def fill(self, rings, color, lines=None):
        """Even-odd fill of polygon rings given in metres (holes = extra rings).
        lines=(colour, spacing_m): also draw a diagonal paving lattice inside, like the stone squares of old towns."""
        w, h = self.w, self.h
        rows = {}
        for ring in rings:
            pts = [self._to_px(p) for p in ring]
            n = len(pts)
            for i in range(n):
                (xa, ya), (xb, yb) = pts[i], pts[(i + 1) % n]
                if ya == yb:
                    continue
                if ya > yb:
                    xa, ya, xb, yb = xb, yb, xa, ya
                r0 = max(0, int(math.ceil(ya - 0.5)))
                r1 = min(h - 1, int(math.ceil(yb - 0.5)) - 1)
                if r1 < r0:
                    continue
                k = (xb - xa) / (yb - ya)
                for r in range(r0, r1 + 1):
                    rows.setdefault(r, []).append(xa + k * (r + 0.5 - ya))
        c = bytes(color)
        for r, xs in rows.items():
            xs.sort()
            base = r * w * 3
            for i in range(0, len(xs) - 1, 2):
                a = max(0, int(round(xs[i])))
                b = min(w, int(round(xs[i + 1])))
                if b > a:
                    self.buf[base + a * 3:base + b * 3] = c * (b - a)
                    if lines:
                        self._lattice(r, a, b, lines[1], bytes(lines[0]))

    def _lattice(self, r, a, b, sp, lc):
        ym = self.y1 - (r + 0.5) * self.px
        for sign in (1, -1):
            # diagonal x + y = k*sp (sign 1) or x - y = k*sp (sign -1)
            lo = (self.x0 + a * self.px + sign * ym) / sp
            k = math.ceil(lo)
            while True:
                xm = k * sp - sign * ym
                col = int(round((xm - self.x0) / self.px - 0.5))
                if col >= b:
                    break
                if col >= a:
                    o = (r * self.w + col) * 3
                    self.buf[o:o + 3] = lc
                k += 1

    def line(self, pts, width_m, color):
        hw = width_m / 2.0
        for a, b in zip(pts, pts[1:]):
            dx, dy = b[0] - a[0], b[1] - a[1]
            d = math.hypot(dx, dy)
            if d < 1e-6:
                continue
            nx, ny = -dy / d * hw, dx / d * hw
            self.fill([[(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)]], color)
        if hw / self.px >= 1.5:  # round joins and ends
            for p in pts:
                self.fill([[(p[0] + hw * math.cos(t * math.pi / 3), p[1] + hw * math.sin(t * math.pi / 3)) for t in range(6)]], color)

    def rect(self, c, ang, length, width, color):
        """Filled rectangle centred at c, long side along angle ang (radians)."""
        ca, sa = math.cos(ang), math.sin(ang)
        hl, hw = length / 2.0, width / 2.0
        pts = []
        for lx, ly in ((-hl, -hw), (hl, -hw), (hl, hw), (-hl, hw)):
            pts.append((c[0] + lx * ca - ly * sa, c[1] + lx * sa + ly * ca))
        self.fill([pts], color)

    def dashed(self, pts, width_m, color, dash=3.0, gap=5.0):
        pos = 0.0
        on = True
        for a, b in zip(pts, pts[1:]):
            d = math.hypot(b[0] - a[0], b[1] - a[1])
            if d < 1e-6:
                continue
            t = 0.0
            while t < d:
                run = (dash if on else gap) - pos
                step = min(run, d - t)
                if on:
                    p0 = (a[0] + (b[0] - a[0]) * t / d, a[1] + (b[1] - a[1]) * t / d)
                    p1 = (a[0] + (b[0] - a[0]) * (t + step) / d, a[1] + (b[1] - a[1]) * (t + step) / d)
                    self.line([p0, p1], width_m, color)
                t += step
                pos += step
                if pos >= (dash if on else gap) - 1e-9:
                    on = not on
                    pos = 0.0

    def png(self):
        raw = bytearray()
        row = self.w * 3
        for r in range(self.h):
            raw += b"\x00"
            raw += self.buf[r * row:(r + 1) * row]
        def chunk(t, d):
            c = struct.pack(">I", len(d)) + t + d
            return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(bytes(raw), 3)) + chunk(b"IEND", b""))


def _zebra_node(cv, c, ang, road_w, color):
    """Pedestrian crossing at the centre of a road: bars run along the traffic, side by side across the road."""
    nx, ny = -math.sin(ang), math.cos(ang)
    n = int(road_w // 1.0)
    for k in range(-n // 2, n // 2 + 1):
        p = (c[0] + nx * k * 1.0, c[1] + ny * k * 1.0)
        cv.rect(p, ang, 3.0, 0.5, color)


def _arrow(cv, p, ang, color):
    ca, sa = math.cos(ang), math.sin(ang)
    def pt(lx, ly):
        return (p[0] + lx * ca - ly * sa, p[1] + lx * sa + ly * ca)
    cv.fill([[pt(-1.6, -0.18), pt(0.4, -0.18), pt(0.4, -0.7), pt(1.8, 0.0), pt(0.4, 0.7), pt(0.4, 0.18), pt(-1.6, 0.18)]], color)


def _poly_area(ring):
    return abs(sum(ring[i][0] * ring[(i + 1) % len(ring)][1] - ring[(i + 1) % len(ring)][0] * ring[i][1]
                   for i in range(len(ring)))) / 2.0


def paint(feats, box, px_m, sea=(), rural=False):
    """feats from features.extract; box = (xmin, ymin, xmax, ymax) metres. Returns Canvas."""
    from . import features as F
    P = PALETTE
    cv = Canvas(box[0], box[1], box[2], box[3], px_m, P["field"] if rural else P["ground"])
    order = {k: i for i, k in enumerate(("sand", "green", "wood", "plaza", "water"))}
    for poly in sea:
        cv.fill([poly], P["water"])
    for a in sorted(feats["areas"], key=lambda a: order.get(a["kind"], 0)):
        pave = None
        if a["kind"] == "plaza":
            ar = _poly_area(a["outer"])
            if ar > 2500:
                pave = (P["paving"], 9.0)
            elif ar > 400:
                pave = (P["paving"], 4.0)
        cv.fill([a["outer"]] + a["holes"], P[a["kind"]], pave)
    for wl in feats["wlines"]:
        cv.line(wl["pts"], wl["width"], P["water"])
    for rl in feats.get("rails", ()):
        if rl["bridge"]:
            continue
        if rl["kind"] in ("rail", "light_rail", "narrow_gauge"):
            cv.line(rl["pts"], 3.2, P["ballast"])
    roads = sorted(feats["roads"], key=lambda r: r["width"])
    car = [r for r in roads if not r["walk"] and not r["tunnel"] and not r["bridge"]]
    for r in car:
        cv.line(r["pts"], r["width"] + 1.8, P["kerb"])
    for r in roads:
        if r["walk"] and not r["tunnel"] and not r["bridge"]:
            cv.line(r["pts"], r["width"], P["walk"])
    for r in car:
        cv.line(r["pts"], r["width"], P["road_minor"] if r["width"] < 5.0 else P["road"])
    for r in roads:  # a tunnel: pale dashes, the road itself runs under the ground
        if r["tunnel"]:
            cv.dashed(r["pts"], max(1.0, r["width"] * 0.35), P["tunnel"], 2.0, 2.0)
    # road markings
    for r in car:
        if r["width"] >= 6.0 and not r["oneway"] and r["hw"] not in ("service", "track", "living_street"):
            cv.dashed(r["pts"], 0.35, P["mark"], 3.0, 6.0)
        if r["oneway"] and r["width"] >= 4.0:
            d_acc = 20.0
            for a, b in zip(r["pts"], r["pts"][1:]):
                d = math.hypot(b[0] - a[0], b[1] - a[1])
                if d < 1e-6:
                    continue
                ang = math.atan2(b[1] - a[1], b[0] - a[0])
                t = d_acc if d_acc < d else None
                while t is not None and t < d:
                    _arrow(cv, (a[0] + (b[0] - a[0]) * t / d, a[1] + (b[1] - a[1]) * t / d), ang, P["mark"])
                    t += 45.0
                d_acc = max(0.0, d_acc - d) if d_acc >= d else 45.0 - ((d - d_acc) % 45.0)
    grid = F.SegGrid(feats["roads"], cell=40.0, min_width=3.0)
    for c in feats.get("furn", {}).get("crossings", ()):
        hit = grid.nearest(c[0], c[1], 4.0)
        if hit:
            _zebra_node(cv, c, hit[1], hit[2], P["mark"])
    for pts in feats.get("crossing_ways", ()):
        for a, b in zip(pts, pts[1:]):
            d = math.hypot(b[0] - a[0], b[1] - a[1])
            if d < 1e-6:
                continue
            ang = math.atan2(b[1] - a[1], b[0] - a[0])
            t = 0.5
            while t < d:
                cv.rect((a[0] + (b[0] - a[0]) * t / d, a[1] + (b[1] - a[1]) * t / d), ang + math.pi / 2, 3.0, 0.5, P["mark"])
                t += 1.0
    for rl in feats.get("rails", ()):
        if rl["bridge"]:
            continue
        if rl["kind"] in ("rail", "light_rail", "narrow_gauge"):
            cv.line(rl["pts"], 1.0, P["rail"])
        else:  # tram and funicular run in the street: two thin rails
            for off in (-0.7, 0.7):
                shifted = []
                pts = rl["pts"]
                for i, p in enumerate(pts):
                    a = pts[max(0, i - 1)]
                    b = pts[min(len(pts) - 1, i + 1)]
                    dx, dy = b[0] - a[0], b[1] - a[1]
                    dd = math.hypot(dx, dy) or 1.0
                    shifted.append((p[0] - dy / dd * off, p[1] + dx / dd * off))
                cv.line(shifted, 0.45, P["rail"])
    return cv
