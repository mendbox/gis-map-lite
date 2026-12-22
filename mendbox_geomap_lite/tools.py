# SPDX-License-Identifier: GPL-3.0-or-later
"""GIS tools on top of the city: Delaunay and Voronoi from points, terrain analysis (slope, aspect, height),
and a camera placed from a photo's EXIF."""
import json
import math
import os

import bpy
import bmesh
import numpy as np
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, FloatProperty, StringProperty
from bpy_extras.io_utils import ImportHelper
from mathutils import Vector, geometry

from . import analysis, exif, geo, importer


def _city():
    return importer._city()


def _frame(coll):
    return geo.LocalFrame(float(coll["geomaplite_lat"]), float(coll["geomaplite_lon"]))


def _target_collection(context):
    c = _city()
    return c if c is not None else context.scene.collection


# --- Delaunay and Voronoi --------------------------------------------------------------------------------------------
def _selected_points(context):
    pts = []
    for ob in context.selected_objects:
        M = ob.matrix_world
        if ob.type == "EMPTY":
            pts.append(M.translation.copy())
        elif ob.type == "MESH":
            pts += [M @ v.co for v in ob.data.vertices]
        elif ob.type == "CURVE":
            for sp in ob.data.splines:
                pts += [M @ Vector(p.co[:3]) for p in (sp.bezier_points if sp.type == "BEZIER" else sp.points)]
    return pts


def _triangulate(pts):
    res = geometry.delaunay_2d_cdt([Vector((p.x, p.y)) for p in pts], [], [], 0, 1e-6)
    verts, _edges, faces, orig_verts = res[0], res[1], res[2], res[3]
    z = []
    for i, v in enumerate(verts):
        o = orig_verts[i]
        z.append(pts[o[0]].z if o else 0.0)
    return [(v.x, v.y, z[i]) for i, v in enumerate(verts)], faces


class GEOMAPLITE_OT_delaunay(bpy.types.Operator):
    bl_idname = "geomaplite.delaunay"
    bl_label = "Delaunay"
    bl_description = "Join the selected points (empties, curve points or mesh vertices) into a triangle mesh seen from above"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        pts = _selected_points(context)
        if len(pts) < 3:
            self.report({"ERROR"}, "Select at least 3 points (empties, a mesh or a curve)")
            return {"CANCELLED"}
        verts, faces = _triangulate(pts)
        if not faces:
            self.report({"ERROR"}, "The points lie on one line: no triangles possible")
            return {"CANCELLED"}
        me = bpy.data.meshes.new("Delaunay")
        me.from_pydata(verts, [], faces)
        me.update()
        ob = bpy.data.objects.new("Delaunay", me)
        _target_collection(context).objects.link(ob)
        self.report({"INFO"}, "%d triangles from %d points" % (len(faces), len(pts)))
        return {"FINISHED"}


class GEOMAPLITE_OT_voronoi(bpy.types.Operator):
    bl_idname = "geomaplite.voronoi"
    bl_label = "Voronoi cells"
    bl_description = "One cell per selected point: every spot in a cell is closer to its point than to any other"
    bl_options = {"REGISTER", "UNDO"}

    margin: FloatProperty(name="Margin (%)", default=15.0, min=0.0, max=500.0, description="How far the outer cells reach past the points, in percent of their spread")
    clip_city: BoolProperty(name="Clip to the city area", default=False, description="Cut the cells to the built square instead of the margin")

    def execute(self, context):
        pts = _selected_points(context)
        if len(pts) < 3:
            self.report({"ERROR"}, "Select at least 3 points (empties, a mesh or a curve)")
            return {"CANCELLED"}
        verts, faces = _triangulate(pts)
        if not faces:
            self.report({"ERROR"}, "The points lie on one line: no cells possible")
            return {"CANCELLED"}
        nb = analysis.neighbours_from_triangles(faces)
        xs, ys = [v[0] for v in verts], [v[1] for v in verts]
        city = _city()
        if self.clip_city and city is not None:
            h = float(city.get("geomaplite_size_m", 1000.0)) / 2.0
            box = (-h, -h, h, h)
        else:
            mx = (max(xs) - min(xs)) * self.margin / 100.0 + 1e-3
            my = (max(ys) - min(ys)) * self.margin / 100.0 + 1e-3
            box = (min(xs) - mx, min(ys) - my, max(xs) + mx, max(ys) + my)
        cells = analysis.voronoi_cells([(v[0], v[1]) for v in verts], nb, box)
        bm = bmesh.new()
        n = 0
        for c, v in zip(cells, verts):
            if not c:
                continue
            try:
                bm.faces.new([bm.verts.new((p[0], p[1], v[2])) for p in c])
                n += 1
            except ValueError:
                pass
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
        me = bpy.data.meshes.new("Voronoi")
        bm.to_mesh(me)
        bm.free()
        ob = bpy.data.objects.new("Voronoi", me)
        _target_collection(context).objects.link(ob)
        self.report({"INFO"}, "%d cells" % n)
        return {"FINISHED"}


