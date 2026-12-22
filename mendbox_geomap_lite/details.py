# SPDX-License-Identifier: GPL-3.0-or-later
"""Street furniture, fences and walls, kerbs, bridges: small meshes laid on the ground. Needs bpy."""
import math
import bmesh
import bpy
from . import features as F


def _g(elev, frame, x, y):
    lat, lon = frame.to_geo(x, y)
    return elev.height(lat, lon)


def _box(bm, cx, cy, z0, sx, sy, sz, yaw, mat):
    ca, sa = math.cos(yaw), math.sin(yaw)
    vs = []
    for dz in (0.0, sz):
        for lx, ly in ((-sx / 2, -sy / 2), (sx / 2, -sy / 2), (sx / 2, sy / 2), (-sx / 2, sy / 2)):
            vs.append(bm.verts.new((cx + lx * ca - ly * sa, cy + lx * sa + ly * ca, z0 + dz)))
    for idx in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        try:
            bm.faces.new([vs[i] for i in idx]).material_index = mat
        except ValueError:
            pass


def _cyl(bm, cx, cy, z0, r, h, n, mat, r_top=None):
    r_top = r if r_top is None else r_top
    bot = [bm.verts.new((cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n), z0)) for i in range(n)]
    top = [bm.verts.new((cx + r_top * math.cos(2 * math.pi * i / n), cy + r_top * math.sin(2 * math.pi * i / n), z0 + h)) for i in range(n)]
    for i in range(n):
        bm.faces.new((bot[i], bot[(i + 1) % n], top[(i + 1) % n], top[i])).material_index = mat
    bm.faces.new(top).material_index = mat
    bm.faces.new(bot[::-1]).material_index = mat


# material slots of the furniture mesh
M_METAL, M_WOOD, M_STONE, M_WATER, M_LAMP, M_BLUE, M_RED, M_GREEN = range(8)
FURNITURE_MATS = [("GIS Map Metal", (0.10, 0.10, 0.11, 1)), ("GIS Map Wood", (0.42, 0.28, 0.15, 1)),
                  ("GIS Map Street Stone", (0.62, 0.60, 0.56, 1)), ("GIS Map Fountain Water", (0.40, 0.66, 0.82, 1)),
                  ("GIS Map Lamp Glow", (1.0, 0.92, 0.65, 1)), ("GIS Map Sign Blue", (0.10, 0.30, 0.65, 1)),
                  ("GIS Map Signal Red", (0.85, 0.10, 0.08, 1)), ("GIS Map Signal Green", (0.10, 0.65, 0.20, 1))]


