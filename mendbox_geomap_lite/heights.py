# SPDX-License-Identifier: GPL-3.0-or-later
"""Parse OSM height tags into metres. Pure Python."""
import re

LEVEL_HEIGHT = 3.0
ROOF_LEVEL_HEIGHT = 1.5
DEFAULT_HEIGHT = 6.0

_NUM = re.compile(r"^\s*([0-9]+(?:[.,][0-9]+)?)\s*(m|meter|meters|metre|metres|ft|feet|')?\s*$", re.I)
_FEET_INCH = re.compile(r"^\s*([0-9]+)\s*'\s*([0-9]+(?:\.[0-9]+)?)?\s*\"?\s*$")


def parse_length(value):
    """'12', '12 m', '12,5', '40 ft', "40'6\"" -> metres, or None."""
    if value is None:
        return None
    s = str(value).strip()
    m = _FEET_INCH.match(s)
    if m:
        return (int(m.group(1)) * 12 + float(m.group(2) or 0)) * 0.0254
    m = _NUM.match(s)
    if not m:
        return None
    num = float(m.group(1).replace(",", "."))
    unit = (m.group(2) or "m").lower()
    if unit in ("ft", "feet", "'"):
        num *= 0.3048
    return num


def _levels(tags, key):
    v = tags.get(key)
    if v is None:
        return None
    try:
        n = float(str(v).replace(",", ".").strip())
    except ValueError:
        return None
    return n if n >= 0 else None


def building_heights(tags, level_h=LEVEL_HEIGHT, default_h=DEFAULT_HEIGHT):
    """Return (min_height, top_height) in metres. top > min always."""
    h = parse_length(tags.get("height"))
    mn = parse_length(tags.get("min_height"))
    if mn is None:
        lv = _levels(tags, "building:min_level")
        mn = lv * level_h if lv is not None else 0.0
    if h is None:
        lv = _levels(tags, "building:levels")
        if lv is not None and lv > 0:
            h = lv * level_h
        else:
            h = default_h
    if h <= mn:
        h = mn + 1.0
    return mn, h
