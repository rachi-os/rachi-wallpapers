import tempfile
import unittest
from pathlib import Path
from unittest import mock

import support
from support import FakeHttp, fixture, make_image
from wall import addentry, crawl, parsers, pull, review, sets, store
from wall.errors import NetworkError, NotFoundError, UsageError
from wall.fetch import Candidate, Fetcher, Query

WALLHAVEN_API = "https://wallhaven.cc/api/v1/w/abc123"
WALLHAVEN_IMAGE = "https://w.wallhaven.cc/full/ab/wallhaven-abc123.jpg"


class Base(unittest.TestCase):
    def setUp(self):
        self.root = support.temp_root()
        self.addCleanup(support.remove, self.root)
        self.tmp = Path(tempfile.mkdtemp(prefix="wall-img-"))
        self.addCleanup(support.remove, self.tmp)

    def image(self, name, kind="a", comment=None):
        return make_image(self.tmp / f"{name}.png", kind, comment)

    def objects(self):
        return sorted(path for path in store.objects_dir(self.root).glob("*/*") if path.suffix != ".part" and path.is_file())

    def originals(self):
        return [path for path in self.objects() if ".thumb." not in path.name and ".screen." not in path.name and path.suffix != ".json"]


class FetchTests(Base):
    def make(self):
        http = FakeHttp({WALLHAVEN_API: fixture("wallhaven_w.json"), WALLHAVEN_IMAGE: self.image("a")})
        return Fetcher(self.root, http, env={}), http

    def test_fetch_writes_object_and_entry_without_image_files(self):
        fetcher, _ = self.make()
        result = fetcher.fetch_url("https://wallhaven.cc/w/abc123")
        self.assertEqual(result["status"], "new", result)
        entry = store.find_entry(self.root, "wallhaven-abc123")
        for key in ("source", "page_url", "image_url", "outbound_link", "title", "author", "width", "height", "bytes", "sha256", "fetched_at", "licence"):
            self.assertIn(key, entry)
        self.assertEqual(entry["licence"], "unknown")
        self.assertEqual(entry["author"], "someone")
        files = store.entry_files(self.root, entry)
        self.assertTrue(all(files[name].is_file() for name in ("original", "thumb", "screen")))
        self.assertEqual(sorted(path.name for path in Path(entry["dir"]).iterdir()), ["meta.json"])
        self.assertEqual(files["original"].parent.name, entry["sha256"][:2])

    def test_second_fetch_of_same_source_id_makes_no_network_call(self):
        fetcher, http = self.make()
        fetcher.fetch_url("https://wallhaven.cc/w/abc123")
        calls = len(http.calls)
        again = Fetcher(self.root, http, env={})
        result = again.fetch_url("https://wallhaven.cc/w/abc123")
        self.assertEqual(result["status"], "skipped")
        self.assertEqual(len(http.calls), calls)

    def test_known_id_without_entry_recreates_it_without_downloading_the_image(self):
        fetcher, http = self.make()
        fetcher.fetch_url("https://wallhaven.cc/w/abc123")
        store.remove_dir(store.inbox_dir(self.root))
        downloads = http.count("download")
        result = Fetcher(self.root, http, env={}).fetch_url("https://wallhaven.cc/w/abc123")
        self.assertEqual(result["status"], "new")
        self.assertEqual(http.count("download"), downloads)
        self.assertEqual(len(self.originals()), 1)

    def test_same_bytes_from_two_sources_make_one_object(self):
        data = self.image("a")
        http = FakeHttp({
            WALLHAVEN_API: fixture("wallhaven_w.json"), WALLHAVEN_IMAGE: data,
            "https://www.pinterest.com/pin/12345/": fixture("pinterest_pin.html"),
            "https://i.pinimg.com/originals/ab/cd/ef/abcdef.jpg": data,
        })
        fetcher = Fetcher(self.root, http, env={})
        fetcher.fetch_url("https://wallhaven.cc/w/abc123")
        fetcher.fetch_url("https://www.pinterest.com/pin/12345/")
        self.assertEqual(len(self.originals()), 1)
        first = store.find_entry(self.root, "wallhaven/wallhaven-abc123")
        second = store.find_entry(self.root, "pinterest/pin-12345")
        self.assertEqual(first["sha256"], second["sha256"])
        self.assertEqual(first["name"], "wallhaven-mountains-fog-001")
        self.assertEqual(second["name"], "pinterest-neon-street-night-001")
        self.assertEqual(second["also_from"], ["wallhaven/wallhaven-mountains-fog-001"])
        self.assertEqual(first["also_from"], ["pinterest/pinterest-neon-street-night-001"])
        self.assertEqual(second["outbound_link"], "https://www.artstation.com/artwork/xyz")
        target, count = review.build(self.root)
        self.assertEqual(count, 1)

    def test_failures_leave_nothing_behind(self):
        http = FakeHttp({"https://example.org/x.png": b"not an image at all"})
        result = Fetcher(self.root, http, env={}).fetch_url("https://example.org/x.png")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.objects(), [])
        self.assertFalse(list(store.inbox_dir(self.root).glob("*/*")))

    def test_pexels_without_key_exits_3_with_hint(self):
        result = Fetcher(self.root, FakeHttp(), env={}).fetch_url("https://www.pexels.com/photo/misty-lake-9876/")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["code"], 3)
        self.assertIn("PEXELS_API_KEY", result["error"])

    def test_pexels_licence_and_author(self):
        http = FakeHttp({"https://api.pexels.com/v1/photos/9876": fixture("pexels_photo.json"),
                         "https://images.pexels.com/photos/9876/pexels-photo-9876.jpeg": self.image("p", "plasma")})
        result = Fetcher(self.root, http, env={"PEXELS_API_KEY": "k"}).fetch_url("https://www.pexels.com/photo/misty-lake-9876/")
        self.assertEqual(result["status"], "new", result)
        entry = store.find_entry(self.root, "pexels-9876")
        self.assertEqual((entry["licence"], entry["author"]), ("Pexels License", "Jane Roe"))

    def test_atleast_skips_small_images_and_keeps_nothing(self):
        fetcher, _ = self.make()
        result = fetcher.fetch_url("https://wallhaven.cc/w/abc123", min_size=(3840, 2160))
        self.assertEqual(result["status"], "skipped")
        self.assertEqual(self.objects(), [])