# --- terrain analysis ------------------------------------------------------------------------------------------------
ANALYSIS_MAT = "GIS Map Analysis"
ANALYSIS_ATTR = "GIS Map Analysis"


def _ramp(stops, v):
    xs = [s[0] for s in stops]
    return np.stack([np.interp(v, xs, [s[1][k] for s in stops]) for k in range(3)], axis=1)


def _analysis_material():
    mat = bpy.data.materials.get(ANALYSIS_MAT)
    if mat is None:
        mat = bpy.data.materials.new(ANALYSIS_MAT)
        mat.use_nodes = True
        nt = mat.node_tree
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        em = nt.nodes.new("ShaderNodeEmission")
        at = nt.nodes.new("ShaderNodeAttribute")
        at.attribute_name = ANALYSIS_ATTR
        at.attribute_type = "GEOMETRY"
        nt.links.new(at.outputs["Color"], em.inputs["Color"])
        nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    return mat


class GEOMAPLITE_OT_analyze_terrain(bpy.types.Operator):
    bl_idname = "geomaplite.analyze_terrain"
    bl_label = "Colour by slope / height"
    bl_description = "Paint the terrain with a map of its steepness, the compass direction it faces, or its height. Choose Off to get the normal look back"
    bl_options = {"REGISTER", "UNDO"}

    mode: EnumProperty(name="Show", items=[("SLOPE", "Slope", "Green flat, red steep"), ("ASPECT", "Aspect", "Blue north, yellow east, red south, green west"),
                                           ("HEIGHT", "Height", "Blue low, white high"), ("OFF", "Off", "Back to the normal material")], default="SLOPE")

    def execute(self, context):
        ob = bpy.data.objects.get("GIS Map Terrain")
        if ob is None or ob.type != "MESH":
            ob = context.active_object if context.active_object and context.active_object.type == "MESH" else None
        if ob is None:
            self.report({"ERROR"}, "Build a city first (or select a terrain mesh)")
            return {"CANCELLED"}
        me = ob.data
        mat_i = next((i for i, m in enumerate(me.materials) if m is not None and m.name.startswith(ANALYSIS_MAT)), -1)
        orig = me.attributes.get("mc_orig_mat")
        if self.mode == "OFF":
            restored = False
            if orig is not None and mat_i >= 0:
                arr = np.zeros(len(me.polygons), np.int32)
                orig.data.foreach_get("value", arr)
                me.polygons.foreach_set("material_index", arr)
                me.materials.pop(index=mat_i)
                restored = True
            if orig is not None:
                me.attributes.remove(orig)
            ca = me.color_attributes.get(ANALYSIS_ATTR)
            if ca is not None:
                me.color_attributes.remove(ca)
            prev = me.color_attributes.get(me.get("geomaplite_prev_color", ""))
            if prev is not None:
                me.color_attributes.active_color = prev
            me.update()
            self.report({"INFO"}, "Normal material restored" if restored else "Nothing to restore")
            return {"FINISHED"}
        nv = len(me.vertices)
        nrm = np.zeros(nv * 3, np.float32)
        me.vertices.foreach_get("normal", nrm)
        nrm = nrm.reshape(nv, 3).astype(np.float64)
        co = np.zeros(nv * 3, np.float32)
        me.vertices.foreach_get("co", co)
        co = co.reshape(nv, 3)
        ln = np.maximum(np.linalg.norm(nrm, axis=1), 1e-9)
        nz = np.clip(np.abs(nrm[:, 2]) / ln, -1, 1)
        slope = np.degrees(np.arccos(nz))
        if self.mode == "SLOPE":
            rgb = _ramp(analysis.SLOPE_STOPS, slope)
            info = "Slope: steepest %.0f deg, %.0f %% of the ground under 5 deg, %.0f %% over 20 deg" % (slope.max(), 100 * np.mean(slope < 5), 100 * np.mean(slope > 20))
        elif self.mode == "HEIGHT":
            z = co[:, 2]
            lo, hi = float(z.min()), float(z.max())
            rgb = _ramp(analysis.HEIGHT_STOPS, (z - lo) / max(hi - lo, 1e-6))
            info = "Height: %.1f m (blue) to %.1f m (white), above the city's lowest point" % (lo, hi)
        else:
            comp = (np.degrees(np.arctan2(nrm[:, 0], nrm[:, 1])) + 360.0) % 360.0
            a = np.radians(comp)
            w = np.stack([np.maximum(0, np.cos(a)), np.maximum(0, np.sin(a)), np.maximum(0, -np.cos(a)), np.maximum(0, -np.sin(a))], axis=1)
            cols = np.array([analysis.ASPECT["N"], analysis.ASPECT["E"], analysis.ASPECT["S"], analysis.ASPECT["W"]])
            rgb = (w @ cols) / np.maximum(w.sum(axis=1, keepdims=True), 1e-9)
            flat = slope < 1.0
            rgb[flat] = (0.55, 0.55, 0.55)
            info = "Aspect: blue faces north, yellow east, red south, green west, grey is flat"
        rgba = np.concatenate([rgb, np.ones((nv, 1))], axis=1).astype(np.float32)
        old = me.color_attributes.get(ANALYSIS_ATTR)
        if old is not None:
            me.color_attributes.remove(old)
        elif me.color_attributes.active_color is not None:
            me["geomaplite_prev_color"] = me.color_attributes.active_color.name
        att = me.color_attributes.new(ANALYSIS_ATTR, "FLOAT_COLOR", "POINT")
        att.data.foreach_set("color", rgba.ravel())
        me.color_attributes.active_color = att
        if mat_i < 0:
            if orig is not None:
                me.attributes.remove(orig)
            nf = len(me.polygons)
            arr = np.zeros(nf, np.int32)
            me.polygons.foreach_get("material_index", arr)
            o = me.attributes.new("mc_orig_mat", "INT", "FACE")
            o.data.foreach_set("value", arr)
            me.materials.append(_analysis_material())
            mat_i = len(me.materials) - 1
        me.polygons.foreach_set("material_index", np.full(len(me.polygons), mat_i, np.int32))
        me.update()
        self.report({"INFO"}, info)
        return {"FINISHED"}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)


