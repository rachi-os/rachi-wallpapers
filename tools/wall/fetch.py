"""Resolve URLs and queries to images and keep them in the inbox."""

import hashlib
import json
import os
import re
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timezone

from . import contentfilter, crawl, imaging, names, parsers, rejected, store
from .errors import NetworkError, NotFoundError, UsageError

PEXELS_HINT = "set PEXELS_API_KEY (a free key from https://www.pexels.com/api/) to use Pexels"
NEAR_DUPLICATE_DISTANCE = 5
MAX_SEARCH_PAGES = 6


@dataclass
class Candidate:
    """One search hit: cheap to list, resolved to an Item (more requests) only when needed."""

    source: str
    slug: str
    key: str
    resolve: object


@dataclass
class Query:
    source: str
    q: str
    genre: str = ""
    atleast: str | None = None
    ratios: str | None = None
    sorting: str = "toplist"
    limit: int = 10
    anime: bool = False
    general: bool = True
    ai_art: bool = False

    @property
    def key(self):
        return f"{self.genre}/{self.source}/{self.q}"


def check_size(text, name="--atleast"):
    try:
        width, height = (int(part) for part in text.lower().split("x"))
    except ValueError as error:
        raise UsageError(f"{name} must look like 3840x2160") from error
    return width, height