class PullTests(Base):
    def source(self, specs, fail_after=None):
        """specs: list of (slug, bytes | None). A fake source with no network."""
        routes = {f"https://img.example/{slug}.png": data for slug, data in specs if data is not None}
        http = FakeHttp(routes)

        class FakeFetcher(Fetcher):
            def candidates(inner, query):
                for position, (slug, _) in enumerate(specs):
                    if fail_after is not None and position >= fail_after:
                        raise NetworkError("connection dropped")
                    item = parsers.Item("fake", slug, f"https://fake.example/{slug}", f"https://img.example/{slug}.png", title=slug, author="x")
                    yield Candidate("fake", slug, f"fake:{slug}", lambda item=item: item)

        return FakeFetcher(self.root, http, env={}), http

    def query(self):
        return [Query("fake", "q", genre="landscape", limit=10)]

    def test_dedup_by_sha_and_near_duplicate_then_resume(self):
        base = self.image("a")
        same = base
        near = self.image("a2", "a", comment="different bytes, same picture")
        other = self.image("b", "b")
        specs = [("one", base), ("two", same), ("three", near), ("four", other), ("five", None)]
        fetcher, http = self.source(specs)
        summary = pull.run(self.query(), fetcher, self.root)
        bucket = summary["genres"]["landscape"]
        self.assertEqual(sorted(item["id"] for item in bucket["new"]), ["fake/four", "fake/one", "fake/two"])
        self.assertEqual([item["id"] for item in bucket["skipped"]], ["fake/three"])
        self.assertIn("near-duplicate", bucket["skipped"][0]["reason"])
        self.assertEqual([item["id"] for item in bucket["failed"]], ["fake/five"])
        self.assertEqual(len(self.originals()), 2)
        state = store.read_json(store.local_dir(self.root) / "state.json")
        self.assertIn("fake/five", state["failed"])
        downloads = http.count("download")
        again = pull.run(self.query(), fetcher, self.root)
        self.assertTrue(any("finished" in note for note in again["notes"]))
        repeat = pull.run(self.query(), self.source(specs)[0], self.root, again=True)
        self.assertEqual(len(repeat["genres"]["landscape"]["new"]), 0)
        self.assertEqual(len(repeat["genres"]["landscape"]["skipped"]), 4)
        fresh, fresh_http = self.source(specs)
        pull.run(self.query(), fresh, self.root, again=True)
        self.assertEqual([call for call in fresh_http.calls if call[0] == "download"], [("download", "https://img.example/five.png")])
        self.assertGreaterEqual(downloads, 4)

    def test_interrupted_run_resumes_without_redownloading(self):
        specs = [("one", self.image("a")), ("two", self.image("b", "b")), ("three", self.image("c", "plasma"))]
        broken, _ = self.source(specs, fail_after=2)
        first = pull.run(self.query(), broken, self.root)
        self.assertEqual(len(first["genres"]["landscape"]["new"]), 2)
        self.assertEqual(len(first["genres"]["landscape"]["failed"]), 1)
        fetcher, http = self.source(specs)
        second = pull.run(self.query(), fetcher, self.root)
        self.assertEqual([item["id"] for item in second["genres"]["landscape"]["new"]], ["fake/three"])
        self.assertEqual(http.count("download"), 1)

    def test_dry_run_downloads_nothing(self):
        fetcher, http = self.source([("one", self.image("a"))])
        summary = pull.run(self.query(), fetcher, self.root, dry_run=True)
        self.assertEqual(len(summary["genres"]["landscape"]["new"]), 1)
        self.assertEqual(http.count("download"), 0)
        self.assertEqual(self.objects(), [])

    def test_crawl_entries_run_through_pull(self):
        path = self.root / "queries.toml"
        path.write_text('[[crawl]]\ngenre = "night"\nurl = "https://zastavok.net/fog/"\nlimit = 2\natleast = "100x100"\n', encoding="utf-8")
        queries = pull.load_queries(path)
        self.assertEqual((queries[0].source, queries[0].q, queries[0].limit), ("zastavok", "https://zastavok.net/fog/", 2))
        http = FakeHttp({"https://zastavok.net/fog/": fixture("zastavok_listing.html"),
                         "https://zastavok.net/fog/1001.html": fixture("zastavok_page.html"),
                         "https://zastavok.net/priroda/66581-ozero_gory_les.html": fixture("zastavok_page.html"),
                         "https://zastavok.net/download/1234/3840x2160/": self.image("a")})
        fetcher = Fetcher(self.root, http, env={})
        plan = pull.run(queries, fetcher, self.root, dry_run=True)
        self.assertEqual(http.count("download"), 0)
        self.assertEqual(len(plan["genres"]["night"]["new"]), 2)
        summary = pull.run(queries, fetcher, self.root)
        self.assertEqual(len(summary["genres"]["night"]["new"]), 2)
        self.assertEqual(store.list_entries(self.root)[0]["genre"], "night")

    def test_load_queries(self):
        path = self.root / "queries.toml"
        path.write_text('[[query]]\ngenre="night"\nsource="wallhaven"\nq="x"\nlimit=3\nanime=true\n', encoding="utf-8")
        query = pull.load_queries(path)[0]
        self.assertEqual((query.genre, query.limit, query.anime, query.general), ("night", 3, True, True))
        repo_queries = pull.load_queries(support.ROOT / "queries.toml")
        self.assertGreaterEqual(len(repo_queries), 12)
        self.assertTrue(any(query.source == "pexels" for query in repo_queries))


