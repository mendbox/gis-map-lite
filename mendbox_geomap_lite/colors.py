# SPDX-License-Identifier: GPL-3.0-or-later
"""Wall colours: OSM building:colour tags, else a pastel plaster picked from the building id. Pure Python."""
NAMED = {
    "white": (0.95, 0.94, 0.90), "grey": (0.62, 0.62, 0.62), "gray": (0.62, 0.62, 0.62), "red": (0.72, 0.28, 0.22),
    "yellow": (0.93, 0.80, 0.42), "brown": (0.50, 0.36, 0.25), "beige": (0.90, 0.84, 0.70), "green": (0.45, 0.62, 0.42),
    "blue": (0.45, 0.58, 0.78), "black": (0.18, 0.18, 0.19), "orange": (0.88, 0.58, 0.32), "pink": (0.92, 0.70, 0.68),
    "tan": (0.82, 0.70, 0.52), "cream": (0.96, 0.92, 0.78), "lightgrey": (0.78, 0.78, 0.78), "lightgray": (0.78, 0.78, 0.78),
    "darkgrey": (0.38, 0.38, 0.38), "darkgray": (0.38, 0.38, 0.38), "ivory": (0.97, 0.95, 0.85), "gold": (0.85, 0.70, 0.30),
    "maroon": (0.50, 0.20, 0.20), "salmon": (0.93, 0.60, 0.52), "terracotta": (0.78, 0.45, 0.33), "silver": (0.75, 0.75, 0.76),
}
PLASTER = [(0.93, 0.89, 0.78), (0.90, 0.74, 0.55), (0.88, 0.62, 0.52), (0.82, 0.85, 0.78), (0.94, 0.82, 0.50),
           (0.78, 0.80, 0.84), (0.96, 0.94, 0.89), (0.85, 0.70, 0.62), (0.90, 0.86, 0.72), (0.72, 0.78, 0.70)]


def parse_color(text):
    if not text:
        return None
    t = text.strip().lower().replace(" ", "").replace("_", "")
    if t in NAMED:
        return NAMED[t]
    if t.startswith("#") and len(t) in (4, 7):
        try:
            if len(t) == 4:
                t = "#" + "".join(c * 2 for c in t[1:])
            return tuple(int(t[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
        except ValueError:
            return None
    return None


def wall_color(tags, bid):
    """Linear RGBA for the walls of one building."""
    c = parse_color(tags.get("building:colour") or tags.get("colour"))
    if c is None:
        c = PLASTER[(bid * 2654435761 >> 8) % len(PLASTER)]
    return tuple(v ** 2.2 for v in c) + (1.0,)


def roof_tint(tags, bid):
    """RGBA for the roof material. alpha 1 = colour from the roof:colour tag; alpha 0 = tile colour multiplier."""
    c = parse_color(tags.get("roof:colour"))
    if c is not None:
        return tuple(v ** 2.2 for v in c) + (1.0,)
    h = (bid * 2654435761) & 0xFFFFFFFF
    u1, u2, u3 = ((h >> 4) & 255) / 255.0, ((h >> 12) & 255) / 255.0, ((h >> 20) & 255) / 255.0
    v = 0.82 + 0.34 * u1
    return (v * (0.92 + 0.16 * u2), v * (0.95 + 0.10 * u3), v * (0.90 + 0.20 * u2), 0.0)
