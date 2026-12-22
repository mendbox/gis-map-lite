# GIS Map for Blender - 3D City & Terrain: user manual

**An alternative to BlenderGIS. Works on Blender 4.2 and newer, including the latest Blender 5.x.**

GIS Map turns a real place into a Blender scene: buildings, roads and water from OpenStreetMap, terrain, and a
satellite or aerial photo on the ground. This manual covers GIS Map and GIS Map Lite, version 0.1.0.
Parts marked **(full)** are not in Lite.

Requires Blender 4.2 or newer. Build tested on macOS, Linux and Windows.

## Contents

1. [Install](#1-install)
2. [Allow internet access](#2-allow-internet-access)
3. [First city](#3-first-city)
4. [Choose a place on the map](#4-choose-a-place-on-the-map)
5. [Panel reference](#5-panel-reference)
6. [Ground photo and quality](#6-ground-photo-and-quality)
7. [Terrain: Flat ground and your own elevation files](#7-terrain-flat-ground-and-your-own-elevation-files)
8. [Find a place in the built city](#8-find-a-place-in-the-built-city)
9. [Your own data: import](#9-your-own-data-import)
10. [Export](#10-export-full)
11. [Analysis tools](#11-analysis-tools)
12. [Data sources, licences and attribution](#12-data-sources-licences-and-attribution)
13. [Limits](#13-limits)
14. [Troubleshooting](#14-troubleshooting)
15. [Lite and full](#15-lite-and-full)

## 1. Install

1. Download the add-on zip. Do not unpack it. If your browser unpacks downloads automatically, switch that off or
   download it again.
2. In Blender open the preferences (macOS: **Blender > Settings**; Windows and Linux: **Edit > Preferences**).
3. Open **Get Extensions**, click the small arrow at the top right, choose **Install from Disk** and pick the zip.
4. In the 3D View press **N** and open the **GIS Map** tab (**GIS Map Lite** for the free version).

To update, install the new zip the same way and restart Blender. Do not enable GIS Map and GIS Map Lite at the same
time: they use the same object names in the scene.

## 2. Allow internet access

Blender blocks add-ons from going online until you allow it. The panel then shows **Blender blocks internet
access**. Click **Allow internet access** and confirm. This turns on Blender's **Allow Online Access** setting.
You can switch it off again in **Preferences > System > Network**.

GIS Map sends requests to the public map, terrain and photo services listed in section 12. Those services see your
IP address and the area you ask for. GIS Map has no account and no usage tracking.

## 3. First city

1. Click **Choose place on map**.
2. Drag the map until your place is inside the frame.
3. Press **Enter**.

A banner shows the progress. A new area can take 1-2 minutes, longer with a sharp photo or when the map servers are
busy. **Esc** cancels the download. At the end Blender may pause for a few seconds while it creates the objects.

Downloaded data is cached on your computer. OpenStreetMap data is kept for 7 days.

**A new build replaces the previous GIS Map collection, including anything imported or created inside it.** Move
objects you want to keep into another collection first, or save a copy of the file.

## 4. Choose a place on the map

| Action | Trackpad | Mouse |
|---|---|---|
| Move the map | click and drag | left-button drag |
| Zoom | two fingers up or down, or pinch | scroll wheel |
| Zoom with buttons or keys | on-screen **-** and **+**, or the - and = keys | the same |
| Street map / satellite | **Satellite** / **Street map** button | the same |
| Build the framed area | **Enter** | **Enter** |
| Close without building | **Esc** | **Esc** |

Clicking the map does not build anything: it only moves the map. **Enter** builds.

- The red frame shows the area, its side length set by **Area size (m)**. The red marker is the centre.
- To jump to a city or address while the map is open, type it in the **Place** field of the panel and press Enter or
  **Go to**.
- The map opens at the coordinates in the panel, or at the last place you used, or on the whole world the first time.
- Zooming follows the pointer.

## 5. Panel reference

### Main controls

| Control | What it does |
|---|---|
| **Choose place on map** | Opens the map picker in the 3D View. |
| **Place** field and **Go to** | Looks up a city, street or address and fills in its coordinates. |
| **Lat, Lon** | The centre of the area. You can paste coordinates such as `38.7139, -9.1394`. |
| **Area size (m)** | Side of the square. Starts at 500 m. See [Limits](#13-limits) for the maximum. |
| **Build city** | Downloads the data and builds the scene. |
| **Rebuild city** | Appears with "Settings changed. Not applied yet." after you change a setting. |
| **Quality** | Fast, Normal or Sharp. See section 6. |
| Text under Advanced settings | Which photo the last build used. |
| **Flat ground** | Makes the whole terrain level. See section 7. |
| **Level view (south to north)** | Looks from the south, 50 degrees above the horizon, with materials shown. |

### Advanced settings

| Control | What it does |
|---|---|
| **Roofs** | Auto: tiled pitched roofs on houses, flat on modern and large buildings. Tiled everywhere. Flat. |
| **Floor height (m)** | Height of one floor where the map gives the number of floors. Default 3 m. |
| **Unknown height (m)** | Height of a building with no height or floor data. Default 6 m. |
| **Separate buildings** (full) | Each building is its own object, which you can select, delete or replace. |
| **Grey base plane** | Adds a flat grey plane under the terrain. |
| **Height exaggeration** | Stretches terrain heights. 1 is true scale. 2 or 3 shows gullies and valleys better. |
| **Add sun and sky** | Adds a low warm sun and a sky. |
| **Map objects** | Off: terrain and photo only, no buildings or roads. Use it for canyons and mountains. |
| **Buildings, Roads, Railways, Water, Greenery** | Which map layers are built. Buildings also controls walls, fences and place markers. Roads also controls street furniture. Greenery covers parks, forests and trees. |
| **Add missing buildings (Overture)** | Adds building footprints from Overture Maps where OpenStreetMap has none. Their heights are often guesses. |
| **Photo** | Source of the ground photo. Auto, a national service, Sentinel-2, painted map, or your own tile address. |
| **Imagery tiles** | Shown for **My tile address**: a URL with `{z}`, `{x}`, `{y}` (or `{bbox}` for WMS). Check that provider's terms first. |
| **OSM file** | Use a saved `.osm` file instead of downloading OpenStreetMap data. |
| **DEM file** | Your own elevation raster. See section 7. |
| **OpenTopography key** | Your own free key from opentopography.org. Stored in Blender preferences, not in `.blend` files. |
| **Terrain** | Which OpenTopography data set to use when a key is entered. |
| **Your photo** | Your own orthophoto or map: GeoTIFF, or JPG/PNG with a world file (`.jgw`, `.pgw`, `.wld`) and optional `.prj`. It is used where no downloaded photo is chosen: set **Photo** to **Painted map (no photo)**. |
| **Server** | OpenStreetMap (Overpass) server. Automatic tries them in turn. |

What is in the scene: buildings with walls, windows and roofs; roads with pavements and markings; railways; bridges;
water and sea; parks and trees; walls and fences; street furniture, parked and moving cars and people placed by
rules (they are decoration, not real positions); street names; place markers. Everything is in a collection called
**GIS Map**, and the lowest ground of the area is at Z = 0.

## 6. Ground photo and quality

With **Photo** set to **Auto**, GIS Map picks a free national aerial or satellite photo from the coordinates:
Spain, France, Switzerland, Austria, Czechia, Poland, the Netherlands, Flanders, North
Rhine-Westphalia, Bavaria and the USA. Elsewhere, and for tiles the national service does not cover, it uses the
Sentinel-2 cloudless mosaic (10 m per pixel, soft at street level). The country borders used for this choice are
approximate. **Read section 12 before you publish pictures: not every source allows the same use.**

| Quality | Result |
|---|---|
| **Fast** | Softer photo, quickest download. |
| **Normal** | About 0.5 m per pixel where a national photo exists. |
| **Sharp (slow)** | Up to 25 cm per pixel, about 4 times more to download: several minutes for 500 m, much longer for 1 km. It adds detail only with national sources that have it. |

Large areas get a lower resolution. **Painted map (no photo)** draws the ground from OpenStreetMap: roads,
crossings, parks and water. GIS Map also falls back to the painted map if the photo service cannot be reached.

## 7. Terrain: Flat ground and your own elevation files

The built-in terrain comes from free world data. In dense city centres such data can treat roofs as ground, so a
flat street may rise or fall by several metres.

- **Flat ground**: the whole terrain takes the height of the area's centre. Use it for flat city centres.
- **OpenTopography key**: with your own free key, GIS Map downloads a better data set. In **Auto** it takes the
  bare-ground model in Europe and Copernicus 30 m elsewhere.
- **Your own file**: best where a national LiDAR terrain model exists.

Your file can be a GeoTIFF or an ESRI ASCII grid (`.asc` with optional `.prj`), in WGS84, Web Mercator, UTM or one of
the supported national grids. GeoTIFF: uncompressed, Deflate, LZW or PackBits; BigTIFF is not supported. The file
must cover the centre of the area. Outside it GIS Map uses the free terrain. **Flat ground** overrides your file.

### Portugal: DGT LiDAR, MDT-2m

1. Create a free account at [cdd.dgterritorio.gov.pt](https://cdd.dgterritorio.gov.pt).
2. Choose the **MDT-2m** collection (bare ground, 2 m) and download the GeoTIFF tiles covering your area.
3. Put them in one folder and keep their names (`MDT-...tif`).
4. In **DEM file** pick any one of them. GIS Map loads and joins the other `MDT-` tiles in the folder.
5. Switch **Flat ground** off and build.

DGT publishes its national LiDAR data under CC BY 4.0: credit "DGT - Direcao-Geral do Territorio". Check the terms
shown on the download page.

## 8. Find a place in the built city

- **Find**: type coordinates or a street, house number or place name, then press Enter or **Find**. A marker is put
  on the spot. Only buildings with an address or a name in OpenStreetMap can be found by text.
- **Address hover and double-tap**: move over a house to read its address in the top bar. Double-click (double-tap)
  a house to show only that house, and again to bring the city back. **Esc** leaves the mode.
- **3D cursor**: the panel shows the latitude and longitude of Blender's 3D cursor.

## 9. Your own data: import

Build a city first.

- **Import GeoJSON / Shapefile**: polygons become flat or extruded shapes, lines become curves, points become
  empties, all placed on the terrain. GeoJSON must be in WGS84 longitude and latitude. A Shapefile may use a
  projection given in its `.prj`. Options: **Height field**, **Extrude polygons**, **Lift above ground (m)**.
- **Drop selected to ground**: rests the selected objects on the terrain.
- **Camera from photo (GPS)**: choose one or more JPEG photos with GPS tags. GIS Map puts a camera where each was
  taken, with its direction and focal length when the photo stores them, and can show the photo behind it. The
  photo position must be inside the built area.

## 10. Export (full)

- **Export Shapefile / GeoJSON**: **Buildings of the city** (footprints with address, height and floors) or
  **Selected objects**. A file name ending in `.geojson` or `.json` writes GeoJSON in WGS84. Otherwise a Shapefile
  is written in WGS84, UTM or Web Mercator.
- **Save top view as a map**: renders the area from straight above to a PNG (256 to 8192 px) with a `.pgw` and
  `.prj` file in UTM, ready for QGIS, ArcGIS or AutoCAD.

Exported files and pictures carry no credit text of their own. Add the attribution from section 12.

## 11. Analysis tools

- **Colour by slope / height**: **Slope** green (flat) to red and purple (steep); **Aspect**
  blue north, yellow east, red south, green west, grey flat; **Height** blue (low) to white (high). **Off** restores
  the normal look. The status message gives the figures. Set **Height exaggeration** to 1 to read true values.
- **Delaunay**: joins selected points (empties, curve points or mesh vertices) into triangles.
- **Voronoi cells**: one cell per selected point. Options: **Margin (%)**, **Clip to the city area**.

## 12. Data sources, licences and attribution

You are responsible for following the terms of the data you publish. The sources used by a build are stored in the
`mapcity_attribution` property (`geomaplite_attribution` in Lite) of the **GIS Map** collection. This is a summary,
not legal advice.

| Data | Source | Licence and credit |
|---|---|---|
| Buildings, roads, water, places | OpenStreetMap, via Overpass servers | [ODbL](https://www.openstreetmap.org/copyright). Credit "(c) OpenStreetMap contributors" wherever you publish. Sharing an exported database has share-alike conditions. |
| Map picker and address search | tile.openstreetmap.org, Nominatim | Subject to the OSM Foundation usage policies. No bulk or offline download. |
| Extra buildings | Overture Maps | ODbL. "(c) OpenStreetMap contributors, Overture Maps Foundation" |
| Built-in terrain | Mapzen Terrain Tiles on AWS | Open data from several providers; credit them as listed in the [Mapzen attribution](https://github.com/tilezen/joerd/blob/master/docs/attribution.md). |
| Optional terrain | OpenTopography (your key) | Depends on the data set (for example Copernicus DEM, CC BY 4.0 Europe DTM). Follow OpenTopography's terms for your use. |

### Ground photos

| Area | Source | Credit and notes |
|---|---|---|
| World fallback | Sentinel-2 cloudless **2016** by EOX | EOX's tile service publishes this 2016 layer under CC BY 4.0. Credit: "EOxCloudless https://cloudless.eox.at by EOX IT Services GmbH (Contains modified Copernicus Sentinel data 2016)".|
| Spain | PNOA, IGN Spain | CC BY 4.0 scne.es |
| France | IGN BD ORTHO | Licence Ouverte (Etalab 2.0) |
| Netherlands | PDOK / Beeldmateriaal Nederland | CC BY 4.0 |
| Switzerland | swisstopo SWISSIMAGE | Open government data; credit swisstopo |
| Austria | basemap.at | CC BY 4.0 |
| Czechia | CUZK Ortofoto | CC BY 4.0 |
| Poland | GUGiK (geoportal.gov.pl) | Open data; credit GUGiK |
| Flanders | Digitaal Vlaanderen | Free reuse licence; credit Digitaal Vlaanderen |
| North Rhine-Westphalia | Geobasis NRW | dl-de/zero-2.0 |
| Bavaria | Bayerische Vermessungsverwaltung DOP40 | CC BY 4.0 |
| USA | U.S. Geological Survey | Public domain; credit USGS |

Providers can change their terms or services. Google, Bing and similar imagery is not included.

## 13. Limits

| | Lite | Full |
|---|---|---|
| Area with map objects | up to 1 km x 1 km | up to 2 km x 2 km |
| Area with **Map objects** off (terrain and photo) | up to 1 km x 1 km | up to 12 km x 12 km |

- In the full version a size above 2000 m with **Map objects** on builds 2000 m, although the field and the map frame
  show the larger number.
- Ground below sea level is raised to 0, so depressions below sea level appear flat.
- The free terrain is coarse: small gullies, walls and steps are smoothed away.
- OpenStreetMap is uneven. Missing buildings, heights or addresses stay missing or are guessed.
- Facades, roofs, cars, people and street furniture are generated. This is not a survey model.
- Trees are limited to 9000 per scene.
- The ground photo is at most 4096 px across.

## 14. Troubleshooting

| Problem | What to do |
|---|---|
| "Blender blocks internet access" or a grey map | Section 2. |
| "All map servers are busy right now" | Wait a minute and press Build again. Finished parts are cached. You can also pick another **Server**. |
| Slow first build | Normal for a new area. Use **Fast** photo quality or a smaller area. |
| The settings seem to do nothing | Press **Rebuild city**. |
| The map does not build when I click | Press **Enter**. |
| Streets or squares are bumpy | **Flat ground**, or your own elevation file. |
| "The elevation file does not cover the build centre" | Check the coordinates and which tiles you downloaded. |
| "Unknown projection" or unsupported GeoTIFF | Re-save it as EPSG:4326 with Deflate or no compression. |
| No photo, "painted map" message | The photo service was unreachable. Build again later or choose another **Photo**. |
| The ground is blurry | No national photo there (Sentinel-2 is 10 m), or a very large area. |
| Ground looks grey or plain | Set the viewport to Material Preview, or press **Level view**. |
| Building heights look wrong | OpenStreetMap has no height there. Change **Unknown height**. |
| Works offline? | Only for areas already cached. An **OSM file** replaces the building and road download, but terrain and photos still need the cache or the internet. |

Report a problem with the **Report a bug** button (it passes only the add-on version, Blender version and system
name to the page), or write to support@mendboxstudio.com. **What's new** opens the version history.

## 15. Lite and full

| Feature | Lite (free) | Full |
|---|---|---|
| Map picker, place search, coordinates | yes | yes |
| Buildings, roads, water, greenery, details | yes | yes |
| Terrain, ground photos, photo quality | yes | yes |
| Your own elevation files, OSM files, photos | yes | yes |
| Import GeoJSON / Shapefile, drop to ground, camera from photo | yes | yes |
| Find, address hover, isolate a house | yes | yes |
| Slope, aspect, height, Delaunay, Voronoi | yes | yes |
| Largest area with map objects | 1 km | 2 km |
| Largest terrain-only area | 1 km | 12 km |
| Separate building objects | no | yes |
| Export Shapefile / GeoJSON | no | yes |
| Save top view as a georeferenced map | no | yes |

Licence of the add-on: GPL-3.0-or-later. The licence of the add-on does not cover the map data.