def build_furniture(furn, roads, frame, elev, half, name="GIS Map Street Furniture"):
    grid = F.SegGrid(roads, cell=40.0, min_width=3.0)
    bm = bmesh.new()

    def inside(p):
        return abs(p[0]) <= half and abs(p[1]) <= half

    def facing(p, default=0.0):
        hit = grid.nearest(p[0], p[1], 25.0)
        return hit[1] if hit else default

    for p in filter(inside, furn["lamps"]):
        z = _g(elev, frame, *p)
        a = facing(p) + math.pi / 2
        _cyl(bm, p[0], p[1], z, 0.07, 5.0, 6, M_METAL, 0.05)
        _box(bm, p[0] + math.cos(a) * 0.5, p[1] + math.sin(a) * 0.5, z + 4.9, 1.1, 0.08, 0.08, a, M_METAL)
        _box(bm, p[0] + math.cos(a) * 1.0, p[1] + math.sin(a) * 1.0, z + 4.78, 0.5, 0.22, 0.14, a, M_LAMP)
    for p in filter(inside, furn["signals"]):
        z = _g(elev, frame, *p)
        a = facing(p)
        _cyl(bm, p[0], p[1], z, 0.06, 3.4, 6, M_METAL)
        _box(bm, p[0], p[1], z + 2.2, 0.3, 0.3, 1.0, a, M_METAL)
        ca, sa = math.cos(a + math.pi / 2), math.sin(a + math.pi / 2)
        _box(bm, p[0] + ca * 0.17, p[1] + sa * 0.17, z + 2.85, 0.04, 0.16, 0.16, a, M_RED)
        _box(bm, p[0] + ca * 0.17, p[1] + sa * 0.17, z + 2.38, 0.04, 0.16, 0.16, a, M_GREEN)
    for p in filter(inside, furn["benches"]):
        z = _g(elev, frame, *p)
        a = facing(p, 0.0)
        ca, sa = math.cos(a + math.pi / 2), math.sin(a + math.pi / 2)
        _box(bm, p[0], p[1], z + 0.42, 1.7, 0.45, 0.06, a, M_WOOD)
        _box(bm, p[0] - ca * 0.2, p[1] - sa * 0.2, z + 0.55, 1.7, 0.06, 0.4, a, M_WOOD)
        for s in (-0.7, 0.7):
            _box(bm, p[0] + math.cos(a) * s, p[1] + math.sin(a) * s, z, 0.07, 0.4, 0.42, a, M_METAL)
    for p in filter(inside, furn["bins"]):
        z = _g(elev, frame, *p)
        _cyl(bm, p[0], p[1], z, 0.26, 0.85, 8, M_METAL, 0.3)
    for p in filter(inside, furn["bus_stops"]):
        z = _g(elev, frame, *p)
        a = facing(p, 0.0)
        ca, sa = math.cos(a), math.sin(a)
        for s in (-1.4, 1.4):
            _cyl(bm, p[0] + ca * s, p[1] + sa * s, z, 0.05, 2.5, 5, M_METAL)
        _box(bm, p[0], p[1], z + 2.5, 3.2, 1.5, 0.1, a, M_METAL)
        _box(bm, p[0] - sa * 0.65, p[1] + ca * 0.65, z + 0.5, 2.8, 0.05, 1.9, a, M_BLUE)
        _cyl(bm, p[0] + ca * 2.0, p[1] + sa * 2.0, z, 0.04, 3.0, 5, M_METAL)
        _box(bm, p[0] + ca * 2.0, p[1] + sa * 2.0, z + 3.0, 0.5, 0.05, 0.5, a + math.pi / 2, M_BLUE)
    for p in filter(inside, furn["fountains"]):
        z = _g(elev, frame, *p)
        _cyl(bm, p[0], p[1], z, 2.6, 0.55, 16, M_STONE)
        _cyl(bm, p[0], p[1], z + 0.5, 2.3, 0.06, 16, M_WATER)
        _cyl(bm, p[0], p[1], z, 0.3, 1.9, 8, M_STONE, 0.22)
        _cyl(bm, p[0], p[1], z + 1.7, 1.0, 0.18, 12, M_STONE, 0.7)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return bpy.data.objects.new(name, me)


# fences and walls ----------------------------------------------------------------------------------------------------
M_B_STONE, M_B_FENCE, M_B_HEDGE = 0, 1, 2
BARRIER_MAT = {"wall": 0, "retaining_wall": 0, "city_wall": 0, "fence": 1, "guard_rail": 1, "hedge": 2}
BARRIER_MATS = [("GIS Map Wall Stone", (0.70, 0.66, 0.58, 1)), ("GIS Map Fence", (0.25, 0.22, 0.20, 1)),
                ("GIS Map Hedge", (0.17, 0.36, 0.14, 1))]


def _resample(pts, step):
    out = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        n = max(1, int(math.ceil(d / step)))
        for i in range(1, n + 1):
            out.append((a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n))
    return out


def build_barriers(barriers, frame, elev, half, name="GIS Map Walls and Fences", cap=40000):
    bm = bmesh.new()
    segs = 0
    for bw in barriers:
        h, t = F.BARRIER_SIZE[bw["kind"]]
        mat = BARRIER_MAT[bw["kind"]]
        pts = _resample(bw["pts"], 4.0)
        for a, b in zip(pts, pts[1:]):
            if segs >= cap:
                break
            if max(abs(a[0]), abs(a[1]), abs(b[0]), abs(b[1])) > half:
                continue
            d = math.hypot(b[0] - a[0], b[1] - a[1])
            if d < 0.05:
                continue
            segs += 1
            ang = math.atan2(b[1] - a[1], b[0] - a[0])
            za, zb = _g(elev, frame, *a), _g(elev, frame, *b)
            nx, ny = -math.sin(ang) * t / 2, math.cos(ang) * t / 2
            v = []
            for p, z in ((a, za), (b, zb)):
                v.append((bm.verts.new((p[0] + nx, p[1] + ny, z - 0.3)), bm.verts.new((p[0] + nx, p[1] + ny, z + h)),
                          bm.verts.new((p[0] - nx, p[1] - ny, z + h)), bm.verts.new((p[0] - nx, p[1] - ny, z - 0.3))))
            (a0, a1, a2, a3), (b0, b1, b2, b3) = v
            for quad in ((a1, b1, b2, a2), (a0, b0, b1, a1), (a2, b2, b3, a3)):
                try:
                    bm.faces.new(quad).material_index = mat
                except ValueError:
                    pass
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return bpy.data.objects.new(name, me)


