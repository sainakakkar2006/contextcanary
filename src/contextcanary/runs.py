"""Run folders.

Every test of an app is one run. A run gets its own folder with a
canaries.json file that lists the fake value put in each place. Later steps
(recording traffic, matching, the report) all read this file.

Run folders go under runs/ by default, which is in .gitignore.
"""

import json
import secrets
from datetime import datetime, timezone
from pathlib import Path

from contextcanary import __version__
from contextcanary.canaries import new_canaries
from contextcanary.places import PLACES, get_place

CANARIES_FILE = "canaries.json"


def make_run_id(now):
    """Return an id like 20261202-190512-a3f9 (UTC time plus 4 random hex digits)."""
    return now.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)


def create_run(out_dir, note="", now=None):
    """Make a new run folder inside out_dir and return its path."""
    now = now or datetime.now(timezone.utc)
    run_dir = Path(out_dir) / make_run_id(now)
    run_dir.mkdir(parents=True, exist_ok=False)

    values = new_canaries()
    data = {
        "run_id": run_dir.name,
        "created_utc": now.isoformat(timespec="seconds"),
        "tool_version": __version__,
        "note": note,
        "canaries": [
            {
                "place": place.id,
                "code": place.code,
                "sensitive": place.sensitive,
                "value": values[place.id],
            }
            for place in PLACES
        ],
    }
    (run_dir / CANARIES_FILE).write_text(json.dumps(data, indent=2) + "\n")
    return run_dir


def load_run(run_dir):
    """Read canaries.json from a run folder and return it as a dict.

    Raises ValueError if the file is missing a field or names an unknown place.
    """
    path = Path(run_dir) / CANARIES_FILE
    data = json.loads(path.read_text())
    for field in ("run_id", "created_utc", "canaries"):
        if field not in data:
            raise ValueError(f"{path}: missing field {field!r}")
    for row in data["canaries"]:
        try:
            get_place(row["place"])
        except KeyError:
            raise ValueError(f"{path}: unknown place {row['place']!r}") from None
    return data
