# SPDX-License-Identifier: GPL-3.0-or-later
"""Ground imagery from any XYZ tile server the user names (their own key / licence). Download part is pure Python."""
import math
import os
import concurrent.futures
import hashlib
import urllib.request
from . import geo
from . import net

USER_AGENT = "MendboxGISMap/0.1 (Blender add-on; support@mendboxstudio.com)"
USGS_URL = "https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}"
PDOK_URL = "https://service.pdok.nl/hwh/luchtfotorgb/wmts/v1_0/Actueel_orthoHR/EPSG:3857/{z}/{x}/{y}.jpeg"
PNOA_URL = ("https://www.ign.es/wms-inspire/pnoa-ma?service=WMS&version=1.1.1&request=GetMap&layers=OI.OrthoimageCoverage"
            "&styles=&srs=EPSG:3857&bbox={bbox}&width=256&height=256&format=image/jpeg")
IGNFR_URL = ("https://data.geopf.fr/wms-r?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=ORTHOIMAGERY.ORTHOPHOTOS"
             "&STYLES=&CRS=EPSG:3857&BBOX={bbox}&WIDTH=256&HEIGHT=256&FORMAT=image/jpeg")
EOX_URL = "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/{z}/{y}/{x}.jpg"
PRESETS = {
    "EOX": EOX_URL,
    "USGS": USGS_URL,
    "PDOK": PDOK_URL,
    "PNOA": PNOA_URL,
    "IGNFR": IGNFR_URL,
}
MAX_TILES = 144
FALLBACK_ZOOM = 14  # Sentinel-2 is 10 m per pixel: nothing more to get deeper

# Free sources picked automatically from the coordinates ("AUTO").
BAYERN_URL = ("https://geoservices.bayern.de/od/wms/dop/v1/dop40?SERVICE=WMS&VERSION=1.1.1&REQUEST=GetMap&LAYERS=by_dop40c"
              "&STYLES=&SRS=EPSG:3857&BBOX={bbox}&WIDTH=256&HEIGHT=256&FORMAT=image/jpeg")
NRW_URL = ("https://www.wms.nrw.de/geobasis/wms_nw_dop?SERVICE=WMS&VERSION=1.1.1&REQUEST=GetMap&LAYERS=nw_dop_rgb"
           "&STYLES=&SRS=EPSG:3857&BBOX={bbox}&WIDTH=256&HEIGHT=256&FORMAT=image/jpeg")

SWISS_URL = "https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.swissimage/default/current/3857/{z}/{x}/{y}.jpeg"
AT_URL = "https://mapsneu.wien.gv.at/basemap/bmaporthofoto30cm/normal/google3857/{z}/{y}/{x}.jpeg"
CZ_URL = ("https://ags.cuzk.gov.cz/arcgis1/services/ORTOFOTO/MapServer/WMSServer?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=0"
          "&STYLES=&CRS=EPSG:3857&BBOX={bbox}&WIDTH=256&HEIGHT=256&FORMAT=image/jpeg")
PL_URL = ("https://mapy.geoportal.gov.pl/wss/service/PZGIK/ORTO/WMTS/StandardResolution?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER=ORTO"
          "&STYLE=default&FORMAT=image/jpeg&TILEMATRIXSET=EPSG:3857&TILEMATRIX=EPSG:3857:{z}&TILEROW={y}&TILECOL={x}")
FLANDERS_URL = ("https://geo.api.vlaanderen.be/OMW/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=OMWRGB24VL"
                "&STYLES=&CRS=EPSG:3857&BBOX={bbox}&WIDTH=256&HEIGHT=256&FORMAT=image/jpeg")

# Coarse country outlines (lon, lat). Sea is included on purpose; only the land borders matter.
_PT = [(-9.6, 36.9), (-7.4, 37.1), (-7.45, 38.1), (-6.9, 38.9), (-7.2, 39.7), (-6.95, 40.1), (-6.85, 41.0), (-6.2, 41.6),
       (-6.6, 42.0), (-8.2, 42.15), (-8.85, 42.0), (-9.6, 40.5)]