class SetAndGcTests(Base):
    def populate(self):
        data = self.image("a")
        http = FakeHttp({WALLHAVEN_API: fixture("wallhaven_w.json"), WALLHAVEN_IMAGE: data})
        Fetcher(self.root, http, env={}).fetch_url("https://wallhaven.cc/w/abc123")
        return store.find_entry(self.root, "wallhaven-abc123")

    def test_set_build_copies_nothing(self):
        entry = self.populate()
        (self.root / "sources.toml").write_text(
            f'[[image]]\nid = "landscape-001"\ngenre = "landscape"\nsha256 = "{entry["sha256"]}"\n'
            f'[[image]]\nid = "landscape-002"\ngenre = "landscape"\nsha256 = "{"0" * 64}"\n', encoding="utf-8")
        before = sorted(path for path in store.local_dir(self.root).rglob("*") if path.is_file())
        result = sets.build_set(self.root, "set-2026.12")
        after = sorted(path for path in store.local_dir(self.root).rglob("*") if path.is_file())
        self.assertEqual(sorted(set(after) - set(before)), [store.sets_dir(self.root) / "set-2026.12.json"])
        self.assertEqual(before, [path for path in after if path in before])
        data = store.read_json(result["path"])
        self.assertEqual([(item["id"], item["present"]) for item in data["images"]], [("landscape-001", True), ("landscape-002", False)])

    def test_gc_keeps_referenced_and_deletes_the_rest(self):
        entry = self.populate()
        stray = "f" * 64
        folder = store.objects_dir(self.root) / stray[:2]
        folder.mkdir(parents=True)
        (folder / f"{stray}.png").write_bytes(b"x")
        (folder / f"{stray}.thumb.webp").write_bytes(b"x")
        dry = sets.gc(self.root, dry_run=True)
        self.assertEqual(dry["objects"], [stray])
        self.assertTrue((folder / f"{stray}.png").exists())
        sets.gc(self.root, dry_run=False)
        self.assertFalse((folder / f"{stray}.png").exists())
        self.assertTrue(store.has_object(self.root, entry["sha256"]))

    def test_gc_keeps_objects_a_set_refers_to(self):
        entry = self.populate()
        (self.root / "sources.toml").write_text(f'[[image]]\nid = "landscape-001"\nsha256 = "{entry["sha256"]}"\n', encoding="utf-8")
        sets.build_set(self.root, "keep")
        store.remove_dir(store.inbox_dir(self.root))
        self.assertEqual(sets.gc(self.root, dry_run=True)["objects"], [])
        sets.gc(self.root, dry_run=False)
        self.assertTrue(store.has_object(self.root, entry["sha256"]))
        (store.sets_dir(self.root) / "keep.json").unlink()
        self.assertEqual(sets.gc(self.root, dry_run=True)["objects"], [entry["sha256"]])

    def test_migrate_store_moves_old_folders(self):
        data = self.image("a")
        folder = store.entry_dir(self.root, "old", "thing")
        folder.mkdir(parents=True)
        (folder / "original.png").write_bytes(data)
        (folder / "thumb.webp").write_bytes(b"t")
        store.write_json_atomic(folder / "meta.json", {"source": "old", "slug": "thing", "width": 320, "height": 180})
        store.write_json_atomic(folder / "meta.json", {"source": "old", "slug": "thing", "title": "A quiet lake", "genre": "landscape", "width": 320, "height": 180})
        self.assertEqual(sets.migrate_store(self.root), {"migrated": 1, "named": 1})
        self.assertFalse(folder.exists())
        entry = store.find_entry(self.root, "landscape-quiet-lake-001")
        self.assertEqual(entry["slug"], "thing")
        self.assertTrue(store.entry_files(self.root, entry)["original"].is_file())


