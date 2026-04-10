"""Build an interactive folium/Leaflet HTML preview of merged source data.

This is the cheap sanity-check before spending mkgmap time on the full IMG.
Reads a merged OSM XML file and groups features into Leaflet layers so you
can toggle Kartverket trails, OSM trails, contours, and POIs independently.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional
from xml.etree import ElementTree as ET

import folium

log = logging.getLogger(__name__)


# Layer colours (kept close to Garmin topo conventions so the preview feels
# like a dry-run of the real map).
COLOURS = {
    "kartverket_hike": "#c8102e",  # red
    "kartverket_ski": "#0057b7",   # blue
    "osm_trail": "#1a8a2e",        # green
    "contour": "#8a6b3e",          # brown
    "water": "#4a90e2",            # light blue
}


def build_preview(
    merged_osm: Path,
    *,
    out_html: Path,
    area_geojson: Optional[dict] = None,
    title: str = "garmin-norway-map preview",
) -> Path:
    """Render `merged_osm` to a Leaflet HTML page at `out_html`."""
    root = ET.parse(merged_osm).getroot()
    nodes = {
        n.get("id"): (float(n.get("lat")), float(n.get("lon")))
        for n in root.findall("node")
    }
    node_tags = {n.get("id"): _tags(n) for n in root.findall("node")}

    # Pick a sensible centre for the map
    if area_geojson and area_geojson.get("geometry"):
        centre_lat, centre_lon = _centroid_from_geojson(area_geojson)
    elif nodes:
        lats = [lat for lat, _ in nodes.values()]
        lons = [lon for _, lon in nodes.values()]
        centre_lat = sum(lats) / len(lats)
        centre_lon = sum(lons) / len(lons)
    else:
        centre_lat, centre_lon = 61.5, 9.0  # central Norway fallback

    fmap = folium.Map(
        location=[centre_lat, centre_lon],
        zoom_start=12,
        tiles="OpenStreetMap",
    )
    folium.TileLayer(
        tiles="https://opencache.statkart.no/gatekeeper/gk/gk.open_gmaps?layers=topo4&zoom={z}&x={x}&y={y}",
        name="Kartverket topo4",
        attr="© Kartverket",
        overlay=False,
    ).add_to(fmap)

    # Layer groups for easy toggling
    groups = {
        "Kartverket hiking": folium.FeatureGroup(name="Kartverket hiking"),
        "Kartverket skiing": folium.FeatureGroup(name="Kartverket skiing"),
        "OSM trails": folium.FeatureGroup(name="OSM trails"),
        "Contours": folium.FeatureGroup(name="Contours", show=False),
        "Water": folium.FeatureGroup(name="Water"),
        "POIs": folium.FeatureGroup(name="POIs (huts, peaks)"),
    }

    counts = {k: 0 for k in groups}

    for way in root.findall("way"):
        tags = _tags(way)
        refs = [nd.get("ref") for nd in way.findall("nd")]
        coords = [nodes[r] for r in refs if r in nodes]
        if len(coords) < 2:
            continue
        group_key, colour, weight = _classify(tags)
        if group_key is None:
            continue
        folium.PolyLine(
            coords,
            color=colour,
            weight=weight,
            opacity=0.9,
            tooltip=tags.get("name") or tags.get("route") or tags.get("highway"),
        ).add_to(groups[group_key])
        counts[group_key] += 1

    for nid, (lat, lon) in nodes.items():
        tags = node_tags.get(nid) or {}
        if not tags:
            continue
        icon = _poi_icon(tags)
        if icon is None:
            continue
        folium.Marker(
            [lat, lon],
            icon=folium.Icon(color=icon["color"], icon=icon["icon"], prefix="fa"),
            tooltip=tags.get("name") or icon["label"],
        ).add_to(groups["POIs"])
        counts["POIs"] += 1

    for g in groups.values():
        g.add_to(fmap)

    if area_geojson:
        folium.GeoJson(
            area_geojson,
            name="Requested area",
            style_function=lambda _f: {
                "color": "#333",
                "weight": 2,
                "dashArray": "5,5",
                "fillOpacity": 0.05,
            },
        ).add_to(fmap)

    folium.LayerControl(collapsed=False).add_to(fmap)

    legend = _legend_html(title, counts)
    fmap.get_root().html.add_child(folium.Element(legend))

    out_html.parent.mkdir(parents=True, exist_ok=True)
    fmap.save(str(out_html))
    log.info("Preview saved to %s (%s)", out_html, counts)
    return out_html


# --- helpers ------------------------------------------------------------


def _tags(elem) -> dict:
    return {t.get("k"): t.get("v") for t in elem.findall("tag")}


def _classify(tags: dict):
    if tags.get("source") == "kartverket":
        if tags.get("route") == "ski" or tags.get("piste:type"):
            return "Kartverket skiing", COLOURS["kartverket_ski"], 3
        if tags.get("route") == "hiking" or tags.get("highway") == "path":
            return "Kartverket hiking", COLOURS["kartverket_hike"], 3
    if tags.get("contour") == "elevation":
        return "Contours", COLOURS["contour"], 1
    if tags.get("natural") == "water" or tags.get("waterway"):
        return "Water", COLOURS["water"], 2
    if (
        tags.get("highway") in ("path", "footway", "track")
        or tags.get("route") in ("hiking", "ski")
        or tags.get("piste:type")
    ):
        return "OSM trails", COLOURS["osm_trail"], 2
    return None, None, None


def _poi_icon(tags: dict):
    if tags.get("tourism") in ("alpine_hut", "wilderness_hut"):
        return {"color": "red", "icon": "home", "label": "Hut"}
    if tags.get("natural") == "peak":
        return {"color": "darkblue", "icon": "mountain", "label": "Peak"}
    if tags.get("amenity") == "shelter":
        return {"color": "orange", "icon": "umbrella", "label": "Shelter"}
    return None


def _centroid_from_geojson(feature: dict):
    from shapely.geometry import shape

    geom = shape(feature.get("geometry", feature))
    c = geom.centroid
    return (c.y, c.x)


def _legend_html(title: str, counts: dict) -> str:
    items = "".join(f"<li><b>{k}:</b> {v}</li>" for k, v in counts.items() if v)
    return f"""
    <div style="position: fixed; bottom: 20px; left: 20px; z-index:9999;
                background: white; padding: 10px 14px; border: 1px solid #888;
                border-radius: 6px; font-family: sans-serif; font-size: 13px;
                box-shadow: 0 2px 6px rgba(0,0,0,0.2);">
      <div style="font-weight:600; margin-bottom:4px;">{title}</div>
      <ul style="margin:0; padding-left:18px;">{items}</ul>
    </div>
    """
