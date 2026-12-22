# SPDX-License-Identifier: GPL-3.0-or-later
"""OSM elements -> roads, land areas, water lines, trees, addresses. Pure Python (no bpy)."""
import math
import random
from . import buildings as B
from . import heights as H

# width in metres by highway class; "paved" kinds are drawn with a kerb strip
ROAD_WIDTH = {
    "motorway": 14.0, "motorway_link": 7.0, "trunk": 12.0, "trunk_link": 6.5, "primary": 10.0, "primary_link": 6.0,
    "secondary": 9.0, "secondary_link": 6.0, "tertiary": 8.0, "tertiary_link": 5.5, "unclassified": 6.5,
    "residential": 6.0, "living_street": 5.0, "service": 3.5, "road": 6.0, "track": 3.0,
    "pedestrian": 4.5, "footway": 1.8, "path": 1.4, "cycleway": 2.0, "steps": 2.0, "bridleway": 2.0,
}
WALKWAY = {"pedestrian", "footway", "path", "cycleway", "steps", "bridleway", "track"}
WATER_LINE_WIDTH = {"river": 14.0, "canal": 8.0, "stream": 2.5, "drain": 1.8, "riverbank": 0.0}

# priority: later wins where areas overlap
AREA_KINDS = ("sand", "green", "wood", "plaza", "water")


def _geom(el, frame):
    return [frame.to_local(g["lat"], g["lon"]) for g in el.get("geometry", [])]


def _norm(outer, holes):
    if B._ring_area(outer) < 0:
        outer = outer[::-1]
    hs = [h[::-1] if B._ring_area(h) > 0 else h for h in holes]
    return outer, hs


def _polys(el, frame):
    """[(outer, holes)] from a closed way or a multipolygon relation."""
    if el["type"] == "way":
        g = el.get("geometry") or []
        if len(g) >= 4 and g[0] == g[-1]:
            return [_norm(B._close_fix(_geom(el, frame)), [])]
        return []
    outers, inners = [], []
    for m in el.get("members", []):
        if m.get("type") != "way" or not m.get("geometry"):
            continue
        seg = [(g["lat"], g["lon"]) for g in m["geometry"]]
        (inners if m.get("role") == "inner" else outers).append(seg)
    rings_o = [[frame.to_local(la, lo) for la, lo in r] for r in B._assemble_rings(outers)]
    rings_i = [[frame.to_local(la, lo) for la, lo in r] for r in B._assemble_rings(inners)]
    res = []
    for o in rings_o:
        o = B._close_fix(o)
        mine = [B._close_fix(h) for h in rings_i if B._point_in_ring(h[0], o)]
        res.append(_norm(o, mine))
    return res


def area_kind(tags):
    if tags.get("amenity") == "fountain":
        return "water"
    if tags.get("natural") == "water" or tags.get("waterway") == "riverbank" or tags.get("landuse") == "reservoir":
        return "water"
    if tags.get("natural") in ("wood",) or tags.get("landuse") == "forest":
        return "wood"
    if tags.get("natural") in ("beach", "sand", "bare_rock"):
        return "sand"
    if tags.get("place") == "square" or (tags.get("highway") in ("pedestrian", "footway", "service") and tags.get("area") == "yes"):
        return "plaza"
    if (tags.get("leisure") in ("park", "garden", "pitch", "playground", "golf_course", "common", "dog_park", "nature_reserve")
            or tags.get("landuse") in ("grass", "meadow", "recreation_ground", "cemetery", "village_green", "flowerbed",
                                       "orchard", "vineyard", "farmland")
            or tags.get("natural") in ("scrub", "grassland", "heath", "wetland")):
        return "green"
    return None


BARRIER_SIZE = {  # kind: (height m, thickness m)
    "wall": (2.0, 0.35), "fence": (1.4, 0.10), "retaining_wall": (1.6, 0.45), "city_wall": (7.0, 1.4),
    "hedge": (1.0, 0.5), "guard_rail": (0.8, 0.12),
}
PLACE_AMENITY = {"restaurant", "cafe", "bar", "pharmacy", "bank", "hospital", "school", "university", "place_of_worship",
                 "theatre", "cinema", "post_office", "police", "library", "townhall", "marketplace"}
BRIDGE_VALUES = ("yes", "viaduct", "aqueduct", "movable", "cantilever", "suspension")


