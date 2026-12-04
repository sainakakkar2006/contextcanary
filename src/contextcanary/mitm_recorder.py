"""mitmproxy addon that saves an app's traffic into a run folder.

Start it with mitmdump and point it at a run made by `contextcanary new-run`:

    mitmdump -s src/contextcanary/mitm_recorder.py --set ccrun=runs/<run id>

Every HTTP request, HTTP response and WebSocket message becomes one line of
<run folder>/flows.jsonl. Bodies are saved exactly as they went over the wire
(still compressed) and base64-encoded so binary data fits in JSON. The
`contextcanary check` command reads this file later.

This file uses only the Python standard library, so it also works with the
Homebrew build of mitmproxy, which runs its own Python and cannot import the
rest of contextcanary. mitmproxy itself is only imported inside configure().

flows.jsonl holds real traffic, including cookies and login tokens. runs/ is
in .gitignore for that reason. Never commit or share a flows.jsonl file.
"""

import base64
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

FLOWS_FILE = "flows.jsonl"
MAX_BODY = 8 * 1024 * 1024  # bigger bodies are cut to 8 MiB and marked truncated

log = logging.getLogger(__name__)


def _header_pairs(headers):
    """Return headers as [[name, value], ...], keeping repeated headers."""
    if headers is None:
        return []
    try:
        items = headers.items(multi=True)  # mitmproxy Headers
    except TypeError:
        items = headers.items()  # a plain dict, used in tests
    return [[str(name), str(value)] for name, value in items]


def _body_fields(body):
    body = body or b""
    if isinstance(body, str):
        body = body.encode()
    return {
        "body_b64": base64.b64encode(body[:MAX_BODY]).decode(),
        "body_len": len(body),
        "truncated": len(body) > MAX_BODY,
    }


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Recorder:
    def __init__(self, run_dir=None):
        self.out = None
        self.count = 0
        if run_dir is not None:
            self.open(run_dir)

    # mitmproxy hooks for options

    def load(self, loader):
        loader.add_option(
            name="ccrun",
            typespec=str,
            default="",
            help="contextcanary run folder to save flows.jsonl in",
        )

    def configure(self, updated):
        if "ccrun" not in updated:
            return
        from mitmproxy import ctx

        if ctx.options.ccrun:
            self.open(ctx.options.ccrun)
        else:
            log.warning("contextcanary: set --set ccrun=<run folder>, nothing is being recorded")

    # recording

    def open(self, run_dir):
        run_dir = Path(run_dir)
        if not (run_dir / "canaries.json").is_file():
            raise ValueError(f"{run_dir} is not a contextcanary run folder (no canaries.json)")
        self.close()
        self.out = open(run_dir / FLOWS_FILE, "a", encoding="utf-8")
        log.info("contextcanary: recording to %s", run_dir / FLOWS_FILE)

    def close(self):
        if self.out is not None:
            self.out.close()
            self.out = None

    def write(self, record):
        if self.out is None:
            return
        self.count += 1
        record = {"n": self.count, "time": _now(), **record}
        self.out.write(json.dumps(record) + "\n")
        self.out.flush()  # so a crash or Ctrl-C does not lose the last flows

    def _http_fields(self, flow, message):
        return {
            "method": flow.request.method,
            "url": flow.request.pretty_url,
            "host": flow.request.host,
            "headers": _header_pairs(message.headers),
            "content_encoding": message.headers.get("content-encoding", "") if message.headers else "",
            **_body_fields(message.raw_content),
        }

    # mitmproxy hooks for traffic

    def request(self, flow):
        self.write({"kind": "request", "direction": "out", **self._http_fields(flow, flow.request)})

    def response(self, flow):
        fields = self._http_fields(flow, flow.response)
        self.write({"kind": "response", "direction": "in", "status": flow.response.status_code, **fields})

    def websocket_message(self, flow):
        message = flow.websocket.messages[-1]
        self.write(
            {
                "kind": "websocket",
                "direction": "out" if message.from_client else "in",
                "method": "",
                "url": flow.request.pretty_url,
                "host": flow.request.host,
                "headers": [],
                "content_encoding": "",
                **_body_fields(message.content),
            }
        )

    def done(self):
        self.close()


addons = [Recorder()]
