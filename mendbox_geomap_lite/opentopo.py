# SPDX-License-Identifier: GPL-3.0-or-later
"""OpenTopography global DEM download (free API key from opentopography.org). No bpy: testable outside Blender."""
import os
import urllib.error
import urllib.parse
import urllib.request
from . import net

from . import geo

BASE = "https://portal.opentopography.org/API/globaldem"
BASE_USGS = "https://portal.opentopography.org/API/usgsdem"
USER_AGENT = "GISMap-Blender-addon"

# (id, label, description)
SOURCES = (
    ("EU_DTM", "Europe bare ground 30 m", "Europe only, 30 m, ground without roofs and trees. Best for European towns"),
    ("COP30", "Copernicus 30 m", "Global, 30 m, surface model. Good default"),
    ("COP90", "Copernicus 90 m", "Global, 90 m. Smaller, for big areas"),
    ("NASADEM", "NASADEM 30 m", "Global, 30 m, reprocessed SRTM"),
    ("SRTMGL1", "SRTM 30 m", "Near-global, 30 m"),
    ("AW3D30", "ALOS AW3D30", "Global, 30 m, good in mountains"),
    ("USGS10m", "USGS 10 m (USA)", "United States only, 10 m"),
)


class OpenTopoError(RuntimeError):
    pass


def url(south, west, north, east, demtype, key):
    q = dict(south="%.6f" % south, north="%.6f" % north, west="%.6f" % west, east="%.6f" % east,
             outputFormat="GTiff", API_Key=key)
    if demtype == "USGS10m":  # US 3DEP has its own endpoint and parameter name
        q["datasetName"] = demtype
        return BASE_USGS + "?" + urllib.parse.urlencode(q)
    q["demtype"] = demtype
    return BASE + "?" + urllib.parse.urlencode(q)


def best_for(lat, lon):
    """Bare-ground model where there is one, else Copernicus."""
    return "EU_DTM" if 34.0 <= lat <= 72.0 and -11.0 <= lon <= 32.0 else "COP30"


def fetch(lat, lon, half_m, key, demtype, cache_dir, cancel=None, opener=None):
    """Download the DEM square around (lat, lon) as a GeoTIFF; returns the file path (cached, key not in the name)."""
    key = (key or "").strip()
    if not key:
        raise OpenTopoError("Enter your OpenTopography API key (free at opentopography.org)")
    if demtype not in [s[0] for s in SOURCES]:
        raise OpenTopoError("Unknown OpenTopography source: %s" % demtype)
    s, w, n, e = geo.LocalFrame(lat, lon).bbox(half_m + 200.0)
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, "opentopo_%s_%.4f_%.4f_%.4f_%.4f.tif" % (demtype, s, w, n, e))
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        return path
    if cancel and cancel():
        raise OpenTopoError("Cancelled.")
    req = urllib.request.Request(url(s, w, n, e, demtype, key), headers={"User-Agent": USER_AGENT})
    try:
        r = (opener or net.urlopen)(req, timeout=120)
        data = r.read()
    except urllib.error.HTTPError as ex:
        body = ""
        try:
            body = ex.read(300).decode("utf-8", "ignore").strip()
        except Exception:
            pass
        if ex.code in (401, 403):
            raise OpenTopoError("OpenTopography refused the API key (check it, or the daily limit is used up)")
        raise OpenTopoError("OpenTopography error %s %s" % (ex.code, body[:150]))
    except (urllib.error.URLError, OSError) as ex:
        raise OpenTopoError("Cannot reach OpenTopography: %s" % ex)
    if data[:2] not in (b"II", b"MM"):  # an error page, not a TIFF
        raise OpenTopoError("OpenTopography answered: %s" % data[:150].decode("utf-8", "ignore").strip())
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return path


CREDITS = {
    "EU_DTM": "Continental Europe DTM (OpenGeoHub), CC BY 4.0",
    "COP30": "Contains Copernicus DEM GLO-30 data (c) DLR e.V. 2010-2014 and (c) Airbus Defence and Space GmbH 2014-2018, provided under COPERNICUS by the EU and ESA",
    "COP90": "Contains Copernicus DEM GLO-90 data (c) DLR e.V. 2010-2014 and (c) Airbus Defence and Space GmbH 2014-2018, provided under COPERNICUS by the EU and ESA",
    "AW3D30": "ALOS World 3D 30 m (c) JAXA",
}


def credit(demtype):
    return "Elevation via OpenTopography: " + CREDITS.get(demtype, {"NASADEM": "NASADEM (NASA JPL)", "SRTMGL1": "SRTM (NASA/USGS)", "USGS10m": "USGS 3DEP"}.get(demtype, demtype))
