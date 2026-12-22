# SPDX-License-Identifier: GPL-3.0-or-later
"""Build Blender objects from pure-Python data. Needs bpy."""
import bpy
import bmesh
from .roofs import Roof
from . import colors
from mathutils import Vector
from mathutils.geometry import tessellate_polygon


def _ground_at(elev, frame, x, y):
    lat, lon = frame.to_geo(x, y)
    return elev.height(lat, lon)


def build_terrain(frame, elev, half, step=8.0, name="GIS Map Terrain"):
    import math
    n = max(2, math.ceil(2 * half / step) + 1)
    step = 2 * half / (n - 1)
    verts = []
    for j in range(n):
        for i in range(n):
            x = -half + i * step
            y = -half + j * step
            verts.append((x, y, _ground_at(elev, frame, x, y)))
    faces = []
    for j in range(n - 1):
        for i in range(n - 1):
            a = j * n + i
            faces.append((a, a + 1, a + n + 1, a + n))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    for p in me.polygons:
        p.use_smooth = True
    uv = me.uv_layers.new(name="UVMap")  # ground map covers the whole terrain square: u,v = position / extent
    ext2 = 2.0 * half
    for li, loop in enumerate(me.loops):
        x, y, _ = verts[loop.vertex_index]
        uv.data[li].uv = ((x + half) / ext2, (y + half) / ext2)
    ob = bpy.data.objects.new(name, me)
    return ob


def build_trees(points, frame, elev, name="GIS Map Trees"):
    """Simple low-poly trees (trunk + cone crown), sizes vary deterministically."""
    import math
    bm = bmesh.new()
    n = 7
    for i, (x, y) in enumerate(points):
        z = _ground_at(elev, frame, x, y)
        k = 0.75 + 0.5 * ((i * 2654435761) % 1000) / 1000.0
        r, h, th, tr = 2.0 * k, 5.5 * k, 2.2 * k, 0.22 * k
        tb = [bm.verts.new((x + tr * math.cos(2 * math.pi * j / 4), y + tr * math.sin(2 * math.pi * j / 4), z)) for j in range(4)]
        tt = [bm.verts.new((x + tr * math.cos(2 * math.pi * j / 4), y + tr * math.sin(2 * math.pi * j / 4), z + th)) for j in range(4)]
        for j in range(4):
            f = bm.faces.new((tb[j], tb[(j + 1) % 4], tt[(j + 1) % 4], tt[j]))
            f.material_index = 0
        rim = [bm.verts.new((x + r * math.cos(2 * math.pi * j / n), y + r * math.sin(2 * math.pi * j / n), z + th * 0.8)) for j in range(n)]
        top = bm.verts.new((x, y, z + th * 0.8 + h))
        for j in range(n):
            f = bm.faces.new((rim[j], rim[(j + 1) % n], top))
            f.material_index = 1
        bm.faces.new(rim[::-1]).material_index = 1
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = False
    return bpy.data.objects.new(name, me)


def build_labels(labels, frame, elev, half, coll, mat):
    """Street names as flat text lying on the ground. Each text follows the slope of its street and is lifted
    clear of every bump under it."""
    import math
    from mathutils import Matrix, Vector
    made = 0
    for name, x, y, ang, length, width in labels:
        if abs(x) > half or abs(y) > half:
            continue
        size = max(4.0, min(9.0, width * 0.9))
        span = max(8.0, min(length, size * 0.62 * len(name)))
        dx, dy = math.cos(ang), math.sin(ang)
        z_a = _ground_at(elev, frame, x - dx * span / 2, y - dy * span / 2)
        z_b = _ground_at(elev, frame, x + dx * span / 2, y + dy * span / 2)
        slope = (z_b - z_a) / span
        # side slope across the street, to tilt the text with the ground
        z_l = _ground_at(elev, frame, x - dy * 3.0, y + dx * 3.0)
        z_r = _ground_at(elev, frame, x + dy * 3.0, y - dx * 3.0)
        side = (z_l - z_r) / 6.0
        zc = (z_a + z_b) / 2.0
        lift = 0.0
        for k in range(9):  # highest bump of the ground above the straight line under the text
            t = (k / 8.0 - 0.5) * span
            for off in (-size * 0.5, 0.0, size * 0.5):
                zz = _ground_at(elev, frame, x + dx * t - dy * off, y + dy * t + dx * off)
                lift = max(lift, zz - (zc + slope * t + side * off))
        xa = Vector((dx, dy, slope)).normalized()
        n = Vector((-slope * dx - side * -dy, -slope * dy - side * dx, 1.0)).normalized()
        ya = n.cross(xa).normalized()
        xa = ya.cross(n).normalized()
        rot = Matrix((xa, ya, n)).transposed()
        cu = bpy.data.curves.new("lbl", "FONT")
        cu.body = name
        cu.align_x = "CENTER"
        cu.align_y = "CENTER"
        cu.size = size
        cu.materials.append(mat)
        ob = bpy.data.objects.new("Street: " + name, cu)
        ob.rotation_euler = rot.to_euler()
        ob.location = Vector((x, y, zc)) + n * (lift + 0.8)
        coll.objects.link(ob)
        made += 1
    return made


