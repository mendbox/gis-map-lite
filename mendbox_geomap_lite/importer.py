# SPDX-License-Identifier: GPL-3.0-or-later
"""Your own geodata on the city: GeoJSON and Shapefile (WGS84), plus Drop to ground."""
import math
import struct

import bpy
import bmesh
from bpy.props import StringProperty, FloatProperty, BoolProperty
from bpy_extras.io_utils import ImportHelper
from mathutils import Vector

from . import geo, files


def _city():
    for c in bpy.data.collections:
        if "geomaplite_lat" in c:
            return c
    return None


def _terrain():
    ob = bpy.data.objects.get("GIS Map Terrain")
    return ob


def ground_z(ter, x, y):
    """Height of the terrain under (x, y): ray straight down. None if outside."""
    ok, loc, _n, _i = ter.ray_cast(Vector((x, y, 20000.0)), Vector((0, 0, -1)), distance=60000.0)
    return loc.z if ok else None


def _frame(coll):
    return geo.LocalFrame(float(coll["geomaplite_lat"]), float(coll["geomaplite_lon"]))


class GEOMAPLITE_OT_drop(bpy.types.Operator):
    bl_idname = "geomaplite.drop_to_ground"
    bl_label = "Drop selected to ground"
    bl_description = "Put the selected objects on the terrain (their lowest point touches the ground)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        ter = _terrain()
        if ter is None:
            self.report({"ERROR"}, "Build a city first")
            return {"CANCELLED"}
        n = 0
        for ob in context.selected_objects:
            if ob is ter or ob.name.startswith("GIS Map "):
                continue
            z = ground_z(ter, ob.location.x, ob.location.y)
            if z is None:
                continue
            low = min((ob.matrix_world @ Vector(c)).z for c in ob.bound_box) if ob.type in {"MESH", "CURVE"} else ob.location.z
            ob.location.z += z - low
            n += 1
        self.report({"INFO"}, "%d objects dropped" % n)
        return {"FINISHED"}


class GEOMAPLITE_OT_import_vector(bpy.types.Operator, ImportHelper):
    bl_idname = "geomaplite.import_vector"
    bl_label = "Import GeoJSON / Shapefile"
    bl_description = "Place your own map data on the terrain: lines become curves, polygons become flat or extruded shapes, points become empties"
    bl_options = {"REGISTER", "UNDO"}

    filter_glob: StringProperty(default="*.geojson;*.json;*.shp", options={"HIDDEN"})
    height_key: StringProperty(name="Height field", default="",
                               description="Attribute with the height in metres. Empty: height, levels or nothing (flat)")
    extrude: BoolProperty(name="Extrude polygons", default=True)
    lift: FloatProperty(name="Lift above ground (m)", default=0.3, min=0.0, max=50.0)

    def execute(self, context):
        coll = _city()
        ter = _terrain()
        if coll is None or ter is None:
            self.report({"ERROR"}, "Build a city first, then import data into it")
            return {"CANCELLED"}
        fr = _frame(coll)
        z0 = float(coll.get("geomaplite_z_offset", 0.0))
        try:
            feats = files.read_shp(self.filepath) if self.filepath.lower().endswith(".shp") else files.read_geojson(self.filepath)
        except (ValueError, OSError, KeyError, struct.error, IndexError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        name = self.filepath.replace("\\", "/").split("/")[-1]
        group = bpy.data.collections.new("Import " + name)
        coll.children.link(group)
        bm = bmesh.new()
        lines, pts, polys = 0, 0, 0
        half = float(coll.get("geomaplite_size_m", 1e9)) / 2.0 + 50.0

        def to_xy(lon, lat):
            return fr.to_local(lat, lon)

        for kind, parts, props in feats:
            if kind == "point":
                for part in parts:
                    x, y = to_xy(*part[0])
                    z = ground_z(ter, x, y)
                    if z is None:
                        continue
                    e = bpy.data.objects.new(str(next(iter(props.values()), "point")) if props else "point", None)
                    e.empty_display_type = "SPHERE"
                    e.empty_display_size = 1.5
                    e.location = (x, y, z + self.lift)
                    group.objects.link(e)
                    pts += 1
            elif kind == "line":
                cu = bpy.data.curves.new("line", "CURVE")
                cu.dimensions = "3D"
                cu.bevel_depth = 0.25
                for part in parts:
                    sp = cu.splines.new("POLY")
                    xyz = []
                    for lon, lat in part:
                        x, y = to_xy(lon, lat)
                        z = ground_z(ter, x, y)
                        xyz.append((x, y, (z if z is not None else 0.0) + self.lift + 0.25))
                    sp.points.add(len(xyz) - 1)
                    for p, c in zip(sp.points, xyz):
                        p.co = (c[0], c[1], c[2], 1.0)
                ob = bpy.data.objects.new("line", cu)
                group.objects.link(ob)
                lines += 1
            else:
                h = files.height_from(props, self.height_key) if self.extrude else None
                rings = [[to_xy(lon, lat) for lon, lat in r[:-1]] if r and r[0] == r[-1] else [to_xy(lon, lat) for lon, lat in r] for r in parts]
                if not rings or len(rings[0]) < 3:
                    continue
                polys += 1
                polys_v = [[Vector((x, y, 0.0)) for x, y in r] for r in rings]
                from mathutils.geometry import tessellate_polygon
                try:
                    tri = tessellate_polygon(polys_v)
                except Exception:
                    continue
                flat = [p for r in polys_v for p in r]
                zs = []
                for p in flat:
                    z = ground_z(ter, p.x, p.y)
                    zs.append(z if z is not None else 0.0)
                base = min(zs) if h else None
                vtop = []
                for p, z in zip(flat, zs):
                    zt = (base + h) if h else z + self.lift
                    vtop.append(bm.verts.new((p.x, p.y, zt + (self.lift if h else 0.0))))
                for t in tri:
                    try:
                        bm.faces.new([vtop[t[0]], vtop[t[1]], vtop[t[2]]])
                    except ValueError:
                        pass
                if h:
                    off = 0
                    for r in polys_v:
                        n = len(r)
                        for i in range(n):
                            a, b = off + i, off + (i + 1) % n
                            z_lo = base - 0.5
                            va = bm.verts.new((flat[a].x, flat[a].y, z_lo))
                            vb = bm.verts.new((flat[b].x, flat[b].y, z_lo))
                            try:
                                bm.faces.new([va, vb, vtop[b], vtop[a]])
                            except ValueError:
                                pass
                        off += n
        if bm.faces:
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
            me = bpy.data.meshes.new("Import polygons")
            bm.to_mesh(me)
            ob = bpy.data.objects.new("Import polygons", me)
            group.objects.link(ob)
        bm.free()
        note = " (%s)" % files.LAST_NOTE[0] if files.LAST_NOTE[0] else ""
        self.report({"WARNING" if note else "INFO"}, "%d polygons, %d lines, %d points%s" % (polys, lines, pts, note))
        return {"FINISHED"}


_classes = (GEOMAPLITE_OT_drop, GEOMAPLITE_OT_import_vector)
