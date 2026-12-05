"""The desktop catalogue talks to the website's API. Tested against a tiny fake server."""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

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
