import io

import pytest
from PIL import Image

from app import images
from app.images import ImageFetchError, check_public_url, find_image_url


def test_finds_og_image_in_either_attribute_order():
    a = '<meta property="og:image" content="https://shop.example/p.jpg">'
    b = "<meta content='/img/p.png' name='twitter:image'>"
    assert find_image_url(a, "https://shop.example/item") == "https://shop.example/p.jpg"
    assert find_image_url(b, "https://shop.example/item") == "https://shop.example/img/p.png"


def test_finds_amazon_main_picture():
    old_hires = '<img id="landingImage" data-old-hires="https://m.media-amazon.com/images/I/big.jpg" src="x">'
    dynamic = """<img data-a-dynamic-image='{"https://m.media-amazon.com/s.jpg":[100,100],"https://m.media-amazon.com/l.jpg":[800,800]}'>"""
    assert find_image_url(old_hires, "https://www.amazon.com.au/dp/X") == "https://m.media-amazon.com/images/I/big.jpg"
    assert find_image_url(dynamic, "https://www.amazon.com.au/dp/X") == "https://m.media-amazon.com/l.jpg"


def test_finds_json_ld_product_image():
    page = '<script type="application/ld+json">{"@type": "Product", "image": ["https://s.example/a.jpg"]}</script>'
    assert find_image_url(page, "https://s.example/") == "https://s.example/a.jpg"


def test_search_page_has_no_picture():
    assert find_image_url("<html><title>Search results</title></html>", "https://s.example/") is None


@pytest.mark.parametrize("url", ["http://localhost:8000/x", "http://127.0.0.1/x", "http://192.168.1.5/x", "file:///etc/passwd"])
def test_refuses_local_and_non_web_links(url):
    with pytest.raises(ImageFetchError):
        check_public_url(url)


def test_rejects_bytes_that_are_not_a_picture():
    with pytest.raises(ImageFetchError):
        images.save_image(b"<html>not a picture</html>", "x")


def test_fetch_from_vendors_and_png_thumbnail(client, monkeypatch, tmp_path):
    monkeypatch.setattr(images, "MEDIA_DIR", tmp_path)

    def fake_vendor(url, name):
        if "sparkfun" not in url:
            raise ImageFetchError("blocked")
        buf = io.BytesIO()
        Image.new("RGB", (400, 300), "red").save(buf, "JPEG")
        return images.save_image(buf.getvalue(), name)

    def fake_shop_info(url, name):
        return {"image": fake_vendor(url, name), "image_error": None, "price": 5.25, "currency": "USD"}

    monkeypatch.setattr("app.pictures.shop_info", fake_shop_info)
    monkeypatch.setattr("app.main.MEDIA_DIR", tmp_path)

    result = client.post("/api/parts/hc-sr04/images/from-vendors").json()
    assert result["added"] == ["/media/hc-sr04-sparkfun.png"]
    assert result["failed"] == [{"vendor": "Amazon AU", "reason": "blocked"}]
    assert client.get("/api/parts/hc-sr04").json()["images"][0] == "/media/hc-sr04-sparkfun.png"

    thumb = client.get("/api/parts/hc-sr04/image", params={"w": 100})
    assert thumb.headers["content-type"] == "image/png"
    assert Image.open(io.BytesIO(thumb.content)).size == (100, 75)
    assert client.get("/api/parts/m3-screw-kit/image").status_code == 404
