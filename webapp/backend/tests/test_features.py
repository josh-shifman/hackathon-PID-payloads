"""Uploads with files, the MuJoCo check, review, profiles, bundles, the 3D inspector and prices."""

import json
from pathlib import Path

import pytest

from app.images import find_price

EXAMPLES = Path(__file__).resolve().parents[2] / "frontend" / "examples"
EXAMPLE = json.loads((EXAMPLES / "gp2y0a21.json").read_text())


def upload_example(client, part_id):
    created = client.post("/api/parts", json={**EXAMPLE, "id": part_id})
    assert created.status_code == 201, created.text
    files = {
        "picture": ("gp2y0a21.png", (EXAMPLES / "gp2y0a21.png").read_bytes(), "image/png"),
        "model": ("gp2y0a21.xml", (EXAMPLES / "gp2y0a21.xml").read_bytes(), "application/xml"),
        "step": ("gp2y0a21.step", (EXAMPLES / "gp2y0a21.step").read_bytes(), "application/step"),
    }
    return client.post(f"/api/parts/{part_id}/files", files=files)


def test_example_upload_with_all_files_then_approve(client):
    res = upload_example(client, "example-ir")
    assert res.status_code == 200, res.text
    part = res.json()
    assert part["approved"] is False
    assert part["model_check"]["ok"] and part["model_check"]["sensors"] == [{"name": "distance", "type": "rangefinder"}]
    assert part["images"][0].startswith("/media/") and part["step_url"] == "/api/parts/example-ir/step"
    assert client.get(part["step_url"]).content.startswith(b"ISO-10303-21")
    assert "example-ir" in {p["id"] for p in client.get("/api/review").json()}

    assert client.post("/api/parts/example-ir/approve").status_code == 200
    assert "example-ir" in {p["id"] for p in client.get("/api/parts").json()}


def test_broken_model_blocks_approval(client):
    client.post("/api/parts", json={**EXAMPLE, "id": "broken-model"})
    bad = b"<mujoco><worldbody><body><geom type='box' size='0'/></body></worldbody></mujoco>"
    part = client.post("/api/parts/broken-model/files", files={"model": ("bad.xml", bad, "application/xml")}).json()
    assert part["model_check"]["ok"] is False and "MuJoCo couldn't load it" in part["model_check"]["message"]
    res = client.post("/api/parts/broken-model/approve")
    assert res.status_code == 409 and "Can't approve" in res.json()["detail"]


def test_model_with_a_floor_cannot_be_mounted(client):
    floor = b"<mujoco><worldbody><geom type='plane' size='1 1 0.1'/><body><geom type='box' size='.01 .01 .01'/></body></worldbody></mujoco>"
    client.post("/api/parts", json={**EXAMPLE, "id": "has-floor"})
    part = client.post("/api/parts/has-floor/files", files={"model": ("f.xml", floor, "application/xml")}).json()
    assert part["model_check"]["ok"] is False


def test_bad_files_are_rejected(client):
    client.post("/api/parts", json={**EXAMPLE, "id": "bad-files"})
    assert client.post("/api/parts/bad-files/files", files={"step": ("x.step", b"hello", "text/plain")}).status_code == 422
    assert client.post("/api/parts/bad-files/files", files={"model": ("x.txt", b"<mujoco/>", "text/plain")}).status_code == 422
    assert client.post("/api/parts/bad-files/files", files={"picture": ("x.png", b"not an image", "image/png")}).status_code == 422


def test_reject_removes_the_part(client):
    upload_example(client, "to-reject")
    assert client.delete("/api/parts/to-reject").status_code == 204
    assert client.get("/api/parts/to-reject").status_code == 404


def test_reviewer_key(client, monkeypatch):
    upload_example(client, "needs-key")
    monkeypatch.setenv("CATALOGUE_REVIEWER_KEY", "secret")
    assert client.get("/api/health").json()["reviewer_key_required"] is True
    assert client.post("/api/parts/needs-key/approve").status_code == 403
    assert client.post("/api/parts/needs-key/approve", headers={"X-Reviewer-Key": "secret"}).status_code == 200
    # Published parts can only be changed by reviewers.
    files = {"picture": ("p.png", (EXAMPLES / "gp2y0a21.png").read_bytes(), "image/png")}
    assert client.post("/api/parts/needs-key/files", files=files).status_code == 403


