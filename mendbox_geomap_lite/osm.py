# SPDX-License-Identifier: GPL-3.0-or-later
"""Overpass download with disk cache and server fallback. Pure Python (urllib)."""
import hashlib
import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from . import net

USER_AGENT = "MendboxGISMap/0.1 (Blender add-on; support@mendboxstudio.com)"
SERVERS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.openstreetmap.fr/api/interpreter",
]
ROUNDS = 2
BACKOFF_S = (0.0, 4.0)
TILE_PAUSE_S = 1.0
M_PER_DEG = 111194.9


def online_guard():
    """Replaced by the Blender layer: raise OverpassError when the user switched online access off."""
MAX_HALF_SIZE_M = 1000.0


class OverpassError(Exception):
    pass


NOT_ROAD = "proposed|construction|bus_stop|platform|elevator|corridor|raceway|rest_area|services|emergency_bay"
LANDUSE = "grass|forest|meadow|recreation_ground|cemetery|village_green|flowerbed|orchard|vineyard|farmland"
LEISURE = "park|garden|pitch|playground|golf_course|common|dog_park|nature_reserve"
NATURAL = "wood|scrub|grassland|heath|beach|sand|bare_rock|wetland"


def build_query(south, west, north, east):
    bb = "%.6f,%.6f,%.6f,%.6f" % (south, west, north, east)
    return (
        "[out:json][timeout:90];"
        "(way[\"building\"](%(bb)s);way[\"building:part\"](%(bb)s);"
        "relation[\"building\"](%(bb)s);relation[\"building:part\"](%(bb)s););"
        "out body geom;"
        "("
        "way[\"highway\"][\"highway\"!~\"%(nr)s\"](%(bb)s);"
        "way[\"waterway\"~\"^(river|stream|canal|drain|riverbank)$\"](%(bb)s);"
        "way[\"natural\"=\"water\"](%(bb)s);relation[\"natural\"=\"water\"](%(bb)s);"
        "way[\"leisure\"~\"^(%(le)s)$\"](%(bb)s);relation[\"leisure\"~\"^(%(le)s)$\"](%(bb)s);"
        "way[\"landuse\"~\"^(%(lu)s)$\"](%(bb)s);relation[\"landuse\"~\"^(%(lu)s)$\"](%(bb)s);"
        "way[\"natural\"~\"^(%(na)s)$\"](%(bb)s);relation[\"natural\"~\"^(%(na)s)$\"](%(bb)s);"
        "way[\"place\"=\"square\"](%(bb)s);"
        "way[\"natural\"=\"coastline\"](%(bb)s);"
        "way[\"natural\"=\"tree_row\"](%(bb)s);"
        "node[\"natural\"=\"tree\"](%(bb)s);"
        "node[\"highway\"~\"^(street_lamp|traffic_signals|crossing|bus_stop)$\"](%(bb)s);"
        "node[\"amenity\"~\"^(bench|waste_basket|fountain|drinking_water)$\"](%(bb)s);"
        "way[\"amenity\"=\"fountain\"](%(bb)s);"
        "node[\"name\"][\"tourism\"~\"^(museum|attraction|viewpoint|hotel|gallery|artwork)$\"](%(bb)s);"
        "node[\"name\"][\"amenity\"~\"^(restaurant|cafe|bar|pharmacy|bank|hospital|school|university|place_of_worship|theatre|cinema|post_office|police|library|townhall|marketplace)$\"](%(bb)s);"
        "node[\"name\"][\"historic\"~\"^(monument|memorial|castle|church|ruins|fort)$\"](%(bb)s);"
        "way[\"barrier\"~\"^(wall|fence|retaining_wall|city_wall|hedge|guard_rail)$\"](%(bb)s);"
        "way[\"railway\"~\"^(rail|tram|light_rail|narrow_gauge|funicular|subway)$\"](%(bb)s);"
        ");"
        "out body geom;" % dict(bb=bb, nr=NOT_ROAD, le=LEISURE, lu=LANDUSE, na=NATURAL)
    )


def _cache_path(cache_dir, query):
    key = hashlib.sha1(query.encode()).hexdigest()[:20]
    return os.path.join(cache_dir, "osm_%s.json" % key)


def fetch(query, cache_dir=None, servers=None, timeout=100, max_age_s=7 * 86400, cancel=None):
    if cache_dir:
        os.makedirs(cache_dir, exist_ok=True)
        p = _cache_path(cache_dir, query)
        if os.path.exists(p) and time.time() - os.path.getmtime(p) < max_age_s:
            try:
                with open(p, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (ValueError, OSError):
                try:
                    os.remove(p)  # half-written file from an earlier crash
                except OSError:
                    pass
    online_guard()
    errors = []
    data = urllib.parse.urlencode({"data": query}).encode()
    for rnd in range(ROUNDS):
        if BACKOFF_S[rnd]:
            time.sleep(BACKOFF_S[rnd])
        errors = []
        for url in servers or SERVERS:
            if cancel and cancel():
                raise OverpassError("Cancelled.")
            host = urllib.parse.urlparse(url).netloc
            req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
            try:
                with net.urlopen(req, timeout=timeout) as r:
                    raw = r.read().decode("utf-8")
            except urllib.error.HTTPError as e:
                errors.append("%s: HTTP %d" % (host, e.code))
                continue
            except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
                errors.append("%s: %s" % (host, e))
                continue
            try:
                body = json.loads(raw)
            except ValueError:
                errors.append("%s: busy (empty answer)" % host)
                continue
            remark = str(body.get("remark", "")) if isinstance(body, dict) else ""
            if not isinstance(body, dict) or "elements" not in body or "error" in remark.lower() \
                    or "timed out" in remark.lower():
                errors.append("%s: %s" % (host, (remark or "no data")[:60]))
                continue
            if cache_dir:
                tmp = _cache_path(cache_dir, query) + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(body, f)
                os.replace(tmp, _cache_path(cache_dir, query))
            return body
    print("GIS Map: " + "; ".join(errors))
    raise OverpassError("Map servers are busy. Wait a minute and press the button again.")


def fetch_area(south, west, north, east, cache_dir=None, servers=None, tile_m=500.0, cancel=None, progress=None):
    """Download an area in tiles of about tile_m: small requests succeed more often and cache one by one."""
    import math
    mid = (south + north) / 2.0
    h_m = (north - south) * M_PER_DEG
    w_m = (east - west) * M_PER_DEG * math.cos(math.radians(mid))
    ny, nx = max(1, math.ceil(h_m / tile_m - 1e-3)), max(1, math.ceil(w_m / tile_m - 1e-3))
    seen, elements = set(), []
    asked = False
    for iy in range(ny):
        for ix in range(nx):
            s = south + (north - south) * iy / ny
            n = south + (north - south) * (iy + 1) / ny
            w = west + (east - west) * ix / nx
            e = west + (east - west) * (ix + 1) / nx
            if cancel and cancel():
                raise OverpassError("Cancelled.")
            if progress:
                progress(iy * nx + ix, ny * nx)
            q = build_query(s, w, n, e)
            cached = bool(cache_dir) and os.path.exists(_cache_path(cache_dir, q))
            if asked and not cached:
                time.sleep(TILE_PAUSE_S)  # be polite to the public servers
            part = fetch(q, cache_dir=cache_dir, servers=servers, cancel=cancel)
            asked = asked or not cached
            for el in part["elements"]:
                key = (el["type"], el["id"])
                if key not in seen:
                    seen.add(key)
                    elements.append(el)
    return {"elements": elements}
