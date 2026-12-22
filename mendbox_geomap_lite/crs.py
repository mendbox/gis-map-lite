# SPDX-License-Identifier: GPL-3.0-or-later
"""Map projections without third-party libraries (numpy only). Covers what GIS files in the wild use:

  geographic (4326 and friends), Web Mercator, World Mercator, Transverse Mercator (UTM, Gauss-Krueger, national grids),
  Lambert Conformal Conic, Albers, Lambert Azimuthal Equal Area.

Ellipsoid maths follows Snyder, "Map Projections - A Working Manual" and Karney (2011) for Transverse Mercator (mm accuracy).
Datum shifts: OSGB36 and DHDN get a 7-parameter Helmert step (a few metres). Any other datum is read as WGS84 and `note` says so.
Use `from_epsg(code)` or `from_wkt(prj_text)`; then `to_geo(x, y)` / `from_geo(lat, lon)`."""
import math
import re

import numpy as np

ELLIPSOIDS = {
    "WGS84": (6378137.0, 298.257223563),
    "GRS80": (6378137.0, 298.257222101),
    "BESSEL": (6377397.155, 299.1528128),
    "AIRY": (6377563.396, 299.3249646),
    "INTL": (6378388.0, 297.0),
    "CLARKE66": (6378206.4, 294.9786982),
    "KRASS": (6378245.0, 298.3),
}
SEC = math.pi / 648000.0  # one arc second in radians
# source datum -> WGS84, position-vector convention: tx ty tz (m), rx ry rz (arc seconds), scale (ppm)
HELMERT = {
    "OSGB36": (446.448, -125.157, 542.060, 0.1502, 0.2470, 0.8421, -20.4894),
    "DHDN": (598.1, 73.7, 418.2, 0.202, 0.045, -2.455, 6.7),
}


class CRSError(ValueError):
    pass


def _f(x):
    return x if np.ndim(x) else float(x)


class _Ell:
    def __init__(self, name):
        a, invf = ELLIPSOIDS[name]
        self.a = a
        self.f = 1.0 / invf
        self.e2 = self.f * (2 - self.f)
        self.e = math.sqrt(self.e2)


# --- projections -----------------------------------------------------------------------------------------------------
class Geographic:
    def forward(self, lat, lon):
        return np.asarray(lon, float), np.asarray(lat, float)

    def inverse(self, x, y):
        return np.asarray(y, float), np.asarray(x, float)


class WebMercator:
    R = 6378137.0

    def forward(self, lat, lon):
        lat = np.clip(np.asarray(lat, float), -85.0511287798, 85.0511287798)
        return self.R * np.radians(np.asarray(lon, float)), self.R * np.log(np.tan(math.pi / 4 + np.radians(lat) / 2))

    def inverse(self, x, y):
        x, y = np.asarray(x, float), np.asarray(y, float)
        return np.degrees(2 * np.arctan(np.exp(y / self.R)) - math.pi / 2), np.degrees(x / self.R)


class Mercator:
    """Ellipsoidal Mercator (EPSG:3395)."""

    def __init__(self, ell, lon0=0.0, fe=0.0, fn=0.0):
        self.E, self.lon0, self.fe, self.fn = ell, math.radians(lon0), fe, fn

    def forward(self, lat, lon):
        E = self.E
        p = np.radians(np.asarray(lat, float))
        s = np.sin(p)
        y = E.a * np.log(np.tan(math.pi / 4 + p / 2) * ((1 - E.e * s) / (1 + E.e * s)) ** (E.e / 2))
        return self.fe + E.a * (np.radians(np.asarray(lon, float)) - self.lon0), self.fn + y

    def inverse(self, x, y):
        E = self.E
        x, y = np.asarray(x, float), np.asarray(y, float)
        t = np.exp(-(y - self.fn) / E.a)
        p = math.pi / 2 - 2 * np.arctan(t)
        for _ in range(8):
            s = np.sin(p)
            p = math.pi / 2 - 2 * np.arctan(t * ((1 - E.e * s) / (1 + E.e * s)) ** (E.e / 2))
        return np.degrees(p), np.degrees(self.lon0 + (x - self.fe) / E.a)


