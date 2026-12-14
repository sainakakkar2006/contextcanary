"""Check retention claims against the app's own data export.

When a supplier says prompts are deleted after 30 days, CJ Paine (Costco)
asks for proof at day 35. contextcanary can do the user's half of that: a
run's canaries were sent on a known day, so request the app's data export
after the stated time plus GRACE_DAYS and search it for them.

A canary in the export after the deadline contradicts the claim. A clean
export is weaker evidence: it shows the export no longer holds the data, not
that every copy on the vendor's side is gone.

Exports are usually zip files. Members are read one at a time and skipped
past MAX_MEMBER_BYTES, so a hostile or broken archive cannot fill memory.
"""

import zipfile
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from contextcanary.matcher import Matcher

GRACE_DAYS = 5
MAX_MEMBER_BYTES = 32 * 1024 * 1024
MAX_MEMBERS = 20000

STILL_THERE = "still in the export after the deadline (contradicts the docs)"
TOO_EARLY = "still in the export, but the deadline has not passed"
NOT_FOUND = "not found in the export"


@dataclass(frozen=True)
class RecheckResult:
    claim: dict
    result: str
    due: date
    found_in: tuple  # names of export files that held a canary


def _zip_members(path, label):
    skipped = []
    with zipfile.ZipFile(path) as archive:
        members = [info for info in archive.infolist() if not info.is_dir()]
        if len(members) > MAX_MEMBERS:
            raise ValueError(f"{path} has {len(members)} files; the limit is {MAX_MEMBERS}")
        for info in members:
            if info.file_size > MAX_MEMBER_BYTES:
                skipped.append(f"{label}!{info.filename}")
                continue
            with archive.open(info) as handle:
                data = handle.read(MAX_MEMBER_BYTES + 1)
            if len(data) > MAX_MEMBER_BYTES:  # the header lied about the size
                skipped.append(f"{label}!{info.filename}")
                continue
            yield f"{label}!{info.filename}", data
    if skipped:
        yield None, skipped


def export_files(paths):
    """Yield (name, bytes) for every file in the export. A (None, [names]) item lists skipped files."""
    for path in paths:
        path = Path(path)
        files = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]
        for file in files:
            if zipfile.is_zipfile(file):
                yield from _zip_members(file, str(file))
            elif file.stat().st_size > MAX_MEMBER_BYTES:
                yield None, [str(file)]
            else:
                yield str(file), file.read_bytes()


def recheck(run, data, paths, today):
    """Return (results, skipped files) for every retention claim in the claims file."""
    created = date.fromisoformat(run["created_utc"][:10])
    by_place = {row["place"]: row for row in run["canaries"]}
    matcher = Matcher(run["canaries"])
    found = {}  # place -> export file names
    skipped = []
    for name, payload in export_files(paths):
        if name is None:
            skipped.extend(payload)
            continue
        for match in matcher.find(payload):
            found.setdefault(match.place, set()).add(name)

    results = []
    for claim in data.get("retention", []):
        due = created + timedelta(days=claim["ttl_days"] + GRACE_DAYS)
        hits = sorted({name for place in claim["places"] if place in by_place for name in found.get(place, ())})
        if not hits:
            result = NOT_FOUND
        elif today >= due:
            result = STILL_THERE
        else:
            result = TOO_EARLY
        results.append(RecheckResult(claim, result, due, tuple(hits)))
    return results, skipped
