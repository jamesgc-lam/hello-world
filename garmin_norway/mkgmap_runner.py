"""Run `splitter.jar` and `mkgmap.jar` to turn merged OSM XML into a
single Garmin `gmapsupp.img` file.

Expects the jars to live under `<repo>/vendor/` by default; `bin/install-deps.sh`
downloads them there on first use.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import config

log = logging.getLogger(__name__)


@dataclass
class MkgmapOptions:
    basemap: str                        # "topo" | "hiking" | "skiing"
    map_name: str                       # description shown on watch
    map_id: int = config.DEFAULT_MAP_ID
    family_id: int = config.DEFAULT_FAMILY_ID
    product_id: int = config.DEFAULT_PRODUCT_ID
    country_name: str = "Norway"
    country_abbr: str = "NOR"


def build_img(
    merged_osm: Path,
    opts: MkgmapOptions,
    *,
    out_dir: Path,
    vendor_dir: Path = config.VENDOR_DIR,
    styles_dir: Path = config.STYLES_DIR,
) -> Path:
    """Run splitter + mkgmap. Returns the path to the produced gmapsupp.img."""
    out_dir.mkdir(parents=True, exist_ok=True)
    tiles_dir = out_dir / "tiles"
    if tiles_dir.exists():
        shutil.rmtree(tiles_dir)
    tiles_dir.mkdir(parents=True)

    splitter_jar = vendor_dir / "splitter.jar"
    mkgmap_jar = vendor_dir / "mkgmap.jar"
    _require_jar(splitter_jar, "splitter")
    _require_jar(mkgmap_jar, "mkgmap")
    _require_java()

    style_path = styles_dir / opts.basemap
    typ_source = styles_dir / "typ" / f"{opts.basemap}.txt"
    if not style_path.exists():
        raise FileNotFoundError(f"mkgmap style not found: {style_path}")
    if not typ_source.exists():
        raise FileNotFoundError(f"TYP source not found: {typ_source}")

    # Step 1: splitter
    log.info("Running splitter on %s", merged_osm.name)
    subprocess.run(
        [
            "java", "-jar", str(splitter_jar),
            f"--output-dir={tiles_dir}",
            "--mapid=" + str(opts.map_id),
            str(merged_osm),
        ],
        check=True,
        cwd=out_dir,
    )

    # Step 2: mkgmap
    log.info("Running mkgmap with style=%s", opts.basemap)
    tile_files = sorted(tiles_dir.glob("*.osm.pbf"))
    if not tile_files:
        tile_files = sorted(tiles_dir.glob("*.osm.gz"))
    if not tile_files:
        raise RuntimeError(f"splitter produced no tiles under {tiles_dir}")

    cmd = [
        "java", "-jar", str(mkgmap_jar),
        f"--style-file={style_path}",
        f"--family-id={opts.family_id}",
        f"--product-id={opts.product_id}",
        f"--family-name=Norway {opts.basemap}",
        f"--series-name=garmin-norway-map",
        f"--description={opts.map_name}",
        f"--country-name={opts.country_name}",
        f"--country-abbr={opts.country_abbr}",
        "--latin1",
        "--route",
        "--index",
        "--gmapsupp",
        "--output-dir=" + str(out_dir),
        str(typ_source),
    ] + [str(p) for p in tile_files]

    subprocess.run(cmd, check=True, cwd=out_dir)

    img_path = out_dir / "gmapsupp.img"
    if not img_path.exists():
        raise RuntimeError(f"mkgmap did not produce {img_path}")
    return img_path


def _require_jar(path: Path, name: str) -> None:
    if not path.exists():
        raise FileNotFoundError(
            f"{name}.jar not found at {path}. Run bin/install-deps.sh to fetch it."
        )


def _require_java() -> None:
    if shutil.which("java") is None:
        raise RuntimeError(
            "`java` not found on PATH. Install a JRE (>= 11) to run mkgmap/splitter."
        )
