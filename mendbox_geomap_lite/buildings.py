# SPDX-License-Identifier: GPL-3.0-or-later
"""OSM elements -> building footprints (outer ring + holes) with heights. Pure Python."""
from . import heights as H


def _ring_area(pts):
    s = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        s += x1 * y2 - x2 * y1
    return s / 2.0


def _close_fix(pts):
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    return pts


def _geom_pts(geom, frame):
    return [frame.to_local(g["lat"], g["lon"]) for g in geom]


def _assemble_rings(segments):
    """Join way fragments (lists of (lat,lon)) into closed rings. Unclosed leftovers are dropped."""
    segs = [list(s) for s in segments if len(s) >= 2]
    rings = []
    while segs:
        cur = segs.pop()
        progress = True
        while cur[0] != cur[-1] and progress:
            progress = False
            for i, s in enumerate(segs):
                if s[0] == cur[-1]:
                    cur += s[1:]
                elif s[-1] == cur[-1]:
                    cur += s[-2::-1]
                elif s[-1] == cur[0]:
                    cur = s[:-1] + cur
                elif s[0] == cur[0]:
                    cur = s[:0:-1] + cur
                else:
                    continue
                segs.pop(i)
                progress = True
                break
        if cur[0] == cur[-1] and len(cur) >= 4:
            rings.append(cur)
    return rings


def _point_in_ring(pt, ring):
    x, y = pt
    inside = False
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


TAG_SHAPE = {"gabled": "gabled", "gambrel": "gabled", "hipped": "hipped", "pyramidal": "hipped",
             "half-hipped": "hipped", "mansard": "hipped", "flat": "flat", "skillion": "flat", "dome": "flat"}
FLAT_BUILDINGS = {"commercial", "retail", "industrial", "warehouse", "office", "supermarket", "hospital", "parking",
                  "garage", "garages", "carport", "service", "roof", "stadium", "train_station", "transportation",
                  "kiosk", "greenhouse", "hangar", "sports_hall", "public", "government"}


