import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from contextcanary.canaries import place_of
from contextcanary.places import PLACES
from contextcanary.runs import CANARIES_FILE, create_run, load_run, make_run_id

FIXED_TIME = datetime(2026, 12, 2, 19, 5, 12, tzinfo=timezone.utc)


class RunIdTests(unittest.TestCase):
    def test_format(self):
        self.assertRegex(make_run_id(FIXED_TIME), r"^20261202-190512-[0-9a-f]{4}$")


class CreateRunTests(unittest.TestCase):
    def test_writes_canaries_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = create_run(tmp, note="context on", now=FIXED_TIME)
            data = json.loads((run_dir / CANARIES_FILE).read_text())

            self.assertEqual(data["run_id"], run_dir.name)
            self.assertEqual(data["created_utc"], "2026-12-02T19:05:12+00:00")
            self.assertEqual(data["note"], "context on")
            self.assertEqual([row["place"] for row in data["canaries"]], [p.id for p in PLACES])
            for row in data["canaries"]:
                self.assertEqual(place_of(row["value"]).id, row["place"])

    def test_two_runs_never_share_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = load_run(create_run(tmp))
            second = load_run(create_run(tmp))
            first_values = {row["value"] for row in first["canaries"]}
            second_values = {row["value"] for row in second["canaries"]}
            self.assertFalse(first_values & second_values)


class LoadRunTests(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = create_run(tmp, now=FIXED_TIME)
            self.assertEqual(load_run(run_dir)["run_id"], run_dir.name)

    def test_unknown_place_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = {"run_id": "x", "created_utc": "x", "canaries": [{"place": "nowhere", "value": "x"}]}
            Path(tmp, CANARIES_FILE).write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                load_run(tmp)

    def test_missing_field_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, CANARIES_FILE).write_text(json.dumps({"run_id": "x"}))
            with self.assertRaises(ValueError):
                load_run(tmp)


if __name__ == "__main__":
    unittest.main()
