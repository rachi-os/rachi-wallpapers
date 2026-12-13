"""Pure parsers: URL classification and page/API payloads to Item. No network, no files."""

import json
import re
import urllib.parse
from dataclasses import dataclass, field
from html.parser import HTMLParser

from .errors import NotFoundError

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp", ".tif", ".tiff")


@dataclass
class Item:
    source: str
    slug: str
    page_url: str
    image_url: str
    title: str = ""
    author: str | None = None
    licence: str = "unknown"
    outbound_link: str | None = None
    width: int | None = None
    height: int | None = None
    fallback_urls: list = field(default_factory=list)
    extra: dict = field(default_factory=dict)


def slugify(text, fallback="image", limit=48):
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return slug[:limit].strip("-") or fallback


# ---------------------------------------------------------------- URL classification

def classify_url(url):
    """Return (kind, key): wallhaven / pexels / zastavok / pinterest / direct, or raise NotFoundError."""
    parsed = urllib.parse.urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    path = parsed.path
    if parsed.scheme not in ("http", "https") or not host:
        raise NotFoundError(f"not an http(s) URL: {url}")
    if host in ("wallhaven.cc", "www.wallhaven.cc"):
        match = re.match(r"^/(?:w|api/v1/w)/([a-z0-9]+)/?$", path)
        if match:
            return "wallhaven", match.group(1)
        raise NotFoundError(f"unsupported Wallhaven URL (use a wallpaper page or w/<id>): {url}")
    if host == "w.wallhaven.cc":
        match = re.search(r"wallhaven-([a-z0-9]+)\.[a-z]+$", path)
        if match:
            return "wallhaven", match.group(1)
    if host in ("pexels.com", "www.pexels.com"):
        match = re.match(r"^(?:/[a-z]{2}-[a-z]{2})?/photo/(?:[^/]*-)?(\d+)/?$", path)
        if match:
            return "pexels", match.group(1)
        raise NotFoundError(f"unsupported Pexels URL (use a photo page): {url}")
    if host == "zastavok.net" or host.endswith(".zastavok.net"):
        if path.lower().endswith(IMAGE_EXTENSIONS):
            return "direct", url
        if not re.search(r"\d+", path):
            raise NotFoundError(f"unsupported zastavok.net URL (use a wallpaper page): {url}")
        return "zastavok", url
    if re.search(r"(^|\.)pinterest\.[a-z.]+$", host):
        match = re.match(r"^(?:/[a-z]{2})?/pin/(\d+)/?$", path)
        if match:
            return "pinterest", match.group(1)
        raise NotFoundError(f"unsupported Pinterest URL (use a pin page, no boards or search): {url}")
    if host == "pin.it":
        raise NotFoundError("pin.it short links are not followed; pass the full pinterest.com/pin/<id> URL")
    if path.lower().endswith(IMAGE_EXTENSIONS):
        return "direct", url
    raise NotFoundError(f"unsupported URL: {url}")


def parse_direct(url):
    path = urllib.parse.urlparse(url).path
    name = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    host = (urllib.parse.urlparse(url).hostname or "").removeprefix("www.")
    return Item(
        source="direct",
        slug=slugify(f"{host}-{name}"),
        page_url=url,
        image_url=url,
        title=name,
    )


# ---------------------------------------------------------------- Wallhaven

def parse_wallhaven_wallpaper(payload):
    data = payload.get("data") if isinstance(payload, dict) else None
    if not data or not data.get("path"):
        raise NotFoundError("Wallhaven answer has no wallpaper")
    wall_id = data["id"]
    uploader = data.get("uploader") or {}
    tags = [tag.get("name") for tag in data.get("tags") or [] if tag.get("name")]
    return Item(
        source="wallhaven",
        slug=f"wallhaven-{wall_id}",
        page_url=data.get("url") or f"https://wallhaven.cc/w/{wall_id}",
        image_url=data["path"],
        title=f"Wallhaven {wall_id}",
        author=uploader.get("username"),
        licence="unknown",
        outbound_link=data.get("source") or None,
        width=_int(data.get("dimension_x")),
        height=_int(data.get("dimension_y")),
        extra={"tags": tags, "category": data.get("category"), "purity": data.get("purity")},
    )


def parse_wallhaven_search(payload):
    """Return (ids, last_page)."""
    if not isinstance(payload, dict) or "data" not in payload:
        raise NotFoundError("Wallhaven search answer has no data")
    ids = [entry["id"] for entry in payload["data"] if entry.get("id")]
    last_page = _int((payload.get("meta") or {}).get("last_page")) or 1
    return ids, last_page


