# SPDX-License-Identifier: GPL-3.0-or-later
"""Second source of building footprints: Overture Maps (includes Microsoft and Google ML footprints,
which cover villages that OpenStreetMap has not mapped). Pure Python: HTTP range requests into a
PMTiles file of vector tiles, gzip, and a small protobuf reader. No bpy here.

Licence of the data: ODbL. Attribution: (c) OpenStreetMap contributors, Overture Maps Foundation."""
import gzip
import json
import math
import os
import struct
import time
import urllib.request
from . import net

ATTRIBUTION = "Buildings: (c) OpenStreetMap contributors, Overture Maps Foundation"
CATALOG = "https://stac.overturemaps.org/catalog.json"
URL = "https://overturemaps-extras-us-west-2.s3.amazonaws.com/tiles/%s/buildings.pmtiles"
FALLBACK_RELEASE = "2026-12-16.0"
ZOOM = 14
USER_AGENT = "GISMap-Blender-addon/0.1 (open source building footprints)"


class OvertureError(Exception):
    pass


def _get(url, headers=None, timeout=40):
    req = urllib.request.Request(url, headers=dict({"User-Agent": USER_AGENT}, **(headers or {})))
    with net.urlopen(req, timeout=timeout) as r:
        return r.read()


def latest_release(cache_dir=None):
    """Release name such as 2026-12-16.0. Cached for a day; falls back to the last known one."""
    path = os.path.join(cache_dir, "overture_release.txt") if cache_dir else None
    if path and os.path.exists(path) and time.time() - os.path.getmtime(path) < 86400:
        txt = open(path).read().strip()
        if txt:
            return txt
    try:
        cat = json.loads(_get(CATALOG, timeout=20).decode("utf-8"))
        rel = cat.get("latest")
        if not rel:
            rels = [l.get("href", "") for l in cat.get("links", []) if l.get("rel") == "child"]
            rel = sorted(h.rstrip("/").split("/")[-2] for h in rels if h.rstrip("/").count("/") >= 1)[-1]
    except Exception:
        return FALLBACK_RELEASE
    if path:
        try:
            os.makedirs(cache_dir, exist_ok=True)
            open(path, "w").write(rel)
        except OSError:
            pass
    return rel


# ---- PMTiles v3 ---------------------------------------------------------------------------------------------

def _varint(b, i):
    r = s = 0
    while True:
        c = b[i]
        i += 1
        r |= (c & 127) << s
        s += 7
        if c < 128:
            return r, i


def _directory(raw):
    b = gzip.decompress(raw)
    n, i = _varint(b, 0)
    ids, p = [], 0
    for _ in range(n):
        d, i = _varint(b, i)
        p += d
        ids.append(p)
    runs = []
    for _ in range(n):
        v, i = _varint(b, i)
        runs.append(v)
    lens = []
    for _ in range(n):
        v, i = _varint(b, i)
        lens.append(v)
    offs = []
    for k in range(n):
        v, i = _varint(b, i)
        offs.append(offs[-1] + lens[k - 1] if v == 0 and k > 0 else v - 1)
    return list(zip(ids, runs, lens, offs))


def tile_id(z, x, y):
    acc = sum(4 ** t for t in range(z))
    n = 1 << z
    d, s, X, Y = 0, n // 2, x, y
    while s > 0:
        rx = 1 if X & s else 0
        ry = 1 if Y & s else 0
        d += s * s * ((3 * rx) ^ ry)
        if ry == 0:
            if rx == 1:
                X, Y = s - 1 - X, s - 1 - Y
            X, Y = Y, X
        s //= 2
    return acc + d


class PMTiles:
    def __init__(self, url, fetch=None):
        self.url = url
        self._fetch = fetch or self._range
        h = self._fetch(0, 127)
        if h[:7] != b"PMTiles" or h[7] != 3:
            raise OvertureError("Unexpected tile file format")
        q = struct.unpack_from("<8Q", h, 8)
        self.root_off, self.root_len, _mo, _ml, self.leaf_off, _ll, self.data_off, _dl = q
        self._dirs = {}

    def _range(self, off, length):
        return _get(self.url, {"Range": "bytes=%d-%d" % (off, off + length - 1)})

    def _dir(self, off, length):
        key = (off, length)
        if key not in self._dirs:
            self._dirs[key] = _directory(self._fetch(off, length))
        return self._dirs[key]

    def tile(self, z, x, y):
        """Decompressed tile bytes, or None when the tile is empty."""
        tid = tile_id(z, x, y)
        off, length = self.root_off, self.root_len
        for _ in range(4):
            ents = self._dir(off, length)
            cand = None
            for e in ents:
                if e[0] <= tid:
                    cand = e
                else:
                    break
            if cand is None:
                return None
            if cand[1] > 0:
                if tid < cand[0] + cand[1]:
                    return gzip.decompress(self._fetch(self.data_off + cand[3], cand[2]))
                return None
            off, length = self.leaf_off + cand[3], cand[2]
        return None


