import json
import unittest

import support
from support import FakeHttp, fixture
from test_store_flow import WALLHAVEN_API, WALLHAVEN_IMAGE, Base
from wall import cli, contentfilter, library, parsers, pull, rejected, review, sets, store
from wall.fetch import Candidate, Fetcher, Query


def fetch_wallhaven(test, data):
    http = FakeHttp({WALLHAVEN_API: fixture("wallhaven_w.json"), WALLHAVEN_IMAGE: data})
    Fetcher(test.root, http, env={}).fetch_url("https://wallhaven.cc/w/abc123")
    return store.find_entry(test.root, "wallhaven-abc123")


class RejectTests(Base):
    def test_reject_moves_records_and_unlinks(self):
        entry = fetch_wallhaven(self, self.image("a"))
        library.rebuild(self.root)
        self.assertTrue(library.listing(self.root))
        name = entry["name"]
        result = rejected.reject(self.root, [name, "nope"], "video game still")
        self.assertEqual(result["rejected"], [f"wallhaven/{name}"])
        self.assertEqual(result["unknown"], ["nope"])
        self.assertEqual(store.list_entries(self.root), [])
        self.assertTrue((self.root / "local" / "rejected" / "wallhaven" / name / "meta.json").is_file())
        self.assertEqual(library.listing(self.root), [])
        self.assertEqual(store.Index(self.root).ids, {})
        self.assertTrue(store.has_object(self.root, entry["sha256"]))
        record = rejected.load_records(self.root)[0]
        for key in ("source", "slug", "page_url", "image_url", "sha256", "ahash", "name", "reason", "rejected_at"):
            self.assertIn(key, record)
        self.assertEqual((record["slug"], record["reason"], record["sha256"]), ("wallhaven-abc123", "video game still", entry["sha256"]))

    def test_dry_run_changes_nothing(self):
        entry = fetch_wallhaven(self, self.image("a"))
        before = sorted(path for path in store.local_dir(self.root).rglob("*") if path.is_file())
        result = rejected.reject(self.root, [entry["name"]], "x", dry_run=True)
        self.assertEqual(result["rejected"], [f"wallhaven/{entry['name']}"])
        self.assertEqual(before, sorted(path for path in store.local_dir(self.root).rglob("*") if path.is_file()))
        self.assertFalse(rejected.records_path(self.root).exists())

    def test_from_file_reads_first_column_and_skips_comments(self):
        path = self.tmp / "names.txt"
        path.write_text("# header\n\nfirst\tnote\n  second  \n", encoding="utf-8")
        self.assertEqual(rejected.read_names(path), ["first", "second"])

    def test_cli_reject_usage_and_json(self):
        entry = fetch_wallhaven(self, self.image("a"))
        parser = cli.build_parser()
        with self.assertRaises(cli.addentry.UsageError):
            cli.run(parser.parse_args(["reject"]), root=self.root)
        names = self.tmp / "names.txt"
        names.write_text(f"{entry['name']}\tx\nmissing\n", encoding="utf-8")
        code = cli.run(parser.parse_args(["reject", "--from-file", str(names), "--reason", "r", "--json"]), root=self.root)
        self.assertEqual(code, 0)
        self.assertEqual(len(rejected.load_records(self.root)), 1)

    def test_gc_counts_rejected_objects(self):
        entry = fetch_wallhaven(self, self.image("a"))
        rejected.reject(self.root, [entry["name"]])
        self.assertEqual(sets.gc(self.root, dry_run=True)["objects"], [entry["sha256"]])
        sets.gc(self.root, dry_run=False)
        self.assertFalse(store.has_object(self.root, entry["sha256"]))
        self.assertEqual(len(rejected.load_records(self.root)), 1)

    def test_review_header_counts_rejected(self):
        entry = fetch_wallhaven(self, self.image("a"))
        rejected.reject(self.root, [entry["name"]])
        target, count = review.build(self.root)
        self.assertEqual(count, 0)
        self.assertIn("1 rejected", target.read_text(encoding="utf-8"))
        self.assertNotIn(entry["name"], target.read_text(encoding="utf-8"))