# kerbs (raised pavements along streets) -------------------------------------------------------------------------
def build_kerbs(roads, frame, elev, half, name="GIS Map Pavements", cap=60000):
    bm = bmesh.new()
    segs = 0
    for r in roads:
        if r["walk"] or r["width"] < 5.5 or r.get("tunnel") or r.get("bridge") or r["hw"] in ("service", "track"):
            continue
        pts = _resample(r["pts"], 3.0)
        w2 = r["width"] / 2.0
        wide = 1.0
        for side in (1, -1):
            prev = None
            for i, p in enumerate(pts):
                a = pts[max(0, i - 1)]
                b = pts[min(len(pts) - 1, i + 1)]
                dx, dy = b[0] - a[0], b[1] - a[1]
                dd = math.hypot(dx, dy)
                if dd < 1e-6:
                    continue
                if segs >= cap:
                    break
                nx, ny = -dy / dd * side, dx / dd * side
                cur = []
                for off, up in ((w2, 0.0), (w2, 0.15), (w2 + wide, 0.15), (w2 + wide + 0.25, 0.0)):
                    x, y = p[0] + nx * off, p[1] + ny * off
                    if abs(x) > half or abs(y) > half:
                        cur = None
                        break
                    cur.append(bm.verts.new((x, y, _g(elev, frame, x, y) + up)))
                if cur is None:
                    prev = None
                    continue
                if prev is not None and segs < cap:
                    for k in range(3):
                        try:
                            q = (prev[k], prev[k + 1], cur[k + 1], cur[k]) if side > 0 else (prev[k], cur[k], cur[k + 1], prev[k + 1])
                            bm.faces.new(q)
                        except ValueError:
                            pass
                    segs += 1
                prev = cur
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return bpy.data.objects.new(name, me)