class AddTests(Base):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(addentry, "MIN_SIZE", (100, 100))
        patcher.start()
        self.addCleanup(patcher.stop)
        http = FakeHttp({WALLHAVEN_API: fixture("wallhaven_w.json"), WALLHAVEN_IMAGE: self.image("a")})
        Fetcher(self.root, http, env={}).fetch_url("https://wallhaven.cc/w/abc123")

    def test_unknown_licence_is_refused(self):
        before = (self.root / "sources.toml").read_text(encoding="utf-8")
        with self.assertRaises(NotFoundError) as raised:
            addentry.add(self.root, "wallhaven-abc123", "landscape")
        self.assertEqual(raised.exception.code, 3)
        self.assertIn("CONTRIBUTING.md", raised.exception.message)
        with self.assertRaises(NotFoundError):
            addentry.add(self.root, "wallhaven-abc123", "landscape", licence="unknown")
        self.assertEqual((self.root / "sources.toml").read_text(encoding="utf-8"), before)

    def test_licence_writes_a_valid_entry(self):
        import tomllib

        result = addentry.add(self.root, "wallhaven-abc123", "landscape", licence="CC-BY-4.0", base=True)
        data = tomllib.loads((self.root / "sources.toml").read_text(encoding="utf-8"))
        image = data["image"][0]
        self.assertEqual(image["id"], "landscape-001")
        self.assertEqual((image["genre"], image["licence"], image["author"], image["base"]), ("landscape", "CC-BY-4.0", "someone", True))
        self.assertEqual(image["source"], "https://artist.example/work/1")
        self.assertEqual(image["sha256"], result["sha256"])
        self.assertEqual((image["width"], image["height"]), (320, 180))
        with self.assertRaises(UsageError):
            addentry.add(self.root, "wallhaven-abc123", "landscape", licence="CC0-1.0")

    def test_permission_date_writes_permission(self):
        import tomllib

        addentry.add(self.root, "wallhaven-abc123", "night", permission_date="2026-12-01")
        image = tomllib.loads((self.root / "sources.toml").read_text(encoding="utf-8"))["image"][0]
        self.assertEqual((image["licence"], image["permission_date"], image["id"]), ("permission", "2026-12-01", "night-001"))

    def test_bad_input(self):
        with self.assertRaises(UsageError):
            addentry.add(self.root, "wallhaven-abc123", "nonsense", licence="CC0-1.0")
        with self.assertRaises(UsageError):
            addentry.add(self.root, "wallhaven-abc123", "night", permission_date="12/01/2026")
        with self.assertRaises(NotFoundError):
            addentry.add(self.root, "missing", "night", licence="CC0-1.0")


