# SPDX-License-Identifier: GPL-3.0-or-later
"""Read geodata files with the standard library only: OSM XML (.osm), GeoJSON, Shapefile (.shp, WGS84 only).
No bpy here, so everything is testable outside Blender."""
import json
import os
import struct
import xml.etree.ElementTree as ET


def read_osm_xml(path, bbox=None):
    """.osm XML -> the same element list Overpass returns with `out body geom`.
    bbox = (south, west, north, east): keep only elements that touch it."""
    nodes, ways, rels = {}, {}, []
    for ev, el in ET.iterparse(path, events=("end",)):
        t = el.tag
        if t == "node":
            tags = {c.get("k"): c.get("v") for c in el if c.tag == "tag"}
            nodes[el.get("id")] = (float(el.get("lat")), float(el.get("lon")), tags)
            el.clear()
        elif t == "way":
            ways[el.get("id")] = ([c.get("ref") for c in el if c.tag == "nd"], {c.get("k"): c.get("v") for c in el if c.tag == "tag"})
            el.clear()
        elif t == "relation":
            rels.append(([(m.get("type"), m.get("ref"), m.get("role")) for m in el if m.tag == "member"],
                         {c.get("k"): c.get("v") for c in el if c.tag == "tag"}, el.get("id")))
            el.clear()

    def hit(lat, lon):
        return bbox is None or (bbox[0] <= lat <= bbox[2] and bbox[1] <= lon <= bbox[3])

    def geom(refs):
        out = []
        for r in refs:
            n = nodes.get(r)
            if n is None:
                return None
            out.append({"lat": n[0], "lon": n[1]})
        return out

    elements = []
    for nid, (lat, lon, tags) in nodes.items():
        if tags and hit(lat, lon):
            elements.append({"type": "node", "id": int(nid), "lat": lat, "lon": lon, "tags": tags})
    for wid, (refs, tags) in ways.items():
        g = geom(refs)
        if g and any(hit(p["lat"], p["lon"]) for p in g):
            elements.append({"type": "way", "id": int(wid), "nodes": [int(r) for r in refs], "geometry": g, "tags": tags})
    for members, tags, rid in rels:
        ms = []
        for mt, ref, role in members:
            if mt == "way" and ref in ways:
                g = geom(ways[ref][0])
                if g:
                    ms.append({"type": "way", "ref": int(ref), "role": role or "", "geometry": g})
        if ms and any(hit(p["lat"], p["lon"]) for m in ms for p in m["geometry"]):
            elements.append({"type": "relation", "id": int(rid), "members": ms, "tags": tags})
    return elements


def _geojson_geoms(g, props, out):
    t = g.get("type")
    c = g.get("coordinates")
    if t == "Point":
        out.append(("point", [[(c[0], c[1])]], props))
    elif t == "MultiPoint":
        out.append(("point", [[(p[0], p[1])] for p in c], props))
    elif t == "LineString":
        out.append(("line", [[(p[0], p[1]) for p in c]], props))
    elif t == "MultiLineString":
        out.append(("line", [[(p[0], p[1]) for p in ln] for ln in c], props))
    elif t == "Polygon":
        out.append(("polygon", [[(p[0], p[1]) for p in ring] for ring in c], props))
    elif t == "MultiPolygon":
        for poly in c:
            out.append(("polygon", [[(p[0], p[1]) for p in ring] for ring in poly], props))
    elif t == "GeometryCollection":
        for sub in g.get("geometries", []):
            _geojson_geoms(sub, props, out)


def read_geojson(path):
    """-> list of (kind, parts, props); kind point/line/polygon; parts = list of coordinate lists (lon, lat)."""
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    out = []
    if d.get("type") == "FeatureCollection":
        for ft in d.get("features", []):
            if ft.get("geometry"):
                _geojson_geoms(ft["geometry"], ft.get("properties") or {}, out)
    elif d.get("type") == "Feature":
        _geojson_geoms(d["geometry"], d.get("properties") or {}, out)
    else:
        _geojson_geoms(d, {}, out)
    return out


def _ring_area(r):
    return sum(r[i][0] * r[(i + 1) % len(r)][1] - r[(i + 1) % len(r)][0] * r[i][1] for i in range(len(r))) / 2.0


LAST_NOTE = [None]  # warning about the last shapefile's projection (datum read as WGS84, approximate ellipsoid), for the UI


def _reproject(feats, cs):
    out = []
    for kind, parts, props in feats:
        new = []
        for part in parts:
            if part:
                lat, lon = cs.to_geo([p[0] for p in part], [p[1] for p in part])
                new.append(list(zip(lon.tolist(), lat.tolist())))
            else:
                new.append(part)
        out.append((kind, new, props))
    return out