class SkipRejectedTests(Base):
    def reject_first(self):
        entry = fetch_wallhaven(self, self.image("a"))
        rejected.reject(self.root, [entry["name"]], "no")
        return entry

    def test_pull_skips_rejected_slug_without_any_request(self):
        self.reject_first()
        http = FakeHttp({})

        class SearchFetcher(Fetcher):
            def candidates(inner, query):
                yield Candidate("wallhaven", "wallhaven-abc123", "wallhaven:abc123", lambda: self.fail("resolved a rejected candidate"))

        logs = []
        fetcher = SearchFetcher(self.root, http, env={})
        summary = pull.run([Query("wallhaven", "q", genre="landscape")], fetcher, self.root, log=logs.append)
        self.assertEqual(http.calls, [])
        self.assertEqual(summary["genres"]["landscape"]["skipped"], [{"id": "wallhaven/wallhaven-abc123", "reason": "rejected"}])
        self.assertIn("skipped rejected wallhaven/wallhaven-abc123", logs)

    def test_fetch_of_rejected_url_downloads_nothing(self):
        self.reject_first()
        http = FakeHttp({WALLHAVEN_API: fixture("wallhaven_w.json")})
        result = Fetcher(self.root, http, env={}).fetch_url("https://wallhaven.cc/w/abc123")
        self.assertEqual(result["status"], "skipped")
        self.assertEqual(http.count("download"), 0)

    def pull_other(self, slug, data):
        http = FakeHttp({f"https://img.example/{slug}.png": data})

        class OneFetcher(Fetcher):
            def candidates(inner, query):
                item = parsers.Item("fake", slug, f"https://fake.example/{slug}", f"https://img.example/{slug}.png", title=slug)
                yield Candidate("fake", slug, f"fake:{slug}", lambda: item)

        logs = []
        summary = pull.run([Query("fake", "q", genre="g")], OneFetcher(self.root, http, env={}), self.root, log=logs.append)
        return summary["genres"]["g"], logs

    def test_rejected_sha_under_another_slug_is_dropped(self):
        entry = self.reject_first()
        sets.gc(self.root, dry_run=False)
        bucket, logs = self.pull_other("other", self.image("a"))
        self.assertEqual(bucket["new"], [])
        self.assertIn("rejected", bucket["skipped"][0]["reason"])
        self.assertTrue(any(line.startswith("skipped rejected fake/other") for line in logs))
        self.assertFalse(store.has_object(self.root, entry["sha256"]))
        self.assertEqual(self.originals(), [])

    def test_rejected_near_duplicate_is_dropped(self):
        self.reject_first()
        sets.gc(self.root, dry_run=False)
        bucket, _ = self.pull_other("other", self.image("a2", "a", comment="same picture, other bytes"))
        self.assertEqual(bucket["new"], [])
        self.assertIn("near-duplicate of a rejected", bucket["skipped"][0]["reason"])
        self.assertEqual(self.originals(), [])


class FilterTests(Base):
    def test_defaults_and_matching(self):
        tags = contentfilter.load_exclude_tags(self.root)
        self.assertIn("video game", tags)
        self.assertEqual(contentfilter.excluded_tag(["Mountains", "Video Games"], tags)[1], "video game")
        self.assertIsNone(contentfilter.excluded_tag(["mountains", "fog"], tags))

    def test_wall_toml_overrides_the_list(self):
        (self.root / "wall.toml").write_text('[filter]\nexclude_tags = ["Fog"]\n', encoding="utf-8")
        self.assertEqual(contentfilter.load_exclude_tags(self.root), ["fog"])
        (self.root / "wall.toml").write_text("[filter]\nexclude_tags = []\n", encoding="utf-8")
        self.assertEqual(contentfilter.load_exclude_tags(self.root), [])

    def test_exclude_tags_skip_before_download(self):
        (self.root / "wall.toml").write_text('[filter]\nexclude_tags = ["FOG"]\n', encoding="utf-8")
        http = FakeHttp({WALLHAVEN_API: fixture("wallhaven_w.json"), WALLHAVEN_IMAGE: self.image("a")})
        logs = []
        fetcher = Fetcher(self.root, http, env={})
        fetcher.log = logs.append
        result = fetcher.fetch_url("https://wallhaven.cc/w/abc123")
        self.assertEqual(result["status"], "skipped")
        self.assertIn("filtered", result["reason"])
        self.assertEqual(http.count("download"), 0)
        self.assertEqual(store.list_entries(self.root), [])
        self.assertTrue(any("skipped by filter" in line for line in logs))


if __name__ == "__main__":
    unittest.main()
