import random
import unittest

import support
from support import FakeClock, FakeResponse, ScriptedOpener, http_error
from wall import net
from wall.errors import NetworkError, QuotaError


def make_http(answers, slow=False, jitter=0.0, hosts=None):
    fake = FakeClock()
    config = {"default": 2.0, "jitter": jitter, "max_downloads": 200, "hosts": hosts or {"a.example": 3.0, "b.example": 1.0}}
    throttle = net.Throttle(config, slow=slow, clock=fake.clock, sleep=fake.sleep, rng=random.Random(1))
    opener = ScriptedOpener(answers)
    return net.Http(throttle, opener=opener), fake, opener


class ThrottleTests(unittest.TestCase):
    def test_interval_between_requests_to_one_host(self):
        http, fake, _ = make_http([FakeResponse(b"x"), FakeResponse(b"y")])
        http.get("https://a.example/1")
        http.get("https://a.example/2")
        self.assertEqual(fake.sleeps, [3.0])

    def test_hosts_are_independent_and_default_applies(self):
        http, fake, _ = make_http([FakeResponse(b"x") for _ in range(3)])
        http.get("https://a.example/1")
        http.get("https://b.example/1")
        self.assertEqual(fake.sleeps, [])
        http.get("https://unlisted.example/1")
        http.get  # default interval is 2 s for unlisted hosts
        self.assertEqual(http.throttle.interval("unlisted.example"), 2.0)

    def test_longest_host_match_and_subdomains(self):
        throttle = net.Throttle(net.DEFAULT_CONFIG)
        self.assertEqual(throttle.interval("wallhaven.cc"), 1.5)
        self.assertEqual(throttle.interval("w.wallhaven.cc"), 1.0)
        self.assertEqual(throttle.interval("www.zastavok.net"), 3.0)
        self.assertEqual(throttle.interval("example.org"), 2.0)

    def test_slow_doubles_and_jitter_stays_within_20_percent(self):
        http, fake, _ = make_http([FakeResponse(b"x") for _ in range(40)], slow=True, jitter=0.2)
        for _ in range(40):
            http.get("https://a.example/")
        gaps = fake.sleeps
        self.assertTrue(all(6.0 * 0.8 - 1e-9 <= gap <= 6.0 * 1.2 + 1e-9 for gap in gaps), gaps)
        self.assertGreater(len(set(round(gap, 3) for gap in gaps)), 5)

    def test_low_ratelimit_header_slows_down(self):
        http, fake, _ = make_http([FakeResponse(b"x", {"X-RateLimit-Remaining": "1", "X-RateLimit-Reset": "40"}), FakeResponse(b"y")])
        http.get("https://a.example/1")
        http.get("https://a.example/2")
        self.assertEqual(fake.sleeps, [40.0])
        self.assertTrue(http.throttle.notes)


