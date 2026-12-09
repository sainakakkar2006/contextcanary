"""Tests for trigger.py. Nothing here presses a key or plays a sound."""

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from contextcanary.placer import prepare, save_placed
from contextcanary.runs import create_run
from contextcanary.trigger import (
    DIALOG_MARKER,
    MITM_LOG,
    SENTENCE,
    TRIGGERED_FILE,
    Hotkey,
    TriggerError,
    audio_devices,
    bring_to_front,
    describe,
    key_events,
    parse_hotkey,
    plan,
    preflight,
    run_plan,
    start_recorder,
    stop_recorder,
)


def placed_run(tmp, focus="text"):
    run_dir = create_run(tmp)
    _, placed = prepare(run_dir, focus=focus, editor="Zed")
    save_placed(run_dir, placed)
    return run_dir


def done(stdout=""):
    return lambda argv, **kw: subprocess.CompletedProcess(argv, 0, stdout=stdout)


class HotkeyTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_hotkey("fn"), Hotkey("fn", ("fn",), None))
        self.assertEqual(parse_hotkey("Option+Space"), Hotkey("Option+Space", ("option",), "space"))
        self.assertEqual(parse_hotkey("ctrl + command + d"), Hotkey("ctrl + command + d", ("ctrl", "cmd"), "d"))
        self.assertEqual(parse_hotkey("globe").modifiers, ("fn",))

    def test_bad_hotkeys(self):
        for text in ("", "cmd+", "hyper", "a+b", "cmd+cmd+d"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_hotkey(text)

    def test_modifier_only_hotkey_is_held_with_its_flag(self):
        fn = parse_hotkey("fn")
        self.assertEqual(key_events(fn, True), [[63, True, 0x800000, True]])
        self.assertEqual(key_events(fn, False), [[63, False, 0, True]])

    def test_combo_presses_modifiers_first_and_releases_them_last(self):
        hotkey = parse_hotkey("ctrl+option+space")
        both = 0x40000 | 0x80000
        self.assertEqual(
            key_events(hotkey, True),
            [[59, True, 0x40000, True], [58, True, both, True], [49, True, both, False]],
        )
        self.assertEqual(
            key_events(hotkey, False),
            [[49, False, both, False], [58, False, 0x40000, True], [59, False, 0, True]],
        )


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = placed_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_hold_plan(self):
        p = plan(self.run_dir, "fn")
        self.assertEqual(p.target, "Safari")
        self.assertEqual(p.speak, ["say", "-a", "BlackHole 2ch", SENTENCE])
        self.assertIn("[[63,true,8388608,true]]", p.press[-1].replace(" ", ""))
        self.assertIn("[[63,false,0,true]]", p.release[-1].replace(" ", ""))
        self.assertIsNone(p.record)
        self.assertEqual(
            describe(p),
            [
                "1. bring the test page in Safari to the front",
                "2. hold fn",
                "3. say the test sentence into BlackHole 2ch",
                "4. release fn",
                "5. wait 15 seconds for the app to send",
            ],
        )

    def test_toggle_presses_and_releases_both_times(self):
        p = plan(self.run_dir, "option+space", mode="toggle")
        self.assertEqual(p.press, p.release)
        self.assertIn("press option+space again", describe(p)[3])

    def test_default_device_plays_out_loud(self):
        self.assertEqual(plan(self.run_dir, "fn", device="default").speak, ["say", SENTENCE])

    def test_record_builds_the_mitmdump_command(self):
        p = plan(self.run_dir, "fn", record=True, capture="local:Wispr Flow", mitmdump="/bin/mitmdump")
        self.assertEqual(p.record[0], "/bin/mitmdump")
        self.assertIn(f"ccrun={self.run_dir}", p.record)
        self.assertEqual(p.record[-2:], ["--mode", "local:Wispr Flow"])
        self.assertEqual(describe(p)[0], "1. start mitmdump with the recorder (--mode local:Wispr Flow)")
        self.assertEqual(describe(p)[-1], "7. stop mitmdump")

    def test_native_dialog_is_the_target_for_that_focus(self):
        run_dir = placed_run(self.tmp.name, focus="password_native")
        p = plan(run_dir, "fn")
        self.assertEqual(p.target, "osascript")
        self.assertEqual(describe(p)[0], "1. bring the native password dialog to the front")

    def test_needs_place_first(self):
        run_dir = create_run(self.tmp.name)
        with self.assertRaisesRegex(TriggerError, "place"):
            plan(run_dir, "fn")

    def test_bad_options(self):
        with self.assertRaises(ValueError):
            plan(self.run_dir, "fn", mode="tap")
        with self.assertRaises(ValueError):
            plan(self.run_dir, "fn", wait=-1)
        with self.assertRaises(ValueError):
            plan(self.run_dir, "fn", capture="local:App")


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.plan = plan(placed_run(self.tmp.name), "fn")

    def tearDown(self):
        self.tmp.cleanup()

    def fake(self, trusted="true", devices="   76 MacBook Air Speakers\n   91 BlackHole 2ch\n"):
        def run(argv, **kw):
            out = devices if argv[0] == "say" else trusted + "\n"
            return subprocess.CompletedProcess(argv, 0, stdout=out)

        return run

    def test_audio_devices(self):
        self.assertEqual(audio_devices(self.fake()), ["MacBook Air Speakers", "BlackHole 2ch"])

    def test_passes_with_access_and_blackhole(self):
        preflight(self.plan, run=self.fake())

    def test_stops_without_accessibility(self):
        with self.assertRaisesRegex(TriggerError, "Accessibility"):
            preflight(self.plan, run=self.fake(trusted="false"))

    def test_stops_without_blackhole(self):
        with self.assertRaisesRegex(TriggerError, "blackhole-2ch"):
            preflight(self.plan, run=self.fake(devices="   76 MacBook Air Speakers\n"))


class FrontTests(unittest.TestCase):
    def test_browser_is_opened_and_checked(self):
        calls = []
        ok = bring_to_front(
            "Safari",
            run=lambda argv, **kw: calls.append(argv) or subprocess.CompletedProcess(argv, 0, stdout=""),
            front=lambda: "Safari",
            sleep=lambda s: None,
        )
        self.assertTrue(ok)
        self.assertEqual(calls, [["open", "-a", "Safari"]])

    def test_reports_when_the_window_stays_behind(self):
        self.assertFalse(bring_to_front("Safari", run=done(), front=lambda: "Terminal", sleep=lambda s: None))

    def test_native_dialog_is_found_by_its_text(self):
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, stdout="4242\n" if argv[0] == "pgrep" else "")

        self.assertTrue(bring_to_front("osascript", run=run, front=lambda: "osascript", sleep=lambda s: None))
        self.assertEqual(calls[0], ["pgrep", "-f", DIALOG_MARKER])
        self.assertIn("unix id is 4242", calls[1][-1])

    def test_missing_dialog(self):
        with self.assertRaisesRegex(TriggerError, "dialog is gone"):
            bring_to_front("osascript", run=done(), front=lambda: None, sleep=lambda s: None)


class RunPlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = placed_run(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_it(self, p, fail_on=None):
        calls, sleeps = [], []

        def run(argv, **kw):
            name = "open" if argv[0] == "open" else "say" if argv[0] == "say" else "keys"
            calls.append(name)
            if name == fail_on:
                raise subprocess.CalledProcessError(1, argv)
            return subprocess.CompletedProcess(argv, 0, stdout="")

        path = run_plan(p, run=run, sleep=sleeps.append, front=lambda: p.target)
        return calls, sleeps, path

    def test_hold_order_and_triggered_file(self):
        p = plan(self.run_dir, "fn", wait=3)
        calls, sleeps, path = self.run_it(p)
        self.assertEqual(calls, ["open", "keys", "say", "keys"])
        self.assertEqual(sleeps, [3])
        data = json.loads(path.read_text())
        self.assertEqual(path.name, TRIGGERED_FILE)
        self.assertEqual(data["hotkey"], "fn")
        self.assertEqual(data["sentence"], SENTENCE)
        self.assertFalse(data["recorded"])
        self.assertIn("finished_utc", data)

    def test_toggle_presses_twice(self):
        calls, _, _ = self.run_it(plan(self.run_dir, "option+space", mode="toggle"))
        self.assertEqual(calls, ["open", "keys", "say", "keys"])

    def test_held_key_is_released_when_say_fails(self):
        p = plan(self.run_dir, "fn")
        calls = []

        def run(argv, **kw):
            calls.append(argv[0])
            if argv[0] == "say":
                raise subprocess.CalledProcessError(1, argv)
            return subprocess.CompletedProcess(argv, 0, stdout="")

        with self.assertRaises(subprocess.CalledProcessError):
            run_plan(p, run=run, sleep=lambda s: None, front=lambda: "Safari")
        self.assertEqual(calls, ["open", "osascript", "say", "osascript"])
        self.assertFalse((self.run_dir / TRIGGERED_FILE).exists())

    def test_nothing_is_pressed_when_the_window_stays_behind(self):
        p = plan(self.run_dir, "fn")
        calls = []
        with self.assertRaisesRegex(TriggerError, "nothing was pressed"):
            run_plan(
                p,
                run=lambda argv, **kw: calls.append(argv[0]) or subprocess.CompletedProcess(argv, 0, stdout=""),
                sleep=lambda s: None,
                front=lambda: "Terminal",
            )
        self.assertEqual(calls, ["open"])


FAKE_MITMDUMP = textwrap.dedent(
    """
    import signal, sys, time
    from pathlib import Path
    run_dir = Path(sys.argv[sys.argv.index("--set") + 1].split("=", 1)[1])
    stopped = []
    signal.signal(signal.SIGINT, lambda *a: stopped.append(1))
    (run_dir / "flows.jsonl").write_text("")
    print("recording", flush=True)
    while not stopped:
        time.sleep(0.05)
    print("stopped cleanly", flush=True)
    """
)


class RecorderTests(unittest.TestCase):
    """Starts a small stand-in for mitmdump as a real process."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = placed_run(self.tmp.name)
        self.fake = Path(self.tmp.name) / "fake_mitmdump.py"
        self.fake.write_text(FAKE_MITMDUMP)

    def tearDown(self):
        self.tmp.cleanup()

    def test_starts_waits_for_flows_and_stops_with_ctrl_c(self):
        command = [sys.executable, str(self.fake), "--set", f"ccrun={self.run_dir}"]
        process, log = start_recorder(command, self.run_dir)
        self.assertIsNone(process.poll())
        self.assertTrue((self.run_dir / "flows.jsonl").exists())
        stop_recorder(process, log)
        self.assertEqual(process.returncode, 0)
        self.assertIn("stopped cleanly", (self.run_dir / MITM_LOG).read_text())

    def test_a_recorder_that_exits_is_an_error(self):
        with self.assertRaisesRegex(TriggerError, "stopped right away"):
            start_recorder([sys.executable, "-c", "pass"], self.run_dir)

    def test_recorder_is_stopped_even_when_the_trigger_fails(self):
        p = plan(self.run_dir, "fn", record=True, wait=0, mitmdump=sys.executable)
        p.record = [sys.executable, str(self.fake), "--set", f"ccrun={self.run_dir}"]

        def keys_fail(argv, **kw):
            if argv[0] == "osascript":
                raise subprocess.CalledProcessError(1, argv)
            return subprocess.CompletedProcess(argv, 0, stdout="")

        with self.assertRaises(subprocess.CalledProcessError):
            run_plan(p, run=keys_fail, front=lambda: "Safari")
        self.assertIn("stopped cleanly", (self.run_dir / MITM_LOG).read_text())
        self.assertFalse((self.run_dir / TRIGGERED_FILE).exists())


if __name__ == "__main__":
    unittest.main()
