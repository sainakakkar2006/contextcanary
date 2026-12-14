"""Command-line entry point for contextcanary.

Exit codes: 0 means success (for scan and check: no canary found), 1 means
scan or check found at least one canary (report: a claim is contradicted;
recheck: a canary is still in the export after the deadline), 2 means bad
usage or a step that failed.
"""

import argparse
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

from contextcanary import __version__
from contextcanary.claims import CONTRADICTS, evaluate, load_claims
from contextcanary.flows import FLOWS_FILE, check_records, hosts_by_place, read_flows
from contextcanary.matcher import Matcher
from contextcanary.placer import FOCUS_CHOICES, execute, prepare, save_placed
from contextcanary.places import PLACES
from contextcanary.recheck import STILL_THERE, recheck
from contextcanary.report import render
from contextcanary.runs import CANARIES_FILE, create_run, load_run
from contextcanary.trigger import DEFAULT_DEVICE, MODES, TriggerError, describe, plan, preflight, run_plan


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

    check = commands.add_parser("check", help="search a run's recorded traffic (flows.jsonl) for its canaries")
    check.add_argument("run_dir", type=Path, help="the run folder made by new-run and filled by the recorder")

    report = commands.add_parser("report", help="compare a run's traffic with an app's claims file and write report.md")
    report.add_argument("run_dir", type=Path, help="the run folder, after recording")
    report.add_argument("--claims", type=Path, required=True, help="the app's claims file, for example claims/demo-leaky-app.json")
    report.add_argument("--out", type=Path, default=None, help="where to write the report (default: <run>/report.md)")

    recheck_cmd = commands.add_parser("recheck", help="search the app's data export for a run's canaries after its retention period")
    recheck_cmd.add_argument("run_dir", type=Path, help="the run folder whose canaries were sent")
    recheck_cmd.add_argument("--claims", type=Path, required=True, help="the app's claims file, with retention claims")
    recheck_cmd.add_argument("--export", type=Path, nargs="+", required=True, help="the data export: zip files, folders or files")
    recheck_cmd.add_argument("--today", type=date.fromisoformat, default=None, help="pretend today is this date (YYYY-MM-DD)")

    place = commands.add_parser("place", help="put a run's canaries on screen, in the clipboard and in form fields (macOS)")
    place.add_argument("run_dir", type=Path, help="the run folder made by new-run")
    place.add_argument(
        "--focus",
        choices=FOCUS_CHOICES,
        default="text",
        help="the field that gets the keyboard focus (default: text, with the cursor between two canaries)",
    )
    place.add_argument("--browser", default="Safari", help="browser app for the test page (default: Safari)")
    place.add_argument("--editor", default=None, help="code editor app (default: the first installed of VS Code, Cursor, Zed, Xcode)")
    place.add_argument("--dry-run", action="store_true", help="write the test files and print the steps, but open nothing")

    trigger = commands.add_parser("trigger", help="press an app's dictation hotkey and speak a test sentence (macOS)")
    trigger.add_argument("run_dir", type=Path, help="the run folder, after `place`")
    trigger.add_argument("--hotkey", required=True, help='the app\'s dictation hotkey, for example fn, option+space or ctrl+cmd+d')
    trigger.add_argument(
        "--mode",
        choices=MODES,
        default="hold",
        help="hold: hold the hotkey while speaking (default). toggle: press it before and after speaking",
    )
    trigger.add_argument(
        "--audio-device",
        default=DEFAULT_DEVICE,
        help=f'where `say` plays the sentence (default: {DEFAULT_DEVICE}). "default" plays it out loud',
    )
    trigger.add_argument("--wait", type=float, default=15.0, help="seconds to wait after speaking (default: 15)")
    trigger.add_argument("--record", action="store_true", help="start mitmdump with the recorder first and stop it at the end")
    trigger.add_argument("--capture", default=None, help='mitmdump --mode for --record, for example "local:Wispr Flow"')
    trigger.add_argument("--dry-run", action="store_true", help="print the steps, but press and say nothing")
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


def check_run(run_dir):
    try:
        run = load_run(run_dir)
        records, bad_lines = read_flows(run_dir)
    except FileNotFoundError as err:
        print(f"contextcanary: {err.filename} not found. Record traffic into this run first.", file=sys.stderr)
        return 2
    except (OSError, ValueError) as err:
        print(f"contextcanary: cannot read run {run_dir}: {err}", file=sys.stderr)
        return 2

    findings = check_records(records, run["canaries"])
    for f in findings:
        m = f.match
        arrow = "to" if f.direction == "out" else "from"
        print(f"#{f.n} {f.kind} {arrow} {f.host}: {m.place} {m.value} in {f.part} as {m.form} ({m.layer})")

    print()
    print(f"Run {run['run_id']}: {len(records)} flows in {FLOWS_FILE}, {len(findings)} canary matches.")
    if bad_lines:
        print(f"Skipped {bad_lines} unreadable line(s), usually the last line when the recorder was stopped.")
    print()
    sent = hosts_by_place(findings)
    width = max(len(row["place"]) for row in run["canaries"])
    for row in run["canaries"]:
        hosts = sent.get(row["place"])
        result = "sent to " + ", ".join(hosts) if hosts else "not seen leaving the machine"
        print(f"{row['place']:<{width}}  {result}")
    return 1 if findings else 0


def not_placed_in(run_dir):
    """Places `place` could not fill in this run (from placed.json), if it ran."""
    path = Path(run_dir) / "placed.json"
    if not path.exists():
        return ()
    return tuple(json.loads(path.read_text()).get("not_placed", []))


