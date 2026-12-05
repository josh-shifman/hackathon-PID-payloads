"""Get a product's picture from a vendor's product page (Amazon, SparkFun, Adafruit, ...).

Most shops put their main product picture in a standard <meta property="og:image"> tag.
Amazon keeps it in the page's own image data instead. We download the picture once,
shrink it, and save it as a PNG under data/media so the website and the desktop app can
show it without depending on the shop.

Only links to a specific product page work; store search pages have no single picture.
Some shops (Amazon especially) sometimes block automated requests.
"""

import html
import io
import ipaddress
import json
import re
import socket
import urllib.request
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from PIL import Image

MEDIA_DIR = Path(__file__).resolve().parents[1] / "data" / "media"
MAX_PAGE_BYTES = 3_000_000
MAX_IMAGE_BYTES = 8_000_000
MAX_SIDE = 900
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Safari/605.1.15"
)


class ImageFetchError(Exception):
    pass


def check_public_url(url: str) -> None:
    """Refuse anything that isn't a public http(s) address, so a pasted link can't make
    the server read from your own computer or local network."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ImageFetchError("Only http and https links are supported.")
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parts.hostname, None)}
    except socket.gaierror as exc:
        raise ImageFetchError(f"Can't find {parts.hostname}.") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if not ip.is_global:
            raise ImageFetchError("Links to local or private addresses are not allowed.")


def fetch(url: str, limit: int) -> tuple[bytes, str]:
    """Download up to `limit` bytes. Returns (body, final URL after redirects)."""
    check_public_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "en-AU,en;q=0.9"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            check_public_url(response.url)  # redirects must stay public too
            body = response.read(limit + 1)
            final = response.url
    except ImageFetchError:
        raise
    except Exception as exc:  # network errors, HTTP 403/429/503, timeouts
        raise ImageFetchError(f"The shop didn't let us load the page ({exc}).") from exc
    if len(body) > limit:
        raise ImageFetchError("The page or picture is too large.")
    return body, final


def find_image_url(page: str, base: str) -> str | None:
    """The main product picture on a product page, or None."""
    patterns = [
        # <meta property="og:image" content="..."> (attribute order varies)
        r'<meta[^>]+(?:property|name)=["\'](?:og:image(?::secure_url)?|twitter:image)["\'][^>]*content=["\']([^"\']+)',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name)=["\'](?:og:image|twitter:image)["\']',
        # Amazon: the large picture on the product page
        r'id=["\']landingImage["\'][^>]*data-old-hires=["\']([^"\']+)',
        r'data-old-hires=["\']([^"\']+)["\'][^>]*id=["\']landingImage["\']',
        r'"hiRes"\s*:\s*"(https://[^"]+)"',
        r'<link[^>]+rel=["\']image_src["\'][^>]*href=["\']([^"\']+)',
    ]
    for pattern in patterns:
        match = re.search(pattern, page, re.I)
        if match and match.group(1).strip():
            return urljoin(base, html.unescape(match.group(1).strip()))

    # Amazon fallback: data-a-dynamic-image='{"url": [w, h], ...}' (pick the widest)
    # (single-quoted attribute holds raw JSON; double-quoted uses &quot; entities)
    match = re.search(r"data-a-dynamic-image='(\{.*?\})'", page) or re.search(r'data-a-dynamic-image="(\{[^"]+\})"', page)
    if match:
        try:
            options = json.loads(html.unescape(match.group(1)))
            return max(options, key=lambda u: options[u][0])
        except (ValueError, TypeError, IndexError):
            pass

    # Structured product data: <script type="application/ld+json">{"image": ...}</script>
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page, re.I | re.S):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            image = item.get("image") if isinstance(item, dict) else None
            if isinstance(image, list):
                image = image[0] if image else None
            if isinstance(image, dict):
                image = image.get("url")
            if isinstance(image, str) and image:
                return urljoin(base, image)
    return None


def save_image(data: bytes, name: str) -> str:
    """Check the bytes are a real picture, shrink it, save as PNG. Returns its /media URL."""
    try:
        picture = Image.open(io.BytesIO(data))
        picture.load()
    except Exception as exc:
        raise ImageFetchError("The shop's picture couldn't be read as an image.") from exc
    picture = picture.convert("RGBA") if picture.mode in ("P", "LA", "RGBA") else picture.convert("RGB")
    picture.thumbnail((MAX_SIDE, MAX_SIDE))
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    filename = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-") + ".png"
    picture.save(MEDIA_DIR / filename, optimize=True)
    return f"/media/{filename}"


PRICE_PATTERNS = [
    r'<meta[^>]+(?:property|name|itemprop)=["\'](?:product:price:amount|og:price:amount|price)["\'][^>]*content=["\']([\d.,]+)',
    r'<meta[^>]+content=["\']([\d.,]+)["\'][^>]*(?:property|itemprop)=["\'](?:product:price:amount|og:price:amount|price)["\']',
    r'"price"\s*:\s*"?(\d+(?:\.\d+)?)"?',
]
CURRENCY_PATTERNS = [
    r'<meta[^>]+(?:property|itemprop)=["\'](?:product:price:currency|og:price:currency|priceCurrency)["\'][^>]*content=["\']([A-Z]{3})',
    r'"priceCurrency"\s*:\s*"([A-Z]{3})"',
]


def find_price(page: str) -> tuple[float | None, str | None]:
    """The product's listed price and currency, from the page's shop metadata, if any."""
    price = currency = None
    for pattern in PRICE_PATTERNS:
        match = re.search(pattern, page, re.I)
        if match:
            try:
                value = float(match.group(1).replace(",", ""))
            except ValueError:
                continue
            if 0 < value < 100_000:
                price = value
                break
    for pattern in CURRENCY_PATTERNS:
        match = re.search(pattern, page, re.I)
        if match:
            currency = match.group(1).upper()
            break
    return (price, currency) if price is not None else (None, None)


def shop_info(page_url: str, name: str) -> dict:
    """Picture and price from a vendor's product page.
    Returns {"image": /media URL or None, "image_error": str or None, "price": float or None, "currency": str or None}."""
    body, final_url = fetch(page_url, MAX_PAGE_BYTES)
    page = body.decode("utf-8", "replace")
    price, currency = find_price(page)
    info = {"image": None, "image_error": None, "price": price, "currency": currency}
    try:
        info["image"] = _download_picture(find_image_url(page, final_url), name)
    except ImageFetchError as exc:
        info["image_error"] = str(exc)
    return info


def image_from_vendor(page_url: str, name: str) -> str:
    """Download the product picture from a vendor page. Returns the saved /media URL."""
    body, final_url = fetch(page_url, MAX_PAGE_BYTES)
    return _download_picture(find_image_url(body.decode("utf-8", "replace"), final_url), name)


def _download_picture(image_url: str | None, name: str) -> str:
    if not image_url:
        raise ImageFetchError("No product picture found. Is this a product page (not a search page)?")
    # Some shops publish picture links without the file ending (e.g. ".../3886-06"); try with one.
    candidates = [image_url]
    if not re.search(r"\.(jpe?g|png|webp|gif)(\?|$)", urlsplit(image_url).path + "?", re.I):
        candidates += [image_url + ".jpg", image_url + ".png"]
    last_error = None
    for candidate in candidates:
        try:
            data, _ = fetch(candidate, MAX_IMAGE_BYTES)
            return save_image(data, name)
        except ImageFetchError as exc:
            last_error = exc
    raise ImageFetchError(f"Found the product page, but its picture wouldn't download ({last_error}).")