_ES = [(-9.5, 43.2), (-1.8, 43.5), (3.4, 42.5), (4.0, 41.8), (1.0, 40.6), (0.5, 38.6), (-0.8, 37.4), (-2.3, 36.4), (-5.4, 35.8),
       (-6.4, 36.5), (-7.5, 37.2), (-7.4, 38.2), (-6.9, 39.0), (-7.1, 39.7), (-6.9, 41.0), (-6.3, 41.7), (-6.6, 42.0), (-8.2, 42.1),
       (-8.9, 41.9), (-9.5, 42.5)]
_ES_ISLES = [[(1.0, 38.5), (4.5, 38.5), (4.5, 40.2), (1.0, 40.2)], [(-18.4, 27.5), (-13.2, 27.5), (-13.2, 29.5), (-18.4, 29.5)]]
_FR = [(-5.2, 48.4), (-1.6, 49.8), (1.6, 51.1), (2.6, 51.2), (4.2, 50.1), (4.9, 49.9), (5.9, 49.6), (6.4, 49.5), (7.0, 49.2), (8.3, 49.0),
       (7.6, 47.6), (7.0, 47.3), (6.1, 46.4), (6.9, 46.0), (7.1, 45.6), (6.9, 45.1), (7.0, 44.2), (7.55, 43.8), (6.9, 43.2), (3.3, 42.8),
       (3.2, 42.4), (1.7, 42.5), (0.7, 42.8), (-1.8, 43.4), (-1.6, 44.5), (-1.3, 46.0), (-2.4, 47.2), (-4.9, 47.7)]
_FR_CORSICA = [(8.4, 41.3), (9.7, 41.3), (9.7, 43.1), (8.4, 43.1)]
_IT = [(6.6, 44.0), (6.6, 45.1), (6.8, 45.8), (7.8, 45.95), (8.45, 46.45), (8.75, 46.0), (9.0, 45.83), (9.3, 46.5), (10.4, 46.55),
       (10.5, 46.95), (12.2, 47.05), (13.0, 46.65), (13.8, 46.5), (13.8, 45.6), (13.3, 45.4), (13.5, 44.3), (14.2, 43.6), (15.0, 42.6),
       (17.5, 41.5), (19.0, 40.0), (19.0, 36.4), (12.0, 35.3), (8.0, 38.3), (8.0, 41.3), (8.4, 41.3), (9.7, 41.3), (9.7, 41.0),
       (8.6, 43.0), (7.6, 43.6)]
_NL = [(3.3, 51.45), (5.0, 51.5), (5.85, 50.75), (6.1, 51.2), (6.0, 51.9), (7.05, 52.2), (7.05, 52.65), (7.2, 53.25), (7.2, 53.7), (3.3, 53.7)]
_NRW = [(5.9, 50.35), (9.5, 50.35), (9.5, 52.55), (5.9, 52.55)]
_BY = [(9.7, 47.55), (10.3, 47.3), (11.1, 47.4), (12.2, 47.65), (13.0, 47.45), (13.85, 48.5), (13.85, 50.55), (9.0, 50.55),
       (9.0, 49.7), (10.0, 49.2), (10.1, 48.4)]
_CH = [(6.0, 46.0), (6.1, 46.4), (7.0, 47.4), (7.6, 47.6), (8.6, 47.8), (9.6, 47.55), (9.5, 47.0), (10.5, 46.9), (10.5, 46.5), (9.0, 45.8),
       (8.4, 46.0), (7.1, 45.85), (6.8, 46.0)]
