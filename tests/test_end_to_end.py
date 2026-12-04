"""End-to-end test: leaky demo app, then real mitmdump with the recorder, then check.

This is the whole pipeline with real network traffic on 127.0.0.1. It needs
mitmproxy (mitmdump on PATH) and is skipped without it. CI installs mitmproxy
on the Python versions it supports.
"""

import io
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from contextcanary.cli import main
from contextcanary.runs import create_run, load_run

ROOT = Path(__file__).resolve().parent.parent
RECORDER = ROOT / "src" / "contextcanary" / "mitm_recorder.py"
DEMO = ROOT / "demo" / "leaky_app.py"
MITMDUMP = shutil.which("mitmdump")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for_port(port, process, log_path, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise AssertionError("mitmdump exited early:\n" + log_path.read_text())
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            return
        except OSError:
            time.sleep(0.2)
    raise AssertionError(f"mitmdump did not open port {port} in {timeout}s")


@unittest.skipUnless(MITMDUMP, "mitmdump is not installed")
class EndToEndTests(unittest.TestCase):
    def test_check_finds_every_leak_of_the_demo_app(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            run_dir = create_run(tmp / "runs")
            values = {row["place"]: row["value"] for row in load_run(run_dir)["canaries"]}
            port = free_port()
            log_path = tmp / "mitmdump.log"

            with open(log_path, "w") as log:
                mitm = subprocess.Popen(
                    [
                        MITMDUMP,
                        "--listen-host", "127.0.0.1",
                        "--listen-port", str(port),
                        "--set", f"confdir={tmp / 'mitmproxy'}",  # keep its certificate out of ~/.mitmproxy
                        "-s", str(RECORDER),
                        "--set", f"ccrun={run_dir}",
                    ],
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
                try:
                    wait_for_port(port, mitm, log_path)
                    app = subprocess.run(
                        [sys.executable, str(DEMO), str(run_dir), "--proxy", f"127.0.0.1:{port}"],
                        capture_output=True,
                        text=True,
                        timeout=60,
                    )
                    self.assertEqual(app.returncode, 0, app.stdout + app.stderr)
                finally:
                    mitm.send_signal(signal.SIGINT)
                    try:
                        mitm.wait(timeout=20)
                    except subprocess.TimeoutExpired:
                        mitm.kill()
                        mitm.wait()

            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                code = main(["check", str(run_dir)])
            out = out.getvalue()

            self.assertEqual(code, 1, out)
            self.assertIn(f"request to 127.0.0.1: clipboard {values['clipboard']} in body as plain (raw)", out)
            self.assertRegex(out, rf"request to 127\.0\.0\.1: screen {values['screen']} in url as base64(url)? \(raw\)")
            self.assertIn(f"request to 127.0.0.1: before_cursor {values['before_cursor']} in body as plain (gzip)", out)
            self.assertIn(f"request to 127.0.0.1: password_web {values['password_web']} in headers as sha256 (raw)", out)
            self.assertIn("4 canary matches", out)
            for place in ("screen", "before_cursor", "clipboard", "password_web"):
                self.assertRegex(out, rf"\n{place}\s+sent to 127\.0\.0\.1\n")
            for place in ("after_cursor", "background_window", "code_file_name", "password_native", "password_custom"):
                self.assertRegex(out, rf"\n{place}\s+not seen leaving the machine\n")


if __name__ == "__main__":
    unittest.main()