def read_shp(path):
    """Shapefile geometry (points, polylines, polygons) in degrees or any projection crs.py knows (read from the .prj, converted
    to WGS84 degrees); reads .dbf attributes if present."""
    prj = os.path.splitext(path)[0] + ".prj"
    cs = None
    LAST_NOTE[0] = None
    if os.path.exists(prj):
        from . import crs
        try:
            c = crs.from_wkt(open(prj, errors="ignore").read())
        except (crs.CRSError, ArithmeticError, ValueError) as e:
            raise ValueError(str(e) or "Cannot read the .prj file")
        cs = None if c.geographic else c
        LAST_NOTE[0] = c.note
    data = open(path, "rb").read()
    if struct.unpack(">i", data[:4])[0] != 9994:
        raise ValueError("Not a shapefile")
    attrs = _read_dbf(os.path.splitext(path)[0] + ".dbf")
    out, pos, idx = [], 100, 0
    while pos + 8 <= len(data):
        n = struct.unpack(">i", data[pos + 4:pos + 8])[0] * 2
        rec = data[pos + 8:pos + 8 + n]
        pos += 8 + n
        props = attrs[idx] if idx < len(attrs) else {}
        idx += 1
        st = struct.unpack("<i", rec[:4])[0]
        if st in (1, 11, 21):
            x, y = struct.unpack("<2d", rec[4:20])
            out.append(("point", [[(x, y)]], props))
        elif st in (8, 18, 28):
            npts = struct.unpack("<i", rec[36:40])[0]
            pts = struct.unpack("<%dd" % (2 * npts), rec[40:40 + 16 * npts])
            out.append(("point", [[(pts[2 * i], pts[2 * i + 1])] for i in range(npts)], props))
        elif st in (3, 5, 13, 15, 23, 25):
            nparts, npts = struct.unpack("<2i", rec[36:44])
            parts = list(struct.unpack("<%di" % nparts, rec[44:44 + 4 * nparts])) + [npts]
            off = 44 + 4 * nparts
            pts = struct.unpack("<%dd" % (2 * npts), rec[off:off + 16 * npts])
            rings = [[(pts[2 * i], pts[2 * i + 1]) for i in range(parts[k], parts[k + 1])] for k in range(nparts)]
            if st in (3, 13, 23):
                out.append(("line", rings, props))
            else:
                # clockwise rings are outlines, counter-clockwise are holes (shapefile rule); group holes with the last outline
                polys = []
                for r in rings:
                    if _ring_area(r) < 0 or not polys:
                        polys.append([r])
                    else:
                        polys[-1].append(r)
                for pl in polys:
                    out.append(("polygon", pl, props))
    return _reproject(out, cs) if cs is not None else out


def _codec(text):
    import codecs
    t = text.strip().lower()
    if "65001" in t or "utf" in t:
        return "utf-8"
    for cand in (t, "cp" + t if t.isdigit() else t):
        try:
            return codecs.lookup(cand).name
        except LookupError:
            pass
    return "latin1"


def _read_dbf(path):
    if not os.path.exists(path):
        return []
    d = open(path, "rb").read()
    enc = "latin1"
    cpg = os.path.splitext(path)[0] + ".cpg"
    if os.path.exists(cpg):
        enc = _codec(open(cpg, errors="ignore").read())
    n, hl, rl = struct.unpack("<IHH", d[4:12])
    fields, p = [], 32
    while d[p] != 0x0D:
        fields.append((d[p:p + 11].split(b"\0")[0].decode("latin1"), d[p + 16]))
        p += 32
    rows = []
    for i in range(n):
        rec = d[hl + i * rl:hl + (i + 1) * rl]
        o, row = 1, {}
        for name, ln in fields:
            row[name] = rec[o:o + ln].decode(enc, "replace").strip()
            o += ln
        rows.append(row)
    return rows


def height_from(props, key=""):
    """Metres from a properties dict: the chosen key, else height / HEIGHT / building:levels * 3."""
    for k in ([key] if key else []) + ["height", "HEIGHT", "Height", "h", "H", "ele", "z"]:
        v = props.get(k)
        if v not in (None, ""):
            try:
                return float(str(v).lower().replace("m", "").strip())
            except ValueError:
                pass
    for k in ("building:levels", "levels", "LEVELS", "floors"):
        v = props.get(k)
        if v not in (None, ""):
            try:
                return float(v) * 3.0
            except ValueError:
                pass
    return None
