# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure-Python geo math. No Blender, no third-party libraries.

Local frame: metres east (x) and north (y) of an origin, equirectangular with cos(lat0).
Error stays far below 0.1 percent for areas up to a few km.
"""
import math

R_EARTH = 6371008.8  # mean earth radius, metres


class LocalFrame:
    def __init__(self, lat0, lon0):
        self.lat0 = lat0
        self.lon0 = lon0
        self._kx = math.radians(1.0) * R_EARTH * math.cos(math.radians(lat0))
        self._ky = math.radians(1.0) * R_EARTH

    def to_local(self, lat, lon):
        return ((lon - self.lon0) * self._kx, (lat - self.lat0) * self._ky)

    def to_geo(self, x, y):
        return (self.lat0 + y / self._ky, self.lon0 + x / self._kx)

    def bbox(self, half_size_m):
        """(south, west, north, east) of a square centred on the origin."""
        dlat = half_size_m / self._ky
        dlon = half_size_m / self._kx
        return (self.lat0 - dlat, self.lon0 - dlon, self.lat0 + dlat, self.lon0 + dlon)


def haversine(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R_EARTH * math.asin(math.sqrt(a))


# Web Mercator tiles (slippy map)
def lonlat_to_tile_float(lat, lon, z):
    n = 2.0 ** z
    x = (lon + 180.0) / 360.0 * n
    lat_r = math.radians(lat)
    y = (1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n
    return x, y


def tile_float_to_lonlat(x, y, z):
    n = 2.0 ** z
    lon = x / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    return lat, lon
