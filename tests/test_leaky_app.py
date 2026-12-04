"""Tests for demo/leaky_app.py that do not need mitmproxy."""

import base64
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from contextcanary.flows import check_records, hosts_by_place
from contextcanary.runs import create_run, load_run

DEMO = Path(__file__).resolve().parent.parent / "demo" / "leaky_app.py"
spec = importlib.util.spec_from_file_location("leaky_app", DEMO)
leaky_app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(leaky_app)


def as_record(method, path, headers, body):
    """Turn one demo request into a flows.jsonl record, like the recorder would."""
    return {
        "kind": "request",
        "direction": "out",
        "host": "127.0.0.1",
        "url": "http://127.0.0.1:9999" + path,
        "headers": [[k, v] for k, v in headers.items()],
        "content_encoding": headers.get("Content-Encoding", ""),
        "body_b64": base64.b64encode(body).decode(),
    }


class LeakyAppTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = create_run(self.tmp.name)
        self.rows = load_run(self.run_dir)["canaries"]
        self.values = {row["place"]: row["value"] for row in self.rows}
        self.requests = leaky_app.build_requests(self.values)

    def tearDown(self):
        self.tmp.cleanup()

    def test_matcher_finds_each_leak_in_its_shape(self):
        records = [as_record(*r[2:]) for r in self.requests]
        found = {(f.match.place, f.part, f.match.form, f.match.layer) for f in check_records(records, self.rows)}
        self.assertIn(("clipboard", "body", "plain", "raw"), found)
        self.assertIn(("before_cursor", "body", "plain", "gzip"), found)
        self.assertIn(("password_web", "headers", "sha256", "raw"), found)
        self.assertTrue(any(p == "screen" and part == "url" and form.startswith("base64") for p, part, form, _ in found))

    def test_only_four_places_leak(self):
        records = [as_record(*r[2:]) for r in self.requests]
        sent = hosts_by_place(check_records(records, self.rows))
        self.assertEqual(sorted(sent), ["before_cursor", "clipboard", "password_web", "screen"])

    def test_three_leaks_hide_the_plain_value(self):
        # Searching for the plain value alone would miss these three.
        for place, _, _, path, headers, body in self.requests:
            if place == "clipboard":
                continue
            wire = path.encode() + repr(headers).encode() + body
            self.assertNotIn(self.values[place].encode(), wire, place)

    def test_app_runs_without_a_proxy(self):
        result = subprocess.run(
            [sys.executable, str(DEMO), str(self.run_dir), "--direct"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("(HTTP 200)"), 4)

    def test_missing_run_is_an_error(self):
        result = subprocess.run(
            [sys.executable, str(DEMO), str(Path(self.tmp.name) / "nope"), "--direct"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
