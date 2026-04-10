"""Elevation data adapter (thin wrapper around kartverket.fetch_dtm_geotiff)."""

from __future__ import annotations

from pathlib import Path

from . import kartverket


def fetch_dtm(bbox, *, resolution: float = 10.0, session=None) -> Path:
    """Download a DTM GeoTIFF for bbox.

    Wrapper kept as a stable entry point in case we later add Copernicus
    EU-DEM / SRTM fallbacks.
    """
    return kartverket.fetch_dtm_geotiff(
        bbox, resolution=resolution, session=session
    )