# ---- Mapbox vector tile decoding ------------------------------------------------------------------------------

def _fields(b):
    """Yield (field number, wire type, value) of one protobuf message."""
    i, n = 0, len(b)
    while i < n:
        k, i = _varint(b, i)
        f, w = k >> 3, k & 7
        if w == 0:
            v, i = _varint(b, i)
        elif w == 2:
            ln, i = _varint(b, i)
            v = b[i:i + ln]
            i += ln
        elif w == 1:
            v = b[i:i + 8]
            i += 8
        elif w == 5:
            v = b[i:i + 4]
            i += 4
        else:
            raise OvertureError("Bad vector tile")
        yield f, w, v


def _packed(b):
    out, i = [], 0
    while i < len(b):
        v, i = _varint(b, i)
        out.append(v)
    return out


def _zz(n):
    return (n >> 1) ^ -(n & 1)


def _value(b):
    for f, w, v in _fields(b):
        if f == 1:
            return v.decode("utf-8", "replace")
        if f == 2:
            return struct.unpack("<f", v)[0]
        if f == 3:
            return struct.unpack("<d", v)[0]
        if f in (4, 5):
            return v if v < (1 << 63) else v - (1 << 64)
        if f == 6:
            return _zz(v)
        if f == 7:
            return bool(v)
    return None


def _rings(cmds):
    rings, cur, x, y, i = [], [], 0, 0, 0
    while i < len(cmds):
        c = cmds[i]
        i += 1
        op, cnt = c & 7, c >> 3
        if op == 7:
            if cur:
                rings.append(cur)
            cur = []
            continue
        for _ in range(cnt):
            x += _zz(cmds[i])
            y += _zz(cmds[i + 1])
            i += 2
            if op == 1 and cur:
                rings.append(cur)
                cur = []
            cur.append((x, y))
    if len(cur) > 2:
        rings.append(cur)
    return rings


def _area(r):
    return sum(r[k][0] * r[(k + 1) % len(r)][1] - r[(k + 1) % len(r)][0] * r[k][1] for k in range(len(r))) / 2.0


def decode_layer(data, layer="building"):
    """List of dicts: props, polys = [[outer, hole, ...], ...] in tile pixels; plus the layer extent."""
    out, extent = [], 4096
    for f, w, v in _fields(data):
        if f != 3:
            continue
        name, feats, keys, vals = "", [], [], []
        for lf, lw, lv in _fields(v):
            if lf == 1:
                name = lv.decode("utf-8", "replace")
            elif lf == 2:
                feats.append(lv)
            elif lf == 3:
                keys.append(lv.decode("utf-8", "replace"))
            elif lf == 4:
                vals.append(_value(lv))
            elif lf == 5:
                extent = lv
        if name != layer:
            continue
        for fb in feats:
            tags, gtype, geom = [], 0, []
            for ff, fw, fv in _fields(fb):
                if ff == 2:
                    tags = _packed(fv)
                elif ff == 3:
                    gtype = fv
                elif ff == 4:
                    geom = _packed(fv)
            if gtype != 3:
                continue
            props = {}
            for k in range(0, len(tags) - 1, 2):
                if tags[k] < len(keys) and tags[k + 1] < len(vals):
                    props[keys[tags[k]]] = vals[tags[k + 1]]
            polys = []
            for r in _rings(geom):
                if len(r) < 3:
                    continue
                if _area(r) > 0 or not polys:  # exterior ring (a stray first hole starts its own polygon)
                    polys.append([r])
                else:
                    polys[-1].append(r)
            out.append(dict(props=props, polys=polys))
    return out, extent


# ---- to the same element shape as an OpenStreetMap answer -----------------------------------------------------

def _tile_ll(tx, ty, px, py, extent, z=ZOOM):
    n = 1 << z
    fx, fy = (tx + px / float(extent)) / n, (ty + py / float(extent)) / n
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * fy)))), fx * 360.0 - 180.0


def _tile_of(lat, lon, z=ZOOM):
    n = 1 << z
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return max(0, min(n - 1, x)), max(0, min(n - 1, y))


ROOF = {"gabled": "gabled", "hipped": "hipped", "flat": "flat", "skillion": "skillion", "pyramidal": "pyramidal",
        "dome": "dome", "round": "dome", "mansard": "mansard", "gambrel": "gambrel", "half_hipped": "hipped"}
CLASS = {"residential": "residential", "house": "house", "apartments": "apartments", "commercial": "commercial",
         "industrial": "industrial", "garage": "garage", "garages": "garage", "shed": "shed", "church": "church",
         "agricultural": "farm", "farm": "farm", "barn": "barn", "retail": "retail", "school": "school",
         "hospital": "hospital", "greenhouse": "greenhouse", "service": "service", "roof": "roof"}