def wallhaven_search_url(query, atleast=None, ratios=None, sorting="toplist", general=True, anime=False, page=1, ai_art=False):
    categories = f"{int(general)}{int(anime)}0"
    params = {
        "q": query,
        "categories": categories,
        "purity": "100",
        "sorting": sorting,
        "order": "desc",
        "page": str(page),
    }
    if atleast:
        params["atleast"] = atleast
    if ratios:
        params["ratios"] = ratios
    if ai_art:
        params["ai_art_filter"] = "0"
    return "https://wallhaven.cc/api/v1/search?" + urllib.parse.urlencode(params)


# ---------------------------------------------------------------- Pexels

def parse_pexels_photo(payload):
    if not isinstance(payload, dict) or "src" not in payload:
        raise NotFoundError("Pexels answer has no photo")
    src = payload["src"]
    image_url = src.get("original") or src.get("large2x")
    if not image_url:
        raise NotFoundError("Pexels photo has no original URL")
    photo_id = payload["id"]
    page_url = payload.get("url") or f"https://www.pexels.com/photo/{photo_id}/"
    title = (payload.get("alt") or "").strip() or _title_from_pexels_url(page_url) or f"Pexels {photo_id}"
    return Item(
        source="pexels",
        slug=f"pexels-{photo_id}",
        page_url=page_url,
        image_url=image_url,
        title=title,
        author=payload.get("photographer"),
        licence="Pexels License",
        width=_int(payload.get("width")),
        height=_int(payload.get("height")),
        extra={"author_url": payload.get("photographer_url")},
    )


def parse_pexels_search(payload):
    if not isinstance(payload, dict) or "photos" not in payload:
        raise NotFoundError("Pexels search answer has no photos")
    return [parse_pexels_photo(photo) for photo in payload["photos"]]


def _title_from_pexels_url(page_url):
    match = re.search(r"/photo/([^/]*?)-\d+/?$", page_url)
    return match.group(1).replace("-", " ").strip().capitalize() if match else ""


# ---------------------------------------------------------------- HTML

class _PageScan(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}
        self.links = {}
        self.anchors = []
        self.title = ""
        self._anchor = None
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "meta":
            key = attributes.get("property") or attributes.get("name")
            if key and attributes.get("content") is not None:
                self.meta.setdefault(key.lower(), attributes["content"])
        elif tag == "link" and attributes.get("rel") and attributes.get("href"):
            self.links.setdefault(attributes["rel"].lower(), attributes["href"])
        elif tag == "a" and attributes.get("href"):
            self._anchor = {"href": attributes["href"], "text": "", "attrs": attributes}
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "a" and self._anchor is not None:
            self.anchors.append(self._anchor)
            self._anchor = None
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._anchor is not None:
            self._anchor["text"] += data
        if self._in_title:
            self.title += data


def scan_html(html):
    scan = _PageScan()
    scan.feed(html)
    scan.close()
    return scan


# ---------------------------------------------------------------- zastavok.net

_RESOLUTION = re.compile(r"(\d{3,5})\s*[xх×*]\s*(\d{3,5})")


def parse_zastavok(html, page_url):
    scan = scan_html(html)
    best = None
    for anchor in scan.anchors:
        match = _RESOLUTION.search(anchor["href"]) or _RESOLUTION.search(anchor["text"])
        if not match:
            continue
        width, height = int(match.group(1)), int(match.group(2))
        if best is None or width * height > best[0] * best[1]:
            best = (width, height, anchor["href"])
    fallback = scan.meta.get("og:image") or scan.links.get("image_src")
    if best:
        image_url = urllib.parse.urljoin(page_url, best[2])
        width, height = best[0], best[1]
    elif fallback:
        image_url, width, height = urllib.parse.urljoin(page_url, fallback), None, None
    else:
        raise NotFoundError("zastavok.net page: no download link or og:image found")
    fallbacks = []
    if fallback and urllib.parse.urljoin(page_url, fallback) != image_url:
        fallbacks.append(urllib.parse.urljoin(page_url, fallback))
    title = (scan.meta.get("og:title") or scan.title or "").strip()
    title = re.sub(r"^Обои\s+", "", re.sub(r",?\s*скачать обои.*$", "", title)).strip() or title
    path = urllib.parse.urlparse(page_url).path
    page_id = (re.findall(r"/(\d{3,})(?:-|\.|/|$)", path) or re.findall(r"\d+", path) or ["0"])[-1]
    return Item(
        source="zastavok",
        slug=f"zastavok-{page_id}",
        page_url=page_url,
        image_url=image_url,
        title=title,
        width=width,
        height=height,
        fallback_urls=fallbacks,
    )


# ---------------------------------------------------------------- Pinterest

_PINIMG_SIZE = re.compile(r"(i\.pinimg\.com/)(?:\d+x\d*|\d+x)/")
_PIN_ORIG = re.compile(r'"orig"\s*:\s*\{[^{}]*?"url"\s*:\s*"([^"]+)"')
_PIN_LINK = re.compile(r'"link"\s*:\s*"(https?:[^"]+)"')


