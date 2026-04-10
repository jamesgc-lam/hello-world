"""OpenStreetMap Overpass API adapter.

Fetches only the tags we care about (hiking/ski routes, paths, piste, huts,
peaks, water) so responses stay small even for large bboxes.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Optional

import requests

from .. import config

log = logging.getLogger(__name__)


# Overpass QL template. `{bbox}` is south,west,north,east.
OVERPASS_QUERY = """
[out:xml][timeout:180];
(
  way["highway"~"path|footway|track|bridleway"]({bbox});
  way["piste:type"]({bbox});
  way["route"="hiking"]({bbox});
  way["route"="ski"]({bbox});
  relation["route"="hiking"]({bbox});
  relation["route"="ski"]({bbox});
  node["tourism"~"alpine_hut|wilderness_hut|viewpoint"]({bbox});
  node["natural"="peak"]({bbox});
  node["amenity"="shelter"]({bbox});
  way["natural"="water"]({bbox});
  way["waterway"~"river|stream"]({bbox});
);
(._;>;);
out body;
"""


def _cache_path(query: str) -> Path:
    config.ensure_dirs()
    key = hashlib.sha1(query.encode("utf-8")).hexdigest()
    return config.CACHE_DIR / f"overpass_{key}.osm"


def fetch_osm(
    bbox: tuple[float, float, float, float],
    *,
    session: Optional[requests.Session] = None,
    url: str = config.OVERPASS_URL,
) -> Path:
    """Fetch OSM data for bbox (min_lon, min_lat, max_lon, max_lat).

    Returns a path to the cached OSM XML file.
    """
    min_lon, min_lat, max_lon, max_lat = bbox
    # Overpass bbox order is south,west,north,east.
    query = OVERPASS_QUERY.format(
        bbox=f"{min_lat},{min_lon},{max_lat},{max_lon}"
    )

    cache = _cache_path(query)
    if cache.exists():
        log.debug("Overpass cache hit: %s", cache.name)
        return cache

    log.info("Overpass request: %s", bbox)
    s = session or requests
    resp = s.post(url, data={"data": query}, timeout=300)
    resp.raise_for_status()
    cache.write_bytes(resp.content)
    return cache


def build_query(bbox: tuple[float, float, float, float]) -> str:
    """Return the Overpass QL query string for bbox (exposed for testing)."""
    min_lon, min_lat, max_lon, max_lat = bbox
    return OVERPASS_QUERY.format(
        bbox=f"{min_lat},{min_lon},{max_lat},{max_lon}"
    )
