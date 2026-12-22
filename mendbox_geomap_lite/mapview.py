# SPDX-License-Identifier: GPL-3.0-or-later
"""Map picker inside the 3D view: pan, zoom, look up a place, press Enter to build the city there."""
import json
import math
import os
import time
import threading
import urllib.parse
import urllib.request
import bpy
import blf
import gpu
from gpu_extras.batch import batch_for_shader
from bpy.props import StringProperty
from . import geo
from . import net

USER_AGENT = "MendboxGISMap/0.1 (Blender add-on; support@mendboxstudio.com)"
TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
ATTRIBUTION = "(c) OpenStreetMap contributors"
MIN_Z, MAX_Z = 2.0, 19.0


def _tile_dir():
    from .operator import _cache_dir
    d = os.path.join(_cache_dir(), "basemap")
    os.makedirs(d, exist_ok=True)
    return d


class _Tiles:
    """Downloads map tiles in the background and keeps a few GPU textures."""

    def __init__(self, url=None, tag="osm"):
        self.dir = _tile_dir()
        self.url = url or TILE_URL
        self.tag = tag
        self.tex = {}
        self.pending = set()
        self.failed = {}
        self.loads = 0  # texture loads this draw (budget)
        self.missing = False  # a drawn tile was not ready: keep redrawing
        self.lock = threading.Lock()
        self.imgs = {}

    def path(self, z, x, y):
        return os.path.join(self.dir, "%s_%d_%d_%d.img" % (self.tag, z, x, y))

    def _fetch(self, key):
        z, x, y = key
        try:
            from . import osm
            osm.online_guard()
            from . import imagery
            req = urllib.request.Request(imagery.tile_url(self.url, z, x, y), headers={"User-Agent": USER_AGENT})
            data = net.urlopen(req, timeout=20).read()
            p = self.path(z, x, y)
            with open(p + ".tmp", "wb") as f:
                f.write(data)
            os.replace(p + ".tmp", p)
        except Exception as e:
            self.failed[key] = str(e)
        finally:
            with self.lock:
                self.pending.discard(key)

    def get(self, z, x, y):
        key = (z, x, y)
        if key in self.tex:
            return self.tex[key]
        p = self.path(z, x, y)
        if os.path.exists(p) and self.loads >= 3:
            self.missing = True  # on disk, will load on the next redraw
            return None
        if os.path.exists(p):
            self.loads += 1
            try:
                img = bpy.data.images.load(p)
                tex = gpu.texture.from_image(img)
            except Exception:
                try:
                    os.remove(p)  # half-written or not an image
                except OSError:
                    pass
                tex = None
            if tex is not None:
                self.imgs[key] = img
                self.tex[key] = tex
                while len(self.tex) > 300:  # keep memory small, drop the oldest
                    old = next(iter(self.tex))
                    self.tex.pop(old, None)
                    im = self.imgs.pop(old, None)
                    try:
                        if im:
                            bpy.data.images.remove(im)
                    except Exception:
                        pass
                return tex
        self.missing = True
        with self.lock:
            if key not in self.pending and key not in self.failed and len(self.pending) < 8:
                self.pending.add(key)
                threading.Thread(target=self._fetch, args=(key,), daemon=True).start()
        return None

    def close(self):
        self.tex.clear()
        for im in self.imgs.values():
            try:
                bpy.data.images.remove(im)
            except Exception:
                pass
        self.imgs.clear()


def geocode(text):
    """(lat, lon, display_name) of the first match from OpenStreetMap Nominatim."""
    from . import osm
    osm.online_guard()
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode({"q": text, "format": "json", "limit": 1})
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        data = json.loads(net.urlopen(req, timeout=10).read().decode("utf-8"))
    except Exception as e:
        raise ValueError("Place search failed (%s). Check the internet connection." % e)
    if not data:
        raise ValueError("No place found for '%s'." % text)
    return float(data[0]["lat"]), float(data[0]["lon"]), data[0].get("display_name", text)


class GEOMAPLITE_OT_goto_place(bpy.types.Operator):
    bl_idname = "geomaplite.goto_place"
    bl_label = "Go to place"
    bl_description = "Look up a city, street or address and put its coordinates in the Lat, Lon field"

    def execute(self, context):
        p = context.scene.geomaplite
        if not p.place_text.strip():
            self.report({"ERROR"}, "Type a city, street or address.")
            return {"CANCELLED"}
        try:
            lat, lon, name = geocode(p.place_text.strip())
        except ValueError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        p.coords = "%.5f, %.5f" % (lat, lon)
        self.report({"INFO"}, name)
        return {"FINISHED"}


