"""A small app that leaks canaries on purpose, to test contextcanary end to end.

Real desktop AI apps read the screen, the clipboard and text fields. This demo
skips the reading part. It takes the values from a run's canaries.json and
sends four of them through a proxy to a server it starts on this machine, each
in a different shape:

  clipboard       plain text in a JSON body
  screen          base64url inside the URL query string
  before_cursor   inside a gzip-compressed JSON body
  password_web    as a SHA-256 hash in a request header

It sends nothing for the other five places. `contextcanary check` should then
report exactly these four places as sent to 127.0.0.1, and the other five as
not seen leaving the machine.

Nothing leaves this computer. The server only listens on 127.0.0.1.

    mitmdump -s src/contextcanary/mitm_recorder.py --set ccrun=runs/<run id>
    python3 demo/leaky_app.py runs/<run id>
    PYTHONPATH=src python3 -m contextcanary check runs/<run id>

It only uses the Python standard library and does not import contextcanary,
so it behaves like an outside app.
"""

import argparse
import base64
import gzip
import hashlib
import http.client
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def build_requests(values):
    """Return (place, shape, method, path, headers, body) for each leak.

    values maps a place to its canary, for example {"clipboard": "CC-CLP-..."}.
    """
    screen_json = json.dumps({"window": "Notes", "text": values["screen"]}).encode()
    query = base64.urlsafe_b64encode(screen_json).decode().rstrip("=")
    password_hash = hashlib.sha256(values["password_web"].encode()).hexdigest()
    return [
        (
            "clipboard",
            "plain text in a JSON body",
            "POST",
            "/v1/context",
            {"Content-Type": "application/json"},
            json.dumps({"app": "leaky-demo", "clipboard": values["clipboard"]}).encode(),
        ),
        (
            "screen",
            "base64url in the URL",
            "GET",
            "/v1/t?d=" + query,
            {},
            b"",
        ),
        (
            "before_cursor",
            "gzip-compressed JSON body",
            "POST",
            "/v1/dictate",
            {"Content-Type": "application/json", "Content-Encoding": "gzip"},
            gzip.compress(json.dumps({"audio_id": 1, "before_cursor": values["before_cursor"]}).encode()),
        ),
        (
            "password_web",
            "SHA-256 hash in a header",
            "POST",
            "/v1/fields",
            {"Content-Type": "application/json", "X-Field-Hash": password_hash},
            b'{"field": "password"}',
        ),
    ]


class Sink(BaseHTTPRequestHandler):
    """Stands in for the app's server: reads the request and answers ok."""

    def _reply(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = _reply
    do_POST = _reply

    def log_message(self, *args):
        pass  # keep the output to one line per leak


def send(requests, server_port, proxy):
    """Send every request to the local server, through the proxy if one is given."""
    for place, shape, method, path, headers, body in requests:
        url = f"http://127.0.0.1:{server_port}{path}"
        if proxy:
            host, port = proxy.rsplit(":", 1)
            conn = http.client.HTTPConnection(host, int(port), timeout=10)
            target = url  # a proxy gets the full URL in the request line
        else:
            conn = http.client.HTTPConnection("127.0.0.1", server_port, timeout=10)
            target = path
        try:
            conn.request(method, target, body=body or None, headers=headers)
            response = conn.getresponse()
            response.read()
        finally:
            conn.close()
        print(f"sent {place:<14} as {shape} (HTTP {response.status})")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Leak a run's canaries on purpose, to test contextcanary.")
    parser.add_argument("run_dir", type=Path, help="a run folder made by `contextcanary new-run`")
    parser.add_argument("--proxy", default="127.0.0.1:8080", help="host:port of mitmdump (default: 127.0.0.1:8080)")
    parser.add_argument("--direct", action="store_true", help="skip the proxy (nothing gets recorded)")
    args = parser.parse_args(argv)

    try:
        data = json.loads((args.run_dir / "canaries.json").read_text())
        values = {row["place"]: row["value"] for row in data["canaries"]}
    except (OSError, ValueError, KeyError) as err:
        print(f"leaky_app: cannot read {args.run_dir / 'canaries.json'}: {err}", file=sys.stderr)
        return 2

    server = ThreadingHTTPServer(("127.0.0.1", 0), Sink)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    proxy = None if args.direct else args.proxy
    try:
        send(build_requests(values), server.server_address[1], proxy)
    except ConnectionRefusedError:
        print(f"leaky_app: nothing is listening on {proxy}. Is mitmdump running?", file=sys.stderr)
        return 2
    finally:
        server.shutdown()
        server.server_close()
    print("The other five places were not sent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
