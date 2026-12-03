import base64
import gzip
import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from contextcanary.cli import main
from contextcanary.runs import create_run, load_run


def run_cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main([str(a) for a in args])
    return code, out.getvalue()


class ScanCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.run_dir = create_run(self.root / "runs")
        self.values = {row["place"]: row["value"] for row in load_run(self.run_dir)["canaries"]}
        self.bodies = self.root / "bodies"
        self.bodies.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_clean_bodies_exit_0(self):
        (self.bodies / "1.json").write_text('{"text": "hello"}')
        code, out = run_cli("scan", self.run_dir, self.bodies)
        self.assertEqual(code, 0)
        self.assertIn("Scanned 1 file", out)
        self.assertIn("0 canary matches", out)

    def test_found_canaries_exit_1_and_name_the_place(self):
        clipboard = self.values["clipboard"]
        password = self.values["password_web"]
        (self.bodies / "1.json").write_text(f'{{"ctx": "{clipboard}"}}')
        (self.bodies / "2.bin").write_bytes(gzip.compress(base64.b64encode(f"pw={password}".encode())))

        code, out = run_cli("scan", self.run_dir, self.bodies)

        self.assertEqual(code, 1)
        self.assertIn(f"clipboard {clipboard} found as plain (raw body)", out)
        self.assertIn(f"password_web {password} found as base64 (gzip body)", out)
        self.assertIn("2 canary matches", out)

    def test_missing_run_is_a_usage_error(self):
        code, _ = run_cli("scan", self.root / "no-such-run", self.bodies)
        self.assertEqual(code, 2)

    def test_missing_body_path_is_a_usage_error(self):
        code, _ = run_cli("scan", self.run_dir, self.root / "nothing-here")
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
