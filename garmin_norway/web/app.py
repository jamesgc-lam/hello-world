"""Flask app: Leaflet UI, pipeline kickoff, and SSE progress stream.

Routes:
    GET  /                            Leaflet map + controls
    POST /api/runs                    kick off a preview-only or full build
    GET  /api/runs/<id>/events        Server-Sent Events stream
    GET  /api/runs/<id>/preview       serve preview.html
    GET  /api/runs/<id>/download      serve gmapsupp.img
"""

from __future__ import annotations

import json
import logging
import queue
import threading
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Dict

from flask import Flask, Response, abort, jsonify, request, send_file

from .. import config
from ..area import Area, resolve_area
from ..build import BuildOptions, ProgressEvent, run_pipeline
from shapely.geometry import shape

log = logging.getLogger(__name__)


# --- Run registry --------------------------------------------------------


class _Run:
    def __init__(self, run_id: str, opts: BuildOptions) -> None:
        self.id = run_id
        self.opts = opts
        self.events: "queue.Queue[ProgressEvent]" = queue.Queue()
        self.done = False
        self.error: str | None = None
        self.history: list[ProgressEvent] = []
        self.thread: threading.Thread | None = None

    def worker(self) -> None:
        try:
            for ev in run_pipeline(self.opts):
                self.history.append(ev)
                self.events.put(ev)
        except Exception as exc:  # noqa: BLE001
            log.exception("Run %s failed", self.id)
            self.error = str(exc)
            self.events.put(
                ProgressEvent(
                    stage="error",
                    message=str(exc),
                    progress=1.0,
                )
            )
        finally:
            self.done = True
            self.events.put(_SENTINEL)


_SENTINEL = ProgressEvent(stage="__sentinel__", message="")


class RunRegistry:
    def __init__(self) -> None:
        self._runs: Dict[str, _Run] = {}
        self._lock = threading.Lock()

    def start(self, opts: BuildOptions) -> _Run:
        run = _Run(opts.run_id, opts)
        with self._lock:
            self._runs[run.id] = run
        thread = threading.Thread(target=run.worker, daemon=True)
        run.thread = thread
        thread.start()
        return run

    def get(self, run_id: str) -> _Run | None:
        with self._lock:
            return self._runs.get(run_id)


# --- App factory --------------------------------------------------------


def create_app(registry: RunRegistry | None = None) -> Flask:
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config["registry"] = registry or RunRegistry()

    @app.get("/")
    def index():
        from flask import render_template

        return render_template(
            "index.html",
            basemap_choices=config.BASEMAP_CHOICES,
            trail_sources=config.TRAIL_SOURCE_CHOICES,
        )

    @app.post("/api/runs")
    def start_run():
        body = request.get_json(force=True) or {}
        try:
            area = _resolve_area_from_body(body)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        trails_raw = body.get("trails") or ["kartverket", "osm"]
        if isinstance(trails_raw, str):
            trails = tuple(s.strip() for s in trails_raw.split(",") if s.strip())
        else:
            trails = tuple(trails_raw)

        run_id = f"gui_{uuid.uuid4().hex[:8]}"
        opts = BuildOptions(
            area=area,
            basemap=body.get("basemap", "topo"),
            trail_sources=trails,
            contour_interval=int(body.get("contours", 20)),
            map_name=body.get("map_name") or "Norway custom",
            run_id=run_id,
            full_build=bool(body.get("full_build", True)),
        )
        registry: RunRegistry = app.config["registry"]
        registry.start(opts)
        return jsonify({"run_id": run_id})

    @app.get("/api/runs/<run_id>/events")
    def events(run_id: str):
        registry: RunRegistry = app.config["registry"]
        run = registry.get(run_id)
        if run is None:
            abort(404)

        def stream():
            # Replay history so reconnecting clients catch up.
            for ev in list(run.history):
                yield _sse(ev)
            while True:
                try:
                    ev = run.events.get(timeout=30)
                except queue.Empty:
                    yield ": keep-alive\n\n"
                    if run.done:
                        break
                    continue
                if ev is _SENTINEL:
                    break
                yield _sse(ev)

        return Response(stream(), mimetype="text/event-stream")

    @app.get("/api/runs/<run_id>/preview")
    def preview(run_id: str):
        registry: RunRegistry = app.config["registry"]
        run = registry.get(run_id)
        if run is None:
            abort(404)
        path = run.opts.out_dir / run_id / "preview.html"
        if not path.exists():
            abort(404)
        return send_file(path, mimetype="text/html")

    @app.get("/api/runs/<run_id>/download")
    def download(run_id: str):
        registry: RunRegistry = app.config["registry"]
        run = registry.get(run_id)
        if run is None:
            abort(404)
        path = run.opts.out_dir / run_id / "gmapsupp.img"
        if not path.exists():
            abort(404)
        return send_file(
            path,
            mimetype="application/octet-stream",
            as_attachment=True,
            download_name=f"{run_id}.img",
        )

    return app


# --- helpers ------------------------------------------------------------


def _sse(ev: ProgressEvent) -> str:
    payload = {
        "stage": ev.stage,
        "message": ev.message,
        "progress": ev.progress,
        "artefact": str(ev.artefact) if ev.artefact else None,
    }
    return f"event: progress\ndata: {json.dumps(payload)}\n\n"


def _resolve_area_from_body(body: dict) -> Area:
    area_spec = body.get("area") or {}
    kind = area_spec.get("kind")
    if kind == "bbox":
        return resolve_area(bbox=area_spec["value"])
    if kind == "region":
        return resolve_area(region=area_spec["value"])
    if kind == "geojson":
        geom = shape(area_spec["value"])
        bounds = geom.bounds
        return Area(
            geometry=geom,
            bbox=bounds,
            label=area_spec.get("label") or "gui_polygon",
        )
    raise ValueError("area.kind must be one of bbox|region|geojson")
