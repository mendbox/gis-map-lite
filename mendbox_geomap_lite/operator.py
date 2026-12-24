# SPDX-License-Identifier: GPL-3.0-or-later
import os
import bpy
from . import upsell
from bpy.props import FloatProperty, StringProperty, EnumProperty, BoolProperty

from . import importer, files, imagery, tools
from .imagery import SOURCE_ITEMS
from . import geo, osm, buildings, terrain, scene, features, raster, interact, mapview, details, overture, opentopo

ATTRIBUTION = "Map data (c) OpenStreetMap contributors (ODbL). " + terrain.ATTRIBUTION


def _cache_dir():
    import os
    try:
        return bpy.utils.extension_path_user(__package__, path="cache", create=True)
    except Exception:  # run from a plain folder, not as an installed extension
        return os.path.join(bpy.utils.user_resource("CONFIG"), "geomaplite_cache")


_ALLOWED = [None]  # set True by the main thread while a build runs, so worker threads never touch bpy


def imagery_choice(p):
    """The imagery string for fetch_inputs from the panel's source list."""
    if p.imagery_source == "NONE":
        return ""
    if p.imagery_source in ("AUTO", "CUSTOM"):
        return p.imagery_url
    return p.imagery_source


def filter_layers(feats, layers):
    """Drop the OSM feature kinds whose box is off (buildings are filtered by the caller)."""
    if "roads" not in layers:
        feats["roads"], feats["crossing_ways"] = [], []
        feats["furn"] = {k: [] for k in feats["furn"]}
    if "rail" not in layers:
        feats["rails"] = []
    if "water" not in layers:
        feats["wlines"], feats["coast"] = [], []
        feats["areas"] = [a for a in feats["areas"] if a["kind"] != "water"]
    if "green" not in layers:
        feats["trees"] = []
        feats["areas"] = [a for a in feats["areas"] if a["kind"] not in ("green", "wood")]
    if "buildings" not in layers:
        feats["barriers"], feats["places"] = [], []
    return feats


def settings_sig(p):
    """Everything that changes what Build city makes. Differs from the stored one: the scene on screen is out of date."""
    names = ("coords", "size_m", "photo_quality", "flat_ground", "roof_style", "level_height", "default_height", "separate_buildings",
             "base_plane", "z_scale", "lighting", "use_osm", "use_overture", "imagery_source", "imagery_url", "osm_file", "dem_file",
             "topo_dem", "ortho_file") + tuple("layer_" + k for k in LAYERS)
    return repr([getattr(p, n, None) for n in names])


def rebuild_notice(layout, p):
    if p.built_sig and p.built_sig != settings_sig(p) and bpy.data.collections.get("GIS Map"):
        box = layout.box()
        box.alert = True
        box.label(text="Settings changed. Not applied yet.", icon="ERROR")
        box.operator("geomaplite.build", text="Rebuild city", icon="FILE_REFRESH")


def layer_choice(p):
    return tuple(k for k in LAYERS if getattr(p, "layer_" + k))


def ortho_choice(p):
    """Path of a GeoTIFF, or the already decoded picture with a world file (Blender decodes it, so on the main thread)."""
    path = bpy.path.abspath(p.ortho_file)
    if path:
        from . import worldfile
        if worldfile.is_world_image(path):
            return worldfile.read(path)
    return path


def online_blocked():
    return hasattr(bpy.app, "online_access") and not bpy.app.online_access


class GEOMAPLITE_OT_allow_online(bpy.types.Operator):
    bl_idname = "geomaplite.allow_online"
    bl_label = "Allow internet access"
    bl_description = "Turn on Blender's online access (Preferences > System > Network) so GIS Map can load the map, terrain and photos"

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=460, confirm_text="Allow")

    def draw(self, context):
        col = self.layout.column()
        for line in ("Blender blocks add-ons from using the internet.",
                     "GIS Map needs it to load the map, buildings, terrain and photos.",
                     "This turns on Blender's setting 'Allow Online Access'.",
                     "You can switch it off again in Preferences > System > Network."):
            col.label(text=line)

    def execute(self, context):
        context.preferences.system.use_online_access = True
        self.report({"INFO"}, "Internet access allowed")
        return {"FINISHED"}


def _online_guard():
    if _ALLOWED[0]:
        return
    if hasattr(bpy.app, "online_access") and not bpy.app.online_access:
        raise osm.OverpassError("Online access is off. Allow it in Preferences > System > Network, "
                                "or build an area that is already cached.")


osm.online_guard = _online_guard


class _DemChain:
    """Your elevation file first, the free world terrain where the file has no data."""

    def __init__(self, dem, fallback):
        self.dem, self.fb = dem, fallback

    def height(self, lat, lon):
        v = self.dem.height(lat, lon)
        return v if v is not None else self.fb.height(lat, lon)


def dem_tiles(path):
    """The chosen elevation file, plus its neighbours when it is one tile of a national set (MDT-*.tif)."""
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    if os.path.isdir(path) or os.path.basename(path).upper().startswith("MDT-"):
        return sorted(os.path.join(folder, f) for f in os.listdir(folder)
                      if f.lower().endswith((".tif", ".tiff")) and (os.path.isdir(path) or f.upper().startswith("MDT-")))
    return [path]


class _Flat:
    """Flat ground at one level: for city centres where free elevation data mistakes roofs for hills."""

    def __init__(self, level):
        self.level = level

    def height(self, lat, lon):
        return self.level


class _GroundWrap:
    """Ground height relative to the build origin, never below sea level (terrain tiles hold sea-floor depth)."""

    def __init__(self, elev, z0, k=1.0):
        self.e, self.z0, self.k = elev, z0, k

    def height(self, lat, lon):
        return (max(0.0, self.e.height(lat, lon)) - self.z0) * self.k


def parse_coords(text):
    """'38.7139, -9.1394' or '38.7139 -9.1394' -> (lat, lon)."""
    parts = text.replace(",", " ").split()
    if len(parts) != 2:
        raise ValueError("Choose a place first: press \"Choose place on map\" or paste coordinates, for example 38.7139, -9.1394")
    lat, lon = float(parts[0]), float(parts[1])
    if not (-85 <= lat <= 85 and -180 <= lon <= 180):
        raise ValueError("Coordinates are out of range")
    return lat, lon


def _last_place_file():
    return os.path.join(_cache_dir(), "last_place.json")


def remember_place(lat, lon):
    """Keep the last place so the map picker opens there next time, in any project."""
    try:
        import json
        os.makedirs(_cache_dir(), exist_ok=True)
        with open(_last_place_file(), "w") as f:
            json.dump({"lat": lat, "lon": lon}, f)
    except OSError:
        pass