_AT = [(9.55, 46.9), (9.6, 47.55), (10.3, 47.3), (11.1, 47.4), (12.2, 47.65), (13.0, 47.45), (13.0, 47.7), (13.85, 48.55), (15.0, 48.95),
       (17.2, 48.85), (17.2, 47.0), (16.1, 46.6), (15.0, 46.6), (13.7, 46.5), (12.2, 47.05), (10.5, 46.85)]
_CZ = [(12.1, 50.25), (14.3, 51.05), (15.0, 51.0), (16.6, 50.2), (18.0, 50.0), (18.85, 49.5), (17.2, 48.8), (15.0, 48.95), (13.0, 48.7), (12.1, 49.1)]
_PL = [(14.1, 54.1), (18.9, 54.8), (23.5, 54.3), (24.1, 52.5), (23.5, 50.4), (22.5, 49.1), (19.0, 49.3), (15.0, 50.8), (14.6, 52.5), (14.1, 53.8)]
_FLANDERS = [(2.55, 51.08), (3.37, 51.37), (4.25, 51.38), (5.0, 51.5), (5.9, 51.0), (5.7, 50.75), (4.3, 50.78), (3.6, 50.72), (3.1, 50.77), (2.55, 50.8)]
_US = [[(-125.0, 24.4), (-66.8, 24.4), (-66.8, 49.5), (-125.0, 49.5)], [(-170.0, 51.0), (-129.0, 51.0), (-129.0, 72.0), (-170.0, 72.0)],
       [(-160.6, 18.8), (-154.7, 18.8), (-154.7, 22.4), (-160.6, 22.4)]]

# (id, outlines, template, credit); first match wins, so narrow regions come first. All free without a key.
AUTO_SOURCES = (
    ("PNOA", [_ES] + _ES_ISLES, PNOA_URL, "Imagery: PNOA (c) Instituto Geografico Nacional de Espana, CC BY 4.0 scne.es"),
    ("IGNFR", [_FR, _FR_CORSICA], IGNFR_URL, "Imagery: IGN France BD ORTHO (Licence Ouverte Etalab 2.0)"),
    ("CH", [_CH], SWISS_URL, "Imagery: swisstopo SWISSIMAGE (open government data)"),
    ("AT", [_AT], AT_URL, "Imagery: basemap.at (CC BY 4.0)"),
    ("CZ", [_CZ], CZ_URL, "Imagery: CUZK Ortofoto (CC BY 4.0)"),
    ("PL", [_PL], PL_URL, "Imagery: Geoportal.gov.pl / GUGiK orthophoto (open data)"),
    ("PDOK", [_NL], PDOK_URL, "Imagery: PDOK / Kadaster aerial photos (CC BY 4.0)"),
    ("FLANDERS", [_FLANDERS], FLANDERS_URL, "Imagery: Digitaal Vlaanderen, Orthofoto (Gratis Gebruik)"),
    ("NRW", [_NRW], NRW_URL, "Imagery: Geobasis NRW, Digitale Orthophotos (open data, dl-de/zero-2.0)"),
    ("BAYERN", [_BY], BAYERN_URL, "Imagery: Bayerische Vermessungsverwaltung, DOP40 (CC BY 4.0)"),
    ("USGS", _US, USGS_URL, "Imagery: U.S. Geological Survey (public domain)"),
)
MAX_TILES = 144


def _inside(poly, lon, lat):
    c = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            c = not c
        j = i
    return c


class ImageryError(Exception):
    pass


def plan(frame, ext, template, target_px=2048, max_zoom=17, max_tiles=MAX_TILES):
    """Pick zoom and tile range covering the +-ext metre square around the frame centre."""
    s, w, n, e = frame.bbox(ext)
    z = 2
    for z in range(max_zoom, 0, -1):
        x0, y0 = geo.lonlat_to_tile_float(n, w, z)
        x1, y1 = geo.lonlat_to_tile_float(s, e, z)
        if (x1 - x0) * 256 <= target_px * 1.5 and (int(x1) - int(x0) + 1) * (int(y1) - int(y0) + 1) <= max_tiles:
            break
    x0, y0 = geo.lonlat_to_tile_float(n, w, z)
    x1, y1 = geo.lonlat_to_tile_float(s, e, z)
    tiles = [(x, y) for y in range(int(y0), int(y1) + 1) for x in range(int(x0), int(x1) + 1)]
    return z, tiles


