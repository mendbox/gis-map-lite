# SPDX-License-Identifier: GPL-3.0-or-later
"""Minimal GeoTIFF reader (numpy only, ships with Blender): strips or tiles; no compression, Deflate, LZW, PackBits;
any projection listed in crs.py (geographic, Web Mercator, UTM, national Transverse Mercator, Lambert, Albers, LAEA).
For your own DEMs and orthophotos."""
import math
import struct
import zlib

import numpy as np

TYPES = {1: ("B", 1), 2: ("c", 1), 3: ("H", 2), 4: ("I", 4), 5: ("II", 8), 6: ("b", 1), 7: ("B", 1), 8: ("h", 2), 9: ("i", 4),
         10: ("ii", 8), 11: ("f", 4), 12: ("d", 8), 16: ("Q", 8)}
A = 6378137.0


class GeoTiffError(ValueError):
    pass


def _lzw(data):
    out = bytearray()
    table = [bytes([i]) for i in range(256)] + [b"", b""]
    bits, nb, acc, width = 0, 0, 0, 9
    prev = None
    pos = 0
    n = len(data)
    while True:
        while nb < width and pos < n:
            acc = (acc << 8) | data[pos]
            pos += 1
            nb += 8
        if nb < width:
            break
        code = (acc >> (nb - width)) & ((1 << width) - 1)
        nb -= width
        acc &= (1 << nb) - 1
        if code == 257:
            break
        if code == 256:
            table = table[:258]
            width = 9
            prev = None
            continue
        if prev is None:
            ent = table[code]
        else:
            ent = table[code] if code < len(table) else prev + prev[:1]
            table.append(prev + ent[:1])
        out += ent
        prev = ent
        size = len(table)
        width = 9 if size < 511 else 10 if size < 1023 else 11 if size < 2047 else 12
    return bytes(out)


def _packbits(data):
    out = bytearray()
    i = 0
    while i < len(data):
        n = data[i]
        i += 1
        if n < 128:
            out += data[i:i + n + 1]
            i += n + 1
        elif n > 128:
            out += data[i:i + 1] * (257 - n)
            i += 1
    return bytes(out)


def _read_ifd(d, bo, off):
    n = struct.unpack(bo + "H", d[off:off + 2])[0]
    tags = {}
    for i in range(n):
        e = off + 2 + 12 * i
        tag, typ, cnt = struct.unpack(bo + "HHI", d[e:e + 8])
        fmt, sz = TYPES.get(typ, ("B", 1))
        total = sz * cnt
        raw = d[e + 8:e + 8 + total] if total <= 4 else d[struct.unpack(bo + "I", d[e + 8:e + 12])[0]:][:total]
        if typ == 2:
            tags[tag] = raw.rstrip(b"\0").decode("latin1")
        elif typ in (5, 10):
            v = struct.unpack(bo + fmt[0] * (2 * cnt), raw)
            tags[tag] = [v[k] / v[k + 1] for k in range(0, len(v), 2)]
        else:
            tags[tag] = list(struct.unpack(bo + fmt * cnt, raw))
    return tags


def read_asc(path):
    """ESRI ASCII grid (.asc, optional .prj) -> same dict as read()."""
    import os
    hdr = {}
    with open(path, "r", errors="ignore") as f:
        pos = 0
        while True:
            line = f.readline()
            parts = line.split()
            if len(parts) == 2 and parts[0].replace("_", "").isalpha():
                hdr[parts[0].lower()] = float(parts[1])
            else:
                break
        rest = line + f.read()
    try:
        w, h = int(hdr["ncols"]), int(hdr["nrows"])
        cs = hdr["cellsize"] if "cellsize" in hdr else hdr["dx"]
    except KeyError:
        raise GeoTiffError("Not an ASCII grid: header ncols/nrows/cellsize missing")
    arr = np.array(rest.split(), np.float32)
    if arr.size != w * h:
        raise GeoTiffError("ASCII grid size does not match its header")
    img = arr.reshape(h, w, 1)
    if "xllcenter" in hdr:
        x0 = hdr["xllcenter"] - cs / 2.0
        ybot = hdr["yllcenter"] - cs / 2.0
    else:
        x0, ybot = hdr.get("xllcorner", 0.0), hdr.get("yllcorner", 0.0)
    epsg = None
    prj = os.path.splitext(path)[0] + ".prj"
    if os.path.exists(prj):
        from . import crs
        try:
            epsg = crs.from_wkt(open(prj, errors="ignore").read())
        except crs.CRSError as e:
            raise GeoTiffError(str(e))
    return dict(data=img, epsg=epsg, origin=(x0, ybot + h * cs), res=(cs, -cs), size=(w, h),
                nodata=hdr.get("nodata_value", -9999.0))


def _cs(e):
    from . import crs
    return crs.from_epsg(e) if isinstance(e, int) else e