class TransverseMercator:
    def __init__(self, ell, lat0, lon0, k0, fe, fn):
        self.E, self.k0, self.fe, self.fn = ell, k0, fe, fn
        self.lon0 = math.radians(lon0)
        n = ell.f / (2 - ell.f)
        self.n = n
        n2, n3, n4 = n * n, n ** 3, n ** 4
        self.A = ell.a / (1 + n) * (1 + n2 / 4 + n4 / 64)
        self.alpha = [n / 2 - 2 * n2 / 3 + 5 * n3 / 16 + 41 * n4 / 180, 13 * n2 / 48 - 3 * n3 / 5 + 557 * n4 / 1440,
                      61 * n3 / 240 - 103 * n4 / 140, 49561 * n4 / 161280]
        self.beta = [n / 2 - 2 * n2 / 3 + 37 * n3 / 96 - n4 / 360, n2 / 48 + n3 / 15 - 437 * n4 / 1440,
                     17 * n3 / 480 - 37 * n4 / 840, 4397 * n4 / 161280]
        self.delta = [2 * n - 2 * n2 / 3 - 2 * n3 + 116 * n4 / 45, 7 * n2 / 3 - 8 * n3 / 5 - 227 * n4 / 45,
                      56 * n3 / 15 - 136 * n4 / 35, 4279 * n4 / 630]
        self.xi0 = self._xi_prime(math.radians(lat0))
        self.xi0 += sum(a * math.sin(2 * (j + 1) * self.xi0) for j, a in enumerate(self.alpha))

    def _xi_prime(self, phi):
        E = self.E
        s = np.sin(phi)
        t = np.sinh(np.arctanh(s) - E.e * np.arctanh(E.e * s))
        return np.arctan(t)  # at lon = lon0

    def forward(self, lat, lon):
        E = self.E
        phi = np.radians(np.asarray(lat, float))
        dl = np.radians(np.asarray(lon, float)) - self.lon0
        s = np.sin(phi)
        t = np.sinh(np.arctanh(s) - E.e * np.arctanh(E.e * s))
        xi_p = np.arctan2(t, np.cos(dl))
        eta_p = np.arctanh(np.sin(dl) / np.sqrt(1 + t * t))
        xi, eta = xi_p.copy(), eta_p.copy()
        for j, a in enumerate(self.alpha, 1):
            xi = xi + a * np.sin(2 * j * xi_p) * np.cosh(2 * j * eta_p)
            eta = eta + a * np.cos(2 * j * xi_p) * np.sinh(2 * j * eta_p)
        return self.fe + self.k0 * self.A * eta, self.fn + self.k0 * self.A * (xi - self.xi0)

    def inverse(self, x, y):
        x, y = np.asarray(x, float), np.asarray(y, float)
        xi = (y - self.fn) / (self.k0 * self.A) + self.xi0
        eta = (x - self.fe) / (self.k0 * self.A)
        xi_p, eta_p = xi.copy(), eta.copy()
        for j, b in enumerate(self.beta, 1):
            xi_p = xi_p - b * np.sin(2 * j * xi) * np.cosh(2 * j * eta)
            eta_p = eta_p - b * np.cos(2 * j * xi) * np.sinh(2 * j * eta)
        chi = np.arcsin(np.sin(xi_p) / np.cosh(eta_p))
        phi = chi.copy()
        for j, d in enumerate(self.delta, 1):
            phi = phi + d * np.sin(2 * j * chi)
        lon = self.lon0 + np.arctan2(np.sinh(eta_p), np.cos(xi_p))
        return np.degrees(phi), np.degrees(lon)


def _m(E, phi):
    s = np.sin(phi)
    return np.cos(phi) / np.sqrt(1 - E.e2 * s * s)


def _t(E, phi):
    s = np.sin(phi)
    return np.tan(math.pi / 4 - phi / 2) / ((1 - E.e * s) / (1 + E.e * s)) ** (E.e / 2)


def _q(E, phi):
    s = np.sin(phi)
    e = E.e
    return (1 - E.e2) * (s / (1 - E.e2 * s * s) - (1 / (2 * e)) * np.log((1 - e * s) / (1 + e * s)))