def last_place():
    try:
        import json
        with open(_last_place_file()) as f:
            d = json.load(f)
        return float(d["lat"]), float(d["lon"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _material(name, rgba):
    m = bpy.data.materials.get(name)
    if m is not None:
        return m
    m = bpy.data.materials.new(name)
    m.diffuse_color = rgba
    if m.use_nodes and m.node_tree:
        bsdf = m.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = rgba
    return m


def _wall_material():
    """Plaster in the building's own colour (vertex colour 'Col'), windows by floor and a door on some ground-floor cells."""
    m = bpy.data.materials.get("GIS Map Walls")
    if m is not None:
        return m
    m = bpy.data.materials.new("GIS Map Walls")
    m.diffuse_color = (0.90, 0.84, 0.72, 1.0)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    N, L = nt.nodes, nt.links

    def node(t, **kw):
        n = N.new(t)
        for k, v in kw.items():
            setattr(n, k, v)
        return n

    def mth(op, a, b=None, clamp=False):
        n = node("ShaderNodeMath", operation=op)
        n.use_clamp = clamp
        for idx, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[idx].default_value = v
            else:
                L.new(v, n.inputs[idx])
        return n.outputs[0]

    def in_range(x, lo, hi):
        return mth("MULTIPLY", mth("GREATER_THAN", x, lo), mth("LESS_THAN", x, hi))

    uv = node("ShaderNodeUVMap")
    uv.uv_map = "UVMap"
    sep = node("ShaderNodeSeparateXYZ")
    L.new(uv.outputs["UV"], sep.inputs["Vector"])
    cu = mth("DIVIDE", sep.outputs["X"], 3.0)
    cv = mth("DIVIDE", sep.outputs["Y"], 3.1)
    iu, iv = mth("FLOOR", cu), mth("FLOOR", cv)
    fu, fv = mth("FRACT", cu), mth("FRACT", cv)
    comb = node("ShaderNodeCombineXYZ")
    L.new(iu, comb.inputs["X"])
    L.new(iv, comb.inputs["Y"])
    rnd = node("ShaderNodeTexWhiteNoise", noise_dimensions="3D")
    L.new(comb.outputs["Vector"], rnd.inputs["Vector"])
    r1 = rnd.outputs["Value"]
    comb2 = node("ShaderNodeCombineXYZ")
    L.new(iu, comb2.inputs["X"])
    L.new(mth("ADD", iv, 17.0), comb2.inputs["Y"])
    rnd2 = node("ShaderNodeTexWhiteNoise", noise_dimensions="3D")
    L.new(comb2.outputs["Vector"], rnd2.inputs["Vector"])
    r2 = rnd2.outputs["Value"]
    ground = mth("LESS_THAN", iv, 0.5)
    upper = mth("SUBTRACT", 1.0, ground)
    skip = mth("LESS_THAN", r1, 0.07)                     # a few blind windows
    keep = mth("SUBTRACT", 1.0, skip)
    glass_win = mth("MULTIPLY", mth("MULTIPLY", in_range(fu, 0.31, 0.69), in_range(fv, 0.30, 0.76)), keep)
    frame_win = mth("MULTIPLY", mth("MULTIPLY", in_range(fu, 0.26, 0.74), in_range(fv, 0.25, 0.81)), keep)
    door_cell = mth("MULTIPLY", ground, mth("LESS_THAN", r2, 0.16))
    door = mth("MULTIPLY", door_cell, mth("MULTIPLY", in_range(fu, 0.30, 0.70), in_range(fv, 0.0, 0.72)))
    glass = mth("MULTIPLY", glass_win, mth("SUBTRACT", 1.0, door))
    frame = mth("MULTIPLY", frame_win, mth("SUBTRACT", 1.0, door))
    attr = node("ShaderNodeAttribute", attribute_name="Col", attribute_type="GEOMETRY")

    def mix(a_col, b_col, fac):
        mx = node("ShaderNodeMix", data_type="RGBA")
        L.new(fac, mx.inputs["Factor"])
        for k, v in (("A", a_col), ("B", b_col)):
            if isinstance(v, tuple):
                mx.inputs[k].default_value = v
            else:
                L.new(v, mx.inputs[k])
        return mx.outputs["Result"]

    col = mix(attr.outputs["Color"], (0.93, 0.92, 0.88, 1.0), frame)
    glass_col = mix((0.03, 0.05, 0.08, 1.0), (0.09, 0.14, 0.20, 1.0), mth("LESS_THAN", r2, 0.3))
    col = mix(col, glass_col, glass)
    col = mix(col, (0.22, 0.12, 0.06, 1.0), door)
    bsdf = node("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.9
    L.new(col, bsdf.inputs["Base Color"])
    L.new(mth("SUBTRACT", 0.9, mth("MULTIPLY", glass, 0.75)), bsdf.inputs["Roughness"])
    out = node("ShaderNodeOutputMaterial")
    L.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return m


def _ground_material(png, sat=None):
    """Ground map image (roads, parks, water) or satellite imagery on the terrain."""
    m = bpy.data.materials.new("GIS Map Ground")
    m.diffuse_color = (0.62, 0.6, 0.55, 1.0)
    if not png and sat is None:
        return m
    if sat is not None:
        img = sat
        png = None
    if png:
        import os
        import tempfile
        path = os.path.join(tempfile.gettempdir(), "geomaplite_ground_%d.png" % abs(hash(png[:64] + png[-64:] + bytes(str(len(png)), "ascii"))))
        with open(path, "wb") as f:
            f.write(png)
        img = bpy.data.images.load(path)
        img.name = "GIS Map Ground Map"
        img.pack()
        img.colorspace_settings.name = "sRGB"
        os.remove(path)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 1.0
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    tex.interpolation = "Cubic"
    tex.extension = "EXTEND"
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return m


def _tile_material():
    """Terracotta tile roof from nodes: brick pattern on the roof UVs (1 UV unit = 1 m along the slope)."""
    m = bpy.data.materials.get("GIS Map Roof Tiles")
    if m is not None:
        return m
    m = bpy.data.materials.new("GIS Map Roof Tiles")
    m.diffuse_color = (0.62, 0.27, 0.15, 1.0)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.75
    uv = nt.nodes.new("ShaderNodeUVMap")
    uv.uv_map = "UVMap"
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (1.0, 1.0, 1.0)
    br = nt.nodes.new("ShaderNodeTexBrick")
    br.inputs["Color1"].default_value = (0.66, 0.26, 0.13, 1)
    br.inputs["Color2"].default_value = (0.52, 0.19, 0.10, 1)
    br.inputs["Mortar"].default_value = (0.25, 0.10, 0.07, 1)
    br.inputs["Scale"].default_value = 3.2
    br.inputs["Mortar Size"].default_value = 0.025
    br.inputs["Brick Width"].default_value = 0.5
    br.inputs["Row Height"].default_value = 0.35
    br.offset = 0.5
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.6
    nt.links.new(uv.outputs["UV"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], br.inputs["Vector"])
    # per-building tint: tile tone variation, or the colour of the roof:colour tag
    tint = nt.nodes.new("ShaderNodeAttribute")
    tint.attribute_name = "RoofTint"
    tint.attribute_type = "GEOMETRY"
    mul = nt.nodes.new("ShaderNodeMix")
    mul.data_type = "RGBA"
    mul.blend_type = "MULTIPLY"
    mul.inputs["Factor"].default_value = 1.0
    nt.links.new(br.outputs["Color"], mul.inputs["A"])
    nt.links.new(tint.outputs["Color"], mul.inputs["B"])
    bw = nt.nodes.new("ShaderNodeRGBToBW")
    nt.links.new(br.outputs["Color"], bw.inputs["Color"])
    sc = nt.nodes.new("ShaderNodeMix")
    sc.data_type = "RGBA"
    sc.blend_type = "MULTIPLY"
    sc.inputs["Factor"].default_value = 1.0
    nt.links.new(tint.outputs["Color"], sc.inputs["A"])
    k = nt.nodes.new("ShaderNodeMath")
    k.operation = "DIVIDE"
    k.inputs[1].default_value = 0.38
    nt.links.new(bw.outputs["Val"], k.inputs[0])
    kc = nt.nodes.new("ShaderNodeCombineColor")
    for nm in ("Red", "Green", "Blue"):
        nt.links.new(k.outputs[0], kc.inputs[nm])
    nt.links.new(kc.outputs["Color"], sc.inputs["B"])
    pick = nt.nodes.new("ShaderNodeMix")
    pick.data_type = "RGBA"
    nt.links.new(tint.outputs["Alpha"], pick.inputs["Factor"])
    nt.links.new(mul.outputs["Result"], pick.inputs["A"])
    nt.links.new(sc.outputs["Result"], pick.inputs["B"])
    nt.links.new(pick.outputs["Result"], bsdf.inputs["Base Color"])
    nt.links.new(br.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return m


LAYERS = ("buildings", "roads", "rail", "water", "green")

def fetch_inputs(lat, lon, size_m, server=None, roof_style="AUTO", cancel=None, progress=None, use_osm=True,
                 imagery_url="", osm_file="", cache_dir=None, dem_file="", ortho_file="", use_overture=True, topo_key="", topo_dem="AUTO", photo_quality="NORMAL", flat_ground=False,
                 layers=LAYERS, level_h=3.0, default_h=6.0):
    """Everything that needs the network or heavy Python, with no bpy calls (safe in a worker thread)."""
    from . import imagery
    img_credit = ""
    auto_img = imagery_url.strip().upper() == "AUTO"
    if auto_img:
        imagery_url, img_credit, _nc = imagery.auto_source(lat, lon)
    elif imagery.named_source(imagery_url.strip().upper(), lat, lon):
        auto_img = True  # same credit, note and edge-tile fallback as AUTO
        imagery_url, img_credit = imagery.named_source(imagery_url.strip().upper(), lat, lon)
    if imagery_url.strip().upper() in imagery.PRESETS:
        imagery_url = imagery.PRESETS[imagery_url.strip().upper()]
    if imagery_url.strip():
        imagery_url = imagery.check_template(imagery_url)
    half = (min(size_m, 1000.0)) / 2.0
    frame = geo.LocalFrame(lat, lon)
    s, w, n, e = frame.bbox(half)
    cache = cache_dir or _cache_dir()
    data = {"elements": []}
    if use_osm:
        servers = None
        if server and server != "AUTO":
            servers = [server] + [u for u in osm.SERVERS if u != server]
        if osm_file:
            data = {"elements": files.read_osm_xml(osm_file, (s, w, n, e))}
            if not data["elements"]:
                raise ValueError("The OSM file has nothing inside this area. Check the coordinates and size")
        else:
            data = osm.fetch_area(s, w, n, e, cache_dir=cache, servers=servers, cancel=cancel, progress=progress)
    extra_note = False
    if use_overture and use_osm and "buildings" in layers:
        try:
            extra = overture.fetch_buildings(s, w, n, e, cache_dir=cache, cancel=cancel)
            extra = overture.merge_missing(data["elements"], extra)
            if extra:
                data = {"elements": list(data["elements"]) + extra}
                extra_note = True
        except overture.OvertureError as ex:
            if cancel and cancel():
                raise osm.OverpassError("Cancelled.")
            print("GIS Map: extra building footprints skipped:", ex)
    items = buildings.extract(data, frame, roof_style, level_h, default_h) if "buildings" in layers else []
    pad = 20.0 if half < 3000 else 100.0
    ps, pw, pn, pe = frame.bbox(half + pad)
    raw = terrain.Elevation(ps, pw, pn, pe, terrain.pick_zoom(lat, half), cache_dir=cache)
    dem_from_topo = False
    if topo_dem == "AUTO":
        topo_dem = opentopo.best_for(lat, lon)
    if topo_key.strip() and not dem_file and not flat_ground:
        try:
            dem_file = opentopo.fetch(lat, lon, half + pad, topo_key, topo_dem, cache, cancel=cancel)
            dem_from_topo = True
        except opentopo.OpenTopoError as e:
            raise ValueError(str(e))
    ortho = None
    if dem_file or ortho_file:
        from . import geotiff
        try:
            if dem_file:
                covered = False
                for info in geotiff.mosaic([geotiff.read(t) for t in dem_tiles(dem_file)]):
                    dem = geotiff.Sampler(info)
                    south, west, north, east = dem.bounds
                    if south > pn or north < ps or west > pe or east < pw:
                        continue
                    covered = covered or (south < lat < north and west < lon < east)
                    raw = _DemChain(dem, raw)
                if not covered:
                    raise ValueError("The elevation file does not cover the build centre. Check the coordinates")
            if ortho_file:
                ortho = geotiff.Sampler(ortho_file if isinstance(ortho_file, dict) else geotiff.read(ortho_file))
        except geotiff.GeoTiffError as e:
            raise ValueError(str(e))
    feats = filter_layers(features.extract(data, frame), layers)
    ext = half + pad
    box = (-ext, -ext, ext, ext)
    sea = features.sea_polygons(feats["coast"], box)
    cv = raster.paint(feats, box, max(0.5, 2 * ext / 4096.0), sea, rural=len(items) < 25 or len(items) / max(0.01, (2 * half / 1000.0) ** 2) < 500)
    trees = list(feats["trees"]) + features.scatter_wood(feats["areas"], half)
    trees = [t for t in trees if abs(t[0]) <= half and abs(t[1]) <= half][:9000]
    width_of = {}
    for r in feats["roads"]:
        if r.get("name"):
            width_of[r["name"]] = max(width_of.get(r["name"], 0.0), r["width"])
    labels = [(n_, x, y, a, ln, width_of.get(n_, 6.0)) for (n_, x, y, a, ln) in features.street_labels(feats["roads"])]
    img = None
    img_note = "No imagery: painted map"
    if imagery_url.strip():
        z, tiles = imagery.quality_plan(frame, ext, imagery_url, photo_quality)
        stats = {}
        fb = imagery.EOX_URL if (auto_img and imagery_url != imagery.EOX_URL) else None  # tiles outside the national service come from Sentinel-2
        try:
            img = dict(z=z, files=imagery.fetch(imagery_url, z, tiles, cache, cancel=cancel, progress=progress, fallback=fb, stats=stats))
            if auto_img:
                short = imagery.short_name(img_credit)
                blank, total = stats.get("blank", 0), max(stats.get("total", 0), 1)
                if blank >= total:
                    img_credit = imagery.EOX_CREDIT
                    img_note = "Imagery: Sentinel-2 10 m (no open aerial photo here)"
                elif blank:
                    img_credit += "; " + imagery.EOX_CREDIT + " (edge tiles)"
                    img_note = "Imagery: %s; %d of %d edge tiles Sentinel-2" % (short, blank, total)
                elif imagery_url == imagery.EOX_URL:
                    img_note = "Imagery: Sentinel-2 10 m (no open aerial photo here)"
                else:
                    img_note = "Imagery: " + short
            else:
                img_note = "Imagery: your tile source"
        except Exception:
            if not auto_img or (cancel and cancel()):
                raise
            img = None  # AUTO: no network or source down -> painted map instead of a failed build
            img_note = "No imagery (offline or source down): painted map"
    if flat_ground:
        raw = _Flat(max(0.0, raw.height(lat, lon)))
    raw = terrain.FlatPlazas(raw, frame, [a["outer"] for a in feats["areas"] if a["kind"] == "plaza"])
    return dict(lat=lat, lon=lon, half=half, frame=frame, items=items, raw=raw, pad=pad, ground_png=cv.png(),
                trees=trees, labels=labels, addresses=features.addresses(items, feats["roads"]),
                footprints=[dict(o=[[round(x, 2), round(y, 2)] for x, y in b["outer"]],
                                 h=[[[round(x, 2), round(y, 2)] for x, y in r] for r in b.get("holes", [])]) for b in items], imagery=img, imagery_credit=img_credit if img else "", imagery_note=img_note, overture=extra_note, ortho=ortho, feats=feats, topo=(topo_dem if topo_key.strip() and dem_from_topo else None))


def _satellite_image(inp):
    """Mosaic the downloaded tiles and resample them onto the terrain square (needs numpy, shipped with Blender)."""
    import math
    import numpy as np
    z, files = inp["imagery"]["z"], inp["imagery"]["files"]
    xs = [x for x, _ in files]
    ys = [y for _, y in files]
    xmin, ymin = min(xs), min(ys)
    mos = np.zeros(((max(ys) - ymin + 1) * 256, (max(xs) - xmin + 1) * 256, 4), np.float32)
    for (x, y), path in files.items():
        im = bpy.data.images.load(path)
        w, h = im.size
        a = np.empty(w * h * 4, np.float32)
        im.pixels.foreach_get(a)
        a = a.reshape(h, w, 4)[::-1]
        if w != 256:
            a = a[:: max(1, h // 256), :: max(1, w // 256)][:256, :256]
        mos[(y - ymin) * 256:(y - ymin) * 256 + a.shape[0], (x - xmin) * 256:(x - xmin) * 256 + a.shape[1]] = a
        bpy.data.images.remove(im)
        if os.path.exists(path + ".fb"):  # a parent tile of the fallback: cut out our part and enlarge it
            with open(path + ".fb") as f:
                d, sx, sy = [int(v) for v in (f.read() or "0 0 0").split()[:3]]
            if d:
                c = 256 >> d
                part = mos[(y - ymin) * 256 + sy * c:(y - ymin) * 256 + (sy + 1) * c, (x - xmin) * 256 + sx * c:(x - xmin) * 256 + (sx + 1) * c].copy()
                mos[(y - ymin) * 256:(y - ymin + 1) * 256, (x - xmin) * 256:(x - xmin + 1) * 256] = part.repeat(1 << d, 0).repeat(1 << d, 1)
    mos[..., 3] = 1.0
    frame, ext = inp["frame"], inp["half"] + inp["pad"]
    span = 2.0 * ext / (156543.034 * math.cos(math.radians(frame.lat0)) / 2 ** z)  # source pixels across the area
    n = int(min(4096, max(2048, span)))
    cols = np.linspace(-ext, ext, n)
    rows = np.linspace(ext, -ext, n)
    lons = np.array([frame.to_geo(float(x), 0.0)[1] for x in cols])
    lats = np.array([frame.to_geo(0.0, float(y))[0] for y in rows])
    scale = 256.0 * (2 ** z)
    px = (lons + 180.0) / 360.0 * scale - xmin * 256
    la = np.radians(lats)
    py = (1.0 - np.log(np.tan(la) + 1.0 / np.cos(la)) / math.pi) / 2.0 * scale - ymin * 256
    ix = np.clip(px.astype(np.int64), 0, mos.shape[1] - 1)
    iy = np.clip(py.astype(np.int64), 0, mos.shape[0] - 1)
    out = mos[iy[:, None], ix[None, :]][::-1]
    img = bpy.data.images.new("GIS Map Ground Map", n, n)
    img.pixels.foreach_set(np.ascontiguousarray(out).ravel())
    img.pack()
    img.colorspace_settings.name = "sRGB"
    _satellite_image.last = (out, n, ext)
    return img


def _ortho_image(inp, n=2048):
    """Resample your own orthophoto / map GeoTIFF onto the terrain square."""
    import numpy as np
    smp = inp["ortho"]
    frame, ext = inp["frame"], inp["half"] + inp["pad"]
    xs = np.linspace(-ext, ext, n)
    ys = np.linspace(-ext, ext, n)  # bottom row first, Blender image order
    lats = np.array([frame.to_geo(0.0, float(y))[0] for y in ys])
    lons = np.array([frame.to_geo(float(x), 0.0)[1] for x in xs])
    LA, LO = np.meshgrid(lats, lons, indexing="ij")
    bands = smp.info["data"].shape[2]
    out = np.zeros((n, n, 4), np.float32)
    top = 255.0 if smp.info["data"].dtype == np.uint8 else float(np.nanmax(smp.info["data"])) or 1.0
    for b in range(3):
        v = smp.sample(LA, LO, band=min(b, bands - 1)) / top
        out[..., b] = np.where(np.isnan(v), 0.5, v)
    out[..., 3] = 1.0
    img = bpy.data.images.new("GIS Map Ground Map", n, n)
    img.pixels.foreach_set(np.ascontiguousarray(out).ravel())
    img.pack()
    img.colorspace_settings.name = "sRGB"
    _satellite_image.last = (out[::-1][::-1], n, ext)
    return img


def frame_view(context, size_m, area=None):
    """Level, comfortable start view: from the south, 50 degrees above the horizon, materials on."""
    import math
    from mathutils import Euler, Vector
    scr = context.screen
    if scr is None:
        return
    rot = Euler((math.radians(50), 0.0, 0.0), "XYZ").to_quaternion()
    for ar in ([area] if area is not None else list(scr.areas)):
        if ar.type != "VIEW_3D":
            continue
        sp = ar.spaces.active
        sp.shading.type = "MATERIAL"
        sp.clip_start = 1.0
        sp.clip_end = max(sp.clip_end, size_m * 20.0)
        r3 = sp.region_3d
        r3.view_perspective = "PERSP"
        r3.view_location = Vector((0.0, 0.0, 0.0))
        r3.view_rotation = rot
        r3.view_distance = size_m * 0.9
        sp.lens = 35.0


def bmesh_normals(ob):
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(ob.data)
    bm.free()


def _remove_old_city():
    """A new build replaces the previous GIS Map, so lookups by name (hover, find, drop) never reach an old city."""
    old = [c for c in bpy.data.collections if "geomaplite_lat" in c]
    for c in old:
        for ch in list(c.children_recursive):
            for ob in list(ch.objects):
                bpy.data.objects.remove(ob, do_unlink=True)
            bpy.data.collections.remove(ch)
        for ob in list(c.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
        bpy.data.collections.remove(c)
    for tn in ("GIS Map Addresses", "GIS Map Footprints"):
        t = bpy.data.texts.get(tn)
        if t is not None:
            bpy.data.texts.remove(t)
    for me in [m for m in bpy.data.meshes if m.users == 0 and m.name.startswith("GIS Map")]:
        bpy.data.meshes.remove(me)


def make_city(context, inp, base_plane=True):
    _remove_old_city()
    frame, half, pad, items = inp["frame"], inp["half"], inp["pad"], inp["items"]
    lat, lon = inp["lat"], inp["lon"]
    # lowest ground of the whole square sits on Z=0, so the city is never cut by Blender's floor grid
    ext = half + pad
    import math
    tstep = max(4.0, half / 150.0)
    tn = max(2, math.ceil(2 * ext / tstep) + 1)  # same grid as the terrain mesh, so its lowest vertex is exactly Z=0
    tstep = 2 * ext / (tn - 1)
    zs = []
    for j in range(tn):
        for i in range(tn):
            la, lo = frame.to_geo(-ext + i * tstep, -ext + j * tstep)
            zs.append(max(0.0, inp["raw"].height(la, lo)))
    z0 = min(zs)
    zk = max(0.1, float(getattr(context.scene.geomaplite, "z_scale", 1.0)))
    elev = _GroundWrap(inp["raw"], z0, zk)
    coll = bpy.data.collections.new("GIS Map")
    context.scene.collection.children.link(coll)
    ter = scene.build_terrain(frame, elev, half + pad, step=max(4.0, half / 150.0))
    sat = _satellite_image(inp) if inp.get("imagery") else (_ortho_image(inp) if inp.get("ortho") else None)
    roof_color = None
    if sat is not None:
        arr, an, aext = _satellite_image.last

        def roof_color(b):
            o = b["outer"]
            cx = sum(p[0] for p in o) / len(o)
            cy = sum(p[1] for p in o) / len(o)
            i = int(min(max((cx + aext) / (2 * aext) * (an - 1), 0), an - 1))
            j = int(min(max((cy + aext) / (2 * aext) * (an - 1), 0), an - 1))
            px = arr[max(0, j - 1):j + 2, max(0, i - 1):i + 2].reshape(-1, 4).mean(axis=0)
            return (float(px[0]) ** 2.2, float(px[1]) ** 2.2, float(px[2]) ** 2.2)  # image pixels are sRGB, the attribute is linear
    mats = [_wall_material(), _tile_material(), _material("GIS Map Flat Roof", (0.30, 0.30, 0.31, 1.0)),
            _material("GIS Map Chimney", (0.42, 0.22, 0.17, 1.0)), _material("GIS Map Bronze", (0.20, 0.32, 0.26, 1.0))]
    ter.data.materials.append(_ground_material(inp.get("ground_png"), sat))
    coll.objects.link(ter)
    if True:
        bld = scene.build_buildings(items, frame, elev, roof_color=roof_color)
        for m in mats:
            bld.data.materials.append(m)
        coll.objects.link(bld)
    if inp.get("trees"):
        tr = scene.build_trees(inp["trees"], frame, elev)
        tr.data.materials.append(_material("GIS Map Trunk", (0.30, 0.20, 0.12, 1.0)))
        tr.data.materials.append(_material("GIS Map Leaves", (0.20, 0.42, 0.18, 1.0)))
        coll.objects.link(tr)
    ft = inp.get("feats")
    if ft:
        def add(ob, mats):
            for nm, col in mats:
                ob.data.materials.append(_material(nm, col))
            bmesh_normals(ob)
            coll.objects.link(ob)
        add(details.build_furniture(ft["furn"], ft["roads"], frame, elev, half), details.FURNITURE_MATS)
        add(details.build_barriers(ft["barriers"], frame, elev, half), details.BARRIER_MATS)
        add(details.build_kerbs(ft["roads"], frame, elev, half), [("GIS Map Pavement", (0.74, 0.72, 0.68, 1.0))])
        add(details.build_traffic(ft["roads"], frame, elev, half), details.TRAFFIC_MATS)
        add(details.build_bridges(ft["roads"], ft["rails"], frame, elev, half), [("GIS Map Bridge", (0.66, 0.64, 0.60, 1.0))])
    if ft and ft.get("places"):
        pc = bpy.data.collections.new("GIS Map Places")
        coll.children.link(pc)
        pins = details.build_places(ft["places"], frame, elev, half, pc, _material("GIS Map Place Text", (0.05, 0.05, 0.07, 1.0)))
        for nm, col in details.PLACE_MATS:
            pins.data.materials.append(_material(nm, col))
        pc.objects.link(pins)
    if inp.get("labels"):
        lc = bpy.data.collections.new("GIS Map Street Names")
        coll.children.link(lc)
        scene.build_labels(inp["labels"], frame, elev, half, lc, _material("GIS Map Street Text", (0.97, 0.97, 0.95, 1.0)))
    if inp.get("addresses"):
        import json
        t = bpy.data.texts.new("GIS Map Addresses")
        t.write(json.dumps(inp["addresses"]))
        import time as _t
        t["geomaplite_stamp"] = _t.time()
    if inp.get("footprints"):
        import json
        t2 = bpy.data.texts.new("GIS Map Footprints")
        t2.write(json.dumps(inp["footprints"]))
    if base_plane:
        z = min(v.co.z for v in ter.data.vertices) - 2.0
        ext = half + pad + 200.0
        me = bpy.data.meshes.new("GIS Map Base")
        me.from_pydata([(-ext, -ext, z), (ext, -ext, z), (ext, ext, z), (-ext, ext, z)], [], [(0, 1, 2, 3)])
        base = bpy.data.objects.new("GIS Map Base", me)
        base.data.materials.append(_material("GIS Map Base Grey", (0.30, 0.30, 0.30, 1.0)))
        coll.objects.link(base)
    if getattr(context.scene.geomaplite, "lighting", True):
        try:
            setup_light(context.scene, 2 * half)
        except Exception:
            pass  # lighting is a nicety: never fail a build over it
    coll["geomaplite_z_scale"] = zk
    coll["geomaplite_z_offset"] = z0  # metres of real elevation subtracted so the city sits at Z=0
    coll["geomaplite_lat"] = lat
    coll["geomaplite_lon"] = lon
    coll["geomaplite_size_m"] = 2 * half
    try:
        bpy.context.scene.geomaplite.imagery_info = inp.get("imagery_note", "")
        bpy.context.scene.geomaplite.built_sig = settings_sig(bpy.context.scene.geomaplite)
    except AttributeError:
        pass
    coll["geomaplite_attribution"] = ATTRIBUTION + ("; " + overture.ATTRIBUTION if inp.get("overture") else "") + ("; " + inp["imagery_credit"] if inp.get("imagery_credit") else "") + ("; " + opentopo.credit(inp["topo"]) if inp.get("topo") else "")
    return len(items), coll


def setup_light(scn, size):
    """Warm low sun and a hazy gradient sky so the city has shadows and a horizon. Replaces the empty default world only once."""
    import math as _m
    if "GIS Map Sun" not in bpy.data.objects:
        ld = bpy.data.lights.new("GIS Map Sun", "SUN")
        ld.energy = 4.0
        ld.color = (1.0, 0.90, 0.75)
        ld.angle = _m.radians(2.0)
        ob = bpy.data.objects.new("GIS Map Sun", ld)
        ob.rotation_euler = (_m.radians(62), 0.0, _m.radians(-35))  # sun in the south-south-west, 28 degrees above the horizon
        scn.collection.objects.link(ob)
    w = scn.world
    if w is None or w.get("geomaplite_sky") is None:
        w = bpy.data.worlds.new("GIS Map Sky")
        w.use_nodes = True
        nt = w.node_tree
        nt.nodes.clear()
        tc = nt.nodes.new("ShaderNodeTexCoord")
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.inputs["From Min"].default_value = -0.02
        mr.inputs["From Max"].default_value = 0.55
        mr.clamp = True
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.inputs["A"].default_value = (0.86, 0.88, 0.90, 1.0)  # horizon haze
        mix.inputs["B"].default_value = (0.30, 0.52, 0.86, 1.0)  # zenith blue
        bg = nt.nodes.new("ShaderNodeBackground")
        bg.inputs["Strength"].default_value = 0.6
        out = nt.nodes.new("ShaderNodeOutputWorld")
        nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
        nt.links.new(sep.outputs["Z"], mr.inputs["Value"])
        nt.links.new(mr.outputs["Result"], mix.inputs["Factor"])
        nt.links.new(mix.outputs["Result"], bg.inputs["Color"])
        nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
        w["geomaplite_sky"] = 1
        scn.world = w


def build_city(context, lat, lon, size_m, server=None, roof_style="AUTO", base_plane=True, report=None):
    return make_city(context, fetch_inputs(lat, lon, size_m, server, roof_style), base_plane)


_BANNER = {"handle": None, "lines": [], "frac": None}


def _banner_draw():
    import blf
    import gpu
    from gpu_extras.batch import batch_for_shader
    lines = _BANNER["lines"]
    if not lines:
        return
    reg = bpy.context.region
    if reg is None:
        return
    w, h = reg.width, reg.height
    bw, bh = min(560, w - 40), 56 + 26 * len(lines)
    x0, y0 = (w - bw) / 2, h * 0.62 - bh / 2
    sh = gpu.shader.from_builtin("UNIFORM_COLOR")
    gpu.state.blend_set("ALPHA")
    sh.bind()
    sh.uniform_float("color", (0.05, 0.06, 0.08, 0.86))
    batch_for_shader(sh, "TRI_FAN", {"pos": [(x0, y0), (x0 + bw, y0), (x0 + bw, y0 + bh), (x0, y0 + bh)]}).draw(sh)
    sh.uniform_float("color", (1.0, 0.45, 0.1, 1.0))
    batch_for_shader(sh, "TRI_FAN", {"pos": [(x0, y0 + bh - 5), (x0 + bw, y0 + bh - 5), (x0 + bw, y0 + bh), (x0, y0 + bh)]}).draw(sh)
    blf.color(0, 1, 1, 1, 1)
    for i, (txt, size) in enumerate(lines):
        blf.size(0, size)
        blf.position(0, x0 + 22, y0 + bh - 38 - 26 * i, 0)
        blf.draw(0, txt)
    if _BANNER["frac"] is not None:
        bx, by, bwid = x0 + 22, y0 + 14, bw - 44
        sh.uniform_float("color", (0.25, 0.27, 0.30, 1.0))
        batch_for_shader(sh, "TRI_FAN", {"pos": [(bx, by), (bx + bwid, by), (bx + bwid, by + 8), (bx, by + 8)]}).draw(sh)
        sh.uniform_float("color", (1.0, 0.45, 0.1, 1.0))
        fw = bwid * max(0.0, min(1.0, _BANNER["frac"]))
        batch_for_shader(sh, "TRI_FAN", {"pos": [(bx, by), (bx + fw, by), (bx + fw, by + 8), (bx, by + 8)]}).draw(sh)
    gpu.state.blend_set("NONE")


def _banner_show(lines, frac=None):
    _BANNER["lines"] = lines
    _BANNER["frac"] = frac
    if _BANNER["handle"] is None:
        _BANNER["handle"] = bpy.types.SpaceView3D.draw_handler_add(_banner_draw, (), "WINDOW", "POST_PIXEL")
    try:
        for win in bpy.context.window_manager.windows:
            for a in win.screen.areas:
                if a.type == "VIEW_3D":
                    a.tag_redraw()
    except (AttributeError, RuntimeError):
        pass


def _banner_hide():
    _BANNER["lines"] = []
    if _BANNER["handle"] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_BANNER["handle"], "WINDOW")
        except (ValueError, RuntimeError):
            pass
        _BANNER["handle"] = None
    try:
        for win in bpy.context.window_manager.windows:
            for a in win.screen.areas:
                if a.type == "VIEW_3D":
                    a.tag_redraw()
    except (AttributeError, RuntimeError):
        pass


class GEOMAPLITE_OT_build(bpy.types.Operator):
    bl_idname = "geomaplite.build"
    bl_label = "Build city"
    bl_description = "Download buildings and terrain for the area and build the city. Esc cancels the download"
    bl_options = {"REGISTER", "UNDO"}

    sync: BoolProperty(default=False, options={"HIDDEN", "SKIP_SAVE"})

    _thread = None
    _timer = None
    _state = None

    def _fail(self, e):
        if isinstance(e, (ValueError, osm.OverpassError, terrain.TileError, imagery.ImageryError)):
            self.report({"ERROR"}, str(e))
        else:
            import traceback
            traceback.print_exception(type(e), e, e.__traceback__)
            self.report({"ERROR"}, "Could not build the city: %s: %s" % (type(e).__name__, e))
        return {"CANCELLED"}

    def _done(self, context, inp):
        p = context.scene.geomaplite
        try:
            count, coll = make_city(context, inp, p.base_plane)
            frame_view(context, 2 * inp["half"])
        except Exception as e:
            return self._fail(e)
        self.report({"INFO"}, "%s. %s%s" % ("%d buildings" % count if count else "Terrain built", ATTRIBUTION, (" " + overture.ATTRIBUTION) if inp.get("overture") else ""))
        return {"FINISHED"}

    def execute(self, context):
        p = context.scene.geomaplite
        try:
            lat, lon = parse_coords(p.coords)
            remember_place(lat, lon)
            inp = fetch_inputs(lat, lon, p.size_m, p.server, p.roof_style, use_osm=p.use_osm, imagery_url=imagery_choice(p), osm_file=bpy.path.abspath(p.osm_file),
                               dem_file=bpy.path.abspath(p.dem_file), ortho_file=ortho_choice(p), use_overture=p.use_overture,
                               topo_key=_topo_key(), topo_dem=p.topo_dem, photo_quality=p.photo_quality, flat_ground=p.flat_ground, layers=layer_choice(p), level_h=p.level_height, default_h=p.default_height)
        except Exception as e:
            return self._fail(e)
        return self._done(context, inp)

    def invoke(self, context, event):
        import threading
        if self.sync:
            return self.execute(context)
        p = context.scene.geomaplite
        try:
            lat, lon = parse_coords(p.coords)
            remember_place(lat, lon)
            _online_guard()
        except Exception as e:
            return self._fail(e)
        _ALLOWED[0] = True  # checked here on the main thread; worker must not touch bpy
        cache_dir = _cache_dir()
        st = self._state = {"done": False, "err": None, "inp": None, "cancel": False, "msg": "Starting", "frac": 0.0}
        size, server, style = p.size_m, p.server, p.roof_style
        use_osm, img_url, osm_file = p.use_osm, imagery_choice(p), bpy.path.abspath(p.osm_file)
        dem_file = bpy.path.abspath(p.dem_file)
        try:
            ortho_file = ortho_choice(p)
        except Exception as e:
            return self._fail(e)
        use_ov = p.use_overture
        topo_key, topo_dem = _topo_key(), p.topo_dem
        quality, flat = p.photo_quality, p.flat_ground
        layers = layer_choice(p)
        level_h, default_h = p.level_height, p.default_height

        def work():
            try:
                st["inp"] = fetch_inputs(lat, lon, size, server, style, layers=layers, level_h=level_h, default_h=default_h, use_osm=use_osm, imagery_url=img_url, osm_file=osm_file, cache_dir=cache_dir, dem_file=dem_file, ortho_file=ortho_file, cancel=lambda: st["cancel"], use_overture=use_ov, topo_key=topo_key, topo_dem=topo_dem, photo_quality=quality, flat_ground=flat,
                                         progress=lambda i, n: st.update(msg="Downloading map part %d of %d" % (i + 1, n), frac=(i + 1) / float(n + 1)))
            except Exception as e:
                st["err"] = e
            st["done"] = True
        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()
        import time
        st["t0"] = time.time()
        st["phase"] = "download"
        _banner_show([("GIS Map: downloading the map data", 20), ("A new area can take 1-2 minutes. The same area later loads in seconds.", 14), ("Esc = cancel", 13)])
        wm = context.window_manager
        wm.progress_begin(0, 100)
        self._timer = wm.event_timer_add(0.25, window=context.window)
        wm.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def cancel(self, context):
        if self._state:
            self._state["cancel"] = True
        _ALLOWED[0] = None
        _banner_hide()
        try:
            context.window_manager.progress_end()
        except (AttributeError, RuntimeError):
            pass
        try:
            if self._timer is not None:
                context.window_manager.event_timer_remove(self._timer)
                self._timer = None
            if context.area:
                context.area.header_text_set(None)
        except (ReferenceError, RuntimeError):
            pass

    def modal(self, context, event):
        st = self._state
        if event.type == "ESC" and event.value == "PRESS":
            self.cancel(context)  # the download thread stops at the next map part; its result is dropped
            self.report({"INFO"}, "Cancelled")
            return {"CANCELLED"}
        if event.type != "TIMER":
            return {"RUNNING_MODAL"}
        import time
        el = int(time.time() - st["t0"])
        if st["phase"] == "build":
            st["phase"] = "building"  # the banner was drawn once; now do the heavy part
            return {"RUNNING_MODAL"}
        if st["phase"] == "building":
            wm = context.window_manager
            wm.event_timer_remove(self._timer)
            self._timer = None
            res = self._done(context, st["inp"])
            _banner_hide()
            wm.progress_end()
            return res
        _banner_show([("GIS Map: %s" % st["msg"], 20), ("%d s. A new area can take 1-2 minutes. The same area later loads in seconds." % el, 14), ("Esc = cancel", 13)], st["frac"])
        context.window_manager.progress_update(int(5 + 90 * st["frac"]))
        if context.area:
            context.area.header_text_set("GIS Map: %s   %d s   (Esc = cancel)" % (st["msg"], el))
        if not st["done"]:
            return {"RUNNING_MODAL"}
        _ALLOWED[0] = None
        if context.area:
            context.area.header_text_set(None)
        if st["err"] is not None:
            wm = context.window_manager
            wm.event_timer_remove(self._timer)
            self._timer = None
            _banner_hide()
            wm.progress_end()
            if st["cancel"]:
                self.report({"INFO"}, "Cancelled")
                return {"CANCELLED"}
            return self._fail(st["err"])
        _banner_show([("GIS Map: building the city in Blender", 20), ("Almost done. The window may pause for a few seconds.", 14)])
        st["phase"] = "build"
        return {"RUNNING_MODAL"}


def _run_on_enter(prop, run):
    """Blender calls this when a text field is confirmed with Enter (or left after typing): press its button."""
    def update(self, context):
        if getattr(self, prop).strip() and not bpy.app.background and context.window:
            run()
    return update


class GeoMapLiteProps(bpy.types.PropertyGroup):
    built_sig: StringProperty(options={"HIDDEN"})
    show_advanced: BoolProperty(name="Advanced settings", default=False)
    coords: StringProperty(name="Lat, Lon", default="",
                           description="Paste coordinates copied from any map: 38.7139, -9.1394")
    size_m: FloatProperty(name="Area size (m)", default=500.0, min=100.0, max=1000.0)
    server: EnumProperty(name="Server", items=[
        ("AUTO", "Automatic", "Try the servers in turn"),
        ("https://overpass-api.de/api/interpreter", "overpass-api.de", ""),
        ("https://overpass.kumi.systems/api/interpreter", "kumi.systems", ""),
        ("https://overpass.private.coffee/api/interpreter", "private.coffee", "")], default="AUTO")
    roof_style: EnumProperty(name="Roofs", items=[("AUTO", "Auto", "Tiled pitched roofs on houses, flat on modern and large buildings"), ("PITCHED", "Tiled everywhere", "Pitched tile roof on every building unless OSM says flat"), ("FLAT", "Flat", "Flat roofs only")], default="AUTO")
    use_overture: BoolProperty(name="Add missing buildings (Overture)", default=True,
                               description="Also download building footprints from Overture Maps (Microsoft and Google ML footprints) where OpenStreetMap has none. Good for villages. Heights are guessed, so these houses are plain")
    base_plane: BoolProperty(name="Grey base plane", default=True)
    lighting: BoolProperty(name="Add sun and sky", default=True, description="Add a warm low sun and a hazy sky on the first build")
    level_height: FloatProperty(name="Floor height (m)", default=3.0, min=2.0, max=8.0,
                                description="Height of one floor, used where the map gives the number of floors")
    default_height: FloatProperty(name="Unknown height (m)", default=6.0, min=2.0, max=100.0,
                                  description="Height of a building the map gives no height or floors for")
    flat_ground: BoolProperty(name="Flat ground", default=False,
                              description="Level terrain. Use for flat city centres, where free elevation data mistakes roofs for hills")
    z_scale: FloatProperty(name="Height exaggeration", default=1.0, min=0.5, max=10.0, soft_max=5.0,
                           description="Stretch the terrain heights. 1 = true scale. Use 2-3 to make gullies and valleys easier to see")
    place_text: StringProperty(name="Place", default="", description="City, street or address to look up, for example: Alfama, Lisbon",
                               update=_run_on_enter("place_text", lambda: bpy.ops.geomaplite.goto_place("INVOKE_DEFAULT")))
    find_text: StringProperty(name="Find", default="", description="GPS coordinates or an address / place name from the built area",
                              update=_run_on_enter("find_text", lambda: bpy.ops.geomaplite.find("INVOKE_DEFAULT")))
    layer_buildings: BoolProperty(name="Buildings", default=True)
    layer_roads: BoolProperty(name="Roads", default=True)
    layer_rail: BoolProperty(name="Railways", default=True)
    layer_water: BoolProperty(name="Water", default=True)
    layer_green: BoolProperty(name="Greenery", default=True, description="Parks, forests and trees")
    use_osm: BoolProperty(name="Map objects", default=True,
                          description="Off: only terrain (and imagery). Use it for canyons, mountains and large areas")
    osm_file: StringProperty(name="OSM file", default="", subtype="FILE_PATH",
                             description="Use a saved .osm file instead of downloading (works offline). Empty: download")
    dem_file: StringProperty(name="DEM file", default="", subtype="FILE_PATH",
                             description="Your own elevation raster (GeoTIFF in WGS84, Web Mercator, UTM or a national grid). Empty: free world terrain")
    topo_dem: EnumProperty(name="Terrain", items=[("AUTO", "Auto", "Bare ground in Europe, Copernicus elsewhere")] + list(opentopo.SOURCES),
                           default="AUTO", description="Which OpenTopography elevation data to download (needs the key)")
    photo_quality: EnumProperty(name="Quality", items=[
        ("FAST", "Fast", "Softer ground photo, quickest download"),
        ("NORMAL", "Normal", "About 0.5 m per pixel where a national photo exists"),
        ("SHARP", "Sharp (slow)", "Up to 25 cm per pixel. About 4 times more to download: several minutes for 500 m, much longer for 1 km")], default="NORMAL")
    ortho_file: StringProperty(name="Your photo", default="", subtype="FILE_PATH",
                               description="Your own orthophoto or map: GeoTIFF, or JPG/PNG with a world file (.jgw/.pgw) and .prj. Draped on the ground")
    imagery_info: StringProperty(name="Imagery result", default="")
    imagery_source: EnumProperty(name="Photo", default="AUTO", description="Where the ground photo comes from",
                                 items=[(k, label, "") for k, label in SOURCE_ITEMS])
    imagery_url: StringProperty(name="Imagery tiles", default="AUTO",
                                description="AUTO = free satellite or aerial photos picked from the coordinates (national aerial photos where the licence allows, elsewhere Sentinel-2 "
                                            "CC BY 4.0). Or your own tile address with {z}/{x}/{y}; check its licence. Empty = painted map")


class GEOMAPLITE_OT_align_view(bpy.types.Operator):
    bl_idname = "geomaplite.align_view"
    bl_label = "Level view (south to north)"
    bl_description = "Look at the city from the south, 50 degrees above the horizon, with materials on"

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D"

    def execute(self, context):
        size = 1000.0
        for c in bpy.data.collections:
            if "geomaplite_size_m" in c:
                size = float(c["geomaplite_size_m"])
        frame_view(context, size, area=context.area)
        return {"FINISHED"}


class GEOMAPLITE_PT_panel(bpy.types.Panel):
    bl_label = "GIS Map"
    bl_idname = "GEOMAPLITE_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "GIS Map Lite"

    def draw(self, context):
        p = context.scene.geomaplite
        col = self.layout.column()
        if online_blocked():
            box = col.box()
            box.label(text="Blender blocks internet access", icon="ERROR")
            box.label(text="GIS Map needs it for map and photos.")
            box.operator("geomaplite.allow_online", icon="CHECKMARK")
        col.operator("geomaplite.pick_map", icon="WORLD_DATA")
        row = col.row(align=True)
        row.prop(p, "place_text", text="")
        row.operator("geomaplite.goto_place", text="Go to")
        col.prop(p, "coords")
        col.prop(p, "size_m")
        big = col.column()
        big.scale_y = 1.5
        big.operator("geomaplite.build", icon="WORLD")
        if not p.show_advanced:
            rebuild_notice(col, p)
        col.prop(p, "photo_quality")
        if p.photo_quality == "SHARP":
            warn = col.column(align=True)
            warn.label(text="Sharp photo downloads 4x more.", icon="ERROR")
            warn.label(text="First build can take many minutes.")
        col.prop(p, "show_advanced", icon="TRIA_DOWN" if p.show_advanced else "TRIA_RIGHT", emboss=False)
        if p.imagery_info:
            import textwrap
            for line in textwrap.wrap(p.imagery_info, 44):
                col.label(text=line)
        col.prop(p, "flat_ground")
        if p.show_advanced:
            col.prop(p, "roof_style")
            col.prop(p, "level_height")
            col.prop(p, "default_height")
            col.prop(p, "base_plane")
            col.prop(p, "z_scale")
            col.prop(p, "lighting")
            col.prop(p, "use_osm")
            if p.use_osm:
                grid = col.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
                for k in LAYERS:
                    grid.prop(p, "layer_" + k)
            col.prop(p, "use_overture")
            col.prop(p, "imagery_source")
            if p.imagery_source == "CUSTOM":
                col.prop(p, "imagery_url")
            col.prop(p, "osm_file")
            col.prop(p, "dem_file")
            try:
                col.prop(bpy.context.preferences.addons[__package__].preferences, "topo_key")
            except KeyError:
                pass
            col.prop(p, "topo_dem")
            col.prop(p, "ortho_file")
            col.prop(p, "server")
            rebuild_notice(col, p)
        col.operator("geomaplite.align_view", icon="VIEW_PERSPECTIVE")
        box = self.layout.box()
        box.label(text="Find a place")
        box.prop(p, "find_text", text="")
        box.operator("geomaplite.find", icon="VIEWZOOM")
        box.operator("geomaplite.hover", icon="HAND")
        box2 = self.layout.box()
        box2.label(text="Your own data")
        box2.operator("geomaplite.import_vector", icon="IMPORT")
        box2.operator("geomaplite.drop_to_ground", icon="TRIA_DOWN_BAR")
        box2.operator("geomaplite.camera_from_photo", icon="CAMERA_DATA")
        box3 = self.layout.box()
        box3.label(text="Analyse")
        box3.operator("geomaplite.analyze_terrain", icon="COLOR")
        row3 = box3.row(align=True)
        row3.operator("geomaplite.delaunay", icon="MESH_DATA")
        row3.operator("geomaplite.voronoi", icon="MESH_GRID")
        box3.label(text="Full GIS Map: bigger areas and export")
        upsell.draw_locked(self.layout, "Export", "EXPORT",
                           ("Shapefile / GeoJSON", "Map with Coordinates", "Buildings as Objects", "Bigger Areas"))
        upsell.draw_full(self.layout)
        for c in bpy.data.collections:
            if "geomaplite_lat" in c:
                fr = geo.LocalFrame(float(c["geomaplite_lat"]), float(c["geomaplite_lon"]))
                cur = context.scene.cursor.location
                la, lo = fr.to_geo(cur.x, cur.y)
                box.label(text="3D cursor: %.5f, %.5f" % (la, lo))
                break
        col.label(text="Map data (c) OpenStreetMap contributors")
        from . import feedback
        feedback.draw(self.layout)


class GeoMapLitePrefs(bpy.types.AddonPreferences):
    bl_idname = __package__
    topo_key: StringProperty(name="OpenTopography key", default="", subtype="PASSWORD",
                             description="Free API key from opentopography.org (My Account). Kept in your Blender preferences, never saved inside .blend files")

    def draw(self, context):
        self.layout.prop(self, "topo_key")
        self.layout.label(text="Free key from opentopography.org (My Account). Without it GIS Map uses the built-in free terrain.")


def _topo_key():
    env = os.environ.get("GEOMAP_OPENTOPO_KEY", "")
    if env:
        return env
    try:
        return bpy.context.preferences.addons[__package__].preferences.topo_key
    except (KeyError, AttributeError):
        return ""


_classes = (GEOMAPLITE_OT_allow_online, GeoMapLitePrefs, GeoMapLiteProps, GEOMAPLITE_OT_build, GEOMAPLITE_OT_align_view) + mapview._classes + interact._classes + importer._classes + tools._classes + (GEOMAPLITE_PT_panel,)
_classes = upsell.classes + _classes



def register():
    for c in _classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.geomaplite = bpy.props.PointerProperty(type=GeoMapLiteProps)


def unregister():
    _banner_hide()
    del bpy.types.Scene.geomaplite
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
