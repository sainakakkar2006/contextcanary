"""Tests for the mitmproxy addon, using small stand-ins for mitmproxy's flow objects."""

import base64
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from contextcanary import mitm_recorder
from contextcanary.mitm_recorder import FLOWS_FILE, Recorder
from contextcanary.runs import create_run


def fake_http_flow(body=b"", response_body=None, headers=None):
    request = SimpleNamespace(
        method="POST",
        pretty_url="https://api.example.com/v1/dictate?app=notes",
        host="api.example.com",
        headers=headers or {"content-type": "application/json"},
        raw_content=body,
    )
    response = None
    if response_body is not None:
        response = SimpleNamespace(status_code=200, headers={"content-encoding": "gzip"}, raw_content=response_body)
    return SimpleNamespace(request=request, response=response)


def fake_websocket_flow(content, from_client=True):
    flow = fake_http_flow()
    flow.websocket = SimpleNamespace(messages=[SimpleNamespace(content=content, from_client=from_client)])
    return flow


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = create_run(self.tmp.name)
        self.recorder = Recorder(self.run_dir)

    def tearDown(self):
        self.recorder.done()
        self.tmp.cleanup()

    def records(self):
        self.recorder.close()
        lines = (self.run_dir / FLOWS_FILE).read_text().splitlines()
        return [json.loads(line) for line in lines]

    def test_request_is_saved_with_url_headers_and_body(self):
        self.recorder.request(fake_http_flow(b'{"text": "hello"}', headers={"x-app": "notes"}))
        [record] = self.records()
        self.assertEqual(record["kind"], "request")
        self.assertEqual(record["direction"], "out")
        self.assertEqual(record["host"], "api.example.com")
        self.assertIn("app=notes", record["url"])
        self.assertEqual(record["headers"], [["x-app", "notes"]])
        self.assertEqual(base64.b64decode(record["body_b64"]), b'{"text": "hello"}')

    def test_response_keeps_compressed_body_and_encoding(self):
        compressed = gzip.compress(b"reply")
        self.recorder.response(fake_http_flow(response_body=compressed))
        [record] = self.records()
        self.assertEqual(record["kind"], "response")
        self.assertEqual(record["status"], 200)
        self.assertEqual(record["content_encoding"], "gzip")
        self.assertEqual(base64.b64decode(record["body_b64"]), compressed)

    def test_websocket_message_direction(self):
        self.recorder.websocket_message(fake_websocket_flow(b"sent", from_client=True))
        self.recorder.websocket_message(fake_websocket_flow("received", from_client=False))
        out, back = self.records()
        self.assertEqual((out["kind"], out["direction"]), ("websocket", "out"))
        self.assertEqual(back["direction"], "in")
        self.assertEqual(base64.b64decode(back["body_b64"]), b"received")

    def test_records_are_numbered_in_order(self):
        for _ in range(3):
            self.recorder.request(fake_http_flow(b"x"))
        self.assertEqual([r["n"] for r in self.records()], [1, 2, 3])

    def test_empty_or_missing_body(self):
        self.recorder.request(fake_http_flow(None))
        [record] = self.records()
        self.assertEqual((record["body_b64"], record["body_len"]), ("", 0))

    def test_big_body_is_cut_and_marked(self):
        original = mitm_recorder.MAX_BODY
        mitm_recorder.MAX_BODY = 10
        try:
            self.recorder.request(fake_http_flow(b"x" * 25))
        finally:
            mitm_recorder.MAX_BODY = original
        [record] = self.records()
        self.assertEqual(len(base64.b64decode(record["body_b64"])), 10)
        self.assertEqual(record["body_len"], 25)
        self.assertTrue(record["truncated"])


class OpenTests(unittest.TestCase):
    def test_refuses_a_folder_that_is_not_a_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                Recorder(Path(tmp))

    def test_without_a_run_nothing_is_written(self):
        recorder = Recorder()
        recorder.request(fake_http_flow(b"x"))  # must not raise
        self.assertEqual(recorder.count, 0)


if __name__ == "__main__":
    unittest.main()
