import base64
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

from contextcanary.flows import FLOWS_FILE, check_records, hosts_by_place, read_flows

CLIPBOARD = "CC-CLP-HM1E9RA5F2KH"
SCREEN = "CC-SCR-9VR1BREAJGHQ"
CANARIES = [
    {"place": "clipboard", "value": CLIPBOARD},
    {"place": "screen", "value": SCREEN},
]


def record(body=b"", url="https://api.example.com/v1", headers=None, encoding="", direction="out", host="api.example.com"):
    return {
        "kind": "request" if direction == "out" else "response",
        "direction": direction,
        "host": host,
        "url": url,
        "headers": headers or [],
        "content_encoding": encoding,
        "body_b64": base64.b64encode(body).decode(),
    }


class CheckRecordsTests(unittest.TestCase):
    def test_canary_in_gzip_body(self):
        body = gzip.compress(json.dumps({"context": CLIPBOARD}).encode())
        [finding] = check_records([record(body, encoding="gzip")], CANARIES)
        self.assertEqual((finding.part, finding.match.place, finding.match.layer), ("body", "clipboard", "gzip"))

    def test_canary_in_url_query(self):
        url = "https://telemetry.example.net/e?ctx=" + quote(SCREEN)
        [finding] = check_records([record(url=url, host="telemetry.example.net")], CANARIES)
        self.assertEqual((finding.part, finding.match.place), ("url", "screen"))

    def test_url_is_only_searched_on_the_request(self):
        url = "https://api.example.com/t?ctx=" + SCREEN
        request = record(url=url)
        response = record(url=url, direction="in")
        findings = check_records([request, response], CANARIES)
        self.assertEqual([(f.kind, f.part) for f in findings], [("request", "url")])

    def test_canary_in_header(self):
        headers = [["x-context", base64.b64encode(f"clip={CLIPBOARD}".encode()).decode()]]
        [finding] = check_records([record(headers=headers)], CANARIES)
        self.assertEqual((finding.part, finding.match.form), ("headers", "base64"))

    def test_clean_traffic(self):
        self.assertEqual(check_records([record(b'{"text": "hello"}')], CANARIES), [])

    def test_findings_keep_flow_number(self):
        records = [record(b"nothing"), record(CLIPBOARD.encode())]
        [finding] = check_records(records, CANARIES)
        self.assertEqual(finding.n, 2)


class HostsByPlaceTests(unittest.TestCase):
    def test_only_outgoing_traffic_counts(self):
        records = [
            record(CLIPBOARD.encode(), host="api.example.com"),
            record(CLIPBOARD.encode(), host="cdn.example.org"),
            record(SCREEN.encode(), direction="in", host="api.example.com"),
        ]
        self.assertEqual(
            hosts_by_place(check_records(records, CANARIES)),
            {"clipboard": ["api.example.com", "cdn.example.org"]},
        )


class ReadFlowsTests(unittest.TestCase):
    def test_skips_a_cut_off_last_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = json.dumps(record(b"x"))
            Path(tmp, FLOWS_FILE).write_text(good + "\n" + good[:20])
            records, bad_lines = read_flows(tmp)
            self.assertEqual((len(records), bad_lines), (1, 1))


if __name__ == "__main__":
    unittest.main()