class CrawlTests(Base):
    LISTING = "https://zastavok.net/fog/"

    def routes(self):
        return {self.LISTING: fixture("zastavok_listing.html"),
                "https://zastavok.net/fog/1001.html": fixture("zastavok_page.html"),
                "https://zastavok.net/fog/1002.html": fixture("zastavok_page.html"),
                "https://zastavok.net/priroda/66581-ozero_gory_les.html": fixture("zastavok_page.html"),
                "https://zastavok.net/download/1234/3840x2160/": self.image("a")}

    def test_robots_disallow_stops_the_crawl(self):
        http = FakeHttp(self.routes(), robots=False)
        with self.assertRaises(NotFoundError) as raised:
            crawl.crawl_zastavok(Fetcher(self.root, http, env={}), self.LISTING, 3)
        self.assertIn("robots.txt", raised.exception.message)
        self.assertEqual(http.count("get"), 0)
        self.assertEqual(http.count("download"), 0)

    def test_crawl_follows_at_most_limit_pages(self):
        http = FakeHttp(self.routes())
        results = crawl.crawl_zastavok(Fetcher(self.root, http, env={}), self.LISTING, 1)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["status"], "new", results)
        self.assertEqual(http.count("download"), 1)

    def test_crawl_dedups_the_same_picture(self):
        http = FakeHttp(self.routes())
        results = crawl.crawl_zastavok(Fetcher(self.root, http, env={}), self.LISTING, 5)
        self.assertEqual([item["status"] for item in results], ["new", "new", "new"])
        self.assertEqual(len(self.originals()), 1)


if __name__ == "__main__":
    unittest.main()