def extract(osm_json, frame):
    roads, areas, wlines, trees, coast = [], [], [], [], []
    furn = dict(lamps=[], signals=[], crossings=[], bus_stops=[], benches=[], bins=[], fountains=[])
    barriers, rails, bridges, crossing_ways = [], [], [], []
    places = []
    for el in osm_json.get("elements", []):
        tags = el.get("tags", {})
        if "building" in tags or "building:part" in tags:
            continue
        t = el["type"]
        if t == "node":
            if "lat" not in el:
                continue
            p = frame.to_local(el["lat"], el["lon"])
            hw0, am0 = tags.get("highway"), tags.get("amenity")
            if tags.get("name") and (tags.get("tourism") or tags.get("historic") or
                                     tags.get("amenity") in PLACE_AMENITY):
                kind = tags.get("tourism") or tags.get("historic") or tags.get("amenity")
                places.append(dict(name=tags["name"], kind=kind, x=p[0], y=p[1]))
            if tags.get("natural") == "tree":
                trees.append(p)
            elif hw0 == "street_lamp":
                furn["lamps"].append(p)
            elif hw0 == "traffic_signals":
                furn["signals"].append(p)
            elif hw0 == "crossing":
                furn["crossings"].append(p)
            elif hw0 == "bus_stop":
                furn["bus_stops"].append(p)
            elif am0 == "bench":
                furn["benches"].append(p)
            elif am0 == "waste_basket":
                furn["bins"].append(p)
            elif am0 == "fountain":
                furn["fountains"].append(p)
            continue
        if tags.get("barrier") in BARRIER_SIZE and t == "way":
            g = _geom(el, frame)
            if len(g) >= 2:
                barriers.append(dict(kind=tags["barrier"], pts=g))
            continue
        if tags.get("railway") and t == "way" and tags["railway"] in ("rail", "tram", "light_rail", "narrow_gauge", "funicular", "subway"):
            if tags.get("tunnel") in ("yes", "culvert") or tags["railway"] == "subway" and tags.get("tunnel") != "no":
                continue
            rails.append(dict(kind=tags["railway"], pts=_geom(el, frame), bridge=tags.get("bridge") in BRIDGE_VALUES))
            continue
        if tags.get("natural") == "coastline" and t == "way":
            coast.append(_geom(el, frame))
            continue
        if tags.get("natural") == "tree_row" and t == "way":
            trees.extend(_along(_geom(el, frame), 7.0))
            continue
        kind = area_kind(tags)
        hw = tags.get("highway")
        wl = tags.get("waterway")
        is_area_way = t == "way" and (kind is not None) and (
            tags.get("area") == "yes" or hw is None) and wl in (None, "riverbank")
        if kind and (is_area_way or t == "relation"):
            for o, h in _polys(el, frame):
                if len(o) >= 3:
                    areas.append(dict(kind=kind, outer=o, holes=h))
            continue
        if t != "way":
            continue
        if wl in WATER_LINE_WIDTH and wl != "riverbank":
            if tags.get("tunnel") in ("yes", "culvert"):
                continue
            w = H.parse_length(tags.get("width")) or WATER_LINE_WIDTH[wl]
            wlines.append(dict(pts=_geom(el, frame), width=w))
            continue
        if hw and hw in ROAD_WIDTH:
            if tags.get("area") == "yes":
                continue
            tunnel = tags.get("tunnel") in ("yes", "building_passage", "covered")
            if hw == "footway" and tags.get("footway") == "crossing":
                crossing_ways.append(_geom(el, frame))
                continue
            w = H.parse_length(tags.get("width")) or ROAD_WIDTH[hw]
            r = dict(hw=hw, pts=_geom(el, frame), width=min(w, 40.0), name=tags.get("name"),
                     walk=hw in WALKWAY, oneway=tags.get("oneway") in ("yes", "1", "true"),
                     tunnel=tunnel, bridge=tags.get("bridge") in BRIDGE_VALUES)
            if tags.get("oneway") == "-1":
                r["pts"] = r["pts"][::-1]
                r["oneway"] = True
            roads.append(r)
    return dict(roads=roads, areas=areas, wlines=wlines, trees=trees, coast=coast, furn=furn,
                barriers=barriers, rails=rails, crossing_ways=crossing_ways, places=places)


