# garmin-norway-map

Build custom Garmin `.img` maps for the **fenix 8** (and other Garmin devices
that read `gmapsupp.img`) from authoritative Norwegian sources
— [Kartverket](https://www.geonorge.no/) Turrutebasen, N50 topo, and
Høydedata DTM — combined with OpenStreetMap trails where useful.

Pick an area on a map, choose between **topo**, **hiking**, and **skiing**
base-map styles, and the tool downloads, merges, previews and compiles a
single `.img` you can drop onto the watch.

---

## Features

- **Three base map styles**: `topo`, `hiking`, `skiing` (mkgmap styles + TYP).
- **Trails from two sources**: Kartverket Turrutebasen (official marked hiking
  / ski routes) and OpenStreetMap via Overpass, deduped automatically.
- **Contour lines** generated from Kartverket's Høydedata DTM (falls back to
  `gdal_contour`).
- **Area input**: bounding box, named kommune/fylke, or arbitrary GeoJSON
  polygon.
- **Two front-ends sharing the same pipeline**:
  - **CLI** — scriptable: `garmin-norway-map build --area-bbox …`
  - **Web GUI** — `garmin-norway-map gui` opens a local Leaflet map where
    you draw the area, choose options and watch live progress.
- **Pre-build HTML preview** (folium + Leaflet) — sanity-check the merged
  sources before committing to a full mkgmap build.

## Install

System dependencies (one-time):

```bash
./bin/install-deps.sh      # fetches mkgmap.jar + splitter.jar, checks java + gdal
```

Python package:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e .
```

Optional extras:

```bash
pip install -e '.[contours]'   # phyghtmap for nicer contour generation
pip install -e '.[test]'       # pytest + pytest-mock
```

## Usage — CLI

```bash
# Full build: topo basemap over a bbox near Oslo
garmin-norway-map build \
    --area-bbox 10.70,59.90,10.78,59.95 \
    --basemap topo \
    --trails kartverket,osm \
    --contours 20 \
    --map-name "Oslo topo" \
    --out ./build

# Hiking map for a named region
garmin-norway-map build \
    --area-region "Jotunheimen" \
    --basemap hiking \
    --out ./build

# Skiing map from a custom polygon
garmin-norway-map build \
    --area-geojson ./polygons/nordmarka.geojson \
    --basemap skiing \
    --out ./build

# Preview only (fast — skips mkgmap)
garmin-norway-map preview \
    --area-bbox 10.70,59.90,10.78,59.95 \
    --basemap hiking \
    --open-preview
```

Artefacts land under `<out>/<run_id>/`:

```
preview.html     # folium/Leaflet preview of merged source data
merged.osm       # combined OSM XML fed to mkgmap
gmapsupp.img     # the map you copy to your watch
```

## Usage — Web GUI

```bash
garmin-norway-map gui
# opens http://127.0.0.1:5173 in your browser
```

Draw a rectangle (or polygon) on the map, pick a basemap style, tick trail
sources, adjust the contour interval, then click:

- **Preview** — runs the pipeline up to the HTML preview (fast, no mkgmap).
- **Build .img** — runs the full pipeline and offers the `.img` as a download.

Progress for both actions streams live from the same pipeline the CLI uses
(Server-Sent Events). The preview remains embedded so you can compare it
with the final build.

## Installing the map on a fenix 8

1. Connect the watch via USB; it mounts as a mass-storage device.
2. Copy `gmapsupp.img` to `GARMIN/` on the watch. fenix 8 loads all
   `*.img` files in that folder, so you can keep multiple:
   ```
   GARMIN/jotunheimen_hiking.img
   GARMIN/nordmarka_skiing.img
   ```
3. Eject and reboot the watch.
4. On the watch: **Settings → Map → Map Manager** and enable the map.

## Data sources and licensing

| Source | Dataset | License |
|--------|---------|---------|
| Kartverket | Turrutebasen (fotrute / skiløype) | [NLOD 2.0 / CC BY 4.0](https://data.norge.no/nlod/en/2.0) |
| Kartverket | N50 Kartdata | CC BY 4.0 |
| Kartverket | Høydedata DTM | CC BY 4.0 |
| OpenStreetMap contributors | paths, piste, POIs | [ODbL](https://www.openstreetmap.org/copyright) |

Attribution is baked into the map description and `info` file for each style.

## Project layout

```
garmin_norway/
  cli.py            # argparse entry point
  build.py          # shared pipeline generator (CLI + GUI)
  area.py           # bbox / region / geojson → polygon
  sources/          # kartverket WFS/WCS, osm Overpass, elevation
  convert.py        # SOSI → OSM tag mapping, OSM XML emitter
  contours.py       # gdal_contour wrapper
  merge.py          # merge + dedupe OSM sources
  preview.py        # folium HTML preview
  mkgmap_runner.py  # splitter + mkgmap wrapper
  styles/           # mkgmap style sets + TYP sources
  web/              # Flask + Leaflet GUI
bin/install-deps.sh  # fetch mkgmap + splitter jars
tests/               # pytest suite (mocked HTTP)
```

## Running the tests

```bash
pip install -e '.[test]'
pytest -q
```

The tests mock all network access and don't require Java or GDAL.