def test_existing_parts_pass_the_check(client):
    for part_id, kind in [("hc-sr04", "fragment"), ("uno-r3", "board-profile"), ("tt-motor", "mjcf")]:
        check = client.get(f"/api/parts/{part_id}/check").json()
        assert check["ok"] and check["kind"] == kind


def test_profiles_default_save_and_bundle(client):
    profiles = client.get("/api/parts/hc-sr04/profiles").json()
    default = profiles[0]
    assert default["id"] is None and default["params"]["range_max_m"] == 4.0
    assert default["sliders"]["noise_std"]["label"] == "Noise (standard deviation)"

    tuned = {**default["params"], "noise_std": 0.01, "latency_ms": 25}
    saved = client.post("/api/parts/hc-sr04/profiles", json={"name": "Noisy bench", "author": "Tester", "params": tuned})
    assert saved.status_code == 201
    assert client.get("/api/parts/hc-sr04/profiles").json()[-1]["name"] == "Noisy bench"

    bundle = client.get("/api/parts/hc-sr04/bundle").json()
    assert bundle["format"] == "pid-part/1" and "rangefinder" in bundle["model_content"]
    assert bundle["profile"]["name"] == "Noisy bench" and bundle["profile"]["params"]["noise_std"] == 0.01


def test_bad_profiles_are_rejected(client):
    assert client.post("/api/parts/hc-sr04/profiles", json={"name": "x", "author": "y", "params": {}}).status_code == 422
    assert client.post("/api/parts/hc-sr04/profiles", json={"name": "", "author": "y", "params": {"a": 1}}).status_code == 422


def test_inspect_part_shows_where_readings_come_from(client):
    scene = client.get("/api/parts/hc-sr04/inspect").json()
    sensor = scene["sensors"][0]
    assert sensor["type"] == "rangefinder" and sensor["dir"] == [1.0, 0.0, 0.0]
    assert 0.4 < sensor["reading"][0] < 0.6  # the test wall
    assert sensor["cone_deg"] == 15 and sensor["range_max_m"] == 4.0

    motor = client.get("/api/parts/tt-motor/inspect").json()
    assert [j["name"] for j in motor["joints"]] == ["part/axle"]
    assert [a["joint"] for a in motor["actuators"]] == ["part/axle"]


def test_robot_car_assembled_from_catalogue_parts(client):
    scene = client.get("/api/assemblies/robot-car/inspect").json()
    assert {s["name"] for s in scene["sensors"]} == {"ir_left/floor_distance", "ir_right/floor_distance", "hc_sr04/library_range"}
    assert {j["name"] for j in scene["joints"]} == {"left_motor/axle", "right_motor/axle"}
    turned = client.get("/api/assemblies/robot-car/inspect", params={"qpos": json.dumps({"left_motor/axle": 1.0})}).json()
    assert next(j for j in turned["joints"] if j["name"] == "left_motor/axle")["value"] == 1.0
    assert client.get("/api/assemblies/robot-car/inspect", params={"qpos": "not json"}).status_code == 422


@pytest.mark.parametrize("page, expected", [
    ('<meta property="product:price:amount" content="5.25"><meta property="product:price:currency" content="USD">', (5.25, "USD")),
    ('<script type="application/ld+json">{"offers": {"price": "14.95", "priceCurrency": "USD"}}</script>', (14.95, "USD")),
    ("<html>no price here</html>", (None, None)),
])
def test_reads_prices_from_product_pages(page, expected):
    assert find_price(page) == expected


def test_price_ranges_per_currency(client):
    vendors = [
        {"name": "A", "url": "https://a.example/1", "price": 3, "currency": "AUD"},
        {"name": "B", "url": "https://b.example/1", "price": 9, "currency": "AUD"},
        {"name": "C", "url": "https://c.example/1", "price": 5.5, "currency": "USD", "price_source": "shop"},
    ]
    client.post("/api/parts", json={**EXAMPLE, "id": "two-currencies", "vendors": vendors})
    part = client.get("/api/parts/two-currencies").json()
    assert (part["price_min"], part["price_max"], part["currency"]) == (3, 9, "AUD")
    assert part["price_ranges"][1] == {"currency": "USD", "min": 5.5, "max": 5.5}
    assert part["vendors"][2]["price_source"] == "shop"