MAT_WALL, MAT_ROOF, MAT_FLAT, MAT_CHIM, MAT_BRONZE = 0, 1, 2, 3, 4


def _monument(tags):
    return (tags.get("memorial") in ("statue", "monument", "war_memorial", "sculpture", "bust")
            or tags.get("artwork_type") in ("statue", "sculpture", "bust")
            or tags.get("historic") in ("memorial", "monument"))


def _figure(bm, b, zbase, made):
    """Statue on its pedestal: a taller narrow bronze block (horse and rider as one shape)."""
    o = b["outer"]
    cx = sum(p[0] for p in o) / len(o)
    cy = sum(p[1] for p in o) / len(o)
    r = 0.22 * max(2.0, min(max(p[0] for p in o) - min(p[0] for p in o), max(p[1] for p in o) - min(p[1] for p in o)))
    z0, z1 = zbase + 3.9, zbase + 3.9 + 4.2
    v = [bm.verts.new((cx + dx * r, cy + dy * r * 0.45, zz)) for zz, k in ((z0, 1.0), (z1, 0.55)) for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    for q in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        try:
            f = bm.faces.new([v[i] for i in q])
        except ValueError:
            continue
        f.material_index = MAT_BRONZE
        made.append(f)


def _inside(poly, x, y):
    c = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
    return c


def _chimneys(bm, b, key, info, made, uvl):
    """1-2 small brick chimneys on pitched roofs, placed by a fixed hash so a rebuild looks the same."""
    roof, z1, ridge = info
    outer = b["outer"]
    xs = [p[0] for p in outer]
    ys = [p[1] for p in outer]
    area = (max(xs) - min(xs)) * (max(ys) - min(ys))
    h = (key * 2654435761) & 0xFFFFFFFF
    if area < 45 or (h & 7) < 3:
        return
    count = 1 if area < 160 else 2
    for k in range(count):
        for tries in range(6):
            hh = ((h >> 3) * (31 + k * 17 + tries * 7) + tries * 977) & 0xFFFFFF
            fx = 0.3 + 0.4 * ((hh & 255) / 255.0)
            fy = 0.3 + 0.4 * (((hh >> 8) & 255) / 255.0)
            x = min(xs) + (max(xs) - min(xs)) * fx
            y = min(ys) + (max(ys) - min(ys)) * fy
            if _inside(outer, x, y) and all(_inside(outer, x + dx, y + dy) for dx, dy in ((0.5, 0), (-0.5, 0), (0, 0.5), (0, -0.5))):
                zr = z1 + roof.z_at(x, y)
                top = min(zr + 1.6, z1 + ridge + 0.9)
                if top < zr + 0.5:
                    break
                v = [bm.verts.new((x + dx, y + dy, zz)) for zz in (zr - 0.6, top) for dx, dy in ((-0.3, -0.3), (0.3, -0.3), (0.3, 0.3), (-0.3, 0.3))]
                for q in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
                    try:
                        f = bm.faces.new([v[i] for i in q])
                    except ValueError:
                        continue
                    f.material_index = MAT_CHIM
                    for lp in f.loops:
                        lp[uvl].uv = (0.0, 0.0)
                    made.append(f)
                break


def build_buildings(items, frame, elev, name="GIS Map Buildings", roof_color=None):
    bm = bmesh.new()
    uvl = bm.loops.layers.uv.new("UVMap")
    coll_ = bm.loops.layers.float_color.new("Col")  # wall colour per building
    rtint = bm.loops.layers.float_color.new("RoofTint")  # roof tile tone or the roof:colour tag
    made = []

    def make_face(vs, mat, uvs=None):
        keep = [i for i, v in enumerate(vs) if v is not vs[i - 1]]  # drop repeated vertices (merged by rounding)
        if len(keep) < len(vs):
            vs = [vs[i] for i in keep]
            uvs = [uvs[i] for i in keep] if uvs else None
        if len(vs) < 3 or len(set(id(v) for v in vs)) < len(vs):
            return
        try:
            f = bm.faces.new(vs)
        except ValueError:
            return
        made.append(f)
        f.material_index = mat
        if uvs:
            for lp, uv in zip(f.loops, uvs):
                lp[uvl].uv = uv

    last = [None]
    basez = [None]

    def one(b, pitched):
        last[0] = None
        basez[0] = None
        outer, holes = b["outer"], b["holes"]
        pts = outer[:] + [p for h in holes for p in h]
        base = min(_ground_at(elev, frame, x, y) for x, y in pts)
        basez[0] = base
        z0 = base + b["min_h"]
        zb = z0 if b["min_h"] > 0.0 else base - 0.5
        rings = [outer] + holes
        polys = [[Vector((x, y, 0.0)) for x, y in r] for r in rings]
        tris = tessellate_polygon(polys)
        if holes and len(tris) < (len(pts) - 2 + 2 * len(holes)) * 0.95:
            # holes touch the outline or each other: tessellation lost triangles, so draw the block without holes
            rings = [outer]
            polys = polys[:1]
            tris = tessellate_polygon(polys)
        flat = [tuple(p) for r in rings for p in r]  # exact floats, not Blender's float32
        roof = None
        if pitched and b.get("roof", "flat") != "flat":
            roof = Roof(outer, b["roof"], b.get("roof_h"))
            if not roof.ok:
                roof = None
        cache = {}
        prec = 3 if roof is not None else 7

        def vert(x, y, z):
            k = (round(x, prec), round(y, prec), round(z, prec))
            v = cache.get(k)
            if v is None:
                v = cache[k] = bm.verts.new((x, y, z))
            return v

        for t in tris:  # floor
            make_face([vert(*flat[t[2]], zb), vert(*flat[t[1]], zb), vert(*flat[t[0]], zb)], MAT_WALL)
        if roof is None:
            z1 = base + b["h"]
            for t in tris:
                make_face([vert(*flat[t[0]], z1), vert(*flat[t[1]], z1), vert(*flat[t[2]], z1)], MAT_FLAT)
            ztop = lambda x, y: z1
            ring_pts = lambda a, c: [a, c]
        else:
            avail = max(b["h"] - b["min_h"] - 2.0, 1.0) if b.get("roof_incl") else 9.0
            if roof.t * roof.W > avail:
                roof.t = avail / roof.W  # tagged roof can not be taller than the building
                roof.sin = roof.t / (1 + roof.t * roof.t) ** 0.5
            ridge = roof.t * roof.W
            z1 = base + b["h"] - (ridge if b.get("roof_incl") else 0.0)
            z1 = max(z1, z0 + 2.0)
            ztop = lambda x, y: z1 + roof.z_at(x, y)
            last[0] = (roof, z1, ridge)
            ring_pts = roof.edge_points
            for t in tris:
                for piece, k in roof.pieces([flat[t[0]], flat[t[1]], flat[t[2]]]):
                    vs, uvs = [], []
                    for (x, y) in piece:
                        z = z1 + roof.z_at(x, y)
                        vs.append(vert(x, y, z))
                        uvs.append(roof.uv(k, x, y, z - z1))
                    make_face(vs, MAT_ROOF, uvs)
        for r in rings:  # walls: one polygon per outline edge, its top follows the roof
            n = len(r)
            for i in range(n):
                a, c = r[i], r[(i + 1) % n]
                seg = ring_pts(a, c)
                dl = ((c[0] - a[0]) ** 2 + (c[1] - a[1]) ** 2) ** 0.5
                top = list(reversed(seg))
                uvs = [(0.0, 0.0), (dl, 0.0)] + [(((x - a[0]) ** 2 + (y - a[1]) ** 2) ** 0.5, ztop(x, y) - zb) for x, y in top]
                make_face([vert(a[0], a[1], zb), vert(c[0], c[1], zb)] + [vert(x, y, ztop(x, y)) for x, y in top], MAT_WALL, uvs)

    def cornice(b, zeave, base):
        """Stone band under the eaves of the outer wall: one closed box per edge, so the mesh stays watertight."""
        r = b["outer"]
        n = len(r)
        area = sum(r[i][0] * r[(i + 1) % n][1] - r[(i + 1) % n][0] * r[i][1] for i in range(n))
        sg = 1.0 if area > 0 else -1.0  # CCW ring: outside is to the right of each edge
        zt, zlo, out = zeave, zeave - 0.35, 0.28
        for i in range(n):
            (x0, y0), (x1, y1) = r[i], r[(i + 1) % n]
            dl = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
            if dl < 3.0:
                continue
            nx, ny = sg * (y1 - y0) / dl * out, -sg * (x1 - x0) / dl * out
            P = [(x0, y0), (x1, y1), (x1 + nx, y1 + ny), (x0 + nx, y0 + ny)]
            lo = [bm.verts.new((x, y, zlo)) for x, y in P]
            hi = [bm.verts.new((x, y, zt)) for x, y in P]
            for q in ((0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)):
                vs = [(lo + hi)[k] for k in q]
                try:
                    f = bm.faces.new(vs)
                except ValueError:
                    continue
                f.material_index = MAT_FLAT
                made.append(f)

    def _box(c, t, n, w, d, z0, z1):
        """Closed box: centre c on the wall, w along tangent t, d out along normal n."""
        P = [(c[0] - t[0] * w / 2, c[1] - t[1] * w / 2), (c[0] + t[0] * w / 2, c[1] + t[1] * w / 2)]
        P += [(P[1][0] + n[0] * d, P[1][1] + n[1] * d), (P[0][0] + n[0] * d, P[0][1] + n[1] * d)]
        lo = [bm.verts.new((x, y, z0)) for x, y in P]
        hi = [bm.verts.new((x, y, z1)) for x, y in P]
        allv = lo + hi
        for q in ((0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)):
            try:
                f = bm.faces.new([allv[k] for k in q])
            except ValueError:
                continue
            f.material_index = MAT_FLAT
            made.append(f)

    def balconies(b, base, bkey):
        """Rule-based balconies: OSM has none. Flats of 3+ floors, every other floor from the 2nd, one per long street wall."""
        tags = b.get("tags", {})
        if tags.get("building", "yes") not in ("apartments", "residential", "yes", "house", "terrace"):
            return
        try:
            lv = int(float(tags.get("building:levels", 0)))
        except ValueError:
            lv = 0
        floor_h = 3.0
        if lv <= 0:
            lv = int((b["h"] - b["min_h"]) // floor_h)
        if lv < 3 or lv > 9 or (bkey * 2654435761) % 100 >= 55:
            return
        r = b["outer"]
        n = len(r)
        area = sum(r[i][0] * r[(i + 1) % n][1] - r[(i + 1) % n][0] * r[i][1] for i in range(n))
        sg = 1.0 if area > 0 else -1.0
        step = (b["h"] - b["min_h"]) / lv
        done = 0
        for i in range(n):
            (x0, y0), (x1, y1) = r[i], r[(i + 1) % n]
            dl = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
            if dl < 7.0:
                continue
            t = ((x1 - x0) / dl, (y1 - y0) / dl)
            nrm = (sg * t[1], -sg * t[0])
            c = ((x0 + x1) / 2, (y0 + y1) / 2)
            for fl in range(1, lv, 2):
                zf = base + b["min_h"] + fl * step
                _box(c, t, nrm, 1.8, 0.9, zf, zf + 0.14)          # slab
                _box((c[0] + nrm[0] * 0.86, c[1] + nrm[1] * 0.86), t, nrm, 1.8, 0.05, zf + 0.14, zf + 1.05)  # railing
            done += 1
            if done >= 2:
                break

    def window_relief(b, zb, top):
        """Sill and lintel under/over every upper-floor window cell of the street walls. The cells follow the wall shader
        grid (3.0 m wide, 3.1 m tall, window at 0.26-0.74 across, 0.25-0.81 up), so the relief sits on the painted windows."""
        r = b["outer"]
        n = len(r)
        area = sum(r[i][0] * r[(i + 1) % n][1] - r[(i + 1) % n][0] * r[i][1] for i in range(n))
        sg = 1.0 if area > 0 else -1.0
        if top - zb < 8.0:
            return
        count = 0
        for i in range(n):
            (x0, y0), (x1, y1) = r[i], r[(i + 1) % n]
            dl = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
            if dl < 4.0:
                continue
            t = ((x1 - x0) / dl, (y1 - y0) / dl)
            nrm = (sg * t[1], -sg * t[0])
            for iu in range(int(dl // 3.0)):
                uc = iu * 3.0 + 1.5
                if uc + 0.5 > dl:
                    break
                cx, cy = x0 + t[0] * uc, y0 + t[1] * uc
                for iv in range(1, int((top - zb - 2.0) // 3.1)):
                    zs = zb + iv * 3.1 + 0.25 * 3.1
                    zl = zb + iv * 3.1 + 0.81 * 3.1
                    _box((cx, cy), t, nrm, 1.55, 0.14, zs - 0.07, zs)       # sill
                    _box((cx, cy), t, nrm, 1.55, 0.08, zl, zl + 0.08)       # lintel
                    count += 2
                    if count > 400:
                        return

    fallbacks = 0
    bid = bm.faces.layers.int.new("mc_bid")  # building number + 1 on every face: used by hover and isolate
    for bi, b in enumerate(items):
        del made[:]
        stone = b.get("stone") and (b["is_part"] or b["h"] > 8.0)  # arches and big monuments: plain stone, no windows
        mon = not stone and _monument(b.get("tags", {}))
        if stone:
            b = dict(b, roof="flat")
        if mon:
            b = dict(b, h=min(b["h"], 4.0), roof="flat")
        one(b, not mon)
        if any(len(e.link_faces) != 2 for f in made if f.is_valid for e in f.edges):
            # odd footprint (self-touching outline): redraw as a plain block, never leave holes in the mesh
            bmesh.ops.delete(bm, geom=[f for f in made if f.is_valid], context="FACES")
            bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
            del made[:]
            one(b, False)
            fallbacks += 1
        bkey = b.get("id", bi) if isinstance(b.get("id", bi), int) else bi
        col = colors.wall_color(b.get("tags", {}), bkey)
        rt = colors.roof_tint(b.get("tags", {}), bkey)
        if roof_color is not None:
            c = roof_color(b)
            if c is not None and not b.get("tags", {}).get("roof:colour"):
                k = max(1.0, 0.07 / max(0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2], 1e-4))  # shadowed photo: not black
                rt = (min(c[0] * k, 1.0), min(c[1] * k, 1.0), min(c[2] * k, 1.0), 1.0)
        if mon:
            for f in made:
                if f.is_valid:
                    f.material_index = MAT_FLAT
            _figure(bm, b, basez[0], made)
        elif stone:
            for f in made:
                if f.is_valid and f.material_index == MAT_WALL:
                    for lp in f.loops:
                        lp[uvl].uv = (0.0, 0.0)  # the window grid starts above 0, so this stays blank wall
            if not b.get("tags", {}).get("building:colour"):
                col = (0.56, 0.48, 0.36, 1.0)
        elif last[0] is not None:
            _chimneys(bm, b, bkey, last[0], made, uvl)
        if not mon and not stone and b["h"] - b["min_h"] >= 7.0 and len(b["outer"]) <= 40:
            zeave = last[0][1] if last[0] is not None else basez[0] + b["h"]
            cornice(b, zeave, basez[0])
            balconies(b, basez[0], bkey)
            window_relief(b, (basez[0] + b["min_h"]) if b["min_h"] > 0.0 else basez[0] - 0.5, zeave)
        for f in made:
            if f.is_valid:
                f[bid] = bi + 1
                for lp in f.loops:
                    lp[coll_] = col
                    lp[rtint] = rt
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    ob["geomaplite_plain_fallbacks"] = fallbacks
    return ob