class RetryTests(unittest.TestCase):
    def test_retry_after_seconds_is_honoured(self):
        http, fake, opener = make_http([http_error(429, {"Retry-After": "17"}), FakeResponse(b"ok")])
        self.assertEqual(http.get("https://a.example/").body, b"ok")
        self.assertEqual(fake.sleeps, [17])
        self.assertEqual(len(opener.urls), 2)

    def test_retry_after_http_date(self):
        now = net.datetime(2026, 1, 1, 12, 0, 0, tzinfo=net.timezone.utc)
        self.assertEqual(net.parse_retry_after("Thu, 01 Jan 2026 12:00:42 GMT", now), 42)
        self.assertEqual(net.parse_retry_after("120"), 120)
        self.assertIsNone(net.parse_retry_after("soon"))

    def test_exponential_backoff_then_gives_up(self):
        http, fake, opener = make_http([http_error(503) for _ in range(4)], hosts={"a.example": 0.0})
        with self.assertRaises(NetworkError):
            http.get("https://a.example/")
        self.assertEqual(len(opener.urls), 4)
        self.assertEqual(fake.sleeps, [10, 30, 90])

    def test_host_paused_after_three_consecutive_429(self):
        http, fake, opener = make_http([http_error(429) for _ in range(3)] + [FakeResponse(b"other")], hosts={"a.example": 0.0, "b.example": 0.0})
        with self.assertRaises(NetworkError):
            http.get("https://a.example/1")
        self.assertEqual(len(opener.urls), 3)
        with self.assertRaises(NetworkError) as raised:
            http.get("https://a.example/2")
        self.assertIn("paused", raised.exception.message)
        self.assertEqual(len(opener.urls), 3)
        self.assertTrue(any("paused" in note for note in http.throttle.notes))
        self.assertEqual(http.get("https://b.example/1").body, b"other")
        fake.now += 601
        self.assertEqual(http.throttle.paused_for("a.example"), 0.0)

    def test_success_resets_the_429_count(self):
        http, _, opener = make_http([http_error(429), FakeResponse(b"1"), http_error(429), FakeResponse(b"2")], hosts={"a.example": 0.0})
        http.get("https://a.example/1")
        http.get("https://a.example/2")
        self.assertEqual(http.throttle.paused_for("a.example"), 0.0)

    def test_download_cap(self):
        import tempfile, pathlib

        http, _, _ = make_http([FakeResponse(b"x", {"Content-Type": "image/png"}) for _ in range(2)])
        http.max_downloads = 1
        part = pathlib.Path(tempfile.mkdtemp()) / "x.part"
        http.download("https://a.example/1.png", str(part))
        with self.assertRaises(NetworkError):
            http.download("https://a.example/2.png", str(part))

    def test_download_refuses_html_and_oversize(self):
        import tempfile, pathlib

        part = str(pathlib.Path(tempfile.mkdtemp()) / "x.part")
        http, _, _ = make_http([FakeResponse(b"<html>", {"Content-Type": "text/html"})])
        with self.assertRaises(Exception) as raised:
            http.download("https://a.example/x", part)
        self.assertIn("not an image", str(raised.exception))
        http, _, _ = make_http([FakeResponse(b"x" * 20, {"Content-Type": "image/png"})])
        with self.assertRaises(Exception) as raised:
            http.download("https://a.example/x", part, max_bytes=10)
        self.assertIn("larger", str(raised.exception))

    def test_config_file_overrides_defaults(self):
        root = support.temp_root()
        self.addCleanup(support.remove, root)
        (root / "wall.toml").write_text('[throttle]\ndefault = 5\n[throttle.hosts]\n"example.org" = 7\n', encoding="utf-8")
        config = net.load_config(root)
        self.assertEqual(config["default"], 5)
        self.assertEqual(config["hosts"]["example.org"], 7)
        self.assertEqual(config["hosts"]["wallhaven.cc"], 1.5)


if __name__ == "__main__":
    unittest.main()


def quota_page(code=404):
    import email.message
    import io
    import urllib.error
    body = io.BytesIO("Ошибка: лимит скачиваний исчерпан. Предлагаем зарегистрироваться на сайте".encode("utf-8"))
    return urllib.error.HTTPError("https://a.example/", code, "err", email.message.Message(), body)


class QuotaTests(unittest.TestCase):
    def test_quota_page_stops_the_host_without_more_requests(self):
        http, _, opener = make_http([quota_page()])
        with self.assertRaises(QuotaError):
            http.download("https://a.example/download/1/3840x2160/", "/dev/null")
        with self.assertRaises(NetworkError):
            http.get("https://a.example/next")
        self.assertEqual(len(opener.urls), 1)

    def test_plain_not_found_is_not_a_quota(self):
        http, _, _ = make_http([http_error(404)])
        with self.assertRaises(Exception) as caught:
            http.get("https://a.example/missing")
        self.assertNotIsInstance(caught.exception, QuotaError)

    def test_quota_is_remembered_between_runs(self):
        import os
        import tempfile
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "quota.json")
        fake = support.FakeClock()
        throttle = net.Throttle({"default": 2.0, "jitter": 0.0, "max_downloads": 200, "hosts": {}}, clock=fake.clock, sleep=fake.sleep)
        first = net.Http(throttle, opener=ScriptedOpener([quota_page()]), quota_file=path, wall_clock=lambda: 5000.0)
        with self.assertRaises(QuotaError):
            first.get("https://a.example/download/1/")
        later = net.Http(net.Throttle(), opener=ScriptedOpener([]), quota_file=path, wall_clock=lambda: 5000.0 + 3600)
        self.assertGreater(later.throttle.paused_for("a.example"), 0)
        after_reset = net.Http(net.Throttle(), opener=ScriptedOpener([]), quota_file=path, wall_clock=lambda: 5000.0 + net.QUOTA_PAUSE_SECONDS + 1)
        self.assertEqual(after_reset.throttle.paused_for("a.example"), 0.0)