class LambertConic:
    def __init__(self, ell, lat1, lat2, lat0, lon0, fe, fn, k0=1.0):
        self.E, self.fe, self.fn, self.lon0 = ell, fe, fn, math.radians(lon0)
        p1, p2, p0 = math.radians(lat1), math.radians(lat2), math.radians(lat0)
        m1, m2 = float(_m(ell, p1)), float(_m(ell, p2))
        t1, t2, t0 = float(_t(ell, p1)), float(_t(ell, p2)), float(_t(ell, p0))
        self.n = (math.log(m1) - math.log(m2)) / (math.log(t1) - math.log(t2)) if abs(p1 - p2) > 1e-10 else math.sin(p1)
        self.F = k0 * m1 / (self.n * t1 ** self.n)
        self.rho0 = ell.a * self.F * t0 ** self.n

    def forward(self, lat, lon):
        E = self.E
        rho = E.a * self.F * _t(E, np.radians(np.asarray(lat, float))) ** self.n
        th = self.n * (np.radians(np.asarray(lon, float)) - self.lon0)
        return self.fe + rho * np.sin(th), self.fn + self.rho0 - rho * np.cos(th)

    def inverse(self, x, y):
        E = self.E
        sg = 1.0 if self.n > 0 else -1.0
        xx, yy = np.asarray(x, float) - self.fe, self.rho0 - (np.asarray(y, float) - self.fn)
        rho = sg * np.hypot(xx, yy)
        t = (rho / (E.a * self.F)) ** (1 / self.n)
        th = np.arctan2(sg * xx, sg * yy)
        p = math.pi / 2 - 2 * np.arctan(t)
        for _ in range(10):
            s = np.sin(p)
            p = math.pi / 2 - 2 * np.arctan(t * ((1 - E.e * s) / (1 + E.e * s)) ** (E.e / 2))
        return np.degrees(p), np.degrees(th / self.n + self.lon0)


class Albers:
    def __init__(self, ell, lat1, lat2, lat0, lon0, fe, fn):
        self.E, self.fe, self.fn, self.lon0 = ell, fe, fn, math.radians(lon0)
        p1, p2, p0 = math.radians(lat1), math.radians(lat2), math.radians(lat0)
        m1, m2 = float(_m(ell, p1)), float(_m(ell, p2))
        q1, q2, q0 = float(_q(ell, p1)), float(_q(ell, p2)), float(_q(ell, p0))
        self.n = (m1 * m1 - m2 * m2) / (q2 - q1) if abs(p1 - p2) > 1e-10 else math.sin(p1)
        self.C = m1 * m1 + self.n * q1
        self.rho0 = ell.a * math.sqrt(self.C - self.n * q0) / self.n

    def forward(self, lat, lon):
        E = self.E
        rho = E.a * np.sqrt(self.C - self.n * _q(E, np.radians(np.asarray(lat, float)))) / self.n
        th = self.n * (np.radians(np.asarray(lon, float)) - self.lon0)
        return self.fe + rho * np.sin(th), self.fn + self.rho0 - rho * np.cos(th)

    def inverse(self, x, y):
        E = self.E
        xx, yy = np.asarray(x, float) - self.fe, self.rho0 - (np.asarray(y, float) - self.fn)
        rho = np.hypot(xx, yy)
        q = (self.C - (rho * self.n / E.a) ** 2) / self.n
        p = np.arcsin(np.clip(q / 2, -1, 1))
        for _ in range(12):
            s = np.sin(p)
            p = p + (1 - E.e2 * s * s) ** 2 / (2 * np.cos(p)) * (q / (1 - E.e2) - s / (1 - E.e2 * s * s)
                                                                    + (1 / (2 * E.e)) * np.log((1 - E.e * s) / (1 + E.e * s)))
        sg = 1.0 if self.n > 0 else -1.0
        th = np.arctan2(sg * xx, sg * yy)
        return np.degrees(p), np.degrees(th / self.n + self.lon0)


