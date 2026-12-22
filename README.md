# GIS Map Lite for Blender - 3D City & Terrain

**An alternative to BlenderGIS. Works on Blender 4.2 and newer, including the latest Blender 5.x.**

Website: https://mendboxstudio.com · Updates: https://mendboxstudio.com/updates

> **Need export, separate buildings or bigger areas? Get the full GIS Map: [GIS Map on Gumroad](https://mendbox.gumroad.com/l/gis-map)**

![GIS Map Lite](docs/img/cover.jpg)

[![Video: how to use GIS Map](docs/img/video.jpg)](https://youtu.be/MtiZ3GU-vzE)

▶ [Watch the tutorial on YouTube](https://youtu.be/MtiZ3GU-vzE)

![Amsterdam](docs/img/amsterdam_a.jpg)

![Grand Canyon](docs/img/grandcanyon_c.jpg)

### A free BlenderGIS alternative
GIS Map Lite builds buildings, roads, water, parks and terrain for a spot on the map, up to 1 x 1 km, with a
satellite or aerial photo on the ground.

### Install
Download `mendbox_geomap_lite-0.1.0.zip` from the [latest release](https://github.com/mendbox/gis-map-lite/releases/latest)
and do not unpack it (GitHub's "Source code" archives are not the installer). In Blender open Preferences, then Get
Extensions, choose Install from Disk and pick the zip. Press N in the 3D View and open the GIS Map Lite tab. The first
time, click Allow internet access.

### Choose on a map, press Enter
The map opens inside the 3D View. Drag, zoom, frame your area and press Enter. Works with a trackpad or a mouse.

![Map picker](docs/gif/map-picker.gif)

### Build a city
Wall colours, windows, tiled or flat roofs, pavements, road markings, trees, street names and street furniture.
Heights come from OpenStreetMap where it has them and are estimated elsewhere.

![Build city](docs/gif/build-city.gif)

### Choose what gets built
Switch buildings, roads, railways, water and greenery on or off. Set floor height and roof style.

![Layers](docs/gif/layers.gif)

### Terrain
Real terrain under the city, or terrain alone. Flat ground for city centres, or your own elevation files.

![Terrain](docs/gif/terrain.gif)

### Read the terrain
Colour it by slope, aspect or height. Delaunay triangles and Voronoi cells from your points.

![Slope](docs/gif/slope.gif)

### Bring your own data
GeoJSON and Shapefile onto the terrain, your own orthophoto, and a camera from a GPS photo.

![Import your own data](docs/gif/import.gif)

## What the full version adds

The picture below shows the paid GIS Map: [GIS Map on Gumroad](https://mendbox.gumroad.com/l/gis-map)

- Export buildings or selected objects as Shapefile or GeoJSON.
- Save a top view as a map with coordinates.
- Every building as a separate object.
- Cities up to 2 x 2 km and terrain up to 12 x 12 km.

![Export](docs/gif/export.gif)

### Ground photos and credit
Each photo source has its own terms, and some need a credit line (see the manual). Map data (c) OpenStreetMap contributors (ODbL): credit it wherever you publish.

### Requirements
Blender 4.2 or newer and an internet connection for new areas. Build tested on macOS, Linux and Windows.
GPL-3.0-or-later. Disable GIS Map Lite before you enable the full GIS Map.

### Manual and support
Manual: [docs/manual.md](docs/manual.md). Support: support@mendboxstudio.com. Made by Mendbox Studio.

> **Upgrade to the full GIS Map for export and bigger areas: [GIS Map on Gumroad](https://mendbox.gumroad.com/l/gis-map)**
