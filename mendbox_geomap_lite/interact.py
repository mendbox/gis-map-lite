# SPDX-License-Identifier: GPL-3.0-or-later
"""Find a place by GPS or address, show the address under the pointer, double-tap to isolate a house."""
import json
import bpy
import bmesh
from bpy.props import StringProperty
from . import geo

ISO_NAME = "GIS Map Isolated House"


def _frame():
    for c in bpy.data.collections:
        if "geomaplite_lat" in c:
            return geo.LocalFrame(float(c["geomaplite_lat"]), float(c["geomaplite_lon"]))
    return None


_ENT = {"key": None, "data": []}


def _entries():
    t = bpy.data.texts.get("GIS Map Addresses")
    if t is None:
        return []
    key = (t.name, t.get("geomaplite_stamp"), len(t.lines))
    if _ENT["key"] == key:
        return _ENT["data"]
    try:
        data = json.loads(t.as_string())
    except ValueError:
        data = []
    _ENT["key"], _ENT["data"] = key, data
    return data


def label(e):
    line = " ".join(x for x in (e.get("street"), e.get("number")) if x)
    if e.get("name"):
        line = (e["name"] + " - " + line) if line else e["name"]
    if not line and e.get("near"):
        line = "Near " + e["near"] + " (no house number in OpenStreetMap)"
    if not line:
        line = "No address in OpenStreetMap"
    more = []
    if e.get("type") and e["type"] != "yes":
        more.append(e["type"])
    if e.get("levels"):
        more.append("%s floors" % e["levels"])
    if e.get("height"):
        more.append("%.0f m" % e["height"])
    return line + ("   (" + ", ".join(more) + ")" if more else "")


def _ground_z(x, y):
    ter = bpy.data.objects.get("GIS Map Terrain")
    if ter is None:
        return 0.0
    from mathutils import Vector
    hit, loc, _n, _i = ter.ray_cast(Vector((x, y, 20000.0)), Vector((0, 0, -1)))
    return loc.z if hit else 0.0


def _place_marker(context, x, y):
    z = _ground_z(x, y)
    mk = bpy.data.objects.get("GIS Map Marker")
    if mk is None:
        mk = bpy.data.objects.new("GIS Map Marker", None)
        mk.empty_display_type = "SINGLE_ARROW"
        mk.empty_display_size = 30.0
        mk.rotation_euler = (3.14159265, 0, 0)  # arrow points down at the spot
        coll = bpy.data.collections.get("GIS Map") or context.scene.collection
        coll.objects.link(mk)
    mk.location = (x, y, z + 30.0)
    context.scene.cursor.location = (x, y, z)
    return z


def _look_at(context, x, y, z, dist=160.0):
    from mathutils import Vector
    if context.area and context.area.type == "VIEW_3D":
        r3 = context.area.spaces.active.region_3d
        r3.view_location = Vector((x, y, z))
        r3.view_distance = dist


def parse_gps(text):
    from .operator import parse_coords
    return parse_coords(text)


class GEOMAPLITE_OT_find(bpy.types.Operator):
    bl_idname = "geomaplite.find"
    bl_label = "Find"
    bl_description = "Go to GPS coordinates (38.7139, -9.1394) or find a street / house number / place name"

    def execute(self, context):
        text = context.scene.geomaplite.find_text.strip()
        fr = _frame()
        if fr is None:
            self.report({"ERROR"}, "Build a city first.")
            return {"CANCELLED"}
        if not text:
            self.report({"ERROR"}, "Type coordinates or an address.")
            return {"CANCELLED"}
        try:
            lat, lon = parse_gps(text)
            x, y = fr.to_local(lat, lon)
            half = max((float(c["geomaplite_size_m"]) for c in bpy.data.collections if "geomaplite_size_m" in c), default=0) / 2
            if abs(x) > half or abs(y) > half:
                self.report({"ERROR"}, "That point is outside the built area (%.0f m from the centre)." % max(abs(x), abs(y)))
                return {"CANCELLED"}
            z = _place_marker(context, x, y)
            _look_at(context, x, y, z)
            self.report({"INFO"}, "Marker placed at %.5f, %.5f" % (lat, lon))
            return {"FINISHED"}
        except ValueError:
            pass
        words = text.lower().replace(",", " ").split()
        best, bscore = None, 0
        for e in _entries():
            hay = " ".join((e["street"], e["number"], e["name"])).lower()
            if not hay.strip() or not all(w in hay for w in words):
                continue
            score = sum(1 for w in words if w == e["number"].lower() or w in e["name"].lower()) + 1
            if score > bscore:
                best, bscore = e, score
        if best is None:
            self.report({"WARNING"}, "Nothing found for '%s'. Only buildings with an address or a name in OpenStreetMap can be found." % text)
            return {"CANCELLED"}
        z = _place_marker(context, best["x"], best["y"])
        _look_at(context, best["x"], best["y"], z, 120.0)
        self.report({"INFO"}, label(best))
        return {"FINISHED"}