def read(path):
    """-> dict(data=ndarray (h, w, bands) float32/uint8, epsg, origin (x0, y0), res (dx, dy), size (w, h))"""
    if path.lower().endswith((".asc", ".txt")):
        return read_asc(path)
    d = open(path, "rb").read()
    bo = "<" if d[:2] == b"II" else ">"
    magic = struct.unpack(bo + "H", d[2:4])[0]
    if magic != 42:
        raise GeoTiffError("BigTIFF is not supported. Re-save the file as a normal GeoTIFF")
    t = _read_ifd(d, bo, struct.unpack(bo + "I", d[4:8])[0])
    w, h = t[256][0], t[257][0]
    bps = t[258][0]
    comp = t.get(259, [1])[0]
    spp = t.get(277, [1])[0]
    fmt = t.get(339, [1])[0]
    pred = t.get(317, [1])[0]
    planar = t.get(284, [1])[0]
    if planar != 1:
        raise GeoTiffError("Separate colour planes are not supported")
    if comp not in (1, 5, 8, 32946, 32773):
        raise GeoTiffError("This compression is not supported (use none, Deflate or LZW)")
    dt = {(1, 8): "u1", (1, 16): "u2", (1, 32): "u4", (2, 8): "i1", (2, 16): "i2", (2, 32): "i4", (3, 32): "f4", (3, 64): "f8"}.get((fmt, bps))
    if dt is None:
        raise GeoTiffError("Unsupported pixel type")
    dtype = np.dtype(bo + dt)

    def unpack(buf, rw, rh):
        if comp in (8, 32946):
            buf = zlib.decompress(buf)
        elif comp == 5:
            buf = _lzw(buf)
        elif comp == 32773:
            buf = _packbits(buf)
        need = rw * rh * spp * dtype.itemsize
        buf = buf[:need].ljust(need, b"\0")
        if pred == 3:  # floating-point predictor: byte differences, byte planes, most significant first
            size = dtype.itemsize
            rows = np.frombuffer(buf, np.uint8).reshape(rh, rw * spp * size).copy()
            for k in range(spp, rows.shape[1]):
                rows[:, k] += rows[:, k - spp]
            planes = rows.reshape(rh, size, rw * spp).transpose(0, 2, 1)
            return np.ascontiguousarray(planes).view(">f%d" % size).reshape(rh, rw, spp).astype(dtype)
        a = np.frombuffer(buf, dtype).reshape(rh, rw, spp).copy()
        if pred == 2:
            a = np.cumsum(a, axis=1, dtype=a.dtype)
        return a

    img = np.zeros((h, w, spp), dtype.newbyteorder("="))
    if 324 in t:  # tiles
        tw, th = t[322][0], t[323][0]
        across = (w + tw - 1) // tw
        for i, (o, c) in enumerate(zip(t[324], t[325])):
            ty, tx = divmod(i, across)
            a = unpack(d[o:o + c], tw, th)
            y0, x0 = ty * th, tx * tw
            img[y0:y0 + th, x0:x0 + tw] = a[:min(th, h - y0), :min(tw, w - x0)]
    else:
        rps = t.get(278, [h])[0]
        for i, (o, c) in enumerate(zip(t[273], t[279])):
            y0 = i * rps
            rh = min(rps, h - y0)
            img[y0:y0 + rh] = unpack(d[o:o + c], w, rh)
    # georeferencing
    if 33550 in t and 33922 in t:
        sx, sy = t[33550][0], t[33550][1]
        i, j, _k, x, y, _z = t[33922][:6]
        x0, y0 = x - i * sx, y + j * sy
        dx, dy = sx, -sy
    elif 34264 in t:
        m = t[34264]
        x0, y0, dx, dy = m[3], m[7], m[0], m[5]
    else:
        raise GeoTiffError("The file has no georeference (not a GeoTIFF)")
    epsg = None
    keys = t.get(34735)
    if keys:
        for k in range(4, len(keys) - 3, 4):
            if keys[k] in (3072, 2048) and keys[k + 1] == 0:
                epsg = keys[k + 3]
                if keys[k] == 3072:
                    break
    nodata = None
    if 42113 in t:
        try:
            nodata = float(t[42113])
        except ValueError:
            pass
    if t.get(262, [1])[0] == 1 and spp == 1:
        pass
    # pixel-is-point rasters: the tie point is the pixel centre
    gk_raster = None
    if keys:
        for k in range(4, len(keys) - 3, 4):
            if keys[k] == 1025:
                gk_raster = keys[k + 3]
    if gk_raster == 2:
        x0 -= dx / 2.0
        y0 -= dy / 2.0
    return dict(data=img, epsg=epsg, origin=(x0, y0), res=(dx, dy), size=(w, h), nodata=nodata)


# map projection: see crs.py ---------------------------------------------------------------------------------------
def to_geo(info, X, Y):
    """Map coordinates of the file's CRS -> (lat, lon)."""
    from . import crs
    e = info["epsg"]
    if e is None:
        if abs(np.max(np.abs(X))) > 360 or abs(np.max(np.abs(Y))) > 90:
            raise GeoTiffError("Unknown projection. Re-save the file as EPSG:4326 (WGS84 longitude/latitude)")
        return np.asarray(Y), np.asarray(X)
    try:
        return _cs(e).to_geo(X, Y)
    except crs.CRSError as ex:
        raise GeoTiffError(str(ex))


