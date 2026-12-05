"""Receive browser catalogue requests on loopback. The desktop confirms all imports."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Full, Queue
import re
from threading import Thread
from urllib.parse import parse_qs, urlsplit

HANDOFF_PORT = 8769
PART_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def same_catalogue(requested, configured):
    try:
        left, right = (urlsplit(url.rstrip("/")) for url in (requested, configured))
        if left.scheme not in {"http", "https"} or left.username or left.password:
            return False
        if not left.hostname or left.query or left.fragment or left.path != right.path:
            return False

        def origin(url):
            host = "localhost" if url.hostname in LOOPBACK_HOSTS else url.hostname
            return url.scheme, host, url.port or (443 if url.scheme == "https" else 80)

        return origin(left) == origin(right)
    except ValueError:
        return False


class CatalogueHandoff:
    def __init__(self, catalogue_url, port=HANDOFF_PORT):
        self.requests = Queue(maxsize=12)

        class Handler(BaseHTTPRequestHandler):
            def do_GET(handler):
                expected_host = f"127.0.0.1:{handler.server.server_port}"
                if handler.headers.get("Host") != expected_host:
                    handler.reply(400, "Use the local Actuate link from the catalogue.")
                    return
                path = urlsplit(handler.path)
                if path.path != "/add-part":
                    handler.reply(404, "Open a catalogue part and select Add to Actuate.")
                    return
                fields = parse_qs(path.query)
                part = fields.get("part", [""])[0]
                source = fields.get("catalogue", [""])[0]
                if len(part) > 64 or not PART_ID.fullmatch(part) or not same_catalogue(
                    source, catalogue_url,
                ):
                    handler.reply(
                        400, "This part link is invalid or comes from a different catalogue. "
                        "Open the same catalogue in Actuate and try again."
                    )
                    return
                try:
                    self.requests.put_nowait(part)
                except Full:
                    handler.reply(429, "Respond to the pending imports in Actuate and try again.")
                    return
                handler.reply(
                    202, "Switch to Actuate. Open the destination project, then confirm the import there."
                )

            def reply(handler, status, message):
                content = (
                    "<!doctype html><meta charset=utf-8><title>Add to Actuate</title>"
                    '<body style="font:18px system-ui;margin:4rem;background:#f5f7f2;color:#182e26">'
                    "<h1>Add to Actuate</h1><p>" + message + "</p></body>"
                ).encode("utf-8")
                handler.send_response(status)
                handler.send_header("Content-Type", "text/html; charset=utf-8")
                handler.send_header("Content-Length", str(len(content)))
                handler.send_header("Cache-Control", "no-store")
                handler.send_header("Referrer-Policy", "no-referrer")
                handler.end_headers()
                handler.wfile.write(content)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
