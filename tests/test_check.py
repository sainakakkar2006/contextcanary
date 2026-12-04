import gzip
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace

from contextcanary.cli import main
from contextcanary.mitm_recorder import Recorder
from contextcanary.runs import create_run, load_run


def run_cli(*args):
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(io.StringIO()):
        code = main([str(a) for a in args])
    return code, out.getvalue()


def fake_request(host, body, encoding=""):
    headers = {"content-encoding": encoding} if encoding else {}
    request = SimpleNamespace(
        method="POST", pretty_url=f"https://{host}/v1", host=host, headers=headers, raw_content=body
    )
    return SimpleNamespace(request=request)


class CheckCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = create_run(self.tmp.name)
        self.values = {row["place"]: row["value"] for row in load_run(self.run_dir)["canaries"]}

    def tearDown(self):
        self.tmp.cleanup()

    def record(self, *flows):
        recorder = Recorder(self.run_dir)
        for flow in flows:
            recorder.request(flow)
        recorder.done()

    def test_reports_what_left_and_where(self):
        clipboard = self.values["clipboard"]
        body = gzip.compress(json.dumps({"context": clipboard}).encode())
        self.record(
            fake_request("api.example.com", b'{"audio": "..."}'),
            fake_request("api.example.com", body, encoding="gzip"),
        )

        code, out = run_cli("check", self.run_dir)

        self.assertEqual(code, 1)
        self.assertIn(f"#2 request to api.example.com: clipboard {clipboard} in body as plain (gzip)", out)
        self.assertIn("2 flows", out)
        self.assertRegex(out, r"clipboard\s+sent to api\.example\.com")
        self.assertRegex(out, r"password_native\s+not seen leaving the machine")

    def test_clean_run_exits_0(self):
        self.record(fake_request("api.example.com", b"nothing here"))
        code, out = run_cli("check", self.run_dir)
        self.assertEqual(code, 0)
        self.assertIn("0 canary matches", out)

    def test_run_without_recording_is_a_usage_error(self):
        code, _ = run_cli("check", self.run_dir)
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
