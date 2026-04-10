"""Tests for SOSI → OSM tag mapping and OSM XML emission."""

from __future__ import annotations

from xml.etree import ElementTree as ET

from garmin_norway.convert import (
    OsmBuilder,
    geojson_to_osm,
    tag_n50,
    tag_turrutebasen,
)


def test_tag_turrutebasen_hiking():
    tags = tag_turrutebasen(
        "Fotrute",
        {"rutenavn": "Besseggen", "rutebetydning": "H", "merking": "Merket"},
    )
    assert tags["highway"] == "path"
    assert tags["route"] == "hiking"
    assert tags["name"] == "Besseggen"
    assert tags["sac_scale"] == "hiking"
    assert tags["trailblazed"] == "yes"
    assert tags["source"] == "kartverket"


def test_tag_turrutebasen_skiing_groomed():
    tags = tag_turrutebasen(
        "Skiloype", {"navn": "Nordmarka", "preparering": "Preparert"}
    )
    assert tags["route"] == "ski"
    assert tags["piste:type"] == "nordic"
    assert tags["piste:grooming"] == "classic"


def test_tag_n50_contour_major():
    tags = tag_n50("Hoydekurve", {"hoyde": 1000})
    assert tags["contour"] == "elevation"
    assert tags["ele"] == "1000"
    assert tags["contour_ext"] == "elevation_major"


def test_tag_n50_contour_minor():
    tags = tag_n50("Hoydekurve", {"hoyde": 27})
    assert tags["contour_ext"] == "elevation_minor"


def test_tag_n50_unknown_layer_returns_empty():
    assert tag_n50("WeirdLayer", {}) == {}


def test_geojson_to_osm_linestring_and_point():
    fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"rutenavn": "Test", "rutebetydning": "H"},
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[10.0, 60.0], [10.1, 60.1]],
                },
            },
            {
                "type": "Feature",
                "properties": {"navn": "Galdhø", "hoyde": 2469},
                "geometry": {"type": "Point", "coordinates": [8.3, 61.6]},
            },
        ],
    }
    builder = OsmBuilder()
    geojson_to_osm(
        fc,
        tag_fn=lambda p: tag_turrutebasen("Fotrute", p)
        if "rutenavn" in p
        else tag_n50("Hoyde", p),
        builder=builder,
    )

    xml = builder.to_xml()
    root = ET.fromstring(xml)
    ways = root.findall("way")
    nodes = root.findall("node")

    assert len(ways) == 1
    assert len(nodes) == 3  # 2 from the line + 1 POI

    way_tags = {t.get("k"): t.get("v") for t in ways[0].findall("tag")}
    assert way_tags["route"] == "hiking"
    assert way_tags["name"] == "Test"

    poi = next(n for n in nodes if n.findall("tag"))
    poi_tags = {t.get("k"): t.get("v") for t in poi.findall("tag")}
    assert poi_tags["natural"] == "peak"
    assert poi_tags["name"] == "Galdhø"
    assert poi_tags["ele"] == "2469"


def test_geojson_to_osm_polygon_becomes_way_with_area():
    fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[10, 60], [11, 60], [11, 61], [10, 61], [10, 60]]],
                },
            }
        ],
    }
    builder = geojson_to_osm(fc, tag_fn=lambda p: tag_n50("Vann", p))
    root = ET.fromstring(builder.to_xml())
    ways = root.findall("way")
    assert len(ways) == 1
    tags = {t.get("k"): t.get("v") for t in ways[0].findall("tag")}
    assert tags["natural"] == "water"
    assert tags["area"] == "yes"
