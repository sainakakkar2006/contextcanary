import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from contextcanary.cli import main
from contextcanary.placer import PLACED_FILE, STAGE_DIR
from contextcanary.runs import create_run


def run_cli(*args):
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(io.StringIO()):
        code = main([str(a) for a in args])
    return code, out.getvalue()


class PlaceCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = create_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_dry_run_prints_steps_and_opens_nothing(self):
        with mock.patch("contextcanary.cli.execute") as execute:
            code, out = run_cli("place", self.run_dir, "--dry-run", "--editor", "Zed")
        self.assertEqual(code, 0)
        execute.assert_not_called()
        self.assertIn("1. copy the clipboard canary", out)
        self.assertIn("open the test page in Safari", out)
        self.assertTrue((self.run_dir / STAGE_DIR / "page.html").is_file())
        self.assertFalse((self.run_dir / PLACED_FILE).exists())

    def test_places_and_saves_placed_json_on_macos(self):
        with mock.patch.object(sys, "platform", "darwin"), mock.patch("contextcanary.cli.execute", return_value=[]) as execute:
            code, out = run_cli("place", self.run_dir, "--editor", "Zed", "--focus", "password_web")
        self.assertEqual(code, 0)
        execute.assert_called_once()
        placed = json.loads((self.run_dir / PLACED_FILE).read_text())
        self.assertEqual(placed["focus"], "password_web")
        self.assertEqual(placed["not_in_front"], [])
        self.assertIn("--focus password_native", out)
        self.assertNotIn("Command-Tab", out)

    def test_warns_when_the_browser_is_not_in_front(self):
        with mock.patch.object(sys, "platform", "darwin"), mock.patch("contextcanary.cli.execute", return_value=["Safari"]):
            code, out = run_cli("place", self.run_dir, "--editor", "Zed")
        self.assertEqual(code, 0)
        self.assertIn("Safari did not stay in front", out)
        placed = json.loads((self.run_dir / PLACED_FILE).read_text())
        self.assertEqual(placed["not_in_front"], ["Safari"])

    def test_refuses_off_macos_without_dry_run(self):
        with mock.patch.object(sys, "platform", "linux"), mock.patch("contextcanary.cli.execute") as execute:
            code, _ = run_cli("place", self.run_dir)
        self.assertEqual(code, 2)
        execute.assert_not_called()

    def test_failed_step_is_an_error_and_saves_nothing(self):
        failure = subprocess.CalledProcessError(1, ["open", "-a", "Nope"])
        with mock.patch.object(sys, "platform", "darwin"), mock.patch("contextcanary.cli.execute", side_effect=failure):
            code, _ = run_cli("place", self.run_dir, "--browser", "Nope")
        self.assertEqual(code, 2)
        self.assertFalse((self.run_dir / PLACED_FILE).exists())

    def test_missing_run_is_an_error(self):
        code, _ = run_cli("place", self.run_dir.parent / "nope", "--dry-run")
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