def to_elements(features, tx, ty, extent, bbox, seen):
    s, w, n, e = bbox
    els = []
    for ft in features:
        pr = ft["props"]
        gid = pr.get("id")
        if gid in seen or pr.get("is_underground") is True:
            continue
        for poly in ft["polys"]:
            ring = [_tile_ll(tx, ty, px, py, extent) for px, py in poly[0]]
            clat = sum(p[0] for p in ring) / len(ring)
            clon = sum(p[1] for p in ring) / len(ring)
            if not (s <= clat <= n and w <= clon <= e):
                continue
            if ring[0] != ring[-1]:
                ring = ring + [ring[0]]
            tags = {"building": CLASS.get(str(pr.get("class") or ""), "yes"), "geomaplite:source": "overture"}
            if isinstance(pr.get("height"), (int, float)) and pr["height"] > 0:
                tags["height"] = "%.1f" % pr["height"]
            if isinstance(pr.get("num_floors"), (int, float)) and pr["num_floors"] > 0:
                tags["building:levels"] = str(int(pr["num_floors"]))
            if isinstance(pr.get("min_height"), (int, float)) and pr["min_height"] > 0:
                tags["min_height"] = "%.1f" % pr["min_height"]
            if pr.get("roof_shape") in ROOF:
                tags["roof:shape"] = ROOF[pr["roof_shape"]]
            holes = [[_tile_ll(tx, ty, px, py, extent) for px, py in h] for h in poly[1:]]
            gid_n = -(len(seen) + len(els) + 1)
            geom = [{"lat": a, "lon": b} for a, b in ring]
            if holes:
                members = [{"type": "way", "role": "outer", "geometry": geom}]
                for h in holes:
                    if h[0] != h[-1]:
                        h = h + [h[0]]
                    members.append({"type": "way", "role": "inner", "geometry": [{"lat": a, "lon": b} for a, b in h]})
                els.append({"type": "relation", "id": gid_n, "tags": dict(tags, type="multipolygon"), "members": members})
            else:
                els.append({"type": "way", "id": gid_n, "tags": tags, "geometry": geom})
        if gid is not None:
            seen.add(gid)
    return els


def fetch_buildings(south, west, north, east, cache_dir=None, cancel=None, progress=None):
    """OSM-shaped elements for the buildings of a box, from Overture."""
    rel = latest_release(cache_dir)
    pm = None
    x0, y1 = _tile_of(south, west)
    x1, y0 = _tile_of(north, east)
    tiles = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
    seen, els = set(), []
    for k, (x, y) in enumerate(tiles):
        if cancel and cancel():
            raise OvertureError("Cancelled.")
        if progress:
            progress(k, len(tiles))
        path = os.path.join(cache_dir, "overture_%s_%d_%d_%d.mvt" % (rel, ZOOM, x, y)) if cache_dir else None
        if path and os.path.exists(path):
            data = open(path, "rb").read()
        else:
            try:
                if pm is None:
                    pm = PMTiles(URL % rel)
                data = pm.tile(ZOOM, x, y) or b""
            except OvertureError:
                raise
            except Exception as ex:
                raise OvertureError("Could not load building footprints: %s" % ex)
            if path:
                try:
                    os.makedirs(cache_dir, exist_ok=True)
                    tmp = path + ".tmp"
                    open(tmp, "wb").write(data)
                    os.replace(tmp, path)
                except OSError:
                    pass
        if not data:
            continue
        feats, extent = decode_layer(data)
        els.extend(to_elements(feats, x, y, extent, (south, west, north, east), seen))
    return els


def merge_missing(osm_elements, extra_elements):
    """Keep extra (Overture) buildings only where OpenStreetMap has no building: no footprint of either one
    contains a centre point of the other."""
    def ring_of(el):
        if el["type"] == "way":
            return [(g["lat"], g["lon"]) for g in el.get("geometry", [])]
        for m in el.get("members", []):
            if m.get("role") == "outer" and m.get("geometry"):
                return [(g["lat"], g["lon"]) for g in m["geometry"]]
        return []

    def centre(r):
        return sum(p[0] for p in r) / len(r), sum(p[1] for p in r) / len(r)

    def inside(pt, r):
        x, y, c = pt[1], pt[0], False
        for k in range(len(r)):
            y1, x1 = r[k]
            y2, x2 = r[(k + 1) % len(r)]
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                c = not c
        return c

    cell = 0.0006
    grid = {}
    osm = []
    for el in osm_elements:
        t = el.get("tags", {})
        if "building" not in t and "building:part" not in t:
            continue
        r = ring_of(el)
        if len(r) < 3:
            continue
        osm.append(r)
        for lat, lon in r:
            grid.setdefault((int(lat / cell), int(lon / cell)), []).append(len(osm) - 1)
    out = []
    for el in extra_elements:
        r = ring_of(el)
        if len(r) < 3:
            continue
        c = centre(r)
        near = set()
        for lat, lon in r + [c]:
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    near.update(grid.get((int(lat / cell) + dy, int(lon / cell) + dx), ()))
        clash = False
        for i in near:
            o = osm[i]
            if inside(c, o) or inside(centre(o), r) or any(inside(p, o) for p in r[:-1]):
                clash = True
                break
        if not clash:
            out.append(el)
    return out