def _along(pts, step):
    out = []
    carry = 0.0
    for a, b in zip(pts, pts[1:]):
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        if d < 1e-9:
            continue
        t = carry
        while t < d:
            out.append((a[0] + (b[0] - a[0]) * t / d, a[1] + (b[1] - a[1]) * t / d))
            t += step
        carry = t - d
    return out


def scatter_wood(areas, half, density=1 / 70.0, cap=6000, seed=7):
    """Trees inside wood areas (parks get their real OSM trees only). Deterministic."""
    rng = random.Random(seed)
    pts = []
    for a in areas:
        if a["kind"] != "wood":
            continue
        xs = [p[0] for p in a["outer"]]
        ys = [p[1] for p in a["outer"]]
        x0, x1, y0, y1 = max(min(xs), -half), min(max(xs), half), max(min(ys), -half), min(max(ys), half)
        if x1 <= x0 or y1 <= y0:
            continue
        n = int((x1 - x0) * (y1 - y0) * density)
        for _ in range(min(n, cap)):
            p = (rng.uniform(x0, x1), rng.uniform(y0, y1))
            if B._point_in_ring(p, a["outer"]) and not any(B._point_in_ring(p, h) for h in a["holes"]):
                pts.append(p)
        if len(pts) >= cap:
            break
    return pts[:cap]


def addresses(items, roads=()):
    """One entry per building, same order as the buildings mesh: street, number, name, near, type, levels, height, x, y.
    near = closest named street (used when OpenStreetMap has no address for the house)."""
    grid = SegGrid(roads, cell=40.0, named=True) if roads else None
    out = []
    for b in items:
        t = b.get("tags", {})
        o = b["outer"]
        cx = sum(p[0] for p in o) / len(o)
        cy = sum(p[1] for p in o) / len(o)
        hit = grid.nearest(cx, cy, 45.0) if grid and not t.get("addr:street") else None
        out.append(dict(street=t.get("addr:street", ""), number=t.get("addr:housenumber", ""), name=t.get("name", ""),
                        near=hit[3] if hit else "",
                        type=t.get("building", ""), levels=t.get("building:levels", ""),
                        height=round(b.get("h", 0.0) - b.get("min_h", 0.0), 1), x=round(cx, 2), y=round(cy, 2)))
    return out


def street_labels(roads, spacing=140.0):
    """One label per street name per ~spacing metres: [(name, x, y, angle_rad, length)]. Text reads left to right."""
    taken = {}
    out = []
    for r in sorted(roads, key=lambda r: -r["width"]):
        name = r.get("name")
        if not name or len(r["pts"]) < 2:
            continue
        pts = r["pts"]
        total = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
        if total < max(14.0, len(name) * 3.2 * 0.6):
            continue
        # point at half length
        acc, half_t = 0.0, total / 2.0
        for a, b in zip(pts, pts[1:]):
            d = math.hypot(b[0] - a[0], b[1] - a[1])
            if acc + d >= half_t and d > 1e-9:
                f = (half_t - acc) / d
                x, y = a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
                ang = math.atan2(b[1] - a[1], b[0] - a[0])
                break
            acc += d
        else:
            continue
        if ang > math.pi / 2 + 1e-6 or ang < -math.pi / 2 - 1e-6:
            ang += math.pi
            ang = (ang + math.pi) % (2 * math.pi) - math.pi
        key = name
        if any(math.hypot(x - px, y - py) < spacing for px, py in taken.get(key, [])):
            continue
        taken.setdefault(key, []).append((x, y))
        out.append((name, x, y, ang, total))
    return out


def _clip_seg(a, b, box):
    """Liang-Barsky: part of segment a-b inside box, or None."""
    x0, y0, x1, y1 = box
    dx, dy = b[0] - a[0], b[1] - a[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, a[0] - x0), (dx, x1 - a[0]), (-dy, a[1] - y0), (dy, y1 - a[1])):
        if abs(p) < 1e-12:
            if q < 0:
                return None
            continue
        r = q / p
        if p < 0:
            if r > t1:
                return None
            t0 = max(t0, r)
        else:
            if r < t0:
                return None
            t1 = min(t1, r)
    return (a[0] + dx * t0, a[1] + dy * t0), (a[0] + dx * t1, a[1] + dy * t1)


