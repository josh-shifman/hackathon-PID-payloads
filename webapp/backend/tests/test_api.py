NEW_PART = {
    "id": "tcrt5000",
    "kind": "sensor",
    "name": "TCRT5000",
    "subtitle": "IR line sensor",
    "specs": {"Range": "0.2–15 mm"},
    "vendors": [{"name": "Example shop", "url": "https://example.com/tcrt5000", "price": 2.5, "currency": "AUD"}],
}


def test_health_reports_mujoco(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok" and body["mujoco_version"]


def test_catalogue_is_seeded_from_desktop_catalog(client):
    ids = {p["id"] for p in client.get("/api/parts").json()}
    assert {"uno-r3", "hc-sr04"} <= ids


def test_filter_and_search(client):
    assert [p["id"] for p in client.get("/api/parts", params={"kind": "board"}).json()] == ["uno-r3"]
    assert [p["id"] for p in client.get("/api/parts", params={"q": "ultrasonic"}).json()] == ["hc-sr04"]


def test_model_file_download(client):
    part = client.get("/api/parts/hc-sr04").json()
    res = client.get(part["model_url"])
    assert res.status_code == 200
    assert "rangefinder" in res.text
    assert 'filename="rangefinder.xml"' in res.headers["content-disposition"]


def test_upload_waits_for_review_then_appears(client):
    created = client.post("/api/parts", json=NEW_PART)
    assert created.status_code == 201 and created.json()["approved"] is False
    assert "tcrt5000" not in {p["id"] for p in client.get("/api/parts").json()}
    assert "tcrt5000" in {p["id"] for p in client.get("/api/review").json()}

    client.post("/api/parts/tcrt5000/approve")
    listed = {p["id"]: p for p in client.get("/api/parts").json()}
    assert listed["tcrt5000"]["vendors"][0]["price"] == 2.5

    assert client.post("/api/parts", json=NEW_PART).status_code == 409


def test_rejects_bad_id_and_bad_vendor_link(client):
    assert client.post("/api/parts", json={**NEW_PART, "id": "Bad Id"}).status_code == 422
    bad_vendor = {**NEW_PART, "id": "other", "vendors": [{"name": "x", "url": "not a link"}]}
    assert client.post("/api/parts", json=bad_vendor).status_code == 422


def test_unknown_part_is_404(client):
    assert client.get("/api/parts/nope").status_code == 404
