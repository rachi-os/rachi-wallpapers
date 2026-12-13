"""HTTP with the repository's network rules.

One Throttle serves every request (API calls, pages, image downloads): a minimum interval per host with
jitter, rate-limit headers, Retry-After, exponential backoff, a pause for a host that keeps answering 429,
and a cap on downloads per run.
"""

import email.utils
import json
import os
import random
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from datetime import datetime, timezone
from pathlib import Path

from .errors import NetworkError, NotFoundError, QuotaError

USER_AGENT = "rachi-wallpapers/0.1 (+https://github.com/rachi-os/rachi-wallpapers)"
MAX_BYTES = 60 * 1024 * 1024
TIMEOUT = 30

DEFAULT_CONFIG = {
    "default": 2.0,
    "jitter": 0.2,
    "max_downloads": 200,
    "hosts": {
        "wallhaven.cc": 1.5,
        "w.wallhaven.cc": 1.0,
        "api.pexels.com": 1.0,
        "images.pexels.com": 1.0,
        "zastavok.net": 3.0,
        "pinterest.com": 3.0,
        "i.pinimg.com": 3.0,
        "api.github.com": 1.0,
    },
}
BACKOFF_SECONDS = (10, 30, 90)
PAUSE_AFTER_CONSECUTIVE_429 = 3
PAUSE_SECONDS = 600
MAX_RETRY_AFTER = 900
LOW_REMAINING = 3
# Some hosts send odd types for images (zastavok.net: "attachment"), so refuse what is surely not an image
# and let the magic-byte sniff and `magick identify` decide the rest.
REFUSED_TYPES = ("application/json", "application/xml", "application/xhtml+xml", "application/javascript", "application/pdf", "application/zip")


def load_config(root=None):
    """DEFAULT_CONFIG overlaid with [throttle] of <root>/wall.toml."""
    config = {**DEFAULT_CONFIG, "hosts": dict(DEFAULT_CONFIG["hosts"])}
    path = Path(root) / "wall.toml" if root else None
    if path and path.is_file():
        with open(path, "rb") as handle:
            section = tomllib.load(handle).get("throttle", {})
        for key in ("default", "jitter", "max_downloads"):
            if key in section:
                config[key] = section[key]
        config["hosts"].update(section.get("hosts", {}))
    return config


