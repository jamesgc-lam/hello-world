"""Tests for the area resolver."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from shapely.geometry import Polygon, box

from garmin_norway.area import resolve_area


def test_bbox_roundtrip():
    area = resolve_area(bbox="10.7,59.9,10.78,59.95")
    assert area.bbox == (10.7, 59.9, 10.78, 59.95)
    assert area.geometry.bounds == (10.7, 59.9, 10.78, 59.95)
    assert area.label.startswith("bbox_")


def test_bbox_rejects_invalid():
    with pytest.raises(ValueError):
        resolve_area(bbox="10.7,59.9,10.78")  # 3 values
    with pytest.raises(ValueError):
        resolve_area(bbox="10.78,59.9,10.7,59.95")  # misordered
    with pytest.raises(ValueError):
        resolve_area(bbox="abc,def,ghi,jkl")


def test_requires_exactly_one_source():
    with pytest.raises(ValueError):
        resolve_area()
    with pytest.raises(ValueError):
        resolve_area(bbox="10,59,11,60", region="Oslo")


def test_geojson_feature_collection(tmp_path: Path):
    poly = box(10.7, 59.9, 10.78, 59.95)
    data = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "test"},
                "geometry": poly.__geo_interface__,
            }
        ],
    }
    gj = tmp_path / "area.geojson"
    gj.write_text(json.dumps(data))

    area = resolve_area(geojson_path=gj)
    assert area.geometry.equals(poly)
    assert area.label == "area"


def test_geojson_plain_polygon(tmp_path: Path):
    poly = Polygon([(5, 60), (6, 60), (6, 61), (5, 61)])
    gj = tmp_path / "p.geojson"
    gj.write_text(json.dumps(poly.__geo_interface__))
    area = resolve_area(geojson_path=gj)
    assert area.geometry.equals(poly)


def test_region_uses_injected_lookup():
    called = {}

    def fake_lookup(name):
        called["name"] = name
        return box(5, 60, 6, 61)

    area = resolve_area(region="Jotunheimen", region_lookup=fake_lookup)
    assert called["name"] == "Jotunheimen"
    assert area.label == "jotunheimen"
    assert area.geometry.bounds == (5.0, 60.0, 6.0, 61.0)


def test_region_missing_raises():
    def empty(_name):
        return None

    with pytest.raises(ValueError):
        resolve_area(region="nowhere", region_lookup=empty)
