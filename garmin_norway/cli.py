"""Command-line interface for `garmin-norway-map`.

Subcommands:
    build     — full pipeline: download → merge → preview → mkgmap → .img
    preview   — pipeline up to and including HTML preview (no mkgmap)
    gui       — launch the Flask + Leaflet web UI
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
import webbrowser
from pathlib import Path

from . import config
from .area import resolve_area
from .build import BuildOptions, run_pipeline

log = logging.getLogger("garmin_norway")


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-5s %(name)s: %(message)s",
    )

    if args.command == "gui":
        return _cmd_gui(args)
    if args.command in ("build", "preview"):
        return _cmd_build(args)

    parser.print_help()
    return 2


# --- argparse -----------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="garmin-norway-map",
        description="Build custom Garmin maps for Norway from Kartverket + OSM.",
    )
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="command")

    for name in ("build", "preview"):
        sp = sub.add_parser(name, help=f"{name} a map")
        grp = sp.add_mutually_exclusive_group(required=True)
        grp.add_argument("--area-bbox", help="minLon,minLat,maxLon,maxLat")
        grp.add_argument("--area-region", help="Named kommune / fylke")
        grp.add_argument("--area-geojson", type=Path, help="Polygon GeoJSON file")

        sp.add_argument(
            "--basemap",
            choices=config.BASEMAP_CHOICES,
            default="topo",
        )
        sp.add_argument(
            "--trails",
            default="kartverket,osm",
            help="Comma-separated: kartverket,osm",
        )
        sp.add_argument(
            "--contours",
            type=int,
            default=20,
            help="Contour interval in metres (0 disables)",
        )
        sp.add_argument("--map-name", default="Norway custom")
        sp.add_argument("--map-id", type=int, default=config.DEFAULT_MAP_ID)
        sp.add_argument("--family-id", type=int, default=config.DEFAULT_FAMILY_ID)
        sp.add_argument(
            "--out",
            type=Path,
            default=config.DEFAULT_BUILD_DIR,
            help="Output directory (run subfolder is created inside)",
        )
        sp.add_argument(
            "--open-preview",
            action="store_true",
            help="Open the preview HTML in a browser when ready",
        )

    gsp = sub.add_parser("gui", help="Launch the local web UI")
    gsp.add_argument("--host", default="127.0.0.1")
    gsp.add_argument("--port", type=int, default=5173)
    gsp.add_argument("--no-browser", action="store_true")

    return p


# --- commands -----------------------------------------------------------


def _cmd_build(args) -> int:
    area = resolve_area(
        bbox=args.area_bbox,
        region=args.area_region,
        geojson_path=args.area_geojson,
    )
    run_id = f"{area.label}_{args.basemap}_{int(time.time())}"
    opts = BuildOptions(
        area=area,
        basemap=args.basemap,
        trail_sources=tuple(s.strip() for s in args.trails.split(",") if s.strip()),
        contour_interval=args.contours,
        map_name=args.map_name,
        map_id=args.map_id,
        family_id=args.family_id,
        out_dir=args.out,
        run_id=run_id,
        full_build=(args.command == "build"),
    )
    try:
        final = None
        for event in run_pipeline(opts):
            pct = int(event.progress * 100)
            print(f"[{pct:3d}%] {event.stage}: {event.message}", flush=True)
            if event.stage == "done":
                final = event
        if final is None:
            print("pipeline produced no events", file=sys.stderr)
            return 1
        print(f"\nArtefact: {final.artefact}", flush=True)
        if args.open_preview:
            # Open preview if it exists
            preview = opts.out_dir / run_id / "preview.html"
            if preview.exists():
                webbrowser.open(preview.as_uri())
        return 0
    except Exception as exc:  # noqa: BLE001
        log.exception("Build failed")
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


def _cmd_gui(args) -> int:
    from .web.app import create_app

    app = create_app()
    url = f"http://{args.host}:{args.port}"
    print(f"Serving garmin-norway-map GUI at {url}", flush=True)
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    app.run(host=args.host, port=args.port, debug=False, threaded=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