def parse_retry_after(value, now=None):
    """Seconds from a Retry-After header (delta-seconds or HTTP date), or None."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return min(int(value), MAX_RETRY_AFTER)
    try:
        moment = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    return max(0, min(int((moment - current).total_seconds()), MAX_RETRY_AFTER))


QUOTA_MARKERS = ("лимит скачиваний",)
QUOTA_PAUSE_SECONDS = 12 * 3600


def quota_exhausted(body):
    """True when an error page says the download allowance is used up, e.g. zastavok.net after its anonymous limit."""
    text = body.decode("utf-8", errors="replace").lower()
    return any(marker in text for marker in QUOTA_MARKERS)


def _error_body(error):
    try:
        return error.read(8192) or b""
    except Exception:
        return b""


class Throttle:
    def __init__(self, config=None, slow=False, clock=time.monotonic, sleep=time.sleep, rng=None):
        self.config = config or DEFAULT_CONFIG
        self.factor = 2.0 if slow else 1.0
        self._clock = clock
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._next_allowed = {}
        self._strikes = {}
        self._paused_until = {}
        self.notes = []

    def interval(self, host):
        hosts = self.config["hosts"]
        matches = [name for name in hosts if host == name or host.endswith("." + name)]
        base = hosts[max(matches, key=len)] if matches else self.config["default"]
        return base * self.factor

    def pause(self, host, seconds, note):
        self._paused_until[host] = self._clock() + seconds
        self.notes.append(note)

    def paused_for(self, host):
        until = self._paused_until.get(host)
        if until is None:
            return 0.0
        remaining = until - self._clock()
        if remaining <= 0:
            del self._paused_until[host]
            self._strikes[host] = 0
            return 0.0
        return remaining

    def wait(self, host):
        """Block until a request to host is allowed, then book the next slot."""
        now = self._clock()
        ready = self._next_allowed.get(host, now)
        if ready > now:
            self._sleep(ready - now)
        jitter = self.config["jitter"]
        gap = self.interval(host) * (1 + self._rng.uniform(-jitter, jitter))
        self._next_allowed[host] = self._clock() + gap

    def delay(self, host, seconds):
        """Push the host's next slot at least `seconds` from now."""
        self._next_allowed[host] = max(self._next_allowed.get(host, 0), self._clock() + seconds)

    def sleep_for(self, host, seconds):
        self.delay(host, seconds)

    def observe_headers(self, host, headers):
        """Slow down when the source says few requests remain."""
        remaining = _header_int(headers, "X-RateLimit-Remaining", "X-Ratelimit-Remaining")
        if remaining is None or remaining > LOW_REMAINING:
            return
        reset = _header_int(headers, "X-RateLimit-Reset", "X-Ratelimit-Reset")
        pause = 30.0
        if reset is not None:
            if reset > 1_000_000_000:
                reset = reset - time.time()
            pause = max(5.0, min(float(reset), 120.0))
        self.delay(host, pause)
        self.notes.append(f"{host}: only {remaining} requests left, waiting about {int(pause)} s")

    def record_ok(self, host):
        self._strikes[host] = 0

    def record_limited(self, host):
        """A 429/503. Returns True when the host has just been paused."""
        self._strikes[host] = self._strikes.get(host, 0) + 1
        if self._strikes[host] >= PAUSE_AFTER_CONSECUTIVE_429:
            self._paused_until[host] = self._clock() + PAUSE_SECONDS
            self.notes.append(f"{host}: {self._strikes[host]} rate-limit answers in a row, paused for {PAUSE_SECONDS // 60} minutes")
            return True
        return False


def _header_int(headers, *names):
    for name in names:
        value = headers.get(name) if headers else None
        if value is not None:
            try:
                return int(float(value))
            except ValueError:
                return None
    return None


class Response:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = headers
        self.body = body

    def text(self):
        charset = self.headers.get_content_charset() if hasattr(self.headers, "get_content_charset") else None
        return self.body.decode(charset or "utf-8", errors="replace")


