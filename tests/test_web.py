"""Flask route tests (pipeline monkey-patched)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from garmin_norway import build as build_mod
from garmin_norway.build import BuildOptions, ProgressEvent
from garmin_norway.web.app import create_app


@pytest.fixture
def app(monkeypatch, tmp_path):
    # Replace the real pipeline with a deterministic fake.
    def fake_pipeline(opts: BuildOptions):
        run_dir = opts.out_dir / opts.run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "preview.html").write_text("<html>preview</html>")
        (run_dir / "gmapsupp.img").write_bytes(b"IMG")
        yield ProgressEvent("start", "starting", 0.0)
        yield ProgressEvent(
            "done",
            "built",
            1.0,
            artefact=run_dir / "gmapsupp.img",
        )

    monkeypatch.setattr(build_mod, "run_pipeline", fake_pipeline)
    # Also patch the symbol imported into the web module.
    from garmin_norway.web import app as web_app_module

    monkeypatch.setattr(web_app_module, "run_pipeline", fake_pipeline)

    app = create_app()
    app.config["TESTING"] = True
    # Route outputs to tmp_path by monkeypatching the default build dir.
    from garmin_norway import config as cfg

    monkeypatch.setattr(cfg, "DEFAULT_BUILD_DIR", tmp_path)
    return app


def test_index_renders(app):
    client = app.test_client()
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"garmin-norway-map" in resp.data


def test_start_run_bbox(app, tmp_path):
    client = app.test_client()
    resp = client.post(
        "/api/runs",
        data=json.dumps(
            {
                "area": {"kind": "bbox", "value": "10.7,59.9,10.78,59.95"},
                "basemap": "hiking",
                "trails": ["kartverket", "osm"],
                "contours": 20,
                "full_build": True,
            }
        ),
        content_type="application/json",
    )
    assert resp.status_code == 200, resp.data
    data = resp.get_json()
    assert "run_id" in data
    run_id = data["run_id"]

    # Wait for the background thread to finish (run_pipeline is synchronous).
    registry = app.config["registry"]
    run = registry.get(run_id)
    assert run is not None
    run.thread.join(timeout=5)
    assert run.done
    assert run.error is None

    # Preview + download
    resp = client.get(f"/api/runs/{run_id}/preview")
    assert resp.status_code == 200
    assert b"preview" in resp.data

    resp = client.get(f"/api/runs/{run_id}/download")
    assert resp.status_code == 200
    assert resp.data == b"IMG"


def test_start_run_rejects_missing_area(app):
    client = app.test_client()
    resp = client.post(
        "/api/runs",
        data=json.dumps({"basemap": "topo"}),
        content_type="application/json",
    )
    assert resp.status_code == 400
