# SPDX-License-Identifier: GPL-3.0-or-later
"""Minimal pure-Python PNG decoder (8-bit, non-interlaced, gray/RGB/RGBA/palette-free).
Exact bytes, no colour management. Used for elevation tiles."""
import struct
import zlib


def decode(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, w = 8, [], None
    while pos < len(data):
        ln, typ = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, bd, ct, _, _, il = struct.unpack(">IIBBBBB", chunk)
            if bd != 8 or il != 0 or ct not in (0, 2, 6):
                raise ValueError("unsupported PNG (bitdepth %d, type %d, interlace %d)" % (bd, ct, il))
            ch = {0: 1, 2: 3, 6: 4}[ct]
        elif typ == b"IDAT":
            idat.append(chunk)
        elif typ == b"IEND":
            break
    raw = zlib.decompress(b"".join(idat))
    stride = w * ch
    out = bytearray(h * stride)
    prev = bytearray(stride)
    p = 0
    for y in range(h):
        f = raw[p]
        line = bytearray(raw[p + 1:p + 1 + stride])
        p += 1 + stride
        if f == 1:
            for i in range(ch, stride):
                line[i] = (line[i] + line[i - ch]) & 255
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                a = line[i - ch] if i >= ch else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 255
        elif f == 4:
            for i in range(stride):
                a = line[i - ch] if i >= ch else 0
                b = prev[i]
                c = prev[i - ch] if i >= ch else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 255
        out[y * stride:(y + 1) * stride] = line
        prev = line
    return w, h, ch, bytes(out)


def terrarium_elevation(w, h, ch, px):
    """Return list of rows of metres: (R*256 + G + B/256) - 32768."""
    rows = []
    for y in range(h):
        base = y * w * ch
        rows.append([px[base + x * ch] * 256.0 + px[base + x * ch + 1] + px[base + x * ch + 2] / 256.0 - 32768.0
                     for x in range(w)])
    return rows
