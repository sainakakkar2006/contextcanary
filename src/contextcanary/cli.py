"""Command-line entry point for contextcanary.

Exit codes: 0 means success, 2 means bad usage.
"""

import argparse
import json
import sys

from contextcanary import __version__
from contextcanary.places import PLACES


def build_parser():
    parser = argparse.ArgumentParser(
        prog="contextcanary",
        description="Check what desktop AI apps send against what their privacy docs promise.",
    )
    parser.add_argument("--version", action="version", version=f"contextcanary {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    places = commands.add_parser("places", help="list the places a run puts canaries in")
    places.add_argument("--json", action="store_true", help="print JSON instead of a table")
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


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == "places":
        print_places(args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
