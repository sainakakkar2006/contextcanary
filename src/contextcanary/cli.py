"""Command-line entry point for contextcanary.

Exit codes: 0 means success (for scan: no canary found), 1 means scan found
at least one canary, 2 means bad usage.
"""

import argparse
import json
import sys
from pathlib import Path

from contextcanary import __version__
from contextcanary.matcher import Matcher
from contextcanary.places import PLACES
from contextcanary.runs import CANARIES_FILE, create_run, load_run


def build_parser():
    parser = argparse.ArgumentParser(
        prog="contextcanary",
        description="Check what desktop AI apps send against what their privacy docs promise.",
    )
    parser.add_argument("--version", action="version", version=f"contextcanary {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    places = commands.add_parser("places", help="list the places a run puts canaries in")
    places.add_argument("--json", action="store_true", help="print JSON instead of a table")

    new_run = commands.add_parser("new-run", help="make a run folder with a fresh canary for every place")
    new_run.add_argument("--out", type=Path, default=Path("runs"), help="where run folders go (default: runs)")
    new_run.add_argument("--note", default="", help='a label for the run, for example "context awareness on"')

    scan = commands.add_parser("scan", help="search saved bodies for a run's canaries")
    scan.add_argument("run_dir", type=Path, help="the run folder made by new-run")
    scan.add_argument("paths", type=Path, nargs="+", help="files or folders of saved request or response bodies")
    scan.add_argument(
        "--content-encoding",
        default=None,
        help="Content-Encoding of the bodies, for example br (needed for brotli and raw deflate)",
    )
    return parser


def print_places(as_json):
    if as_json:
        rows = [
            {"id": p.id, "code": p.code, "sensitive": p.sensitive, "description": p.description}
            for p in PLACES
        ]
        print(json.dumps(rows, indent=2))
        return

    width = max(len(p.id) for p in PLACES)
    for p in PLACES:
        mark = "sensitive" if p.sensitive else ""
        print(f"{p.id:<{width}}  {p.code}  {mark:<9}  {p.description}")


def start_new_run(out_dir, note):
    if out_dir.exists() and not out_dir.is_dir():
        print(f"contextcanary: {out_dir} is a file, not a folder", file=sys.stderr)
        return 2

    run_dir = create_run(out_dir, note=note)
    data = load_run(run_dir)
    print(f"New run: {run_dir}")
    print(f"Canaries saved to {run_dir / CANARIES_FILE}")
    print()
    width = max(len(row["place"]) for row in data["canaries"])
    for row in data["canaries"]:
        print(f"{row['place']:<{width}}  {row['value']}")
    return 0


def iter_files(paths):
    for path in paths:
        if path.is_dir():
            yield from sorted(p for p in path.rglob("*") if p.is_file())
        else:
            yield path


def scan_files(run_dir, paths, content_encoding):
    try:
        run = load_run(run_dir)
    except (OSError, ValueError) as err:
        print(f"contextcanary: cannot read run {run_dir}: {err}", file=sys.stderr)
        return 2
    missing = [p for p in paths if not p.exists()]
    if missing:
        print(f"contextcanary: {missing[0]} does not exist", file=sys.stderr)
        return 2

    matcher = Matcher(run["canaries"])
    files = list(iter_files(paths))
    total = 0
    for path in files:
        for match in matcher.find(path.read_bytes(), content_encoding):
            total += 1
            print(f"{path}: {match.place} {match.value} found as {match.form} ({match.layer} body)")

    noun = "file" if len(files) == 1 else "files"
    print(f"Scanned {len(files)} {noun} for run {run['run_id']}: {total} canary matches.")
    return 1 if total else 0


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == "places":
        print_places(args.json)
        return 0
    if args.command == "new-run":
        return start_new_run(args.out, args.note)
    if args.command == "scan":
        return scan_files(args.run_dir, args.paths, args.content_encoding)
    return 2


if __name__ == "__main__":
    sys.exit(main())
