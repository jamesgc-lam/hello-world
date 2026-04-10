"""Tests for the Overpass query builder (no network)."""

from __future__ import annotations

from garmin_norway.sources.osm import build_query


def test_build_query_contains_expected_tags():
    q = build_query((10.7, 59.9, 10.78, 59.95))
    # bbox is emitted as south,west,north,east
    assert "59.9,10.7,59.95,10.78" in q
    for needle in [
        '"highway"',
        '"piste:type"',
        '"route"="hiking"',
        '"route"="ski"',
        '"natural"="peak"',
        '"tourism"~"alpine_hut',
    ]:
        assert needle in q, f"missing {needle}"
