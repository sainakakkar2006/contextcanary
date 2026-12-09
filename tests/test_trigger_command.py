import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from contextcanary.cli import main
from contextcanary.placer import prepare, save_placed
from contextcanary.runs import create_run
from contextcanary.trigger import TRIGGERED_FILE, TriggerError


def run_cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main([str(a) for a in args])
    return code, out.getvalue(), err.getvalue()


class TriggerCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = create_run(self.tmp.name)
        _, placed = prepare(self.run_dir, editor="Zed")
        save_placed(self.run_dir, placed)

    def tearDown(self):
        self.tmp.cleanup()

    def test_dry_run_prints_the_steps(self):
        with mock.patch("contextcanary.cli.run_plan") as run_plan:
            code, out, _ = run_cli("trigger", self.run_dir, "--hotkey", "fn", "--dry-run", "--wait", "5")
        self.assertEqual(code, 0)
        run_plan.assert_not_called()
        self.assertIn("2. hold fn", out)
        self.assertIn("5. wait 5 seconds", out)

    def test_runs_on_macos(self):
        def fake_run(p):
            path = p.run_dir / TRIGGERED_FILE
            path.write_text(json.dumps({"hotkey": p.hotkey.text}))
            return path

        with mock.patch.object(sys, "platform", "darwin"), mock.patch("contextcanary.cli.preflight"), mock.patch(
            "contextcanary.cli.run_plan", side_effect=fake_run
        ):
            code, out, _ = run_cli("trigger", self.run_dir, "--hotkey", "option+space", "--mode", "toggle")
        self.assertEqual(code, 0)
        self.assertIn("triggered.json", out)
        self.assertIn("Stop your recorder", out)

    def test_preflight_problem_is_shown_and_nothing_runs(self):
        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "contextcanary.cli.preflight", side_effect=TriggerError("no Accessibility")
        ), mock.patch("contextcanary.cli.run_plan") as run_plan:
            code, _, err = run_cli("trigger", self.run_dir, "--hotkey", "fn")
        self.assertEqual(code, 2)
        self.assertIn("no Accessibility", err)
        run_plan.assert_not_called()

    def test_failed_step(self):
        with mock.patch.object(sys, "platform", "darwin"), mock.patch("contextcanary.cli.preflight"), mock.patch(
            "contextcanary.cli.run_plan", side_effect=subprocess.CalledProcessError(1, ["say"])
        ):
            code, _, err = run_cli("trigger", self.run_dir, "--hotkey", "fn")
        self.assertEqual(code, 2)
        self.assertIn("a step failed", err)

    def test_bad_hotkey_and_off_macos(self):
        code, _, err = run_cli("trigger", self.run_dir, "--hotkey", "hyper", "--dry-run")
        self.assertEqual(code, 2)
        self.assertIn("unknown key", err)
        with mock.patch.object(sys, "platform", "linux"):
            code, _, _ = run_cli("trigger", self.run_dir, "--hotkey", "fn")
        self.assertEqual(code, 2)

    def test_run_without_place(self):
        run_dir = create_run(self.tmp.name)
        code, _, err = run_cli("trigger", run_dir, "--hotkey", "fn", "--dry-run")
        self.assertEqual(code, 2)
        self.assertIn("place", err)


if __name__ == "__main__":
    unittest.main()
