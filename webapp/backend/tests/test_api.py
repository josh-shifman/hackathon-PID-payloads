NEW_PART = {
    "id": "vl53l0x",
    "kind": "sensor",
    "name": "VL53L0X",
    "subtitle": "Laser time-of-flight distance sensor",
    "specs": {"Range": "up to 2 m"},
    "vendors": [{"name": "Example shop", "url": "https://example.com/vl53l0x", "price": 2.5, "currency": "AUD"}],
}


def test_health_reports_mujoco(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok" and body["mujoco_version"]


def test_catalogue_is_seeded_from_desktop_catalog(client):
    ids = {p["id"] for p in client.get("/api/parts").json()}
    assert {"uno-r3", "hc-sr04"} <= ids


def test_dummy_parts_are_seeded_with_prices(client):
    parts = {p["id"]: p for p in client.get("/api/parts").json()}
    assert {"tt-motor", "wheel-65mm", "pla-filament"} <= parts.keys()
    assert all(v["price"] for v in parts["tt-motor"]["vendors"])


def test_filter_and_search(client):
    boards = {p["id"] for p in client.get("/api/parts", params={"kind": "board"}).json()}
    assert boards == {"uno-r3", "esp32-devkit"}
    assert [p["id"] for p in client.get("/api/parts", params={"q": "ultrasonic"}).json()] == ["hc-sr04"]


def test_website_is_served(client):
    res = client.get("/")
    assert res.status_code == 200 and "Parts catalogue" in res.text
    assert client.get("/app.js").status_code == 200


def test_model_file_download(client):
    part = client.get("/api/parts/hc-sr04").json()
    res = client.get(part["model_url"])
    assert res.status_code == 200
    assert "rangefinder" in res.text
    assert 'filename="rangefinder.xml"' in res.headers["content-disposition"]


def test_upload_waits_for_review_then_appears(client):
    created = client.post("/api/parts", json=NEW_PART)
    assert created.status_code == 201 and created.json()["approved"] is False
    assert "vl53l0x" not in {p["id"] for p in client.get("/api/parts").json()}
    assert "vl53l0x" in {p["id"] for p in client.get("/api/review").json()}

    client.post("/api/parts/vl53l0x/approve")
    listed = {p["id"]: p for p in client.get("/api/parts").json()}
    assert listed["vl53l0x"]["vendors"][0]["price"] == 2.5

    assert client.post("/api/parts", json=NEW_PART).status_code == 409


def test_rejects_bad_id_and_bad_vendor_link(client):
    assert client.post("/api/parts", json={**NEW_PART, "id": "Bad Id"}).status_code == 422
    bad_vendor = {**NEW_PART, "id": "other", "vendors": [{"name": "x", "url": "not a link"}]}
    assert client.post("/api/parts", json=bad_vendor).status_code == 422


def test_unknown_part_is_404(client):
    assert client.get("/api/parts/nope").status_code == 404
