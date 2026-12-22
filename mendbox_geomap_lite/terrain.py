# SPDX-License-Identifier: GPL-3.0-or-later
"""Keyless elevation: AWS open terrain tiles (terrarium PNG). Pure Python."""
import math
import os
import urllib.request
from . import net

from . import geo, pngdec

TILE_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/%d/%d/%d.png"
USER_AGENT = "MendboxGISMap/0.1 (Blender add-on; support@mendboxstudio.com)"
ATTRIBUTION = "Elevation: Mapzen / AWS Terrain Tiles (SRTM, NED, GMTED and others)"


class TileError(Exception):
    pass


def pick_zoom(lat, half_size_m):
    """Zoom whose pixel is about 8 m or finer, capped 8..14."""
    for z in range(14, 7, -1):
        res = 156543.03 * math.cos(math.radians(lat)) / (2 ** z)
        if res >= 8.0 or z == 8:
            return z
    return 8


def load_tile(z, x, y, cache_dir=None, fetcher=None):
    path = os.path.join(cache_dir, "dem_%d_%d_%d.png" % (z, x, y)) if cache_dir else None
    if path and os.path.exists(path):
        try:
            w, h, ch, px = pngdec.decode(open(path, "rb").read())
            return pngdec.terrarium_elevation(w, h, ch, px)
        except Exception:
            os.remove(path)  # truncated or foreign file: download again
    url = TILE_URL % (z, x, y)
    try:
        if fetcher:
            data = fetcher(url)
        else:
            from . import osm
            osm.online_guard()
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            data = net.urlopen(req, timeout=30).read()
    except TileError:
        raise
    except Exception as e:
        raise TileError("Elevation tile download failed (%s). Check the internet connection." % e)
    try:
        w, h, ch, px = pngdec.decode(data)
        rows = pngdec.terrarium_elevation(w, h, ch, px)
    except Exception as e:
        raise TileError("Elevation tile is damaged (%s). Try again in a minute." % e)
    if path:
        os.makedirs(cache_dir, exist_ok=True)
        open(path + ".tmp", "wb").write(data)
        os.replace(path + ".tmp", path)
    return rows


class Elevation:
    """Bilinear sampler over the tiles that cover a bbox. Query with lat/lon."""

    def __init__(self, south, west, north, east, zoom, cache_dir=None, fetcher=None):
        self.z = zoom
        x0, y1 = geo.lonlat_to_tile_float(south, west, zoom)
        x1, y0 = geo.lonlat_to_tile_float(north, east, zoom)
        self.tx0, self.tx1 = int(math.floor(x0)) - 0, int(math.floor(x1))
        self.ty0, self.ty1 = int(math.floor(y0)), int(math.floor(y1))
        self.size = 256
        self.tiles = {}
        for tx in range(self.tx0, self.tx1 + 1):
            for ty in range(self.ty0, self.ty1 + 1):
                self.tiles[(tx, ty)] = load_tile(zoom, tx, ty, cache_dir, fetcher)

    def _px(self, gx, gy):
        # global pixel (float) -> value; clamp to loaded tiles
        gx = min(max(gx, self.tx0 * 256), (self.tx1 + 1) * 256 - 1.001)
        gy = min(max(gy, self.ty0 * 256), (self.ty1 + 1) * 256 - 1.001)
        ix, iy = int(gx), int(gy)
        fx, fy = gx - ix, gy - iy
        def v(px, py):
            return self.tiles[(px // 256, py // 256)][py % 256][px % 256]
        a = v(ix, iy) * (1 - fx) + v(ix + 1, iy) * fx if ix + 1 < (self.tx1 + 1) * 256 else v(ix, iy)
        if iy + 1 < (self.ty1 + 1) * 256 and ix + 1 < (self.tx1 + 1) * 256:
            b = v(ix, iy + 1) * (1 - fx) + v(ix + 1, iy + 1) * fx
        else:
            b = a
        return a * (1 - fy) + b * fy

    def height(self, lat, lon):
        tx, ty = geo.lonlat_to_tile_float(lat, lon, self.z)
        # pixel centres sit at +0.5
        return self._px(tx * 256 - 0.5, ty * 256 - 0.5)


def _inside(x, y, ring):
    hit = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def _edge_distance(x, y, ring):
    best = 1e18
    j = len(ring) - 1
    for i in range(len(ring)):
        ax, ay = ring[j][0], ring[j][1]
        dx, dy = ring[i][0] - ax, ring[i][1] - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1.0)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
        j = i
    return best


class FlatPlazas:
    """City squares are flat, but free elevation data sees the roofs around them and bends them into a bowl.
    Inside every large square the ground is one level (a low quantile of the data: errors there are upwards);
    a margin around it blends back to the data."""

    MIN_AREA_M2 = 1500.0
    BLEND_M = 30.0

    def __init__(self, elev, frame, rings):
        self.e, self.frame, self.plazas = elev, frame, []
        for ring in rings:
            xs, ys = [p[0] for p in ring], [p[1] for p in ring]
            area = abs(sum(ring[i - 1][0] * ring[i][1] - ring[i][0] * ring[i - 1][1] for i in range(len(ring)))) / 2.0
            if area < self.MIN_AREA_M2:
                continue
            box = (min(xs), min(ys), max(xs), max(ys))
            step = max(5.0, max(box[2] - box[0], box[3] - box[1]) / 40.0)
            zs = []
            y = box[1] + step / 2
            while y < box[3]:
                x = box[0] + step / 2
                while x < box[2]:
                    if _inside(x, y, ring):
                        zs.append(elev.height(*frame.to_geo(x, y)))
                    x += step
                y += step
            if zs:
                zs.sort()
                self.plazas.append((box, ring, zs[len(zs) // 5]))

    def height(self, lat, lon):
        h = self.e.height(lat, lon)
        if not self.plazas:
            return h
        x, y = self.frame.to_local(lat, lon)
        m = self.BLEND_M
        for (x0, y0, x1, y1), ring, level in self.plazas:
            if x0 - m <= x <= x1 + m and y0 - m <= y <= y1 + m:
                if _inside(x, y, ring):
                    return level
                d = _edge_distance(x, y, ring)
                if d < m:
                    h = level + (h - level) * (d / m)
        return h
