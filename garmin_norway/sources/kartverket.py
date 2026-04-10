"""Kartverket / Geonorge WFS + WCS adapters.

All functions return GeoJSON feature collections (dicts) in EPSG:4326 so
downstream merging and preview code can work uniformly regardless of source.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Iterable, Optional

import requests
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from .. import config

log = logging.getLogger(__name__)

# Turrutebasen feature types (SOSI → WFS typenames).
TURRUTEBASEN_HIKE_LAYER = "app:Fotrute"
TURRUTEBASEN_SKI_LAYER = "app:Skiloype"

# A curated subset of N50 layers that are useful on a small-screen watch.
N50_LAYERS = (
    "app:Vann",           # lakes
    "app:ElvBekk",        # rivers/streams
    "app:Hoydekurve",     # existing contour lines (50 m)
    "app:VegSenterlinje", # road centrelines
    "app:Bygning",        # buildings
    "app:Turisthytte",    # DNT huts
    "app:Hoyde",          # summit points
)


# --- Low-level HTTP helpers ---------------------------------------------


def _cache_path(url: str, params: dict) -> Path:
    config.ensure_dirs()
    key = hashlib.sha1(
        (url + repr(sorted(params.items()))).encode("utf-8")
    ).hexdigest()
    return config.CACHE_DIR / f"wfs_{key}.gml"


def _wfs_get(
    url: str,
    typename: str,
    bbox: tuple[float, float, float, float],
    *,
    session: Optional[requests.Session] = None,
    srs: str = config.WGS84,
    cql_filter: Optional[str] = None,
    max_features: int = 20000,
) -> bytes:
    """Fetch a WFS GetFeature response as raw GML/XML bytes with disk caching."""
    params = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typeNames": typename,
        "srsName": srs,
        "bbox": ",".join(str(v) for v in bbox) + f",{srs}",
        "count": str(max_features),
        "outputFormat": "application/gml+xml; version=3.2",
    }
    if cql_filter:
        params["CQL_FILTER"] = cql_filter

    cache = _cache_path(url, params)
    if cache.exists():
        log.debug("WFS cache hit: %s", cache.name)
        return cache.read_bytes()

    log.info("WFS request: %s %s", url, typename)
    s = session or requests
    resp = s.get(url, params=params, timeout=120)
    resp.raise_for_status()
    cache.write_bytes(resp.content)
    return resp.content


# --- Public API ---------------------------------------------------------


def fetch_turrutebasen_hiking(
    bbox, *, session=None
) -> bytes:
    return _wfs_get(
        config.GEONORGE_WFS_TURRUTEBASEN,
        TURRUTEBASEN_HIKE_LAYER,
        bbox,
        session=session,
    )


def fetch_turrutebasen_skiing(
    bbox, *, session=None
) -> bytes:
    return _wfs_get(
        config.GEONORGE_WFS_TURRUTEBASEN,
        TURRUTEBASEN_SKI_LAYER,
        bbox,
        session=session,
    )


def fetch_n50_layer(
    layer: str, bbox, *, session=None
) -> bytes:
    if layer not in N50_LAYERS:
        log.warning("N50 layer %r is not in the curated list; fetching anyway", layer)
    return _wfs_get(config.GEONORGE_WFS_N50, layer, bbox, session=session)


def fetch_all_n50(bbox, *, session=None, layers: Iterable[str] = N50_LAYERS) -> dict:
    """Return a mapping of layer → raw GML bytes for the given bbox."""
    return {layer: fetch_n50_layer(layer, bbox, session=session) for layer in layers}


# --- Region lookup (named area → polygon) -------------------------------


def lookup_region(name: str, *, session=None) -> Optional[BaseGeometry]:
    """Look up a Norwegian region (kommune or fylke) by name.

    Uses the administrative enheter WFS with a CQL filter on the `navn`
    attribute. Returns a shapely polygon in EPSG:4326 or None if nothing
    matched.
    """
    from owslib.wfs import WebFeatureService  # lazy: heavy import

    wfs = WebFeatureService(url=config.GEONORGE_WFS_ADMIN, version="2.0.0")

    for typename in ("app:Kommune", "app:Fylke"):
        if typename not in wfs.contents:
            continue
        try:
            response = wfs.getfeature(
                typename=typename,
                filter=_cql_name_filter(name),
                outputFormat="application/json",
                srsname=config.WGS84,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("WFS query for %s failed: %s", typename, exc)
            continue
        geom = _geojson_union(response.read())
        if geom is not None:
            return geom
    return None


def _cql_name_filter(name: str) -> str:
    escaped = name.replace("'", "''")
    return f"navn='{escaped}'"


def _geojson_union(raw: bytes) -> Optional[BaseGeometry]:
    import json

    try:
        data = json.loads(raw)
    except Exception:  # noqa: BLE001
        return None
    features = data.get("features") or []
    if not features:
        return None
    geoms = [shape(f["geometry"]) for f in features if f.get("geometry")]
    if not geoms:
        return None
    return unary_union(geoms)


# --- Elevation (WCS) ----------------------------------------------------


def fetch_dtm_geotiff(
    bbox,
    *,
    resolution: float = 10.0,
    session=None,
) -> Path:
    """Download a DTM GeoTIFF covering bbox from the Høydedata WCS.

    Returns the path to the cached file.
    """
    params = {
        "service": "WCS",
        "version": "1.0.0",
        "request": "GetCoverage",
        "coverage": "DTM",
        "bbox": ",".join(str(v) for v in bbox),
        "crs": config.WGS84,
        "response_crs": config.WGS84,
        "format": "GeoTIFF",
        "resx": str(resolution / 111000.0),  # rough deg/pixel
        "resy": str(resolution / 111000.0),
    }
    cache = _cache_path(config.HOYDEDATA_WCS, params).with_suffix(".tif")
    if cache.exists():
        log.debug("WCS cache hit: %s", cache.name)
        return cache

    log.info("WCS request: DTM %s", bbox)
    s = session or requests
    resp = s.get(config.HOYDEDATA_WCS, params=params, timeout=300)
    resp.raise_for_status()
    cache.write_bytes(resp.content)
    return cache