def _view_window(area):
    """The 3D window region of an area and its view data (the panel button may have started us from the sidebar)."""
    for r in area.regions:
        if r.type == "WINDOW":
            return r, area.spaces.active.region_3d
    return None, None


def _building_hit(area, mouse_x, mouse_y):
    """Index of the house under the screen point (window coordinates), or None."""
    from bpy_extras import view3d_utils
    ob = bpy.data.objects.get("GIS Map Buildings")
    region, rv3d = _view_window(area)
    if region is None or rv3d is None or (ob is None and not _separate()):
        return None
    coord = (mouse_x - region.x, mouse_y - region.y)
    if not (0 <= coord[0] < region.width and 0 <= coord[1] < region.height):
        return None
    o = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
    d = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
    if ob is None:  # one object per house
        hit, _loc, _n, _i, obj, _m = bpy.context.scene.ray_cast(bpy.context.evaluated_depsgraph_get(), o, d.normalized())
        return obj.original["geomaplite_building"] - 1 if hit and "geomaplite_building" in obj.original else None
    inv = ob.matrix_world.inverted()
    hit, _loc, _n, idx = ob.ray_cast(inv @ o, (inv.to_3x3() @ d).normalized())
    if not hit:
        return None
    att = ob.data.attributes.get("mc_bid")
    if att is None:
        return None
    return att.data[idx].value - 1


def _separate():
    """The per-house objects, by building number."""
    return {ob["geomaplite_building"] - 1: ob for ob in bpy.data.objects if "geomaplite_building" in ob}


def _restore():
    h = bpy.data.objects.get(ISO_NAME)
    if h is not None:
        me = h.data
        bpy.data.objects.remove(h, do_unlink=True)
        bpy.data.meshes.remove(me)
    for ob in bpy.data.objects:
        if ob.get("geomaplite_hidden_by_isolate"):
            ob.hide_set(False)
            del ob["geomaplite_hidden_by_isolate"]
    for c in bpy.data.collections:
        if c.get("geomaplite_hidden_by_isolate"):
            c.hide_viewport = False
            del c["geomaplite_hidden_by_isolate"]


def isolate(context, bi):
    """Show only house number bi (index into the address list); everything else of the city is hidden."""
    import numpy as np
    src = bpy.data.objects.get("GIS Map Buildings")
    if src is None:
        _isolate_separate(context, bi)
        return
    sm = src.data
    att = sm.attributes["mc_bid"]
    arr = np.empty(len(sm.polygons), np.int32)
    att.data.foreach_get("value", arr)
    idx = np.nonzero(arr == bi + 1)[0]
    verts, vmap, faces, mats, loops = [], {}, [], [], []
    for pi in idx:
        pl = sm.polygons[int(pi)]
        f = []
        for li in range(pl.loop_start, pl.loop_start + pl.loop_total):
            vi = sm.loops[li].vertex_index
            if vi not in vmap:
                vmap[vi] = len(verts)
                verts.append(tuple(sm.vertices[vi].co))
            f.append(vmap[vi])
            loops.append(li)
        faces.append(f)
        mats.append(pl.material_index)
    me = bpy.data.meshes.new(ISO_NAME)
    me.from_pydata(verts, [], faces)
    for p_, m_ in zip(me.polygons, mats):
        p_.material_index = m_
    for m in sm.materials:
        me.materials.append(m)
    if sm.uv_layers.active is not None:
        uv = me.uv_layers.new(name="UVMap")
        for k, li in enumerate(loops):
            uv.data[k].uv = sm.uv_layers.active.data[li].uv
    for name in ("Col", "RoofTint"):
        a = sm.attributes.get(name)
        if a is not None:
            na = me.attributes.new(name, "FLOAT_COLOR", "CORNER")
            for k, li in enumerate(loops):
                na.data[k].color = a.data[li].color
    ent = _entries()[bi] if bi < len(_entries()) else {}
    ob = bpy.data.objects.new(ISO_NAME, me)
    ob["geomaplite_label"] = label(ent)
    coll = bpy.data.collections.get("GIS Map") or context.scene.collection
    coll.objects.link(ob)
    ob.matrix_world = src.matrix_world
    for o in coll.objects:
        if o is not ob and o.type != "EMPTY" and o.name != "GIS Map Terrain" and not o.hide_get():
            o["geomaplite_hidden_by_isolate"] = True
            o.hide_set(True)
    for c in coll.children:
        if not c.hide_viewport:
            c["geomaplite_hidden_by_isolate"] = True
            c.hide_viewport = True
    for o in context.view_layer.objects:
        if o.select_get():
            o.select_set(False)
    ob.select_set(True)
    context.view_layer.objects.active = ob


