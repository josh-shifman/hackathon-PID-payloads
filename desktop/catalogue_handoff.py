"""Handle catalogue saves from the configured website over loopback."""

from concurrent.futures import Future
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from queue import Empty, Full, Queue
import re
from threading import Thread
from urllib.parse import urlsplit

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
            def allowed(handler):
                return (
                    handler.path == "/add-part"
                    and handler.headers.get("Host") == f"127.0.0.1:{handler.server.server_port}"
                    and same_catalogue(handler.headers.get("Origin", ""), catalogue_url)
                )

            def do_OPTIONS(handler):
                if handler.allowed():
                    handler.reply(204)
                else:
                    handler.reply(403, "Open the same catalogue in Actuate and try again.")

            def do_POST(handler):
                if not handler.allowed():
                    handler.reply(403, "Open the same catalogue in Actuate and try again.")
                    return
                try:
                    length = int(handler.headers.get("Content-Length", "0"))
                    if not 0 < length <= 512 or handler.headers.get_content_type() != "application/json":
                        raise ValueError
                    payload = json.loads(handler.rfile.read(length))
                    part = payload.get("part") if isinstance(payload, dict) else None
                    if not isinstance(part, str) or len(part) > 64 or not PART_ID.fullmatch(part):
                        raise ValueError
                except (UnicodeError, ValueError):
                    handler.reply(400, "Invalid catalogue part.")
                    return
                result = Future()
                try:
                    self.requests.put_nowait((part, result))
                except Full:
                    handler.reply(429, "Actuate is busy. Try again.")
                    return
                try:
                    status, message = result.result(timeout=30)
                except TimeoutError:
                    result.cancel()
                    handler.reply(504, "Actuate took too long to respond. Check the desktop and try again.")
                    return
                handler.reply(status, message)

            def reply(handler, status, message=""):
                content = b"" if status == 204 else json.dumps({"message": message}).encode()
                handler.send_response(status)
                if handler.allowed():
                    handler.send_header("Access-Control-Allow-Origin", handler.headers["Origin"])
                    handler.send_header("Vary", "Origin")
                    handler.send_header("Access-Control-Allow-Methods", "POST")
                    handler.send_header("Access-Control-Allow-Headers", "Content-Type")
                    if handler.headers.get("Access-Control-Request-Private-Network") == "true":
                        handler.send_header("Access-Control-Allow-Private-Network", "true")
                handler.send_header("Content-Type", "application/json")
                handler.send_header("Content-Length", str(len(content)))
                handler.send_header("Cache-Control", "no-store")
                handler.end_headers()
                if content:
                    handler.wfile.write(content)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        while True:
            try:
                _, reply = self.requests.get_nowait()
            except Empty:
                break
            if reply.set_running_or_notify_cancel():
                reply.set_result((503, "Actuate closed before saving the part."))
        self.server.server_close()
        self.thread.join()