class LambertAzimuthal:
    def __init__(self, ell, lat0, lon0, fe, fn):
        self.E, self.fe, self.fn, self.lon0 = ell, fe, fn, math.radians(lon0)
        p0 = math.radians(lat0)
        self.qp = float(_q(ell, math.pi / 2))
        self.Rq = ell.a * math.sqrt(self.qp / 2)
        self.b0 = math.asin(float(_q(ell, p0)) / self.qp)
        self.D = 1.0 if abs(math.cos(self.b0)) < 1e-9 else ell.a * float(_m(ell, p0)) / (self.Rq * math.cos(self.b0))

    def forward(self, lat, lon):
        E = self.E
        b = np.arcsin(np.clip(_q(E, np.radians(np.asarray(lat, float))) / self.qp, -1, 1))
        dl = np.radians(np.asarray(lon, float)) - self.lon0
        B = self.Rq * np.sqrt(2 / (1 + math.sin(self.b0) * np.sin(b) + math.cos(self.b0) * np.cos(b) * np.cos(dl)))
        return (self.fe + B * self.D * np.cos(b) * np.sin(dl),
                self.fn + (B / self.D) * (math.cos(self.b0) * np.sin(b) - math.sin(self.b0) * np.cos(b) * np.cos(dl)))

    def inverse(self, x, y):
        E = self.E
        xx, yy = np.asarray(x, float) - self.fe, np.asarray(y, float) - self.fn
        rho = np.hypot(xx / self.D, self.D * yy)
        rho_s = np.where(rho < 1e-9, 1e-9, rho)
        C = 2 * np.arcsin(np.clip(rho_s / (2 * self.Rq), -1, 1))
        b = np.arcsin(np.clip(np.cos(C) * math.sin(self.b0) + self.D * yy * np.sin(C) * math.cos(self.b0) / rho_s, -1, 1))
        lon = self.lon0 + np.arctan2(xx * np.sin(C), self.D * rho_s * math.cos(self.b0) * np.cos(C) - self.D ** 2 * yy * math.sin(self.b0) * np.sin(C))
        e2 = E.e2
        phi = (b + (e2 / 3 + 31 * e2 ** 2 / 180 + 517 * e2 ** 3 / 5040) * np.sin(2 * b)
               + (23 * e2 ** 2 / 360 + 251 * e2 ** 3 / 3780) * np.sin(4 * b) + (761 * e2 ** 3 / 45360) * np.sin(6 * b))
        return np.degrees(phi), np.degrees(lon)


# --- datum shift -----------------------------------------------------------------------------------------------------
def _to_xyz(E, lat, lon):
    p, l = np.radians(lat), np.radians(lon)
    n = E.a / np.sqrt(1 - E.e2 * np.sin(p) ** 2)
    return n * np.cos(p) * np.cos(l), n * np.cos(p) * np.sin(l), n * (1 - E.e2) * np.sin(p)


def _from_xyz(E, X, Y, Z):
    p0 = np.hypot(X, Y)
    lat = np.arctan2(Z, p0 * (1 - E.e2))
    for _ in range(6):
        n = E.a / np.sqrt(1 - E.e2 * np.sin(lat) ** 2)
        lat = np.arctan2(Z + E.e2 * n * np.sin(lat), p0)
    return np.degrees(lat), np.degrees(np.arctan2(Y, X))


def _helmert(X, Y, Z, par, sign):
    tx, ty, tz, rx, ry, rz, s = par
    tx, ty, tz, rx, ry, rz, s = (sign * tx, sign * ty, sign * tz, sign * rx * SEC, sign * ry * SEC, sign * rz * SEC, sign * s * 1e-6)
    return (tx + (1 + s) * (X - rz * Y + ry * Z), ty + (1 + s) * (rz * X + Y - rx * Z), tz + (1 + s) * (-ry * X + rx * Y + Z))


# --- the CRS object --------------------------------------------------------------------------------------------------
class CRS:
    def __init__(self, proj, ell_name="WGS84", datum=None, unit=1.0, name="", note=None, geographic=False):
        self.proj, self.ell, self.datum, self.unit, self.name, self.note, self.geographic = proj, _Ell(ell_name), datum, unit, name, note, geographic
        self.wgs = _Ell("WGS84")

    def to_geo(self, x, y):
        """Projected metres (or degrees for a geographic CRS) -> (lat, lon) WGS84 degrees."""
        scalar = np.ndim(x) == 0 and np.ndim(y) == 0
        lat, lon = self.proj.inverse(np.asarray(x, float) * self.unit, np.asarray(y, float) * self.unit) if not self.geographic \
            else self.proj.inverse(x, y)
        if self.datum:
            X, Y, Z = _helmert(*_to_xyz(self.ell, lat, lon), HELMERT[self.datum], 1)
            lat, lon = _from_xyz(self.wgs, X, Y, Z)
        lon = (lon + 180.0) % 360.0 - 180.0
        return (float(lat), float(lon)) if scalar else (lat, lon)

    def from_geo(self, lat, lon):
        scalar = np.ndim(lat) == 0 and np.ndim(lon) == 0
        lat, lon = np.asarray(lat, float), np.asarray(lon, float)
        if self.datum:
            X, Y, Z = _helmert(*_to_xyz(self.wgs, lat, lon), HELMERT[self.datum], -1)
            lat, lon = _from_xyz(self.ell, X, Y, Z)
        x, y = self.proj.forward(lat, lon)
        if not self.geographic:
            x, y = x / self.unit, y / self.unit
        return (float(x), float(y)) if scalar else (x, y)


