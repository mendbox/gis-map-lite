# SPDX-License-Identifier: GPL-3.0-or-later
"""JPEG/PNG with a world file (.jgw/.pgw/.wld) and an optional .prj, turned into the same dict geotiff.read returns."""
import os

import bpy
import numpy as np

from . import crs, geotiff

EXTS = {".jpg": (".jgw", ".jpgw", ".wld"), ".jpeg": (".jgw", ".jpegw", ".wld"), ".png": (".pgw", ".pngw", ".wld")}


def is_world_image(path):
    return os.path.splitext(path)[1].lower() in EXTS


def parse(text):
    """Six numbers of a world file -> (origin of the top-left corner, pixel size)."""
    try:
        a, d, b, e, c, f = [float(v.replace(",", ".")) for v in text.split()[:6]]
    except ValueError:
        raise geotiff.GeoTiffError("The world file must hold six numbers")
    if d or b:
        raise geotiff.GeoTiffError("Rotated world files are not supported. Re-save the image north up")
    if not a or not e:
        raise geotiff.GeoTiffError("The world file has a zero pixel size")
    return (c - a / 2.0, f - e / 2.0), (a, e)


def _sidecar(path, suffixes):
    base = os.path.splitext(path)[0]
    for s in suffixes:
        for p in (base + s, base + s.upper()):
            if os.path.exists(p):
                return p
    return None


def read(path):
    """Main thread only: the pixels are decoded by Blender."""
    wf = _sidecar(path, EXTS[os.path.splitext(path)[1].lower()])
    if wf is None:
        raise geotiff.GeoTiffError("No world file next to the picture (%s)" % " / ".join(EXTS[os.path.splitext(path)[1].lower()]))
    with open(wf, encoding="latin-1") as fh:
        origin, res = parse(fh.read())
    epsg = None
    prj = _sidecar(path, (".prj",))
    if prj:
        with open(prj, encoding="latin-1") as fh:
            try:
                epsg = crs.from_wkt(fh.read())
            except crs.CRSError as ex:
                raise geotiff.GeoTiffError(str(ex))
    try:
        img = bpy.data.images.load(path)
    except RuntimeError as ex:
        raise geotiff.GeoTiffError("Cannot read the picture: %s" % ex)
    try:
        w, h = img.size
        ch = img.channels
        px = np.empty(w * h * ch, np.float32)
        img.pixels.foreach_get(px)
    finally:
        bpy.data.images.remove(img)
    data = (np.clip(px.reshape(h, w, ch)[::-1, :, :3], 0, 1) * 255.0 + 0.5).astype(np.uint8)
    return dict(data=data, epsg=epsg, origin=origin, res=res, size=(w, h), nodata=None)
