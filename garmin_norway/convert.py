"""Convert GML / GeoJSON feature collections to OSM XML.

We deliberately do NOT shell out to `ogr2osm` — mkgmap's pipeline just needs
OSM XML with appropriate tags, and emitting it directly keeps the runtime
lean and fully testable without extra system binaries.

The SOSI → OSM tag mapping is the interesting bit:

  Turrutebasen:Fotrute  → highway=path, route=hiking, source=kartverket
  Turrutebasen:Skiloype → piste:type=nordic, route=ski, source=kartverket
  N50:Vann              → natural=water
  N50:ElvBekk           → waterway=stream (line) / waterway=river (wide)
  N50:Hoydekurve        → contour=yes, ele=<h>
  N50:VegSenterlinje    → highway=unclassified/track (from VEGKLASSE)
  N50:Bygning           → building=yes
  N50:Turisthytte       → tourism=alpine_hut
  N50:Hoyde             → natural=peak, ele=<h>
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Iterable, Optional
from xml.etree import ElementTree as ET

log = logging.getLogger(__name__)


# --- Simple OSM XML writer ----------------------------------------------


@dataclass
class OsmNode:
    id: int
    lat: float
    lon: float
    tags: dict = field(default_factory=dict)


@dataclass
class OsmWay:
    id: int
    node_ids: list = field(default_factory=list)
    tags: dict = field(default_factory=dict)


@dataclass
class OsmBuilder:
    """Incrementally accumulates nodes and ways and writes OSM XML."""

    nodes: list = field(default_factory=list)
    ways: list = field(default_factory=list)
    _next_id: int = -1  # negative IDs per OSM convention for synthetic data

    def add_node(self, lat: float, lon: float, tags: Optional[dict] = None) -> int:
        nid = self._next_id
        self._next_id -= 1
        self.nodes.append(OsmNode(id=nid, lat=lat, lon=lon, tags=tags or {}))
        return nid

    def add_way(self, coords: Iterable[tuple], tags: Optional[dict] = None) -> int:
        node_ids = [self.add_node(lat, lon) for lon, lat in coords]
        wid = self._next_id
        self._next_id -= 1
        self.ways.append(OsmWay(id=wid, node_ids=node_ids, tags=tags or {}))
        return wid

    def to_xml(self) -> bytes:
        root = ET.Element("osm", {"version": "0.6", "generator": "garmin-norway-map"})
        for n in self.nodes:
            el = ET.SubElement(
                root,
                "node",
                {
                    "id": str(n.id),
                    "lat": f"{n.lat:.7f}",
                    "lon": f"{n.lon:.7f}",
                    "version": "1",
                    "visible": "true",
                },
            )
            for k, v in n.tags.items():
                ET.SubElement(el, "tag", {"k": k, "v": str(v)})
        for w in self.ways:
            el = ET.SubElement(
                root,
                "way",
                {"id": str(w.id), "version": "1", "visible": "true"},
            )
            for nid in w.node_ids:
                ET.SubElement(el, "nd", {"ref": str(nid)})
            for k, v in w.tags.items():
                ET.SubElement(el, "tag", {"k": k, "v": str(v)})
        return ET.tostring(root, encoding="utf-8", xml_declaration=True)


# --- SOSI / Turrutebasen → OSM-style tag mapping -------------------------


def tag_turrutebasen(feature_type: str, props: dict) -> dict:
    """Return OSM-style tags for a Turrutebasen feature."""
    tags: dict = {"source": "kartverket"}
    name = props.get("rutenavn") or props.get("navn")
    if name:
        tags["name"] = name

    if feature_type == "Fotrute":
        tags["highway"] = "path"
        tags["route"] = "hiking"
        betydning = (props.get("rutebetydning") or "").upper()
        if betydning in ("H", "P"):  # Hovedrute / Primær
            tags["sac_scale"] = "hiking"
        if props.get("merking") == "Merket":
            tags["trailblazed"] = "yes"
    elif feature_type == "Skiloype":
        tags["piste:type"] = "nordic"
        tags["route"] = "ski"
        if (props.get("preparering") or "").lower() == "preparert":
            tags["piste:grooming"] = "classic"
    return tags


def tag_n50(layer: str, props: dict) -> dict:
    """Return OSM-style tags for an N50 feature. Returns {} to drop the feature."""
    if layer == "Vann":
        return {"natural": "water", "source": "kartverket"}
    if layer == "ElvBekk":
        return {"waterway": "stream", "source": "kartverket"}
    if layer == "Hoydekurve":
        ele = props.get("hoyde")
        tags = {"contour": "elevation", "source": "kartverket"}
        if ele is not None:
            tags["ele"] = str(ele)
            try:
                if int(ele) % 100 == 0:
                    tags["contour_ext"] = "elevation_major"
                elif int(ele) % 50 == 0:
                    tags["contour_ext"] = "elevation_medium"
                else:
                    tags["contour_ext"] = "elevation_minor"
            except (TypeError, ValueError):
                pass
        return tags
    if layer == "VegSenterlinje":
        vegklasse = str(props.get("vegklasse") or "").upper()
        if vegklasse in ("E", "R"):
            return {"highway": "primary", "source": "kartverket"}
        if vegklasse == "F":
            return {"highway": "secondary", "source": "kartverket"}
        return {"highway": "track", "source": "kartverket"}
    if layer == "Bygning":
        return {"building": "yes", "source": "kartverket"}
    if layer == "Turisthytte":
        tags = {"tourism": "alpine_hut", "source": "kartverket"}
        navn = props.get("navn")
        if navn:
            tags["name"] = navn
        return tags
    if layer == "Hoyde":
        tags = {"natural": "peak", "source": "kartverket"}
        if props.get("hoyde") is not None:
            tags["ele"] = str(props["hoyde"])
        if props.get("navn"):
            tags["name"] = props["navn"]
        return tags
    return {}


# --- GeoJSON → OSM -------------------------------------------------------


def geojson_to_osm(
    features: dict,
    *,
    tag_fn,
    builder: Optional[OsmBuilder] = None,
) -> OsmBuilder:
    """Convert a GeoJSON FeatureCollection to OSM, using tag_fn(props)->tags.

    Points become nodes, LineStrings become ways; Polygons are emitted as
    closed ways (good enough for small features on a watch screen — mkgmap
    will promote them to multipolygons where needed).
    """
    builder = builder or OsmBuilder()
    for feat in features.get("features", []):
        geom = feat.get("geometry") or {}
        props = feat.get("properties") or {}
        tags = tag_fn(props)
        if not tags:
            continue

        gtype = geom.get("type")
        coords = geom.get("coordinates")
        if not coords:
            continue

        if gtype == "Point":
            lon, lat = coords[0], coords[1]
            builder.add_node(lat, lon, tags)
        elif gtype == "MultiPoint":
            for pt in coords:
                builder.add_node(pt[1], pt[0], tags)
        elif gtype == "LineString":
            builder.add_way(coords, tags)
        elif gtype == "MultiLineString":
            for line in coords:
                builder.add_way(line, tags)
        elif gtype == "Polygon":
            outer = coords[0]
            way_tags = {**tags, "area": "yes"}
            builder.add_way(outer, way_tags)
        elif gtype == "MultiPolygon":
            for poly in coords:
                way_tags = {**tags, "area": "yes"}
                builder.add_way(poly[0], way_tags)
    return builder


def load_geojson(raw: bytes) -> dict:
    return json.loads(raw)
