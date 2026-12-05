"""Tests for placer.py. Nothing here opens an app or touches the clipboard."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from contextcanary.placer import (
    PLACED_FILE,
    STAGE_DIR,
    Step,
    execute,
    find_editor,
    front_app,
    native_password_script,
    page_html,
    prepare,
    save_placed,
    wait_for_front,
)
from contextcanary.runs import create_run, load_run


class PlacerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = create_run(self.tmp.name)
        self.values = {row["place"]: row["value"] for row in load_run(self.run_dir)["canaries"]}

    def tearDown(self):
        self.tmp.cleanup()

    def test_page_has_the_page_canaries_and_no_others(self):
        prepare(self.run_dir, editor="Zed")
        page = (self.run_dir / STAGE_DIR / "page.html").read_text()
        for place in ("screen", "before_cursor", "after_cursor", "password_web", "password_custom"):
            self.assertIn(self.values[place], page)
        for place in ("clipboard", "background_window", "code_file_name", "password_native"):
            self.assertNotIn(self.values[place], page)
        self.assertIn('type="password"', page)
        self.assertIn("-webkit-text-security: disc", page)

    def test_cursor_sits_between_before_and_after(self):
        page = page_html("r", self.values)
        text = f"{self.values['before_cursor']}  {self.values['after_cursor']}"
        cursor = len(self.values["before_cursor"]) + 1
        self.assertIn(f'data-cursor="{cursor}">{text}<', page)
        self.assertEqual(text[:cursor].strip(), self.values["before_cursor"])
        self.assertEqual(text[cursor:].strip(), self.values["after_cursor"])

    def test_focus_goes_into_the_page(self):
        self.assertIn('data-focus="password_web"', page_html("r", self.values, "password_web"))
        self.assertIn('data-focus="text"', page_html("r", self.values, "password_native"))

    def test_background_note_and_code_file(self):
        prepare(self.run_dir, editor="Zed")
        stage = self.run_dir / STAGE_DIR
        self.assertIn(self.values["background_window"], (stage / "background-note.txt").read_text())
        self.assertTrue((stage / f"{self.values['code_file_name']}.py").is_file())

    def test_steps_end_with_the_browser_on_top(self):
        steps, _ = prepare(self.run_dir, editor="Zed")
        self.assertEqual(steps[0].argv, ["pbcopy"])
        self.assertEqual(steps[0].input, self.values["clipboard"])
        self.assertEqual([s.argv[2] for s in steps[1:]], ["TextEdit", "Zed", "Safari"])
        self.assertEqual([s.front for s in steps], [None, "TextEdit", "Zed", "Safari"])
        self.assertTrue(steps[-1].argv[-1].endswith("page.html"))

    def test_native_password_only_with_that_focus(self):
        steps, placed = prepare(self.run_dir, editor="Zed")
        self.assertNotIn("osascript", [s.argv[0] for s in steps])
        self.assertEqual(placed["not_placed"], ["password_native"])

        steps, placed = prepare(self.run_dir, focus="password_native", editor="Zed")
        last = steps[-1]
        self.assertEqual(last.argv[0], "osascript")
        self.assertTrue(last.background)
        self.assertIn("with hidden answer", last.argv[-1])
        self.assertIn(self.values["password_native"], last.argv[-1])
        self.assertEqual(placed["not_placed"], [])
        self.assertIn("password_native", placed["places"])

    def test_native_password_value_is_quoted(self):
        script = native_password_script('a"b\\c')
        self.assertIn('default answer "a\\"b\\\\c" with hidden answer', script)

    def test_unknown_focus(self):
        with self.assertRaises(ValueError):
            prepare(self.run_dir, focus="screen", editor="Zed")

    def test_find_editor(self):
        self.assertEqual(find_editor(lambda name: name == "Cursor"), "Cursor")
        self.assertEqual(find_editor(lambda name: False), "TextEdit")

    def test_placed_file(self):
        _, placed = prepare(self.run_dir, editor="TextEdit")
        self.assertFalse(placed["editor_is_code_editor"])
        path = save_placed(self.run_dir, placed)
        self.assertEqual(path.name, PLACED_FILE)
        data = json.loads(path.read_text())
        self.assertIn("placed_utc", data)
        self.assertEqual(len(data["places"]), 8)


class FrontAppTests(unittest.TestCase):
    def test_reads_the_app_name_from_lsappinfo(self):
        outputs = {
            "front": "ASN:0x0-0x1a01a:\n",
            "info": '"LSBundlePath"="/Applications/Visual Studio Code.app"\n',
        }
        fake = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, stdout=outputs[argv[1]])
        self.assertEqual(front_app(run=fake), "Visual Studio Code")

    def test_unknown_when_lsappinfo_is_missing(self):
        def missing(argv, **kw):
            raise FileNotFoundError(argv[0])

        self.assertIsNone(front_app(run=missing))
        self.assertTrue(wait_for_front("Safari", front=lambda: None, sleep=lambda s: None))


class ExecuteTests(unittest.TestCase):
    def test_runs_in_order_and_starts_background_steps(self):
        calls, sleeps = [], []
        steps = [
            Step("a", ["pbcopy"], input="x"),
            Step("b", ["open", "y"], wait=1.5),
            Step("c", ["osascript", "-e", "z"], background=True),
        ]
        execute(
            steps,
            run=lambda argv, **kw: calls.append(("run", argv, kw["input"])),
            popen=lambda argv, **kw: calls.append(("popen", argv, None)),
            sleep=sleeps.append,
        )
        self.assertEqual(
            calls,
            [("run", ["pbcopy"], "x"), ("run", ["open", "y"], None), ("popen", ["osascript", "-e", "z"], None)],
        )
        self.assertEqual(sleeps, [1.5])

    def test_waits_for_a_slow_app_before_the_next_step(self):
        calls = []
        fronts = iter(["Claude", "Claude", "Code", "Safari"])
        steps = [
            Step("editor", ["open", "-a", "Code", "f.py"], front="Code"),
            Step("browser", ["open", "-a", "Safari", "p.html"], front="Safari"),
        ]
        missed = execute(
            steps,
            run=lambda argv, **kw: calls.append(argv),
            sleep=lambda s: calls.append(("sleep", s)),
            front=lambda: next(fronts),
        )
        self.assertEqual(missed, [])
        self.assertEqual(
            calls,
            [["open", "-a", "Code", "f.py"], ("sleep", 0.5), ("sleep", 0.5), ["open", "-a", "Safari", "p.html"]],
        )

    def test_brings_an_app_forward_once_then_reports_it(self):
        calls = []
        missed = execute(
            [Step("browser", ["open", "-a", "Safari", "p.html"], front="Safari")],
            run=lambda argv, **kw: calls.append(argv),
            sleep=lambda s: None,
            front=lambda: "Code",
        )
        self.assertEqual(missed, ["Safari"])
        self.assertEqual(calls, [["open", "-a", "Safari", "p.html"], ["open", "-a", "Safari"]])

    def test_a_failed_command_stops_the_run(self):
        def fail(argv, **kw):
            raise subprocess.CalledProcessError(1, argv)

        with self.assertRaises(subprocess.CalledProcessError):
            execute([Step("a", ["open", "-a", "Nope"])], run=fail, sleep=lambda s: None)


if __name__ == "__main__":
    unittest.main()
