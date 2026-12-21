"""Command-line interface for survey-cogo (Decision D24).

Commands: inverse, forward, area, perimeter.
Default stdout is human-readable; pass --json for strict machine-parseable JSON.
"""

from __future__ import annotations

import argparse
import json
import sys

from . import (
    Point,
    __version__,
    format_dms,
    forward,
    inverse,
    parse_dms,
    polygon_area,
    polygon_perimeter,
)


def _emit_json(payload: dict) -> None:
    json.dump(payload, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")


def _load_points(path: str) -> list[Point]:
    with open(path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    if not isinstance(raw, list) or len(raw) < 2:
        raise ValueError("points file must be a JSON list of point objects")
    pts: list[Point] = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(f"points[{i}] must be a JSON object")
        pts.append(
            Point(
                name=str(item.get("name", f"P{i + 1}")),
                easting=float(item["easting"]),
                northing=float(item["northing"]),
            )
        )
    return pts


def _cmd_inverse(args: argparse.Namespace) -> int:
    p1 = Point(name=args.from_name, easting=args.e1, northing=args.n1)
    p2 = Point(name=args.to_name, easting=args.e2, northing=args.n2)
    res = inverse(p1, p2)
    payload = {
        "engine": "cogo",
        "version": __version__,
        "command": "inverse",
        "from": p1.name,
        "to": p2.name,
        "distance": res.distance,
        "azimuth_deg": res.azimuth,
        "azimuth_dms": format_dms(res.azimuth),
        "de": p2.easting - p1.easting,
        "dn": p2.northing - p1.northing,
    }
    if args.json:
        _emit_json(payload)
    else:
        print(f"{p1.name} -> {p2.name}: dist={res.distance:.4f} az={format_dms(res.azimuth)}")
    return 0


def _cmd_forward(args: argparse.Namespace) -> int:
    p1 = Point(name=args.from_name, easting=args.e1, northing=args.n1)
    az = parse_dms(args.azimuth) if any(c in args.azimuth for c in ("d", "°", "'", '"', " ")) else float(args.azimuth)
    p2 = forward(p1, az, args.distance, name=args.to_name)
    payload = {
        "engine": "cogo",
        "version": __version__,
        "command": "forward",
        "from": p1.name,
        "to": p2.name,
        "easting": p2.easting,
        "northing": p2.northing,
        "azimuth_deg": az,
        "distance": args.distance,
    }
    if args.json:
        _emit_json(payload)
    else:
        print(f"{p2.name}: E={p2.easting:.4f} N={p2.northing:.4f}")
    return 0


def _cmd_area(args: argparse.Namespace) -> int:
    pts = _load_points(args.points)
    area = polygon_area(pts)
    perim = polygon_perimeter(pts)
    payload = {
        "engine": "cogo",
        "version": __version__,
        "command": "area",
        "n_points": len(pts),
        "area": area,
        "perimeter": perim,
    }
    if args.json:
        _emit_json(payload)
    else:
        print(f"area={area:.4f} perimeter={perim:.4f} ({len(pts)} points)")
    return 0


def _cmd_perimeter(args: argparse.Namespace) -> int:
    pts = _load_points(args.points)
    perim = polygon_perimeter(pts)
    payload = {
        "engine": "cogo",
        "version": __version__,
        "command": "perimeter",
        "n_points": len(pts),
        "perimeter": perim,
    }
    if args.json:
        _emit_json(payload)
    else:
        print(f"perimeter={perim:.4f} ({len(pts)} points)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="cogo",
        description=f"survey-cogo: coordinate geometry engine ({__version__})",
    )
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inverse", help="compute inverse distance and azimuth between two points")
    p_inv.add_argument("--e1", type=float, required=True)
    p_inv.add_argument("--n1", type=float, required=True)
    p_inv.add_argument("--e2", type=float, required=True)
    p_inv.add_argument("--n2", type=float, required=True)
    p_inv.add_argument("--from-name", default="P1")
    p_inv.add_argument("--to-name", default="P2")
    p_inv.add_argument("--json", action="store_true", help="emit pure JSON to stdout")
    p_inv.set_defaults(func=_cmd_inverse)

    p_fwd = sub.add_parser("forward", help="compute forward point from azimuth and distance")
    p_fwd.add_argument("--e1", type=float, required=True)
    p_fwd.add_argument("--n1", type=float, required=True)
    p_fwd.add_argument("--azimuth", required=True, help="azimuth in decimal degrees or DMS")
    p_fwd.add_argument("--distance", type=float, required=True)
    p_fwd.add_argument("--from-name", default="P1")
    p_fwd.add_argument("--to-name", default="P2")
    p_fwd.add_argument("--json", action="store_true", help="emit pure JSON to stdout")
    p_fwd.set_defaults(func=_cmd_forward)

    p_area = sub.add_parser("area", help="compute polygon area and perimeter from points JSON")
    p_area.add_argument("--points", required=True, help="JSON list of {name, easting, northing}")
    p_area.add_argument("--json", action="store_true", help="emit pure JSON to stdout")
    p_area.set_defaults(func=_cmd_area)

    p_per = sub.add_parser("perimeter", help="compute polygon perimeter from points JSON")
    p_per.add_argument("--points", required=True, help="JSON list of {name, easting, northing}")
    p_per.add_argument("--json", action="store_true", help="emit pure JSON to stdout")
    p_per.set_defaults(func=_cmd_perimeter)

    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        if getattr(args, "json", False):
            _emit_json({"engine": "cogo", "version": __version__, "status": "ERROR", "error": str(exc)})
        else:
            print(f"cogo: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
