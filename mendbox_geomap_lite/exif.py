# SPDX-License-Identifier: GPL-3.0-or-later
"""Read what a camera shot needs from a JPEG's EXIF block: GPS position, altitude, compass direction, focal length, size, orientation.
Standard library only."""
import struct

_T = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8}


def _ifd(d, base, off, bo):
    n = struct.unpack(bo + "H", d[base + off:base + off + 2])[0]
    out = {}
    for i in range(n):
        e = base + off + 2 + 12 * i
        tag, typ, cnt = struct.unpack(bo + "HHI", d[e:e + 8])
        sz = _T.get(typ, 1) * cnt
        if sz > len(d) or cnt > 100000:
            continue
        raw = d[e + 8:e + 8 + sz] if sz <= 4 else d[base + struct.unpack(bo + "I", d[e + 8:e + 12])[0]:][:sz]
        if typ == 2:
            v = raw.rstrip(b"\0").decode("latin1")
        elif typ in (3, 4, 9):
            v = list(struct.unpack(bo + {3: "H", 4: "I", 9: "i"}[typ] * cnt, raw))
        elif typ in (5, 10):
            f = struct.unpack(bo + ("II" if typ == 5 else "ii") * cnt, raw)
            v = [f[k] / f[k + 1] if f[k + 1] else 0.0 for k in range(0, len(f), 2)]
        else:
            v = list(raw)
        out[tag] = v
    return out


def read(path):
    """-> dict with any of: lat, lon, alt, direction (degrees, compass), focal, focal35, width, height, orientation, make, model.
    Missing values are left out. Raises ValueError if the file is not a JPEG with EXIF."""
    try:
        return _read(path)
    except (struct.error, IndexError, AttributeError, TypeError, KeyError):
        raise ValueError("The photo's EXIF data is damaged")


def _read(path):
    with open(path, "rb") as f:
        d = f.read(262144)
    if d[:2] != b"\xff\xd8":
        raise ValueError("Not a JPEG photo")
    i = 2
    while i + 4 < len(d):
        if d[i] != 0xFF:
            break
        mk = d[i + 1]
        ln = struct.unpack(">H", d[i + 2:i + 4])[0]
        if mk == 0xE1 and d[i + 4:i + 10] == b"Exif\0\0":
            base = i + 10
            bo = "<" if d[base:base + 2] == b"II" else ">"
            ifd0 = _ifd(d, base, struct.unpack(bo + "I", d[base + 4:base + 8])[0], bo)
            res = {}
            if 274 in ifd0:
                res["orientation"] = ifd0[274][0]
            if 271 in ifd0:
                res["make"] = ifd0[271]
            if 272 in ifd0:
                res["model"] = ifd0[272]
            if 34665 in ifd0:
                ex = _ifd(d, base, ifd0[34665][0], bo)
                if 37386 in ex:
                    res["focal"] = ex[37386][0]
                if 41989 in ex:
                    res["focal35"] = float(ex[41989][0])
                if 40962 in ex:
                    res["width"] = ex[40962][0]
                if 40963 in ex:
                    res["height"] = ex[40963][0]
            if 34853 in ifd0:
                g = _ifd(d, base, ifd0[34853][0], bo)

                def dms(v):
                    return v[0] + v[1] / 60.0 + v[2] / 3600.0
                if 2 in g and 4 in g and len(g[2]) == 3 and len(g[4]) == 3:
                    res["lat"] = dms(g[2]) * (-1 if str(g.get(1, "N")).startswith("S") else 1)
                    res["lon"] = dms(g[4]) * (-1 if str(g.get(3, "E")).startswith("W") else 1)
                if 6 in g:
                    res["alt"] = g[6][0] * (-1 if g.get(5, [0])[0] == 1 else 1)
                if 17 in g:
                    res["direction"] = g[17][0]
            return res
        if mk == 0xDA:
            break
        i += 2 + ln
    raise ValueError("The photo has no EXIF data")