class GEOMAPLITE_OT_pick_map(bpy.types.Operator):
    bl_idname = "geomaplite.pick_map"
    bl_label = "Choose place on map"
    bl_description = ("Open a map in this view. Drag to move, pinch or scroll to zoom, +/- keys also zoom. "
                      "Enter builds the city inside the frame, Esc closes the map")

    _handle = None
    _timer = None

    def _centre_tile(self):
        return geo.lonlat_to_tile_float(self.lat, self.lon, self.zi)

    def invoke(self, context, event):
        from .operator import parse_coords
        if context.area is None or context.area.type != "VIEW_3D":
            self.report({"ERROR"}, "Use this in a 3D view.")
            return {"CANCELLED"}
        from .operator import online_blocked
        if online_blocked():  # ask once, in plain words, instead of showing a grey map
            bpy.ops.geomaplite.allow_online("INVOKE_DEFAULT")
            return {"CANCELLED"}
        p = context.scene.geomaplite
        from .operator import last_place
        self.z = 15.0
        self.zt = 15.0
        try:
            self.lat, self.lon = parse_coords(p.coords)
        except ValueError:
            lp = last_place()
            if lp:
                self.lat, self.lon = lp  # where the user was last time, in any project
            else:
                self.lat, self.lon = 25.0, 10.0  # first start: the whole world
                self.z = 2.0
        self.zi = int(self.z)
        self.street = _Tiles()  # the plain street map; the Satellite button shows the chosen photo source
        self.photos = {}
        self.satellite = False
        self.tiles = self.street
        self.attribution = ATTRIBUTION
        self.area = context.area
        self.coords_seen = p.coords
        self.drag = None
        self.msg = ""
        self._handle = bpy.types.SpaceView3D.draw_handler_add(self._draw, (context,), "WINDOW", "POST_PIXEL")
        self._timer = context.window_manager.event_timer_add(0.03, window=context.window)
        context.window_manager.modal_handler_add(self)
        self.area.header_text_set("Map: drag to move, two fingers up / down or + / - to zoom, Enter = build the city in the frame, Esc = close")
        self.area.tag_redraw()
        return {"RUNNING_MODAL"}

    def _use_layer(self, context):
        """Point self.tiles at the layer to show now (the photo source can change with the place)."""
        self.tiles, self.attribution = self.street, ATTRIBUTION
        if not self.satellite:
            return
        from . import imagery
        from .operator import imagery_choice
        choice = imagery_choice(context.scene.geomaplite).strip()
        key = choice.upper()
        if self.z < 10.0:  # national services are blank at country scale
            url, credit = imagery.named_source("EOX", self.lat, self.lon)
        elif key in ("AUTO", ""):
            url, credit, _nc = imagery.auto_source(self.lat, self.lon)
        elif imagery.named_source(key, self.lat, self.lon):
            url, credit = imagery.named_source(key, self.lat, self.lon)
        else:
            url, credit = imagery.PRESETS.get(key, choice), "Imagery: your tile source"
        if url not in self.photos:
            import hashlib
            self.photos[url] = _Tiles(url, "u" + hashlib.md5(url.encode()).hexdigest()[:8])
        self.tiles = self.photos[url]
        self.attribution = imagery.short_name(credit)

    def _region(self):
        for r in self.area.regions:
            if r.type == "WINDOW":
                return r
        return None

    def _btn_rects(self, w):
        return {"out": (w / 2 - 76, 70, w / 2 - 16, 130), "in": (w / 2 + 16, 70, w / 2 + 76, 130),
                "layer": (w / 2 + 100, 70, w / 2 + 280, 130)}

    def _mpp(self):
        return 156543.03392 * math.cos(math.radians(self.lat)) / (2 ** self.z)

    def _draw(self, context):
        try:
            self._draw_map(context)
        except Exception:
            import traceback
            if not getattr(self, "_warned", False):
                self._warned = True
                traceback.print_exc()

    def _draw_map(self, context):
        reg = self._region()
        if reg is None or context.area != self.area:
            return
        w, h = reg.width, reg.height
        sh = gpu.shader.from_builtin("UNIFORM_COLOR")
        gpu.state.blend_set("ALPHA")
        bg = batch_for_shader(sh, "TRI_FAN", {"pos": [(0, 0), (w, 0), (w, h), (0, h)]})
        sh.bind(); sh.uniform_float("color", (0.78, 0.80, 0.82, 1.0)); bg.draw(sh)
        self._use_layer(context)
        top = 19
        if self.satellite:
            from . import imagery
            top = 15 if self.tiles.url == imagery.EOX_URL else imagery.max_zoom_for(self.tiles.url)
        zi = max(2, min(top, int(math.floor(self.z + 0.5))))
        self.zi = zi
        s = 2.0 ** (self.z - zi)
        cx, cy = geo.lonlat_to_tile_float(self.lat, self.lon, zi)
        ts = 256.0 * s
        x0 = int(math.floor(cx - (w / 2) / ts)); x1 = int(math.floor(cx + (w / 2) / ts))
        y0 = int(math.floor(cy - (h / 2) / ts)); y1 = int(math.floor(cy + (h / 2) / ts))
        try:
            ish = gpu.shader.from_builtin("IMAGE")
        except ValueError:
            ish = gpu.shader.from_builtin("2D_IMAGE")
        n = 2 ** zi
        self.tiles.missing = False
        self.tiles.loads = 0
        for ty in range(y0, y1 + 1):
            for tx in range(x0, x1 + 1):
                if ty < 0 or ty >= n:
                    continue
                tex = self.tiles.get(zi, tx % n, ty)
                u0, v0, u1, v1 = 0.0, 0.0, 1.0, 1.0
                if tex is None:  # show a blurry parent tile while the sharp one loads
                    for up in (1, 2, 3):
                        if zi - up < 2:
                            break
                        k = 2 ** up
                        ptex = self.tiles.tex.get((zi - up, (tx % n) // k, ty // k))
                        if ptex is not None:
                            tex = ptex
                            fx = ((tx % n) % k) / k
                            fy = 1.0 - ((ty % k) + 1) / k
                            u0, u1 = fx, fx + 1.0 / k
                            v0, v1 = fy, fy + 1.0 / k
                            break
                if tex is None:
                    continue
                sx = w / 2 + (tx - cx) * ts
                sy = h / 2 - (ty + 1 - cy) * ts
                b = batch_for_shader(ish, "TRI_FAN", {"pos": [(sx, sy), (sx + ts, sy), (sx + ts, sy + ts), (sx, sy + ts)],
                                                      "texCoord": [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]})
                ish.bind(); ish.uniform_sampler("image", tex); b.draw(ish)
        # frame of the area that will be built
        half_px = max(26.0, (context.scene.geomaplite.size_m / 2.0) / self._mpp())
        fx0, fy0, fx1, fy1 = w / 2 - half_px, h / 2 - half_px, w / 2 + half_px, h / 2 + half_px
        sh.bind()

        def rect(x0, y0, x1, y1, col):
            sh.uniform_float("color", col)
            batch_for_shader(sh, "TRI_FAN", {"pos": [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]}).draw(sh)

        dim = (0.0, 0.0, 0.0, 0.42)  # darken everything outside the area that will be built
        rect(0, 0, w, fy0, dim)
        rect(0, fy1, w, h, dim)
        rect(0, fy0, fx0, fy1, dim)
        rect(fx1, fy0, w, fy1, dim)
        for t, col in ((8, (1, 1, 1, 1)), (5, (0.9, 0.1, 0.1, 1))):  # thick red border with a white rim
            rect(fx0 - t, fy0 - t, fx1 + t, fy0, col)
            rect(fx0 - t, fy1, fx1 + t, fy1 + t, col)
            rect(fx0 - t, fy0, fx0, fy1, col)
            rect(fx1, fy0, fx1 + t, fy1, col)
        # place marker: filled discs (lines are hair-thin on some GPUs), always visible
        cxm, cym = w / 2, h / 2

        def disc(r, col):
            pts = [(cxm, cym)] + [(cxm + r * math.cos(a * math.pi / 16), cym + r * math.sin(a * math.pi / 16)) for a in range(33)]
            sh.uniform_float("color", col)
            batch_for_shader(sh, "TRI_FAN", {"pos": pts}).draw(sh)

        def bar(x0, y0, x1, y1, col):
            sh.uniform_float("color", col)
            batch_for_shader(sh, "TRI_FAN", {"pos": [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]}).draw(sh)

        for t, col in ((6, (1, 1, 1, 1)), (3, (0.9, 0.1, 0.1, 1))):  # white halo, then red cross
            bar(cxm - 44 - (6 - t) // 2, cym - t, cxm + 44 + (6 - t) // 2, cym + t, col)
            bar(cxm - t, cym - 44 - (6 - t) // 2, cxm + t, cym + 44 + (6 - t) // 2, col)
        disc(16, (1, 1, 1, 1))
        disc(12, (0.9, 0.1, 0.1, 1))
        disc(4, (1, 1, 1, 1))
        # zoom buttons
        for name, (bx0, by0, bx1, by1) in self._btn_rects(w).items():
            sh.uniform_float("color", (0.12, 0.12, 0.12, 0.85))
            batch_for_shader(sh, "TRI_FAN", {"pos": [(bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1)]}).draw(sh)
            sh.uniform_float("color", (1, 1, 1, 1))
            cx_, cy_ = (bx0 + bx1) / 2, (by0 + by1) / 2
            if name == "layer":
                text = "Street map" if self.satellite else "Satellite"
                blf.size(0, 24)
                blf.color(0, 1.0, 1.0, 1.0, 1.0)
                blf.position(0, cx_ - blf.dimensions(0, text)[0] / 2, cy_ - 8, 0)
                blf.draw(0, text)
                sh.bind()
                continue
            segs = [(cx_ - 14, cy_), (cx_ + 14, cy_)]
            if name == "in":
                segs += [(cx_, cy_ - 14), (cx_, cy_ + 14)]
            gpu.state.line_width_set(4.0)
            batch_for_shader(sh, "LINES", {"pos": segs}).draw(sh)
        font = 0
        blf.size(font, 15)
        blf.color(font, 0.1, 0.1, 0.1, 1.0)
        top = max([r.height for r in self.area.regions if r.type in ("HEADER", "TOOL_HEADER") and r.height > 1] or [0]) * 2
        side = max([r.width for r in self.area.regions if r.type == "UI" and r.width > 1] or [0])
        blf.position(font, 14, h - 28 - top, 0)
        blf.draw(font, "%.5f, %.5f    area %.0f m    zoom %.1f" % (self.lat, self.lon, context.scene.geomaplite.size_m, self.z))
        blf.position(font, 14, h - 50 - top, 0)
        blf.draw(font, "Enter = build here    Esc = close    drag = move    two fingers up / down or + / - buttons = zoom")
        blf.size(font, 12)
        blf.position(font, w - 200 - side, 8, 0)
        blf.draw(font, self.attribution)
        if self.msg:
            blf.size(font, 14)
            blf.position(font, 14, 14, 0)
            blf.draw(font, self.msg)
        gpu.state.blend_set("NONE")

    def _move(self, dx, dy):
        zi = self.zi
        s = 2.0 ** (self.z - zi)
        cx, cy = geo.lonlat_to_tile_float(self.lat, self.lon, zi)
        cx -= dx / (256.0 * s)
        cy += dy / (256.0 * s)
        self.lat, self.lon = geo.tile_float_to_lonlat(cx, cy, zi)
        self.lat = max(-85.0, min(85.0, self.lat))
        self.lon = (self.lon + 180.0) % 360.0 - 180.0

    def _close(self, context):
        try:
            if self._handle is not None:
                bpy.types.SpaceView3D.draw_handler_remove(self._handle, "WINDOW")
                self._handle = None
            if self._timer is not None:
                context.window_manager.event_timer_remove(self._timer)
                self._timer = None
            for t in [self.street] + list(self.photos.values()):
                t.close()
            self.area.header_text_set(None)
            self.area.tag_redraw()
        except (ReferenceError, RuntimeError, ValueError):
            pass  # the area or window is already gone

    def cancel(self, context):
        self._close(context)

    def _over_panel(self, event):
        """True when the mouse is over the header, toolbar or sidebar that overlap the viewport."""
        for r in self.area.regions:
            if r.type != "WINDOW" and r.width > 1 and r.height > 1 and \
                    r.x <= event.mouse_x < r.x + r.width and r.y <= event.mouse_y < r.y + r.height:
                return True
        return False

    def modal(self, context, event):
        reg = self._region()
        inside = reg is not None and reg.x <= event.mouse_x < reg.x + reg.width and reg.y <= event.mouse_y < reg.y + reg.height
        if event.type == "TIMER":
            if self.z != self.zt:  # glide to the target zoom, keeping the point under the cursor in place
                old = self.z
                self.z = self.z + (self.zt - self.z) * 0.3 if abs(self.zt - self.z) > 0.003 else self.zt
                k = 2.0 ** (self.z - old)
                ax, ay = getattr(self, "anchor", (0.0, 0.0))
                if ax or ay:
                    self.zi = max(2, min(19, int(math.floor(self.z + 0.5))))
                    self._move(ax * (1.0 - k), ay * (1.0 - k))
                self.area.tag_redraw()
            p = context.scene.geomaplite
            if p.coords != self.coords_seen:  # a place search changed the field
                self.coords_seen = p.coords
                try:
                    from .operator import parse_coords
                    self.lat, self.lon = parse_coords(p.coords)
                except ValueError:
                    pass
            if self.tiles.failed:  # retry failed tiles every 3 s (internet allowed or back later)
                now = time.time()
                if now - getattr(self, "retry_t", 0) > 3.0:
                    self.retry_t = now
                    from .operator import online_blocked
                    if not online_blocked():
                        self.tiles.failed.clear()
            if self.tiles.pending or self.tiles.failed or self.tiles.missing:
                if self.tiles.failed and not self.tiles.tex:
                    why = next(iter(self.tiles.failed.values()))
                    if "Online access is off" in why:
                        self.msg = "Blender blocks internet access: Blender > Settings > System > Network > tick Allow Online Access"
                    else:
                        self.msg = "Cannot load map tiles (%s): check the internet connection" % why[:60]
                    self.area.header_text_set(self.msg)
                else:
                    self.msg = ""
                self.area.tag_redraw()
            return {"PASS_THROUGH"}
        if event.type == "ESC" and event.value == "PRESS":
            self._close(context)
            return {"CANCELLED"}
        if event.type in {"RET", "NUMPAD_ENTER"} and event.value == "PRESS":
            p = context.scene.geomaplite
            p.coords = "%.5f, %.5f" % (self.lat, self.lon)
            from .operator import remember_place
            remember_place(self.lat, self.lon)
            self._close(context)
            bpy.ops.geomaplite.build("INVOKE_DEFAULT")
            return {"FINISHED"}
        if (not inside or self._over_panel(event)) and self.drag is None:
            return {"PASS_THROUGH"}
        if event.type == "LEFTMOUSE" and event.value == "PRESS" and reg is not None:
            mx, my = event.mouse_x - reg.x, event.mouse_y - reg.y
            for name, (bx0, by0, bx1, by1) in self._btn_rects(reg.width).items():
                if bx0 <= mx <= bx1 and by0 <= my <= by1:
                    if name == "layer":
                        self.satellite = not self.satellite
                        self.area.tag_redraw()
                        return {"RUNNING_MODAL"}
                    self.anchor = (0.0, 0.0)
                    self.zt = max(MIN_Z, min(MAX_Z, self.zt + (0.5 if name == "in" else -0.5)))
                    self.area.tag_redraw()
                    return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE":
            if event.value == "PRESS":
                self.drag = (event.mouse_x, event.mouse_y)
            elif event.value == "RELEASE":
                self.drag = None
            return {"RUNNING_MODAL"}
        if event.type == "MOUSEMOVE" and self.drag is not None:
            self._move(event.mouse_x - self.drag[0], event.mouse_y - self.drag[1])
            self.drag = (event.mouse_x, event.mouse_y)
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if reg is not None and event.type in {"TRACKPADPAN", "TRACKPADZOOM", "WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
            self.anchor = (event.mouse_x - reg.x - reg.width / 2.0, event.mouse_y - reg.y - reg.height / 2.0)
        elif event.type in {"NUMPAD_PLUS", "EQUAL", "NUMPAD_MINUS", "MINUS"}:
            self.anchor = (0.0, 0.0)
        zoom = 0.0
        if event.type in {"WHEELUPMOUSE", "NUMPAD_PLUS", "EQUAL"} and event.value == "PRESS":
            zoom = 0.08
        elif event.type in {"WHEELDOWNMOUSE", "NUMPAD_MINUS", "MINUS"} and event.value == "PRESS":
            zoom = -0.08
        elif event.type == "TRACKPADZOOM":
            zoom = ((event.mouse_y - event.mouse_prev_y) + (event.mouse_x - event.mouse_prev_x)) * 0.003
            zoom = max(-0.1, min(0.1, zoom))
        if zoom:
            self.zt = max(MIN_Z, min(MAX_Z, self.zt + zoom))
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.type == "TRACKPADPAN":  # two fingers up / down = zoom; click and drag = move
            step = max(-0.1, min(0.1, (event.mouse_y - event.mouse_prev_y) * 0.004))
            self.zt = max(MIN_Z, min(MAX_Z, self.zt + step))
            return {"RUNNING_MODAL"}
        if event.type in {"MIDDLEMOUSE", "WHEELINMOUSE", "WHEELOUTMOUSE"}:
            return {"RUNNING_MODAL"}
        if "MOUSE" not in event.type and event.value in {"PRESS", "RELEASE"}:
            return {"RUNNING_MODAL"}  # keys must not reach the scene hidden under the map
        return {"PASS_THROUGH"}


_classes = (GEOMAPLITE_OT_goto_place, GEOMAPLITE_OT_pick_map)