# bridges ----------------------------------------------------------------------------------------------------------------
def build_bridges(roads, rails, frame, elev, half, name="GIS Map Bridges"):
    """Deck on a straight line between the ends (never below the ground), parapets and piers over low ground."""
    bm = bmesh.new()
    items = [(r["pts"], r["width"], r["walk"]) for r in roads if r.get("bridge")]
    items += [(r["pts"], 4.0, False) for r in rails if r.get("bridge")]
    for pts, width, walk in items:
        pts = _resample(pts, 3.0)
        if len(pts) < 2:
            continue
        L = [0.0]
        for a, b in zip(pts, pts[1:]):
            L.append(L[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
        if L[-1] < 8.0:
            continue
        z0 = _g(elev, frame, *pts[0])
        z1 = _g(elev, frame, *pts[-1])
        zs = []
        for p, l in zip(pts, L):
            line = z0 + (z1 - z0) * l / L[-1]
            zs.append(max(line, _g(elev, frame, *p)) + 0.15)
        w2 = max(1.0, width) / 2.0 + (0.3 if not walk else 0.0)
        prev = None
        for i, p in enumerate(pts):
            a = pts[max(0, i - 1)]
            b = pts[min(len(pts) - 1, i + 1)]
            dx, dy = b[0] - a[0], b[1] - a[1]
            dd = math.hypot(dx, dy) or 1.0
            nx, ny = -dy / dd, dx / dd
            if abs(p[0]) > half or abs(p[1]) > half:
                prev = None
                continue
            z = zs[i]
            cur = (bm.verts.new((p[0] + nx * w2, p[1] + ny * w2, z)), bm.verts.new((p[0] - nx * w2, p[1] - ny * w2, z)),
                   bm.verts.new((p[0] + nx * w2, p[1] + ny * w2, z - 0.7)), bm.verts.new((p[0] - nx * w2, p[1] - ny * w2, z - 0.7)),
                   bm.verts.new((p[0] + nx * w2, p[1] + ny * w2, z + 0.9)), bm.verts.new((p[0] - nx * w2, p[1] - ny * w2, z + 0.9)))
            if prev is not None:
                for q, m in (((prev[1], prev[0], cur[0], cur[1]), 0),  # deck top
                             ((prev[2], prev[3], cur[3], cur[2]), 0),  # underside
                             ((prev[0], prev[2], cur[2], cur[0]), 0), ((prev[3], prev[1], cur[1], cur[3]), 0),  # sides
                             ((prev[0], prev[4], cur[4], cur[0]), 0), ((prev[5], prev[1], cur[1], cur[5]), 0)):  # parapets
                    try:
                        bm.faces.new(q).material_index = m
                    except ValueError:
                        pass
            prev = cur
            ground = _g(elev, frame, *p)
            if z - ground > 3.0 and i % 7 == 3:
                _box(bm, p[0], p[1], ground - 1.0, 1.4, w2 * 1.2, z - ground - 0.6, math.atan2(dy, dx), 0)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return bpy.data.objects.new(name, me)


# named places: pins with the name above ---------------------------------------------------------------------------
PLACE_CAT = {"place_of_worship": 0, "church": 0, "museum": 1, "gallery": 1, "attraction": 1, "viewpoint": 1, "monument": 1,
             "memorial": 1, "castle": 1, "ruins": 1, "fort": 1, "artwork": 1, "theatre": 1, "cinema": 1, "library": 1,
             "restaurant": 2, "cafe": 2, "bar": 2, "marketplace": 2, "hotel": 3}
PLACE_MATS = [("GIS Map Pin Worship", (0.55, 0.30, 0.70, 1)), ("GIS Map Pin Culture", (0.15, 0.40, 0.80, 1)),
              ("GIS Map Pin Food", (0.90, 0.45, 0.10, 1)), ("GIS Map Pin Stay", (0.10, 0.60, 0.45, 1)),
              ("GIS Map Pin Service", (0.45, 0.45, 0.48, 1))]


PLACE_RANK = {0: 0, 1: 0, 3: 1, 2: 2}  # worship and culture first, then hotels, then food


def build_places(places, frame, elev, half, coll, text_mat, cap=70, spacing=70.0):
    """Only the main places, never closer than `spacing` metres, so names do not pile up."""
    bm = bmesh.new()
    n = 0
    taken = []
    for pl in sorted(places, key=lambda p: PLACE_RANK.get(PLACE_CAT.get(p["kind"], 4), 3)):
        if n >= cap:
            break
        if PLACE_CAT.get(pl["kind"], 4) == 4 or abs(pl["x"]) > half or abs(pl["y"]) > half:
            continue
        if any(math.hypot(pl["x"] - x, pl["y"] - y) < spacing for x, y in taken):
            continue
        taken.append((pl["x"], pl["y"]))
        cat = PLACE_CAT.get(pl["kind"], 4)
        z = _g(elev, frame, pl["x"], pl["y"])
        h = 24.0
        _cyl(bm, pl["x"], pl["y"], z, 0.25, h, 6, cat, 0.25)
        _cyl(bm, pl["x"], pl["y"], z + h, 1.6, 0.4, 10, cat, 1.6)
        n += 1
        cu = bpy.data.curves.new("place", "FONT")
        cu.body = pl["name"]
        cu.align_x = "CENTER"
        cu.size = 4.5
        cu.materials.append(text_mat)
        ob = bpy.data.objects.new("Place: " + pl["name"], cu)
        ob.rotation_euler = (math.pi / 2, 0.0, 0.0)  # stands upright, readable from the south
        ob.location = (pl["x"], pl["y"], z + h + 1.2)
        coll.objects.link(ob)
    me = bpy.data.meshes.new("GIS Map Place Pins")
    bm.to_mesh(me)
    bm.free()
    return bpy.data.objects.new("GIS Map Place Pins", me)


# cars and people -----------------------------------------------------------------------------------------------------
CAR_COLORS = [(0.80, 0.80, 0.82), (0.10, 0.10, 0.12), (0.55, 0.57, 0.60), (0.70, 0.12, 0.10), (0.12, 0.25, 0.55), (0.85, 0.82, 0.70), (0.25, 0.45, 0.30)]
TRAFFIC_MATS = [("GIS Map Car %d" % i, (c[0], c[1], c[2], 1.0)) for i, c in enumerate(CAR_COLORS)] + \
    [("GIS Map Car Glass", (0.08, 0.10, 0.14, 1.0)), ("GIS Map Person A", (0.75, 0.25, 0.20, 1.0)),
     ("GIS Map Person B", (0.20, 0.35, 0.65, 1.0)), ("GIS Map Person C", (0.90, 0.80, 0.30, 1.0)), ("GIS Map Person D", (0.25, 0.25, 0.28, 1.0))]
M_GLASS, M_PERSON = len(CAR_COLORS), len(CAR_COLORS) + 1
CAR_ROADS = ("residential", "tertiary", "secondary", "primary", "unclassified", "living_street", "trunk", "service")


def _car(bm, x, y, z, yaw, color):
    _box(bm, x, y, z + 0.25, 4.2, 1.8, 0.75, yaw, color)
    ca, sa = math.cos(yaw), math.sin(yaw)
    _box(bm, x - 0.2 * ca, y - 0.2 * sa, z + 1.0, 2.1, 1.6, 0.5, yaw, M_GLASS)
    _box(bm, x, y, z + 0.0, 3.8, 1.6, 0.3, yaw, M_GLASS)  # dark underbody and wheels


def build_traffic(roads, frame, elev, half, name="GIS Map Traffic", cap_cars=1400, cap_people=700):
    """Rule-based street life: moving cars in the right-hand lane, a few parked ones, people on footways. OSM holds none of this."""
    import random
    rnd = random.Random(11)
    bm = bmesh.new()
    cars = people = 0
    for r in roads:
        if r.get("tunnel") or r.get("bridge"):
            continue
        pts = _resample(r["pts"], 1.0) if len(r["pts"]) > 1 else []
        if len(pts) < 2:
            continue
        if r["walk"]:
            if r["hw"] in ("footway", "pedestrian", "steps", "path"):
                i = rnd.randint(8, 25)
                while i < len(pts) and people < cap_people:
                    x, y = pts[i]
                    if abs(x) < half and abs(y) < half and rnd.random() < 0.6:
                        a, b = pts[i - 1], pts[min(i + 1, len(pts) - 1)]
                        ox, oy = -(b[1] - a[1]), b[0] - a[0]
                        d = math.hypot(ox, oy) or 1.0
                        off = rnd.uniform(-0.6, 0.6)
                        px, py = x + ox / d * off, y + oy / d * off
                        h = rnd.uniform(1.55, 1.85)
                        _cyl(bm, px, py, _g(elev, frame, px, py), 0.22, h * 0.78, 6, M_PERSON + rnd.randint(0, 3))
                        _cyl(bm, px, py, _g(elev, frame, px, py) + h * 0.78, 0.13, h * 0.22, 6, M_PERSON + 3)
                        people += 1
                    i += rnd.randint(20, 55)
            continue
        if r["hw"] not in CAR_ROADS or r["width"] < 5.0:
            continue
        w = r["width"]
        i = rnd.randint(4, 15)
        while i < len(pts) - 1 and cars < cap_cars:
            x, y = pts[i]
            a, b = pts[i - 1], pts[i + 1]
            dx, dy = b[0] - a[0], b[1] - a[1]
            d = math.hypot(dx, dy) or 1.0
            tx, ty = dx / d, dy / d
            lane = w / 4.0 if w >= 6.0 else 0.0
            sides = [-1] if r["oneway"] else [-1, 1]
            for sd in sides:
                if rnd.random() > (0.45 if r["hw"] != "service" else 0.15):
                    continue
                off = lane * (1 if sd < 0 else -1) if w >= 6.0 else 0.0
                cx, cy = x + ty * off, y - tx * off
                yaw = math.atan2(ty, tx) + (math.pi if sd > 0 else 0.0)
                if abs(cx) < half and abs(cy) < half:
                    _car(bm, cx, cy, _g(elev, frame, cx, cy), yaw, rnd.randint(0, len(CAR_COLORS) - 1))
                    cars += 1
            # parked car at the kerb, sometimes
            if w >= 6.0 and r["hw"] in ("residential", "unclassified", "living_street", "tertiary") and rnd.random() < 0.18:
                sd = rnd.choice((-1, 1))
                off = (w / 2.0 - 1.1) * sd
                cx, cy = x + ty * off, y - tx * off
                if abs(cx) < half and abs(cy) < half and cars < cap_cars:
                    _car(bm, cx, cy, _g(elev, frame, cx, cy), math.atan2(ty, tx), rnd.randint(0, len(CAR_COLORS) - 1))
                    cars += 1
            i += rnd.randint(14, 40)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return bpy.data.objects.new(name, me)
