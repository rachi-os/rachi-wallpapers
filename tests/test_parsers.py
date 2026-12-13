import json
import unittest

import support  # noqa: F401
from support import fixture
from wall import parsers
from wall.errors import NotFoundError


class ClassifyTests(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(parsers.classify_url("https://wallhaven.cc/w/abc123"), ("wallhaven", "abc123"))
        self.assertEqual(parsers.classify_url("https://w.wallhaven.cc/full/ab/wallhaven-abc123.jpg"), ("wallhaven", "abc123"))
        self.assertEqual(parsers.classify_url("https://www.pexels.com/photo/misty-lake-9876/"), ("pexels", "9876"))
        self.assertEqual(parsers.classify_url("https://www.pinterest.com/pin/12345/"), ("pinterest", "12345"))
        self.assertEqual(parsers.classify_url("https://zastavok.net/fog/1234.html")[0], "zastavok")
        self.assertEqual(parsers.classify_url("https://example.org/a/b.PNG")[0], "direct")

    def test_unsupported(self):
        for url in ("https://example.org/page", "https://www.pinterest.com/someone/board/", "https://pin.it/abc", "ftp://x/y.jpg"):
            with self.assertRaises(NotFoundError):
                parsers.classify_url(url)


class SourceParserTests(unittest.TestCase):
    def test_wallhaven_wallpaper(self):
        item = parsers.parse_wallhaven_wallpaper(json.loads(fixture("wallhaven_w.json")))
        self.assertEqual(item.slug, "wallhaven-abc123")
        self.assertEqual(item.author, "someone")
        self.assertEqual(item.licence, "unknown")
        self.assertEqual(item.outbound_link, "https://artist.example/work/1")
        self.assertEqual((item.width, item.height), (3840, 2160))
        self.assertEqual(parsers.item_key(item), "wallhaven:abc123")

    def test_wallhaven_search(self):
        ids, last = parsers.parse_wallhaven_search(json.loads(fixture("wallhaven_search.json")))
        self.assertEqual((ids, last), (["abc123", "def456"], 3))

    def test_wallhaven_search_url_is_sfw(self):
        url = parsers.wallhaven_search_url("a b", atleast="3840x2160", anime=True, general=False)
        self.assertIn("purity=100", url)
        self.assertIn("categories=010", url)
        self.assertIn("atleast=3840x2160", url)

    def test_pexels(self):
        item = parsers.parse_pexels_photo(json.loads(fixture("pexels_photo.json")))
        self.assertEqual(item.licence, "Pexels License")
        self.assertEqual(item.author, "Jane Roe")
        self.assertEqual(item.title, "A misty lake at dawn")
        items = parsers.parse_pexels_search(json.loads(fixture("pexels_search.json")))
        self.assertEqual([entry.slug for entry in items], ["pexels-1", "pexels-2"])
        self.assertEqual(items[0].title, "One")

    def test_zastavok_picks_largest(self):
        item = parsers.parse_zastavok(fixture("zastavok_page.html"), "https://zastavok.net/fog/1234.html")
        self.assertEqual(item.image_url, "https://zastavok.net/download/1234/3840x2160/")
        self.assertEqual((item.width, item.height), (3840, 2160))
        self.assertEqual(item.title, "Mountains in the fog")
        self.assertEqual(item.fallback_urls, ["https://zastavok.net/thumbs/1234_small.jpg"])

    def test_zastavok_listing(self):
        pages, next_page = parsers.parse_zastavok_listing(fixture("zastavok_listing.html"), "https://zastavok.net/fog/")
        self.assertEqual([page["url"] for page in pages], ["https://zastavok.net/fog/1001.html", "https://zastavok.net/priroda/66581-ozero_gory_les.html", "https://zastavok.net/fog/1002.html"])
        self.assertEqual(next_page, "https://zastavok.net/fog/page/2/")

    def test_zastavok_listing_numbered_pages(self):
        html = '<a href="/3840x2160/2/">2</a><a href="/3840x2160/3/">3</a><a href="/cat/66581-x.html">w</a>'
        pages, next_page = parsers.parse_zastavok_listing(html, "https://zastavok.net/3840x2160/")
        self.assertEqual(next_page, "https://zastavok.net/3840x2160/2/")
        self.assertEqual(len(pages), 1)
        _, after = parsers.parse_zastavok_listing(html, "https://zastavok.net/3840x2160/2/")
        self.assertEqual(after, "https://zastavok.net/3840x2160/3/")

    def test_pinterest(self):
        item = parsers.parse_pinterest(fixture("pinterest_pin.html"), "https://www.pinterest.com/pin/12345/")
        self.assertEqual(item.image_url, "https://i.pinimg.com/originals/ab/cd/ef/abcdef.jpg")
        self.assertEqual(item.outbound_link, "https://www.artstation.com/artwork/xyz")
        self.assertEqual(item.title, "Neon street at night")
        self.assertEqual(item.slug, "pin-12345")
        self.assertIn("https://i.pinimg.com/originals/ab/cd/ef/abcdef.jpg", [item.image_url, *item.fallback_urls])

    def test_pinterest_without_image_is_not_found(self):
        with self.assertRaises(NotFoundError):
            parsers.parse_pinterest("<html></html>", "https://www.pinterest.com/pin/1/")


if __name__ == "__main__":
    unittest.main()