def _tm(code, lat0, lon0, k0, fe, fn, ell="GRS80", datum=None, name=""):
    return CRS(TransverseMercator(_Ell(ell), lat0, lon0, k0, fe, fn), ell, datum, name=name or "EPSG:%d" % code)


def from_epsg(code):
    code = int(code)
    if code in (4326, 4258, 4269, 4283, 7844, 4617, 4979, 4258):
        return CRS(Geographic(), "WGS84", name="EPSG:%d" % code, geographic=True)
    if code in (3857, 900913, 3785, 102100, 102113):
        return CRS(WebMercator(), "WGS84", name="EPSG:3857")
    if code == 3395:
        return CRS(Mercator(_Ell("WGS84")), "WGS84", name="EPSG:3395")
    if 32601 <= code <= 32660:
        return _tm(code, 0, (code - 32600) * 6 - 183, 0.9996, 500000, 0, "WGS84")
    if 32701 <= code <= 32760:
        return _tm(code, 0, (code - 32700) * 6 - 183, 0.9996, 500000, 10000000, "WGS84")
    if 25828 <= code <= 25838:
        return _tm(code, 0, (code - 25800) * 6 - 183, 0.9996, 500000, 0)
    if 26901 <= code <= 26923:
        return _tm(code, 0, (code - 26900) * 6 - 183, 0.9996, 500000, 0)
    if 28348 <= code <= 28358:  # GDA94 / MGA
        return _tm(code, 0, (code - 28300) * 6 - 183, 0.9996, 500000, 10000000)
    if 7846 <= code <= 7858:    # GDA2020 / MGA
        return _tm(code, 0, (code - 7800) * 6 - 183, 0.9996, 500000, 10000000)
    if 31466 <= code <= 31469:  # DHDN / Gauss-Krueger
        z = code - 31464
        return _tm(code, 0, z * 3, 1.0, z * 1000000 + 500000, 0, "BESSEL", "DHDN")
    if 25828 > code >= 25801:
        raise CRSError("EPSG:%d is not supported" % code)
    table = {
        3006: lambda: _tm(code, 0, 15, 0.9996, 500000, 0),                 # SWEREF99 TM
        3067: lambda: _tm(code, 0, 27, 0.9996, 500000, 0),                 # ETRS-TM35FIN
        2180: lambda: _tm(code, 0, 19, 0.9993, 500000, -5300000),          # Poland CS92
        3763: lambda: _tm(code, 39.66825833333333, -8.133108333333334, 1.0, 0, 0),   # Portugal PT-TM06
        27700: lambda: _tm(code, 49, -2, 0.9996012717, 400000, -100000, "AIRY", "OSGB36"),  # British National Grid
        2193: lambda: _tm(code, 0, 173, 0.9996, 1600000, 10000000),        # NZTM2000
        2154: lambda: CRS(LambertConic(_Ell("GRS80"), 49, 44, 46.5, 3, 700000, 6600000), "GRS80", name="EPSG:2154"),
        3034: lambda: CRS(LambertConic(_Ell("GRS80"), 35, 65, 52, 10, 4000000, 2800000), "GRS80", name="EPSG:3034"),
        3347: lambda: CRS(LambertConic(_Ell("GRS80"), 49, 77, 63.390675, -91.866667, 6200000, 3000000), "GRS80", name="EPSG:3347"),
        3035: lambda: CRS(LambertAzimuthal(_Ell("GRS80"), 52, 10, 4321000, 3210000), "GRS80", name="EPSG:3035"),
        5070: lambda: CRS(Albers(_Ell("GRS80"), 29.5, 45.5, 23, -96, 0, 0), "GRS80", name="EPSG:5070"),
        3577: lambda: CRS(Albers(_Ell("GRS80"), -18, -36, 0, 132, 0, 0), "GRS80", name="EPSG:3577"),
    }
    if code in table:
        return table[code]()
    raise CRSError("Projection EPSG:%d is not in the built-in list. Re-save the file as EPSG:4326 (WGS84) or UTM" % code)


# --- WKT (.prj of a shapefile) ---------------------------------------------------------------------------------------
_OK_DATUMS = ("WGS", "ETRS", "GRS_1980", "GRS80", "NAD_1983", "NAD83", "GDA", "SIRGAS", "RGF93", "ETRF", "PT-TM06", "ETRS89", "SWEREF99", "NZGD2000")


