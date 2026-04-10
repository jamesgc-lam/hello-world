"""Tests for the Kartverket WFS client (HTTP mocked)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from garmin_norway import config
from garmin_norway.sources import kartverket


def _fake_session(content: bytes, captured: dict):
    session = MagicMock()

    def _get(url, params=None, timeout=None):
        captured["url"] = url
        captured["params"] = params
        resp = MagicMock()
        resp.content = content
        resp.raise_for_status = lambda: None
        return resp

    session.get = _get
    return session


def test_fetch_turrutebasen_hiking_builds_request(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache")
    captured: dict = {}
    session = _fake_session(b"<gml>ok</gml>", captured)

    raw = kartverket.fetch_turrutebasen_hiking(
        (10.7, 59.9, 10.78, 59.95), session=session
    )
    assert raw == b"<gml>ok</gml>"
    assert captured["url"] == config.GEONORGE_WFS_TURRUTEBASEN
    params = captured["params"]
    assert params["typeNames"] == "app:Fotrute"
    assert params["service"] == "WFS"
    assert params["version"] == "2.0.0"
    assert params["bbox"].startswith("10.7,59.9,10.78,59.95,")


def test_wfs_disk_cache_hits(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache")
    captured: dict = {}
    session = _fake_session(b"<first/>", captured)

    kartverket.fetch_turrutebasen_skiing((0, 0, 1, 1), session=session)
    # Second call should not touch the session.
    session2 = MagicMock()
    session2.get = lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("cache miss")
    )
    raw = kartverket.fetch_turrutebasen_skiing((0, 0, 1, 1), session=session2)
    assert raw == b"<first/>"
