"""Generate contour lines from a DTM GeoTIFF, emitted as OSM XML.

Primary path: call `gdal_contour` which ships with any GDAL install. It
writes a GeoJSON line layer which we then convert to OSM using the shared
`convert.py` machinery (same tag format mkgmap styles expect).

`phyghtmap` is a reasonable alternative but adds a heavy dependency; leave
it as a manual opt-in in `pyproject.toml`'s extras.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from pathlib import Path

from . import convert

log = logging.getLogger(__name__)


def generate_contours(
    dtm_path: Path,
    *,
    out_dir: Path,
    interval: int = 20,
) -> Path:
    """Run gdal_contour on dtm_path and return the path to an OSM XML file."""
    if interval <= 0:
        raise ValueError("contour interval must be > 0")
    if not _have("gdal_contour"):
        raise RuntimeError(
            "gdal_contour not found on PATH. Install GDAL (e.g. `apt install gdal-bin`)."
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    geojson_path = out_dir / f"contours_{interval}m.geojson"
    osm_path = out_dir / f"contours_{interval}m.osm"

    if geojson_path.exists():
        geojson_path.unlink()

    log.info("Generating contours at %sm interval from %s", interval, dtm_path)
    subprocess.run(
        [
            "gdal_contour",
            "-a", "ele",
            "-i", str(interval),
            "-f", "GeoJSON",
            str(dtm_path),
            str(geojson_path),
        ],
        check=True,
    )

    features = json.loads(geojson_path.read_text())
    builder = convert.geojson_to_osm(features, tag_fn=_contour_tag_fn(interval))
    osm_path.write_bytes(builder.to_xml())
    return osm_path


def _contour_tag_fn(interval: int):
    def tag_fn(props: dict) -> dict:
        ele = props.get("ele")
        tags = {"contour": "elevation", "source": "gdal_contour"}
        if ele is not None:
            try:
                ele_i = int(round(float(ele)))
                tags["ele"] = str(ele_i)
                if ele_i % max(100, interval * 5) == 0:
                    tags["contour_ext"] = "elevation_major"
                elif ele_i % max(50, interval * 2) == 0:
                    tags["contour_ext"] = "elevation_medium"
                else:
                    tags["contour_ext"] = "elevation_minor"
            except (TypeError, ValueError):
                pass
        return tags
    return tag_fn


def _have(binary: str) -> bool:
    return shutil.which(binary) is not None