def mosaic(infos):
    """Join neighbouring tiles of one grid into one image. Sampling tile by tile leaves a gap one pixel wide at every
    seam. Tiles with another projection or pixel size are returned as they are."""
    if not infos:
        return []
    first = infos[0]
    dx, dy = first["res"]
    fill = first["nodata"] if first["nodata"] is not None else -9999.0
    same, other = [], []
    for i in infos:
        ox, oy = (i["origin"][0] - first["origin"][0]) / dx, (i["origin"][1] - first["origin"][1]) / dy
        fits = (i["epsg"] == first["epsg"] and i["res"] == first["res"] and i["nodata"] == first["nodata"]
                and i["data"].shape[2] == first["data"].shape[2] and abs(ox - round(ox)) < 0.01 and abs(oy - round(oy)) < 0.01)
        (same if fits else other).append((i, int(round(ox)), int(round(oy))) if fits else i)
    if len(same) < 2:
        return infos
    x0 = min(ox for _, ox, _oy in same)
    y0 = min(oy for _, _ox, oy in same)
    w = max(ox + i["size"][0] for i, ox, _ in same) - x0
    h = max(oy + i["size"][1] for i, _, oy in same) - y0
    if w * h > 60_000_000:
        return infos
    data = np.full((h, w, first["data"].shape[2]), fill, np.float32)
    for i, ox, oy in same:
        data[oy - y0:oy - y0 + i["size"][1], ox - x0:ox - x0 + i["size"][0]] = i["data"]
    joined = dict(first, data=data, size=(w, h), nodata=fill,
                  origin=(first["origin"][0] + x0 * dx, first["origin"][1] + y0 * dy))
    return [joined] + other


class Sampler:
    """Bilinear lookups in a loaded GeoTIFF by latitude/longitude, through the file's own projection (exact)."""

    def __init__(self, info):
        self.info = info
        from . import crs
        self.cs = None
        if info["epsg"] is not None:
            try:
                self.cs = _cs(info["epsg"])
            except crs.CRSError as ex:
                raise GeoTiffError(str(ex))
        else:  # unknown CRS but degree-sized numbers: affine fit on a coarse lattice
            w, h = info["size"]
            x0, y0 = info["origin"]
            dx, dy = info["res"]
            gx = np.linspace(0, w - 1, 9)
            gy = np.linspace(0, h - 1, 9)
            PX, PY = np.meshgrid(gx, gy)
            la, lo = to_geo(info, x0 + (PX + 0.5) * dx, y0 + (PY + 0.5) * dy)
            M = np.stack([np.ravel(lo), np.ravel(la), np.ones(PX.size)], 1)
            self.mx = np.linalg.lstsq(M, np.ravel(PX), rcond=None)[0]
            self.my = np.linalg.lstsq(M, np.ravel(PY), rcond=None)[0]
        self.bounds = bounds_geo(info)

    def sample(self, lat, lon, band=0):
        info = self.info
        w, h = info["size"]
        lat = np.asarray(lat, np.float64)
        lon = np.asarray(lon, np.float64)
        if self.cs is not None:
            x, y = self.cs.from_geo(lat, lon)
            x0, y0 = info["origin"]
            dx, dy = info["res"]
            fx = (x - x0) / dx - 0.5
            fy = (y - y0) / dy - 0.5
        else:
            fx = lon * self.mx[0] + lat * self.mx[1] + self.mx[2]
            fy = lon * self.my[0] + lat * self.my[1] + self.my[2]
        data = info["data"][..., band]
        ix = np.floor(fx).astype(np.int64)
        iy = np.floor(fy).astype(np.int64)
        ok = (ix >= 0) & (iy >= 0) & (ix < w - 1) & (iy < h - 1)
        ix = np.clip(ix, 0, w - 2)
        iy = np.clip(iy, 0, h - 2)
        tx, ty = fx - ix, fy - iy
        a, b, c, d = (data[iy, ix].astype(np.float64), data[iy, ix + 1].astype(np.float64),
                      data[iy + 1, ix].astype(np.float64), data[iy + 1, ix + 1].astype(np.float64))
        if info["nodata"] is not None:
            bad = (a == info["nodata"]) | (b == info["nodata"]) | (c == info["nodata"]) | (d == info["nodata"])
        else:
            bad = np.zeros(np.shape(a), bool)
        v = a * (1 - tx) * (1 - ty) + b * tx * (1 - ty) + c * (1 - tx) * ty + d * tx * ty
        return np.where(ok & ~bad, v, np.nan)

    def height(self, lat, lon):
        """Scalar elevation in metres, or None where the file has no data."""
        v = float(self.sample(np.array([lat]), np.array([lon]))[0])
        return None if v != v else v


def bounds_geo(info):
    w, h = info["size"]
    x0, y0 = info["origin"]
    dx, dy = info["res"]
    X = np.array([x0, x0 + w * dx, x0, x0 + w * dx])
    Y = np.array([y0, y0, y0 + h * dy, y0 + h * dy])
    la, lo = to_geo(info, X, Y)
    return float(la.min()), float(lo.min()), float(la.max()), float(lo.max())
