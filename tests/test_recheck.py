"""Tests for recheck.py and the recheck command: retention claims vs a data export."""

import io
import json
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

from contextcanary import recheck as recheck_module
from contextcanary.claims import load_claims
from contextcanary.cli import main
from contextcanary.recheck import NOT_FOUND, STILL_THERE, TOO_EARLY, recheck
from contextcanary.runs import create_run, load_run

CLAIMS = Path(__file__).resolve().parent.parent / "claims" / "demo-leaky-app.json"
RUN_DAY = datetime(2026, 12, 11, 18, 0, tzinfo=timezone.utc)  # due date: Jan 15, 2027 (30 + 5 days)


def run_cli(*args):
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(io.StringIO()):
        code = main([str(a) for a in args])
    return code, out.getvalue()


class RecheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.run_dir = create_run(self.base / "runs", now=RUN_DAY)
        self.run = load_run(self.run_dir)
        self.values = {row["place"]: row["value"] for row in self.run["canaries"]}
        self.data = load_claims(CLAIMS)

    def tearDown(self):
        self.tmp.cleanup()

    def export(self, members):
        path = self.base / "export.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, text in members.items():
                archive.writestr(name, text)
        return path

    def result(self, paths, today):
        results, _ = recheck(self.run, self.data, paths, today)
        return results[0]

    def test_a_canary_in_the_export_after_the_deadline_contradicts_the_claim(self):
        export = self.export({"history/context.json": json.dumps({"clipboard": self.values["clipboard"]})})
        r = self.result([export], date(2027, 1, 15))
        self.assertEqual((r.result, r.due), (STILL_THERE, date(2027, 1, 15)))
        self.assertEqual(r.found_in, (f"{export}!history/context.json",))

    def test_before_the_deadline_it_is_too_early_to_say(self):
        export = self.export({"a.txt": self.values["screen"]})
        self.assertEqual(self.result([export], date(2027, 1, 14)).result, TOO_EARLY)

    def test_a_clean_export_and_canaries_from_other_places(self):
        export = self.export({"a.txt": "nothing here", "b.txt": self.values["password_web"]})
        self.assertEqual(self.result([export], date(2027, 2, 1)).result, NOT_FOUND)

    def test_folders_and_encoded_values(self):
        folder = self.base / "export"
        (folder / "nested").mkdir(parents=True)
        import base64
        (folder / "nested" / "log.txt").write_text(base64.b64encode(self.values["before_cursor"].encode()).decode())
        self.assertEqual(self.result([folder], date(2027, 2, 1)).result, STILL_THERE)

    def test_oversized_members_are_skipped_not_read(self):
        export = self.export({"big.bin": "x" * 2000, "small.txt": "fine"})
        with mock.patch.object(recheck_module, "MAX_MEMBER_BYTES", 1000):
            results, skipped = recheck(self.run, self.data, [export], date(2027, 2, 1))
        self.assertEqual(skipped, [f"{export}!big.bin"])
        self.assertEqual(results[0].result, NOT_FOUND)

    def test_the_command_writes_recheck_json_and_exits_1_on_a_contradiction(self):
        export = self.export({"c.txt": self.values["clipboard"]})
        code, out = run_cli("recheck", self.run_dir, "--claims", CLAIMS, "--export", export, "--today", "2027-01-20")
        self.assertEqual(code, 1)
        self.assertIn("context-30-days (30 days, due 2027-01-15): still in the export after the deadline", out)
        self.assertIn("A clean export only shows what the export holds", out)
        saved = json.loads((self.run_dir / "recheck.json").read_text())
        self.assertEqual(saved[0]["result"], STILL_THERE)
        code, _ = run_cli("recheck", self.run_dir, "--claims", CLAIMS, "--export", self.base / "missing.zip")
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
