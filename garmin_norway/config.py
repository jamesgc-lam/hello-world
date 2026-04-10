"""Global paths, endpoints, and constants."""

from __future__ import annotations

import os
from pathlib import Path

# --- Paths ---------------------------------------------------------------

PACKAGE_DIR = Path(__file__).resolve().parent
STYLES_DIR = PACKAGE_DIR / "styles"
WEB_DIR = PACKAGE_DIR / "web"

# Repo root is one level up from the package when running from source.
REPO_ROOT = PACKAGE_DIR.parent
VENDOR_DIR = REPO_ROOT / "vendor"  # where mkgmap.jar + splitter.jar live
DEFAULT_BUILD_DIR = REPO_ROOT / "build"

CACHE_DIR = Path(
    os.environ.get("GARMIN_NORWAY_CACHE", Path.home() / ".cache" / "garmin-norway-map")
)

# --- Kartverket / Geonorge endpoints -------------------------------------

GEONORGE_WFS_TURRUTEBASEN = "https://wfs.geonorge.no/skwms1/wfs.turrutebasen"
GEONORGE_WFS_N50 = "https://wfs.geonorge.no/skwms1/wfs.n50kartdata"
GEONORGE_WFS_ADMIN = "https://wfs.geonorge.no/skwms1/wfs.administrative_enheter"
HOYDEDATA_WCS = "https://hoydedata.no/arcgis/services/DTM/ImageServer/WCSServer"

# --- OSM Overpass --------------------------------------------------------

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

# --- Projections ---------------------------------------------------------

WGS84 = "EPSG:4326"
UTM33N = "EPSG:25833"  # Kartverket's preferred projection for mainland Norway

# --- mkgmap defaults -----------------------------------------------------

DEFAULT_FAMILY_ID = 7000
DEFAULT_MAP_ID = 70000001
DEFAULT_PRODUCT_ID = 1

BASEMAP_CHOICES = ("topo", "hiking", "skiing")
TRAIL_SOURCE_CHOICES = ("kartverket", "osm")


def ensure_dirs() -> None:
    """Create cache and build dirs on demand."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    DEFAULT_BUILD_DIR.mkdir(parents=True, exist_ok=True)