def _simplify(pts, tol=0.05):
    """Drop collinear vertices so L-shaped and over-noded rectangles still count corners right."""
    out = []  # indices of real corners
    n = len(pts)
    for i in range(n):
        a, b, c = pts[i - 1], pts[i], pts[(i + 1) % n]
        cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        la = max(((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5, 1e-9)
        if abs(cross) / la > tol:
            out.append(i)
    return out


def roof_info(tags, outer, holes, top_h, min_h, style="AUTO"):
    """(shape, tag_roof_height, height_includes_roof). shape: flat | gabled | hipped."""
    if style == "FLAT":
        return "flat", None, False
    shape = TAG_SHAPE.get(tags.get("roof:shape", ""))
    if shape is None:
        area = abs(_ring_area(outer)) - sum(abs(_ring_area(h)) for h in holes)
        try:
            levels = float(str(tags.get("building:levels", "0")).split(";")[0])
        except ValueError:
            levels = 0.0
        modern = (tags.get("building") in FLAT_BUILDINGS or levels >= 8 or (top_h - min_h) > 24.0 or area < 12.0)
        if style == "AUTO" and (modern or area > 1500.0):
            shape = "flat"
        else:
            shape = "hipped"
    if shape == "flat":
        return "flat", None, False
    rh = H.parse_length(tags.get("roof:height"))
    if rh is None and tags.get("roof:levels"):
        try:
            rh = float(tags["roof:levels"]) * H.ROOF_LEVEL_HEIGHT
        except ValueError:
            rh = None
    return shape, rh, ("height" in tags or "building:levels" not in tags and "min_height" in tags)


def extract(osm_json, frame, roof_style="AUTO", level_h=H.LEVEL_HEIGHT, default_h=H.DEFAULT_HEIGHT):
    """Return list of dicts: outer (CCW local pts), holes (CW pts), min_h, h, tags, is_part, id."""
    out = []
    used_ways = set()  # ways drawn as the outer ring of a building relation: do not draw them twice
    for el in osm_json.get("elements", []):
        if el["type"] == "relation" and ("building" in el.get("tags", {}) or "building:part" in el.get("tags", {})):
            for m in el.get("members", []):
                if m.get("type") == "way" and m.get("role") in ("outer", "", None):
                    used_ways.add(m.get("ref"))
    for el in osm_json.get("elements", []):
        tags = el.get("tags", {})
        is_part = "building:part" in tags
        if "building" not in tags and not is_part:
            continue
        if tags.get("location") == "underground" or str(tags.get("layer", "0")).startswith("-"):
            continue  # stations and passages under the street must not stand on it
        mn, top = H.building_heights(tags, level_h, default_h)
        if el["type"] == "way":
            if el["id"] in used_ways:
                continue
            g = el.get("geometry")
            if not g or len(g) < 4 or (g[0]["lat"], g[0]["lon"]) != (g[-1]["lat"], g[-1]["lon"]):
                continue
            pts = _close_fix(_geom_pts(g, frame))
            if len(pts) < 3 or abs(_ring_area(pts)) < 1.0:
                continue
            if _ring_area(pts) < 0:
                pts = pts[::-1]
            rs, rh, incl = roof_info(tags, pts, [], top, mn, roof_style)
            out.append(dict(outer=pts, holes=[], min_h=mn, h=top, tags=tags, is_part=is_part, id=el["id"],
                            roof=rs, roof_h=rh, roof_incl=incl))
        elif el["type"] == "relation":
            outers, inners = [], []
            for m in el.get("members", []):
                g = m.get("geometry")
                if m.get("type") != "way" or not g:
                    continue
                seq = [(p["lat"], p["lon"]) for p in g]
                if m.get("role") == "inner":
                    inners.append(seq)
                elif m.get("role") in ("outer", "", None):
                    outers.append(seq)
                    used_ways.add(m.get("ref"))
            o_rings = _assemble_rings(outers)
            i_rings = _assemble_rings(inners)
            locs_o = [_close_fix([frame.to_local(a, b) for a, b in r]) for r in o_rings]
            locs_i = [_close_fix([frame.to_local(a, b) for a, b in r]) for r in i_rings]
            for o in locs_o:
                if len(o) < 3 or abs(_ring_area(o)) < 1.0:
                    continue
                if _ring_area(o) < 0:
                    o = o[::-1]
                hs = []
                for i in locs_i:
                    if len(i) >= 3 and _point_in_ring(i[0], o):
                        hs.append(i[::-1] if _ring_area(i) > 0 else i)
                rs, rh, incl = roof_info(tags, o, hs, top, mn, roof_style)
                out.append(dict(outer=o, holes=hs, min_h=mn, h=top, tags=tags, is_part=is_part, id=el["id"],
                                roof=rs, roof_h=rh, roof_incl=incl))
    return _drop_parts_overlap(out)


def _interior_point(ring):
    """A point strictly inside a simple polygon: centroid of the first convex corner triangle that lies inside."""
    n = len(ring)
    for i in range(n):
        a, b, c = ring[i - 1], ring[i], ring[(i + 1) % n]
        cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        if cross <= 0:
            continue
        g = ((a[0] + b[0] + c[0]) / 3.0, (a[1] + b[1] + c[1]) / 3.0)
        if _point_in_ring(g, ring):
            return g
    return (sum(p[0] for p in ring) / n, sum(p[1] for p in ring) / n)


def _bbox(pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _drop_parts_overlap(items):
    """If a building has building:part pieces inside it, draw the parts, not the outline."""
    for i in items:
        i["stone"] = i["tags"].get("building") == "triumphal_arch" or i["tags"].get("historic") == "monument"
    parts = [i for i in items if i["is_part"]]
    if not parts:
        return items
    for p in parts:
        p["_bb"] = _bbox(p["outer"])
        p["_pt"] = _interior_point(p["outer"])
    for m in items:  # parts of a stone monument carry no tags of their own
        if m["stone"] and not m["is_part"]:
            for p in parts:
                if _point_in_ring(p["_pt"], m["outer"]):
                    p["stone"] = True
    result = []
    for b in items:
        if b["is_part"]:
            result.append(b)
            continue
        covered = False
        bb = _bbox(b["outer"])
        for p in parts:
            pb = p["_bb"]
            if pb[0] < bb[0] - 1 or pb[1] < bb[1] - 1 or pb[2] > bb[2] + 1 or pb[3] > bb[3] + 1:
                continue
            if _point_in_ring(p["_pt"], b["outer"]):
                covered = True
                break
        if not covered:
            result.append(b)
    return result