def _join_chains(chains):
    chains = [list(c) for c in chains if len(c) >= 2]
    done = True
    while done:
        done = False
        for i, a in enumerate(chains):
            for j, b in enumerate(chains):
                if i != j and a[-1] == b[0]:
                    chains[i] = a + b[1:]
                    chains.pop(j)
                    done = True
                    break
            if done:
                break
    return chains


def sea_polygons(coast, box):
    """Sea polygons inside box from coastline ways (OSM rule: land on the left, sea on the right)."""
    x0, y0, x1, y1 = box
    W, H = x1 - x0, y1 - y0

    def tpar(p):
        if abs(p[1] - y1) < 1e-6:
            return p[0] - x0
        if abs(p[0] - x1) < 1e-6:
            return W + (y1 - p[1])
        if abs(p[1] - y0) < 1e-6:
            return W + H + (x1 - p[0])
        return 2 * W + H + (p[1] - y0)

    corners = [(0.0, (x0, y1)), (W, (x1, y1)), (W + H, (x1, y0)), (2 * W + H, (x0, y0))]
    subs = []
    for ch in _join_chains(coast):
        cur = []
        for a, b in zip(ch, ch[1:]):
            c = _clip_seg(a, b, box)
            if c is None:
                if len(cur) >= 2:
                    subs.append(cur)
                cur = []
                continue
            if cur and math.hypot(cur[-1][0] - c[0][0], cur[-1][1] - c[0][1]) > 1e-6:
                if len(cur) >= 2:
                    subs.append(cur)
                cur = []
            if not cur:
                cur = [c[0]]
            cur.append(c[1])
        if len(cur) >= 2:
            subs.append(cur)
    def on_edge(p):
        return min(abs(p[0] - x0), abs(p[0] - x1), abs(p[1] - y0), abs(p[1] - y1)) < 1e-6
    subs = [s for s in subs if on_edge(s[0]) and on_edge(s[-1])]
    if not subs:
        return []
    starts = sorted(((tpar(s[0]), i) for i, s in enumerate(subs)))
    used, polys = set(), []
    P = 2 * (W + H)
    for _, i0 in starts:
        if i0 in used:
            continue
        poly, i = [], i0
        while i not in used:
            used.add(i)
            poly += subs[i]
            tend = tpar(subs[i][-1])
            best, bd = None, None
            for t, j in starts:
                d = (t - tend) % P
                if bd is None or d < bd:
                    best, bd = j, d
            tj = tpar(subs[best][0])
            for tc, cp in sorted(corners, key=lambda c: (c[0] - tend) % P):
                if (tc - tend) % P < (tj - tend) % P and (tc - tend) % P > 1e-9:
                    poly.append(cp)
            i = best
        if len(poly) >= 3:
            polys.append(poly)
    return polys


class SegGrid:
    """Nearest road segment lookup (metres). Used to turn benches, bus stops and crossings along the street."""

    def __init__(self, roads, cell=40.0, min_width=3.0, named=False):
        self.cell = cell
        self.g = {}
        for r in roads:
            if named:
                if not r.get("name"):
                    continue
            elif r["walk"] or r["width"] < min_width or r.get("tunnel") or r.get("bridge"):
                continue
            for a, b in zip(r["pts"], r["pts"][1:]):
                cx0, cx1 = sorted((int(a[0] // cell), int(b[0] // cell)))
                cy0, cy1 = sorted((int(a[1] // cell), int(b[1] // cell)))
                for cx in range(cx0, cx1 + 1):
                    for cy in range(cy0, cy1 + 1):
                        self.g.setdefault((cx, cy), []).append((a, b, r["width"], r.get("name")))

    def nearest(self, x, y, max_d=25.0):
        """(distance, angle of the segment, road width) or None."""
        best = None
        c = self.cell
        n = int(max_d // c) + 1
        for cx in range(int(x // c) - n, int(x // c) + n + 1):
            for cy in range(int(y // c) - n, int(y // c) + n + 1):
                for a, b, w, nm in self.g.get((cx, cy), ()):
                    dx, dy = b[0] - a[0], b[1] - a[1]
                    l2 = dx * dx + dy * dy
                    t = 0.0 if l2 < 1e-9 else max(0.0, min(1.0, ((x - a[0]) * dx + (y - a[1]) * dy) / l2))
                    d = math.hypot(x - (a[0] + t * dx), y - (a[1] + t * dy))
                    if d <= max_d and (best is None or d < best[0]):
                        best = (d, math.atan2(dy, dx), w, nm)
        return best
