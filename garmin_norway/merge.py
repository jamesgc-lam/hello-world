"""Merge multiple OSM XML files into one, with simple dedupe of OSM trails
that overlap Kartverket trails.

We keep the implementation dependency-free (stdlib + shapely) — no osmium —
because the only consumer is mkgmap which is tolerant of duplicate nodes
and re-ids everything anyway.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Iterable, List
from xml.etree import ElementTree as ET

from shapely.geometry import LineString
from shapely.strtree import STRtree

log = logging.getLogger(__name__)


# Meters-to-degrees scale used for the dedupe buffer. 1 deg lat ≈ 111 km; at
# Norway's latitudes lon shrinks a lot, but for a 15 m buffer the error is
# negligible.
_METERS_PER_DEG = 111_000.0
DEFAULT_DEDUPE_METERS = 15.0


def merge_osm(
    inputs: Iterable[Path],
    *,
    output: Path,
    dedupe_osm_vs_kartverket: bool = True,
    dedupe_meters: float = DEFAULT_DEDUPE_METERS,
) -> Path:
    """Merge OSM XML files into a single file at `output`.

    If `dedupe_osm_vs_kartverket` is True, OSM ways tagged `highway=path` or
    `route=hiking` that lie within `dedupe_meters` of a Kartverket way with
    matching type are dropped.
    """
    inputs = list(inputs)
    log.info("Merging %d OSM files into %s", len(inputs), output.name)

    # Collect all nodes and ways, rewriting IDs so they don't collide.
    id_offset = -1  # keep negative IDs
    merged_root = ET.Element(
        "osm", {"version": "0.6", "generator": "garmin-norway-map/merge"}
    )

    kartverket_ways_geom: List[LineString] = []
    kartverket_ways_tags: List[dict] = []

    # First pass: absorb Kartverket sources so we can index them.
    for path in inputs:
        id_offset = _append_osm(
            path,
            merged_root,
            id_offset,
            kartverket_ways_geom,
            kartverket_ways_tags,
            only_kartverket=True,
        )

    # Build the spatial index once, then add OSM with dedupe.
    if kartverket_ways_geom and dedupe_osm_vs_kartverket:
        tree = STRtree(kartverket_ways_geom)
    else:
        tree = None

    for path in inputs:
        id_offset = _append_osm(
            path,
            merged_root,
            id_offset,
            kartverket_ways_geom,
            kartverket_ways_tags,
            only_kartverket=False,
            dedupe_tree=tree,
            dedupe_meters=dedupe_meters,
        )

    output.parent.mkdir(parents=True, exist_ok=True)
    tree_et = ET.ElementTree(merged_root)
    tree_et.write(output, encoding="utf-8", xml_declaration=True)
    return output


def _append_osm(
    path: Path,
    merged_root,
    id_offset: int,
    kartverket_ways_geom: list,
    kartverket_ways_tags: list,
    *,
    only_kartverket: bool,
    dedupe_tree=None,
    dedupe_meters: float = DEFAULT_DEDUPE_METERS,
) -> int:
    if not path.exists():
        log.warning("Skipping missing OSM file %s", path)
        return id_offset

    tree = ET.parse(path)
    root = tree.getroot()

    node_id_map: dict[str, int] = {}
    dropped = 0

    # First pass: detect if this file looks like a Kartverket source by
    # sampling the first tagged way.
    is_kartverket_file = _detect_kartverket(root)
    if only_kartverket and not is_kartverket_file:
        return id_offset
    if not only_kartverket and is_kartverket_file:
        return id_offset  # already added in first pass

    # Collect node lookup
    raw_nodes = {n.get("id"): n for n in root.findall("node")}

    # Walk ways first so we know which nodes we actually need.
    for way in list(root.findall("way")):
        tags = _way_tags(way)
        coords = _way_coords(way, raw_nodes)

        if dedupe_tree is not None and _should_dedupe_osm_way(
            tags, coords, dedupe_tree, kartverket_ways_tags, dedupe_meters
        ):
            dropped += 1
            continue

        # Rewrite node refs
        new_refs = []
        for nd in way.findall("nd"):
            ref = nd.get("ref")
            if ref not in node_id_map:
                raw = raw_nodes.get(ref)
                if raw is None:
                    continue
                new_id = id_offset
                id_offset -= 1
                node_id_map[ref] = new_id
                new_node = ET.SubElement(
                    merged_root,
                    "node",
                    {
                        "id": str(new_id),
                        "lat": raw.get("lat"),
                        "lon": raw.get("lon"),
                        "version": "1",
                        "visible": "true",
                    },
                )
                for t in raw.findall("tag"):
                    ET.SubElement(new_node, "tag", {"k": t.get("k"), "v": t.get("v")})
            new_refs.append(node_id_map[ref])

        if not new_refs:
            continue

        new_id = id_offset
        id_offset -= 1
        new_way = ET.SubElement(
            merged_root,
            "way",
            {"id": str(new_id), "version": "1", "visible": "true"},
        )
        for ref in new_refs:
            ET.SubElement(new_way, "nd", {"ref": str(ref)})
        for k, v in tags.items():
            ET.SubElement(new_way, "tag", {"k": k, "v": v})

        if is_kartverket_file and _is_trail(tags) and len(coords) >= 2:
            kartverket_ways_geom.append(LineString(coords))
            kartverket_ways_tags.append(tags)

    # Orphan nodes that still have tags (POIs) — copy across.
    for node in root.findall("node"):
        if not node.findall("tag"):
            continue
        nid = node.get("id")
        if nid in node_id_map:
            continue
        new_id = id_offset
        id_offset -= 1
        new_node = ET.SubElement(
            merged_root,
            "node",
            {
                "id": str(new_id),
                "lat": node.get("lat"),
                "lon": node.get("lon"),
                "version": "1",
                "visible": "true",
            },
        )
        for t in node.findall("tag"):
            ET.SubElement(new_node, "tag", {"k": t.get("k"), "v": t.get("v")})

    if dropped:
        log.info("Dropped %d OSM ways duplicating Kartverket trails", dropped)
    return id_offset


def _detect_kartverket(root) -> bool:
    for way in root.findall("way"):
        for t in way.findall("tag"):
            if t.get("k") == "source" and t.get("v") == "kartverket":
                return True
    for node in root.findall("node"):
        for t in node.findall("tag"):
            if t.get("k") == "source" and t.get("v") == "kartverket":
                return True
    return False


def _way_tags(way) -> dict:
    return {t.get("k"): t.get("v") for t in way.findall("tag")}


def _way_coords(way, raw_nodes) -> list:
    coords = []
    for nd in way.findall("nd"):
        raw = raw_nodes.get(nd.get("ref"))
        if raw is None:
            continue
        coords.append((float(raw.get("lon")), float(raw.get("lat"))))
    return coords


def _is_trail(tags: dict) -> bool:
    return (
        tags.get("highway") in ("path", "footway", "track")
        or tags.get("route") in ("hiking", "ski")
        or "piste:type" in tags
    )


def _should_dedupe_osm_way(
    tags: dict,
    coords: list,
    tree: STRtree,
    kartverket_tags: list,
    dedupe_meters: float,
) -> bool:
    if not _is_trail(tags) or len(coords) < 2:
        return False
    line = LineString(coords)
    buf_deg = dedupe_meters / _METERS_PER_DEG
    buffered = line.buffer(buf_deg)
    # STRtree.query in shapely 2.x returns numpy ints; coerce.
    candidates = tree.query(buffered)
    try:
        idx_iter = [int(i) for i in candidates]
    except TypeError:
        idx_iter = []
    for idx in idx_iter:
        if idx >= len(kartverket_tags):
            continue
        kart_tags = kartverket_tags[idx]
        if _same_trail_type(tags, kart_tags):
            return True
    return False


def _same_trail_type(a: dict, b: dict) -> bool:
    if a.get("route") and a.get("route") == b.get("route"):
        return True
    if a.get("piste:type") and b.get("piste:type"):
        return True
    if a.get("highway") in ("path", "footway", "track") and b.get("highway") == "path":
        return True
    return False