def _wkt_num(text, name, default=None):
    m = re.search(r'PARAMETER\["%s",\s*(-?[0-9.eE+-]+)' % re.escape(name), text, re.I)
    return float(m.group(1)) if m else default


def from_wkt(text):
    t = text.strip()
    auth = re.findall(r'AUTHORITY\["EPSG",\s*"?(\d+)"?\]\s*\]\s*$', t)
    if not re.search(r"PROJCS", t, re.I):
        if re.search(r"GEOGCS|GCS_", t, re.I):
            return CRS(Geographic(), "WGS84", name="geographic", geographic=True, note=None)
        raise CRSError("Cannot read the .prj file")
    if auth:
        try:
            return from_epsg(auth[-1])
        except CRSError:
            pass
    proj = re.search(r'PROJECTION\["([^"]+)"', t, re.I)
    if not proj:
        raise CRSError("The .prj file has no projection")
    pname = proj.group(1).lower()
    sph = re.search(r'SPHEROID\["[^"]*",\s*([0-9.]+),\s*([0-9.]+)', t, re.I)
    if sph:
        a, invf = float(sph.group(1)), float(sph.group(2))
    else:
        a, invf = ELLIPSOIDS["WGS84"]
    ell_name = min(ELLIPSOIDS, key=lambda k: abs(ELLIPSOIDS[k][0] - a) + abs(ELLIPSOIDS[k][1] - invf) * 100)
    ell = _Ell(ell_name)
    sph_note = None
    if abs(ELLIPSOIDS[ell_name][0] - a) > 1.0 or abs(ELLIPSOIDS[ell_name][1] - invf) > 0.01:
        sph_note = "The ellipsoid is not one of the built-in seven; the closest (%s) is used" % ell_name
    datum_m = re.search(r'DATUM\["([^"]+)"', t, re.I)
    dname = datum_m.group(1) if datum_m else ""
    datum, note = None, None
    if "OSGB" in dname.upper():
        datum = "OSGB36"
    elif "HAUPTDREIECK" in dname.upper() or "DHDN" in dname.upper():
        datum = "DHDN"
    elif dname and not any(k in dname.upper() for k in _OK_DATUMS):
        note = "Datum %s is read as WGS84: positions can be off by up to 100 m" % dname
    u = re.findall(r'UNIT\["[^"]*",\s*([0-9.eE+-]+)', t, re.I)
    unit = float(u[-1]) if u else 1.0
    fe = _wkt_num(t, "False_Easting", 0.0)
    fn = _wkt_num(t, "False_Northing", 0.0)
    lon0 = _wkt_num(t, "Central_Meridian", _wkt_num(t, "Longitude_Of_Center", _wkt_num(t, "Longitude_Of_Origin", 0.0)))
    lat0 = _wkt_num(t, "Latitude_Of_Origin", _wkt_num(t, "Latitude_Of_Center", 0.0))
    k0 = _wkt_num(t, "Scale_Factor", 1.0)
    p1 = _wkt_num(t, "Standard_Parallel_1", lat0)
    p2 = _wkt_num(t, "Standard_Parallel_2", p1)
    fe, fn = fe * unit, fn * unit
    if "south" in pname:
        raise CRSError("South-orientated projections are not supported. Re-save the file as EPSG:4326 (WGS84)")
    if "transverse_mercator" in pname or "gauss" in pname:
        pr = TransverseMercator(ell, lat0, lon0, k0, fe, fn)
    elif "lambert_conformal_conic" in pname:
        pr = LambertConic(ell, p1, p2, lat0, lon0, fe, fn, k0)
    elif "albers" in pname:
        pr = Albers(ell, p1, p2, lat0, lon0, fe, fn)
    elif "lambert_azimuthal_equal_area" in pname:
        pr = LambertAzimuthal(ell, lat0, lon0, fe, fn)
    elif "auxiliary_sphere" in pname:
        return CRS(WebMercator(), "WGS84", name="EPSG:3857")
    elif pname.startswith("mercator"):
        pr = Mercator(ell, lon0, fe, fn)
    else:
        raise CRSError("Projection %s is not supported. Re-save the file as EPSG:4326 (WGS84)" % proj.group(1))
    return CRS(pr, ell_name, datum, unit=unit, name=pname, note=note or sph_note)