class Fetcher:
    def __init__(self, root, http, env=None):
        self.root = root
        self.http = http
        self.env = os.environ if env is None else env
        self.index = store.Index(root)
        self.rejected = rejected.Rejected(root)
        self.exclude_tags = contentfilter.load_exclude_tags(root)
        self.exact_tags = contentfilter.load_exact_tags(root)
        self.name_words = contentfilter.load_name_words(root)
        self.log = lambda text: None
        self._hashes = None

    # ------------------------------------------------------------ resolving

    def _pexels_headers(self):
        key = self.env.get("PEXELS_API_KEY")
        if not key:
            raise NotFoundError(PEXELS_HINT)
        return {"Authorization": key}

    def _json(self, url, headers=None):
        body = self.http.get(url, headers=headers).text()
        try:
            return json.loads(body)
        except ValueError as error:
            raise NetworkError(f"not JSON from {url}") from error

    def resolve_wallhaven(self, wall_id):
        return parsers.parse_wallhaven_wallpaper(self._json(f"https://wallhaven.cc/api/v1/w/{wall_id}"))

    def resolve_pexels(self, photo_id):
        return parsers.parse_pexels_photo(self._json(f"https://api.pexels.com/v1/photos/{photo_id}", self._pexels_headers()))

    def resolve_zastavok(self, url):
        if not self.http.robots_allowed(url):
            raise NotFoundError(f"robots.txt of zastavok.net disallows {url}")
        item = parsers.parse_zastavok(self.http.get(url).text(), url)
        return item

    def resolve_pinterest(self, pin_id, url):
        page_url = f"https://www.pinterest.com/pin/{pin_id}/"
        return parsers.parse_pinterest(self.http.get(page_url).text(), page_url)

    def resolve(self, url):
        kind, key = parsers.classify_url(url)
        if kind == "wallhaven":
            return self.resolve_wallhaven(key)
        if kind == "pexels":
            return self.resolve_pexels(key)
        if kind == "zastavok":
            return self.resolve_zastavok(key)
        if kind == "pinterest":
            return self.resolve_pinterest(key, url)
        return parsers.parse_direct(key)

    # ------------------------------------------------------------ searching

    def candidates(self, query):
        """Lazily yield Candidates for a Query; the caller stops when it has enough."""
        if query.source == "wallhaven":
            yield from self._wallhaven_candidates(query)
        elif query.source == "pexels":
            yield from self._pexels_candidates(query)
        elif query.source == "zastavok":
            yield from self._zastavok_candidates(query)
        else:
            raise UsageError(f"unknown search source: {query.source}")

    def _wallhaven_candidates(self, query):
        page, last_page = 1, 1
        while page <= min(last_page, MAX_SEARCH_PAGES):
            url = parsers.wallhaven_search_url(
                query.q, query.atleast, query.ratios, query.sorting, query.general, query.anime, page, query.ai_art
            )
            ids, last_page = parsers.parse_wallhaven_search(self._json(url))
            if not ids:
                return
            for wall_id in ids:
                yield Candidate("wallhaven", f"wallhaven-{wall_id}", f"wallhaven:{wall_id}", lambda wall_id=wall_id: self.resolve_wallhaven(wall_id))
            page += 1

    def _zastavok_candidates(self, query):
        """`q` is a zastavok.net category URL; wallpaper pages are listed slowly, one listing page at a time."""
        atleast = check_size(query.atleast) if query.atleast else None
        for page in crawl.zastavok_pages(self, query.q, atleast):
            yield Candidate(
                "zastavok", parsers.zastavok_slug(page["url"]), "zastavok:" + parsers.normalise_url(page["url"]),
                lambda url=page["url"]: self.resolve_zastavok(url),
            )

    def _pexels_candidates(self, query):
        headers = self._pexels_headers()
        for page in range(1, MAX_SEARCH_PAGES + 1):
            params = {"query": query.q, "orientation": "landscape", "size": "large", "per_page": 40, "page": page}
            url = "https://api.pexels.com/v1/search?" + urllib.parse.urlencode(params)
            items = parsers.parse_pexels_search(self._json(url, headers))
            if not items:
                return
            for item in items:
                yield Candidate("pexels", item.slug, parsers.item_key(item), lambda item=item: item)

    # ------------------------------------------------------------ the store and the inbox

    def entry_exists(self, name):
        source, slug = name.split("/", 1)
        return (store.entry_dir(self.root, source, slug) / "meta.json").is_file()

    def lookup(self, key):
        """What the index knows about a source id, with no network: ('entry', name) | ('object', sha) | ('skipped', why)."""
        hit = self.index.get(key)
        if not hit:
            return None
        if hit.get("skipped"):
            return "skipped", hit["skipped"]
        if hit.get("entry") and self.entry_exists(hit["entry"]) and store.has_object(self.root, hit["sha256"]):
            return "entry", hit["entry"]
        if store.has_object(self.root, hit["sha256"]):
            return "object", hit["sha256"]
        return None

    def _known_hashes(self):
        if self._hashes is None:
            self._hashes = []
            for sha in store.list_object_hashes(self.root):
                info = store.object_info(self.root, sha)
                if info and info.get("ahash"):
                    self._hashes.append((int(info["ahash"], 16), sha))
        return self._hashes

    def is_rejected(self, source, slug):
        """True (and a log line) when the owner rejected this source id; no request is needed to know."""
        if self.rejected.has_slug(source, slug):
            self.log(f"skipped rejected {source}/{slug}")
            return True
        return False

    def _blocked(self, item):
        """Why an item must not be downloaded, known before any image request; else None."""
        if self.is_rejected(item.source, item.slug):
            return "rejected"
        hit = contentfilter.excluded_tag(item.extra.get("tags"), self.exclude_tags)
        if hit:
            self.log(f"skipped by filter {item.source}/{item.slug}: tag {hit[0]!r} matches {hit[1]!r}")
            return f"filtered: tag {hit[0]!r} matches {hit[1]!r}"
        exact = contentfilter.excluded_exact_tag(item.extra.get("tags"), self.exact_tags)
        if exact:
            self.log(f"skipped by filter {item.source}/{item.slug}: tag {exact!r}")
            return f"filtered: tag {exact!r}"
        word = contentfilter.excluded_name_word(f"{item.title} {item.slug} {item.page_url}", self.name_words)
        if word:
            self.log(f"skipped by filter {item.source}/{item.slug}: word {word!r}")
            return f"filtered: word {word!r}"
        if item.width and item.height and item.height > item.width:
            self.log(f"skipped by filter {item.source}/{item.slug}: vertical {item.width}x{item.height}")
            return f"filtered: vertical {item.width}x{item.height}"
        return None

    def fetch_url(self, url, force=False, min_size=None, genre=None):
        try:
            kind, key = parsers.classify_url(url)
            if not force:
                known = self.lookup(parsers.url_key(kind, key))
                if known and known[0] in ("entry", "skipped"):
                    return {"url": url, "status": "skipped", "reason": _why(known), "source": kind}
            item = self.resolve(url)
        except (NotFoundError, NetworkError, UsageError) as error:
            return {"url": url, "status": "failed", "error": error.message, "code": error.code}
        result = self.fetch_item(item, force=force, min_size=min_size, genre=genre)
        result["url"] = url
        return result

    def fetch_item(self, item, force=False, min_size=None, genre=None):
        result = {"source": item.source, "slug": item.slug, "page_url": item.page_url}
        blocked = self._blocked(item)
        if blocked:
            return {**result, "status": "skipped", "reason": blocked}
        keys = [parsers.item_key(item), "url:" + parsers.normalise_url(item.image_url)]
        own = self.index.get(keys[0]) or {}
        existing = own.get("entry") if own.get("entry") and self.entry_exists(own["entry"]) else None
        if existing and existing.split("/", 1)[0] != item.source:
            existing = None
        if not force:
            if existing:
                return {**result, "status": "skipped", "reason": "already in the inbox", "name": existing.split("/", 1)[1]}
            for key in keys:
                known = self.lookup(key)
                if known and known[0] == "skipped":
                    return {**result, "status": "skipped", "reason": known[1]}
                if known and known[0] in ("entry", "object"):
                    sha = self.index.get(key)["sha256"]
                    if self.rejected.has_sha(sha):
                        self.log(f"skipped rejected {item.source}/{item.slug}: same bytes as a rejected image")
                        return {**result, "status": "skipped", "reason": "rejected: same bytes as a rejected image"}
                    name = self._write_entry(item, sha, genre=genre, reuse=existing)
                    self._link(keys, name, sha)
                    return {**result, "status": "new", "name": name.split("/", 1)[1], "reason": "object already in the store, no download", "sha256": sha}
        try:
            outcome = self._download(item, force, min_size)
        except (NotFoundError, NetworkError) as error:
            return {**result, "status": "failed", "error": error.message, "code": error.code}
        except OSError as error:
            return {**result, "status": "failed", "error": f"file error: {error}", "code": NetworkError.code}
        if outcome.get("skip"):
            if outcome["skip"].startswith("rejected"):
                self.log(f"skipped rejected {item.source}/{item.slug}: {outcome['skip']}")
            if outcome.get("remember"):
                for key in keys:
                    self.index.set(key, {"skipped": outcome["skip"]})
            return {**result, "status": "skipped", "reason": outcome["skip"]}
        sha = outcome["sha256"]
        name = self._write_entry(item, sha, outcome.get("image_url"), genre=genre, reuse=existing)
        self._link(keys, name, sha)
        reason = outcome.get("note")
        return {**result, "status": "new", "name": name.split("/", 1)[1], "sha256": sha, **({"reason": reason} if reason else {})}

    def _link(self, keys, name, sha):
        for key in keys:
            current = self.index.get(key) or {}
            digest = sha or current.get("sha256")
            if digest:
                self.index.set(key, {"sha256": digest, "entry": name})

    def _download(self, item, force, min_size):
        parts = store.objects_dir(self.root) / "_part"
        parts.mkdir(parents=True, exist_ok=True)
        part = parts / f"{item.source}-{item.slug}.part"
        last_error = None
        used_url = None
        try:
            for url in [item.image_url, *item.fallback_urls]:
                try:
                    self.http.download(url, str(part))
                    used_url = url
                    break
                except NotFoundError as error:
                    last_error = error
            if used_url is None:
                raise last_error
            extension, coder = imaging.sniff(str(part))
            width, height = imaging.identify(str(part), coder)
            if min_size and (width < min_size[0] or height < min_size[1]):
                return {"skip": f"{width}x{height} is below {min_size[0]}x{min_size[1]}"}
            if height > width:
                return {"skip": f"filtered: vertical {width}x{height}", "remember": True}
            digest = hashlib.sha256(part.read_bytes()).hexdigest()
            if self.rejected.has_sha(digest):
                return {"skip": "rejected: same bytes as a rejected image", "remember": True}
            if store.has_object(self.root, digest):
                return {"sha256": digest, "image_url": used_url, "note": "same bytes as an object already in the store"}
            paths = store.object_paths(self.root, digest, extension)
            paths["original"].parent.mkdir(parents=True, exist_ok=True)
            os.replace(part, paths["original"])
            try:
                return self._process_object(digest, extension, coder, width, height, paths, used_url, force)
            except BaseException:
                for path in paths.values():
                    path.unlink(missing_ok=True)
                raise
        finally:
            part.unlink(missing_ok=True)

    def _process_object(self, digest, extension, coder, width, height, paths, used_url, force):
        imaging.make_preview(str(paths["original"]), coder, str(paths["thumb"]), 480, 75)
        ahash = imaging.average_hash(str(paths["thumb"]))
        if self.rejected.near(ahash, NEAR_DUPLICATE_DISTANCE):
            for path in paths.values():
                path.unlink(missing_ok=True)
            return {"skip": "rejected: near-duplicate of a rejected image", "remember": True}
        if not force:
            for other, other_sha in self._known_hashes():
                if imaging.hamming(ahash, other) <= NEAR_DUPLICATE_DISTANCE:
                    for path in paths.values():
                        path.unlink(missing_ok=True)
                    return {"skip": f"near-duplicate of object {other_sha[:12]}", "remember": True}
        imaging.make_preview(str(paths["original"]), coder, str(paths["screen"]), 1920, 82)
        info = {
            "ext": extension,
            "width": width,
            "height": height,
            "bytes": paths["original"].stat().st_size,
            "ahash": f"{ahash:016x}",
        }
        store.write_json_atomic(paths["info"], info)
        self._known_hashes().append((ahash, digest))
        return {"sha256": digest, "image_url": used_url}

    def _write_entry(self, item, sha, image_url=None, genre=None, reuse=None):
        """Write the entry; returns its `<source>/<name>`. `reuse` keeps the name of an entry fetched again."""
        info = store.object_info(self.root, sha)
        entries = store.list_entries(self.root)
        if reuse:
            name = reuse.split("/", 1)[1]
            genre = genre or next((entry.get("genre") for entry in entries if f"{entry['source']}/{entry['name']}" == reuse), None)
        else:
            tags = item.extra.get("tags") or []
            category = item.extra.get("category")
            prefix = "anime" if category == "anime" else (genre or item.source)
            name = names.build_name(prefix, names.subject_words(item.title, tags), [entry["name"] for entry in entries])
        mine = f"{item.source}/{name}"
        siblings = sorted(
            f"{entry['source']}/{entry['name']}"
            for entry in entries
            if entry.get("sha256") == sha and f"{entry['source']}/{entry['name']}" != mine
        )
        meta = {
            "source": item.source,
            "name": name,
            "slug": item.slug,
            "page_url": item.page_url,
            "image_url": image_url or item.image_url,
            "outbound_link": item.outbound_link,
            "title": item.title,
            "author": item.author,
            "width": info["width"],
            "height": info["height"],
            "bytes": info["bytes"],
            "sha256": sha,
            "ext": info["ext"],
            "ahash": info["ahash"],
            "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "licence": item.licence,
        }
        if genre:
            meta["genre"] = genre
        if siblings:
            meta["also_from"] = siblings
        meta.update({key: value for key, value in item.extra.items() if value})
        store.write_entry(self.root, meta)
        for sibling in siblings:
            other = store.find_entry(self.root, sibling)
            if other and mine not in other.get("also_from", []):
                other["also_from"] = sorted({*other.get("also_from", []), mine})
                store.write_entry(self.root, other)
        return mine


def _why(known):
    return "already in the inbox" if known[0] == "entry" else known[1]
