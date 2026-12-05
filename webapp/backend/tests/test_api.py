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
    assert sum(1 for v in parts["tt-motor"]["vendors"] if v["price"]) == 3


def test_filter_and_search(client):
    boards = {p["id"] for p in client.get("/api/parts", params={"kind": "board"}).json()}
    assert boards == {"uno-r3", "esp32-devkit"}
    assert [p["id"] for p in client.get("/api/parts", params={"q": "ultrasonic"}).json()] == ["hc-sr04"]


def test_website_is_served(client):
    res = client.get("/")
    assert res.status_code == 200 and "PID Payloads" in res.text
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


def test_price_range_and_images(client):
    motor = client.get("/api/parts/tt-motor").json()
    assert (motor["price_min"], motor["price_max"], motor["currency"]) == (1.80, 9.99, "AUD")
    assert motor["images"] == ["/img/motor.png"]
    assert client.get(motor["images"][0]).status_code == 200
    uno = client.get("/api/parts/uno-r3").json()
    assert uno["price_min"] is None and uno["price_max"] is None


def test_ratings_and_comments(client):
    before = client.get("/api/parts/l298n").json()
    assert before["rating"] is None and before["review_count"] == 0

    for rating in (5, 2):
        res = client.post("/api/parts/l298n/reviews", json={"author": "Tester", "rating": rating, "comment": "ok"})
        assert res.status_code == 201

    after = client.get("/api/parts/l298n").json()
    assert after["rating"] == 3.5 and after["review_count"] == 2
    assert [r["rating"] for r in client.get("/api/parts/l298n/reviews").json()] == [2, 5]


def test_bad_reviews_are_rejected(client):
    assert client.post("/api/parts/l298n/reviews", json={"author": "x", "rating": 6}).status_code == 422
    assert client.post("/api/parts/l298n/reviews", json={"author": "  ", "rating": 3}).status_code == 422
    assert client.post("/api/parts/nope/reviews", json={"author": "x", "rating": 3}).status_code == 404


def test_old_database_gets_new_columns(tmp_path):
    """A database made before images/reviews existed still works after an upgrade."""
    import sqlite3

    from sqlalchemy import create_engine, inspect

    import app.db as db

    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE part (id VARCHAR PRIMARY KEY, kind VARCHAR, name VARCHAR, vendors JSON)")
    original = db.engine
    db.engine = create_engine(f"sqlite:///{path}")
    try:
        db.SQLModel.metadata.create_all(db.engine)
        db.add_missing_columns()
        columns = {c["name"] for c in inspect(db.engine).get_columns("part")}
        assert {"images", "approved", "model_content"} <= columns
    finally:
        db.engine = original
