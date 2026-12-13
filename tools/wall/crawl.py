"""wall crawl zastavok: follow a category page to wallpaper pages, a few and slowly, then fetch like `wall fetch`."""

from . import parsers
from .errors import NetworkError, NotFoundError, UsageError

MAX_LISTING_PAGES = 10


def zastavok_pages(fetcher, category_url, atleast=None):
    """Yield wallpaper pages ({url, resolution}) of a category, listing page by listing page. Stops at once
    when robots.txt disallows the category."""
    host = parsers.urllib.parse.urlparse(category_url).hostname or ""
    if not (host == "zastavok.net" or host.endswith(".zastavok.net")):
        raise UsageError("crawl zastavok needs a zastavok.net category or listing URL")
    if not fetcher.http.robots_allowed(category_url):
        raise NotFoundError(f"robots.txt of zastavok.net disallows {category_url}; nothing was fetched")
    listing_url, visited = category_url, set()
    for _ in range(MAX_LISTING_PAGES):
        if not listing_url or listing_url in visited:
            return
        visited.add(listing_url)
        if not fetcher.http.robots_allowed(listing_url):
            raise NotFoundError(f"robots.txt of zastavok.net disallows {listing_url}")
        try:
            html = fetcher.http.get(listing_url).text()
        except (NotFoundError, NetworkError):
            if len(visited) == 1:
                raise
            return
        pages, listing_url = parsers.parse_zastavok_listing(html, listing_url)
        for page in pages:
            resolution = page["resolution"]
            if atleast and resolution and (resolution[0] < atleast[0] or resolution[1] < atleast[1]):
                continue
            yield page


def crawl_zastavok(fetcher, category_url, limit, atleast=None, force=False):
    results, followed = [], 0
    for page in zastavok_pages(fetcher, category_url, atleast):
        if followed >= limit or fetcher.http.cap_reached:
            break
        known = fetcher.lookup("zastavok:" + parsers.normalise_url(page["url"]))
        if known and known[0] in ("entry", "skipped") and not force:
            results.append({"url": page["url"], "status": "skipped", "reason": "already known"})
            continue
        if fetcher.is_rejected("zastavok", parsers.zastavok_slug(page["url"])):
            results.append({"url": page["url"], "status": "skipped", "reason": "rejected"})
            continue
        followed += 1
        results.append(fetcher.fetch_url(page["url"], force=force, min_size=atleast))
    return results
