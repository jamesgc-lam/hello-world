"""Tests for merge/dedupe and preview generation."""

from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree as ET

from garmin_norway.convert import OsmBuilder
from garmin_norway.merge import merge_osm
from garmin_norway.preview import build_preview


def _write_osm(path: Path, ways):
    builder = OsmBuilder()
    for coords, tags in ways:
        builder.add_way(coords, tags)
    path.write_bytes(builder.to_xml())


def test_merge_dedupes_osm_trail_overlapping_kartverket(tmp_path: Path):
    k_path = tmp_path / "kartverket.osm"
    o_path = tmp_path / "osm.osm"

    # Identical-ish coordinates (a few metres apart at this latitude).
    kart_coords = [(10.7000, 60.0000), (10.7010, 60.0000)]
    osm_coords = [(10.7000, 60.00005), (10.7010, 60.00005)]

    _write_osm(
        k_path,
        [
            (
                kart_coords,
                {
                    "highway": "path",
                    "route": "hiking",
                    "source": "kartverket",
                    "name": "Kartverket trail",
                },
            )
        ],
    )
    _write_osm(
        o_path,
        [
            (
                osm_coords,
                {"highway": "path", "route": "hiking", "name": "OSM dupe"},
            ),
            (
                [(11.0, 60.5), (11.01, 60.51)],  # far away, should survive
                {"highway": "path", "route": "hiking", "name": "OSM unique"},
            ),
        ],
    )

    out = tmp_path / "merged.osm"
    merge_osm([k_path, o_path], output=out)
    root = ET.parse(out).getroot()

    way_names = set()
    for w in root.findall("way"):
        for t in w.findall("tag"):
            if t.get("k") == "name":
                way_names.add(t.get("v"))

    assert "Kartverket trail" in way_names
    assert "OSM unique" in way_names
    assert "OSM dupe" not in way_names  # dropped


def test_merge_preserves_non_trail_ways(tmp_path: Path):
    k_path = tmp_path / "kartverket.osm"
    o_path = tmp_path / "osm.osm"
    _write_osm(
        k_path,
        [
            (
                [(10.7, 60.0), (10.71, 60.0)],
                {"highway": "path", "route": "hiking", "source": "kartverket"},
            )
        ],
    )
    _write_osm(
        o_path,
        [
            (
                [(10.7, 60.0), (10.71, 60.0)],  # same geometry, but water
                {"natural": "water"},
            )
        ],
    )

    out = tmp_path / "merged.osm"
    merge_osm([k_path, o_path], output=out)
    root = ET.parse(out).getroot()
    tags = [
        {t.get("k"): t.get("v") for t in w.findall("tag")}
        for w in root.findall("way")
    ]
    # Both should survive — dedupe only applies to matching trail types.
    assert any(t.get("natural") == "water" for t in tags)
    assert any(t.get("source") == "kartverket" for t in tags)


def test_preview_generates_html(tmp_path: Path):
    merged = tmp_path / "merged.osm"
    _write_osm(
        merged,
        [
            (
                [(10.70, 60.00), (10.71, 60.00)],
                {
                    "highway": "path",
                    "route": "hiking",
                    "source": "kartverket",
                    "name": "Kart trail",
                },
            ),
            (
                [(10.72, 60.01), (10.73, 60.01)],
                {"highway": "path", "route": "hiking"},
            ),
            (
                [(10.70, 60.02), (10.71, 60.02)],
                {"contour": "elevation", "ele": "500", "contour_ext": "elevation_minor"},
            ),
        ],
    )

    html_path = tmp_path / "preview.html"
    result = build_preview(
        merged,
        out_html=html_path,
        area_geojson={
            "type": "Feature",
            "properties": {},
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [[10.69, 59.99], [10.74, 59.99], [10.74, 60.03], [10.69, 60.03], [10.69, 59.99]]
                ],
            },
        },
        title="unit test",
    )
    assert result == html_path
    assert html_path.exists()
    body = html_path.read_text()
    assert "Kartverket hiking" in body
    assert "OSM trails" in body
    assert "unit test" in body
