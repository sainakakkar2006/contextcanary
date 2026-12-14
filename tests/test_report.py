"""Tests for the report command, using traffic shaped like the demo app's."""

import base64
import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from contextcanary.cli import main
from contextcanary.report import mask
from contextcanary.runs import create_run, load_run

ROOT = Path(__file__).resolve().parent.parent
CLAIMS = ROOT / "claims" / "demo-leaky-app.json"
spec = importlib.util.spec_from_file_location("leaky_app", ROOT / "demo" / "leaky_app.py")
leaky_app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(leaky_app)


def run_cli(*args):
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(io.StringIO()):
        code = main([str(a) for a in args])
    return code, out.getvalue()


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = create_run(self.tmp.name, note="demo")
        self.values = {row["place"]: row["value"] for row in load_run(self.run_dir)["canaries"]}
        with open(self.run_dir / "flows.jsonl", "w") as handle:
            for n, (_, _, _, path, headers, body) in enumerate(leaky_app.build_requests(self.values), start=1):
                record = {
                    "n": n, "kind": "request", "direction": "out", "host": "127.0.0.1",
                    "url": "http://127.0.0.1:9999" + path,
                    "headers": [[k, v] for k, v in headers.items()],
                    "content_encoding": headers.get("Content-Encoding", ""),
                    "body_b64": base64.b64encode(body).decode(),
                }
                handle.write(json.dumps(record) + "\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_report_on_the_demo_app(self):
        code, out = run_cli("report", self.run_dir, "--claims", CLAIMS)
        self.assertEqual(code, 1)  # no-passwords is contradicted
        self.assertIn("no-passwords          contradicts the docs: password_web sent to 127.0.0.1", out)
        report = (self.run_dir / "report.md").read_text()
        self.assertIn("# Demo leaky app: claims vs traffic", report)
        self.assertIn("| **contradicts the docs** |", report)
        self.assertIn("password_web canary `CC-PWW-…` in the headers as sha256", report)
        self.assertIn("- clipboard: When is the clipboard read?", report)
        self.assertIn("- caching (caches, including retrieval stores)", report)
        self.assertIn("| `context-30-days` |", report)

    def test_report_never_holds_a_full_canary(self):
        run_cli("report", self.run_dir, "--claims", CLAIMS)
        report = (self.run_dir / "report.md").read_text()
        for value in self.values.values():
            self.assertNotIn(value, report)
            self.assertNotIn(value[7:], report)

    def test_recheck_date_follows_the_run_date(self):
        run_cli("report", self.run_dir, "--claims", CLAIMS)
        created = load_run(self.run_dir)["created_utc"][:10]
        from datetime import date, timedelta
        due = (date.fromisoformat(created) + timedelta(days=35)).isoformat()
        self.assertIn(f"| {due} |", (self.run_dir / "report.md").read_text())

    def test_problems_exit_2(self):
        self.assertEqual(run_cli("report", self.run_dir, "--claims", ROOT / "nope.json")[0], 2)
        (self.run_dir / "flows.jsonl").unlink()
        self.assertEqual(run_cli("report", self.run_dir, "--claims", CLAIMS)[0], 2)

    def test_mask(self):
        self.assertEqual(mask("CC-CLP-7K3M9Q2XW4HD"), "CC-CLP-…")
        self.assertEqual(mask("not a canary"), "…")


if __name__ == "__main__":
    unittest.main()
