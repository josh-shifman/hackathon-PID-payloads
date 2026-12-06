"""The desktop catalogue talks to the website's API. Tested against a tiny fake server."""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from queue import Empty, Queue
from urllib.error import HTTPError
from concurrent.futures import Future, ThreadPoolExecutor
from urllib.request import Request, urlopen
from unittest.mock import Mock

from catalogue_handoff import CatalogueHandoff

from catalogue_window import CatalogueClient, CatalogueError, price_range, stars

PART = {
    "id": "hc-sr04", "kind": "sensor", "name": "HC-SR04", "subtitle": "Ultrasonic", "description": "",
    "images": ["/media/a.png"], "price_min": 1.5, "price_max": 4.0, "currency": "AUD",
    "rating": 4.5, "review_count": 2, "vendors": [], "specs": {}, "behavior": {}, "model_url": "/api/parts/hc-sr04/model",
}


class Fake(BaseHTTPRequestHandler):
    posted = []

    def log_message(self, *args):
        pass

    def _send(self, status, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        routes = {
            "/api/parts": [PART],
            "/api/parts/hc-sr04": PART,
            "/api/parts/hc-sr04/reviews": [],
            "/api/parts/hc-sr04/model": b"<mujoco/>",
            "/api/parts/hc-sr04/bundle": {"format": "pid-part/1", "model_file": "rangefinder.xml", "model_content": "<mujoco/>"},
        }
        body = routes.get(self.path.split("?")[0])
        self._send(200, body) if body is not None else self._send(404, {"detail": "No part called 'x'"})

    def do_POST(self):
        Fake.posted.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self._send(201, {"id": 1, **Fake.posted[-1], "created_at": "2026-12-05T00:00:00"})


class ClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.client = CatalogueClient(f"http://127.0.0.1:{cls.server.server_port}")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def test_reads_parts_reviews_and_models(self):
        self.assertEqual([p["id"] for p in self.client.parts()], ["hc-sr04"])
        self.assertEqual(self.client.reviews("hc-sr04"), [])
        self.assertEqual(self.client.model_file(PART), b"<mujoco/>")
        self.assertEqual(self.client.bundle("hc-sr04")["format"], "pid-part/1")

    def test_posts_review(self):
        self.client.add_review("hc-sr04", "Sam", 4, "Good")
        self.assertEqual(Fake.posted[-1], {"author": "Sam", "rating": 4, "comment": "Good"})

    def test_explains_errors(self):
        with self.assertRaisesRegex(CatalogueError, "No part called"):
            self.client.part("x")
        with self.assertRaisesRegex(CatalogueError, "uvicorn"):
            CatalogueClient("http://127.0.0.1:1").parts()

    def test_formatting(self):
        self.assertEqual(price_range(PART), "$1.50 – $4.00 AUD")
        self.assertEqual(price_range({"price_min": None}), "No price yet")
        self.assertEqual(stars(4.5, 2), "★★★★☆  4.5 (2)")
        self.assertEqual(stars(None, 0), "No reviews yet")


if __name__ == "__main__":
    unittest.main()


class BrowserHandoffTests(unittest.TestCase):
    def test_website_import_waits_off_thread_and_rejects_a_project_switch(self):
        from app import Shell

        shell = Shell.__new__(Shell)
        shell.root = Mock()
        original = Mock()
        original.project.name = "Original project"
        shell.library = original
        shell.catalogue_import = None
        shell.catalogue_handoff = Mock(requests=Queue())
        reply, download = Future(), Future()
        shell.catalogue_handoff.requests.put(("wheel-65mm", reply))
        shell.catalogue_client = Mock(base="http://localhost:8000")
        shell.catalogue_client.fetch_bundle.return_value = download

        shell.check_catalogue_handoff()
        shell.check_catalogue_handoff()
        self.assertFalse(reply.done())
        shell.root.after.assert_called_with(100, shell.check_catalogue_handoff)
        original.save_catalogue_part.assert_not_called()

        shell.library = Mock()
        download.set_result({"id": "wheel-65mm"})
        shell.check_catalogue_handoff()
        self.assertEqual(reply.result()[0], 409)
        original.save_catalogue_part.assert_not_called()
        shell.library.save_catalogue_part.assert_not_called()

    def test_fetch_bundle_does_not_wait_for_the_http_response(self):
        client = CatalogueClient()
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def slow_bundle(part_id):
            started.set()
            if not release.wait(timeout=3):
                raise TimeoutError("Test did not release the fetch")
            return {"id": part_id}

        client.bundle = slow_bundle
        result = client.fetch_bundle("wheel-65mm")
        self.assertTrue(started.wait(1))
        self.assertFalse(result.done())
        release.set()
        self.assertEqual(result.result(timeout=1), {"id": "wheel-65mm"})

    def test_only_matching_catalogue_requests_are_queued(self):
        handoff = CatalogueHandoff("http://localhost:8000", port=0)
        self.addCleanup(handoff.close)
        endpoint = f"http://127.0.0.1:{handoff.server.server_port}/add-part"

        def request(part, catalogue):
            return urlopen(Request(
                endpoint, data=json.dumps({"part": part}).encode(),
                headers={"Origin": catalogue, "Content-Type": "application/json"},
            ), timeout=3)

        for part, catalogue, expected in (
            ("wheel-65mm", "https://other.example", 403),
            ("wheel-65mm", "http://localhost:9999", 403),
            ("../wheel", "http://localhost:8000", 400),
        ):
            with self.assertRaises(HTTPError) as response:
                request(part, catalogue)
            self.assertEqual(response.exception.code, expected)
            response.exception.close()
        with self.assertRaises(Empty):
            handoff.requests.get_nowait()

        with urlopen(Request(
            endpoint, method="OPTIONS", headers={"Origin": "http://localhost:8000"},
        ), timeout=3) as response:
            self.assertEqual(response.status, 204)
            self.assertEqual(response.headers["Access-Control-Allow-Origin"], "http://localhost:8000")

        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(request, "wheel-65mm", "http://127.0.0.1:8000")
            part, result = handoff.requests.get(timeout=3)
            self.assertEqual(part, "wheel-65mm")
            self.assertFalse(pending.done())
            result.set_result((200, "Added to library · Demo"))
            with pending.result(timeout=3) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(json.load(response)["message"], "Added to library · Demo")