EOX_CREDIT = ("Imagery: EOxCloudless https://cloudless.eox.at by EOX IT Services GmbH "
              "(contains modified Copernicus Sentinel data 2016), CC BY 4.0")
def check_template(template):
    t = template.strip()
    if not (t.lower().startswith("https://") or t.lower().startswith("http://")):
        raise ImageryError("The tile address must start with https://")
    if "{bbox}" not in t and ("{z}" not in t or "{x}" not in t or "{y}" not in t):
        raise ImageryError("The tile address must contain {z}, {x} and {y} (or {bbox} for a WMS server).")
    return t


def tile_bbox_3857(z, x, y):
    """Web Mercator metres (minx, miny, maxx, maxy) of an XYZ tile, for WMS servers."""
    half = 20037508.342789244
    size = 2 * half / (2 ** z)
    return (-half + x * size, half - (y + 1) * size, -half + (x + 1) * size, half - y * size)


def tile_url(template, z, x, y):
    """Plain token replacement (no format(): braces in API keys or {s} would crash it). {bbox} = WMS Web Mercator box."""
    u = template.replace("{z}", str(z)).replace("{x}", str(x)).replace("{y}", str(y))
    if "{bbox}" in u:
        u = u.replace("{bbox}", "%.3f,%.3f,%.3f,%.3f" % tile_bbox_3857(z, x, y))
    return u


BLANK_BYTES = 1800  # a uniform white/empty 256 px JPEG or PNG is well under this; real photo tiles are several KB


def is_blank(data):
    return len(data) < BLANK_BYTES


def _download(url, cancel=None):
    err = None
    for attempt in range(3):  # government servers are sometimes slow: retry before giving up
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            return net.urlopen(req, timeout=30).read()
        except Exception as e:
            err = e
            if cancel and cancel():
                raise ImageryError("Cancelled.")
    raise ImageryError("Imagery tile download failed (%s). Check the address and your access key." % err)


def fetch(template, z, tiles, cache_dir, cancel=None, progress=None, fallback=None, stats=None):
    """Download tiles (cached on disk). Returns {(x, y): path}.
    fallback: template used for any tile the main server returns blank (outside its coverage); stats gets "blank" and "total" counts."""
    from . import osm
    template = check_template(template)
    key = hashlib.sha1(template.encode()).hexdigest()[:10]
    out = {}
    os.makedirs(cache_dir, exist_ok=True)
    paths = {t: os.path.join(cache_dir, "img_%s_%d_%d_%d.jpg" % (key, z, t[0], t[1])) for t in tiles}

    def one(t):
        x, y = t
        path = paths[t]
        if cancel and cancel():
            raise ImageryError("Cancelled.")
        failed = False
        try:
            data = _download(tile_url(template, z, x, y), cancel)
        except ImageryError:
            if not fallback or (cancel and cancel()):
                raise
            data, failed = b"", True  # one lost tile must not cost the whole photo: take it from the fallback, ask again next time
        if len(data) < 200 and not fallback:
            raise ImageryError("The imagery server returned an empty tile. Check the address.")
        is_blank_main = bool(fallback) and is_blank(data)
        if is_blank_main:
            d = max(0, z - FALLBACK_ZOOM)  # the fallback has no deep tiles: take the parent and cut our part out of it
            data = _download(tile_url(fallback, z - d, x >> d, y >> d), cancel)
            with open(path + ".fb", "w") as f:
                f.write("%d %d %d %d" % (d, x & ((1 << d) - 1), y & ((1 << d) - 1), failed))  # also marks a tile taken from the fallback, so a cached run still credits it
        with open(path + ".tmp", "wb") as f:
            f.write(data)
        os.replace(path + ".tmp", path)
        if not is_blank_main and os.path.exists(path + ".fb"):
            os.remove(path + ".fb")

    def lost(path):  # a stand-in for a failed download
        if not os.path.exists(path + ".fb"):
            return False
        with open(path + ".fb") as f:
            return f.read().split()[3:] == ["1"]

    missing = [t for t in tiles if not os.path.exists(paths[t]) or lost(paths[t])]
    if missing:
        osm.online_guard()
        # government servers answer slowly (seconds per tile): ask for several at once
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            jobs = [pool.submit(one, t) for t in missing]
            try:
                for i, job in enumerate(concurrent.futures.as_completed(jobs)):
                    job.result()
                    if progress:
                        progress(i + 1, len(missing))
            except BaseException:
                for job in jobs:
                    job.cancel()
                raise
    for t in tiles:
        if fallback and os.path.exists(paths[t] + ".fb") and stats is not None:
            stats["blank"] = stats.get("blank", 0) + 1
        out[t] = paths[t]
        if stats is not None:
            stats["total"] = stats.get("total", 0) + 1
    return out