def _isolate_separate(context, bi):
    houses = _separate()
    one = houses.get(bi)
    if one is None:
        return
    coll = bpy.data.collections.get("GIS Map") or context.scene.collection
    for o in list(coll.objects) + list(houses.values()):
        if o != one and o.type != "EMPTY" and o.name != "GIS Map Terrain" and not o.hide_get():
            o["geomaplite_hidden_by_isolate"] = True
            o.hide_set(True)
    for c in coll.children:
        if one.name not in c.objects and not c.hide_viewport:
            c["geomaplite_hidden_by_isolate"] = True
            c.hide_viewport = True
    for o in context.view_layer.objects:
        if o.select_get():
            o.select_set(False)
    one.select_set(True)
    context.view_layer.objects.active = one


class GEOMAPLITE_OT_hover(bpy.types.Operator):
    bl_idname = "geomaplite.hover"
    bl_label = "Address hover and double-tap"
    bl_description = ("Move over a house to read its address in the top bar. Double-tap a house to show only that house; "
                      "double-tap again to bring the city back. Esc leaves this mode")

    def invoke(self, context, event):
        if bpy.data.objects.get("GIS Map Buildings") is None and not _separate():
            self.report({"ERROR"}, "Build a city first.")
            return {"CANCELLED"}
        self._area = context.area
        context.window_manager.modal_handler_add(self)
        self._area.header_text_set("GIS Map: move over a house for its address, double-tap to isolate it, Esc to stop")
        return {"RUNNING_MODAL"}

    def _end(self):
        try:
            _restore()
            self._area.header_text_set(None)
        except (ReferenceError, RuntimeError):
            pass
        return {"FINISHED"}

    def cancel(self, context):
        self._end()

    def modal(self, context, event):
        try:
            return self._modal(context, event)
        except Exception:
            import traceback
            traceback.print_exc()
            return self._end()

    def _modal(self, context, event):
        if event.type == "ESC" and event.value == "PRESS":
            return self._end()
        if event.type == "MOUSEMOVE":
            if bpy.data.objects.get(ISO_NAME) is None:
                bi = _building_hit(self._area, event.mouse_x, event.mouse_y)
                ents = _entries()
                txt = label(ents[bi]) if bi is not None and 0 <= bi < len(ents) else "GIS Map: move over a house"
                self._area.header_text_set(txt)
            return {"PASS_THROUGH"}
        if event.type == "LEFTMOUSE" and event.value == "DOUBLE_CLICK":
            if bpy.data.objects.get(ISO_NAME) is not None:
                _restore()
                self._area.header_text_set("GIS Map: city is back")
                return {"RUNNING_MODAL"}
            bi = _building_hit(self._area, event.mouse_x, event.mouse_y)
            if bi is not None and bi >= 0:
                isolate(context, bi)
                self._area.header_text_set(bpy.data.objects[ISO_NAME]["geomaplite_label"] + "   - double-tap to bring the city back")
                reg, _rv = _view_window(self._area)
                try:
                    with context.temp_override(area=self._area, region=reg):
                        bpy.ops.view3d.view_selected()
                except RuntimeError:
                    pass
            return {"RUNNING_MODAL"}
        return {"PASS_THROUGH"}


_classes = (GEOMAPLITE_OT_find, GEOMAPLITE_OT_hover)
