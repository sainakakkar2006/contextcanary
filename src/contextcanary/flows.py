"""Read a run's recorded traffic and look for its canaries.

flows.jsonl is written by mitm_recorder.py. Each line is one request, response
or WebSocket message. A canary can hide in three parts of it, so all three are
searched: the URL (query strings carry data too), the headers, and the body.
"""

import base64
import json
from dataclasses import dataclass
from pathlib import Path

from contextcanary.matcher import Match, Matcher

FLOWS_FILE = "flows.jsonl"


@dataclass(frozen=True, order=True)
class Finding:
    n: int  # position in flows.jsonl, starting at 1
    kind: str  # request, response or websocket
    direction: str  # out (sent by the app) or in (sent to the app)
    host: str
    part: str  # url, headers or body
    match: Match


def read_flows(run_dir):
    """Return (records, bad_lines) from <run_dir>/flows.jsonl."""
    path = Path(run_dir) / FLOWS_FILE
    records, bad_lines = [], 0
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                bad_lines += 1  # a line cut off when mitmproxy was stopped
    return records, bad_lines


def check_records(records, canaries):
    """Return every Finding of a canary in these flow records."""
    matcher = Matcher(canaries)
    findings = []
    for index, record in enumerate(records, start=1):
        n = record.get("n", index)
        parts = {
            "headers": ("\n".join(f"{k}: {v}" for k, v in record.get("headers", [])).encode(), None),
            "body": (base64.b64decode(record.get("body_b64", "")), record.get("content_encoding") or None),
        }
        if record.get("kind") == "request":
            # Responses and WebSocket messages carry the URL of the request
            # that opened them, so searching it again would count one leak twice.
            parts["url"] = (record.get("url", "").encode(), None)
        for part, (data, encoding) in parts.items():
            for match in matcher.find(data, encoding):
                findings.append(
                    Finding(
                        n=n,
                        kind=record.get("kind", "?"),
                        direction=record.get("direction", "?"),
                        host=record.get("host", "?"),
                        part=part,
                        match=match,
                    )
                )
    return sorted(findings)


def hosts_by_place(findings):
    """Return {place: sorted hosts} for canaries the app sent out."""
    result = {}
    for finding in findings:
        if finding.direction == "out":
            result.setdefault(finding.match.place, set()).add(finding.host)
    return {place: sorted(hosts) for place, hosts in result.items()}