def write_report(run_dir, claims_path, out):
    try:
        run = load_run(run_dir)
        records, _ = read_flows(run_dir)
        data = load_claims(claims_path)
        not_placed = not_placed_in(run_dir)
    except FileNotFoundError as err:
        print(f"contextcanary: {err.filename} not found", file=sys.stderr)
        return 2
    except (OSError, ValueError) as err:
        print(f"contextcanary: {err}", file=sys.stderr)
        return 2

    results = evaluate(data, check_records(records, run["canaries"]), not_placed)
    out = out or Path(run_dir) / "report.md"
    out.write_text(render(run, data, results, len(records), not_placed), encoding="utf-8")
    width = max((len(r.claim["id"]) for r in results), default=0)
    for r in results:
        print(f"{r.claim['id']:<{width}}  {r.result}: {r.detail}")
    print()
    print(f"Report written to {out}")
    return 1 if any(r.result == CONTRADICTS for r in results) else 0


def recheck_export(run_dir, claims_path, export_paths, today):
    try:
        run = load_run(run_dir)
        data = load_claims(claims_path)
        missing = [p for p in export_paths if not p.exists()]
        if missing:
            raise FileNotFoundError(2, "not found", str(missing[0]))
        results, skipped = recheck(run, data, export_paths, today or date.today())
    except FileNotFoundError as err:
        print(f"contextcanary: {err.filename} not found", file=sys.stderr)
        return 2
    except (OSError, ValueError) as err:
        print(f"contextcanary: {err}", file=sys.stderr)
        return 2

    if not results:
        print("The claims file has no retention claims to recheck.")
        return 0
    for r in results:
        print(f"{r.claim['id']} ({r.claim['ttl_days']} days, due {r.due.isoformat()}): {r.result}")
        for name in r.found_in:
            print(f"  found in {name}")
    for name in skipped:
        print(f"Skipped {name}: larger than the size limit, so it was not searched.")
    print()
    print("A clean export only shows what the export holds, not that every copy on the vendor's side is gone.")
    path = Path(run_dir) / "recheck.json"
    path.write_text(
        json.dumps(
            [{"claim": r.claim["id"], "due": r.due.isoformat(), "result": r.result, "found_in": list(r.found_in)} for r in results],
            indent=2,
        )
        + "\n"
    )
    return 1 if any(r.result == STILL_THERE for r in results) else 0


def place_canaries(run_dir, focus, browser, editor, dry_run):
    if sys.platform != "darwin" and not dry_run:
        print("contextcanary: place only works on macOS. Use --dry-run to see the steps.", file=sys.stderr)
        return 2
    try:
        steps, placed = prepare(run_dir, focus=focus, browser=browser, editor=editor)
    except (OSError, ValueError) as err:
        print(f"contextcanary: cannot read run {run_dir}: {err}", file=sys.stderr)
        return 2

    for number, step in enumerate(steps, start=1):
        print(f"{number}. {step.description}")
    if dry_run:
        print("Dry run: the test files are in the run folder, nothing was opened or copied.")
        return 0

    try:
        missed = execute(steps)
    except (OSError, subprocess.CalledProcessError) as err:
        print(f"contextcanary: a step failed: {err}", file=sys.stderr)
        return 2
    placed["not_in_front"] = missed
    save_placed(run_dir, placed)

    print()
    print(f"Canaries placed. The keyboard focus is on: {focus}.")
    if placed["browser"] in missed:
        print(
            f"{placed['browser']} did not stay in front. Switch to it with Command-Tab before you use the app "
            "(clicking the page would move the cursor)."
        )
    if not placed["editor_is_code_editor"]:
        print("No code editor was found, so the code file is open in TextEdit. Pick one with --editor.")
    if placed["not_placed"]:
        print("password_native is not placed in this run. Run again with --focus password_native to test it.")
    print("Your clipboard now holds a fake value. Copy something else when the run is over.")
    return 0


def trigger_app(args):
    if sys.platform != "darwin" and not args.dry_run:
        print("contextcanary: trigger only works on macOS. Use --dry-run to see the steps.", file=sys.stderr)
        return 2
    try:
        p = plan(
            args.run_dir,
            args.hotkey,
            mode=args.mode,
            device=args.audio_device,
            wait=args.wait,
            record=args.record,
            capture=args.capture,
        )
    except (OSError, ValueError, TriggerError) as err:
        print(f"contextcanary: {err}", file=sys.stderr)
        return 2

    for line in describe(p):
        print(line)
    if args.dry_run:
        print("Dry run: nothing was pressed, said or recorded.")
        return 0

    try:
        preflight(p)
        path = run_plan(p)
    except TriggerError as err:
        print(f"contextcanary: {err}", file=sys.stderr)
        return 2
    except (OSError, subprocess.CalledProcessError) as err:
        print(f"contextcanary: a step failed: {err}", file=sys.stderr)
        return 2

    print()
    print(f"Done. {path.name} says what was pressed and said.")
    if p.record:
        print(f"Next: contextcanary check {args.run_dir}")
    else:
        print(f"Stop your recorder, then run: contextcanary check {args.run_dir}")
    return 0


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == "check":
        return check_run(args.run_dir)
    if args.command == "places":
        print_places(args.json)
        return 0
    if args.command == "new-run":
        return start_new_run(args.out, args.note)
    if args.command == "scan":
        return scan_files(args.run_dir, args.paths, args.content_encoding)
    if args.command == "report":
        return write_report(args.run_dir, args.claims, args.out)
    if args.command == "recheck":
        return recheck_export(args.run_dir, args.claims, args.export, args.today)
    if args.command == "place":
        return place_canaries(args.run_dir, args.focus, args.browser, args.editor, args.dry_run)
    if args.command == "trigger":
        return trigger_app(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