def _unescape_json_string(value):
    try:
        return json.loads(f'"{value}"')
    except ValueError:
        return value


def _is_pinterest(url):
    host = urllib.parse.urlparse(url).hostname or ""
    return bool(re.search(r"(^|\.)(pinterest\.[a-z.]+|pinimg\.com|pin\.it)$", host))


def parse_pinterest(html, page_url):
    scan = scan_html(html)
    pin_id = re.search(r"/pin/(\d+)", page_url).group(1)
    candidates = []
    orig = _PIN_ORIG.search(html)
    if orig:
        candidates.append(_unescape_json_string(orig.group(1)))
    og_image = scan.meta.get("og:image")
    if og_image:
        candidates.append(_PINIMG_SIZE.sub(r"\1originals/", og_image))
        candidates.append(og_image)
    ordered = []
    for candidate in candidates:
        if candidate not in ordered:
            ordered.append(candidate)
    if not ordered:
        raise NotFoundError("Pinterest page: no og:image or original URL found (the pin may be private or removed)")
    outbound = None
    for raw in [scan.meta.get("og:see_also")] + [_unescape_json_string(m) for m in _PIN_LINK.findall(html)]:
        if raw and raw.startswith("http") and not _is_pinterest(raw):
            outbound = raw
            break
    title = (scan.meta.get("og:title") or scan.title or "").strip()
    title = re.sub(r"\s*[|\-]\s*Pinterest\s*$", "", title)
    return Item(
        source="pinterest",
        slug=f"pin-{pin_id}",
        page_url=page_url,
        image_url=ordered[0],
        title=title,
        outbound_link=outbound,
        fallback_urls=ordered[1:],
    )


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- index keys

def normalise_url(url):
    parsed = urllib.parse.urlparse(url)
    return urllib.parse.urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path, "", parsed.query, ""))


def item_key(item):
    """The source's own id of an item, as used in local/index.json."""
    if item.source in ("wallhaven", "pexels"):
        return item.slug.replace("-", ":", 1)
    if item.source == "pinterest":
        return "pinterest:" + item.slug.removeprefix("pin-")
    if item.source == "zastavok":
        return "zastavok:" + normalise_url(item.page_url)
    return "url:" + normalise_url(item.image_url)


def url_key(kind, key):
    """The index key of a URL the user passed, known before any request."""
    if kind == "zastavok":
        return "zastavok:" + normalise_url(key)
    if kind == "direct":
        return "url:" + normalise_url(key)
    return f"{kind}:{key}"


# ---------------------------------------------------------------- zastavok.net listings

_WALLPAPER_PATH = re.compile(r"^/[^/]+/\d{3,}(?:-[^/]*)?\.html?$")
_NEXT_TEXT = {"»", "›", "next", "далее", "вперёд", "вперед", "следующая", "следующая страница"}


def parse_zastavok_listing(html, page_url):
    """Return (wallpaper pages in page order, next listing page or None) from a category/listing page."""
    scan = scan_html(html)
    host = urllib.parse.urlparse(page_url).hostname
    current = normalise_url(page_url)
    pages, seen, next_page = [], set(), None
    base_path = re.sub(r"/\d+/$", "/", urllib.parse.urlparse(page_url).path)
    current_number = int((re.search(r"/(\d+)/$", urllib.parse.urlparse(page_url).path) or [0, 1])[1]) if base_path != urllib.parse.urlparse(page_url).path else 1
    numbered = []
    for anchor in scan.anchors:
        url = urllib.parse.urljoin(page_url, anchor["href"])
        parsed = urllib.parse.urlparse(url)
        if parsed.hostname != host:
            continue
        attributes = anchor["attrs"]
        text = anchor["text"].strip().lower()
        if (attributes.get("rel") or "").lower() == "next" or text in _NEXT_TEXT or "next" in (attributes.get("class") or "").lower().split():
            if normalise_url(url) != current:
                next_page = next_page or url
            continue
        numbered_match = re.fullmatch(re.escape(base_path) + r"(\d+)/", parsed.path)
        if numbered_match and int(numbered_match.group(1)) > current_number:
            numbered.append((int(numbered_match.group(1)), url))
            continue
        if _WALLPAPER_PATH.search(parsed.path) and normalise_url(url) not in seen and normalise_url(url) != current:
            seen.add(normalise_url(url))
            match = _RESOLUTION.search(anchor["href"]) or _RESOLUTION.search(anchor["text"])
            resolution = (int(match.group(1)), int(match.group(2))) if match else None
            pages.append({"url": url, "resolution": resolution})
    if not next_page and numbered:
        next_page = min(numbered)[1]
    return pages, next_page


def zastavok_slug(url):
    number = (re.findall(r"/(\d{3,})(?:-|\.|/|$)", urllib.parse.urlparse(url).path) or ["0"])[-1]
    return f"zastavok-{number}"