def auto_source(lat, lon):
    """Best free imagery for these coordinates: (template, credit, non_commercial)."""
    for sid, outlines, tpl, credit in AUTO_SOURCES:
        for poly in outlines:
            if _inside(poly, lon, lat):
                return tpl, credit, False
    return EOX_URL, EOX_CREDIT, False


# Choices in the panel: (id, label). AUTO picks by coordinates, NONE paints the map, CUSTOM uses the user's address.
SOURCE_ITEMS = (
    ("AUTO", "Auto (best free photo here)"), ("PNOA", "Spain (PNOA)"), ("IGNFR", "France (IGN)"),
    ("CH", "Switzerland (swisstopo)"), ("AT", "Austria (basemap.at)"), ("CZ", "Czechia (CUZK)"),
    ("PL", "Poland (GUGiK)"), ("PDOK", "Netherlands (PDOK)"), ("FLANDERS", "Belgium (Flanders)"), ("NRW", "Germany: NRW"),
    ("BAYERN", "Germany: Bavaria"), ("USGS", "USA (USGS)"), ("EOX", "World: Sentinel-2 10 m"),
    ("NONE", "Painted map (no photo)"), ("CUSTOM", "My tile address"),
)


def named_source(key, lat, lon):
    """(template, credit) of a source picked by id, or None when the id is unknown."""
    if key == "EOX":
        return EOX_URL, EOX_CREDIT
    for sid, _outlines, tpl, credit in AUTO_SOURCES:
        if sid == key:
            return tpl, credit
    return None


def quality_plan(frame, ext, template, quality="NORMAL"):
    """Photo quality chosen in the panel -> (zoom, tiles). SHARP is one zoom deeper (4x the tiles), FAST one less."""
    top = max_zoom_for(template)
    if quality == "FAST":
        return plan(frame, ext, template, max_zoom=top - 1)
    if quality == "SHARP" and top == 18:  # only the national photos have anything finer
        return plan(frame, ext, template, target_px=4096, max_zoom=19, max_tiles=484)
    return plan(frame, ext, template, max_zoom=top)


def max_zoom_for(template):
    """National orthophotos are 10-50 cm: zoom 18 (0.5 m per pixel) keeps them sharp; deeper is too slow to download. USGS tiles stop at 16 in most places; unknown servers get 17."""
    if template == USGS_URL:
        return 16
    if template in [t for _sid, _o, t, _c in AUTO_SOURCES]:
        return 18
    return 17


def short_name(credit):
    """'Imagery: swisstopo SWISSIMAGE (open data)' -> 'swisstopo SWISSIMAGE'"""
    t = credit.replace("Imagery: ", "")
    return t.split(" (")[0].split(" - ")[0].split(",")[0].strip()
