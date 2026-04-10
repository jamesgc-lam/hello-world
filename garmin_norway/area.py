"""Resolve user-supplied area inputs (bbox / region / geojson) to a polygon.

The result is always a shapely geometry in EPSG:4326 (lon/lat). Downstream
code reprojects to EPSG:25833 when talking to Kartverket WFS services.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from shapely.geometry import Polygon, box, shape
from shapely.geometry.base import BaseGeometry

BBox = Tuple[float, float, float, float]  # (min_lon, min_lat, max_lon, max_lat)


@dataclass
class Area:
    """Resolved area, always in WGS84."""

    geometry: BaseGeometry  # shapely Polygon or MultiPolygon
    bbox: BBox              # axis-aligned envelope (min_lon, min_lat, max_lon, max_lat)
    label: str              # human-readable description used in filenames / logs

    def as_geojson(self) -> dict:
        return {
            "type": "Feature",
            "properties": {"label": self.label},
            "geometry": self.geometry.__geo_interface__,
        }


# --- Public entry point --------------------------------------------------


def resolve_area(
    *,
    bbox: Optional[str] = None,
    region: Optional[str] = None,
    geojson_path: Optional[Path] = None,
    region_lookup=None,
) -> Area:
    """Resolve exactly one of bbox/region/geojson_path to an Area.

    `region_lookup` is an optional callable `(name) -> shapely geometry`
    used for `--area-region`. Injected so tests don't need network access.
    """
    provided = [x for x in (bbox, region, geojson_path) if x is not None]
    if len(provided) != 1:
        raise ValueError(
            "Specify exactly one of --area-bbox, --area-region, --area-geojson"
        )

    if bbox is not None:
        return _from_bbox_string(bbox)
    if geojson_path is not None:
        return _from_geojson(Path(geojson_path))
    if region is not None:
        if region_lookup is None:
            # Lazy import to avoid pulling owslib in tests that don't need it.
            from .sources.kartverket import lookup_region  # noqa: WPS433

            region_lookup = lookup_region
        geom = region_lookup(region)
        if geom is None or geom.is_empty:
            raise ValueError(f"No region found matching {region!r}")
        return Area(geometry=geom, bbox=_envelope(geom), label=_slug(region))

    raise AssertionError("unreachable")  # pragma: no cover


# --- BBox ----------------------------------------------------------------


def _from_bbox_string(bbox_str: str) -> Area:
    try:
        parts = [float(p) for p in bbox_str.split(",")]
    except ValueError as exc:
        raise ValueError(
            f"Invalid bbox {bbox_str!r}: expected 'minLon,minLat,maxLon,maxLat'"
        ) from exc
    if len(parts) != 4:
        raise ValueError(
            f"Invalid bbox {bbox_str!r}: expected 4 comma-separated numbers"
        )
    min_lon, min_lat, max_lon, max_lat = parts
    if not (-180 <= min_lon < max_lon <= 180) or not (-90 <= min_lat < max_lat <= 90):
        raise ValueError(f"Invalid bbox {bbox_str!r}: out of range or misordered")
    geom: Polygon = box(min_lon, min_lat, max_lon, max_lat)
    return Area(
        geometry=geom,
        bbox=(min_lon, min_lat, max_lon, max_lat),
        label=f"bbox_{min_lon:.3f}_{min_lat:.3f}_{max_lon:.3f}_{max_lat:.3f}",
    )


# --- GeoJSON file --------------------------------------------------------


def _from_geojson(path: Path) -> Area:
    if not path.exists():
        raise FileNotFoundError(path)
    data = json.loads(path.read_text())

    geom = _geojson_to_shape(data)
    if geom.is_empty:
        raise ValueError(f"{path}: empty geometry")
    if geom.geom_type not in ("Polygon", "MultiPolygon"):
        raise ValueError(
            f"{path}: expected Polygon/MultiPolygon, got {geom.geom_type}"
        )
    return Area(geometry=geom, bbox=_envelope(geom), label=_slug(path.stem))


def _geojson_to_shape(data: dict) -> BaseGeometry:
    gtype = data.get("type")
    if gtype == "FeatureCollection":
        features = data.get("features", [])
        if not features:
            raise ValueError("FeatureCollection is empty")
        geoms = [shape(f["geometry"]) for f in features if f.get("geometry")]
        if not geoms:
            raise ValueError("FeatureCollection has no geometries")
        # Union of all features so the user can supply multi-part polygons.
        from shapely.ops import unary_union

        return unary_union(geoms)
    if gtype == "Feature":
        return shape(data["geometry"])
    return shape(data)


# --- Helpers -------------------------------------------------------------


def _envelope(geom: BaseGeometry) -> BBox:
    min_lon, min_lat, max_lon, max_lat = geom.bounds
    return (min_lon, min_lat, max_lon, max_lat)


def _slug(name: str) -> str:
    import re

    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", name.strip().lower())
    return slug.strip("_") or "area"
