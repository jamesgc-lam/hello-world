"""Shared build pipeline used by both the CLI and the Flask GUI.

`run_pipeline` is a generator that yields `ProgressEvent`s as each stage
completes. Front-ends consume the generator and either print to the console
(CLI) or forward events as SSE messages (GUI).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, List, Optional

from . import config, convert, preview
from .area import Area
from .merge import merge_osm
from .mkgmap_runner import MkgmapOptions, build_img
from .sources import elevation, kartverket, osm

log = logging.getLogger(__name__)


@dataclass
class BuildOptions:
    area: Area
    basemap: str = "topo"                  # topo | hiking | skiing
    trail_sources: tuple = ("kartverket", "osm")
    contour_interval: int = 20             # metres; 0 disables contours
    include_n50: bool = True
    map_name: str = "Norway custom"
    map_id: int = config.DEFAULT_MAP_ID
    family_id: int = config.DEFAULT_FAMILY_ID
    out_dir: Path = field(default_factory=lambda: config.DEFAULT_BUILD_DIR)
    run_id: str = "run"
    full_build: bool = True                # False → preview only (skip mkgmap)


@dataclass
class ProgressEvent:
    stage: str
    message: str
    progress: float = 0.0  # 0..1
    artefact: Optional[Path] = None


@dataclass
class BuildResult:
    preview_html: Optional[Path] = None
    merged_osm: Optional[Path] = None
    img: Optional[Path] = None


def run_pipeline(opts: BuildOptions) -> Iterator[ProgressEvent]:
    """Execute the pipeline, yielding progress events.

    The final event has stage='done' and artefact pointing at gmapsupp.img
    (or the preview HTML when `full_build=False`).
    """
    _validate(opts)
    run_dir = opts.out_dir / opts.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    result = BuildResult()

    yield ProgressEvent("start", f"Starting build {opts.run_id}", 0.0)

    # 1. Kartverket downloads
    osm_files: List[Path] = []
    if "kartverket" in opts.trail_sources:
        yield ProgressEvent("kartverket", "Downloading Turrutebasen + N50…", 0.10)
        k_path = run_dir / "kartverket.osm"
        _build_kartverket_osm(opts, k_path)
        osm_files.append(k_path)

    # 2. OSM downloads
    if "osm" in opts.trail_sources:
        yield ProgressEvent("osm", "Downloading OSM (Overpass)…", 0.25)
        o_path = run_dir / "osm.osm"
        _build_overpass_osm(opts, o_path)
        osm_files.append(o_path)

    # 3. Elevation → contours
    if opts.contour_interval > 0:
        try:
            yield ProgressEvent("elevation", "Fetching DTM GeoTIFF…", 0.40)
            dtm_path = elevation.fetch_dtm(opts.area.bbox)
            yield ProgressEvent(
                "contours",
                f"Generating contours every {opts.contour_interval} m…",
                0.50,
            )
            from . import contours as contours_mod

            contour_osm = contours_mod.generate_contours(
                dtm_path, out_dir=run_dir, interval=opts.contour_interval
            )
            osm_files.append(contour_osm)
        except Exception as exc:  # noqa: BLE001
            log.warning("Contour generation failed: %s", exc)
            yield ProgressEvent(
                "contours", f"Contours skipped: {exc}", 0.55
            )

    if not osm_files:
        raise RuntimeError("No data sources produced any OSM files")

    # 4. Merge
    yield ProgressEvent("merge", "Merging sources and deduping trails…", 0.65)
    merged = run_dir / "merged.osm"
    merge_osm(osm_files, output=merged)
    result.merged_osm = merged

    # 5. Preview
    yield ProgressEvent("preview", "Rendering HTML preview…", 0.75)
    preview_html = run_dir / "preview.html"
    preview.build_preview(
        merged,
        out_html=preview_html,
        area_geojson=opts.area.as_geojson(),
        title=f"{opts.map_name} ({opts.basemap})",
    )
    result.preview_html = preview_html
    yield ProgressEvent(
        "preview", f"Preview ready: {preview_html}", 0.80, artefact=preview_html
    )

    if not opts.full_build:
        yield ProgressEvent("done", "Preview-only run complete", 1.0, artefact=preview_html)
        return

    # 6. mkgmap
    yield ProgressEvent("mkgmap", "Running splitter + mkgmap…", 0.85)
    mkopts = MkgmapOptions(
        basemap=opts.basemap,
        map_name=opts.map_name,
        map_id=opts.map_id,
        family_id=opts.family_id,
    )
    img = build_img(merged, mkopts, out_dir=run_dir)
    result.img = img
    yield ProgressEvent("done", f"Built {img}", 1.0, artefact=img)


# --- Helpers ------------------------------------------------------------


def _validate(opts: BuildOptions) -> None:
    if opts.basemap not in config.BASEMAP_CHOICES:
        raise ValueError(
            f"basemap must be one of {config.BASEMAP_CHOICES}, got {opts.basemap!r}"
        )
    for src in opts.trail_sources:
        if src not in config.TRAIL_SOURCE_CHOICES:
            raise ValueError(
                f"trail source must be one of {config.TRAIL_SOURCE_CHOICES}, got {src!r}"
            )
    if opts.contour_interval < 0:
        raise ValueError("contour_interval must be >= 0")


def _build_kartverket_osm(opts: BuildOptions, out_path: Path) -> None:
    """Download Kartverket layers, convert to OSM XML, and write out_path."""
    builder = convert.OsmBuilder()
    bbox = opts.area.bbox

    # Turrutebasen — hiking or ski depending on basemap/trail intent
    want_hiking = opts.basemap in ("topo", "hiking")
    want_skiing = opts.basemap in ("topo", "skiing")

    try:
        if want_hiking:
            raw = kartverket.fetch_turrutebasen_hiking(bbox)
            _absorb_gml(builder, raw, layer="Fotrute")
        if want_skiing:
            raw = kartverket.fetch_turrutebasen_skiing(bbox)
            _absorb_gml(builder, raw, layer="Skiloype")
    except Exception as exc:  # noqa: BLE001
        log.warning("Turrutebasen fetch failed: %s", exc)

    if opts.include_n50:
        try:
            for layer, raw in kartverket.fetch_all_n50(bbox).items():
                short = layer.split(":", 1)[-1]
                _absorb_gml(builder, raw, layer=short)
        except Exception as exc:  # noqa: BLE001
            log.warning("N50 fetch failed: %s", exc)

    out_path.write_bytes(builder.to_xml())


def _absorb_gml(builder: convert.OsmBuilder, raw: bytes, *, layer: str) -> None:
    """Parse a Kartverket GML blob and absorb features into the OSM builder.

    The WFS returns GeoJSON when we pass `outputFormat=application/json`
    (not GML); but to stay robust we try JSON first and fall back to a
    very small GML reader that only understands the subset Geonorge emits.
    """
    try:
        import json

        data = json.loads(raw)
        if data.get("type") in ("FeatureCollection", "Feature"):
            _dispatch_features(builder, data, layer=layer)
            return
    except Exception:
        pass
    # Fallback: minimal GML → GeoJSON shim
    data = _gml_to_geojson_minimal(raw)
    _dispatch_features(builder, data, layer=layer)


def _dispatch_features(builder: convert.OsmBuilder, data: dict, *, layer: str) -> None:
    if layer in ("Fotrute", "Skiloype"):
        tag_fn = lambda props: convert.tag_turrutebasen(layer, props)
    else:
        tag_fn = lambda props: convert.tag_n50(layer, props)
    convert.geojson_to_osm(data, tag_fn=tag_fn, builder=builder)


def _build_overpass_osm(opts: BuildOptions, out_path: Path) -> None:
    src = osm.fetch_osm(opts.area.bbox)
    # Overpass already returns OSM XML — just copy to the run dir.
    out_path.write_bytes(src.read_bytes())


def _gml_to_geojson_minimal(raw: bytes) -> dict:
    """Very small GML 3.2 Simple Features → GeoJSON converter.

    Handles the few geometry types Geonorge actually emits: Point, LineString,
    MultiLineString, Polygon. Unknown geometries are skipped.
    """
    from xml.etree import ElementTree as ET

    ns = {
        "gml": "http://www.opengis.net/gml/3.2",
        "wfs": "http://www.opengis.net/wfs/2.0",
    }
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return {"type": "FeatureCollection", "features": []}

    features = []
    for member in root.iter():
        if not member.tag.endswith("member"):
            continue
        for feat in member:
            props = {}
            geom = None
            for child in feat:
                localname = child.tag.split("}", 1)[-1]
                if localname in ("Point", "LineString", "MultiLineString", "Polygon"):
                    geom = _gml_geom(child)
                elif list(child):
                    inner = next(
                        (c for c in child if c.tag.split("}", 1)[-1]
                         in ("Point", "LineString", "MultiLineString", "Polygon")),
                        None,
                    )
                    if inner is not None:
                        geom = _gml_geom(inner)
                    elif child.text:
                        props[localname] = child.text.strip()
                elif child.text:
                    props[localname] = child.text.strip()
            if geom:
                features.append({
                    "type": "Feature",
                    "properties": props,
                    "geometry": geom,
                })
    return {"type": "FeatureCollection", "features": features}


def _gml_geom(elem) -> Optional[dict]:
    local = elem.tag.split("}", 1)[-1]
    if local == "Point":
        pos = elem.findtext(".//{http://www.opengis.net/gml/3.2}pos")
        if not pos:
            return None
        lat, lon = _parse_pair(pos)
        return {"type": "Point", "coordinates": [lon, lat]}
    if local == "LineString":
        coords = _parse_poslist(elem)
        return {"type": "LineString", "coordinates": coords} if coords else None
    if local == "MultiLineString":
        lines = []
        for ls in elem.iter():
            if ls.tag.endswith("LineString"):
                c = _parse_poslist(ls)
                if c:
                    lines.append(c)
        return {"type": "MultiLineString", "coordinates": lines} if lines else None
    if local == "Polygon":
        rings = []
        for lr in elem.iter():
            if lr.tag.endswith("LinearRing"):
                c = _parse_poslist(lr)
                if c:
                    rings.append(c)
        return {"type": "Polygon", "coordinates": rings} if rings else None
    return None


def _parse_poslist(elem) -> list:
    text = elem.findtext(".//{http://www.opengis.net/gml/3.2}posList")
    if not text:
        return []
    vals = [float(x) for x in text.split()]
    pairs = []
    for i in range(0, len(vals), 2):
        lat, lon = vals[i], vals[i + 1]
        pairs.append([lon, lat])
    return pairs


def _parse_pair(text: str) -> tuple:
    a, b = [float(x) for x in text.split()[:2]]
    return a, b