class Http:
    def __init__(self, throttle=None, opener=None, backoff=BACKOFF_SECONDS, max_downloads=None, quota_file=None, wall_clock=time.time):
        self.throttle = throttle or Throttle()
        self._quota_file = quota_file
        self._wall_clock = wall_clock
        for host, until in self._read_quota().items():
            remaining = until - wall_clock()
            if remaining > 0:
                self.throttle.pause(host, remaining, f"{host}: download quota used up, left alone for {int(remaining // 60) + 1} more min")
        self._open = opener or urllib.request.urlopen
        self._backoff = backoff
        self._robots = {}
        self.max_downloads = max_downloads if max_downloads is not None else DEFAULT_CONFIG["max_downloads"]
        self.downloads = 0

    @property
    def cap_reached(self):
        return self.downloads >= self.max_downloads

    def _read_quota(self):
        if not self._quota_file:
            return {}
        try:
            with open(self._quota_file, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return {}
        return {host: float(until) for host, until in data.items() if isinstance(until, (int, float))}

    def _record_quota(self, host):
        self.throttle.pause(host, QUOTA_PAUSE_SECONDS, f"{host}: download quota used up, left alone for {QUOTA_PAUSE_SECONDS // 3600} h")
        if not self._quota_file:
            return
        data = self._read_quota()
        data[host] = self._wall_clock() + QUOTA_PAUSE_SECONDS
        temporary = f"{self._quota_file}.part"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
        os.replace(temporary, self._quota_file)

    def _open_checked(self, url, headers):
        parsed = urllib.parse.urlparse(url)
        host = parsed.hostname
        if parsed.scheme not in ("http", "https") or not host:
            raise NotFoundError(f"unsupported URL: {url}")
        request_headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
        request_headers.update(headers or {})
        throttle = self.throttle
        for attempt in range(len(self._backoff) + 1):
            paused = throttle.paused_for(host)
            if paused:
                raise NetworkError(f"{host} is paused for another {int(paused // 60) + 1} min after repeated rate limits: {url}")
            throttle.wait(host)
            try:
                response = self._open(urllib.request.Request(url, headers=request_headers), timeout=TIMEOUT)
            except urllib.error.HTTPError as error:
                throttle.observe_headers(host, error.headers)
                if error.code in (429, 503):
                    if error.code == 429:
                        throttle.record_limited(host)
                    if attempt < len(self._backoff):
                        wait = parse_retry_after(error.headers.get("Retry-After") if error.headers else None)
                        throttle.sleep_for(host, wait if wait is not None else self._backoff[attempt])
                        continue
                    raise NetworkError(f"HTTP {error.code}, gave up after {attempt + 1} tries: {url}") from error
                if error.code in (403, 404, 410) and quota_exhausted(_error_body(error)):
                    self._record_quota(host)
                    raise QuotaError(f"{host}: download quota used up, stopping this source until it resets: {url}") from error
                if error.code in (404, 410):
                    raise NotFoundError(f"not found (HTTP {error.code}): {url}") from error
                raise NetworkError(f"HTTP {error.code} for {url}") from error
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                raise NetworkError(f"cannot reach {url}: {error}") from error
            throttle.record_ok(host)
            throttle.observe_headers(host, response.headers)
            return response
        raise NetworkError(f"rate limited, gave up: {url}")

    def get(self, url, headers=None, max_bytes=8 * 1024 * 1024):
        response = self._open_checked(url, headers)
        with response:
            length = response.headers.get("Content-Length")
            if length and length.isdigit() and int(length) > max_bytes:
                raise NotFoundError(f"answer larger than {max_bytes // (1024 * 1024)} MB: {url}")
            body = response.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise NotFoundError(f"answer larger than {max_bytes // (1024 * 1024)} MB: {url}")
            return Response(getattr(response, "status", 200), response.headers, body)

    def download(self, url, part_path, max_bytes=MAX_BYTES, headers=None):
        """Stream into part_path; returns the Content-Type. The caller validates and renames."""
        if self.cap_reached:
            raise NetworkError(f"download cap of {self.max_downloads} per run reached (--max-downloads)")
        response = self._open_checked(url, headers)
        self.downloads += 1
        with response:
            content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if content_type.startswith("text/") or content_type in REFUSED_TYPES:
                raise NotFoundError(f"not an image (Content-Type {content_type}): {url}")
            length = response.headers.get("Content-Length")
            if length and length.isdigit() and int(length) > max_bytes:
                raise NotFoundError(f"file larger than {max_bytes // (1024 * 1024)} MB: {url}")
            total = 0
            try:
                with open(part_path, "wb") as handle:
                    while True:
                        chunk = response.read(1024 * 256)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > max_bytes:
                            raise NotFoundError(f"file larger than {max_bytes // (1024 * 1024)} MB: {url}")
                        handle.write(chunk)
            except OSError as error:
                raise NetworkError(f"download interrupted: {error}") from error
        return content_type

    def robots_allowed(self, url):
        parsed = urllib.parse.urlparse(url)
        key = f"{parsed.scheme}://{parsed.netloc}"
        parser = self._robots.get(key)
        if parser is None:
            parser = urllib.robotparser.RobotFileParser()
            try:
                parser.parse(self.get(f"{key}/robots.txt", max_bytes=512 * 1024).text().splitlines())
            except NotFoundError:
                parser.parse([])
            self._robots[key] = parser
        return parser.can_fetch(USER_AGENT, url)