# --- camera from a photo ---------------------------------------------------------------------------------------------
class GEOMAPLITE_OT_camera_from_photo(bpy.types.Operator, ImportHelper):
    bl_idname = "geomaplite.camera_from_photo"
    bl_label = "Camera from photo (GPS)"
    bl_description = "Put a camera where a JPEG photo was taken, looking the way it looked, with the same lens. Needs the photo's GPS tags"
    bl_options = {"REGISTER", "UNDO"}

    filter_glob: StringProperty(default="*.jpg;*.jpeg", options={"HIDDEN"})
    files: CollectionProperty(type=bpy.types.OperatorFileListElement, options={"HIDDEN", "SKIP_SAVE"})
    directory: StringProperty(subtype="DIR_PATH", options={"HIDDEN", "SKIP_SAVE"})
    eye_height: FloatProperty(name="Height above ground (m)", default=1.6, min=0.0, max=500.0, description="Used unless the photo's own altitude is taken")
    use_altitude: BoolProperty(name="Use the photo's altitude", default=False, description="Phone altitudes are often off by 10 m or more; the ground height plus eye height is steadier")
    add_background: BoolProperty(name="Show the photo behind the camera", default=True)

    def execute(self, context):
        paths = [os.path.join(self.directory, f.name) for f in self.files if f.name] or [self.filepath]
        if len(paths) == 1:
            return self._place(context, paths[0], self.report)
        placed, skipped = 0, []
        for path in sorted(paths):
            notes = []
            if self._place(context, path, lambda kind, msg: notes.append(msg)) == {"FINISHED"}:
                placed += 1
            else:
                skipped.append("%s: %s" % (os.path.basename(path), notes[-1] if notes else "skipped"))
        for line in skipped:
            print("GIS Map photo skipped:", line)
        if not placed:
            self.report({"ERROR"}, "No camera placed. " + skipped[0])
            return {"CANCELLED"}
        self.report({"INFO"}, "%d cameras placed%s" % (placed, ", %d photos skipped (%s)" % (len(skipped), skipped[0]) if skipped else ""))
        return {"FINISHED"}

    def _place(self, context, path, report):
        city = _city()
        ter = bpy.data.objects.get("GIS Map Terrain")
        if city is None or ter is None:
            report({"ERROR"}, "Build a city that contains the place of the photo first")
            return {"CANCELLED"}
        try:
            ex = exif.read(path)
        except (ValueError, OSError) as e:
            report({"ERROR"}, str(e))
            return {"CANCELLED"}
        if "lat" not in ex:
            report({"ERROR"}, "The photo has no GPS position (switch on location for the camera app)")
            return {"CANCELLED"}
        fr = _frame(city)
        x, y = fr.to_local(ex["lat"], ex["lon"])
        half = float(city.get("geomaplite_size_m", 1e9)) / 2.0
        if abs(x) > half or abs(y) > half:
            report({"ERROR"}, "The photo was taken %.0f m outside the built area" % max(abs(x), abs(y)))
            return {"CANCELLED"}
        gz = importer.ground_z(ter, x, y)
        gz = 0.0 if gz is None else gz
        if self.use_altitude and "alt" in ex:
            z = (ex["alt"] - float(city.get("geomaplite_z_offset", 0.0))) * float(city.get("geomaplite_z_scale", 1.0))
        else:
            z = gz + self.eye_height
        cam_d = bpy.data.cameras.new("Photo camera")
        cam_d.sensor_width = 36.0
        cam_d.sensor_fit = "AUTO"
        cam_d.lens = ex.get("focal35") or 26.0
        cam_d.clip_end = 20000.0
        ob = bpy.data.objects.new("Photo camera", cam_d)
        ob.location = (x, y, z)
        ob.rotation_euler = (math.radians(90.0), 0.0, -math.radians(ex.get("direction", 0.0)))
        _target_collection(context).objects.link(ob)
        w, h = ex.get("width"), ex.get("height")
        if w and h:
            if ex.get("orientation", 1) in (5, 6, 7, 8):
                w, h = h, w
            context.scene.render.resolution_x, context.scene.render.resolution_y = int(w), int(h)
            context.scene.render.resolution_percentage = 50
        note = ""
        if self.add_background and ex.get("orientation", 1) in (1, 3):
            try:
                img = bpy.data.images.load(path, check_existing=True)
                bg = cam_d.background_images.new()
                bg.image = img
                bg.alpha = 0.6
                cam_d.show_background_images = True
            except RuntimeError:
                note = " (the photo could not be shown behind the camera)"
        elif self.add_background:
            note = " (turned photo not shown behind the camera)"
        context.scene.camera = ob
        for o in context.selected_objects:
            o.select_set(False)
        ob.select_set(True)
        context.view_layer.objects.active = ob
        if "direction" not in ex:
            note += " (no compass direction in the photo: the camera looks north)"
        report({"INFO"}, "Camera at %.5f, %.5f, lens %.0f mm%s" % (ex["lat"], ex["lon"], cam_d.lens, note))
        return {"FINISHED"}


_classes = (GEOMAPLITE_OT_delaunay, GEOMAPLITE_OT_voronoi, GEOMAPLITE_OT_analyze_terrain, GEOMAPLITE_OT_camera_from_photo)
